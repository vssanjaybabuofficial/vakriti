"""IVR voice call channel: Twilio / Exotel-style media streams (8 kHz mu-law, base64 JSON frames) bridged into
the same LiveCaseSession used by the counter console. Family members can call in and file / check status."""
from __future__ import annotations

import base64

import numpy as np

_BIAS, _CLIP = 0x84, 32635


def mulaw_decode(data: bytes) -> np.ndarray:
    u = ~np.frombuffer(data, dtype=np.uint8)
    sign = u & 0x80
    exp = (u >> 4) & 0x07
    mant = u & 0x0F
    mag = (((mant.astype(np.int32) << 3) + _BIAS) << exp) - _BIAS
    return np.where(sign != 0, -mag, mag).astype(np.int16)


def mulaw_encode(pcm: np.ndarray) -> bytes:
    x = pcm.astype(np.int32)
    sign = np.where(x < 0, 0x80, 0)
    x = np.minimum(np.abs(x), _CLIP) + _BIAS
    exp = np.floor(np.log2(x)).astype(np.int32) - 7
    exp = np.clip(exp, 0, 7)
    mant = (x >> (exp + 3)) & 0x0F
    return (~(sign | (exp << 4) | mant) & 0xFF).astype(np.uint8).tobytes()


def resample(pcm: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(pcm) == 0:
        return pcm
    n = int(len(pcm) * dst / src)
    return np.interp(np.linspace(0, len(pcm), n, endpoint=False), np.arange(len(pcm)), pcm).astype(np.int16)


def inbound_to_pcm16k(payload_b64: str) -> bytes:
    return resample(mulaw_decode(base64.b64decode(payload_b64)), 8000, 16000).tobytes()


def pcm24k_to_outbound(pcm24k: bytes) -> str:
    pcm = np.frombuffer(pcm24k, dtype=np.int16)
    return base64.b64encode(mulaw_encode(resample(pcm, 24000, 8000))).decode()
