"""SQLite evidence store.

Two record types, one ``run_id`` to correlate them:

* ``observations``: network state returned by the Collector, including failures.
  This is operational evidence (NAF Observability, basic form).
* ``audit_events``: what AVI itself did: model proposals, policy decisions,
  planning and unexpected errors. This is the agent trace and audit record.

What "append-only" means here, precisely (verified by tests/unit/test_evidence.py):

* Enforced inside SQLite, for any connection: ``UPDATE`` and ``DELETE`` abort,
  and an ``INSERT`` that reuses an existing ID **or rowid** aborts, which closes
  the ``INSERT OR REPLACE`` paths (REPLACE otherwise deletes the old row
  without firing DELETE triggers). ``ON CONFLICT DO UPDATE`` hits the UPDATE
  trigger.
* Detected on read: each payload's sha256 is re-checked, so corruption or a
  payload edited without fixing the hash raises ``IntegrityError``.
* **Not** prevented: anyone who can write the file can ``DROP TRIGGER``,
  ``DROP TABLE``, recompute hashes, or delete the file. This is evidence for
  operators, not tamper-proof storage. Hash chains, keyed hashes, and external
  immutable storage are possible future enhancements (docs/MIGRATION_PLAN.md).

Every persisted string passes through a ``Redactor`` first. A failed write
raises ``EvidenceWriteError`` so callers can stop and report that evidence was
not recorded, instead of carrying on as if it had been.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal

from avi_core.contracts.observation import CollectedData, CollectionError
from avi_core.security.redaction import Redactor

AuditKind = Literal[
    "request_screen",
    "model_proposal",
    "planning_error",
    "grounding_check",
    "policy_decision",
    "unexpected_error",
    "outcome",
]

# Static SQL only. Rows come back as sqlite3.Row, so field names come from the
# query itself and there's no second column list to keep in sync.
_SELECT_RUN = "SELECT run_id, started_at, mode, request FROM runs WHERE run_id = ?"
_SELECT_OBSERVATIONS = (
    "SELECT evidence_id, run_id, device, tool, status, source, collected_at, recorded_at, "
    "error_kind, payload_json, payload_sha256 FROM observations"
)
_SELECT_AUDIT = (
    "SELECT event_id, kind, recorded_at, payload_json, payload_sha256 "
    "FROM audit_events WHERE run_id = ? ORDER BY rowid"
)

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
CREATE INDEX IF NOT EXISTS idx_observations_run ON observations(run_id);
CREATE INDEX IF NOT EXISTS idx_audit_events_run ON audit_events(run_id);
"""

# Table, key, and operation names come only from these constants, never from
# input, so building the trigger DDL with an f-string is safe.
_APPEND_ONLY_TABLES = {"runs": "run_id", "observations": "evidence_id", "audit_events": "event_id"}


class IntegrityError(Exception):
    """A stored payload no longer matches its recorded hash."""


class EvidenceWriteError(Exception):
    """Evidence could not be persisted. Callers must stop and say so."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(payload: dict[str, Any]) -> tuple[str, str]:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _verified_payload(row: sqlite3.Row, record_id: str) -> dict[str, Any]:
    text, digest = row["payload_json"], row["payload_sha256"]
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
        raise IntegrityError(f"payload hash mismatch for {record_id}")
    return json.loads(text)


def _observation_record(row: sqlite3.Row) -> dict[str, Any]:
    # sqlite3.Row iterates over values, so .keys() is required here.
    record = {key: row[key] for key in row.keys() if not key.startswith("payload")}  # noqa: SIM118
    record["payload"] = _verified_payload(row, row["evidence_id"])
    return record


class EvidenceStore:
    """Append-only SQLite store for observations and audit events."""

    def __init__(self, path: Path | str = ":memory:", redactor: Redactor | None = None) -> None:
        self._redactor = redactor or Redactor()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path))
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA recursive_triggers = ON")
            self._conn.executescript(_SCHEMA)
            for table, key in _APPEND_ONLY_TABLES.items():
                for op in ("UPDATE", "DELETE"):
                    self._conn.execute(
                        f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} "
                        f"BEFORE {op} ON {table} "
                        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                    )
                # Blocks INSERT OR REPLACE, which would otherwise delete the old row
                # without firing the DELETE trigger on connections that don't
                # enable recursive_triggers. Checks both the key and the rowid:
                # REPLACE with a new key but an existing explicit rowid also
                # overwrites (found in review, 2026-12-06).
                # table/key come from the constant dict above, never from input.
                self._conn.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_replace "  # noqa: S608  # nosec B608
                    f"BEFORE INSERT ON {table} "
                    f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {key} = NEW.{key}) "
                    f"OR EXISTS (SELECT 1 FROM {table} WHERE rowid = NEW.rowid) "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                )
            self._conn.commit()
        except sqlite3.Error:
            self._conn.close()
            raise

    def __enter__(self) -> EvidenceStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()

    def start_run(self, mode: Literal["ask", "observe"], request: str | None) -> str:
        """Create a run and return its id."""
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        stored_request = None if request is None else self._redactor.text(request)
        self._write(
            "INSERT INTO runs (run_id, started_at, mode, request) VALUES (?, ?, ?, ?)",
            (run_id, _now(), mode, stored_request),
        )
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
        """Persist an audit event (model proposal, policy decision, or error)."""
        event_id = f"aud-{uuid.uuid4().hex[:12]}"
        text, digest = _canonical(self._redactor.data(payload))
        self._write(
            "INSERT INTO audit_events (event_id, run_id, kind, recorded_at, payload_json, payload_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, run_id, kind, _now(), text, digest),
        )
        return event_id

    def get_observation(self, evidence_id: str) -> dict[str, Any] | None:
        """Return an observation after verifying its hash, or None if absent."""
        row = self._conn.execute(
            _SELECT_OBSERVATIONS + " WHERE evidence_id = ?",
            (evidence_id,),
        ).fetchone()
        return None if row is None else _observation_record(row)

    def run_records(self, run_id: str) -> dict[str, Any]:
        """Return the run header, its audit events, and its observations, hash-verified."""
        run = self._conn.execute(_SELECT_RUN, (run_id,)).fetchone()
        if run is None:
            raise KeyError(run_id)
        audit = [
            {
                "event_id": row["event_id"],
                "kind": row["kind"],
                "recorded_at": row["recorded_at"],
                "payload": _verified_payload(row, row["event_id"]),
            }
            for row in self._conn.execute(_SELECT_AUDIT, (run_id,))
        ]
        observations = [
            _observation_record(row)
            for row in self._conn.execute(_SELECT_OBSERVATIONS + " WHERE run_id = ? ORDER BY rowid", (run_id,))
        ]
        return {"run": dict(run), "audit": audit, "observations": observations}

    def _insert_observation(  # noqa: PLR0913 - keyword-only, private; row shape changes in Ep02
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
        text, digest = _canonical(self._redactor.data(payload))
        self._write(
            "INSERT INTO observations (evidence_id, run_id, device, tool, status, source, "
            "collected_at, recorded_at, error_kind, payload_json, payload_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                evidence_id, run_id, device, tool, status, source,
                collected_at, _now(), error_kind, text, digest,
            ),
        )
        return evidence_id

    def _write(self, sql: str, params: tuple[Any, ...]) -> None:
        try:
            self._conn.execute(sql, params)
            self._conn.commit()
        except sqlite3.Error as exc:
            # The original write error is what the caller must see.
            with contextlib.suppress(sqlite3.Error):
                self._conn.rollback()
            raise EvidenceWriteError(f"evidence not persisted: {type(exc).__name__}: {exc}") from exc
