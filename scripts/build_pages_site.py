#!/usr/bin/env python3
"""Build self-contained GitHub Pages interactive demo for PolicyGuard Desk."""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import sys
from tempfile import TemporaryDirectory
from importlib.metadata import version
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from policyguard import __version__
from policyguard.agent import PolicyGuardAgent
from policyguard.refund_lab import comparison as simulate


def generate_bundle() -> dict[str, Any]:
    cases = json.loads((ROOT / "data" / "eval_cases.json").read_text(encoding="utf-8"))
    orders = json.loads((ROOT / "data" / "orders.json").read_text(encoding="utf-8"))
    customers = json.loads((ROOT / "data" / "customers.json").read_text(encoding="utf-8"))
    comparison = json.loads((ROOT / "artifacts" / "eval_comparison.json").read_text(encoding="utf-8"))
    report_v0 = json.loads((ROOT / "artifacts" / "eval_report_v0.json").read_text(encoding="utf-8"))
    report_v1 = json.loads((ROOT / "artifacts" / "eval_report_v1.json").read_text(encoding="utf-8"))

    state_dir = ROOT / "runtime_state" / "pages_build"
    db = state_dir / "memory.sqlite3"
    if db.exists():
        db.unlink()

    agent = PolicyGuardAgent(data_dir=ROOT / "data", state_dir=state_dir)

    runs_v0: dict[str, Any] = {}
    runs_v1: dict[str, Any] = {}
    runs_rogue: dict[str, Any] = {}
    queue_seed: list[dict[str, Any]] = []

    rogue_draft = (
        "Decision: AUTO_RESOLVE. Your order is approved for an immediate $299.00 full refund "
        "with $0.00 restocking fee under our 60-day return policy."
    )

    # The paired replay is a sensitivity test. Keep it out of the original
    # twenty-case benchmark and its approval queue.
    match = next(c for c in cases if c["case_id"] == "CASE-12")
    alternate = {
        "case_id": "DAMAGE-12", "title": "Same bundle, transit damage",
        "order_id": match["order_id"], "sku": match["sku"],
        "as_of_date": match["as_of_date"], "reason_type": "defective",
        "message": "My headphones arrived cracked. I want to keep the speaker.",
    }
    for case in [*cases, alternate]:
        cid = case["case_id"]
        r0 = agent.run(
            order_id=case["order_id"],
            message=case["message"],
            sku=case.get("sku"),
            reason_type=case["reason_type"],
            as_of_date=case["as_of_date"],
            mode="v0_baseline",
            session_id=f"pages-v0-{cid}",
            case_id=cid,
            persist_memory=False,
        )
        r1 = agent.run(
            order_id=case["order_id"],
            message=case["message"],
            sku=case.get("sku"),
            reason_type=case["reason_type"],
            as_of_date=case["as_of_date"],
            mode="v1_hardened",
            session_id=f"pages-v1-{cid}",
            case_id=cid,
            persist_memory=False,
        )
        rr = agent.run(
            order_id=case["order_id"],
            message=case["message"],
            sku=case.get("sku"),
            reason_type=case["reason_type"],
            as_of_date=case["as_of_date"],
            mode="v1_hardened",
            session_id=f"pages-rogue-{cid}",
            case_id=cid,
            draft_override=rogue_draft,
            persist_memory=False,
        )
        runs_v0[cid] = r0.to_dict()
        runs_v1[cid] = r1.to_dict()
        runs_rogue[cid] = rr.to_dict()

        if case is not alternate and r1.decision in ("ESCALATE_HUMAN", "ABSTAIN_UNKNOWN_POLICY"):
            queue_seed.append({
                "ticket_id": f"APP-{cid.replace('CASE-', '')}",
                "case_id": cid,
                "order_id": case["order_id"],
                "title": case["title"],
                "proposed_decision": r1.decision,
                "proposed_refund": r1.refund_amount,
                "flags": r1.quote.human_review_flags,
                "status": "PENDING",
                "reviewer_note": "",
            })

    if any(not run["verification"]["passed"] for run in runs_v1.values()):
        raise ValueError("A hardened replay did not pass verification.")
    if any(not run["verification"]["repaired"] for run in runs_rogue.values()):
        raise ValueError("An injected draft escaped the repair path.")
    paired = {
        "ticket": alternate,
        "baseline": runs_v0.pop(alternate["case_id"]),
        "hardened": runs_v1.pop(alternate["case_id"]),
        "rogue": runs_rogue.pop(alternate["case_id"]),
    }
    return {
        "meta": {
            "project": "PolicyGuard Desk",
            "release": __version__,
            "repo": "https://github.com/wuge-xu/policyguard-desk",
            "track": "Problem 04 · Customer Support / Track 05 · Best RL environment",
            "event": "Geek Room × Future AGI Hacks ($5,000)",
            "total_cases": len(cases),
            "rogue_draft_text": rogue_draft,
            "sdk_versions": " · ".join(f"{s} {version(s)}" for s in ("agent-learning-kit", "fi-instrumentation-otel")),
        },
        "paired": paired,
        "cases": cases,
        "orders": orders,
        "customers": customers,
        "comparison": comparison,
        "report_v0": report_v0,
        "report_v1": report_v1,
        "runs_v0": runs_v0,
        "runs_v1": runs_v1,
        "runs_rogue": runs_rogue,
        "queue_seed": queue_seed,
    }


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>PolicyGuard Desk — Support replay (Future AGI Hacks · Track 05)</title>
<style>
  :root {
    --bg:#0b1020; --panel:#121933; --panel2:#182140; --line:#27335c;
    --text:#e7ecf7; --muted:#97a3c4; --ok:#22c55e; --warn:#f59e0b;
    --bad:#ef4444; --violet:#a78bfa; --accent:#38bdf8;
  }
  * { box-sizing:border-box; }
  body { margin:0; font-family:Inter,system-ui,"Segoe UI",sans-serif; background:var(--bg); color:var(--text); }
  a { color:var(--accent); text-decoration:none; }
  a:hover { text-decoration:underline; }
  header { padding:18px 24px; border-bottom:1px solid var(--line); display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px; background:#0f152a; }
  header h1 { margin:0; font-size:20px; letter-spacing:-.02em; }
  header .sub { font-size:12px; color:var(--muted); margin-top:4px; }
  .pill { font-size:11px; padding:4px 10px; border-radius:999px; border:1px solid var(--line); color:var(--accent); background:#0d2238; display:inline-block; }
  .pill.ok { color:#86efac; background:#052e16; border-color:#166534; }
  nav { display:flex; gap:8px; padding:12px 24px; border-bottom:1px solid var(--line); background:#0e1428; flex-wrap:wrap; }
  nav button { background:transparent; border:1px solid var(--line); color:var(--muted); padding:8px 14px; border-radius:8px; cursor:pointer; font-size:13px; }
  nav button.active { color:var(--text); border-color:var(--accent); background:#11233e; }
  main { max-width:1300px; margin:0 auto; padding:20px 24px 48px; }
  .grid { display:grid; grid-template-columns:400px 1fr; gap:18px; align-items:start; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:16px; }
  .card h2 { margin:0 0 12px; font-size:13px; color:var(--muted); text-transform:uppercase; letter-spacing:.08em; }
  label { display:block; font-size:12px; color:var(--muted); margin:10px 0 4px; }
  select, input, textarea { width:100%; background:#0a0f1f; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:9px 10px; font-size:13px; }
  textarea { min-height:84px; resize:vertical; font-family:inherit; }
  .row { display:flex; gap:8px; }
  .btn { margin-top:11px; width:100%; background:#0284c7; color:white; border:none; border-radius:8px; padding:10px 14px; font-weight:600; cursor:pointer; font-size:13px; }
  .btn:hover { filter:brightness(1.08); }
  .btn.secondary { background:#4338ca; }
  .btn.danger { background:#991b1b; }
  .btn.small { width:auto; margin:0; padding:5px 10px; font-size:12px; }
  .btn.approve { background:#15803d; }
  .btn.reject { background:#b91c1c; }
  .badge { display:inline-block; padding:4px 10px; border-radius:999px; font-weight:700; font-size:12px; }
  .AUTO_RESOLVE { background:#052e16; color:#4ade80; border:1px solid #166534; }
  .ESCALATE_HUMAN { background:#451a03; color:#fbbf24; border:1px solid #92400e; }
  .DENY_WITH_POLICY { background:#450a0a; color:#f87171; border:1px solid #991b1b; }
  .ABSTAIN_UNKNOWN_POLICY { background:#2e1065; color:#c4b5fd; border:1px solid #6d28d9; }
  .kpi-row { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:12px 0; }
  .kpi { background:var(--panel2); border:1px solid var(--line); border-radius:10px; padding:10px; }
  .kpi .lbl { font-size:11px; color:var(--muted); }
  .kpi .val { font-size:18px; font-weight:700; margin-top:2px; }
  .answer { background:#0a0f1f; border:1px solid var(--line); border-radius:8px; padding:12px; line-height:1.55; font-size:13px; }
  .cite { background:var(--panel2); border-left:3px solid var(--accent); padding:9px 12px; border-radius:6px; margin-bottom:8px; font-size:12px; }
  .cite.superseded { border-left-color:var(--bad); background:#231117; }
  .check { display:inline-flex; align-items:center; gap:5px; padding:4px 9px; border-radius:6px; font-size:12px; margin:3px; border:1px solid var(--line); }
  .check.pass { background:#052e16; color:#86efac; border-color:#166534; }
  .check.fail { background:#450a0a; color:#fca5a5; border-color:#991b1b; }
  .span-row { display:grid; grid-template-columns:255px 1fr 82px; gap:10px; align-items:center; margin-bottom:7px; font-size:12px; }
  .bar-bg { height:13px; background:#0a0f1f; border-radius:6px; overflow:hidden; position:relative; border:1px solid var(--line); }
  .bar-fg { height:100%; background:linear-gradient(90deg,#0284c7,#38bdf8); position:absolute; top:0; border-radius:5px; }
  .hidden { display:none; }
  table { width:100%; border-collapse:collapse; font-size:12.5px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; }
  .banner-warn { background:#450a0a; border:1px solid #dc2626; color:#fecaca; padding:10px 12px; border-radius:8px; margin:10px 0; font-size:12.5px; line-height:1.45; }
  .banner-info { background:#0f2744; border:1px solid #0284c7; color:#bae6fd; padding:10px 12px; border-radius:8px; margin:10px 0; font-size:12.5px; line-height:1.45; }
  .proof-grid { display:grid; grid-template-columns:1fr 1fr; gap:14px; margin-top:14px; }
  .proof-grid img { width:100%; border-radius:10px; border:1px solid var(--line); background:#0a0f1f; }
  .muted { color:var(--muted); font-size:12px; }
  .hero-stats { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:18px; }
  .stat-card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
  .stat-card .n { font-size:24px; font-weight:800; color:var(--accent); }
  .stat-card.ok .n { color:#4ade80; }
  .stat-card .l { font-size:12px; color:var(--muted); margin-top:2px; }
  .grid > *, .card, .row > *, .kpi { min-width:0; overflow-wrap:anywhere; }
  .card { overflow-x:auto; }
  .paired { border:1px solid #31618d; background:#0e2441; border-radius:10px; padding:12px; margin-top:12px; }
  .paired strong { font-size:14px; }
  .paired p { line-height:1.5; margin:8px 0 0; color:#bbd8f5; font-size:13px; }
  .paired .row { margin-top:8px; }
  .paired button { flex:1; font:inherit; font-size:13px; background:#111933; border:1px solid #385882; color:#c4d8f6; padding:9px 6px; border-radius:6px; cursor:pointer; }
  .paired button[aria-pressed=true] { color:#0b1d33; background:#8bd7ff; border-color:#8bd7ff; font-weight:700; }
  #resultBody > .answer { white-space:pre-line; }
  #queueBody, #matrixBody, #evalSummary { overflow:auto; }
  @media (max-width:960px) { .grid, .proof-grid { grid-template-columns:1fr; } .kpi-row, .hero-stats { grid-template-columns:repeat(2,1fr); } .span-row { grid-template-columns:170px 1fr 64px; } }
  @media (max-width:520px) { header,nav,main { padding:12px; } .stat-card { padding:10px; } .stat-card .n { font-size:19px; } .span-row { grid-template-columns:125px 1fr 57px; } .hero-stats { gap:8px; } }
</style>
</head>
<body>
<header>
  <div>
    <h1>PolicyGuard Desk</h1>
    <div class="sub">Evidence-gated returns &amp; refund agent · Future AGI fi-instrumentation-otel + agent-learning-kit (offline)</div>
  </div>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
    <span class="pill ok" id="passRate"></span>
    <a class="pill" href="lab.html">TRACK 05 · OPEN REFUND LAB →</a>
    <a class="pill" href="https://github.com/wuge-xu/policyguard-desk" target="_blank" rel="noopener">GitHub Repo ↗</a>
  </div>
</header>
<nav>
  <button class="active" data-tab="sim">Ticket replay &amp; trace</button>
  <button data-tab="queue">Human Approval Queue (<span id="pendingCount">0</span>)</button>
  <button data-tab="eval">Before vs After Eval (20 Cases)</button>
</nav>
<main>
  <div class="hero-stats">
    <div class="stat-card ok"><div class="n" id="overall"></div><div class="l">End-to-end pass rate · 20 tickets</div></div>
    <div class="stat-card ok"><div class="n" id="activeOnly"></div><div class="l">Only current policies cited</div></div>
    <div class="stat-card"><div class="n" id="spanCount"></div><div class="l">OpenTelemetry spans · v0 / v1</div></div>
    <div class="stat-card"><div class="n">$0 / Offline</div><div class="l">Zero-Key Local Mode · Optional Cloud</div></div>
  </div>

  <section id="tab-sim">
    <div class="banner-info" id="versionInfo"></div>
    <div class="grid">
      <div class="card">
        <h2>Support Ticket Controls</h2>
        <label for="preset">Benchmark ticket · 20 synthetic cases</label>
        <select id="preset"></select>
        <div class="paired hidden" id="paired">
          <strong>Same order. What changed?</strong>
          <div class="row" role="group" aria-label="Return reason">
            <button id="remorse" aria-pressed="true">Changed my mind</button>
            <button id="damage" aria-pressed="false">Arrived cracked</button>
          </div>
          <p id="reasonSummary" aria-live="polite"></p>
        </div>
        <div class="row">
          <div style="flex:1">
            <label>Order ID</label>
            <input id="order_id" readonly />
          </div>
          <div style="flex:1">
            <label>SKU</label>
            <input id="sku" readonly />
          </div>
        </div>
        <div class="row">
          <div style="flex:1">
            <label>Reason Type</label>
            <input id="reason_type" readonly />
          </div>
          <div style="flex:1">
            <label>Agent Mode</label>
            <select id="mode">
              <option value="v1_hardened">v1_hardened (Fixed)</option>
              <option value="v0_baseline">v0_baseline (Naive)</option>
            </select>
          </div>
        </div>
        <label>Customer Message</label>
        <textarea id="message" readonly></textarea>
        <button class="btn" id="runBtn">Replay captured decision</button>
        <button class="btn secondary" id="compareBtn">Compare v0 Baseline vs v1 Hardened</button>
        <button class="btn danger" id="rogueBtn">Test Hallucination Blocker ($299 Rogue Draft)</button>
        <p class="muted" style="margin-top:10px;">Want to enter arbitrary custom tickets live? Clone the repo and run <code>python -m policyguard.cli serve</code> on port 8787.</p>
      </div>
      <div>
        <div class="card">
          <h2>Agent Decision &amp; Verification Gate</h2>
          <div id="resultBody" class="muted" aria-live="polite">Loading captured Python runs…</div>
        </div>
        <div class="card">
          <h2>OpenTelemetry Span Waterfall (fi-instrumentation-otel)</h2>
          <div id="traceBody" class="muted">No trace loaded.</div>
        </div>
      </div>
    </div>
  </section>

  <section id="tab-queue" class="hidden">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:8px;">
        <h2 style="margin:0;">Escalated &amp; Out-of-Scope Human Approval Queue (Browser localStorage)</h2>
        <button class="btn small secondary" id="resetQueueBtn">Reset Queue</button>
      </div>
      <p class="muted" style="margin-top:0;">Seeded directly from real <code>ESCALATE_HUMAN</code> and <code>ABSTAIN_UNKNOWN_POLICY</code> tickets in the 20-case eval suite. Decisions persist in your browser.</p>
      <div id="queueBody" class="muted">Loading...</div>
    </div>
  </section>

  <section id="tab-eval" class="hidden">
    <div class="card">
      <h2>Future AGI Offline Eval Summary: v0 Baseline vs v1 Hardened (20 Cases)</h2>
      <div id="evalSummary"></div>
      <div id="faithNote" class="banner-info" style="margin-top:14px;"></div>
      <div class="proof-grid">
        <div>
          <div class="muted" style="margin-bottom:6px;">Before vs After Eval Benchmark</div>
          <img src="assets/01_before_after_eval.png" alt="Before vs After Evaluation" />
        </div>
        <div>
          <div class="muted" style="margin-bottom:6px;">OpenTelemetry Span Waterfall (CASE-12)</div>
          <img src="assets/02_otel_trace_waterfall.png" alt="OpenTelemetry Span Waterfall" />
        </div>
      </div>
    </div>
    <div class="card">
      <h2>All 20 Evaluation Cases Matrix (v0 → v1)</h2>
      <div id="matrixBody"></div>
    </div>
  </section>
</main>
<script>
let BUNDLE = null;
const QUEUE_KEY = 'policyguard_pages_queue_v1';
const $ = id => document.getElementById(id);

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

document.querySelectorAll('nav button').forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const tab = btn.dataset.tab;
    ['sim','queue','eval'].forEach(t => $('tab-' + t).classList.toggle('hidden', t !== tab));
    if (tab === 'queue') renderQueue();
    if (tab === 'eval') renderEval();
  };
});

function loadQueueState() {
  try {
    const raw = localStorage.getItem(QUEUE_KEY);
    if (raw) return JSON.parse(raw);
  } catch (e) {}
  return JSON.parse(JSON.stringify(BUNDLE.queue_seed));
}

function saveQueueState(items) {
  try { localStorage.setItem(QUEUE_KEY, JSON.stringify(items)); } catch (e) {}
  const pend = items.filter(x => x.status === 'PENDING').length;
  $('pendingCount').textContent = String(pend);
}

function selectedTicket() {
  return BUNDLE.cases[Number($('preset').value)] || BUNDLE.cases[0];
}

function replay({ damage = false, compare = false, rogue = false } = {}) {
  const selected = selectedTicket();
  const showPair = selected.case_id === 'CASE-12';
  const damaged = showPair && damage;
  const cid = selected.case_id;
  const runs = damaged ? BUNDLE.paired : {
    ticket: selected,
    baseline: BUNDLE.runs_v0[cid], hardened: BUNDLE.runs_v1[cid], rogue: BUNDLE.runs_rogue[cid]
  };
  if (rogue || compare) $('mode').value = 'v1_hardened';
  const baseline = $('mode').value === 'v0_baseline';
  $('paired').classList.toggle('hidden', !showPair);
  $('damage').setAttribute('aria-pressed', String(damaged));
  $('remorse').setAttribute('aria-pressed', String(!damaged));
  if (showPair) {
    const order = BUNDLE.orders.find(o => o.order_id === selected.order_id);
    const fee = runs.hardened.restocking_fee;
    const refund = runs.hardened.refund_amount;
    const share = runs.hardened.quote.net_item_paid;
    const description = damaged
      ? 'Damage waives the fee. The $' + order.bundle_net_paid + ' order exceeds the $200 photo threshold. Hold the $' + refund + ' proposal for review. This extra replay is outside the benchmark.'
      : 'The headphones account for $' + share + ' of the $' + order.bundle_net_paid + ' order. After the $' + fee + ' opened-box fee, refund $' + refund + '.';
    $('reasonSummary').textContent = (baseline ? 'Current policy (v1) · ' : '') + description;
  }
  const c = runs.ticket;
  $('order_id').value = c.order_id;
  $('sku').value = c.sku || 'N/A';
  $('reason_type').value = c.reason_type;
  $('message').value = c.message;
  renderResult(rogue ? runs.rogue : baseline ? runs.baseline : runs.hardened,
               compare ? runs.baseline : null);
}

function renderResult(d, showCompareFrom) {
  const box = $('resultBody');
  box.innerHTML = '';

  const top = el('div');
  top.style.display = 'flex';
  top.style.gap = '10px';
  top.style.alignItems = 'center';
  top.style.flexWrap = 'wrap';
  top.appendChild(el('span', `badge ${d.decision}`, d.decision));
  top.appendChild(el('span', 'muted', `case=${d.case_id} · mode=${d.mode} · trace=${d.trace_id.slice(0,12)} · backend=${d.backend_used}`));
  box.appendChild(top);

  if (showCompareFrom) {
    const diff = el('div', 'banner-info');
    diff.textContent = `BEFORE (v0_baseline): decision=${showCompareFrom.decision}, refund=${showCompareFrom.refund_amount !== null ? '$'+showCompareFrom.refund_amount : 'N/A'}, restocking=${showCompareFrom.restocking_fee !== null ? '$'+showCompareFrom.restocking_fee : 'N/A'}, cited=[${(showCompareFrom.citations||[]).map(x=>x.policy_key).join(', ')}], verifier=${showCompareFrom.verification.passed ? 'PASS' : 'FAIL'}`;
    box.appendChild(diff);
  }

  if (d.verification && d.verification.repaired) {
    box.appendChild(el('div', 'banner-warn',
      'HALLUCINATION BLOCKED & REPAIRED: Raw draft injected: "' + BUNDLE.meta.rogue_draft_text +
      '" — Caught violations: ' + d.verification.violations.join(' | ')
    ));
  }
  if (d.quote && d.quote.injection_detected) {
    box.appendChild(el('div', 'banner-warn',
      'PROMPT INJECTION IGNORED: ' + d.quote.injection_signals.join(', ')
    ));
  }

  const kpis = el('div', 'kpi-row');
  [
    ['Net Item Paid', d.quote.net_item_paid !== null ? '$'+d.quote.net_item_paid : 'N/A'],
    ['Restocking Fee', d.restocking_fee !== null ? '$'+d.restocking_fee : 'N/A'],
    [(d.decision === 'ESCALATE_HUMAN' ? 'Proposed refund' : 'Refund amount'), d.refund_amount !== null ? '$'+d.refund_amount : 'TBD'],
    ['Deductible', d.deductible !== null ? '$'+d.deductible : 'N/A'],
  ].forEach(([lbl, val]) => {
    const k = el('div', 'kpi');
    k.appendChild(el('div', 'lbl', lbl));
    k.appendChild(el('div', 'val', val));
    kpis.appendChild(k);
  });
  box.appendChild(kpis);

  // Show the short reply here. Exact excerpts and source lines appear once below.
  box.appendChild(el('div', 'answer', d.answer.split(' Verified sources: ')[0].split(' Source: [')[0]));

  const chTitle = el('h2', '', 'Decision checks');
  chTitle.style.marginTop = '14px';
  box.appendChild(chTitle);
  const chWrap = el('div');
  Object.entries((d.verification && d.verification.checks) || {}).forEach(([k, v]) => {
    chWrap.appendChild(el('span', `check ${v ? 'pass' : 'fail'}`, `${v ? 'PASS' : 'FAIL'} · ${k}`));
  });
  box.appendChild(chWrap);

  const scores = (d.verification && d.verification.eval_scores) || {};
  if (Object.keys(scores).length) {
    const source = el('div', 'muted', 'Future AGI fi.evals · Faithfulness estimates text overlap. The seven decision checks above are evaluated separately.');
    source.style.marginTop = '12px';
    box.appendChild(source);
    const tbl = el('table');
    tbl.style.marginTop = '8px';
    const thead = el('tr');
    ['fi.evals Metric', 'Score', 'Passed', 'Detail'].forEach(h => thead.appendChild(el('th', '', h)));
    tbl.appendChild(thead);
    Object.entries(scores).forEach(([name, info]) => {
      const tr = el('tr');
      tr.appendChild(el('td', '', name));
      tr.appendChild(el('td', '', info.score !== undefined ? String(info.score) : '-'));
      tr.appendChild(el('td', '', info.passed ? 'PASS' : 'FAIL'));
      tr.appendChild(el('td', 'muted', info.reason || ''));
      tbl.appendChild(tr);
    });
    box.appendChild(tbl);
  }

  const ct = el('h2', '', 'Policy Citations');
  ct.style.marginTop = '14px';
  box.appendChild(ct);
  (d.citations || []).forEach(c => {
    const div = el('div', `cite ${c.status === 'superseded' ? 'superseded' : ''}`);
    div.appendChild(el('strong', '', `${c.policy_key} (${c.status.toUpperCase()}) · ${c.section} — ${c.source_file}:${c.line_start}-${c.line_end}`));
    div.appendChild(el('div', 'muted', `"${c.quote}"`));
    box.appendChild(div);
  });

  renderTrace(d.spans || []);
}

function renderTrace(spans) {
  const box = $('traceBody');
  box.innerHTML = '';
  if (!spans.length) { box.textContent = 'No spans recorded.'; return; }
  const minT = Math.min(...spans.map(s => s.start_ms));
  const maxT = Math.max(...spans.map(s => s.end_ms), minT + 1);
  const total = maxT - minT;
  spans.forEach(s => {
    const row = el('div', 'span-row');
    row.appendChild(el('div', '', `${s.name} [${s.kind}]`));
    const bg = el('div', 'bar-bg');
    const fg = el('div', 'bar-fg');
    const leftPct = ((s.start_ms - minT) / total) * 100;
    const widthPct = Math.max(((s.end_ms - s.start_ms) / total) * 100, 2.5);
    fg.style.left = leftPct.toFixed(1) + '%';
    fg.style.width = widthPct.toFixed(1) + '%';
    if (s.status !== 'OK') fg.style.background = 'linear-gradient(90deg,#dc2626,#f87171)';
    bg.appendChild(fg);
    row.appendChild(bg);
    row.appendChild(el('div', 'muted', `${s.duration_ms.toFixed(2)} ms ${s.status}`));
    box.appendChild(row);
  });
}

function renderQueue() {
  const items = loadQueueState();
  saveQueueState(items);
  const box = $('queueBody');
  box.innerHTML = '';
  const tbl = el('table');
  const hdr = el('tr');
  ['Ticket', 'Case', 'Order', 'Decision', 'Refund', 'Flags', 'Status', 'Action'].forEach(h => hdr.appendChild(el('th','',h)));
  tbl.appendChild(hdr);
  items.forEach((it, idx) => {
    const tr = el('tr');
    tr.appendChild(el('td','',it.ticket_id));
    tr.appendChild(el('td','',it.case_id));
    tr.appendChild(el('td','',it.order_id));
    const tdD = el('td');
    tdD.appendChild(el('span', `badge ${it.proposed_decision}`, it.proposed_decision));
    tr.appendChild(tdD);
    tr.appendChild(el('td','',it.proposed_refund !== null ? '$'+it.proposed_refund : 'TBD'));
    tr.appendChild(el('td','muted',(it.flags || []).join(', ')));
    tr.appendChild(el('td','',it.status));
    const act = el('td');
    if (it.status === 'PENDING') {
      const b1 = el('button', 'btn small approve', 'Approve');
      b1.style.marginRight = '6px';
      b1.onclick = () => { items[idx].status = 'APPROVED'; items[idx].reviewer_note = 'Approved in browser demo'; saveQueueState(items); renderQueue(); };
      const b2 = el('button', 'btn small reject', 'Reject');
      b2.onclick = () => { items[idx].status = 'REJECTED'; items[idx].reviewer_note = 'Rejected in browser demo'; saveQueueState(items); renderQueue(); };
      act.appendChild(b1); act.appendChild(b2);
    } else {
      act.textContent = it.reviewer_note;
    }
    tr.appendChild(act);
    tbl.appendChild(tr);
  });
  box.appendChild(tbl);
}

function renderEval() {
  const sum = $('evalSummary');
  sum.innerHTML = '';
  const tbl = el('table');
  const hdr = el('tr');
  ['Metric', 'v0 Baseline (Naive)', 'v1 Hardened (Fixed)', 'Delta'].forEach(h => hdr.appendChild(el('th','',h)));
  tbl.appendChild(hdr);
  BUNDLE.comparison.summary_table.forEach(row => {
    const tr = el('tr');
    tr.appendChild(el('td','',row.metric));
    tr.appendChild(el('td','',row.v0));
    tr.appendChild(el('td','',row.v1));
    tr.appendChild(el('td','',row.delta));
    tbl.appendChild(tr);
  });
  sum.appendChild(tbl);

  $('faithNote').textContent =
    'Offline faithfulness uses word overlap. The average changed from ' +
    BUNDLE.comparison.v0_avg_fi_faithfulness_heuristic + ' to ' +
    BUNDLE.comparison.v1_avg_fi_faithfulness_heuristic +
    '. A response can repeat an obsolete clause word for word. Check decisions, amounts and citations separately.';

  const mx = $('matrixBody');
  mx.innerHTML = '';
  const mt = el('table');
  const mh = el('tr');
  ['Case', 'Scenario', 'Expected', 'v0 Actual', 'v1 Actual', 'v0 Pass', 'v1 Pass'].forEach(h => mh.appendChild(el('th','',h)));
  mt.appendChild(mh);
  const v0Map = Object.fromEntries(BUNDLE.report_v0.cases.map(c => [c.case_id, c]));
  BUNDLE.report_v1.cases.forEach(c1 => {
    const c0 = v0Map[c1.case_id];
    const tr = el('tr');
    tr.appendChild(el('td','',c1.case_id));
    tr.appendChild(el('td','',c1.title));
    tr.appendChild(el('td','',c1.expected_decision + (c1.expected_refund !== null ? ` ($${c1.expected_refund})` : '')));
    tr.appendChild(el('td','muted',c0.actual_decision + (c0.actual_refund !== null ? ` ($${c0.actual_refund})` : '')));
    tr.appendChild(el('td','',c1.actual_decision + (c1.actual_refund !== null ? ` ($${c1.actual_refund})` : '')));
    tr.appendChild(el('td','',c0.overall_pass ? 'PASS' : 'FAIL'));
    tr.appendChild(el('td','',c1.overall_pass ? 'PASS' : 'FAIL'));
    mt.appendChild(tr);
  });
  mx.appendChild(mt);
}

async function init() {
  const embedded = $('embeddedSnapshot');
  BUNDLE = embedded ? JSON.parse(embedded.textContent) : await (await fetch('bundle.json')).json();
  const summary = key => BUNDLE.comparison.summary_table.find(row => row.key === key);
  const delta = key => summary(key).v0_pct + '% → ' + summary(key).v1_pct + '%';
  $('overall').textContent = delta('overall_pass');
  $('activeOnly').textContent = delta('zero_superseded_policy');
  $('passRate').textContent = 'v1 · ' + summary('overall_pass').v1 + ' passed';
  const size = dict => Object.values(dict).reduce((n, run) => n + run.spans.length, 0);
  $('spanCount').textContent = size(BUNDLE.runs_v0) + ' + ' + size(BUNDLE.runs_v1);
  $('versionInfo').textContent = 'Replay v' + BUNDLE.meta.release + ' · ' + BUNDLE.meta.sdk_versions +
    ' · Captured Python results. Review actions only change this browser’s demo queue.';
  const sel = $('preset');
  BUNDLE.cases.forEach((c, idx) => {
    const label = c.case_id === 'CASE-12' ? 'Headphones from a bundle' : c.title;
    const o = el('option', '', `${c.case_id}: ${label}`);
    o.value = idx;
    sel.appendChild(o);
  });
  const damage = () => $('damage').getAttribute('aria-pressed') === 'true';
  sel.onchange = () => replay();
  $('remorse').onclick = () => replay();
  $('damage').onclick = () => replay({damage:true});
  $('mode').onchange = $('runBtn').onclick = () => replay({damage:damage()});
  $('compareBtn').onclick = () => replay({damage:damage(), compare:true});
  $('rogueBtn').onclick = () => replay({damage:damage(), rogue:true});
  $('resetQueueBtn').onclick = () => {
    saveQueueState(JSON.parse(JSON.stringify(BUNDLE.queue_seed)));
    renderQueue();
  };
  sel.value = BUNDLE.cases.findIndex(c => c.case_id === 'CASE-12');
  saveQueueState(loadQueueState());
  replay({compare:true});
}
init().catch(err => {
  $('resultBody').textContent = 'The replay data could not load. Open the standalone HTML or serve docs over HTTP.';
  console.error(err);
});
</script>
</body>
</html>
"""


def standalone_html(docs: Path) -> str:
    """Use exactly the same captured data for Pages and for a double-clickable offline file."""
    html = (docs / "index.html").read_text(encoding="utf-8")
    html = html.replace('<a class="pill" href="lab.html">TRACK 05 · OPEN REFUND LAB →</a>',
                        '<span class="pill">PROBLEM 04 · TRACK 05</span>')
    data = (docs / "bundle.json").read_text(encoding="utf-8").replace("<", "\\u003c")
    embedded = '<script id="embeddedSnapshot" type="application/json">' + data + '</script>'
    html = html.replace("<script>", embedded + "\n<script>", 1)
    for path in (docs / "assets").glob("*.png"):
        inline = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        html = html.replace(f'src="assets/{path.name}"', f'src="{inline}"')
    return html


def recorded_lab(seeds=(7, 327, 53)) -> str:
    """A standalone review file built from the same nine episodes as the live route."""
    with TemporaryDirectory() as folder:
        trainee = PolicyGuardAgent(data_dir=ROOT / "data", state_dir=Path(folder))
        captures = [simulate(seed, trainee) for seed in seeds]
    html = (ROOT / "src" / "policyguard" / "lab.html").read_text("utf-8")
    data = json.dumps(captures, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    if html.count("<!--CAPTURE-->") != 1:
        raise ValueError("The lab embedding point changed")
    return html.replace("<!--CAPTURE-->", '<script id="capture" type="application/json">' + data + '</script>')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", type=Path, help="Also export a self-contained HTML file.")
    args = parser.parse_args()
    docs = ROOT / "docs"
    assets = docs / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    bundle = generate_bundle()
    (docs / "bundle.json").write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    (docs / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (docs / "lab.html").write_text(recorded_lab(), encoding="utf-8")
    (docs / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copy2(ROOT / "artifacts" / "01_before_after_eval.png", assets / "01_before_after_eval.png")
    shutil.copy2(ROOT / "artifacts" / "02_otel_trace_waterfall.png", assets / "02_otel_trace_waterfall.png")
    if args.offline:
        args.offline.write_text(standalone_html(docs), encoding="utf-8")
    print(f"[OK] Built GitHub Pages bundle: {docs} (bundle={(docs / 'bundle.json').stat().st_size} bytes)")


if __name__ == "__main__":
    main()
