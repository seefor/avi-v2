"""Typed contracts shared across NAF blocks."""

from avi_core.contracts.bgp import BgpNeighbor, BgpPeerState, BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.observation import CollectedData, CollectionError, CollectionErrorKind
from avi_core.contracts.tools import TOOL_CATALOG, RequestClass, ToolName, ToolProposal, ToolSpec

__all__ = [
    "TOOL_CATALOG",
    "BgpNeighbor",
    "BgpPeerState",
    "BgpSummary",
    "CollectedData",
    "CollectionError",
    "CollectionErrorKind",
    "DeviceFacts",
    "RequestClass",
    "ToolName",
    "ToolProposal",
    "ToolSpec",
]
