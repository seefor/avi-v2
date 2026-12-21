"""Multi-device snapshots: scope, limits, per-device outcomes, reconciliation, and freshness.

Everything here is simulated. Live behaviour is covered only by tests/lab/.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr

from avi_core.collector.fixture import FixtureCollector
from avi_core.collector.pyats.collector import PyatsCollector
from avi_core.collector.recording import RecordingCollector
from avi_core.config import PROJECT_ROOT, Settings
from avi_core.contracts.observation import CollectedData, CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.evidence.integrity import IntegrityError, canonical
from avi_core.evidence.store import EvidenceStore
from avi_core.observability.state import AsOfNotAllowedError, NotASnapshotError, load_snapshot
from avi_core.orchestration.snapshot import SnapshotWorkflow
from avi_core.presentation import cli
from avi_core.security.policy import AuthorizedToolCall
from tests.conftest import FIXTURES_DIR, load_fixture_output
from tests.integration.test_evidence_requirements import FailingStore

MIXED = PROJECT_ROOT / "fixtures" / "eos" / "scenarios" / "ep02-mixed"
T0 = datetime(2026, 12, 6, tzinfo=UTC)  # when the synthetic fixtures say they were collected
SOON = T0 + timedelta(minutes=1)
MIXED_AT = T0 + timedelta(minutes=10)
ALL = ["leaf1", "leaf2", "spine1", "spine2"]


def workflow(policy, collector, store, **options):
    options = {"max_devices": 8, "max_age_s": 300} | options
    return SnapshotWorkflow(policy, collector, store, **options)


def outcomes(snapshot):
    return {d.device: d.outcome for d in snapshot.devices}


class LiveFake:
    """Stands in for the pyATS backend. ``failures`` maps a device to the exception it raises."""

    source = "pyats-unicon"

    def __init__(self, failures=None, collected_at=None):
        self.failures, self.collected_at, self.calls = failures or {}, collected_at, []

    def collect(self, call):
        self.calls.append(call.device)
        if call.device in self.failures:
            raise self.failures[call.device]
        good = FixtureCollector(FIXTURES_DIR).collect(call)
        when = self.collected_at or datetime.now(UTC)
        return CollectedData(**{**good.__dict__, "source": self.source, "collected_at": when})


# --- scope and authorization ---------------------------------------------------------------


def test_all_healthy_is_complete_and_clean(policy, store, collector):
    snapshot = workflow(policy, collector, store).collect("bgp_summary", None, SOON).snapshot
    assert snapshot.status == "complete" and snapshot.clean
    assert outcomes(snapshot) == dict.fromkeys(ALL, "ok")
    assert snapshot.usable == snapshot.requested == 4


@pytest.mark.parametrize(("tool", "devices", "reason"), [
    ("bgp_summary", ["leaf1", "leaf9"], "leaf9"),
    ("bgp_summary", ["leaf9", "core1"], "core1"),
    ("show_running_config", ["leaf1", "leaf2"], "show_running_config"),
    ("bgp_summary", [], "no devices"),
], ids=["one-unknown", "all-unknown", "unknown-tool", "empty"])
def test_any_denied_device_means_zero_collection(policy, store, tool, devices, reason):
    spy = RecordingCollector(FixtureCollector(FIXTURES_DIR))
    run = workflow(policy, spy, store).collect(tool, devices)
    assert run.status == "rejected" and reason in run.message and run.snapshot is None
    assert spy.calls == []
    records = store.run_records(run.run_id)
    assert records["observations"] == []
    assert records["audit"][-1]["payload"]["status"] == "rejected"
    with pytest.raises(NotASnapshotError):
        load_snapshot(store, run.run_id, now=SOON, max_age_s=300)


def test_device_limit_is_enforced_before_anything_runs(policy, store, collector):
    spy = RecordingCollector(collector)
    assert workflow(policy, spy, store, max_devices=3).collect("bgp_summary", None).status == "rejected"
    assert spy.calls == []
    assert workflow(policy, spy, store, max_devices=4).collect("bgp_summary", None, SOON).snapshot.clean


def test_duplicates_collapse_and_order_is_fixed(policy, store, collector):
    spy = RecordingCollector(collector)
    run = workflow(policy, spy, store).collect("bgp_summary", ["spine1", "leaf1", "spine1"], SOON)
    assert [call.device for call in spy.calls] == ["leaf1", "spine1"]
    assert run.snapshot.requested == 2


def test_every_decision_and_the_scope_are_recorded_before_the_first_collection(policy, store, collector):
    seen = []

    class Watching(RecordingCollector):
        def collect(self, call):
            seen.append([e[0] for e in store._conn.execute("SELECT kind FROM audit_events ORDER BY rowid")])
            return super().collect(call)

    workflow(policy, Watching(collector), store).collect("bgp_summary", None, SOON)
    assert seen[0] == ["policy_decision"] * 4 + ["collection_scope"]


# --- per-device outcomes and partial results --------------------------------------------------


def test_mixed_scenario_distinguishes_every_outcome(policy, store):
    healthy = workflow(policy, FixtureCollector(FIXTURES_DIR), store).collect("bgp_summary", None, SOON).snapshot
    snapshot = workflow(policy, FixtureCollector(MIXED), store).collect("bgp_summary", None, MIXED_AT).snapshot
    assert outcomes(snapshot) == {"leaf1": "ok", "leaf2": "unreachable", "spine1": "malformed", "spine2": "ok"}
    by_name = {d.device: d for d in snapshot.devices}
    assert by_name["leaf1"].freshness == "fresh" and by_name["spine2"].freshness == "stale"
    assert snapshot.status == "partial" and not snapshot.clean
    assert (snapshot.requested, snapshot.answered, snapshot.usable) == (4, 2, 1)
    last = by_name["leaf2"].last_known
    assert last.run_id == healthy.run_id and last.freshness == "stale"
    assert by_name["leaf2"].data is None, "a last-known result never becomes this run's data"


@pytest.mark.parametrize(("error", "expected"), [
    (CollectionError("timeout", "leaf2", "bgp_summary", "x"), "timeout"),
    (CollectionError("auth", "leaf2", "bgp_summary", "x"), "auth"),
    (CollectionError("unreachable", "leaf2", "bgp_summary", "x"), "unreachable"),
    (CollectionError("parse", "leaf2", "bgp_summary", "x"), "malformed"),
    (RuntimeError("bug in one device's path"), "unexpected"),
])
def test_one_failure_never_discards_other_results(policy, store, error, expected):
    live = LiveFake({"leaf2": error})
    snapshot = workflow(policy, live, store).collect("bgp_summary", None).snapshot
    assert live.calls == ALL, "collection continues after a failure"
    assert outcomes(snapshot) == dict.fromkeys(ALL, "ok") | {"leaf2": expected}
    assert snapshot.status == "partial" and snapshot.usable == 3


def test_no_device_answering_is_failed(policy, store):
    live = LiveFake({d: CollectionError("timeout", d, "bgp_summary", "x") for d in ALL})
    snapshot = workflow(policy, live, store).collect("bgp_summary", None).snapshot
    assert snapshot.status == "failed" and snapshot.answered == 0


def test_an_answer_for_another_device_is_not_accepted(policy, store, collector):
    class Swapped(LiveFake):
        def collect(self, call):
            return collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "spine1"))

    snapshot = workflow(policy, Swapped(), store).collect("bgp_summary", ["leaf1"]).snapshot
    assert outcomes(snapshot) == {"leaf1": "unexpected"}


def test_timeout_reaches_the_device_library_and_later_devices_still_run(policy, inventory, store, tmp_path):
    """The configured limit is passed to both connect and execute; a timeout is one device's outcome."""
    timeouts, connected = [], []

    class Device:
        connected = False

        def __init__(self, name):
            self.name = name

        def connect(self, **kwargs):
            connected.append(self.name)
            timeouts.append(kwargs["connection_timeout"])
            if self.name == "leaf1":
                raise TimeoutError("connect")

        def execute(self, command, timeout):
            timeouts.append(timeout)
            if self.name == "leaf2":
                raise TimeoutError("execute")
            return json.dumps(load_fixture_output(self.name, "bgp_summary"))

    def loader(testbed):
        name = next(iter(testbed["devices"]))
        return type("Testbed", (), {"devices": {name: Device(name)}})

    pyats = PyatsCollector(inventory, "u", SecretStr("p4ss-word"), 7, loader, session_log_dir=tmp_path / "logs")
    snapshot = workflow(policy, pyats, store).collect("bgp_summary", None).snapshot
    assert connected == ALL and set(timeouts) == {7}
    assert outcomes(snapshot) == {"leaf1": "timeout", "leaf2": "timeout", "spine1": "ok", "spine2": "ok"}


