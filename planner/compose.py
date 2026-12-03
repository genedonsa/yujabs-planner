"""완성본 합성: 잘라 붙인 영상 위에 끼워 넣기(화면 가득 B롤·작은 창), 확대(펀치 인), 효과음, 자막을 한 번에 얹는다.

끼워 넣기(inserts)는 Claude가 자막 줄 번호로 정하고(edit_video), 여기서는 완성본 시간으로 받는다.
  {"kind": "full"|"popup", "file": 경로, "at": 완성본 초, "dur": 초, "start": 원본 영상의 시작 초, "label": "출처: …"}
효과음은 저작권 걱정이 없도록 콘봇이 직접 만든다(소리 파형을 계산해서 만듦, 외부 파일 없음).
"""
from __future__ import annotations

import math
import struct
import wave

import numpy as np
from pathlib import Path

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
SR = 48000


# ---------- 효과음 (직접 합성) ----------
def _write_wav(path: Path, samples) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32000)) for s in samples))
    return path


def sfx(kind: str, folder: Path) -> Path | None:
    """whoosh: 바람 소리(걸러 낸 잡음이 커졌다 작아짐) / pop: 짧은 '뽁'(물방울처럼 내려가는 음) / hit: 낮은 '쿵' + 짧은 반짝임 /
    ding: 맑은 종소리 / boom: 영화 같은 '쾅' 뒤에 2초쯤 낮게 울리며 사라지는 소리(챕터 화면) / none·off: 소리 없음."""
    import random
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"sfx_{kind}.wav"
    if kind in (None, "", "none", "off"):
        return None
    try:  # 회원이 올린 '내 효과음: 이름'
        from . import myassets
        mine = myassets.sfx_path(kind)
        if mine:
            return mine
    except Exception:  # noqa: BLE001
        pass
    if p.exists():
        return p
    from . import sfx as LIB  # 콘봇이 직접 만드는 효과음 모음(60가지 넘음)
    if kind in LIB.CATALOG:
        return LIB.render(kind, p)
    rnd = random.Random(7)
    out = []
    if kind == "whoosh":
        n = int(SR * 0.45)
        lp = 0.0
        for i in range(n):
            x = i / n
            env = math.sin(math.pi * x) ** 2
            a = 0.02 + 0.25 * x  # 점점 밝아지는 바람
            lp += a * (rnd.uniform(-1, 1) - lp)
            out.append(lp * env * 1.6)
    elif kind == "pop":  # 레퍼런스(애드 스타일)에서 잰 모양: 500~700Hz 짧은 음, 0.1초
        n = int(SR * 0.12)
        ph = 0.0
        for i in range(n):
            t = i / SR
            ph += 2 * math.pi * (720 - 3000 * t) / SR
            out.append(math.sin(ph) * min(1.0, t / 0.004) * math.exp(-t * 34) * 0.8)
    elif kind == "boom":
        n = int(SR * 2.2)
        lp = lp2 = 0.0
        for i in range(n):
            t = i / SR
            a = 0.045 * math.exp(-t * 2.2) + 0.0015  # 처음엔 1.5kHz쯤까지, 시간이 갈수록 더 낮고 어둡게(레퍼런스의 삼각형 꼬리)
            lp += a * (rnd.uniform(-1, 1) - lp)
            lp2 += a * (lp - lp2)
            body = math.sin(2 * math.pi * (55 + 25 * math.exp(-t * 6)) * t) * math.exp(-t * 2.2) * 0.35
            out.append((lp2 * (9.0 / (a * 25 + 0.2)) + body) * min(1.0, t / 0.01) * math.exp(-t * 1.6))
    elif kind == "hit":
        n = int(SR * 0.5)
        for i in range(n):
            t = i / SR
            out.append((math.sin(2 * math.pi * (70 + 40 * math.exp(-t * 20)) * t) * math.exp(-t * 7) * 0.9
                        + rnd.uniform(-1, 1) * math.exp(-t * 60) * 0.25))
    elif kind == "ding":
        n = int(SR * 0.9)
        for i in range(n):
            t = i / SR
            out.append((math.sin(2 * math.pi * 1320 * t) + 0.5 * math.sin(2 * math.pi * 2640 * t)) * math.exp(-t * 5) * 0.35)
    else:
        return None
    return _write_wav(p, out)


# ---------- 작은 창(캡처 카드) ----------
def focus_of(im) -> float:
    """그림에서 주인공(사람·물건)이 가로 어디쯤 있는지(0~1). 윤곽선이 몰린 곳의 무게 중심 — 가운데로만 자르면 빈 벽이 남는다."""
    from PIL import ImageFilter
    g = np.asarray(im.convert("L").resize((160, 90)).filter(ImageFilter.FIND_EDGES), dtype=np.float32)
    g[:3], g[-3:], g[:, :3], g[:, -3:] = 0, 0, 0, 0
    col = g.mean(axis=0)
    col = np.clip(col - np.percentile(col, 50), 0, None)
    if col.sum() <= 0:
        return 0.5
    return float(np.clip((col * (np.arange(160) + 0.5) / 160).sum() / col.sum(), 0.1, 0.9))


def crop_aspect(im, aspect: float, focus_x: float | None = None):
    """그림을 aspect(가로/세로) 비율로 자른다. 가로가 남으면 focus_x(없으면 자동) 쪽으로, 세로가 남으면 위쪽 기준."""
    if not aspect or aspect <= 0:
        return im
    if im.width / im.height > aspect:  # 가로가 넓다 → 좌우를 잘라 냄
        cw = max(1, int(round(im.height * aspect)))
        fx = focus_of(im) if focus_x is None else float(focus_x)
        x0 = int(min(max(fx * im.width - cw / 2, 0), im.width - cw))
        return im.crop((x0, 0, x0 + cw, im.height))
    ch = max(1, int(round(im.width / aspect)))
    y0 = int(min(max((im.height - ch) * 0.3, 0), im.height - ch))
    return im.crop((0, y0, im.width, y0 + ch))


