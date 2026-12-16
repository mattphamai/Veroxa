"""Observability (OpenTelemetry + LLM Router Traces/Usage) & SHA-256 Safety Audit."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.core.audit import AuditLog
from app.core.otel import otel_span_exporter
from app.core.tracing import trace_store
from app.providers.routing import health_registry
from app.providers.usage import tracker as usage_tracker

router = APIRouter(prefix="/api/v1", tags=["observability & safety"])


@router.get("/observability/traces")
async def list_traces(limit: int = Query(default=30, ge=1, le=200)) -> dict:
    finished_otel = otel_span_exporter.get_finished_spans()
    return {
        "otel_exported_spans": len(finished_otel),
        "traces": trace_store.list(limit=limit),
        "llm_usage": usage_tracker.summary(),
        "provider_health": health_registry.snapshot(),
    }


@router.get("/observability/traces/{trace_id}")
async def get_trace_detail(trace_id: str) -> dict:
    rec = trace_store.get(trace_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Trace not found.")
    return rec


@router.get("/safety/audit")
async def list_safety_audit(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    decision: str | None = Query(default=None),
) -> dict:
    audit_log: AuditLog = request.app.state.audit_log
    return {
        "integrity": audit_log.verify(),
        "entries": audit_log.list(limit=limit, decision=decision),
    }


@router.get("/safety/audit/verify")
async def verify_safety_audit(request: Request) -> dict:
    audit_log: AuditLog = request.app.state.audit_log
    return audit_log.verify()
