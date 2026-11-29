"""컷편집 점검: 작게 녹음된 말소리도 무음으로 잘리지 않는지, 구간이 프레임 칸에 맞는지, 말이 잘린 줄을 찾아내는지."""
import wave

import numpy as np

from planner import video as V


def _wav(path, parts, sr=16000):
    """parts: [(초, 크기 dB 또는 None=무음)]"""
    out = []
    for dur, db in parts:
        n = int(dur * sr)
        if db is None:
            out.append(np.zeros(n))
        else:
            t = np.arange(n) / sr
            out.append(np.sin(2 * np.pi * 220 * t) * (10 ** (db / 20)) * np.sqrt(2))
    x = (np.concatenate(out) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(x.tobytes())


def test_quiet_speech_is_not_silence(tmp_path):
    # 말소리가 -50dB로 작게 녹음된 영상 (예전 고정 -35dB 기준이면 전부 무음으로 잘림)
    p = tmp_path / "v.wav"
    _wav(p, [(1.0, None), (2.0, -50), (1.0, None), (2.0, -48), (1.0, None)])
    sil = V.silences(p)
    speech = [(1.0, 3.0), (4.0, 6.0)]
    for a, b in sil:
        for sa, sb in speech:
            assert b <= sa + 0.05 or a >= sb - 0.05, (a, b)
    assert len(sil) >= 2


def test_quant_frame_grid():
    ivs = V.quant([(1.003, 2.511), (2.52, 3.0)], 60)
    for a, b in ivs:
        assert abs(a * 60 - round(a * 60)) < 1e-3 and abs(b * 60 - round(b * 60)) < 1e-3
    assert ivs[0][1] <= ivs[1][0]


def test_cut_check_finds_cut_speech():
    its = [{"s": 1.0, "e": 3.0, "t": "잘린 줄"}, {"s": 4.0, "e": 6.0, "t": "멀쩡한 줄"}]
    ivs = [(1.0, 1.4), (4.0, 6.0)]
    bad = V.cut_check(its, ivs, [])
    assert [b["line"] for b in bad] == [1]
