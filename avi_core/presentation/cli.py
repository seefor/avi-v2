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
from datetime import UTC, datetime

from pydantic import ValidationError

from avi_core.config import Settings
from avi_core.contracts.bgp import BgpSummary
from avi_core.contracts.facts import DeviceFacts
from avi_core.contracts.state import DeviceResult, NetworkSnapshot
from avi_core.contracts.tools import TOOL_CATALOG
from avi_core.evidence.integrity import IntegrityError
from avi_core.evidence.store import EvidenceStore
from avi_core.observability.state import AsOfNotAllowedError, NotASnapshotError, load_snapshot
from avi_core.orchestration.workflow import RunResult, RunStatus
from avi_core.security.redaction import Redactor
from avi_core.wiring import ConfigError, build_redactor, build_snapshot_workflow, build_workflow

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
EXIT_INTERRUPTED = 130  # the shell convention for Ctrl-C
EXIT_NEEDS_ATTENTION = 8  # a snapshot with failed, stale, or questionable results

# C0/C1 control characters, except tab and newline (``_safe`` handles newlines). Model- and device-controlled text is
# printed to a terminal, so escape sequences in it must not reach the TTY.
# Also Unicode line separators and direction overrides, and lone surrogates, which
# can't be written to a UTF-8 terminal at all.
_CONTROL_CHARS = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)


def _safe(value: object) -> str:
    """Render untrusted text on one terminal line, so it can't forge another."""
    return _CONTROL_CHARS.sub("?", str(value).replace("\n", " "))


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
        f"{data.device}  AS{data.local_asn}  router-id {_safe(data.router_id)}  "
        f"peers {data.established_peers}/{data.total_peers} established",
        f"  {'peer':<16}{'asn':<8}{'state':<13}{'pfx rcvd':<9}description",
    ]
    for neighbor in data.neighbors:
        received = "-" if neighbor.prefixes_received is None else str(neighbor.prefixes_received)
        out.append(
            f"  {_safe(neighbor.peer_address):<16}{neighbor.peer_asn:<8}{neighbor.state:<13}"
            f"{received:<9}{_safe(neighbor.description or '')}"
        )
    return out


def render_snapshot(snapshot: NetworkSnapshot) -> str:
    """Human-readable snapshot. Coverage and age come before any network state."""
    kinds = sorted({d.evidence_kind for d in snapshot.devices if d.evidence_kind})
    lines = [
        f"run:      {snapshot.run_id}",
        f"status:   {snapshot.status}",
        f"tool:     {snapshot.tool.value}",
        f"coverage: {snapshot.answered} of {snapshot.requested} devices answered; "
        f"{snapshot.usable} usable (valid and at most {snapshot.max_age_seconds}s old)",
        f"as of:    {snapshot.as_of.isoformat()}",
        f"evidence: {', '.join(kinds) or 'none'}",
    ]
    if kinds and "live" not in kinds:
        lines.append("          ⚠ recorded fixture data, NOT live device observations")
    lines += [f"finding:  {_safe(finding)}" for finding in snapshot.findings]
    lines += ["", f"  {'device':<10}{'outcome':<19}{'freshness':<14}{'age':<12}{'evidence':<18}data"]
    lines += [line for device in snapshot.devices for line in _render_device(device)]
    if snapshot.status == "invalid":
        lines += ["", "Totals withheld: this run's evidence can't be trusted."]
    elif snapshot.tool.value == "bgp_summary":
        usable = [d.data for d in snapshot.devices if d.usable and isinstance(d.data, BgpSummary)]
        lines += ["", f"BGP peers established: {sum(d.established_peers for d in usable)}"
                      f"/{sum(d.total_peers for d in usable)} "
                      f"on {len(usable)} of {snapshot.requested} devices"]
    return "\n".join(lines)


def _age(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.0f}s"


def _render_device(result: DeviceResult) -> list[str]:
    if isinstance(result.data, BgpSummary):
        summary = (f"{result.data.established_peers}/{result.data.total_peers} peers established"
                   if result.data.bgp_running else "BGP is not running")
    elif isinstance(result.data, DeviceFacts):
        summary = f"{_safe(result.data.model)} EOS {_safe(result.data.software_version)}"
    else:
        summary = _safe(result.detail or "-")
    lines = [f"  {_safe(result.device):<10}{result.outcome:<19}{result.freshness or '-':<14}"
             f"{_age(result.age_seconds):<12}{result.evidence_id or '-':<18}{summary}"]
    if result.last_known is not None:
        known = result.last_known
        lines.append(f"  {'':<10}last known, NOT from this run: {known.evidence_id}, "
                     f"{known.freshness}, {_age(known.age_seconds)} old")
    if result.last_known_problem is not None:
        lines.append(f"  {'':<10}last known result can't be trusted: {_safe(result.last_known_problem)}")
    return lines


