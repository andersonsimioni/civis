"""
Speech-to-text and text-to-speech for the voice gateway (OpenAI audio API).

Plain httpx instead of the OpenAI SDK: the project already talks to
OpenAI-compatible endpoints this way, and an injectable client keeps the
tests offline (httpx.MockTransport).

Model ids change often, so they come from env vars with conservative
defaults; check https://platform.openai.com/docs/models before a demo:
    CIVIS_STT_MODEL  (default gpt-4o-mini-transcribe)
    CIVIS_TTS_MODEL  (default gpt-4o-mini-tts — supports tone `instructions`)
    OPENAI_BASE_URL  (default https://api.openai.com/v1)
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass

import httpx

DEFAULT_STT_MODEL = "gpt-4o-mini-transcribe"
DEFAULT_TTS_MODEL = "gpt-4o-mini-tts"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
# Seconds; a sentence of TTS or a 15 s utterance of STT finishes well under this.
REQUEST_TIMEOUT_S = 45.0
TRANSCRIPTION_LANGUAGE = "pt"
# OpenAI's "pcm" speech format: 24 kHz, 16-bit signed little-endian, mono.
PCM_SAMPLE_RATE_HZ = 24000
PCM_BYTES_PER_SAMPLE = 2
# ~200 ms of audio per streamed frame: 24000 samples/s * 2 bytes * 0.2 s.
PCM_STREAM_CHUNK_BYTES = 9600


@dataclass(frozen=True)
class PersonaVoice:
    """Which TTS voice speaks for a persona, and how it should sound."""

    voice: str
    instructions: str


# Tone per persona kind. The fraudster is deliberately *not* sinister: the
# whole point of the training is that social engineering sounds pleasant.
_TONE_BY_KIND: dict[str, str] = {
    "confused": (
        "Fale em português do Brasil como uma pessoa idosa, insegura e gentil, "
        "com pausas, hesitações e ritmo lento."
    ),
    "aggressive": (
        "Fale em português do Brasil com impaciência e irritação contida, "
        "ritmo rápido e tom seco, sem gritar."
    ),
    "fraudster": (
        "Fale em português do Brasil com cordialidade calculada, confiança e "
        "um leve senso de urgência, de forma persuasiva."
    ),
}
_FEMALE_VOICE = "coral"
_MALE_VOICE = "ash"
# First names in the shipped scenarios that end in "a" but are male, or the
# reverse; extend when a new scenario breaks the heuristic below.
_NAME_GENDER_OVERRIDES: dict[str, str] = {"marli": "female"}


def persona_voice(persona_name: str, persona_kind: str) -> PersonaVoice:
    """
    Pick voice + tone for a persona.

    Gender is inferred from the name (scenarios carry no gender field):
    "Dona Iracema" or a first name ending in "a" reads as female.
    """
    words = persona_name.replace(".", " ").split()
    honorific = words[0].lower() if words else ""
    first_name = words[1] if honorific in {"dona", "sra", "senhora"} and len(words) > 1 else (
        words[0] if words else ""
    )
    override = _NAME_GENDER_OVERRIDES.get(first_name.lower())
    is_female = (
        override == "female"
        if override
        else honorific in {"dona", "sra", "senhora"} or first_name.lower().endswith("a")
    )
    return PersonaVoice(
        voice=_FEMALE_VOICE if is_female else _MALE_VOICE,
        instructions=_TONE_BY_KIND.get(persona_kind, _TONE_BY_KIND["confused"]),
    )


# How the current FSM emotion colours the delivery, on top of the persona's
# base tone. Keeps the voice moving with the scene: the same aggressive
# citizen sounds curt when frustrated and sharper once angry.
_TONE_BY_EMOTION: dict[str, str] = {
    "calm": "Neste momento você está calma(o): voz tranquila, sem pressa.",
    "anxious": "Neste momento você está ansiosa(o): voz um pouco trêmula, frases que hesitam.",
    "frustrated": "Neste momento você está frustrada(o): suspire, fale com cansaço e impaciência.",
    "angry": "Neste momento você está irritada(o): voz firme e cortante, ritmo rápido, sem gritar.",
    "desperate": "Neste momento você está desesperada(o): voz aflita, apressada, quase chorosa.",
    "manipulative": (
        "Neste momento você está pressionando: voz simpática e próxima, com urgência sutil."
    ),
}


def voice_for_emotion(base: PersonaVoice, emotion: str) -> PersonaVoice:
    """Same speaker, delivery adjusted to the persona's current emotion."""
    extra = _TONE_BY_EMOTION.get(emotion)
    if not extra:
        return base
    return PersonaVoice(voice=base.voice, instructions=f"{base.instructions} {extra}")


