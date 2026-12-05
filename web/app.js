// Realtime Voice Agent — browser client.
// Mic → AudioWorklet (PCM16 24 kHz) → WebSocket /ws → FastAPI bridge → Azure Voice Live.
// Agent audio chunks come back as binary frames and are scheduled gap-free; a barge-in flushes them.

const $ = (id) => document.getElementById(id);
const OUTPUT_RATE = 24000;

const STATES = {
  idle: ["Ready to connect", "Start a session, then just talk. You can interrupt the agent at any time."],
  connecting: ["Connecting…", "Opening the Voice Live WebSocket and authenticating with Microsoft Entra ID."],
  ready: ["Listening for you", "Speak naturally — semantic VAD detects when your sentence is complete."],
  listening: ["Listening…", "Voice activity detected. Keep talking; pausing briefly will not cut you off."],
  thinking: ["Thinking…", "End of turn detected. The agent is generating its answer."],
  speaking: ["Speaking", "Talk over the agent to interrupt it — playback stops instantly (barge-in)."],
  closed: ["Session ended", "Start a new session to continue."],
  error: ["Something went wrong", ""],
};

const ui = {
  state: "idle",
  ws: null,
  ctx: null,
  stream: null,
  worklet: null,
  analyser: null,
  playHead: 0,
  sources: new Set(),
  muted: false,
  micLevel: 0,
  events: 0,
  lastRow: null,
  bubbles: { user: null, agent: null },
  turns: 0,
};

// ── Config ───────────────────────────────────────────────────────────
async function loadConfig() {
  try {
    const res = await fetch("/api/config");
    const cfg = await res.json();
    if (!res.ok) throw new Error(cfg.error || res.statusText);
    $("pill-mode").textContent = cfg.mode === "agent" ? `agent · ${cfg.agent}` : `model · ${cfg.model}`;
    $("pill-auth").textContent = cfg.auth.startsWith("Microsoft") ? "Entra ID" : "API key";
    $("pill-rec").hidden = !cfg.recording;
    renderKV({
      "WebSocket": cfg.websocket,
      "Resource": cfg.resource,
      "Mode": cfg.mode === "agent" ? "Foundry agent" : "Direct model",
      ...(cfg.mode === "agent"
        ? { "Project": cfg.project, "Agent": `${cfg.agent} (${cfg.agent_version})` }
        : { "Model": cfg.model }),
      "Authentication": cfg.auth,
      "Audio": "PCM16 · 24 kHz · mono",
      "Voice": cfg.voice_override || "from agent configuration",
    });
  } catch (err) {
    showBanner(`Configuration error\n${err.message}`);
    $("btn-session").disabled = true;
  }
}

function renderKV(map, tags = {}) {
  const dl = $("session-kv");
  dl.innerHTML = "";
  for (const [k, v] of Object.entries(map)) {
    if (v === undefined || v === null || v === "") continue;
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    if (tags[k]) {
      const t = document.createElement("span");
      t.className = "tag";
      t.textContent = tags[k];
      dd.appendChild(t);
    }
    dl.append(dt, dd);
  }
}

function applySession(s) {
  const kv = Object.fromEntries([...$("session-kv").querySelectorAll("dt")].map((dt) => [dt.textContent, dt.nextSibling.textContent]));
  const td = s.turn_detection || {};
  Object.assign(kv, {
    "Agent": s.agent?.name ? `${s.agent.name}${s.agent.version ? ` (v${s.agent.version})` : ""}` : kv.Agent,
    "Voice": s.voice?.name || kv.Voice,
    "Turn detection": td.type,
    "Noise suppression": s.input_audio_noise_reduction?.type,
    "Echo cancellation": s.input_audio_echo_cancellation?.type,
    "Transcription": s.input_audio_transcription?.model,
  });
  renderKV(kv, { "Turn detection": "live", "Voice": s.voice?.name ? "live" : undefined });
  if (s.id) $("session-id").textContent = s.id;
}

