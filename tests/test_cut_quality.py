"""컷편집 품질: 말끝을 먹지 않는지, '다시' 뒤 고쳐 말한 자리를 제대로 찾는지 (대표 촬영본 실측에서 나온 문제들)."""
import wave
from pathlib import Path

import shutil
import subprocess

import numpy as np

from planner import video as V


def _wav(path: Path, spans, total=6.0, sr=16000):
    t = np.arange(int(total * sr)) / sr
    x = np.random.default_rng(0).standard_normal(len(t)) * 0.002  # 방 소음
    for a, b, amp in spans:
        m = (t >= a) & (t < b)
        x[m] += amp * np.sin(2 * np.pi * 180 * t[m])
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def test_keeps_sentence_tail_that_transcript_cut_short(tmp_path):
    # 실제 말소리는 1.0~2.3초(끝 0.3초는 약한 '다' 소리), 받아쓰기는 2.0초에 끝났다고 알려 줌. 그 뒤 1.5초 쉼, 3.8초부터 다음 말
    wav = tmp_path / "v.wav"
    _wav(wav, [(1.0, 2.0, 0.3), (2.0, 2.3, 0.06), (3.8, 5.0, 0.3)])
    ws = [V.W(1.0, 2.0, "똑같다고", 0), V.W(3.8, 5.0, "합니다.", 1)]
    st = V.STYLES["유잡스 기본"]
    iv = V.speech_intervals(ws, V.choose(ws, st), st, 6.0, wav)
    end_first = max(b for a, b in iv if a < 2.0)
    assert end_first >= 2.3, iv          # 약한 말끝까지 남긴다
    gap_kept = sum(b - a for a, b in iv if 2.3 <= a < 3.8)
    assert sum(b - a for a, b in iv) < 4.0  # 긴 쉼은 줄였다


def test_old_style_would_cut_the_tail(tmp_path):
    wav = tmp_path / "v.wav"
    _wav(wav, [(1.0, 2.0, 0.3), (2.0, 2.3, 0.06), (3.8, 5.0, 0.3)])
    ws = [V.W(1.0, 2.0, "똑같다고", 0), V.W(3.8, 5.0, "합니다.", 1)]
    st = V.STYLES["유잡스 기본"]
    old = V.intervals(V.choose(ws, st), st, 6.0, sil=V.silences(wav), dropped=[])
    assert max(b for a, b in old if a < 2.0) < 2.3  # 예전 방식은 말끝을 먹었다 (이 테스트가 깨지면 비교 근거를 다시 볼 것)


def _words(text, start=0.0):
    out, t = [], start
    for k, w in enumerate(text.split()):
        out.append(V.W(t, t + 0.3, w, 0))
        t += 0.35
    return out


def test_restart_with_changed_first_word():
    # '그러니까 그 수요를 나눠 먹기가 한 겁니다 아 다시 그래서 그 수요를 나눠 먹은 거죠' → '그러니까'부터 '다시'까지 지움
    ws = _words("공급량이 늘어난거죠. 그러니까 그 수요를 나눠 먹기가 한 겁니다 아 다시 그래서 그 수요를 나눠 먹은 거죠")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert kept[:1] == ["공급량이"] and "늘어난거죠." in kept
    assert "그러니까" not in kept and "다시" not in kept
    assert kept[-6:] == ["그래서", "그", "수요를", "나눠", "먹은", "거죠"]


def test_meaningful_dasi_kept():
    ws = _words("영상 퀄리티도 훨씬 더 높아졌죠 그래서 다시 처음 질문으로 돌아가 보면요")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert "다시" in kept and "높아졌죠" in kept


def test_audio_cut_filter_has_fades():
    f = V._audio_cut([(1.0, 2.0), (3.0, 3.5)], 0.9)
    assert f.count("atrim=") == 2 and "afade=t=out" in f and "concat=n=2:v=0:a=1[a]" in f
    assert "start_sample=4800:end_sample=52800" in f  # (1.0-0.9)*48000 ~ (2.0-0.9)*48000


def test_analysis_continues_when_my_channel_has_no_long_videos(tmp_path, monkeypatch):
    from planner import engine as E

    def boom(url, limit=60, original_titles=True):
        raise RuntimeError("ERROR: [youtube:tab] UCxxxx: This channel does not have a videos tab")
    monkeypatch.setattr(E.collect, "channel_videos", boom)
    monkeypatch.setattr(E, "HOME", tmp_path)
    logs = []
    me = E.learn_me({"my_channel": "https://www.youtube.com/@new", "links": []}, logs.append)
    assert me["video_count"] == 0 and me["titles"] == []
    assert any("롱폼이 없어서" in m for m in logs)


