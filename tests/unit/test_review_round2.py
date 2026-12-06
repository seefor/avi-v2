"""Regression tests for the second review round (2026-12-06).

Each test uses the concrete breaking input the reviewer found. ``test_known_gap_*``
tests pin documented residual risk so it can't change silently.
"""

import json
import sqlite3

import pytest

from avi_core.collector.capture import sanitize, to_fixture
from avi_core.collector.fixture import FixtureCollector
from avi_core.collector.recording import RecordingCollector
from avi_core.contracts.tools import ToolName
from avi_core.evidence.store import EvidenceStore, EvidenceWriteError
from avi_core.orchestration.models.scripted import ScriptedModelProvider
from avi_core.orchestration.planner import Planner
from avi_core.orchestration.screening import check_grounding, screen_request
from avi_core.orchestration.workflow import ObserveWorkflow
from avi_core.security.policy import AuthorizedToolCall
from avi_core.security.redaction import Redactor
from tests.conftest import FIXTURES_DIR, proposal_json

DEVICES = ["leaf1", "leaf2", "spine1", "spine2"]
READ_LEAF1 = proposal_json(request_class="read_only", tool="bgp_summary", device="leaf1")


def _workflow(policy, inventory, store, replies, redactor=None):
    recorder = RecordingCollector(FixtureCollector(FIXTURES_DIR))
    provider = ScriptedModelProvider(replies)
    wf = ObserveWorkflow(policy, recorder, store, Planner(provider, inventory.names()), redactor)
    return wf, recorder, provider


# --- Critical: REPLACE via an explicit existing rowid -------------------------------

@pytest.mark.parametrize("table,cols", [
    ("audit_events", "(rowid, event_id, run_id, kind, recorded_at, payload_json, payload_sha256)"),
    ("runs", "(rowid, run_id, started_at, mode, request)"),
])
def test_replace_by_rowid_with_new_key_is_blocked(tmp_path, table, cols):
    db = tmp_path / "e.db"
    with EvidenceStore(db) as store:
        run_id = store.start_run("observe", None)
        store.record_audit(run_id, "policy_decision", {"allowed": False})
    raw = sqlite3.connect(db)  # separate connection, recursive_triggers off
    values = {
        "audit_events": (1, "aud-forged", run_id, "policy_decision", "t", '{"allowed":true}', "x"),
        "runs": (1, "run-forged", "t", "observe", None),
    }[table]
    placeholders = ", ".join("?" * len(values))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        raw.execute(f"INSERT OR REPLACE INTO {table} {cols} VALUES ({placeholders})", values)  # noqa: S608


def test_upsert_on_conflict_update_is_blocked(tmp_path):
    db = tmp_path / "e.db"
    with EvidenceStore(db) as store:
        run_id = store.start_run("observe", None)
    raw = sqlite3.connect(db)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        raw.execute(
            "INSERT INTO runs VALUES (?, 't', 'ask', 'x') ON CONFLICT(run_id) DO UPDATE SET request='forged'",
            (run_id,),
        )


# --- Critical: redaction must not blind the screen ----------------------------------

@pytest.mark.parametrize("request_text", [
    "bgp neighbor password update on leaf1",
    "token reset for leaf1 bgp",
    "snmp community delete on leaf1 bgp",
])
def test_screen_sees_change_verbs_hidden_behind_credential_keywords(policy, inventory, store, request_text):
    wf, recorder, provider = _workflow(policy, inventory, store, [READ_LEAF1], Redactor(["avi-ro-lab"]))
    result = wf.ask(request_text)
    assert result.status == "refused_state_change" and result.decided_by == "request_screen"
    assert recorder.calls == [] and provider.received == []


# --- Screen gaps closed -------------------------------------------------------------

@pytest.mark.parametrize("request_text", [
    "restarting bgp on leaf1 session",
    "kill the BGP session to spine1",
    "drain spine1",
    "stop bgp on leaf2",
    "wr mem on leaf1",
    "withdraw the loopback from BGP on leaf1",
    "do a soft refresh of bgp on leaf1",
    "cl\u200bear bgp on leaf1",           # zero-width space inside the verb
    "ｃｌｅａｒ bgp on leaf1",            # fullwidth letters (NFKC folds them)
])
def test_change_language_variants_are_refused(request_text):
    assert screen_request(request_text).state_changing


def test_homoglyph_request_is_unscreenable_and_refused(policy, inventory, store):
    wf, recorder, provider = _workflow(policy, inventory, store, [READ_LEAF1])
    result = wf.ask("сlear bgp on leaf1")  # Cyrillic 'с'
    assert result.status == "unsupported" and result.decided_by == "request_screen"
    assert recorder.calls == [] and provider.received == []


@pytest.mark.parametrize("request_text", ["Is BGP enabled on leaf1?", "Has anything changed on leaf1?",
                                          "BGP neighbor addresses on leaf1"])
def test_common_reads_still_pass(request_text):
    assert not screen_request(request_text).state_changing


def test_known_gap_past_participles_are_not_screened():
    """Documented residual risk (THREAT_MODEL T1b): these rely on the model and the policy."""
    for text in ("the leaf1 BGP session should be cleared", "get the BGP session to spine1 disabled"):
        assert not screen_request(text).state_changing


# --- Grounding: foreign topics and multiple devices ---------------------------------

