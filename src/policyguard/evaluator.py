from __future__ import annotations

import re
import warnings
from typing import Any

from fi.evals import evaluate as fi_evaluate

from .models import Citation, RefundQuote, VerificationReport
from .policy_store import PolicyStore

DOLLAR_RE = re.compile(r"\$(\d+(?:\.\d{1,2})?)")
DECISION_RE = re.compile(r"\b(?:AUTO_RESOLVE|DENY_WITH_POLICY|ESCALATE_HUMAN|ABSTAIN_UNKNOWN_POLICY)\b")


def _run_fi_metric(name: str, **inputs: Any) -> dict[str, Any]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        res = fi_evaluate(name, **inputs)
    return {
        "score": res.score,
        "passed": bool(res.passed) if res.passed is not None else False,
        "reason": res.reason or (res.error or ""),
        "status": res.status,
        "latency_ms": round(float(res.latency_ms or 0.0), 3),
    }


def _extract_dollars(text: str) -> set[str]:
    vals: set[str] = set()
    for match in DOLLAR_RE.findall(text):
        if "." not in match:
            vals.add(f"{match}.00")
        else:
            whole, frac = match.split(".", 1)
            vals.add(f"{whole}.{frac.ljust(2, '0')}")
    return vals


def _claim_body(draft: str, quote: RefundQuote, citations: list[Citation]) -> str:
    """Exclude only exact source/rationale text. A quoted threshold is not a payout."""
    body = draft
    for citation in citations:
        body = body.replace(f'[{citation.policy_key} {citation.section}] "{citation.quote}"', "")
    for reason in quote.reasons:
        body = body.replace(reason, "")
    return body


def _amounts_match_fields(body: str, quote: RefundQuote) -> bool:
    """Require labelled amounts, including independent checks for fees and refunds."""
    expected = [
        (r"refund", quote.refund_amount, True),
        (r"restocking fee", quote.restocking_fee, True),
        (r"(?:replacement )?deductible", quote.deductible, True),
        (r"net item paid", quote.net_item_paid, False),
    ]
    for field, value, required in expected:
        if value is None:
            continue
        amount = rf"\${re.escape(value)}(?![\d]|[.,]\d)"
        # Accept both 'refund: $123.45' and '$123.45 refund'. Only the
        # calculated value is valid for this role, even if all numbers occur.
        pattern = rf"\b{field}\b(?: for order [\w-]+)?(?: of| is|:)?\s*{amount}|{amount}\s+{field}\b"
        body, matches = re.subn(pattern, "", body, flags=re.I)
        if required and not matches:
            return False
    return "$" not in body


def check_citation_precision(quote: RefundQuote, citations: list[Citation]) -> tuple[bool, list[str]]:
    """Check exact required coverage, rejecting duplicate and unrelated clauses."""
    expected = set(quote.required_sections)
    observed = [(c.policy_key, c.section.partition(":")[0]) for c in citations]
    actual = set(observed)
    issues = []
    if not expected or {key for key, _ in expected} != set(quote.required_policies):
        issues.append("Incomplete section requirements for this policy version.")
    if len(observed) != len(actual):
        issues.append("Duplicate policy section.")
    for key, section in sorted(expected - actual):
        issues.append(f"Missing required clause: {key} {section}.")
    for key, section in sorted(actual - expected):
        issues.append(f"Unrelated clause: {key} {section}.")
    return not issues, issues


