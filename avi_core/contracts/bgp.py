"""Vendor-neutral BGP state contracts.

Counts are computed from the neighbor list rather than supplied, so a summary
can never claim more established peers than it lists.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, computed_field

BgpPeerState = Literal["Idle", "Connect", "Active", "OpenSent", "OpenConfirm", "Established"]

ASN = Annotated[int, Field(ge=1, le=4_294_967_295)]


class BgpNeighbor(BaseModel):
    """One BGP peer as the device reported it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    peer_address: IPvAnyAddress
    peer_asn: ASN
    state: BgpPeerState
    prefixes_received: int | None = Field(default=None, ge=0)
    prefixes_accepted: int | None = Field(default=None, ge=0)
    description: str | None = None


class BgpSummary(BaseModel):
    """BGP state of one device (default VRF). ``bgp_running=False`` means BGP isn't configured."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    vrf: str = "default"
    bgp_running: bool
    router_id: IPvAnyAddress | None = None
    local_asn: ASN | None = None
    neighbors: tuple[BgpNeighbor, ...] = ()

    @computed_field
    @property
    def total_peers(self) -> int:
        """Number of configured peers."""
        return len(self.neighbors)

    @computed_field
    @property
    def established_peers(self) -> int:
        """Number of peers in the Established state."""
        return sum(1 for n in self.neighbors if n.state == "Established")
