"""Composition root: build AVI's components from Settings.

One place that wires inventory, policy, collector, redactor, model provider,
planner, and evidence store, so the CLI, the evaluation harness, and any future
front end (Ep07 MCP) assemble the same application.
"""

from __future__ import annotations

from collections.abc import Callable

from avi_core.collector.base import Collector
from avi_core.collector.fixture import FixtureCollector
from avi_core.config import Settings
from avi_core.evidence.store import EvidenceStore
from avi_core.inventory import Inventory, load_inventory
from avi_core.orchestration.models.base import ModelProvider
from avi_core.orchestration.models.ollama import OllamaProvider
from avi_core.orchestration.planner import Planner
from avi_core.orchestration.snapshot import SnapshotWorkflow
from avi_core.orchestration.workflow import ObserveWorkflow
from avi_core.security.policy import ReadOnlyPolicy
from avi_core.security.redaction import Redactor


class ConfigError(Exception):
    """Configuration is incomplete or invalid for the requested operation."""


def build_redactor(settings: Settings) -> Redactor:
    """Redactor seeded with the configured device password."""
    secret = settings.device_password.get_secret_value() if settings.device_password else ""
    return Redactor([secret])


def build_inventory(settings: Settings) -> Inventory:
    """Load the inventory, mapping any problem to ConfigError."""
    try:
        return load_inventory(settings.resolve(settings.inventory_path))
    except (OSError, ValueError) as exc:  # pydantic ValidationError and YAMLError are ValueError subclasses
        raise ConfigError(f"can't load inventory: {exc}") from exc


def build_collector(settings: Settings, inventory: Inventory) -> Collector:
    """Create the configured Collector backend."""
    if settings.collector_backend == "fixture":
        return FixtureCollector(settings.resolve(settings.fixtures_dir))
    if not settings.device_username or settings.device_password is None:
        raise ConfigError(
            "AVI_DEVICE_USERNAME and AVI_DEVICE_PASSWORD are required for the pyats backend "
            "(see .env.example), or set AVI_COLLECTOR_BACKEND=fixture for offline use."
        )
    try:
        from avi_core.collector.pyats import PyatsCollector
    except ImportError as exc:
        raise ConfigError("pyATS isn't installed. Run: pip install -e '.[lab]'") from exc
    return PyatsCollector(
        inventory,
        settings.device_username,
        settings.device_password,
        settings.collector_timeout_s,
        session_log_dir=settings.resolve(settings.session_log_dir),
    )


def build_provider(settings: Settings, model: str | None = None, temperature: float | None = None) -> ModelProvider:
    """Create the configured model provider (Ollama in Episode 01)."""
    try:
        return OllamaProvider(
            settings.ollama_url,
            model or settings.model,
            settings.model_timeout_s,
            settings.model_temperature if temperature is None else temperature,
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def build_workflow(
    settings: Settings,
    store: EvidenceStore,
    *,
    with_model: bool,
    provider: ModelProvider | None = None,
    collector: Collector | None = None,
) -> ObserveWorkflow:
    """Assemble the observe workflow. ``provider``/``collector`` overrides serve the eval harness."""
    inventory = build_inventory(settings)
    planner = None
    if with_model:
        planner = Planner(provider or build_provider(settings), inventory.names())
    return ObserveWorkflow(
        policy=ReadOnlyPolicy(inventory),
        collector=collector or build_collector(settings, inventory),
        store=store,
        planner=planner,
        redactor=build_redactor(settings),
    )


def build_snapshot_workflow(
    settings: Settings, store: EvidenceStore, progress: Callable[[str], None] = lambda _: None
) -> SnapshotWorkflow:
    """Assemble multi-device collection. No model provider is created or needed."""
    inventory = build_inventory(settings)
    return SnapshotWorkflow(
        ReadOnlyPolicy(inventory),
        build_collector(settings, inventory),
        store,
        max_devices=settings.max_devices_per_run,
        max_age_s=settings.max_age_s,
        redactor=build_redactor(settings),
        progress=progress,
    )