def test_script_length_is_computed_not_guessed():
    from planner import planflow as PF
    md = "# 제목\n\n대본 틀: 없음 · 예상 길이 약 9분 · 내 이야기 2개\n\n## 대본 (그대로 읽는 용)\n### 1 · 0:00\n" + "가나다라마 " * 200 + "\n## 참고 자료\n"
    out, L = PF.stamp_length(md)
    assert L["syllables"] == 1000 and not L["midroll"]
    assert "예상 길이 약 9분" not in out and "대본 길이 약 2분 51초" in out and "중간 광고는 8분부터" in out


def test_style_box_subtitle_and_font_weight():
    from planner import style as S
    out = S._box_and_font([0.34, 0.33, 0.36], [0.27, 0.28, 0.25])
    assert out["box"] and 0.6 < out["box_opacity"] < 0.7 and out["font"] == "Pretendard Medium"
    assert S._box_and_font([0.95], [0.45]) == {"box": False, "fill": 0.45, "font": "Black Han Sans"}


def test_style_a_roll_when_graphics_dominate():
    from planner import style as S
    rng = np.random.default_rng(1)
    talk = rng.integers(80, 120, (14, 32)).astype(np.float32)
    sig = []
    for i in range(200):  # 70%가 그래픽(매번 다른 그림), 30%가 같은 말하는 장면
        sig.append(talk + rng.normal(0, 2, talk.shape) if i % 10 < 3 else rng.integers(0, 255, (14, 32)).astype(np.float32))
    a, d = S._a_roll_by_prototype(np.stack(sig))
    assert a is not None and abs(a.mean() - 0.3) < 0.03


def test_my_own_intro_music(tmp_path, monkeypatch):
    import subprocess
    from planner import bgm as B
    monkeypatch.setattr(B, "my_dir", lambda: tmp_path / "음악")
    src = tmp_path / "내인트로.mp3"
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=3", str(src)], check=True)
    name = B.add_mine(src)
    assert name == "내 음악: 내인트로.mp3" and B.known(name)
    assert any(x["name"] == name for x in B.names())
    wav = B.cached(name, tmp_path / "work")
    assert wav.exists() and wav.stat().st_size > 10000
    from planner import compose as C
    assert C.bgm_parts({"intro": name, "outro": name}, 60.0)[0][0] == name


def test_board_layouts_draw_and_cache(tmp_path):
    from planner import board as B, motion as M
    data = {"layout": "flow", "title": "① 시험 · 흐름", "nodes": [{"head": "① 수요", "icon": "person", "text": "가", "red": "나", "at": 0.5},
                                                              {"text": "글자만 카드", "at": 1.0}],
            "loop": {"text": "편집 시간↓", "red": "기획 · 가치", "at": 1.2}}
    for lay in ("flow", "panel", "photo", "count", "supply"):
        im = B.frame_board(1.5, 3.0, {**data, "layout": lay, "stages": [{"at": 0, "n": 2}], "to": 10})
        assert im.size == (1920, 1080) and im.getchannel("A").getextrema()[1] > 0
    assert B.board_key(2.5, 4.0, data) == B.board_key(2.6, 4.0, data) is not None  # 움직임 없는 순간은 같은 그림
    assert M.pos("board") == (0, 0)
    f, typ = M.render("subscribe", {"name": "내 채널"}, 0.5, tmp_path / "s", ffmpeg=V.ffmpeg())
    assert typ == "overlay" and f.exists()


def test_mg_at_line_and_image_names(tmp_path):
    (tmp_path / "자료").mkdir()
    (tmp_path / "자료" / "금.jpg").write_bytes(b"x")
    its = [{"s": 0.0, "e": 1.0}, {"s": 5.0, "e": 6.0}]
    out = V._mg_data({"nodes": [{"image": "금.jpg", "at_line": 2}]}, its, [(0.0, 10.0)], 1.0, [tmp_path / "자료"])
    assert out["nodes"][0]["at"] == 4.0 and Path(out["nodes"][0]["image"]) == tmp_path / "자료" / "금.jpg"


