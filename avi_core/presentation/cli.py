"""``avi`` command-line interface.

The CLI only wires components together and renders results. Authorization lives
in ``avi_core.security``, so any future front end (API, Slack, MCP) gets the same
enforcement without reimplementing it here.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from avi_core.collector.base import Collector
from avi_core.collector.fixture import FixtureCollector
from avi_core.config import Settings
from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.tools import TOOL_CATALOG
from avi_core.evidence.store import EvidenceStore
from avi_core.inventory import Inventory, load_inventory
from avi_core.orchestration.models.ollama import OllamaProvider
from avi_core.orchestration.planner import Planner
from avi_core.orchestration.workflow import ObserveWorkflow, RunResult
from avi_core.security.policy import ReadOnlyPolicy

EXIT_CODES = {
    "observed": 0,
    "declined": 2,
    "rejected": 2,
    "planning_error": 3,
    "model_unavailable": 3,
    "collection_error": 4,
}


class ConfigError(Exception):
    """Configuration is incomplete for the requested operation."""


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


def build_workflow(settings: Settings, with_model: bool) -> ObserveWorkflow:
    """Wire inventory, policy, collector, evidence store, and (optionally) the planner."""
    inventory = load_inventory(settings.resolve(settings.inventory_path))
    planner = None
    if with_model:
        provider = OllamaProvider(settings.ollama_url, settings.model, settings.model_timeout_s)
        planner = Planner(provider, inventory.names())
    return ObserveWorkflow(
        policy=ReadOnlyPolicy(inventory),
        collector=build_collector(settings, inventory),
        store=EvidenceStore(settings.resolve(settings.evidence_db)),
        planner=planner,
    )


def render(result: RunResult) -> str:
    """Human-readable result. Labels fixture data so it can't pass as live."""
    lines = [f"run:      {result.run_id}", f"status:   {result.status}"]
    if result.proposal is not None:
        p = result.proposal
        lines.append(f"model:    proposed {p.action} tool={p.tool} device={p.device}"
                     + (f" reason={p.reason!r}" if p.reason else ""))
    if result.decision is not None:
        verdict = "ALLOWED" if result.decision.allowed else "DENIED"
        lines.append(f"policy:   {verdict}: {result.decision.reason}")
    if result.collected is None:
        lines.append(f"result:   {result.message}")
        if result.evidence_id:
            lines.append(f"evidence: {result.evidence_id}")
        return "\n".join(lines)

    c = result.collected
    lines.append(f"evidence: {result.evidence_id}  collected_at={c.collected_at.isoformat()}")
    lines.append(f"source:   {c.source}")
    if c.source.startswith("fixture"):
        lines.append("          ⚠ recorded fixture data, NOT a live device observation")
    lines.append("")
    lines.extend(_render_data(c.data))
    return "\n".join(lines)


def _render_data(data: BgpSummary | DeviceFacts) -> list[str]:
    if isinstance(data, DeviceFacts):
        return [
            f"{data.device}: {data.model} EOS {data.software_version}",
            f"serial={data.serial_number}  mac={data.system_mac}  uptime_s={data.uptime_seconds}",
        ]
    if not data.bgp_running:
        return [f"{data.device}: BGP is not running"]
    out = [
        f"{data.device}  AS{data.local_asn}  router-id {data.router_id}  "
        f"peers {data.established_peers}/{data.total_peers} established",
        f"  {'peer':<16}{'asn':<8}{'state':<13}{'pfx rcvd':<9}description",
    ]
    for n in data.neighbors:
        rcvd = "-" if n.prefixes_received is None else str(n.prefixes_received)
        out.append(f"  {str(n.peer_address):<16}{n.peer_asn:<8}{n.state:<13}{rcvd:<9}{n.description or ''}")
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


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``avi`` command."""
    args = _parser().parse_args(argv)
    settings = Settings()

    if args.command == "tools":
        for spec in TOOL_CATALOG.values():
            print(f"{spec.name.value:<14} read_only={spec.read_only}  {spec.description}")
        return 0

    if args.command == "show-run":
        store = EvidenceStore(settings.resolve(settings.evidence_db))
        try:
            print(json.dumps(store.run_records(args.run_id), indent=2))
        except KeyError:
            print(f"unknown run: {args.run_id}", file=sys.stderr)
            return 1
        return 0

    try:
        workflow = build_workflow(settings, with_model=args.command == "ask")
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 1

    if args.command == "ask":
        result = workflow.ask(args.request)
    else:
        result = workflow.observe(args.tool, args.device)

    print(_result_json(result) if args.json else render(result))
    return EXIT_CODES[result.status]


if __name__ == "__main__":
    sys.exit(main())
