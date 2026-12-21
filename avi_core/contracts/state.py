"""Multi-device state: what was asked, what each device answered, and how old it is.

``complete`` means every authorized device returned valid data. It says nothing
about whether the network is healthy, or whether the data is still fresh.
"""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, computed_field

from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.observation import EvidenceKind
from avi_core.contracts.tools import ToolName

DeviceOutcome = Literal[
    "ok",  # answered with valid data
    "unreachable", "timeout", "auth",  # no usable answer
    "malformed",  # answered, but the data failed validation
    "unexpected",  # any other recorded failure
    "integrity_invalid",  # evidence exists, or should, but can't be trusted
    "missing",  # authorized, but nothing was recorded
]
Freshness = Literal["fresh", "stale", "invalid_time"]
SnapshotStatus = Literal["complete", "partial", "failed", "interrupted", "invalid"]


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LastKnown(_Contract):
    """An earlier verified result, shown for context only. It's not from this run and never counted."""

    evidence_id: str
    run_id: str
    evidence_kind: EvidenceKind
    collected_at: AwareDatetime
    age_seconds: float
    freshness: Freshness


class DeviceResult(_Contract):
    """The outcome for one authorized device. Every authorized device has exactly one."""

    device: str
    outcome: DeviceOutcome
    detail: str | None = None
    evidence_id: str | None = None
    evidence_kind: EvidenceKind | None = None
    source: str | None = None
    collected_at: AwareDatetime | None = None
    age_seconds: float | None = None
    freshness: Freshness | None = None
    data: BgpSummary | DeviceFacts | None = None
    last_known: LastKnown | None = None
    last_known_problem: str | None = None

    @property
    def usable(self) -> bool:
        """Valid **and** fresh."""
        return self.outcome == "ok" and self.freshness == "fresh"


class NetworkSnapshot(_Contract):
    """One tool's result across every authorized device of a run, rebuilt from verified evidence."""

    run_id: str
    tool: ToolName
    status: SnapshotStatus
    as_of: AwareDatetime
    max_age_seconds: int
    devices: tuple[DeviceResult, ...]
    findings: tuple[str, ...] = ()

    @computed_field
    @property
    def requested(self) -> int:
        """Authorized devices in scope."""
        return len(self.devices)

    @computed_field
    @property
    def answered(self) -> int:
        """Devices that returned valid data, fresh or not."""
        return sum(1 for d in self.devices if d.outcome == "ok")

    @computed_field
    @property
    def usable(self) -> int:
        """Devices whose data is valid and fresh. Zero if the snapshot can't be trusted."""
        return 0 if self.status == "invalid" else sum(1 for d in self.devices if d.usable)

    @computed_field
    @property
    def clean(self) -> bool:
        """True only when nothing needs attention: complete, all fresh, no findings."""
        return self.status == "complete" and self.usable == self.requested and not self.findings
