"""Speech helpers: sentence splitting, persona voice choice, OpenAI request shape."""

from __future__ import annotations

import json

import httpx
import pytest

from civis.voice.speech import (
    PCM_BYTES_PER_SAMPLE,
    PCM_STREAM_CHUNK_BYTES,
    OpenAISpeech,
    SpeechConfigError,
    persona_voice,
    split_ready_sentences,
    voice_for_emotion,
)


def test_split_keeps_unfinished_tail() -> None:
    ready, rest = split_ready_sentences("Bom dia, moço! Eu vim buscar a certidão. Mas")
    assert ready == ["Bom dia, moço! Eu vim buscar a certidão."]
    assert rest == "Mas"


def test_short_sentences_are_merged_before_speaking() -> None:
    ready, rest = split_ready_sentences("Ai. Sim. Eu trouxe o RG da minha mãe. E")
    assert ready == ["Ai. Sim. Eu trouxe o RG da minha mãe."]
    assert rest == "E"


def test_no_sentence_end_means_nothing_ready() -> None:
    assert split_ready_sentences("Eu nasci em março de") == ([], "Eu nasci em março de")


@pytest.mark.parametrize(
    ("name", "expected_voice"),
    [
        ("Dona Iracema", "coral"),
        ("Camila Ribeiro", "coral"),
        ("Marli Pereira", "coral"),
        ("Roberto Almeida", "ash"),
        ("Marcos Vieira", "ash"),
    ],
)
def test_persona_voice_gender_heuristic(name: str, expected_voice: str) -> None:
    assert persona_voice(name, "confused").voice == expected_voice


def test_fraudster_tone_is_persuasive_not_sinister() -> None:
    tone = persona_voice("Rodrigo Menezes", "fraudster").instructions
    assert "cordialidade" in tone and "português do Brasil" in tone


def test_missing_api_key_raises_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SpeechConfigError, match="OPENAI_API_KEY"):
        OpenAISpeech()


def test_transcribe_and_synthesize_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "  Bom dia!  "})
        return httpx.Response(200, content=b"ID3mp3")

    client = httpx.Client(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    speech = OpenAISpeech(client=client)

    assert speech.transcribe(b"opus", "audio/webm;codecs=opus") == "Bom dia!"
    transcription = seen[0]
    assert b'name="language"' in transcription.content and b"pt" in transcription.content
    assert b'filename="utterance.webm"' in transcription.content

    audio = speech.synthesize("Olá.", persona_voice("Dona Iracema", "confused"))
    assert audio == b"ID3mp3"
    body = json.loads(seen[1].content)
    assert body["voice"] == "coral" and body["response_format"] == "mp3"
    assert "idosa" in body["instructions"]


def test_streamed_pcm_is_whole_samples_and_grouped() -> None:
    # 1 odd byte, then many small pieces: output must stay sample-aligned and
    # everything after the first frame must be grouped into bigger frames.
    pieces = [b"\x01"] + [b"\x02\x03\x04"] * 9000

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["response_format"] == "pcm"
        return httpx.Response(200, content=b"".join(pieces))

    client = httpx.Client(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    voice = persona_voice("Dona Iracema", "confused")
    frames = list(OpenAISpeech(client=client).synthesize_stream("Oi.", voice))

    total = len(b"".join(pieces))
    assert sum(len(f) for f in frames) == total - (total % PCM_BYTES_PER_SAMPLE)
    assert all(len(f) % PCM_BYTES_PER_SAMPLE == 0 for f in frames)
    assert all(len(f) >= PCM_STREAM_CHUNK_BYTES for f in frames[1:-1])


def test_emotion_changes_delivery_but_not_the_speaker() -> None:
    base = persona_voice("Roberto", "aggressive")
    angry = voice_for_emotion(base, "angry")
    assert angry.voice == base.voice
    assert angry.instructions.startswith(base.instructions)
    assert "irritada(o)" in angry.instructions
    assert voice_for_emotion(base, "unknown") == base
