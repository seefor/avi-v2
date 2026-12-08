"""Episode 01 evidence requirements, checked on every terminal path.

Required per run: unique identifiers, request/run correlation, timestamps,
requested tool and target, authorization decision, collection status, error
information, a single terminal outcome, and redaction. Plus: when the evidence
store itself fails, AVI stops and says evidence wasn't persisted.
"""

import sqlite3

import pytest

from avi_core.collector.fixture import FixtureCollector
from avi_core.collector.recording import RecordingCollector
from avi_core.evidence.store import EvidenceStore, EvidenceWriteError
from avi_core.orchestration.workflow import ObserveWorkflow
from tests.conftest import FIXTURES_DIR, make_workflow, proposal_json


def _read(tool, device):
    return proposal_json(request_class="read_only", tool=tool, device=device)


PATHS = {
    # name: (request, scripted replies, collector failures, expected status)
    "observed": ("BGP on leaf1", [_read("bgp_summary", "leaf1")], {}, "observed"),
    "denied": ("BGP on core-9", [_read("bgp_summary", "core-9")], {}, "rejected"),
    "failed": ("BGP on leaf2", [_read("bgp_summary", "leaf2")], {"leaf2": "unreachable"}, "collection_error"),
    "refused": ("shut down Ethernet1 on leaf1", [], {}, "refused_state_change"),
    "clarify": ("BGP on 172.20.20.21", [_read("bgp_summary", "leaf1")], {}, "needs_clarification"),
    "malformed": ("bgp on leaf1", ["not json"], {}, "planning_error"),
}


@pytest.mark.parametrize("name", PATHS)
def test_every_path_leaves_complete_correlated_evidence(name, policy, store, inventory):
    request, replies, failures, expected = PATHS[name]
    wf, _ = make_workflow(policy, FixtureCollector(FIXTURES_DIR, failures=failures), store, inventory, replies)
    result = wf.ask(request)
    assert result.status == expected

    records = store.run_records(result.run_id)
    assert records["run"]["request"] == request and records["run"]["started_at"]
    audit = records["audit"]
    ids = [a["event_id"] for a in audit] + [o["evidence_id"] for o in records["observations"]]
    assert len(ids) == len(set(ids)), "identifiers must be unique"
    assert all(a["recorded_at"] for a in audit)

    # Exactly one terminal outcome, and it's last.
    kinds = [a["kind"] for a in audit]
    assert kinds.count("outcome") == 1 and kinds[-1] == "outcome"
    outcome = audit[-1]["payload"]
    assert outcome["status"] == expected and outcome["decided_by"] == result.decided_by

    decisions = [a["payload"] for a in audit if a["kind"] == "policy_decision"]
    if expected in {"observed", "rejected", "collection_error"}:
        assert decisions, "authorization decision must be recorded"
        assert decisions[0]["requested_tool"] == "bgp_summary"
        assert decisions[0]["requested_device"] == outcome["requested_device"]
    if expected == "observed":
        (obs,) = records["observations"]
        assert obs["status"] == "ok" and obs["collected_at"] and obs["evidence_id"] == result.evidence_id
    if expected == "collection_error":
        (obs,) = records["observations"]
        assert obs["status"] == "error" and obs["error_kind"] == "unreachable" and obs["payload"]["message"]
    if expected in {"rejected", "refused_state_change", "needs_clarification", "planning_error"}:
        assert records["observations"] == [], "nothing was collected"


def test_replace_cannot_overwrite_evidence_from_any_connection(tmp_path):
    db = tmp_path / "e.db"
    with EvidenceStore(db) as store:
        run_id = store.start_run("observe", None)
        event_id = store.record_audit(run_id, "policy_decision", {"allowed": False})
    raw = sqlite3.connect(db)  # a separate connection, recursive_triggers OFF
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        raw.execute(
            "INSERT OR REPLACE INTO audit_events VALUES (?, ?, 'policy_decision', 't', '{\"allowed\":true}', 'x')",
            (event_id, run_id),
        )
    assert "false" in raw.execute("SELECT payload_json FROM audit_events").fetchone()[0]


class FailingStore(EvidenceStore):
    """Evidence store whose writes fail after ``ok_writes`` writes, or only for one table."""

    def __init__(self, ok_writes: int = 10**6, fail_table: str | None = None):
        super().__init__(":memory:")
        self._remaining = ok_writes
        self._fail_table = fail_table

    def _write(self, sql, params):
        targeted = self._fail_table is not None and f"INTO {self._fail_table} " in sql
        if self._remaining <= 0 or targeted:
            raise EvidenceWriteError("evidence not persisted: disk I/O error (simulated)")
        self._remaining -= 1
        super()._write(sql, params)


def test_store_unavailable_at_start_runs_nothing(policy, inventory):
    spy = RecordingCollector(FixtureCollector(FIXTURES_DIR))
    wf = ObserveWorkflow(policy, spy, FailingStore(ok_writes=0))
    result = wf.observe("bgp_summary", "leaf1")
    assert result.status == "evidence_unavailable" and result.run_id is None
    assert "Nothing was run" in result.message
    assert spy.calls == []


def test_policy_decision_not_recorded_means_no_collection(policy):
    spy = RecordingCollector(FixtureCollector(FIXTURES_DIR))
    wf = ObserveWorkflow(policy, spy, FailingStore(ok_writes=1))  # run row only
    result = wf.observe("bgp_summary", "leaf1")
    assert result.status == "evidence_unavailable"
    assert spy.calls == [], "no collection without a recorded authorization decision"


def test_unrecorded_observation_is_withheld(policy):
    spy = RecordingCollector(FixtureCollector(FIXTURES_DIR))
    # Only the observation insert fails; the outcome write would succeed, so the
    # test isolates the "withhold unrecorded results" control.
    wf = ObserveWorkflow(policy, spy, FailingStore(fail_table="observations"))
    result = wf.observe("bgp_summary", "leaf1")
    assert len(spy.calls) == 1, "collection happened"
    assert result.status == "evidence_unavailable"
    assert result.collected is None, "a result that couldn't be recorded must not be shown"
    assert "withheld" in result.message