// ── State ────────────────────────────────────────────────────────────
function setState(state, detail = "") {
  ui.state = state;
  document.body.dataset.state = state;
  const [label, hint] = STATES[state] || [state, ""];
  $("state-label").textContent = label;
  $("state-hint").textContent = state === "error" ? detail : hint;
  const conn = $("pill-conn");
  conn.className = "pill conn " + ({ ready: "on", listening: "on", thinking: "on", speaking: "on", connecting: "busy", error: "err" }[state] || "");
  conn.querySelector("span").textContent = { connecting: "connecting", error: "error", idle: "offline", closed: "offline" }[state] || "live";
  $("btn-interrupt").disabled = state !== "speaking";
}

function showBanner(text, kind = "error") {
  const b = $("banner");
  b.textContent = text;
  b.className = `banner ${kind}`;
  b.hidden = !text;
}

// ── Session lifecycle ────────────────────────────────────────────────
async function start() {
  showBanner("");
  setState("connecting");
  setButton(true);
  try {
    ui.ctx = new AudioContext();
    await ui.ctx.audioWorklet.addModule("/static/audio-worklet.js");
    ui.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    setState("error", `Microphone unavailable: ${err.message}. Use http://localhost (or https) and allow the microphone.`);
    await stop(false);
    return;
  }

  ui.analyser = ui.ctx.createAnalyser();
  ui.analyser.fftSize = 512;
  ui.analyser.connect(ui.ctx.destination);
  ui.playHead = ui.ctx.currentTime;

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ui.ws = new WebSocket(`${proto}://${location.host}/ws`);
  ui.ws.binaryType = "arraybuffer";
  ui.ws.onmessage = (m) => (typeof m.data === "string" ? onMessage(JSON.parse(m.data)) : playChunk(m.data));
  ui.ws.onclose = () => { if (ui.state !== "error") setState("closed"); stop(false); };
}

function startCapture() {
  if (ui.worklet || !ui.ctx) return;
  const source = ui.ctx.createMediaStreamSource(ui.stream);
  ui.worklet = new AudioWorkletNode(ui.ctx, "capture-processor");
  ui.worklet.port.onmessage = ({ data }) => {
    ui.micLevel = ui.muted ? 0 : data.level;
    $("meter-fill").style.width = `${Math.min(100, data.level * 380)}%`;
    if (!ui.muted && ui.ws?.readyState === WebSocket.OPEN) ui.ws.send(data.pcm);
  };
  source.connect(ui.worklet);
  $("btn-mute").disabled = false;
}

async function stop(sendStop = true) {
  if (sendStop && ui.ws?.readyState === WebSocket.OPEN) ui.ws.send(JSON.stringify({ type: "stop" }));
  try { ui.ws?.close(); } catch {}
  ui.ws = null;
  flushPlayback();
  ui.stream?.getTracks().forEach((t) => t.stop());
  ui.stream = null;
  ui.worklet = null;
  try { await ui.ctx?.close(); } catch {}
  ui.ctx = null;
  $("meter-fill").style.width = "0";
  $("btn-mute").disabled = true;
  setButton(false);
}

function setButton(running) {
  const b = $("btn-session");
  b.classList.toggle("danger", running);
  b.querySelector("span").textContent = running ? "End session" : "Start session";
}

// ── Playback ─────────────────────────────────────────────────────────
function playChunk(buf) {
  if (!ui.ctx) return;
  const pcm = new Int16Array(buf);
  const audio = ui.ctx.createBuffer(1, pcm.length, OUTPUT_RATE);
  const ch = audio.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
  const src = ui.ctx.createBufferSource();
  src.buffer = audio;
  src.connect(ui.analyser);
  const at = Math.max(ui.ctx.currentTime + 0.03, ui.playHead);
  src.start(at);
  ui.playHead = at + audio.duration;
  ui.sources.add(src);
  src.onended = () => {
    ui.sources.delete(src);
    if (!ui.sources.size && ui.state === "speaking" && ui.pendingReady) { ui.pendingReady = false; setState("ready"); }
  };
}

function flushPlayback() {
  for (const s of ui.sources) { try { s.stop(); } catch {} }
  ui.sources.clear();
  if (ui.ctx) ui.playHead = ui.ctx.currentTime;
}

