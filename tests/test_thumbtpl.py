"""썸네일 템플릿: 아는 값으로 그린 레퍼런스를 재서 같은 값이 나오는지, 회원 문구로 다시 그릴 수 있는지."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner import thumbtpl as TT  # noqa: E402


def _reference(p: Path) -> Path:
    """세로 그라데이션 배경 + 흰 Bold 글줄 + 빨간 강조 상자 위 흰 글자 + 노란 BHS 줄 + 재생 시간 상자."""
    a = np.zeros((720, 1280, 3), np.uint8)
    a[..., 0] = np.linspace(30, 90, 720)[:, None]
    a[..., 1] = np.linspace(40, 70, 1280)[None, :]
    a[..., 2] = 60
    im = Image.fromarray(a)
    d = ImageDraw.Draw(im)
    f = TT._font("gothic-700", 96)
    d.text((420, 120), "일본에서 산 신축집", font=f, fill="#FFFFFF")
    d.rectangle((700, 300, 1000, 420), fill="#E4371C")
    d.text((420, 310), "모두 합쳐 ", font=f, fill="#FFFFFF")
    d.text((420 + d.textlength("모두 합쳐 ", font=f), 310), "3억", font=f, fill="#FFFFFF")
    d.text((640, 520), "드디어 공개", font=TT._font("display", 110), fill="#F8FC44", anchor="mt")
    d.rectangle((1150, 660, 1260, 705), fill="#101010")
    im.save(p)
    return p


ROUGH = {
    "background": {"kind": "photo", "blur": 10},
    "person": {"face_cx": .17, "face_cy": .45, "face_h": .4},
    "ignore": [[.89, .9, .99, .99]],
    "texts": [
        {"role": "상황", "text": "일본에서 산 신축집", "box": [.31, .12, .99, .33], "font": "gothic", "align": "l", "color_hint": "#FFFFFF"},
        {"role": "숨긴 숫자", "segments": [["모두 합쳐 ", "#FFFFFF"], ["3억", ["#FFFFFF", "#FF0000"]]], "box": [.31, .4, .8, .6],
         "highlight": [.54, .41, .79, .59], "font": "gothic", "align": "l"},
        {"role": "강조 키워드", "text": "드디어 공개", "box": [.25, .68, .75, .93], "font": "display", "align": "c", "color_hint": "#FFFF00"},
    ],
    "photo_guide": "회원 집 거실", "analysis": "숫자를 숨겨 클릭", "title_relation": "제목은 방법",
}


def test_refine_measures_known_values(tmp_path):
    ref = _reference(tmp_path / "ref.png")
    tpl = TT.refine(ref, json.loads(json.dumps(ROUGH)))
    t1, t2, t3 = tpl["texts"]
    assert t1["color"] == "#FFFFFF"
    assert t1["font"] in ("gothic-600", "gothic-700", "gothic-800")   # Bold로 그린 것 → Bold 근처
    assert abs(t1["x"] - 420 / 1280) < .01
    assert abs(t1.get("tracking", 0)) < .03
    assert t2["hl"]["color"] == "#E4371C"
    assert t2["segments"][1][1][1] == "#E4371C"  # 강조 상자 색은 눈대중(#FF0000)이 아니라 잰 값
    assert t3["font"] == "display" and t3["align"] == "c" and abs(t3["x"] - .5) < .01
    y = np.asarray(Image.open(ref).convert("RGB"))[600, 640]
    assert TT._cdist(np.asarray([[*TT._rgb_of(t3["color"])]]), y)[0] < 40 or t3["color"].startswith("#F")


def test_save_render_and_listing(tmp_path):
    ref = _reference(tmp_path / "ref.png")
    tpl = TT.refine(ref, json.loads(json.dumps(ROUGH)))
    TT.save(tmp_path, "빨간 상자", ref, tpl)
    lst = TT.listing(tmp_path)
    assert lst[0]["name"] == "빨간 상자" and lst[0]["lines"][1]["role"] == "숨긴 숫자"
    assert lst[0]["lines"][0]["chars"] == 8
    t = TT.load(tmp_path, "빨간 상자")
    same = TT.render(t, ["태국에서 산 신축집", [["모두 합쳐 ", "main"], ["5억", "hl"]], "드디어 공개"], tmp_path / "a.jpg")
    assert Image.open(same["file"]).size == (1280, 720)
    assert not any("작아졌어요" in w for w in same["warnings"])
    longer = TT.render(t, ["태국 방콕에서 직접 산 신축 단독주택 이야기", "", "드디어 공개"], tmp_path / "b.jpg")
    assert any("작아졌어요" in w for w in longer["warnings"])
    comp, rep = TT.self_check(tmp_path, "빨간 상자", tmp_path)
    assert Image.open(comp).width == 1280


def test_person_is_moved_off_text(tmp_path):
    ref = _reference(tmp_path / "ref.png")
    tpl = TT.refine(ref, json.loads(json.dumps(ROUGH)))
    tpl["person"] = {"face_cx": .3, "face_cy": .4, "face_h": .45}   # 일부러 글자 쪽으로 크게
    cut = Image.new("RGBA", (300, 400), (0, 0, 0, 0))
    ImageDraw.Draw(cut).ellipse((40, 20, 260, 380), fill=(200, 170, 150, 255))
    cut.save(tmp_path / "p.png")
    r = TT.render(tpl, ["일본에서 산 신축집", "", ""], tmp_path / "c.jpg", person=tmp_path / "p.png", face=[.2, .1, .6, .5])
    assert not any("겹쳐요" in w for w in r["warnings"])


def test_grid_and_fonts(tmp_path):
    ref = _reference(tmp_path / "ref.png")
    g = TT.grid_image(ref, tmp_path / "g.jpg")
    assert Image.open(g).size == (1280, 720)
    for name in ["gothic-300", "gothic-900", "display", "round", "serif", "pen"]:
        assert Path(TT.font_path(name)).exists(), name
    assert TT.font_label("gothic-700") == "프리텐다드 Bold"


def test_outline_hint_and_sticker(tmp_path):
    """어두운 바탕 위 검은 테두리(픽셀로 안 보임)는 Claude가 본 값으로, 아이콘은 레퍼런스에서 잘라 붙임 그림으로."""
    ref = _reference(tmp_path / "ref.png")
    im = Image.open(ref).convert("RGB")
    ImageDraw.Draw(im).rounded_rectangle((60, 40, 220, 150), 30, fill="#FF0000")
    im.save(ref)
    rough = json.loads(json.dumps(ROUGH))
    rough["texts"][0]["outline"] = "#000000"
    rough["stickers"] = [{"box": [.04, .045, .18, .22], "role": "유튜브 로고"}]
    TT.save(tmp_path, "로고", ref, TT.refine(ref, rough))
    t = TT.load(tmp_path, "로고")
    assert t["texts"][0]["stroke"] == .06 and t["texts"][0]["stroke_color"] == "#000000"
    assert (tmp_path / "썸네일템플릿" / "로고" / "붙임1.png").exists()
    folder = tmp_path / "썸네일템플릿" / "로고"
    r = TT.render(t, ["A", "", ""], tmp_path / "s.jpg", folder=folder)
    assert Image.open(r["file"]).convert("RGB").getpixel((140, 95))[0] > 200   # 붙임 그림(빨강)이 들어감
    r2 = TT.render(t, ["A", "", ""], tmp_path / "s2.jpg", folder=folder, stickers=[None])
    assert Image.open(r2["file"]).convert("RGB").getpixel((140, 95))[0] < 200  # 회원이 뺌


def test_pptx_has_editable_text(tmp_path):
    from pptx import Presentation
    ref = _reference(tmp_path / "ref.png")
    t = TT.refine(ref, json.loads(json.dumps(ROUGH)))
    r = TT.render(t, ["태국에서 산 신축집", [["모두 합쳐 ", "main"], ["5억", "hl"]], "드디어 공개"], tmp_path / "a.jpg", layers=True)
    out = TT.to_pptx([r["_layers"], r["_layers"]], tmp_path / "t.pptx")
    prs = Presentation(out)
    assert len(prs.slides) == 2
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame and sh.text_frame.text]
    assert "태국에서 산 신축집" in texts and "모두 합쳐 5억" in texts and "드디어 공개" in texts
    run = next(sh for sh in prs.slides[0].shapes if sh.has_text_frame and sh.text_frame.text == "드디어 공개").text_frame.paragraphs[0].runs[0]
    assert run.font.name == "Black Han Sans"


def test_adjust_moves_and_recolors(tmp_path):
    ref = _reference(tmp_path / "ref.png")
    t = TT.refine(ref, json.loads(json.dumps(ROUGH)))
    a = TT.apply_adjust(t, {"lines": {"1": {"dy": -0.05, "scale": 1.2, "bolder": 1, "color": "#FFFF00"}, "2": {"hl": "#0000FF"}}})
    assert a["texts"][0]["top"] < t["texts"][0]["top"] - 0.04
    assert a["texts"][0]["ink_h"] > t["texts"][0]["ink_h"] * 1.19 and a["texts"][0]["color"] == "#FFFF00"
    assert int(a["texts"][0]["font"][-3:]) > int(t["texts"][0]["font"][-3:])
    assert a["texts"][1]["hl"]["color"] == "#0000FF"
    assert t["texts"][0]["color"] == "#FFFFFF"  # 원본 템플릿은 그대로
    r = TT.render(a, ["태국에서 산 신축집", [["모두 합쳐 ", "main"], ["5억", "hl"]], "드디어 공개"], tmp_path / "adj.jpg")
    assert Image.open(r["file"]).size == (1280, 720)
