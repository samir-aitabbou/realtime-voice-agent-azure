"""Credential factory for Voice Live.

* ``entra`` (recommended): an async token credential. Voice Live requests a token for the
  ``https://ai.azure.com/.default`` scope and sends it as ``Authorization: Bearer <token>``.
  Locally it reuses ``az login`` (DefaultAzureCredential chain). When hosting in Azure, enable
  managed identity on the app and drop ``exclude_managed_identity_credential``.
* ``key``: ``AzureKeyCredential`` — the SDK sends the ``api-key`` header during the WebSocket
  handshake. Kept on the server: a browser cannot set that header and must never hold the key.
"""

from __future__ import annotations

from azure.core.credentials import AzureKeyCredential

from .config import Settings

ENTRA_SCOPE = "https://ai.azure.com/.default"


def make_async_credential(settings: Settings):
    """Credential passed to ``azure.ai.voicelive.aio.connect``."""
    if settings.auth_mode == "key":
        return AzureKeyCredential(settings.api_key)
    from azure.identity.aio import DefaultAzureCredential

    # Managed identity probing is slow on dev machines / VMs without one: skip it,
    # the chain then uses Azure CLI, Azure Developer CLI, VS Code... in order.
    return DefaultAzureCredential(exclude_managed_identity_credential=True)


def make_sync_credential():
    """Credential for the synchronous Foundry Agent Service SDK (deploy / checks)."""
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(exclude_managed_identity_credential=True)


async def close_credential(credential) -> None:
    close = getattr(credential, "close", None)
    if close is not None:
        await close()
