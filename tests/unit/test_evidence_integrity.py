"""Record integrity: every stored field is covered, legacy records stay honest, and the limit is pinned.

Edits go through a second connection with the append-only triggers dropped, which
is what corruption or someone with file access could do.
"""

import hashlib
import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from avi_core.collector.eos import decode_json
from avi_core.contracts.observation import CollectedData, CollectionError, evidence_kind
from avi_core.contracts.tools import ToolName
from avi_core.evidence.integrity import (
    PROVENANCE_FIELDS,
    IntegrityError,
    RejectedObservation,
    VerifiedObservation,
    canonical,
)
from avi_core.evidence.store import EvidenceStore, EvidenceWriteError
from avi_core.security.policy import AuthorizedToolCall
from avi_core.security.redaction import Redactor

EP01_DB = Path(__file__).parents[1] / "data" / "ep01_evidence.db"  # written by the released ep01 code
NOW = datetime(2026, 12, 21, tzinfo=UTC)
PAYLOAD_COLUMNS = {"payload_json", "payload_sha256"}


def _columns(table: str) -> list[str]:
    store = EvidenceStore(":memory:")
    names = [row["name"] for row in store._conn.execute(f"PRAGMA table_info({table})")]
    store.close()
    return [n for n in names if n not in PAYLOAD_COLUMNS]


@pytest.fixture
def db(tmp_path, collector):
    """A database holding one good observation, one error observation, and one audit event."""
    path = tmp_path / "evidence.db"
    with EvidenceStore(path) as store:
        run_id = store.start_run("observe", None)
        call = AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")
        ok = store.record_observation(run_id, collector.collect(call), NOW)
        err = store.record_collection_error(
            run_id, CollectionError("timeout", "leaf2", "bgp_summary", "no answer"), "pyats-unicon", NOW
        )
        store.record_audit(run_id, "outcome", {"status": "observed"})
    return path, run_id, ok, err


def edit(path, sql, params=()):
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA foreign_keys = OFF")
    for table in ("observations", "audit_events"):
        raw.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        raw.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
    assert raw.execute(sql, params).rowcount == 1
    raw.commit()
    raw.close()


def edit_envelope(path, evidence_id, change, *, rehash):
    raw = sqlite3.connect(path)
    row = raw.execute("SELECT payload_json, payload_sha256 FROM observations WHERE evidence_id = ?", (evidence_id,))
    text, digest = row.fetchone()
    raw.close()
    document = json.loads(text)
    change(document)
    text = canonical(document)[0]
    digest = hashlib.sha256(text.encode()).hexdigest() if rehash else digest
    edit(path, "UPDATE observations SET payload_json = ?, payload_sha256 = ? WHERE evidence_id = ?",
         (text, digest, evidence_id))


def only(path, run_id, index=0):
    with EvidenceStore(path) as store:
        return store.verified_observations(run_id)[index]


# --- unmodified ---------------------------------------------------------------------


def test_unmodified_observations_verify(db):
    path, run_id, ok, err = db
    good, bad = only(path, run_id, 0), only(path, run_id, 1)
    assert isinstance(good, VerifiedObservation) and isinstance(bad, VerifiedObservation)
    assert good.evidence_id == ok and good.evidence_kind == "simulated" and good.attempted_at == NOW
    assert good.data.established_peers == 2 and good.error_kind is None
    assert bad.evidence_id == err and bad.evidence_kind == "live" and bad.data is None
    assert bad.error_message == "no answer"


def test_records_carry_provenance_and_coverage(db):
    path, run_id, _, _ = db
    with EvidenceStore(path) as store:
        records = store.run_records(run_id)
    observation = records["observations"][0]
    assert observation["integrity"] == "full"
    assert observation["command"] == "show ip bgp summary | json"
    assert observation["avi_version"] and observation["attempted_at"]
    assert records["audit"][0]["integrity"] == "full"


def test_canonical_form_is_deterministic_and_strict():
    text, digest = canonical({"b": 1, "a": "é"})
    assert text == '{"a":"\\u00e9","b":1}'
    assert canonical({"a": "é", "b": 1}) == (text, digest)
    with pytest.raises(ValueError):
        canonical({"a": float("nan")})


# --- each protected field, one at a time ----------------------------------------------


@pytest.mark.parametrize("column", _columns("observations"))
def test_every_observation_column_is_protected(db, column):
    path, run_id, ok, _ = db
    new = {"status": "error", "run_id": run_id + "x"}.get(column, "2030-01-01T00:00:00+00:00")
    edit(path, f"UPDATE observations SET {column} = ? WHERE evidence_id = ?", (new, ok))  # noqa: S608
    with EvidenceStore(path) as store:
        found = store.verified_observations(run_id + "x" if column == "run_id" else run_id)[0]
        assert isinstance(found, RejectedObservation) and column in found.reason
        with pytest.raises(IntegrityError, match=column):
            store.get_observation(new if column == "evidence_id" else ok)


