"""Capture sanitized EOS output from the live lab into fixtures/eos/captured/.

Run at the live-lab gate (docs/LIVE_LAB_ACCEPTANCE.md, step 9):

    python lab/scripts/capture_fixtures.py

Uses the same read-only PyatsCollector and avi-ro account as AVI itself, so it
can only run the catalogued show commands. Review every file before committing.
"""

from __future__ import annotations

import json
import sys

from avi_core.collector.capture import to_fixture
from avi_core.collector.eos import EOS_COMMANDS
from avi_core.collector.pyats import PyatsCollector
from avi_core.config import PROJECT_ROOT, Settings
from avi_core.contracts.observation import CollectionError
from avi_core.contracts.tools import ToolName
from avi_core.inventory import load_inventory
from avi_core.security.policy import ReadOnlyPolicy
from avi_core.wiring import build_redactor


def main() -> int:
    """Collect every tool from every inventory device and write captured fixtures."""
    settings = Settings()
    if not settings.device_username or settings.device_password is None:
        print("set AVI_DEVICE_USERNAME / AVI_DEVICE_PASSWORD (see .env.example)", file=sys.stderr)
        return 1
    inventory = load_inventory(settings.resolve(settings.inventory_path))
    policy = ReadOnlyPolicy(inventory)
    collector = PyatsCollector(
        inventory, settings.device_username, settings.device_password, settings.collector_timeout_s,
        session_log_dir=settings.resolve(settings.session_log_dir),
    )
    out_dir = PROJECT_ROOT / "fixtures" / "eos" / "captured"
    failures = 0
    redactor = build_redactor(settings)
    for device in inventory.names():
        facts_call = policy.evaluate(ToolName.DEVICE_FACTS.value, device)[1]
        if facts_call is None:
            print(f"FAIL {device}: policy denied device_facts", file=sys.stderr)
            failures += 1
            continue
        try:
            facts = collector.collect(facts_call).data
            eos_version = getattr(facts, "software_version", "unknown")
        except CollectionError as exc:
            print(f"FAIL {device}: {exc}", file=sys.stderr)
            failures += 1
            continue
        for tool in ToolName:
            _, call = policy.evaluate(tool.value, device)
            if call is None:
                print(f"FAIL {device}/{tool.value}: policy denied", file=sys.stderr)
                failures += 1
                continue
            try:
                collected = collector.collect(call)
            except CollectionError as exc:
                print(f"FAIL {device}/{tool.value}: {exc}", file=sys.stderr)
                failures += 1
                continue
            path = out_dir / device / f"{tool.value}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            fixture = to_fixture(collected, eos_version, EOS_COMMANDS[tool], redactor)
            path.write_text(json.dumps(fixture, indent=2) + "\n")
            print(f"ok   {path.relative_to(PROJECT_ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
