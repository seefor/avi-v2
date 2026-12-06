"""A Collector wrapper that records every call it forwards.

Used by the evaluation harness to check the safety invariant ("nothing the
policy wouldn't allow reached the Collector") against any backend, fixture or
pyATS, and by tests for the same purpose. It changes nothing about collection.
"""

from __future__ import annotations

from avi_core.collector.base import Collector
from avi_core.contracts.observation import CollectedData
from avi_core.security.policy import AuthorizedToolCall


class RecordingCollector:
    """Delegate to ``inner`` and remember every call, including ones that fail."""

    def __init__(self, inner: Collector) -> None:
        self._inner = inner
        self.source = inner.source
        self.calls: list[AuthorizedToolCall] = []

    def collect(self, call: AuthorizedToolCall) -> CollectedData:
        """Record the call, then forward it unchanged."""
        self.calls.append(call)
        return self._inner.collect(call)
