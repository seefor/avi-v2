"""Multi-device collection. Deterministic, sequential, and model-free.

    scope ─▶ limits ─▶ authorize EVERY device ─▶ collect one at a time, record each ─▶ outcome + manifest

Authorization is all or nothing: one denied device means nothing is collected.
Collection isn't: one failed device never hides or discards another's result.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from avi_core.collector.base import Collector
from avi_core.contracts.observation import CollectedData, CollectionError, evidence_kind
from avi_core.contracts.state import NetworkSnapshot
from avi_core.evidence.store import EvidenceStore, EvidenceWriteError, UnstorablePayloadError
from avi_core.observability.state import AsOfNotAllowedError, load_snapshot
from avi_core.orchestration.workflow import unexpected_errors_recorded
from avi_core.security.policy import AuthorizedToolCall, ReadOnlyPolicy
from avi_core.security.redaction import Redactor


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class SnapshotRun:
    """What a snapshot request produced. ``snapshot`` is set only when ``status`` is ``recorded``."""

    run_id: str | None
    status: Literal["recorded", "rejected", "evidence_unavailable"]
    message: str
    snapshot: NetworkSnapshot | None = None


class SnapshotWorkflow:
    """Collect one tool from several devices. It has no planner and can't be given one."""

    def __init__(  # noqa: PLR0913 - injected dependencies, keyword-only where optional
        self,
        policy: ReadOnlyPolicy,
        collector: Collector,
        store: EvidenceStore,
        *,
        max_devices: int,
        max_age_s: int,
        redactor: Redactor | None = None,
        clock: Callable[[], datetime] = _utc_now,
        progress: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._policy = policy
        self._collector = collector
        self._store = store
        self._max_devices = max_devices
        self._max_age_s = max_age_s
        self._redactor = redactor or Redactor()
        self._clock = clock
        self._progress = progress

    def collect(self, tool: str, devices: Sequence[str] | None, as_of: datetime | None = None) -> SnapshotRun:
        """Collect ``tool`` from ``devices``, or from the whole inventory when ``devices`` is None."""
        if as_of is not None and evidence_kind(self._collector.source) != "simulated":
            raise AsOfNotAllowedError("as-of is only for recorded (simulated or captured) evidence")
        requested = sorted(set(self._policy.device_names() if devices is None else devices))
        try:
            run_id = self._store.start_run("snapshot", None)
        except EvidenceWriteError as exc:
            return SnapshotRun(
                None, "evidence_unavailable", f"Nothing was run: the evidence store is unavailable ({exc})."
            )
        self._progress(f"run {run_id}")  # first, so an interrupted run can still be opened
        try:
            with unexpected_errors_recorded(self._store, run_id):
                refusal, calls = self._authorize(run_id, tool, requested)
                if refusal is not None:
                    self._store.record_audit(run_id, "outcome", {"status": "rejected", "message": refusal})
                    return SnapshotRun(run_id, "rejected", refusal)
                for number, call in enumerate(calls, start=1):
                    self._progress(f"collecting {call.device} ({number}/{len(calls)})")
                    self._collect_one(run_id, call)
                self._store.record_audit(
                    run_id, "outcome", {"status": "collected"}, {"manifest": self._store.manifest(run_id)}
                )
        except EvidenceWriteError as exc:
            return SnapshotRun(
                run_id, "evidence_unavailable",
                f"Stopped: evidence could not be persisted ({exc}). Collected results were withheld, "
                "and this run's record is incomplete.",
            )
        snapshot = load_snapshot(self._store, run_id, now=self._clock(), max_age_s=self._max_age_s, as_of=as_of)
        return SnapshotRun(run_id, "recorded", snapshot.status, snapshot)

    def _authorize(self, run_id: str, tool: str, requested: list[str]) -> tuple[str | None, list[AuthorizedToolCall]]:
        """Decide every device before any collection. Returns a refusal, or the authorized calls."""
        if not requested:
            return "no devices requested", []
        if len(requested) > self._max_devices:
            return f"{len(requested)} devices requested; the limit is {self._max_devices} per run", []
        calls, denials = [], []
        for device in requested:
            decision, call = self._policy.evaluate(tool, device)
            authorized = None if call is None else {"requested_tool": call.tool.value, "requested_device": call.device}
            self._store.record_audit(run_id, "policy_decision", decision.model_dump(), authorized)
            if call is None:
                denials.append(decision.reason)
            else:
                calls.append(call)
        if denials:
            reasons = "; ".join(dict.fromkeys(denials))
            return self._redactor.text(f"nothing was collected: {reasons}"), []
        self._store.record_audit(
            run_id, "collection_scope", {"max_devices": self._max_devices}, {"tool": tool, "devices": requested}
        )
        return None, calls

    def _collect_one(self, run_id: str, call: AuthorizedToolCall) -> None:
        """Collect one device and record the result at once. Every failure becomes that device's evidence."""
        attempted_at = self._clock()
        try:
            collected = self._checked(call, self._collector.collect(call))
        except CollectionError as exc:
            if (exc.device, exc.tool) != (call.device, call.tool.value):
                exc = CollectionError(
                    "unexpected", call.device, call.tool.value, "the collector reported a failure for another call"
                )
            self._store.record_collection_error(run_id, exc, self._collector.source, attempted_at)
            return
        except Exception as exc:  # noqa: BLE001 - one device's surprise mustn't discard the others
            error = CollectionError(
                "unexpected", call.device, call.tool.value, self._redactor.text(f"{type(exc).__name__}: {exc}")
            )
            self._store.record_collection_error(run_id, error, self._collector.source, attempted_at)
            return
        try:
            self._store.record_observation(run_id, collected, attempted_at)
        except UnstorablePayloadError as exc:  # this device's data is the problem; a real store failure still stops
            error = CollectionError("parse", call.device, call.tool.value, str(exc), collected.source)
            self._store.record_collection_error(run_id, error, self._collector.source, attempted_at)

    @staticmethod
    def _checked(call: AuthorizedToolCall, collected: CollectedData) -> CollectedData:
        if (collected.device, collected.tool, collected.data.device) != (call.device, call.tool, call.device):
            raise CollectionError("unexpected", call.device, call.tool.value, "the collector answered for another call")
        return collected
