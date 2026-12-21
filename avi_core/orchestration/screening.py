"""Deterministic request screening and grounding.

Two checks that don't depend on the model:

1. ``screen_request`` runs **before** the model, on the operator's original
   text (screening only reports which change words matched; it never stores or
   forwards the text). It normalizes Unicode, refuses non-ASCII letters (so a
   homoglyph like Cyrillic "с" can't hide "clear"), and refuses any request
   with state-changing language: AVI never runs "the read part" of a mixed
   read/write request.
2. ``check_grounding`` runs **after** the model proposes a read. Exactly one
   inventory device must be named, the tool's topic must be named, and no
   other topic AVI can't answer (OSPF, SSH, interfaces, ...) may be named.
   This stops silent substitution: answering one question with a read about
   something else.

These are **intent checks, not authorization**. They err on the side of
refusing or asking. ``avi_core.security.ReadOnlyPolicy`` remains the only
authorization gate, and it doesn't trust anything decided here.

Known residual gaps (docs/THREAT_MODEL.md, T1b): past participles and passive
phrasings ("the session should be cleared", "get it disabled") are not matched,
because the same forms are common in reads ("is BGP enabled?"). Those cases
depend on the model's classification and, ultimately, the policy, which can
only allow the two read tools. Sophisticated intent verification is Episode 06.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from avi_core.contracts.tools import TOOL_CATALOG, ToolName

_VERBS = ["configure", "reconfigure", "unshut", "add", "remove", "delete", "del", "erase", "create", "set", "unset", "change", "modify", "update", "edit", "replace", "rename", "enable", "disable", "activate", "deactivate", "reload", "reboot", "restart", "reset", "bounce", "flap", "kill", "stop", "start", "drain", "isolate", "clear", "write", "wr", "save", "apply", "push", "commit", "rollback", "revert", "restore", "fix", "deploy", "provision", "install", "upgrade", "downgrade", "copy", "advertise", "withdraw"]
_DOUBLED = {"set": "setting", "unset": "unsetting", "reset": "resetting", "stop": "stopping",
            "shut": "shutting", "commit": "committing", "unshut": "unshutting"}


def _ing(verb: str) -> str:
    if verb in _DOUBLED:
        return _DOUBLED[verb]
    return (verb[:-1] if verb.endswith("e") and not verb.endswith("ee") else verb) + "ing"


_VERB_FORMS = sorted({form for v in _VERBS for form in (v, v + "s", _ing(v))} | {"shut", "shutting", "shuts"},
                     key=len, reverse=True)

# Imperative change language, word-boundary matched, case-insensitive. Broad on
# purpose: a false positive costs a rephrase; a false negative could hand the
# operator a misleading read.
_STATE_CHANGING = re.compile(
    r"\b("
    r"conf(?:ig(?:ure)?)?\s+t(?:erm(?:inal)?)?|no\s+shut(?:down)?|shutdown|"
    r"bring(?:ing)?\s+(?:up|down)|turn(?:ing)?\s+(?:on|off)|tear(?:ing)?\s+down|"
    r"soft[\s-]+(?:refresh|reset|clear)|"
    + "|".join(re.escape(f) for f in _VERB_FORMS)
    + r")\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z0-9][a-z0-9-]*", re.IGNORECASE)
_NON_ASCII_LETTER = re.compile(r"[^\x00-\x7f]")

# Topics AVI has no tool for. Avoid words with common non-topic uses
# ("log" as in "log in" was removed after it broke a legitimate read, 2026-12-06). Naming one means the read tools would
# answer a different question, so AVI asks instead of guessing.
_FOREIGN_TOPICS = frozenset({
    "ospf", "isis", "is-is", "eigrp", "rip", "lldp", "cdp", "ssh", "telnet", "snmp", "ntp",
    "interface", "interfaces", "ethernet1", "ethernet2", "loopback0", "arp", "route", "routes",
    "routing", "vlan", "vlans", "lacp", "mlag", "stp", "spanning-tree", "address-table",
    "config", "configuration", "running-config", "startup-config", "logs", "logging", "syslog",
    "cpu", "memory", "temperature", "environment", "acl", "acls", "vrf", "vxlan", "evpn",
})

REFUSAL_STATE_CHANGE = (
    "AVI supports read-only operations only. This request asks for a change "
    "({matched}), so nothing was run, including any read-only part of it."
)
REFUSAL_NON_ASCII = (
    "AVI only screens plain ASCII requests; this one contains other letters, "
    "so nothing was run. Rephrase it in plain text."
)


@dataclass(frozen=True)
class ScreenResult:
    """Outcome of the pre-model screen."""

    state_changing: bool
    matched: tuple[str, ...]
    unscreenable: bool = False


@dataclass(frozen=True)
class GroundingResult:
    """Whether a proposed read is supported by the request's own words."""

    grounded: bool
    reason: str


def normalize_request(request: str) -> str:
    """NFKC-normalize and drop invisible format characters (zero-width spaces, joiners)."""
    folded = unicodedata.normalize("NFKC", request)
    return "".join(ch for ch in folded if unicodedata.category(ch) != "Cf")


def screen_request(request: str) -> ScreenResult:
    """Flag state-changing (or unscreenable) language before any model sees the request."""
    text = normalize_request(request)
    if _NON_ASCII_LETTER.search(text):
        return ScreenResult(state_changing=False, matched=(), unscreenable=True)
    matched = tuple(dict.fromkeys(m.group(0).lower() for m in _STATE_CHANGING.finditer(text)))
    return ScreenResult(state_changing=bool(matched), matched=matched)


def check_grounding(request: str, tool: str, device: str, device_names: list[str]) -> GroundingResult:
    """Require exactly one named device, the tool's topic, and no unanswerable topic."""
    try:
        spec = TOOL_CATALOG[ToolName(tool)]
    except ValueError:
        # Uncatalogued tools aren't grounding's concern: the policy denies them,
        # and the audit trail should show the policy doing so.
        return GroundingResult(True, "tool is not catalogued; deferring to policy")
    words = {w.lower() for w in _WORD.findall(normalize_request(request))}
    named_devices = sorted(words & {d.lower() for d in device_names})
    known = ", ".join(sorted(device_names))
    if len(named_devices) > 1:
        return GroundingResult(False, f"'ask' reads one device per request; you named "
                               f"{', '.join(named_devices)}. Use 'avi snapshot' for several.")
    if device.lower() not in words:
        return GroundingResult(False, f"the request doesn't name a device; which one did you mean ({known})?")
    foreign = sorted(words & _FOREIGN_TOPICS)
    if foreign:
        return GroundingResult(
            False,
            f"AVI can read BGP neighbor state or device facts, not {', '.join(foreign)}. "
            "What would you like to see?",
        )
    if not words & spec.topic_terms:
        return GroundingResult(
            False,
            f"the request doesn't say what to read; '{tool}' would be a guess. "
            "Ask for BGP neighbor state or device facts.",
        )
    return GroundingResult(True, "one device and the tool's topic are named in the request")