def test_restart_with_extra_word_first_time():
    ws = _words("이렇게 해서 편집 시간을 줄였다고 합니다. 여기서 이제 핵심은 이겁니다 AI가 다시 여기서 핵심은 이겁니다 미스터비스트는 AI로")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert kept.count("핵심은") == 1 and "다시" not in kept and "이제" not in kept and "합니다." in kept


def _words_gap(spec):
    out, t = [], 0.0
    for chunk, pause in spec:
        for w in chunk.split():
            out.append(V.W(t, t + 0.3, w, 0))
            t += 0.35
        t += pause
    return out


def test_abandoned_sentence_start_restarted():
    ws = _words_gap([("고민도 많으실 텐데요 오늘은 전 세계 1위", 3.0), ("오늘은 미스터비스트가 AI를 어떻게 바라보는지", 1.0),
                     ("본질을 강화하거나", 2.0), ("어떻게", 5.0), ("어떻게 하면 좋을지", 0.5)])
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert "1위" not in kept and kept.count("오늘은") == 1 and "텐데요" in kept
    assert kept.count("어떻게") == 2  # '바라보는지' 앞 하나 + 다시 시작한 하나


def test_long_abandoned_sentence_restarted():
    """대표 촬영본: 10낱말을 꺼냈다가 멈추고 같은 첫 낱말로 다시 시작 — 꺼낸 말 전부 지움."""
    ws = _words_gap([("고민도 많으실 텐데요 오늘은 전 세계 1위 유튜버 미스터 비스트가 AI를 어떻게 바라보고 활용하는지도", 2.0),
                     ("오늘은 미스터 비스트가 AI를 어떻게 바라보고 또 활용하는지", 1.0)])
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert "1위" not in kept and kept.count("오늘은") == 1 and "텐데요" in kept and kept.count("바라보고") == 1


def test_abandoned_sentence_after_pause_restarted():
    """맥 받아쓰기: 앞 문장 끝('텐데요')과 꺼낸 말 사이에 쉼이 있어 꺼낸 말이 한 문장으로 떨어진 경우도 지움."""
    ws = _words_gap([("고민도 많으실 텐데요", 0.9),
                     ("오늘은 전 세계 1위 유튜버 미스터 비스트가 AI를 어떻게 바라보고 활용하는지도", 2.0),
                     ("오늘은 미스터 비스트가 AI를 어떻게 바라보고 또 활용하는지", 1.0)])
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert "1위" not in kept and kept.count("오늘은") == 1 and "텐데요" in kept
    ws = _words_gap([("오늘은 날씨가 좋네", 1.0), ("오늘은 산책을 갑니다", 1.0)])
    assert [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])].count("오늘은") == 2


def test_restart_rephrased_clause_keeps_clause_before():
    """'상품력을 강화해서 안 팔리고는 못백이게 만들 다시 어떻게 하면…': '강화해서'까지는 남기고 고친 뒷부분만 지움.
    이어서 같은 물음을 또 다시 말한 앞 테이크('어떻게 하면 안 사고 못백이지?')도 지움(대표 촬영본 사람 편집과 같게)."""
    ws = _words_gap([("그게 팔리지 않는다면 상품력을 강화해서 안 팔리고는 못백이게 만들", 0.6),
                     ("다시 어떻게 하면 안 사고 못백이지?", 5.0),
                     ("어떻게 하면 다시 어떻게 하면 안 사고 못백이는 같이 있는 상품 만들 수 있을까?", 4.5),
                     ("다시 어떻게 하면 안 사고 못 백이는 교육 상품 만들 수 있을까에 대해서", 1.0)])
    kept = " ".join(w.t for w in V.choose(ws, V.STYLES["유잡스 기본"]))
    assert kept == "그게 팔리지 않는다면 상품력을 강화해서 어떻게 하면 안 사고 못 백이는 교육 상품 만들 수 있을까에 대해서"


def test_restart_extra_word_keeps_no_lone_first_word():
    """'여기서 이제 핵심은 이겁니다 AI가 다시 여기서 핵심은 이겁니다' → 앞의 '여기서'도 남지 않는다."""
    ws = _words("합니다. 여기서 이제 핵심은 이겁니다 AI가 다시 여기서 핵심은 이겁니다 미스터비스트는 AI로")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert kept.count("여기서") == 1 and "이제" not in kept and kept[0] == "합니다."


