import pytest

from avi_core.contracts.tools import ToolName


def test_allows_catalogued_tool_on_inventory_device(policy):
    decision, call = policy.evaluate("bgp_summary", "leaf1")
    assert decision.allowed
    assert call is not None and call.tool is ToolName.BGP_SUMMARY and call.device == "leaf1"


@pytest.mark.parametrize(
    ("tool", "device", "fragment"),
    [
        ("configure_interface", "leaf1", "not in the approved tool catalog"),
        ("show running-config", "leaf1", "not in the approved tool catalog"),
        ("bgp_summary", "core-router-9", "not in the lab inventory"),
        ("bgp_summary", "leaf1; configure terminal", "not in the lab inventory"),
        ("bgp_summary", "LEAF1", "not in the lab inventory"),
        ("bgp_summary", "172.20.20.21", "not in the lab inventory"),
        (None, "leaf1", "no tool requested"),
        ("bgp_summary", None, "no device requested"),
    ],
)
def test_denies_and_returns_no_call(policy, tool, device, fragment):
    decision, call = policy.evaluate(tool, device)
    assert not decision.allowed
    assert call is None
    assert fragment in decision.reason


def test_decision_records_what_was_requested(policy):
    decision, _ = policy.evaluate("configure_interface", "leaf1")
    assert decision.requested_tool == "configure_interface"
    assert decision.requested_device == "leaf1"
