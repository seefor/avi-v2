"""What a Collector returns, and how it fails.

``collected_at`` is required and must be timezone-aware. A missing timestamp is a
contract violation, never silently replaced with "now".
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.tools import ToolName

EvidenceKind = Literal["simulated", "captured", "live", "unknown"]

# Allow-list: a source that isn't listed is "unknown" and can never pass as live.
_KIND_BY_SOURCE: dict[str, EvidenceKind] = {
    "pyats-unicon": "live",
    "fixture:captured": "captured",
    "fixture:synthetic": "simulated",
    "fixture": "simulated",  # a fixture-backend failure with no recording behind it
}
LIVE_SOURCES = frozenset(source for source, kind in _KIND_BY_SOURCE.items() if kind == "live")


def evidence_kind(source: str) -> EvidenceKind:
    """Classify a source as simulated, captured, or live evidence."""
    return _KIND_BY_SOURCE.get(source, "unknown")


CollectionErrorKind = Literal["timeout", "unreachable", "auth", "parse", "no_fixture", "unexpected"]


class CollectedData(BaseModel):
    """A validated observation: what was collected, from where, when, plus the unmodified device JSON in ``raw``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    tool: ToolName
    source: str
    collected_at: AwareDatetime
    data: BgpSummary | DeviceFacts
    raw: dict[str, Any]
    command: str | None = None

    @property
    def is_fixture(self) -> bool:
        """True for recorded fixture data. Fixture sources always start with ``fixture:``."""
        return self.source.startswith("fixture")


class CollectionError(Exception):
    """A typed, device-level collection failure. Recorded as evidence, never swallowed.

    ``source`` is set when the backend knows more than its own name, for example
    which kind of fixture failed.
    """

    def __init__(
        self, kind: CollectionErrorKind, device: str, tool: str, message: str, source: str | None = None
    ) -> None:
        super().__init__(f"{kind} collecting {tool} from {device}: {message}")
        self.kind: CollectionErrorKind = kind
        self.device = device
        self.tool = tool
        self.message = message
        self.source = source