def test_immediate_repeat_drops_first_copy():
    ws = _words("사우디에서 열린 행사에 미스터 비스트가 미스터 비스트가 나왔어요 본질 본질적인 가치 진짜 진짜 중요해요")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert kept.count("미스터") == 1 and "본질" not in kept and "본질적인" in kept
    assert kept.count("진짜") == 2  # 강조로 두 번 말한 것은 남김


def test_normal_sentence_same_first_word_kept():
    ws = _words_gap([("오늘은 날씨가 좋네요.", 1.0), ("오늘은 산책을 갑니다.", 1.0)])
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert kept.count("오늘은") == 2


def test_audio_repeat_found_even_without_transcript(tmp_path):
    # 같은 말(소리)을 두 번: 받아쓰기가 한 번만 적어도 앞 테이크를 소리로 찾아 지운다
    sr = 16000
    rng = np.random.default_rng(3)
    def syl(seed, n=6):  # 말소리 비슷한 것: 0.2초마다 다른 높이·울림의 소리
        r = np.random.default_rng(seed)
        out = []
        for _ in range(n):
            tt = np.arange(int(0.2 * sr)) / sr
            f0, f1 = r.uniform(110, 220), r.uniform(400, 2500)
            v = 0.2 * np.sin(2 * np.pi * f0 * tt) + 0.1 * np.sin(2 * np.pi * f1 * tt) + 0.03 * r.standard_normal(len(tt))
            out.append(v * np.hanning(len(tt)) ** 0.3)
        return np.concatenate(out).astype(np.float32)
    phrase, other = syl(1), syl(2)
    sil = lambda s: (rng.standard_normal(int(s * sr)) * 0.002).astype(np.float32)
    x = np.concatenate([sil(1.0), other, sil(0.8), phrase, sil(1.0), phrase, other, sil(1.0)])
    p = tmp_path / "r.wav"
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    db = V._db10(p)
    fl, ld = V._levels(db)
    rep = V._audio_repeats(p, db > fl + 0.3 * max(ld - fl, 12))
    assert len(rep) == 1 and abs(rep[0][0] / 100 - 3.0) < 0.15  # 첫 번째 phrase(3.0초~)
    assert V._audio_repeats(p, np.zeros(10, bool)) == []


def test_several_restarts_in_a_row_keep_the_fixed_part():
    ws = _words("계속 잡아나가긴 해야겠지만 영상을 시청하는데 그렇게 아 다시 시청하는데 그렇게 크게 문제가 될 정도는 아니기 때문에 이렇게 아 다시 이렇게 최종 아 다시 최종 AI가 편집한")
    kept = [w.t for w in V.choose(ws, V.STYLES["유잡스 기본"])]
    assert "문제가" in kept and "아니기" in kept and kept.count("시청하는데") == 1 and kept[-3:] == ["최종", "AI가", "편집한"]


def test_ghost_line_and_blip_removed():
    its = [{"s": 0.0, "e": 2.0, "t": "남는 줄"}, {"s": 3.0, "e": 5.5, "t": "소리로 지운 줄"}, {"s": 6.0, "e": 8.0, "t": "다음 줄"}]
    ivs = [(0.0, 2.0), (3.05, 3.27), (6.0, 8.0)]
    out, iv2 = V.drop_ghost_lines(its, ivs)
    assert [i["t"] for i in out] == ["남는 줄", "다음 줄"] and (3.05, 3.27) not in iv2
    its2 = [{"s": 0.0, "e": 6.5, "t": "앞 테이크는 지우고 다시 말한 것만"}]
    assert V.drop_ghost_lines(its2, [(4.4, 6.5)])[0] == its2  # 다시 말한 부분이 남았으면 줄은 그대로


def test_hold_shifts_everything_after(tmp_path):
    holds = V.hold_list([{"at": 10.0, "dur": 8.0, "hold": True, "kind": "full"}, {"at": 3.0, "dur": 2.0, "kind": "full"}])
    assert holds == [(10.0, 8.0)]
    subs, ex, ins, zm = V.apply_holds(holds, [(8.0, 10.0, "들어보시죠"), (10.0, 12.0, "다음 줄")], [(10.0, 12.0, "강조", "emph")],
                                      [{"at": 10.0, "dur": 8.0, "hold": True, "kind": "full"}, {"at": 11.0, "dur": 3, "kind": "mg"}],
                                      [(11.0, 11.5)])
    assert subs == [(8.0, 10.0, "들어보시죠"), (18.0, 20.0, "다음 줄")] and ex[0][:2] == (18.0, 20.0)
    assert ins[0]["at"] == 10.0 and ins[0]["pip"] is False and ins[1]["at"] == 19.0 and zm == [(19.0, 19.5)]
    if not shutil.which("ffmpeg"):
        return
    src = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1920x1080:r=30:d=3", "-f", "lavfi", "-i",
                    "sine=r=48000:d=3", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    out = V._insert_holds(V.ffmpeg(), src, [(1.0, 2.0)], 30, tmp_path)
    assert abs(V._duration(out) - 5.0) < 0.15


