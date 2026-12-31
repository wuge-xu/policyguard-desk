from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent import PolicyGuardAgent
from .llm_backend import build_synthesizer_from_env
from .memory import SessionMemory


def _default_root() -> Path:
    if (Path.cwd() / "data" / "policies").is_dir():
        return Path.cwd()
    return Path(__file__).resolve().parents[2]


def cmd_ask(args: argparse.Namespace) -> int:
    root = Path(args.root)
    agent = PolicyGuardAgent(
        data_dir=root / "data",
        state_dir=root / "runtime_state",
        synthesizer=build_synthesizer_from_env(),
    )
    result = agent.run(
        order_id=args.order_id,
        message=args.message,
        sku=args.sku,
        reason_type=args.reason,
        as_of_date=args.as_of,
        mode=args.mode,
        session_id=args.session,
        case_id=None,
    )
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"Run:      {result.run_id} (trace={result.trace_id})")
        print(f"Mode:     {result.mode} | Backend: {result.backend_used}")
        print(f"Decision: {result.decision}")
        print(f"Refund:   {result.refund_amount} | Restocking: {result.restocking_fee} | Deductible: {result.deductible}")
        if result.approval_ticket_id:
            print(f"Approval: {result.approval_ticket_id} (PENDING human review)")
        print(f"Verifier: {'PASS' if result.verification.passed else 'BLOCKED'} (repaired={result.verification.repaired})")
        print(f"\nAnswer:\n{result.answer}\n")
        print("Citations:")
        for c in result.citations:
            print(f"  - [{c.policy_key} | {c.status}] {c.section} ({c.source_file}:{c.line_start}-{c.line_end})")
        print(f"Spans captured: {len(result.spans)}")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    root = Path(args.root)
    memory = SessionMemory(root / "runtime_state" / "memory.sqlite3")
    if args.list:
        print(json.dumps(memory.list_approvals(status=args.status), indent=2))
        return 0
    if not args.ticket_id or not args.action:
        print("Provide --ticket-id and --action APPROVED|REJECTED (or --list).", file=sys.stderr)
        return 2
    updated = memory.resolve_approval(args.ticket_id, args.action, note=args.note or "")
    print(json.dumps(updated, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .web import serve

    serve(root=Path(args.root), host=args.host, port=args.port)
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    import subprocess

    root = Path(args.root)
    script = root / "scripts" / "run_eval.py"
    cmd = [sys.executable, str(script)]
    return subprocess.call(cmd, cwd=str(root))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="policyguard", description="PolicyGuard Desk CLI")
    parser.add_argument("--root", default=str(_default_root()), help="Project root directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ask = sub.add_parser("ask", help="Run the agent on a single customer support request")
    p_ask.add_argument("--order-id", required=True)
    p_ask.add_argument("--message", required=True)
    p_ask.add_argument("--sku", default=None)
    p_ask.add_argument("--reason", default="remorse", choices=["remorse", "defective", "accidental_damage", "unknown"])
    p_ask.add_argument("--as-of", default="2026-12-24")
    p_ask.add_argument("--mode", default="v1_hardened", choices=["v0_baseline", "v1_hardened"])
    p_ask.add_argument("--session", default="cli-session")
    p_ask.add_argument("--json", action="store_true")
    p_ask.set_defaults(func=cmd_ask)

    p_app = sub.add_parser("approve", help="List or resolve human approval queue tickets")
    p_app.add_argument("--list", action="store_true")
    p_app.add_argument("--status", default=None, choices=["PENDING", "APPROVED", "REJECTED"])
    p_app.add_argument("--ticket-id", default=None)
    p_app.add_argument("--action", default=None, choices=["APPROVED", "REJECTED"])
    p_app.add_argument("--note", default="")
    p_app.set_defaults(func=cmd_approve)

    p_srv = sub.add_parser("serve", help="Start local interactive PolicyGuard Desk web UI")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8787)
    p_srv.set_defaults(func=cmd_serve)

    p_eval = sub.add_parser("eval", help="Run v0 vs v1 Future AGI evaluation benchmark")
    p_eval.set_defaults(func=cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
