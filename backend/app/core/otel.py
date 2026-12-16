"""OpenTelemetry setup wired into FastAPI and bridged with internal span tracing."""
from __future__ import annotations

from fastapi import FastAPI, Request
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import Settings
from app.core.logging_config import get_logger
from app.core.tracing import normalize_trace_id, start_trace

log = get_logger(__name__)

_provider_initialized = False
otel_span_exporter = InMemorySpanExporter()


def setup_opentelemetry(app: FastAPI, settings: Settings) -> None:
    """Configure OpenTelemetry TracerProvider and instrument FastAPI routes."""
    global _provider_initialized
    if not settings.trace_enabled:
        return

    if not _provider_initialized:
        resource = Resource.create(
            {
                "service.name": settings.otel_service_name,
                "deployment.environment": settings.environment,
            }
        )
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(SimpleSpanProcessor(otel_span_exporter))
        trace.set_tracer_provider(provider)
        _provider_initialized = True
        log.info(
            "OpenTelemetry initialized (service=%s)", settings.otel_service_name
        )

    if not getattr(app.state, "otel_instrumented", False):
        FastAPIInstrumentor.instrument_app(app)
        app.state.otel_instrumented = True

    @app.middleware("http")
    async def trace_header_middleware(request: Request, call_next):
        incoming_tid = request.headers.get("X-Trace-Id")
        tid = normalize_trace_id(incoming_tid)
        route_name = f"{request.method} {request.url.path}"
        with start_trace(
            route_name,
            trace_id=tid,
            metadata={"method": request.method, "path": request.url.path},
            settings=settings,
        ):
            response = await call_next(request)
            response.headers["X-Trace-Id"] = tid
            return response


def get_otel_tracer(name: str = "roxa"):
    return trace.get_tracer(name)
