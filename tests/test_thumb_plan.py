"""기획안 썸네일: 원본 문구 한국어판으로 회원 템플릿 시안을 만들고 화면에 보낸다."""
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner import thumbnail as TH  # noqa: E402


def test_lines_from_plan():
    md = "# 제목\n\n## 썸네일 시안용 문구\n```\n1. 구독자를 위해 / 영상 만들지 마세요!\n```\n"
    assert TH.lines_from_plan(md) == ("구독자를 위해", "영상 만들지 마세요!")
    assert TH.lines_from_plan("# 제목만") == ("", "")


def test_template_and_styles(tmp_path):
    bg = tmp_path / "원본썸네일.jpg"
    Image.new("RGB", (1280, 720), (120, 100, 90)).save(bg)
    tpl = tmp_path / "tpl.png"
    t = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    t.paste((255, 0, 0, 255), (0, 0, 1280, 20))  # 위쪽 빨간 띠(템플릿)
    t.save(tpl)
    for pos in ("bottom", "top", "left"):
        s = {"text_position": pos, "thumb_band": pos != "left", "template": str(tpl), "thumb_font": "Pretendard Black"}
        p = TH.make_plan_thumb(tmp_path, "x", "구독자를 위해", "영상 만들지 마세요!", s)
        im = Image.open(p).convert("RGB")
        assert im.size == (1280, 720)
        assert im.getpixel((640, 10))[0] > 200  # 템플릿이 덮였는지
    assert (tmp_path / "썸네일.json").exists()
    assert TH.data_url(p).startswith("data:image/jpeg;base64,")
