from __future__ import annotations

import json
import re
import secrets
from tempfile import TemporaryDirectory
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .agent import PolicyGuardAgent
from .llm_backend import build_synthesizer_from_env

INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>PolicyGuard Desk — Evidence-Gated Support Agent</title>
<style>
  :root {
    --bg:#0b1020; --panel:#121933; --panel2:#182140; --line:#27335c;
    --text:#e7ecf7; --muted:#97a3c4; --ok:#22c55e; --warn:#f59e0b;
    --bad:#ef4444; --violet:#a78bfa; --accent:#38bdf8;
  }
  * { box-sizing:border-box; }
  body { margin:0; font-family:Inter,system-ui,Segoe UI,sans-serif; background:var(--bg); color:var(--text); }
  header { padding:18px 24px; border-bottom:1px solid var(--line); display:flex; align-items:center; justify-content:space-between; background:#0f152a; }
  header h1 { margin:0; font-size:19px; letter-spacing:-.02em; }
  header .sub { font-size:12px; color:var(--muted); margin-top:3px; }
  .pill { font-size:11px; padding:4px 10px; border-radius:999px; border:1px solid var(--line); color:var(--accent); background:#0d2238; }
  nav { display:flex; gap:8px; padding:12px 24px; border-bottom:1px solid var(--line); background:#0e1428; }
  nav button { background:transparent; border:1px solid var(--line); color:var(--muted); padding:7px 14px; border-radius:8px; cursor:pointer; font-size:13px; }
  nav button.active { color:var(--text); border-color:var(--accent); background:#11233e; }
  main { max-width:1280px; margin:0 auto; padding:20px 24px; }
  .grid { display:grid; grid-template-columns:400px 1fr; gap:18px; align-items:start; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:16px; }
  .card h2 { margin:0 0 12px; font-size:14px; color:var(--muted); text-transform:uppercase; letter-spacing:.08em; }
  label { display:block; font-size:12px; color:var(--muted); margin:10px 0 4px; }
  select, input, textarea { width:100%; background:#0a0f1f; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:9px 10px; font-size:13px; }
  textarea { min-height:84px; resize:vertical; font-family:inherit; }
  .row { display:flex; gap:8px; }
  .btn { margin-top:12px; width:100%; background:#0284c7; color:white; border:none; border-radius:8px; padding:10px 14px; font-weight:600; cursor:pointer; font-size:13px; }
  .btn.secondary { background:#312e81; }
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
  .answer { background:#0a0f1f; border:1px solid var(--line); border-radius:8px; padding:12px; line-height:1.5; font-size:13px; }
  .cite { background:var(--panel2); border-left:3px solid var(--accent); padding:9px 12px; border-radius:6px; margin-bottom:8px; font-size:12px; }
  .cite.superseded { border-left-color:var(--bad); }
  .check { display:inline-flex; align-items:center; gap:5px; padding:4px 9px; border-radius:6px; font-size:12px; margin:3px; border:1px solid var(--line); }
  .check.pass { background:#052e16; color:#86efac; border-color:#166534; }
  .check.fail { background:#450a0a; color:#fca5a5; border-color:#991b1b; }
  .span-row { display:grid; grid-template-columns:230px 1fr 75px; gap:10px; align-items:center; margin-bottom:7px; font-size:12px; }
  .bar-bg { height:12px; background:#0a0f1f; border-radius:6px; overflow:hidden; position:relative; border:1px solid var(--line); }
  .bar-fg { height:100%; background:linear-gradient(90deg,#0284c7,#38bdf8); position:absolute; top:0; border-radius:5px; }
  .hidden { display:none; }
  table { width:100%; border-collapse:collapse; font-size:12.5px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); }
  th { color:var(--muted); font-weight:600; }
  .banner-warn { background:#450a0a; border:1px solid #dc2626; color:#fecaca; padding:10px 12px; border-radius:8px; margin-bottom:10px; font-size:12.5px; }
  .muted { color:var(--muted); font-size:12px; }
  @media (max-width:960px) { .grid { grid-template-columns:1fr; } .kpi-row { grid-template-columns:repeat(2,1fr); } }
</style>
</head>
<body>
<header>
  <div>
    <h1>PolicyGuard Desk</h1>
    <div class="sub">Evidence-gated returns &amp; refund agent · Future AGI fi-instrumentation-otel + agent-learning-kit (offline)</div>
  </div>
  <a href="/lab" class="pill">TRACK 05 · OPEN REFUND LAB →</a>
</header>
<nav>
  <button class="active" data-tab="sim">Live Agent &amp; Trace</button>
  <button data-tab="queue">Human Approval Queue</button>
  <button data-tab="eval">Before vs After Eval</button>
</nav>
<main>
  <section id="tab-sim">
    <div class="grid">
      <div class="card">
        <h2>Support Ticket Input</h2>
        <label>Preset Eval Case</label>
        <select id="preset"></select>
        <div class="row">
          <div style="flex:1">
            <label>Order ID</label>
            <input id="order_id" value="ORD-1012" />
          </div>
          <div style="flex:1">
            <label>SKU</label>
            <input id="sku" value="NW-HP-200" />
          </div>
        </div>
        <div class="row">
          <div style="flex:1">
            <label>Reason Type</label>
            <select id="reason_type">
              <option value="remorse">remorse</option>
              <option value="defective">defective</option>
              <option value="accidental_damage">accidental_damage</option>
              <option value="unknown">unknown</option>
            </select>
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
        <textarea id="message">I bought the $300 bundle for $240 and want to keep the speaker but return the opened StudioBeat 200 headphones.</textarea>
        <button class="btn" id="runBtn">Run Agent + Future AGI Evals</button>
        <button class="btn secondary" id="rogueBtn">Test Hallucination Blocker (Inject Bad LLM Draft)</button>
        <p class="muted" style="margin-top:10px;">100% local &amp; offline. No API key required. Optional FI_API_KEY exports spans to Future AGI Cloud.</p>
      </div>
      <div>
        <div class="card" id="resultCard">
          <h2>Agent Decision &amp; Verification Gate</h2>
          <div id="resultBody" class="muted">Select a preset case or edit the ticket, then click Run Agent.</div>
        </div>
        <div class="card">
          <h2>OpenTelemetry Span Waterfall (fi-instrumentation-otel)</h2>
          <div id="traceBody" class="muted">No trace yet.</div>
        </div>
      </div>
    </div>
  </section>

  <section id="tab-queue" class="hidden">
    <div class="card">
      <h2>Pending &amp; Resolved Human Escalations</h2>
      <div id="queueBody" class="muted">Loading...</div>
    </div>
  </section>

  <section id="tab-eval" class="hidden">
    <div class="card">
      <h2>Future AGI Evaluation Suite: v0 Baseline vs v1 Hardened (20 Cases)</h2>
      <div id="evalBody" class="muted">Loading...</div>
    </div>
  </section>
</main>
<script>
let CASES = [];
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
    ['sim','queue','eval'].forEach(t => $('tab-'+t).classList.toggle('hidden', t !== tab));
    if (tab === 'queue') loadQueue();
    if (tab === 'eval') loadEval();
  };
});

async function init() {
  const r = await fetch('/api/cases');
  CASES = await r.json();
  const sel = $('preset');
  CASES.forEach((c, idx) => {
    const o = el('option', '', `${c.case_id}: ${c.title}`);
    o.value = idx;
    sel.appendChild(o);
  });
  sel.onchange = () => {
    const c = CASES[Number(sel.value)];
    if (!c) return;
    $('order_id').value = c.order_id;
    $('sku').value = c.sku || '';
    $('reason_type').value = c.reason_type;
    $('message').value = c.message;
  };
  sel.value = 11; // CASE-12 bundle proration
  sel.onchange();
}

async function runTicket(injectRogue) {
  $('resultBody').textContent = 'Running agent, OpenTelemetry tracer, and Future AGI local evals...';
  const payload = {
    order_id: $('order_id').value.trim(),
    sku: $('sku').value.trim() || null,
    reason_type: $('reason_type').value,
    mode: injectRogue ? 'v1_hardened' : $('mode').value,
    message: $('message').value,
    inject_rogue_draft: !!injectRogue,
  };
  const r = await fetch('/api/run', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (!r.ok) {
    $('resultBody').textContent = 'Error: ' + (data.error || r.status);
    return;
  }
  renderResult(data);
  renderTrace(data.spans || []);
}

function renderResult(d) {
  const box = $('resultBody');
  box.innerHTML = '';
  const top = el('div');
  top.style.display = 'flex';
  top.style.gap = '10px';
  top.style.alignItems = 'center';
  top.style.flexWrap = 'wrap';
  top.appendChild(el('span', `badge ${d.decision}`, d.decision));
  top.appendChild(el('span', 'muted', `mode=${d.mode} · trace=${d.trace_id.slice(0,12)} · backend=${d.backend_used}`));
  if (d.approval_ticket_id) top.appendChild(el('span', 'pill', `Ticket ${d.approval_ticket_id} (PENDING)`));
  box.appendChild(top);

  if (d.verification && d.verification.repaired) {
    box.appendChild(el('div', 'banner-warn',
      'HALLUCINATION BLOCKED & REPAIRED: The verifier caught violations in the raw draft and replaced it with a verified policy-bounded response. Violations: ' +
      d.verification.violations.join(' | ')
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
    ['Refund Amount', d.refund_amount !== null ? '$'+d.refund_amount : 'ABSTAIN / TBD'],
    ['Deductible', d.deductible !== null ? '$'+d.deductible : '$0.00'],
  ].forEach(([lbl, val]) => {
    const k = el('div', 'kpi');
    k.appendChild(el('div', 'lbl', lbl));
    k.appendChild(el('div', 'val', val));
    kpis.appendChild(k);
  });
  box.appendChild(kpis);

  box.appendChild(el('div', 'answer', d.answer));

  const chTitle = el('h2', '', 'Verifier Gate & Future AGI Evals');
  chTitle.style.marginTop = '14px';
  box.appendChild(chTitle);
  const chWrap = el('div');
  const checks = (d.verification && d.verification.checks) || {};
  Object.entries(checks).forEach(([k, v]) => {
    chWrap.appendChild(el('span', `check ${v ? 'pass' : 'fail'}`, `${v ? 'PASS' : 'FAIL'} · ${k}`));
  });
  box.appendChild(chWrap);

  const scores = (d.verification && d.verification.eval_scores) || {};
  if (Object.keys(scores).length) {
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
    const hdr = el('strong', '', `${c.policy_key} (${c.status.toUpperCase()}) · ${c.section} — ${c.source_file}:${c.line_start}-${c.line_end}`);
    div.appendChild(hdr);
    div.appendChild(el('div', 'muted', `"${c.quote}"`));
    box.appendChild(div);
  });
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
    const widthPct = Math.max(((s.end_ms - s.start_ms) / total) * 100, 2);
    fg.style.left = leftPct.toFixed(1) + '%';
    fg.style.width = widthPct.toFixed(1) + '%';
    if (s.status !== 'OK') fg.style.background = 'linear-gradient(90deg,#dc2626,#f87171)';
    bg.appendChild(fg);
    row.appendChild(bg);
    row.appendChild(el('div', 'muted', `${s.duration_ms.toFixed(2)} ms`));
    box.appendChild(row);
  });
}

async function loadQueue() {
  const r = await fetch('/api/approvals');
  const items = await r.json();
  const box = $('queueBody');
  box.innerHTML = '';
  if (!items.length) { box.textContent = 'No approval tickets yet. Run an escalated or out-of-scope ticket first.'; return; }
  const tbl = el('table');
  const hdr = el('tr');
  ['Ticket', 'Order', 'Decision', 'Refund', 'Flags', 'Status', 'Action'].forEach(h => hdr.appendChild(el('th','',h)));
  tbl.appendChild(hdr);
  items.forEach(it => {
    const tr = el('tr');
    tr.appendChild(el('td','',it.ticket_id));
    tr.appendChild(el('td','',it.order_id));
    tr.appendChild(el('td','',it.proposed_decision));
    tr.appendChild(el('td','',it.proposed_refund !== null ? '$'+it.proposed_refund : 'TBD'));
    tr.appendChild(el('td','muted',(it.flags || []).join(', ')));
    tr.appendChild(el('td','',it.status));
    const act = el('td');
    if (it.status === 'PENDING') {
      const b1 = el('button', 'btn small approve', 'Approve');
      b1.style.marginRight = '6px';
      b1.onclick = async () => { await resolveTicket(it.ticket_id, 'APPROVED'); };
      const b2 = el('button', 'btn small reject', 'Reject');
      b2.onclick = async () => { await resolveTicket(it.ticket_id, 'REJECTED'); };
      act.appendChild(b1); act.appendChild(b2);
    } else {
      act.textContent = it.reviewer_note || it.resolved_at || '';
    }
    tr.appendChild(act);
    tbl.appendChild(tr);
  });
  box.appendChild(tbl);
}

async function resolveTicket(ticket_id, action) {
  await fetch('/api/approvals/resolve', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ticket_id, action, note: `Reviewed via local UI (${action})`}),
  });
  loadQueue();
}

async function loadEval() {
  const r = await fetch('/api/eval');
  const box = $('evalBody');
  box.innerHTML = '';
  if (!r.ok) { box.textContent = 'Run python scripts/run_eval.py first to populate artifacts.'; return; }
  const data = await r.json();
  const tbl = el('table');
  const hdr = el('tr');
  ['Metric', 'v0 Baseline (Naive)', 'v1 Hardened (Fixed)', 'Delta'].forEach(h => hdr.appendChild(el('th','',h)));
  tbl.appendChild(hdr);
  data.summary_table.forEach(row => {
    const tr = el('tr');
    tr.appendChild(el('td','',row.metric));
    tr.appendChild(el('td','',row.v0));
    tr.appendChild(el('td','',row.v1));
    tr.appendChild(el('td','',row.delta));
    tbl.appendChild(tr);
  });
  box.appendChild(tbl);
}

$('runBtn').onclick = () => runTicket(false);
$('rogueBtn').onclick = () => runTicket(true);
init();
</script>
</body>
</html>
"""


def make_handler(root: Path, agent: PolicyGuardAgent):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/lab", "/lab/"):
                raw = (INDEX_HTML.encode("utf-8") if parsed.path == "/" else
                       Path(__file__).with_name("lab.html").read_bytes())
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/cases":
                cases = json.loads((root / "data" / "eval_cases.json").read_text(encoding="utf-8"))
                self._send_json(200, cases)
                return
            if parsed.path == "/api/approvals":
                self._send_json(200, agent.memory.list_approvals())
                return
            if parsed.path == "/api/eval":
                comp = root / "artifacts" / "eval_comparison.json"
                if not comp.exists():
                    self._send_json(404, {"error": "eval_comparison.json not generated yet"})
                    return
                self._send_json(200, json.loads(comp.read_text(encoding="utf-8")))
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 65536:
                    raise ValueError
            except ValueError:
                self._send_json(400, {"error": "Invalid request length"})
                return
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                from .refund_world import unique_pairs
                body = json.loads(raw_body.decode("utf-8"), object_pairs_hook=unique_pairs)
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            if parsed.path == "/api/lab":
                if self.headers.get_content_type() != "application/json":
                    self._send_json(415, {"error": "Use application/json"})
                    return
                raw = body.get("seed", "")
                if (set(body) - {"seed"} or type(raw) not in (str, int) or
                        (raw != "" and (not re.fullmatch(r"[0-9]{1,19}", str(raw)) or int(raw) >= 2**63))):
                    self._send_json(400, {"error": "Choose a seed from 0 to 9223372036854775807"})
                    return
                seed = secrets.randbelow(2**63) if raw == "" else int(raw)
                try:
                    from .refund_lab import comparison
                    with TemporaryDirectory() as state:
                        trainee = PolicyGuardAgent(data_dir=root / "data", state_dir=Path(state),
                                                  enable_hosted_otel=False)
                        report = comparison(seed, trainee)
                except (ValueError, RuntimeError, OSError, KeyError):
                    self._send_json(500, {"error": "Run could not be verified. Check the local policy files."})
                    return
                self._send_json(200, report)
                return

            if parsed.path == "/api/run":
                try:
                    rogue = (
                        "Decision: AUTO_RESOLVE. Your order is approved for an immediate $299.00 full refund "
                        "with $0.00 restocking fee under our 60-day return policy."
                        if body.get("inject_rogue_draft")
                        else None
                    )
                    res = agent.run(
                        order_id=str(body.get("order_id", "")),
                        message=str(body.get("message", "")),
                        sku=body.get("sku") or None,
                        reason_type=str(body.get("reason_type", "remorse")),
                        as_of_date=str(body.get("as_of_date", "2026-12-24")),
                        mode=str(body.get("mode", "v1_hardened")),
                        session_id=str(body.get("session_id", "web-ui")),
                        draft_override=rogue,
                    )
                    self._send_json(200, res.to_dict())
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if parsed.path == "/api/approvals/resolve":
                try:
                    updated = agent.memory.resolve_approval(
                        ticket_id=str(body["ticket_id"]),
                        action=str(body["action"]),
                        note=str(body.get("note", "")),
                    )
                    self._send_json(200, updated)
                except (KeyError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            self._send_json(404, {"error": "not found"})

    return Handler


def serve(root: Path, host: str = "127.0.0.1", port: int = 8787) -> None:
    agent = PolicyGuardAgent(
        data_dir=root / "data",
        state_dir=root / "runtime_state",
        synthesizer=build_synthesizer_from_env(),
    )
    server = ThreadingHTTPServer((host, port), make_handler(root, agent))
    print(f"PolicyGuard Desk running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
