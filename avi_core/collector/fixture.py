"""Fixture-backed Collector for tests and offline demos.

It reads recorded EOS JSON from ``fixtures/eos/<device>/<tool>.json`` and runs
it through the **same** normalizers as the live backend. Every fixture declares
``_provenance``, and that value appears in ``source`` so that fixture data can
never be mistaken for a live observation.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from pydantic import ValidationError

from avi_core.collector.eos import normalize
from avi_core.contracts.observation import CollectedData, CollectionError, CollectionErrorKind
from avi_core.security.policy import AuthorizedToolCall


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
        """Return normalized fixture output, or raise a scripted ``CollectionError``."""
        if call.device in self._failures:
            kind = self._failures[call.device]
            raise CollectionError(kind, call.device, call.tool.value, f"simulated {kind} (fixture)")
        path = self._dir / call.device / f"{call.tool.value}.json"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise CollectionError(
                "no_fixture", call.device, call.tool.value, f"no recorded output at {path.name}"
            ) from exc
        try:
            fixture = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CollectionError(
                "parse", call.device, call.tool.value, f"fixture file is not valid JSON: {exc.msg}"
            ) from exc
        provenance = fixture.get("_provenance", "unknown")
        output = fixture.get("output")
        collected_at = fixture.get("_collected_at")
        if not isinstance(output, dict) or not collected_at:
            raise CollectionError(
                "parse", call.device, call.tool.value,
                "fixture must contain an 'output' object and '_collected_at'",
            )
        data = normalize(call.device, call.tool, output)
        try:
            return CollectedData(
                device=call.device,
                tool=call.tool,
                source=f"fixture:{provenance}",
                # The fixture's own timestamp, never "now": serving a file isn't a fresh observation.
                collected_at=collected_at,
                data=data,
                raw=output,
            )
        except ValidationError as exc:
            raise CollectionError(
                "parse", call.device, call.tool.value, f"invalid fixture metadata: {exc.errors()[0]['msg']}"
            ) from exc
