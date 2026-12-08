"""Device facts contract."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DeviceFacts(BaseModel):
    """Hardware and software facts for one device. ``model`` is the hardware model, not an AI model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str
    model: str
    software_version: str
    serial_number: str | None = None
    system_mac: str | None = None
    uptime_seconds: float | None = Field(default=None, ge=0)
