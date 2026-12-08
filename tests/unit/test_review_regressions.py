"""Regression tests for the Phase 2 pyreview findings (fail-closed gaps and hardening)."""

import copy
import json
import tempfile
from pathlib import Path
from typing import get_args

import pytest
from pydantic import SecretStr, ValidationError

from avi_core.collector.eos import normalize
from avi_core.collector.fixture import FixtureCollector
from avi_core.collector.pyats.collector import PyatsCollector
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName, ToolProposal
from avi_core.inventory import load_inventory
from avi_core.orchestration.models.ollama import OllamaProvider
from avi_core.orchestration.workflow import ObserveWorkflow, RunStatus
from avi_core.presentation.cli import EXIT_CODES
from avi_core.security.policy import AuthorizedToolCall
from tests.conftest import FIXTURES_DIR, load_fixture_output

CALL = AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")

_LOG_DIR = Path(tempfile.mkdtemp(prefix="avi-test-session-logs-")) / "logs"


# --- EOS output shapes that used to escape as AttributeError ----------------------

@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["vrfs"]["default"].update(peers=[]),
        lambda d: d["vrfs"]["default"]["peers"].update({"10.0.1.0": "Established"}),
        lambda d: d.update(vrfs=["default"]),
        lambda d: d["vrfs"]["default"].update(asn=True),
        lambda d: d["vrfs"]["default"].update(asn=65101.9),
        lambda d: d["vrfs"]["default"].update(asn="1.10"),
    ],
    ids=["peers-list", "peer-not-object", "vrfs-list", "asn-bool", "asn-float", "asn-asdot"],
)
def test_malformed_eos_shapes_are_parse_errors(mutate):
    doc = copy.deepcopy(load_fixture_output("leaf1", "bgp_summary"))
    mutate(doc)
    with pytest.raises(CollectionError) as err:
        normalize("leaf1", ToolName.BGP_SUMMARY, doc)
    assert err.value.kind == "parse"


def test_device_facts_non_object_is_parse_error():
    with pytest.raises(CollectionError):
        normalize("leaf1", ToolName.DEVICE_FACTS, [])  # type: ignore[arg-type]


# --- fixture collector -------------------------------------------------------------

def test_fixture_root_list_is_parse_error(tmp_path):
    (tmp_path / "leaf1").mkdir()
    (tmp_path / "leaf1" / "bgp_summary.json").write_text("[1]")
    with pytest.raises(CollectionError) as err:
        FixtureCollector(tmp_path).collect(CALL)
    assert err.value.kind == "parse"


def test_fixture_integer_timestamp_is_rejected(tmp_path):
    (tmp_path / "leaf1").mkdir()
    (tmp_path / "leaf1" / "bgp_summary.json").write_text(
        json.dumps({"_collected_at": 1700000000, "output": {"vrfs": {}}})
    )
    with pytest.raises(CollectionError):
        FixtureCollector(tmp_path).collect(CALL)


def test_fixture_rejects_path_like_device_names():
    with pytest.raises(CollectionError) as err:
        FixtureCollector(FIXTURES_DIR).collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "../leaf1"))  # noqa
    assert err.value.kind == "unexpected"


# --- pyATS collector ---------------------------------------------------------------

@pytest.mark.parametrize("secret", ["s3cret", "p'a\\ss\"word", "pässwörd"])
def test_loader_errors_are_typed_and_redacted(inventory, secret):
    def loader(testbed):
        raise ValueError(f"bad testbed: {testbed}")  # includes the password, repr-escaped

    collector = PyatsCollector(inventory, "avi-ro", SecretStr(secret), 5, testbed_loader=loader, session_log_dir=_LOG_DIR)
    with pytest.raises(CollectionError) as err:
        collector.collect(CALL)
    text = str(err.value)
    assert secret not in text and repr(secret)[1:-1] not in text


def test_disconnect_failure_does_not_mask_result(inventory):
    class Device:
        connected = False

        def connect(self, **kw):
            self.connected = True

        def execute(self, command, **kw):
            return json.dumps(load_fixture_output("leaf1", "bgp_summary"))

        def disconnect(self):
            raise RuntimeError("socket already closed")

    class Testbed:
        devices = {"leaf1": Device()}

    collector = PyatsCollector(inventory, "avi-ro", SecretStr("x"), 5, testbed_loader=lambda tb: Testbed(), session_log_dir=_LOG_DIR)
    assert collector.collect(CALL).data.established_peers == 2


# --- model output and provider -----------------------------------------------------

@pytest.mark.parametrize("fields", [
    {"request_class": "read_only", "tool": "  ", "device": "leaf1"},
    {"request_class": "unsupported", "reason": "   "},
])
def test_whitespace_only_fields_are_invalid(fields):
    with pytest.raises(ValidationError):
        ToolProposal.model_validate(fields)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://host", "http://user:pw@localhost:11434", "localhost:11434"])
def test_ollama_url_must_be_plain_http(url):
    with pytest.raises(ValueError):
        OllamaProvider(url, "m", 1)


# --- workflow fail-closed ----------------------------------------------------------

def test_unexpected_collector_error_leaves_terminal_audit_record(policy, store):
    class Broken:
        source = "broken"

        def collect(self, call):
            raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        ObserveWorkflow(policy, Broken(), store).observe("bgp_summary", "leaf1")
    run_id = store._conn.execute("SELECT run_id FROM runs").fetchone()[0]
    kinds = [e["kind"] for e in store.run_records(run_id)["audit"]]
    assert kinds == ["policy_decision", "unexpected_error", "outcome"]
    outcome = store.run_records(run_id)["audit"][-1]["payload"]
    assert outcome["status"] == "unexpected_error" and outcome["type"] == "RuntimeError"


# --- inventory ---------------------------------------------------------------------

@pytest.mark.parametrize("content", [
    "- spine1\n",
    "devices:\n  leaf1: not-a-mapping\n",
    "devices:\n  leaf1: {name: leaf9, host: 10.0.0.1, platform: eos, role: leaf}\n",
])
def test_malformed_inventory_raises_value_error(tmp_path, content):
    path = tmp_path / "inv.yaml"
    path.write_text(content)
    with pytest.raises(ValueError, match="Inventory"):
        load_inventory(path)


# --- CLI ---------------------------------------------------------------------------

def test_exit_codes_cover_every_run_status():
    assert set(EXIT_CODES) == set(get_args(RunStatus))
