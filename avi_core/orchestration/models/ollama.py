"""Ollama provider using the local HTTP API (``/api/chat``) and structured outputs.

Uses only the standard library. Ollama's ``format`` parameter constrains
generation to a JSON schema, but AVI still validates the reply, because a
constraint at generation time is not a trust boundary.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from avi_core.orchestration.models.base import ChatMessage, ModelReply, ModelUnavailableError


class OllamaProvider:
    """Chat with a local Ollama server."""

    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_s: float) -> None:
        self._url = base_url.rstrip("/") + "/api/chat"
        self.model = model
        self._timeout_s = timeout_s

    def complete_json(self, messages: list[ChatMessage], schema: dict[str, Any]) -> ModelReply:
        """Ask Ollama for a schema-constrained JSON reply."""
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
                "format": schema,
                "stream": False,
                "options": {"temperature": 0},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            self._url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                raw = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ModelUnavailableError(f"Ollama at {self._url} unavailable: {exc}") from exc
        try:
            text = json.loads(raw)["message"]["content"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ModelUnavailableError(f"Unexpected Ollama response shape: {exc}") from exc
        return ModelReply(text=text, provider=self.name, model=self.model)