@pytest.mark.parametrize("column", _columns("audit_events"))
def test_every_audit_column_is_protected(db, column):
    path, run_id, _, _ = db
    new = run_id + "x" if column == "run_id" else "changed"
    edit(path, f"UPDATE audit_events SET {column} = ?", (new,))  # noqa: S608
    raw = sqlite3.connect(path)
    raw.execute("INSERT INTO runs VALUES (?, 't', 'observe', NULL)", (run_id + "x",))
    raw.commit()
    raw.close()
    with EvidenceStore(path) as store, pytest.raises(IntegrityError, match=column):
        store.run_records(new if column == "run_id" else run_id)


@pytest.mark.parametrize("field", sorted(PROVENANCE_FIELDS))
def test_every_provenance_field_is_protected(db, field):
    path, run_id, ok, _ = db
    edit_envelope(path, ok, lambda d: d["meta"].update({field: "changed"}), rehash=False)
    assert "hash mismatch" in only(path, run_id).reason


@pytest.mark.parametrize("change", [
    lambda d: d["payload"]["data"].update(local_asn=1),
    lambda d: d["payload"]["raw"].clear(),
    lambda d: d.update(schema="avi.observation/1"),
    lambda d: d.pop("schema"),
], ids=["normalized-data", "raw-data", "schema-version", "schema-removed"])
def test_payload_and_schema_edits_are_detected(db, change):
    path, run_id, ok, _ = db
    edit_envelope(path, ok, change, rehash=False)
    assert "hash mismatch" in only(path, run_id).reason


# --- unsupported or malformed versions, even when the hash is right ---------------------


@pytest.mark.parametrize(("change", "reason"), [
    (lambda d: d.update(schema="avi.observation/3"), "unsupported integrity schema"),
    (lambda d: d.update(schema=None), "unsupported integrity schema"),
    (lambda d: d.update(schema="avi.audit/2"), "unsupported integrity schema"),
    (lambda d: d.pop("meta"), "malformed integrity envelope"),
    (lambda d: d.update(extra=1), "malformed integrity envelope"),
    (lambda d: d["meta"].pop("device"), "doesn't cover"),
    (lambda d: d["meta"].update(extra=1), "doesn't cover"),
    (lambda d: d["meta"].update(evidence_kind="live"), "evidence kind"),
    (lambda d: d["meta"].update(attempted_at="2026-12-21T00:00:00"), "no timezone"),
    (lambda d: d["payload"].pop("data"), "not a valid observation"),
    (lambda d: d["payload"]["data"].update(established_peers=9), "doesn't match its contract"),
], ids=["future", "null", "other-table", "no-meta", "extra-key", "field-dropped", "field-added",
        "fixture-as-live", "naive-time", "no-data", "false-count"])
def test_bad_envelopes_are_refused_even_with_a_valid_hash(db, change, reason):
    path, run_id, ok, _ = db
    edit_envelope(path, ok, change, rehash=True)
    found = only(path, run_id)
    assert isinstance(found, RejectedObservation) and reason in found.reason


def test_known_limit_edit_plus_recomputed_hash_is_not_detected(db):
    """Pins the documented limit: an unkeyed hash can't stop someone who rewrites everything."""
    path, run_id, ok, _ = db
    edit_envelope(path, ok, lambda d: d["meta"].update(collected_at="2026-12-20T00:00:00+00:00"), rehash=True)
    edit(path, "UPDATE observations SET collected_at = '2026-12-20T00:00:00+00:00' WHERE evidence_id = ?", (ok,))
    assert isinstance(only(path, run_id), VerifiedObservation)


# --- Episode 01 records ------------------------------------------------------------------


@pytest.fixture
def ep01(tmp_path):
    path = tmp_path / "ep01.db"
    shutil.copy(EP01_DB, path)
    raw = sqlite3.connect(path)
    rows = raw.execute("SELECT run_id, evidence_id, status FROM observations ORDER BY rowid").fetchall()
    raw.close()
    return path, rows


def test_ep01_records_stay_readable_and_are_labelled(ep01):
    path, rows = ep01
    assert [status for _, _, status in rows] == ["ok", "ok", "error"]
    with EvidenceStore(path) as store:
        for run_id, evidence_id, status in rows:
            records = store.run_records(run_id)
            (observation,) = records["observations"]
            assert observation["evidence_id"] == evidence_id
            assert observation["integrity"] == "payload_only"
            assert ("data" if status == "ok" else "message") in observation["payload"]
            assert {a["integrity"] for a in records["audit"]} == {"payload_only"}


