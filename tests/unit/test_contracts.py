import pytest
from pydantic import ValidationError

from avi_core.contracts.bgp import BgpNeighbor, BgpSummary
from avi_core.contracts.tools import ToolProposal


def _neighbor(state: str = "Established", **kw):
    return BgpNeighbor(peer_address="10.0.1.0", peer_asn=65000, state=state, **kw)


def test_counts_are_derived_from_neighbors_not_supplied():
    summary = BgpSummary(
        device="leaf1", bgp_running=True, local_asn=65101,
        neighbors=(_neighbor(), _neighbor(state="Idle")),
    )
    assert summary.total_peers == 2
    assert summary.established_peers == 1


def test_summary_rejects_caller_supplied_counts():
    with pytest.raises(ValidationError):
        BgpSummary(device="leaf1", bgp_running=True, local_asn=65101, total_peers=9)


@pytest.mark.parametrize("bad", [{"state": "Up"}, {"peer_asn": 0}, {"prefixes_received": -1}])
def test_neighbor_rejects_invalid_values(bad):
    fields = {"peer_address": "10.0.1.0", "peer_asn": 65000, "state": "Established", **bad}
    with pytest.raises(ValidationError):
        BgpNeighbor(**fields)


def test_neighbor_rejects_non_ip_address():
    with pytest.raises(ValidationError):
        BgpNeighbor(peer_address="leaf1; conf t", peer_asn=65000, state="Idle")


def test_proposal_requires_tool_and_device_for_call():
    with pytest.raises(ValidationError):
        ToolProposal(request_class="read_only", tool="bgp_summary")


def test_proposal_decline_requires_reason():
    with pytest.raises(ValidationError):
        ToolProposal(request_class="unsupported")


def test_proposal_forbids_extra_fields_such_as_command():
    with pytest.raises(ValidationError):
        ToolProposal.model_validate(
            {"request_class": "read_only", "tool": "bgp_summary", "device": "leaf1", "command": "conf t"}
        )
