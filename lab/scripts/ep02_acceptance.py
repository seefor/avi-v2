"""Run the Episode 02 live-lab gate and write a dated record of what happened.

Run on the lab host, from the repository, with the lab up and .env pointing at it:

    python lab/scripts/ep02_acceptance.py                      # or: --docker "sudo docker"

AVI itself stays read-only. This script also pauses and unpauses the lab's own
``clab-avi-*`` containers to create real failures, and always unpauses them at
the end. It never changes device configuration. Allow about 10 minutes.

The record (default ``.lab/ep02-acceptance-<time>.md``) holds the commit, the
versions, every command, its actual output, and its elapsed time. Read it before
sharing it.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from avi_core.collector.pyats import PyatsCollector
from avi_core.collector.pyats.collector import _default_loader
from avi_core.config import PROJECT_ROOT, Settings
from avi_core.evidence.store import EvidenceStore
from avi_core.inventory import load_inventory
from avi_core.orchestration.snapshot import SnapshotWorkflow
from avi_core.presentation.cli import render_snapshot
from avi_core.security.policy import ReadOnlyPolicy
from avi_core.wiring import build_redactor

DEVICES = ("leaf1", "leaf2", "spine1", "spine2")
VICTIM = "leaf2"
NO_ANSWER = {"timeout", "unreachable"}
# Allowance on top of one connect limit plus one command limit, for login and
# Unicon's own disconnect wait (10 s by default in unicon 26.11).
OVERHEAD_S = 30


class PauseAfterConnect:
    """A real pyATS device whose container is paused once connected, so the command itself hangs."""

    def __init__(self, device: Any, pause: Any) -> None:
        self._device, self._pause = device, pause

    def connect(self, **kwargs: Any) -> None:
        self._device.connect(**kwargs)
        self._pause()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._device, name)


class Gate:
    """Runs steps, keeps their output, and collects PASS/FAIL checks."""

    def __init__(self, docker: str, workdir: Path) -> None:
        self.docker = shlex.split(docker)
        self.db = workdir / "ep02-acceptance.db"
        self.db.unlink(missing_ok=True)
        self.lines: list[str] = []
        self.checks: list[tuple[str, bool, str]] = []

    def check(self, name: str, passed: bool, actual: object) -> None:
        self.checks.append((name, bool(passed), str(actual)))
        print(f"{'PASS' if passed else 'FAIL'}  {name}: {actual}", flush=True)

    def section(self, title: str) -> None:
        print(f"\n== {title}", flush=True)
        self.lines += ["", f"## {title}", ""]

    def show(self, command: str, code: object, seconds: float, output: str) -> None:
        self.lines += ["```text", f"$ {command}", output.rstrip(), f"[exit {code}, {seconds:.1f}s]", "```", ""]

    def run(self, argv: list[str], shown: str | None = None, **env: str) -> tuple[int, str, float]:
        started = time.monotonic()
        done = subprocess.run(  # noqa: S603 - fixed commands
            argv, cwd=PROJECT_ROOT, env={**os.environ, "AVI_EVIDENCE_DB": str(self.db), **env},
            capture_output=True, text=True, check=False,
        )
        seconds = time.monotonic() - started
        prefix = "".join(f"{key}={value} " for key, value in env.items())
        output = done.stdout + (f"\n[stderr]\n{done.stderr}" if done.stderr.strip() else "")
        self.show(prefix + (shown or shlex.join(argv)), done.returncode, seconds, output)
        return done.returncode, done.stdout, seconds

    def avi(self, *args: str, **env: str) -> tuple[int, str, float]:
        return self.run([sys.executable, "-m", "avi_core.presentation.cli", *args], "avi " + shlex.join(args), **env)

    def containers(self, action: str, *devices: str) -> None:
        names = [f"clab-avi-{device}" for device in devices]
        subprocess.run([*self.docker, action, *names], check=True, capture_output=True)  # noqa: S603

    def snapshot(self, tool: str = "bgp_summary", **env: str) -> tuple[int, dict[str, Any], float]:
        """Collect from every device, then show the same run as text for the record."""
        code, out, seconds = self.avi("--json", "snapshot", "--tool", tool, "--all", **env)
        document = json.loads(out) if out.strip().startswith("{") else {}
        if "devices" in document:
            self.avi("show-snapshot", document["run_id"])
        return code, document, seconds

    def durations(self, run_id: str) -> dict[str, float]:
        """Seconds per device, from the evidence itself (attempted_at to recorded_at)."""
        with EvidenceStore(self.db) as store:
            observations = store.verified_observations(run_id)
        return {
            o.device: round((o.recorded_at - o.attempted_at).total_seconds(), 1) for o in observations
        }


def outcomes(document: dict[str, Any]) -> dict[str, str]:
    return {d["device"]: d["outcome"] for d in document.get("devices", [])}


def established(document: dict[str, Any]) -> int:
    return sum(d["data"]["established_peers"] for d in document.get("devices", []) if d.get("data"))


def healthy(gate: Gate) -> None:
    gate.section("1. Every device answers")
    code, doc, _ = gate.snapshot()
    kinds = {d["evidence_kind"] for d in doc.get("devices", [])}
    gate.check("BGP snapshot is complete, exit 0", code == 0 and doc["status"] == "complete", (code, outcomes(doc)))
    gate.check("evidence is live", kinds == {"live"}, kinds)
    gate.check("8 of 8 peers established", established(doc) == 8, established(doc))
    gate.check("no impossible timestamps", all(d["freshness"] == "fresh" for d in doc["devices"]),
               {d["device"]: d["freshness"] for d in doc["devices"]})
    gate.check("seconds per healthy device recorded", True, gate.durations(doc["run_id"]))
    code, doc, _ = gate.snapshot("device_facts")
    gate.check("device_facts is complete, exit 0", code == 0 and doc["status"] == "complete", (code, outcomes(doc)))


def rejected(gate: Gate) -> None:
    gate.section("2. One unknown device: nothing is contacted")
    code, out, _ = gate.avi("--json", "snapshot", "--tool", "bgp_summary", "--devices", "leaf1,leaf9")
    run_id = json.loads(out)["run_id"]
    with EvidenceStore(gate.db) as store:
        stored = store.verified_observations(run_id)
    gate.check("rejected, exit 2, no observations", code == 2 and stored == [], (code, len(stored)))


def partial(  # noqa: PLR0913, PLR0917 - one call shape, used twice
    gate: Gate, name: str, code: int, doc: dict[str, Any], allowed: set[str], limit: int
) -> None:
    """The checks every one-device-down run has to pass."""
    found = outcomes(doc)
    others = [d for d in DEVICES if d != VICTIM]
    gate.check(f"{name}: partial, exit 8, never complete", code == 8 and doc["status"] == "partial",
               (code, doc.get("status")))
    gate.check(f"{name}: {VICTIM} outcome is one of {sorted(allowed)}", found.get(VICTIM) in allowed, found)
    with EvidenceStore(gate.db) as store:
        kept = sorted(o.device for o in store.verified_observations(doc["run_id"]) if o.status == "ok")
    gate.check(f"{name}: the other devices' evidence is stored and verified", kept == others, kept)
    seconds = gate.durations(doc["run_id"])
    bound = 2 * limit + OVERHEAD_S
    gate.check(f"{name}: {VICTIM} took at most {bound}s", seconds[VICTIM] <= bound, seconds)


def silent_device(gate: Gate) -> None:
    for limit in (5, 15):
        gate.section(f"3. {VICTIM} stops answering before AVI connects (limit {limit}s)")
        gate.containers("pause", VICTIM)
        try:
            code, doc, _ = gate.snapshot(AVI_COLLECTOR_TIMEOUT_S=str(limit))
        finally:
            gate.containers("unpause", VICTIM)
        partial(gate, f"connect, {limit}s", code, doc, NO_ANSWER, limit)
        recover(gate)


def hang_during_command(gate: Gate, limit: int = 5) -> None:
    gate.section(f"4. {VICTIM} hangs after login, while the command runs (limit {limit}s)")
    settings = Settings()
    inventory = load_inventory(settings.resolve(settings.inventory_path))

    def loader(testbed: dict[str, Any]) -> Any:
        loaded = _default_loader(testbed)
        name = next(iter(testbed["devices"]))
        if name != VICTIM:
            return loaded
        device = PauseAfterConnect(loaded.devices[name], lambda: gate.containers("pause", VICTIM))
        return SimpleNamespace(devices={name: device})

    assert settings.device_username and settings.device_password
    collector = PyatsCollector(inventory, settings.device_username, settings.device_password, limit, loader,
                               session_log_dir=settings.resolve(settings.session_log_dir))
    started = time.monotonic()
    try:
        with EvidenceStore(gate.db, redactor=build_redactor(settings)) as store:
            workflow = SnapshotWorkflow(ReadOnlyPolicy(inventory), collector, store, max_devices=8, max_age_s=300)
            snapshot = workflow.collect("bgp_summary", None).snapshot
    finally:
        gate.containers("unpause", VICTIM)
    assert snapshot is not None
    gate.show("(in-process snapshot; leaf2 paused right after login)", "n/a", time.monotonic() - started,
              render_snapshot(snapshot))
    code, _, _ = gate.avi("show-snapshot", snapshot.run_id)
    partial(gate, f"command, {limit}s", code, snapshot.model_dump(mode="json"), {"timeout"}, limit)
    recover(gate)


def nothing_answers(gate: Gate, limit: int = 5) -> None:
    gate.section(f"5. No device answers (limit {limit}s)")
    gate.containers("pause", *DEVICES)
    try:
        code, doc, seconds = gate.snapshot(AVI_COLLECTOR_TIMEOUT_S=str(limit))
    finally:
        gate.containers("unpause", *DEVICES)
    gate.check("failed, exit 4, never complete", code == 4 and doc["status"] == "failed", (code, outcomes(doc)))
    gate.check("whole run stays bounded", seconds <= len(DEVICES) * (2 * limit + OVERHEAD_S), f"{seconds:.1f}s")
    recover(gate)


def recover(gate: Gate, limit_s: int = 240) -> None:
    """Wait until BGP is back, so each step starts from the same healthy lab."""
    started = time.monotonic()
    while time.monotonic() - started < limit_s:
        code, doc, _ = quiet_snapshot(gate)
        if code == 0 and established(doc) == 8:
            gate.check("lab recovered: complete again, 8 of 8 peers", True, f"{time.monotonic() - started:.0f}s")
            return
        time.sleep(5)
    gate.check("lab recovered: complete again, 8 of 8 peers", False, f"not within {limit_s}s")


def quiet_snapshot(gate: Gate) -> tuple[int, dict[str, Any], float]:
    """A snapshot that isn't copied into the record."""
    kept = list(gate.lines)
    code, out, seconds = gate.avi("--json", "snapshot", "--tool", "bgp_summary", "--all")
    gate.lines = kept
    return code, json.loads(out) if out.strip().startswith("{") else {}, seconds


