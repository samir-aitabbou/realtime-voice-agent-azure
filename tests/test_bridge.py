"""The bridge against a fake Voice Live connection and a fake browser socket."""

import asyncio
import json
from types import SimpleNamespace as NS

from voicelive_app.bridge import VoiceLiveBridge


def ev(type_, **kw):
    return NS(type=type_, as_dict=lambda: {"type": type_, **{k: v for k, v in kw.items() if k != "session"}}, **kw)


class FakeConnection:
    def __init__(self, events):
        self.events = events
        self.appended, self.cancelled, self.sessions = [], 0, []
        self.session = NS(update=self._update)
        self.input_audio_buffer = NS(append=self._append)
        self.response = NS(cancel=self._cancel)

    async def _update(self, session):
        self.sessions.append(session.as_dict())

    async def _append(self, audio):
        self.appended.append(audio)

    async def _cancel(self, **_):
        self.cancelled += 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def __aiter__(self):
        for e in self.events:
            await asyncio.sleep(0.01)
            yield e


class FakeBrowser:
    def __init__(self, incoming):
        self.incoming = incoming
        self.text, self.binary = [], []

    async def receive(self):
        if self.incoming:
            await asyncio.sleep(0.015)
            return self.incoming.pop(0)
        await asyncio.Event().wait()  # stay connected

    async def send_text(self, data):
        self.text.append(json.loads(data))

    async def send_bytes(self, data):
        self.binary.append(data)

    def of(self, kind):
        return [m for m in self.text if m["kind"] == kind]


SESSION = NS(as_dict=lambda: {"id": "sess_1", "agent": {"name": "voice-agent"}, "voice": {"name": "en-US-Ava"}})


def scenario():
    return [
        ev("session.updated", session=SESSION),
        ev("input_audio_buffer.speech_started"),
        ev("input_audio_buffer.speech_stopped"),
        ev("conversation.item.input_audio_transcription.completed", transcript="Bonjour"),
        ev("response.audio.delta", delta=b"\x01\x00" * 24000),  # 1 s of audio, still playing at next turn
        ev("response.audio_transcript.delta", delta="Bonjour, "),
        ev("response.audio_transcript.done", transcript="Bonjour, comment puis-je vous aider ?"),
        ev("response.done", response=NS(status="completed")),
        # second turn, interrupted by the user while the agent speaks
        ev("input_audio_buffer.speech_started"),
        ev("input_audio_buffer.speech_stopped"),
        ev("response.audio.delta", delta=b"\x02\x00" * 600),
        ev("input_audio_buffer.speech_started"),
        ev("error", error=NS(message="rate limited")),
    ]


async def run_bridge(settings, events, incoming=None):
    conn = FakeConnection(events)
    browser = FakeBrowser(incoming if incoming is not None else [{"type": "websocket.receive", "bytes": b"\0" * 2400}])
    calls = {}

    def fake_connect(**kw):
        calls.update(kw)
        return conn

    await VoiceLiveBridge(browser, settings, credential=object(), connect=fake_connect).run()
    return conn, browser, calls


async def test_connects_to_the_agent_and_configures_the_session(settings):
    conn, browser, calls = await run_bridge(settings, scenario())
    assert calls["agent_config"] == {"agent_name": "voice-agent", "project_name": "demo-project"}
    assert calls["api_version"] == "2026-01-01-preview"
    assert "model" not in calls
    assert conn.sessions[0]["turn_detection"]["type"] == "azure_semantic_vad_multilingual"
    assert browser.text[1]["type"] == "session.update" and browser.text[1]["direction"] == "client"


async def test_mic_audio_is_forwarded_once_ready(settings):
    conn, browser, _ = await run_bridge(settings, scenario())
    assert len(conn.appended) == 1  # base64 PCM chunk
    assert any(m["kind"] == "event" and m["type"] == "input_audio_buffer.append" for m in browser.text)


async def test_audio_transcripts_metrics_and_barge_in(settings):
    _, browser, _ = await run_bridge(settings, scenario())
    assert browser.binary == [b"\x01\x00" * 24000, b"\x02\x00" * 600]
    finals = [(m["role"], m["text"]) for m in browser.of("transcript") if m["final"]]
    assert finals == [("user", "Bonjour"), ("agent", "Bonjour, comment puis-je vous aider ?")]
    assert len(browser.of("barge_in")) == 3  # playback is flushed on every speech_started
    metrics = browser.of("metrics")[-1]
    # turn 1: audio still playing when the user starts turn 2 → counted; turn 2: interrupted mid-answer
    assert metrics["turns"] == 1 and metrics["interruptions"] == 2
    assert metrics["first_audio_ms"] is not None
    states = [m["state"] for m in browser.of("status")]
    assert states[:5] == ["connecting", "ready", "listening", "thinking", "speaking"]
    assert browser.of("session")[0]["session"]["agent"]["name"] == "voice-agent"
    errors = [m for m in browser.of("event") if m["type"] == "error"]
    assert errors and errors[0]["summary"] == "rate limited" and errors[0]["category"] == "error"


async def test_model_mode_and_user_interrupt(settings):
    from dataclasses import replace

    incoming = [{"type": "websocket.receive", "text": json.dumps({"type": "interrupt"})}]
    conn, browser, calls = await run_bridge(replace(settings, mode="model"), scenario(), incoming)
    assert calls["model"] == "gpt-4.1-mini" and "agent_config" not in calls
    assert conn.cancelled == 1
    assert any(m["kind"] == "event" and m["type"] == "response.cancel" for m in browser.text)


async def test_connection_failure_is_reported(settings):
    def boom(**_):
        raise PermissionError("401 Unauthorized")

    browser = FakeBrowser([])
    await VoiceLiveBridge(browser, settings, credential=object(), connect=boom).run()
    assert browser.of("status")[-1]["state"] == "error"
    assert "401" in browser.of("status")[-1]["detail"]
