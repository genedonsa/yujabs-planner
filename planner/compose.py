"""완성본 합성: 잘라 붙인 영상 위에 끼워 넣기(화면 가득 B롤·작은 창), 확대(펀치 인), 효과음, 자막을 한 번에 얹는다.

끼워 넣기(inserts)는 Claude가 자막 줄 번호로 정하고(edit_video), 여기서는 완성본 시간으로 받는다.
  {"kind": "full"|"popup", "file": 경로, "at": 완성본 초, "dur": 초, "start": 원본 영상의 시작 초, "label": "출처: …"}
효과음은 저작권 걱정이 없도록 콘봇이 직접 만든다(소리 파형을 계산해서 만듦, 외부 파일 없음).
"""
from __future__ import annotations

import math
import struct
import wave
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
    """whoosh: 바람 소리(걸러 낸 잡음이 커졌다 작아짐) / pop: 짧은 '뽁' / hit: 낮은 '쿵' + 짧은 반짝임 / ding: 맑은 종소리."""
    import random
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"sfx_{kind}.wav"
    if p.exists():
        return p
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
    elif kind == "pop":
        n = int(SR * 0.12)
        for i in range(n):
            t = i / SR
            f = 900 - 5000 * t
            out.append(math.sin(2 * math.pi * f * t) * math.exp(-t * 38) * 0.8)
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
def card(src: Path, out: Path, width: int = 760, border: int = 6, radius: int = 14) -> Path:
    """캡처 그림을 흰 테두리·둥근 모서리·그림자가 있는 카드로 (유튜브 화면 캡처를 띄우는 방식)."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.open(src).convert("RGB")
    h = int(im.height * width / im.width)
    im = im.resize((width, h), Image.LANCZOS)
    W, H = width + border * 2, h + border * 2
    pad = 30
    canvas = Image.new("RGBA", (W + pad * 2, H + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 8, pad + W, pad + H + 8), radius, fill=(0, 0, 0, 150))
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(12)))
    body = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    body.paste(im, (border, border))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius, fill=255)
    canvas.paste(body, (pad, pad), mask)
    canvas.save(out)
    return out


def contact_sheet(src: Path, out: Path, every: float = 5.0, start: float = 0.0, cols: int = 6, max_tiles: int = 48,
                  ffmpeg: str = "ffmpeg") -> Path:
    """자료 영상을 every초마다 한 장씩, 시간을 적어 한 장의 사진으로 (Claude가 보고 끼워 넣을 시작 초를 고르게)."""
    import subprocess
    import tempfile
    from PIL import Image, ImageDraw
    tmp = Path(tempfile.mkdtemp(prefix="cornbot-sheet-"))
    ims = []
    t = start
    while len(ims) < max_tiles:
        f = tmp / f"{len(ims)}.png"
        r = subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=320:-2", str(f)],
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
        lab = f"{int(tt // 60)}:{int(tt % 60):02d} ({tt:.0f}s)"
        dr.rectangle((x, y, x + 120, y + 22), fill=(0, 0, 0))
        dr.text((x + 6, y + 4), lab, fill=(255, 210, 0))
    sheet.save(out, quality=85)
    return out


def _esc(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build(cut: Path, ass: Path, fonts: Path, final: Path, work: Path, look: dict | None, inserts: list[dict],
          zooms: list[tuple[float, float]], loudness: float, grade: str, run) -> None:
    """한 번의 ffmpeg로: 확대 → 색감 → 끼워 넣기 → 작은 창 → 자막 → 음량·효과음."""
    look = look or {}
    W, H = 1920, 1080
    inputs = ["-i", str(cut)]
    chains, n = [], 1
    zs = (look.get("zoom") or {}).get("scale") or 1.1
    v = "[0:v]"
    if zooms:  # 펀치 인: 그 구간만 살짝 확대 (가운데 기준)
        cond = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in zooms)
        zw, zh = int(W * zs) // 2 * 2, int(H * zs) // 2 * 2
        chains.append(f"{v}scale=w='if(gt({cond},0),{zw},{W})':h='if(gt({cond},0),{zh},{H})':eval=frame,crop={W}:{H}[z]")
        v = "[z]"
    if grade:
        chains.append(f"{v}{grade.rstrip(',')}[g]")
        v = "[g]"
    for k, it in enumerate(inserts):
        f = Path(it["file"])
        a, d = float(it["at"]), float(it["dur"])
        if it.get("kind") == "popup":
            png = work / f"card_{k}.png"
            src = f
            if f.suffix.lower() not in IMG_EXT:  # 영상이면 첫 장면 한 장으로 카드
                src = work / f"card_src_{k}.png"
                run(["-y", "-ss", str(float(it.get("start") or 0)), "-i", str(f), "-frames:v", "1", str(src)])
            pop = look.get("broll", {}).get("popup", {}) if isinstance(look.get("broll"), dict) else {}
            card(src, png, width=int(W * float(pop.get("scale", 0.4))))
            inputs += ["-loop", "1", "-t", f"{d + 0.5:.2f}", "-i", str(png)]
            x = it.get("x", pop.get("x", "(W-w)/2"))
            y = it.get("y", pop.get("y", "(H-h)/2-60"))
            # 뒤를 살짝 어둡게 + 카드가 살짝 커지며 등장
            if pop.get("dim", True):  # 뒤를 살짝 어둡게 (스타일에 따라 끔)
                chains.append(f"{v}drawbox=x=0:y=0:w=iw:h=ih:color=black@0.35:t=fill:enable='between(t,{a:.2f},{a + d:.2f})'[d{k}]")
            else:
                chains.append(f"{v}null[d{k}]")
            chains.append(f"[{n}:v]format=rgba,fade=t=in:st=0:d=0.18:alpha=1,setpts=PTS-STARTPTS+{a:.3f}/TB[c{k}]")
            chains.append(f"[d{k}][c{k}]overlay=x='{x}':y='{y}':enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        else:
            if f.suffix.lower() in IMG_EXT:
                inputs += ["-loop", "1", "-t", f"{d:.2f}", "-i", str(f)]
            else:
                inputs += ["-ss", f"{float(it.get('start') or 0):.2f}", "-t", f"{d:.2f}", "-i", str(f)]
            cr = it.get("crop")  # 화면 녹화의 플레이어 막대·여백 잘라 내기 [x, y, w, h] (원본 픽셀)
            crop = f"crop={int(cr[2])}:{int(cr[3])}:{int(cr[0])}:{int(cr[1])}," if isinstance(cr, (list, tuple)) and len(cr) == 4 else ""
            chains.append(f"[{n}:v]{crop}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,format=yuv420p,"
                          f"setpts=PTS-STARTPTS+{a:.3f}/TB[b{k}]")
            chains.append(f"{v}[b{k}]overlay=enable='between(t,{a:.2f},{a + d:.2f})':eof_action=pass[o{k}]")
        v = f"[o{k}]"
        n += 1
    chains.append(f"{v}ass='{_esc(ass)}':fontsdir='{_esc(fonts)}'[v]")
    # 소리: 목소리 음량 맞춤 + 효과음(목소리보다 4dB 아래, 대표가 확정한 값)
    fx = look.get("sfx") or {}
    gain = float(fx.get("gain_db", -4))
    mix, fxi = [], []
    for k, it in enumerate(inserts):
        kind = fx.get("popup" if it.get("kind") == "popup" else "broll")
        p = sfx(kind, work) if kind else None
        if p:
            inputs += ["-i", str(p)]
            ms = int(float(it["at"]) * 1000)
            chains.append(f"[{n}:a]aresample=48000,adelay={ms}|{ms},volume={gain}dB[s{k}]")
            fxi.append(f"[s{k}]")
            n += 1
    for k, (a, b) in enumerate(zooms):
        kind = fx.get("emphasis")
        p = sfx(kind, work) if kind else None
        if p:
            inputs += ["-i", str(p)]
            ms = int(a * 1000)
            chains.append(f"[{n}:a]aresample=48000,adelay={ms}|{ms},volume={gain}dB[e{k}]")
            fxi.append(f"[e{k}]")
            n += 1
    chains.append(f"[0:a]loudnorm=I={loudness}:TP=-1.5:LRA=11,aresample=48000[voice]")
    if fxi:
        chains.append(f"[voice]{''.join(fxi)}amix=inputs={len(fxi) + 1}:normalize=0:duration=first,alimiter=limit=0.95[a]")
    else:
        chains.append("[voice]anull[a]")
    script = work / "compose.txt"
    script.write_text(";\n".join(chains), encoding="utf-8")
    run(["-y", *inputs, "-/filter_complex", str(script), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final)], script)