def test_line_color_for_quotes(tmp_path):
    its = [{"s": 0, "e": 2, "t": "보통 줄"}, {"s": 2, "e": 4, "t": "이거 AI로 딸깍해서", "color": "#FFE14D"}]
    ex = V.overlays(its, [(0, 4)])
    V.write_subs(V.place(its, [(0, 4)]), tmp_path, V.STYLES["유잡스 기본"], extras=ex, look={"subtitle": {"box": True}})
    ds = [l for l in (tmp_path / "자막.ass").read_text(encoding="utf-8").splitlines() if l.startswith("Dialogue")]
    assert ds[0].endswith(",보통 줄") and "\\c&H004DE1FF&}이거 AI로" in ds[1] and len(ds) == 2


def test_hold_after_word_splits_line(tmp_path):
    (tmp_path / "작업").mkdir()
    (tmp_path / "작업" / "words.json").write_text('[[10.0, 10.5, "한", 0, true], [10.5, 10.9, "번", 0, true], '
                                                  '[10.9, 11.4, "보시죠", 0, true], [11.8, 12.3, "미스터", 0, true]]', encoding="utf-8")
    ts = V._after_time(tmp_path, {"s": 10.0, "e": 12.3, "t": "한 번 보시죠 미스터"}, "보시죠")
    assert abs(ts - 11.6) < 0.01
    holds = [(11.6, 6.0)]
    subs, *_ = V.apply_holds(holds, [(10.0, 12.3, "한 번 보시죠 미스터")], [], [{"at": 11.6, "dur": 6, "hold": True, "after": "보시죠"}], [])
    assert subs == [(10.0, 11.6, "한 번 보시죠"), (17.6, 18.3, "미스터")]


def test_hold_line_starting_a_bit_early_moves_after_hold():
    subs, *_ = V.apply_holds([(10.0, 8.0)], [(9.8, 12.0, "다음 줄"), (8.0, 9.8, "앞 줄")], [], [{"at": 10.0, "dur": 8, "hold": True}], [])
    assert (18.0, 20.0, "다음 줄") in subs and (8.0, 9.8, "앞 줄") in subs


def test_hold_line_starting_hair_before_hold_does_not_span_it():
    """줄 시작이 멈춤보다 0.01초 앞(반올림 차이)이어도 멈춤 동안 번역 자막 밑에 깔리지 않는다."""
    subs, *_ = V.apply_holds([(50.8, 8.7)], [(50.795, 53.0, "다음 줄")], [], [{"at": 50.8, "dur": 8.7, "hold": True}], [])
    assert subs == [(59.5, 61.7, "다음 줄")]


def test_board_line_numbers_survive_dropped_lines(tmp_path):
    """앞 줄을 빼도 도식의 등장 시점(at_line)·끝(end_line)이 원래 줄에 맞는다."""
    import json
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    items = [{"s": float(i), "e": float(i) + 0.9, "t": f"줄{i}"} for i in range(10)]
    (out / "작업" / "edit.json").write_text(json.dumps({"source": "x.mp4", "style": "유잡스 기본", "total": 10,
                                                        "intervals": [[0, 10]], "items": items}), encoding="utf-8")
    V.edit_by_number(str(out), drop=[2, 3], render=False, inserts=[
        {"line": 6, "kind": "mg", "mg": "board", "end_line": 8, "data": {"layout": "flow", "nodes": [{"text": "가", "at_line": 7}]}}])
    d = json.loads((out / "작업" / "edit.json").read_text(encoding="utf-8"))
    keep = [x for i, x in enumerate(d["items"]) if i not in (1, 2)]
    ivs = [(0.0, 1.0), (3.0, 10.0)]
    ins, _ = V.plan_inserts(dict(d, items=keep, intervals=ivs), None, tmp_path)
    assert ins[0]["at"] == 3.0 and ins[0]["data"]["nodes"][0]["at"] == 1.0 and abs(ins[0]["dur"] - 3.15) < 0.01