def card(src: Path, out: Path, width: int = 760, border: int = 6, radius: int = 14, frame: str = "white",
         aspect: float | None = None, focus_x: float | None = None, shadow: bool = True, phone_aspect: float = 2.05) -> Path:
    """캡처 그림을 흰 테두리·둥근 모서리·그림자가 있는 카드로 (유튜브 화면 캡처를 띄우는 방식).
    width·border·radius는 완성 화면(1920×1080)에서의 픽셀 그대로 — 레퍼런스에서 잰 값을 넣는다.
    aspect: 카드 안 그림의 가로/세로 비율(레퍼런스가 세로 3:4면 0.75). 자료 비율이 다르면 주인공 쪽으로 잘라 맞춘다.
    frame 'phone': 휴대폰 화면처럼 검은 테두리·크게 둥근 모서리(세로 영상·쇼츠 보여 줄 때), 'none': 테두리 없이 둥근 모서리만."""
    from PIL import Image, ImageDraw, ImageFilter
    if frame == "phone":
        border, radius = max(border, int(width * 0.035)), max(radius, int(width * 0.16))
        aspect = aspect or (width - 2 * border) / (width * phone_aspect - 2 * border)  # 바깥 비율(세로/가로)을 레퍼런스에서 잰 값으로
    elif frame == "none":
        border = 0
    im = Image.open(src).convert("RGB")
    if aspect:
        im = crop_aspect(im, aspect, focus_x)
    iw = max(1, width - border * 2)  # width는 테두리 포함 바깥 폭
    h = int(im.height * iw / im.width)
    im = im.resize((iw, h), Image.LANCZOS)
    W, H = iw + border * 2, h + border * 2
    pad = 30
    canvas = Image.new("RGBA", (W + pad * 2, H + pad * 2), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 8, pad + W, pad + H + 8), radius, fill=(0, 0, 0, 150))
        canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(12)))
    body = Image.new("RGBA", (W, H), (16, 16, 18, 255) if frame == "phone" else (255, 255, 255, 255))
    if frame == "phone":  # 화면 안쪽 모서리도 둥글게 + 가장자리 금속 테
        im_mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(im_mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), max(4, radius - border), fill=255)
        body.paste(im, (border, border), im_mask)
        ImageDraw.Draw(body).rounded_rectangle((0, 0, W - 1, H - 1), radius, outline=(120, 120, 126, 255), width=max(2, border // 4))
        cw_ = int(W * 0.3)  # 다이내믹 아일랜드
        ImageDraw.Draw(body).rounded_rectangle(((W - cw_) // 2, border + int(W * 0.035), (W + cw_) // 2, border + int(W * 0.035) + int(W * 0.085)),
                                               int(W * 0.045), fill=(6, 6, 6, 255))
    else:
        body.paste(im, (border, border))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius, fill=255)
    canvas.paste(body, (pad, pad), mask)
    canvas.save(out)
    return out


def grid_frame(src: Path, t: float, out: Path, ffmpeg: str = "ffmpeg", zoom=None) -> Path:
    """영상의 t초 장면을 1920×1080으로 꺼내 좌표 눈금(100px 굵게·50px 가늘게, 숫자)을 얹는다.
    zoom [x,y,w,h]면 그 부분만 잘라 크게(눈금 숫자는 원래 좌표 그대로) — 테두리 두께·모서리 같은 작은 값을 잴 때."""
    import subprocess
    import tempfile
    from PIL import Image, ImageDraw, ImageFont
    if Path(src).suffix.lower() in IMG_EXT:  # 시안 사진도 같은 눈금으로 잰다
        im = Image.open(src).convert("RGB").resize((1920, 1080))
    else:
        tmp = Path(tempfile.mkdtemp(prefix="cornbot-grid-")) / "f.png"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=1920:1080", str(tmp)], check=True)
        if not tmp.exists():  # 영상 길이보다 뒤 시간을 주면 장면이 없다
            raise RuntimeError(f"{t:.1f}초에는 장면이 없어요(영상보다 뒤예요). 영상 길이 안의 시간을 주세요.")
        im = Image.open(tmp).convert("RGB")
    x0, y0, w, h = 0, 0, 1920, 1080
    if isinstance(zoom, (list, tuple)) and len(zoom) == 4:
        x0, y0, w, h = [int(v) for v in zoom]
        im = im.crop((x0, y0, x0 + w, y0 + h))
    k = 1920 / max(w, 1) if w < 1920 else 1.0
    im = im.resize((int(im.width * k), int(im.height * k)), Image.NEAREST if k > 2 else Image.LANCZOS)
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    try:
        fnt = ImageFont.truetype(str(Path(__file__).resolve().parents[1] / "ui" / "fonts" / "Pretendard-Bold.otf"), 18)
    except OSError:
        fnt = ImageFont.load_default()
    step = 10 if w <= 300 else 50
    for gx in range((x0 // step) * step, x0 + w + 1, step):
        if gx < x0:
            continue
        big = gx % (step * 2) == 0
        X = (gx - x0) * k
        d.line((X, 0, X, im.height), fill=(0, 255, 255, 170 if big else 70), width=2 if big else 1)
        if big:
            d.text((X + 3, 3), str(gx), font=fnt, fill=(255, 255, 0, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    for gy in range((y0 // step) * step, y0 + h + 1, step):
        if gy < y0:
            continue
        big = gy % (step * 2) == 0
        Y = (gy - y0) * k
        d.line((0, Y, im.width, Y), fill=(0, 255, 255, 170 if big else 70), width=2 if big else 1)
        if big:
            d.text((3, Y + 3), str(gy), font=fnt, fill=(255, 255, 0, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB").save(out, quality=88)
    return out


def contact_sheet(src: Path, out: Path, every: float = 5.0, start: float = 0.0, cols: int = 6, max_tiles: int = 48,
                  ffmpeg: str = "ffmpeg", tile_w: int = 320, end: float | None = None) -> Path:
    """자료 영상을 every초마다 한 장씩, 시간을 적어 한 장의 사진으로 (Claude가 보고 끼워 넣을 시작 초를 고르게)."""
    import subprocess
    import tempfile
    from PIL import Image, ImageDraw
    tmp = Path(tempfile.mkdtemp(prefix="cornbot-sheet-"))
    ims = []
    t = start
    while len(ims) < max_tiles and (end is None or t <= end + 1e-6):
        f = tmp / f"{len(ims)}.png"
        r = subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1", "-vf", f"scale={tile_w}:-2", str(f)],
                           capture_output=True)
        if r.returncode != 0 or not f.exists():
            break
        ims.append((t, Image.open(f).convert("RGB")))
        t += every
    if not ims:
        raise RuntimeError("자료 영상에서 장면을 꺼내지 못했어요.")
    w, h = ims[0][1].size
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (w * cols, h * rows), (20, 20, 20))
    dr = ImageDraw.Draw(sheet)
    for i, (tt, im) in enumerate(ims):
        x, y = (i % cols) * w, (i // cols) * h
        sheet.paste(im.resize((w, h)), (x, y))
        lab = f"{int(tt // 60)}:{tt % 60:05.2f}" if every < 1 else f"{int(tt // 60)}:{int(tt % 60):02d} ({tt:.0f}s)"
        dr.rectangle((x, y, x + 120, y + 22), fill=(0, 0, 0))
        dr.text((x + 6, y + 4), lab, fill=(255, 210, 0))
    sheet.save(out, quality=85)
    return out


# ---------- 챕터: 위쪽 탭 · 검은 제목 화면 ----------
def _font(fonts: Path | None, names: list[str], size: int):
    from PIL import ImageFont
    for nm in names:
        for d in [fonts, Path(__file__).resolve().parent.parent / "ui" / "fonts"]:
            if d and (Path(d) / nm).exists():
                return ImageFont.truetype(str(Path(d) / nm), size)
    return ImageFont.load_default()


def tabs_png(names: list[str], active: int, out: Path, fonts: Path | None = None, cfg: dict | None = None) -> Path:
    """왼쪽 위 챕터 탭(번호 + 이름 알약). 지금 챕터는 노란 글씨, 지난 챕터는 흰 글씨, 아직 안 나온 챕터는 이름을 흐리게."""
    from PIL import Image, ImageDraw, ImageFilter
    cfg = cfg or {}
    size, h, padx, gap, rad = int(cfg.get("size", 30)), int(cfg.get("h", 56)), 26, 14, int(cfg.get("radius", 12))
    f = _font(fonts, ["Pretendard-Bold.otf", "Pretendard-ExtraBold.otf"], size)
    on, past, fut = (cfg.get("active_color") or "#F5B82E"), "#FFFFFF", "#9A9A9A"
    bg = tuple(int((cfg.get("bg") or "#222222").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) + (int(255 * float(cfg.get("bg_opacity", 0.9))),)
    widths = []
    for i, nm in enumerate(names):
        widths.append(int(f.getlength(f"{i + 1}  {nm}")) + padx * 2)
    W = sum(widths) + gap * len(names) + 20
    im = Image.new("RGBA", (W, h + 16), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    x = 0
    for w in widths:
        ImageDraw.Draw(sh).rounded_rectangle((x, 4, x + w, h + 4), rad, fill=(0, 0, 0, 90))
        x += w + gap
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(4)))
    dr = ImageDraw.Draw(im)
    x = 0
    for i, (nm, w) in enumerate(zip(names, widths)):
        dr.rounded_rectangle((x, 0, x + w, h), rad, fill=bg)
        col = on if i == active else (past if i < active else fut)
        num = f"{i + 1}  "
        ty = h // 2
        dr.text((x + padx, ty), num, font=f, fill=col, anchor="lm")
        nx = x + padx + int(f.getlength(num))
        if i > active and cfg.get("hide_future", True):  # 아직 안 나온 챕터 이름은 흐리게(궁금하게)
            lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(lay).text((nx, ty), nm, font=f, fill=fut, anchor="lm")
            im = Image.alpha_composite(im, lay.filter(ImageFilter.GaussianBlur(7)))
            dr = ImageDraw.Draw(im)
        else:
            dr.text((nx, ty), nm, font=f, fill=col, anchor="lm")
        x += w + gap
    im.save(out)
    return out


def title_png(n: int, name: str, out: Path, fonts: Path | None = None, cfg: dict | None = None, W: int = 1920, H: int = 1080) -> Path:
    """검은 화면 가운데 작은 'CHAPTER n' + 큰 제목(은은한 빛)."""
    from PIL import Image, ImageDraw, ImageFilter
    cfg = cfg or {}
    im = Image.new("RGBA", (W, H), (11, 11, 11, 255))
    lab_f = _font(fonts, ["Pretendard-Bold.otf"], int(cfg.get("label_size", 18)))
    ttl_f = _font(fonts, ["Pretendard-ExtraBold.otf", "Pretendard-Black.otf"], int(cfg.get("title_size", 76)))
    lab = " ".join(f"CHAPTER {n}")  # 글자 사이를 띄운 작은 라벨
    cy = int(cfg.get("y", H // 2))
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).text((W // 2, cy + 18), name, font=ttl_f, fill=(255, 255, 255, 150), anchor="mm")
    im = Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(14)))
    dr = ImageDraw.Draw(im)
    dr.text((W // 2, cy - 52), lab, font=lab_f, fill=(150, 150, 150, 255), anchor="mm")
    dr.text((W // 2, cy + 18), name, font=ttl_f, fill=(255, 255, 255, 255), anchor="mm")
    im.convert("RGB").save(out)
    return out


def gradient(out: Path, strength: float = 0.55, W: int = 1920, H: int = 1080) -> Path:
    """아래쪽이 어두워지는 그라데이션(위 55%는 투명)."""
    from PIL import Image
    import numpy as np
    y = np.linspace(0, 1, H)
    a = np.clip((y - 0.45) / 0.55, 0, 1) ** 1.4 * 255 * strength
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., 3] = a[:, None].astype(np.uint8)
    Image.fromarray(arr, "RGBA").save(out)
    return out


def phone_bezel(width: int, out: Path, aspect: float = 2.05) -> tuple[Path, tuple[int, int, int, int]]:
    """휴대폰 테두리(가운데 화면 자리는 투명) + 그림자. aspect = 바깥 세로/가로(레퍼런스에서 잰 값). 돌려주는 값: (그림, 화면 자리 x,y,w,h)."""
    from PIL import Image, ImageDraw, ImageFilter
    h = int(width * aspect)
    pad = 30
    bz = max(6, int(width * 0.035))
    im = Image.new("RGBA", (width + pad * 2, h + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 10, pad + width, pad + h + 10), int(width * 0.17), fill=(0, 0, 0, 150))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((pad, pad, pad + width, pad + h), int(width * 0.17), fill=(20, 20, 22, 255),
                        outline=(120, 120, 126, 255), width=max(2, bz // 4))  # 가장자리 금속 테
    scr = (pad + bz, pad + bz, width - bz * 2, h - bz * 2)
    hole = Image.new("L", im.size, 255)
    ImageDraw.Draw(hole).rounded_rectangle((scr[0], scr[1], scr[0] + scr[2], scr[1] + scr[3]), int(width * 0.13), fill=0)
    im.putalpha(Image.fromarray(np.minimum(np.array(im.getchannel("A")), np.array(hole))))
    # 카메라 구멍(다이내믹 아일랜드)
    di = Image.new("RGBA", im.size, (0, 0, 0, 0))
    cw = int(width * 0.28)
    ImageDraw.Draw(di).rounded_rectangle((pad + (width - cw) // 2, scr[1] + int(width * 0.04), pad + (width + cw) // 2,
                                          scr[1] + int(width * 0.04) + int(width * 0.08)), int(width * 0.04), fill=(8, 8, 8, 255))
    im = Image.alpha_composite(im, di)
    im.save(out)
    return out, scr


def rounded_mask(w: int, h: int, r: int, out: Path) -> Path:
    from PIL import Image, ImageDraw
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    m.save(out)
    return out


def plate(w: int, h: int, r: int, border: int, out: Path, color=(255, 255, 255, 235)) -> Path:
    """말하는 사람 작은 창(PiP) 뒤 흰 테두리 판 + 그림자."""
    from PIL import Image, ImageDraw, ImageFilter
    pad = 24
    im = Image.new("RGBA", (w + 2 * border + 2 * pad, h + 2 * border + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 6, pad + w + 2 * border, pad + h + 2 * border + 6), r + border, fill=(0, 0, 0, 120))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(im).rounded_rectangle((pad, pad, pad + w + 2 * border, pad + h + 2 * border), r + border, fill=color)
    im.save(out)
    return out


def subject_x(path: Path, ff: str | None = None) -> float:
    """말하는 사람이 화면 가로 어디쯤 있는지(0~1). 여러 장면에서 움직임(손짓·몸)이 많은 세로줄의 무게 중심.
    작은 창(PiP)을 사람 쪽으로 자르는 데 쓴다 — 가운데로 자르면 얼굴 없는 촬영·한쪽에 앉은 촬영에서 빈 벽만 나온다(실사용 점검에서 발견)."""
    import subprocess
    import numpy as np
    if ff is None:
        from .video import ffmpeg as _f
        ff = _f()
    w, h = 160, 90
    r = subprocess.run([ff, "-v", "error", "-skip_frame", "nokey", "-i", str(path), "-vf", f"fps=1/15,scale={w}:{h},format=gray", "-frames:v", "24",
                        "-f", "rawvideo", "-"], capture_output=True)
    n = len(r.stdout) // (w * h)
    if n < 3:
        return 0.5
    fr = np.frombuffer(r.stdout[:n * w * h], np.uint8).reshape(n, h, w).astype(np.float32)
    col = fr.std(axis=0).mean(axis=0)  # 세로줄마다 시간에 따른 변화
    col = np.clip(col - np.percentile(col, 40), 0, None)
    if col.sum() <= 0:
        return 0.5
    return float(np.clip((col * (np.arange(w) + 0.5) / w).sum() / col.sum(), 0.12, 0.88))


def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _img(path: Path, dur: float, fps: int) -> str:
    """그림 한 장을 dur초 동안 보이는 영상 줄기로. -i 입력으로 넣으면 ffmpeg가 처음부터 미리 다 읽어 메모리가 터진다
    (13분 영상에서 3초 만에 3.7GB — 실사용 점검에서 발견). movie 필터는 필요할 때만 읽는다."""
    return (f"movie='{_esc(path)}',loop=loop=-1:size=1:start=0,"
            f"trim=end_frame={max(1, int(round(dur * fps)))},setpts=N/{fps}/TB")


def _vid(path: Path, start: float, dur: float) -> str:
    """자료 영상의 start초부터 dur초(필요할 때만 읽음)."""
    return (f"movie='{_esc(path)}':seek_point={max(0.0, start - 1):.3f},"
            f"trim=start={start:.3f}:end={start + dur:.3f},setpts=PTS-STARTPTS")


def _esc(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


# 감독판(더 개선된 방식)의 자리·크기. 레퍼런스 방식보다 자료를 크게, 뒤는 어둡고 흐리게, 톡 튀어나오며 등장.
DIRECTOR = {"card_h": 0.78, "card_cx": 0.29, "card_cy": 0.47, "card_tilt": -2.0,
            "phone_scale": 0.235, "phone_cx": 0.26, "phone_cy": 0.5, "phone_tilt": -3.0, "dim": 0.5, "blur": 10}


BUBBLE = {"w": 300, "h": 300, "x": 1556, "y": 64, "radius": 150, "border": 5}  # 감독판 화면 가득 자료 위 말하는 사람 동그란 창


def is_plus(it: dict, look: dict | None) -> bool:
    v = it.get("variant")
    if v:
        return v == "plus"
    return bool(((look or {}).get("plus") or {}).get("inserts"))


def zoom_plan(look: dict | None, punches: list, emph: list) -> list[tuple]:
    """화면 확대 계획. 레퍼런스(애드 스타일)에서 잰 규칙:
    - 강조 줄('push'): 줄이 시작되면 1.0에서 천천히 계속 당겨(초당 약 0.06) 최대 1.2, 줄이 끝나면 바로 1.0으로(컷). 효과음 없음.
    - 영상 첫 장면('open'): 1.2에서 시작해 약 2초 동안 1.0으로 부드럽게 빠짐.
    - 순간 확대('punch'): 지루함을 덜려고 말하는 장면에서 0.12초 만에 당겼다가 구간 끝에 원래대로(효과음은 sfx.zoom).
    돌려주는 값: [(시작, 끝, 종류, 값…)]"""
    lk = look or {}
    z = lk.get("zoom") if isinstance(lk.get("zoom"), dict) else {}
    out = []
    o = z.get("open")
    if isinstance(o, dict) and float(o.get("from") or 1) > 1:
        out.append((0.0, float(o.get("sec") or 2.0), "open", float(o["from"])))
    emo = lk.get("emphasis") or {}
    if emph and emo.get("zoom"):
        mode = str(z.get("emphasis") or "push")
        for a, b in emph:
            if mode == "push":
                out.append((a, b, "push", float(z.get("push_to") or 1.2), float(z.get("push_rate") or 0.06)))
            else:
                out.append((a, b, "punch", float(z.get("emph_scale") or z.get("scale") or 1.1),
                            float(z["emph_ease"]) if z.get("emph_ease") is not None else float(z.get("ease") or 0.12)))
    br = z.get("breath")
    if br and lk.get("_lines"):
        # 말하는 장면 사이사이 확대. 두 가지:
        # - per_min(레퍼런스에서 잰 빈도, 대표 편집본 강조 줄 밖에서 분당 약 1.6번): 직전 확대에서 60/per_min초 지나면 그 줄에서
        #   hold초(2.5) 동안 scale배로 컷 확대
        # - every(개선 방식 기본): 다른 확대가 없는 긴 말하기에서 몇 줄마다 살짝(1.07) 당겼다 놓기
        busy = [(a - 1, b + 1) for a, b in emph or []] + [(a - 1, b + 1) for a, b in punches or []]
        busy += [(float(x["at"]) - 1, float(x["at"]) + float(x["dur"]) + 1) for x in lk.get("_inserts") or []]
        cfg = br if isinstance(br, dict) else {}
        sc = float(cfg.get("scale", 1.07))
        if cfg.get("per_min"):
            gap, hold = 60.0 / max(0.1, float(cfg["per_min"])), float(cfg.get("hold", 2.5))
            last = -1e9
            for a, b in emph or []:
                last = max(last, b) if a < 5 else last
            for a, b in lk["_lines"]:
                if a < 5 or any(x < a + hold and a < y for x, y in busy):
                    if any(x <= a <= y for x, y in [(e0, e1) for e0, e1 in emph or []]):
                        last = a  # 강조 줄 확대도 '확대'로 센다
                    continue
                if a - last >= gap:
                    out.append((a, a + hold, "cut", sc, 0.001))
                    last = a
        else:
            every = int(cfg.get("every", 3)) if cfg else 3
            run = 0
            for a, b in lk["_lines"]:
                if any(x < b and a < y for x, y in busy) or a < 3:
                    run = 0
                    continue
                run += 1
                if run % (every + 1) == every:
                    out.append((a, b, "cut", sc, 0.001))
    em_starts = [a for a, _ in emph or []] if emo.get("zoom") else []  # 강조 줄 확대가 이미 있으면 같은 자리 순간 확대는 빼기
    for a, b in punches or []:
        if not any(abs(a - e) < 0.3 for e in em_starts):
            out.append((a, b, "punch", float(z.get("scale") or 1.1), float(z.get("ease") or 0.12)))
    return out


def zoom_at(plan: list, t: float) -> float:
    for a, b, kind, *v in plan:
        if not (a <= t < b):
            continue
        if kind == "push":
            return 1 + min(v[0] - 1, v[1] * (t - a))
        if kind in ("punch", "cut"):
            return 1 + (v[0] - 1) * min(1.0, (t - a) / max(v[1], 1e-3))
        if kind == "open":
            return 1 + (v[0] - 1) * (1 - (t - a) / (b - a)) ** 2
    return 1.0


def zoom_expr(plan: list) -> str:
    terms = []
    for a, b, kind, *v in plan:
        win = f"between(t,{a:.3f},{b - 0.001:.3f})"
        if kind == "push":
            terms.append(f"{win}*min({v[0] - 1:.4f},{v[1]:.4f}*(t-{a:.3f}))")
        elif kind in ("punch", "cut"):
            terms.append(f"{win}*{v[0] - 1:.4f}*min(1,(t-{a:.3f})/{max(v[1], 1e-3):.3f})")
        elif kind == "open":
            terms.append(f"{win}*{v[0] - 1:.4f}*pow(1-(t-{a:.3f})/{b - a:.3f},2)")
    return "1+" + "+".join(terms) if terms else "1"


def bgm_parts(cfg: dict | None, total: float) -> list[tuple[str, str, float, float, float]]:
    """배경음악을 놓을 자리: [(이름, 자리, 시작초, 길이초, 크기dB)]. 자리는 intro·outro·under(영상 전체 밑).
    크기는 목소리 기준. 말소리가 나오면 덕킹으로 더 작아진다."""
    if not isinstance(cfg, dict) or total <= 0:
        return []
    out = []
    under = cfg.get("under")
    if under and under != "none":
        out.append((str(under), "under", 0.0, total, float(cfg.get("under_db", -24))))
    g = float(cfg.get("gain_db", -12))
    isec, osec = float(cfg.get("intro_sec", 8)), float(cfg.get("outro_sec", 10))
    if cfg.get("intro") and cfg["intro"] != "none" and not under:
        out.append((str(cfg["intro"]), "intro", 0.0, min(isec, total), g))
    if cfg.get("outro") and cfg["outro"] != "none" and not under:
        a = max(0.0, total - osec)
        if out and out[-1][1] == "intro" and a < out[-1][3]:  # 아주 짧은 영상: 인트로와 겹치지 않게
            a = out[-1][3]
        if total - a > 1.5:
            out.append((str(cfg["outro"]), "outro", a, total - a, g))
    return out


def bgm_chains(cfg: dict | None, work: Path, total: float, inputs: list, chains: list, n: int) -> list[str]:
    """배경음악 입력과 필터(이어 돌리기 → 자르기 → 들어오고 나가기 → 목소리 밑으로 덕킹)를 붙이고 섞을 이름표를 돌려준다.
    [voice]는 덕킹 신호로 쓰려고 나눠 둔다(asplit)."""
    parts = bgm_parts(cfg, total)
    if not parts:
        return []
    from . import bgm as B
    duck = (cfg or {}).get("duck", True) is not False
    if duck:
        chains.append(f"[voice]asplit={len(parts) + 1}[voice]" + "".join(f"[sc{i}]" for i in range(len(parts))))
    tags = []
    for i, (name, where, a, d, g) in enumerate(parts):
        try:
            wav = B.cached(name, work)
        except Exception:  # noqa: BLE001
            if duck:
                chains.append(f"[sc{i}]anullsink")
            continue
        inputs.extend(["-stream_loop", "-1", "-i", str(wav)])
        fi = 1.0 if where != "intro" else 0.05
        fo = 2.5 if where != "under" else 3.0
        ms = int(round(a * 1000))
        c = (f"[{n + len(tags)}:a]aresample=48000,atrim=0:{d:.3f},asetpts=PTS-STARTPTS,volume={g}dB,"
             f"afade=t=in:st=0:d={fi},afade=t=out:st={max(0.0, d - fo):.3f}:d={fo},adelay={ms}|{ms}")
        if duck:
            # 말소리가 나오면 배경음악을 약 8~10dB 낮춘다(말이 끝나면 0.5초에 걸쳐 돌아옴)
            chains.append(f"{c}[bg{i}]")
            ratio = 3 if where == "under" else 6  # 영상 전체 밑에 깔 때는 살짝만, 인트로·아웃트로는 말이 나오면 확
            chains.append(f"[bg{i}][sc{i}]sidechaincompress=threshold=0.03:ratio={ratio}:attack=15:release=500:makeup=1[bgd{i}]")
            tags.append(f"[bgd{i}]")
        else:
            chains.append(f"{c}[bgd{i}]")
            tags.append(f"[bgd{i}]")
    return tags


def _has_audio(f) -> bool:
    import subprocess
    try:
        from .video import ffmpeg
        r = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(f)], capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace")  # 윈도우: 한글 경로가 든 ffmpeg 출력을 cp949로 읽다 실패하던 것
        return "Audio:" in (r.stderr or "")
    except Exception:  # noqa: BLE001
        return False


def build(cut: Path, ass: Path, fonts: Path, final: Path, work: Path, look: dict | None, inserts: list[dict],
          zooms: list[tuple[float, float]], loudness: float, grade: str, run, fps: int = 30,
          chapters: list[tuple[float, str]] | None = None, total: float = 0.0,
          emph: list[tuple[float, float]] | None = None) -> None:
    """한 번의 ffmpeg로: 확대 → 색감 → 챕터 탭 → 끼워 넣기(+말하는 사람 작은 창) → 작은 창 → 챕터 제목 화면 → 자막 → 음량·효과음."""
    look = look or {}
    W, H = 1920, 1080
    inputs = ["-i", str(cut)]
    chains, n = [], 1
    v = "[0:v]"
    zplan = zoom_plan({**look, "_inserts": inserts}, zooms, emph or [])
    if zplan:  # 확대: 강조 줄은 천천히 당기기, 첫 장면은 빠지기, 순간 확대 (가운데 기준, 프레임마다 계산)
        Z = zoom_expr(zplan)
        cx, cy = 0.5, 0.5
        anc = (look.get("zoom") or {}).get("anchor")
        if isinstance(anc, (list, tuple)) and len(anc) == 2:  # 레퍼런스에서 잰 확대 기준점(대표 편집본: 왼쪽 위 [0,0])
            cx, cy = min(1.0, max(0.0, float(anc[0]))), min(1.0, max(0.0, float(anc[1])))
        if (look.get("zoom") or {}).get("face"):  # 개선 방식: 가운데가 아니라 말하는 사람 쪽으로 당기기
            cx, cy = subject_x(cut), 0.42
        chains.append(f"{v}scale=w='trunc({W}*({Z})/2)*2':h='trunc({H}*({Z})/2)*2':eval=frame,"
                      f"crop={W}:{H}:'(iw-ow)*{cx:.3f}':'(ih-oh)*{cy:.3f}'[z]")
        v = "[z]"
    if grade:
        chains.append(f"{v}{grade.rstrip(',')}[g]")
        v = "[g]"
    ch = look.get("chapter") or {}
    mode = ch.get("mode", "card") if ch.get("enabled", True) else "off"
    chapters = [c for c in (chapters or []) if c[1]]
    end_all = (total or (chapters[-1][0] + 60 if chapters else 0)) + 1
    tdur = float(ch.get("title_sec", 2.4))
    if chapters and mode in ("tabs", "tabs+title"):  # 왼쪽 위 챕터 탭: 챕터가 바뀔 때마다 그림을 바꿔 끼움
        names = [c[1] for c in chapters]
        for i, (a, _) in enumerate(chapters):
            b = chapters[i + 1][0] if i + 1 < len(chapters) else end_all
            png = tabs_png(names, i, work / f"tabs_{i}.png", fonts, ch.get("tabs"))
            tx, ty = int((ch.get("tabs") or {}).get("x", 56)), int((ch.get("tabs") or {}).get("y", 40))
            chains.append(f"{_img(png, b - a + 0.5, fps)},format=rgba,setpts=PTS+{a:.3f}/TB[tb{i}]")
            chains.append(f"{v}[tb{i}]overlay=x={tx}:y={ty}:enable='between(t,{a:.2f},{b:.2f})':eof_action=pass[tv{i}]")
            v = f"[tv{i}]"
    emo = look.get("emphasis") or {}
    if emph and emo.get("darken"):  # 강조 줄 동안 화면 아래쪽을 어둡게(글씨가 잘 보이게)
        gp = gradient(work / "emph_grad.png", float(emo.get("darken", 0.55)))
        for j, (ea, eb) in enumerate(emph):  # 강조 줄마다 그 동안만(영상 전체에 깔면 느려진다)
            chains.append(f"{_img(gp, eb - ea, fps)},format=rgba,fade=t=in:st=0:d=0.2:alpha=1,setpts=PTS+{ea:.3f}/TB[eg{j}]")
            chains.append(f"{v}[eg{j}]overlay=x=0:y=0:enable='between(t,{ea:.2f},{eb:.2f})':eof_action=pass[ev{j}]")
            v = f"[ev{j}]"
    pip_cfg = (look.get("broll") or {}).get("pip") if isinstance(look.get("broll"), dict) else None
    pip_cfg = dict(pip_cfg) if isinstance(pip_cfg, dict) else {}
    for k, it in enumerate(inserts):
        f = Path(it["file"])
        a, d = float(it["at"]), float(it["dur"])
        if it.get("kind") == "overlay":  # 투명 배경 모션그래픽(목록·점 판)을 말하는 화면 위에
            ox, oy = it.get("x", 48), it.get("y", 120)
            chains.append(f"{_vid(f, 0, d)},format=rgba,setpts=PTS+{a:.3f}/TB[mg{k}]")
            chains.append(f"{v}[mg{k}]overlay=x={ox}:y={oy}:enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        elif it.get("kind") == "popup" and f.suffix.lower() not in IMG_EXT and str(it.get("frame") or "") == "phone":
            # 휴대폰 목업 안에서 세로 영상이 실제로 재생된다(레퍼런스 방식). 살짝 기울임.
            pop = look.get("broll", {}).get("popup", {}) if isinstance(look.get("broll"), dict) else {}
            plus = is_plus(it, look)
            pw = int(W * (DIRECTOR["phone_scale"] if plus else float(it.get("scale") or pop.get("phone_scale", 0.2))))
            pa = float(pop.get("phone_aspect", 2.05))
            bez, (sx, sy, sw, sh) = phone_bezel(pw, work / f"phone_{pw}_{pa}.png", pa)
            smask = rounded_mask(sw, sh, max(8, int(sw * 0.11)), work / f"phonescr_{sw}x{sh}.png")
            ang = DIRECTOR["phone_tilt"] if plus else float(it.get("tilt", pop.get("phone_tilt", -4)))
            x = it.get("x", pop.get("phone_x", 70))
            y = it.get("y", pop.get("phone_y", 110))
            if plus:  # 감독판: 휴대폰을 크게(화면 높이 약 85%), 왼쪽 1/4 자리에, 뒤는 어둡고 흐리게, 살짝 떠 있게
                x = f"{W * DIRECTOR['phone_cx']:.0f}-w/2"
                y = f"{H * DIRECTOR['phone_cy']:.0f}-h/2+6*sin(2*PI*(t-{a:.2f})/3)"
                chains.append(f"{v}boxblur={DIRECTOR['blur']}:2:enable='between(t,{a:.2f},{a + d:.2f})',"
                              f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{DIRECTOR['dim']}:t=fill:enable='between(t,{a:.2f},{a + d:.2f})'[pd{k}]")
                v = f"[pd{k}]"
            # 가로 자료면 가운데가 아니라 사람·움직임이 있는 쪽을 세로로 잘라 낸다(가운데 자르기는 노트북 화면 조각만 남았다)
            fx = float(it["focus_x"]) if it.get("focus_x") is not None else subject_x(f)
            chains.append(f"{_vid(f, float(it.get('start') or 0), d)},crop='min(iw,ih*{sw}/{sh})':ih:'(iw-ow)*{fx:.3f}':0,"
                          f"scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
                          f"fps={fps},format=rgba[pv{k}]")
            chains.append(f"{_img(smask, d + 0.5, fps)},format=gray[pm{k}]")
            chains.append(f"[pv{k}][pm{k}]alphamerge[ps{k}]")
            chains.append(f"{_img(bez, d + 0.5, fps)},format=rgba[pb{k}]")
            chains.append(f"[pb{k}][ps{k}]overlay=x={sx}:y={sy}:shortest=1,rotate={ang}*PI/180:c=none:ow=rotw(iw):oh=roth(ih),"
                          f"fade=t=in:st=0:d=0.2:alpha=1,setpts=PTS-STARTPTS+{a:.3f}/TB[ph{k}]")
            chains.append(f"{v}[ph{k}]overlay=x='{x}':y='{y}':enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        elif it.get("kind") == "popup":
            png = work / f"card_{k}.png"
            src = f
            if f.suffix.lower() not in IMG_EXT:  # 영상이면 첫 장면 한 장으로 카드
                src = work / f"card_src_{k}.png"
                run(["-y", "-ss", str(float(it.get("start") or 0)), "-i", str(f), "-frames:v", "1", str(src)])
            pop = look.get("broll", {}).get("popup", {}) if isinstance(look.get("broll"), dict) else {}
            plus = is_plus(it, look)
            asp = _f(it.get("aspect", pop.get("aspect")))
            cw = int(W * float(it.get("scale") or pop.get("scale", 0.4)))
            if plus:  # 감독판: 카드 높이를 화면의 78%로(비율 유지), 왼쪽 1/3 자리
                cw = int(H * DIRECTOR["card_h"] * (asp or 0.75)) if (asp or 0) < 1.2 else int(W * 0.5)
            card(src, png, width=cw, border=int(pop.get("border", 6) * (1.4 if plus else 1)),
                 radius=int(pop.get("radius", 14)), frame=str(it.get("frame") or pop.get("frame") or "white"),
                 aspect=asp, focus_x=_f(it.get("focus_x")), shadow=pop.get("shadow", True))
            if plus and DIRECTOR["card_tilt"]:
                from PIL import Image as _I
                _I.open(png).rotate(-DIRECTOR["card_tilt"], resample=_I.BICUBIC, expand=True).save(png)
            x = it.get("x", pop.get("x", "(W-w)/2"))
            y = it.get("y", pop.get("y", "(H-h)/2-60"))
            if plus:
                chains.append(f"{v}boxblur={DIRECTOR['blur']}:2:enable='between(t,{a:.2f},{a + d:.2f})',"
                              f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{DIRECTOR['dim']}:t=fill:enable='between(t,{a:.2f},{a + d:.2f})'[d{k}]")
                # 톡 튀어나오며 등장: 0.25초 동안 0.86배 → 1배
                chains.append(f"{_img(png, d + 0.5, fps)},format=rgba,fade=t=in:st=0:d=0.2:alpha=1,"
                              f"scale=w='trunc(iw*(0.86+0.14*min(1,t/0.25))/2)*2':h=-2:eval=frame,setpts=PTS+{a:.3f}/TB[c{k}]")
                x, y = f"{W * DIRECTOR['card_cx']:.0f}-w/2", f"{H * DIRECTOR['card_cy']:.0f}-h/2"
            else:
                # 뒤를 살짝 어둡게 + 카드가 살짝 커지며 등장
                if pop.get("dim", True):  # 뒤를 살짝 어둡게 (스타일에 따라 끔)
                    chains.append(f"{v}drawbox=x=0:y=0:w=iw:h=ih:color=black@0.35:t=fill:enable='between(t,{a:.2f},{a + d:.2f})'[d{k}]")
                else:
                    chains.append(f"{v}null[d{k}]")
                chains.append(f"{_img(png, d + 0.5, fps)},format=rgba,fade=t=in:st=0:d=0.18:alpha=1,setpts=PTS+{a:.3f}/TB[c{k}]")
            chains.append(f"[d{k}][c{k}]overlay=x='{x}':y='{y}':enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        else:
            if f.suffix.lower() in IMG_EXT:
                src = _img(f, d, fps)
            else:
                src = _vid(f, float(it.get("start") or 0), d)
            cr = it.get("crop")  # 화면 녹화의 플레이어 막대·여백 잘라 내기 [x, y, w, h] (원본 픽셀)
            crop = f"crop={int(cr[2])}:{int(cr[3])}:{int(cr[0])}:{int(cr[1])}," if isinstance(cr, (list, tuple)) and len(cr) == 4 else ""
            kb = ""
            pz = float(((look.get("broll") or {}) if isinstance(look.get("broll"), dict) else {}).get("photo_zoom") or 0)
            if is_plus(it, look) and not it.get("mg"):  # 감독판: 자료 화면도 천천히 다가가고(레퍼런스 속도의 1.6배, 최소 1→1.08) 가장자리를 살짝 어둡게
                rate = max(0.08 / max(d, 0.5), pz * 1.6)
                kb = (f"scale=w='trunc({W}*(1+{rate:.4f}*t)/2)*2':h=-2:eval=frame,crop={W}:{H},vignette=PI/5,")
            elif pz > 0 and f.suffix.lower() in IMG_EXT and not it.get("mg"):
                # 레퍼런스처럼 사진이 가운데로 천천히 다가감(대표 편집본: 초당 2.4%)
                kb = f"scale=w='trunc({W}*(1+{pz:.4f}*t)/2)*2':h=-2:eval=frame,crop={W}:{H},"
            chains.append(f"{src},{crop}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps},{kb}format=yuv420p,"
                          f"setpts=PTS-STARTPTS+{a:.3f}/TB[b{k}]")
            use_pip = it.get("pip", pip_cfg.get("enabled", False))
            pcfg = pip_cfg
            if not use_pip and is_plus(it, look) and not it.get("mg"):  # 감독판: 자료가 화면을 덮어도 말하는 사람이 오른쪽 위 동그란 창에 남아 있게
                use_pip, pcfg = True, dict(BUBBLE)
            if use_pip:
                pip_cfg_saved, pip_cfg = pip_cfg, pcfg  # 자료 화면 위 오른쪽에 말하는 사람 작은 창(둥근 모서리·흰 테두리)
                pw, ph = int(pip_cfg.get("w", 424)), int(pip_cfg.get("h", 604))
                px, py = int(pip_cfg.get("x", 1438)), int(pip_cfg.get("y", 148))
                r, bd = int(pip_cfg.get("radius", 30)), int(pip_cfg.get("border", 3))
                mask = rounded_mask(pw, ph, r, work / f"pipmask_{pw}x{ph}_{r}.png")
                pl = plate(pw, ph, r, bd, work / f"pipplate_{pw}x{ph}_{r}_{bd}.png")
                if pip_cfg.get("center_x") in (None, "auto", ""):
                    if "_sx" not in pip_cfg:
                        try:
                            pip_cfg["_sx"] = subject_x(cut)
                        except Exception:  # noqa: BLE001
                            pip_cfg["_sx"] = 0.5
                    cx = pip_cfg["_sx"]
                else:
                    cx = float(pip_cfg["center_x"])
                # crop x=(iw-ow)*k 이므로, 사람 중심 cx가 창 가운데 오도록 k를 바꾼다
                cw_ratio = (pw / ph) * 9 / 16
                cx = min(1.0, max(0.0, (cx - cw_ratio / 2) / max(1e-3, 1 - cw_ratio)))
                # 말하는 사람 화면은 잘린 영상 파일에서 그 구간만 따로 읽는다. 지금 흐르는 화면을 split으로 나눠 쓰면
                # 작은 창이 나올 때까지의 모든 프레임이 메모리에 쌓여 긴 영상에서 멈춘다(실사용 점검에서 발견: 2분에 6GB)
                gr = (grade.rstrip(",") + ",") if grade else ""
                chains.append(f"{_vid(cut, a, d)},setpts=PTS+{a:.3f}/TB,{gr}crop=w=trunc(ih*{pw}/{ph}/2)*2:h=ih:"
                              f"x=(iw-ow)*{cx:.3f},scale={pw}:{ph},format=rgba[sp{k}]")
                chains.append(f"{_img(mask, d + 0.5, fps)},format=gray,setpts=PTS+{a:.3f}/TB[mk{k}]")
                chains.append(f"[sp{k}][mk{k}]alphamerge[spm{k}]")
                chains.append(f"{_img(pl, d + 0.5, fps)},format=rgba,setpts=PTS+{a:.3f}/TB[pl{k}]")
                en = f"enable='between(t,{a:.2f},{a + d:.2f})'"
                chains.append(f"{v}[b{k}]overlay={en}:eof_action=pass[ob{k}]")
                chains.append(f"[ob{k}][pl{k}]overlay=x={px - bd - 24}:y={py - bd - 24}:{en}:eof_action=pass[op{k}]")
                chains.append(f"[op{k}][spm{k}]overlay=x={px}:y={py}:{en}:eof_action=pass[o{k}]")
                pip_cfg = pip_cfg_saved
            else:
                chains.append(f"{v}[b{k}]overlay=enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        v = f"[o{k}]"
    chains.append(f"{v}ass='{_esc(ass)}':fontsdir='{_esc(fonts)}'[vs]")
    v = "[vs]"
    if chapters and mode in ("title", "tabs+title"):  # 챕터 시작: 자막 위를 덮는 검은 화면에(레퍼런스도 이때 자막을 안 띄움) 'CHAPTER n' + 제목
        for i, (a, name) in enumerate(chapters):
            png = title_png(i + 1, name, work / f"title_{i}.png", fonts, ch.get("title"))
            chains.append(f"{_img(png, tdur, fps)},format=rgba,fade=t=in:st=0:d=0.3:alpha=1,fade=t=out:st={tdur - 0.35:.2f}:d=0.35:alpha=1,"
                          f"setpts=PTS-STARTPTS+{a:.3f}/TB[ti{i}]")
            chains.append(f"{v}[ti{i}]overlay=enable='between(t,{a:.2f},{a + tdur:.2f})':eof_action=pass[tt{i}]")
            v = f"[tt{i}]"
    chains.append(f"{v}null[v]")
    # 소리: 목소리 음량 맞춤 + 효과음(목소리보다 4dB 아래, 대표가 확정한 값)
    fx = look.get("sfx") or {}
    gain = float(fx.get("gain_db", -4))
    fxi = []

    def add_fx(kind, at, tag):
        nonlocal n
        p = sfx(kind, work) if kind else None
        if p:
            inputs.extend(["-i", str(p)])
            ms = max(0, int(round(at * 1000)))
            chains.append(f"[{n}:a]aresample=48000,adelay={ms}|{ms},volume={gain}dB[{tag}]")
            fxi.append(f"[{tag}]")
            n += 1
    for k, it in enumerate(inserts):
        a0 = float(it["at"])
        if it.get("mg") == "list":  # 아이콘 목록은 항목이 하나씩 나타날 때마다 (레퍼런스: 항목마다 '뽁')
            for j in range(min(6, len((it.get("data") or {}).get("items") or []))):
                add_fx(it.get("sfx") or fx.get("item", fx.get("popup")), a0 + 0.1 + j * 0.45, f"s{k}_{j}")
        elif it.get("kind") == "overlay":
            add_fx(it.get("sfx") or fx.get("overlay", fx.get("popup")), a0, f"s{k}")
        else:  # 끼워 넣기마다 sfx로 다른 소리를 고를 수 있다(같은 소리만 반복되지 않게)
            add_fx(it.get("sfx") or fx.get("popup" if it.get("kind") == "popup" else "broll"), a0, f"s{k}")
    for k, (a, b) in enumerate(emph or []):  # 강조 줄(확대가 없어도)
        add_fx(fx.get("emphasis"), a, f"e{k}")
    for k, (a, b, kind, *_) in enumerate(zplan):  # 강조 줄이 아닌 순간 확대
        if kind == "punch" and not any(abs(a - e) < 0.3 for e, _ in (emph or [])):
            add_fx(fx.get("zoom", fx.get("emphasis")), a, f"z{k}")
    if mode != "off":
        for i, (a, _) in enumerate(chapters):
            add_fx(fx.get("chapter"), a, f"h{i}")
    for k, it in enumerate(inserts):  # 말을 멈추고 보여 주는 자료 영상은 그 영상의 소리도 같이(소리가 있으면)
        if it.get("hold") and it.get("file") and _has_audio(it["file"]):
            ms = max(0, int(round(float(it["at"]) * 1000)))
            inputs.extend(["-ss", f"{float(it.get('start') or 0):.3f}", "-t", f"{float(it['dur']):.3f}", "-i", str(it["file"])])
            chains.append(f"[{n}:a]aresample=48000,afade=t=out:st={max(0.0, float(it['dur']) - 0.3):.2f}:d=0.3,"
                          f"adelay={ms}|{ms}[hd{k}]")
            fxi.append(f"[hd{k}]")
            n += 1
    au = look.get("audio") if isinstance(look.get("audio"), dict) else {}
    # 잡음 줄이기(개선 방식 기본, 레퍼런스에 잡음이 들려도 우리는 깨끗하게): 말소리 아래 깔린 바닥 소음(에어컨·컴퓨터 팬)을 깎고
    # 말소리 대역 밖 웅웅거림(80Hz 아래)을 자른다. 말끝을 먹지 않게 약하게(nr 12dB).
    dn = "highpass=f=80,afftdn=nr=12:nf=-40:tn=1," if au.get("denoise") else ""
    chains.append(f"[0:a]{dn}loudnorm=I={loudness}:TP=-1.5:LRA=11,aresample=48000[voice]")
    for tag in bgm_chains(look.get("bgm"), work, total, inputs, chains, n):
        fxi.append(tag)
        n += 1
    if fxi:
        chains.append(f"[voice]{''.join(fxi)}amix=inputs={len(fxi) + 1}:normalize=0:duration=first,alimiter=limit=0.95[a]")
    else:
        chains.append("[voice]anull[a]")
    script = work / "compose.txt"
    script.write_text(";\n".join(chains), encoding="utf-8")
    run(["-y", *inputs, "-/filter_complex", str(script), "-map", "[v]", "-map", "[a]", "-r", str(fps), "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
         str(final)], script)
