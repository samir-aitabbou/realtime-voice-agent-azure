# Realtime Voice Agent on Microsoft Foundry

<p align="left">
  <img alt="Azure Speech Voice Live" src="https://img.shields.io/badge/Azure%20Speech-Voice%20Live-0078D4?style=for-the-badge&logo=microsoftazure&logoColor=white">
  <img alt="Microsoft Foundry" src="https://img.shields.io/badge/Microsoft%20Foundry-Agent%20Service-5C2D91?style=for-the-badge&logo=microsoft&logoColor=white">
  <img alt="Microsoft Entra ID" src="https://img.shields.io/badge/Auth-Microsoft%20Entra%20ID-00A4EF?style=for-the-badge&logo=microsoft&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-WebSocket-009688?style=for-the-badge&logo=fastapi&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-25%20passing-2EA043?style=for-the-badge">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge">
</p>

A real-time, speech-to-speech voice assistant. You talk in the browser, a **Microsoft Foundry agent** answers out loud in under a second, and you can interrupt it mid-sentence like in a phone call. Speech recognition, the language model and neural text-to-speech run as one streaming pipeline in **Azure Speech Voice Live**. The web console shows every protocol event as it happens.

![Live demo: Foundry agent, voice session, streamed answers](docs/media/voice-agent-demo.gif)

Full demo (1 min, recorded live): [docs/media/voice-agent-demo.mp4](docs/media/voice-agent-demo.mp4). It shows the agent in the Microsoft Foundry portal, a live voice session, follow-up questions with the event inspector, an interruption, and a switch to English.

![Realtime Voice Agent console](docs/images/ui.jpg)

