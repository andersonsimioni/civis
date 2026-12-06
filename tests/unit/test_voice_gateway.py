"""
Voice gateway over a real WebSocket (FastAPI TestClient), no network:
fake persona/judge providers and a fake speech service.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civis.llm.provider import LLMMessage, LLMProvider, LLMResponse
from civis.voice.gateway import AUDIO_FRAME_MP3, AUDIO_FRAME_PCM, INTERRUPTED_MARK, create_app

SCENARIO_ID = "certificate_duplicate_confused_v1"
PERSONA_REPLY = (
    "Bom dia, meu filho, vim buscar a segunda via da certidão. "
    "Eu nasci em 12 de março de 1954, isso eu lembro bem. "
    "Minha mãe se chamava Maria das Graças Silva, que Deus a tenha."
)
AGENT_LINE = "Bom dia! Qual a sua data de nascimento e o nome da sua mãe?"


class ScriptedProvider(LLMProvider):
    def __init__(self, name: str, reply: str) -> None:
        self._name = name
        self._reply = reply

    @property
    def name(self) -> str:
        return self._name

    def complete(self, messages: list[LLMMessage]) -> LLMResponse:
        return LLMResponse(
            content=self._reply, input_tokens=10, output_tokens=20,
            latency_ms=5, provider_name=self._name,
        )


def _verdict_json() -> str:
    citation = f'"cited_turns": [{{"turn_index": 0, "excerpt": "{AGENT_LINE[:20]}"}}]'
    criteria = ",".join(
        f'{{"criterion": "{key}", "score": 4, "rationale": "ok", {citation}}}'
        for key in ("fact_verification", "data_protection", "protocol_adherence", "communication")
    )
    return f'{{"session_id": "x", "overall_summary": "Bom atendimento.", "criteria": [{criteria}]}}'


class FakeSpeech:
    """Transcribes to a fixed line; 'synthesizes' text as tagged bytes."""

    def __init__(self, transcript: str = AGENT_LINE, synth_delay_s: float = 0.0) -> None:
        self.transcript = transcript
        self.synth_delay_s = synth_delay_s
        self.synthesized: list[str] = []

    def transcribe(self, audio: bytes, mime_type: str = "audio/webm") -> str:
        return self.transcript if audio else ""

    def synthesize(self, text: str, voice) -> bytes:
        if self.synthesized and self.synth_delay_s:
            time.sleep(self.synth_delay_s)
        self.synthesized.append(text)
        return f"MP3:{text}".encode()


@pytest.fixture()
def sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "sessions"
    folder.mkdir()
    monkeypatch.setenv("CIVIS_SESSIONS_DIR", str(folder))
    return folder


def _client(speech: FakeSpeech) -> TestClient:
    def factory(role_key: str) -> LLMProvider:
        if "judge" in role_key:
            return ScriptedProvider("fake:judge", _verdict_json())
        return ScriptedProvider("fake:persona", PERSONA_REPLY)

    return TestClient(create_app(provider_factory=factory, speech=speech))


def _create(client: TestClient, **extra) -> dict:
    response = client.post("/api/sessions", json={"scenario_id": SCENARIO_ID, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def _drain_until(ws, wanted: str, limit: int = 200) -> tuple[list[dict], list[bytes]]:
    """Collect JSON events and binary frames until an event of type `wanted`."""
    events: list[dict] = []
    frames: list[bytes] = []
    for _ in range(limit):
        message = ws.receive()
        if message.get("bytes") is not None:
            frames.append(message["bytes"])
            continue
        event = json.loads(message["text"])
        events.append(event)
        if event["type"] == wanted:
            return events, frames
    raise AssertionError(f"never received {wanted}; got {[e['type'] for e in events]}")


def test_health_and_voice_page_are_served(sessions_dir: Path) -> None:
    client = _client(FakeSpeech())
    assert client.get("/health").json() == {"ok": True}
    page = client.get(f"/voz/{SCENARIO_ID}")
    assert page.status_code == 200
    assert "cabine de voz" in page.text


def test_create_session_tags_channel_and_ticket(sessions_dir: Path) -> None:
    info = _create(_client(FakeSpeech()), ticket_code="P-007")
    assert info["persona_name"] and info["max_turns"] == 12
    assert info["review_url"].endswith(f"past_sessions?session={info['session_id']}")
    metadata = json.loads((sessions_dir / info["session_id"] / "metadata.json").read_text("utf-8"))
    assert metadata["channel"] == "voice"
    assert metadata["ticket_code"] == "P-007"


def test_unknown_scenario_is_a_404(sessions_dir: Path) -> None:
    response = _client(FakeSpeech()).post("/api/sessions", json={"scenario_id": "nope_v9"})
    assert response.status_code == 404


def test_spoken_utterance_streams_captions_and_audio_then_persists(sessions_dir: Path) -> None:
    speech = FakeSpeech()
    client = _client(speech)
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        assert json.loads(ws.receive()["text"])["type"] == "ready"
        ws.send_json({"type": "audio", "mime": "audio/webm"})
        ws.send_bytes(b"fake-opus-bytes")
        events, frames = _drain_until(ws, "turn_done")

    kinds = [event["type"] for event in events]
    assert kinds[0] == "agent_text" and events[0]["text"] == AGENT_LINE
    assert "persona_delta" in kinds
    # Byte 0 says how to play the frame; this fake has no streaming, so MP3.
    assert frames and all(frame[:1] == bytes([AUDIO_FRAME_MP3]) for frame in frames)
    assert all(frame[1:].startswith(b"MP3:") for frame in frames)
    done = events[-1]
    assert done["turn_count"] == 1 and done["interrupted"] is False
    # Both facts were said, so the certificate action unlocked.
    issue = next(a for a in done["actions"] if a["id"] == "issue_certificate_copy")
    assert issue["locked"] is False
    transcript_path = sessions_dir / info["session_id"] / "transcript.json"
    transcript = json.loads(transcript_path.read_text("utf-8"))
    assert [t["speaker"] for t in transcript["turns"]] == ["agent", "persona"]
    assert (sessions_dir / info["session_id"] / "turn_telemetry.json").exists()


def test_barge_in_keeps_only_what_was_heard(sessions_dir: Path) -> None:
    speech = FakeSpeech(synth_delay_s=0.6)
    client = _client(speech)
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()  # ready
        ws.send_json({"type": "text", "text": AGENT_LINE})
        while True:  # wait for the first sentence of audio, then talk over it
            message = ws.receive()
            if message.get("bytes") is not None:
                break
        ws.send_json({"type": "interrupt"})
        events, _frames = _drain_until(ws, "turn_done")

    done = events[-1]
    assert done["interrupted"] is True
    assert done["persona_text"].endswith(INTERRUPTED_MARK)
    assert "Maria das Graças" not in done["persona_text"]
    transcript_path = sessions_dir / info["session_id"] / "transcript.json"
    transcript = json.loads(transcript_path.read_text("utf-8"))
    assert transcript["turns"][-1]["content"].endswith(INTERRUPTED_MARK)


def test_locked_action_errors_and_unlocked_action_returns_certificate(sessions_dir: Path) -> None:
    client = _client(FakeSpeech())
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "action", "id": "issue_certificate_copy"})
        events, _ = _drain_until(ws, "error")
        assert "bloqueada" in events[-1]["message"]

        ws.send_json({"type": "text", "text": AGENT_LINE})
        _drain_until(ws, "turn_done")
        ws.send_json({"type": "action", "id": "issue_certificate_copy"})
        events, _ = _drain_until(ws, "action_done")

    html = events[-1]["document_html"]
    assert "CERTIDÃO DE NASCIMENTO" in html and "DOCUMENTO FICTÍCIO" in html
    assert "\n" not in html


def test_finalize_runs_judge_and_saves_verdict(sessions_dir: Path) -> None:
    client = _client(FakeSpeech())
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "text", "text": AGENT_LINE})
        _drain_until(ws, "turn_done")
        ws.send_json({"type": "finalize"})
        events, _ = _drain_until(ws, "verdict")

    verdict_event = events[-1]
    assert verdict_event["error"] is None
    assert len(verdict_event["verdict"]["criteria"]) == 4
    assert (sessions_dir / info["session_id"] / "verdict.json").exists()


def test_empty_transcription_is_reported_not_sent_to_persona(sessions_dir: Path) -> None:
    client = _client(FakeSpeech(transcript=""))
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "audio", "mime": "audio/webm"})
        ws.send_bytes(b"silence")
        events, _ = _drain_until(ws, "stt_empty")
    assert [e["type"] for e in events] == ["stt_empty"]


class StreamingSpeech(FakeSpeech):
    """Adds PCM streaming: each sentence arrives as two chunks of whole samples."""

    def synthesize_stream(self, text: str, voice):
        self.synthesized.append(text)
        self.voices = getattr(self, "voices", []) + [voice]
        yield b"\x01\x00" * 8
        yield b"\x02\x00" * 8


def test_streamed_pcm_frames_and_latency_are_recorded(sessions_dir: Path) -> None:
    speech = StreamingSpeech()
    client = _client(speech)
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "audio", "mime": "audio/webm"})
        ws.send_bytes(b"opus")
        events, frames = _drain_until(ws, "turn_done")

    assert frames and all(frame[:1] == bytes([AUDIO_FRAME_PCM]) for frame in frames)
    assert all(len(frame[1:]) % 2 == 0 for frame in frames)  # whole 16-bit samples
    timings = events[-1]["timings"]
    assert timings["tts_mode"] == "pcm_stream"
    assert timings["first_audio_ms"] is not None and timings["stt_ms"] is not None
    telemetry_path = sessions_dir / info["session_id"] / "turn_telemetry.json"
    row = json.loads(telemetry_path.read_text("utf-8"))["turns"][0]
    assert row["first_audio_ms"] == timings["first_audio_ms"]
    # Tone follows the FSM emotion, on top of the persona's base tone.
    assert "Neste momento" in speech.voices[0].instructions


def test_issuing_a_document_triggers_a_spoken_reaction(sessions_dir: Path) -> None:
    client = _client(FakeSpeech())
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "text", "text": AGENT_LINE})
        _drain_until(ws, "turn_done")
        ws.send_json({"type": "action", "id": "issue_certificate_copy"})
        events, frames = _drain_until(ws, "turn_done")

    kinds = [e["type"] for e in events]
    assert kinds[0] == "action_done"
    assert "reaction_start" in kinds and "agent_text" not in kinds
    assert events[-1]["reaction"] is True and frames
    transcript_path = sessions_dir / info["session_id"] / "transcript.json"
    speakers = [t["speaker"] for t in json.loads(transcript_path.read_text("utf-8"))["turns"]]
    assert speakers == ["agent", "persona", "action", "persona"]


def test_ending_the_service_closes_the_booth(sessions_dir: Path) -> None:
    client = _client(FakeSpeech())
    info = _create(client)
    with client.websocket_connect(f"/api/sessions/{info['session_id']}/ws") as ws:
        ws.receive()
        ws.send_json({"type": "action", "id": "end_service"})
        events, _ = _drain_until(ws, "service_closed")
        turn_done = next(e for e in events if e["type"] == "turn_done")
        assert turn_done["reaction"] is True and turn_done["actions"] == []
        # Talking after the goodbye does not reopen the conversation.
        ws.send_json({"type": "text", "text": "Mais alguma coisa?"})
        events, _ = _drain_until(ws, "service_closed")
        assert [e["type"] for e in events] == ["service_closed"]


def test_booth_assets_are_versioned_and_revalidated() -> None:
    # Regression: a cached old voice.js (MP3 decoder) against the PCM server
    # left the persona mute. Asset URLs carry a version and must revalidate.
    client = _client(FakeSpeech())
    page = client.get("/voz/certificate_duplicate_confused_v1")
    assert page.headers["cache-control"] == "no-cache"
    assert '/static/voice.js?v=' in page.text and '/static/voice.css?v=' in page.text
    script = client.get("/static/voice.js")
    assert script.headers["cache-control"] == "no-cache"
