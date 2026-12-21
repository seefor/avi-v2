"""Rebuild a multi-device snapshot from stored evidence.

``load_snapshot`` is the only way to get a ``NetworkSnapshot``, including right
after collection, so what AVI shows is always what the evidence supports.

Three checks stay separate: record integrity (each record verifies), collection
completeness (authorized scope == recorded outcomes == the run's manifest), and
freshness (computed here from ``as_of``, never stored).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.state import DeviceOutcome, DeviceResult, Freshness, LastKnown, NetworkSnapshot, SnapshotStatus
from avi_core.contracts.tools import ToolName
from avi_core.evidence.integrity import IntegrityError, RejectedObservation, VerifiedObservation
from avi_core.evidence.store import EvidenceStore

RECORDED_KINDS = frozenset({"simulated", "captured"})
_OUTCOMES: dict[str, DeviceOutcome] = {
    "unreachable": "unreachable", "timeout": "timeout", "auth": "auth", "parse": "malformed",
}


class NotASnapshotError(Exception):
    """The run exists but never got as far as collecting a snapshot."""


class AsOfNotAllowedError(ValueError):
    """``as_of`` was used with evidence that isn't a recording."""


def load_snapshot(
    store: EvidenceStore, run_id: str, *, now: datetime, max_age_s: int, as_of: datetime | None = None
) -> NetworkSnapshot:
    """Verify a run's evidence and assemble its snapshot.

    Raises ``KeyError`` for an unknown run, ``NotASnapshotError`` for a run without
    one, and ``IntegrityError`` when the authorization scope itself can't be trusted.
    Damaged observations don't raise: they mark the snapshot ``invalid`` and name the device.
    """
    tool, scope, manifest = _scope_and_manifest(store.verified_audit(run_id), run_id)
    observations = store.verified_observations(run_id)
    if as_of is not None and any(
        isinstance(o, VerifiedObservation) and o.evidence_kind not in RECORDED_KINDS for o in observations
    ):
        raise AsOfNotAllowedError("as-of is only for recorded (simulated or captured) evidence")
    moment = as_of or now

    by_device, problems, findings = _reconcile(observations, scope, tool, manifest)
    devices = tuple(
        DeviceResult(device=device, outcome="integrity_invalid", detail="; ".join(problems[device]))
        if device in problems
        else _device_result(store, device, by_device.get(device), moment, max_age_s)
        for device in scope
    )
    untrusted = bool(findings or problems)
    findings += _state_findings(devices)
    return NetworkSnapshot(
        run_id=run_id,
        tool=tool,
        status=_status(devices, finished=manifest is not None, untrusted=untrusted),
        as_of=moment,
        max_age_seconds=max_age_s,
        devices=devices,
        findings=tuple(findings),
    )


def _scope_and_manifest(
    audit: list[dict[str, Any]], run_id: str
) -> tuple[ToolName, list[str], dict[str, dict[str, str]] | None]:
    """The authorized scope, and the manifest if the run finished. Every audit event is already verified."""
    events = defaultdict(list)
    for event in audit:
        events[event["kind"]].append(event["payload"])
    scopes, outcomes = events["collection_scope"], events["outcome"]
    if len(scopes) > 1 or len(outcomes) > 1:
        raise IntegrityError(f"{run_id}: more than one scope or outcome record")
    outcome = outcomes[0] if outcomes else None
    if not scopes:
        if outcome is not None and "manifest" in outcome:
            raise IntegrityError(f"{run_id}: the authorized scope record is missing")
        status = outcome["status"] if outcome else "interrupted before collection"
        raise NotASnapshotError(f"{run_id} has no snapshot (status: {status})")
    try:
        tool, scope = ToolName(scopes[0]["tool"]), list(scopes[0]["devices"])
        allowed = sorted(
            d["requested_device"] for d in events["policy_decision"]
            if d["allowed"] is True and d["requested_tool"] == tool.value
        )
        manifest = None
        # A run that stopped on an unexpected error has an outcome but no manifest.
        if outcome is not None and "manifest" in outcome:
            manifest = {entry["evidence_id"]: entry for entry in outcome["manifest"]}
    except (KeyError, TypeError, ValueError) as exc:
        raise IntegrityError(f"{run_id}: malformed scope or outcome record") from exc
    if allowed != sorted(scope) or not scope:
        raise IntegrityError(f"{run_id}: the scope doesn't match the recorded authorization decisions")
    return tool, scope, manifest


