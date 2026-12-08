"""The model interface every provider implements.

Providers return raw text. Interpreting that text, and deciding whether to trust
it, is the caller's job. No provider-specific type escapes this package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ChatMessage:
    """One prompt message sent to a model."""

    role: Literal["system", "user"]
    content: str


@dataclass(frozen=True)
class ModelReply:
    """Raw model output. Untrusted until parsed and authorized."""

    text: str
    provider: str
    model: str


class ModelUnavailableError(Exception):
    """The model backend couldn't be reached or returned no usable reply."""


class ModelProvider(Protocol):
    """A chat model that can be asked for JSON conforming to a schema."""

    name: str
    model: str

    def complete_json(self, messages: list[ChatMessage], schema: dict[str, Any]) -> ModelReply:
        """Return the model's reply text. The schema is a request, not a guarantee."""
        ...
