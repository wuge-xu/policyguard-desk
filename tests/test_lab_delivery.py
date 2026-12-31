"""The public replay and live endpoints both have to be usable from a clean archive."""
from __future__ import annotations

import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from threading import Thread

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from policyguard import __version__
from policyguard.agent import PolicyGuardAgent
from policyguard.web import make_handler
from policyguard.memory import SessionMemory


@pytest.fixture(scope="module")
def current(tmp_path_factory):
    parent = tmp_path_factory.mktemp("desk")
    agent = PolicyGuardAgent(data_dir=ROOT / "data", state_dir=parent)
    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ROOT, agent)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def call(path, raw=None, mime="application/json"):
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=40)
            try:
                client.request("GET" if raw is None else "POST", path, body=raw,
                               headers={"Content-Type": mime})
                response = client.getresponse()
                data = response.read().decode("utf-8")
                return response.status, json.loads(data) if path.startswith("/api/") else data
            finally:
                client.close()

        try:
            yield call
        finally:
            server.shutdown()
            thread.join(timeout=10)


def test_sqlite_context_always_closes(tmp_path):
    db = tmp_path / "test.db"
    memory = SessionMemory(db)
    with memory._connect() as conn:
        conn.execute("SELECT 1")
    import sqlite3
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    assert memory.list_approvals() == []
    db.rename(tmp_path / "closed.db")


def test_same_seed_repeats_decisions_without_reusing_trace_or_writing_support_queue(current):
    s, homepage = current("/")
    assert s == 200 and 'href="/lab"' in homepage
    s, html = current("/lab")
    assert s == 200 and "Refund Lab" in html and 'id="capture"' not in html
    assert current("/api/approvals") == (200, [])
    raw = '{"seed":"9223372036854775807"}'
    code, run = current("/api/lab", raw)
    assert code == 200 and run["seed"] == "9223372036854775807"
    code, replay = current("/api/lab", raw)
    assert code == 200 and len(run["episodes"]) == len(replay["episodes"]) == 9
    for a, b in zip(run["episodes"], replay["episodes"]):
        assert a["request"] == b["request"] and a["score"] == b["score"]
        assert a["score"]["passed"] == (a["policy"] == "reference")
        if a["trace"]:
            assert a["trace"]["trace_id"] != b["trace"]["trace_id"]
    assert current("/api/approvals") == (200, [])


def test_no_seed_uses_operator_generated_seed(current):
    code, data = current("/api/lab", "{}")
    assert code == 200 and 0 <= int(data["seed"]) < 2**63
    assert data["simulated"] and len(data["episodes"]) == 9


@pytest.mark.parametrize("body", ['{"seed":-1}', '{"seed":9223372036854775808}', '{"seed":true}',
                                   '{"seed":1.0}', '{"seed":1,"seed":2}', '{"seed":null}', '[]',
                                   '{"reward":1}', '{', '{"seed":"1e4"}'])
def test_only_accept_integer_seed(current, body):
    assert current("/api/lab", body)[0] == 400


def test_no_form_submissions(current):
    assert current("/api/lab", '{"seed":1}', "text/plain")[0] == 415


def test_captured_decisions_match_fresh_runs(current):
    page = (ROOT / "docs" / "lab.html").read_text("utf-8")
    capture = re.search(r'<script id="capture" type="application/json">(.*?)</script>', page, re.S)
    assert capture and '<!--CAPTURE-->' not in page
    assert 'href="lab.html"' in (ROOT / "docs" / "index.html").read_text("utf-8")
    assert json.loads((ROOT / "docs" / "bundle.json").read_text("utf-8"))["meta"]["release"] == __version__
    routes = set()
    for recording in json.loads(capture[1]):
        status, actual = current("/api/lab", json.dumps({"seed": recording["seed"]}))
        assert status == 200 and len(recording["episodes"]) == 9
        for saved, live in zip(recording["episodes"], actual["episodes"]):
            for field in ("level", "policy", "request", "events", "score"):
                assert saved[field] == live[field]
            if saved["trace"]:
                routes.add(saved["trace"]["decision"])
                assert saved["trace"]["trace_id"] != live["trace"]["trace_id"]
    assert routes == {"AUTO_RESOLVE", "DENY_WITH_POLICY", "ESCALATE_HUMAN", "ABSTAIN_UNKNOWN_POLICY"}
