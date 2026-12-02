"""모션그래픽 틀: 콘봇이 직접 그린다(설치 없음). 화면 가득은 mp4, 얹는 것은 투명 mov."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner import compose, motion  # noqa: E402

FF = shutil.which("ffmpeg")


def test_stills_all_kinds():
    data = {"bars": {"items": [{"label": "조회수", "value": 0.8}, {"label": "신뢰", "value": 0.9, "highlight": True}]},
            "lines": {"up": "조회수", "down": "매출"}, "counter": {"to": 3340, "unit": "만 명"},
            "title": {"text": "풀 자동화"}, "list": {"items": [{"text": "유튜브", "color": "#FF0000"}]}, "dots": {"fill": 0.8},
            "board": {"layout": "flow", "title": "제목", "nodes": [{"head": "기획", "pill": "나"}]}, "subscribe": {"name": "내 채널"}}
    for k in motion.KINDS:
        im = motion.still(k, data[k], 5)
        assert im.size[0] > 100


@pytest.mark.skipif(not FF, reason="ffmpeg 없음")
def test_render_full_and_overlay(tmp_path):
    f, typ = motion.render("counter", {"to": 100, "unit": "명"}, 1.0, tmp_path / "c", ffmpeg=FF)
    assert typ == "full" and f.suffix == ".mp4" and f.stat().st_size > 1000
    f, typ = motion.render("list", {"items": [{"text": "가"}]}, 1.0, tmp_path / "l", ffmpeg=FF)
    assert typ == "overlay" and f.suffix == ".mov"
    r = subprocess.run([FF, "-hide_banner", "-i", str(f)], capture_output=True, text=True).stderr
    assert "rgba" in r  # 투명 배경


def test_phone_bezel(tmp_path):
    p, (x, y, w, h) = compose.phone_bezel(380, tmp_path / "ph.png")
    from PIL import Image
    im = Image.open(p)
    assert im.getpixel((x + w // 2, y + h // 2))[3] == 0  # 화면 자리는 투명
    assert h > w * 1.6


def test_mg_inserts_survive_edit(tmp_path):
    """파일 없는 모션그래픽 끼워 넣기가 저장 단계에서 빠지지 않는다(실사용 점검에서 발견)."""
    import json
    from planner import video as V
    out = tmp_path / "콘봇_완성"
    (out / "작업").mkdir(parents=True)
    items = [{"s": 1.0, "e": 2.0, "t": "가"}, {"s": 3.0, "e": 4.0, "t": "나"}]
    (out / "작업" / "edit.json").write_text(json.dumps({"source": "x.mp4", "style": "유잡스 기본", "total": 10,
                                                        "intervals": [[0.5, 4.5]], "items": items}), encoding="utf-8")
    V.edit_by_number(str(out), inserts=[{"line": 2, "kind": "mg", "mg": "bars", "data": {"items": []}, "dur": 3}], render=False)
    d = json.loads((out / "작업" / "edit.json").read_text(encoding="utf-8"))
    ins, _ = V.plan_inserts(d, None, tmp_path)
    assert ins and ins[0]["kind"] == "mg" and ins[0]["mg"] == "bars"


def test_measure_matches_own_look():
    """잰 값대로 그리면 다시 쟀을 때 같은 숫자가 나와야 한다(레퍼런스 따라 하기의 기준)."""
    from planner import motion
    m = motion.measure(motion.still("lines", {}, 6, at=5.5), 700)
    assert abs(m["bg_mean"] - motion.LOOK["bg_mean"]) < 2
    assert abs(m["grain"] - 4.4) < 0.8
    ws = [l for l in m["lines"] if l["y"] < 560]
    assert ws and abs(ws[0]["width"] - motion.LOOK["line_w"]) <= 1
    thick = motion.measure(motion.still("lines", {}, 6, at=5.5, look={"line_w": 14}), 700)
    assert [l for l in thick["lines"] if l["y"] < 560][0]["width"] >= 13
