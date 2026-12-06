"""``avi`` command-line interface.

The CLI only wires components together and renders results. Authorization lives
in ``avi_core.security``, so any future front end (API, Slack, MCP) gets the same
enforcement without reimplementing it here.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections.abc import Sequence

import yaml
from pydantic import ValidationError

from avi_core.collector.base import Collector
from avi_core.collector.fixture import FixtureCollector
from avi_core.config import Settings
from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.tools import TOOL_CATALOG
from avi_core.evidence.store import EvidenceStore, IntegrityError
from avi_core.inventory import Inventory, load_inventory
from avi_core.orchestration.models.ollama import OllamaProvider
from avi_core.orchestration.planner import Planner
from avi_core.orchestration.workflow import ObserveWorkflow, RunResult, RunStatus
from avi_core.security.policy import ReadOnlyPolicy

EXIT_CODES: dict[RunStatus, int] = {
    "observed": 0,
    "declined": 2,
    "rejected": 2,
    "planning_error": 3,
    "model_unavailable": 3,
    "collection_error": 4,
}
EXIT_CONFIG_ERROR = 1
EXIT_INTEGRITY_ERROR = 5

# C0/C1 control characters, except tab. Model- and device-controlled text is
# printed to a terminal, so escape sequences in it must not reach the TTY.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class ConfigError(Exception):
    """Configuration is incomplete for the requested operation."""


def _safe(value: object) -> str:
    """Render untrusted text for a terminal."""
    return _CONTROL_CHARS.sub("?", str(value))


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
    )


def build_workflow(settings: Settings, store: EvidenceStore, with_model: bool) -> ObserveWorkflow:
    """Wire inventory, policy, collector, and (optionally) the planner around a store."""
    try:
        inventory = load_inventory(settings.resolve(settings.inventory_path))
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
        raise ConfigError(f"can't load inventory: {exc}") from exc
    planner = None
    if with_model:
        try:
            provider = OllamaProvider(settings.ollama_url, settings.model, settings.model_timeout_s)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        planner = Planner(provider, inventory.names())
    return ObserveWorkflow(
        policy=ReadOnlyPolicy(inventory),
        collector=build_collector(settings, inventory),
        store=store,
        planner=planner,
    )


def render(result: RunResult) -> str:
    """Human-readable result. Labels fixture data so it can't pass as live."""
    lines = [f"run:      {result.run_id}", f"status:   {result.status}"]
    if result.proposal is not None:
        proposal = result.proposal
        reason = f" reason={_safe(repr(proposal.reason))}" if proposal.reason else ""
        lines.append(
            f"model:    proposed {proposal.action} tool={_safe(proposal.tool)} "
            f"device={_safe(proposal.device)}{reason}"
        )
    if result.decision is not None:
        verdict = "ALLOWED" if result.decision.allowed else "DENIED"
        lines.append(f"policy:   {verdict}: {_safe(result.decision.reason)}")
    if result.collected is None:
        lines.append(f"result:   {_safe(result.message)}")
        if result.evidence_id:
            lines.append(f"evidence: {result.evidence_id}")
        return "\n".join(lines)

    collected = result.collected
    lines.append(f"evidence: {result.evidence_id}  collected_at={collected.collected_at.isoformat()}")
    lines.append(f"source:   {collected.source}")
    if collected.source.startswith("fixture"):
        lines.append("          ⚠ recorded fixture data, NOT a live device observation")
    lines.append("")
    lines.extend(_render_data(collected.data))
    return "\n".join(lines)


def _render_data(data: BgpSummary | DeviceFacts) -> list[str]:
    if isinstance(data, DeviceFacts):
        return [
            f"{data.device}: {_safe(data.model)} EOS {_safe(data.software_version)}",
            f"serial={_safe(data.serial_number)}  mac={_safe(data.system_mac)}  uptime_s={data.uptime_seconds}",
        ]
    if not data.bgp_running:
        return [f"{data.device}: BGP is not running"]
    out = [
        f"{data.device}  AS{data.local_asn}  router-id {data.router_id}  "
        f"peers {data.established_peers}/{data.total_peers} established",
        f"  {'peer':<16}{'asn':<8}{'state':<13}{'pfx rcvd':<9}description",
    ]
    for neighbor in data.neighbors:
        received = "-" if neighbor.prefixes_received is None else str(neighbor.prefixes_received)
        out.append(
            f"  {str(neighbor.peer_address):<16}{neighbor.peer_asn:<8}{neighbor.state:<13}"
            f"{received:<9}{_safe(neighbor.description or '')}"
        )
    return out


def _result_json(result: RunResult) -> str:
    return json.dumps(
        {
            "run_id": result.run_id,
            "status": result.status,
            "message": result.message,
            "evidence_id": result.evidence_id,
            "proposal": result.proposal.model_dump() if result.proposal else None,
            "decision": result.decision.model_dump() if result.decision else None,
            "collected": result.collected.model_dump(mode="json") if result.collected else None,
        },
        indent=2,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="avi", description="AVI-v2: read-only network observation")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="natural-language request; the model proposes, policy decides")
    ask.add_argument("request")

    observe = sub.add_parser("observe", help="run one tool directly (no model)")
    observe.add_argument("--device", required=True)
    observe.add_argument("--tool", required=True)

    show = sub.add_parser("show-run", help="show every evidence and audit record for a run")
    show.add_argument("run_id")

    sub.add_parser("tools", help="list approved tools")
    return parser


def _show_run(store: EvidenceStore, run_id: str) -> int:
    try:
        print(json.dumps(store.run_records(run_id), indent=2))
    except KeyError:
        print(f"unknown run: {run_id}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    return 0


def _run(args: argparse.Namespace, settings: Settings, store: EvidenceStore) -> int:
    if args.command == "show-run":
        return _show_run(store, args.run_id)
    workflow = build_workflow(settings, store, with_model=args.command == "ask")
    result = workflow.ask(args.request) if args.command == "ask" else workflow.observe(args.tool, args.device)
    print(_result_json(result) if args.json else render(result))
    return EXIT_CODES[result.status]


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``avi`` command."""
    args = _parser().parse_args(argv)

    if args.command == "tools":
        for spec in TOOL_CATALOG.values():
            print(f"{spec.name.value:<14} read_only={spec.read_only}  {spec.description}")
        return 0

    try:
        settings = Settings()
        with EvidenceStore(settings.resolve(settings.evidence_db)) as store:
            return _run(args, settings, store)
    except (ConfigError, ValidationError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    except IntegrityError as exc:
        print(f"EVIDENCE INTEGRITY ERROR: {exc}", file=sys.stderr)
        return EXIT_INTEGRITY_ERROR
    except sqlite3.Error as exc:
        print(f"evidence store error: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR


if __name__ == "__main__":
    sys.exit(main())
