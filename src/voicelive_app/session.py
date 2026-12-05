"""Voice Live session configuration (the ``session.update`` client event).

In agent mode the agent already carries instructions and its own Voice Live settings (metadata);
the client only sets the audio contract and the conversation mechanics, plus optional overrides.
In model mode the client also provides the instructions.
"""

from __future__ import annotations

from azure.ai.voicelive.models import (
    AudioEchoCancellation,
    AudioInputTranscriptionOptions,
    AudioNoiseReduction,
    AzureSemanticVadMultilingual,
    AzureStandardVoice,
    InputAudioFormat,
    Modality,
    OutputAudioFormat,
    RequestSession,
)

from .config import Settings

SAMPLE_RATE = 24_000  # PCM16 mono, 24 kHz — the format exchanged with the browser


def build_session(settings: Settings) -> RequestSession:
    kwargs: dict = {
        "modalities": [Modality.TEXT, Modality.AUDIO],
        "input_audio_format": InputAudioFormat.PCM16,
        "output_audio_format": OutputAudioFormat.PCM16,
        # Semantic end-of-turn detection: waits for the *meaning* of the sentence to end, not just
        # for silence; interrupts the agent when the user starts talking (barge-in).
        "turn_detection": AzureSemanticVadMultilingual(),
        "input_audio_noise_reduction": AudioNoiseReduction(type="azure_deep_noise_suppression"),
        "input_audio_echo_cancellation": AudioEchoCancellation(),
    }
    transcription = {"model": "azure-speech"}
    if settings.transcription_languages:
        transcription["language"] = ",".join(settings.transcription_languages)
    kwargs["input_audio_transcription"] = AudioInputTranscriptionOptions(transcription)
    if settings.voice_name:
        kwargs["voice"] = AzureStandardVoice(name=settings.voice_name)
    if settings.mode == "model":
        kwargs["instructions"] = settings.instructions
    return RequestSession(**kwargs)


def describe_session(session: RequestSession) -> dict:
    """JSON view of the session sent to the service (displayed in the UI / logs)."""
    return session.as_dict()
