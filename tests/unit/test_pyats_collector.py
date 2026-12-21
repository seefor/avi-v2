"""PyatsCollector behaviour, tested with a fake testbed (pyATS isn't required)."""

import json
import tempfile
from pathlib import Path

import pytest
from pydantic import SecretStr

from avi_core.collector.pyats.collector import PyatsCollector
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.security.policy import AuthorizedToolCall
from tests.conftest import load_fixture_output

SECRET = "s3cret-lab-pass"
_LOG_DIR = Path(tempfile.mkdtemp(prefix="avi-test-session-logs-")) / "logs"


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
        if "logfile" in kwargs:  # Unicon creates its session log world-readable (0666)
            Path(kwargs["logfile"]).touch()
            Path(kwargs["logfile"]).chmod(0o666)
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

    return PyatsCollector(inventory, "avi-ro", SecretStr(SECRET), 5, testbed_loader=loader, session_log_dir=_LOG_DIR)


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


def test_session_log_goes_to_a_private_directory_not_tmp(inventory, tmp_path):
    """Unicon's default is a 0666 file in /tmp (observed live, 2026-12-08)."""
    log_dir = tmp_path / "session-logs"
    device = FakeDevice(output=json.dumps(load_fixture_output("leaf1", "bgp_summary")))
    collector = PyatsCollector(
        inventory, "avi-ro", SecretStr(SECRET), 5,
        testbed_loader=lambda tb: FakeTestbed(device, "leaf1"), session_log_dir=log_dir,
    )
    collector.collect(AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1"))
    logfile = Path(device.connect_kwargs["logfile"])
    assert logfile.parent == log_dir
    assert oct(log_dir.stat().st_mode & 0o777) == "0o700"
    assert oct(logfile.stat().st_mode & 0o777) == "0o600"
    assert SECRET not in logfile.read_text()


def test_session_log_is_private_even_when_connect_fails(inventory, tmp_path):
    device = FakeDevice(raise_on="connect", exc=ConnectionError("no route"))
    collector = PyatsCollector(
        inventory, "avi-ro", SecretStr(SECRET), 5,
        testbed_loader=lambda tb: FakeTestbed(device, "leaf1"), session_log_dir=tmp_path / "logs",
    )
    with pytest.raises(CollectionError):
        collector.collect(AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1"))
    assert oct(Path(device.connect_kwargs["logfile"]).stat().st_mode & 0o777) == "0o600"


class SubCommandFailure(Exception):
    """Named like Unicon's wrapper: ``raise SubCommandFailure(...) from err`` (unicon 26.11, Execute)."""


@pytest.mark.parametrize(("cause", "kind"), [(TimeoutError("no prompt"), "timeout"), (None, "unexpected")])
def test_wrapped_command_timeout_is_a_timeout(inventory, cause, kind):
    failure = SubCommandFailure("Command execution failed", cause)
    failure.__cause__ = cause
    collector = _collector(inventory, FakeDevice(raise_on="execute", exc=failure))
    with pytest.raises(CollectionError) as err:
        collector.collect(AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1"))
    assert err.value.kind == kind


def test_real_unicon_exceptions_are_classified():
    errors = pytest.importorskip("unicon.core.errors", reason="needs the lab extra")
    from avi_core.collector.pyats.collector import _classify

    wrapped = errors.SubCommandFailure("Command execution failed")
    wrapped.__cause__ = errors.TimeoutError("timeout occurred")
    assert _classify(wrapped) == "timeout"
    assert _classify(errors.CredentialsExhaustedError("x")) == "auth"
    assert _classify(errors.ConnectionError("x")) == "unreachable"
    assert _classify(errors.SubCommandFailure("x")) == "unexpected"
