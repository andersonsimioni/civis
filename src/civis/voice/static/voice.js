// CIVIS voice booth — full-duplex client.
// Mic stays open the whole session (echo-cancelled). An energy VAD detects
// when the clerk speaks: each utterance is recorded and sent to the gateway,
// and speaking over the persona stops her audio at once (barge-in).
"use strict";

// ---- tuning (ms / RMS units) ------------------------------------------------
const CALIBRATION_MS = 1000;        // measure room noise before listening
const MIN_SPEECH_RMS = 0.012;       // floor for the speech threshold
const NOISE_MULTIPLIER = 3.2;       // threshold = max(floor, noise * this)
const BARGE_IN_MULTIPLIER = 1.8;    // stricter while the persona is talking (echo leak)
const SPEECH_START_MS = 90;         // sustained energy before an utterance starts
const BARGE_IN_START_MS = 220;      // sustained energy before cutting the persona
const SPEECH_END_MS = 800;          // silence that closes an utterance
const MIN_UTTERANCE_MS = 450;       // shorter blobs are coughs / clicks
const TIMER_AMBER_S = 300;          // 5 min
const TIMER_RED_S = 600;            // 10 min

const $ = (id) => document.getElementById(id);
const ui = {
  orb: $("orb"), state: $("stateLabel"), start: $("startBtn"), ptt: $("pttBtn"),
  captions: $("captions"), actions: $("actionGrid"), finalize: $("finalizeBtn"),
  timer: $("timer"), ticket: $("ticketChip"), avatar: $("personaAvatar"),
  name: $("personaName"), title: $("scenarioTitle"), turnFill: $("turnFill"), turnBar: $("turnBar"),
  docOverlay: $("docOverlay"), docBody: $("docBody"), docClose: $("docClose"),
  verdictOverlay: $("verdictOverlay"), verdictBody: $("verdictBody"),
  typedForm: $("typedForm"), typedInput: $("typedInput"), toast: $("toast"), latency: $("latencyChip"),
};

const session = { id: null, ws: null, maxTurns: 12, startedAt: null, reviewUrl: null, ended: false,
  closed: false, finalizing: false };
const audio = { ctx: null, stream: null, analyser: null, playbackGain: null, playbackAnalyser: null,
  sources: new Set(), nextStart: 0, muted: false };
// First byte of each binary frame from the gateway (see gateway.AUDIO_FRAME_*).
const FRAME_PCM = 1;            // raw 16-bit mono PCM chunk, streamed
const FRAME_MP3 = 2;            // one whole MP3 sentence
const PCM_SAMPLE_RATE = 24000;  // OpenAI "pcm" speech format
const PLAYBACK_LEAD_S = 0.08;   // small cushion against network jitter
// Latency shown to the trainee: from the end of their speech (or the action
// click) to the first sound of the reply.
const latency = { cueAt: null, measured: false };
const vad = { mode: "vad", noise: 0, calibrated: false, speaking: false, aboveSince: 0, belowSince: 0,
  recorder: null, chunks: [], startedAt: 0, pttHeld: false };
let personaBubble = null;
let personaThinking = false;

// ---- helpers ----------------------------------------------------------------
function setState(state, label) {
  ui.orb.dataset.state = state;
  if (label) ui.state.textContent = label;
}
function toast(message) {
  ui.toast.textContent = message;
  ui.toast.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { ui.toast.hidden = true; }, 6000);
}
function clearEmptyCaption() {
  const empty = ui.captions.querySelector(".caption-empty");
  if (empty) empty.remove();
}
function addBubble(kind, who, text) {
  clearEmptyCaption();
  const bubble = document.createElement("div");
  bubble.className = `bubble ${kind}`;
  const label = document.createElement("div");
  label.className = "who";
  label.textContent = who;
  const body = document.createElement("span");
  body.className = "text";
  body.textContent = text;
  bubble.append(label, body);
  ui.captions.append(bubble);
  ui.captions.scrollTop = ui.captions.scrollHeight;
  return bubble;
}
function isPersonaSpeaking() { return audio.sources.size > 0; }

