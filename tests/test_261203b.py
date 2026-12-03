"""261203 검증 뒤 보강(형식 판별·말버릇·쉼 분포·짧은 머뭇거림·자막 확인)."""
import numpy as np

from planner import style as S
from planner import video as V


def _w(s, e, t, seg=0):
    return V.W(s, e, t, seg, True)


def test_habits_counts_reactions_and_repeats():
    ws = [(0, 0.2, "아"), (0.25, 0.8, "진짜?"), (1.0, 1.4, "고급"), (1.4, 1.9, "라인인데"), (1.95, 2.3, "고급"), (2.3, 2.8, "라인인데"),
          (3.0, 3.9, "어..."), (4.0, 4.3, "좋다.")]
    h = S.habits_from_words(ws, 60.0)
    assert h["reaction_per_min"] == 1.0  # '어...'(늘어진 머뭇거림)는 빼고 '아'만
    assert h["repeat_per_min"] == 1.0


def test_draft_style_sets_cut_policy_from_habits():
    rep = {"pace": {"pause": 0.1, "pause_q": [0.05, 0.06, 0.1, 0.15, 0.3, 0.5],
                    "habits": {"reaction_per_min": 1.2, "repeat_per_min": 0.5, "words": 900}}}
    cut = S.draft_style(rep, "x")["cut"]
    assert cut["keep_reactions"] is True and cut["repeat_policy"] == "confirm"
    assert cut["pause_q"][4] == 0.3
    rep["pace"]["habits"] = {"reaction_per_min": 0.0, "repeat_per_min": 0.0, "words": 900}
    cut = S.draft_style(rep, "x")["cut"]
    assert cut["keep_reactions"] is False and cut["repeat_policy"] == "auto"


def test_keep_reactions_keeps_only_reaction_shaped():
    st = {**V.STYLES["유잡스 기본"], "keep_reactions": True}
    words = [_w(0.0, 0.5, "좋아요."), _w(1.0, 1.2, "아"), _w(1.3, 1.8, "진짜?"),
             _w(2.5, 2.8, "그게"), _w(3.2, 4.0, "어..."), _w(4.1, 4.5, "그러니까")]
    kept = [w.t for w in V.choose(words, st)]
    assert "아" in kept and "어..." not in kept
    kept2 = [w.t for w in V.choose(words, {**st, "keep_reactions": False})]
    assert "아" not in kept2


def test_repeat_policy_confirm_moves_back_to_back_repeat_to_list():
    st = {**V.STYLES["유잡스 기본"], "repeat_policy": "confirm"}
    words = [_w(0.0, 0.4, "여기가"), _w(0.4, 0.8, "고급"), _w(0.8, 1.3, "라인인데"), _w(1.35, 1.7, "고급"), _w(1.7, 2.2, "라인인데"),
             _w(2.3, 2.6, "좋네요.")]
    kept = [w.t for w in V.choose(words, st)]
    assert kept.count("고급") == 2 and len(V._CONFIRM) == 1
    kept = [w.t for w in V.choose(words, {**st, "repeat_policy": "auto"})]
    assert kept.count("고급") == 1 and not V._CONFIRM


def test_pause_quantile_mapping_keeps_long_pauses_longer(tmp_path):
    import wave
    sr = 16000
    rng = np.random.default_rng(1)
    parts, gaps = [], [0.15] * 30 + [0.9] * 10
    for g in gaps:
        parts.append(rng.normal(0, 0.2, int(0.6 * sr)))
        parts.append(rng.normal(0, 0.001, int(g * sr)))
    x = np.concatenate(parts + [rng.normal(0, 0.2, int(0.6 * sr))])
    p = tmp_path / "v.wav"
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    total = len(x) / sr
    st = {**V.STYLES["유잡스 기본"], "pause": 0.1}
    flat = V.speech_intervals([], [], st, total, p)
    q = V.speech_intervals([], [], {**st, "pause_q": [0.05, 0.06, 0.1, 0.12, 0.4, 0.5]}, total, p)
    L = lambda ivs: sum(b - a for a, b in ivs)  # noqa: E731
    assert L(q) > L(flat) + 2.0  # 긴 쉼 10곳이 0.1초가 아니라 0.4~0.5초로 남는다


def test_video_format_still_camera_is_talk_without_face():
    f = np.full((180, 320, 3), 90, np.uint8)
    fs = [f.copy() for _ in range(40)]
    assert S.video_format(fs)["format"] == "talk"  # 얼굴이 화면 밖(몸만)이어도 고정 카메라면 혼자 말하기
    rng = np.random.default_rng(0)
    moving = [rng.integers(0, 255, (180, 320, 3), dtype=np.uint8) for _ in range(40)]
    assert S.video_format(moving)["format"] in ("vlog", "footage")


def test_subtitle_changes_detects_static_text():
    m = np.zeros((8, 192), bool)
    m[2:6, 40:150] = True
    same = [(900, m)] * 8
    assert S._changes(same) == 0.0
    rng = np.random.default_rng(0)
    var = [(900, rng.random((8, 192)) > 0.5) for _ in range(8)]
    assert S._changes(var) > 0.8


def test_confirm_items_shape(tmp_path):
    words = [_w(0.0, 0.4, "고급"), _w(0.4, 0.9, "라인인데"), _w(0.95, 1.3, "고급"), _w(1.3, 1.8, "라인인데")]
    out = V.confirm_items(words, [{"kind": "같은 말 두 번", "a": 0, "b": 2}], tmp_path / "none.wav", start=2)
    assert out and out[0]["id"] == "R3" and out[0]["s"] == 0.0 and out[0]["e"] == 0.95 and out[0]["kind"] == "같은 말 두 번"
