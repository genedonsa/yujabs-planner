"""모션그래픽 틀: 콘봇이 직접 그려서 영상으로 만든다(외부 프로그램·설치 없음).

레퍼런스 영상(예: 애드 스타일)에 자주 나오는 틀을 데이터만 바꿔 쓰게 만든 것.
Claude가 자막 줄마다 틀(kind)과 데이터(data)를 고르면 render()가 mp4(화면 가득) 또는
투명 배경 mov(말하는 화면 위에 얹는 것)를 만든다.

화면 가득(full): bars(막대 게이지 비교), lines(두 선이 벌어지는 그래프), counter(숫자 카운트업), title(큰 글씨 한 장면)
얹는 것(overlay): list(아이콘+이름이 하나씩), dots(점이 늘어나는 판)
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
FONTS = Path(__file__).resolve().parents[1] / "ui" / "fonts"
YELLOW = (245, 184, 46)
WHITE = (240, 240, 240)
GRAY = (120, 120, 120)

KINDS = {
    "bars": {"type": "full", "data": "{items:[{label:'구독자 수', value:0.7}, {label:'조회수', value:0.8}, {label:'신뢰점수', value:0.95, highlight:true}], icon:'youtube'|null}",
             "use": "여러 지표를 비교할 때. 막대가 차오르고 highlight 줄은 노랑"},
    "lines": {"type": "full", "data": "{up:'조회수', down:'매출'}", "use": "하나는 오르고 하나는 떨어질 때(두 선이 벌어짐)"},
    "counter": {"type": "full", "data": "{to:3340, unit:'만 명', label:'구독자', from:0}", "use": "숫자를 강하게 보여 줄 때(카운트업)"},
    "title": {"type": "full", "data": "{text:'풀 자동화', sub:'(작은 설명, 없어도 됨)'}", "use": "핵심 단어 하나를 크게"},
    "list": {"type": "overlay", "data": "{items:[{text:'유튜브', color:'#FF0000', image:'(있으면) 아이콘 그림 파일 경로'}, {text:'인스타', color:'#C13584'}]}",
             "use": "말하는 화면 왼쪽에 항목이 하나씩 나타남"},
    "dots": {"type": "overlay", "data": "{fill:0.9, highlight:2}", "use": "왼쪽 검은 판 안에서 점이 퍼지며 늘어남(양이 폭발적으로 많아짐)"},
}


def _font(size: int, weight: str = "Bold"):
    for name in (f"Pretendard-{weight}.otf", "Pretendard-ExtraBold.otf", "Pretendard-Black.otf"):
        p = FONTS / name
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def background(seed: int = 3) -> Image.Image:
    """어두운 콘크리트 질감 배경(가장자리 더 어둡게)."""
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1, (H // 8, W // 8)).astype(np.float32)
    big = np.array(Image.fromarray(((small - small.min()) / (np.ptp(small) + 1e-6) * 255).astype(np.uint8))
                   .resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(18)), np.float32) / 255
    fine = rng.normal(0, 1, (H, W)).astype(np.float32) * 0.035
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = 1 - 0.55 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2
    v = (0.10 + 0.10 * big + fine) * vig
    arr = np.clip(v * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(np.stack([arr, arr, arr], -1), "RGB")


def _yt_icon(d: ImageDraw.ImageDraw, x: int, y: int, s: int = 44):
    d.rounded_rectangle((x, y, x + s, y + int(s * 0.72)), int(s * 0.22), outline=WHITE, width=3)
    cx, cy = x + s / 2, y + s * 0.36
    d.polygon([(cx - s * 0.12, cy - s * 0.15), (cx - s * 0.12, cy + s * 0.15), (cx + s * 0.16, cy)], fill=WHITE)


def frame_bars(t: float, dur: float, data: dict, bg: Image.Image, area: int = W - 560) -> Image.Image:
    im = bg.copy()
    d = ImageDraw.Draw(im)
    items = data.get("items") or []
    x0, y0, rowh = 120, 230, 160
    if data.get("icon", "youtube"):
        _yt_icon(d, x0, 120, 64)
    f = _font(60, "ExtraBold")
    seg, gap = 32, 9
    nseg = 12
    bx = x0 + 520
    for i, it in enumerate(items[:5]):
        a = _ease((t - 0.25 - i * 0.35) / 0.5)
        if a <= 0:
            continue
        y = y0 + i * rowh
        d.line((x0, y + rowh - 30, x0 + area - 120, y + rowh - 30), fill=(70, 70, 70), width=2)
        col = YELLOW if it.get("highlight") else WHITE
        d.text((x0, y + 20), str(it.get("label", "")), font=f, fill=tuple(int(c * a) for c in col))
        fillv = float(it.get("value", 0.5)) * _ease((t - 0.45 - i * 0.35) / 0.9)
        for k in range(nseg):
            xx = bx + k * (seg + gap)
            on = (k + 1) / nseg <= fillv + 1e-6
            c = (YELLOW if it.get("highlight") else WHITE) if on else (60, 60, 60)
            d.rounded_rectangle((xx, y + 18, xx + seg, y + 84), 5, fill=c)
    return im


def frame_lines(t: float, dur: float, data: dict, bg: Image.Image) -> Image.Image:
    im = bg.copy()
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 140, 160, W - 640, H - 220
    d.line((x0, y0, x0, y1), fill=(170, 170, 170), width=3)
    d.line((x0, y1, x1, y1), fill=(170, 170, 170), width=3)
    p = _ease((t - 0.3) / max(1.0, dur * 0.6))
    n = 60
    my = (y0 + y1) / 2 + 40
    up, dn = [], []
    for i in range(int(n * p) + 1):
        u = i / n
        xx = x0 + 30 + u * (x1 - x0 - 60)
        up.append((xx, my - (u ** 1.6) * (my - y0 - 30)))
        dn.append((xx, my + (u ** 1.4) * (y1 - my - 30)))
    if len(up) > 1:
        glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.line(up, fill=WHITE + (150,), width=16, joint="curve")
        gd.line(dn, fill=YELLOW + (190,), width=18, joint="curve")
        im.paste(glow.filter(ImageFilter.GaussianBlur(10)), (0, 0), glow.filter(ImageFilter.GaussianBlur(10)))
        d = ImageDraw.Draw(im)
        d.line(up, fill=WHITE, width=7, joint="curve")
        d.line(dn, fill=YELLOW, width=7, joint="curve")
        f = _font(52, "ExtraBold")
        if p > 0.35:
            d.text((up[-1][0] - 40, up[-1][1] - 70), str(data.get("up", "")), font=f, fill=WHITE)
            d.text((dn[-1][0] - 40, dn[-1][1] + 20), str(data.get("down", "")), font=f, fill=YELLOW)
    return im


def frame_counter(t: float, dur: float, data: dict, bg: Image.Image) -> Image.Image:
    im = bg.copy()
    d = ImageDraw.Draw(im)
    a, b = float(data.get("from", 0)), float(data.get("to", 100))
    v = a + (b - a) * _ease((t - 0.2) / max(0.8, dur * 0.55))
    num = f"{v:,.0f}" if abs(b) >= 10 else f"{v:,.1f}"
    big = _font(190, "Black")
    unit = _font(90)
    lab = _font(48)
    cx = (W - 520) // 2
    if data.get("label"):
        d.text((cx, 300), str(data["label"]), font=lab, fill=(190, 190, 190), anchor="mm")
    tw = d.textlength(num, font=big) + d.textlength(" " + str(data.get("unit", "")), font=unit)
    x = cx - tw / 2
    d.text((x, 520), num, font=big, fill=YELLOW, anchor="lm")
    d.text((x + d.textlength(num, font=big) + 20, 540), str(data.get("unit", "")), font=unit, fill=WHITE, anchor="lm")
    return im


def frame_title(t: float, dur: float, data: dict, bg: Image.Image) -> Image.Image:
    im = bg.copy()
    d = ImageDraw.Draw(im)
    a = _ease((t - 0.1) / 0.5)
    cx = (W - 520) // 2
    d.text((cx, 500 + 30 * (1 - a)), str(data.get("text", "")), font=_font(140, "Black"),
           fill=tuple(int(c * a) for c in YELLOW), anchor="mm")
    if data.get("sub"):
        d.text((cx, 640), str(data["sub"]), font=_font(48), fill=tuple(int(c * a) for c in WHITE), anchor="mm")
    return im


def frame_list(t: float, dur: float, data: dict) -> Image.Image:
    im = Image.new("RGBA", (720, 900), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = _font(52, "ExtraBold")
    s_ = 104
    for i, it in enumerate((data.get("items") or [])[:6]):
        a = _ease((t - 0.1 - i * 0.45) / 0.35)
        if a <= 0:
            continue
        y = 40 + i * 150
        x = 40 - int(30 * (1 - a))
        icon = it.get("image")  # 회원이 넣은 아이콘 그림(앱 로고 등)이 있으면 그걸 쓴다
        if icon and Path(icon).exists():
            ic = Image.open(icon).convert("RGBA").resize((s_, s_))
            m = Image.new("L", (s_, s_), 0)
            ImageDraw.Draw(m).rounded_rectangle((0, 0, s_ - 1, s_ - 1), 24, fill=int(255 * a))
            im.paste(ic, (x, y), m)
            d = ImageDraw.Draw(im)
        else:
            col = it.get("color") or "#FFFFFF"
            rgb = tuple(int(col.lstrip("#")[k:k + 2], 16) for k in (0, 2, 4))
            d.rounded_rectangle((x, y, x + s_, y + s_), 24, fill=rgb + (int(255 * a),))
            d.text((x + s_ // 2, y + s_ // 2), str(it.get("text", "?"))[:1], font=_font(50, "Black"), fill=(255, 255, 255, int(255 * a)), anchor="mm")
        d.text((x + s_ + 34, y + s_ // 2), str(it.get("text", "")), font=f, fill=(255, 255, 255, int(255 * a)), anchor="lm",
               stroke_width=3, stroke_fill=(0, 0, 0, int(160 * a)))
    return im


def frame_dots(t: float, dur: float, data: dict) -> Image.Image:
    pw, ph = 500, 800
    im = Image.new("RGBA", (pw + 40, ph + 40), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((20, 26, 20 + pw, 26 + ph), 28, fill=(0, 0, 0, 140))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((20, 20, 20 + pw, 20 + ph), 28, fill=(22, 22, 22, 255))
    rng = np.random.default_rng(5)
    cols, rows = 26, 42
    cx, cy = cols / 2, rows / 2
    pts = [(i, j, math.hypot((i - cx) / cols, (j - cy) / rows) + rng.random() * 0.25) for i in range(cols) for j in range(rows)]
    pts.sort(key=lambda p: p[2])
    show = int(len(pts) * float(data.get("fill", 0.9)) * _ease(t / max(1.0, dur * 0.8)))
    for i, j, _ in pts[:show]:
        x, y = 20 + 22 + i * ((pw - 44) / (cols - 1)), 20 + 26 + j * ((ph - 52) / (rows - 1))
        d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(230, 230, 230, 255))
    for k in range(int(data.get("highlight", 0))):
        if t > dur * 0.6:
            i, j, _ = pts[(k * 97) % max(1, len(pts))]
            x, y = 20 + 22 + i * ((pw - 44) / (cols - 1)), 20 + 26 + j * ((ph - 52) / (rows - 1))
            d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=YELLOW + (255,))
    return im


FRAMES = {"bars": frame_bars, "lines": frame_lines, "counter": frame_counter, "title": frame_title,
          "list": frame_list, "dots": frame_dots}


def render(kind: str, data: dict, dur: float, out: Path, fps: int = 30, ffmpeg: str = "ffmpeg") -> tuple[Path, str]:
    """틀 하나를 영상으로. 돌려주는 값: (파일, 'full'|'overlay'). overlay는 투명 배경 mov(png 코덱)."""
    if kind not in FRAMES:
        raise ValueError(f"모르는 모션그래픽 틀: {kind} (가능: {', '.join(FRAMES)})")
    typ = KINDS[kind]["type"]
    n = max(1, int(round(dur * fps)))
    bg = background() if typ == "full" else None
    first = FRAMES[kind](0.0, dur, data, bg) if bg else FRAMES[kind](0.0, dur, data)
    w, h = first.size
    if typ == "full":
        out = out.with_suffix(".mp4")
        args = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)]
    else:
        out = out.with_suffix(".mov")
        args = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
                "-c:v", "png", str(out)]
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            t = i / fps
            im = FRAMES[kind](t, dur, data, bg) if bg else FRAMES[kind](t, dur, data)
            p.stdin.write(im.convert("RGB" if typ == "full" else "RGBA").tobytes())
    finally:
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
    if p.returncode != 0:
        raise RuntimeError("모션그래픽을 만들지 못했어요: " + err[-200:])
    return out, typ


def still(kind: str, data: dict, dur: float, at: float | None = None) -> Image.Image:
    """시안·비교판용 한 장(끝나기 직전 모습)."""
    t = dur * 0.85 if at is None else at
    typ = KINDS[kind]["type"]
    return FRAMES[kind](t, dur, data, background()) if typ == "full" else FRAMES[kind](t, dur, data)
