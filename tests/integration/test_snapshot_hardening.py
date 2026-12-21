"""Regressions from the independent review of 2026-12-21, plus settings reaching the CLI."""

import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr

from avi_core.collector.eos import decode_json, normalize
from avi_core.collector.fixture import FixtureCollector
from avi_core.config import Settings
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.evidence.integrity import IntegrityError, RejectedObservation
from avi_core.evidence.store import EvidenceStore
from avi_core.observability.state import load_snapshot
from avi_core.orchestration.workflow import ObserveWorkflow
from avi_core.presentation import cli
from avi_core.security.redaction import Redactor
from avi_core.wiring import build_collector, build_inventory
from tests.conftest import FIXTURES_DIR, load_fixture_output
from tests.integration.test_snapshot import (  # noqa: F401 - offline and recorded are fixtures
    ALL,
    SNAP,
    SOON,
    LiveFake,
    _fixture_dir,
    _write_run,
    offline,
    outcomes,
    recorded,
    reload,
    tamper,
    workflow,
)


def _nested(depth):
    value = []
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize("extra", [float("inf"), float("nan"), _nested(900), _nested(3000)],
                         ids=["infinity", "nan", "nested-900", "nested-3000"])
def test_unstorable_device_data_costs_only_that_device(policy, store, extra):
    class Hostile(LiveFake):
        def collect(self, call):
            collected = super().collect(call)
            if call.device == "spine1":
                collected.raw["unused"] = extra
            return collected

    snapshot = workflow(policy, Hostile(), store).collect("bgp_summary", None).snapshot
    assert outcomes(snapshot)["spine1"] in {"malformed", "ok"}  # shallow enough nesting is storable
    assert {d: o for d, o in outcomes(snapshot).items() if d != "spine1"} == dict.fromkeys(
        ["leaf1", "leaf2", "spine2"], "ok")
    if extra != _nested(900):
        assert outcomes(snapshot)["spine1"] == "malformed" and snapshot.status == "partial"


@pytest.mark.parametrize("number", ["1e999", "-1e999", "NaN", "Infinity"])
def test_non_finite_numbers_from_a_device_are_a_parse_error(number):
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.DEVICE_FACTS, f'{{"uptime": {number}}}')
    assert err.value.kind == "parse"


@pytest.mark.parametrize("damage", [
    "CAST(x'ff' || substr(payload_json, 2) AS TEXT)", "CAST(payload_json AS BLOB)",
], ids=["invalid-utf8", "blob"])
def test_a_corrupt_byte_is_an_integrity_failure_for_one_device(recorded, damage, monkeypatch, capsys):  # noqa: F811
    path, run_id = recorded
    tamper(path, (f"UPDATE observations SET payload_json = {damage} WHERE device = 'leaf2'", ()))  # noqa: S608
    snapshot = reload(path, run_id)
    assert snapshot.status == "invalid"
    assert outcomes(snapshot) == dict.fromkeys(ALL, "ok") | {"leaf2": "integrity_invalid"}
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("AVI_EVIDENCE_DB", str(path))
    for command in ("show-snapshot", "show-run"):
        assert cli.main([command, run_id]) == cli.EXIT_INTEGRITY_ERROR
    assert "hash mismatch" in capsys.readouterr().err


def test_device_text_cannot_forge_rows_or_escapes(offline, tmp_path, capsys):  # noqa: F811
    path = tmp_path / "fx" / "leaf1"
    path.mkdir(parents=True)
    document = json.loads((FIXTURES_DIR / "leaf1" / "device_facts.json").read_text())
    document["output"]["version"] = "4.32\n  spine2    ok\x1b[2J"
    document["output"]["modelName"] = "m\n\x1b]0;x\x07"
    (path / "device_facts.json").write_text(json.dumps(document))
    offline.setenv("AVI_FIXTURES_DIR", str(tmp_path / "fx"))
    cli.main(["snapshot", "--tool", "device_facts", "--devices", "leaf1"])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out
    assert not [line for line in out.splitlines() if line.startswith("  spine2")]


