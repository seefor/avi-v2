"""PyatsCollector behaviour, tested with a fake testbed (pyATS isn't required)."""

import json

import pytest
from pydantic import SecretStr

from avi_core.collector.pyats.collector import PyatsCollector
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.security.policy import AuthorizedToolCall
from tests.conftest import load_fixture_output

SECRET = "s3cret-lab-pass"


class FakeDevice:
    def __init__(self, output: str = "", raise_on: str | None = None, exc: Exception | None = None):
        self.output = output
        self.raise_on = raise_on
        self.exc = exc
        self.connected = False
        self.connect_kwargs: dict = {}
        self.executed: list[str] = []

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs
        if self.raise_on == "connect":
            raise self.exc
        self.connected = True

    def execute(self, command, **kwargs):
        self.executed.append(command)
        if self.raise_on == "execute":
            raise self.exc
        return self.output

    def disconnect(self):
        self.connected = False


class FakeTestbed:
    def __init__(self, device: FakeDevice, name: str):
        self.devices = {name: device}


def _collector(inventory, device: FakeDevice, captured: list | None = None):
    def loader(testbed):
        if captured is not None:
            captured.append(testbed)
        return FakeTestbed(device, next(iter(testbed["devices"])))

    return PyatsCollector(inventory, "avi-ro", SecretStr(SECRET), 5, testbed_loader=loader)


def test_runs_only_the_mapped_json_command_and_no_config_commands(inventory):
    device = FakeDevice(output=json.dumps(load_fixture_output("leaf1", "bgp_summary")))
    collected = _collector(inventory, device).collect(
        AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1")
    )
    assert device.executed == ["show ip bgp summary | json"]
    assert device.connect_kwargs["init_config_commands"] == []
    assert not device.connected, "session must be closed after collection"
    assert collected.source == "pyats-unicon"
    assert collected.data.established_peers == 2


def test_testbed_uses_inventory_address_and_eos_plugin(inventory):
    captured: list = []
    device = FakeDevice(output=json.dumps(load_fixture_output("leaf1", "bgp_summary")))
    _collector(inventory, device, captured).collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    dev = captured[0]["devices"]["leaf1"]
    assert dev["os"] == "eos"
    assert dev["connections"]["cli"]["ip"] == "172.20.20.21"


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (TimeoutError("timed out"), "timeout"),
        (ConnectionRefusedError("refused"), "unreachable"),
        (type("CredentialsExhaustedError", (Exception,), {})("bad creds"), "auth"),
        (RuntimeError("weird"), "unexpected"),
    ],
)
def test_connection_failures_become_typed_errors(inventory, exc, kind):
    device = FakeDevice(raise_on="connect", exc=exc)
    with pytest.raises(CollectionError) as err:
        _collector(inventory, device).collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    assert err.value.kind == kind


def test_secret_is_redacted_from_error_messages(inventory):
    device = FakeDevice(raise_on="execute", exc=RuntimeError(f"login failed for avi-ro/{SECRET}"))
    with pytest.raises(CollectionError) as err:
        _collector(inventory, device).collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    assert SECRET not in str(err.value)
    assert not device.connected


def test_cli_error_text_fails_closed_as_parse_error(inventory):
    device = FakeDevice(output="% Invalid input (privileged mode required)")
    with pytest.raises(CollectionError) as err:
        _collector(inventory, device).collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    assert err.value.kind == "parse"
