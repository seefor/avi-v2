"""Collector protocol shared by every backend."""

from __future__ import annotations

from typing import Protocol

from avi_core.contracts.observation import CollectedData
from avi_core.security.policy import AuthorizedToolCall


class Collector(Protocol):
    """Read-only collection. Accepts only policy-authorized calls.

    Implementations return validated ``CollectedData`` or raise
    ``CollectionError``. They must never change device configuration.
    """

    source: str

    def collect(self, call: AuthorizedToolCall) -> CollectedData:
        """Collect and normalize the state that ``call`` names."""
        ...
