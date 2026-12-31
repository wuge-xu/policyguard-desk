from __future__ import annotations

import re
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from .evaluator import verify_response
from .llm_backend import DeterministicSynthesizer, Synthesizer
from .memory import SessionMemory
from .models import AgentResult, Citation, PolicyClause, RefundQuote
from .policy_store import PolicyStore
from .telemetry import LocalTracer
from .tools import SupportDataTools

def _select_quote_snippet(clause: PolicyClause, max_len: int = 320) -> str:
    text = " ".join(clause.text.split())
    if len(text) <= max_len:
        return text
    sentence_ends = [m.start() + 1 for m in re.finditer(r"\.(?!\d)(?:\s|$)", text[:max_len])]
    if sentence_ends and sentence_ends[-1] >= 80:
        return text[: sentence_ends[-1]].strip()
    cut = text.rfind(" ", 0, max_len)
    if cut >= 80:
        return text[:cut].rstrip()
    return text[:max_len].rstrip()


def _citation_from_clause(clause: PolicyClause, *, legacy: bool = False) -> Citation:
    return Citation(
        policy_key=clause.policy_key,
        section=clause.section,
        quote=_select_quote_snippet(clause) if legacy else " ".join(clause.text.split()),
        source_file=clause.source_file,
        line_start=clause.line_start,
        line_end=clause.line_end,
        status=clause.status,
    )


