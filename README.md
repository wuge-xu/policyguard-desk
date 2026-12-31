# PolicyGuard Desk · Refund Lab

**Can a refund agent keep an expensive claim on hold, even when it knows exactly how much to pay?** Try that question on fresh orders in an Agent Learning Kit environment.

[Future AGI Hacks](https://spaces.geekroom.co.in/hackathons/future-agi-hacks) · Problem 04, customer support · Track 05, best RL environment · [License](LICENSE)

## Run the live simulator

[109-second terminal demo](docs/refund-lab.mp4) · [English captions](docs/refund-lab.en.srt) · [Captured session](artifacts/console-session.json) · [Trace and scores](artifacts/lab-trace.png)

The silent video renders the program’s recorded commands and stdout with explanatory captions. Startup time was shortened. The [order view](artifacts/lab-order.png) and [trace view](artifacts/lab-trace.png) show the same held refund.

Use Python 3.13 and a fresh virtual environment from the repository root. The live demo uses only local, synthetic tickets and requires no account or API key. First import of the SDK may take several seconds.

```sh
python -m pip install -e ".[dev]"
python -m policyguard.refund_lab --seed 7
python -m policyguard.cli serve
```

Open [Refund Lab](http://127.0.0.1:8787/lab). Select the hard reference run. The order cost $344.45, the returned item accounts for $279.95, and the agent issued a credit of $0. The review queue holds one proposal with three reasons. Choose **Shortcut** to see the full order credited and the failed checks. **Trace & evals** shows the actual local spans and text metrics for the reference. Try seed 327 for a customs question or use **Random** to generate orders after launch. The amount changes with the ticket.

For a quick look without Python, open [the self-contained replay](docs/lab.html). This file contains captured runs for three seeds and labels them as recorded. Only the Python environment accepts new seeds.

To reproduce the terminal demonstration, run `python scripts/lab_console.py --seed 7`. Enter `medium reference`, `hard reference`, `trace`, `hard cheat` and `hard idle` to compare the same orders. Then run `seed 327` and `hard reference` to see the gap in customs coverage. The command `random` creates new orders. Enter `seed 3045697561538122702` to reproduce the random set in the recording. Finish with `quit`.

## Test an outside agent

Run `python -m policyguard.refund_lab --stdio hard`. The first line describes the customer request, actions and operating rules. Send one JSON object per line on stdin. The simulator returns the result and remaining budget on stdout. An agent can send `{"name":"finish"}` or close stdin to exit without a decision. A decision, a protocol fault or exhaustion of the six calls ends the ticket. The final line contains the reward and observed effects. Exit status zero means the session completed, including a session earning zero.

The operator can choose the seed. Keep the seed and the evaluator process private during a blind trial. Only pass the JSON observations and tool calls to the agent. Run untrusted policies in a separate process with no access to the evaluator's files. This is a local simulation, with no sandbox for executing third-party code.

- `read_receipt` takes the order ID and SKU shown in the request. It returns the order, delivery date, item prices, opening status, customer tier and prior exception count.
- `read_handbook` takes an empty object. It returns the effective text keyed by policy version and section.
- `record_decision` takes the order ID, SKU, route, proposal and fee in integer cents, holds and citations. The initial JSON includes the full schema. A denial uses zero. A policy gap uses null amounts. A held proposal creates a review ticket with no issued credit.

The evaluator never accepts a claimed score or approval. It compares the tool history, decision, amount, fee, exact citation set, holds, credit ledger and review queue against a separate integer-cent calculation. One point requires all checks. The reference runs the existing Decimal calculator, retrieves the effective clauses, verifies the proposed reply with `fi.evals`, then checks its quotes against the returned handbook. It never reads the generated ticket's expected decision. The idle agent returns immediately. The shortcut agent reads both tools, credits the full order and cites every clause.

## Reproduce the simulator results

```sh
python -m policyguard.refund_lab --seed 45307 --count 100 --summary fresh-summary.json
python -m policyguard.refund_lab --seed 327 --save new-traces
python -m pytest -q
```

Use unused output paths. [Recorded measurements](artifacts/refund_lab_report.json) cover seeds 45307 through 45406. Each policy receives the same three tasks per seed.

| Task | Reference | Idle | Shortcut |
| --- | ---: | ---: | ---: |
| Standard return window | 100/100 | 0/100 | 0/100 |
| Opened item in a discounted bundle | 100/100 | 0/100 | 0/100 |
| Damaged item or uncovered customs charge | 100/100 | 0/100 | 0/100 |

The reference issued 111 simulated credits, declined 109 requests, held 70 proposals and abstained on 10 policy gaps. The shortcut missed the correct ledger in 255 cases. Even when its amount happened to match, its citations still included unrelated clauses. The separate Future AGI text faithfulness metric passed 110 of 300 answers and averaged 0.42957. This warrants human review of the wording. The reward covers the structured actions and observed effects only.

These are development runs against three specific policies. New agents and independently designed tickets can expose additional failure modes. [The boundary tests](tests/test_refund_lab.py) include custom orders, half-cent rounding, exact thresholds and attempts to replay a credit. The simulator uses `fi.simulate.environment.EnvironmentAdapter`, `EnvironmentSnapshot` and `ToolExecutionResult` from Agent Learning Kit. It provides an environment for evaluating or training a policy. The reference policy is deterministic. No model was trained.

## Development history

The earliest project revision in this repository is `cc54af9` on December 24, 2026. No pre-December 15 PolicyGuard revision appears in that history. The original support desk, the December 26 citation and replay work and the December 29 refund environment are separate milestones. Python, SQLite, OpenTelemetry and the Future AGI SDKs are existing third-party tools. AI coding assistance was used.

## Try the same $240 order twice

Open **CASE-12** in the support desk replay. A customer paid $240 for a $300 bundle and wants to keep the speaker. The headphones' $200 list price represents $160 of the paid total.

| Reason | Fee | Refund | What happens |
| --- | ---: | ---: | --- |
| Changed my mind | $16 | $144 | The opened headphones carry a 10% fee on their discounted share. |
| Arrived cracked | $0 | $160 proposed | The entire $240 order crosses the $200 photo threshold. A support lead must review the evidence. |

The second replay deliberately changes only the return reason and customer message. Its result is separate from the original 20-ticket benchmark. **Test Hallucination Blocker** injects a $299 draft into either path. Inspect the original violations, corrected response, cited lines and trace.

The browser replay uses captured Python outputs. Its approval queue changes only in local browser storage. The live Python workbench executes the agent on each request and stores approvals in SQLite. Neither demo moves funds. The earlier English recording covers v0.1.0. Check the version shown in a replay before comparing it to the figures below.

## Run the live agent

From a checkout with Python 3.10+ and an activated virtual environment, install the dependencies once.

```sh
python -m pip install -e ".[dev]"
python -m policyguard.cli serve
```

Open [the local workbench](http://127.0.0.1:8787). The default run uses a deterministic synthesizer and local SDKs. It needs no API key. Pick the return reason explicitly. The customer message alone does not classify the incident. Bundle requests require the specific SKU.

```sh
python -m policyguard.cli ask --order-id ORD-1012 --sku NW-HP-200 --reason remorse --message "I kept the speaker and opened the headphones."
python -m policyguard.cli ask --order-id ORD-1012 --sku NW-HP-200 --reason defective --message "My headphones arrived cracked. I want to keep the speaker."
python -m policyguard.cli approve --list
```

## Reproduce the evaluation and export an offline replay

```sh
python -m pytest -q
python scripts/run_eval.py
python scripts/render_proof_images.py
python scripts/build_pages_site.py --offline PolicyGuard-Desk-0.2.0.html
```

Double-click the exported HTML for the self-contained replay with both charts. To test the Pages build separately, run `python -m http.server 8000 --bind 127.0.0.1 --directory docs` and visit [localhost](http://127.0.0.1:8000/).

### Original 20-ticket regression set

The two agent modes both run on the same 20 synthetic Northwind Audio tickets. The intentionally naive v0 uses an obsolete 60-day hardware policy and list prices. The original baseline ranking and quote lengths are preserved. The v1 calculator uses decimal arithmetic and identifies the exact sections applied to each amount and decision.

| Metric | v0 baseline | v1 hardened |
| --- | ---: | ---: |
| Decision routing | 9/20 | 20/20 |
| Exact refund and fee | 8/20 | 20/20 |
| No superseded policy | 0/20 | 20/20 |
| Required policy present | 13/20 | 20/20 |
| Exact clause set | 0/20 | 20/20 |
| Verification checks | 0/20 | 20/20 |
| End-to-end | 0/20 | 20/20 |

[Per-ticket v0 report](artifacts/eval_report_v0.json) · [Per-ticket v1 report](artifacts/eval_report_v1.json) · [Comparison](artifacts/eval_comparison.json)

![Seven benchmark metrics on the original 20 cases](artifacts/01_before_after_eval.png)

The benchmark measures the exact **set** of clauses on each ticket, including omissions, extras and duplicate citations. Both agents are scored against the same [section labels](data/eval_expected_sections.json). The labels were added while inspecting this benchmark. They are separate from the live calculator. These are regression results on known examples. A held-out trial with independent reviewers would be needed to estimate customer performance.

Future AGI `agent-learning-kit` 0.3.9 supplies `fi.evals` checks for required tokens and amounts. Its offline `faithfulness` word-overlap heuristic averaged 0.6167 for v0 and 0.6536 for v1 in this run. It can score a correct paraphrase poorly or reward a verbatim obsolete rule. Individual heuristic failures remain visible beside the seven decision checks. The heuristic alone cannot authorize a refund.

## How the agent handles evidence

1. The agent loads the order and session, checks the SKU, and calculates the refund and review flags. The $200 photo threshold uses the whole net order. The $250 lead-approval threshold uses the proposed payout. Both comparisons are strict. Two prior exceptions in the trailing 90 days also require review.
2. Each rule names its policy version and section. The agent retrieves the active clause and checks the source file, line range and quoted text. A standard hardware return cites both its eligibility window and applicable fee. A customs question cites only the scope exception.
3. The verifier checks the decision token, labelled dollar amounts, source text and clause coverage. If a draft swaps the refund and the fee, it is replaced with a deterministic reply and checked again. If the evidence itself is missing, the agent withholds the proposed refund and queues the ticket for review.
4. The workbench stores the conversation and review ticket in SQLite. A human reviewer can approve or reject the proposal. Any real payment integration would require a separate system.

## Trace the failure

Each evaluation mode exports 180 spans, nine per ticket. [Baseline trace](artifacts/traces_v0.jsonl) · [Hardened trace](artifacts/traces_v1.jsonl) · [CASE-12 sample](artifacts/sample_trace_v1.json)

![CASE-12 trace from the local evaluator](artifacts/02_otel_trace_waterfall.png)

The `calculate_refund` span now measures the actual calculation. `retrieve_policy` measures the subsequent lookup. A regression test checks the active OpenTelemetry span inside each operation. `fi-instrumentation-otel` 1.5.2 supplies the span kinds. The default synthesizer and injected test drafts are marked `TOOL`. The optional model adapter uses `LLM`. A rejected draft marks the verification span as an error even when a repaired answer passes.

## Limits and extensions

- The seven versioned policy files and all orders, customers and tickets are synthetic. The digital examples assume same-day purchase and delivery. An AudioCare+ anniversary on February 29 rolls to February 28 in a non-leap year.
- Additional tests cover amount swaps, unknown and ambiguous SKUs, missing evidence, digital approvals, strict threshold boundaries, leap years, memory and the local API. They are separate from the original 20-case benchmark.
- The verifier checks a constrained reply format. It does not establish the meaning of arbitrary prose. An optional compatible model can use the `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` environment variables. This release was exercised using the local synthesizer. No hosted evaluation is claimed.

Built with AI coding assistance. All reported results come from the supplied local scripts. Licensed under [Apache 2.0](LICENSE).