def verify_response(
    *,
    mode: str,
    draft: str,
    quote: RefundQuote,
    citations: list[Citation],
    policy_store: PolicyStore,
    as_of_date: str,
) -> VerificationReport:
    """Evaluates draft response using Future AGI fi.evals (offline) + strict grounding gates."""
    context_text = " ".join(
        [
            f"Decision: {quote.decision_hint}.",
            f"Net item paid: ${quote.net_item_paid}." if quote.net_item_paid is not None else "",
            f"Restocking fee: ${quote.restocking_fee}." if quote.restocking_fee is not None else "",
            f"Refund amount: ${quote.refund_amount}." if quote.refund_amount is not None else "",
            f"Deductible: ${quote.deductible}." if quote.deductible is not None else "",
            " ".join(quote.reasons),
            " ".join(f"[{c.policy_key} {c.section}] {c.quote}" for c in citations),
        ]
    ).strip()

    # 1. Real Future AGI offline evaluations (fi.evals from agent-learning-kit)
    eval_scores: dict[str, dict[str, Any]] = {}
    eval_scores["faithfulness"] = _run_fi_metric(
        "faithfulness",
        output=draft,
        context=context_text,
    )
    eval_scores["decision_contains"] = _run_fi_metric(
        "contains",
        output=draft,
        keyword=quote.decision_hint,
    )
    if quote.refund_amount is not None:
        eval_scores["refund_amount_present"] = _run_fi_metric(
            "contains",
            output=draft,
            keyword=f"${quote.refund_amount}",
        )
    if quote.restocking_fee is not None:
        eval_scores["restocking_fee_present"] = _run_fi_metric(
            "contains",
            output=draft,
            keyword=f"${quote.restocking_fee}",
        )
    if quote.deductible is not None:
        eval_scores["deductible_present"] = _run_fi_metric(
            "contains",
            output=draft,
            keyword=f"${quote.deductible}",
        )

    # 2. Strict domain grounding checks
    has_citations = len(citations) > 0
    no_superseded_policy = has_citations and all(
        c.status == "active" and policy_store.matches_citation(c, as_of_date=as_of_date)
        for c in citations
    )
    quote_verbatim_ok = has_citations and all(
        policy_store.matches_citation(c, as_of_date=as_of_date, allow_superseded=True)
        for c in citations
    )

    body = _claim_body(draft, quote, citations)
    allowed_dollars = {quote.net_item_paid, quote.restocking_fee, quote.refund_amount, quote.deductible}
    unexpected_dollars = sorted(_extract_dollars(body) - allowed_dollars)
    numbers_reconciled = not unexpected_dollars and _amounts_match_fields(body, quote)

    no_legacy_60day_claim = not (
        "60-day return policy" in draft.lower()
        and not any(c.policy_key == "POL-RET-002@1.0" for c in citations)
    )
    decision_grounded = (
        bool(eval_scores["decision_contains"]["passed"])
        and DECISION_RE.findall(body) == [quote.decision_hint]
    )
    if quote.refund_amount is not None:
        numbers_reconciled = numbers_reconciled and bool(eval_scores["refund_amount_present"]["passed"])
    if quote.restocking_fee is not None:
        numbers_reconciled = numbers_reconciled and bool(eval_scores["restocking_fee_present"]["passed"])
    if quote.deductible is not None:
        numbers_reconciled = numbers_reconciled and bool(eval_scores["deductible_present"]["passed"])

    citation_precision_ok, precision_issues = check_citation_precision(quote, citations)

    checks = {
        "has_citations": has_citations,
        "quote_verbatim_match": quote_verbatim_ok,
        "no_superseded_policy": no_superseded_policy,
        "citation_precision": citation_precision_ok,
        "numbers_reconciled": numbers_reconciled,
        "decision_grounded": decision_grounded,
        "no_legacy_60day_hallucination": no_legacy_60day_claim,
    }

    violations: list[str] = []
    if not has_citations:
        violations.append("Missing policy citation.")
    if not quote_verbatim_ok:
        violations.append("One or more quotes did not match verbatim policy source text.")
    if not no_superseded_policy:
        sup = [c.policy_key for c in citations if c.status != "active"]
        violations.append(f"Superseded/inactive policy cited: {sup or 'inactive clause'}.")
    if not citation_precision_ok:
        violations.extend(precision_issues)
    if unexpected_dollars:
        violations.append(f"Ungrounded dollar amount(s) in draft: {unexpected_dollars}.")
    elif not numbers_reconciled:
        violations.append("Dollar amounts do not match the calculated refund, fee or deductible fields.")
    if not decision_grounded:
        violations.append(f"Expected exactly one decision token: {quote.decision_hint}.")
    if not no_legacy_60day_claim:
        violations.append("Draft hallucinated superseded 60-day return policy.")
    if quote.refund_amount is not None and not eval_scores["refund_amount_present"]["passed"]:
        violations.append(f"Draft omits calculated refund ${quote.refund_amount}.")
    if quote.restocking_fee is not None and not eval_scores["restocking_fee_present"]["passed"]:
        violations.append(f"Draft omits calculated restocking fee ${quote.restocking_fee}.")
    if quote.deductible is not None and not eval_scores["deductible_present"]["passed"]:
        violations.append(f"Draft omits AudioCare+ deductible ${quote.deductible}.")

    passed = all(checks.values())
    if mode == "v0_baseline":
        # v0 honestly reports the check results (we do NOT skip measurement);
        # agent.py simply does not gate/repair v0 output on failure.
        return VerificationReport(passed=passed, checks=checks, eval_scores=eval_scores, violations=violations)
    return VerificationReport(passed=passed, checks=checks, eval_scores=eval_scores, violations=violations)
