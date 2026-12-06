"""
Full-duplex voice gateway for CIVIS training sessions (FastAPI + WebSocket).

Run:  python -m civis voice            (serves http://127.0.0.1:8602)
Open: http://127.0.0.1:8602/voz/<scenario_id>?ticket=P-007

Streamlit is request/response and cannot hold a live audio channel, so voice
runs here. The persona is still driven by the same SessionOrchestrator (FSM,
selective facts, action gating) through civis.session.live_session, and the
session is written to the same folder the chat uses, so the verdict, replay
and supervisor pages work unchanged.

Protocol on /api/sessions/{id}/ws
  client -> server  JSON {"type":"audio","mime":"audio/webm"} then one binary
                    frame with a whole utterance; {"type":"text","text":...};
                    {"type":"interrupt"} (barge-in); {"type":"action","id":...};
                    {"type":"finalize"}
  server -> client  {"type":"agent_text"}, {"type":"persona_delta"} (captions),
                    {"type":"persona_sentence"} + binary MP3 per sentence,
                    {"type":"turn_done"}, {"type":"action_done"},
                    {"type":"verdict"}, {"type":"error"}

Barge-in: the browser keeps the mic open (echo-cancelled). When the clerk
starts talking over the persona it stops playback and sends "interrupt"; the
server stops sending audio, and the transcript keeps only what the persona
actually got to say, tagged as interrupted, so the judge can weigh it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from civis.session.live_session import (
    ActionLockedError,
    LiveSession,
    UnknownActionError,
    action_states,
    execute_action,
    finalize_session,
    record_persona_turn,
    start_live_session,
)
from civis.voice.speech import (
    OpenAISpeech,
    PersonaVoice,
    persona_voice,
    split_ready_sentences,
    voice_for_emotion,
)
from civis.web.document_view import has_structured_fields, render_document_html

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_SESSIONS_DIR = Path("data/sessions")
DEFAULT_APP_URL = "http://localhost:8501"
INTERRUPTED_MARK = "[interrompida pelo atendente]"
# First byte of every binary WebSocket frame: how to play the rest.
AUDIO_FRAME_PCM = 1   # raw PCM chunk (24 kHz, 16-bit mono), streamed
AUDIO_FRAME_MP3 = 2   # one whole MP3 sentence

# Persona avatars, mirroring the chat page.
_PERSONA_AVATARS = {"confused": "🧓", "aggressive": "😤", "fraudster": "🕴️"}


class CreateSessionRequest(BaseModel):
    scenario_id: str
    ticket_code: str | None = None
    agent_name: str | None = None


@dataclass
class TurnRun:
    """One persona reply in flight; `cancelled` flips on barge-in."""

    cancelled: bool = False
    spoken: list[str] = field(default_factory=list)


@dataclass
class VoiceSession:
    live: LiveSession
    voice: PersonaVoice
    turn_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    current_turn: TurnRun | None = None


def _sessions_dir() -> Path:
    return Path(os.environ.get("CIVIS_SESSIONS_DIR", str(DEFAULT_SESSIONS_DIR)))


def _default_provider_factory(role_key: str):
    from civis.cli.wiring import build_provider_from_config, load_or_default_config

    config, _source = load_or_default_config()
    return build_provider_from_config(config, role_key)


def create_app(provider_factory=None, speech: Any | None = None) -> FastAPI:
    """
    Build the gateway. Tests pass fake providers and a fake speech client;
    production uses the user's config.toml and OpenAI audio.
    """
    from civis.cli.wiring import DEFAULT_JUDGE_KEY, DEFAULT_PERSONA_KEY

    factory = provider_factory or _default_provider_factory
    app = FastAPI(title="CIVIS voice gateway")
    app.state.sessions: dict[str, VoiceSession] = {}
    app.state.speech = speech
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def revalidate_booth_assets(request: Request, call_next):
        # Without Cache-Control the browser keeps voice.js for hours by its own
        # heuristics; an old client against a newer server (e.g. MP3 decoder
        # receiving PCM frames) plays nothing. Revalidating costs one 304.
        response = await call_next(request)
        if request.url.path.startswith(("/static/", "/voz/")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    def get_speech():
        if app.state.speech is None:
            app.state.speech = OpenAISpeech()
        return app.state.speech

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/voz/{scenario_id}")
    def voice_page(scenario_id: str) -> HTMLResponse:
        # Stamp asset URLs with their mtime so a changed voice.js/voice.css is
        # a new URL: browsers holding an old copy cannot reuse it.
        html = (STATIC_DIR / "voice.html").read_text(encoding="utf-8")
        for asset in ("voice.js", "voice.css"):
            version = int((STATIC_DIR / asset).stat().st_mtime)
            html = html.replace(f"/static/{asset}\"", f"/static/{asset}?v={version}\"")
        return HTMLResponse(html)

    @app.post("/api/sessions")
    def create_session(request: CreateSessionRequest) -> JSONResponse:
        try:
            get_speech()
            live = start_live_session(
                request.scenario_id,
                persona_provider=factory(DEFAULT_PERSONA_KEY),
                judge_provider=factory(DEFAULT_JUDGE_KEY),
                output_dir=_sessions_dir(),
                channel="voice",
                agent_name=request.agent_name,
                ticket_code=request.ticket_code,
            )
        except FileNotFoundError as exc:
            raise HTTPException(404, f"Cenário não encontrado: {request.scenario_id}") from exc
        except Exception as exc:  # noqa: BLE001 - surface any startup failure to the page
            raise HTTPException(500, f"Não foi possível iniciar a sessão de voz: {exc}") from exc
        persona = live.scenario.persona
        app.state.sessions[live.session_id] = VoiceSession(
            live=live, voice=persona_voice(persona.name, persona.kind.value)
        )
        return JSONResponse(
            {
                "session_id": live.session_id,
                "scenario_title": live.scenario.title,
                "persona_name": persona.name,
                "persona_kind": persona.kind.value,
                "avatar": _PERSONA_AVATARS.get(persona.kind.value, "🙂"),
                "icon": live.scenario.card_icon or "🏛️",
                "ticket_code": request.ticket_code,
                "max_turns": live.max_turns,
                "actions": action_states(live),
                "review_url": _review_url(live.session_id),
            }
        )

    @app.websocket("/api/sessions/{session_id}/ws")
    async def session_socket(websocket: WebSocket, session_id: str) -> None:
        await websocket.accept()
        voice_session = app.state.sessions.get(session_id)
        if voice_session is None:
            await websocket.send_json({"type": "error", "message": "Sessão não encontrada."})
            await websocket.close()
            return
        await websocket.send_json({"type": "ready"})
        pending_mime = "audio/webm"
        background: set[asyncio.Task] = set()

        def spawn(coro) -> None:
            task = asyncio.create_task(coro)
            background.add(task)
            task.add_done_callback(background.discard)

        try:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    spawn(_handle_utterance(websocket, voice_session, get_speech(),
                                            message["bytes"], pending_mime))
                    continue
                data = _parse_json(message.get("text"))
                kind = data.get("type")
                if kind == "audio":
                    pending_mime = str(data.get("mime") or "audio/webm")
                elif kind == "text":
                    text = str(data.get("text", "")).strip()
                    if text:
                        spawn(_run_turn(websocket, voice_session, get_speech(), agent_text=text))
                elif kind == "interrupt":
                    if voice_session.current_turn is not None:
                        voice_session.current_turn.cancelled = True
                elif kind == "action":
                    spawn(_handle_action(
                        websocket, voice_session, get_speech(), str(data.get("id", ""))
                    ))
                elif kind == "finalize":
                    spawn(_handle_finalize(websocket, voice_session))
        except WebSocketDisconnect:
            pass
        finally:
            for task in background:
                task.cancel()

    return app


def _review_url(session_id: str) -> str:
    base = os.environ.get("CIVIS_APP_URL", DEFAULT_APP_URL).rstrip("/")
    return f"{base}/past_sessions?session={session_id}"


def _parse_json(text: str | None) -> dict[str, Any]:
    import json

    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


async def _handle_utterance(
    websocket: WebSocket, session: VoiceSession, speech: Any, audio: bytes, mime: str
) -> None:
    started = time.perf_counter()
    try:
        text = await asyncio.to_thread(speech.transcribe, audio, mime)
    except Exception as exc:  # noqa: BLE001 - report STT failures to the page
        await websocket.send_json({"type": "error", "message": f"Falha na transcrição: {exc}"})
        return
    if not text:
        await websocket.send_json({"type": "stt_empty"})
        return
    stt_ms = int((time.perf_counter() - started) * 1000)
    await _run_turn(websocket, session, speech, agent_text=text, stt_ms=stt_ms)


def _streaming_tts_enabled(speech: Any) -> bool:
    """PCM streaming when the speech client supports it and it is not disabled."""
    return os.environ.get("CIVIS_TTS_STREAM", "1") != "0" and hasattr(speech, "synthesize_stream")


async def _run_turn(
    websocket: WebSocket,
    session: VoiceSession,
    speech: Any,
    *,
    agent_text: str | None = None,
    react_to: str | None = None,
    stt_ms: int | None = None,
) -> None:
    """
    One persona reply, streamed as captions + audio, triggered either by the
    clerk's words (agent_text) or by a counter action (react_to).
    """
    async with session.turn_lock:
        live = session.live
        orchestrator = live.orchestrator
        if agent_text is not None:
            if orchestrator.service_closed:
                await websocket.send_json({"type": "service_closed"})
                return
            if live.persona_turn_count >= live.max_turns:
                await websocket.send_json({"type": "max_turns"})
                return
        turn = TurnRun()
        session.current_turn = turn
        started = time.perf_counter()
        first_audio_ms: int | None = None
        if agent_text is not None:
            await websocket.send_json({"type": "agent_text", "text": agent_text})
        else:
            await websocket.send_json({"type": "reaction_start"})

        loop = asyncio.get_running_loop()
        deltas: asyncio.Queue = asyncio.Queue()
        audio_jobs: asyncio.Queue = asyncio.Queue()
        streaming = _streaming_tts_enabled(speech)

        def produce() -> None:
            try:
                stream = (
                    orchestrator.run_agent_turn_streaming(agent_text)
                    if agent_text is not None
                    else orchestrator.react_to_action_streaming(react_to or "")
                )
                for delta in stream:
                    loop.call_soon_threadsafe(deltas.put_nowait, ("delta", delta))
                loop.call_soon_threadsafe(deltas.put_nowait, ("done", None))
            except Exception as exc:  # noqa: BLE001 - forwarded to the page below
                loop.call_soon_threadsafe(deltas.put_nowait, ("error", str(exc)))

        def current_voice() -> PersonaVoice:
            # Read at synthesis time: the FSM may have just moved the emotion.
            return voice_for_emotion(session.voice, orchestrator.state.emotion.value)

        def start_pcm_stream(sentence: str) -> asyncio.Queue:
            chunks: asyncio.Queue = asyncio.Queue()
            voice = current_voice()

            def pump() -> None:
                try:
                    for chunk in speech.synthesize_stream(sentence, voice):
                        if turn.cancelled:
                            break
                        loop.call_soon_threadsafe(chunks.put_nowait, chunk)
                except Exception as exc:  # noqa: BLE001 - surfaced by the sender
                    loop.call_soon_threadsafe(chunks.put_nowait, exc)
                finally:
                    loop.call_soon_threadsafe(chunks.put_nowait, None)

            asyncio.ensure_future(asyncio.to_thread(pump))
            return chunks

        def queue_sentence(sentence: str) -> None:
            if turn.cancelled or not sentence:
                return
            if streaming:
                audio_jobs.put_nowait((sentence, start_pcm_stream(sentence)))
            else:
                synth = asyncio.ensure_future(
                    asyncio.to_thread(speech.synthesize, sentence, current_voice())
                )
                audio_jobs.put_nowait((sentence, synth))

        async def send_frame(kind: int, payload: bytes) -> None:
            nonlocal first_audio_ms
            if first_audio_ms is None:
                first_audio_ms = int((time.perf_counter() - started) * 1000)
            await websocket.send_bytes(bytes([kind]) + payload)

        async def send_audio_in_order() -> None:
            while True:
                job = await audio_jobs.get()
                if job is None:
                    return
                sentence, source = job
                if isinstance(source, asyncio.Queue):
                    announced = False
                    while (chunk := await source.get()) is not None:
                        if isinstance(chunk, Exception):
                            await websocket.send_json(
                                {"type": "error", "message": f"Falha no TTS: {chunk}"}
                            )
                            continue
                        if turn.cancelled:
                            continue  # drain so the pump thread can finish
                        if not announced:
                            await websocket.send_json(
                                {"type": "persona_sentence", "text": sentence}
                            )
                            announced = True
                        await send_frame(AUDIO_FRAME_PCM, chunk)
                    if announced and not turn.cancelled:
                        turn.spoken.append(sentence)
                    continue
                try:
                    audio = await source
                except Exception as exc:  # noqa: BLE001 - keep captions even if TTS fails
                    await websocket.send_json({"type": "error", "message": f"Falha no TTS: {exc}"})
                    continue
                if turn.cancelled:
                    continue
                await websocket.send_json({"type": "persona_sentence", "text": sentence})
                await send_frame(AUDIO_FRAME_MP3, audio)
                turn.spoken.append(sentence)

        sender = asyncio.create_task(send_audio_in_order())
        producer = asyncio.create_task(asyncio.to_thread(produce))
        buffer = ""
        failure: str | None = None
        while True:
            kind, value = await deltas.get()
            if kind == "delta":
                await websocket.send_json({"type": "persona_delta", "delta": value})
                buffer += value
                ready, buffer = split_ready_sentences(buffer)
                for sentence in ready:
                    queue_sentence(sentence)
            elif kind == "done":
                queue_sentence(buffer.strip())
                break
            else:
                failure = value
                break
        audio_jobs.put_nowait(None)
        await sender
        await producer

        if failure is not None:
            session.current_turn = None
            await websocket.send_json(
                {"type": "error", "message": f"A persona não respondeu: {failure}"}
            )
            record_persona_turn(live, None)
            return

        result = orchestrator.last_result
        if turn.cancelled and result is not None:
            # Keep only what the clerk actually heard; the judge sees the cut.
            heard = " ".join(turn.spoken).strip()
            result.persona_reply.content = f"{heard} {INTERRUPTED_MARK}".strip()
            orchestrator.transcript.turns[-1].content = result.persona_reply.content
        timings = {
            "stt_ms": stt_ms,
            "first_audio_ms": first_audio_ms,
            "reply_ms": int((time.perf_counter() - started) * 1000),
            "tts_mode": "pcm_stream" if streaming else "mp3_sentence",
        }
        record_persona_turn(live, result, extra=timings)
        session.current_turn = None
        closed = orchestrator.service_closed
        await websocket.send_json(
            {
                "type": "turn_done",
                "interrupted": turn.cancelled,
                "reaction": agent_text is None,
                "persona_text": result.persona_reply.content if result else "",
                "turn_count": live.persona_turn_count,
                "max_turns": live.max_turns,
                "actions": [] if closed else action_states(live),
                "timings": timings,
            }
        )
        if closed:
            await websocket.send_json({"type": "service_closed"})


async def _handle_action(
    websocket: WebSocket, session: VoiceSession, speech: Any, action_id: str
) -> None:
    async with session.turn_lock:
        if session.live.orchestrator.service_closed:
            await websocket.send_json({"type": "service_closed"})
            return
        try:
            payload = execute_action(session.live, action_id)
        except ActionLockedError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
            return
        except UnknownActionError:
            await websocket.send_json(
                {"type": "error", "message": f"Ação desconhecida: {action_id}"}
            )
            return
        document = payload.get("document")
        await websocket.send_json(
            {
                "type": "action_done",
                "label": payload["label"],
                "document_html": render_document_html(document)
                if has_structured_fields(document)
                else None,
                "actions": action_states(session.live),
            }
        )
    # The persona sees the action happen and reacts out loud right away.
    await _run_turn(websocket, session, speech, react_to=action_id)


async def _handle_finalize(websocket: WebSocket, session: VoiceSession) -> None:
    if session.current_turn is not None:
        session.current_turn.cancelled = True
    async with session.turn_lock:
        await websocket.send_json({"type": "judging"})
        outcome = await asyncio.to_thread(finalize_session, session.live)
        await websocket.send_json(
            {
                "type": "verdict",
                "verdict": outcome.verdict,
                "error": outcome.error,
                "review_url": _review_url(session.live.session_id),
            }
        )


def run(host: str = "127.0.0.1", port: int = 8602) -> None:
    """Serve the gateway with uvicorn (blocking)."""
    import uvicorn

    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.run(create_app(), host=host, port=port, log_level="info")
