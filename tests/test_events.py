from azure.ai.voicelive.models import ServerEventType

from voicelive_app.events import SERVER_EVENTS, describe

HANDLED = {
    "session.updated", "input_audio_buffer.speech_started", "input_audio_buffer.speech_stopped",
    "conversation.item.input_audio_transcription.completed", "response.audio.delta",
    "response.audio_transcript.done", "response.done", "error",
}


def test_catalogue_matches_sdk_event_names():
    sdk = {e.value for e in ServerEventType}
    assert set(SERVER_EVENTS) <= sdk, set(SERVER_EVENTS) - sdk
    assert HANDLED <= set(SERVER_EVENTS)


def test_describe():
    assert describe("session.update").direction == "client"
    assert describe("response.audio.delta").category == "audio"
    assert describe("not.an.event").category == "other"