def test_interrupted_run_is_never_complete(policy, store):
    live = LiveFake({"spine1": KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        workflow(policy, live, store).collect("bgp_summary", None)
    run_id = store._conn.execute("SELECT run_id FROM runs").fetchone()[0]
    snapshot = load_snapshot(store, run_id, now=datetime.now(UTC), max_age_s=300)
    assert snapshot.status == "interrupted" and not snapshot.clean
    assert outcomes(snapshot) == {"leaf1": "ok", "leaf2": "ok", "spine1": "missing", "spine2": "missing"}


@pytest.mark.parametrize(("failing", "calls"), [
    ({"ok_writes": 0}, 0),  # the run itself
    ({"ok_writes": 5}, 0),  # the scope, after the run and four decisions
    ({"ok_writes": 7}, 2),  # the second observation
    ({"fail_table": "observations"}, 1),
])
def test_evidence_failure_stops_collection_and_withholds_results(policy, collector, failing, calls):
    spy = RecordingCollector(collector)
    run = workflow(policy, spy, FailingStore(**failing)).collect("bgp_summary", None, SOON)
    assert run.status == "evidence_unavailable" and run.snapshot is None
    assert len(spy.calls) == calls


# --- reconciliation: missing, deleted, damaged ---------------------------------------------------


@pytest.fixture
def recorded(tmp_path, policy, collector):
    """A complete four-device run on disk."""
    path = tmp_path / "evidence.db"
    with EvidenceStore(path) as store:
        run = workflow(policy, collector, store).collect("bgp_summary", None, SOON)
    assert run.snapshot.clean
    return path, run.run_id


def tamper(path, *statements):
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA foreign_keys = OFF")
    for table in ("runs", "observations", "audit_events"):
        raw.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        raw.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
    for sql, params in statements:
        assert raw.execute(sql, params).rowcount == 1
    raw.commit()
    raw.close()


def reload(path, run_id):
    with EvidenceStore(path) as store:
        return load_snapshot(store, run_id, now=SOON, max_age_s=300)


def test_reloading_gives_the_same_snapshot(recorded):
    path, run_id = recorded
    assert reload(path, run_id) == reload(path, run_id)
    assert reload(path, run_id).clean


def test_deleted_observation_is_reported_not_skipped(recorded):
    path, run_id = recorded
    tamper(path, ("DELETE FROM observations WHERE device = 'leaf2'", ()))
    snapshot = reload(path, run_id)
    assert snapshot.status == "invalid" and snapshot.usable == 0
    assert outcomes(snapshot) == dict.fromkeys(ALL, "ok") | {"leaf2": "integrity_invalid"}
    assert "missing" in {d.device: d for d in snapshot.devices}["leaf2"].detail


@pytest.mark.parametrize(("column", "value"), [
    ("device", "leaf1"), ("source", "pyats-unicon"), ("collected_at", "2026-12-06T00:00:59+00:00"),
    ("status", "error"), ("tool", "device_facts"),
])
def test_edited_metadata_invalidates_and_names_the_device(recorded, column, value):
    path, run_id = recorded
    sql = f"UPDATE observations SET {column} = ? WHERE device = 'leaf2'"  # noqa: S608 - fixed names
    tamper(path, (sql, (value,)))
    snapshot = reload(path, run_id)
    assert snapshot.status == "invalid"
    assert outcomes(snapshot)["leaf2"] == "integrity_invalid" and outcomes(snapshot)["leaf1"] == "ok"


def test_rewritten_observation_with_a_valid_hash_still_fails_the_manifest(recorded):
    path, run_id = recorded
    raw = sqlite3.connect(path)
    text = raw.execute("SELECT payload_json FROM observations WHERE device = 'leaf2'").fetchone()[0]
    raw.close()
    document = json.loads(text)
    document["meta"]["command"] = "changed"
    tamper(path, (
        "UPDATE observations SET payload_json = ?, payload_sha256 = ? WHERE device = 'leaf2'", canonical(document)
    ))
    snapshot = reload(path, run_id)
    assert snapshot.status == "invalid" and outcomes(snapshot)["leaf2"] == "integrity_invalid"


@pytest.mark.parametrize("kind", ["collection_scope", "outcome"])
def test_deleting_the_scope_or_manifest_never_yields_complete(recorded, kind):
    path, run_id = recorded
    tamper(path, ("DELETE FROM audit_events WHERE kind = ?", (kind,)))
    if kind == "collection_scope":
        with pytest.raises(IntegrityError, match="scope"):
            reload(path, run_id)
    else:
        assert reload(path, run_id).status == "interrupted"


def test_deleting_an_observation_and_the_manifest_leaves_the_device_missing(recorded):
    path, run_id = recorded
    tamper(path, ("DELETE FROM observations WHERE device = 'leaf2'", ()),
           ("DELETE FROM audit_events WHERE kind = 'outcome'", ()))
    snapshot = reload(path, run_id)
    assert snapshot.status == "interrupted" and outcomes(snapshot)["leaf2"] == "missing"


def test_known_limit_a_deleted_run_leaves_no_trace(recorded):
    path, run_id = recorded
    raw = sqlite3.connect(path)
    for table in ("runs", "observations", "audit_events"):
        raw.execute(f"DROP TRIGGER {table}_no_delete")
    for table in ("audit_events", "observations", "runs"):
        raw.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))  # noqa: S608 - fixed names
    raw.commit()
    raw.close()
    with pytest.raises(KeyError):
        reload(path, run_id)