// ---- session bootstrap ------------------------------------------------------
async function createSession() {
  const scenarioId = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop());
  const params = new URLSearchParams(location.search);
  const response = await fetch("/api/sessions", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario_id: scenarioId, ticket_code: params.get("ticket"),
      agent_name: params.get("agent") }),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.detail || `Falha ao criar sessão (${response.status})`);
  }
  const info = await response.json();
  session.id = info.session_id;
  session.maxTurns = info.max_turns;
  session.reviewUrl = info.review_url;
  ui.avatar.textContent = info.avatar;
  ui.name.textContent = info.persona_name;
  ui.title.textContent = info.scenario_title;
  ui.turnBar.setAttribute("aria-valuemax", String(info.max_turns));
  if (info.ticket_code) { ui.ticket.hidden = false; ui.ticket.textContent = `🎫 Senha ${info.ticket_code}`; }
  renderActions(info.actions);
  document.title = `CIVIS · ${info.persona_name}`;
}

function connectSocket() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${scheme}://${location.host}/api/sessions/${session.id}/ws`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = (event) => {
    if (event.data instanceof ArrayBuffer) { handleAudioFrame(event.data); return; }
    handleServerMessage(JSON.parse(event.data));
  };
  ws.onclose = () => { if (!session.ended) toast("Conexão com o gateway de voz caiu. Recarregue a página."); };
  session.ws = ws;
  return new Promise((resolve) => { ws.onopen = resolve; });
}

function send(payload) {
  if (session.ws && session.ws.readyState === WebSocket.OPEN) session.ws.send(JSON.stringify(payload));
}

// ---- server events ----------------------------------------------------------
function handleServerMessage(message) {
  switch (message.type) {
    case "agent_text":
      addBubble("agent", "Você · atendente", message.text);
      audio.muted = false;
      personaThinking = true;
      setState("thinking", "A pessoa está pensando…");
      break;
    case "reaction_start":
      audio.muted = false;
      personaThinking = true;
      setState("thinking", `${ui.name.textContent} está reagindo…`);
      break;
    case "service_closed":
      closeService();
      break;
    case "persona_delta":
      if (!personaBubble) personaBubble = addBubble("persona live", ui.name.textContent, "");
      personaBubble.querySelector(".text").textContent += message.delta;
      ui.captions.scrollTop = ui.captions.scrollHeight;
      break;
    case "persona_sentence":
      break; // the matching MP3 arrives as the next binary frame
    case "turn_done":
      finishPersonaBubble(message);
      updateTurns(message.turn_count);
      renderActions(message.actions);
      showTimings(message.timings);
      personaThinking = false;
      if (session.closed) { maybeAutoFinalize(); break; }
      if (!isPersonaSpeaking()) setState("listening", listeningLabel());
      if (message.turn_count >= session.maxTurns) toast("Limite de turnos atingido — encerre para ver a avaliação.");
      break;
    case "stt_empty":
      setState(isPersonaSpeaking() ? "persona" : "listening", "Não entendi — pode repetir?");
      break;
    case "action_done":
      addActionBubble(message.label, message.document_html);
      renderActions(message.actions);
      if (message.document_html) openDocument(message.document_html);
      break;
    case "max_turns":
      toast("Limite de turnos atingido — encerre para ver a avaliação.");
      break;
    case "judging":
      ui.verdictOverlay.hidden = false;
      break;
    case "verdict":
      showVerdict(message);
      break;
    case "error":
      toast(message.message);
      if (personaThinking) { personaThinking = false; setState("listening", listeningLabel()); }
      break;
    default:
      break;
  }
}

