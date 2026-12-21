"""Live multi-device snapshot. Run only with the Containerlab lab up and AVI_LAB=1.

Until these pass and docs/LIVE_LAB_ACCEPTANCE.md holds dated output, live
multi-device collection is implemented and tested with fakes, not verified.
"""

import time

import pytest

from avi_core.collector.pyats import PyatsCollector
from avi_core.config import Settings
from avi_core.inventory import Device, Inventory
from avi_core.orchestration.snapshot import SnapshotWorkflow
from avi_core.security.policy import ReadOnlyPolicy

pytestmark = pytest.mark.lab
TIMEOUT_S = 5


def _workflow(inventory, store):
    settings = Settings()
    assert settings.device_username and settings.device_password, "set AVI_DEVICE_USERNAME/PASSWORD"
    collector = PyatsCollector(inventory, settings.device_username, settings.device_password, TIMEOUT_S,
                               session_log_dir=settings.resolve(settings.session_log_dir))
    return SnapshotWorkflow(ReadOnlyPolicy(inventory), collector, store, max_devices=8, max_age_s=300)


def test_live_snapshot_is_complete_and_fresh(inventory, store):
    snapshot = _workflow(inventory, store).collect("bgp_summary", None).snapshot
    assert snapshot.clean, snapshot
    assert {d.evidence_kind for d in snapshot.devices} == {"live"}
    assert sum(d.data.established_peers for d in snapshot.devices) == 8


def test_live_unreachable_device_is_partial_and_time_bounded(inventory, store):
    ghost = Device(name="ghost", host="172.20.20.99", platform="eos", role="leaf")
    with_ghost = Inventory(devices={**inventory.devices, "ghost": ghost})
    started = time.monotonic()
    snapshot = _workflow(with_ghost, store).collect("bgp_summary", ["ghost", "leaf1"]).snapshot
    elapsed = time.monotonic() - started
    outcomes = {d.device: d.outcome for d in snapshot.devices}
    print(f"elapsed: {elapsed:.1f}s, outcomes: {outcomes}")  # record this in the acceptance notes
    assert snapshot.status == "partial"
    assert outcomes["leaf1"] == "ok" and outcomes["ghost"] in {"timeout", "unreachable"}
    assert elapsed < 60
