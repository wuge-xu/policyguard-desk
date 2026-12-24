from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def render_before_after(comp_path: Path, out_path: Path) -> None:
    comp = json.loads(comp_path.read_text(encoding="utf-8"))
    rows = comp["summary_table"]
    labels = [r["metric"] for r in rows]
    v0 = [float(r["v0_pct"]) for r in rows]
    v1 = [float(r["v1_pct"]) for r in rows]

    y = np.arange(len(labels))
    h = 0.36
    fig, ax = plt.subplots(figsize=(10.5, 5.4), dpi=160)
    fig.patch.set_facecolor("#0b1020")
    ax.set_facecolor("#121933")

    b0 = ax.barh(y + h / 2, v0, h, label="v0 Baseline (Naive RAG)", color="#ef4444", alpha=0.88)
    b1 = ax.barh(y - h / 2, v1, h, label="v1 Hardened (PolicyGuard + Future AGI)", color="#22c55e", alpha=0.92)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, color="#e7ecf7", fontsize=10.5)
    ax.invert_yaxis()
    ax.set_xlim(0, 118)
    ax.set_xlabel("Pass Rate (%) across 20 Evaluation Cases", color="#97a3c4", fontsize=10)
    fig.suptitle(
        "PolicyGuard Desk — Future AGI Offline Eval: v0 Baseline vs v1 Hardened",
        color="#ffffff", fontsize=12.5, fontweight="bold", y=0.97,
    )
    ax.tick_params(axis="x", colors="#97a3c4")
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    for spine in ["left", "bottom"]:
        ax.spines[spine].set_color("#27335c")
    ax.grid(axis="x", color="#27335c", linestyle="--", alpha=0.55)
    ax.legend(
        loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=2,
        facecolor="#0f152a", edgecolor="#27335c", labelcolor="#e7ecf7", fontsize=9.5,
    )

    for bar, r in zip(b0, rows):
        ax.text(bar.get_width() + 1.5, bar.get_y() + bar.get_height() / 2, r["v0"], va="center", color="#fca5a5", fontsize=9)
    for bar, r in zip(b1, rows):
        ax.text(bar.get_width() + 1.5, bar.get_y() + bar.get_height() / 2, r["v1"], va="center", color="#86efac", fontsize=9, fontweight="bold")

    fig.tight_layout(rect=[0, 0, 1, 0.91])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=fig.get_facecolor())
    plt.close(fig)


def render_trace_waterfall(sample_path: Path, out_path: Path) -> None:
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    raw_spans = sample["spans"]
    # Place root AGENT span first, then child spans chronologically
    spans = sorted(raw_spans, key=lambda s: (0 if s["parent_span_id"] is None else 1, s["start_ms"]))
    min_t = min(s["start_ms"] for s in spans)
    labels = [
        f"{s['name']} [{s['kind']}]" if s["parent_span_id"] is None else f"  └ {s['name']} [{s['kind']}]"
        for s in spans
    ]
    starts = [s["start_ms"] - min_t for s in spans]
    durs = [max(s["duration_ms"], 0.15) for s in spans]
    colors = ["#22c55e" if s["status"] == "OK" else "#ef4444" for s in spans]
    kind_palette = {
        "AGENT": "#38bdf8",
        "CHAIN": "#818cf8",
        "TOOL": "#34d399",
        "RETRIEVER": "#fbbf24",
        "LLM": "#f472b6",
        "EVALUATOR": "#a78bfa",
    }
    bar_colors = [
        "#ef4444" if s["status"] != "OK" else kind_palette.get(s["kind"], c)
        for s, c in zip(spans, colors)
    ]

    fig, ax = plt.subplots(figsize=(10.5, 5.1), dpi=160)
    fig.patch.set_facecolor("#0b1020")
    ax.set_facecolor("#121933")

    y = np.arange(len(spans))
    ax.barh(y, durs, left=starts, height=0.58, color=bar_colors, edgecolor="#0b1020", linewidth=0.6)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, color="#e7ecf7", fontsize=9.5)
    ax.invert_yaxis()
    ax.set_xlabel("Elapsed Time (ms)", color="#97a3c4", fontsize=10)
    fig.suptitle(
        f"OpenTelemetry Span Waterfall — {sample['case_id']} ({sample['decision']}, trace={sample['trace_id'][:12]})",
        color="#ffffff", fontsize=12.0, fontweight="bold", y=0.96,
    )
    ax.tick_params(axis="x", colors="#97a3c4")
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    for spine in ["left", "bottom"]:
        ax.spines[spine].set_color("#27335c")
    ax.grid(axis="x", color="#27335c", linestyle="--", alpha=0.5)

    xmax = max(st + du for st, du in zip(starts, durs))
    ax.set_xlim(0, xmax * 1.24 + 0.5)
    for yi, st, du, s in zip(y, starts, durs, spans):
        ax.text(st + du + xmax * 0.015 + 0.05, yi, f"{s['duration_ms']:.2f} ms ({s['status']})", va="center", color="#cbd5e1", fontsize=8.5)

    fig.tight_layout(rect=[0, 0, 1, 0.92])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    art = root / "artifacts"
    render_before_after(art / "eval_comparison.json", art / "01_before_after_eval.png")
    render_trace_waterfall(art / "sample_trace_v1.json", art / "02_otel_trace_waterfall.png")
    print("Rendered proof images to", art)


if __name__ == "__main__":
    main()