def test_ep01_records_never_verify_and_are_never_last_known(ep01):
    path, rows = ep01
    with EvidenceStore(path) as store:
        for run_id, _, _ in rows:
            (found,) = store.verified_observations(run_id)
            assert isinstance(found, RejectedObservation) and "legacy" in found.reason
        run_id = store.start_run("snapshot", None)
        failed = store.record_collection_error(
            run_id, CollectionError("timeout", "leaf1", "bgp_summary", "x"), "fixture:synthetic")
        assert store.last_known("leaf1", "bgp_summary", "simulated", failed) is None


def test_opening_and_reading_an_ep01_database_changes_no_row(ep01):
    path, rows = ep01

    def dump():
        raw = sqlite3.connect(path)
        tables = ("runs", "observations", "audit_events")
        content = [raw.execute(f"SELECT rowid, * FROM {t}").fetchall() for t in tables]  # noqa: S608
        raw.close()
        return content

    before = dump()
    with EvidenceStore(path) as store:
        for run_id, _, _ in rows:
            store.run_records(run_id)
    assert dump() == before


def test_new_records_are_appended_to_an_ep01_database(ep01, collector):
    path, rows = ep01
    with EvidenceStore(path) as store:
        run_id = store.start_run("observe", None)
        store.record_observation(run_id, collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")))
        assert isinstance(store.verified_observations(run_id)[0], VerifiedObservation)
        assert store.run_records(rows[0][0])["observations"][0]["integrity"] == "payload_only"


def test_ep01_limited_coverage_catches_device_but_not_timestamp(ep01):
    path, rows = ep01
    run_id, evidence_id, _ = rows[0]
    edit(path, "UPDATE observations SET collected_at = '2030-01-01T00:00:00+00:00' WHERE evidence_id = ?", (evidence_id,))
    with EvidenceStore(path) as store:
        assert store.run_records(run_id)["observations"][0]["integrity"] == "payload_only"  # not detected, but labelled
    edit(path, "UPDATE observations SET device = 'spine2' WHERE evidence_id = ?", (evidence_id,))
    with EvidenceStore(path) as store, pytest.raises(IntegrityError, match="device"):
        store.run_records(run_id)


# --- last known ----------------------------------------------------------------------------


def test_last_known_reports_damage_instead_of_falling_back(tmp_path, collector):
    path = tmp_path / "e.db"
    call = AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")
    with EvidenceStore(path) as store:
        run_id = store.start_run("observe", None)
        older = store.record_observation(run_id, collector.collect(call))
        newer = store.record_observation(run_id, collector.collect(call))
        failed = store.record_collection_error(
            run_id, CollectionError("timeout", "leaf1", "bgp_summary", "x"), "fixture:synthetic")
        assert store.last_known("leaf1", "bgp_summary", "simulated", failed).evidence_id == newer
        assert store.last_known("leaf1", "bgp_summary", "simulated", newer).evidence_id == older
        assert store.last_known("leaf1", "bgp_summary", "live", failed) is None, "a fixture never stands in for live"
    edit(path, "UPDATE observations SET source = 'pyats-unicon' WHERE evidence_id = ?", (newer,))
    with EvidenceStore(path) as store:
        found = store.last_known("leaf1", "bgp_summary", "simulated", failed)
        assert isinstance(found, RejectedObservation) and found.evidence_id == newer


# --- writing ----------------------------------------------------------------------------------


@pytest.mark.parametrize("secret", ["leaf1", "bgp_summary", "fixture"])
def test_redaction_never_causes_a_false_integrity_error(collector, secret):
    store = EvidenceStore(":memory:", redactor=Redactor([secret]))
    run_id = store.start_run("observe", None)
    store.record_observation(run_id, collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")))
    assert isinstance(store.verified_observations(run_id)[0], VerifiedObservation)


def test_redaction_that_breaks_a_typed_field_fails_the_write(collector):
    store = EvidenceStore(":memory:", redactor=Redactor(["Established"]))
    run_id = store.start_run("observe", None)
    with pytest.raises(EvidenceWriteError, match="typed field"):
        store.record_observation(run_id, collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1")))


def test_non_json_values_are_refused_at_write(store, collector):
    good = collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    bad = CollectedData(**{**good.__dict__, "raw": {"x": float("inf")}})
    with pytest.raises(EvidenceWriteError, match="canonical"):
        store.record_observation(store.start_run("observe", None), bad)


@pytest.mark.parametrize(("source", "kind"), [
    ("pyats-unicon", "live"), ("fixture:captured", "captured"), ("fixture:synthetic", "simulated"),
    ("fixture:unknown", "unknown"), ("pyats", "unknown"), ("", "unknown"),
])
def test_only_listed_sources_get_a_kind(source, kind):
    assert evidence_kind(source) == kind


def test_non_standard_json_constants_from_a_device_are_refused():
    with pytest.raises(CollectionError) as err:
        decode_json("leaf1", ToolName.BGP_SUMMARY, '{"x": NaN}')
    assert err.value.kind == "parse"
