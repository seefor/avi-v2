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
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=DEVICE_NAME_PATTERN)
    host: IPvAnyAddress
    port: int = Field(default=22, ge=1, le=65535)
    platform: Literal["eos"]
    role: str


class Inventory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    devices: dict[str, Device]

    def names(self) -> list[str]:
        return sorted(self.devices)

    def get(self, name: str) -> Device | None:
        return self.devices.get(name)


def load_inventory(path: Path) -> Inventory:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    devices = {
        name: Device(name=name, **attrs) for name, attrs in (raw.get("devices") or {}).items()
    }
    if not devices:
        raise ValueError(f"Inventory {path} defines no devices")
    return Inventory(devices=devices)