function finishPersonaBubble(message) {
  if (!personaBubble) personaBubble = addBubble("persona", ui.name.textContent, message.persona_text || "");
  personaBubble.classList.remove("live");
  if (message.interrupted) {
    personaBubble.classList.add("interrupted");
    const text = (message.persona_text || "").replace("[interrompida pelo atendente]", "").trim();
    personaBubble.querySelector(".text").textContent = text || "…";
    const cut = document.createElement("span");
    cut.className = "cut";
    cut.textContent = "✂ interrompida";
    personaBubble.append(cut);
  }
  personaBubble = null;
}

function updateTurns(count) {
  const pct = Math.min(100, Math.round((100 * count) / Math.max(session.maxTurns, 1)));
  ui.turnFill.style.width = `${pct}%`;
  ui.turnBar.setAttribute("aria-valuenow", String(count));
}

function renderActions(actions) {
  ui.actions.replaceChildren();
  for (const action of actions || []) {
    const button = document.createElement("button");
    button.className = "action-btn";
    button.disabled = action.locked || session.ended;
    button.textContent = action.label;
    const hint = document.createElement("small");
    hint.textContent = action.locked
      ? `Confirme antes: ${action.missing.join(", ")}`
      : action.description || "";
    button.append(hint);
    button.addEventListener("click", () => {
      if (session.closed) return;
      if (isPersonaSpeaking()) bargeIn();
      startLatencyClock();
      send({ type: "action", id: action.id });
    });
    ui.actions.append(button);
  }
}

function addActionBubble(label, documentHtml) {
  const bubble = addBubble("action", "Ação registrada", label);
  if (documentHtml) {
    const view = document.createElement("button");
    view.textContent = "ver documento";
    view.addEventListener("click", () => openDocument(documentHtml));
    bubble.append(view);
  }
}

function openDocument(html) {
  ui.docBody.innerHTML = html; // server-rendered, every value HTML-escaped
  ui.docOverlay.hidden = false;
  ui.docClose.focus();
}
ui.docClose.addEventListener("click", () => { ui.docOverlay.hidden = true; });
ui.docOverlay.addEventListener("click", (event) => { if (event.target === ui.docOverlay) ui.docOverlay.hidden = true; });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") ui.docOverlay.hidden = true; });

// ---- persona audio playback -------------------------------------------------
async function handleAudioFrame(frame) {
  if (session.ended || audio.muted) return;
  const kind = new Uint8Array(frame, 0, 1)[0];
  const payload = frame.slice(1);
  markFirstSound();
  if (kind === FRAME_PCM) { schedule(pcmToBuffer(payload)); return; }
  if (kind === FRAME_MP3) {
    try { schedule(await audio.ctx.decodeAudioData(payload)); } catch { /* corrupt sentence: skip */ }
  }
}

function pcmToBuffer(arrayBuffer) {
  const samples = new Int16Array(arrayBuffer);
  const buffer = audio.ctx.createBuffer(1, samples.length, PCM_SAMPLE_RATE);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i += 1) channel[i] = samples[i] / 32768;
  return buffer;
}

function schedule(buffer) {
  if (!buffer || buffer.length === 0 || audio.muted) return;
  const source = audio.ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(audio.playbackGain);
  // Back-to-back chunks are scheduled sample-exact after each other, so a
  // streamed sentence plays gapless; after silence we add a small cushion.
  const startAt = Math.max(audio.ctx.currentTime + PLAYBACK_LEAD_S, audio.nextStart);
  source.start(startAt);
  audio.nextStart = startAt + buffer.duration;
  audio.sources.add(source);
  if (!session.closed) setState("persona", `${ui.name.textContent} está falando — pode interromper`);
  source.onended = () => {
    audio.sources.delete(source);
    if (isPersonaSpeaking()) return;
    if (session.closed) { maybeAutoFinalize(); return; }
    if (!vad.speaking) {
      setState(personaThinking ? "thinking" : "listening", personaThinking ? "A pessoa está pensando…" : listeningLabel());
    }
  };
}

function stopPersonaAudio() {
  for (const source of audio.sources) { try { source.stop(); } catch { /* already stopped */ } }
  audio.sources.clear();
  audio.nextStart = 0;
}

