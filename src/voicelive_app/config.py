"""Application settings, read once from the environment (.env supported).

Only non-secret values are ever exposed to the browser (see ``Settings.public_view``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

VALID_MODES = {"agent", "model"}
VALID_AUTH = {"entra", "key"}


class ConfigError(ValueError):
    """Raised when the configuration is incomplete or inconsistent."""


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    endpoint: str
    mode: str = "agent"
    api_version: str = "2026-01-01-preview"
    project_name: str = ""
    agent_name: str = ""
    agent_version: str = ""
    model: str = "gpt-4.1-mini"
    instructions: str = "You are a helpful voice assistant. Answer concisely."
    auth_mode: str = "entra"
    api_key: str = field(default="", repr=False)  # never printed, never sent to the browser
    voice_name: str = ""
    transcription_languages: tuple[str, ...] = ()
    model_deployment: str = "gpt-4.1-mini"
    host: str = "127.0.0.1"
    port: int = 8000
    record: bool = False
    record_dir: Path = PROJECT_ROOT / "recordings"

    # ── Construction ────────────────────────────────────────────────
    @classmethod
    def from_env(cls, env_file: Path | None = None) -> Settings:
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        langs = tuple(x.strip() for x in _env("TRANSCRIPTION_LANGUAGES").split(",") if x.strip())
        settings = cls(
            endpoint=_env("AZURE_VOICELIVE_ENDPOINT"),
            mode=_env("VOICELIVE_MODE", "agent").lower(),
            api_version=_env("VOICELIVE_API_VERSION", "2026-01-01-preview"),
            project_name=_env("AZURE_VOICELIVE_PROJECT_NAME"),
            agent_name=_env("AZURE_VOICELIVE_AGENT_ID"),
            agent_version=_env("AZURE_VOICELIVE_AGENT_VERSION"),
            model=_env("VOICELIVE_MODEL", "gpt-4.1-mini"),
            instructions=_env("VOICELIVE_INSTRUCTIONS", cls.instructions),
            auth_mode=_env("AUTH_MODE", "entra").lower(),
            api_key=_env("AZURE_VOICELIVE_API_KEY"),
            voice_name=_env("VOICE_NAME"),
            transcription_languages=langs,
            model_deployment=_env("MODEL_DEPLOYMENT_NAME", "gpt-4.1-mini"),
            host=_env("HOST", "127.0.0.1"),
            port=int(_env("PORT", "8000")),
            record=_env("RECORD_SESSIONS", "false").lower() in {"1", "true", "yes"},
            record_dir=Path(_env("RECORD_DIR") or PROJECT_ROOT / "recordings"),
        )
        settings.validate()
        return settings

    # ── Validation ──────────────────────────────────────────────────
    def validate(self) -> None:
        problems = []
        if not self.endpoint or "<" in self.endpoint:
            problems.append("AZURE_VOICELIVE_ENDPOINT is not set")
        elif "/api/projects" in self.endpoint:
            problems.append("AZURE_VOICELIVE_ENDPOINT must be the base URL only (remove /api/projects/...)")
        elif urlparse(self.endpoint).scheme != "https":
            problems.append("AZURE_VOICELIVE_ENDPOINT must start with https://")
        if self.mode not in VALID_MODES:
            problems.append(f"VOICELIVE_MODE must be one of {sorted(VALID_MODES)}")
        if self.mode == "agent" and (not self.project_name or not self.agent_name):
            problems.append("agent mode needs AZURE_VOICELIVE_PROJECT_NAME and AZURE_VOICELIVE_AGENT_ID")
        if self.mode == "model" and not self.model:
            problems.append("model mode needs VOICELIVE_MODEL")
        if self.auth_mode not in VALID_AUTH:
            problems.append(f"AUTH_MODE must be one of {sorted(VALID_AUTH)}")
        if self.auth_mode == "key" and not self.api_key:
            problems.append("AUTH_MODE=key needs AZURE_VOICELIVE_API_KEY")
        if problems:
            raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(problems))

    # ── Derived values ──────────────────────────────────────────────
    @property
    def resource_name(self) -> str:
        return (urlparse(self.endpoint).hostname or "").split(".")[0]

    @property
    def project_endpoint(self) -> str:
        """Foundry project endpoint used by the Agent Service SDK (deploy / checks)."""
        return f"{self.endpoint.rstrip('/')}/api/projects/{self.project_name}"

    @property
    def websocket_url(self) -> str:
        """The wss:// URL the SDK opens (shown in the UI for transparency)."""
        host = urlparse(self.endpoint).hostname
        return f"wss://{host}/voice-live/realtime?api-version={self.api_version}"

    def public_view(self) -> dict:
        """Configuration safe to show in the browser — no key, no token."""
        return {
            "mode": self.mode,
            "endpoint": self.endpoint,
            "websocket": self.websocket_url,
            "api_version": self.api_version,
            "resource": self.resource_name,
            "project": self.project_name if self.mode == "agent" else None,
            "agent": self.agent_name if self.mode == "agent" else None,
            "agent_version": self.agent_version or ("latest" if self.mode == "agent" else None),
            "model": self.model if self.mode == "model" else None,
            "auth": "Microsoft Entra ID (token)" if self.auth_mode == "entra" else "API key (server-side)",
            "voice_override": self.voice_name or None,
            "recording": self.record,
        }
