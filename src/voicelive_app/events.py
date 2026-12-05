"""Catalogue of the Voice Live events used by the app.

Each entry: direction (client → service, or service → client), a category used for colouring in
the UI, and a one-line explanation. The UI shows every event live; this table documents them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EventInfo:
    direction: str  # "client" (sent by the app) | "server" (received from Voice Live)
    category: str  # session | audio | turn | transcript | response | tool | error
    description: str


CLIENT_EVENTS: dict[str, EventInfo] = {
    "session.update": EventInfo("client", "session", "Configure the session: audio format, VAD, noise, echo, voice"),
    "input_audio_buffer.append": EventInfo("client", "audio", "Stream a microphone chunk (base64 PCM16)"),
    "input_audio_buffer.clear": EventInfo("client", "audio", "Discard buffered input audio"),
    "response.cancel": EventInfo("client", "response", "Stop the response being generated"),
}

SERVER_EVENTS: dict[str, EventInfo] = {
    "session.created": EventInfo("server", "session", "WebSocket session opened"),
    "session.updated": EventInfo("server", "session", "Session configuration applied — start the microphone"),
    "input_audio_buffer.speech_started": EventInfo("server", "turn", "User started speaking — stop playback (barge-in)"),
    "input_audio_buffer.speech_stopped": EventInfo("server", "turn", "End of user turn detected by semantic VAD"),
    "input_audio_buffer.committed": EventInfo("server", "turn", "User audio committed to the conversation"),
    "conversation.item.created": EventInfo("server", "turn", "New conversation item (user or assistant)"),
    "conversation.item.input_audio_transcription.delta": EventInfo(
        "server", "transcript", "Partial transcription of the user"
    ),
    "conversation.item.input_audio_transcription.completed": EventInfo(
        "server", "transcript", "Final transcription of the user turn"
    ),
    "conversation.item.input_audio_transcription.failed": EventInfo("server", "error", "User transcription failed"),
    "conversation.item.truncated": EventInfo("server", "turn", "Assistant audio truncated after an interruption"),
    "response.created": EventInfo("server", "response", "Agent started a response"),
    "response.output_item.added": EventInfo("server", "response", "Output item added to the response"),
    "response.content_part.added": EventInfo("server", "response", "Content part added"),
    "response.audio.delta": EventInfo("server", "audio", "Chunk of synthesized speech (PCM16) — queued for playback"),
    "response.audio.done": EventInfo("server", "audio", "Synthesized speech complete"),
    "response.audio_transcript.delta": EventInfo("server", "transcript", "Partial text of the agent's speech"),
    "response.audio_transcript.done": EventInfo("server", "transcript", "Full text of the agent's answer"),
    "response.text.delta": EventInfo("server", "transcript", "Partial text output"),
    "response.text.done": EventInfo("server", "transcript", "Text output complete"),
    "response.content_part.done": EventInfo("server", "response", "Content part complete"),
    "response.output_item.done": EventInfo("server", "response", "Output item complete"),
    "response.done": EventInfo("server", "response", "Response finished (completed, cancelled or failed)"),
    "response.mcp_call.in_progress": EventInfo("server", "tool", "Agent is calling an MCP tool"),
    "response.mcp_call.completed": EventInfo("server", "tool", "MCP tool call completed"),
    "response.mcp_call.failed": EventInfo("server", "error", "MCP tool call failed"),
    "response.function_call_arguments.done": EventInfo("server", "tool", "Function call arguments ready"),
    "input_audio_buffer.cleared": EventInfo("server", "audio", "Input audio buffer cleared"),
    "mcp_list_tools.in_progress": EventInfo("server", "tool", "Listing the agent's MCP tools"),
    "mcp_list_tools.completed": EventInfo("server", "tool", "MCP tools discovered (dynamic tool discovery)"),
    "mcp_list_tools.failed": EventInfo("server", "error", "MCP tool discovery failed"),
    "warning": EventInfo("server", "error", "Non-fatal warning from the service"),
    "error": EventInfo("server", "error", "Error reported by the service"),
}

UNKNOWN = EventInfo("server", "other", "")


def describe(event_type: str) -> EventInfo:
    return CLIENT_EVENTS.get(event_type) or SERVER_EVENTS.get(event_type) or UNKNOWN
