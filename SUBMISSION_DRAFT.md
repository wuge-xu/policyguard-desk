# Submission Draft — Geek Room × Future AGI Hacks

- **Event:** Future AGI Hacks (https://spaces.geekroom.co.in/hackathons/future-agi-hacks)
- **Prize Pool:** $5,000 USD (free, global, solo eligible)
- **Registration Deadline:** 2026-12-31 23:59 IST
- **Submission Deadline:** 2027-01-07 23:59 IST
- **Track:** Track 04 — Customer Support and Experience
- **Project Name:** PolicyGuard Desk
- **Repository (Public, Apache-2.0):** https://github.com/wuge-xu/policyguard-desk
- **Live Interactive Demo (GitHub Pages):** https://wuge-xu.github.io/policyguard-desk/
- **CI Workflow:** https://github.com/wuge-xu/policyguard-desk/actions/workflows/ci.yml
- **License:** Apache-2.0
- **Local Verification Status:** Complete (`pytest` 7/7 pass, eval 0/20 → 20/20 end-to-end, 180+180 OTel spans exported, web UI smoke tested, zero secrets/PII, public GitHub repo + CI + GitHub Pages + narrated English demo video). Optional: Future AGI Cloud free-tier trace screenshot before Jan 7, 2027.

---

## One-Line Pitch

An evidence-gated returns, refunds & warranty support agent that refuses to hallucinate — traced with `fi-instrumentation-otel` and evaluated offline with `agent-learning-kit` (`fi.evals`).

## Problem

Customer support agents frequently lose real money and user trust by quoting superseded policies, miscalculating prorated bundle refunds or restocking fees, failing to escalate high-value or repeat-exception claims, complying with prompt-injection fee waivers, or fabricating answers for uncovered topics like international customs duties.

## Solution

**PolicyGuard Desk** runs a multi-step agent pipeline (`plan_request` → `load_session_memory` → `lookup_order_and_customer` → `retrieve_policy` → `calculate_refund` → `synthesize_draft` → `verify_and_eval` → `route_and_persist`):

1. **Temporal Policy Retrieval (`PolicyStore`):** BM25 search filtered strictly by `as_of_date` and `status == "active"`, returning exact line-numbered policy citations.
2. **Deterministic Financial Tools (`SupportDataTools`):** Exact `Decimal` proration (`POL-RET-004`), 10% opened-box headphone restocking (`POL-RET-001@2.0`), defective photo-verification gates (`POL-RET-002`), digital license redemption rules (`POL-RET-003`), and AudioCare+ deductible handling (`POL-WAR-006`).
3. **Human Approval Queue & Persistent Memory (`SessionMemory`):** SQLite-backed conversation continuity plus approval tickets for >$250 refunds, >=2 prior 90-day exceptions, defective claims >$200, gift cards, AudioCare+, and out-of-scope policy gaps.
4. **Independent Verification Gate (`evaluator.py`):** Calls Future AGI `fi.evals` (`faithfulness`, `contains`) offline plus verbatim quote checks, allowed-dollar reconciliation, active-policy status validation, and fail-closed repair.
5. **Pluggable LLM Backend (`llm_backend.py`):** Zero-key deterministic synthesizer by default; optional `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` for any OpenAI-compatible provider (OpenAI, Groq, Gemini, Ollama, `llama-server`).
6. **Live Workbench (`web.py`):** Local browser UI (`http://127.0.0.1:8787`) featuring ticket simulation, a one-click **Test Hallucination Blocker** demo, an interactive OpenTelemetry span waterfall, a human approval queue, and the before/after eval table.

## How Our Agent Avoids Hallucinating (Required Paragraph)

PolicyGuard Desk prevents hallucinations structurally rather than relying on prompt wording. Every ticket passes through date-filtered active policy retrieval, deterministic `Decimal` arithmetic (never LLM mental math), and an independent verification gate powered by Future AGI `fi.evals` combined with verbatim source-quote matching, allowed-dollar reconciliation, active-policy enforcement, and prompt-injection detection. Topics outside documented coverage (customs duties, VAT, lost carrier claims, third-party marketplace purchases) explicitly return `ABSTAIN_UNKNOWN_POLICY`, while high-value (>$250), defective (>$200 photo verification), gift-card, AudioCare+, and repeat-exception (>=2 in 90 days) cases enter a persistent SQLite human approval queue. When a draft response fails verification—such as a hallucinated "$299.00 refund under our 60-day return policy"—the agent blocks release, marks the `verify_and_eval` OpenTelemetry span as `ERROR`, and replaces it with a verified policy-bounded response.

## Bonus: Future AGI Tracing & Evals During Build

- **SDKs used:** `agent-learning-kit==0.3.9` (`fi.evals`, `agent-learn doctor` passed with 0 missing modules) and `fi-instrumentation-otel==1.5.2` (OpenTelemetry `TracerProvider` + `FiSpanKindValues`).
- **Full trace artifacts:** `artifacts/traces_v0.jsonl` (180 spans), `artifacts/traces_v1.jsonl` (180 spans), `artifacts/sample_trace_v1.json`, and `artifacts/02_otel_trace_waterfall.png`.
- **20-case eval delta (`artifacts/eval_comparison.json`, `artifacts/01_before_after_eval.png`):**
  - Decision Routing Accuracy: `9/20 (45.0%)` → `20/20 (100.0%)`
  - Exact Refund & Fee Math: `8/20 (40.0%)` → `20/20 (100.0%)`
  - No Superseded Policy Cited: `0/20 (0.0%)` → `20/20 (100.0%)`
  - Required Active Policy Cited: `13/20 (65.0%)` → `20/20 (100.0%)`
  - Verifier & Grounding Gate: `0/20 (0.0%)` → `20/20 (100.0%)`
  - Overall End-to-End Pass: `0/20 (0.0%)` → `20/20 (100.0%)`
- **What we fixed because traces & evals caught it:**
  1. `retrieve_policy` span revealed `include_superseded=true` pulling legacy `POL-RET-001@1.0` (60-day window / $0 fee) on 20/20 cases → fixed with active-date filtering and verifier rejection.
  2. `calculate_refund` and `verify_and_eval` caught MSRP bundle over-refunds, missed escalation thresholds, prompt-injection compliance, and hallucinated answers on uncovered customs/marketplace topics → fixed with `Decimal` proration, injection detection, abstention routing, and fail-closed repair.
  3. CLI inspection caught quote truncation inside `"$150.00"` (`rfind(".")`) → fixed with regex `r"\.(?!\d)(?:\s|$)"` and covered by regression test.
  4. Honest SDK note: offline word-overlap `faithfulness` heuristic averaged `0.6167` (v0) vs `0.4856` (v1) because v0 echoed a single stale retrieved sentence verbatim; pairing `fi.evals` with deterministic policy/numeric/abstention checks closes that blind spot.

## Tech Stack

- Python 3.10+ (tested on Python 3.13.17, Windows)
- `agent-learning-kit>=0.3.9` (Future AGI consolidated offline SDK)
- `fi-instrumentation-otel>=1.5.2` (OpenTelemetry tracing with Future AGI semantic span kinds)
- SQLite (stdlib) for session memory & human approval queue
- `http.server` (stdlib) zero-dependency live workbench UI
- `pytest`, `matplotlib`, `pillow` (dev/verification)

## 2–3 Minute Demo Script (For Final Recording Before Jan 7, 2027)

1. **(0:00–0:25)** Problem & architecture: introduce Northwind Audio support pitfalls and the separation between synthesis and policy verification.
2. **(0:25–0:55)** Live failure on `v0_baseline`: run `CASE-04` (day 44 standard return) and `CASE-12` (partial bundle return) in the web UI — show `POL-RET-001@1.0 (SUPERSEDED)` and wrong MSRP refund.
3. **(0:55–1:30)** Live success on `v1_hardened`: re-run `CASE-12` ($144.00 refund, $16.00 fee, `POL-RET-001@2.0` + `POL-RET-004@1.0` verbatim quotes) and scroll through the 9-span OpenTelemetry waterfall.
4. **(1:30–2:00)** Hallucination Blocker & Prompt Injection: click **Test Hallucination Blocker**, show the blocked `$299.00` violation banner and repaired output, then run `CASE-15` (prompt injection) and `CASE-16` (customs VAT abstention).
5. **(2:00–2:30)** Human Approval Queue & Future AGI Eval Tab: approve an escalated ticket (`CASE-13`, $288.00 > $250 limit) and show the **Before vs After Eval** table (`0/20 → 20/20`).
6. **(2:30–2:50)** Honest note on heuristic faithfulness vs structural gates + optional `FI_API_KEY` cloud export.

## AI-Assistance Disclosure

Built and tested with AI coding-assistant support under human direction; all data (`Northwind Audio Co.`) is 100% synthetic and all metrics/traces are locally reproducible via `python scripts/run_eval.py`.