def test_damaged_last_known_is_reported(tmp_path, policy, collector):
    path = tmp_path / "e.db"
    with EvidenceStore(path) as store:
        workflow(policy, collector, store).collect("bgp_summary", ["leaf2"], SOON)
        run_id = workflow(policy, FixtureCollector(MIXED), store).collect("bgp_summary", ["leaf2"], MIXED_AT).run_id
    tamper(path, ("UPDATE observations SET recorded_at = 'x' WHERE status = 'ok'", ()))
    (leaf2,) = reload(path, run_id).devices
    assert leaf2.outcome == "unreachable" and leaf2.last_known is None and "recorded_at" in leaf2.last_known_problem


def _write_run(store, scope, decisions, observations):
    """A finished run whose records are all validly sealed but don't agree with each other."""
    run_id = store.start_run("snapshot", None)
    for device in decisions:
        store.record_audit(run_id, "policy_decision",
                           {"allowed": True, "requested_tool": "bgp_summary", "requested_device": device})
    store.record_audit(run_id, "collection_scope", {"tool": "bgp_summary", "devices": scope})
    for device in observations:
        call = AuthorizedToolCall(ToolName.BGP_SUMMARY, device)
        store.record_observation(run_id, FixtureCollector(FIXTURES_DIR).collect(call))
    store.record_audit(run_id, "outcome", {"status": "collected", "manifest": store.manifest(run_id)})
    return run_id


