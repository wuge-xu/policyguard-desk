# PolicyGuard Desk

[![CI](https://github.com/wuge-xu/policyguard-desk/actions/workflows/ci.yml/badge.svg)](https://github.com/wuge-xu/policyguard-desk/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-0284c7)](https://wuge-xu.github.io/policyguard-desk/)
[![License](https://img.shields.io/badge/License-Apache--2.0-green.svg)](LICENSE)

**Evidence-gated customer support, returns & refund agent that refuses to hallucinate — traced and evaluated offline with Future AGI (`fi-instrumentation-otel` + `agent-learning-kit`).**

Built for **Geek Room × Future AGI Hacks** · **Track 04: Customer Support and Experience** (Apache-2.0).

- **Live Interactive Demo (GitHub Pages):** https://wuge-xu.github.io/policyguard-desk/
- **Repository:** https://github.com/wuge-xu/policyguard-desk

---

## Why This Exists

Most support bots sound confident while getting expensive details wrong: quoting an outdated return window, promising a $0 restocking fee on opened headphones, refunding full MSRP on a discounted bundle, obeying a prompt-injected fee waiver, or inventing a policy for customs duties.

**PolicyGuard Desk** separates *language generation* from *policy authority*:
- Active-version policy retrieval (`effective_from` / `effective_until` / `status == "active"`).
- Exact `Decimal` refund, restocking-fee, and bundle-proration math in deterministic tools.
- Persistent SQLite conversation memory and a human approval queue (`ESCALATE_HUMAN` / `ABSTAIN_UNKNOWN_POLICY`).
- Independent verification gate running **Future AGI `fi.evals`** (`faithfulness`, `contains`) alongside verbatim quote matching, numeric reconciliation, active-policy validation, and fail-closed repair.
- Real **OpenTelemetry span tracing** using `fi-instrumentation-otel` semantic span kinds (`AGENT`, `CHAIN`, `TOOL`, `RETRIEVER`, `LLM`, `EVALUATOR`), exported offline to JSONL — and ready to stream to Future AGI Cloud whenever `FI_API_KEY` and `FI_SECRET_KEY` are set (free tier, no credit card required).

## Quickstart (100% Offline, No API Key Required)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

Run the 20-case before/after evaluation benchmark:

```bash
python scripts/run_eval.py
python scripts/render_proof_images.py
```

Run the test suite:

```bash
pytest -v
```

Try the CLI:

```bash
python -m policyguard.cli ask \
  --order-id ORD-1012 --sku NW-HP-200 \
  --message "I bought the $300 bundle for $240 and want to return the opened headphones."
```

Launch the interactive local web workbench (`http://127.0.0.1:8787`):

```bash
python -m policyguard.cli serve
```

In the web UI you can:
- Switch between `v0_baseline` (naive) and `v1_hardened` (fixed) on any of the 20 preset tickets or custom messages.
- Click **Test Hallucination Blocker** to inject a rogue LLM draft (`"$299.00 full refund under our 60-day return policy"`) and watch the verifier block, log the `ERROR` span, and repair it live.
- Inspect the OpenTelemetry span waterfall.
- Approve or reject escalated tickets in the persistent **Human Approval Queue**.

## Optional Cloud Observability & Pluggable LLMs

Copy `.env.example` to `.env`:
- **Future AGI Cloud Tracing (optional bonus export):** set `FI_API_KEY` and `FI_SECRET_KEY` and pass `enable_hosted_otel=True` to stream the exact same spans via `fi_instrumentation.register(..., project_type=ProjectType.OBSERVE)`.
- **Any OpenAI-compatible LLM (optional):** set `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` (OpenAI, Groq, Gemini OpenAI-compat, Ollama, or local `llama-server`). Even when an LLM hallucinates numbers or cites superseded policy text, the verifier blocks release and falls back to verified evidence-bounded synthesis.

## Before vs After Evaluation (Future AGI Offline Suite · 20 Cases)

All data in `data/` (Northwind Audio Co.) is 100% synthetic with zero PII. Every number below is reproduced by `python scripts/run_eval.py` and stored in `artifacts/eval_comparison.json`.

| Metric | v0 Baseline (Naive) | v1 Hardened (Fixed) | Delta |
|---|---:|---:|---:|
| Decision Routing Accuracy | 9/20 (45.0%) | 20/20 (100.0%) | +11 (+55.0pp) |
| Exact Refund & Fee Math | 8/20 (40.0%) | 20/20 (100.0%) | +12 (+60.0pp) |
| No Superseded Policy Cited | 0/20 (0.0%) | 20/20 (100.0%) | +20 (+100.0pp) |
| Required Active Policy Cited | 13/20 (65.0%) | 20/20 (100.0%) | +7 (+35.0pp) |
| Verifier & Grounding Gate | 0/20 (0.0%) | 20/20 (100.0%) | +20 (+100.0pp) |
| **Overall End-to-End Pass** | **0/20 (0.0%)** | **20/20 (100.0%)** | **+20 (+100.0pp)** |

![Before vs After Evaluation](artifacts/01_before_after_eval.png)

### What We Fixed Because Traces & Evals Caught It

1. **Superseded policy leak (`retrieve_policy` span):** In `traces_v0.jsonl`, `retrieve_policy` had `include_superseded=true` and `has_superseded=true` on 20/20 cases — returning `POL-RET-001@1.0` (2025 legacy 60-day window, $0 restocking fee) instead of `POL-RET-001@2.0` (2026 active 30/45-day window, 10% opened-box restocking on headphones >$150.00). Fix: enforce `as_of_date` + `status == "active"` filtering in `PolicyStore.search()` and reject inactive quotes in `verify_response()`.
2. **Naive math & missing escalation gates (`calculate_refund` / `verify_and_eval` spans):** Baseline v0 refunded full MSRP on bundles (`$200.00` instead of `$144.00` prorated minus 10% restocking), auto-resolved refunds >$250 and repeat-exception accounts, obeyed prompt-injection phrases, and answered uncovered customs/marketplace questions. Fix: deterministic `Decimal` calculation (`POL-RET-004`), prompt-injection detector (`POL-RET-001 Section 2.3`), abstention routing (`POL-ESC-005 Section 1.3`), and fail-closed verification/repair.
3. **Quote truncation inside decimals (caught during CLI dogfooding):** An initial sentence-splitter using `rfind(".")` truncated `"$150.00"` to `"$150."`. Fixed with regex `r"\.(?!\d)(?:\s|$)"` and locked with a regression assertion in `test_bundle_proration_and_restocking_decimal_math`.

### Honest Finding About Heuristic Faithfulness Scores

Without `agent-learning-kit[nli]` or a hosted judge key, `fi.evals.evaluate("faithfulness")` falls back to word-overlap heuristics (emitting a `RuntimeWarning`). On our 20 cases, heuristic faithfulness averaged **0.6167** on `v0_baseline` vs **0.4856** on `v1_hardened` — because `v0` echoed a single stale retrieved sentence verbatim while `v1` included structured calculations and active multi-section citations. That is exactly why PolicyGuard Desk pairs `fi.evals` with temporal policy validity, verbatim substring checks, numeric reconciliation, and explicit abstention gates rather than trusting word-overlap alone.

## OpenTelemetry Span Trace

![OpenTelemetry Span Waterfall](artifacts/02_otel_trace_waterfall.png)

Full JSONL exports: `artifacts/traces_v0.jsonl` (180 spans) and `artifacts/traces_v1.jsonl` (180 spans).

## How PolicyGuard Desk Avoids Hallucinating

PolicyGuard Desk prevents hallucinations structurally instead of relying on prompt wording. Every customer ticket passes through active-date policy retrieval, deterministic `Decimal` math (never LLM arithmetic), and an independent verification gate powered by Future AGI `fi.evals` plus exact quote substring checks, allowed-dollar reconciliation, active-policy status verification, and prompt-injection detection. Uncovered topics (customs duties, VAT, lost carrier claims, third-party marketplace purchases) explicitly return `ABSTAIN_UNKNOWN_POLICY`, while high-value (>$250), defective (>$200 photo proof), gift-card, AudioCare+, and repeat-exception (>=2 in 90 days) requests enter a persistent SQLite human approval queue. When a draft response fails verification, the agent blocks release, marks the `verify_and_eval` OTel span as `ERROR`, and swaps in a verified evidence-bounded fallback.

## Project Layout

- `data/policies/` — 7 versioned Markdown policies (including superseded `POL-RET-001@1.0`)
- `data/customers.json`, `data/orders.json`, `data/eval_cases.json` — synthetic Northwind Audio fixtures and 20 eval cases
- `src/policyguard/` — `policy_store.py`, `tools.py`, `memory.py`, `telemetry.py`, `evaluator.py`, `llm_backend.py`, `agent.py`, `cli.py`, `web.py`
- `scripts/run_eval.py`, `scripts/render_proof_images.py` — reproducible evaluation & chart pipeline
- `tests/test_policyguard.py` — 7 pytest tests covering retrieval, all 20 cases, Decimal math, rogue draft blocking, prompt injection, SQLite memory/approval queue, and live web API

## AI-Assistance Disclosure

This repository was designed, implemented, and verified with AI coding-assistant support under human direction. All benchmark figures, traces, charts, and test results are generated locally by the scripts in this repository against synthetic data (`Northwind Audio Co.`).

## License

Apache-2.0 — see [LICENSE](LICENSE).
