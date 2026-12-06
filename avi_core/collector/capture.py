"""Turn a live collection into a sanitized, provenance-labelled fixture.

Used by ``lab/scripts/capture_fixtures.py`` at the live-lab gate. Captured
fixtures validate the parsers against real cEOS output; synthetic fixtures stay
for edge cases and failure testing. See ``fixtures/README.md``.

Sanitization replaces device identifiers (serial numbers, MAC addresses) with
stable placeholders. Lab devices have no secrets in this output, but the habit
matters: AVI must never commit identifiers from a network it doesn't own.
"""

from __future__ import annotations

import re
from typing import Any

from avi_core.contracts.observation import CollectedData
from avi_core.security.redaction import Redactor

# Colon (00:1c:73:..), hyphen (00-1c-73-..) and Cisco/Arista dotted (001c.7300.0001) forms.
_MAC = re.compile(
    r"\b(?:[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}|[0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5}"
    r"|[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}\.[0-9a-fA-F]{4})\b"
)
LIVE_SOURCES = frozenset({"pyats-unicon"})
_IDENTIFIER_KEYS = {"serialNumber": "SANITIZED-SERIAL"}
_MAC_PLACEHOLDER = "00:00:5e:00:53:00"  # RFC 7042 documentation range


def sanitize(value: Any) -> Any:
    """Recursively replace serial numbers and MAC addresses (in keys and values) with placeholders.

    Lab addressing (management IPs, peer addresses, router IDs, hostnames) is
    deliberately kept: it is this repository's own documented lab plan, and the
    parsers must be validated against it.
    """
    if isinstance(value, dict):
        return {
            sanitize(k): _IDENTIFIER_KEYS[k] if k in _IDENTIFIER_KEYS else sanitize(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return _MAC.sub(_MAC_PLACEHOLDER, value)
    return value


def to_fixture(
    collected: CollectedData, eos_version: str, command: str, redactor: Redactor | None = None
) -> dict[str, Any]:
    """Build a captured-fixture document from a live ``CollectedData``.

    Only output from a known live backend is accepted (an allow-list, so a new
    non-live source can't be mislabelled as a capture by accident).
    """
    if collected.source not in LIVE_SOURCES:
        raise ValueError(f"refusing to label '{collected.source}' output as a live capture")
    redactor = redactor or Redactor()
    return {
        "_provenance": "captured",
        "_source": collected.source,
        "_eos_version": eos_version,
        "_command": command,
        "_collected_at": collected.collected_at.isoformat(),
        "_sanitized": True,
        "output": redactor.data(sanitize(collected.raw)),
    }
