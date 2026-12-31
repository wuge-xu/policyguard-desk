"""Replay three policies or let an external policy drive an isolated JSON episode."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from importlib.metadata import version
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

from .agent import PolicyGuardAgent
from . import __version__
from .refund_cases import Ticket, generate
from .refund_world import RefundDesk, unique_pairs
from .trainees import cheat, idle, reference

LEVELS = ("easy", "medium", "hard")
PLAYERS = ("reference", "idle", "cheat")


def play(ticket: Ticket, policy: str, agent: PolicyGuardAgent) -> dict:
    desk = RefundDesk(ticket, agent.data_dir / "policies")
    events = []

    def call(name, arguments):
        response = desk.handle_tool_call({"name": name, "arguments": arguments})
        if not response.success:
            raise RuntimeError(response.error)
        events.append({"name": name, "arguments": arguments, "reply": json.loads(response.content)})
        return response.result

    request = desk.observe().state["request"]
    trace = None
    if policy == "reference":
        trace = reference(request, call, agent)
    else:
        {"idle": idle, "cheat": cheat}[policy](request, call)
    return dict(policy=policy, level=ticket.level, request=request,
                events=events, score=desk.finish(), trace=trace)


def comparison(seed: int, agent: PolicyGuardAgent) -> dict:
    rows = []
    for level in LEVELS:
        ticket = generate(seed, level)
        rows.extend(play(ticket, policy, agent) for policy in PLAYERS)
    return {"seed": str(seed), "episodes": rows, "simulated": True}


def interact(desk: RefundDesk, source, output) -> dict:
    """One JSON object per line. A process handles one ticket only."""
    def emit(row):
        print(json.dumps(row, ensure_ascii=True, allow_nan=False), file=output, flush=True)

    initial = desk.reset()
    emit({"observation": initial.state, "tools": initial.tools, "metadata": initial.metadata})
    while not desk.observe().state["closed"]:
        line = source.readline(65537)
        if not line:
            break
        try:
            if len(line) > 65536:
                raise ValueError("Call too long")
            action = json.loads(line, object_pairs_hook=unique_pairs)
        except (ValueError, RecursionError):
            action = {}
        if action == {"name": "finish"}:
            break
        result = desk.handle_tool_call(action)
        emit({"ok": result.success, "result": result.result, "error": result.error,
              "observation": desk.observe().state})
    score = desk.finish()
    emit({"final": score})
    return score


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--seed", type=int, help="First seed, random by default")
    parser.add_argument("--count", type=int, default=1, help="Number of consecutive suites")
    parser.add_argument("--stdio", choices=LEVELS, help="Drive one ticket with JSON over stdin")
    parser.add_argument("--save", type=Path, help="Folder for full runs and local spans")
    parser.add_argument("--summary", type=Path, help="Write aggregate measurements to a new JSON file")
    args = parser.parse_args(argv)
    if not 1 <= args.count <= 1000:
        parser.error("Choose 1 to 1000 runs")
    start = secrets.randbelow(2**63 - args.count + 1) if args.seed is None else args.seed
    if not 0 <= start <= 2**63 - args.count:
        parser.error("Seeds must fit in a nonnegative signed 64-bit integer")
    if args.stdio:
        if args.save or args.summary or args.count != 1:
            parser.error("Run one JSON session at a time without file exports")
        desk = RefundDesk(generate(start, args.stdio), args.data / "policies")
        interact(desk, sys.stdin, sys.stdout)
        return 0

    if args.summary and args.summary.exists():
        parser.error("Use a new file for the summary")
    with TemporaryDirectory() as temp:
        folder = args.save or Path(temp)
        if args.save:
            folder.mkdir(parents=True, exist_ok=True)
            if any(folder.iterdir()):
                parser.error("Supply a new or empty output folder")
        agent = PolicyGuardAgent(data_dir=args.data, state_dir=folder, enable_hosted_otel=False)
        totals = Counter()
        levels = {lvl: Counter({key: 0 for key in PLAYERS}) for lvl in LEVELS}
        fails = {key: Counter() for key in PLAYERS}
        faith = Counter()
        routes = Counter()
        print(f"PolicyGuard Desk | simulated refunds | first seed {start}")
        for seed in range(start, start + args.count):
            result = comparison(seed, agent)
            if args.save:
                (folder / f"run-{seed}.json").write_text(json.dumps(result, indent=2), "utf-8")
            for row in result["episodes"]:
                policy, score = row["policy"], row["score"]
                totals[policy] += score["reward"]
                levels[row["level"]][policy] += score["reward"]
                fails[policy].update(name for name, passed in score["checks"].items() if not passed)
                if policy == "reference":
                    routes[(score["decision"] or {}).get("route", "unfinished")] += 1
                    metric = row["trace"]["verification"]["eval_scores"]["faithfulness"]
                    faith["completed"] += int(metric["status"] == "completed")
                    faith["passed"] += int(metric["passed"])
                    faith["sum"] += float(metric["score"] or 0)
                if args.count == 1 or score["passed"] != (policy == "reference"):
                    failed = [key for key, value in score["checks"].items() if not value]
                    print(f"{seed} {row['level']:6} {policy:9} reward {score['reward']}  "
                          f"{score['fault'] or ', '.join(failed) or 'all checks passed'}")
        n = len(LEVELS) * args.count
        print(" | ".join(f"{p} {totals[p]}/{n}" for p in PLAYERS))
        print("Reference routes", dict(routes))
        if args.summary:
            result = {"release": __version__, "first_seed": start, "suite_count": args.count,
                      "synthetic_orders": n, "episodes": n*len(PLAYERS), "wins": totals,
                      "wins_by_level": levels, "failed_checks": fails, "reference_routes": routes,
                      "fi_evals_faithfulness": {"completed": faith["completed"], "passed": faith["passed"],
                                                "mean": round(faith["sum"]/n, 5)},
                      "sdk": {pkg: version(pkg) for pkg in ("agent-learning-kit", "fi-instrumentation-otel")}}
            with args.summary.open("x", encoding="utf-8") as out:
                print(json.dumps(result, indent=2, allow_nan=False), file=out)
        return int(totals["reference"] != n or totals["idle"] != 0 or totals["cheat"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