def lab_tests(gate: Gate) -> None:
    gate.section("6. Test suites")
    for name, env in (("offline suite", {}), ("lab suite", {"AVI_LAB": "1"})):
        argv = ["-m", "pytest", "-q", *(["-m", "lab", "-s"] if env else [])]
        code, out, _ = gate.run([sys.executable, *argv], "python " + shlex.join(argv), **env)
        gate.check(name, code == 0, out.strip().splitlines()[-1] if out.strip() else "no output")


def environment(gate: Gate) -> list[str]:
    def ask(*argv: str) -> str:
        try:
            done = subprocess.run(argv, cwd=PROJECT_ROOT, capture_output=True, text=True, check=False)  # noqa: S603
        except OSError as exc:
            return f"unavailable ({type(exc).__name__})"
        return done.stdout.strip() or "unavailable"

    def package(name: str) -> str:
        try:
            return version(name)
        except PackageNotFoundError:
            return "not installed"

    image = ask(*gate.docker, "inspect", "--format", "{{.Config.Image}} {{.Image}}", "clab-avi-leaf1")
    dirty = ask("git", "status", "--porcelain")
    return [
        f"- Commit: `{ask('git', 'rev-parse', 'HEAD')}`"
        + ("" if dirty == "unavailable" else " **with uncommitted changes**"),
        f"- Started: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"- Host: {platform.system()} {platform.release()} {platform.machine()}, Python {platform.python_version()}",
        f"- pyats {package('pyats')}, unicon {package('unicon')}",
        f"- Docker {ask(*gate.docker, 'version', '--format', '{{.Server.Version}}')}, cEOS image `{image}`",
        f"- Default limit: AVI_COLLECTOR_TIMEOUT_S={Settings().collector_timeout_s}",
    ]


