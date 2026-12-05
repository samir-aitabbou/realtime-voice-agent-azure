"""Create (or add a version to) the Foundry agent defined in agent/voice-agent.yaml.

The agent carries both its instructions and its Voice Live configuration (agent metadata),
so the client only needs the agent name: change the voice or the prompt here, redeploy,
and every client picks it up — no client code change.

    python scripts/deploy_agent.py          (or: make deploy-agent)
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voicelive_app.agent_metadata import chunk_config  # noqa: E402
from voicelive_app.auth import make_sync_credential  # noqa: E402
from voicelive_app.config import Settings  # noqa: E402

AGENT_FILE = ROOT / "agent" / "voice-agent.yaml"
_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")


def render(text: str) -> str:
    def repl(m: re.Match) -> str:
        value = os.getenv(m.group(1))
        if not value:
            raise SystemExit(f"Missing ${{{m.group(1)}}} in .env")
        return value

    # comment lines are left untouched (they may mention placeholders)
    return "\n".join(ln if ln.lstrip().startswith("#") else _VAR.sub(repl, ln) for ln in text.splitlines())


def main() -> None:
    settings = Settings.from_env()  # also loads .env
    if settings.mode != "agent":
        raise SystemExit("VOICELIVE_MODE=model: no agent to deploy")
    spec = yaml.safe_load(render(AGENT_FILE.read_text(encoding="utf-8")))

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import PromptAgentDefinition

    metadata = chunk_config(spec["voice_live"])
    project = AIProjectClient(endpoint=settings.project_endpoint, credential=make_sync_credential())
    agent = project.agents.create_version(
        agent_name=spec["name"],
        definition=PromptAgentDefinition(model=spec["model"], instructions=spec["instructions"]),
        description=spec.get("description", ""),
        metadata=metadata,
    )
    size = len(json.dumps(spec["voice_live"], separators=(",", ":")))
    print(f"Agent {agent.name} → version {agent.version}")
    print(f"Voice Live config: {size} chars in {len(metadata)} metadata entr{'y' if len(metadata) == 1 else 'ies'}")
    print(f"Project: {settings.project_endpoint}")


if __name__ == "__main__":
    main()
