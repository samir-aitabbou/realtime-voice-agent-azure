"""Headless end-to-end test: talk to the voice agent with WAV files and record the conversation.

No microphone or speaker needed (works on a server / VM / CI). Each WAV file is one user turn,
streamed in real time exactly like a microphone, followed by silence so the semantic VAD can
detect the end of the turn. The full session goes through the same bridge as the web UI, and is
recorded: conversation.wav, user.wav, agent.wav, transcript.md, events.jsonl, summary.json.

    python scripts/test_conversation.py question1.wav question2.wav
    python scripts/test_conversation.py q.wav --out recordings --turn-timeout 30

Exit code 0 when the agent answered every turn (usable as a smoke test), 1 otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave
from array import array
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voicelive_app.auth import close_credential, make_async_credential  # noqa: E402
from voicelive_app.bridge import VoiceLiveBridge  # noqa: E402
from voicelive_app.config import Settings  # noqa: E402

RATE = 24_000
CHUNK = 1200  # 50 ms
SILENCE = bytes(CHUNK * 2)


def load_wav_24k_mono(path: Path) -> bytes:
    """Read a 16-bit WAV (any rate, mono or stereo) and convert it to PCM16 mono 24 kHz."""
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise SystemExit(f"{path}: only 16-bit PCM WAV is supported")
        channels, rate = w.getnchannels(), w.getframerate()
        frames = array("h")
        frames.frombytes(w.readframes(w.getnframes()))
    if channels > 1:
        frames = array("h", (sum(frames[i : i + channels]) // channels for i in range(0, len(frames), channels)))
    if rate == RATE:
        return frames.tobytes()
    ratio, out, n = rate / RATE, array("h"), len(frames)
    pos = 0.0
    while pos < n - 1:
        i = int(pos)
        frac = pos - i
        out.append(int(frames[i] * (1 - frac) + frames[i + 1] * frac))
        pos += ratio
    return out.tobytes()


class ScriptedBrowser:
    """Stands in for the web page: streams the WAV turns and prints what the bridge sends back."""

    def __init__(self, turns: list[tuple[str, bytes]], turn_timeout: float):
        self.turns = turns
        self.turn_timeout = turn_timeout
        self.ready = asyncio.Event()
        self.answered = asyncio.Event()
        self.answers = 0
        self.recording: str | None = None
        self._gen = self._frames()

    async def _frames(self):
        await self.ready.wait()
        for _ in range(10):  # 0.5 s of silence before speaking
            yield SILENCE
        for name, pcm in self.turns:
            print(f"\n--- turn: {name} ({len(pcm) / 2 / RATE:.1f} s) ---")
            self.answered.clear()
            for i in range(0, len(pcm), CHUNK * 2):
                yield pcm[i : i + CHUNK * 2].ljust(CHUNK * 2, b"\0")
            deadline = time.monotonic() + self.turn_timeout
            while not self.answered.is_set() and time.monotonic() < deadline:
                yield SILENCE  # keep the "microphone" open, like a person waiting
            if not self.answered.is_set():
                print(f"[timeout] no complete answer within {self.turn_timeout:.0f} s")
            for _ in range(20):  # 1 s pause between turns
                yield SILENCE

    async def receive(self) -> dict:
        try:
            chunk = await self._gen.__anext__()
        except StopAsyncIteration:
            return {"type": "websocket.disconnect"}
        await asyncio.sleep(CHUNK / RATE)  # real-time pacing
        return {"type": "websocket.receive", "bytes": chunk}

    async def send_bytes(self, data: bytes) -> None:
        pass  # agent audio is captured by the recorder

    async def send_text(self, data: str) -> None:
        m = json.loads(data)
        kind = m.get("kind")
        if kind == "status":
            if m["state"] == "ready":
                self.ready.set()
            if m["state"] == "error":
                print(f"[error] {m.get('detail')}")
        elif kind == "transcript" and m.get("final"):
            print(f"{'You  ' if m['role'] == 'user' else 'Agent'}: {m['text']}")
        elif kind == "event" and m["type"] == "response.done":
            self.answers += 1
            self.answered.set()
        elif kind == "metrics" and m.get("first_audio_ms") is not None and m["turns"] == self.answers:
            pass
        elif kind == "barge_in":
            print("[barge-in]")
        elif kind == "recording":
            self.recording = m["path"]


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wav", nargs="+", type=Path, help="one WAV file per user turn")
    ap.add_argument("--out", type=Path, default=None, help="recordings folder (default: RECORD_DIR or recordings/)")
    ap.add_argument("--turn-timeout", type=float, default=25.0, help="seconds to wait for each answer")
    args = ap.parse_args()

    settings = Settings.from_env()
    settings = replace(settings, record=True, record_dir=args.out or settings.record_dir)
    turns = [(p.name, load_wav_24k_mono(p)) for p in args.wav]
    target = f"agent {settings.agent_name}" if settings.mode == "agent" else f"model {settings.model}"
    print(f"Voice Live · {target} · {settings.websocket_url}")

    browser = ScriptedBrowser(turns, args.turn_timeout)
    credential = make_async_credential(settings)
    bridge = VoiceLiveBridge(browser, settings, credential)
    try:
        await bridge.run()
    finally:
        await close_credential(credential)

    s = bridge.summary()
    print("\n=== summary ===")
    print(f"turns answered : {browser.answers}/{len(turns)}")
    print(f"first audio    : {s['first_audio_ms']} ms (avg {s['avg_first_audio_ms']} ms)")
    print(f"interruptions  : {s['interruptions']}")
    print(f"recording      : {browser.recording}")
    return 0 if browser.answers >= len(turns) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
