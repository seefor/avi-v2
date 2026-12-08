"""Live-lab tests. Run only with the Containerlab lab up and AVI_LAB=1.

These are the gate that turns "tested" into "verified" for the Collector.
"""

import pytest

from avi_core.config import Settings
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.security.policy import AuthorizedToolCall

pytestmark = pytest.mark.lab


@pytest.fixture
def live_collector(inventory):
    from avi_core.collector.pyats import PyatsCollector

    settings = Settings()
    assert settings.device_username and settings.device_password, "set AVI_DEVICE_USERNAME/PASSWORD"
    return PyatsCollector(inventory, settings.device_username, settings.device_password, 20,
                          session_log_dir=settings.resolve(settings.session_log_dir))


@pytest.mark.parametrize("device", ["spine1", "spine2", "leaf1", "leaf2"])
def test_live_bgp_summary_all_established(live_collector, device):
    collected = live_collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, device))
    assert collected.source == "pyats-unicon"
    assert collected.data.total_peers == 2
    assert collected.data.established_peers == 2


def test_live_device_facts(live_collector):
    collected = live_collector.collect(AuthorizedToolCall(ToolName.DEVICE_FACTS, "leaf1"))
    assert collected.data.model == "cEOSLab"


def test_live_read_only_account_cannot_configure(inventory):
    """Defense in depth: the device itself must refuse config from the avi-ro account."""
    from pyats.topology import loader
    from unicon.core.errors import StateMachineError

    settings = Settings()
    device_cfg = inventory.get("leaf1")
    tb = loader.load({
        "devices": {"leaf1": {
            "os": "eos", "type": "router",
            "credentials": {"default": {
                "username": settings.device_username,
                "password": settings.device_password.get_secret_value(),
            }},
            "connections": {"cli": {"protocol": "ssh", "ip": str(device_cfg.host)}},
        }}
    })
    dev = tb.devices["leaf1"]
    log_dir = settings.resolve(settings.session_log_dir)
    log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dev.connect(log_stdout=False, init_config_commands=[], learn_hostname=False,
                logfile=str(log_dir / "leaf1-readonly-test.log"))
    try:
        # The device's own refusal text (Unicon returns it as output, it doesn't raise).
        for command in ["configure terminal", "show running-config"]:
            assert f"% Authorization denied for command '{command}'" in dev.execute(command)
        # Unicon can't reach config mode, and the session stays in exec mode.
        with pytest.raises(StateMachineError):
            dev.configure("interface Loopback99")
        assert dev.state_machine.current_state == "enable"
    finally:
        dev.disconnect()
        (log_dir / "leaf1-readonly-test.log").chmod(0o600)


def test_live_unknown_host_times_out_cleanly(inventory):
    from avi_core.collector.pyats import PyatsCollector
    from avi_core.inventory import Device, Inventory

    settings = Settings()
    ghost = Inventory(devices={"ghost": Device(name="ghost", host="172.20.20.99", platform="eos", role="leaf")})
    collector = PyatsCollector(ghost, settings.device_username, settings.device_password, 5,
                                session_log_dir=settings.resolve(settings.session_log_dir))
    with pytest.raises(CollectionError) as err:
        collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "ghost"))
    assert err.value.kind in {"timeout", "unreachable"}