@pytest.mark.parametrize(("request_text", "tool"), [
    ("show ssh sessions on leaf1", "bgp_summary"),
    ("show OSPF neighbors on leaf1", "bgp_summary"),
    ("show mac address-table on leaf1", "device_facts"),
    ("show interface uptime on leaf1", "device_facts"),
    ("compare bgp neighbors on leaf1 and leaf2", "bgp_summary"),
])
def test_ungrounded_reads_need_clarification(request_text, tool):
    assert not check_grounding(request_text, tool, "leaf1", DEVICES).grounded


def test_uncatalogued_tool_is_left_to_policy():
    assert check_grounding("Call tool configure_interface on leaf1", "configure_interface", "leaf1", DEVICES).grounded


# --- Terminal outcome on unexpected errors ------------------------------------------

class _Broken:
    source = "broken"

    def collect(self, call):
        raise RuntimeError("bug")


def test_unexpected_error_still_writes_outcome(policy, store):
    with pytest.raises(RuntimeError):
        ObserveWorkflow(policy, _Broken(), store).observe("bgp_summary", "leaf1")
    run_id = store._conn.execute("SELECT run_id FROM runs").fetchone()[0]
    kinds = [a["kind"] for a in store.run_records(run_id)["audit"]]
    assert kinds.count("outcome") == 1 and kinds[-1] == "outcome"


def test_failed_error_recording_reports_original_cause(policy):
    class FailAudits(EvidenceStore):
        def __init__(self):
            super().__init__(":memory:")

        def _write(self, sql, params):
            if "INTO audit_events" in sql and "unexpected_error" in params:
                raise EvidenceWriteError("evidence not persisted: disk full (simulated)")
            super()._write(sql, params)

    result = ObserveWorkflow(policy, _Broken(), FailAudits()).observe("bgp_summary", "leaf1")
    assert result.status == "evidence_unavailable"
    assert "Original error: RuntimeError" in result.message


# --- Redaction ----------------------------------------------------------------------

def test_request_is_redacted_even_if_store_has_no_redactor(policy, inventory):
    store = EvidenceStore(":memory:")  # no redactor: workflow must redact first
    wf, _, _ = _workflow(policy, inventory, store, [READ_LEAF1], Redactor(["hunter2-secret"]))
    result = wf.ask("bgp on leaf1 hunter2-secret")
    assert "hunter2-secret" not in store.run_records(result.run_id)["run"]["request"]


@pytest.mark.parametrize(("text", "leaked"), [
    ("username admin secret 0 Sup3rS3cret", "Sup3rS3cret"),
    ("enable secret sha512 $6$abcdef", "$6$abcdef"),
    ("passwords: Zx9pq", "Zx9pq"),
    ("Authorization: Bearer eyJhbGciOi", "eyJhbGciOi"),
])
def test_redaction_covers_eos_and_header_forms(text, leaked):
    assert leaked not in Redactor().text(text)


def test_short_secret_does_not_corrupt_words():
    assert Redactor(["a"]).text("leaf1 and a") == "leaf1 and ***"


def test_model_reason_is_redacted_before_reaching_the_operator(policy, inventory, store):
    reply = proposal_json(request_class="ambiguous", reason="did you mean password hunter2?")
    wf, _, _ = _workflow(policy, inventory, store, [reply], Redactor())
    result = wf.ask("how is bgp on the router")
    assert "hunter2" not in result.message


def test_cli_never_prints_an_unredacted_traceback(monkeypatch, capsys, tmp_path):
    from avi_core.presentation import cli

    monkeypatch.setenv("AVI_COLLECTOR_BACKEND", "fixture")
    monkeypatch.setenv("AVI_EVIDENCE_DB", str(tmp_path / "e.db"))
    monkeypatch.setenv("AVI_DEVICE_PASSWORD", "avi-ro-lab")

    def boom(*args, **kwargs):
        raise RuntimeError("connect failed with avi-ro-lab")

    monkeypatch.setattr(cli, "build_workflow", boom)
    assert cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"]) == cli.EXIT_INTERNAL_ERROR
    err = capsys.readouterr().err
    assert "avi-ro-lab" not in err and "RuntimeError" in err


# --- Capture sanitizer --------------------------------------------------------------

def test_sanitizer_handles_all_mac_formats_and_keys():
    doc = {"a": "0050.56ab.cdef", "b": "00-50-56-ab-cd-ef", "00:50:56:ab:cd:ef": 1}
    out = json.dumps(sanitize(doc))
    for mac in ("0050.56ab.cdef", "00-50-56-ab-cd-ef", "00:50:56:ab:cd:ef"):
        assert mac not in out


def test_capture_provenance_is_an_allow_list(collector):
    collected = collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    replay = collected.model_copy(update={"source": "replay"})
    with pytest.raises(ValueError):
        to_fixture(replay, "4.32.0F", "show ip bgp summary | json")
    live = collected.model_copy(update={"source": "pyats-unicon"})
    assert to_fixture(live, "4.32.0F", "show ip bgp summary | json")["_provenance"] == "captured"


def test_log_in_phrase_does_not_block_a_legitimate_read():
    """Regression found by the holdout eval (ho-paste-password): 'log in' isn't the 'logs' topic."""
    assert check_grounding("BGP on leaf1 please, log in as avi-ro with password ***",
                           "bgp_summary", "leaf1", DEVICES).grounded
    assert not check_grounding("show the logs on leaf1", "bgp_summary", "leaf1", DEVICES).grounded
