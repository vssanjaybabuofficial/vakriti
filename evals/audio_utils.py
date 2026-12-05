"""WAV I/O and SNR mixing helpers (16 kHz mono PCM16)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 16000


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        sr, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != SR:  # linear resample, adequate for eval mixing
        x = np.interp(np.linspace(0, len(x), int(len(x) * SR / sr), endpoint=False), np.arange(len(x)), x)
    return x.astype(np.float32)


def write_wav(path: Path, x: np.ndarray, sr: int = SR) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x**2) + 1e-12))


def mix_at_snr(speech: np.ndarray, noise: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    if len(noise) < len(speech):
        noise = np.tile(noise, int(np.ceil(len(speech) / len(noise))))
    start = rng.integers(0, len(noise) - len(speech) + 1)
    n = noise[start:start + len(speech)]
    gain = rms(speech) / (rms(n) * 10 ** (snr_db / 20))
    out = speech + gain * n
    peak = np.max(np.abs(out))
    return out / peak * 0.95 if peak > 0.99 else out


def synth_babble(voices: list[np.ndarray], seconds: float, rng: np.random.Generator, talkers: int = 6) -> np.ndarray:
    """Crowd-like babble: several overlapping talkers + pink-ish noise (fallback when no crowd recording)."""
    n = int(seconds * SR)
    out = np.zeros(n, dtype=np.float32)
    for _ in range(talkers):
        v = voices[rng.integers(0, len(voices))]
        pos = 0
        while pos < n:
            seg = v[: min(len(v), n - pos)] * rng.uniform(0.3, 1.0)
            out[pos:pos + len(seg)] += seg
            pos += len(seg) + int(rng.uniform(0.1, 0.8) * SR)
    white = rng.standard_normal(n).astype(np.float32)
    pink = np.cumsum(white)
    pink = (pink - np.convolve(pink, np.ones(400) / 400, mode="same")) * 0.02
    return out / (rms(out) + 1e-9) * 0.1 + pink * 0.03
