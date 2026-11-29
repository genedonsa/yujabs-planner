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
            "title": {"text": "풀 자동화"}, "list": {"items": [{"text": "유튜브", "color": "#FF0000"}]}, "dots": {"fill": 0.8}}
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
