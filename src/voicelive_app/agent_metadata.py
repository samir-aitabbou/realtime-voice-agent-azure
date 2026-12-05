"""Voice Live configuration stored in a Foundry agent's metadata.

Agent metadata values are limited to 512 characters, so the JSON configuration is split across
``microsoft.voice-live.configuration``, ``microsoft.voice-live.configuration.1``, ``.2`` ...
"""

from __future__ import annotations

import json

METADATA_KEY = "microsoft.voice-live.configuration"
METADATA_LIMIT = 512


def chunk_config(config: dict | str, limit: int = METADATA_LIMIT) -> dict[str, str]:
    text = config if isinstance(config, str) else json.dumps(config, separators=(",", ":"))
    chunks = [text[i : i + limit] for i in range(0, len(text), limit)] or [""]
    meta = {METADATA_KEY: chunks[0]}
    for n, part in enumerate(chunks[1:], start=1):
        meta[f"{METADATA_KEY}.{n}"] = part
    return meta


def unchunk_config(metadata: dict[str, str] | None) -> dict | None:
    """Reassemble the configuration from agent metadata (``None`` if absent)."""
    if not metadata or METADATA_KEY not in metadata:
        return None
    parts = [metadata[METADATA_KEY]]
    n = 1
    while f"{METADATA_KEY}.{n}" in metadata:
        parts.append(metadata[f"{METADATA_KEY}.{n}"])
        n += 1
    return json.loads("".join(parts))
