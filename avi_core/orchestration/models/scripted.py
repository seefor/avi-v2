"""A provider that replays fixed replies. Used in tests and offline demos.

It records every prompt it receives, so tests can assert what the model was
(and wasn't) shown.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from avi_core.orchestration.models.base import ChatMessage, ModelReply, ModelUnavailableError


class ScriptedModelProvider:
    """Return pre-recorded replies in order."""

    name = "scripted"

    def __init__(self, replies: Iterable[str], model: str = "scripted") -> None:
        self._replies = list(replies)
        self.model = model
        self.received: list[list[ChatMessage]] = []

    def complete_json(self, messages: list[ChatMessage], schema: dict[str, Any]) -> ModelReply:
        """Return the next scripted reply."""
        self.received.append(list(messages))
        if not self._replies:
            raise ModelUnavailableError("scripted provider has no replies left")
        return ModelReply(text=self._replies.pop(0), provider=self.name, model=self.model)
