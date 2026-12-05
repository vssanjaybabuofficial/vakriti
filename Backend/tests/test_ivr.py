import numpy as np

from app.channels.ivr import mulaw_decode, mulaw_encode, resample


def test_mulaw_roundtrip_is_close():
    pcm = (np.sin(np.linspace(0, 60, 8000)) * 12000).astype(np.int16)
    back = mulaw_decode(mulaw_encode(pcm))
    err = np.abs(back.astype(int) - pcm.astype(int))
    assert err.max() < 600  # mu-law quantisation error at this amplitude


def test_resample_lengths():
    x = np.zeros(8000, dtype=np.int16)
    assert len(resample(x, 8000, 16000)) == 16000
    assert len(resample(np.zeros(24000, np.int16), 24000, 8000)) == 8000