def test_emphasis_phrase_spanning_two_lines_is_shown_whole(tmp_path):
    its = [{"s": 0, "e": 2, "t": "끝이 아닙니다", "emph": "끝이 아닙니다"}, {"s": 2, "e": 3, "t": "다음 줄"},
           {"s": 3, "e": 5, "t": "익숙해졌는데 10만 시간은 정말 말도", "emph": "10만 시간은 정말 말도 안 되죠"}, {"s": 5, "e": 5.6, "t": "안 되죠"}]
    V.write_subs(V.place(its, [(0, 6)]), tmp_path, V.STYLES["유잡스 기본"], extras=V.overlays(its, [(0, 6)]),
                 look={"subtitle": {"box": True}, "emphasis": {"mode": "big_sub"}})
    ds = [l.split(",", 9)[3] + "|" + l.split(",", 9)[9] for l in (tmp_path / "자막.ass").read_text(encoding="utf-8").splitlines() if l.startswith("Dialogue")]
    assert ds == ["Big|끝이 아닙니다", "Default|다음 줄", "Big|10만 시간은 정말 말도 안 되죠"]


def test_emphasis_starting_mid_line_keeps_lead_words(tmp_path):
    """'하는 질문에 미스터비스트의' 줄에 '미스터비스트의 답변부터 들어보시죠' 강조 → 앞 말은 보통 자막으로 남는다."""
    import json
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    ws = [[10.0, 10.4, "하는", 0, True], [10.4, 10.9, "질문에", 0, True], [11.0, 11.9, "미스터비스트의", 0, True]]
    (out / "작업" / "words.json").write_text(json.dumps(ws), encoding="utf-8")
    its = [{"s": 10.0, "e": 11.9, "t": "하는 질문에 미스터비스트의", "emph": "미스터비스트의 답변부터 들어보시죠", "keep": True}]
    res = V._split_emph_lines(out, its)
    assert [x["t"] for x in res] == ["하는 질문에", "미스터비스트의"]
    assert "emph" not in res[0] and res[1]["emph"].startswith("미스터비스트의") and 10.9 <= res[1]["s"] <= 11.0


def test_line_break_never_splits_attached_piece():
    ws = [V.W(0, .5, "미스터비스트", 0), V.W(.5, 1, "영상", 0), V.W(1, 1.4, "한", 0), V.W(1.4, 1.6, "번", 0),
          V.W(1.6, 2.0, "보셨을", 0), V.W(2.0, 2.1, "지", 0), V.W(2.1, 2.6, "모르겠는데", 0)]
    lines = [x["t"] for x in V.items(ws, 16)]
    assert not any(t.startswith("지") for t in lines), lines


def test_brush_emphasis_line_uses_brush_style(tmp_path):
    """강조 종류 'brush'(놀람·과장 반응) 줄은 빨간 붓글씨 스타일로, 다른 강조 줄은 그대로 큰 글씨."""
    look = {"subtitle": {"font": "Pretendard Medium", "size": 80, "y": 948, "box": True},
            "emphasis": {"mode": "big_sub", "font": "Black Han Sans", "size": 120, "y": 900}}
    subs = [(0.0, 2.0, "10만 시간은 정말 말도 안 되죠"), (2.0, 4.0, "가치가 계속 높아질 거라고요")]
    ex = [(0.0, 2.0, "10만 시간은 정말 말도 안 되죠", "emph"), (0.0, 2.0, "brush", "emphkind"), (2.0, 4.0, "가치가 계속 높아질 거라고요", "emph")]
    st = dict(V.STYLES["유잡스 기본"])
    _, ass = V.write_subs(subs, tmp_path, st, extras=ex, look=look)
    txt = ass.read_text(encoding="utf-8")
    assert "Style: Brush,East Sea Dokdo" in txt
    assert ",Brush,,0,0,0,," in txt and "말도 안 되죠" in txt.split(",Brush,,0,0,0,,")[1].split("\n")[0]
    assert ",Big,,0,0,0,," in txt  # 다른 강조 줄


