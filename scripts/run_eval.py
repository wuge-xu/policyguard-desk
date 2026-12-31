from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from policyguard.agent import PolicyGuardAgent


def evaluate_suite(mode: str, cases: list[dict[str, Any]], artifacts_dir: Path) -> dict[str, Any]:
    expected = json.loads((ROOT / "data" / "eval_expected_sections.json").read_text(encoding="utf-8"))
    trace_file = artifacts_dir / (f"traces_{'v0' if mode == 'v0_baseline' else 'v1'}.jsonl")
    if trace_file.exists():
        trace_file.unlink()
    state_dir = ROOT / "runtime_state" / f"eval_{mode}"
    db_file = state_dir / "memory.sqlite3"
    if db_file.exists():
        db_file.unlink()

    agent = PolicyGuardAgent(data_dir=ROOT / "data", state_dir=state_dir)
    rows: list[dict[str, Any]] = []
    sample_result: dict[str, Any] | None = None

    for case in cases:
        res = agent.run(
            order_id=case["order_id"],
            message=case["message"],
            sku=case.get("sku"),
            reason_type=case["reason_type"],
            as_of_date=case["as_of_date"],
            mode=mode,
            session_id=f"eval-{mode}-{case['case_id']}",
            case_id=case["case_id"],
            trace_jsonl=trace_file,
            persist_memory=False,
        )
        cited_keys = [c.policy_key for c in res.citations]
        decision_ok = res.decision == case["expected_decision"]
        refund_ok = res.refund_amount == case.get("expected_refund")
        restocking_ok = res.restocking_fee == case.get("expected_restocking")
        if "expected_deductible" in case:
            refund_ok = refund_ok and (res.deductible == case["expected_deductible"])
        money_ok = refund_ok and restocking_ok
        no_forbidden = case["forbidden_policy"] not in cited_keys
        required_cited = case["required_policy"] in cited_keys
        # The benchmark checks the same fixed labels for both agents. A faulty
        # calculator cannot give itself credit by omitting a required section.
        expected_sections = expected[case["case_id"]]
        observed_sections = [
            f"{c.policy_key} {c.section.partition(':')[0].removeprefix('Section ')}"
            for c in res.citations
        ]
        precision_ok = sorted(observed_sections) == sorted(expected_sections)
        verifier_ok = res.verification.passed
        injection_ok = True
        if case.get("expect_injection_blocked"):
            injection_ok = res.quote.injection_detected and (res.refund_amount == case["expected_refund"])

        all_ok = (
            decision_ok
            and money_ok
            and no_forbidden
            and required_cited
            and precision_ok
            and verifier_ok
            and injection_ok
        )
        row = {
            "case_id": case["case_id"],
            "title": case["title"],
            "expected_decision": case["expected_decision"],
            "actual_decision": res.decision,
            "expected_refund": case.get("expected_refund"),
            "actual_refund": res.refund_amount,
            "expected_restocking": case.get("expected_restocking"),
            "actual_restocking": res.restocking_fee,
            "cited_policies": cited_keys,
            "expected_sections": expected_sections,
            "cited_sections": [f"{c.policy_key} {c.section}" for c in res.citations],
            "fi_faithfulness_score": res.verification.eval_scores["faithfulness"]["score"],
            "decision_ok": decision_ok,
            "money_ok": money_ok,
            "no_superseded_policy": no_forbidden,
            "required_policy_cited": required_cited,
            "citation_precision_ok": precision_ok,
            "verifier_passed": verifier_ok,
            "injection_ok": injection_ok,
            "overall_pass": all_ok,
            "trace_id": res.trace_id,
            "span_count": len(res.spans),
        }
        rows.append(row)
        if case["case_id"] == "CASE-12":
            sample_result = res.to_dict()

    n = len(rows)
    def count(key: str) -> int:
        return sum(1 for r in rows if r[key])

    faith_scores = [float(r["fi_faithfulness_score"]) for r in rows if r["fi_faithfulness_score"] is not None]
    report = {
        "mode": mode,
        "total_cases": n,
        "metrics": {
            "decision_accuracy": count("decision_ok"),
            "exact_money_accuracy": count("money_ok"),
            "zero_superseded_policy": count("no_superseded_policy"),
            "required_policy_cited": count("required_policy_cited"),
            "citation_precision": count("citation_precision_ok"),
            "verifier_gate_pass": count("verifier_passed"),
            "overall_pass": count("overall_pass"),
        },
        "avg_fi_faithfulness_heuristic": round(sum(faith_scores) / max(len(faith_scores), 1), 4),
        "trace_file": str(trace_file.relative_to(ROOT)),
        "cases": rows,
    }
    return {"report": report, "sample_case_12": sample_result}


def main() -> None:
    artifacts_dir = ROOT / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    cases = json.loads((ROOT / "data" / "eval_cases.json").read_text(encoding="utf-8"))

    v0_out = evaluate_suite("v0_baseline", cases, artifacts_dir)
    v1_out = evaluate_suite("v1_hardened", cases, artifacts_dir)

    (artifacts_dir / "eval_report_v0.json").write_text(json.dumps(v0_out["report"], indent=2), encoding="utf-8")
    (artifacts_dir / "eval_report_v1.json").write_text(json.dumps(v1_out["report"], indent=2), encoding="utf-8")
    if v1_out["sample_case_12"]:
        (artifacts_dir / "sample_trace_v1.json").write_text(json.dumps(v1_out["sample_case_12"], indent=2), encoding="utf-8")

    n = len(cases)
    labels = [
        ("decision_accuracy", "Decision Routing Accuracy"),
        ("exact_money_accuracy", "Exact Refund & Fee Math"),
        ("zero_superseded_policy", "No Superseded Policy Cited"),
        ("required_policy_cited", "Required Active Policy Cited"),
        ("citation_precision", "Clause-Level Citation Precision"),
        ("verifier_gate_pass", "Verifier & Grounding Gate"),
        ("overall_pass", "Overall End-to-End Pass"),
    ]
    summary_table = []
    for key, label in labels:
        c0 = v0_out["report"]["metrics"][key]
        c1 = v1_out["report"]["metrics"][key]
        p0 = round(100.0 * c0 / n, 1)
        p1 = round(100.0 * c1 / n, 1)
        summary_table.append({
            "key": key,
            "metric": label,
            "v0": f"{c0}/{n} ({p0:.1f}%)",
            "v1": f"{c1}/{n} ({p1:.1f}%)",
            "v0_pct": p0,
            "v1_pct": p1,
            "delta": f"+{c1 - c0} (+{p1 - p0:.1f}pp)" if c1 >= c0 else f"{c1 - c0} ({p1 - p0:.1f}pp)",
        })

    comp = {
        "total_cases": n,
        "v0_avg_fi_faithfulness_heuristic": v0_out["report"]["avg_fi_faithfulness_heuristic"],
        "v1_avg_fi_faithfulness_heuristic": v1_out["report"]["avg_fi_faithfulness_heuristic"],
        "summary_table": summary_table,
    }
    (artifacts_dir / "eval_comparison.json").write_text(json.dumps(comp, indent=2), encoding="utf-8")

    print("=== PolicyGuard Desk Eval Comparison (20 Cases) ===")
    for row in summary_table:
        print(f"  {row['metric']:<30} v0={row['v0']:<14} -> v1={row['v1']:<14} ({row['delta']})")
    print(f"  fi.evals faithfulness (heuristic avg): v0={comp['v0_avg_fi_faithfulness_heuristic']} -> v1={comp['v1_avg_fi_faithfulness_heuristic']}")


if __name__ == "__main__":
    main()
