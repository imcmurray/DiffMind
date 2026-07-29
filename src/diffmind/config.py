"""DiffMind settings and config file helpers."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_API_BASE = "https://api.x.ai/v1"
DEFAULT_API_MODEL = "grok-4.5"
DEFAULT_SESSION_MODEL = "session-grok"


class DiffmindSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DIFFMIND_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    home: Path = Field(default_factory=lambda: Path.home() / ".diffmind")
    provider: str | None = None  # session | api
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    session_timeout_s: int = 600
    max_pages: int = 100
    max_file_mb: float = 50.0
    max_sections: int = 200
    max_section_chars: int = 6000
    max_section_body_chars: int = 6000
    max_llm_calls_per_run: int = 80
    identity_warn_threshold: float = 0.45
    align_min_score: float = 0.55
    log_document_text: bool = False

    def resolved_home(self) -> Path:
        return self.home.expanduser().resolve()

    def ensure_home(self) -> Path:
        root = self.resolved_home()
        root.mkdir(parents=True, exist_ok=True)
        (root / "memories").mkdir(exist_ok=True)
        (root / "logs").mkdir(exist_ok=True)
        (root / "session_llm" / "pending").mkdir(parents=True, exist_ok=True)
        (root / "session_llm" / "done").mkdir(parents=True, exist_ok=True)
        (root / "session_llm" / "failed").mkdir(parents=True, exist_ok=True)
        return root


def _config_path(home: Path) -> Path:
    return home / "config.toml"


def load_file_config(home: Path) -> dict[str, Any]:
    path = _config_path(home)
    if not path.is_file():
        return {}
    with path.open("rb") as f:
        data = tomllib.load(f)
    return data.get("diffmind", data) if isinstance(data, dict) else {}


def merge_settings(
    *,
    store: Path | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> DiffmindSettings:
    """Build settings: env + optional config.toml + CLI overrides."""
    base = DiffmindSettings()
    if store is not None:
        base = base.model_copy(update={"home": store})

    file_cfg = load_file_config(base.resolved_home())
    updates: dict[str, Any] = {}
    for key in (
        "provider",
        "model",
        "api_key",
        "base_url",
        "session_timeout_s",
        "max_pages",
        "max_file_mb",
        "max_sections",
        "max_section_chars",
        "max_section_body_chars",
        "identity_warn_threshold",
        "align_min_score",
    ):
        if key in file_cfg and file_cfg[key] is not None:
            updates[key] = file_cfg[key]

    # Legacy XAI_API_KEY → api_key if not set
    if not updates.get("api_key") and not base.api_key:
        legacy = os.environ.get("XAI_API_KEY")
        if legacy:
            updates["api_key"] = legacy

    if provider is not None:
        updates["provider"] = provider
    if model is not None:
        updates["model"] = model

    if updates:
        base = base.model_copy(update=updates)

    # KD-10 invariant
    if base.max_section_chars != base.max_section_body_chars:
        body = min(base.max_section_chars, base.max_section_body_chars)
        base = base.model_copy(
            update={"max_section_chars": body, "max_section_body_chars": body}
        )
    return base


def write_config_value(home: Path, key: str, value: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    path = _config_path(home)
    existing = load_file_config(home)
    existing[key.replace("-", "_")] = value
    lines = ["# DiffMind local config — do not commit secrets", "[diffmind]"]
    for k, v in sorted(existing.items()):
        if isinstance(v, bool):
            lines.append(f"{k} = {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            lines.append(f"{k} = {v}")
        else:
            escaped = str(v).replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'{k} = "{escaped}"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def redact_settings_dict(settings: DiffmindSettings) -> dict[str, Any]:
    d = settings.model_dump(mode="json")
    if d.get("api_key"):
        d["api_key"] = "***"
    d["home"] = str(settings.resolved_home())
    return d
