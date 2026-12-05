import json
import wave
from dataclasses import replace

from tests.test_bridge import run_bridge, scenario
from voicelive_app.recorder import RATE, SessionRecorder


def wav_seconds(path):
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
        return w.getnframes() / RATE


def test_timeline_and_barge_in_cut(tmp_path, monkeypatch):
    rec = SessionRecorder(tmp_path, "unit")
    clock = iter([0.0, 0.5, 0.5, 0.6, 1.0, 2.0])
    monkeypatch.setattr(rec, "now", lambda: next(clock))
    rec.user_audio(b"\x10\x00" * RATE)  # 1 s of user audio at t=0
    rec.agent_audio(b"\x20\x00" * RATE)  # 1 s of agent audio queued at t=0.5
    rec.agent_audio(b"\x20\x00" * RATE)  # +1 s queued right after (arrives faster than real time)
    rec.barge_in()  # user interrupts at t=0.6 → everything after is dropped
    rec.transcript("user", "hello")
    rec.transcript("agent", "hi")
    out = rec.close({"turns": 1})
    assert abs(wav_seconds(out / "agent.wav") - 0.6) < 0.01
    assert abs(wav_seconds(out / "conversation.wav") - 1.0) < 0.01
    assert "**[00:01.0] You:** hello" in (out / "transcript.md").read_text()
    assert json.loads((out / "summary.json").read_text())["turns"] == 1


async def test_bridge_records_the_session(settings, tmp_path):
    _, browser, _ = await run_bridge(replace(settings, record=True, record_dir=tmp_path), scenario())
    [folder] = list(tmp_path.iterdir())
    assert {p.name for p in folder.iterdir()} == {
        "conversation.wav", "user.wav", "agent.wav", "transcript.md", "events.jsonl", "summary.json"
    }
    assert "Bonjour, comment puis-je vous aider ?" in (folder / "transcript.md").read_text()
    events = [json.loads(line)["type"] for line in (folder / "events.jsonl").read_text().splitlines()]
    assert "session.update" in events and "response.done" in events
    assert browser.of("recording")[0]["path"] == str(folder)


def test_wav_loader_resamples_to_24k_mono(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from test_conversation import load_wav_24k_mono

    src = tmp_path / "in.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x10\x00\x10" * 16000)  # 1 s stereo 16 kHz
    pcm = load_wav_24k_mono(src)
    assert abs(len(pcm) / 2 / RATE - 1.0) < 0.01
