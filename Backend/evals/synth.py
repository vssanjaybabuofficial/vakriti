"""Synthesize golden utterances with Gemini TTS (multilingual). Human recordings in audio/human/ take priority.

cd backend && uv run python ../evals/synth.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import yaml
from google.genai import types

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent / "backend"))
sys.path.insert(0, str(ROOT))
from audio_utils import write_wav

from app.gemini import client

TTS_MODEL = "gemini-2.5-flash-preview-tts"
VOICES = ["Kore", "Puck", "Charon", "Aoede"]


def main() -> None:
    utts = yaml.safe_load((ROOT / "golden/utterances.yaml").read_text())
    out = ROOT / "audio/synth"
    for i, u in enumerate(utts):
        path = out / f"{u['id']}.wav"
        if path.exists() or (ROOT / f"audio/human/{u['id']}.wav").exists():
            continue
        style = "Say it like an anxious relative at a busy government service counter in India"
        resp = client().models.generate_content(
            model=TTS_MODEL,
            contents=f"{style}: {u['text']}",
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICES[i % len(VOICES)]))),
            ),
        )
        pcm24 = resp.candidates[0].content.parts[0].inline_data.data
        x = np.frombuffer(pcm24, dtype=np.int16).astype(np.float32) / 32768
        x16 = np.interp(np.linspace(0, len(x), int(len(x) * 16000 / 24000), endpoint=False), np.arange(len(x)), x)
        write_wav(path, x16)
        print("synth", path.name)


if __name__ == "__main__":
    main()
