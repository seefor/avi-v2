"""SQLite evidence store.

Two record types, one ``run_id`` to correlate them:

* ``observations``: network state returned by the Collector, including failures.
  This is operational evidence (NAF Observability, basic form).
* ``audit_events``: what AVI itself did: model proposals, policy decisions,
  planning errors. This is the agent trace and audit record.

Rows are append-only (triggers reject UPDATE and DELETE) and every payload carries
a sha256 so that tampering or corruption is detectable. Callers pass typed
contracts; nothing here accepts credentials.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from avi_core.contracts.observation import CollectedData, CollectionError

AuditKind = Literal["model_proposal", "planning_error", "policy_decision"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    request TEXT
);
CREATE TABLE IF NOT EXISTS observations (
    evidence_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    device TEXT NOT NULL,
    tool TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok', 'error')),
    source TEXT NOT NULL,
    collected_at TEXT,
    recorded_at TEXT NOT NULL,
    error_kind TEXT,
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    kind TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL
);
"""

_APPEND_ONLY_TABLES = ("runs", "observations", "audit_events")


class IntegrityError(Exception):
    """A stored payload no longer matches its recorded hash."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(payload: dict[str, Any]) -> tuple[str, str]:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


class EvidenceStore:
    """Append-only SQLite store for observations and audit events."""

    def __init__(self, path: Path | str = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        for table in _APPEND_ONLY_TABLES:
            for op in ("UPDATE", "DELETE"):
                self._conn.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} "
                    f"BEFORE {op} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                )
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()

    def start_run(self, mode: Literal["ask", "observe"], request: str | None) -> str:
        """Create a run and return its id."""
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        self._conn.execute(
            "INSERT INTO runs (run_id, started_at, mode, request) VALUES (?, ?, ?, ?)",
            (run_id, _now(), mode, request),
        )
        self._conn.commit()
        return run_id

    def record_observation(self, run_id: str, collected: CollectedData) -> str:
        """Persist a successful collection and return its evidence id."""
        payload = {
            "data": collected.data.model_dump(mode="json"),
            "raw": collected.raw,
        }
        return self._insert_observation(
            run_id=run_id,
            device=collected.device,
            tool=collected.tool.value,
            status="ok",
            source=collected.source,
            collected_at=collected.collected_at.isoformat(),
            error_kind=None,
            payload=payload,
        )

    def record_collection_error(self, run_id: str, error: CollectionError, source: str) -> str:
        """Persist a failed collection. Failure is evidence too."""
        return self._insert_observation(
            run_id=run_id,
            device=error.device,
            tool=error.tool,
            status="error",
            source=source,
            collected_at=None,
            error_kind=error.kind,
            payload={"message": error.message},
        )

    def record_audit(self, run_id: str, kind: AuditKind, payload: dict[str, Any]) -> str:
        """Persist an audit event (model proposal, policy decision, planning error)."""
        event_id = f"aud-{uuid.uuid4().hex[:12]}"
        text, digest = _canonical(payload)
        self._conn.execute(
            "INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, run_id, kind, _now(), text, digest),
        )
        self._conn.commit()
        return event_id

    def get_observation(self, evidence_id: str) -> dict[str, Any] | None:
        """Return an observation after verifying its hash, or None if absent."""
        row = self._conn.execute(
            "SELECT evidence_id, run_id, device, tool, status, source, collected_at, "
            "recorded_at, error_kind, payload_json, payload_sha256 "
            "FROM observations WHERE evidence_id = ?",
            (evidence_id,),
        ).fetchone()
        if row is None:
            return None
        cols = (
            "evidence_id", "run_id", "device", "tool", "status", "source",
            "collected_at", "recorded_at", "error_kind",
        )
        record = dict(zip(cols, row[:9], strict=True))
        record["payload"] = self._verified_payload(row[9], row[10], evidence_id)
        return record

    def run_records(self, run_id: str) -> dict[str, Any]:
        """Return the run header, its audit events, and its observations, hash-verified."""
        run = self._conn.execute(
            "SELECT run_id, started_at, mode, request FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if run is None:
            raise KeyError(run_id)
        audit = [
            {
                "event_id": event_id,
                "kind": kind,
                "recorded_at": recorded_at,
                "payload": self._verified_payload(text, digest, event_id),
            }
            for event_id, kind, recorded_at, text, digest in self._conn.execute(
                "SELECT event_id, kind, recorded_at, payload_json, payload_sha256 "
                "FROM audit_events WHERE run_id = ? ORDER BY rowid",
                (run_id,),
            )
        ]
        observation_ids = [
            r[0]
            for r in self._conn.execute(
                "SELECT evidence_id FROM observations WHERE run_id = ? ORDER BY rowid", (run_id,)
            )
        ]
        return {
            "run": dict(zip(("run_id", "started_at", "mode", "request"), run, strict=True)),
            "audit": audit,
            "observations": [self.get_observation(eid) for eid in observation_ids],
        }

    def _insert_observation(
        self,
        *,
        run_id: str,
        device: str,
        tool: str,
        status: Literal["ok", "error"],
        source: str,
        collected_at: str | None,
        error_kind: str | None,
        payload: dict[str, Any],
    ) -> str:
        evidence_id = f"evd-{uuid.uuid4().hex[:12]}"
        text, digest = _canonical(payload)
        self._conn.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                evidence_id, run_id, device, tool, status, source,
                collected_at, _now(), error_kind, text, digest,
            ),
        )
        self._conn.commit()
        return evidence_id

    @staticmethod
    def _verified_payload(text: str, digest: str, record_id: str) -> dict[str, Any]:
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
            raise IntegrityError(f"payload hash mismatch for {record_id}")
        return json.loads(text)
