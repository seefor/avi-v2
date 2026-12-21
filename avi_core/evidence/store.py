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
* Detected on read: each record's hash covers its payload **and** its columns
  (``avi_core.evidence.integrity``), so corruption or an edit that doesn't also
  recompute the hash raises ``IntegrityError``. Episode 01 records are the
  exception: their hash covers the payload only, and reads say so.
* The ``runs`` row (start time, mode, request) isn't hashed.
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
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal

from avi_core import __version__
from avi_core.contracts.observation import CollectedData, CollectionError, EvidenceKind, evidence_kind
from avi_core.evidence.integrity import (
    AUDIT_SCHEMA,
    OBSERVATION_SCHEMA,
    IntegrityError,
    RejectedObservation,
    VerifiedObservation,
    open_observation,
    open_record,
    restore_data,
    seal,
    verified_observation,
)
from avi_core.security.redaction import Redactor

AuditKind = Literal[
    "request_screen",
    "model_proposal",
    "planning_error",
    "grounding_check",
    "policy_decision",
    "collection_scope",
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
# Real EOS output nests about 6 levels. A fixed limit behaves the same on every Python version.
MAX_NESTING = 64

_SELECT_LAST_KNOWN = _SELECT_OBSERVATIONS + (  # noqa: S608 - joins two constants  # nosec B608
    " WHERE device = ? AND tool = ? AND status = 'ok' "
    "AND rowid < (SELECT rowid FROM observations WHERE evidence_id = ?) ORDER BY rowid DESC"
)
_SELECT_AUDIT = (
    "SELECT event_id, run_id, kind, recorded_at, payload_json, payload_sha256 "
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


class EvidenceWriteError(Exception):
    """Evidence could not be persisted. Callers must stop and say so."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _split(row: sqlite3.Row) -> tuple[dict[str, Any], str, str]:
    """Separate a row's columns from its sealed text and hash."""
    # sqlite3.Row iterates over values, so .keys() is required here.
    columns = {key: row[key] for key in row.keys() if not key.startswith("payload")}  # noqa: SIM118
    return columns, row["payload_json"], row["payload_sha256"]


def _observation_record(row: sqlite3.Row) -> dict[str, Any]:
    columns, text, digest = _split(row)
    try:
        record = open_observation(columns, text, digest)
    except IntegrityError as exc:
        raise IntegrityError(f"{columns['evidence_id']}: {exc}") from exc
    return {**columns, **record.provenance, "integrity": record.coverage, "payload": record.payload}


def _audit_record(row: sqlite3.Row) -> dict[str, Any]:
    columns, text, digest = _split(row)
    try:
        record = open_record(AUDIT_SCHEMA, columns, text, digest)
    except IntegrityError as exc:
        raise IntegrityError(f"{columns['event_id']}: {exc}") from exc
    return {**columns, "integrity": record.coverage, "payload": record.payload}


def _deeper_than(value: Any, limit: int) -> bool:
    """Whether nested data exceeds ``limit`` levels. Iterative, so depth can't break the check itself."""
    level = [value]
    for _ in range(limit + 1):
        level = [
            child
            for item in level if isinstance(item, (dict, list, tuple))
            for child in (item.values() if isinstance(item, dict) else item)
        ]
        if not level:
            return False
    return True


class UnstorablePayloadError(EvidenceWriteError):
    """This one payload can't be stored. The store itself is working."""


class EvidenceStore:
    """Append-only SQLite store for observations and audit events."""

    def __init__(self, path: Path | str = ":memory:", redactor: Redactor | None = None) -> None:
        self._redactor = redactor or Redactor()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path))
        try:
            self._conn.row_factory = sqlite3.Row
            # A corrupt byte must reach the hash check and fail there, not stop the read.
            self._conn.text_factory = lambda raw: raw.decode("utf-8", "replace")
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

    def start_run(self, mode: Literal["ask", "observe", "snapshot"], request: str | None) -> str:
        """Create a run and return its id."""
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        stored_request = None if request is None else self._redactor.text(request)
        self._write(
            "INSERT INTO runs (run_id, started_at, mode, request) VALUES (?, ?, ?, ?)",
            (run_id, _now(), mode, stored_request),
        )
        return run_id

    def record_observation(self, run_id: str, collected: CollectedData, attempted_at: datetime | None = None) -> str:
        """Persist a successful collection and return its evidence id."""
        if _deeper_than(collected.raw, MAX_NESTING):
            raise UnstorablePayloadError(f"evidence not persisted: data is nested deeper than {MAX_NESTING} levels")
        # Device-supplied keys are redacted too; the contract's own keys aren't.
        payload = {
            "data": self._redactor.values(collected.data.model_dump(mode="json")),
            "raw": self._redactor.data(collected.raw),
        }
        # Identity isn't secret, and a password that happens to equal it must not break the record.
        payload["data"]["device"] = collected.device
        try:
            restore_data(collected.tool.value, payload["data"])
        except (TypeError, ValueError) as exc:
            raise UnstorablePayloadError("evidence not persisted: redaction changed a typed field") from exc
        return self._insert_observation(
            run_id=run_id,
            device=collected.device,
            tool=collected.tool.value,
            status="ok",
            source=collected.source,
            collected_at=collected.collected_at.isoformat(),
            error_kind=None,
            command=collected.command,
            attempted_at=attempted_at,
            payload=payload,
        )

    def record_collection_error(
        self, run_id: str, error: CollectionError, source: str, attempted_at: datetime | None = None
    ) -> str:
        """Persist a failed collection. Failure is evidence too."""
        return self._insert_observation(
            run_id=run_id,
            device=error.device,
            tool=error.tool,
            status="error",
            source=error.source or source,
            collected_at=None,
            error_kind=error.kind,
            command=None,
            attempted_at=attempted_at,
            payload={"message": self._redactor.text(error.message)},
        )

    def record_audit(
        self, run_id: str, kind: AuditKind, payload: dict[str, Any], identity: dict[str, Any] | None = None
    ) -> str:
        """Persist an audit event (model proposal, policy decision, or error).

        ``payload`` is redacted. ``identity`` isn't: pass only names the policy has
        authorized, so a password that equals a device name can't break the record.
        """
        event_id = f"aud-{uuid.uuid4().hex[:12]}"
        recorded_at = _now()
        columns = {"event_id": event_id, "run_id": run_id, "kind": kind, "recorded_at": recorded_at}
        text, digest = self._seal(AUDIT_SCHEMA, columns, {**self._redactor.values(payload), **(identity or {})})
        self._write(
            "INSERT INTO audit_events (event_id, run_id, kind, recorded_at, payload_json, payload_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, run_id, kind, recorded_at, text, digest),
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
        audit = [_audit_record(row) for row in self._conn.execute(_SELECT_AUDIT, (run_id,))]
        observations = [
            _observation_record(row)
            for row in self._conn.execute(_SELECT_OBSERVATIONS + " WHERE run_id = ? ORDER BY rowid", (run_id,))
        ]
        return {"run": dict(run), "audit": audit, "observations": observations}

    def verified_audit(self, run_id: str) -> list[dict[str, Any]]:
        """A run's audit events, all with full coverage. Raises ``IntegrityError`` if any isn't."""
        if self._conn.execute(_SELECT_RUN, (run_id,)).fetchone() is None:
            raise KeyError(run_id)
        audit = [_audit_record(row) for row in self._conn.execute(_SELECT_AUDIT, (run_id,))]
        legacy = [event["event_id"] for event in audit if event["integrity"] != "full"]
        if legacy:
            raise IntegrityError(f"{legacy[0]}: legacy audit record: metadata isn't covered by its hash")
        return audit

    def verified_observations(self, run_id: str) -> list[VerifiedObservation | RejectedObservation]:
        """Every observation of a run, each either fully verified or explicitly rejected with a reason."""
        rows = self._conn.execute(_SELECT_OBSERVATIONS + " WHERE run_id = ? ORDER BY rowid", (run_id,))
        return [self._verify(row) for row in rows]

    def manifest(self, run_id: str) -> list[dict[str, str]]:
        """What a run recorded: each evidence ID with its device and record hash."""
        rows = self._conn.execute(
            "SELECT evidence_id, device, payload_sha256 FROM observations WHERE run_id = ? ORDER BY rowid", (run_id,)
        )
        return [
            {"evidence_id": row["evidence_id"], "device": row["device"], "sha256": row["payload_sha256"]} for row in rows
        ]

    def last_known(
        self, device: str, tool: str, kind: EvidenceKind, before_evidence_id: str
    ) -> VerifiedObservation | RejectedObservation | None:
        """The newest successful observation recorded before ``before_evidence_id``, of the same evidence kind.

        Legacy records don't qualify. A damaged record is returned as rejected:
        silently using an older one instead would hide the damage.
        """
        rows = self._conn.execute(_SELECT_LAST_KNOWN, (device, tool, before_evidence_id))
        for row in rows:
            columns, text, digest = _split(row)
            try:
                if open_observation(columns, text, digest).coverage != "full":
                    continue
            except IntegrityError as exc:
                return RejectedObservation(columns["evidence_id"], str(exc))
            if evidence_kind(columns["source"]) == kind:
                return self._verify(row)
        return None

    @staticmethod
    def _verify(row: sqlite3.Row) -> VerifiedObservation | RejectedObservation:
        columns, text, digest = _split(row)
        try:
            return verified_observation(columns, text, digest)
        except IntegrityError as exc:
            return RejectedObservation(columns["evidence_id"], str(exc))

    def _insert_observation(  # noqa: PLR0913 - keyword-only, private
        self,
        *,
        run_id: str,
        device: str,
        tool: str,
        status: Literal["ok", "error"],
        source: str,
        collected_at: str | None,
        error_kind: str | None,
        command: str | None,
        attempted_at: datetime | None,
        payload: dict[str, Any],
    ) -> str:
        columns = {
            "evidence_id": f"evd-{uuid.uuid4().hex[:12]}",
            "run_id": run_id,
            "device": device,
            "tool": tool,
            "status": status,
            "source": source,
            "collected_at": collected_at,
            "recorded_at": _now(),
            "error_kind": error_kind,
        }
        provenance = {
            "evidence_kind": evidence_kind(source),
            "command": command,
            "attempted_at": None if attempted_at is None else attempted_at.isoformat(),
            "avi_version": __version__,
        }
        text, digest = self._seal(OBSERVATION_SCHEMA, {**columns, **provenance}, payload)
        self._write(
            "INSERT INTO observations (evidence_id, run_id, device, tool, status, source, "
            "collected_at, recorded_at, error_kind, payload_json, payload_sha256) "
            "VALUES (:evidence_id, :run_id, :device, :tool, :status, :source, "
            ":collected_at, :recorded_at, :error_kind, :payload_json, :payload_sha256)",
            {**columns, "payload_json": text, "payload_sha256": digest},
        )
        return columns["evidence_id"]

    @staticmethod
    def _seal(schema: str, meta: dict[str, Any], payload: dict[str, Any]) -> tuple[str, str]:
        try:
            return seal(schema, meta, payload)
        except (TypeError, ValueError, RecursionError) as exc:
            raise UnstorablePayloadError(f"evidence not persisted: not canonical JSON: {type(exc).__name__}") from exc

    def _write(self, sql: str, params: tuple[Any, ...] | dict[str, Any]) -> None:
        try:
            self._conn.execute(sql, params)
            self._conn.commit()
        except sqlite3.Error as exc:
            # The original write error is what the caller must see.
            with contextlib.suppress(sqlite3.Error):
                self._conn.rollback()
            raise EvidenceWriteError(f"evidence not persisted: {type(exc).__name__}: {exc}") from exc
