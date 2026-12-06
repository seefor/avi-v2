"""Ollama provider using the local HTTP API (``/api/chat``) and structured outputs.

Uses only the standard library. Ollama's ``format`` parameter constrains
generation to a JSON schema, but AVI still validates the reply, because a
constraint at generation time is not a trust boundary. The endpoint itself is
treated as untrusted (threat T13): replies are size-bounded and must have the
expected shape.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from avi_core.orchestration.models.base import ChatMessage, ModelReply, ModelUnavailableError

MAX_REPLY_BYTES = 1_000_000


def _endpoint(base_url: str) -> str:
    """Return the chat endpoint for an http(s) base URL with no embedded credentials."""
    parts = urlsplit(base_url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"Ollama URL must be http(s)://host[:port], got scheme {parts.scheme!r}")
    if parts.username or parts.password:
        raise ValueError("Ollama URL must not contain credentials")
    return base_url.rstrip("/") + "/api/chat"


class OllamaProvider:
    """Chat with a local Ollama server."""

    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_s: float, temperature: float = 0.0) -> None:
        self._url = _endpoint(base_url)
        self.model = model
        self.temperature = temperature
        self._timeout_s = timeout_s

    def complete_json(self, messages: list[ChatMessage], schema: dict[str, Any]) -> ModelReply:
        """Ask Ollama for a schema-constrained JSON reply."""
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
                "format": schema,
                "stream": False,
                "options": {"temperature": self.temperature},
            }
        ).encode("utf-8")
        request = urllib.request.Request(  # noqa: S310 - scheme checked in _endpoint()
            self._url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            # Scheme is restricted to http(s) in _endpoint(), so urlopen can't read local files.
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:  # noqa: S310  # nosec B310
                raw = response.read(MAX_REPLY_BYTES + 1)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise ModelUnavailableError(f"Ollama at {self._url} unavailable: {type(exc).__name__}: {exc}") from exc
        if len(raw) > MAX_REPLY_BYTES:
            raise ModelUnavailableError(f"Ollama reply exceeded {MAX_REPLY_BYTES} bytes")
        try:
            text = json.loads(raw)["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:  # ValueError covers JSON and UTF-8 errors
            raise ModelUnavailableError(f"Unexpected Ollama response shape: {type(exc).__name__}") from exc
        if not isinstance(text, str):
            raise ModelUnavailableError("Ollama message content is not text")
        return ModelReply(text=text, provider=self.name, model=self.model)
