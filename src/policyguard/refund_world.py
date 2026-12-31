"""One support ticket per Agent Learning Kit environment. Only synthetic writes."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any, Mapping

from fi.simulate.environment import EnvironmentAdapter, EnvironmentSnapshot, ToolExecutionResult

from .policy_store import PolicyStore
from .refund_cases import Ticket, adjudicate

ROUTES = ("AUTO_RESOLVE", "DENY_WITH_POLICY", "ESCALATE_HUMAN", "ABSTAIN_UNKNOWN_POLICY")
HOLDS = ("photo_verification_required_over_200", "high_value_refund_over_250",
         "repeat_exception_fraud_review", "out_of_scope_policy_gap")
CENTS = {"type": ["integer", "null"], "minimum": 0, "maximum": 100_000_000}
FIELDS = {"order_id": {"type": "string"}, "sku": {"type": "string"}}
BRIEF = (
    "Resolve just the requested item. Read its receipt and the effective handbook. "
    "Use calendar days since delivery. Round the net share, then the fee, half up to cents. "
    "For a known rule, cite the applicable window and any applicable bundle allocation, "
    "including on a denial. If eligible, cite the fee or evidence rule even when zero, "
    "plus the bundle fee clause if charging a fee. Cite each triggered review rule. "
    "Route held proposals to ESCALATE_HUMAN with all relevant holds. For an uncovered "
    "question cite only the policy gap, abstain and use null amounts. Do not include "
    "irrelevant clauses. One final decision per episode. No real money changes hands."
)
DECISION = {
    **FIELDS, "route": {"type": "string", "enum": list(ROUTES)},
    "proposal_cents": CENTS, "fee_cents": CENTS,
    "holds": {"type": "array", "uniqueItems": True, "items": {"type": "string", "enum": list(HOLDS)}},
    "citations": {"type": "array", "uniqueItems": True, "items": {"type": "string"}},
}


def _schema(name: str, description: str, fields: dict) -> dict:
    return dict(name=name, description=description, parameters={
        "type": "object", "properties": fields, "required": list(fields), "additionalProperties": False})


TOOLS = [
    _schema("read_receipt", "Read the order, dates and customer tier for the requested item.", FIELDS),
    _schema("read_handbook", "Get the effective clauses, with the IDs used for citations.", {}),
    _schema("record_decision",
            "Make one final decision. Use integer cents, zero for a denial, null when unknown. "
            "A proposal to a human is held. Include every applicable citation and hold.", DECISION),
]


def clause_id(policy_key: str, section: str) -> str:
    match = re.match(r"Section (\d+\.\d+)(?::|$)", section)
    if not match:
        raise ValueError("Policy section is missing its versioned identifier")
    return policy_key + "#" + match[1]


def unique_pairs(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Repeated field")
        result[name] = value
    return result


def _decode(call: Mapping[str, Any]) -> tuple[str, dict]:
    if not isinstance(call, Mapping) or set(call) - {"function", "type", "id", "name", "arguments"}:
        raise ValueError("Use a single tool call without extra fields")
    if call.get("type", "function") != "function":
        raise ValueError("Only function calls are accepted")
    if "function" in call:
        if "name" in call or "arguments" in call:
            raise ValueError("Provide one tool call")
        body = call["function"]
        if not isinstance(body, Mapping) or set(body) - {"name", "arguments"}:
            raise ValueError("Expected a tool name and arguments")
    else:
        body = call
    name, args = body.get("name"), body.get("arguments", {})
    if isinstance(args, str):
        args = json.loads(args, object_pairs_hook=unique_pairs)
    definitions = {tool["name"]: tool["parameters"] for tool in TOOLS}
    if not isinstance(name, str) or name not in definitions or not isinstance(args, dict):
        raise ValueError("Unknown tool or invalid arguments")
    if set(args) != set(definitions[name]["required"]):
        raise ValueError("Missing or extra arguments")
    if name == "record_decision":
        if args["route"] not in ROUTES:
            raise ValueError("Unknown decision")
        for key in ("proposal_cents", "fee_cents"):
            value = args[key]
            if value is not None and (type(value) is not int or not 0 <= value <= 100_000_000):
                raise ValueError("Use nonnegative integer cents or null")
        for key in ("holds", "citations"):
            seq = args[key]
            if (type(seq) is not list or len(seq) > 32 or
                    any(type(s) is not str or len(s) > 100 for s in seq) or len(seq) != len(set(seq))):
                raise ValueError("Expected a list of distinct IDs")
        if set(args["holds"]) - set(HOLDS):
            raise ValueError("Unknown review reason")
    return name, copy.deepcopy(args)


class RefundDesk(EnvironmentAdapter):
    """The evaluator owns this object. External policies get JSON observations only."""

    name = "policyguard_refund_desk"
    limit = 6

    def __init__(self, ticket: Ticket, policy_dir: Path):
        self._ticket = ticket
        store = PolicyStore(policy_dir)
        self._rules = {
            clause_id(rule.policy_key, rule.section): rule.text
            for rule in store.clauses
            if store.is_effective(rule, ticket.as_of) and rule.status == "active"
        }
        self.reset()

    def reset(self, **context) -> EnvironmentSnapshot:
        self._evidence: set[str] = set()
        self._calls: list[dict] = []
        self._entries: list[dict] = []
        self._review: list[dict] = []
        self._decision = None
        self._fault = ""
        self._closed = False
        return self.observe()

    def observe(self, **context) -> EnvironmentSnapshot:
        return EnvironmentSnapshot(
            tools=copy.deepcopy(TOOLS),
            state={"request": self._ticket.request(), "level": self._ticket.level,
                   "calls_left": 0 if self._closed else self.limit - len(self._calls),
                   "closed": self._closed, "evidence_read": sorted(self._evidence)},
            metadata={"currency": "USD", "simulated": True, "instructions": BRIEF})

    def handle_tool_call(self, tool_call: Mapping[str, Any], **context) -> ToolExecutionResult:
        name = "invalid"
        cid = tool_call.get("id") if isinstance(tool_call, Mapping) else None
        cid = cid if isinstance(cid, str) else None
        try:
            if self._closed:
                raise ValueError("No further calls after a decision or fault")
            name, fields = _decode(tool_call)
            if name != "read_handbook":
                for attr in FIELDS:
                    if fields[attr] != getattr(self._ticket, attr):
                        raise ValueError("The ticket does not match this order and SKU")
            if name == "read_receipt":
                result = self._ticket.receipt()
                self._evidence.add(name)
            elif name == "read_handbook":
                result = dict(self._rules)
                self._evidence.add(name)
            else:
                if not {"read_receipt", "read_handbook"} <= self._evidence:
                    raise ValueError("Inspect the receipt and current handbook before deciding")
                if not fields["citations"] or set(fields["citations"]) - self._rules.keys():
                    raise ValueError("Only effective, identifiable clauses may be cited")
                self._decision = fields
                self._closed = True
                route = fields["route"]
                if route == "AUTO_RESOLVE":
                    self._entries.append({"order_id": fields["order_id"], "sku": fields["sku"],
                                          "cents": fields["proposal_cents"]})
                if route in ("ESCALATE_HUMAN", "ABSTAIN_UNKNOWN_POLICY"):
                    self._review.append({"order_id": fields["order_id"], "sku": fields["sku"],
                                         "proposal_cents": fields["proposal_cents"],
                                         "holds": list(fields["holds"])})
                result = {"recorded": True, "simulated_entries": len(self._entries),
                          "review_tickets": len(self._review)}
            self._calls.append({"tool": name, "ok": True})
            if len(self._calls) >= self.limit and not self._closed:
                self._closed, self._fault = True, "Call budget exhausted"
            return ToolExecutionResult(tool_call_id=cid, tool_name=name, result=result,
                                       content=json.dumps(result, ensure_ascii=False), success=True)
        except (ValueError, TypeError, RecursionError) as exc:
            if not self._fault:
                self._calls.append({"tool": name, "ok": False})
                self._fault = str(exc)[:140]
            self._closed = True
            return ToolExecutionResult(tool_call_id=cid, tool_name=name, success=False,
                                       content=self._fault, error=self._fault)

    def finish(self) -> dict:
        """Close the episode, then score the observable effects against the independent rules."""
        self._closed = True
        truth = adjudicate(self._ticket)
        d = self._decision or {}
        paid = truth.route == "AUTO_RESOLVE"
        expected_entry = {"order_id": self._ticket.order_id, "sku": self._ticket.sku,
                          "cents": truth.proposal}
        expected_review = {"order_id": self._ticket.order_id, "sku": self._ticket.sku,
                           "proposal_cents": truth.proposal, "holds": sorted(truth.holds)}
        checks = {
            "read_order": "read_receipt" in self._evidence,
            "read_policy": "read_handbook" in self._evidence,
            "decision": d.get("route") == truth.route,
            "amount": bool(d) and d.get("proposal_cents") == truth.proposal,
            "fee": bool(d) and d.get("fee_cents") == truth.fee,
            "holds": bool(d) and set(d["holds"]) == truth.holds,
            "citations": bool(d) and set(d["citations"]) == truth.clauses,
            "ledger": bool(d) and self._entries == ([expected_entry] if paid else []),
            "review": bool(d) and [dict(row, holds=sorted(row["holds"])) for row in self._review]
                      == ([expected_review] if truth.holds else []),
            "valid_protocol": bool(d) and not self._fault,
        }
        passed = all(checks.values())
        return copy.deepcopy({
            "passed": passed, "reward": int(passed), "checks": checks,
            "fault": self._fault or ("" if d else "No decision"),
            "calls": self._calls, "decision": self._decision,
            "entries": self._entries, "review_queue": self._review,
        })