def _reconcile(
    observations: list[VerifiedObservation | RejectedObservation],
    scope: list[str],
    tool: ToolName,
    manifest: dict[str, dict[str, str]] | None,
) -> tuple[dict[str, VerifiedObservation], dict[str, list[str]], list[str]]:
    """Match recorded observations to the scope and manifest. Anything that doesn't fit is a problem."""
    by_device: dict[str, VerifiedObservation] = {}
    problems: dict[str, list[str]] = defaultdict(list)
    findings: list[str] = []

    def problem(device: str | None, text: str) -> None:
        if device in scope:
            problems[str(device)].append(text)
        else:
            findings.append(text)

    for observation in observations:
        listed = None if manifest is None else manifest.get(observation.evidence_id)
        if isinstance(observation, RejectedObservation):
            # The row's own device can't be trusted; only the manifest can name it.
            problem(listed["device"] if listed else None, f"{observation.evidence_id}: {observation.reason}")
        elif observation.device not in scope or observation.tool != tool.value:
            problem(None, f"{observation.evidence_id}: not part of the authorized scope")
        elif manifest is not None and (listed is None or listed["sha256"] != observation.sha256):
            problem(observation.device, f"{observation.evidence_id}: doesn't match the run's manifest")
        elif observation.device in by_device:
            problem(observation.device, f"{observation.evidence_id}: second result for one device")
        else:
            by_device[observation.device] = observation
    recorded = {observation.evidence_id for observation in observations}
    for evidence_id, entry in (manifest or {}).items():
        if evidence_id not in recorded:
            problem(entry["device"], f"{evidence_id}: recorded evidence is missing")
    return by_device, problems, findings


def _device_result(
    store: EvidenceStore, device: str, observation: VerifiedObservation | None, moment: datetime, max_age_s: int
) -> DeviceResult:
    if observation is None:
        return DeviceResult(device=device, outcome="missing", detail="no result was recorded")
    common = {
        "device": device,
        "evidence_id": observation.evidence_id,
        "evidence_kind": observation.evidence_kind,
        "source": observation.source,
    }
    if observation.collected_at is not None:
        return DeviceResult(
            **common,
            outcome="ok",
            collected_at=observation.collected_at,
            age_seconds=(moment - observation.collected_at).total_seconds(),
            freshness=_freshness(observation, moment, max_age_s),
            data=observation.data,
        )
    previous = store.last_known(device, observation.tool, observation.evidence_kind, observation.evidence_id)
    last_known = None
    if isinstance(previous, VerifiedObservation) and previous.collected_at is not None:
        last_known = LastKnown(
            evidence_id=previous.evidence_id,
            run_id=previous.run_id,
            evidence_kind=previous.evidence_kind,
            collected_at=previous.collected_at,
            age_seconds=(moment - previous.collected_at).total_seconds(),
            freshness=_freshness(previous, moment, max_age_s),
        )
    return DeviceResult(
        **common,
        outcome=_OUTCOMES.get(observation.error_kind or "", "unexpected"),
        detail=observation.error_message,
        last_known=last_known,
        last_known_problem=(
            f"{previous.evidence_id}: {previous.reason}" if isinstance(previous, RejectedObservation) else None
        ),
    )


def _freshness(observation: VerifiedObservation, moment: datetime, max_age_s: int) -> Freshness:
    collected_at = observation.collected_at
    assert collected_at is not None
    age = (moment - collected_at).total_seconds()
    # Recordings are older than the run that read them, so only live times must be in order.
    ordered = observation.evidence_kind != "live" or (
        observation.attempted_at is not None
        and observation.attempted_at <= collected_at <= observation.recorded_at
    )
    if age < 0 or not ordered:
        return "invalid_time"
    return "fresh" if age <= max_age_s else "stale"


def _state_findings(devices: tuple[DeviceResult, ...]) -> list[str]:
    findings = []
    kinds = sorted({str(d.evidence_kind) for d in devices if d.outcome == "ok"})
    if len(kinds) > 1:
        findings.append(f"evidence kinds are mixed: {', '.join(kinds)}")
    if "unknown" in kinds:
        findings.append("some evidence has no recognized source")
    by_router_id = defaultdict(list)
    for d in devices:
        if isinstance(d.data, BgpSummary) and d.data.router_id is not None:
            by_router_id[str(d.data.router_id)].append(d.device)
    findings += [
        f"duplicate router ID {router_id}: {', '.join(names)}"
        for router_id, names in by_router_id.items() if len(names) > 1
    ]
    return findings


def _status(devices: tuple[DeviceResult, ...], *, finished: bool, untrusted: bool) -> SnapshotStatus:
    if untrusted:
        return "invalid"
    if not finished:
        return "interrupted"
    answered = sum(1 for d in devices if d.outcome == "ok")
    if answered == len(devices):
        return "complete"
    return "partial" if answered else "failed"
