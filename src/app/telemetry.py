"""OpenTelemetry set-up in code: always-on trace context, OTLP/HTTP export only when an endpoint is set."""

import logging
import os
from dataclasses import dataclass, field

from fastapi.telemetry import TelemetryConfig
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.logging.handler import LoggingHandler

# The logs SDK is still experimental and lives under an underscore module; keep its imports here only.
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased

from app.paths import is_operational
from app.settings import Settings

METRIC_EXPORT_INTERVAL_MILLIS = 5000


@dataclass
class TelemetryExporters:
    """Exporters that replace OTLP, for tests: spans and logs are exported synchronously."""

    spans: SpanExporter | None = None
    logs: LogRecordExporter | None = None
    metrics: MetricReader | None = None


@dataclass
class Telemetry:
    """The providers an app uses; FastAPI never shuts down providers it is given, so the lifespan does."""

    service_name: str
    enabled: bool = True
    tracer_provider: TracerProvider | None = None
    meter_provider: MeterProvider | None = None
    logger_provider: LoggerProvider | None = None
    log_handler: logging.Handler | None = field(default=None, repr=False)

    def fastapi_config(self) -> TelemetryConfig:
        """FastAPI's native telemetry settings: our providers, operational paths excluded, no extra logs."""
        if not self.enabled:
            return {"tracing": False, "metrics": False, "logs": False, "auto_configure": False}
        return {
            "tracer_provider": self.tracer_provider,
            "meter_provider": self.meter_provider,
            "logger_provider": self.logger_provider,
            "exclude": is_operational,
            # The wide event already records every unhandled exception once.
            "logs": False,
            # Exporters are configured here; the environment must not add a second set.
            "auto_configure": False,
        }

    def shutdown(self) -> None:
        """Flush and shut down every provider, and detach the log bridge."""
        if self.log_handler is not None:
            logging.getLogger().removeHandler(self.log_handler)
        for provider in (self.tracer_provider, self.meter_provider, self.logger_provider):
            if provider is not None:
                provider.force_flush()
                provider.shutdown()


def service_name(settings: Settings) -> str:
    """`OTEL_SERVICE_NAME` when set, otherwise `APP_NAME`."""
    return os.environ.get("OTEL_SERVICE_NAME") or settings.app_name


def configure_telemetry(settings: Settings, exporters: TelemetryExporters | None = None) -> Telemetry:
    """Build the providers for one app from settings (or test exporters)."""
    name = service_name(settings)
    if settings.otel_sdk_disabled:
        return Telemetry(service_name=name, enabled=False)
    resource = Resource.create({"service.name": name, "service.version": settings.build_version})
    endpoint = (settings.otel_exporter_otlp_endpoint or "").rstrip("/")
    exporters = exporters or TelemetryExporters()

    tracer_provider = TracerProvider(resource=resource, sampler=ParentBased(ALWAYS_ON))
    if exporters.spans is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(exporters.spans))
    elif endpoint:
        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))

    readers: list[MetricReader] = []
    if exporters.metrics is not None:
        readers.append(exporters.metrics)
    elif endpoint:
        exporter = OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics")
        readers.append(PeriodicExportingMetricReader(exporter, export_interval_millis=METRIC_EXPORT_INTERVAL_MILLIS))
    meter_provider = MeterProvider(resource=resource, metric_readers=readers) if readers else None

    logger_provider: LoggerProvider | None = None
    handler: logging.Handler | None = None
    if exporters.logs is not None or endpoint:
        logger_provider = LoggerProvider(resource=resource)
        if exporters.logs is not None:
            logger_provider.add_log_record_processor(SimpleLogRecordProcessor(exporters.logs))
        else:
            logger_provider.add_log_record_processor(
                BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{endpoint}/v1/logs"))
            )
        handler = LoggingHandler(logger_provider=logger_provider)
        logging.getLogger().addHandler(handler)

    return Telemetry(
        service_name=name,
        tracer_provider=tracer_provider,
        meter_provider=meter_provider,
        logger_provider=logger_provider,
        log_handler=handler,
    )
