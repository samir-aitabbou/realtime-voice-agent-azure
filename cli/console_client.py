"""Terminal voice client (PyAudio) — same Voice Live session as the web UI, without a browser.

Needs a local microphone and speakers (a headset avoids the agent hearing itself).

    pip install -r requirements-cli.txt
    python cli/console_client.py            (or: make cli)
"""

from __future__ import annotations

import asyncio
import base64
import queue
import sys
from pathlib import Path

import pyaudio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from azure.ai.voicelive.aio import connect  # noqa: E402
from azure.ai.voicelive.models import ServerEventType as E  # noqa: E402

from voicelive_app.auth import close_credential, make_async_credential  # noqa: E402
from voicelive_app.config import Settings  # noqa: E402
from voicelive_app.session import SAMPLE_RATE, build_session  # noqa: E402

CHUNK = 1200  # 50 ms at 24 kHz


class AudioProcessor:
    """Microphone → Voice Live, Voice Live → speakers."""

    def __init__(self, connection, loop: asyncio.AbstractEventLoop):
        self.connection = connection
        self.loop = loop
        self.audio = pyaudio.PyAudio()
        self.playback: queue.Queue[bytes] = queue.Queue()
        self.input_stream = self.output_stream = None

    def start_capture(self) -> None:
        def on_mic(in_data, frame_count, time_info, status):
            audio = base64.b64encode(in_data).decode("ascii")
            asyncio.run_coroutine_threadsafe(self.connection.input_audio_buffer.append(audio=audio), self.loop)
            return (None, pyaudio.paContinue)

        self.input_stream = self.audio.open(format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE, input=True,
                                            frames_per_buffer=CHUNK, stream_callback=on_mic)

    def start_playback(self) -> None:
        pending = bytearray()

        def on_speaker(in_data, frame_count, time_info, status):
            need = frame_count * 2
            while len(pending) < need:
                try:
                    pending.extend(self.playback.get_nowait())
                except queue.Empty:
                    break
            out = bytes(pending[:need]).ljust(need, b"\0")
            del pending[:need]
            return (out, pyaudio.paContinue)

        self.output_stream = self.audio.open(format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE, output=True,
                                             frames_per_buffer=CHUNK, stream_callback=on_speaker)

    def queue(self, chunk: bytes) -> None:
        self.playback.put(chunk)

    def flush(self) -> None:  # barge-in
        while not self.playback.empty():
            self.playback.get_nowait()

    def close(self) -> None:
        for stream in (self.input_stream, self.output_stream):
            if stream:
                stream.stop_stream()
                stream.close()
        self.audio.terminate()


async def run(settings: Settings) -> None:
    credential = make_async_credential(settings)
    kwargs = {"endpoint": settings.endpoint, "credential": credential, "api_version": settings.api_version}
    if settings.mode == "agent":
        kwargs["agent_config"] = {"agent_name": settings.agent_name, "project_name": settings.project_name}
    else:
        kwargs["model"] = settings.model
    audio = None
    try:
        async with connect(**kwargs) as conn:
            audio = AudioProcessor(conn, asyncio.get_running_loop())
            await conn.session.update(session=build_session(settings))
            audio.start_playback()
            print("Connected — start speaking (Ctrl+C to quit)\n")
            async for ev in conn:
                if ev.type == E.SESSION_UPDATED:
                    agent = getattr(getattr(ev.session, "agent", None), "name", None)
                    print(f"[session] ready{f' · agent {agent}' if agent else ''}")
                    audio.start_capture()
                elif ev.type == E.INPUT_AUDIO_BUFFER_SPEECH_STARTED:
                    audio.flush()
                    print("[listening]")
                elif ev.type == E.INPUT_AUDIO_BUFFER_SPEECH_STOPPED:
                    print("[thinking]")
                elif ev.type == E.CONVERSATION_ITEM_INPUT_AUDIO_TRANSCRIPTION_COMPLETED:
                    print(f"You   : {ev.transcript}")
                elif ev.type == E.RESPONSE_AUDIO_DELTA:
                    audio.queue(ev.delta)
                elif ev.type == E.RESPONSE_AUDIO_TRANSCRIPT_DONE:
                    print(f"Agent : {ev.transcript}\n")
                elif ev.type == E.ERROR:
                    print(f"[error] {ev.error.message}")
    finally:
        if audio:
            audio.close()
        await close_credential(credential)


def main() -> None:
    try:
        asyncio.run(run(Settings.from_env()))
    except KeyboardInterrupt:
        print("\nGoodbye")


if __name__ == "__main__":
    main()