def test_scope_must_match_the_recorded_decisions(store):
    run_id = _write_run(store, scope=["leaf1"], decisions=["leaf1", "leaf2"], observations=["leaf1"])
    with pytest.raises(IntegrityError, match="authorization decisions"):
        load_snapshot(store, run_id, now=SOON, max_age_s=300)


@pytest.mark.parametrize(("observations", "reason"), [
    (["leaf1", "spine1"], "not part of the authorized scope"),
    (["leaf1", "leaf1"], "second result"),
])
def test_extra_observations_invalidate_the_snapshot(store, observations, reason):
    run_id = _write_run(store, scope=["leaf1"], decisions=["leaf1"], observations=observations)
    snapshot = load_snapshot(store, run_id, now=SOON, max_age_s=300)
    assert snapshot.status == "invalid" and reason in str(snapshot)


def test_legacy_audit_records_cannot_support_a_snapshot(store):
    run_id = store.start_run("snapshot", None)
    text, digest = canonical({"tool": "bgp_summary", "devices": ["leaf1"]})
    store._write("INSERT INTO audit_events VALUES ('aud-x', ?, 'collection_scope', 't', ?, ?)", (run_id, text, digest))
    with pytest.raises(IntegrityError, match="legacy audit"):
        load_snapshot(store, run_id, now=SOON, max_age_s=300)


