"""'우리 썸네일 시안' 합성.

배경(원본 장면 또는 원본 썸네일)을 1280x720으로 꽉 채우고, 아래쪽을 검게 깔고,
회원 템플릿 PNG(투명 영역 = 배경 자리)를 덮은 뒤, 한국어 문구 두 줄을 올린다.
문구는 원본 썸네일 문구의 한국어판이고, 스타일(위치·폰트·색)만 회원 설정을 따른다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
ASSETS = Path(__file__).resolve().parents[1] / "assets"


FONTS = {  # 회원이 고르는 글꼴 이름 → 파일
    "Black Han Sans": "BlackHanSans-Regular.ttf",
    "Pretendard Black": "Pretendard-Black.otf",
    "Pretendard ExtraBold": "Pretendard-ExtraBold.otf",
    "Jua": "Jua-Regular.ttf",
}


def font_file(name: str | None) -> str:
    fn = FONTS.get(name or "", FONTS["Black Han Sans"])
    for d in (Path(__file__).resolve().parents[1] / "ui" / "fonts", ASSETS):
        if (d / fn).exists():
            return str(d / fn)
    return str(ASSETS / "BlackHanSans-Regular.ttf")


@dataclass
class Style:
    position: str = "bottom"          # bottom | top | left
    color1: str = "#FFFFFF"           # 첫 줄
    color2: str = "#FFD21F"           # 둘째 줄(강조)
    stroke: str = "#000000"
    font_path: str = str(ASSETS / "BlackHanSans-Regular.ttf")
    max_font: int = 120
    shade: bool = True                 # 글씨 쪽을 검게 깔기
    band: bool = False                 # 글씨 쪽을 완전히 검은 띠로(유잡스 인기 썸네일처럼 아래 40%를 검게)


def style_from(s: dict) -> Style:
    """설정(settings.json)의 '내 썸네일 템플릿' 값 → Style."""
    return Style(position=s.get("text_position", "bottom"), color1=s.get("color1", "#FFFFFF"),
                 color2=s.get("color2", "#FFD21F"), font_path=font_file(s.get("thumb_font")),
                 shade=bool(s.get("thumb_shade", True)), band=bool(s.get("thumb_band", False)),
                 stroke=s.get("thumb_stroke", "#000000"))


def template_of(s: dict) -> Path | None:
    p = s.get("template")
    return Path(p) if p and Path(p).exists() else None


def _cover(img: Image.Image) -> Image.Image:
    img = img.convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - W) // 2, 0  # 위쪽(얼굴)을 살린다
    return img.crop((left, top, left + W, top + H))


def _shade(img: Image.Image, position: str) -> Image.Image:
    if position == "left":  # 왼쪽 글씨: 왼쪽에서 오른쪽으로 옅어지게
        grad = Image.new("L", (W, 1))
        for x in range(W):
            t = 1 - x / W
            grad.putpixel((x, 0), 0 if t < 0.35 else min(235, int((t - 0.35) / 0.3 * 235)))
        return Image.composite(Image.new("RGB", (W, H), "black"), img, grad.resize((W, H)))
    grad = Image.new("L", (1, H))
    for y in range(H):
        t = y / H if position == "bottom" else 1 - y / H
        a = 0 if t < 0.35 else min(255, int((t - 0.35) / 0.3 * 245))
        grad.putpixel((0, y), a)
    black = Image.new("RGB", (W, H), "black")
    return Image.composite(black, img, grad.resize((W, H)))


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def _fit(draw: ImageDraw.ImageDraw, lines: list[str], style: Style, max_w: int) -> ImageFont.FreeTypeFont:
    size = style.max_font
    while size > 40:
        f = _font(style.font_path, size)
        if all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f
        size -= 4
    return _font(style.font_path, size)


def compose(background: Path, line1: str, line2: str, out: Path,
            template: Path | None = None, style: Style | None = None) -> Path:
    style = style or Style()
    img = _cover(Image.open(background))
    if style.band and style.position in ("bottom", "top"):  # 글씨 쪽 42%를 검은 띠로, 사진은 나머지에(원본 글씨가 비치지 않게)
        band_h = int(H * 0.42)
        ph = H - band_h
        photo = img.crop((0, 0, W, ph))  # 사진 위쪽(얼굴)을 살린다
        fade = Image.new("L", (W, ph), 255)
        for y in range(ph - 70, ph):
            fade.paste(int(255 * (ph - y) / 70), (0, y, W, y + 1))
        canvas = Image.new("RGB", (W, H), "black")
        canvas.paste(photo, (0, 0 if style.position == "bottom" else band_h),
                     fade if style.position == "bottom" else fade.transpose(Image.FLIP_TOP_BOTTOM))
        img = canvas
        style = Style(**{**style.__dict__, "shade": False})
    if style.shade:
        img = _shade(img, style.position)
    if template and Path(template).exists():
        tpl = Image.open(template).convert("RGBA").resize((W, H))
        img = Image.alpha_composite(img.convert("RGBA"), tpl).convert("RGB")
    draw = ImageDraw.Draw(img)
    margin = 56
    pairs = [(l, c) for l, c in ((line1, style.color1), (line2, style.color2)) if l]  # 한 줄뿐이면 그 줄의 원래 색
    lines = [l for l, _ in pairs]
    max_w = (W // 2 + 60) if style.position == "left" else W - margin * 2
    font = _fit(draw, lines, style, max_w)
    lh = int(font.size * 1.12)
    if style.position == "bottom":
        y = H - margin - lh * len(lines)
    elif style.position == "left":
        y = (H - lh * len(lines)) // 2
    else:
        y = margin
    for i, l in enumerate(lines):
        draw.text((margin, y + i * lh), l, font=font, fill=pairs[i][1],
                  stroke_width=max(4, font.size // 14), stroke_fill=style.stroke)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=92)
    return out


def options_from_plan(md: str) -> list[dict]:
    """기획안의 '썸네일 시안용 문구' 칸에서 시안 문구들: ```A. 윗줄 / 아랫줄``` · ```1. 윗줄 / 아랫줄``` 모두."""
    import re
    i = md.find("썸네일 시안용 문구")
    if i < 0:
        return []
    out = []
    for line in md[i:].splitlines()[1:14]:
        raw = line.strip().strip("`").strip()
        if raw.startswith("#"):
            break
        m = re.match(r"^(?:([A-Za-z]|\d+)\s*[.)안:]\s*|[-*]\s*)?(.*)$", raw)
        label, t = (m.group(1) or ""), m.group(2).strip()
        t = re.sub(r"\s*[—(（].*$", "", t) if "/" in t.split("—")[0] else t  # 뒤의 설명(— 원본 규칙 ✓ …)은 뺀다
        if "/" in t:
            a, _, b = t.partition("/")
            out.append({"label": label.upper(), "top": a.strip().strip('"“”'), "bottom": b.strip().strip('"“”')})
    return out


def lines_from_plan(md: str) -> tuple[str, str]:
    """첫 시안(보통 A안)."""
    o = options_from_plan(md)
    return (o[0]["top"], o[0]["bottom"]) if o else ("", "")


def make_plan_thumb(folder: Path, video_id: str, top: str, bottom: str, s: dict) -> Path:
    """기획 폴더에 '우리썸네일.jpg'(회원 템플릿 + 원본 썸네일 배경 + 한국어 문구)."""
    import json as _json
    from .collect import save_thumbnail
    bg = folder / "원본썸네일.jpg"
    if not bg.exists():
        save_thumbnail(video_id, bg)
    p = compose(bg, top, bottom, folder / "우리썸네일.jpg", template_of(s), style_from(s))
    (folder / "썸네일.json").write_text(_json.dumps({"top": top, "bottom": bottom}, ensure_ascii=False), encoding="utf-8")
    return p


def data_url(path: Path, width: int = 640) -> str:
    import base64
    import io
    im = Image.open(path).convert("RGB")
    im.thumbnail((width, width))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
