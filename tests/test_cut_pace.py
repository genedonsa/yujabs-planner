import numpy as np
from types import SimpleNamespace as N
from planner import style, video


def test_pace_measures_pause_and_silent_scene():
    sr = 16000
    rng = np.random.default_rng(0)
    parts, t, segs = [], 0.0, []
    for i in range(40):  # 말 0.6초 + 쉼 0.1초
        parts.append(rng.normal(0, 0.3, int(0.6 * sr)))
        parts.append(rng.normal(0, 0.001, int(0.1 * sr)))
        t += 0.7
    segs.append({"kind": "full", "start": t, "end": t + 4.0})
    parts.append(rng.normal(0, 0.001, int(4.0 * sr)))  # 말 없는 장면 4초
    parts.append(rng.normal(0, 0.3, int(1.0 * sr)))
    p = style.pace(np.concatenate(parts).astype(np.float32), segs)
    assert 0.08 <= p["pause"] <= 0.12
    assert p["silent_scenes"] == 1 and 3.5 <= p["silent_max"] <= 4.1
    st = style.draft_style({"pace": p}, "t")
    assert st["cut"]["keep_silent_scenes"] and abs(st["cut"]["pause"] - p["pause"]) < 1e-6


def test_keep_broll_clips_keeps_silent_clip_only():
    words = [N(s=i * 0.3, e=i * 0.3 + 0.2, t="말") for i in range(30)]  # 0~9초 말하는 촬영본
    ivs = [(0.0, 9.0)]
    out = video.keep_broll_clips(ivs, [10.0, 8.0], words, silent_max=4.0)
    assert out == [(0.0, 9.0), (12.0, 16.0)]
    assert video.keep_broll_clips(ivs, [10.0, 8.0], words, silent_max=0) == ivs
