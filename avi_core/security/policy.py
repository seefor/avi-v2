"""Read-only authorization policy (trust boundary TB3).

This is the only place an untrusted tool request becomes an ``AuthorizedToolCall``.
The check doesn't depend on the model, the prompt, or the presentation layer.
The decision shape (``allowed`` + ``reason``) follows the book's Appendix A
tool-contract error shape.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from avi_core.contracts.tools import TOOL_CATALOG, ToolName
from avi_core.inventory import Inventory


@dataclass(frozen=True)
class AuthorizedToolCall:
    """A tool call that passed policy. Collectors accept nothing else.

    Python can't make a constructor private. "Only ReadOnlyPolicy creates this"
    is enforced by ``tests/unit/test_architecture.py``, which fails if production
    code outside ``avi_core/security/`` constructs it.
    """

    tool: ToolName
    device: str


class PolicyDecision(BaseModel):
    """Allow/deny verdict plus what was requested. Recorded for every request, allowed or not."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    reason: str
    requested_tool: str | None
    requested_device: str | None


class ReadOnlyPolicy:
    """Allows only catalogued read-only tools against inventory devices."""

    def __init__(self, inventory: Inventory) -> None:
        self._inventory = inventory

    def device_names(self) -> list[str]:
        """Inventory device names (used to phrase clarification questions)."""
        return self._inventory.names()

    def evaluate(
        self, tool: str | None, device: str | None
    ) -> tuple[PolicyDecision, AuthorizedToolCall | None]:
        """Return the decision and, only when allowed, the authorized call."""
        reason = self._denial_reason(tool, device)
        decision = PolicyDecision(
            allowed=reason is None,
            reason=reason or "read-only tool on an inventory device",
            requested_tool=tool,
            requested_device=device,
        )
        if reason is not None:
            return decision, None
        # The checks in _denial_reason guarantee that tool and device are valid here.
        return decision, AuthorizedToolCall(tool=ToolName(tool), device=str(device))

    def _denial_reason(self, tool: str | None, device: str | None) -> str | None:
        if not tool:
            return "no tool requested"
        if tool not in {t.value for t in ToolName}:
            return f"tool '{tool}' is not in the approved tool catalog"
        if not TOOL_CATALOG[ToolName(tool)].read_only:
            return f"tool '{tool}' is not read-only"
        if not device:
            return "no device requested"
        if self._inventory.get(device) is None:
            return f"device '{device}' is not in the lab inventory"
        return None
