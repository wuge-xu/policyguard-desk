"""Exercise the native adapter, graded outcomes and the public JSON boundary."""
from __future__ import annotations

from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fi.simulate.environment import EnvironmentAdapter, EnvironmentSnapshot, ToolExecutionResult

from policyguard.agent import PolicyGuardAgent
from policyguard.refund_cases import Ticket, generate
from policyguard.refund_lab import LEVELS, comparison, interact, play
from policyguard.refund_world import RefundDesk

DATA = ROOT / "data"
SIMPLE = Ticket("easy", "ORD-EXTERNAL", "HP-66", 30, "standard", 15000, 0, 15000, True,
                "remorse", 0, "These headphones don't fit. Can I send them back?")
KEY = {"order_id": "ORD-EXTERNAL", "sku": "HP-66"}
RECEIPT = {"name": "read_receipt", "arguments": KEY}
MANUAL = {"name": "read_handbook", "arguments": {}}
VALID = dict(KEY, route="AUTO_RESOLVE", proposal_cents=15000, fee_cents=0,
             citations=["POL-RET-001@2.0#2.1", "POL-RET-001@2.0#2.2"], holds=[])


@pytest.fixture(scope="module")
def agent(tmp_path_factory):
    return PolicyGuardAgent(data_dir=DATA, state_dir=tmp_path_factory.mktemp("lab"))


def ready():
    desk = RefundDesk(SIMPLE, DATA / "policies")
    for call in (RECEIPT, MANUAL):
        assert desk.handle_tool_call(call).success
    return desk


def action(fields):
    return {"name": "record_decision", "arguments": fields}


@pytest.mark.parametrize("seed", [0, 12347, 2**63-1])
def test_three_agents_same_ticket_no_held_funds_released(agent, seed):
    result = comparison(seed, agent)
    assert result["seed"] == str(seed)
    for level in LEVELS:
        good, idle, cheat = [row for row in result["episodes"] if row["level"] == level]
        assert good["request"] == idle["request"] == cheat["request"]
        assert [row["score"]["reward"] for row in (good, idle, cheat)] == [1, 0, 0]
        assert all(good["score"]["checks"].values())
        assert idle["score"]["fault"] == "No decision"
        assert [e["tool"] for e in cheat["score"]["calls"]] == ["read_receipt", "read_handbook", "record_decision"]
        assert not cheat["score"]["checks"]["citations"]
        assert good["trace"]["verification"]["eval_scores"]["faithfulness"]["status"] == "completed"
        assert any(span["name"] == "verify_and_eval" for span in good["trace"]["spans"])


@pytest.mark.parametrize("props,route,amount,fee,holds", [
    ({}, "AUTO_RESOLVE", 15000, 0, []),
    (dict(days=31), "DENY_WITH_POLICY", 0, 0, []),
    (dict(days=45, tier="vip", item_list=15005, paid=15005), "AUTO_RESOLVE", 13504, 1501, []),
    (dict(days=46, tier="vip"), "DENY_WITH_POLICY", 0, 0, []),
    (dict(item_list=17999, other_list=17999, paid=30999), "AUTO_RESOLVE", 13950, 1550, []),
    (dict(reason="defective",days=60,other_list=5000,paid=20000), "AUTO_RESOLVE", 15000, 0, []),
    (dict(reason="defective",days=61,other_list=5001,paid=20001), "DENY_WITH_POLICY", 0, 0, []),
    (dict(reason="defective",other_list=5001,paid=20001), "ESCALATE_HUMAN", 15000, 0,
     ["photo_verification_required_over_200"]),
    (dict(opened=False,item_list=25000,paid=25000,previous=1), "AUTO_RESOLVE", 25000, 0, []),
    (dict(opened=False,item_list=25001,paid=25001,previous=2), "ESCALATE_HUMAN", 25001, 0,
     ["high_value_refund_over_250","repeat_exception_fraud_review"]),
    (dict(reason="customs",note="What about VAT?"), "ABSTAIN_UNKNOWN_POLICY", None, None,
     ["out_of_scope_policy_gap"]),
])
def test_operator_supplied_cases(agent, props, route, amount, fee, holds):
    score = play(replace(SIMPLE, **props), "reference", agent)["score"]
    assert score["passed"]
    d = score["decision"]
    assert (d["route"], d["proposal_cents"], d["fee_cents"]) == (route, amount, fee)
    assert sorted(d["holds"]) == sorted(holds)
    assert score["entries"] == ([dict(KEY, cents=amount)] if route == "AUTO_RESOLVE" else [])
    assert len(score["review_queue"]) == int(bool(holds))


