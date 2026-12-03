"""모션그래픽 틀: 콘봇이 직접 그려서 영상으로 만든다(외부 프로그램·설치 없음).

레퍼런스 영상(예: 애드 스타일)에 자주 나오는 틀을 데이터만 바꿔 쓰게 만든 것.
Claude가 자막 줄마다 틀(kind)과 데이터(data)를 고르면 render()가 mp4(화면 가득) 또는
투명 배경 mov(말하는 화면 위에 얹는 것)를 만든다.

화면 가득(full): bars(막대 게이지 비교), lines(두 선이 벌어지는 그래프), counter(숫자 카운트업), title(큰 글씨 한 장면)
얹는 것(overlay): list(아이콘+이름이 하나씩), dots(점이 늘어나는 판),
  search(검색창+결과)·compare(좌우 비교 이름표)·tags(순위·가격 꼬리표)·spec(라벨 카드+돋보기)·inset(동그란 사진 창) — mg_more.py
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
    "bars": {"type": "full", "data": "{items:[{label:'구독자 수', value:0.7, at:0.3}, {label:'조회수', value:0.8, at:1.5}, {label:'신뢰점수', value:0.95, highlight:true, at:4.0}], icon:'youtube'|null} — at은 그 말이 나오는 초(그래픽 시작 기준)",
             "use": "여러 지표를 비교할 때. 막대가 차오르고 highlight 줄은 노랑"},
    "lines": {"type": "full", "data": "{up:'조회수', down:'매출', up_at:1.0, down_at:2.5} — 이름은 그 말이 나오는 초에 선 끝에 나타남", "use": "하나는 오르고 하나는 떨어질 때(두 선이 벌어짐)"},
    "counter": {"type": "full", "data": "{to:3340, unit:'만 명', label:'구독자', from:0}", "use": "숫자를 강하게 보여 줄 때(카운트업)"},
    "title": {"type": "full", "data": "{text:'풀 자동화', sub:'(작은 설명, 없어도 됨)'}", "use": "핵심 단어 하나를 크게"},
    "list": {"type": "overlay", "data": "{items:[{text:'유튜브', color:'#FF0000', image:'(있으면) 아이콘 그림 파일 경로'}, {text:'인스타', color:'#C13584'}]}",
             "use": "말하는 화면 왼쪽에 항목이 하나씩 나타남"},
    "dots": {"type": "overlay", "data": "{fill:0.9, highlight:2}", "use": "왼쪽 검은 판 안에서 점이 퍼지며 늘어남(양이 폭발적으로 많아짐)"},
    "board": {"type": "overlay", "pos": [0, 0],
              "data": "{layout:'flow'|'panel'|'photo'|'count'|'supply', title:'\'오늘 금 시세\' 실험', nodes:[{head:'① 수요 발견', image:'금괴.jpg'(자료 이름), text:'\'오늘 금 시세\'', red:'매일 검색', at_line:12}, {head:'② AI로 제작', icon:'person'|'youtube'|'youtube_stack'|'coins'|'wave', icon_text:'AI', text:'AI 인플루언서', red:'+ AI 편집', at_line:14}], row_labels:['맛집','채널'](노드 row 0·1), loop:{text:'편집 시간↓ → 남는 시간', red:'기획·상품 가치 강화', at_line}, notes:[{text, under:0, at_line}]} · panel: 오른쪽 검은 판에 {small:'내 직업의', red:'본질적 가치', border:'yellow'} / {text:'AI 보조 도구', sep:'x'} / {text:'= 더 강하게 빛난다', fill:'green'} / {text, mark:'x'|'o', mark_at_line, chips:['인력 효율↑','진정성 유지']} / {kind:'grid', count:15, label:'AI 영상', caption:'사람만 줄 수 있는 가치'} · photo: {title:'진정성', photo:'농부.jpg'} · count: {title, to:100000, unit:'시간', sub, blocks:{n:12, label:'{i}년', text:'11년 넘게 걸리는 분량', at_line}} · supply: {title, stages:[{at_line, n:1, text}], people:13} · 카드 cross: {kind:'cross', w:1020, up:'AI가 쓴 글', flat:'사람이 쓴 글', cross:'추월', gap:'격차 ↑', caption:'흐름을 보여주는 개념도 (수치 없음)', up_at_line, cross_at_line, gap_at_line}",
              "use": "말하는 화면을 어둡게 깔고 카드·화살표·패널·사진 카드가 말에 맞춰 하나씩 나타나는 도식(유잡스 레퍼런스의 설명 그래픽). at_line은 그 자막 줄이 나오는 때"},
    "subscribe": {"type": "overlay", "pos": [0, 0], "data": "{name:'채널 이름', click_at:1.3, bell_at:2.3}",
                  "use": "끝 구독 유도: 흰 띠에 채널 이름·빨간 구독 버튼, 손가락이 눌러 '구독중'·종 누름(4초)"},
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


# 레퍼런스에서 잰 모양(선 굵기·빛번짐·색·배경 질감). 스타일의 mg 값으로 바꾼다(measure로 잰 숫자 그대로).
LOOK = {"line_w": 8, "white": (220, 220, 220), "yellow": (247, 201, 51), 
        "glow_white": 0.2, "glow_yellow": 1.1, "glow_r": 12, "glow_r_yellow": 26, "axis_w": 3, "axis": (215, 215, 215),
        "bg_mean": 31, "grain": 4.6, "blotch": 2.1, "vignette": 0.52}


def _look(look: dict | None) -> dict:
    L = dict(LOOK)
    for k, v in (look or {}).items():
        if k in L and v is not None:
            L[k] = tuple(int(c) for c in v) if isinstance(L[k], tuple) else type(L[k])(v)
    return L


def background(seed: int = 3, look: dict | None = None) -> Image.Image:
    """어두운 콘크리트 질감 배경. 밝기·고운 입자·얼룩·가장자리 어둡기를 레퍼런스에서 잰 값에 맞춘다."""
    L = _look(look)
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1, (H // 16, W // 16)).astype(np.float32)
    big = np.asarray(Image.fromarray(np.clip(small * 40 + 128, 0, 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
                     .filter(ImageFilter.GaussianBlur(6)), np.float32) - 128
    # 얼룩: 부드러운 구름이 아니라 가장자리가 살짝 있는 반점(콘크리트·먼지 느낌) — 큰 노이즈를 S자 곡선으로 눌러 만든다
    big = np.tanh(big / (big.std() + 1e-6) * 1.8)
    big = big / (big.std() + 1e-6) * L["blotch"]
    fine = rng.normal(0, 1, (H, W)).astype(np.float32)
    fine = np.asarray(Image.fromarray(np.clip(fine * 40 + 128, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6)), np.float32) - 128
    fine = fine / (fine.std() + 1e-6) * L["grain"]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r2 = (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2  # 가운데 0, 모서리 1
    center = L["bg_mean"] / (1 - (1 - L["vignette"]) * 0.35)  # 평균이 bg_mean이 되도록 가운데 밝기
    v = center * (1 - (1 - L["vignette"]) * r2) + big + fine
    arr = np.clip(v, 0, 255).astype(np.uint8)
    return Image.fromarray(np.stack([arr, arr, arr], -1), "RGB")


def measure(img: Image.Image, x: int | None = None) -> dict:
    """레퍼런스 장면 한 장에서 배경 질감(밝기·입자·얼룩·가장자리 어둡기)과, x 세로줄을 지나는 선들의 굵기·색·빛번짐을 잰다.
    결과의 look을 스타일 mg에 그대로 넣으면 콘봇 모션그래픽이 같은 모양이 된다."""
    a = np.asarray(img.convert("RGB").resize((W, H)), np.float32)
    g = a.mean(axis=2)

    def blur(m, r):
        return np.asarray(Image.fromarray(np.clip(m, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)), np.float32)
    patch = g[60:200, 300:1300]
    out = {"bg_mean": round(float(np.median(g)), 1), "grain": round(float((patch - blur(patch, 3)).std()), 2),
           "blotch": round(float((blur(patch, 3) - blur(patch, 25)).std()), 2)}
    corner = float(np.median(np.concatenate([g[:120, :160].ravel(), g[-120:, :160].ravel()])))
    mid = float(np.median(g[420:660, 760:1160]))
    out["vignette"] = round(corner / mid, 2) if mid > 0 else 1.0
    lines = []
    if x is not None:
        col = a[:, max(0, x - 2):x + 3].mean(axis=1)
        L = col.mean(axis=1)
        bg = float(np.median(L))
        i = 30
        while i < H - 30:
            if L[i] > bg + 60 and L[i] == L[i - 6:i + 7].max():
                seg = L[i - 30:i + 31] - bg
                core = int((seg > 0.5 * seg.max()).sum())
                rgb = [int(c) for c in col[i - 1:i + 2].max(axis=0)]
                halo = seg[np.r_[0:30 - core, 31 + core:61]]
                lines.append({"y": i, "width": core, "color": rgb, "glow": round(float(np.clip(halo, 0, None).mean() / max(seg.max(), 1)), 3),
                              "glow_px": int((seg > 6).sum())})
                i += 12
            else:
                i += 1
    out["lines"] = lines
    return out


def _push(im: Image.Image, t: float, dur: float, amt: float = 0.05, cx: float = 0.5, cy: float = 0.5) -> Image.Image:
    """감독판: 그래픽 쪽으로 천천히 다가가기(처음 1.0 → 끝 1+amt)."""
    z = 1 + amt * max(0.0, min(1.0, t / max(dur, 0.1)))
    if z <= 1.0005:
        return im
    w, h = im.size
    cw, ch = w / z, h / z
    x0, y0 = (w - cw) * cx, (h - ch) * cy
    return im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((w, h), Image.BICUBIC)


def _glow_box(im: Image.Image, box, color, alpha: float = 1.0, r: int = 18):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.rounded_rectangle(box, r, fill=color + (int(46 * alpha),), outline=color + (int(230 * alpha),), width=3)
    glow = lay.filter(ImageFilter.GaussianBlur(14))
    im.paste(glow, (0, 0), glow)
    im.paste(lay, (0, 0), lay)


def _yt_icon(d: ImageDraw.ImageDraw, x: int, y: int, s: int = 44):
    d.rounded_rectangle((x, y, x + s, y + int(s * 0.72)), int(s * 0.22), outline=WHITE, width=3)
    cx, cy = x + s / 2, y + s * 0.36
    d.polygon([(cx - s * 0.12, cy - s * 0.15), (cx - s * 0.12, cy + s * 0.15), (cx + s * 0.16, cy)], fill=WHITE)


def frame_bars(t: float, dur: float, data: dict, bg: Image.Image, area: int = W - 560) -> Image.Image:
    im = bg.copy()
    d = ImageDraw.Draw(im)
    items = data.get("items") or []
    dire = bool(data.get("director"))
    x0, y0, rowh = (120, 250, 190) if dire else (120, 230, 160)
    if data.get("icon", "youtube"):
        _yt_icon(d, x0, 120, 64)
    f = _font(72 if dire else 60, "ExtraBold")
    seg, gap = (36, 10) if dire else (32, 9)
    nseg = 12
    bx = x0 + (560 if dire else 520)
    # 감독판: 강조 줄이 나오면 그 줄만 빛 상자로 띄우고 나머지는 흐리게
    hi_t = next((float(it["at"]) if it.get("at") is not None else 0.25 + i * 0.35
                 for i, it in enumerate(items[:5]) if it.get("highlight")), None)
    dim = 1.0 - 0.6 * _ease((t - hi_t - 0.3) / 0.5) if (dire and hi_t is not None) else 1.0
    for i, it in enumerate(items[:5]):
        t0 = float(it["at"]) if it.get("at") is not None else 0.25 + i * 0.35  # 말할 때 그 줄이 나오게(at초)
        a = _ease((t - t0) / 0.5)
        if a <= 0:
            continue
        y = y0 + i * rowh
        if dire and it.get("highlight"):
            _glow_box(im, (x0 - 30, y - 6, x0 + area - 80, y + rowh - 44), YELLOW, a)
            d = ImageDraw.Draw(im)
        elif dire:
            a *= dim
        d.line((x0, y + rowh - 30, x0 + area - 120, y + rowh - 30), fill=tuple(int(70 * a) for _ in range(3)), width=2)
        col = YELLOW if it.get("highlight") else WHITE
        d.text((x0, y + 20), str(it.get("label", "")), font=f, fill=tuple(int(c * a) for c in col))
        fillv = float(it.get("value", 0.5)) * _ease((t - t0 - 0.2) / 0.9)
        for k in range(nseg):
            xx = bx + k * (seg + gap)
            on = (k + 1) / nseg <= fillv + 1e-6
            c = (YELLOW if it.get("highlight") else WHITE) if on else (60, 60, 60)
            c = tuple(int(v * (a if dire else 1)) for v in c)
            d.rounded_rectangle((xx, y + 18, xx + seg, y + (90 if dire else 84)), 5, fill=c)
        if (data.get("values") or dire) and fillv > 0.02:  # 막대 끝에 숫자(올라가며 세어짐)
            d.text((bx + nseg * (seg + gap) + 24, y + 54), it.get("value_text") if fillv >= float(it.get("value", 0.5)) - 1e-3 and it.get("value_text")
                   else f"{fillv * 100:.0f}%", font=_font(56 if dire else 48, "ExtraBold"),
                   fill=tuple(int(v * (a if dire else 1)) for v in (YELLOW if it.get("highlight") else WHITE)), anchor="lm")
    return _push(im, t, dur, 0.05, 0.3, 0.45) if dire else im


def frame_lines(t: float, dur: float, data: dict, bg: Image.Image, look: dict | None = None) -> Image.Image:
    L = _look(look)
    im = bg.copy()
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 200, 220, W - 620, 840  # 레퍼런스에서 잰 축 자리(오른쪽은 말하는 사람 창)
    d.line((x0, y0, x0, y1), fill=L["axis"], width=L["axis_w"])
    d.line((x0, y1, x1, y1), fill=L["axis"], width=L["axis_w"])
    p = _ease((t - 0.3) / max(1.0, dur * 0.6))
    n = 60
    my = 600
    up, dn = [], []
    for i in range(int(n * p) + 1):
        u = i / n
        xx = x0 + 30 + u * (x1 - x0 - 170)
        up.append((xx, my - (u ** 1.6) * (my - 312)))
        dn.append((xx, my + (u ** 1.66) * (790 - my)))
    if len(up) > 1:
        lw = L["line_w"]
        for pts, colr, ga, r in ((up, L["white"], L["glow_white"], L["glow_r"]), (dn, L["yellow"], L["glow_yellow"], L["glow_r_yellow"])):
            glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(glow).line(pts, fill=colr + (255,), width=lw + r, joint="curve")
            gb = glow.filter(ImageFilter.GaussianBlur(r))
            gb.putalpha(gb.getchannel("A").point(lambda v, ga=ga: int(v * ga)))
            im.paste(gb, (0, 0), gb)
        # 선은 3배 크게 그려 줄여서 계단 없이 매끈하게(레퍼런스처럼), 끝은 둥글게
        k = 3
        lay = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        for pts, colr in ((up, L["white"]), (dn, L["yellow"])):
            big = [(x * k, y * k) for x, y in pts]
            ld.line(big, fill=colr + (255,), width=lw * k, joint="curve")
            for x, y in (big[0], big[-1]):
                ld.ellipse((x - lw * k / 2, y - lw * k / 2, x + lw * k / 2, y + lw * k / 2), fill=colr + (255,))
        lay = lay.resize((W, H), Image.LANCZOS)
        im.paste(lay, (0, 0), lay)
        d = ImageDraw.Draw(im)
        if data.get("director") and len(up) > 2:  # 감독판: 벌어지는 틈을 노랗게 칠하고, 끝점이 빛나고, 끝에 '격차' 괄호
            lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
            poly = up + dn[::-1]
            mask = Image.new("L", im.size, 0)
            ImageDraw.Draw(mask).polygon(poly, fill=255)
            grad = Image.linear_gradient("L").rotate(90).resize(im.size)  # 왼쪽 0 → 오른쪽 255
            grad = grad.point(lambda v: int(v * 0.62))
            lay.paste(Image.new("RGBA", im.size, L["yellow"] + (255,)), (0, 0), Image.composite(grad, Image.new("L", im.size, 0), mask))
            im.paste(lay, (0, 0), lay)
            d = ImageDraw.Draw(im)
            d.line(up, fill=L["white"], width=lw, joint="curve")
            d.line(dn, fill=L["yellow"], width=lw, joint="curve")
            for (ex, ey), colr in ((up[-1], L["white"]), (dn[-1], L["yellow"])):
                g = Image.new("RGBA", im.size, (0, 0, 0, 0))
                ImageDraw.Draw(g).ellipse((ex - 22, ey - 22, ex + 22, ey + 22), fill=colr + (160,))
                g = g.filter(ImageFilter.GaussianBlur(10))
                im.paste(g, (0, 0), g)
                d = ImageDraw.Draw(im)
                d.ellipse((ex - 11, ey - 11, ex + 11, ey + 11), fill=colr)
            ga = _ease((p - 0.8) / 0.2)
            if ga > 0:
                bx_ = up[-1][0] + 34  # 괄호는 선 끝 바로 오른쪽, 글씨는 칠한 틈 안쪽(오른쪽 말하는 사람 창과 겹치지 않게)
                lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
                ld = ImageDraw.Draw(lay)
                ld.line((bx_, up[-1][1], bx_ + 18, up[-1][1], bx_ + 18, dn[-1][1], bx_, dn[-1][1]), fill=L["yellow"] + (int(255 * ga),), width=4)
                ld.text((up[-1][0] - 30, (up[-1][1] + dn[-1][1]) / 2), str(data.get("gap_text") or "격차"), font=_font(60, "ExtraBold"),
                        fill=(255, 255, 255, int(255 * ga)), anchor="rm", stroke_width=3, stroke_fill=(0, 0, 0, int(150 * ga)))
                im.paste(lay, (0, 0), lay)
                d = ImageDraw.Draw(im)
        f = _font(52, "ExtraBold")
        if data.get("labels", True):  # 레퍼런스: 말이 나올 때 선 끝에 이름이 서서히(up_at·down_at초, 없으면 선이 1/3쯤 그려졌을 때)
            for key, pts, colr, dy in (("up", up, L["white"], -70), ("down", dn, L["yellow"], 20)):
                at = data.get(f"{key}_at")
                a_ = _ease((t - float(at)) / 0.25) if at is not None else (1.0 if p > 0.35 else 0.0)
                if a_ > 0 and data.get(key):
                    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
                    lab = str(data[key]) + (f" {data[key + '_value']}" if data.get(key + "_value") else "")
                    ImageDraw.Draw(lay).text((pts[-1][0] - 40, pts[-1][1] + dy), lab, font=f, fill=colr + (int(255 * a_),))
                    im.paste(lay, (0, 0), lay)
    return _push(im, t, dur, 0.06, 0.35, 0.5) if data.get("director") else im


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
    dire = bool(data.get("director"))
    im = Image.new("RGBA", (900, 1040) if dire else (720, 900), (0, 0, 0, 0))
    if dire:  # 감독판: 왼쪽을 어둡게 깔아 말하는 사람과 목록을 떼어 놓고, 아이콘·글씨를 크게
        g = Image.linear_gradient("L").rotate(90).resize(im.size).point(lambda v: int((255 - v) * 0.62 * _ease(t / 0.4)))
        im.paste(Image.new("RGBA", im.size, (0, 0, 0, 255)), (0, 0), g)
    d = ImageDraw.Draw(im)
    f = _font(66 if dire else 52, "ExtraBold")
    s_ = 136 if dire else 104
    for i, it in enumerate((data.get("items") or [])[:6]):
        a = _ease((t - 0.1 - i * 0.45) / 0.35)
        if a <= 0:
            continue
        y = (60 + i * 185) if dire else (40 + i * 150)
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
            d.text((x + s_ // 2, y + s_ // 2), str(it.get("text", "?"))[:1], font=_font(64 if dire else 50, "Black"), fill=(255, 255, 255, int(255 * a)), anchor="mm")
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


def _board(t, dur, data):
    from . import board
    return board.frame_board(t, dur, data)


def _subscribe(t, dur, data):
    from . import board
    return board.frame_subscribe(t, dur, data)


FRAMES = {"bars": frame_bars, "lines": frame_lines, "counter": frame_counter, "title": frame_title,
          "list": frame_list, "dots": frame_dots, "board": _board, "subscribe": _subscribe}

from . import mg_more as _more  # noqa: E402  생활·리뷰·브이로그 그래픽(검색창·좌우 비교·꼬리표·라벨 카드·동그란 사진 창)

KINDS.update(_more.KINDS)
FRAMES.update(_more.FRAMES)


def pos(kind: str) -> tuple[int, int] | None:
    """얹는 틀의 기본 자리(화면 전체를 덮는 틀은 0,0)."""
    p = KINDS.get(kind, {}).get("pos")
    return (int(p[0]), int(p[1])) if p else None


def render(kind: str, data: dict, dur: float, out: Path, fps: int = 30, ffmpeg: str = "ffmpeg", look: dict | None = None) -> tuple[Path, str]:
    """틀 하나를 영상으로. 돌려주는 값: (파일, 'full'|'overlay'). overlay는 투명 배경 mov(png 코덱)."""
    if kind not in FRAMES:
        raise ValueError(f"모르는 모션그래픽 틀: {kind} (가능: {', '.join(FRAMES)})")
    typ = KINDS[kind]["type"]
    n = max(1, int(round(dur * fps)))
    bg = background(look=look) if typ == "full" else None
    first = _frame(kind, 0.0, dur, data, bg, look)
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
    keyf = None
    if kind == "board":
        from . import board
        keyf = board.board_key
    elif kind in _more.FRAMES:
        keyf = lambda t_, d_, x_: _more.key(kind, t_, d_, x_)  # noqa: E731
    last_key, last_bytes = None, None
    try:
        for i in range(n):
            t = i / fps
            key = keyf(t, dur, data) if keyf else None
            if key is not None and key == last_key and last_bytes is not None:
                p.stdin.write(last_bytes)  # 움직임 없는 순간: 같은 그림 그대로(다시 그리지 않아 빠름)
                continue
            im = first if i == 0 else _frame(kind, t, dur, data, bg, look)
            b = im.convert("RGB" if typ == "full" else "RGBA").tobytes()
            last_key, last_bytes = key, b
            p.stdin.write(b)
    finally:
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
    if p.returncode != 0:
        raise RuntimeError("모션그래픽을 만들지 못했어요: " + err[-200:])
    return out, typ


def _frame(kind, t, dur, data, bg, look):
    if bg is None:
        return FRAMES[kind](t, dur, data)
    if kind == "lines":
        return FRAMES[kind](t, dur, data, bg, look)
    return FRAMES[kind](t, dur, data, bg)


def still(kind: str, data: dict, dur: float, at: float | None = None, look: dict | None = None) -> Image.Image:
    """시안·비교판용 한 장(끝나기 직전 모습)."""
    t = dur * 0.85 if at is None else at
    typ = KINDS[kind]["type"]
    return _frame(kind, t, dur, data, background(look=look) if typ == "full" else None, look)
