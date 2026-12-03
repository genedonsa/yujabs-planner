"""도식 판(board)·구독 버튼(subscribe): 말하는 화면을 어둡게 깔고 그 위에 카드·화살표·패널·사진 카드가 말에 맞춰 나타나는 모션그래픽.

레퍼런스(유잡스 '미스터비스트 AI' 편집본)를 1920×1080 눈금으로 잰 자리·크기를 그대로 쓴다.
투명 배경 1920×1080 overlay로 그려서 말하는 화면 위(0,0)에 얹는다(배경 영상은 계속 움직인다).

layout
- flow   : 위 가운데 제목 + 카드가 화살표로 이어짐(1~2줄, 줄 이름, 되돌아오는 화살표 loop, 아래 노란 메모)
- panel  : 오른쪽 검은 판 + 제목 + 위아래로 쌓이는 상자(사이 'x'·'=', 상자 옆 ✕/◯ 표시, 상자 아래 작은 꼬리표, 재생 버튼 격자)
- photo  : 노란 큰 제목 + 흰 테두리 사진 카드
- count  : 제목 + 노란 큰 숫자 카운트업 + 설명 + 칸(1년·2년…)이 하나씩
- supply : '공급·수요' 판 — 아래 수요 상자(사람 아이콘), 위 영상 아이콘이 늘며 빛줄기가 나눠짐
카드(node) 종류: 기본 카드(head·image·icon·text·red·pill·lines), cross(두 선이 만나는 개념 그래프), grid(재생 버튼 격자)
모든 at은 그래픽 시작 기준 초. edit_video에서는 at 대신 at_line(자막 줄 번호)을 주면 그 줄이 나오는 때로 맞춘다.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 1920, 1080
FONTS = Path(__file__).resolve().parents[1] / "ui" / "fonts"
YEL = (255, 204, 0)
RED = (226, 30, 38)
GREEN = (46, 194, 92)
BLACK = (20, 20, 20)
WHITE = (255, 255, 255)
PALE = (255, 241, 168)
FADE = 0.3


@lru_cache(maxsize=64)
def F(size: int, kind: str = "bhs") -> ImageFont.FreeTypeFont:
    name = {"bhs": "BlackHanSans-Regular.ttf", "b": "Pretendard-Bold.otf", "m": "Pretendard-Medium.otf",
            "eb": "Pretendard-ExtraBold.otf", "sb": "Pretendard-SemiBold.otf"}.get(kind, "Pretendard-Bold.otf")
    p = FONTS / name
    try:
        return ImageFont.truetype(str(p), size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _a(t: float, at, d: float = 0.3) -> float:
    """at초부터 d초 동안 0→1. at이 없으면 처음부터 보임."""
    if at is None:
        return 1.0
    return ease((t - float(at)) / d)


def _rgb(c, default=WHITE):
    if c is None:
        return default
    if isinstance(c, (list, tuple)):
        return tuple(int(v) for v in c[:3])
    c = str(c)
    named = {"yellow": YEL, "red": RED, "green": GREEN, "white": WHITE, "black": BLACK, "pale": PALE}
    if c in named:
        return named[c]
    c = c.lstrip("#")
    return tuple(int(c[k:k + 2], 16) for k in (0, 2, 4)) if len(c) == 6 else default


@lru_cache(maxsize=32)
def _photo(path: str, w: int, h: int) -> Image.Image | None:
    try:
        im = Image.open(path).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    return ImageOps.fit(im, (w, h), Image.LANCZOS)


class Canvas:
    """알파를 곱해 그리는 작은 도우미(요소마다 서서히 나타나게)."""

    def __init__(self):
        self.im = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    def layer(self, alpha: float, fn, dy: float = 0.0):
        if alpha <= 0.003:
            return
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fn(ImageDraw.Draw(lay), lay)
        if dy:
            lay = lay.transform(lay.size, Image.AFFINE, (1, 0, 0, 0, 1, -dy), resample=Image.BILINEAR)
        if alpha < 0.999:
            lay.putalpha(lay.getchannel("A").point(lambda v: int(v * alpha)))
        self.im = Image.alpha_composite(self.im, lay)


def _shadow(lay: Image.Image, box, r: int, strength: int = 110):
    sh = Image.new("RGBA", lay.size, (0, 0, 0, 0))
    x0, y0, x1, y1 = box
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 8, x1, y1 + 8), r, fill=(0, 0, 0, strength))
    sh = sh.filter(ImageFilter.GaussianBlur(14))
    lay.alpha_composite(sh)


CIRC = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"
SPECIAL = CIRC + "·↑↓→←✕×…"


def _text_c(d: ImageDraw.ImageDraw, xy, text: str, font, fill, stroke=0, stroke_fill=(0, 0, 0)):
    if "\n" in text:  # 여러 줄: 줄마다 가운데
        ls = text.split("\n")
        lh = font.size * 1.32
        for k, ln in enumerate(ls):
            _text_c(d, (xy[0], xy[1] + (k - (len(ls) - 1) / 2) * lh), ln, font, fill, stroke, stroke_fill)
        return
    if getattr(font, "path", "").endswith("BlackHanSans-Regular.ttf") and any(c in SPECIAL for c in text):
        # 검은고딕 글꼴에 없는 글자(①·↑ 등)는 그 글자만 프리텐다드로 이어 그린다
        f2 = F(font.size, "eb")
        runs, cur, sp = [], "", None
        for c in text:
            is_sp = c in SPECIAL
            if sp is None or is_sp == sp:
                cur += c
            else:
                runs.append((cur, sp))
                cur = c
            sp = is_sp
        runs.append((cur, sp))
        widths = [d.textlength(r, font=f2 if s_ else font) for r, s_ in runs]
        x = xy[0] - sum(widths) / 2
        for (r, s_), w_ in zip(runs, widths):
            d.text((x, xy[1]), r, font=f2 if s_ else font, fill=fill, anchor="lm", stroke_width=stroke, stroke_fill=stroke_fill)
            x += w_
        return
    d.text(xy, text, font=font, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=stroke_fill)


def _wrap(d: ImageDraw.ImageDraw, text: str, font, maxw: int) -> str:
    """띄어쓰기 단위로 줄 나누기(이미 줄바꿈이 있으면 그대로)."""
    if "\n" in text or d.textlength(text, font=font) <= maxw:
        return text
    words, lines, cur = text.split(" "), [], ""
    for w_ in words:
        tryl = (cur + " " + w_).strip()
        if d.textlength(tryl, font=font) <= maxw or not cur:
            cur = tryl
        else:
            lines.append(cur)
            cur = w_
    lines.append(cur)
    return "\n".join(lines)


def _fit(d: ImageDraw.ImageDraw, text: str, size: int, kind: str, maxw: int):
    s = size
    while s > 14 and d.textlength(text, font=F(s, kind)) > maxw:
        s -= 2
    return F(s, kind)


def _arrow(d: ImageDraw.ImageDraw, x0, y0, x1, y1, col=YEL, w: int = 9, head: int = 26):
    d.line((x0, y0, x1, y1), fill=col, width=w)
    ang = math.atan2(y1 - y0, x1 - x0)
    p = [(x1 + math.cos(ang) * head * 0.6, y1 + math.sin(ang) * head * 0.6),
         (x1 - math.cos(ang - 0.6) * head, y1 - math.sin(ang - 0.6) * head),
         (x1 - math.cos(ang + 0.6) * head, y1 - math.sin(ang + 0.6) * head)]
    d.polygon(p, fill=col)


# ---------- 아이콘(파일 없이 그리는 것) ----------
def icon(d: ImageDraw.ImageDraw, kind: str, cx: float, cy: float, s: float, text: str = ""):
    if kind == "person":
        d.ellipse((cx - s * 0.22, cy - s * 0.5, cx + s * 0.22, cy - s * 0.06), fill=BLACK)
        d.pieslice((cx - s * 0.42, cy - s * 0.02, cx + s * 0.42, cy + s * 0.82), 180, 360, fill=BLACK)
        if text:
            d.text((cx + s * 0.75, cy), text, font=F(int(s * 0.55)), fill=RED, anchor="mm")
    elif kind in ("youtube", "youtube_stack"):
        if kind == "youtube_stack":
            for k, (dx, dy, al) in enumerate(((-0.55, -0.3, 110), (-0.3, -0.12, 170))):
                d.rounded_rectangle((cx + dx * s - s * 0.5, cy + dy * s - s * 0.35, cx + dx * s + s * 0.5, cy + dy * s + s * 0.35),
                                    int(s * 0.12), fill=(240, 120, 120))
        d.rounded_rectangle((cx - s * 0.5, cy - s * 0.35, cx + s * 0.5, cy + s * 0.35), int(s * 0.12), fill=(230, 33, 23))
        d.polygon([(cx - s * 0.12, cy - s * 0.17), (cx - s * 0.12, cy + s * 0.17), (cx + s * 0.2, cy)], fill=WHITE)
    elif kind == "coins":
        for k in range(4):
            y = cy + s * 0.32 - k * s * 0.2
            d.ellipse((cx - s * 0.45, y - s * 0.13, cx + s * 0.45, y + s * 0.13), fill=(250, 204, 21), outline=(150, 110, 0), width=3)
    elif kind == "wave":
        n = 17
        for k in range(n):
            h = s * (0.15 + 0.8 * abs(math.sin(k * 1.7) * math.cos(k * 0.5)))
            x = cx - s * 0.6 + k * (s * 1.2 / (n - 1))
            d.line((x, cy - h / 2, x, cy + h / 2), fill=(214, 40, 40), width=max(3, int(s * 0.035)))
    elif kind == "x":
        r = s / 2
        d.line((cx - r, cy - r, cx + r, cy + r), fill=RED, width=max(6, int(s * 0.22)))
        d.line((cx - r, cy + r, cx + r, cy - r), fill=RED, width=max(6, int(s * 0.22)))
    elif kind == "o":
        r = s / 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=GREEN, width=max(5, int(s * 0.18)))
    elif kind == "times":
        r = s / 2
        d.line((cx - r, cy - r, cx + r, cy + r), fill=YEL, width=max(6, int(s * 0.3)))
        d.line((cx - r, cy + r, cx + r, cy - r), fill=YEL, width=max(6, int(s * 0.3)))


# ---------- 카드 하나 ----------
def card_height(n: dict, w: int, tall: bool) -> int:
    if n.get("h"):
        return int(n["h"])
    if n.get("kind") == "cross":
        return 640
    if _big_text(n):
        return 255
    if n.get("head") and n.get("pill") and not any(n.get(k) for k in ("text", "red", "image", "icon", "lines")):
        return 300
    if n.get("image") and not n.get("head"):
        return 320
    if tall:
        return 500
    h = 40
    if n.get("head"):
        h += 58
    if n.get("pill"):
        h += 74
    if n.get("text"):
        h += 52
    if n.get("red"):
        h += 54
    h += sum(62 if str(ln if isinstance(ln, str) else ln.get("text", "")).startswith("▶") else 40 for ln in n.get("lines") or [])
    if n.get("search"):
        h += 84
    return max(h, 120)


def _big_text(n: dict) -> bool:
    """글자만 있는 카드(레퍼런스 '맛집을 찾아가는 것처럼'): 굵은 검은고딕 두 줄."""
    return bool(n.get("text")) and not any(n.get(k) for k in ("head", "image", "icon", "pill", "red", "lines", "kind"))


def _card_scaled(cv: Canvas, n: dict, box, t: float):
    """카드 안 글·아이콘까지 통째로 키우기(scale). 레퍼런스 'AI로 필요한 장면 찾기'는 카드가 크고 글씨도 1.2배쯤 크다:
    카드 크기만 키우면 글씨는 그대로라 빈 카드가 된다 → 작은 크기로 그린 뒤 확대해 붙인다."""
    s = float(n.get("scale") or 1.0)
    if abs(s - 1.0) < 0.02:
        draw_card(cv, n, box, t)
        return
    x0, y0, x1, y1 = box
    sub = Canvas()
    draw_card(sub, n, (x0 / s, y0 / s, x0 / s + (x1 - x0) / s, y0 / s + (y1 - y0) / s), t)
    big = sub.im.resize((int(W * s), int(H * s)), Image.BICUBIC).crop((0, 0, W, H))
    cv.im = Image.alpha_composite(cv.im, big)


def draw_card(cv: Canvas, n: dict, box, t: float, base_alpha: float = 1.0):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    a = _a(t, n.get("at")) * base_alpha
    fill = _rgb(n.get("fill"), WHITE)
    border = n.get("border")
    bcol = _rgb(border, YEL) if border else None
    if n.get("border_at") is not None:  # 나중에 노란 테두리로 강조(말할 때)
        ba = _a(t, n.get("border_at"))
        bcol = YEL if ba > 0.5 else None
    tall = bool(n.get("image") or n.get("icon"))

    def body(d: ImageDraw.ImageDraw, lay: Image.Image):
        _shadow(lay, box, 18)
        d.rounded_rectangle(box, 18, fill=fill + (255,))
        if bcol:
            d.rounded_rectangle(box, 18, outline=bcol, width=10)
        if n.get("kind") == "cross":
            draw_cross(d, lay, n, box, t)
            return
        if n.get("kind") == "grid":
            draw_grid(d, n, box, t)
            return
        tc = WHITE if fill in (GREEN, RED, BLACK) else BLACK
        if _big_text(n):
            f_ = F(int(n.get("text_size") or 50))
            _text_c(d, ((x0 + x1) / 2, (y0 + y1) / 2), _wrap(d, str(n["text"]), f_, w - 120), f_, tc)
            return
        if n.get("head") and n.get("pill") and h >= 280 and not any(n.get(k) for k in ("text", "red", "image", "icon", "lines")):
            _text_c(d, ((x0 + x1) / 2, y0 + h * 0.33), str(n["head"]), _fit(d, str(n["head"]), 58, "bhs", w - 40), tc)
            pw = min(w - 50, max(200, d.textlength(str(n["pill"]), font=F(40, "b")) + 90))
            py = y0 + h * 0.66
            d.rounded_rectangle(((x0 + x1) / 2 - pw / 2, py - 36, (x0 + x1) / 2 + pw / 2, py + 36), 36, fill=BLACK)
            _text_c(d, ((x0 + x1) / 2, py), str(n["pill"]), F(38, "b"), WHITE)
            return
        if n.get("image") and not n.get("head"):  # 사진 카드 + 아래 작은 설명(레퍼런스: 노란 테두리 음식 사진)
            ih = h - (78 if n.get("text") else 30)
            pic = _photo(str(n["image"]), w - 30, ih)
            if pic is not None:
                m = Image.new("L", pic.size, 0)
                ImageDraw.Draw(m).rounded_rectangle((0, 0, pic.size[0] - 1, pic.size[1] - 1), 12, fill=255)
                lay.paste(pic, (int(x0 + 15), int(y0 + 15)), m)
            if n.get("text"):
                _text_c(d, ((x0 + x1) / 2, y1 - 36), str(n["text"]), _fit(d, str(n["text"]), 26, "b", w - 24), tc)
            return
        y = y0 + 40
        if n.get("head"):
            _text_c(d, ((x0 + x1) / 2, y + 18), str(n["head"]), _fit(d, str(n["head"]), 44, "bhs", w - 40), tc)
            y += 66
        if tall:
            ih = int(h * 0.42)
            if n.get("image"):
                pic = _photo(str(n["image"]), w - 50, ih)
                if pic is not None:
                    m = Image.new("L", pic.size, 0)
                    ImageDraw.Draw(m).rounded_rectangle((0, 0, pic.size[0] - 1, pic.size[1] - 1), 12, fill=255)
                    lay.paste(pic, (int(x0 + 25), int(y)), m)
            elif n.get("icon"):
                icon(d, str(n["icon"]), (x0 + x1) / 2 - (40 if n.get("icon_text") else 0), y + ih / 2, min(ih * 0.9, w * 0.5),
                     str(n.get("icon_text") or ""))
            y += ih + 34
        if n.get("pill"):
            pw = min(w - 60, max(150, d.textlength(str(n["pill"]), font=F(34, "b")) + 70))
            d.rounded_rectangle(((x0 + x1) / 2 - pw / 2, y, (x0 + x1) / 2 + pw / 2, y + 56), 28, fill=BLACK)
            _text_c(d, ((x0 + x1) / 2, y + 28), str(n["pill"]), F(32, "b"), WHITE)
            y += 76
        if n.get("search"):  # 검색창 모양(레퍼런스 'AI로 필요한 장면 찾기'의 세 번째 카드)
            q = str(n["search"])
            d.rounded_rectangle((x0 + 24, y, x1 - 24, y + 56), 28, outline=BLACK, width=4, fill=WHITE)
            _text_c(d, ((x0 + x1) / 2, y + 28), q, _fit(d, q, 26, "b", w - 80), BLACK)
            y += 84
        if n.get("text"):
            _text_c(d, ((x0 + x1) / 2, y + 24), str(n["text"]), _fit(d, str(n["text"]), int(n.get("text_size") or 42), "m", w - 40), tc)
            y += 56
        if n.get("red") and not n.get("red_last"):
            rc = WHITE if fill == RED else RED
            _text_c(d, ((x0 + x1) / 2, y + 24), str(n["red"]), _fit(d, str(n["red"]), int(n.get("red_size") or 46), "bhs", w - 40), rc)
            y += 58
        for ln in n.get("lines") or []:
            lt = ln if isinstance(ln, str) else str(ln.get("text", ""))
            la = 1.0 if isinstance(ln, str) else _a(t, ln.get("at"))
            if la > 0:
                col = _rgb(None if isinstance(ln, str) else ln.get("color"), tc)
                hl = (not isinstance(ln, str)) and ln.get("highlight") and (ln.get("highlight_at") is None or t >= float(ln["highlight_at"]))
                if lt.startswith("▶"):  # 유튜브 아이콘 + 결과 한 줄(회색 띠)
                    lt = lt.lstrip("▶ ").strip()
                    d.rounded_rectangle((x0 + 24, y - 6, x1 - 24, y + 46), 8, fill=(238, 238, 238, int(255 * la)))
                    icon(d, "youtube", x0 + 62, y + 20, 40)
                    _text_c(d, ((x0 + x1) / 2 + 30, y + 20), lt, _fit(d, lt, 26, "b", w - 130), col + (int(255 * la),))
                    y += 62
                    continue
                if hl:
                    f_ = _fit(d, lt, 30, "sb", w - 40)
                    tw = d.textlength(lt, font=f_)
                    d.rectangle(((x0 + x1) / 2 - tw / 2 - 8, y + 2, (x0 + x1) / 2 + tw / 2 + 8, y + 36), fill=YEL + (int(255 * la),))
                _text_c(d, ((x0 + x1) / 2, y + 18), lt, _fit(d, lt, 30, "sb", w - 40), col + (int(255 * la),))
            y += 40
        if n.get("red") and n.get("red_last"):
            rc = WHITE if fill == RED else RED
            _text_c(d, ((x0 + x1) / 2, y + 30), str(n["red"]), _fit(d, str(n["red"]), int(n.get("red_size") or 40), "bhs", w - 40), rc)

    cv.layer(a, body, dy=14 * (1 - a))
    mk = n.get("mark")
    if mk:
        ma = _a(t, n.get("mark_at", n.get("at")), 0.25)
        s = 58
        cv.layer(ma, lambda d, l: icon(d, "x" if mk == "x" else "o", x1 - 6, y0 + 4, s))


def draw_cross(d: ImageDraw.ImageDraw, lay: Image.Image, n: dict, box, t: float):
    """두 선이 만나는 개념 그래프(레퍼런스 'AI 글이 많아질수록'): 검은 선은 완만히 오르고, 빨간 S자 선이 아래에서 올라와 추월."""
    x0, y0, x1, y1 = box
    ax0, ay0, ax1, ay1 = x0 + 90, y0 + 60, x1 - 60, y1 - 100
    d.line((ax0, ay0, ax0, ay1), fill=(150, 150, 150), width=4)
    d.line((ax0, ay1, ax1, ay1), fill=(150, 150, 150), width=4)
    if n.get("caption"):
        _text_c(d, ((x0 + x1) / 2, y1 - 45), str(n["caption"]), F(26, "m"), (140, 140, 140))
    # 레퍼런스 순서(1:05~1:15 실측): 빈 그래프 → 검은 선이 왼쪽부터 0.5초 동안 그려짐 → 빨간 선이 아래에서 천천히 올라와
    # '추월' 순간(cross_at)에 딱 만나는 점까지 → 그 뒤 1.2초 동안 끝까지 → 'AI가 쓴 글' 이름은 격차가 나올 때(gap_at).
    flat_start = max(0.25, float(n.get("flat_at", n.get("at")) or 0.0))
    flat_a = ease((t - flat_start) / 0.5)
    up0 = float(n.get("up_at", 0.8))
    if n.get("cross_at") is not None and float(n["cross_at"]) > up0 + 0.3:
        c_at = float(n["cross_at"])
        up_a = 0.5 * ease((t - up0) / (c_at - up0)) if t < c_at else 0.5 + 0.5 * ease((t - c_at) / 1.2)
    else:
        up_a = ease((t - up0) / float(n.get("up_dur", 2.2)))
    fx0, fy0, fx1, fy1 = ax0 + 15, ay0 + (ay1 - ay0) * 0.6, ax1 - 10, ay0 + (ay1 - ay0) * 0.47
    if flat_a > 0:
        xe = fx0 + (fx1 - fx0) * flat_a
        d.line((fx0, fy0, xe, fy0 + (fy1 - fy0) * flat_a), fill=BLACK, width=12)
    if n.get("flat") and t >= float(n.get("at") or 0.0):  # '사람이 쓴 글' 이름은 그래프와 함께 먼저(레퍼런스)
        d.text((fx1, fy1 + 50), str(n["flat"]), font=F(36, "sb"), fill=BLACK, anchor="rm")
    if up_a > 0:
        pts = []
        N = 80
        for i in range(int(N * up_a) + 1):
            u = i / N
            s = 1 / (1 + math.exp(-9 * (u - 0.5)))
            pts.append((fx0 + (fx1 - fx0) * u, ay1 - 20 - s * (ay1 - 20 - (ay0 + 40))))
        if len(pts) > 1:
            d.line(pts, fill=RED, width=12, joint="curve")
        lab_on = (t >= float(n["gap_at"])) if n.get("gap_at") is not None else up_a > 0.95
        if lab_on and n.get("up"):
            d.text((fx1 - 120, ay0 + 22), str(n["up"]), font=F(40, "bhs"), fill=RED, anchor="rm")
    ca = _a(t, n.get("cross_at"), 0.3) if n.get("cross_at") is not None else (1.0 if up_a > 0.55 else 0.0)
    if ca > 0:
        cx_ = fx0 + (fx1 - fx0) * 0.5
        cy_ = fy0 + (fy1 - fy0) * 0.5
        r = 22
        d.ellipse((cx_ - r, cy_ - r, cx_ + r, cy_ + r), fill=YEL, outline=BLACK, width=6)
        if n.get("cross"):
            d.text((cx_ - 110, cy_ - 100), str(n["cross"]), font=F(46, "bhs"), fill=BLACK, anchor="mm")
    ga = _a(t, n.get("gap_at"), 0.3) if n.get("gap_at") is not None else 0.0
    if ga > 0 and n.get("gap"):
        gx = fx1 - 40
        for yy in range(int(ay0 + 50), int(fy1 - 10), 18):
            d.line((gx, yy, gx, yy + 9), fill=(190, 30, 30), width=4)
        g = str(n["gap"])
        _text_c(d, (gx - 30 - d.textlength(g, font=F(40, "bhs")) / 2, (ay0 + fy1) / 2), g, F(40, "bhs"), RED)


def draw_grid(d: ImageDraw.ImageDraw, n: dict, box, t: float):
    """재생 버튼 격자(레퍼런스 '복제될 수 있는 것'): count개가 at부터 하나씩, 첫 칸은 빨강."""
    x0, y0, x1, y1 = box
    cols = int(n.get("cols", 5))
    total = int(n.get("count", 15))
    shown = total if n.get("at") is None else int(total * ease((t - float(n["at"])) / float(n.get("grow", 2.5))) + 0.999)
    cw, ch = float(n.get("icon_w", 100)), float(n.get("icon_w", 100)) * 0.68
    gx = (x1 - x0 - 60 - cols * cw) / max(1, cols - 1)
    top = y0 + 30
    if n.get("label"):
        d.text((x0 + 30, y0 + 34), str(n["label"]), font=F(36, "bhs"), fill=WHITE, anchor="lm")
        cnt = "∞" if shown >= total else f"{shown}개"
        d.text((x1 - 30, y0 + 34), cnt, font=F(36 if cnt == "∞" else 26, "b"), fill=(200, 200, 200), anchor="rm")
        top += 60
    for k in range(min(shown, total)):
        r, c = divmod(k, cols)
        x = x0 + 30 + c * (cw + gx)
        y = top + r * (ch + 14)
        col = (230, 33, 23) if k == 0 else (150, 150, 150)
        d.rounded_rectangle((x, y, x + cw, y + ch), 12, fill=col)
        d.polygon([(x + cw * 0.4, y + ch * 0.26), (x + cw * 0.4, y + ch * 0.74), (x + cw * 0.68, y + ch * 0.5)], fill=WHITE)
    if n.get("caption") and shown >= total:
        rows_ = (total + cols - 1) // cols
        _text_c(d, ((x0 + x1) / 2, top + rows_ * (ch + 14) + 26), str(n["caption"]), F(40, "bhs"), RED)


# ---------- 판 ----------
def _dim(cv: Canvas, t: float, dur: float, amt: float):
    a = ease(t / FADE) * ease((dur - t) / FADE)
    if a > 0 and amt > 0:
        cv.im = Image.alpha_composite(cv.im, Image.new("RGBA", (W, H), (0, 0, 0, int(255 * amt * a))))


def _header(cv: Canvas, data: dict, t: float, y: int = 105, color=WHITE, size: int = 62, cx: int = W // 2):
    if not data.get("title"):
        return
    a = _a(t, data.get("title_at"), 0.3)
    col = _rgb(data.get("title_color"), color)
    cv.layer(a, lambda d, l: _text_c(d, (cx, y), str(data["title"]), F(size), col, stroke=4, stroke_fill=(0, 0, 0)))


def layout_flow(cv: Canvas, data: dict, t: float):
    nodes = [n for n in (data.get("nodes") or []) if isinstance(n, dict)]
    rows: dict[int, list] = {}
    for n in nodes:
        rows.setdefault(int(n.get("row", 0)), []).append(n)
    labels = data.get("row_labels") or []
    left = 90 + (150 if labels else 0)
    right = W - 90
    gap = int(data.get("gap", 95))
    nrows = max(1, len(rows))
    boxes: dict[int, tuple] = {}
    heights = []
    for r in sorted(rows):
        rn = rows[r]
        tall = any(n.get("image") or n.get("icon") for n in rn)
        avail = right - left - gap * (len(rn) - 1)
        ws = [int(n.get("w") or 0) for n in rn]
        free = [i for i, v in enumerate(ws) if not v]
        rest = avail - sum(ws)
        for i in free:
            ws[i] = int(data.get("card_w") or (430 if _big_text(rn[i]) else (240 if (rn[i].get("image") and not rn[i].get("head")) else 360)))
        room = right - left - sum((int(n.get("join_gap", 12)) if n.get("join") else gap) for n in rn[1:])
        if sum(ws) > room:
            ws = [int(v * room / sum(ws)) for v in ws]
        hs = [card_height(n, ws[i], tall) for i, n in enumerate(rn)]
        heights.append((r, ws, max(hs)))
    total_h = sum(h for _, _, h in heights) + int(data.get("row_gap", 75)) * (nrows - 1)
    top = max(200, int((200 + 880) / 2 - total_h / 2) - (60 if data.get("loop") else 0))
    if data.get("top"):  # 레퍼런스처럼 카드를 위쪽(예: 250)에 붙이고 아래에 메모·순환 상자를 둘 때
        top = int(data["top"])
    y = top
    for r, ws, hmax in heights:
        rn = rows[r]
        totw = sum(ws) + sum((int(n.get("join_gap", 12)) if n.get("join") else gap) for n in rn[1:])
        x = left + (right - left - totw) / 2 if data.get("center", True) else left
        for i, n in enumerate(rn):
            hh = card_height(n, ws[i], any(m.get("image") or m.get("icon") for m in rn))
            yy = y + (hmax - hh) / 2
            boxes[nodes.index(n)] = (int(x), int(yy), int(x + ws[i]), int(yy + hh))
            x += ws[i] + (int(rn[i + 1].get("join_gap", 12)) if i + 1 < len(rn) and rn[i + 1].get("join") else gap)
        if labels and r < len(labels) and labels[r]:
            la = _a(t, rn[0].get("at"))
            cv.layer(la, lambda d, l, yy=y + hmax / 2, s=str(labels[r]): _text_c(d, (left - 90, yy), s, F(58), YEL, stroke=3))
        y += hmax + int(data.get("row_gap", 75))
    # 화살표(같은 줄 이웃 사이, 뒤 카드가 나타날 때)
    for r in rows:
        rn = rows[r]
        for i in range(1, len(rn)):
            if rn[i].get("arrow") is False:
                continue
            b0, b1 = boxes[nodes.index(rn[i - 1])], boxes[nodes.index(rn[i])]
            a = _a(t, rn[i].get("at"), 0.25)
            my = (b1[1] + b1[3]) / 2
            if rn[i].get("join"):  # 붙어 있는 카드(사진 두 장 나란히)는 화살표 없이
                continue
            ac = _rgb(data.get("arrow_color"), YEL)
            cv.layer(a, lambda d, l, b0=b0, b1=b1, my=my, ac=ac: _arrow(d, b0[2] + 14, my, b1[0] - 18, my, ac))
    for i, n in enumerate(nodes):
        _card_scaled(cv, n, boxes[i], t)
    lp = data.get("loop")
    if isinstance(lp, dict) and nodes:
        first, last = boxes[0], boxes[len(nodes) - 1]
        a = _a(t, lp.get("at"), 0.4)
        # 레퍼런스 '남는 시간은 가치에'(1920 기준): 상자 618×205, 카드 아래 78px, 노란 테두리 10.
        # 편집 카드 아래에서 상자 오른쪽으로, 상자 왼쪽에서 첫 카드 아래로 휘어지는 노란 화살표
        bw, bh = int(lp.get("w", 618)), int(lp.get("h", 205))
        by = max(b[3] for b in boxes.values()) + (110 if data.get("notes") else 78)
        bx = (first[0] + last[2]) / 2 - bw / 2

        def curve(d, p0, p1, p2, head=True):
            pts = [((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u * u * p2[0],
                    (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u * u * p2[1]) for u in [k / 30 for k in range(31)]]
            d.line(pts, fill=YEL, width=9, joint="curve")
            if head:
                _arrow(d, pts[-4][0], pts[-4][1], pts[-1][0], pts[-1][1], w=9, head=34)

        def loopdraw(d, l):
            my = by + bh / 2
            lx = (last[0] + last[2]) / 2
            curve(d, (lx, last[3] + 14), (lx, my), (bx + bw + 26, my))
            fx = (first[0] + first[2]) / 2 - (first[2] - first[0]) * 0.15
            curve(d, (bx - 6, my), (fx, my), (fx, first[3] + 34))
            _shadow(l, (bx, by, bx + bw, by + bh), 16)
            d.rounded_rectangle((bx, by, bx + bw, by + bh), 18, fill=WHITE, outline=YEL, width=10)
            _text_c(d, (bx + bw / 2, by + bh * 0.34), str(lp.get("text", "")), _fit(d, str(lp.get("text", "")), 36, "bhs", bw - 60), BLACK)
            _text_c(d, (bx + bw / 2, by + bh * 0.69), str(lp.get("red", "")), _fit(d, str(lp.get("red", "")), 46, "bhs", bw - 60), RED)
        cv.layer(a, loopdraw)
    for nt in data.get("notes") or []:
        if not isinstance(nt, dict):
            continue
        a = _a(t, nt.get("at"), 0.3)
        k = nt.get("under")
        if k is not None and int(k) in boxes:
            b = boxes[int(k)]
            xy = ((b[0] + b[2]) / 2, b[3] + 38)
        else:
            small = any(isinstance(x, dict) and x.get("under") is not None for x in data.get("notes") or [])
            xy = (W / 2, max(bb[3] for bb in boxes.values()) + (100 if small else 40) if boxes else 820)
        big = k is None
        cv.layer(a, lambda d, l, xy=xy, s=str(nt.get("text", "")), c=_rgb(nt.get("color"), YEL), big=big:
                 _text_c(d, xy, s, F(int(nt.get("size", 44 if big else 30)), "bhs" if big else "b"), c, stroke=3 if big else 2))


def layout_panel(cv: Canvas, data: dict, t: float):
    nodes = [n for n in (data.get("nodes") or []) if isinstance(n, dict)]
    px0, px1 = int(data.get("x", 940)), int(data.get("x", 940)) + int(data.get("w", 920))
    py0 = int(data.get("y", 35))
    hs = []
    for n in nodes:
        if n.get("kind") == "grid":
            hs.append(int(n.get("h", 350)))
        else:
            hs.append(int(n.get("h") or (190 if (n.get("small") and n.get("red")) else 128)))
    seps = [64 if n.get("sep") else 34 for n in nodes]
    # 아래 칩(레퍼런스 'AI는 보조 도구' 아래 '인력 효율↑·진정성 유지·퀄리티↑'): 260×120, 상자에서 57px 아래, 노란 가지선으로 이음
    chips = [int(n.get("chip_h", 120)) + 57 if n.get("chips") else 0 for n in nodes]
    ph = 150 + sum(hs) + sum(seps[1:]) + sum(chips) + 30
    ph = max(ph, int(data.get("min_h", 750)))  # 레퍼런스 오른쪽 판은 내용이 적어도 높이 750(35~785)
    pa = _a(t, data.get("panel_at", 0), 0.35)

    def panel(d, l):
        _shadow(l, (px0, py0, px1, py0 + ph), 40, 140)
        d.rounded_rectangle((px0, py0, px1, py0 + ph), 40, fill=(34, 34, 34, 242))
        if data.get("title"):
            _text_c(d, ((px0 + px1) / 2, py0 + 75), str(data["title"]), _fit(d, str(data["title"]), 58, "bhs", px1 - px0 - 80), WHITE)
    cv.layer(pa, panel, dy=0)
    y = py0 + 140
    cx = (px0 + px1) / 2
    for i, n in enumerate(nodes):
        if i and n.get("sep"):
            sa = _a(t, n.get("at"), 0.25)
            cv.layer(sa, lambda d, l, yy=y + 6, s=n["sep"]: icon(d, "times", cx, yy + 22, 40) if s == "x"
                     else _text_c(d, (cx, yy + 22), str(s), F(48), YEL))
            y += seps[i]
        elif i:
            y += seps[i]
        fill = _rgb(n.get("fill"), WHITE)
        bw = int(n.get("w") or (780 if fill == GREEN else 820 if (n.get("icon") or n.get("kind") == "grid") else 670))
        box = (int(cx - bw / 2), int(y), int(cx + bw / 2), int(y + hs[i]))
        if n.get("kind") == "grid":
            a = _a(t, n.get("at"))

            def gridbox(d, l, n=n, box=box):
                draw_grid(d, n, box, t)
            cv.layer(a, gridbox)
            if n.get("dim_at") is not None:  # 복제 불가 쪽이 나오면 AI 영상 판을 어둡게
                cv.layer(_a(t, n["dim_at"], 0.3) * 0.65, lambda d, l, box=box: d.rounded_rectangle(box, 18, fill=(20, 20, 20, 255)))
            if n.get("mark"):
                ma = _a(t, n.get("mark_at", n.get("at")), 0.25)
                cv.layer(ma, lambda d, l, box=box, mk=n["mark"]: icon(d, "x" if mk == "x" else "o", box[2] - 40, box[1] + 30, 100 if mk == "x" else 115))
        else:
            nn = dict(n)
            if nn.get("small") and nn.get("red"):
                nn.setdefault("lines", [])
                draw_panel_box(cv, nn, box, t)
            else:
                draw_panel_box(cv, nn, box, t)
        y += hs[i]
        if n.get("chips"):
            cw, chh, gap = int(n.get("chip_w", 260)), int(n.get("chip_h", 120)), 15
            cxs = cx - (len(n["chips"]) - 1) * (cw + gap) / 2
            yy = y + 57
            for k, ch in enumerate(n["chips"]):
                c = ch if isinstance(ch, dict) else {"text": str(ch)}
                ca = _a(t, c.get("at", n.get("at")), 0.25)
                xx = cxs + k * (cw + gap)
                cv.layer(ca, lambda d, l, xx=xx, yy=yy, s=str(c.get("text", "")), y0=y: (
                    d.line([(cx, y0), (xx, yy)], fill=YEL, width=7) if n.get("chip_lines", True) else None,
                    d.rounded_rectangle((xx - cw / 2, yy, xx + cw / 2, yy + chh), 16, fill=WHITE),
                    _text_c(d, (xx, yy + chh / 2), s, _fit(d, s, 38, "bhs", cw - 30), BLACK)))
            y += chips[i]


def draw_panel_box(cv: Canvas, n: dict, box, t: float):
    x0, y0, x1, y1 = box
    a = _a(t, n.get("at"))
    fill = _rgb(n.get("fill"), WHITE)
    bcol = None
    if n.get("border"):
        bcol = _rgb(n.get("border"), YEL)
    if n.get("border_at") is not None and _a(t, n.get("border_at")) > 0.5:
        bcol = YEL
    dimmed = n.get("dim_at") is not None and t >= float(n["dim_at"])

    def body(d, l):
        f_ = (150, 150, 150) if dimmed else fill
        d.rounded_rectangle(box, 18, fill=f_ + (255,))
        if bcol and not dimmed:
            d.rounded_rectangle(box, 18, outline=bcol, width=11)
        tc = WHITE if fill in (GREEN, RED) else BLACK
        cx = (x0 + x1) / 2
        sw = n.get("swap") if isinstance(n.get("swap"), dict) else None
        txt = str(sw.get("text")) if sw and sw.get("at") is not None and t >= float(sw["at"]) else str(n.get("text", ""))
        if n.get("small") and n.get("red"):
            _text_c(d, (cx, y0 + 62), str(n["small"]), F(34, "bhs"), tc)
            _text_c(d, (cx, y0 + 128), str(n["red"]), _fit(d, str(n["red"]), 62, "bhs", x1 - x0 - 50), RED)
        elif n.get("icon"):  # 사람 아이콘 + 굵은 글 + 아래 빨간 글(레퍼런스 '진짜 크리에이터 / 가치가 더 빛난다')
            ih = (y1 - y0) * 0.85
            icon(d, str(n["icon"]), x0 + 40 + ih / 2, (y0 + y1) / 2, ih)
            tx = x0 + 70 + ih + (x1 - x0 - 70 - ih) / 2 - 20
            if n.get("red"):
                _text_c(d, (tx, y0 + (y1 - y0) * 0.36), txt, _fit(d, txt, 54, "bhs", x1 - x0 - ih - 110), tc)
                _text_c(d, (tx, y0 + (y1 - y0) * 0.7), str(n["red"]), _fit(d, str(n["red"]), 40, "b", x1 - x0 - ih - 110), RED)
            else:
                _text_c(d, (tx, (y0 + y1) / 2), txt, _fit(d, txt, 50, "bhs", x1 - x0 - ih - 110), tc)
        elif n.get("red_part") and str(n["red_part"]) in txt:  # 'AI는 보조 도구'처럼 일부만 빨갛게
            f_ = _fit(d, txt, int(n.get("size", 56)), "bhs", x1 - x0 - 50)
            i = txt.index(str(n["red_part"]))
            segs = [(txt[:i], tc), (str(n["red_part"]), RED), (txt[i + len(str(n["red_part"])):], tc)]
            tw = sum(d.textlength(sg, font=f_) for sg, _ in segs)
            xx = cx - tw / 2
            for sg, col in segs:
                if sg:
                    d.text((xx, (y0 + y1) / 2), sg, font=f_, fill=col, anchor="lm")
                    xx += d.textlength(sg, font=f_)
        else:
            _text_c(d, (cx, (y0 + y1) / 2), txt, _fit(d, txt, int(n.get("size", 56)), "bhs", x1 - x0 - 50), tc)
    cv.layer(a, body, dy=12 * (1 - a))
    mk = n.get("mark")
    if mk:
        ma = _a(t, n.get("mark_at", n.get("at")), 0.25)
        # 레퍼런스: 상자 오른쪽 위 모서리에 걸친 큰 빨간 X(약 100px)·초록 O(지름 약 115px)
        cv.layer(ma, lambda d, l: icon(d, "x" if mk == "x" else "o", x1 - 20 if mk == "x" else x1 - 25, y0 + 15 if mk == "x" else y0 + 20,
                                       100 if mk == "x" else 115))


def layout_photo(cv: Canvas, data: dict, t: float):
    _header(cv, data, t, y=int(data.get("title_y", 112)), color=YEL, size=int(data.get("title_size", 104)))
    p = data.get("photo") or data.get("image")
    a = _a(t, data.get("photo_at", 0.1), 0.35)
    bx = data.get("box") or [428, 225, 1062, 630]
    x, y, w, h = (int(v) for v in bx)
    pic = _photo(str(p), w, h) if p else None

    def body(d, l):
        _shadow(l, (x - 7, y - 7, x + w + 7, y + h + 7), 4, 150)
        d.rectangle((x - 7, y - 7, x + w + 7, y + h + 7), fill=WHITE)
        if pic is not None:
            l.paste(pic, (x, y))
        else:
            d.rectangle((x, y, x + w, y + h), fill=(70, 70, 70))
            _text_c(d, (x + w / 2, y + h / 2), "사진 자리", F(48, "b"), (200, 200, 200))
    cv.layer(a, body, dy=16 * (1 - a))


def layout_count(cv: Canvas, data: dict, t: float):
    """숫자 세기 판(레퍼런스 '10만 시간은 얼마나 될까?', 1920×1080에서 잰 자리·크기):
    가운데 큰 노란 숫자(y 320, 높이 약 165px) → 아래 설명(y 500) → 왼쪽 흰 칩 '1년 = 8,760시간'(y 636) →
    검은 상자(140~1790, 560~880) 안 빨간 연도 칸(114×140, 130 간격)이 하나씩, 마지막 칸은 흐리게(넘는 분량) → 결론(y 816)."""
    a0, a1 = float(data.get("from", 0)), float(data.get("to", 100))
    cs = float(data.get("count_at", 0.2))
    v = a0 + (a1 - a0) * ease((t - cs) / float(data.get("count_dur", 1.2)))
    num = f"{v:,.0f}{data.get('unit', '')}"
    cv.layer(_a(t, cs, 0.2), lambda d, l: _text_c(d, (W / 2, 320), num, F(230), YEL, stroke=7, stroke_fill=(0, 0, 0)))
    if data.get("sub"):
        cv.layer(_a(t, data.get("sub_at", cs + 0.6)), lambda d, l: _text_c(d, (W / 2, 500), str(data["sub"]), F(56, "sb"), WHITE, stroke=2))
    bl = data.get("blocks")
    if isinstance(bl, dict):
        n = int(bl.get("n", 10))
        ba = float(bl.get("at", cs + 1.5))
        step = float(bl.get("step", 0.25))
        bw, bh, pitch = 114, 140, 130
        x0 = W / 2 - (n * pitch - (pitch - bw)) / 2
        ya = _a(t, ba - 0.2, 0.3)
        cv.layer(ya, lambda d, l: d.rounded_rectangle((140, 560, W - 130, 880), 14, fill=(0, 0, 0, 170)))
        dim_last = bl.get("dim_last", True) and n >= 3
        for k in range(n):
            ka = _a(t, ba + k * step, 0.15)
            xx = x0 + k * pitch
            lab = str(bl.get("label", "{i}년")).replace("{i}", str(k + 1))
            if dim_last and k == n - 1:  # 마지막 칸은 '넘는 분량'이라 작고 흐리게(레퍼런스)
                cv.layer(ka * 0.45, lambda d, l, xx=xx, lab=lab: (d.rounded_rectangle((xx + 20, 630, xx + 70, 700), 6, fill=RED),
                                                                  _text_c(d, (xx + 45, 665), lab, F(22, "sb"), WHITE)))
                continue
            cv.layer(ka, lambda d, l, xx=xx, lab=lab: (d.rounded_rectangle((xx, 600, xx + bw, 740), 8, fill=RED),
                                                       _text_c(d, (xx + bw / 2, 670), lab, F(32, "sb"), WHITE)))
        if bl.get("text"):
            ta = _a(t, ba + n * step + 0.2)
            cv.layer(ta, lambda d, l: _text_c(d, (W / 2, 816), str(bl["text"]), F(54), WHITE, stroke=3))
    if data.get("side"):  # 왼쪽 흰 칩(예: '1년 = 8,760시간') — 연도 칸이 나오면 사라진다
        sd = data["side"]
        bl_at = float((data.get("blocks") or {}).get("at", 1e9)) if isinstance(data.get("blocks"), dict) else 1e9
        sa = _a(t, sd.get("at")) * (1.0 - _a(t, bl_at - 0.4, 0.3))
        cv.layer(sa, lambda d, l: (d.rounded_rectangle((150, 580, 280, 690), 16, fill=WHITE),
                                   _text_c(d, (215, 635), str(sd.get("chip", "")), F(40), BLACK),
                                   d.text((330, 636), str(sd.get("text", "")), font=F(40, "sb"), fill=WHITE, anchor="lm")))


def layout_supply(cv: Canvas, data: dict, t: float):
    """공급과 수요 판(레퍼런스 '조회수가 왜 줄었을까?'): 위에 영상 아이콘(내 영상은 노랑)이 늘어나고, 아이콘마다 곧장 아래로
    빛줄기가 수요 상자에 닿는다. 영상이 늘수록 내 빛줄기는 좁아진다(자리·크기는 레퍼런스 1920×1080에서 잰 값)."""
    stages = sorted([s for s in (data.get("stages") or []) if isinstance(s, dict)], key=lambda s: float(s.get("at", 0)))
    cur = None
    for s in stages:
        if t >= float(s.get("at", 0)):
            cur = s
    n = max(1, int((cur or {}).get("n", 1)))
    people = int(data.get("people", 12))
    bx0, bx1, by0, by1 = 90, 1830, 630, 850
    spacing = min(0.235, 0.6 / max(1, n - 1)) * W
    xs = [W * 0.55 + (k - (n - 1) / 2) * spacing for k in range(n)]
    iw = min(100.0, spacing * 0.5) if n > 1 else 100.0
    ih = iw * 0.7
    iy = 300
    red = (230, 33, 23)

    # 레퍼런스가 판을 짜는 순서(2:19 실측, 0.25초 칸): 제목 → 수요 상자 → 사람이 왼쪽부터 하나씩 톡톡(약 0.06초 간격)
    # → 공급·'영상 1개'·내 영상 아이콘·빛줄기 → 단계 글. 한 번에 다 띄우면 몰입이 깨진다(대표 지적).
    T_BOX, T_PPL, STEP, T_SUP, T_TXT = 0.25, 0.5, 0.06, 1.25, 1.6
    box_a = _a(t, T_BOX, 0.25)

    def boxdraw(d, l):
        d.rounded_rectangle((bx0, by0, bx1, by1), 14, fill=(0, 0, 0, 110), outline=YEL, width=6)
        _text_c(d, (230, 735), str(data.get("demand", "수요")), F(60), YEL)
        if data.get("demand_note"):
            _text_c(d, ((bx0 + bx1) / 2, 826), str(data["demand_note"]), F(28, "sb"), WHITE)
    cv.layer(box_a, boxdraw)
    sx, ex = 420, 1690
    for k in range(people):
        pa = _a(t, T_PPL + k * STEP, 0.15)
        if pa <= 0:
            continue
        sc = 0.6 + 0.4 * pa  # 작게 시작해 커지며 나타남
        cx = sx + k * (ex - sx) / max(1, people - 1)
        cv.layer(pa, lambda d, l, cx=cx, sc=sc: (d.ellipse((cx - 17 * sc, 717 - 17 * sc, cx + 17 * sc, 717 + 17 * sc), fill=YEL),
                                                 d.pieslice((cx - 33 * sc, 771 - 33 * sc, cx + 33 * sc, 771 + 33 * sc), 180, 360, fill=YEL)))
    sup_a = _a(t, T_SUP, 0.3)
    cv.layer(sup_a, lambda d, l: (_text_c(d, (230, 305), str(data.get("supply", "공급")), F(66), RED),
                                  _text_c(d, (230, 390), f"영상 {n}{'+' if (cur or {}).get('plus') or n >= 12 else ''}개", F(40, "b"), WHITE)))
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    bw = (bx1 - bx0) * (0.8 if n == 1 else 0.85 / n)
    for k in reversed(range(n)):  # 빛줄기: 아이콘 아래에서 곧장 아래로
        cx = xs[k]
        col = YEL if k == 0 else red
        top = iy + ih / 2 + 6
        d.polygon([(cx - 8, top), (cx + 8, top), (min(bx1, cx + bw / 2), by0 - 4), (max(bx0, cx - bw / 2), by0 - 4)],
                  fill=col + (175 if k == 0 else 80,))
    a = sup_a
    if a > 0:
        lay.putalpha(lay.getchannel("A").point(lambda v: int(v * a)))
        cv.im = Image.alpha_composite(cv.im, lay)
    if sup_a < 0.999:
        iw, ih = iw * (0.3 + 0.7 * sup_a), ih * (0.3 + 0.7 * sup_a)  # 아이콘이 작게 시작해 커짐

    q = data.get("question")
    q_on = isinstance(q, dict) and t >= float(q.get("at", 1e9)) and t < float(q.get("until", q.get("until_at", 1e9)))
    qk = min(len(xs) - 1, int(q.get("index", 3))) if q_on else -1

    def icons(d, l):
        for k in range(n):
            if k == qk:  # 레퍼런스: 그 자리 영상 아이콘 대신 노란 '?'
                continue
            cx = xs[k]
            col = YEL if k == 0 else red
            d.rounded_rectangle((cx - iw / 2, iy - ih / 2, cx + iw / 2, iy + ih / 2), max(4, int(iw * 0.16)), fill=col)
            p = ih * 0.28
            d.polygon([(cx - p * 0.8, iy - p), (cx - p * 0.8, iy + p), (cx + p, iy)], fill=WHITE)
        if n >= 12:  # 끝없이 늘어나는 느낌
            for j in range(3):
                d.ellipse((xs[-1] + iw * 0.9 + j * 22 - 5, iy - 5, xs[-1] + iw * 0.9 + j * 22 + 5, iy + 5), fill=red)
        _text_c(d, (xs[0], iy - ih / 2 - 34), str(data.get("mine", "내 영상")), F(36 if n <= 6 else 28, "b"), YEL)
    cv.layer(sup_a, icons)
    if cur and cur.get("text"):
        cv.layer(_a(t, max(float(cur.get("at") or 0), T_TXT), 0.25), lambda d, l: _text_c(d, (W / 2, 572), str(cur["text"]), F(44), WHITE if not cur.get("yellow") else YEL,
                                                                  stroke=4))
    if q_on:
        cv.layer(1.0, lambda d, l: _text_c(d, (xs[qk], iy + 10), "?", F(130), YEL, stroke=5))


LAYOUTS = {"flow": layout_flow, "panel": layout_panel, "photo": layout_photo, "count": layout_count, "supply": layout_supply}


def frame_board(t: float, dur: float, data: dict) -> Image.Image:
    cv = Canvas()
    lay = str(data.get("layout", "flow"))
    dim = float(data.get("dim", 0.0 if lay == "panel" else 0.62))
    _dim(cv, t, dur, dim)
    if lay not in ("photo", "panel"):
        _header(cv, data, t, y=int(data.get("title_y", 100)), size=int(data.get("title_size", 76)),
                cx=int(data.get("title_x", W // 2)))
    LAYOUTS.get(lay, layout_flow)(cv, data, t)
    out = ease((dur - t) / FADE)  # 끝날 때 다 같이 서서히(레퍼런스: 0.3초)
    if out < 0.999:
        cv.im.putalpha(cv.im.getchannel("A").point(lambda v: int(v * out)))
    return cv.im


def board_key(t: float, dur: float, data: dict) -> tuple | None:
    """같은 모습이 이어지는 동안은 다시 그리지 않게(움직임이 없는 순간이면 key가 같다).
    움직이는 구간(나타나기 0.5초, 선 그리기·숫자 세기·격자 늘기·연도 칸 같은 긴 움직임 전체)에는 None = 매번 그림.
    (전에는 긴 움직임도 시작 0.5초만 새로 그려 그 뒤로 멈춘 듯 보였다: 격자가 1개→10개로 건너뜀 — 레퍼런스 대조에서 발견)"""
    ts = [0.0, FADE, dur - FADE]
    wins: list[tuple[float, float]] = [(0.0, 1.9)]  # 판이 처음 짜이는 순서(제목→상자→사람 하나씩→공급)

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.endswith("at") and isinstance(v, (int, float)):
                    ts.append(float(v))
                    wins.append((float(v), float(v) + 0.5))
                    if k == "up_at":
                        end = float(o["cross_at"]) + 1.3 if isinstance(o.get("cross_at"), (int, float)) else float(v) + float(o.get("up_dur", 2.2)) + 0.1
                        wins.append((float(v), end))
                        ts.append(end)
                    if k == "count_at":
                        wins.append((float(v), float(v) + float(o.get("count_dur", 1.2)) + 0.1))
                    if k == "at" and o.get("kind") == "grid":
                        wins.append((float(v), float(v) + float(o.get("grow", 2.5)) + 0.1))
                    if k == "at" and "n" in o and "step" in o:
                        wins.append((float(v), float(v) + int(o["n"]) * float(o["step"]) + 0.6))
                    if k == "at" and o.get("kind") == "cross":
                        wins.append((float(v), float(v) + 1.0))
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)
    if data.get("layout") == "supply":
        return None
    if data.get("layout") == "count":
        cs = float(data.get("count_at", 0.2))
        wins.append((cs, cs + float(data.get("count_dur", 1.2)) + 0.1))
    for a, b in wins:
        if a <= t < b:
            return None
    if t >= dur - FADE or t < FADE:
        return None
    ts.sort()
    return tuple(1 if t >= a else 0 for a in ts)


def frame_subscribe(t: float, dur: float, data: dict) -> Image.Image:
    """끝 구독 유도(레퍼런스 7:32): 흰 띠(채널 이름 + 빨간 '구독' + 종) → 손가락이 눌러 '구독중'(회색) → 종 누름."""
    cv = Canvas()
    name = str(data.get("name") or "내 채널")
    x0, y0, w, h = int(data.get("x", 460)), int(data.get("y", 750)), 1000, 130
    a = ease(t / 0.25) * ease((dur - t) / 0.3)
    sc = 1.06 - 0.06 * ease(t / 0.35)
    click1, click2 = float(data.get("click_at", 1.3)), float(data.get("bell_at", 2.3))

    def body(d, l):
        _shadow(l, (x0, y0, x0 + w, y0 + h), 10, 120)
        d.rounded_rectangle((x0, y0, x0 + w, y0 + h), 10, fill=WHITE)
        d.text((x0 + 45, y0 + h / 2), name, font=_fit(d, name, 46, "bhs", 480), fill=BLACK, anchor="lm")
        sub = t >= click1
        bx0, by0 = x0 + 578, y0 + 30
        d.rounded_rectangle((bx0, by0, bx0 + 300, by0 + 72), 6, fill=(200, 200, 200) if sub else (227, 38, 38))
        _text_c(d, (bx0 + 150, by0 + 36), "구독중" if sub else "구독", F(34, "b"), (60, 60, 60) if sub else WHITE)
        bc = (40, 40, 40) if t >= click2 else (170, 170, 170)
        bx, by = x0 + 935, y0 + h / 2
        ang = math.sin((t - click2) * 25) * 0.35 * max(0.0, 1 - (t - click2) / 0.6) if t >= click2 else 0.0
        pts = [(-18, 14), (-14, -8), (-8, -16), (8, -16), (14, -8), (18, 14)]
        rp = [(bx + px * math.cos(ang) - py * math.sin(ang), by + px * math.sin(ang) + py * math.cos(ang)) for px, py in pts]
        d.polygon(rp, fill=bc)
        d.ellipse((bx - 6, by + 14, bx + 6, by + 24), fill=bc)
        # 손가락 커서
        if t < click2 + 0.6:
            if t < click1:
                u = ease((t - 0.5) / max(0.2, click1 - 0.6))
                cx, cy = 1700 + (bx0 + 220 - 1700) * u, 1000 + (by0 + 50 - 1000) * u
            else:
                u = ease((t - click1 - 0.2) / max(0.2, click2 - click1 - 0.3))
                cx, cy = bx0 + 220 + (bx - (bx0 + 220)) * u, by0 + 50 + (by + 6 - by0 - 50) * u
            pr = 0.85 if (abs(t - click1) < 0.12 or abs(t - click2) < 0.12) else 1.0
            s = 30 * pr
            d.polygon([(cx, cy), (cx, cy + s * 1.6), (cx + s * 0.45, cy + s * 1.2), (cx + s * 0.8, cy + s * 1.9),
                       (cx + s * 1.05, cy + s * 1.78), (cx + s * 0.72, cy + s * 1.1), (cx + s * 1.25, cy + s * 1.1)],
                      fill=BLACK, outline=WHITE)
    cv.layer(1.0, body)
    im = cv.im
    if sc != 1.0:
        cx, cy = x0 + w / 2, y0 + h / 2
        im = im.transform(im.size, Image.AFFINE, (1 / sc, 0, cx - cx / sc, 0, 1 / sc, cy - cy / sc), resample=Image.BILINEAR)
    if a < 0.999:
        im.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
    return im
