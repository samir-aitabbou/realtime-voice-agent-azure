from fastapi.testclient import TestClient


def test_config_endpoint_exposes_no_secret(monkeypatch):
    monkeypatch.setenv("AZURE_VOICELIVE_ENDPOINT", "https://demo-resource.services.ai.azure.com/")
    monkeypatch.setenv("AZURE_VOICELIVE_PROJECT_NAME", "demo-project")
    monkeypatch.setenv("AZURE_VOICELIVE_AGENT_ID", "voice-agent")
    monkeypatch.setenv("AUTH_MODE", "key")
    monkeypatch.setenv("AZURE_VOICELIVE_API_KEY", "super-secret-key")
    from voicelive_app.server import app

    with TestClient(app) as client:
        res = client.get("/api/config")
        assert res.status_code == 200
        body = res.json()
        assert body["agent"] == "voice-agent" and body["auth"].startswith("API key")
        assert "super-secret-key" not in res.text
        assert client.get("/").status_code == 200
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/healthz").json() == {"status": "ok"}


def test_cross_site_websocket_is_rejected(monkeypatch):
    monkeypatch.setenv("AZURE_VOICELIVE_ENDPOINT", "https://demo-resource.services.ai.azure.com/")
    monkeypatch.setenv("AZURE_VOICELIVE_PROJECT_NAME", "demo-project")
    monkeypatch.setenv("AZURE_VOICELIVE_AGENT_ID", "voice-agent")
    import pytest
    from starlette.websockets import WebSocketDisconnect

    from voicelive_app.server import app

    with TestClient(app) as client, pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_text()
