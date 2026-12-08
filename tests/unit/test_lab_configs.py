"""Keep the device-side read-only role in sync with what AVI actually sends.

This checks the startup-configs statically. Whether EOS enforces the role as
written was verified on cEOS-lab 4.32.0F on 2026-12-08 (docs/LIVE_LAB_ACCEPTANCE.md,
step 7); this test models the two behaviours observed there.
"""

import re

import pytest

from avi_core.collector.eos import EOS_COMMANDS
from avi_core.collector.pyats.collector import READ_ONLY_EXEC_COMMANDS
from avi_core.config import PROJECT_ROOT

CONFIGS = sorted((PROJECT_ROOT / "lab" / "containerlab" / "configs").glob("*.cfg"))
RULE = re.compile(r"^\s+\d+\s+(permit|deny)\s+mode\s+exec\s+command\s+(.+)$")


def _exec_rules(text: str) -> list[tuple[str, re.Pattern]]:
    block = text.split("role avi-readonly", 1)[1].split("\n!", 1)[0]
    return [(m.group(1), re.compile(m.group(2))) for line in block.splitlines() if (m := RULE.match(line))]


def _decision(rules, command: str) -> str:
    # EOS authorizes the command without its output modifier ("show version | json"
    # is checked as "show version"); observed on cEOS-lab 4.32.0F, 2026-12-08.
    authorized = command.split("|", 1)[0].strip()
    # Rules are regex PREFIX matches (observed: "show version" permitted
    # "show version detail"), hence re.match, not fullmatch.
    for action, pattern in rules:  # EOS evaluates rules in sequence order; first match wins
        if pattern.match(authorized):
            return action
    return "deny"


@pytest.mark.parametrize("config", CONFIGS, ids=lambda p: p.stem)
def test_avi_account_uses_the_restricted_role(config):
    text = config.read_text()
    assert "aaa authorization commands all default local" in text
    assert re.search(r"^username avi-ro .*role avi-readonly ", text, re.M)
    assert "role network-operator" not in text


@pytest.mark.parametrize("config", CONFIGS, ids=lambda p: p.stem)
def test_role_permits_exactly_what_avi_sends(config):
    rules = _exec_rules(config.read_text())
    for command in [*EOS_COMMANDS.values(), *READ_ONLY_EXEC_COMMANDS]:
        assert _decision(rules, command) == "permit", command
    for command in ["configure", "configure terminal", "show running-config", "bash", "reload",
                    "copy running-config startup-config", "write memory", "clear ip bgp *",
                    "show running-config | json",
                    "show version detail", "show ip bgp summary vrf all", "show ip bgp neighbors"]:
        assert _decision(rules, command) == "deny", command
