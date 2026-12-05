"""Relay between the browser (WebSocket) and Azure Speech Voice Live (WebSocket).

    browser ──PCM16 24 kHz──► bridge ──input_audio_buffer.append──► Voice Live ──► Foundry agent
    browser ◄──PCM16 chunks── bridge ◄────response.audio.delta───── Voice Live

Browser → bridge
    binary frame               microphone chunk (PCM16 mono 24 kHz)
    {"type": "interrupt"}      user pressed "Stop answer" → response.cancel
    {"type": "stop"}           end the session
Bridge → browser
    binary frame               agent speech chunk to play
    {"kind": "event", ...}     every client / server event (live event inspector)
    {"kind": "status", ...}    connecting | ready | listening | thinking | speaking | closed | error
    {"kind": "transcript", ...} user / agent text (partial or final)
    {"kind": "barge_in"}       user talked over the agent → flush playback now
    {"kind": "session", ...}   effective session configuration returned by the service
    {"kind": "metrics", ...}   latency to first audio, turns, interruptions, audio volumes

Credentials stay here: the browser never receives a key or a token.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import time
from typing import Any

from .config import Settings
from .events import describe
from .recorder import SessionRecorder
from .session import SAMPLE_RATE, build_session

log = logging.getLogger(__name__)

BYTES_PER_SECOND = SAMPLE_RATE * 2  # PCM16 mono
APPEND_LOG_INTERVAL = 1.0  # seconds between two "input_audio_buffer.append" log lines
MAX_PAYLOAD_STR = 600


def _event_type(event: Any) -> str:
    t = getattr(event, "type", "")
    return str(getattr(t, "value", t))


def _trim(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _trim(v) for k, v in value.items() if k != "delta" or isinstance(v, str)}
    if isinstance(value, list):
        return [_trim(v) for v in value[:20]]
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, str) and len(value) > MAX_PAYLOAD_STR:
        return value[:MAX_PAYLOAD_STR] + "…"
    return value


def _payload(event: Any) -> dict | None:
    as_dict = getattr(event, "as_dict", None)
    try:
        return _trim(as_dict()) if as_dict else None
    except Exception:  # payload is only informative
        return None


class VoiceLiveBridge:
    def __init__(self, browser, settings: Settings, credential, connect=None):
        self.browser = browser
        self.settings = settings
        self.credential = credential
        self._connect_fn = connect
        self.conn = None
        self.t0 = time.monotonic()
        # conversation state
        self.ready = False
        self.speaking = False
        # Audio arrives faster than real time: the agent is still *audible* after response.done.
        # playback_until estimates when the browser finishes playing what it already received.
        self.playback_until = 0.0
        self.speech_stopped_at: float | None = None
        self.first_audio_ms: list[float] = []
        self.turns = 0
        self.interruptions = 0
        self.bytes_in = 0
        self.bytes_out = 0
        self._append_count = 0
        self._append_bytes = 0
        self._append_logged_at = 0.0
        self._agent_partial = ""
        self.recorder: SessionRecorder | None = None
        if settings.record:
            label = settings.agent_name if settings.mode == "agent" else settings.model
            self.recorder = SessionRecorder(settings.record_dir, label)

    # ── Helpers ─────────────────────────────────────────────────────
    def _ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000)

    async def _send(self, message: dict) -> None:
        if self.recorder:
            if message.get("kind") == "event":
                self.recorder.event(message)
            elif message.get("kind") == "transcript" and message.get("final"):
                self.recorder.transcript(message["role"], message["text"])
            elif message.get("kind") == "barge_in":
                self.recorder.barge_in()
        with contextlib.suppress(Exception):  # browser may already be gone
            await self.browser.send_text(json.dumps(message, default=str))

    async def _status(self, state: str, detail: str = "") -> None:
        await self._send({"kind": "status", "state": state, "detail": detail, "t": self._ms()})

    async def _log(self, event_type: str, direction: str, summary: str = "", payload: dict | None = None) -> None:
        info = describe(event_type)
        await self._send(
            {
                "kind": "event",
                "t": self._ms(),
                "direction": direction,
                "type": event_type,
                "category": info.category,
                "description": info.description,
                "summary": summary,
                "payload": payload,
            }
        )

    async def _metrics(self) -> None:
        avg = sum(self.first_audio_ms) / len(self.first_audio_ms) if self.first_audio_ms else None
        await self._send(
            {
                "kind": "metrics",
                "first_audio_ms": round(self.first_audio_ms[-1]) if self.first_audio_ms else None,
                "avg_first_audio_ms": round(avg) if avg else None,
                "turns": self.turns,
                "interruptions": self.interruptions,
                "audio_in_s": round(self.bytes_in / BYTES_PER_SECOND, 1),
                "audio_out_s": round(self.bytes_out / BYTES_PER_SECOND, 1),
            }
        )

    def _open(self):
        if self._connect_fn is None:
            from azure.ai.voicelive.aio import connect

            self._connect_fn = connect
        kwargs: dict = {
            "endpoint": self.settings.endpoint,
            "credential": self.credential,
            "api_version": self.settings.api_version,
        }
        if self.settings.mode == "agent":
            agent = {"agent_name": self.settings.agent_name, "project_name": self.settings.project_name}
            if self.settings.agent_version:
                agent["agent_version"] = self.settings.agent_version
            kwargs["agent_config"] = agent
        else:
            kwargs["model"] = self.settings.model
        return self._connect_fn(**kwargs)

    # ── Main loop ───────────────────────────────────────────────────
    async def run(self) -> None:
        await self._status("connecting", self.settings.websocket_url)
        try:
            async with self._open() as conn:
                self.conn = conn
                session = build_session(self.settings)
                await conn.session.update(session=session)
                await self._log("session.update", "client", "audio PCM16 24 kHz · semantic VAD · noise · echo",
                                _trim(session.as_dict()))
                tasks = {
                    asyncio.create_task(self._pump_browser(), name="browser"),
                    asyncio.create_task(self._pump_service(), name="service"),
                }
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                for task in done:
                    if task.exception():
                        raise task.exception()
            await self._status("closed")
        except Exception as exc:  # surfaced in the UI, details in the server log
            log.exception("Voice Live session failed")
            await self._log("error", "server", f"{type(exc).__name__}: {exc}")
            await self._status("error", str(exc))
        finally:
            await self._save_recording()

    def summary(self) -> dict:
        avg = sum(self.first_audio_ms) / len(self.first_audio_ms) if self.first_audio_ms else None
        return {
            "mode": self.settings.mode,
            "agent": self.settings.agent_name if self.settings.mode == "agent" else None,
            "model": self.settings.model if self.settings.mode == "model" else None,
            "turns": self.turns,
            "interruptions": self.interruptions,
            "first_audio_ms": [round(x) for x in self.first_audio_ms],
            "avg_first_audio_ms": round(avg) if avg else None,
            "audio_sent_s": round(self.bytes_in / BYTES_PER_SECOND, 1),
            "audio_received_s": round(self.bytes_out / BYTES_PER_SECOND, 1),
        }

    async def _save_recording(self) -> None:
        if not self.recorder:
            return
        recorder, self.recorder = self.recorder, None
        path = await asyncio.to_thread(recorder.close, self.summary())
        log.info("Session recorded in %s", path)
        await self._send({"kind": "recording", "path": str(path)})

    async def _pump_browser(self) -> None:
        while True:
            message = await self.browser.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if message.get("bytes"):
                await self._append(message["bytes"])
            elif message.get("text"):
                command = json.loads(message["text"]).get("type")
                if command == "stop":
                    return
                if command == "interrupt":
                    with contextlib.suppress(Exception):
                        await self.conn.response.cancel()
                    await self._log("response.cancel", "client", "stopped by the user")
                    await self._send({"kind": "barge_in"})

    async def _append(self, chunk: bytes) -> None:
        if not self.ready:
            return
        await self.conn.input_audio_buffer.append(audio=base64.b64encode(chunk).decode("ascii"))
        if self.recorder:
            self.recorder.user_audio(chunk)
        self.bytes_in += len(chunk)
        self._append_count += 1
        self._append_bytes += len(chunk)
        now = time.monotonic()
        if now - self._append_logged_at >= APPEND_LOG_INTERVAL:
            secs = self._append_bytes / BYTES_PER_SECOND
            await self._log("input_audio_buffer.append", "client", f"{self._append_count} chunks · {secs:.1f} s of audio")
            self._append_count = self._append_bytes = 0
            self._append_logged_at = now

    async def _pump_service(self) -> None:
        async for event in self.conn:
            await self.on_event(event)

    # ── Server events ───────────────────────────────────────────────
    async def on_event(self, event: Any) -> None:  # noqa: C901 — one branch per event type
        etype = _event_type(event)
        summary = ""

        if etype == "response.audio.delta":
            chunk = event.delta if isinstance(event.delta, bytes) else base64.b64decode(event.delta)
            if not self.speaking:
                self.speaking = True
                if self.speech_stopped_at is not None:
                    self.first_audio_ms.append((time.monotonic() - self.speech_stopped_at) * 1000)
                    self.speech_stopped_at = None
                    await self._metrics()
                await self._status("speaking")
            self.bytes_out += len(chunk)
            now = time.monotonic()
            self.playback_until = max(self.playback_until, now) + len(chunk) / BYTES_PER_SECOND
            if self.recorder:
                self.recorder.agent_audio(chunk)
            with contextlib.suppress(Exception):
                await self.browser.send_bytes(chunk)
            summary = f"{len(chunk)} bytes"
            await self._log(etype, "server", summary)
            return

        if etype == "session.updated":
            session = getattr(event, "session", None)
            info = _trim(session.as_dict()) if session is not None else {}
            agent = (info.get("agent") or {}).get("name") if isinstance(info.get("agent"), dict) else None
            summary = f"agent {agent}" if agent else "session ready"
            await self._send({"kind": "session", "session": info})
            self.ready = True
            await self._status("ready")
        elif etype == "input_audio_buffer.speech_started":
            # Always flush client playback (lab pattern); count it as a barge-in only if the agent
            # was still audible — generating (speaking) or playing back already-received audio.
            if self.speaking or time.monotonic() < self.playback_until:
                self.interruptions += 1
                summary = "user talked over the agent → playback flushed"
                await self._metrics()
            await self._send({"kind": "barge_in"})
            self.playback_until = 0.0
            self.speaking = False
            await self._status("listening")
        elif etype == "input_audio_buffer.speech_stopped":
            self.speech_stopped_at = time.monotonic()
            await self._status("thinking")
        elif etype == "conversation.item.input_audio_transcription.delta":
            await self._send({"kind": "transcript", "role": "user", "text": getattr(event, "delta", ""), "final": False})
        elif etype == "conversation.item.input_audio_transcription.completed":
            summary = getattr(event, "transcript", "") or ""
            await self._send({"kind": "transcript", "role": "user", "text": summary, "final": True})
        elif etype == "response.audio_transcript.delta":
            self._agent_partial += getattr(event, "delta", "") or ""
            await self._send({"kind": "transcript", "role": "agent", "text": self._agent_partial, "final": False})
        elif etype == "response.audio_transcript.done":
            summary = getattr(event, "transcript", "") or self._agent_partial
            self._agent_partial = ""
            await self._send({"kind": "transcript", "role": "agent", "text": summary, "final": True})
        elif etype == "response.done":
            self.speaking = False
            self.turns += 1
            response = getattr(event, "response", None)
            summary = str(getattr(response, "status", "") or "")
            await self._metrics()
            await self._status("ready")
        elif etype in ("error", "warning"):
            err = getattr(event, "error", None) or getattr(event, "warning", None)
            summary = getattr(err, "message", "") or str(err or "")

        await self._log(etype, "server", summary, _payload(event))
