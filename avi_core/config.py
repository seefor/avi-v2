"""Typed runtime configuration.

Values come from environment variables prefixed ``AVI_`` or from a ``.env`` file in
the repository root or the working directory. Device credentials are held as ``SecretStr`` and are only ever handed to the
Collector; nothing in this module passes them to a model.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """All runtime settings. ``model`` is the LLM name passed to Ollama."""

    model_config = SettingsConfigDict(
        env_prefix="AVI_",
        # The repository's .env first, then one in the working directory, which wins.
        env_file=(PROJECT_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    inventory_path: Path = Path("lab/inventory.yaml")
    evidence_db: Path = Path(".avi/evidence.db")
    # Unicon session logs (device output, no credentials). Created 0700; files 0600.
    session_log_dir: Path = Path(".avi/session-logs")
    fixtures_dir: Path = Path("fixtures/eos/synthetic")

    collector_backend: Literal["pyats", "fixture"] = "pyats"
    # Applied separately to connecting and to running the command, per device.
    collector_timeout_s: int = Field(default=15, ge=1, le=120)
    max_devices_per_run: int = Field(default=8, ge=1, le=64)
    # Older than this is "stale". Age is computed when evidence is read.
    max_age_s: int = Field(default=300, ge=1)
    device_username: str | None = None
    device_password: SecretStr | None = None

    ollama_url: str = "http://localhost:11434"
    model: str = "llama3.2:3b"
    model_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    model_timeout_s: float = Field(default=60.0, gt=0, le=600)

    def resolve(self, path: Path) -> Path:
        """Resolve a configured path against the project root, not the CWD."""
        return path if path.is_absolute() else PROJECT_ROOT / path
