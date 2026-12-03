"""편집 스타일 합성: 끼워 넣기(화면 가득·작은 창)·출처 표시·로고 자리 옮김·확대·효과음이 실제 ffmpeg로 만들어지는지."""
import json
import subprocess
from pathlib import Path


from planner import video as V


def _ff(*a):
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", *a], check=True)


def test_inserts_zoom_sfx_render(tmp_path, monkeypatch):
    src = tmp_path / "shoot.mp4"
    _ff("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=8", "-f", "lavfi", "-i", "sine=frequency=300:duration=8",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
    clip = tmp_path / "자료" / "broll.mp4"
    clip.parent.mkdir()
    _ff("-f", "lavfi", "-i", "color=c=red:size=640x360:rate=30:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip))
    from PIL import Image
    Image.new("RGB", (400, 240), (30, 120, 220)).save(tmp_path / "자료" / "cap.png")
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    items = [{"s": 0.2, "e": 2.5, "t": "첫 줄"}, {"s": 2.6, "e": 5.0, "t": "둘째 줄 3,340만 명"}, {"s": 5.1, "e": 7.8, "t": "셋째 줄"}]
    (out / "작업" / "edit.json").write_text(json.dumps({"source": str(src), "style": "테스트 스타일", "total": 8,
                                                     "intervals": [[0, 8]], "items": items, "src_folder": str(tmp_path)}, ensure_ascii=False), encoding="utf-8")
    look = {"name": "테스트 스타일", "subtitle": {"font": "Pretendard Black", "size": 80, "y": 996},
            "logo": {"text": "내채널", "x": 52, "y": 40}, "sfx": {"broll": "whoosh", "popup": "pop", "emphasis": "hit", "gain_db": -4},
            "zoom": {"scale": 1.1}}
    monkeypatch.setattr(V, "resolve", lambda name: (V.STYLES["유잡스 기본"], look))
    res = V.edit_by_number(str(out), emphasis={"2": "3,340만"}, zoom=["2"], inserts=[
        {"line": 1, "file": "broll.mp4", "dur": 2, "label": "출처: 테스트 채널"},
        {"line": 3, "file": "cap.png", "dur": 2, "kind": "popup"}], log=lambda m: None)
    assert Path(res["final"]).exists() and abs(V._duration(Path(res["final"])) - 8) < 0.6
    ass = (out / "자막.ass").read_text(encoding="utf-8")
    assert "출처: 테스트 채널" in ass and "\\an9" in ass  # 출처 표시 동안 로고는 오른쪽 위로
    assert ",Big," in ass  # 강조 줄은 자막을 크게
    script = (out / "작업" / "compose.txt").read_text(encoding="utf-8")
    assert "overlay" in script and "drawbox" in script and "amix" in script and "eval=frame" in script
    # 끼워 넣은 구간(0.2~2.2초)은 빨간 화면
    _ff("-ss", "1.2", "-i", res["final"], "-frames:v", "1", str(tmp_path / "f.png"))
    px = Image.open(tmp_path / "f.png").convert("RGB").resize((8, 8)).getpixel((4, 2))
    assert px[0] > 150 and px[1] < 90, px


def test_hold_insert_pauses_speech(tmp_path, monkeypatch):
    """'들어보시죠' 뒤 자료 영상만 보여 주는 곳: 말이 멈추고 영상 길이가 그만큼 늘며, 자료 영상 소리도 들어간다."""
    src = tmp_path / "shoot.mp4"
    _ff("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=6", "-f", "lavfi", "-i", "sine=frequency=300:duration=6",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
    clip = tmp_path / "자료" / "talk.mp4"
    clip.parent.mkdir()
    _ff("-f", "lavfi", "-i", "color=c=red:size=640x360:rate=30:duration=4", "-f", "lavfi", "-i", "sine=frequency=900:duration=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip))
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    items = [{"s": 0.2, "e": 2.9, "t": "들어보시죠"}, {"s": 3.0, "e": 5.8, "t": "다음 줄"}]
    (out / "작업" / "edit.json").write_text(json.dumps({"source": str(src), "style": "테스트 스타일", "total": 6,
                                                     "intervals": [[0, 6]], "items": items, "src_folder": str(tmp_path)}, ensure_ascii=False), encoding="utf-8")
    look = {"name": "테스트 스타일", "subtitle": {"font": "Pretendard Black", "size": 80, "y": 996}}
    monkeypatch.setattr(V, "resolve", lambda name: (V.STYLES["유잡스 기본"], look))
    res = V.edit_by_number(str(out), inserts=[{"line": 2, "file": "talk.mp4", "dur": 3, "hold": True,
                                                "subs": [[0, 2.5, "번역 자막"]], "label": "출처: 테스트"}], log=lambda m: None)
    assert abs(V._duration(Path(res["final"])) - 9) < 0.6
    from PIL import Image
    _ff("-ss", "4.0", "-i", res["final"], "-frames:v", "1", str(tmp_path / "h.png"))
    px = Image.open(tmp_path / "h.png").convert("RGB").resize((8, 8)).getpixel((4, 2))
    assert px[0] > 150 and px[1] < 90, px
    ass = (out / "자막.ass").read_text(encoding="utf-8")
    assert "번역 자막" in ass and "다음 줄" in ass
    assert "0:00:06" in [l.split(",")[1][:7] for l in ass.splitlines() if "다음 줄" in l]  # 다음 줄은 멈춤(3초) 뒤로
    assert "[hd0]" in (out / "작업" / "compose.txt").read_text(encoding="utf-8")
