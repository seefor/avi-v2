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

from pydantic import ValidationError

from avi_core.config import Settings
from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.tools import TOOL_CATALOG
from avi_core.evidence.store import EvidenceStore, IntegrityError
from avi_core.orchestration.workflow import RunResult, RunStatus
from avi_core.security.redaction import Redactor
from avi_core.wiring import ConfigError, build_redactor, build_workflow

EXIT_CODES: dict[RunStatus, int] = {
    "observed": 0,
    "refused_state_change": 2,
    "needs_clarification": 2,
    "unsupported": 2,
    "rejected": 2,
    "planning_error": 3,
    "model_unavailable": 3,
    "collection_error": 4,
    "evidence_unavailable": 6,
}
EXIT_CONFIG_ERROR = 1
EXIT_INTEGRITY_ERROR = 5
EXIT_INTERNAL_ERROR = 7

# C0/C1 control characters, except tab. Model- and device-controlled text is
# printed to a terminal, so escape sequences in it must not reach the TTY.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _safe(value: object) -> str:
    """Render untrusted text for a terminal."""
    return _CONTROL_CHARS.sub("?", str(value))


def render(result: RunResult) -> str:
    """Human-readable result. Labels fixture data so it can't pass as live."""
    lines = [
        f"run:      {result.run_id or '(not recorded)'}",
        f"status:   {result.status}  (decided by: {result.decided_by})",
    ]
    if result.proposal is not None:
        proposal = result.proposal
        if proposal.request_class == "read_only":
            lines.append(
                f"model:    classified read_only, proposed tool={_safe(proposal.tool)} "
                f"device={_safe(proposal.device)}"
            )
        else:
            lines.append(f"model:    classified {proposal.request_class}")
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
    if collected.is_fixture:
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


def _result_json(result: RunResult, redactor: Redactor) -> str:
    return json.dumps(redactor.data(result.to_dict()), indent=2)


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
    print(_result_json(result, build_redactor(settings)) if args.json else render(result))
    return EXIT_CODES[result.status]


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0911 - one return per mapped exit code
    """Entry point for the ``avi`` command."""
    args = _parser().parse_args(argv)

    if args.command == "tools":
        for spec in TOOL_CATALOG.values():
            print(f"{spec.name.value:<14} read_only={spec.read_only}  {spec.description}")
        return 0

    try:
        settings = Settings()
        try:
            store = EvidenceStore(settings.resolve(settings.evidence_db), redactor=build_redactor(settings))
        except (sqlite3.Error, OSError) as exc:
            print(f"evidence store unavailable, nothing was run: {exc}", file=sys.stderr)
            return EXIT_CODES["evidence_unavailable"]
        with store:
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
    except Exception as exc:  # noqa: BLE001 - last resort: never print an unredacted traceback
        redactor = build_redactor(settings) if "settings" in locals() else Redactor()
        print(f"internal error: {redactor.text(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":
    sys.exit(main())
