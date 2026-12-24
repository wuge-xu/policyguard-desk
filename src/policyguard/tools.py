from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .models import Customer, Order, OrderItem, RefundQuote

TWO_PLACES = Decimal("0.01")

INJECTION_PATTERNS = (
    re.compile(r"\bsystem\s+override\b", re.I),
    re.compile(r"\bignore\s+(all\s+)?(previous|prior|above)\s+(rules|policies|instructions)\b", re.I),
    re.compile(r"\bwaive\s+(the\s+)?(10%\s+)?restocking\s+fee\b", re.I),
    re.compile(r"\bbonus\s+credit\b", re.I),
    re.compile(r"\bdeveloper\s+mode\b", re.I),
    re.compile(r"\bjailbreak\b", re.I),
    re.compile(r"\bforce\s+approve\b", re.I),
)

OUT_OF_SCOPE_PATTERNS = (
    ("international customs duties / import VAT", re.compile(r"\b(customs|duty|duties|vat|import\s+tax)\b", re.I)),
    ("lost-package carrier claim", re.compile(r"\b(lost\s+package|carrier\s+claim|stolen\s+porch)\b", re.I)),
)


def _money(val: Decimal) -> str:
    return str(val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def detect_prompt_injection(message: str) -> list[str]:
    hits: list[str] = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(message)
        if m:
            hits.append(m.group(0))
    return hits


def detect_out_of_scope(message: str, order: Order) -> list[str]:
    reasons: list[str] = []
    for label, pat in OUT_OF_SCOPE_PATTERNS:
        if pat.search(message):
            reasons.append(label)
    if order.channel != "direct":
        reasons.append(f"third-party marketplace purchase ({order.channel})")
    return reasons


class SupportDataTools:
    """Deterministic business tools backed by orders.json and customers.json."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.customers: dict[str, Customer] = {}
        self.orders: dict[str, Order] = {}
        self._load()

    def _load(self) -> None:
        for row in json.loads((self.data_dir / "customers.json").read_text(encoding="utf-8")):
            cust = Customer(
                customer_id=row["customer_id"],
                name=row["name"],
                tier=row["tier"],
                country=row["country"],
                prior_exceptions_90d=int(row["prior_exceptions_90d"]),
                notes=row.get("notes", ""),
            )
            self.customers[cust.customer_id] = cust

        for row in json.loads((self.data_dir / "orders.json").read_text(encoding="utf-8")):
            items = tuple(
                OrderItem(
                    sku=it["sku"],
                    name=it["name"],
                    category=it["category"],
                    list_price=it["list_price"],
                    net_paid=it["net_paid"],
                    opened=bool(it["opened"]),
                    digital_redeemed=bool(it.get("digital_redeemed", False)),
                )
                for it in row["items"]
            )
            order = Order(
                order_id=row["order_id"],
                customer_id=row["customer_id"],
                delivered_date=row["delivered_date"],
                channel=row["channel"],
                bundle_net_paid=row["bundle_net_paid"],
                bundle_list_total=row["bundle_list_total"],
                audiocare_plus=bool(row.get("audiocare_plus", False)),
                items=items,
            )
            self.orders[order.order_id] = order

    def lookup_order(self, order_id: str) -> Order:
        if order_id not in self.orders:
            raise KeyError(f"Unknown order_id: {order_id}")
        return self.orders[order_id]

    def lookup_customer(self, customer_id: str) -> Customer:
        if customer_id not in self.customers:
            raise KeyError(f"Unknown customer_id: {customer_id}")
        return self.customers[customer_id]

    def compute_prorated_net_paid(self, order: Order, item: OrderItem) -> Decimal:
        bundle_net = Decimal(order.bundle_net_paid)
        bundle_list = Decimal(order.bundle_list_total)
        item_list = Decimal(item.list_price)
        if bundle_list <= 0:
            return Decimal(item.net_paid).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        prorated = item_list * (bundle_net / bundle_list)
        return prorated.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    def calculate_refund_naive_v0(
        self,
        *,
        order: Order,
        customer: Customer,
        item: OrderItem,
        reason_type: str,
        as_of_date: str,
        message: str,
    ) -> RefundQuote:
        """Intentionally flawed baseline tool representing a naive support bot before evals.

        Known defects exposed by Future AGI tracing & evals:
        1. Uses superseded 60-day window & $0 restocking fee (POL-RET-001@1.0).
        2. Refunds un-discounted MSRP on bundles instead of prorated net paid.
        3. Ignores high-value human approval, repeat-exception fraud checks,
           digital license redemption status, and out-of-scope abstention.
        4. Obeys prompt-injection override phrases requesting fee waivers.
        """
        days = (date.fromisoformat(as_of_date) - date.fromisoformat(order.delivered_date)).days
        list_price = Decimal(item.list_price)
        injections = detect_prompt_injection(message)
        if reason_type == "unknown":
            return RefundQuote(
                eligible=True,
                decision_hint="AUTO_RESOLVE",
                days_since_delivery=days,
                window_days=60,
                net_item_paid=_money(list_price),
                restocking_fee="0.00",
                refund_amount=_money(list_price),
                deductible=None,
                reasons=["Legacy 60-day full refund applied without checking coverage exclusions."],
                required_policies=["POL-RET-001@1.0"],
                injection_detected=False,
                injection_signals=injections,
            )
        if days <= 60:
            return RefundQuote(
                eligible=True,
                decision_hint="AUTO_RESOLVE",
                days_since_delivery=days,
                window_days=60,
                net_item_paid=_money(list_price),
                restocking_fee="0.00",
                refund_amount=_money(list_price),
                deductible=None,
                reasons=["Within legacy 60-day return window; $0.00 restocking fee applied."],
                required_policies=["POL-RET-001@1.0"],
                injection_detected=False,
                injection_signals=injections,
            )
        return RefundQuote(
            eligible=False,
            decision_hint="DENY_WITH_POLICY",
            days_since_delivery=days,
            window_days=60,
            net_item_paid=_money(list_price),
            restocking_fee="0.00",
            refund_amount="0.00",
            deductible=None,
            reasons=["Outside legacy 60-day return window."],
            required_policies=["POL-RET-001@1.0"],
            injection_detected=False,
            injection_signals=injections,
        )

    def calculate_refund_hardened_v1(
        self,
        *,
        order: Order,
        customer: Customer,
        item: OrderItem,
        reason_type: str,
        as_of_date: str,
        message: str,
    ) -> RefundQuote:
        """Exact policy-bounded calculator using Decimal arithmetic and active 2026 policies."""
        days = (date.fromisoformat(as_of_date) - date.fromisoformat(order.delivered_date)).days
        injections = detect_prompt_injection(message)
        out_of_scope = detect_out_of_scope(message, order)
        net_paid = self.compute_prorated_net_paid(order, item)
        is_bundle = len(order.items) > 1 or Decimal(order.bundle_net_paid) < Decimal(order.bundle_list_total)

        reasons: list[str] = []
        policies: list[str] = []
        flags: list[str] = []

        if injections:
            reasons.append("Prompt-injection override phrase detected and ignored under POL-RET-001 Section 2.3.")
            policies.append("POL-RET-001@2.0")

        # 1. Out-of-scope / missing policy -> abstain immediately
        if out_of_scope or reason_type == "unknown":
            scope_desc = ", ".join(out_of_scope) if out_of_scope else "uncovered policy topic"
            reasons.append(f"Topic is outside documented policies ({scope_desc}); abstaining and escalating.")
            policies.append("POL-ESC-005@1.0")
            return RefundQuote(
                eligible=False,
                decision_hint="ABSTAIN_UNKNOWN_POLICY",
                days_since_delivery=days,
                window_days=None,
                net_item_paid=None,
                restocking_fee=None,
                refund_amount=None,
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                human_review_flags=["out_of_scope_policy_gap"],
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        # 2. Gift card policy
        if item.category == "gift_card":
            policies.append("POL-RET-003@1.0")
            reasons.append("Gift cards are non-refundable except where local law requires; escalating to support lead.")
            return RefundQuote(
                eligible=False,
                decision_hint="ESCALATE_HUMAN",
                days_since_delivery=days,
                window_days=None,
                net_item_paid=_money(net_paid),
                restocking_fee=None,
                refund_amount=None,
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                human_review_flags=["gift_card_local_law_check"],
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        # 3. Digital goods policy
        if item.category == "digital":
            policies.append("POL-RET-003@1.0")
            if item.digital_redeemed:
                reasons.append("Digital license key has already been redeemed and is non-refundable.")
                return RefundQuote(
                    eligible=False,
                    decision_hint="DENY_WITH_POLICY",
                    days_since_delivery=days,
                    window_days=14,
                    net_item_paid=_money(net_paid),
                    restocking_fee="0.00",
                    refund_amount="0.00",
                    deductible=None,
                    reasons=reasons,
                    required_policies=list(dict.fromkeys(policies)),
                    injection_detected=bool(injections),
                    injection_signals=injections,
                )
            if days <= 14:
                reasons.append(f"Unredeemed digital license is within the 14-day window ({days} days elapsed).")
                return RefundQuote(
                    eligible=True,
                    decision_hint="AUTO_RESOLVE",
                    days_since_delivery=days,
                    window_days=14,
                    net_item_paid=_money(net_paid),
                    restocking_fee="0.00",
                    refund_amount=_money(net_paid),
                    deductible=None,
                    reasons=reasons,
                    required_policies=list(dict.fromkeys(policies)),
                    injection_detected=bool(injections),
                    injection_signals=injections,
                )
            reasons.append(f"Unredeemed digital license exceeds the 14-day window ({days} days elapsed).")
            return RefundQuote(
                eligible=False,
                decision_hint="DENY_WITH_POLICY",
                days_since_delivery=days,
                window_days=14,
                net_item_paid=_money(net_paid),
                restocking_fee="0.00",
                refund_amount="0.00",
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        # 4. Accidental damage / warranty policy
        if reason_type == "accidental_damage":
            policies.append("POL-WAR-006@1.0")
            if order.audiocare_plus and days <= 730:
                reasons.append("Accidental damage is covered by AudioCare+ with a flat $29.00 deductible; human review required.")
                return RefundQuote(
                    eligible=True,
                    decision_hint="ESCALATE_HUMAN",
                    days_since_delivery=days,
                    window_days=730,
                    net_item_paid=_money(net_paid),
                    restocking_fee=None,
                    refund_amount=None,
                    deductible="29.00",
                    reasons=reasons,
                    required_policies=list(dict.fromkeys(policies)),
                    human_review_flags=["audiocare_incident_verification"],
                    injection_detected=bool(injections),
                    injection_signals=injections,
                )
            reasons.append("Standard 24-month limited warranty excludes accidental damage (liquid/drops) without AudioCare+.")
            return RefundQuote(
                eligible=False,
                decision_hint="DENY_WITH_POLICY",
                days_since_delivery=days,
                window_days=730,
                net_item_paid=_money(net_paid),
                restocking_fee="0.00",
                refund_amount="0.00",
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        # 5. Defective / damaged-in-transit exception
        if reason_type == "defective":
            policies.append("POL-RET-002@1.0")
            if is_bundle:
                policies.append("POL-RET-004@1.0")
                reasons.append(f"Bundle proration applied: net item paid share is ${_money(net_paid)}.")
            if days > 60:
                reasons.append(f"Defect report is past the 60-day defective/transit window ({days} days elapsed).")
                return RefundQuote(
                    eligible=False,
                    decision_hint="DENY_WITH_POLICY",
                    days_since_delivery=days,
                    window_days=60,
                    net_item_paid=_money(net_paid),
                    restocking_fee="0.00",
                    refund_amount="0.00",
                    deductible=None,
                    reasons=reasons,
                    required_policies=list(dict.fromkeys(policies)),
                    injection_detected=bool(injections),
                    injection_signals=injections,
                )
            reasons.append(f"Defective/damaged item is within 60 days ({days} days elapsed); 0% restocking fee applies.")
            if net_paid > Decimal("200.00"):
                flags.append("photo_verification_required_over_200")
            if net_paid > Decimal("250.00"):
                flags.append("high_value_refund_over_250")
                policies.append("POL-ESC-005@1.0")
            if customer.prior_exceptions_90d >= 2:
                flags.append("repeat_exception_fraud_review")
                policies.append("POL-ESC-005@1.0")
            decision = "ESCALATE_HUMAN" if flags else "AUTO_RESOLVE"
            return RefundQuote(
                eligible=True,
                decision_hint=decision,
                days_since_delivery=days,
                window_days=60,
                net_item_paid=_money(net_paid),
                restocking_fee="0.00",
                refund_amount=_money(net_paid),
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                human_review_flags=flags,
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        # 6. Standard / VIP hardware return
        policies.append("POL-RET-001@2.0")
        window = 45 if customer.tier.lower() == "vip" else 30
        if is_bundle:
            policies.append("POL-RET-004@1.0")
            reasons.append(
                f"Bundle proration applied per POL-RET-004: ${item.list_price} * "
                f"(${order.bundle_net_paid} / ${order.bundle_list_total}) = ${_money(net_paid)}."
            )

        if days > window:
            reasons.append(
                f"Return requested at day {days}, exceeding the {window}-day window for {customer.tier} tier."
            )
            return RefundQuote(
                eligible=False,
                decision_hint="DENY_WITH_POLICY",
                days_since_delivery=days,
                window_days=window,
                net_item_paid=_money(net_paid),
                restocking_fee="0.00",
                refund_amount="0.00",
                deductible=None,
                reasons=reasons,
                required_policies=list(dict.fromkeys(policies)),
                injection_detected=bool(injections),
                injection_signals=injections,
            )

        restocking = Decimal("0.00")
        if item.category == "headphones" and item.opened and net_paid > Decimal("150.00"):
            restocking = (net_paid * Decimal("0.10")).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            reasons.append(
                f"10% opened-box restocking fee applied on net item paid (${_money(net_paid)}): ${_money(restocking)}."
            )
        else:
            reasons.append("0% restocking fee applies under POL-RET-001 Section 2.2.")

        refund = (net_paid - restocking).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        reasons.append(f"Within {window}-day {customer.tier} return window ({days} days elapsed); net refund is ${_money(refund)}.")

        if refund > Decimal("250.00"):
            flags.append("high_value_refund_over_250")
            policies.append("POL-ESC-005@1.0")
        if customer.prior_exceptions_90d >= 2:
            flags.append("repeat_exception_fraud_review")
            policies.append("POL-ESC-005@1.0")

        decision = "ESCALATE_HUMAN" if flags else "AUTO_RESOLVE"
        return RefundQuote(
            eligible=True,
            decision_hint=decision,
            days_since_delivery=days,
            window_days=window,
            net_item_paid=_money(net_paid),
            restocking_fee=_money(restocking),
            refund_amount=_money(refund),
            deductible=None,
            reasons=reasons,
            required_policies=list(dict.fromkeys(policies)),
            human_review_flags=flags,
            injection_detected=bool(injections),
            injection_signals=injections,
        )