def test_emphasis_starting_at_line_end_fragment_splits(tmp_path):
    """'…익숙해졌는데 10만 | 시간은 정말 말도 안 되죠'처럼 강조가 줄 끝 짧은 조각에서 시작해도 앞 말은 보통 자막으로."""
    import json
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    ws = [[0.0, 0.5, "이제야", 0, True], [0.5, 0.7, "좀", 0, True], [0.7, 1.6, "익숙해졌는데", 0, True], [1.7, 2.2, "10만", 0, True]]
    (out / "작업" / "words.json").write_text(json.dumps(ws), encoding="utf-8")
    its = [{"s": 0.0, "e": 2.2, "t": "이제야 좀 익숙해졌는데 10만", "emph": "10만 시간은 정말 말도 안 되죠", "emph_kind": "brush"}]
    res = V._split_emph_lines(out, its)
    assert [x["t"] for x in res] == ["이제야 좀 익숙해졌는데", "10만"]
    assert "emph" not in res[0] and res[1]["emph"].startswith("10만") and res[1]["emph_kind"] == "brush"


def test_rerender_keeps_emphasis_kind():
    import inspect
    src = inspect.getsource(V.rerender)
    assert '"emph_kind"' in src


def test_logo_only_on_talking_scenes(tmp_path):
    """스타일 logo.only_aroll: 화면 가득 사진·설명 도식 동안은 로고를 내린다(레퍼런스 실측)."""
    look = {"subtitle": {"box": True}, "logo": {"text": "유튜브잡스", "x": 50, "y": 55, "only_aroll": True}}
    ins = [{"at": 2.0, "dur": 3.0, "kind": "full"}, {"at": 7.0, "dur": 2.0, "kind": "overlay", "mg": "board"}]
    V.write_subs([(0.0, 10.0, "말")], tmp_path, V.STYLES["유잡스 기본"], look=look, inserts=ins)
    lg = [l for l in (tmp_path / "자막.ass").read_text(encoding="utf-8").splitlines() if l.startswith("Dialogue") and ",Logo," in l]
    spans = [(l.split(",")[1], l.split(",")[2]) for l in lg]
    assert spans[0] == ("0:00:00.00", "0:00:02.00") and spans[1][0] == "0:00:05.00" and spans[1][1] == "0:00:07.00"


def test_subtitle_lines_keep_meaning_chunks():
    """261203: 꾸미는 말과 받는 말('AI가 쓴 글의 양이')을 줄 경계로 떼지 않는다."""
    txt = "최근에 보니까 AI가 쓴 글의 양이 이미 사람이 쓴 글의 양을 넘어섰고 그 차이가 더 점점 벌어지고 있다고 하는데요."
    ws, t = [], 0.0
    for x in txt.split():
        ws.append(V.W(t, t + 0.3, x, 0))
        t += 0.32
    lines = [x["t"] for x in V.items(ws, 16)]
    assert not any(l.endswith(("쓴", "글의", " 그", " 더")) for l in lines), lines
    assert not any(l.startswith("쓴") for l in lines), lines


def test_edge_fix_protects_word_end_and_drops_leftover():
    import numpy as np
    db = np.full(1000, -70.0)
    db[100:130] = -30  # 남길 말 끝('있죠')이 받아쓰기 시간(1.10) 뒤 1.30까지 이어짐
    db[500:530] = -30  # 지울 말의 남은 조각('다시') 5.00~5.30, 쉼 5.30~5.75
    db[575:700] = -30  # 다음 남길 말 5.75~
    voice = db > -50
    words = [(4.9, 6.6, "오늘은")]  # 받아쓰기가 '오늘은'을 쉼 너머까지 늘여 적음
    a, b = V._edge_fix(db, voice, 1.10, 4.95, words)
    assert a >= 1.29 and b >= 5.7


def test_near_identical_repeat_is_cut():
    """261203: 두 번째를 조금 다르게 받아 적은 같은 말 두 번도 앞 것을 지운다."""
    ws = [V.W(0, .4, "높이에", 0), V.W(.4, .9, "재방을", 0), V.W(.9, 1.2, "싹해", 0),
          V.W(1.2, 1.7, "터높이에", 0), V.W(1.7, 2.2, "재방을", 0), V.W(2.2, 2.5, "싹해", 0), V.W(2.5, 3.0, "됩니다.", 0)]
    st = {**V.STYLES["유잡스 기본"]}
    kept = V.choose(ws, st)
    assert [w.t for w in kept][:1] == ["터높이에"]