class SpeechConfigError(RuntimeError):
    """Raised when OPENAI_API_KEY is missing."""


class OpenAISpeech:
    """Thin client for /audio/transcriptions and /audio/speech."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.stt_model = os.environ.get("CIVIS_STT_MODEL", DEFAULT_STT_MODEL)
        self.tts_model = os.environ.get("CIVIS_TTS_MODEL", DEFAULT_TTS_MODEL)
        if client is not None:
            self._client = client
            return
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise SpeechConfigError(
                "OPENAI_API_KEY não está definida. Coloque a chave no .env do projeto "
                "para usar o modo voz."
            )
        self._client = httpx.Client(
            base_url=os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL),
            timeout=REQUEST_TIMEOUT_S,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    def transcribe(self, audio: bytes, mime_type: str = "audio/webm") -> str:
        """Return the pt-BR transcription of one utterance ('' if silence)."""
        extension = mime_type.split("/")[-1].split(";")[0] or "webm"
        response = self._client.post(
            "/audio/transcriptions",
            data={"model": self.stt_model, "language": TRANSCRIPTION_LANGUAGE},
            files={"file": (f"utterance.{extension}", audio, mime_type)},
        )
        response.raise_for_status()
        return str(response.json().get("text", "")).strip()

    def synthesize(self, text: str, voice: PersonaVoice) -> bytes:
        """Return MP3 audio for one sentence."""
        payload = {
            "model": self.tts_model,
            "voice": voice.voice,
            "input": text,
            "response_format": "mp3",
            "instructions": voice.instructions,
        }
        response = self._client.post("/audio/speech", json=payload)
        response.raise_for_status()
        return response.content

    def synthesize_stream(self, text: str, voice: PersonaVoice) -> Iterator[bytes]:
        """
        Yield raw PCM (16-bit little-endian, mono, PCM_SAMPLE_RATE_HZ) while the
        API is still generating, so playback starts after the first chunk
        instead of after the whole sentence. Chunks always hold whole samples.
        """
        payload = {
            "model": self.tts_model,
            "voice": voice.voice,
            "input": text,
            "response_format": "pcm",
            "instructions": voice.instructions,
        }
        pending = b""
        sent_first = False
        with self._client.stream("POST", "/audio/speech", json=payload) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                pending += chunk
                # First chunk goes out at once (latency); later ones are
                # grouped so the browser schedules fewer, longer buffers.
                if sent_first and len(pending) < PCM_STREAM_CHUNK_BYTES:
                    continue
                usable = len(pending) - (len(pending) % PCM_BYTES_PER_SAMPLE)
                if usable:
                    yield pending[:usable]
                    pending = pending[usable:]
                    sent_first = True
        usable = len(pending) - (len(pending) % PCM_BYTES_PER_SAMPLE)
        if usable:
            yield pending[:usable]


# A sentence ends at . ! ? or … followed by whitespace. Speaking sentence by
# sentence lets audio start while the LLM is still writing the rest.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
# Below this many characters a "sentence" is merged with the next one, so
# "Ai." or "Sim." do not each cost a TTS request and a playback gap.
MIN_SENTENCE_CHARS = 18


def split_ready_sentences(buffer: str) -> tuple[list[str], str]:
    """
    Split streamed text into sentences that are complete and long enough.

        >>> split_ready_sentences("Bom dia, moço! Eu vim buscar a certidão. Mas")
        (['Bom dia, moço! Eu vim buscar a certidão.'], 'Mas')
    """
    parts = _SENTENCE_END.split(buffer)
    if len(parts) == 1:
        return [], buffer
    complete, rest = parts[:-1], parts[-1]
    ready: list[str] = []
    pending = ""
    for part in complete:
        pending = f"{pending} {part}".strip()
        if len(pending) >= MIN_SENTENCE_CHARS:
            ready.append(pending)
            pending = ""
    if pending:
        rest = f"{pending} {rest}".strip()
    return ready, rest
