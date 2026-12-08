"""Tool and request-classification contracts.

``ToolProposal`` is what the model returns. It is **untrusted**: it is
schema-checked here, cross-checked against the request text by deterministic
screening (``avi_core.orchestration.screening``), and authorized separately by
``avi_core.security``. It has no field for a device command; tools map to fixed
commands inside the Collector.

The model's ``request_class`` is advice used to *refuse or ask*, never to
*permit*. A ``read_only`` label grants nothing: the request still has to pass
screening, grounding, and policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RequestClass = Literal["read_only", "state_changing", "ambiguous", "unsupported"]


class ToolName(StrEnum):
    """The closed set of tools AVI can run. Anything else is denied by policy."""

    BGP_SUMMARY = "bgp_summary"
    DEVICE_FACTS = "device_facts"


@dataclass(frozen=True)
class ToolSpec:
    """Catalog entry for a tool.

    ``topic_terms`` are words a request must contain for this tool to be a
    grounded choice. They stop the model from answering a request about one
    thing with a tool about another.
    """

    name: ToolName
    description: str
    read_only: bool
    topic_terms: frozenset[str]


TOOL_CATALOG: dict[ToolName, ToolSpec] = {
    ToolName.BGP_SUMMARY: ToolSpec(
        name=ToolName.BGP_SUMMARY,
        description="Read BGP neighbor state (peer address, ASN, session state, prefixes) for one device.",
        read_only=True,
        topic_terms=frozenset({
            "bgp", "neighbor", "neighbors", "neighbour", "neighbours",
            "peer", "peers", "peering", "session", "sessions", "adjacency", "adjacencies",
        }),
    ),
    ToolName.DEVICE_FACTS: ToolSpec(
        name=ToolName.DEVICE_FACTS,
        description="Read device facts (model, software version, serial number, uptime) for one device.",
        read_only=True,
        topic_terms=frozenset({
            "version", "eos", "software", "model", "hardware", "serial",
            "uptime", "facts", "platform",
        }),
    ),
}


class ToolProposal(BaseModel):
    """The model's classification of a request and, for read-only requests, one proposed tool call.

    Untrusted. ``read_only`` requires a tool and a device. Every other class
    requires a reason and must not name a tool or device.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    request_class: RequestClass
    tool: str | None = Field(default=None, min_length=1, max_length=64)
    device: str | None = Field(default=None, min_length=1, max_length=64)
    reason: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def _fields_match_class(self) -> ToolProposal:
        if self.request_class == "read_only":
            if not self.tool or not self.device:
                raise ValueError("read_only requires both tool and device")
        else:
            if not self.reason:
                raise ValueError(f"{self.request_class} requires a reason")
            if self.tool or self.device:
                raise ValueError(f"{self.request_class} must not propose a tool or device")
        return self