// ---- latency + end of service ----------------------------------------------------
function startLatencyClock() { latency.cueAt = performance.now(); latency.measured = false; }

function markFirstSound() {
  if (latency.measured || latency.cueAt === null) return;
  latency.measured = true;
  const seconds = (performance.now() - latency.cueAt) / 1000;
  ui.latency.hidden = false;
  ui.latency.textContent = `⚡ ${seconds.toFixed(1).replace(".", ",")} s`;
}

function showTimings(timings) {
  if (!timings) return;
  const parts = [];
  if (timings.stt_ms != null) parts.push(`transcrição ${timings.stt_ms} ms`);
  if (timings.first_audio_ms != null) parts.push(`1º áudio ${timings.first_audio_ms} ms`);
  if (timings.reply_ms != null) parts.push(`resposta ${timings.reply_ms} ms`);
  ui.latency.title = `Do fim da sua fala até a primeira palavra da pessoa. Servidor: ${parts.join(" · ")}`;
}

function closeService() {
  if (session.closed) return;
  session.closed = true;
  endUtterance();
  ui.typedInput.disabled = true;
  ui.ptt.hidden = true;
  ui.actions.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  setState("idle", "Atendimento encerrado — preparando sua avaliação…");
  maybeAutoFinalize();
}

function maybeAutoFinalize() {
  // Let the goodbye finish playing, then hand over to the judge.
  if (!session.closed || session.finalizing || personaThinking || isPersonaSpeaking()) return;
  session.finalizing = true;
  setTimeout(() => {
    ui.finalize.disabled = true;
    ui.verdictOverlay.hidden = false;
    send({ type: "finalize" });
  }, 700);
}

// ---- microphone, VAD and recording ------------------------------------------
async function openMicrophone() {
  audio.ctx = new AudioContext();
  audio.stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const micSource = audio.ctx.createMediaStreamSource(audio.stream);
  audio.analyser = audio.ctx.createAnalyser();
  audio.analyser.fftSize = 1024;
  micSource.connect(audio.analyser);
  audio.playbackGain = audio.ctx.createGain();
  audio.playbackAnalyser = audio.ctx.createAnalyser();
  audio.playbackAnalyser.fftSize = 512;
  audio.playbackGain.connect(audio.playbackAnalyser);
  audio.playbackAnalyser.connect(audio.ctx.destination);
}

function rms(analyser) {
  const samples = new Float32Array(analyser.fftSize);
  analyser.getFloatTimeDomainData(samples);
  let sum = 0;
  for (const value of samples) sum += value * value;
  return Math.sqrt(sum / samples.length);
}

function preferredMime() {
  const options = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm"];
  return options.find((type) => window.MediaRecorder && MediaRecorder.isTypeSupported(type)) || "";
}

function startUtterance() {
  if (session.closed) return;  // the goodbye is playing; nothing left to say
  vad.speaking = true;
  vad.startedAt = performance.now();
  vad.chunks = [];
  const mime = preferredMime();
  vad.recorder = new MediaRecorder(audio.stream, mime ? { mimeType: mime } : undefined);
  vad.recorder.ondataavailable = (event) => { if (event.data.size) vad.chunks.push(event.data); };
  vad.recorder.onstop = () => {
    const duration = performance.now() - vad.startedAt;
    if (session.closed || duration < MIN_UTTERANCE_MS || !vad.chunks.length) return;
    const blob = new Blob(vad.chunks, { type: vad.recorder.mimeType || "audio/webm" });
    startLatencyClock();
    send({ type: "audio", mime: blob.type });
    blob.arrayBuffer().then((data) => session.ws.send(data));
    setState("thinking", "Transcrevendo sua fala…");
  };
  vad.recorder.start();
  setState("user", "Ouvindo você…");
}

function endUtterance() {
  vad.speaking = false;
  if (vad.recorder && vad.recorder.state !== "inactive") vad.recorder.stop();
}

function bargeIn() {
  if (session.closed) return;
  stopPersonaAudio();
  send({ type: "interrupt" });
}