def test_error_detail_is_one_clean_line(policy, store):
    live = LiveFake({"leaf1": CollectionError("timeout", "leaf1", "bgp_summary", "x\n  spine2    ok\x1b[2J")})
    snapshot = workflow(policy, live, store).collect("bgp_summary", ["leaf1"]).snapshot
    out = cli.render_snapshot(snapshot)
    assert "\x1b" not in out and "\n  spine2" not in out
    flagged = snapshot.model_copy(update={"findings": ("a\n\x1b[2J",)})
    assert "\x1b" not in cli.render_snapshot(flagged)


def test_escapes_in_a_tampered_database_never_reach_the_terminal(offline, tmp_path, capsys):  # noqa: F811
    cli.main(["--json", *SNAP, "--all"])
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    tamper(tmp_path / "evidence.db", ("UPDATE audit_events SET event_id = ? WHERE kind = 'outcome'", ("\x1b]0;p\x07",)))
    assert cli.main(["show-snapshot", run_id]) == cli.EXIT_INTEGRITY_ERROR
    assert "\x1b" not in capsys.readouterr().err


def test_last_known_from_a_live_observe_has_a_valid_time(policy, store):
    result = ObserveWorkflow(policy, LiveFake(), store).observe("bgp_summary", "leaf2")
    assert store.verified_observations(result.run_id)[0].attempted_at is not None
    failing = LiveFake({"leaf2": CollectionError("timeout", "leaf2", "bgp_summary", "x")})
    (leaf2,) = workflow(policy, failing, store).collect("bgp_summary", ["leaf2"]).snapshot.devices
    assert leaf2.last_known.evidence_id == result.evidence_id and leaf2.last_known.freshness == "fresh"


@pytest.mark.parametrize("secret", ["spine1", "bgp_summary", "leaf1"])
def test_a_password_equal_to_a_name_is_not_an_integrity_failure(policy, collector, secret):
    with EvidenceStore(":memory:", redactor=Redactor([secret])) as store:
        assert workflow(policy, collector, store).collect("bgp_summary", None, SOON).snapshot.clean


def test_validation_errors_never_quote_device_input():
    doc = load_fixture_output("leaf1", "bgp_summary")
    next(iter(doc["vrfs"]["default"]["peers"].values()))["peerState"] = "z" * 15 + "avi-ro-lab" + "y" * 60
    with pytest.raises(CollectionError) as err:
        normalize("leaf1", ToolName.BGP_SUMMARY, doc)
    assert "avi-ro" not in err.value.message and "state" in err.value.message and "\n" not in err.value.message


def test_redaction_time_does_not_explode_on_whitespace():
    started = time.perf_counter()
    Redactor().text("password" + " " * 50_000)
    assert time.perf_counter() - started < 2  # was minutes: quadratic
    assert Redactor().text("password  =  hunter2") == "password  =  ***"
    assert Redactor().text("password is") == "password ***"


def test_interrupt_names_the_run_and_keeps_results(offline, monkeypatch, capsys):  # noqa: F811
    real = FixtureCollector.collect

    def interrupted(self, call):
        if call.device == "spine1":
            raise KeyboardInterrupt
        return real(self, call)

    monkeypatch.setattr(FixtureCollector, "collect", interrupted)
    assert cli.main([*SNAP, "--all"]) == cli.EXIT_INTERRUPTED
    run_id = capsys.readouterr().err.split()[1]
    assert cli.main(["show-snapshot", run_id]) == cli.EXIT_NEEDS_ATTENTION
    assert "status:   interrupted" in capsys.readouterr().out


def test_run_id_is_shown_when_as_of_is_refused_after_collection(offline, tmp_path, capsys):  # noqa: F811
    _fixture_dir(tmp_path, leaf1={"_provenance": "other"})
    offline.setenv("AVI_FIXTURES_DIR", str(tmp_path))
    assert cli.main([*SNAP, "--devices", "leaf1", "--as-of", SOON.isoformat()]) == cli.EXIT_CONFIG_ERROR
    assert "run run-" in capsys.readouterr().err


