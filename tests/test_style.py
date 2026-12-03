"""편집 스타일: 레퍼런스 영상을 재고(analyze) → 초안 → 저장 → 시안 사진(preview)까지."""
import json
import subprocess
from pathlib import Path

from planner import style as SY
from planner import video as V


def _ff(*a):
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", *a], check=True)


def test_analyze_save_preview(tmp_path, monkeypatch):
    import planner.engine as E
    monkeypatch.setattr(E, "HOME", tmp_path / "home")
    ref = tmp_path / "ref.mp4"
    # 말하는 장면(회색) 사이에 3초 화면 가득 B롤(빨강)이 두 번
    _ff("-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=30:duration=20", "-f", "lavfi", "-i", "color=c=red:size=640x360:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=200:duration=20",
        "-filter_complex", "[0:v][1:v]overlay=enable='between(t,5,8)+between(t,13,16)':eof_action=repeat[v]",
        "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(ref))
    rep = SY.analyze(ref, tmp_path / "an", log=lambda m: None)
    assert rep["broll"]["full_per_min"] > 3 and 2.0 <= rep["broll"]["full_avg_sec"] <= 4.0
    st = SY.draft_style(rep, "테스트/스타일")
    st["logo"] = {"text": "내채널", "x": 50, "y": 40}
    p = SY.save(st)
    assert p.exists() and SY.load("테스트 스타일")["logo"]["text"] == "내채널"
    assert [x["name"] for x in SY.list_styles()] == ["테스트 스타일"]
    # 시안: 완성본 edit.json + 촬영본으로 사진 2장
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    (out / "작업" / "edit.json").write_text(json.dumps({"source": str(ref), "style": "유잡스 기본", "total": 20, "intervals": [[0, 20]],
                                                     "items": [{"s": 1, "e": 3, "t": "첫 줄"}, {"s": 9, "e": 11, "t": "둘째 줄", "emph": "둘째"}]},
                                                    ensure_ascii=False), encoding="utf-8")
    fs = V.preview(str(out), SY.load("테스트 스타일"), [2, 10], str(tmp_path / "시안"))
    assert len(fs) == 2 and all(Path(f).stat().st_size > 5000 for f in fs)
    ass = (tmp_path / "시안" / "자막.ass").read_text(encoding="utf-8")
    assert "내채널" in ass and ",Big," in ass


def test_sfx_are_made_locally(tmp_path):
    from planner import compose
    for k in ("whoosh", "pop", "hit", "ding"):
        p = compose.sfx(k, tmp_path)
        assert p.exists() and p.stat().st_size > 2000
    assert compose.sfx("없는소리", tmp_path) is None


def test_line_chars_from_reference_widths():
    """대표 편집본 실측(글자 높이 56px, 한 줄 너비 중앙값 728px·상위 10% 914px) → 한 줄 16자."""
    from planner import style as S
    lc = S._line_chars([728] * 20 + [914] * 3 + [524, 581], [56] * 25, 56.0)
    assert lc["max_chars"] == 16 and 13 <= lc["chars_med"] <= 14


def test_draft_style_takes_measured_line_length():
    from planner import style as S
    rep = {"subtitle": {"found": True, "size": 81, "y": 948, "outline": 0, "color": "#FFFFFF", "max_chars": 16}}
    assert S.draft_style(rep, "x")["subtitle"]["max_chars"] == 16


def test_items_respect_max_chars():
    from planner import video as V
    ws = [V.W(i * 0.5, i * 0.5 + 0.4, t, 0) for i, t in enumerate("한국에는 아직 거의 알려지지 않았더라고요 그래서 오늘은".split())]
    assert all(len(x["t"]) <= 16 + 4 for x in V.items(ws, 16))
    assert len(V.items(ws, 16)) > len(V.items(ws, 30))
