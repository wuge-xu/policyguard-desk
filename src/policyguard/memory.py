from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionMemory:
    """Persistent SQLite memory for conversation turns and human approval queue."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # sqlite's transaction context commits or rolls back but leaves the handle open.
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    decision TEXT,
                    refund_amount TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    ticket_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    trace_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    proposed_decision TEXT NOT NULL,
                    proposed_refund TEXT,
                    flags_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    reviewer_note TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                """
            )

    def add_turn(
        self,
        *,
        session_id: str,
        order_id: str,
        role: str,
        content: str,
        decision: str | None = None,
        refund_amount: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO turns (session_id, order_id, role, content, decision, refund_amount, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, order_id, role, content, decision, refund_amount, _utc_now()),
            )

    def get_history(self, session_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, order_id, content, decision, refund_amount, created_at
                FROM turns WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def enqueue_approval(
        self,
        *,
        run_id: str,
        trace_id: str,
        order_id: str,
        customer_id: str,
        proposed_decision: str,
        proposed_refund: str | None,
        flags: list[str],
        summary: str,
    ) -> str:
        ticket_id = f"APR-{uuid.uuid4().hex[:8].upper()}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    ticket_id, run_id, trace_id, order_id, customer_id,
                    proposed_decision, proposed_refund, flags_json, summary, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    ticket_id, run_id, trace_id, order_id, customer_id,
                    proposed_decision, proposed_refund, json.dumps(flags), summary, _utc_now(),
                ),
            )
        return ticket_id

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM approvals ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["flags"] = json.loads(item.pop("flags_json"))
            out.append(item)
        return out

    def resolve_approval(self, ticket_id: str, action: str, note: str = "") -> dict[str, Any]:
        norm = action.upper()
        if norm not in {"APPROVED", "REJECTED"}:
            raise ValueError("action must be APPROVED or REJECTED")
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE approvals
                SET status = ?, reviewer_note = ?, resolved_at = ?
                WHERE ticket_id = ?
                """,
                (norm, note, _utc_now(), ticket_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Approval ticket not found: {ticket_id}")
            row = conn.execute("SELECT * FROM approvals WHERE ticket_id = ?", (ticket_id,)).fetchone()
        item = dict(row)
        item["flags"] = json.loads(item.pop("flags_json"))
        return item