def _fixture_dir(tmp_path, **changes):
    """Copies of the synthetic BGP fixtures, with per-device top-level changes."""
    for device, change in changes.items():
        document = json.loads((FIXTURES_DIR / device / "bgp_summary.json").read_text()) | change
        (tmp_path / device).mkdir()
        (tmp_path / device / "bgp_summary.json").write_text(json.dumps(document))
    return FixtureCollector(tmp_path)


def test_mixed_evidence_kinds_are_flagged(policy, store, tmp_path):
    mixed = _fixture_dir(tmp_path, leaf1={}, leaf2={"_provenance": "captured"})
    snapshot = workflow(policy, mixed, store).collect("bgp_summary", ["leaf1", "leaf2"], SOON).snapshot
    assert snapshot.findings == ("evidence kinds are mixed: captured, simulated",) and not snapshot.clean


def test_unrecognized_source_is_flagged(policy, store, tmp_path):
    odd = _fixture_dir(tmp_path, leaf1={"_provenance": "live"})
    snapshot = workflow(policy, odd, store).collect("bgp_summary", ["leaf1"]).snapshot
    assert snapshot.devices[0].evidence_kind == "unknown", "a fixture can't call itself live"
    assert snapshot.findings == ("some evidence has no recognized source",)


@pytest.mark.parametrize("change", [
    {"_simulated_error": "timeout", "_provenance": "captured"}, {"_simulated_error": "nonsense"},
])
def test_only_synthetic_fixtures_can_simulate_a_known_error(policy, store, tmp_path, change):
    snapshot = workflow(policy, _fixture_dir(tmp_path, leaf1=change), store).collect("bgp_summary", ["leaf1"]).snapshot
    assert outcomes(snapshot) == {"leaf1": "malformed"}


# --- freshness -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "expected"), [
    (0, "fresh"), (300, "fresh"), (300.001, "stale"), (-0.001, "invalid_time"),
])
def test_freshness_boundaries(policy, store, collector, age, expected):
    run = workflow(policy, collector, store).collect("bgp_summary", ["leaf1"], T0 + timedelta(seconds=age))
    (leaf1,) = run.snapshot.devices
    assert leaf1.freshness == expected and leaf1.outcome == "ok"
    assert run.snapshot.status == "complete" and run.snapshot.clean == (expected == "fresh")


def test_live_time_outside_the_attempt_is_invalid(policy, store):
    live = LiveFake(collected_at=datetime.now(UTC) - timedelta(minutes=1))
    (leaf1,) = workflow(policy, live, store).collect("bgp_summary", ["leaf1"]).snapshot.devices
    assert leaf1.freshness == "invalid_time" and not leaf1.usable


