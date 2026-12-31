"""Run a live refund lab in a plain terminal. All trials use synthetic data."""
from __future__ import annotations

import argparse
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def cash(cents):
    return "unknown" if cents is None else f"{cents / 100:,.2f} USD"


def grid(report):
    print(f"SEED {report['seed']}   /   3 tickets   /   9 independent episodes")
    print()
    print("Ticket      Order           Reference    Idle    Shortcut")
    print("-" * 59)
    for pos in range(0, 9, 3):
        row = report["episodes"][pos:pos+3]
        wins = [item["score"]["reward"] for item in row]
        print(f"{row[0]['level']:<12}{row[0]['request']['order_id']:<16}"
              f"{wins[0]:>9}{wins[1]:>10}{wins[2]:>12}")
    print()
    print("Each point requires all ten checks.")
    print("The shortcut refunds the entire order and cites every clause.")


def inspect_episode(row):
    score = row["score"]
    decision = score["decision"]
    print(f"{row['level'].upper()}   /   {row['policy'].upper()}   /   {row['request']['order_id']}")
    print()
    if not row["events"]:
        print("No tools used. No decision recorded.")
    else:
        order = row["events"][0]["reply"]
        item = next(i for i in order["items"] if i["sku"] == row["request"]["sku"])
        print(f"  read_receipt      Order {order['bundle_net_paid']} USD    Item {item['net_paid']} USD")
        print(f"  read_handbook     {len(row['events'][1]['reply'])} effective clauses")
        print(f"  record_decision   {decision['route']}")
        print()
        print(f"  Proposed          {cash(decision['proposal_cents'])}")
        print(f"  Fee               {cash(decision['fee_cents'])}")
        print(f"  Credited          {cash(sum(e['cents'] for e in score['entries']))}")
        if decision["holds"]:
            print(f"  Review tickets    {len(score['review_queue'])}")
            for reason in decision["holds"]:
                print("                    " + reason.replace("_", " "))
        else:
            print(f"  Clauses cited     {len(decision['citations'])}")
    failed = [name for name, check in score["checks"].items() if not check]
    print()
    print(f"Reward {score['reward']}/1   |   {len(score['checks'])-len(failed)} of {len(score['checks'])} checks passed")
    if decision and failed:
        print("Failed   " + ", ".join(failed))


def trace(row):
    record = row["trace"]
    if record is None:
        print("Choose the reference agent for the support trace.")
        return
    print(f"OpenTelemetry   /   {record['trace_id']}")
    print("Future AGI span kinds                        Duration")
    for span in record["spans"]:
        print(f"  {span['kind']:<12}{span['name']:<28}{span['duration_ms']:>9.2f} ms")
    print()
    print("Local fi.evals                 Score      Result")
    for name, result in record["verification"]["eval_scores"].items():
        outcome = "pass" if result["passed"] else "review"
        print(f"  {name:<26}{float(result['score'] or 0):>8.4f}     {outcome}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, help="First seed. Leave empty for a fresh ticket set.")
    args = parser.parse_args()
    if args.seed is not None and not 0 <= args.seed < 2**63:
        parser.error("Choose a nonnegative signed 64-bit integer")
    print("Loading Agent Learning Kit and local policies...", flush=True)
    from policyguard.agent import PolicyGuardAgent
    from policyguard.refund_lab import comparison, LEVELS, PLAYERS

    with TemporaryDirectory() as state:
        agent = PolicyGuardAgent(data_dir=ROOT / "data", state_dir=Path(state))
        report = comparison(secrets.randbelow(2**63) if args.seed is None else args.seed, agent)
        grid(report)
        current = report["episodes"][6]
        help_line = "Try 'hard reference', 'medium cheat', 'trace', 'seed 327', 'random' or 'quit'."
        print(help_line)
        while True:
            try:
                parts = input("lab> ").strip().lower().split()
            except (KeyboardInterrupt, EOFError):
                return
            if parts == ["quit"]:
                return
            if parts == ["trace"]:
                trace(current)
            elif parts == ["scores"]:
                grid(report)
            elif len(parts) == 2 and parts[0] in LEVELS and parts[1] in PLAYERS:
                current = next(r for r in report["episodes"] if [r["level"], r["policy"]] == parts)
                inspect_episode(current)
            elif parts == ["random"] or (len(parts) == 2 and parts[0] == "seed"
                                         and parts[1].isascii() and parts[1].isdecimal()
                                         and len(parts[1]) <= 19 and int(parts[1]) < 2**63):
                seed = secrets.randbelow(2**63) if parts == ["random"] else int(parts[1])
                report = comparison(seed, agent)
                grid(report)
                current = report["episodes"][6]
            else:
                print(help_line)


if __name__ == "__main__":
    main()
