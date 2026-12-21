"""Arista EOS command map and JSON normalizers.

Genie has no EOS parsers, so AVI asks EOS for native JSON (``| json``) and
validates it here. The model never parses device output.

The command map is fixed: a tool name selects a command, and no caller can
supply command text.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from avi_core.contracts.bgp import BgpNeighbor, BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName

EOS_COMMANDS: dict[ToolName, str] = {
    ToolName.BGP_SUMMARY: "show ip bgp summary | json",
    ToolName.DEVICE_FACTS: "show version | json",
}


def _object(value: Any, what: str) -> dict[str, Any]:
    """Require a JSON object. Device output is untrusted; never assume its shape."""
    if not isinstance(value, dict):
        raise TypeError(f"{what} is {type(value).__name__}, expected an object")
    return value


def _asn(value: Any) -> int:
    """EOS reports ASNs as strings ("65000"). Accept that or an int; reject bools and floats."""
    if isinstance(value, bool):
        raise TypeError("ASN must not be a boolean")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    raise ValueError(f"unsupported ASN format: {value!r}")


def parse_bgp_summary(device: str, doc: dict[str, Any]) -> BgpSummary:
    """Normalize ``show ip bgp summary | json`` (default VRF)."""
    vrfs = _object(doc["vrfs"], "vrfs")
    if not vrfs:
        return BgpSummary(device=device, bgp_running=False)
    vrf = _object(vrfs["default"], "vrfs.default")
    peers = _object(vrf["peers"], "vrfs.default.peers")
    neighbors = tuple(
        BgpNeighbor(
            peer_address=address,
            peer_asn=_asn(peer["asn"]),
            state=peer["peerState"],
            prefixes_received=peer.get("prefixReceived"),
            prefixes_accepted=peer.get("prefixAccepted"),
            description=peer.get("description"),
        )
        for address, peer in ((a, _object(p, f"peer {a}")) for a, p in peers.items())
    )
    return BgpSummary(
        device=device,
        vrf="default",
        bgp_running=True,
        router_id=vrf.get("routerId"),
        local_asn=_asn(vrf["asn"]),
        neighbors=neighbors,
    )


def parse_device_facts(device: str, doc: dict[str, Any]) -> DeviceFacts:
    """Normalize ``show version | json``."""
    doc = _object(doc, "show version output")
    return DeviceFacts(
        device=device,
        model=doc["modelName"],
        software_version=doc["version"],
        serial_number=doc.get("serialNumber") or None,
        system_mac=doc.get("systemMacAddress"),
        uptime_seconds=doc.get("uptime"),
    )


_PARSERS: dict[ToolName, Callable[[str, dict[str, Any]], BgpSummary | DeviceFacts]] = {
    ToolName.BGP_SUMMARY: parse_bgp_summary,
    ToolName.DEVICE_FACTS: parse_device_facts,
}


# Verbatim prefix of the EOS role-authorization refusal (cEOS-lab 4.32.0F, 2026-12-08).
EOS_AUTHORIZATION_DENIED = "% Authorization denied for command"


def _reject_constant(name: str) -> None:
    """NaN and Infinity aren't JSON, and evidence can't be stored canonically with them."""
    raise ValueError(f"{name} is not valid JSON")


def _finite(text: str) -> float:
    """Refuse numbers like ``1e999``, which Python would silently read as infinity."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("a number is out of range")
    return value


def _describe(exc: Exception) -> str:
    """Say which field failed and why, without quoting the input.

    Pydantic shortens quoted input before anything can redact it, which could
    leave part of a secret behind.
    """
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False, include_context=False)
        )
    return str(exc)


def decode_json(device: str, tool: ToolName, text: str) -> dict[str, Any]:
    """Decode device output as a JSON object, or raise a parse ``CollectionError``.

    Unicon returns an EOS authorization denial as ordinary output (no exception),
    so it is recognised here and reported as ``auth``, not as a parse error.
    """
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    if first_line.startswith(EOS_AUTHORIZATION_DENIED):
        raise CollectionError("auth", device, tool.value, f"device refused the command: {first_line}")
    try:
        doc = json.loads(text, parse_constant=_reject_constant, parse_float=_finite)
    except (ValueError, RecursionError) as exc:
        raise CollectionError("parse", device, tool.value, f"output is not JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise CollectionError("parse", device, tool.value, "output is not a JSON object")
    return doc


def normalize(device: str, tool: ToolName, doc: dict[str, Any]) -> BgpSummary | DeviceFacts:
    """Validate EOS JSON into a contract. Any shape problem fails closed."""
    try:
        return _PARSERS[tool](device, doc)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, ValidationError) as exc:
        raise CollectionError(
            "parse", device, tool.value, f"unexpected EOS output shape: {type(exc).__name__}: {_describe(exc)}"
        ) from exc
