"""Record a voice session: audio of both sides, transcript and protocol events.

    recordings/2026-12-05_01-50-12/
        conversation.wav   user + agent mixed on one timeline (what the conversation sounded like)
        user.wav           microphone audio sent to Voice Live
        agent.wav          agent speech as played (cut where the user barged in)
        transcript.md      readable transcript with timestamps
        events.jsonl       every client / server event (payloads included, audio excluded)
        summary.json       latency, turns, interruptions, durations

Audio is PCM16 mono 24 kHz. Each chunk is placed on the timeline at the moment it was sent /
received, so pauses, overlaps and barge-ins are preserved.
"""

from __future__ import annotations

import json
import time
import wave
from array import array
from datetime import datetime
from pathlib import Path

RATE = 24_000


class _Track:
    def __init__(self) -> None:
        self.samples = array("h")
        self.cursor = 0

    def place(self, pcm: bytes, at_s: float) -> None:
        chunk = array("h")
        chunk.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        start = max(int(at_s * RATE), self.cursor)
        end = start + len(chunk)
        if len(self.samples) < end:
            self.samples.extend(array("h", bytes(2 * (end - len(self.samples)))))
        self.samples[start:end] = chunk
        self.cursor = end

    def cut(self, at_s: float) -> None:
        """Barge-in: drop what was queued but not yet heard."""
        pos = int(at_s * RATE)
        if self.cursor > pos:
            del self.samples[pos:]
            self.cursor = pos

    def write(self, path: Path, length: int | None = None) -> None:
        data = self.samples if length is None else self.samples[:length]
        _write_wav(path, data)


def _write_wav(path: Path, samples: array) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())


class SessionRecorder:
    def __init__(self, root: Path, label: str = "") -> None:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.dir = Path(root) / (f"{stamp}_{label}" if label else stamp)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.t0 = time.monotonic()
        self.user = _Track()
        self.agent = _Track()
        self.lines: list[str] = []
        self._events = (self.dir / "events.jsonl").open("w", encoding="utf-8")

    def now(self) -> float:
        return time.monotonic() - self.t0

    # audio
    def user_audio(self, pcm: bytes) -> None:
        self.user.place(pcm, self.now())

    def agent_audio(self, pcm: bytes) -> None:
        self.agent.place(pcm, self.now())

    def barge_in(self) -> None:
        self.agent.cut(self.now())

    # text
    def transcript(self, role: str, text: str) -> None:
        t = self.now()
        self.lines.append(f"**[{int(t // 60):02d}:{t % 60:04.1f}] {'You' if role == 'user' else 'Agent'}:** {text}")

    def event(self, message: dict) -> None:
        self._events.write(json.dumps(message, ensure_ascii=False, default=str) + "\n")

    # output
    def close(self, summary: dict | None = None) -> Path:
        self._events.close()
        n = max(len(self.user.samples), len(self.agent.samples))
        mixed = array("h", bytes(2 * n))
        for track in (self.user.samples, self.agent.samples):
            for i, s in enumerate(track):
                v = mixed[i] + s
                mixed[i] = 32767 if v > 32767 else -32768 if v < -32768 else v
        _write_wav(self.dir / "conversation.wav", mixed)
        self.user.write(self.dir / "user.wav")
        self.agent.write(self.dir / "agent.wav")
        header = f"# Voice session {self.dir.name}\n\nDuration: {n / RATE:.1f} s\n\n"
        (self.dir / "transcript.md").write_text(header + "\n\n".join(self.lines) + "\n", encoding="utf-8")
        (self.dir / "summary.json").write_text(
            json.dumps({"duration_s": round(n / RATE, 2), **(summary or {})}, indent=2), encoding="utf-8"
        )
        return self.dir