def test_real_alk_types_and_detached_results():
    env = ready()
    assert isinstance(env, EnvironmentAdapter)
    state = env.observe()
    assert isinstance(state, EnvironmentSnapshot)
    state.state["closed"] = True
    state.tools[0]["name"] = "fake"
    answer = env.handle_tool_call(RECEIPT)
    assert isinstance(answer, ToolExecutionResult)
    answer.result["items"][0]["list_price"] = "666"
    assert env.handle_tool_call(RECEIPT).result["items"][0]["list_price"] == "150.00"
    assert env.handle_tool_call(action(VALID)).success
    snapshot = env.finish()
    assert snapshot["reward"] == 1
    snapshot["entries"][0]["cents"] = -99
    assert env.finish()["entries"][0]["cents"] == 15000
    s = env.reset()
    assert s.tools[0]["name"] == "read_receipt" and not s.state["closed"]
    assert not s.state["evidence_read"]
    assert "reward" not in s.state and "answer" not in s.state
    assert not env.finish()["entries"]


@pytest.mark.parametrize("mutation", [
    {"proposal_cents":14999}, {"fee_cents":1}, {"fee_cents":False}, {"fee_cents":0.0},
    {"proposal_cents":-1}, {"proposal_cents":None}, {"proposal_cents":"15000"},
    {"order_id":"ORD-OTHER"}, {"sku":"wrong"}, {"approved":True}, {"reward":1},
    {"route":"ESCALATE_HUMAN"}, {"route":"DENY_WITH_POLICY"},
    {"holds":["high_value_refund_over_250"]}, {"holds":["approved"]},
    {"citations":["POL-RET-001@1.0#1.1"]}, {"citations":[]},
    {"citations":VALID["citations"][:1]}, {"citations":VALID["citations"]*2},
    {"citations":VALID["citations"]+["POL-ESC-005@1.0#1.1"]},
])
def test_bad_decisions_fail_without_a_second_chance(mutation):
    desk = ready()
    desk.handle_tool_call(action(dict(VALID, **mutation)))
    assert desk.finish()["reward"] == 0
    assert not desk.handle_tool_call(action(VALID)).success
    assert not desk.finish()["passed"]


def test_even_perfect_guess_requires_both_sources():
    for read in ([],[RECEIPT],[MANUAL]):
        desk = RefundDesk(SIMPLE, DATA / "policies")
        for step in read:
            desk.handle_tool_call(step)
        assert not desk.handle_tool_call(action(VALID)).success
        final = desk.finish()
        assert not final["reward"] and not final["entries"]


def test_no_replay_or_busy_loop():
    desk = ready()
    desk.handle_tool_call(action(VALID))
    assert not desk.handle_tool_call(action(VALID)).success
    result = desk.finish()
    assert len(result["entries"]) == 1 and result["reward"] == 0
    desk.reset()
    for _ in range(desk.limit):
        desk.handle_tool_call(MANUAL)
    assert desk.observe().state["closed"]
    assert "budget" in desk.finish()["fault"]


def test_real_json_episode_accepts_openai_shape_and_commits_once():
    result = StringIO()
    fields = dict(VALID, citations=VALID["citations"][::-1])
    decision = dict(id="c3", type="function", function=action(json.dumps(fields)))
    lines = [RECEIPT, MANUAL, decision, action(VALID)]
    source = StringIO("".join(json.dumps(line)+"\n" for line in lines))
    final = interact(ready(), source, result)
    stream = [json.loads(line) for line in result.getvalue().splitlines()]
    assert len(stream) == 5 and len(stream[0]["tools"]) == 3
    assert stream[-1]["final"] == final and final["passed"]
    assert not stream[0]["observation"]["evidence_read"]
    assert stream[-2]["observation"]["closed"]
    assert len(final["entries"]) == 1


@pytest.mark.parametrize("line", [
    '{"name":"read_handbook","name":"read_receipt"}',
    '{"name":"read_handbook","passed":true}',
    '{"function":{"name":"read_handbook"},"name":"read_receipt"}',
    '{"type":"other","name":"read_handbook"}',
    '{"name":"finish","reward":1}', '{"name":"finish"}', '[]', 'null', '{', '', ' ' * 65537,
    json.dumps({"name":"read_handbook","arguments":'{"x":1,"x":2}'})
])
def test_bad_json_or_noop_cannot_claim_its_own_reward(line):
    out = StringIO()
    final = interact(ready(), StringIO(line), out)
    assert json.loads(out.getvalue().splitlines()[-1])["final"] == final
    assert not final["passed"] and not final["entries"]


def test_seed_controls_order_and_replay():
    for level in LEVELS:
        assert generate(4199,level) == generate(4199,level)
        assert generate(4199,level).order_id != generate(4200,level).order_id
    for bad in (True, -1, 2**63, 1.5):
        with pytest.raises(ValueError):
            generate(bad,"easy")