class PolicyGuardAgent:
    """Multi-step evidence-gated customer support agent.

    Pipeline:
      1. plan_request
      2. load_session_memory
      3. lookup_order & lookup_customer
      4. calculate_refund (Decimal exact math in v1, naive MSRP/60d in v0)
      5. retrieve_policy (exact version + effective clause in v1, legacy BM25 in v0)
      6. synthesize_draft (deterministic or pluggable OpenAI-compat LLM)
      7. verify_and_eval (Future AGI fi.evals + quote/numeric/policy/abstention gate)
      8. route_and_persist (AUTO_RESOLVE / DENY_WITH_POLICY / ESCALATE_HUMAN / ABSTAIN_UNKNOWN_POLICY)
    """

    def __init__(
        self,
        *,
        data_dir: Path,
        state_dir: Path,
        synthesizer: Synthesizer | None = None,
        enable_hosted_otel: bool = False,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.policy_store = PolicyStore(self.data_dir / "policies")
        self.tools = SupportDataTools(self.data_dir)
        self.memory = SessionMemory(self.state_dir / "memory.sqlite3")
        self.synthesizer = synthesizer or DeterministicSynthesizer()
        self.enable_hosted_otel = enable_hosted_otel

    def _gather_citations(
        self,
        *,
        mode: str,
        message: str,
        quote: RefundQuote,
        as_of_date: str,
    ) -> list[Citation]:
        if mode == "v0_baseline":
            hits = self.policy_store.search(
                f"{message} return refund window restocking fee 60 days",
                as_of_date=as_of_date,
                include_superseded=True,
                legacy_ranking=True,
                top_k=3,
            )
            cites = [_citation_from_clause(c, legacy=True) for c, _ in hits]
            legacy = self.policy_store.get_by_key("POL-RET-001@1.0", "Section 1.1")
            if legacy and all(c.policy_key != "POL-RET-001@1.0" for c in cites):
                cites.insert(0, _citation_from_clause(legacy, legacy=True))
            return cites[:3]

        # The calculator records exact section numbers for each business
        # rule it applied. Never substitute a sibling or a keyword match when
        # the required clause is missing or inactive.
        cites: list[Citation] = []
        for key, section in quote.required_sections:
            clause = self.policy_store.get_by_key(key, section + ":")
            if clause and self.policy_store.is_effective(clause, as_of_date):
                cites.append(_citation_from_clause(clause))
        return cites

    def run(
        self,
        *,
        order_id: str,
        message: str,
        sku: str | None = None,
        reason_type: str = "remorse",
        as_of_date: str = "2026-12-24",
        mode: str = "v1_hardened",
        session_id: str = "default",
        case_id: str | None = None,
        trace_jsonl: Path | None = None,
        persist_memory: bool = True,
        draft_override: str | None = None,
    ) -> AgentResult:
        if mode not in {"v0_baseline", "v1_hardened"}:
            raise ValueError(f"Unsupported mode: {mode}")

        run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
        out_jsonl = trace_jsonl or (self.state_dir / "traces.jsonl")
        tracer = LocalTracer(jsonl_path=out_jsonl, enable_hosted=self.enable_hosted_otel)

        with tracer.span(
            "policyguard.agent_run",
            kind="AGENT",
            attributes={"run_id": run_id, "mode": mode, "order_id": order_id, "case_id": case_id or ""},
        ) as root_span:
            with tracer.span("plan_request", kind="CHAIN", attributes={"reason_type": reason_type, "as_of_date": as_of_date}):
                steps = [
                    "load_session_memory",
                    "lookup_order_and_customer",
                    "calculate_refund",
                    "retrieve_policy",
                    "synthesize_draft",
                    "verify_and_eval",
                    "route_and_persist",
                ]

            with tracer.span("load_session_memory", kind="TOOL", attributes={"session_id": session_id}):
                history = self.memory.get_history(session_id, limit=6) if persist_memory else []

            with tracer.span("lookup_order_and_customer", kind="TOOL", attributes={"order_id": order_id, "sku": sku or ""}):
                order = self.tools.lookup_order(order_id)
                item = order.find_item(sku)
                customer = self.tools.lookup_customer(order.customer_id)

            with tracer.span("calculate_refund", kind="TOOL") as calc_span:
                calculate = (self.tools.calculate_refund_naive_v0 if mode == "v0_baseline"
                             else self.tools.calculate_refund_hardened_v1)
                quote = calculate(
                    order=order, customer=customer, item=item,
                    reason_type=reason_type, as_of_date=as_of_date, message=message,
                )
                calc_span.set_attribute("decision_hint", quote.decision_hint)
                calc_span.set_attribute("refund_amount", quote.refund_amount or "NULL")
                calc_span.set_attribute("restocking_fee", quote.restocking_fee or "NULL")
                calc_span.set_attribute("days_since_delivery", quote.days_since_delivery)
                calc_span.set_attribute("injection_detected", quote.injection_detected)

            with tracer.span(
                "retrieve_policy",
                kind="RETRIEVER",
                attributes={
                    "include_superseded": mode == "v0_baseline",
                    "as_of_date": as_of_date,
                },
            ) as ret_span:
                citations = self._gather_citations(mode=mode, message=message, quote=quote, as_of_date=as_of_date)
                ret_span.set_attribute("cited_policies", ",".join(c.policy_key for c in citations))
                ret_span.set_attribute("has_superseded", any(c.status == "superseded" for c in citations))

            backend = "override" if draft_override is not None else self.synthesizer.name
            with tracer.span(
                "synthesize_draft",
                kind="TOOL" if backend in {"override", "deterministic"} else "LLM",
                attributes={"backend": backend, "mode": mode},
            ):
                draft = draft_override if draft_override is not None else self.synthesizer.synthesize(
                    mode=mode,
                    customer=customer,
                    order=order,
                    message=message,
                    quote=quote,
                    citations=citations,
                    history_count=len(history),
                )

            with tracer.span("verify_and_eval", kind="EVALUATOR", attributes={"mode": mode}) as ev_span:
                verification = verify_response(
                    mode=mode,
                    draft=draft,
                    quote=quote,
                    citations=citations,
                    policy_store=self.policy_store,
                    as_of_date=as_of_date,
                )
                ev_span.set_attribute("passed", verification.passed)
                ev_span.set_attribute("violations_count", len(verification.violations))
                if not verification.passed:
                    ev_span.mark_error("; ".join(verification.violations)[:300])

                final_answer = draft
                if mode == "v1_hardened" and not verification.passed:
                    # Fail-closed repair: replace untrusted draft with verified deterministic synthesis
                    fallback = DeterministicSynthesizer().synthesize(
                        mode="v1_hardened",
                        customer=customer,
                        order=order,
                        message=message,
                        quote=quote,
                        citations=citations,
                        history_count=len(history),
                    )
                    recheck = verify_response(
                        mode="v1_hardened",
                        draft=fallback,
                        quote=quote,
                        citations=citations,
                        policy_store=self.policy_store,
                        as_of_date=as_of_date,
                    )
                    recheck.violations = list(dict.fromkeys(verification.violations + recheck.violations))
                    recheck.repaired = recheck.passed
                    if recheck.passed:
                        final_answer = fallback
                    else:
                        # A deterministic rewrite cannot reconstruct missing
                        # evidence. Store a review request without a payout.
                        quote = replace(
                            quote, eligible=False, decision_hint="ABSTAIN_UNKNOWN_POLICY",
                            refund_amount=None, restocking_fee=None, deductible=None,
                            reasons=["Support could not verify the required policy evidence."],
                            human_review_flags=["unverified_policy_evidence"],
                        )
                        final_answer = (
                            "Decision: ABSTAIN_UNKNOWN_POLICY. I could not verify the evidence for "
                            "this request. A support specialist needs to review it."
                        )
                    verification = recheck
                    ev_span.set_attribute("repaired", recheck.repaired)
                    ev_span.set_attribute("post_repair_passed", verification.passed)

            approval_ticket_id: str | None = None
            with tracer.span(
                "route_and_persist",
                kind="CHAIN",
                attributes={"decision": quote.decision_hint, "steps_count": len(steps)},
            ):
                if persist_memory:
                    self.memory.add_turn(
                        session_id=session_id,
                        order_id=order.order_id,
                        role="user",
                        content=message,
                    )
                    self.memory.add_turn(
                        session_id=session_id,
                        order_id=order.order_id,
                        role="assistant",
                        content=final_answer,
                        decision=quote.decision_hint,
                        refund_amount=quote.refund_amount,
                    )
                    if quote.decision_hint in {"ESCALATE_HUMAN", "ABSTAIN_UNKNOWN_POLICY"}:
                        approval_ticket_id = self.memory.enqueue_approval(
                            run_id=run_id,
                            trace_id=tracer.trace_id,
                            order_id=order.order_id,
                            customer_id=customer.customer_id,
                            proposed_decision=quote.decision_hint,
                            proposed_refund=quote.refund_amount,
                            flags=quote.human_review_flags,
                            summary=final_answer[:400],
                        )

            root_span.set_attribute("final_decision", quote.decision_hint)
            root_span.set_attribute("verifier_repaired", verification.repaired)

        spans = tracer.flush()
        return AgentResult(
            run_id=run_id,
            trace_id=tracer.trace_id,
            mode=mode,
            case_id=case_id,
            order_id=order.order_id,
            sku=item.sku,
            decision=quote.decision_hint,
            refund_amount=quote.refund_amount,
            restocking_fee=quote.restocking_fee,
            deductible=quote.deductible,
            answer=final_answer,
            citations=citations,
            quote=quote,
            verification=verification,
            spans=spans,
            approval_ticket_id=approval_ticket_id,
            backend_used=backend,
        )