---

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Azure services](#azure-services)
- [Authentication and security](#authentication-and-security)
- [The Voice Live protocol: events](#the-voice-live-protocol-events)
- [Session configuration](#session-configuration)
- [The agent, defined as code](#the-agent-defined-as-code)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Running on a remote VM](#running-on-a-remote-vm)
- [Recording and headless tests](#recording-and-headless-tests)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Design decisions](#design-decisions)

---

## What it does

| Capability | How |
|---|---|
| **Natural conversation** | Streaming speech-to-speech: the agent answers before you would finish typing |
| **Barge-in** | Talk over the agent: playback stops instantly and the new question is handled |
| **Smart end of turn** | Semantic, multilingual VAD waits for the *meaning* of your sentence to end, not just for silence |
| **Clean audio** | Server-side deep noise suppression and echo cancellation, plus browser echo cancellation |
| **Any language** | Multilingual transcription and detection: speak French, English, Spanish, and get an answer in the same language |
| **Agent-centric** | Instructions, model and voice settings live in the Foundry agent; the client stays generic |
| **Session recording** | Optional: both sides of the audio, a mixed conversation track, transcript, events and metrics saved per session |
| **Headless testing** | Drive the agent with WAV files instead of a microphone, end to end, and record the result (CI and VM friendly) |
| **Observability** | A live inspector shows every client and server event with its payload, plus first-audio latency, turns and interruptions |
| **Secure by design** | Entra ID tokens on the server; the browser never sees a key or a token |

## Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser (web console)"]
        MIC["Microphone<br/>getUserMedia + echo cancellation"]
        AW["AudioWorklet<br/>resample to PCM16 24 kHz, 50 ms chunks"]
        PB["Playback scheduler<br/>gap-free, flushed on barge-in"]
        UI["Conversation, session,<br/>metrics, live events"]
    end

    subgraph Server["Backend (FastAPI)"]
        WS["/ws endpoint<br/>same-origin check"]
        BR["VoiceLiveBridge<br/>event routing, latency metrics"]
        CR["Credential<br/>Entra ID token or API key"]
    end

    subgraph Azure["Azure"]
        VL["Azure Speech Voice Live<br/>wss://…/voice-live/realtime"]
        AG["Foundry Agent Service<br/>prompt agent + Voice Live metadata"]
        LLM["Azure OpenAI model<br/>gpt-4.1-mini"]
        ENTRA["Microsoft Entra ID"]
    end

    MIC --> AW -->|binary PCM16| WS --> BR
    BR -->|input_audio_buffer.append| VL
    VL -->|response.audio.delta| BR -->|binary PCM16| PB
    BR -->|JSON events| UI
    CR -.->|token for https://ai.azure.com/.default| ENTRA
    BR -.uses.- CR
    VL <--> AG <--> LLM
```

**One conversational turn:**

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant S as FastAPI bridge
    participant V as Voice Live
    participant A as Foundry agent
    B->>S: open /ws
    S->>V: connect(agent_config, Entra token)
    S->>V: session.update (PCM16, semantic VAD, noise, echo)
    V-->>S: session.updated
    S-->>B: status ready, the microphone starts
    loop every 50 ms
        B->>S: PCM16 chunk
        S->>V: input_audio_buffer.append
    end
    V-->>S: input_audio_buffer.speech_started
    V-->>S: input_audio_buffer.speech_stopped (end of turn)
    V-->>S: conversation.item.input_audio_transcription.completed
    V->>A: user turn
    A-->>V: answer text
    V-->>S: response.audio.delta (×N)
    S-->>B: PCM16 chunks, played as they arrive
    V-->>S: response.audio_transcript.done, response.done
    Note over B,V: If the user talks while the agent speaks,<br/>speech_started arrives and the browser flushes playback (barge-in)
```

## Azure services

| Service | Role in this project |
|---|---|
| **Azure Speech in Foundry Tools: Voice Live API** | Real-time WebSocket speech-to-speech: speech recognition, turn detection, noise and echo processing, neural text-to-speech |
| **Microsoft Foundry Agent Service** | Hosts the `voice-agent` prompt agent (instructions plus model) and its Voice Live configuration (agent metadata) |
| **Azure OpenAI in Foundry Models** | The model deployment the agent reasons with (`gpt-4.1-mini` by default) |
| **Azure neural voices (HD)** | `en-US-Ava:DragonHDLatestNeural`, a multilingual high-definition voice; any Azure or custom voice can be configured |
| **Azure Speech recognition** | `azure-speech` input transcription, multilingual, with an optional language list |
| **Microsoft Entra ID** | Keyless authentication through the `DefaultAzureCredential` chain (Azure CLI sign-in locally) |
| **Azure RBAC** | Data-plane roles on the Foundry resource grant access; no secret to distribute |

SDKs: `azure-ai-voicelive` (async Voice Live client), `azure-ai-projects` (Foundry agents), `azure-identity` (Entra ID).

## Authentication and security

| | Microsoft Entra ID (default, `AUTH_MODE=entra`) | API key (`AUTH_MODE=key`) |
|---|---|---|
| Credential | `DefaultAzureCredential` (async), so `az login` locally | `AzureKeyCredential` |
| On the wire | `Authorization: Bearer <token>`, scope `https://ai.azure.com/.default` | `api-key` header on the WebSocket handshake |
| Rights | RBAC role on the Foundry resource: **Cognitive Services User** (Voice Live) / **Azure AI User** (agents) | Anyone holding the key |
| Rotation | Short-lived tokens, nothing to rotate | Manual key rotation |
| Recommended for | Everything, especially production | Quick tests where Entra ID is not available |

Security measures in the code:

- **No credential reaches the browser.** The browser talks only to the FastAPI backend; `/api/config` returns a whitelisted, secret-free view (`Settings.public_view`), and a test enforces it. This also works around a protocol constraint: a browser cannot set the `api-key` header on a WebSocket.
- **Same-origin WebSocket check**, which rejects cross-site pages trying to drive your agent through your browser (cross-site WebSocket hijacking).
- **Bound to `127.0.0.1` by default.** Reach it remotely through an SSH tunnel, not by opening a port.
- **`.env` is git-ignored**; `.env.example` documents every variable without values.

## The Voice Live protocol: events

Every row below appears live in the **Live events** panel (orange arrow: client to service, blue arrow: service to client); click a row to see its JSON payload.

**Client events (sent by the bridge)**

| Event | When |
|---|---|
| `session.update` | Right after connecting: audio format, turn detection, noise suppression, echo cancellation, transcription, optional voice |
| `input_audio_buffer.append` | Every 50 ms of microphone audio (base64 PCM16), shown aggregated once per second |
| `response.cancel` | The user presses *Stop answer* |

**Server events (handled by the bridge)**

| Event | Handling |
|---|---|
| `session.updated` | Session ready: effective configuration shown in the UI, microphone starts |
| `input_audio_buffer.speech_started` | User speaking: state *Listening*. If the agent was talking, this is a **barge-in**: playback is flushed and counted |
| `input_audio_buffer.speech_stopped` | End of turn detected: state *Thinking*, latency timer starts |
| `conversation.item.input_audio_transcription.completed` | User bubble with the final transcript |
| `response.audio.delta` | PCM16 chunk forwarded as a binary frame and played; the first one stops the latency timer |
| `response.audio_transcript.delta` / `.done` | Agent bubble streamed, then finalized |
| `response.done` | Turn complete: metrics updated |
| `error` / `warning` | Shown in red in the inspector and in a banner |

Other events (`response.created`, `conversation.item.created`, `conversation.item.truncated`, MCP tool events...) are displayed with their description from `src/voicelive_app/events.py`.

**Barge-in, end to end.** The service detects your voice and sends `speech_started`; it also stops generating. The client must still **drop the audio it has already buffered**. Otherwise the agent keeps "talking over" you for a second. The bridge sends `barge_in` to the browser, which stops every scheduled audio source at once.

## Session configuration

`src/voicelive_app/session.py` builds the `session.update` payload:

```json
{
  "modalities": ["text", "audio"],
  "input_audio_format": "pcm16",
  "output_audio_format": "pcm16",
  "turn_detection": { "type": "azure_semantic_vad_multilingual" },
  "input_audio_noise_reduction": { "type": "azure_deep_noise_suppression" },
  "input_audio_echo_cancellation": { "type": "server_echo_cancellation" },
  "input_audio_transcription": { "model": "azure-speech" }
}
```

In **agent mode**, instructions and voice belong to the agent, so the client does not send them. `VOICE_NAME` and `TRANSCRIPTION_LANGUAGES` are optional per-client overrides. In **model mode** (`VOICELIVE_MODE=model`), the client connects with `model=` and also sends `instructions`.

| Mode | Endpoint | Connection parameter |
|---|---|---|
| Agent | `wss://<resource>.services.ai.azure.com/voice-live/realtime` | `agent_config = {agent_name, project_name[, agent_version]}` |
| Model | same endpoint | `model = "gpt-4.1-mini"` |

## The agent, defined as code

`agent/voice-agent.yaml` declares the agent's model, its spoken-style instructions (short sentences, no markdown, same language as the user), and its **Voice Live configuration**:

```yaml
voice_live:
  session:
    voice: { name: en-US-Ava:DragonHDLatestNeural, type: azure-standard, temperature: 0.8 }
    input_audio_transcription: { model: azure-speech }
    turn_detection:
      type: azure_semantic_vad
      end_of_utterance_detection: { model: semantic_detection_v1_multilingual }
    input_audio_noise_reduction: { type: azure_deep_noise_suppression }
    input_audio_echo_cancellation: { type: server_echo_cancellation }
```

`make deploy-agent` publishes it with `project.agents.create_version(...)`. Foundry stores the Voice Live JSON in the agent **metadata**, whose values are limited to **512 characters**, so `agent_metadata.chunk_config` splits it across `microsoft.voice-live.configuration`, `….1`, `….2`, and so on. A round-trip test guarantees it reassembles exactly. To change the voice or the personality, edit the YAML and redeploy: no client change and no restart.

## Project structure

```
realtime-voice-agent-azure/
├── agent/
│   └── voice-agent.yaml         Foundry agent and Voice Live configuration (as code)
├── src/voicelive_app/
│   ├── config.py                settings from .env, validation, secret-free public view
│   ├── auth.py                  Entra ID or API key credential factory
│   ├── session.py               session.update builder (audio, VAD, noise, echo, voice)
│   ├── events.py                catalogue of Voice Live events (direction, category, meaning)
│   ├── agent_metadata.py        512-char metadata chunking / reassembly
│   ├── bridge.py                browser-to-Voice Live relay, barge-in, latency metrics
│   ├── recorder.py              session recording: user / agent / mixed WAV, transcript, events
│   ├── server.py                FastAPI: web UI, /api/config, /healthz, /ws
│   └── __main__.py              python -m voicelive_app
├── web/
│   ├── index.html, app.css      console UI (responsive, dark)
│   ├── app.js                   WebSocket client, playback scheduler, orb, event inspector
│   └── audio-worklet.js         microphone capture → PCM16 24 kHz
├── cli/console_client.py        terminal client (PyAudio), same session settings
├── scripts/
│   ├── deploy_agent.py          create a new agent version from the YAML
│   ├── check_setup.py           pre-flight: config, Entra token, agent, Voice Live metadata
│   └── test_conversation.py     headless end-to-end test with WAV turns, recorded
├── tests/                       25 unit tests, no Azure access needed
├── .env.example                 every variable, documented, no values
├── Makefile
└── requirements*.txt
```

## Getting started

### Prerequisites

- An Azure subscription with a **Microsoft Foundry** resource and project in a region that supports Voice Live and Foundry voice agents
- A model deployment (for example `gpt-4.1-mini`)
- The **Cognitive Services User** / **Azure AI User** role on the Foundry resource for your account
- Python 3.11 to 3.13, the Azure CLI, and a browser with a microphone (Chrome, Edge or Firefox)

### 1. Install

```bash
git clone https://github.com/<you>/realtime-voice-agent-azure.git
cd realtime-voice-agent-azure
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env        # Windows: Copy-Item .env.example .env
```

Set `AZURE_VOICELIVE_ENDPOINT` (base URL only: `https://<resource>.services.ai.azure.com/`), `AZURE_VOICELIVE_PROJECT_NAME`, `AZURE_VOICELIVE_AGENT_ID` and `MODEL_DEPLOYMENT_NAME`.

### 3. Sign in and deploy the agent

```bash
az login                    # add --tenant <id> if you have several tenants
make deploy-agent           # python scripts/deploy_agent.py
make check                  # python scripts/check_setup.py
```

The check prints the Entra token scope, the agent's latest version and the Voice Live configuration read back from its metadata. Already have an agent with *Voice mode* enabled in the Foundry portal? Skip the deploy and point `AZURE_VOICELIVE_AGENT_ID` to it.

### 4. Run

```bash
make run                    # PYTHONPATH=src python -m voicelive_app
```

Windows PowerShell without `make`: `$env:PYTHONPATH="src"; python -m voicelive_app`

Open **http://localhost:8000**, click **Start session**, allow the microphone and talk. Use a headset for the best experience.

**Terminal client** (local microphone and speakers):

```bash
pip install -r requirements-cli.txt && make cli
```

## Running on a remote VM

Browsers only give microphone access to secure contexts (`https://` or `localhost`). To keep the backend and the Azure credentials on a VM and use the laptop's microphone, forward the port:

```bash
# on the VM
make run                                    # listens on 127.0.0.1:8000

# on the laptop
ssh -L 8000:localhost:8000 user@my-vm
```

Then open http://localhost:8000 on the laptop. The page counts as `localhost`, so the microphone is allowed; audio flows laptop → tunnel → VM → Azure.

## Recording and headless tests

**Record every web session.** Set `RECORD_SESSIONS=true` in `.env`. A **REC** badge appears in the header, and when the session ends the UI shows where it was saved:

```
recordings/2026-12-05_01-50-12_voice-agent/
├── conversation.wav   user and agent on one timeline: pauses, overlaps and barge-ins as they happened
├── user.wav           microphone audio sent to Voice Live
├── agent.wav          agent speech as played, cut where the user interrupted
├── transcript.md      timestamped transcript
├── events.jsonl       every client / server event with its payload
└── summary.json       turns, interruptions, first-audio latency per turn, audio durations
```

Each audio chunk is placed on the timeline at the moment it was sent or received. Because agent audio arrives faster than real time, a barge-in cuts the agent track at the exact moment you started talking.

**Test without a microphone.** `scripts/test_conversation.py` replaces the browser with a scripted one. Each WAV file is a user turn, streamed in real time and followed by silence so that the semantic VAD detects the end of the turn. The session goes through the same bridge as the UI and is always recorded:

```bash
make test-voice WAV="samples/question1.wav samples/question2.wav"
# or: python scripts/test_conversation.py samples/question1.wav samples/question2.wav --turn-timeout 30
```

```
--- turn: question1.wav (3.2 s) ---
You  : Hi, Adam here. Are you still on for coffee this afternoon?
Agent: …
=== summary ===
turns answered : 1/1
first audio    : [612] ms (avg 612 ms)
recording      : recordings/2026-12-05_02-03-41_voice-agent
```

Any 16-bit WAV works (any sample rate, mono or stereo); it is converted to PCM16 mono 24 kHz. The script exits with code 1 if a turn gets no answer, so it doubles as a deployment smoke test.

## Testing

```bash
pip install -r requirements-dev.txt
make test       # 25 tests
make lint       # ruff
```

The bridge is tested against a fake Voice Live connection and a fake browser socket that replay a full conversation. The tests cover:
- session setup and mic forwarding;
- transcripts, latency metrics, barge-in counting and error surfacing;
- model mode, user cancel and connection failure;
- metadata chunking against the real `agent/voice-agent.yaml`;
- the event catalogue against the SDK's `ServerEventType`;
- the recorder timeline, including the barge-in cut, and the WAV loader;
- the absence of secrets in `/api/config`;
- rejection of cross-site WebSocket connections.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Configuration error … base URL only` | Remove `/api/projects/<name>` from `AZURE_VOICELIVE_ENDPOINT` |
| `Microphone unavailable` | Open the page through `http://localhost` (or https), allow the microphone in the browser |
| `401` / `403` on connect | Run `az login` (with `--tenant` if needed); make sure your account has a data-plane role on the Foundry resource |
| Agent not found | `AZURE_VOICELIVE_AGENT_ID` is case-sensitive; check `make check` |
| The agent answers itself | Use a headset; speakers can feed the agent's voice back into the microphone |
| No *Voice mode* in the portal | The resource region does not support Voice Live agents; create the resource in a supported region |
| `pyaudio` fails to install | Use Python 3.11 to 3.13 (wheels are not yet available for newer releases), or use the web UI |

## Design decisions

- **Backend relay instead of browser-to-Azure.** It keeps credentials server-side, makes Entra ID usable from a static page, and gives one place to log, measure and secure the session.
- **Agent mode by default.** Behaviour (prompt, model, voice, VAD) is versioned in Foundry; several clients can share one agent and pick up changes without redeploying.
- **Binary frames for audio, JSON for everything else.** This avoids base64 overhead between the browser and the backend; the SDK handles base64 towards Voice Live.
- **AudioWorklet with in-worklet resampling.** It works at any device sample rate (44.1 or 48 kHz) and in every major browser, with off-main-thread capture.
- **Async end to end.** The Voice Live SDK is async-only since 1.0; FastAPI WebSockets and the bridge run on the same event loop with no thread hand-offs.

## License

[MIT](LICENSE)