def test_as_of_is_refused_for_live_evidence(policy, store):
    live = LiveFake()
    with pytest.raises(AsOfNotAllowedError):
        workflow(policy, live, store).collect("bgp_summary", ["leaf1"], SOON)
    assert live.calls == []
    run_id = workflow(policy, live, store).collect("bgp_summary", ["leaf1"]).run_id
    with pytest.raises(AsOfNotAllowedError):
        load_snapshot(store, run_id, now=SOON, max_age_s=300, as_of=SOON)


def test_duplicate_router_ids_are_flagged(policy, store):
    class Cloned(LiveFake):
        def collect(self, call):
            good = super().collect(call)
            return CollectedData(**{**good.__dict__, "data": good.data.model_copy(update={"router_id": "10.0.0.1"})})

    snapshot = workflow(policy, Cloned(), store).collect("bgp_summary", ["leaf1", "leaf2"]).snapshot
    assert snapshot.findings == ("duplicate router ID 10.0.0.1: leaf1, leaf2",)
    assert snapshot.status == "complete" and not snapshot.clean


# --- command line ------------------------------------------------------------------------------------


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("AVI_COLLECTOR_BACKEND", "fixture")
    monkeypatch.setenv("AVI_EVIDENCE_DB", str(tmp_path / "evidence.db"))
    monkeypatch.setenv("AVI_OLLAMA_URL", "http://127.0.0.1:9")  # nothing listens here: a model call would fail
    monkeypatch.chdir(tmp_path)
    return monkeypatch


SNAP = ["snapshot", "--tool", "bgp_summary"]


def test_cli_complete_then_partial_then_reload(offline, capsys):
    assert cli.main([*SNAP, "--all", "--as-of", SOON.isoformat()]) == 0
    assert "8/8 on 4 of 4 devices" in capsys.readouterr().out
    assert cli.main([*SNAP, "--all"]) == cli.EXIT_NEEDS_ATTENTION, "old fixtures are stale without --as-of"
    capsys.readouterr()
    offline.setenv("AVI_FIXTURES_DIR", str(MIXED))
    assert cli.main(["--json", *SNAP, "--all", "--as-of", MIXED_AT.isoformat()]) == cli.EXIT_NEEDS_ATTENTION
    document = json.loads(capsys.readouterr().out)
    assert document["status"] == "partial" and document["usable"] == 1
    show = ["show-snapshot", document["run_id"], "--as-of", MIXED_AT.isoformat()]
    assert cli.main(show) == cli.EXIT_NEEDS_ATTENTION
    out = capsys.readouterr().out
    assert "2/2 on 1 of 4 devices" in out and "NOT live" in out and "NOT from this run" in out


def test_cli_tampered_snapshot_withholds_totals(offline, tmp_path, capsys):
    cli.main(["--json", *SNAP, "--all", "--as-of", SOON.isoformat()])
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    tamper(tmp_path / "evidence.db", ("DELETE FROM observations WHERE device = 'leaf2'", ()))
    assert cli.main(["show-snapshot", run_id, "--as-of", SOON.isoformat()]) == cli.EXIT_INTEGRITY_ERROR
    out = capsys.readouterr().out
    assert "Totals withheld" in out and "BGP peers established" not in out


def test_cli_errors_have_distinct_exit_codes(offline, tmp_path, capsys):
    assert cli.main([*SNAP, "--devices", "leaf1,leaf9"]) == 2
    rejected = capsys.readouterr().out.split()[1]
    assert cli.main(["show-snapshot", rejected]) == cli.EXIT_CONFIG_ERROR
    assert cli.main(["show-snapshot", "run-none"]) == cli.EXIT_CONFIG_ERROR
    offline.setenv("AVI_FIXTURES_DIR", str(tmp_path))
    assert cli.main([*SNAP, "--all"]) == 4
    with pytest.raises(SystemExit):
        cli.main([*SNAP, "--all", "--as-of", "2026-12-06T00:01:00"])  # no timezone


def test_default_limits():
    settings = Settings(_env_file=None)
    assert (settings.max_devices_per_run, settings.max_age_s, settings.collector_timeout_s) == (8, 300, 15)
