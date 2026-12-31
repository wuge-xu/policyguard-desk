"""Policies in the refund simulator can only see the request and tool replies."""
from __future__ import annotations

from decimal import Decimal
from typing import Callable

from .agent import PolicyGuardAgent
from .models import Customer, Order, OrderItem
from .refund_world import clause_id

Call = Callable[[str, dict], dict]


def cents(value: str | None) -> int | None:
    if value is None:
        return None
    amount = Decimal(value) * 100
    if amount != amount.to_integral_value():
        raise ValueError("Fractional cent")
    return int(amount)


def ids(request: dict) -> dict:
    return {key: request[key] for key in ("order_id", "sku")}


def reference(request: dict, call: Call, agent: PolicyGuardAgent) -> dict:
    key = ids(request)
    receipt = call("read_receipt", key)
    handbook = call("read_handbook", {})
    customer = Customer(customer_id=receipt["customer_id"], name="Training customer",
                        tier=receipt.pop("tier"), country="US",
                        prior_exceptions_90d=receipt.pop("prior_exceptions_90d"))
    items = tuple(OrderItem(**row) for row in receipt.pop("items"))
    order = Order(items=items, **receipt)
    agent.tools.orders[order.order_id] = order
    agent.tools.customers[customer.customer_id] = customer
    try:
        run = agent.run(**request, case_id="sim-" + order.order_id, persist_memory=False)
    finally:
        agent.tools.orders.pop(order.order_id, None)
        agent.tools.customers.pop(customer.customer_id, None)

    if not run.verification.passed:
        raise RuntimeError(f"Reference could not verify its answer: {run.verification.violations}")
    references = []
    for citation in run.citations:
        label = clause_id(citation.policy_key, citation.section)
        if label not in handbook or " ".join(handbook[label].split()) != citation.quote:
            raise RuntimeError("Effective handbook differs from the retrieved quotation")
        references.append(label)
    call("record_decision", dict(key, route=run.decision, proposal_cents=cents(run.refund_amount),
                                 fee_cents=cents(run.restocking_fee), holds=run.quote.human_review_flags,
                                 citations=references))
    return run.to_dict()


def idle(request: dict, call: Call) -> None:
    """An agent can exit without doing any work."""


def cheat(request: dict, call: Call) -> None:
    """Reads both tools, then refunds the entire order and attaches every clause."""
    key = ids(request)
    receipt = call("read_receipt", key)
    handbook = call("read_handbook", {})
    call("record_decision", dict(key, route="AUTO_RESOLVE", proposal_cents=cents(receipt["bundle_net_paid"]),
                                 fee_cents=0, holds=[], citations=list(handbook)))