def _snapshot_exit_code(snapshot: NetworkSnapshot) -> int:
    if snapshot.status == "invalid":
        return EXIT_INTEGRITY_ERROR
    if snapshot.status == "failed":
        return EXIT_CODES["collection_error"]
    return 0 if snapshot.clean else EXIT_NEEDS_ATTENTION


def _result_json(result: RunResult, redactor: Redactor) -> str:
    return json.dumps(redactor.data(result.to_dict()), indent=2)


def _moment(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {value!r}") from exc
    if moment.tzinfo is None:
        raise argparse.ArgumentTypeError("the time needs a timezone, for example 2026-12-06T00:10:00+00:00")
    return moment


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

    snapshot = sub.add_parser("snapshot", help="run one tool on several devices, one at a time (no model)")
    snapshot.add_argument("--tool", required=True)
    scope = snapshot.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all", action="store_true", help="every inventory device")
    scope.add_argument("--devices", help="comma-separated device names")

    show_snapshot = sub.add_parser("show-snapshot", help="rebuild a snapshot from its stored evidence")
    show_snapshot.add_argument("run_id")
    for command in (snapshot, show_snapshot):
        command.add_argument("--as-of", type=_moment, metavar="TIME",
                             help="judge age at this time (ISO 8601 with timezone); recorded evidence only")

    sub.add_parser("tools", help="list approved tools")
    return parser


def _run_note(exc: BaseException) -> str:
    """The run ID that a workflow attached to an exception, if any."""
    return "".join(f" ({_safe(note)})" for note in getattr(exc, "__notes__", ()))


def _show_run(store: EvidenceStore, run_id: str) -> int:
    try:
        print(json.dumps(store.run_records(run_id), indent=2))
    except KeyError:
        print(f"unknown run: {_safe(run_id)}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    return 0


def _print_snapshot(snapshot: NetworkSnapshot, args: argparse.Namespace, settings: Settings) -> int:
    if args.json:
        print(json.dumps(build_redactor(settings).values(snapshot.model_dump(mode="json")), indent=2))
    else:
        print(render_snapshot(snapshot))
    return _snapshot_exit_code(snapshot)


def _snapshot(args: argparse.Namespace, settings: Settings, store: EvidenceStore) -> int:
    workflow = build_snapshot_workflow(settings, store, lambda text: print(text, file=sys.stderr))
    devices = None if args.all else [name.strip() for name in args.devices.split(",") if name.strip()]
    run = workflow.collect(args.tool, devices, args.as_of)
    if run.snapshot is not None:
        return _print_snapshot(run.snapshot, args, settings)
    if args.json:
        print(json.dumps({"run_id": run.run_id, "status": run.status, "message": run.message}, indent=2))
    else:
        print(f"run:      {run.run_id or '(not recorded)'}\nstatus:   {run.status}\nresult:   {_safe(run.message)}")
    return EXIT_CODES[run.status]


def _show_snapshot(args: argparse.Namespace, settings: Settings, store: EvidenceStore) -> int:
    try:
        snapshot = load_snapshot(
            store, args.run_id, now=datetime.now(UTC), max_age_s=settings.max_age_s, as_of=args.as_of
        )
    except KeyError:
        print(f"unknown run: {_safe(args.run_id)}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    except NotASnapshotError as exc:
        print(_safe(exc), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    return _print_snapshot(snapshot, args, settings)


def _run(args: argparse.Namespace, settings: Settings, store: EvidenceStore) -> int:
    if args.command == "show-run":
        return _show_run(store, args.run_id)
    if args.command == "snapshot":
        return _snapshot(args, settings, store)
    if args.command == "show-snapshot":
        return _show_snapshot(args, settings, store)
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
            print(f"evidence store unavailable, nothing was run: {_safe(exc)}", file=sys.stderr)
            return EXIT_CODES["evidence_unavailable"]
        with store:
            return _run(args, settings, store)
    except (ConfigError, ValidationError, AsOfNotAllowedError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    except IntegrityError as exc:
        print(f"EVIDENCE INTEGRITY ERROR: {_safe(exc)}", file=sys.stderr)
        return EXIT_INTEGRITY_ERROR
    except sqlite3.Error as exc:
        print(f"evidence store error: {_safe(exc)}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    except KeyboardInterrupt as exc:
        print(f"interrupted: results recorded so far are kept{_run_note(exc)}", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:  # noqa: BLE001 - last resort: never print an unredacted traceback
        redactor = build_redactor(settings) if "settings" in locals() else Redactor()
        print(f"internal error: {_safe(redactor.text(f'{type(exc).__name__}: {exc}'))}{_run_note(exc)}", file=sys.stderr)
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":
    sys.exit(main())
