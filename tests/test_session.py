from dataclasses import replace

from voicelive_app.session import build_session


def test_agent_mode_session(settings):
    s = build_session(settings).as_dict()
    assert s["modalities"] == ["text", "audio"]
    assert s["input_audio_format"] == s["output_audio_format"] == "pcm16"
    assert s["turn_detection"]["type"] == "azure_semantic_vad_multilingual"
    assert s["input_audio_noise_reduction"]["type"] == "azure_deep_noise_suppression"
    assert s["input_audio_echo_cancellation"]["type"] == "server_echo_cancellation"
    assert "instructions" not in s  # the agent owns its instructions
    assert "voice" not in s  # ...and its voice, unless overridden


def test_overrides_and_model_mode(settings):
    s = build_session(
        replace(settings, mode="model", voice_name="fr-FR-RemyMultilingualNeural", transcription_languages=("fr-FR",))
    ).as_dict()
    assert s["voice"] == {"name": "fr-FR-RemyMultilingualNeural", "type": "azure-standard"}
    assert s["input_audio_transcription"]["language"] == "fr-FR"
    assert s["instructions"]