# --- settings reach the code that enforces them ---------------------------------------------


def test_device_limit_setting_reaches_the_command(offline):  # noqa: F811
    offline.setenv("AVI_MAX_DEVICES_PER_RUN", "3")
    assert cli.main([*SNAP, "--all"]) == 2


def test_max_age_setting_reaches_both_commands(offline, capsys):  # noqa: F811
    as_of = ["--as-of", SOON.isoformat()]  # the data is 60 s old
    offline.setenv("AVI_MAX_AGE_S", "59")
    assert cli.main(["--json", *SNAP, "--all", *as_of]) == cli.EXIT_NEEDS_ATTENTION
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    assert cli.main(["show-snapshot", run_id, *as_of]) == cli.EXIT_NEEDS_ATTENTION
    offline.setenv("AVI_MAX_AGE_S", "60")
    assert cli.main(["show-snapshot", run_id, *as_of]) == 0


def test_timeout_setting_reaches_the_live_collector():
    settings = Settings(_env_file=None, collector_backend="pyats", collector_timeout_s=7,
                        device_username="u", device_password=SecretStr("p4ss-word"))
    assert build_collector(settings, build_inventory(settings))._timeout_s == 7


def test_json_output_and_refusals_are_redacted(offline, policy, store, collector, capsys):  # noqa: F811
    cli.main(["--json", "snapshot", "--tool", "device_facts", "--devices", "leaf1"])
    document = json.loads(capsys.readouterr().out)
    offline.setenv("AVI_DEVICE_PASSWORD", document["devices"][0]["data"]["software_version"])
    cli.main(["--json", "show-snapshot", document["run_id"]])
    assert json.loads(capsys.readouterr().out)["devices"][0]["data"]["software_version"] == "***"
    run = workflow(policy, collector, store, redactor=Redactor(["hunter2-x"])).collect("bgp_summary", ["hunter2-x"])
    assert run.status == "rejected" and "hunter2" not in run.message


# --- sealed records that contradict themselves ------------------------------------------------


def test_second_outcome_is_refused(store):
    run_id = _write_run(store, scope=["leaf1"], decisions=["leaf1"], observations=["leaf1"])
    store.record_audit(run_id, "outcome", {"status": "collected"})
    with pytest.raises(IntegrityError, match="more than one"):
        load_snapshot(store, run_id, now=SOON, max_age_s=300)


def test_live_data_collected_after_it_was_recorded_is_invalid(policy, store):
    live = LiveFake(collected_at=datetime.now(UTC) + timedelta(minutes=1))
    run_id = workflow(policy, live, store).collect("bgp_summary", ["leaf1"]).run_id
    later = datetime.now(UTC) + timedelta(minutes=2)
    assert load_snapshot(store, run_id, now=later, max_age_s=300).devices[0].freshness == "invalid_time"


def test_ok_without_a_collection_time_is_refused(store, collector):
    run_id = _write_run(store, scope=["leaf1"], decisions=["leaf1"], observations=["leaf1"])
    good = store.run_records(run_id)["observations"][0]
    store._insert_observation(
        run_id=run_id, device="leaf1", tool="bgp_summary", status="ok", source="fixture:synthetic",
        collected_at=None, error_kind=None, command=None, attempted_at=None, payload=good["payload"])
    found = store.verified_observations(run_id)[1]
    assert isinstance(found, RejectedObservation) and "collected_at" in found.reason


def test_corrupt_bytes_do_not_stop_reading_a_legacy_style_row(tmp_path):
    with EvidenceStore(tmp_path / "e.db") as store:
        run_id = store.start_run("observe", "x")
    raw = sqlite3.connect(tmp_path / "e.db")
    raw.execute("DROP TRIGGER runs_no_update")
    raw.execute("UPDATE runs SET request = CAST(x'ff' AS TEXT)")
    raw.commit()
    raw.close()
    with EvidenceStore(tmp_path / "e.db") as store:
        assert store.run_records(run_id)["run"]["request"] == "\ufffd"
