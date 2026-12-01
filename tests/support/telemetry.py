"""Apps wired to in-memory telemetry exporters."""

from dataclasses import dataclass

from fastapi import FastAPI
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from app.main import create_app
from app.settings import Settings
from app.telemetry import TelemetryExporters, configure_telemetry


@dataclass
class TracedApp:
    app: FastAPI
    spans: InMemorySpanExporter
    logs: InMemoryLogRecordExporter

    def server_spans(self) -> list[ReadableSpan]:
        return [span for span in self.spans.get_finished_spans() if span.kind == SpanKind.SERVER]


def traced_app(settings: Settings) -> TracedApp:
    """Build an app whose spans and log records go to in-memory exporters."""
    spans = InMemorySpanExporter()
    logs = InMemoryLogRecordExporter()  # type: ignore[no-untyped-call]
    telemetry = configure_telemetry(settings, TelemetryExporters(spans=spans, logs=logs))
    return TracedApp(create_app(settings, telemetry), spans, logs)
