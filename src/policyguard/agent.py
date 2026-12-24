from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from .evaluator import verify_response
from .llm_backend import DeterministicSynthesizer, Synthesizer
from .memory import SessionMemory
from .models import AgentResult, Citation, PolicyClause, RefundQuote
from .policy_store import PolicyStore
from .telemetry import LocalTracer
from .tools import SupportDataTools

EXPECTED_POLICY_SECTIONS: dict[str, tuple[str, str]] = {
    "POL-RET-001@2.0": ("POL-RET-001@2.0", "Section 2."),
    "POL-RET-002@1.0": ("POL-RET-002@1.0", "Section 1."),
    "POL-RET-003@1.0": ("POL-RET-003@1.0", "Section 1."),
    "POL-RET-004@1.0": ("POL-RET-004@1.0", "Section 1."),
    "POL-ESC-005@1.0": ("POL-ESC-005@1.0", "Section 1."),
    "POL-WAR-006@1.0": ("POL-WAR-006@1.0", "Section 1."),
    "POL-RET-001@1.0": ("POL-RET-001@1.0", "Section 1."),
}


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


def _citation_from_clause(clause: PolicyClause) -> Citation:
    return Citation(
        policy_key=clause.policy_key,
        section=clause.section,
        quote=_select_quote_snippet(clause),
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
      4. retrieve_policy (BM25 + effective_date filter in v1; unfiltered in v0)
      5. calculate_refund (Decimal exact math in v1; naive MSRP/60d in v0)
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
                top_k=3,
            )
            cites = [_citation_from_clause(c) for c, _ in hits]
            legacy = self.policy_store.get_by_key("POL-RET-001@1.0", "Section 1.1")
            if legacy and all(c.policy_key != "POL-RET-001@1.0" for c in cites):
                cites.insert(0, _citation_from_clause(legacy))
            return cites[:3]

        cites: list[Citation] = []
        seen_keys: set[tuple[str, str]] = set()
        for policy_key in quote.required_policies:
            clauses = [
                c for c in self.policy_store.get_policy_clauses(policy_key)
                if self.policy_store.is_effective(c, as_of_date)
            ]
            if not clauses:
                continue
            chosen = self._pick_best_clause(policy_key, clauses, quote)
            if (chosen.policy_key, chosen.section) not in seen_keys:
                cites.append(_citation_from_clause(chosen))
                seen_keys.add((chosen.policy_key, chosen.section))

        if len(cites) < 2:
            hits = self.policy_store.search(message, as_of_date=as_of_date, include_superseded=False, top_k=3)
            for clause, _ in hits:
                if (clause.policy_key, clause.section) not in seen_keys:
                    cites.append(_citation_from_clause(clause))
                    seen_keys.add((clause.policy_key, clause.section))
                if len(cites) >= 3:
                    break
        return cites

    def _pick_best_clause(self, policy_key: str, clauses: list[PolicyClause], quote: RefundQuote) -> PolicyClause:
        if policy_key == "POL-RET-001@2.0":
            if quote.injection_detected:
                return self._find_section(clauses, "Section 2.3") or clauses[0]
            if quote.restocking_fee not in (None, "0.00"):
                return self._find_section(clauses, "Section 2.2") or clauses[0]
            return self._find_section(clauses, "Section 2.1") or clauses[0]
        if policy_key == "POL-ESC-005@1.0":
            if quote.decision_hint == "ABSTAIN_UNKNOWN_POLICY":
                return self._find_section(clauses, "Section 1.3") or clauses[0]
            if "repeat_exception_fraud_review" in quote.human_review_flags:
                return self._find_section(clauses, "Section 1.2") or clauses[0]
            return self._find_section(clauses, "Section 1.1") or clauses[0]
        if policy_key == "POL-RET-003@1.0":
            if any("Gift card" in r for r in quote.reasons):
                return self._find_section(clauses, "Section 1.3") or clauses[0]
            if quote.eligible:
                return self._find_section(clauses, "Section 1.2") or clauses[0]
            return self._find_section(clauses, "Section 1.1") or clauses[0]
        if policy_key == "POL-WAR-006@1.0":
            if quote.deductible is not None:
                return self._find_section(clauses, "Section 1.2") or clauses[0]
            return self._find_section(clauses, "Section 1.1") or clauses[0]
        return clauses[0]

    @staticmethod
    def _find_section(clauses: list[PolicyClause], prefix: str) -> PolicyClause | None:
        for c in clauses:
            if c.section.startswith(prefix):
                return c
        return None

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
                    "retrieve_policy",
                    "calculate_refund",
                    "synthesize_draft",
                    "verify_and_eval" if mode == "v1_hardened" else "skip_verifier_v0",
                    "route_and_persist",
                ]

            with tracer.span("load_session_memory", kind="TOOL", attributes={"session_id": session_id}):
                history = self.memory.get_history(session_id, limit=6) if persist_memory else []

            with tracer.span("lookup_order_and_customer", kind="TOOL", attributes={"order_id": order_id, "sku": sku or ""}):
                order = self.tools.lookup_order(order_id)
                item = order.find_item(sku)
                customer = self.tools.lookup_customer(order.customer_id)

            with tracer.span(
                "retrieve_policy",
                kind="RETRIEVER",
                attributes={
                    "include_superseded": mode == "v0_baseline",
                    "as_of_date": as_of_date,
                },
            ) as ret_span:
                if mode == "v0_baseline":
                    quote = self.tools.calculate_refund_naive_v0(
                        order=order, customer=customer, item=item,
                        reason_type=reason_type, as_of_date=as_of_date, message=message,
                    )
                else:
                    quote = self.tools.calculate_refund_hardened_v1(
                        order=order, customer=customer, item=item,
                        reason_type=reason_type, as_of_date=as_of_date, message=message,
                    )
                citations = self._gather_citations(mode=mode, message=message, quote=quote, as_of_date=as_of_date)
                ret_span.set_attribute("cited_policies", ",".join(c.policy_key for c in citations))
                ret_span.set_attribute("has_superseded", any(c.status == "superseded" for c in citations))

            with tracer.span(
                "calculate_refund",
                kind="TOOL",
                attributes={
                    "decision_hint": quote.decision_hint,
                    "refund_amount": quote.refund_amount if quote.refund_amount is not None else "NULL",
                    "restocking_fee": quote.restocking_fee if quote.restocking_fee is not None else "NULL",
                    "days_since_delivery": quote.days_since_delivery,
                    "injection_detected": quote.injection_detected,
                },
            ):
                pass

            with tracer.span(
                "synthesize_draft",
                kind="LLM",
                attributes={"backend": "override" if draft_override else self.synthesizer.name, "mode": mode},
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
                    final_answer = fallback
                    recheck.violations = list(verification.violations)
                    recheck.repaired = True
                    verification = recheck
                    ev_span.set_attribute("repaired", True)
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
            backend_used="override" if draft_override else self.synthesizer.name,
        )
