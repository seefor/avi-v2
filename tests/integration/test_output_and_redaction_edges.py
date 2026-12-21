"""Regressions from the second review (2026-12-21) of the first review's fixes."""

import json
import os
import sqlite3
import subprocess
import sys

import pytest

from avi_core.collector.eos import EOS_AUTHORIZATION_DENIED, decode_json
from avi_core.collector.fixture import FixtureCollector
from avi_core.config import PROJECT_ROOT
from avi_core.contracts.observation import CollectedData, CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.evidence.store import MAX_NESTING, EvidenceStore
from avi_core.orchestration.workflow import ObserveWorkflow, unexpected_errors_recorded
from avi_core.presentation import cli
from avi_core.security.redaction import Redactor
from tests.conftest import FIXTURES_DIR
from tests.integration.test_snapshot import (  # noqa: F401 - offline is a fixture
    SOON,
    LiveFake,
    offline,
    outcomes,
    workflow,
)


def _fixture(tmp_path, device, tool, change):
    document = json.loads((FIXTURES_DIR / device / f"{tool}.json").read_text())
    change(document["output"])
    (tmp_path / device).mkdir()
    (tmp_path / device / f"{tool}.json").write_text(json.dumps(document))


@pytest.mark.parametrize("command", [["observe", "--device", "leaf1"], ["snapshot", "--devices", "leaf1"]])
def test_a_lone_surrogate_does_not_withhold_the_result(tmp_path, command):
    """Needs a real UTF-8 stdout: an in-memory capture accepts surrogates."""
    _fixture(tmp_path, "leaf1", "device_facts", lambda out: out.update(version="4.32\ud800"))
    done = subprocess.run(  # noqa: S603 - fixed command
        [sys.executable, "-m", "avi_core.presentation.cli", *command, "--tool", "device_facts"],
        cwd=PROJECT_ROOT, capture_output=True, encoding="utf-8", check=False,
        env={**os.environ, "PYTHONUTF8": "1", "AVI_COLLECTOR_BACKEND": "fixture",
             "AVI_FIXTURES_DIR": str(tmp_path), "AVI_EVIDENCE_DB": str(tmp_path / "e.db")},
    )
    assert "EOS 4.32?" in done.stdout and "internal error" not in done.stderr


def test_an_ipv6_scope_cannot_forge_a_row(offline, tmp_path, capsys):  # noqa: F811
    def change(output):
        peers = output["vrfs"]["default"]["peers"]
        peers["fe80::1%x\n  9.9.9.9   Established\x1b[2J"] = peers.pop("10.0.1.0")
        output["vrfs"]["default"]["routerId"] = "10.255.1.1"

    _fixture(tmp_path, "leaf1", "bgp_summary", change)
    offline.setenv("AVI_FIXTURES_DIR", str(tmp_path))
    cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"])
    out = capsys.readouterr().out
    assert "fe80::1" in out and "\x1b" not in out and "\n  9.9.9.9" not in out


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\u202e", "\u2066", "\ud800", "\x85", "\n", "\x1b"])
def test_terminal_text_is_neutralised(char):
    assert char not in cli._safe(f"a{char}b")


def test_every_stderr_path_is_neutralised(offline, monkeypatch, capsys):  # noqa: F811
    bad = "\x1b]0;p\x07"
    for error in (sqlite3.DatabaseError(bad), RuntimeError(bad)):
        with monkeypatch.context() as patch:
            patch.setattr(cli, "_run", lambda *_, error=error: (_ for _ in ()).throw(error))
            cli.main(["show-run", "x"])
        assert "\x1b" not in capsys.readouterr().err
    with monkeypatch.context() as patch:
        patch.setattr(cli, "EvidenceStore", lambda *_, **__: (_ for _ in ()).throw(sqlite3.DatabaseError(bad)))
        assert cli.main(["show-run", "x"]) == 6
    assert "\x1b" not in capsys.readouterr().err
    for command in ("show-run", "show-snapshot"):
        cli.main([command, bad])
        assert "\x1b" not in capsys.readouterr().err


