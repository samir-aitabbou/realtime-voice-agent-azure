import os

import pytest

# Tests never read the developer's .env nor reach Azure.
for k in list(os.environ):
    if k.startswith(("AZURE_VOICELIVE", "VOICELIVE_", "AUTH_MODE", "VOICE_NAME", "TRANSCRIPTION_")):
        del os.environ[k]


@pytest.fixture
def settings():
    from voicelive_app.config import Settings

    return Settings(
        endpoint="https://demo-resource.services.ai.azure.com/",
        project_name="demo-project",
        agent_name="voice-agent",
        api_key="super-secret-key",
    )
