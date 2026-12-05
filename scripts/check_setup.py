"""Pre-flight check: configuration, Entra ID token, agent and its Voice Live configuration.

    python scripts/check_setup.py           (or: make check)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voicelive_app.agent_metadata import unchunk_config  # noqa: E402
from voicelive_app.auth import ENTRA_SCOPE, make_sync_credential  # noqa: E402
from voicelive_app.config import ConfigError, Settings  # noqa: E402

OK, KO = "[ ok ]", "[FAIL]"


def main() -> int:
    try:
        s = Settings.from_env()
    except ConfigError as exc:
        print(KO, exc)
        return 1
    print(OK, f"config      {s.mode} mode · {s.websocket_url}")

    if s.auth_mode == "key":
        print(OK, "auth        API key (server-side only)")
    else:
        try:
            token = make_sync_credential().get_token(ENTRA_SCOPE)
            print(OK, f"auth        Entra ID token for {ENTRA_SCOPE} (expires {token.expires_on})")
        except Exception as exc:
            print(KO, f"auth        no Entra token — run `az login` ({type(exc).__name__})")
            return 1

    if s.mode != "agent":
        print(OK, f"model       {s.model}")
        return 0
    try:
        from azure.ai.projects import AIProjectClient

        project = AIProjectClient(endpoint=s.project_endpoint, credential=make_sync_credential())
        agent = project.agents.get(agent_name=s.agent_name)
        versions = agent.versions
        latest = getattr(versions, "latest", None) or (versions.get("latest") if hasattr(versions, "get") else None)
        version = getattr(latest, "version", "?") if latest else "?"
        print(OK, f"agent       {agent.name} (latest version {version}) in project {s.project_name}")
        config = unchunk_config(getattr(latest, "metadata", None)) if latest else None
        if config:
            voice = config.get("session", {}).get("voice", {}).get("name", "default")
            print(OK, f"voice live  configuration found in metadata · voice {voice}")
            print(json.dumps(config, indent=2))
        else:
            print("[warn]", "voice live  no configuration in metadata (portal Voice mode or service defaults apply)")
    except Exception as exc:
        print(KO, f"agent       {s.agent_name} not reachable: {type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
