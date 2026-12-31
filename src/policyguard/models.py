from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class PolicyClause:
    policy_key: str  # e.g. POL-RET-001@2.0
    policy_id: str
    version: str
    status: str  # active | superseded
    effective_from: str
    effective_until: str
    superseded_by: str
    title: str
    section: str
    text: str
    tags: tuple[str, ...]
    source_file: str
    line_start: int
    line_end: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Citation:
    policy_key: str
    section: str
    quote: str
    source_file: str
    line_start: int
    line_end: int
    status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class OrderItem:
    sku: str
    name: str
    category: str
    list_price: str
    net_paid: str
    opened: bool
    digital_redeemed: bool = False


@dataclass(frozen=True)
class Order:
    order_id: str
    customer_id: str
    delivered_date: str
    channel: str
    bundle_net_paid: str
    bundle_list_total: str
    audiocare_plus: bool
    items: tuple[OrderItem, ...]

    def find_item(self, sku: str | None) -> OrderItem:
        if sku:
            if not isinstance(sku, str):
                raise ValueError("SKU must be a string.")
            for item in self.items:
                if item.sku.casefold() == sku.strip().casefold():
                    return item
            raise ValueError("SKU is not present on this order.")
        if len(self.items) != 1:
            raise ValueError("Specify a SKU for an order with multiple items.")
        return self.items[0]


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str
    tier: str
    country: str
    prior_exceptions_90d: int
    notes: str = ""


@dataclass
class RefundQuote:
    eligible: bool
    decision_hint: str  # AUTO_RESOLVE | ESCALATE_HUMAN | DENY_WITH_POLICY | ABSTAIN_UNKNOWN_POLICY
    days_since_delivery: int
    window_days: int | None
    net_item_paid: str | None
    restocking_fee: str | None
    refund_amount: str | None
    deductible: str | None
    reasons: list[str] = field(default_factory=list)
    required_policies: list[str] = field(default_factory=list)
    human_review_flags: list[str] = field(default_factory=list)
    injection_detected: bool = False
    injection_signals: list[str] = field(default_factory=list)
    # Each calculation records its governing sections, including multiple
    # independent reasons from the same document (e.g. window + fee).
    required_sections: list[tuple[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationReport:
    passed: bool
    checks: dict[str, bool]
    eval_scores: dict[str, dict[str, Any]]
    violations: list[str] = field(default_factory=list)
    repaired: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpanRecord:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str
    start_ms: float
    end_ms: float
    duration_ms: float
    status: str
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AgentResult:
    run_id: str
    trace_id: str
    mode: str
    case_id: str | None
    order_id: str
    sku: str
    decision: str
    refund_amount: str | None
    restocking_fee: str | None
    deductible: str | None
    answer: str
    citations: list[Citation]
    quote: RefundQuote
    verification: VerificationReport
    spans: list[SpanRecord]
    approval_ticket_id: str | None = None
    backend_used: str = "deterministic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "trace_id": self.trace_id,
            "mode": self.mode,
            "case_id": self.case_id,
            "order_id": self.order_id,
            "sku": self.sku,
            "decision": self.decision,
            "refund_amount": self.refund_amount,
            "restocking_fee": self.restocking_fee,
            "deductible": self.deductible,
            "answer": self.answer,
            "citations": [c.to_dict() for c in self.citations],
            "quote": self.quote.to_dict(),
            "verification": self.verification.to_dict(),
            "spans": [s.to_dict() for s in self.spans],
            "approval_ticket_id": self.approval_ticket_id,
            "backend_used": self.backend_used,
        }