// ── Messages from the bridge ─────────────────────────────────────────
function onMessage(msg) {
  switch (msg.kind) {
    case "status":
      if (msg.state === "ready" && ui.state === "connecting") startCapture();
      if (msg.state === "ready" && ui.sources.size) { ui.pendingReady = true; break; } // audio still playing
      ui.pendingReady = false;
      setState(msg.state, msg.detail);
      if (msg.state === "error") showBanner(msg.detail);
      break;
    case "event":
      addEvent(msg);
      break;
    case "session":
      applySession(msg.session || {});
      break;
    case "transcript":
      transcript(msg.role, msg.text, msg.final);
      break;
    case "barge_in":
      flushPlayback();
      if (ui.bubbles.agent) ui.bubbles.agent.classList.add("cut");
      break;
    case "recording":
      showBanner(`Session recorded → ${msg.path}`, "info");
      break;
    case "metrics":
      $("m-latency").textContent = msg.first_audio_ms != null ? `${msg.first_audio_ms} ms` : "—";
      $("m-avg").textContent = msg.avg_first_audio_ms != null ? `${msg.avg_first_audio_ms} ms` : "—";
      $("m-turns").textContent = msg.turns;
      $("m-barge").textContent = msg.interruptions;
      $("m-audio").textContent = `Audio sent ${msg.audio_in_s.toFixed(1)} s · received ${msg.audio_out_s.toFixed(1)} s`;
      break;
  }
}

// ── Transcript ───────────────────────────────────────────────────────
function transcript(role, text, final) {
  if (!text) return;
  const box = $("transcript");
  box.querySelector(".empty")?.remove();
  let b = ui.bubbles[role];
  if (!b) {
    b = document.createElement("div");
    b.className = `bubble ${role}`;
    b.innerHTML = `<span class="who">${role === "user" ? "You" : "Agent"}</span><span class="text"></span>`;
    box.appendChild(b);
    ui.bubbles[role] = b;
    if (role === "user") ui.bubbles.agent = null; // next agent answer opens a new bubble
  }
  b.querySelector(".text").textContent = text;
  b.classList.toggle("partial", !final);
  if (final) {
    ui.bubbles[role] = null;
    if (role === "agent") $("transcript-count").textContent = `${++ui.turns} turn${ui.turns > 1 ? "s" : ""}`;
  }
  box.scrollTop = box.scrollHeight;
}

// ── Live event inspector ─────────────────────────────────────────────
const NOISY = new Set(["response.audio.delta", "input_audio_buffer.append", "response.audio_transcript.delta",
  "conversation.item.input_audio_transcription.delta"]);

function addEvent(e) {
  $("ev-count").textContent = ++ui.events;
  const isAudio = e.type === "response.audio.delta" || e.type === "input_audio_buffer.append";
  if (isAudio && !$("ev-audio").checked) return;

  const list = $("events");
  const last = ui.lastRow;
  if (last && last.dataset.type === e.type && NOISY.has(e.type)) { // coalesce streams of deltas
    const n = Number(last.dataset.n) + 1;
    last.dataset.n = n;
    last.querySelector(".n").textContent = `×${n}`;
    if (e.summary) last.querySelector(".sum").textContent = e.summary;
    return;
  }

  const li = document.createElement("li");
  li.className = `ev ${e.direction} cat-${e.category} flash`;
  li.dataset.type = e.type;
  li.dataset.n = 1;
  li.innerHTML = `
    <div class="row">
      <span class="t">+${(e.t / 1000).toFixed(2)}s</span>
      <span class="dir">${e.direction === "client" ? "↑" : "↓"}</span>
      <span class="type"></span><span class="sum"></span><span class="n"></span>
    </div>
    <div class="detail"><div class="desc"></div><pre></pre></div>`;
  li.querySelector(".type").textContent = e.type;
  li.querySelector(".sum").textContent = e.summary || "";
  li.querySelector(".desc").textContent = e.description || "";
  li.querySelector("pre").textContent = e.payload ? JSON.stringify(e.payload, null, 2) : "(no payload)";
  li.addEventListener("click", () => li.classList.toggle("open"));
  list.appendChild(li);
  ui.lastRow = li;
  while (list.children.length > 400) list.firstChild.remove();
  list.scrollTop = list.scrollHeight;
}

