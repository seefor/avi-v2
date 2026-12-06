"""Tool contracts.

``ToolProposal`` is what the model returns. It is **untrusted**: it is
schema-checked here and authorized separately by ``avi_core.security``. It has no
field for a device command; tools map to fixed commands inside the Collector.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ToolName(StrEnum):
    """The closed set of tools AVI can run. Anything else is denied by policy."""

    BGP_SUMMARY = "bgp_summary"
    DEVICE_FACTS = "device_facts"


@dataclass(frozen=True)
class ToolSpec:
    """Catalog entry for a tool: its name, what the model is told, and whether it's read-only."""

    name: ToolName
    description: str
    read_only: bool


TOOL_CATALOG: dict[ToolName, ToolSpec] = {
    ToolName.BGP_SUMMARY: ToolSpec(
        name=ToolName.BGP_SUMMARY,
        description="Read BGP neighbor state (peer address, ASN, session state, prefixes) for one device.",
        read_only=True,
    ),
    ToolName.DEVICE_FACTS: ToolSpec(
        name=ToolName.DEVICE_FACTS,
        description="Read device facts (model, software version, serial number, uptime) for one device.",
        read_only=True,
    ),
}


class ToolProposal(BaseModel):
    """A model's proposed action. Untrusted until a policy authorizes it."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    action: Literal["call_tool", "decline"]
    tool: str | None = Field(default=None, min_length=1, max_length=64)
    device: str | None = Field(default=None, min_length=1, max_length=64)
    reason: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def _fields_match_action(self) -> ToolProposal:
        if self.action == "call_tool" and (not self.tool or not self.device):
            raise ValueError("call_tool requires both tool and device")
        if self.action == "decline" and not self.reason:
            raise ValueError("decline requires a reason")
        return self
