"""Append-only, SHA-256 hash-chained Trust & Safety audit ledger.

Adapted directly from legacy Roxa `app/audit.py` to govern AI moderation
decisions, blocked/flagged messages, and safety actions with tamper-evident
cryptographic verification (`GET /api/v1/safety/audit/verify`).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.tracing import current_trace_id

GENESIS_HASH = "0" * 64
DEFAULT_AUDIT_PATH = (
    Path(__file__).resolve().parent.parent.parent / "data" / "audit" / "safety_audit.jsonl"
)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_entry_hash(entry_without_hash: dict[str, Any]) -> str:
    body = {k: v for k, v in entry_without_hash.items() if k != "entry_hash"}
    return sha256_text(_canonical_json(body))


@dataclass
class AuditEntry:
    entry_id: str
    seq: int
    timestamp: str
    trace_id: str | None
    agent: str
    event_type: str
    actor: str
    decision: str
    input_sha256: str
    input_preview: str
    details: dict[str, Any]
    prev_hash: str
    entry_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "seq": self.seq,
            "timestamp": self.timestamp,
            "trace_id": self.trace_id,
            "agent": self.agent,
            "event_type": self.event_type,
            "actor": self.actor,
            "decision": self.decision,
            "input_sha256": self.input_sha256,
            "input_preview": self.input_preview,
            "details": dict(self.details),
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


class AuditLog:
    """Append-only JSONL safety ledger with SHA-256 hash chaining."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        self.path = Path(path) if path else DEFAULT_AUDIT_PATH

    @classmethod
    def from_settings(cls, settings=None) -> "AuditLog":
        configured = getattr(settings, "audit_log_path", "") if settings else ""
        env_path = os.environ.get("ROXA_AUDIT_LOG", "").strip()
        return cls(configured or env_path or DEFAULT_AUDIT_PATH)

    def _tail_state_unlocked(self) -> tuple[int, str]:
        if not self.path.exists():
            return 0, GENESIS_HASH
        last_line = ""
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    last_line = stripped
        if not last_line:
            return 0, GENESIS_HASH
        data = json.loads(last_line)
        return int(data["seq"]), str(data["entry_hash"])

    def record(
        self,
        *,
        agent: str,
        event_type: str,
        decision: str,
        raw_input: str = "",
        actor: str = "system",
        details: dict[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> AuditEntry:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            last_seq, prev_hash = self._tail_state_unlocked()
            seq = last_seq + 1
            tid = trace_id if trace_id is not None else current_trace_id()
            body: dict[str, Any] = {
                "entry_id": uuid.uuid4().hex[:16],
                "seq": seq,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "trace_id": tid,
                "agent": agent,
                "event_type": event_type,
                "actor": (actor or "system").strip()[:120],
                "decision": decision,
                "input_sha256": sha256_text(raw_input),
                "input_preview": raw_input.strip()[:200],
                "details": dict(details or {}),
                "prev_hash": prev_hash,
            }
            digest = compute_entry_hash(body)
            full = {**body, "entry_hash": digest}
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(_canonical_json(full) + "\n")
            return AuditEntry(**full)

    def list(self, *, limit: int = 50, decision: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return []
            rows: list[dict[str, Any]] = []
            with self.path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    stripped = line.strip()
                    if stripped:
                        try:
                            rows.append(json.loads(stripped))
                        except json.JSONDecodeError:
                            continue
        out: list[dict[str, Any]] = []
        for row in reversed(rows):
            if decision and row.get("decision") != decision:
                continue
            out.append(row)
            if len(out) >= max(1, limit):
                break
        return out

    def verify(self) -> dict[str, Any]:
        with self._lock:
            if not self.path.exists():
                return {"valid": True, "entries": 0, "head_hash": GENESIS_HASH}
            expected_seq = 1
            expected_prev = GENESIS_HASH
            count = 0
            with self.path.open("r", encoding="utf-8") as fh:
                for line_no, raw in enumerate(fh, start=1):
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    try:
                        row = json.loads(stripped)
                    except json.JSONDecodeError as exc:
                        return {
                            "valid": False,
                            "entries": count,
                            "broken_at_seq": expected_seq,
                            "reason": f"corrupt JSON at line {line_no}: {exc}",
                        }
                    if row.get("seq") != expected_seq:
                        return {
                            "valid": False,
                            "entries": count,
                            "broken_at_seq": expected_seq,
                            "reason": f"sequence gap at seq={expected_seq}",
                        }
                    if row.get("prev_hash") != expected_prev:
                        return {
                            "valid": False,
                            "entries": count,
                            "broken_at_seq": expected_seq,
                            "reason": "prev_hash mismatch",
                        }
                    recomputed = compute_entry_hash(row)
                    if row.get("entry_hash") != recomputed:
                        return {
                            "valid": False,
                            "entries": count,
                            "broken_at_seq": expected_seq,
                            "reason": "entry_hash mismatch",
                        }
                    expected_prev = recomputed
                    expected_seq += 1
                    count += 1
            return {"valid": True, "entries": count, "head_hash": expected_prev}
