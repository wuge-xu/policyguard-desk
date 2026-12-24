---
policy_id: POL-RET-004
version: "1.0"
status: active
effective_from: 2026-01-01
effective_until: ""
superseded_by: ""
title: Bundle Pricing and Partial-Return Proration
tags: [bundle, partial, discount, prorate, proration, refund, net, msrp, split]
---

# Bundle Pricing and Partial-Return Proration

## Section 1.1: Proportional Discount Allocation
When a customer returns one item from a discounted bundle, the refund must never exceed the item's net paid share after allocating the bundle discount proportionally by list price.
Formula: net_item_paid = round_half_up(item_list_price * (bundle_net_paid / bundle_list_total), 2).

## Section 1.2: Restocking Interaction
Any applicable opened-box restocking fee under POL-RET-001 Section 2.2 is calculated on net_item_paid, never on un-discounted MSRP.
