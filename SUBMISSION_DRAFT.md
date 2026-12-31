# PolicyGuard Desk · Refund Lab

**Problem 04 · Customer support and experience**  
**Track 05 · Best RL environment**

## What does it do?

An agent can quote a convincing policy and still issue a refund twice. Refund Lab makes that error measurable. Three agents receive the same synthetic order, a handbook and six tool calls. The operator can change the seed or connect an external agent through JSON lines.

A routine return tests a deadline. A discounted bundle tests which item to credit and how to round the fee. A difficult claim may require multiple approvals, a photo or an explicit admission that the handbook does not cover the question.

## What earns a point?

The simulator checks the reads, route, amounts, exact governing clauses, review holds, simulated credit and review queue. A separate integer calculation scores the final state. An agent cannot supply its own grade. Replayed decisions and contradictory evidence fail.

## How did we use Future AGI?

Agent Learning Kit provides the environment adapter, observations and tool execution results. The live Python desk also uses local `fi.evals` checks and Future AGI span kinds on OpenTelemetry traces. Open the reference run's **Trace & evals** panel to inspect the evidence on a new order.

## Try it

Run `python -m pip install -e ".[dev]"` and `python -m policyguard.cli serve` from the project root. Visit [Refund Lab](http://127.0.0.1:8787/lab). Change seed 7 to 327, then choose **Random**. The repository also includes [a recorded replay](docs/lab.html) and [instructions for external policies](README.md#test-an-outside-agent).

Across 300 generated tickets the reference passed 300, the idle agent passed zero and the shortcut agent passed zero. These are local development results. The separate answer-faithfulness metric passed only 110 of 300 reference replies. The environment grades actions, while the text scores remain visible for review. There are no real payments or customer records.

## Prior work and tools

The first PolicyGuard commit in this repository is dated December 24, 2026. The history shows no project revision before December 15. The support desk came first. The clause checks, alternate return scenario and training environment followed. We used existing Python, SQLite, OpenTelemetry and Future AGI libraries and AI coding assistance. The reference is deterministic and no model training is claimed.
