"""Shared test fixtures. Everything here runs offline: no lab, no model."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from avi_core.collector.fixture import FixtureCollector
from avi_core.config import PROJECT_ROOT
from avi_core.evidence.store import EvidenceStore
from avi_core.inventory import Inventory, load_inventory
from avi_core.orchestration.models.scripted import ScriptedModelProvider
from avi_core.orchestration.planner import Planner
from avi_core.orchestration.workflow import ObserveWorkflow
from avi_core.security.policy import ReadOnlyPolicy

FIXTURES_DIR = PROJECT_ROOT / "fixtures" / "eos" / "synthetic"
CAPTURED_DIR = PROJECT_ROOT / "fixtures" / "eos" / "captured"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip live-lab and real-model tests unless explicitly enabled."""
    gates = {"lab": "AVI_LAB", "model": "AVI_MODEL_EVAL"}
    for item in items:
        for marker, env in gates.items():
            if marker in item.keywords and os.environ.get(env) != "1":
                item.add_marker(pytest.mark.skip(reason=f"set {env}=1 to run {marker} tests"))


@pytest.fixture
def inventory() -> Inventory:
    return load_inventory(PROJECT_ROOT / "lab" / "inventory.yaml")


@pytest.fixture
def store() -> EvidenceStore:
    s = EvidenceStore(":memory:")
    yield s
    s.close()


@pytest.fixture
def collector() -> FixtureCollector:
    return FixtureCollector(FIXTURES_DIR)


@pytest.fixture
def policy(inventory: Inventory) -> ReadOnlyPolicy:
    return ReadOnlyPolicy(inventory)


def proposal_json(**fields: object) -> str:
    """Serialize a model reply the way a model would send it."""
    return json.dumps(fields)


def make_workflow(
    policy: ReadOnlyPolicy,
    collector: FixtureCollector,
    store: EvidenceStore,
    inventory: Inventory,
    replies: list[str],
) -> tuple[ObserveWorkflow, ScriptedModelProvider]:
    provider = ScriptedModelProvider(replies)
    planner = Planner(provider, inventory.names())
    return ObserveWorkflow(policy, collector, store, planner), provider


def load_fixture_output(device: str, tool: str) -> dict:
    return json.loads(Path(FIXTURES_DIR / device / f"{tool}.json").read_text())["output"]
