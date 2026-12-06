"""
Two-note call chime ("plim-plom") for the waiting-room panel, generated in
code so the repo ships no audio asset. Returns a mono 16-bit WAV.
"""

from __future__ import annotations

import io
import math
import struct
import wave
from functools import lru_cache

SAMPLE_RATE_HZ = 22050
# E5 then C5, the classic descending two-tone of public call systems.
NOTES_HZ_AND_SECONDS = ((659.25, 0.42), (523.25, 0.75))
DECAY_PER_SECOND = 4.5      # exponential fade so each note rings like a bell
PEAK_AMPLITUDE = 0.55       # of full scale; leaves headroom, avoids clipping


@lru_cache(maxsize=1)
def chime_wav() -> bytes:
    frames = bytearray()
    for frequency_hz, duration_s in NOTES_HZ_AND_SECONDS:
        for index in range(int(SAMPLE_RATE_HZ * duration_s)):
            t = index / SAMPLE_RATE_HZ
            envelope = PEAK_AMPLITUDE * math.exp(-DECAY_PER_SECOND * t)
            # Fundamental plus a soft octave overtone gives the bell colour.
            sample = envelope * (
                0.8 * math.sin(2 * math.pi * frequency_hz * t)
                + 0.2 * math.sin(4 * math.pi * frequency_hz * t)
            )
            frames += struct.pack("<h", int(sample * 32767))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE_HZ)
        wav.writeframes(bytes(frames))
    return buffer.getvalue()