function vadLoop() {
  if (session.ended) return;
  const now = performance.now();
  const micLevel = rms(audio.analyser);
  const playLevel = rms(audio.playbackAnalyser);
  const visual = vad.speaking ? micLevel * 9 : playLevel * 6;
  ui.orb.style.setProperty("--level", Math.min(1, visual).toFixed(3));

  if (!vad.calibrated) {
    vad.noise = vad.noise ? vad.noise * 0.9 + micLevel * 0.1 : micLevel;
    if (now - session.startedAt > CALIBRATION_MS) { vad.calibrated = true; setState("listening", listeningLabel()); }
    requestAnimationFrame(vadLoop);
    return;
  }

  if (vad.mode === "vad") {
    const personaTalking = isPersonaSpeaking();
    const threshold = Math.max(MIN_SPEECH_RMS, vad.noise * NOISE_MULTIPLIER) * (personaTalking ? BARGE_IN_MULTIPLIER : 1);
    if (micLevel > threshold) {
      vad.belowSince = 0;
      vad.aboveSince = vad.aboveSince || now;
      const needed = personaTalking ? BARGE_IN_START_MS : SPEECH_START_MS;
      if (!vad.speaking && now - vad.aboveSince >= needed) {
        if (personaTalking) bargeIn();
        startUtterance();
      }
    } else {
      vad.aboveSince = 0;
      if (!vad.speaking) vad.noise = vad.noise * 0.995 + micLevel * 0.005; // slow drift tracking
      if (vad.speaking) {
        vad.belowSince = vad.belowSince || now;
        if (now - vad.belowSince >= SPEECH_END_MS) endUtterance();
      }
    }
  }
  requestAnimationFrame(vadLoop);
}

function listeningLabel() {
  return vad.mode === "vad" ? "Pode falar — estou ouvindo" : "Segure Espaço (ou o botão) para falar";
}

// ---- push-to-talk -------------------------------------------------------------
function pttDown() {
  if (vad.mode !== "ptt" || vad.pttHeld || session.ended) return;
  vad.pttHeld = true;
  ui.ptt.classList.add("held");
  if (isPersonaSpeaking()) bargeIn();
  startUtterance();
}
function pttUp() {
  if (!vad.pttHeld) return;
  vad.pttHeld = false;
  ui.ptt.classList.remove("held");
  endUtterance();
}
ui.ptt.addEventListener("pointerdown", pttDown);
ui.ptt.addEventListener("pointerup", pttUp);
ui.ptt.addEventListener("pointerleave", pttUp);
document.addEventListener("keydown", (event) => {
  if (event.code === "Space" && document.activeElement !== ui.typedInput && !event.repeat) { event.preventDefault(); pttDown(); }
});
document.addEventListener("keyup", (event) => { if (event.code === "Space") pttUp(); });

document.querySelectorAll(".mode").forEach((button) => {
  button.addEventListener("click", () => {
    vad.mode = button.dataset.mode;
    document.querySelectorAll(".mode").forEach((other) => {
      other.classList.toggle("on", other === button);
      other.setAttribute("aria-checked", String(other === button));
    });
    ui.ptt.hidden = vad.mode !== "ptt" || !session.id;
    if (vad.speaking && vad.mode === "ptt") endUtterance();
    if (vad.calibrated) setState("listening", listeningLabel());
  });
});

// ---- typed fallback, timer, finalize ------------------------------------------
ui.typedForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = ui.typedInput.value.trim();
  if (!text || session.ended || session.closed) return;
  if (isPersonaSpeaking()) bargeIn();
  startLatencyClock();
  send({ type: "text", text });
  ui.typedInput.value = "";
});

function tickTimer() {
  if (!session.startedAt || session.ended) return;
  const seconds = Math.floor((performance.now() - session.startedAt) / 1000);
  const mm = String(Math.floor(seconds / 60)).padStart(2, "0");
  const ss = String(seconds % 60).padStart(2, "0");
  ui.timer.textContent = `${mm}:${ss}`;
  ui.timer.dataset.phase = seconds >= TIMER_RED_S ? "red" : seconds >= TIMER_AMBER_S ? "amber" : "green";
}
setInterval(tickTimer, 1000);

