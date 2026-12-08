import copy
import json

import pytest

from avi_core.collector.eos import EOS_COMMANDS, decode_json, normalize
from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from tests.conftest import CAPTURED_DIR, load_fixture_output


def test_every_tool_has_a_read_only_show_json_command():
    for tool in ToolName:
        command = EOS_COMMANDS[tool]
        assert command.startswith("show ") and command.endswith("| json")


def test_bgp_summary_normalizes_fixture():
    summary = normalize("leaf1", ToolName.BGP_SUMMARY, load_fixture_output("leaf1", "bgp_summary"))
    assert isinstance(summary, BgpSummary)
    assert summary.local_asn == 65101
    assert summary.total_peers == 2 and summary.established_peers == 2
    assert {str(n.peer_address) for n in summary.neighbors} == {"10.0.1.0", "10.0.2.0"}


def test_device_facts_normalizes_fixture():
    facts = normalize("spine1", ToolName.DEVICE_FACTS, load_fixture_output("spine1", "device_facts"))
    assert isinstance(facts, DeviceFacts)
    assert facts.model == "cEOSLab"


def test_bgp_not_configured_is_an_observation_not_an_error():
    summary = normalize("leaf1", ToolName.BGP_SUMMARY, {"vrfs": {}})
    assert summary.bgp_running is False and summary.total_peers == 0


def test_idle_peer_is_preserved():
    doc = copy.deepcopy(load_fixture_output("leaf2", "bgp_summary"))
    first = next(iter(doc["vrfs"]["default"]["peers"].values()))
    first["peerState"] = "Idle"
    summary = normalize("leaf2", ToolName.BGP_SUMMARY, doc)
    assert summary.established_peers == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("vrfs"),
        lambda d: d["vrfs"]["default"].pop("peers"),
        lambda d: next(iter(d["vrfs"]["default"]["peers"].values())).update(peerState="Bogus"),
        lambda d: next(iter(d["vrfs"]["default"]["peers"].values())).update(asn="not-a-number"),
    ],
    ids=["no-vrfs", "no-peers", "unknown-state", "bad-asn"],
)
def test_unexpected_shapes_fail_closed(mutate):
    doc = copy.deepcopy(load_fixture_output("leaf1", "bgp_summary"))
    mutate(doc)
    with pytest.raises(CollectionError) as err:
        normalize("leaf1", ToolName.BGP_SUMMARY, doc)
    assert err.value.kind == "parse"


@pytest.mark.parametrize("text", ["% Invalid input", "[1, 2]", ""])
def test_non_object_output_fails_closed(text):
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.BGP_SUMMARY, text)
    assert err.value.kind == "parse"


def test_device_authorization_denial_is_reported_as_auth_not_parse():
    """Verbatim cEOS-lab 4.32.0F output, captured 2026-12-08. Unicon returns it without raising."""
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.BGP_SUMMARY, "% Authorization denied for command 'show ip bgp summary'")
    assert err.value.kind == "auth"
    assert "refused" in str(err.value)


# --- captured live output (cEOS-lab 4.32.0F, 2026-12-08, docs/LIVE_LAB_ACCEPTANCE.md step 9) ---

_CAPTURED = sorted(CAPTURED_DIR.glob("*/*.json"))


def test_captured_fixture_set_is_complete():
    assert len(_CAPTURED) == 8, "expected bgp_summary + device_facts for 4 devices"


@pytest.mark.parametrize("path", _CAPTURED, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_parser_accepts_real_eos_output(path):
    doc = json.loads(path.read_text())
    assert doc["_provenance"] == "captured" and doc["_sanitized"] is True
    result = normalize(path.parent.name, ToolName(path.stem), doc["output"])
    if isinstance(result, BgpSummary):
        assert result.total_peers == 2 and result.established_peers == 2
    else:
        assert isinstance(result, DeviceFacts) and result.model == "cEOSLab"
