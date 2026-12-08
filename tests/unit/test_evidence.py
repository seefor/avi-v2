import sqlite3

import pytest

from avi_core.contracts.observation import CollectionError
from avi_core.evidence.store import EvidenceStore, IntegrityError
from avi_core.security.policy import AuthorizedToolCall
from avi_core.contracts.tools import ToolName


def _collect(collector):
    return collector.collect(AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1"))


def test_observation_round_trip_with_run_correlation(store, collector):
    run_id = store.start_run("observe", None)
    evidence_id = store.record_observation(run_id, _collect(collector))
    record = store.get_observation(evidence_id)
    assert record["run_id"] == run_id
    assert record["status"] == "ok"
    assert record["collected_at"] == "2026-12-06T00:00:00+00:00"
    assert record["payload"]["data"]["local_asn"] == 65101


def test_collection_error_is_recorded_as_evidence(store):
    run_id = store.start_run("observe", None)
    err = CollectionError("timeout", "leaf2", "bgp_summary", "no response")
    evidence_id = store.record_collection_error(run_id, err, "pyats-unicon")
    record = store.get_observation(evidence_id)
    assert record["status"] == "error" and record["error_kind"] == "timeout"
    assert record["collected_at"] is None


@pytest.mark.parametrize("sql", [
    "UPDATE observations SET device = 'spine1'",
    "DELETE FROM observations",
    "UPDATE audit_events SET kind = 'policy_decision'",
    "DELETE FROM runs",
])
def test_records_are_append_only(store, collector, sql):
    run_id = store.start_run("observe", None)
    store.record_observation(run_id, _collect(collector))
    store.record_audit(run_id, "policy_decision", {"allowed": True})
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._conn.execute(sql)


def test_tampered_payload_is_detected(tmp_path, collector):
    db = tmp_path / "evidence.db"
    store = EvidenceStore(db)
    run_id = store.start_run("observe", None)
    evidence_id = store.record_observation(run_id, _collect(collector))
    store.close()

    raw = sqlite3.connect(db)  # simulate an attacker bypassing the store
    raw.execute("DROP TRIGGER observations_no_update")
    raw.execute("UPDATE observations SET payload_json = '{\"data\":{}}' WHERE evidence_id = ?", (evidence_id,))
    raw.commit()
    raw.close()

    with pytest.raises(IntegrityError):
        EvidenceStore(db).get_observation(evidence_id)


def test_unknown_run_raises(store):
    with pytest.raises(KeyError):
        store.run_records("run-doesnotexist")