ui.finalize.addEventListener("click", () => {
  stopPersonaAudio();
  endUtterance();
  ui.finalize.disabled = true;
  ui.verdictOverlay.hidden = false;
  send({ type: "finalize" });
});

const SCORE_COLORS = { 0: "#b3261e", 1: "#c2410c", 2: "#c97a12", 3: "#a8801f", 4: "#2f8a5b", 5: "#0f8a6f" };
const CRITERION_LABELS = {
  fact_verification: "Verificação de dados", data_protection: "Proteção de dados",
  protocol_adherence: "Aderência ao protocolo", communication: "Comunicação",
};

function showVerdict(message) {
  session.ended = true;
  stopPersonaAudio();
  if (audio.stream) audio.stream.getTracks().forEach((track) => track.stop());
  setState("idle", "Atendimento encerrado");
  ui.verdictBody.replaceChildren();
  if (!message.verdict) {
    const error = document.createElement("p");
    error.textContent = message.error || "Não foi possível avaliar a sessão.";
    ui.verdictBody.append(error, verdictLinks(message.review_url));
    return;
  }
  const criteria = message.verdict.criteria || [];
  const mean = criteria.reduce((total, c) => total + c.score, 0) / Math.max(criteria.length, 1);
  const ring = document.createElement("div");
  ring.className = "verdict-ring";
  ring.style.setProperty("--pct", String(Math.round((100 * mean) / 5)));
  ring.style.setProperty("--ring", SCORE_COLORS[Math.round(mean)] || "#0f8a6f");
  ring.innerHTML = `<div><b>${mean.toFixed(1).replace(".", ",")}</b><span>de 5</span></div>`;
  const tiles = document.createElement("div");
  tiles.className = "verdict-tiles";
  for (const criterion of criteria) {
    const tile = document.createElement("div");
    tile.className = "verdict-tile";
    const score = document.createElement("b");
    score.style.color = SCORE_COLORS[criterion.score] || "#11264a";
    score.textContent = `${criterion.score}/5`;
    const label = document.createElement("span");
    label.textContent = CRITERION_LABELS[criterion.criterion] || criterion.criterion;
    tile.append(score, label);
    tiles.append(tile);
  }
  const summary = document.createElement("div");
  summary.className = "verdict-summary";
  summary.textContent = message.verdict.overall_summary || "";
  ui.verdictBody.append(ring, tiles, summary, verdictLinks(message.review_url));
}

function verdictLinks(reviewUrl) {
  const row = document.createElement("div");
  row.className = "verdict-actions";
  const review = document.createElement("a");
  review.href = reviewUrl;
  review.target = "_blank";
  review.rel = "noopener";
  review.className = "btn btn-dark";
  review.textContent = "Ver correção completa com citações";
  const again = document.createElement("a");
  again.href = location.pathname;
  again.className = "btn btn-light";
  again.textContent = "Novo atendimento";
  row.append(review, again);
  return row;
}

// ---- start ----------------------------------------------------------------------
ui.start.addEventListener("click", async () => {
  ui.start.disabled = true;
  setState("thinking", "Abrindo microfone…");
  try {
    await openMicrophone();
    await createSession();
    await connectSocket();
  } catch (error) {
    ui.start.disabled = false;
    setState("idle", "Não foi possível começar");
    toast(error.name === "NotAllowedError"
      ? "Permita o acesso ao microfone para treinar por voz."
      : error.message);
    return;
  }
  session.startedAt = performance.now();
  ui.start.hidden = true;
  ui.ptt.hidden = vad.mode !== "ptt";
  ui.finalize.disabled = false;
  setState("listening", "Calibrando o ruído da sala…");
  requestAnimationFrame(vadLoop);
});
