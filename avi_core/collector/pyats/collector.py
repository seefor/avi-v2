"""Live read-only Collector using pyATS topology + Unicon's ``eos`` plugin.

Read-only controls, in depth:

1. Only ``AuthorizedToolCall`` is accepted, and tools map to fixed ``show ... | json``
   commands (``avi_core.collector.eos.EOS_COMMANDS``).
2. Unicon is told to run **no** config-mode commands on connect
   (``init_config_commands=[]``). By default Unicon may enter config mode to set
   terminal options, which a read-only collector must not do.
3. The lab account ``avi-ro`` has the custom EOS role ``avi-readonly``, which
   permits only the commands in ``EOS_COMMANDS`` plus terminal settings, so the
   device itself refuses anything else even if (1) and (2) were bypassed. (The
   built-in ``network-operator`` role would not: it permits ``configure``.)

The testbed is built in memory from the inventory plus env credentials; no
credentials file is written to disk.

Unicon writes one session log per connection and creates it world-readable
(0666, whatever the umask; observed with unicon 26.11). By default it goes to
``/tmp``. The collector sends it to ``session_log_dir`` instead, a directory it
keeps at 0700, and narrows each file to 0600. The logs hold device output, not
credentials. Nothing deletes them: retention is the operator's job
(docs/LAB_SETUP.md).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from avi_core.collector.eos import EOS_COMMANDS, decode_json, normalize
from avi_core.contracts.observation import CollectedData, CollectionError, CollectionErrorKind
from avi_core.inventory import Device, Inventory
from avi_core.security.policy import AuthorizedToolCall
from avi_core.security.redaction import Redactor

TestbedLoader = Callable[[dict[str, Any]], Any]

READ_ONLY_EXEC_COMMANDS = ["terminal length 0", "terminal width 32767"]


def _restrict(logfile: Path) -> None:
    """Narrow Unicon's 0666 log file to 0600 (the 0700 directory is the main control)."""
    if logfile.exists():
        os.chmod(logfile, 0o600)


def _default_loader(testbed: dict[str, Any]) -> Any:
    from pyats.topology import loader  # imported lazily: the `lab` extra is optional

    return loader.load(testbed)


def _classify(exc: BaseException) -> CollectionErrorKind:
    """Map a device-library exception to an error kind.

    Unicon wraps a command timeout in ``SubCommandFailure``, so when the outer
    exception says nothing specific, its explicit causes are checked too.
    """
    current: BaseException | None = exc
    while current is not None:
        kind = _classify_one(current)
        if kind != "unexpected":
            return kind
        current = current.__cause__
    return "unexpected"


def _classify_one(exc: BaseException) -> CollectionErrorKind:
    """Classify by class name: Unicon/pyATS exception classes vary between versions."""
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return "timeout"
    if "credential" in name or "auth" in name or "permission" in name:
        return "auth"
    if "connection" in name or "unreachable" in name or isinstance(exc, OSError):
        return "unreachable"
    return "unexpected"


class PyatsCollector:
    """Collect EOS state over SSH via Unicon."""

    source = "pyats-unicon"

    def __init__(  # noqa: PLR0913 - injected dependencies, keyword-only where optional
        self,
        inventory: Inventory,
        username: str,
        password: SecretStr,
        timeout_s: int,
        testbed_loader: TestbedLoader | None = None,
        *,
        session_log_dir: Path,
    ) -> None:
        self._inventory = inventory
        self._username = username
        self._password = password
        self._timeout_s = timeout_s
        self._load = testbed_loader or _default_loader
        self._session_log_dir = session_log_dir

    def collect(self, call: AuthorizedToolCall) -> CollectedData:
        """Run the tool's fixed command on the device and normalize the JSON result."""
        inventory_device = self._inventory.get(call.device)
        if inventory_device is None:  # policy already checked; re-check at the device boundary
            raise CollectionError("unexpected", call.device, call.tool.value, "device not in inventory")
        command = EOS_COMMANDS[call.tool]
        text = self._execute(inventory_device, command, call)
        collected_at = datetime.now(UTC)
        doc = decode_json(call.device, call.tool, text)
        return CollectedData(
            device=call.device,
            tool=call.tool,
            source=self.source,
            collected_at=collected_at,
            data=normalize(call.device, call.tool, doc),
            raw=doc,
            command=command,
        )

    def _execute(self, inventory_device: Device, command: str, call: AuthorizedToolCall) -> str:
        pyats_device = None
        logfile: Path | None = None
        try:
            # Loading is inside the try: the testbed dict holds the password, so any
            # loader error must go through redaction like every other failure.
            testbed = self._load(self._testbed(inventory_device))
            pyats_device = testbed.devices[inventory_device.name]
            logfile = self._new_session_log(inventory_device.name)
            pyats_device.connect(
                logfile=str(logfile),
                via="cli",
                log_stdout=False,
                learn_hostname=False,
                connection_timeout=self._timeout_s,
                init_exec_commands=READ_ONLY_EXEC_COMMANDS,
                init_config_commands=[],  # never enter config mode
            )
            return str(pyats_device.execute(command, timeout=self._timeout_s))
        except Exception as exc:  # noqa: BLE001 - every failure becomes typed evidence
            raise CollectionError(
                _classify(exc), call.device, call.tool.value, self._redact(f"{type(exc).__name__}: {exc}")
            ) from None
        finally:
            self._disconnect(pyats_device)
            if logfile is not None:  # also after a failed connect: Unicon has already created it
                _restrict(logfile)

    def _new_session_log(self, device: str) -> Path:
        """Path for this connection's Unicon log, inside a private (0700) directory."""
        self._session_log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self._session_log_dir, 0o700)  # mkdir's mode is masked, and the dir may pre-exist
        return self._session_log_dir / f"{device}-{datetime.now(UTC):%Y%m%dT%H%M%S%f}.log"

    @staticmethod
    def _disconnect(pyats_device: Any) -> None:
        """Close the session without letting a disconnect failure mask the real outcome."""
        if pyats_device is None or not getattr(pyats_device, "connected", False):
            return
        try:
            pyats_device.disconnect()
        except Exception as exc:  # noqa: BLE001 - a failed disconnect mustn't replace the result
            print(f"avi: warning: disconnect failed: {type(exc).__name__}", file=sys.stderr)

    def _testbed(self, inventory_device: Device) -> dict[str, Any]:
        return {
            "testbed": {"name": "avi-lab"},
            "devices": {
                inventory_device.name: {
                    "os": "eos",
                    "type": "router",
                    "credentials": {
                        "default": {
                            "username": self._username,
                            "password": self._password.get_secret_value(),
                        }
                    },
                    "connections": {
                        "cli": {
                            "protocol": "ssh",
                            "ip": str(inventory_device.host),
                            "port": inventory_device.port,
                        }
                    },
                }
            },
        }

    def _redact(self, message: str) -> str:
        """Remove the password, including the escaped forms repr() and JSON produce."""
        return Redactor([self._password.get_secret_value()]).text(message)
