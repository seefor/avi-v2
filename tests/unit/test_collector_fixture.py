import json

import pytest

from avi_core.collector.fixture import FixtureCollector
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.security.policy import AuthorizedToolCall
from tests.conftest import FIXTURES_DIR

CALL = AuthorizedToolCall(tool=ToolName.BGP_SUMMARY, device="leaf1")


def test_fixture_source_is_labelled_with_provenance(collector):
    collected = collector.collect(CALL)
    assert collected.source == "fixture:synthetic"


def test_fixture_timestamp_comes_from_the_file_not_the_clock(collector):
    assert collected_at_iso(collector) == "2026-12-06T00:00:00+00:00"


def collected_at_iso(collector):
    return collector.collect(CALL).collected_at.isoformat()


@pytest.mark.parametrize("kind", ["timeout", "unreachable", "auth"])
def test_simulated_failures_are_typed(kind):
    with pytest.raises(CollectionError) as err:
        FixtureCollector(FIXTURES_DIR, failures={"leaf1": kind}).collect(CALL)
    assert err.value.kind == kind


def test_missing_fixture_is_a_typed_error(tmp_path):
    with pytest.raises(CollectionError) as err:
        FixtureCollector(tmp_path).collect(CALL)
    assert err.value.kind == "no_fixture"


@pytest.mark.parametrize(
    "content",
    [
        {"_provenance": "synthetic", "output": {"vrfs": {}}},  # no _collected_at
        {"_provenance": "synthetic", "_collected_at": "2026-12-06T00:00:00", "output": {"vrfs": {}}},  # naive
        {"_provenance": "synthetic", "_collected_at": "2026-12-06T00:00:00+00:00"},  # no output
    ],
    ids=["missing-timestamp", "naive-timestamp", "missing-output"],
)
def test_fixture_metadata_fails_closed(tmp_path, content):
    (tmp_path / "leaf1").mkdir()
    (tmp_path / "leaf1" / "bgp_summary.json").write_text(json.dumps(content))
    with pytest.raises(CollectionError) as err:
        FixtureCollector(tmp_path).collect(CALL)
    assert err.value.kind == "parse"