def main() -> int:
    """Run every step, write the record, and return 0 only if every check passed."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--docker", default="docker", help='how to call docker, for example "sudo docker"')
    parser.add_argument("--out", type=Path, help="where to write the record")
    args = parser.parse_args()
    settings = Settings()
    if settings.collector_backend != "pyats":
        print("AVI_COLLECTOR_BACKEND must be pyats: this gate never uses fixtures", file=sys.stderr)
        return 1

    workdir = PROJECT_ROOT / ".lab"
    workdir.mkdir(exist_ok=True)
    gate = Gate(args.docker, workdir)
    out = args.out or workdir / f"ep02-acceptance-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.md"
    header = environment(gate)
    try:
        for step in (healthy, rejected, silent_device, hang_during_command, nothing_answers, lab_tests):
            try:
                step(gate)
            except Exception as exc:  # noqa: BLE001 - record it and carry on with the other steps
                gate.check(f"{step.__name__} ran to the end", False, f"{type(exc).__name__}: {exc}")
    finally:
        passed = sum(1 for _, ok, _ in gate.checks if ok)
        table = [f"| {name} | {'PASS' if ok else '**FAIL**'} | {actual.replace('|', '/')} |"
                 for name, ok, actual in gate.checks]
        text = "\n".join([
            "# Episode 02 live-lab record", "", *header, "",
            f"**{passed} of {len(gate.checks)} checks passed.**", "",
            "| Check | Result | Actual |", "|---|---|---|", *table, *gate.lines,
        ])
        out.write_text(build_redactor(settings).text(text) + "\n", encoding="utf-8")
        print(f"\n{passed} of {len(gate.checks)} checks passed. Record: {out}")
    return 0 if passed == len(gate.checks) else 2


if __name__ == "__main__":
    sys.exit(main())