// ── Orb visualisation ────────────────────────────────────────────────
const COLORS = { idle: [100, 116, 139], connecting: [251, 191, 36], ready: [59, 130, 246], listening: [34, 211, 238],
  thinking: [167, 139, 250], speaking: [59, 130, 246], closed: [100, 116, 139], error: [248, 113, 113] };
const orb = $("orb");
const g = orb.getContext("2d");
const freq = new Uint8Array(256);
let smooth = 0;
let color = [...COLORS.idle];

function outputLevel() {
  if (!ui.analyser) return 0;
  ui.analyser.getByteFrequencyData(freq);
  let sum = 0;
  for (let i = 2; i < 80; i++) sum += freq[i];
  return sum / (78 * 255);
}

function draw(ts) {
  const t = ts / 1000;
  const W = orb.width, H = orb.height, cx = W / 2, cy = H / 2;
  const target = COLORS[ui.state] || COLORS.idle;
  color = color.map((c, i) => c + (target[i] - c) * 0.08);
  const [r, gg, b] = color.map(Math.round);

  let level = 0;
  if (ui.state === "speaking") level = outputLevel() * 2.2;
  else if (ui.state === "listening" || ui.state === "ready") level = ui.micLevel * 6;
  else if (ui.state === "thinking") level = 0.18 + 0.12 * Math.sin(t * 5);
  else if (ui.state === "connecting") level = 0.1 + 0.1 * Math.sin(t * 8);
  smooth += (Math.min(level, 1) - smooth) * 0.18;

  g.clearRect(0, 0, W, H);
  const base = W * 0.26;

  // glow
  const glow = g.createRadialGradient(cx, cy, base * 0.4, cx, cy, base * 2.1);
  glow.addColorStop(0, `rgba(${r},${gg},${b},${0.28 + smooth * 0.3})`);
  glow.addColorStop(1, `rgba(${r},${gg},${b},0)`);
  g.fillStyle = glow;
  g.fillRect(0, 0, W, H);

  // rings
  for (let k = 3; k >= 1; k--) {
    g.beginPath();
    const rad = base * (1 + k * 0.14 + smooth * 0.22 * k);
    const pts = 96;
    for (let i = 0; i <= pts; i++) {
      const a = (i / pts) * Math.PI * 2;
      const wob = Math.sin(a * (3 + k) + t * (1.2 + k * 0.4)) * (3 + smooth * 18) + Math.cos(a * 5 - t * 1.7) * smooth * 10;
      const x = cx + Math.cos(a) * (rad + wob), y = cy + Math.sin(a) * (rad + wob);
      i ? g.lineTo(x, y) : g.moveTo(x, y);
    }
    g.strokeStyle = `rgba(${r},${gg},${b},${0.12 + 0.1 * (4 - k)})`;
    g.lineWidth = 2;
    g.stroke();
  }

  // core
  const core = g.createRadialGradient(cx - base * 0.3, cy - base * 0.35, base * 0.1, cx, cy, base * (1 + smooth * 0.15));
  core.addColorStop(0, `rgba(255,255,255,0.95)`);
  core.addColorStop(0.25, `rgba(${r},${gg},${b},0.95)`);
  core.addColorStop(1, `rgba(${Math.round(r * 0.35)},${Math.round(gg * 0.35)},${Math.round(b * 0.55)},1)`);
  g.beginPath();
  g.arc(cx, cy, base * (1 + smooth * 0.15), 0, Math.PI * 2);
  g.fillStyle = core;
  g.fill();

  requestAnimationFrame(draw);
}

// ── Wiring ───────────────────────────────────────────────────────────
$("btn-session").addEventListener("click", () => (ui.ws ? stop(true).then(() => setState("closed")) : start()));
$("btn-mute").addEventListener("click", () => {
  ui.muted = !ui.muted;
  $("btn-mute").classList.toggle("active", ui.muted);
  $("btn-mute").querySelector("span").textContent = ui.muted ? "Unmute" : "Mute";
});
$("btn-interrupt").addEventListener("click", () => ui.ws?.send(JSON.stringify({ type: "interrupt" })));
$("ev-clear").addEventListener("click", () => { $("events").innerHTML = ""; ui.lastRow = null; });

setState("idle");
loadConfig();
requestAnimationFrame(draw);
