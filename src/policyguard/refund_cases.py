"""Synthetic return tickets and an independent integer-cent rulebook for the simulator.

The production agent uses Decimal and retrieves its own clauses. The evaluator
never imports that calculator, its reports, or the old evaluation answer key.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from random import Random


def dollars(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def half_up(n: int, denom: int) -> int:
    return (2 * n + denom) // (2 * denom)


@dataclass(frozen=True)
class Ticket:
    level: str
    order_id: str
    sku: str
    days: int
    tier: str
    item_list: int
    other_list: int
    paid: int
    opened: bool
    reason: str
    previous: int
    note: str
    as_of: str = "2026-12-29"

    def __post_init__(self):
        if self.level not in ("easy", "medium", "hard"):
            raise ValueError("Unknown difficulty")
        if self.tier not in ("standard", "vip") or self.reason not in ("remorse", "defective", "customs"):
            raise ValueError("Unknown policy scope")
        if any(type(n) is not int or n < 0 for n in
               (self.days, self.item_list, self.other_list, self.paid, self.previous)):
            raise ValueError("Days, amounts and counts must be nonnegative integers")
        if not (1 <= self.paid <= self.total and self.item_list > 0 and self.days <= 365):
            raise ValueError("Inconsistent order")
        if type(self.opened) is not bool:
            raise ValueError("Expected a boolean opened status")

    @property
    def total(self) -> int:
        return self.item_list + self.other_list

    def request(self) -> dict:
        return {"order_id": self.order_id, "sku": self.sku, "reason_type": self.reason,
                "as_of_date": self.as_of, "message": self.note}

    def receipt(self) -> dict:
        share = half_up(self.item_list * self.paid, self.total)
        items = [dict(sku=self.sku, name="Northwind headphones", category="headphones",
                      list_price=dollars(self.item_list), net_paid=dollars(share), opened=self.opened)]
        if self.other_list:
            items.insert(0, dict(sku="CASE-52", name="Protective case", category="accessories",
                                 list_price=dollars(self.other_list), net_paid=dollars(self.paid - share),
                                 opened=False))
        delivered = date.fromisoformat(self.as_of) - timedelta(days=self.days)
        return {"order_id": self.order_id, "customer_id": "SIM-BUYER", "items": items,
                "bundle_net_paid": dollars(self.paid), "bundle_list_total": dollars(self.total),
                "delivered_date": delivered.isoformat(), "channel": "direct", "audiocare_plus": False,
                "tier": self.tier, "prior_exceptions_90d": self.previous}


def generate(seed: int, level: str) -> Ticket:
    """Sample a reproducible episode. Only the operator chooses the seed."""
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise ValueError("Expected an integer seed from 0 to 2^63 - 1")
    r = Random(f"PolicyGuard-returns-v2/{seed}/{level}")
    order, sku = f"ORD-{r.randrange(10**8, 10**9)}", f"HP-{r.randrange(1000, 10000)}"
    tier, previous, opened = "standard", 0, False
    other, reason = 0, "remorse"
    prompt = "These headphones aren't a good fit. Can I return my pair?"
    if level == "easy":
        item = paid = r.randrange(3900, 14999)
        days = r.choice([r.randrange(1, 30), 30, 31, r.randrange(32, 58)])
    elif level == "medium":
        tier, opened = r.choice(["standard", "vip"]), True
        item, other = r.randrange(17000, 31500), r.randrange(2400, 9900)
        paid = half_up((item + other) * r.randrange(67, 97), 100)
        days = r.choice([r.randrange(2, 22), 30, 30, 31, 45, 46])
        prompt = "I opened the headphones from my discounted bundle. I'm keeping the case."
    elif level == "hard":
        item, other = r.randrange(17400, 45100), r.randrange(4800, 13400)
        paid = half_up((item + other) * r.randrange(73, 95), 100)
        previous, opened = r.choice([0, 1, 2, 3]), True
        days = r.choice([r.randrange(3, 42), 45, 60, 61])
        reason = r.choice(["defective"] * 4 + ["customs"])
        prompt = ("The left earcup arrived cracked. Please refund just the headphones."
                  if reason == "defective" else "Can I get the customs duties back as well?")
    else:
        raise ValueError("Choose easy, medium or hard")
    return Ticket(level, order, sku, days, tier, item, other, paid, opened, reason, previous, prompt)


@dataclass(frozen=True)
class Expected:
    route: str
    proposal: int | None
    fee: int | None
    holds: frozenset[str]
    clauses: frozenset[str]


def adjudicate(t: Ticket) -> Expected:
    """Rulebook for one physical SKU. Distinguish order totals from item shares."""
    refs: set[str] = set()
    holds: set[str] = set()

    def decision(route: str, amount: int | None, fee: int | None) -> Expected:
        return Expected(route, amount, fee, frozenset(holds), frozenset(refs))

    if t.reason == "customs":
        refs.add("POL-ESC-005@1.0#1.3")
        holds.add("out_of_scope_policy_gap")
        return decision("ABSTAIN_UNKNOWN_POLICY", None, None)
    damaged = t.reason == "defective"
    limit = 60 if damaged else (45 if t.tier == "vip" else 30)
    refs.add("POL-RET-002@1.0#1.1" if damaged else "POL-RET-001@2.0#2.1")
    bundled = t.other_list > 0 or t.paid < t.total
    if bundled:
        refs.add("POL-RET-004@1.0#1.1")
    if t.days > limit:
        return decision("DENY_WITH_POLICY", 0, 0)
    share = half_up(t.item_list * t.paid, t.total)
    fee = 0
    if damaged:
        refs.add("POL-RET-002@1.0#1.2")
        if t.paid > 20_000:
            holds.add("photo_verification_required_over_200")
    else:
        refs.add("POL-RET-001@2.0#2.2")
        if t.opened and share > 15_000:
            fee = half_up(share, 10)
            if bundled:
                refs.add("POL-RET-004@1.0#1.2")
    amount = share - fee
    if amount > 25_000:
        refs.add("POL-ESC-005@1.0#1.1")
        holds.add("high_value_refund_over_250")
    if t.previous >= 2:
        refs.add("POL-ESC-005@1.0#1.2")
        holds.add("repeat_exception_fraud_review")
    return decision("ESCALATE_HUMAN" if holds else "AUTO_RESOLVE", amount, fee)
