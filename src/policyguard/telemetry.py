from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import StatusCode

from fi_instrumentation.fi_types import FiSpanKindValues, SpanAttributes

from . import __version__
from .models import SpanRecord

SPAN_KIND_MAP: dict[str, str] = {
    "AGENT": FiSpanKindValues.AGENT.value,
    "CHAIN": FiSpanKindValues.CHAIN.value,
    "TOOL": FiSpanKindValues.TOOL.value,
    "RETRIEVER": FiSpanKindValues.RETRIEVER.value,
    "LLM": FiSpanKindValues.LLM.value,
    "EVALUATOR": FiSpanKindValues.EVALUATOR.value,
    "GUARDRAIL": FiSpanKindValues.GUARDRAIL.value,
}

FI_SPAN_KIND_KEY = getattr(SpanAttributes, "FI_SPAN_KIND", "fi.span.kind")


class _InMemoryJsonlExporter(SpanExporter):
    """Collects real OpenTelemetry spans emitted via fi-instrumentation-otel types."""

    def __init__(self, jsonl_path: Path | None = None) -> None:
        self.jsonl_path = jsonl_path
        self.records: list[SpanRecord] = []

    def export(self, spans: list[ReadableSpan]) -> SpanExportResult:  # type: ignore[override]
        lines: list[str] = []
        for sp in spans:
            ctx = sp.get_span_context()
            trace_id = f"{ctx.trace_id:032x}"
            span_id = f"{ctx.span_id:016x}"
            parent_id = f"{sp.parent.span_id:016x}" if sp.parent else None
            start_ms = (sp.start_time or 0) / 1_000_000.0
            end_ms = (sp.end_time or 0) / 1_000_000.0
            dur_ms = round(max(end_ms - start_ms, 0.0), 3)
            attrs = dict(sp.attributes or {})
            kind = str(attrs.get(FI_SPAN_KIND_KEY, "CHAIN"))
            status = "ERROR" if sp.status.status_code == StatusCode.ERROR else "OK"
            rec = SpanRecord(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_id,
                name=sp.name,
                kind=kind,
                start_ms=round(start_ms, 3),
                end_ms=round(end_ms, 3),
                duration_ms=dur_ms,
                status=status,
                attributes={k: _json_safe(v) for k, v in attrs.items()},
            )
            self.records.append(rec)
            lines.append(json.dumps(rec.to_dict(), ensure_ascii=False))
        if self.jsonl_path and lines:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self.jsonl_path.open("a", encoding="utf-8") as fh:
                for line in lines:
                    fh.write(line + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


def _json_safe(val: Any) -> Any:
    if isinstance(val, (str, int, float, bool)) or val is None:
        return val
    if isinstance(val, (list, tuple)):
        return [_json_safe(x) for x in val]
    return str(val)


class _ActiveSpanHandle:
    def __init__(self, otel_span: Any) -> None:
        self._span = otel_span

    def set_attribute(self, key: str, value: Any) -> None:
        if isinstance(value, (str, int, float, bool)):
            self._span.set_attribute(key, value)
        else:
            self._span.set_attribute(key, str(value))

    def mark_error(self, message: str) -> None:
        self._span.set_attribute("error.message", message)
        self._span.set_status(StatusCode.ERROR, message)


class LocalTracer:
    """OpenTelemetry tracer aligned with Future AGI fi-instrumentation-otel conventions.

    - Always writes real OTel spans locally to JSONL (zero API keys, zero network).
    - Optionally registers Future AGI hosted exporter when FI_API_KEY + FI_SECRET_KEY are set
      and enable_hosted=True.
    """

    def __init__(self, jsonl_path: Path | None = None, enable_hosted: bool = False) -> None:
        self.exporter = _InMemoryJsonlExporter(jsonl_path=jsonl_path)
        self.provider = TracerProvider(resource=Resource.create({"service.name": "policyguard-desk"}))
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer = self.provider.get_tracer("policyguard.desk", __version__)
        self.trace_id = ""
        self.hosted_enabled = False

        if enable_hosted and os.getenv("FI_API_KEY") and os.getenv("FI_SECRET_KEY"):
            try:
                from fi_instrumentation import register
                from fi_instrumentation.fi_types import ProjectType

                hosted_provider = register(
                    project_name=os.getenv("FI_PROJECT_NAME", "policyguard-desk"),
                    project_type=ProjectType.OBSERVE,
                    set_global_tracer_provider=False,
                )
                hosted_provider.add_span_processor(SimpleSpanProcessor(self.exporter))
                self.provider = hosted_provider
                self.tracer = self.provider.get_tracer("policyguard.desk", __version__)
                self.hosted_enabled = True
            except Exception:
                self.hosted_enabled = False

    @contextmanager
    def span(
        self,
        name: str,
        *,
        kind: str = "CHAIN",
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[_ActiveSpanHandle]:
        with self.tracer.start_as_current_span(name) as sp:
            if not self.trace_id:
                self.trace_id = f"{sp.get_span_context().trace_id:032x}"
            sp.set_attribute(FI_SPAN_KIND_KEY, SPAN_KIND_MAP.get(kind, FiSpanKindValues.CHAIN.value))
            sp.set_attribute("agent.timestamp_ms", round(time.time() * 1000.0, 3))
            if attributes:
                for k, v in attributes.items():
                    if isinstance(v, (str, int, float, bool)):
                        sp.set_attribute(k, v)
                    elif v is not None:
                        sp.set_attribute(k, str(v))
            yield _ActiveSpanHandle(sp)

    def flush(self) -> list[SpanRecord]:
        self.provider.force_flush()
        self.provider.shutdown()
        return list(self.exporter.records)