@pytest.mark.parametrize("secret", [
    "data", "message", "allowed", "devices", "manifest", "payload", "device", "vrf", "neighbors", "meta", "status",
])
def test_a_password_equal_to_a_field_name_breaks_nothing(policy, collector, secret):
    with EvidenceStore(":memory:", redactor=Redactor([secret])) as store:
        assert workflow(policy, collector, store).collect("bgp_summary", None, SOON).snapshot.clean
        failing = LiveFake({"leaf1": CollectionError("timeout", "leaf1", "bgp_summary", "x")})
        assert outcomes(workflow(policy, failing, store).collect("bgp_summary", ["leaf1"]).snapshot) == {
            "leaf1": "timeout"}


def test_device_supplied_keys_are_still_redacted(policy, store_with_secret):
    class Keyed(LiveFake):
        def collect(self, call):
            collected = super().collect(call)
            collected.raw["hunter2-secret"] = 1
            return collected

    run_id = workflow(policy, Keyed(), store_with_secret).collect("bgp_summary", ["leaf1"]).run_id
    assert "hunter2" not in json.dumps(store_with_secret.run_records(run_id))


@pytest.fixture
def store_with_secret():
    with EvidenceStore(":memory:", redactor=Redactor(["hunter2-secret"])) as store:
        yield store


@pytest.mark.parametrize(("depth", "stored"), [(MAX_NESTING - 1, True), (MAX_NESTING + 1, False), (3000, False)])
def test_nesting_limit_applies_to_snapshot_and_observe(policy, store, depth, stored):
    class Deep(LiveFake):
        def collect(self, call):
            good = super().collect(call)
            value = []
            for _ in range(depth - 1):
                value = [value]
            return CollectedData(**{**good.__dict__, "raw": {"x": value}})

    snapshot = workflow(policy, Deep(), store).collect("bgp_summary", ["leaf1"]).snapshot
    assert outcomes(snapshot) == {"leaf1": "ok" if stored else "malformed"}
    json.dumps(store.run_records(snapshot.run_id), indent=2)  # what show-run prints

    result = ObserveWorkflow(policy, Deep(), store).observe("bgp_summary", "leaf1")
    assert result.status == ("observed" if stored else "collection_error")
    assert store.run_records(result.run_id)["audit"][-1]["kind"] == "outcome"


@pytest.mark.parametrize(("error", "code"), [(KeyboardInterrupt(), 130), (RuntimeError("boom"), 7)])
def test_a_stopped_observe_names_its_run(offline, monkeypatch, capsys, error, code):  # noqa: F811
    monkeypatch.setattr(FixtureCollector, "collect", lambda *_: (_ for _ in ()).throw(error))
    assert cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"]) == code
    run_id = capsys.readouterr().err.split("(run ")[1].split(")")[0]
    assert cli.main(["show-run", run_id]) == 0


def test_an_error_reported_for_another_device_is_not_trusted(policy, store):
    live = LiveFake({"leaf1": CollectionError("timeout", "hunter2-secret", "bgp_summary", "x")})
    snapshot = workflow(policy, live, store).collect("bgp_summary", ["leaf1", "leaf2"]).snapshot
    assert outcomes(snapshot) == {"leaf1": "unexpected", "leaf2": "ok"} and snapshot.status == "partial"


def test_a_failed_observe_records_when_it_started(policy, store):
    live = LiveFake({"leaf1": CollectionError("timeout", "leaf1", "bgp_summary", "x")})
    run_id = ObserveWorkflow(policy, live, store).observe("bgp_summary", "leaf1").run_id
    assert store.verified_observations(run_id)[0].attempted_at is not None


def test_very_deep_device_json_is_a_parse_error():
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.BGP_SUMMARY, '{"x":' + "[" * 200_000 + "]" * 200_000 + "}")
    assert err.value.kind == "parse"


@pytest.mark.parametrize("offset", [70, 75, 490, 495])
def test_messages_are_not_cut_before_redaction(store_with_secret, offset):
    """A cut through the middle of a secret would leave a piece that redaction can't recognise."""
    store, filler = store_with_secret, "z" * offset
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.BGP_SUMMARY, f"{EOS_AUTHORIZATION_DENIED} {filler}hunter2-secret")
    assert "hunter2-secret" in err.value.message  # whole, so the store can mask it
    run_id = store.start_run("observe", None)
    with pytest.raises(RuntimeError), unexpected_errors_recorded(store, run_id):
        raise RuntimeError(f"{filler}hunter2-secret")
    assert "hunter" not in json.dumps(store.run_records(run_id))
