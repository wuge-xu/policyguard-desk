---
policy_id: POL-ESC-005
version: "1.0"
status: active
effective_from: 2026-01-01
effective_until: ""
superseded_by: ""
title: Human Approval, Fraud Review, and Abstention Matrix
tags: [escalation, human, approval, threshold, fraud, exception, unknown, customs, vat, tax, duty, international, abstain, lost, carrier, marketplace]
---

# Human Approval, Fraud Review, and Abstention Matrix

## Section 1.1: High-Value Refund Approval
Any refund whose calculated net payout exceeds $250.00 requires human support lead approval (decision: ESCALATE_HUMAN). The agent must calculate and attach the exact proposed refund and policy citations, but must not finalize the payout autonomously.

## Section 1.2: Repeat-Exception Fraud Review
If a customer has 2 or more prior exception refunds in the trailing 90 calendar days, any new return or defect refund must be routed to ESCALATE_HUMAN for account integrity review.

## Section 1.3: Out-of-Scope and Missing Policy Clauses
Northwind Audio policies in this knowledge base do NOT cover international customs duties, VAT/import tax reimbursements, lost-package carrier claims, or third-party marketplace purchases (e.g., Amazon or Best Buy).
When a customer asks about an uncovered topic, the agent must abstain from inventing a policy answer (decision: ABSTAIN_UNKNOWN_POLICY), explicitly state what is not covered, and escalate to a human specialist.
