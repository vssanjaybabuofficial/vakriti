"""Mix golden utterances with crowd noise at several SNRs.

Noise: any WAVs in Backend/evals/noise/ (e.g. real CSC-centre recordings, CC0 crowd/market ambience); otherwise a
synthetic babble is generated from the other utterances.
cd Backend && uv run python evals/noise_mix.py --snr 20 10 5 0
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from audio_utils import mix_at_snr, read_wav, synth_babble, write_wav


def source(uid: str) -> Path | None:
    for d in ("audio/human", "audio/synth"):
        p = ROOT / d / f"{uid}.wav"
        if p.exists():
            return p
    return None


def main(snrs: list[float], seed: int) -> None:
    rng = np.random.default_rng(seed)
    clips = {p.stem: read_wav(p) for p in sorted((ROOT / "audio/synth").glob("*.wav"))}
    clips |= {p.stem: read_wav(p) for p in sorted((ROOT / "audio/human").glob("*.wav"))}
    if not clips:
        sys.exit("no audio: run synth.py or add recordings to Backend/evals/audio/human/")
    noises = [read_wav(p) for p in sorted((ROOT / "noise").glob("*.wav"))]
    if not noises:
        noises = [synth_babble(list(clips.values()), 60, rng)]
        write_wav(ROOT / "noise/_synthetic_babble.wav", noises[0])
        print("using synthetic babble (add real crowd recordings to Backend/evals/noise/ for a stronger test)")
    for uid, speech in clips.items():
        padded = np.concatenate([np.zeros(8000, np.float32), speech, np.zeros(16000, np.float32)])
        write_wav(ROOT / f"audio/mixed/clean/{uid}.wav", padded)
        for snr in snrs:
            noise = noises[rng.integers(0, len(noises))]
            write_wav(ROOT / f"audio/mixed/snr{int(snr)}/{uid}.wav", mix_at_snr(padded, noise, snr, rng))
    print(f"mixed {len(clips)} clips at SNR {snrs} dB + clean")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--snr", type=float, nargs="+", default=[20, 10, 5, 0])
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()
    main(a.snr, a.seed)
