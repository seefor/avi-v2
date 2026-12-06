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

    @property
    def is_fixture(self) -> bool:
        """True for recorded fixture data. Fixture sources always start with ``fixture:``."""
        return self.source.startswith("fixture")


class CollectionError(Exception):
    """A typed, device-level collection failure. Recorded as evidence, never swallowed."""

    def __init__(self, kind: CollectionErrorKind, device: str, tool: str, message: str) -> None:
        super().__init__(f"{kind} collecting {tool} from {device}: {message}")
        self.kind: CollectionErrorKind = kind
        self.device = device
        self.tool = tool
        self.message = message
