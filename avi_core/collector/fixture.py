"""Fixture-backed Collector for tests and offline demos.

It reads recorded EOS JSON from ``<fixtures_dir>/<device>/<tool>.json`` (default ``fixtures/eos/synthetic``) and runs
it through the **same** normalizers as the live backend. Every fixture declares
``_provenance`` and ``_collected_at``. Provenance appears in ``source`` so that
fixture data can never be mistaken for a live observation, and the timestamp is
the fixture's own, never "now".
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

from pydantic import ValidationError

from avi_core.collector.eos import normalize
from avi_core.contracts.observation import CollectedData, CollectionError, CollectionErrorKind
from avi_core.inventory import DEVICE_NAME_PATTERN
from avi_core.security.policy import AuthorizedToolCall

_DEVICE_NAME = re.compile(DEVICE_NAME_PATTERN)


@dataclass(frozen=True)
class _Fixture:
    output: dict[str, Any]
    provenance: str
    collected_at: str
    command: str | None


class FixtureCollector:
    """Serve recorded device output. Never touches a network."""

    source = "fixture"

    def __init__(
        self,
        fixtures_dir: Path,
        failures: Mapping[str, CollectionErrorKind] | None = None,
    ) -> None:
        self._dir = fixtures_dir
        self._failures = dict(failures or {})

    def collect(self, call: AuthorizedToolCall) -> CollectedData:
        """Return normalized fixture output, or raise a typed ``CollectionError``."""
        if call.device in self._failures:
            kind = self._failures[call.device]
            raise CollectionError(kind, call.device, call.tool.value, f"simulated {kind} (fixture)")
        fixture = self._load(call)
        source = f"fixture:{fixture.provenance}"
        try:
            data = normalize(call.device, call.tool, fixture.output)
        except CollectionError as exc:
            exc.source = source
            raise
        try:
            return CollectedData(
                device=call.device,
                tool=call.tool,
                source=source,
                collected_at=fixture.collected_at,
                data=data,
                raw=fixture.output,
                command=fixture.command,
            )
        except ValidationError as exc:
            raise self._error(call, "parse", f"invalid fixture metadata: {exc.errors()[0]['msg']}") from exc

    def _load(self, call: AuthorizedToolCall) -> _Fixture:
        # Defense in depth: the device name becomes a path component, so re-check it
        # here rather than relying only on the policy having validated it.
        if not _DEVICE_NAME.fullmatch(call.device):
            raise self._error(call, "unexpected", "device name is not a valid inventory name")
        path = self._dir / call.device / f"{call.tool.value}.json"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise self._error(call, "no_fixture", f"no recorded output at {path.name}") from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise self._error(call, "unexpected", f"can't read fixture: {type(exc).__name__}") from exc
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise self._error(call, "parse", f"fixture file is not valid JSON: {exc.msg}") from exc
        if not isinstance(doc, dict):
            raise self._error(call, "parse", "fixture root must be a JSON object")
        if "_simulated_error" in doc:
            raise self._simulated(call, doc)
        output, collected_at = doc.get("output"), doc.get("_collected_at")
        if not isinstance(output, dict) or not isinstance(collected_at, str) or not collected_at:
            raise self._error(call, "parse", "fixture needs an 'output' object and a '_collected_at' string")
        command = doc.get("_command")
        return _Fixture(
            output=output,
            provenance=str(doc.get("_provenance", "unknown")),
            collected_at=collected_at,
            command=command if isinstance(command, str) else None,
        )

    def _simulated(self, call: AuthorizedToolCall, doc: dict[str, Any]) -> CollectionError:
        """A hand-written failure, for offline practice. Only synthetic fixtures may contain one."""
        kind = doc["_simulated_error"]
        if doc.get("_provenance") != "synthetic" or kind not in get_args(CollectionErrorKind):
            return self._error(call, "parse", "'_simulated_error' needs synthetic provenance and a known error kind")
        error = self._error(call, kind, f"simulated {kind} (fixture)")
        error.source = "fixture:synthetic"
        return error

    @staticmethod
    def _error(call: AuthorizedToolCall, kind: CollectionErrorKind, message: str) -> CollectionError:
        return CollectionError(kind, call.device, call.tool.value, message)
