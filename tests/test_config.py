import pytest

from voicelive_app.config import ConfigError, Settings


def test_derived_urls(settings):
    assert settings.resource_name == "demo-resource"
    assert settings.project_endpoint == "https://demo-resource.services.ai.azure.com/api/projects/demo-project"
    assert settings.websocket_url == (
        "wss://demo-resource.services.ai.azure.com/voice-live/realtime?api-version=2026-01-01-preview"
    )


def test_public_view_never_contains_secrets(settings):
    view = settings.public_view()
    assert "super-secret-key" not in str(view)
    assert "api_key" not in view
    assert "super-secret-key" not in repr(settings)


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"endpoint": "https://x.services.ai.azure.com/api/projects/p"}, "base URL only"),
        ({"endpoint": "http://x.services.ai.azure.com/"}, "https://"),
        ({"project_name": ""}, "agent mode needs"),
        ({"auth_mode": "key"}, "AZURE_VOICELIVE_API_KEY"),
        ({"mode": "realtime"}, "VOICELIVE_MODE"),
    ],
)
def test_validation(kwargs, message):
    base = {"endpoint": "https://x.services.ai.azure.com/", "project_name": "p", "agent_name": "a"}
    with pytest.raises(ConfigError, match=message):
        Settings(**{**base, **kwargs}).validate()
