"""Static lab inventory.

Episode 01 stand-in for the NAF Intent block's inventory responsibility. Episode 03
replaces this source with OpsMill Infrahub. The inventory never contains
credentials; it is safe to commit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress

DEVICE_NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}$"


class Device(BaseModel):
    """One lab device AVI may observe: name, management address, platform, role."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=DEVICE_NAME_PATTERN)
    host: IPvAnyAddress
    port: int = Field(default=22, ge=1, le=65535)
    platform: Literal["eos"]
    role: str


class Inventory(BaseModel):
    """The set of devices AVI is allowed to reach. Not in here means not reachable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    devices: dict[str, Device]

    def names(self) -> list[str]:
        """Sorted device names. This is all the model is told about the network."""
        return sorted(self.devices)

    def get(self, name: str) -> Device | None:
        """Exact-match lookup; returns None for anything not in the inventory."""
        return self.devices.get(name)


def load_inventory(path: Path) -> Inventory:
    """Load and validate an inventory YAML file. Raises ValueError with the path on any problem."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict) or not isinstance(raw.get("devices") or {}, dict):
        raise ValueError(f"Inventory {path}: expected a mapping with a 'devices' mapping")
    devices: dict[str, Device] = {}
    for name, attrs in (raw.get("devices") or {}).items():
        if not isinstance(attrs, dict) or "name" in attrs:
            raise ValueError(f"Inventory {path}: device {name!r} must be a mapping without a 'name' key")
        devices[str(name)] = Device(name=str(name), **attrs)
    if not devices:
        raise ValueError(f"Inventory {path} defines no devices")
    return Inventory(devices=devices)
