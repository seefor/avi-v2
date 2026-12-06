"""Keep the device-side read-only role in sync with what AVI actually sends.

This checks the startup-configs statically. Whether EOS enforces the role as
written is verified only on a live node (docs/LIVE_LAB_ACCEPTANCE.md, step 7).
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
    for action, pattern in rules:  # EOS evaluates rules in sequence order; first match wins
        if pattern.fullmatch(command):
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
                    "show ip bgp summary | json ; configure"]:
        assert _decision(rules, command) == "deny", command
