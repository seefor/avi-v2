"""Versioned record integrity for stored evidence.

Every record AVI writes is one canonical JSON document (the *envelope*) plus its
SHA-256. The envelope repeats the record's database columns inside the hashed
text, so changing a column, the provenance, or the payload no longer matches::

    {"meta": {...every column, plus provenance...}, "payload": {...}, "schema": "avi.observation/2"}

**Canonical form:** JSON with keys sorted, separators ``,`` and ``:``, non-ASCII
escaped, no NaN or Infinity, encoded as UTF-8. The hash covers exactly the stored
text.

**Version 1** is what Episode 01 wrote: the payload alone, with no ``schema`` key.
Its hash never covered the columns, so a version 1 record is readable but its
``coverage`` is ``payload_only``. It is never upgraded or rehashed: that would
certify metadata nobody can check. Any other ``schema`` value is refused.

**What this is not.** An unkeyed hash shows that a record is consistent with
itself, not who wrote it. Anyone who can write the database file can edit a
record and recompute its hash. See docs/THREAT_MODEL.md.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.observation import EvidenceKind, evidence_kind
from avi_core.contracts.tools import ToolName

OBSERVATION_SCHEMA = "avi.observation/2"
AUDIT_SCHEMA = "avi.audit/2"

Coverage = Literal["full", "payload_only"]

# Provenance that has no column of its own. Everything else in an observation's
# ``meta`` is a column, compared with the row on every read.
PROVENANCE_FIELDS = frozenset({"evidence_kind", "command", "attempted_at", "avi_version"})

_DATA_CONTRACTS: dict[str, type[BgpSummary] | type[DeviceFacts]] = {
    ToolName.BGP_SUMMARY.value: BgpSummary,
    ToolName.DEVICE_FACTS.value: DeviceFacts,
}


class IntegrityError(Exception):
    """A stored record doesn't match its hash, its columns, or its contract."""


@dataclass(frozen=True)
class OpenedRecord:
    """A record whose hash and (for version 2) columns were checked."""

    payload: dict[str, Any]
    provenance: dict[str, Any]
    coverage: Coverage


@dataclass(frozen=True)
class VerifiedObservation:
    """An observation with full integrity coverage and a contract-valid payload.

    Snapshot code accepts only this type. Like ``AuthorizedToolCall``, the rule
    that only ``avi_core/evidence/`` constructs it is enforced by
    ``tests/unit/test_architecture.py``.
    """

    evidence_id: str
    run_id: str
    device: str
    tool: str
    status: Literal["ok", "error"]
    source: str
    evidence_kind: EvidenceKind
    attempted_at: datetime | None
    collected_at: datetime | None
    recorded_at: datetime
    error_kind: str | None
    error_message: str | None
    data: BgpSummary | DeviceFacts | None
    sha256: str


@dataclass(frozen=True)
class RejectedObservation:
    """A stored observation that must not be used, and why."""

    evidence_id: str
    reason: str


def canonical(document: Mapping[str, Any]) -> tuple[str, str]:
    """Return the canonical text and its SHA-256. Raises ``ValueError``/``TypeError`` for non-JSON values."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return text, _digest(text)


def seal(schema: str, meta: Mapping[str, Any], payload: Mapping[str, Any]) -> tuple[str, str]:
    """Build a version 2 envelope and return its canonical text and hash."""
    return canonical({"schema": schema, "meta": dict(meta), "payload": dict(payload)})


def open_record(
    schema: str, columns: Mapping[str, Any], text: str, digest: str, provenance_fields: frozenset[str] = frozenset()
) -> OpenedRecord:
    """Verify a stored record against its hash and its database columns.

    ``columns`` must hold every column except the payload text and its hash, so a
    column added to the table without being sealed fails here instead of passing
    unprotected.
    """
    if not isinstance(text, str) or _digest(text) != digest:
        raise IntegrityError("payload hash mismatch")
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise IntegrityError("payload is not JSON") from exc
    if not isinstance(document, dict):
        raise IntegrityError("payload is not an object")
    if "schema" not in document:
        return OpenedRecord(payload=document, provenance={}, coverage="payload_only")
    if document["schema"] != schema:
        raise IntegrityError(f"unsupported integrity schema {document['schema']!r}")
    meta, payload = document.get("meta"), document.get("payload")
    if set(document) != {"schema", "meta", "payload"} or not isinstance(meta, dict) or not isinstance(payload, dict):
        raise IntegrityError("malformed integrity envelope")
    if set(meta) != set(columns) | provenance_fields:
        raise IntegrityError("integrity metadata doesn't cover the record's fields")
    changed = sorted(name for name, value in columns.items() if meta[name] != value)
    if changed:
        raise IntegrityError(f"metadata doesn't match the sealed record: {', '.join(changed)}")
    return OpenedRecord(
        payload=payload, provenance={name: meta[name] for name in provenance_fields}, coverage="full"
    )


def open_observation(columns: Mapping[str, Any], text: str, digest: str) -> OpenedRecord:
    """``open_record`` for the observations table, plus the payload's own device name."""
    record = open_record(OBSERVATION_SCHEMA, columns, text, digest, PROVENANCE_FIELDS)
    # Episode 01 payloads carry the device name too, so this one legacy column can be cross-checked.
    data = record.payload.get("data")
    if columns["status"] == "ok" and isinstance(data, dict) and data.get("device") != columns["device"]:
        raise IntegrityError("device doesn't match the observed data")
    return record


def verified_observation(columns: Mapping[str, Any], text: str, digest: str) -> VerifiedObservation:
    """Full verification. Refuses legacy records and payloads that break their contract."""
    record = open_observation(columns, text, digest)
    if record.coverage != "full":
        raise IntegrityError("legacy record: metadata isn't covered by its hash")
    if record.provenance["evidence_kind"] != evidence_kind(columns["source"]):
        raise IntegrityError("evidence kind doesn't match the source")
    ok = columns["status"] == "ok"
    try:
        collected_at = _time(columns["collected_at"])
        if ok == (collected_at is None):
            raise ValueError("collected_at must be set exactly when status is ok")
        return VerifiedObservation(
            evidence_id=columns["evidence_id"],
            run_id=columns["run_id"],
            device=columns["device"],
            tool=columns["tool"],
            status=columns["status"],
            source=columns["source"],
            evidence_kind=record.provenance["evidence_kind"],
            attempted_at=_time(record.provenance["attempted_at"]),
            collected_at=collected_at,
            recorded_at=datetime.fromisoformat(columns["recorded_at"]),
            error_kind=columns["error_kind"],
            error_message=None if ok else str(record.payload["message"]),
            data=restore_data(columns["tool"], record.payload["data"]) if ok else None,
            sha256=digest,
        )
    except (KeyError, TypeError, ValueError) as exc:  # pydantic's ValidationError is a ValueError
        detail = "contract validation failed" if isinstance(exc, ValidationError) else str(exc)
        raise IntegrityError(f"sealed record is not a valid observation: {detail}") from exc


def restore_data(tool: str, stored: Any) -> BgpSummary | DeviceFacts:
    """Rebuild normalized data from its stored form and require an exact match, computed counts included."""
    contract = _DATA_CONTRACTS[tool]
    if not isinstance(stored, dict):
        raise TypeError("data is not an object")
    fields = {k: v for k, v in stored.items() if k not in _computed(contract)}
    data = contract.model_validate(fields)
    if data.model_dump(mode="json") != stored:
        raise ValueError("stored data doesn't match its contract")
    return data


def _computed(contract: type[BaseModel]) -> set[str]:
    return set(contract.model_computed_fields)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _time(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return parsed
