"""편집 스타일 따라 하기: 레퍼런스 영상(회원이 준 링크)을 프레임 단위로 재서 '편집 스타일'로 만든다.

재는 것 (숫자로, 영상마다 같은 방법)
- 화면 구성: 말하는 장면(A롤)과 끼워 넣은 장면(B롤: 화면 가득 / 작은 창), 분당 횟수·길이
- 자막: 위치(y)·글자 높이·색·테두리 두께, 크게 띄우는 강조 자막
- 로고: 구석에 계속 떠 있는 작은 그림(위치·크기). 그 '역할'만 가져오고 그림은 회원 로고로 바꾼다.
- 색감: 말하는 장면의 밝기·대비·채도·색온도
- 확대: 말하는 장면이 순간 확대(펀치 인)되는 빈도와 배율
- 효과음: 장면이 바뀌거나 그래픽이 뜨는 순간의 짧은 소리
숫자로 못 재는 것(글꼴 느낌, 모션 그래픽 모양, 문구 쓰는 법)은 대표 장면 사진을 Claude가 보고 정한다.
결과는 '유잡스 기획/편집 스타일/<이름>/' 에 style.json + 장면 사진.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

SW, SH = 320, 180  # 재는 해상도
FPS = 2  # 1초에 2장

DEFAULT = {
    "name": "기본",
    "subtitle": {"font": "Black Han Sans", "size": 64, "color": "#FFFFFF", "outline_color": "#000000", "outline": 5,
                 "y": 950, "max_chars": 20, "box": False, "highlight_numbers": "#FFD200"},
    "emphasis": {"enabled": True, "size": 96, "color": "#FFFFFF", "outline": 8, "y": 950, "per_min": 0.6},
    "logo": None,  # {"x","y","w","h","opacity"} — 1920x1080 기준
    "grade": {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "warmth": 0.0},
    "zoom": {"per_min": 0.0, "scale": 1.0},
    "broll": {"per_min": 0.0, "full_ratio": 1.0, "avg_sec": 4.0,
              "label": {"enabled": True, "size": 26, "x": 40, "y": 36},
              "popup": {"scale": 0.42, "x": "(W-w)/2", "y": "(H-h)/2-60", "border": 6, "dim": True}},
    "chapter": {"enabled": True, "mode": "card"},  # card: 가운데 챕터 카드 / tabs: 왼쪽 위 탭 / title: 검은 제목 화면 / tabs+title
    # 효과음은 기본으로 켠다(대표 지시: 효과음은 당연히 넣는다). 끄려면 회원이 직접 off: true
    "sfx": {"broll": "whoosh", "popup": "pop", "emphasis": "hit", "chapter": "whoosh", "gain_db": -4},
}
SFX_ON = {"broll": "whoosh", "popup": "pop", "emphasis": "hit", "chapter": "whoosh"}


def ffmpeg() -> str:
    from .video import ffmpeg as f
    return f()


def probe(path: Path) -> dict:
    out = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    m = re.search(r"Video: .*?(\d{3,5})x(\d{3,5})", out)
    w, h = (int(m[1]), int(m[2])) if m else (1920, 1080)
    return {"duration": dur, "w": w, "h": h}


def frames(path: Path, fps: float = FPS, w: int = SW, h: int = SH, start: float = 0, dur: float | None = None):
    """영상을 작은 RGB 프레임으로 하나씩 꺼낸다 (메모리를 적게 쓰게 스트림으로)."""
    args = [ffmpeg(), "-v", "error", "-ss", str(start), "-i", str(path)]
    if dur:
        args += ["-t", str(dur)]
    args += ["-vf", f"fps={fps},scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(args, stdout=subprocess.PIPE)
    n = w * h * 3
    try:
        while True:
            b = p.stdout.read(n)
            if len(b) < n:
                break
            yield np.frombuffer(b, np.uint8).reshape(h, w, 3)
    finally:
        p.stdout.close()
        p.wait()


def grab(path: Path, t: float, out: Path, w: int = 1920) -> Path:
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                    "-vf", f"scale={w}:-2", str(out)], check=True)
    return out


def audio(path: Path, sr: int = 16000) -> np.ndarray:
    b = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                       capture_output=True).stdout
    return np.frombuffer(b, np.int16).astype(np.float32) / 32768


# ---------- 재기 ----------
def _gray(f):
    return f.mean(axis=2)


def _sig(f):
    """장면 비교용 작은 얼굴: 위쪽 70%(자막 자리 빼고) 32x14 흑백."""
    g = _gray(f[: int(SH * 0.7)])
    return g.reshape(14, g.shape[0] // 14, 32, SW // 32).mean(axis=(1, 3)) if g.shape[0] % 14 == 0 else \
        np.array(_resize(g, 32, 14))


def _resize(a, w, h):
    from PIL import Image
    return np.asarray(Image.fromarray(a.astype(np.uint8)).resize((w, h), Image.BILINEAR), np.float32)


def _a_roll_by_prototype(sig: np.ndarray, r: float = 12.0):
    """말하는 장면 = 영상에서 가장 흔한(비슷한 장면이 가장 많은) 장면. 그 장면과 비슷한 프레임만 A롤.
    (예전엔 전체 중앙값·분위수로 기준을 잡아, 자료 화면·그래픽이 절반 넘는 영상에서 기준이 끌려가
    대표 레퍼런스(그래픽 70%)를 'A롤 99%'로 잘못 쟀다.)"""
    n = len(sig)
    if n < 20:
        return None, None
    flat = sig.reshape(n, -1).astype(np.float32)
    idx = np.linspace(0, n - 1, min(n, 300)).astype(int)
    sub = flat[idx]
    nb = np.array([(np.abs(sub - sub[i]).mean(axis=1) < r).sum() for i in range(len(sub))])
    proto = flat[idx[int(np.argmax(nb))]]
    d = np.abs(flat - proto).mean(axis=1)
    a = d < r * 1.6
    if a.sum() < max(10, n * 0.12):
        return None, None
    med = np.median(flat[a], axis=0)
    d = np.abs(flat - med).mean(axis=1)
    thr = max(r * 1.6, float(np.percentile(d[a], 95)) * 1.15)
    return d < thr, d


def scenes(fs: list[np.ndarray]) -> dict:
    """말하는 장면(A롤) 기준 그림을 찾고, 프레임마다 A롤인지·B롤(화면 가득/작은 창)인지 가른다."""
    sig = np.stack([_resize(_gray(f[: int(SH * 0.70)]), 32, 14) for f in fs])  # 아래쪽 큰 강조 자막은 빼고 본다
    a_roll, d = _a_roll_by_prototype(sig)
    if a_roll is None:  # 예전 방식(말하는 장면이 여러 각도로 바뀌는 영상 등)
        med = np.median(sig, axis=0)
        d = np.abs(sig - med).mean(axis=(1, 2))
        thr = max(14.0, float(np.percentile(d, 40)) * 2.2)
        a_roll = d < thr
        if a_roll.sum() > 10:
            med = np.median(sig[a_roll], axis=0)
            d = np.abs(sig - med).mean(axis=(1, 2))
            thr = max(14.0, float(np.percentile(d[a_roll], 90)) * 1.8)
            a_roll = d < thr
    # 작은 창(팝업): A롤 기준과 다른 곳이 화면의 일부(5~55%)에만 있는 프레임
    big = np.stack([_gray(f[: int(SH * 0.70)]) for f in fs])
    base = np.median(big[a_roll], axis=0) if a_roll.sum() > 10 else np.median(big, axis=0)
    diff = np.abs(big - base) > 40
    frac = diff.mean(axis=(1, 2))
    kind = np.where(a_roll, "a", "full")

    def rect(m):  # 다른 곳이 '네모 하나'로 모여 있으면 작은 창(손·몸 움직임은 모양이 들쭉날쭉)
        ys, xs = np.nonzero(m)
        if len(ys) < 30:
            return False
        y0, y1, x0, x1 = np.percentile(ys, 2), np.percentile(ys, 98), np.percentile(xs, 2), np.percentile(xs, 98)
        area = (y1 - y0 + 1) * (x1 - x0 + 1)
        inside = m[int(y0):int(y1) + 1, int(x0):int(x1) + 1].mean() if area > 0 else 0
        return 0.03 < area / m.size < 0.6 and inside > 0.72 and (m.sum() - m[int(y0):int(y1) + 1, int(x0):int(x1) + 1].sum()) / m.size < 0.03
    for i in range(len(fs)):
        if 0.03 < frac[i] < 0.6 and rect(diff[i]):
            kind[i] = "popup"
    return {"kind": kind.tolist(), "dist": d.round(1).tolist(), "base": base, "diff": diff}


FORMAT_NAMES = {"talk": "고정 카메라(혼자 말하기 등)", "vlog": "들고 찍는 브이로그", "footage": "자료 화면 + 목소리(리뷰·레시피·내레이션)"}


def video_format(fs: list[np.ndarray], speech_share: float | None = None) -> dict:
    """영상 형식 가르기(261203 검증: '말하는 장면' 비율이 브이로그 0.97·내레이션 1.0으로 잘못 나와
    확대·효과음·자료 화면 기준이 틀어졌다). 1초 2장 작은 프레임(320x180)으로
    - face: 사람 얼굴이 보이는 비율, big: 얼굴이 크게(화면의 2% 넘게) 보이는 비율
    - still: 0.5초 사이 화면이 거의 안 바뀌는 비율(고정 카메라)
    실측: 혼자 말하기 still 0.77~0.84(얼굴은 0.04~0.73 — 몸만 찍기도 함) / 브이로그 still 0.03~0.38·big 0.40~0.68 /
    자료 화면 still 0.15~0.34·big 0.03~0.18"""
    out: dict = {}
    if len(fs) < 10:
        return out
    g = [_gray(f).astype(np.float32) for f in fs]
    d = np.array([np.abs(g[i] - g[i - 1]).mean() for i in range(1, len(g))])
    out["still"] = round(float((d < 6).mean()), 2)
    try:
        from . import face
        if face.available():
            det = []
            for f in fs[::4]:
                pad = np.zeros((240, 320, 3), np.uint8)
                pad[30:30 + f.shape[0], :f.shape[1]] = f[:180, :320]
                det.append(face.detect(pad))
            big = [b[0] for b in det if b and (b[0][2] - b[0][0]) * (b[0][3] - b[0][1]) * 240 / 180 > 0.02]
            out["face"] = round(sum(1 for b in det if b) / len(det), 2)
            out["big_face"] = round(len(big) / len(det), 2)
    except Exception:  # noqa: BLE001
        pass
    bf = out.get("big_face")
    # 고정 카메라인지가 먼저다: 유잡스처럼 얼굴을 화면 밖에 두고 몸만 찍는 '혼자 말하기'도 많다
    # (대표 촬영본·인도소년 편집본: 얼굴 0.04인데 still 0.77~0.78 — 얼굴로만 가르면 자료 화면으로 잘못 본다)
    if out["still"] >= 0.5:
        out["format"] = "talk"
    elif bf is None or bf >= 0.3:
        out["format"] = "vlog"
    else:
        out["format"] = "footage"
    out["name"] = FORMAT_NAMES[out["format"]]
    return out


def segments(kind: list[str], fps: float = FPS) -> list[dict]:
    out, cur, s = [], None, 0
    for i, k in enumerate(kind + ["end"]):
        if k != cur:
            if cur and cur != "a":
                out.append({"kind": cur, "start": round(s / fps, 2), "end": round(i / fps, 2)})
            cur, s = k, i
    # 0.5초짜리 깜빡임은 버린다
    return [x for x in out if x["end"] - x["start"] >= 1.0 / fps + 0.01]


def logo(fs: list[np.ndarray], kind: list[str]) -> dict | None:
    """구석에 계속 떠 있는 작은 그림: 여러 장면(A롤·B롤 모두)에서 변하지 않는 윤곽이 있는 곳."""
    pick = fs[:: max(1, len(fs) // 120)]
    g = np.stack([_gray(f) for f in pick]).astype(np.float32)
    gx = np.abs(np.diff(g, axis=2))[:, :-1, :]
    gy = np.abs(np.diff(g, axis=1))[:, :, :-1]
    edge = (gx + gy)
    mean_e, std_g = edge.mean(axis=0), g[:, :-1, :-1].std(axis=0)
    keep = (mean_e > 10) & (std_g < 18)  # 늘 윤곽이 있고 밝기가 거의 안 변함
    best = None
    for name, ys, xs in (("왼쪽 위", slice(0, SH // 4), slice(0, SW // 4)), ("오른쪽 위", slice(0, SH // 4), slice(SW * 3 // 4, SW - 1)),
                         ("왼쪽 아래", slice(SH * 3 // 4, SH - 1), slice(0, SW // 4)), ("오른쪽 아래", slice(SH * 3 // 4, SH - 1), slice(SW * 3 // 4, SW - 1))):
        m = keep[ys, xs]
        if m.sum() < 6:
            continue
        yy, xx = np.nonzero(m)
        y0, y1, x0, x1 = yy.min() + ys.start, yy.max() + ys.start, xx.min() + xs.start, xx.max() + xs.start
        if (y1 - y0) < 2 or (x1 - x0) < 4:
            continue
        sc = 1920 / SW
        box = {"corner": name, "x": int(x0 * sc) - 6, "y": int(y0 * sc) - 6, "w": int((x1 - x0 + 1) * sc) + 12,
               "h": int((y1 - y0 + 1) * sc) + 12, "pixels": int(m.sum())}
        if not best or box["pixels"] > best["pixels"]:
            best = box
    return best


def logo_full(ims: list[np.ndarray]) -> dict | None:
    """원본 해상도 사진 여러 장에서, 구석에 늘 같은 자리에 있는 흰 글씨(그림자·테두리 있는)를 찾는다."""
    if len(ims) < 6:
        return None
    H, W = ims[0].shape[:2]
    best = None
    for name, ys, xs in (("왼쪽 위", slice(0, H // 6), slice(0, W // 4)), ("오른쪽 위", slice(0, H // 6), slice(W * 3 // 4, W)),
                         ("왼쪽 아래", slice(H * 5 // 6, H), slice(0, W // 4)), ("오른쪽 아래", slice(H * 5 // 6, H), slice(W * 3 // 4, W))):
        hits = []
        for im in ims:
            c = im[ys, xs]
            white = c.min(axis=2) > 175  # 반투명 흰 글씨(대표 '유튜브잡스'처럼)도
            dark = c.max(axis=2) < 110
            near = np.zeros_like(white)
            for dy in (-2, 0, 2):
                for dx in (-2, 0, 2):
                    near |= np.roll(np.roll(dark, dy, 0), dx, 1)
            hits.append(white & near)
        stay = np.mean(hits, axis=0) > 0.7
        if stay.sum() < 25:
            continue
        yy, xx = np.nonzero(stay)
        box = {"corner": name, "x": int(xx.min() + xs.start) - 4, "y": int(yy.min() + ys.start) - 4,
               "w": int(xx.max() - xx.min()) + 8, "h": int(yy.max() - yy.min()) + 8, "pixels": int(stay.sum())}
        if not best or box["pixels"] > best["pixels"]:
            best = box
    return best


def subtitle(fs: list[np.ndarray], kind: list[str], src: Path, starts: list[float], work: Path, keep: list | None = None) -> dict:
    """A롤 프레임 아래쪽의 흰 글씨(검은 테두리)를 찾아 위치·글자 높이·테두리를 잰다. 정확히 재려고 원본 해상도로 몇 장 더 본다."""
    idx = [i for i, k in enumerate(kind) if k == "a"]
    if not idx:
        idx = list(range(len(kind)))
    pick = [idx[int(j)] for j in np.linspace(0, len(idx) - 1, min(24, len(idx)))]
    rows, heights, strokes, ys, colors, boxes, fills = [], [], [], [], [], [], []
    masks, crops = [], []  # 글줄 모양(바뀌는지 보려고), 확인용 사진 조각
    from PIL import Image
    for i in pick:
        p = grab(src, starts[i], work / "_sub.png")
        im = np.asarray(Image.open(p).convert("RGB")).astype(np.int16)
        if keep is not None:
            keep.append(im)
        H = im.shape[0]
        band = im[int(H * 0.62):]
        white = (band.min(axis=2) > 215)
        dark = (band.max(axis=2) < 50)
        # 흰 픽셀 가까이에 검은 픽셀(테두리)이 있는 줄만
        near = np.zeros_like(white)
        for dy in (-3, 0, 3):
            for dx in (-3, 0, 3):
                near |= np.roll(np.roll(dark, dy, 0), dx, 1)
        txt = white & near
        r = txt.sum(axis=1)
        on = np.nonzero(r > max(6, r.max() * 0.15))[0] if r.max() > 0 else []
        if len(on) < 8:
            continue
        # 가장 긴 연속 덩어리 = 자막 한 줄
        groups = np.split(on, np.nonzero(np.diff(on) > 4)[0] + 1)
        g = max(groups, key=len)
        y0, y1 = int(g[0] + H * 0.62), int(g[-1] + H * 0.62)
        try:
            mm = txt[g[0]:g[-1] + 1].astype(np.float32)
            mm = np.asarray(Image.fromarray((mm * 255).astype(np.uint8)).resize((192, 8), Image.BILINEAR)) > 40
            masks.append((y0, mm))
            crops.append(Image.fromarray(im[max(0, y0 - 30):min(H, y1 + 30)].astype(np.uint8)))
        except Exception:  # noqa: BLE001
            pass
        heights.append(y1 - y0)
        ys.append((y0 + y1) / 2)
        cols = np.nonzero(txt[g[0]:g[-1] + 1].any(axis=0))[0]
        rows.append((int(cols.min()), int(cols.max())) if len(cols) else (0, 0))
        # 테두리 두께: 글씨 가로줄 가운데에서 흰 → 검은 → 배경 길이
        mid = band[(g[0] + g[-1]) // 2]
        wr = np.nonzero(mid.min(axis=1) > 215)[0]
        if len(wr):
            x = wr[0]
            k = 0
            while x - k - 1 >= 0 and mid[x - k - 1].max() < 60:
                k += 1
            strokes.append(k)
        wm = white[g[0]:g[-1] + 1]
        colors.append(band[g[0]:g[-1] + 1][wm].mean(axis=0) if wm.any() else [255, 255, 255])
        # 글씨 뒤 어두운 상자: 글줄 둘레(글씨 아닌 곳)가 바로 위 배경보다 확 어두우면 상자
        if len(cols):
            x0, x1 = int(cols.min()), int(cols.max())
            lum = band.mean(axis=2)
            ya, yb = max(0, g[0] - 12), g[-1] + 12
            ring = lum[ya:yb, x0:x1 + 1][~white[ya:yb, x0:x1 + 1]]
            above = lum[max(0, g[0] - 60):max(1, g[0] - 30), x0:x1 + 1]
            if ring.size and above.size and above.mean() > 8:
                boxes.append(float(ring.mean() / above.mean()))
            fills.append(float(white[g[0]:g[-1] + 1, x0:x1 + 1].mean()))
    if not heights:
        return {"found": False}
    _sheet_subs(crops, work)
    ymed = float(np.median(ys))
    steady = round(float(np.mean([abs(y - ymed) <= 0.03 * 1080 for y in ys])), 2)
    # 자막은 말에 따라 글씨가 바뀐다. 같은 자리에 같은 모양 글씨가 계속 떠 있으면 이름표·로고·고정 문구(가상 원본 점검 261203:
    # 회 리뷰 레퍼런스의 '밀치·삼치' 이름표를 자막으로 재서 글자 크기 33·상자 자막으로 잘못 잡았다)
    chg = _changes(masks)
    if chg is not None and chg < 0.3 and len(masks) >= 6:
        return {"found": False, "static_text": True, "y": int(np.median(ys)), "changes": chg, "samples": len(heights),
                "why": "같은 자리에 같은 글씨가 계속 떠 있어요(이름표·로고일 수 있음). 자막_확인.jpg를 보고 정해 주세요."}
    if steady < SUB_STEADY and len(ys) >= 6:
        # 자막은 늘 같은 높이에 나온다. 찾은 '글줄' 자리가 들쭉날쭉하면 와인 라벨·회 결 같은 무늬를 잡은 것
        # (가상 원본 점검 261203: 와인 쇼핑 0.27·회 리뷰 0.31, 진짜 자막 영상은 0.85~1.0)
        return {"found": False, "unsure": True, "steady": steady, "samples": len(heights), "guess_y": int(ymed),
                "why": "자막 자리가 일정하지 않아요(무늬·라벨을 글씨로 잡았을 수 있음). 자막_확인.jpg와 장면 사진을 보고 자막 자리·크기를 직접 재 주세요."}
    sel = [i for i, y in enumerate(ys) if abs(y - ymed) <= 0.03 * 1080]  # 같은 높이 줄만으로 크기·너비를 잰다
    if len(sel) >= 3:
        heights = [heights[i] for i in sel]
        rows = [rows[i] for i in sel]
        ys = [ys[i] for i in sel]
    h = float(np.median(heights))
    big = [x for x in heights if x > h * 1.25]  # 강조 줄은 보통 1.3~1.5배
    lc = _line_chars([b - a for a, b in rows], heights, h)
    return {"found": True, "y": int(np.median(ys)), "text_height": int(h), "size": int(round(h * 1.45)),  # 한글 글자 높이 ≈ 0.69em (Pretendard·본고딕 계열, v9 실측으로 맞춤)
            "outline": int(np.median(strokes)) if strokes else 0,
            "color": "#%02X%02X%02X" % tuple(int(c) for c in np.median(np.array(colors), axis=0)),
            "width_ratio": round(float(np.median([b - a for a, b in rows])) / 1920, 2) if rows else None,
            "big_share": round(len(big) / len(heights), 2), "samples": len(heights), **lc,
            **({"changes": chg} if chg is not None else {}), "steady": steady,
            **_box_and_font(boxes, fills)}


SUB_STEADY = 0.5


def _changes(masks: list) -> float | None:
    """이어지는 사진끼리 글줄 모양이 바뀐 비율(0~1). 자막이면 거의 늘 바뀐다."""
    if len(masks) < 4:
        return None
    ch = []
    for (ya, a), (yb, b) in zip(masks, masks[1:]):
        if abs(ya - yb) > 40:
            ch.append(1.0)
            continue
        u = (a | b).sum()
        ch.append(1.0 if u == 0 or (a & b).sum() / u < 0.6 else 0.0)
    return round(float(np.mean(ch)), 2)


def _sheet_subs(crops: list, work: Path) -> None:
    """찾은 자막 줄 조각 6장을 위아래로 붙인 확인용 사진(Claude가 보고 진짜 자막인지·색·위치를 확정)."""
    try:
        from PIL import Image
        pick = [crops[int(i)] for i in np.linspace(0, len(crops) - 1, min(6, len(crops)))] if crops else []
        if not pick:
            return
        w = 1280
        ims = [c.resize((w, max(1, int(c.height * w / c.width)))) for c in pick]
        out = Image.new("RGB", (w, sum(i.height for i in ims) + 6 * len(ims)), (255, 0, 255))
        y = 0
        for i in ims:
            out.paste(i, (0, y))
            y += i.height + 6
        out.save(work / "자막_확인.jpg", quality=82)
    except Exception:  # noqa: BLE001
        pass


def _line_chars(widths: list[int], heights: list[int], h: float) -> dict:
    """자막 한 줄 글자 수(빈칸 포함)를 글줄 너비로 어림한다. 한글 한 글자 폭 ≈ 글자 높이의 0.96배
    (대표 편집본 실측: 글자 높이 56~57px, '영상이 올라왔는데요' 10자 524px, '알려지지 않았더라고요' 11자 581px).
    콘봇은 한 줄을 max_chars까지 채우므로, 보통 줄(중앙값)과 긴 줄(상위 10%) 사이 + 1자로 둔다
    (대표 편집본: 중앙값 14자·상위 10% 17.6자 → 17자. 전에는 늘 20자라 줄이 길고 한 줄에 두 마디가 들어갔다)."""
    ws = [w for w, x in zip(widths, heights) if x <= h * 1.25 and w > 0]  # 강조(큰 글씨) 줄은 뺀다
    if len(ws) < 5 or h <= 0:
        return {}
    per = 0.96 * h
    med, p90 = float(np.median(ws)) / per, float(np.percentile(ws, 90)) / per
    return {"chars_med": round(med, 1), "chars_p90": round(p90, 1),
            "max_chars": int(min(24, max(10, round((med + p90) / 2) + 1)))}


def _box_and_font(boxes: list[float], fills: list[float]) -> dict:
    """글줄 둘레가 위 배경보다 0.6배 아래로 어두우면 상자 자막(불투명도 ≈ 1 - 비율).
    글씨 굵기: 글줄 상자 안 흰 비율(대표 레퍼런스 보통 굵기 0.25~0.29, 블랙한산스 같은 두꺼운 제목체는 0.4 넘음)."""
    out: dict = {}
    if boxes:
        rb = float(np.median(boxes))
        out["box"] = rb < 0.6
        if out["box"]:
            out["box_opacity"] = round(min(0.9, max(0.3, 1 - rb)), 2)
    if fills:
        f = float(np.median(fills))
        out["fill"] = round(f, 2)
        out["font"] = "Pretendard Medium" if f < 0.31 else ("Pretendard Bold" if f < 0.4 else "Black Han Sans")
    return out


def grade(fs: list[np.ndarray], kind: list[str]) -> dict:
    a = [f[: int(SH * 0.75)] for f, k in zip(fs, kind) if k == "a"] or fs
    x = np.stack(a[:: max(1, len(a) // 80)]).astype(np.float32)
    y = 0.299 * x[..., 0] + 0.587 * x[..., 1] + 0.114 * x[..., 2]
    mx, mn = x.max(axis=-1), x.min(axis=-1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    g = y[..., 1:, :] - y[..., :-1, :]  # 질감(세밀함): 이웃 픽셀 밝기 차이의 크기
    return {"luma": round(float(y.mean()), 1), "contrast": round(float(y.std()), 1), "saturation": round(float(sat.mean()), 3),
            "warmth": round(float((x[..., 0] - x[..., 2]).mean()), 1),
            "rgb": [round(float(x[..., c].mean()), 1) for c in range(3)], "detail": round(float(np.abs(g).mean()), 2)}


def zooms(fs: list[np.ndarray], kind: list[str]) -> dict:
    """A롤끼리 비교해 확대된 프레임(펀치 인)을 센다: 기준 그림을 1.05~1.3배 키웠을 때 더 비슷하면 확대."""
    idx = [i for i, k in enumerate(kind) if k == "a"]
    if len(idx) < 20:
        return {"per_min": 0.0, "scale": 1.0, "share": 0.0}
    g = [_gray(fs[i][: int(SH * 0.7)]) for i in idx]
    base = np.median(np.stack(g[:: max(1, len(g) // 60)]), axis=0)
    hh, ww = base.shape
    cand = {}
    for s in (1.08, 1.15, 1.22, 1.3):
        cw, ch = int(ww / s), int(hh / s)
        x0, y0 = (ww - cw) // 2, (hh - ch) // 2
        cand[s] = _resize(base[y0:y0 + ch, x0:x0 + cw], ww, hh)
    hit, scales = [], []
    for j, f in enumerate(g):
        d1 = np.abs(f - base).mean()
        ds = {s: np.abs(f - c).mean() for s, c in cand.items()}
        s, dz = min(ds.items(), key=lambda kv: kv[1])
        z = dz < d1 * 0.8
        hit.append(z)
        if z:
            scales.append(s)
    hit = np.array(hit)
    starts = int(((hit[1:].astype(int) - hit[:-1].astype(int)) == 1).sum() + (1 if hit[0] else 0))
    mins = len(fs) / FPS / 60
    return {"per_min": round(starts / mins, 2) if mins else 0.0, "share": round(float(hit.mean()), 2),
            "scale": float(np.median(scales)) if scales else 1.0}


def zoom_events(src: Path, kind: list[str], fps: float = FPS) -> dict:
    """말하는 장면의 '순간 확대'를 정확히 잰다(배율·기준점·길이·들어가는 방식).
    A롤 프레임을 기준 장면과 특징점(ORB)으로 맞춰 배율 s와 이동 t를 구한다. 잘라 낸 창의 왼쪽 위 = -t/s,
    기준점(0~1) = 왼쪽 위 / (원래 폭 - 원래 폭/s). 대표 편집본 실측: 1.40~1.43배, 기준점 왼쪽 위(0,0), 컷으로 들어가 2.6~3.2초.
    전에 쓰던 방법(1.08·1.15·1.22·1.3배 후보와 비교)은 배율을 대충만 맞혔다."""
    try:
        import cv2
    except ImportError:
        return {}
    idx = [i for i, k in enumerate(kind) if k == "a"]
    if len(idx) < 20:
        return {}
    step = 0.25
    # 프레임은 ffmpeg로 한 번에(유튜브 영상은 AV1·VP9이 많아 OpenCV가 못 읽는다): 초당 4장, 960×540 흑백, 자막 위 380줄
    import subprocess
    # 메모리를 아끼려고 프레임을 쌓아 두지 않고 하나씩 비교한다(22분 영상에서 2GB 가까이 써서 멈췄다 — 가상 원본 점검 261203)
    a_set = set(idx)
    cand = sorted(i / fps for i in idx)
    base_t = cand[len(cand) // 3]
    rb = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{base_t:.3f}", "-i", str(src), "-frames:v", "1",
                         "-vf", "scale=960:540,format=gray", "-f", "rawvideo", "-"], capture_output=True)
    if len(rb.stdout) < 960 * 540:
        return {}
    base = np.frombuffer(rb.stdout[:960 * 540], np.uint8).reshape(540, 960)[:380].copy()
    orb = cv2.ORB_create(2500)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    k0, d0 = orb.detectAndCompute(base, None)
    if d0 is None:
        return {}
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-i", str(src), "-vf", f"fps={1 / step:g},scale=960:540,format=gray",
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    rows = []
    k = 0
    while True:
        buf = p.stdout.read(960 * 540)
        if len(buf) < 960 * 540:
            break
        t = k * step
        k += 1
        # 확대된 말하는 장면은 장면 가르기에서 'B롤'로 잘못 잡히므로(대표 편집본 실측) 모든 프레임을 본다:
        # 기준 장면과 특징점이 많이 맞으면 말하는 장면이다
        g = np.frombuffer(buf, np.uint8).reshape(540, 960)[:380]
        k1, d1 = orb.detectAndCompute(g, None)
        if d1 is None or len(k1) < 50:
            continue
        m = bf.match(d0, d1)
        if len(m) < 30:
            continue
        A, inl = cv2.estimateAffinePartial2D(np.float32([k0[x.queryIdx].pt for x in m]), np.float32([k1[x.trainIdx].pt for x in m]),
                                             ransacReprojThreshold=3)
        if A is None or inl is None or int(inl.sum()) < 40:
            continue
        sc = float(np.hypot(A[0, 0], A[1, 0]))
        ox, oy = -A[0, 2] / sc, -A[1, 2] / sc
        rows.append((t, sc, ox, oy))
    p.wait()
    ev, cur = [], []
    for r in rows:
        if r[1] > 1.12:
            if cur and r[0] - cur[-1][0] > step * 2.5:
                ev.append(cur)
                cur = []
            cur.append(r)
        elif cur:
            ev.append(cur)
            cur = []
    if cur:
        ev.append(cur)
    ev = [e for e in ev if e[-1][0] - e[0][0] >= 0.5]
    if not ev:
        return {"events": 0}
    scales = [float(np.median([r[1] for r in e])) for e in ev]
    anc = []
    for e in ev:
        s_ = float(np.median([r[1] for r in e]))
        room_x, room_y = 960 - 960 / s_, 380 - 380 / s_
        ax = float(np.median([r[2] for r in e])) / room_x if room_x > 1 else 0.5
        ay = float(np.median([r[3] for r in e])) / room_y if room_y > 1 else 0.5
        anc.append((min(1, max(0, ax)), min(1, max(0, ay))))
    # 확대 전 마지막 보통 프레임과 첫 확대 프레임 사이가 한 칸(0.25초) 이하면 '컷'으로 들어간 것
    first_s = [e[0][1] / float(np.median([r[1] for r in e])) for e in ev]
    mins = len(kind) / fps / 60 or 1
    return {"events": len(ev), "per_min": round(len(ev) / mins, 2), "scale": round(float(np.median(scales)), 3),
            "anchor": [round(float(np.median([a[0] for a in anc])), 2), round(float(np.median([a[1] for a in anc])), 2)],
            "hold_sec": round(float(np.median([e[-1][0] - e[0][0] + step for e in ev])), 1),
            "cut_in": bool(np.median(first_s) > 0.95), "at": [round(e[0][0], 1) for e in ev]}


def broll_drift(src: Path, segs: list[dict]) -> dict:
    """화면 가득 자료(사진)가 천천히 다가가는지(켄번스)와 그 속도. 장면 가운데 두 순간(0.8초 간격)을 특징점으로 맞춰
    배율 변화/초를 잰다. 대표 편집본 실측: 사진 5장 모두 초당 약 2.4%씩 가운데로 다가감."""
    try:
        import cv2
    except ImportError:
        return {}
    import subprocess
    rates = []
    orb = cv2.ORB_create(2000)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    for sg in [x for x in segs if x.get("kind") == "full" and x["end"] - x["start"] >= 2.0][:12]:
        m = (sg["start"] + sg["end"]) / 2
        ims = []
        for t in (m - 0.4, m + 0.4):
            out = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-vf",
                                  "scale=960:540,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
            if len(out) < 960 * 540:
                break
            ims.append(np.frombuffer(out[:960 * 540], np.uint8).reshape(540, 960)[:400])
        if len(ims) < 2:
            continue
        k0, d0 = orb.detectAndCompute(ims[0], None)
        k1, d1 = orb.detectAndCompute(ims[1], None)
        if d0 is None or d1 is None:
            continue
        mt = bf.match(d0, d1)
        if len(mt) < 40:
            continue
        A, inl = cv2.estimateAffinePartial2D(np.float32([k0[x.queryIdx].pt for x in mt]), np.float32([k1[x.trainIdx].pt for x in mt]))
        if A is None or inl is None or int(inl.sum()) < 60:
            continue
        rates.append((float(np.hypot(A[0, 0], A[1, 0])) - 1) / 0.8)
    if not rates:
        return {}
    # 도식·클립·확대된 말하는 장면도 '화면 가득'으로 잡히니, 다가가는 장면들만 모아 그 속도를 쓴다
    drifting = [r for r in rates if r > 0.008]
    r = float(np.median(drifting)) if len(drifting) >= 2 else 0.0
    return {"photo_zoom": round(r, 4), "samples": len(rates), "drifting": len(drifting)}


def sfx(wav: np.ndarray, events: list[float], sr: int = 16000) -> dict:
    """장면이 바뀌는 순간 ±0.25초에 '말소리가 아닌 짧고 센 소리'(고음 에너지 급증)가 있는지."""
    if not len(wav) or not events:
        return {"checked": 0, "with_sound": 0}
    hop = sr // 100
    n = len(wav) // hop
    fr = wav[: n * hop].reshape(n, hop)
    hi = np.abs(np.diff(fr, axis=1)).mean(axis=1)  # 고음 성분(차분) 크기
    base = np.median(hi) + 1e-6
    hits = 0
    for t in events:
        i = int(t * 100)
        win = hi[max(0, i - 25): i + 25]
        if len(win) and win.max() > base * 6:
            hits += 1
    return {"checked": len(events), "with_sound": hits}


def _rm(p: Path) -> None:
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def timeline(src: Path, out: Path, dur: float, log: Callable[[str], None] = print) -> list[str]:
    """처음부터 끝까지 빠짐없이: 1초(긴 영상은 더 촘촘히 못 하니 영상 길이/360초)마다 한 장씩, 시간을 적어
    40장짜리 사진(5×8)으로. Claude가 한 장도 건너뛰지 않고 모든 편집 요소를 목록으로 만드는 데 쓴다."""
    from PIL import Image, ImageDraw
    every = max(1.0, round(dur / 360, 1))
    tw, th, cols, per = 384, 216, 5, 40
    files, buf, t = [], [], 0.0
    for f in frames(src, fps=1 / every, w=tw, h=th):
        buf.append((t, f))
        t += every
        if len(buf) == per:
            files.append(_sheet(buf, out / f"전체흐름_{len(files) + 1:02d}.jpg", tw, th, cols))
            buf = []
    if buf:
        files.append(_sheet(buf, out / f"전체흐름_{len(files) + 1:02d}.jpg", tw, th, cols))
    log(f"전체 흐름 사진 {len(files)}장 ({every:g}초마다)")
    return files


def _sheet(buf, path: Path, tw: int, th: int, cols: int) -> str:
    from PIL import Image, ImageDraw
    rows = (len(buf) + cols - 1) // cols
    sh = Image.new("RGB", (tw * cols, th * rows), (20, 20, 20))
    dr = ImageDraw.Draw(sh)
    for i, (t, f) in enumerate(buf):
        x, y = (i % cols) * tw, (i // cols) * th
        sh.paste(Image.fromarray(f), (x, y))
        dr.rectangle((x, y, x + 92, y + 20), fill=(0, 0, 0))
        dr.text((x + 5, y + 4), f"{int(t // 60)}:{t % 60:04.1f}", fill=(255, 210, 0))
    sh.save(path, quality=82)
    return path.name


def cuts(fs: list[np.ndarray], fps: float = FPS) -> dict:
    """장면이 바뀐 순간(컷) 목록: 이웃 프레임 차이가 크게 튀는 곳."""
    if len(fs) < 3:
        return {"per_min": 0, "times": []}
    d = np.array([np.abs(_gray(fs[i]).astype(np.float32) - _gray(fs[i - 1]).astype(np.float32)).mean() for i in range(1, len(fs))])
    th = max(12.0, float(np.median(d) * 4))
    ts = [round((i + 1) / fps, 1) for i, v in enumerate(d) if v > th]
    return {"per_min": round(len(ts) / (len(fs) / fps / 60), 2), "times": ts[:400]}


PAUSE_PCT = (10, 25, 50, 75, 90, 97)  # 쉼 길이 분포를 재는 백분위(video.speech_intervals가 같은 자리로 맞춘다)


def pace(x: np.ndarray, segs: list[dict] | None = None, sr: int = 16000) -> dict:
    """레퍼런스의 '말 사이 쉼'과 '말 없이 보여 주는 장면'을 잰다(공통 규칙이 아니라 레퍼런스마다 다른 값).
    - pause: 말과 말 사이(0.04~0.8초) 쉼의 중앙값. 사람이 편집한 영상이라 이 값이 그 편집자의 '컷 박자'다
    - silent_max: 화면 가득 장면 중 말 없이 1.5초 넘게 이어진 가장 긴 길이(쇼핑·먹방 장면처럼 일부러 살린 무음)"""
    hop = sr // 100
    n = len(x) // hop
    if n < 200:
        return {}
    e = (x[: n * hop].reshape(n, hop) ** 2).mean(axis=1)
    db = 10 * np.log10(e + 1e-10)
    floor, loud = np.percentile(db, 10), np.percentile(db, 95)
    sp = db > floor + 0.35 * max(loud - floor, 12.0)
    gaps, i = [], 0
    while i < n:
        if sp[i]:
            i += 1
            continue
        j = i
        while j < n and not sp[j]:
            j += 1
        if i > 0 and j < n:
            gaps.append((i / 100.0, j / 100.0))
        i = j
    mids = [b - a for a, b in gaps if 0.04 <= b - a <= 0.8]
    out: dict = {}
    if len(mids) >= 20:
        out["pause"] = round(float(np.median(mids)), 3)
    # 쉼 길이 분포(가상 원본 점검 261203: 중앙값 하나로 모든 쉼을 0.1초로 줄여, 문장 사이 쉼(상위 25%: 0.14~0.5초)까지
    # 없어져 내레이션·레시피 영상이 최종본보다 30초 넘게 짧았다). 짧은 쉼은 짧게, 긴 쉼은 레퍼런스의 긴 쉼만큼.
    qs = [b - a for a, b in gaps if 0.04 <= b - a <= 1.5]
    if len(qs) >= 40:
        out["pause_q"] = [round(float(np.percentile(qs, p)), 3) for p in PAUSE_PCT]
    long_ = [(a, b) for a, b in gaps if b - a >= 1.5]
    sil = []
    for s in segs or []:
        if s.get("kind") != "full":
            continue
        for a, b in long_:
            ov = min(b, s["end"]) - max(a, s["start"])
            if ov >= 1.5:
                sil.append(ov)
    out["silent_scenes"] = len(sil)
    out["silent_max"] = round(max(sil), 1) if sil else 0.0
    return out


def exact_cuts(src: Path) -> dict:
    """컷을 프레임 하나도 건너뛰지 않고 찾는다(261203: 1초 2장으로는 0.5초보다 짧은 컷을 놓쳤다).
    ffmpeg가 모든 프레임의 장면 변화 점수를 재서 0.3이 넘는 프레임 시간을 돌려준다. 컷 사이 장면 길이 분포도 함께."""
    import re as _re
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(src), "-an", "-vf", "scale=480:-2,select='gt(scene,0.30)',showinfo",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    ts = [float(m) for m in _re.findall(r"pts_time:([\d.]+)", r.stderr or "")]
    ts = [t for k, t in enumerate(ts) if k == 0 or t - ts[k - 1] > 0.12]
    info = probe(src)
    shots = np.diff([0.0] + ts + [float(info["duration"])]) if info.get("duration") else np.array([])
    return {"times": [round(t, 3) for t in ts[:3000]], "per_min": round(len(ts) / max(1e-6, info["duration"] / 60), 2),
            "shot_median": round(float(np.median(shots)), 2) if len(shots) else 0,
            "shot_p10": round(float(np.percentile(shots, 10)), 2) if len(shots) else 0,
            "shot_p90": round(float(np.percentile(shots, 90)), 2) if len(shots) else 0}


REACTION_KEEP = 0.8  # 1분에 '아·어' 리액션이 이만큼 남아 있으면 살리는 편집(와인 브이로그 1.4·내레이션 0·레시피 0.2)
REPEAT_CONFIRM = 0.3  # 1분에 바로 되풀이한 말이 이만큼 남아 있으면 자동으로 지우지 않고 확인받는다(브이로그·레시피 0.35~0.7, 내레이션 0)
_REDUP_OK = {"진짜", "정말", "너무", "아주", "계속", "점점", "많이", "빨리", "천천히", "하나", "자꾸", "얼른", "잘", "또", "네", "예", "응",
             "그래", "어서", "오래", "하", "하아", "후", "후우", "흐", "음", "어", "아"}


def habits_from_words(words: list, dur: float) -> dict:
    """레퍼런스 편집본에 남아 있는 말버릇을 센다(편집자가 무엇을 살렸는지).
    - reaction_per_min: 짧은 '아·어'(늘어진 '어…'는 뺌)(리액션 '아 진짜?', '어? 이거 뭐야') — 브이로그는 살리고 내레이션은 지운다
    - repeat_per_min: 쉬지 않고 바로 되풀이한 같은 말('고급 라인인데 고급 라인인데', '살짝 살짝')
    (가상 원본 점검 261203: 와인 쇼핑 브이로그에서 이 둘을 군말·실수로 보고 지워 말 41개를 잃었다)
    words: [(시작, 끝, 글자), ...]"""
    mins = max(dur / 60.0, 1e-6)
    bare = [re.sub(r"[^\w가-힣]", "", str(w[2])) for w in words]
    react = 0
    for i, b in enumerate(bare):
        if b not in ("아", "어"):
            continue
        t = str(words[i][2])
        if "..." in t or "…" in t or float(words[i][1]) - float(words[i][0]) > 0.6:
            continue
        react += 1  # 편집본은 쉼이 줄어 있어 '말 첫머리'를 쉼으로 가를 수 없다 — 짧은 '아·어'가 남은 수만 센다
    rep = 0
    for L in (1, 2, 3):
        i = 0
        while i + 2 * L <= len(bare):
            a, b = bare[i:i + L], bare[i + L:i + 2 * L]
            ja = "".join(a)
            if a == b and len(ja) >= 2 and ja not in _REDUP_OK and float(words[i + L][0]) - float(words[i + L - 1][1]) < 0.35:
                rep += 1
                i += 2 * L
                continue
            i += 1
    return {"reaction_per_min": round(react / mins, 2), "repeat_per_min": round(rep / mins, 2), "words": len(words)}


def speech_habits(x: np.ndarray, sr: int = 16000, model_size: str = "small", log: Callable[[str], None] = print) -> dict:
    """레퍼런스 말을 받아써서 말버릇(habits_from_words)을 잰다. 받아쓰기 모델이 없으면(처음) 내려받는다."""
    from faster_whisper import WhisperModel
    from .video import MODEL_DIR
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(model_size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
    segs, _ = model.transcribe(x, language="ko", word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
    ws = []
    for sg in segs:
        for w in sg.words or []:
            if w.word.strip():
                ws.append((float(w.start), float(w.end), w.word.strip()))
        log(f"레퍼런스 말버릇 듣는 중… {int(sg.end // 60)}분 {int(sg.end % 60)}초")
    return habits_from_words(ws, len(x) / sr)


def silent_by_vad(x: np.ndarray, sr: int = 16000) -> dict:
    """말소리 감지(VAD, 배경음악에 덜 속음)로 레퍼런스의 '말 없이 보여 주는 장면'을 잰다.
    speech_share: 영상에서 말하는 시간 비율(브이로그·요리처럼 낮으면 무음 장면을 일부러 살린 편집)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    ts = get_speech_timestamps(x, VadOptions(min_silence_duration_ms=400, speech_pad_ms=100))
    dur = len(x) / sr
    sp = [(t["start"] / sr, t["end"] / sr) for t in ts]
    gaps = [b0 - a1 for (_, a1), (b0, _) in zip(sp, sp[1:])]
    if sp:
        gaps = [sp[0][0]] + gaps + [dur - sp[-1][1]]
    long_ = [g for g in gaps if g >= 1.5]
    share = sum(b - a for a, b in sp) / max(dur, 1e-6)
    out = {"speech_share": round(share, 2)}
    if long_ and share < 0.8:
        out.update({"silent_scenes": len(long_), "silent_max": round(float(np.percentile(long_, 90)), 1),
                    "silent_median": round(float(np.median(long_)), 1)})
    return out


def analyze(src: str | Path, out_dir: str | Path, log: Callable[[str], None] = print, model_size: str = "small") -> dict:
    """레퍼런스 영상 하나를 재서 report.json + 대표 장면 사진을 남긴다."""
    src, out = Path(src), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    log(f"영상 길이 {int(info['duration'] // 60)}분 {int(info['duration'] % 60)}초 — 장면을 1초에 {FPS}장씩 보는 중…")
    fs = list(frames(src))
    starts = [i / FPS for i in range(len(fs))]
    log(f"프레임 {len(fs)}장 — 말하는 장면과 끼워 넣은 장면 가르는 중…")
    sc = scenes(fs)
    kind = sc["kind"]
    segs = segments(kind)
    mins = info["duration"] / 60 or 1
    full = [s for s in segs if s["kind"] == "full"]
    pops = [s for s in segs if s["kind"] == "popup"]
    log("자막·로고·색감·확대 재는 중…")
    full_ims: list = []
    sub = subtitle(fs, kind, src, starts, out, keep=full_ims)
    lg = logo_full(full_ims) or logo(fs, kind)  # 사진은 모두 가로 1920으로 뽑아서 1920x1080 기준 값
    gr = grade(fs, kind)
    zm = zooms(fs, kind)
    try:
        zx = zoom_events(src, kind)
        if zx.get("events"):
            zm = {**zm, **zx, "per_min": zx["per_min"]}
    except Exception:  # noqa: BLE001
        pass
    try:
        drift = broll_drift(src, segs)
    except Exception:  # noqa: BLE001
        drift = {}
    ex_cache: dict = {}
    try:
        fmt = video_format(fs)
        if fmt.get("format"):
            log(f"영상 형식: {fmt['name']}")
    except Exception:  # noqa: BLE001
        fmt = {}
    log("효과음 찾는 중…")
    try:
        xa = audio(src)
    except Exception:  # noqa: BLE001
        xa = None
    try:
        ev = [s["start"] for s in segs]
        if fmt.get("format") in ("vlog", "footage"):  # 말하는 장면이 따로 없는 영상: 컷이 바뀌는 순간마다 효과음을 본다
            try:
                ex_cache["v"] = exact_cuts(src)
                ts_ = ex_cache["v"].get("times") or []
                ev = [ts_[int(i)] for i in np.linspace(0, len(ts_) - 1, min(80, len(ts_)))] if ts_ else ev
            except Exception:  # noqa: BLE001
                pass
        sx = sfx(xa, ev)
    except Exception:  # noqa: BLE001
        sx = {"checked": 0, "with_sound": 0}
    try:
        pc = pace(xa, segs) if xa is not None else {}
        try:  # 배경음악이 깔려도 '말 없는 장면'을 찾도록 말소리 감지(VAD)로 다시 잰다(가상 원본 점검 261203: 캠핑 브이로그에서 0개로 잘못 잼)
            pc.update(silent_by_vad(xa))
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pc = {}
    if xa is not None:
        try:
            log("레퍼런스가 리액션('아 진짜?')·되풀이한 말을 살렸는지 듣는 중…")
            pc["habits"] = speech_habits(xa, model_size=model_size, log=log)
        except Exception:  # noqa: BLE001
            pass
    # 대표 장면 사진: A롤(자막) 2장, 화면 가득 B롤 최대 6장, 작은 창 최대 4장, 로고 확대
    shots = []

    def take(t, name):
        p = grab(src, t, out / f"{name}.jpg", 1280)
        shots.append({"file": p.name, "t": round(t, 1), "what": name.split("_")[0]})

    a_idx = [i for i, k in enumerate(kind) if k == "a"]
    for j in (len(a_idx) // 3, 2 * len(a_idx) // 3):
        if a_idx:
            take(starts[a_idx[j]], f"말하는장면_{j}")
    for n, s in enumerate(sorted(full, key=lambda s: -(s["end"] - s["start"]))[:6]):
        take((s["start"] + s["end"]) / 2, f"화면가득_{n}")
    for n, s in enumerate(pops[:4]):
        take((s["start"] + s["end"]) / 2, f"작은창_{n}")
    if lg:
        from PIL import Image
        p = grab(src, starts[a_idx[len(a_idx) // 2]] if a_idx else 1, out / "_logo_full.png")
        im = Image.open(p)
        im.crop((max(0, lg["x"]), max(0, lg["y"]), lg["x"] + lg["w"], lg["y"] + lg["h"])).resize(
            (lg["w"] * 3, lg["h"] * 3)).save(out / "로고_확대.png")
        _rm(p)
        shots.append({"file": "로고_확대.png", "what": "로고"})
    _rm(out / "_sub.png")
    if (out / "자막_확인.jpg").exists():
        shots.append({"file": "자막_확인.jpg", "what": "자막 확인(찾은 자막 줄 6곳)"})
    log("처음부터 끝까지 전체 흐름 사진 만드는 중…")
    tl = timeline(src, out, info["duration"], log)
    ct = cuts(fs)
    try:  # 모든 프레임으로 컷을 다시(더 정확한 값으로 바꾼다)
        log("컷을 프레임 단위로 다시 찾는 중…")
        ex = ex_cache.get("v") or exact_cuts(src)
        if ex.get("times") is not None:
            ct = {**ct, **ex, "method": "all_frames"}
    except Exception:  # noqa: BLE001
        pass
    rep = {"source": str(src), "duration": round(info["duration"], 1), "size": [info["w"], info["h"]],
           "a_roll_share": round(kind.count("a") / len(kind), 2) if kind else 0, "format": fmt,
           "broll": {"full_per_min": round(len(full) / mins, 2), "popup_per_min": round(len(pops) / mins, 2),
                     "full_avg_sec": round(float(np.mean([s["end"] - s["start"] for s in full])), 1) if full else 0,
                     "popup_avg_sec": round(float(np.mean([s["end"] - s["start"] for s in pops])), 1) if pops else 0,
                     "segments": segs[:200], **drift},
           "subtitle": sub, "logo": lg, "grade": gr, "zoom": zm, "sfx": sx, "shots": shots,
           "timeline": tl, "cuts": ct, "pace": pc}
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    log("다 쟀어요.")
    return rep


def draft_style(rep: dict, name: str, my_grade: dict | None = None) -> dict:
    """잰 숫자로 스타일 초안을 만든다. Claude가 사진을 보고 다듬는다."""
    st = json.loads(json.dumps(DEFAULT))
    st["name"] = name
    sub = rep.get("subtitle") or {}
    if sub.get("found"):
        st["subtitle"].update({"size": sub["size"], "y": sub["y"], "outline": max(2, sub["outline"]), "color": sub["color"]})
        if sub.get("max_chars"):
            st["subtitle"]["max_chars"] = sub["max_chars"]
        if sub.get("font"):
            st["subtitle"]["font"] = sub["font"]
        if sub.get("box"):  # 상자 자막이면 테두리 대신 반투명 검은 상자
            st["subtitle"].update({"box": True, "box_opacity": sub.get("box_opacity", 0.65), "box_pad": 14, "outline": 0})
        st["emphasis"]["size"] = int(sub["size"] * 1.5)
        st["emphasis"]["y"] = sub["y"]
    if rep.get("logo"):
        lg = rep["logo"]
        st["logo"] = {"x": lg["x"] + 4, "y": lg["y"], "w": lg["w"], "h": lg["h"], "size": max(18, int((lg["h"] - 8) * 1.1)),
                      "opacity": 1.0, "corner": lg["corner"], "shadow": 2}
    b = rep.get("broll") or {}
    tot = (b.get("full_per_min") or 0) + (b.get("popup_per_min") or 0)
    st["broll"].update({"per_min": round(tot, 2), "full_ratio": round((b.get("full_per_min") or 0) / tot, 2) if tot else 1.0,
                        "avg_sec": b.get("full_avg_sec") or 4.0})
    if b.get("photo_zoom"):  # 사진이 천천히 다가감(초당 배율 증가)
        st["broll"]["photo_zoom"] = b["photo_zoom"]
    z = rep.get("zoom") or {}
    fmt = (rep.get("format") or {}).get("format")
    if fmt in ("vlog", "footage"):
        # 말하는 장면 기준 확대(펀치 인)는 고정 카메라 영상에서만 잴 수 있다. 들고 찍은·자료 화면 영상에서 잰 값은
        # 카메라 흔들림을 확대로 본 것이라 쓰지 않는다(Claude가 장면 사진을 보고 필요하면 켠다)
        z = {}
        st["format"] = fmt
    elif fmt:
        st["format"] = fmt
    st["zoom"] = {"per_min": z.get("per_min", 0), "scale": z.get("scale", 1.0)}
    if fmt in ("vlog", "footage"):  # 같은 이름으로 다시 재도 옛 확대 값이 남지 않게 명시적으로 끈다
        st["zoom"].update({"breath": None, "emphasis": None, "anchor": None})
        st["emphasis"]["zoom"] = False
    if z.get("anchor"):  # 정밀 측정값: 기준점·컷으로 들어가기·길이
        ease = 0.001 if z.get("cut_in") else 0.12
        st["zoom"].update({"anchor": z["anchor"], "ease": ease, "hold_sec": z.get("hold_sec"),
                           # 강조 줄도 같은 확대(대표 편집본: 큰 강조 줄마다 1.39배 컷 확대), 나머지는 사이사이 같은 빈도로
                           "emphasis": "punch", "emph_scale": z.get("scale", 1.0), "emph_ease": ease,
                           "breath": {"per_min": round(float(z.get("per_min", 0)) * 0.7, 2), "scale": z.get("scale", 1.0),
                                      "hold": z.get("hold_sec") or 2.5}})
        st["emphasis"]["zoom"] = True
    # 컷 박자(레퍼런스마다 다름): 말할 때 쉼 길이, 말 없이 보여 준 장면을 살릴지·얼마나 길게
    pc = rep.get("pace") or {}
    cut = {}
    if pc.get("pause"):
        cut["pause"] = float(max(0.06, min(0.5, pc["pause"])))
    if pc.get("pause_q"):
        cut["pause_q"] = [float(max(0.03, min(1.2, v))) for v in pc["pause_q"]]
    hb = pc.get("habits") or {}
    if hb.get("words", 0) >= 100:  # 말이 충분히 있는 레퍼런스에서만(말 없는 영상은 기본값)
        cut["keep_reactions"] = float(hb.get("reaction_per_min") or 0) >= REACTION_KEEP
        cut["repeat_policy"] = "confirm" if float(hb.get("repeat_per_min") or 0) >= REPEAT_CONFIRM else "auto"
    if pc.get("silent_scenes"):
        cut["keep_silent_scenes"] = True
        # 말 비율이 낮은 영상(브이로그·요리: 캠핑 브이로그 실측 32%)은 말 없는 장면이 수십 초씩 이어진다
        hi = 90.0 if float(pc.get("speech_share") or 1) < 0.5 else 15.0
        cut["silent_max"] = float(max(2.0, min(hi, pc.get("silent_max") or 6.0)))
        cut["speech_share"] = pc.get("speech_share")
    if cut:
        st["cut"] = cut
    # 챕터 표시는 숫자로 재지 못한다. 기본으로 켜 두면 레퍼런스에 없는 챕터 카드가 들어가니 꺼 두고, Claude가 전체 흐름을 보고 켠다
    st["chapter"] = {"enabled": False, "mode": "card"}
    if my_grade and rep.get("grade"):
        st["grade"] = match_grade(my_grade, rep["grade"])
    return st  # 효과음은 레퍼런스에서 잘 안 들려도 기본으로 켠다(회원이 기대하는 '편집된 느낌')


def match_grade(mine: dict, ref: dict) -> dict:
    """내 촬영본 색감을 레퍼런스 쪽으로: 밝기 차이, 대비 비율, 채도 비율, 색온도 차이(ffmpeg eq·colorbalance 값)."""
    return {"brightness": round(max(-0.25, min(0.25, (ref["luma"] - mine["luma"]) / 255)), 3),
            "contrast": round(max(0.7, min(1.4, ref["contrast"] / max(mine["contrast"], 1))), 3),
            "saturation": round(max(0.5, min(1.6, ref["saturation"] / max(mine["saturation"], 1e-3))), 3),
            "warmth": round(max(-0.2, min(0.2, (ref["warmth"] - mine["warmth"]) / 255)), 3),
            # 채널별 밝기 비율(같은 촬영본을 사람이 보정한 것과 비교하면 가장 정확: 대표 편집본은 R 0.947·G 0.964·B 0.939 —
            # 조금 어둡고 파랑이 빠진 색). 질감: 사람 편집본이 더 선명하면 그만큼 선명하게
            **({"rgb_gain": [round(max(0.7, min(1.3, r / max(m, 1))), 3) for r, m in zip(ref["rgb"], mine["rgb"])]}
               if ref.get("rgb") and mine.get("rgb") else {}),
            **({"sharpen": round(max(0.0, min(1.0, ref["detail"] / mine["detail"] - 1)), 2)}
               if ref.get("detail") and mine.get("detail") and ref["detail"] > mine["detail"] * 1.08 else {})}


# ---------- 저장 ----------
def styles_dir() -> Path:
    from .engine import HOME
    d = HOME / "편집 스타일"
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', " ", str(name)).strip()[:40] or "내 스타일"


def save(st: dict) -> Path:
    d = styles_dir() / safe(st.get("name"))
    d.mkdir(parents=True, exist_ok=True)
    merged = json.loads(json.dumps(DEFAULT))
    try:  # 이미 있는 스타일이면 그 위에 고친 것만 덮는다(일부만 보내도 나머지가 기본값으로 돌아가지 않게 — 실사용 점검에서 발견)
        old = json.loads((d / "style.json").read_text(encoding="utf-8"))
        for k, v in old.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k].update(v)
            else:
                merged[k] = v
    except (OSError, ValueError):
        pass
    for k, v in st.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k].update(v)
        else:
            merged[k] = v
    merged["name"] = safe(st.get("name"))
    (d / "style.json").write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    return d / "style.json"


def load(name: str) -> dict | None:
    p = styles_dir() / safe(name) / "style.json"
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = _by_alias(name)  # 이름을 바꾼 스타일: 예전 이름으로 만든 영상을 다시 고쳐도 같은 스타일로
        if st is None:
            return None
    fx = st.get("sfx") if isinstance(st.get("sfx"), dict) else {}
    if not fx.get("off"):  # 예전에 저장한 스타일(효과음 없음)도 효과음을 켠다. 직접 고른 소리는 그대로
        # 비어 있는 칸만 기본 소리로 채운다. 'none'은 '레퍼런스에 소리 없음'이라 그대로 둔다
        st["sfx"] = {**fx, **{k: v for k, v in SFX_ON.items() if k not in fx or fx.get(k) in (None, "")}, "gain_db": fx.get("gain_db", -4)}
    if isinstance(st.get("plus"), dict) and st["plus"].get("use"):  # 회원이 '더 개선된 방식'을 골랐으면
        st = with_plus(st)
    return st


PLUS = {  # '더 개선된 방식': 레퍼런스 위에 보는 사람이 더 잘 이해하고 더 보기 좋게 얹는 것들
    "keyword_pop": "강조 핵심어가 나올 때 '톡' 커졌다 돌아오기 → 눈이 핵심어로 간다",
    "face_zoom": "확대할 때 화면 가운데가 아니라 말하는 사람 얼굴 쪽으로 → 표정이 더 잘 보인다",
    "breath": "긴 말하기 구간에서 몇 줄마다 화면을 살짝(1.1배) 당겼다 놓기(컷) → 한자리 촬영의 지루함을 덜어 준다",
    "numbers": "자막 속 숫자를 노란색으로, 그래프 막대 끝에 숫자 → 숫자가 한눈에 들어온다",
    "denoise": "목소리 밑에 깔린 바닥 소음(에어컨·컴퓨터 팬·웅웅거림)을 깎기 → 레퍼런스보다 깨끗한 소리",
    "photo_drift": "사진 장면이 레퍼런스보다 1.6배 빠르게 다가가고 가장자리를 살짝 어둡게 → 사진도 살아 움직인다",
}


def with_plus(look: dict) -> dict:
    """스타일에 '더 개선된 방식'을 얹은 사본. 회원이 고른 항목만(plus.items, 없으면 전부)."""
    st = json.loads(json.dumps(look))
    p = st.get("plus") if isinstance(st.get("plus"), dict) else {}
    items = p.get("items") or list(PLUS)
    hl = ((st.get("emphasis") or {}).get("highlight")) or "#F5B82E"
    if "keyword_pop" in items:
        st.setdefault("emphasis", {})["pop_keys"] = True
    if "face_zoom" in items:
        st["zoom"] = {**(st.get("zoom") or {}), "face": True}
    if "breath" in items:
        br0 = (st.get("zoom") or {}).get("breath")
        if isinstance(br0, dict) and br0.get("per_min"):  # 레퍼런스에서 잰 확대가 있으면 그 1.5배 자주(감독판 200% 원칙)
            st["zoom"] = {**(st.get("zoom") or {}), "breath": {**br0, "per_min": round(float(br0["per_min"]) * 1.5, 2)}}
        else:
            st["zoom"] = {**(st.get("zoom") or {}), "breath": {"every": 3, "scale": 1.1}}
    if "denoise" in items:
        st["audio"] = {**(st.get("audio") or {}), "denoise": True}
    if "photo_drift" in items:
        b = st.get("broll") if isinstance(st.get("broll"), dict) else {}
        st["broll"] = {**b, "photo_zoom": round(max(0.03, float(b.get("photo_zoom") or 0) * 1.6), 4)}
    if "numbers" in items:
        st.setdefault("subtitle", {}).setdefault("highlight_numbers", hl)
        st["mg"] = {**(st.get("mg") or {}), "values": True}
    return st


def _by_alias(name: str) -> dict | None:
    for p in styles_dir().glob("*/style.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if safe(name) in [safe(a) for a in d.get("aliases") or []]:
            return d
    return None


def rename(old: str, new: str) -> str:
    """편집 스타일 이름 바꾸기(폴더·style.json·기본 스타일 설정). 예전 이름은 aliases에 남겨 지난 영상도 그대로 고칠 수 있게."""
    from . import run as R
    src, n = styles_dir() / safe(old), safe(new)
    if not (src / "style.json").exists():
        raise ValueError(f"'{old}' 스타일을 찾지 못했어요.")
    if not str(new).strip():
        raise ValueError("새 이름을 넣어 주세요.")
    if n in ("유잡스 기본", "깔끔 자막"):
        raise ValueError(f"'{n}'은 콘봇 기본 스타일 이름이라 쓸 수 없어요.")
    dst = styles_dir() / n
    if dst.exists() and dst != src:
        raise ValueError(f"'{n}' 스타일이 이미 있어요. 다른 이름으로 해 주세요.")
    d = json.loads((src / "style.json").read_text(encoding="utf-8"))
    d["aliases"] = sorted(set((d.get("aliases") or []) + [d.get("name") or old]) - {n})
    d["name"] = n
    (src / "style.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    if dst != src:
        src.rename(dst)
    st = R.load_settings()
    if st.get("edit_style") in (old, safe(old)):
        st["edit_style"] = n
        R.save_settings(st)
    return n


def remove(name: str) -> str:
    """편집 스타일 지우기: 폴더를 휴지통으로 옮긴다(맥은 휴지통, 그 밖엔 '유잡스 기획/휴지통'). 되살릴 수 있게 바로 지우지 않는다."""
    import shutil
    import sys
    from . import run as R
    from .engine import HOME
    src = styles_dir() / safe(name)
    if not (src / "style.json").exists():
        raise ValueError(f"'{name}' 스타일을 찾지 못했어요.")
    if sys.platform == "darwin" or sys.platform.startswith("win"):
        R._to_trash(src)  # 초기화와 같은 방법(맥 휴지통·윈도우 휴지통)
        where = "휴지통"
    else:
        trash = HOME / "휴지통"
        trash.mkdir(parents=True, exist_ok=True)
        dst, k = trash / f"편집 스타일 - {src.name}", 2
        while dst.exists():
            dst, k = trash / f"편집 스타일 - {src.name} {k}", k + 1
        shutil.move(str(src), str(dst))
        where = str(trash)
    st = R.load_settings()
    if st.get("edit_style") in (name, safe(name)):
        st.pop("edit_style", None)
        R.save_settings(st)
    return where


def list_styles() -> list[dict]:
    out = []
    for p in sorted(styles_dir().glob("*/style.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({"name": d.get("name") or p.parent.name, "source": d.get("source_url", ""),
                        "folder": str(p.parent), "updated": int(p.stat().st_mtime)})
        except (OSError, ValueError):
            continue
    return out


def sound_picture(src: Path, events: list[tuple[float, str]], out: Path, ffmpeg_bin: str = "ffmpeg") -> Path:
    """장면마다 앞 1초~뒤 2초의 소리를 그림으로(위: 전체 소리, 아래: 1500Hz 아래 낮은 소리 확대). 하늘색 선 = 장면 시작.
    Claude가 효과음이 있는지·어떤 종류인지 눈으로 보는 용도:
    짧고 가로로 좁은 밝은 덩어리(한 음) = '뽁'(pop) / 잡음이 넓게 터진 뒤 2초쯤 아래로 길게 꼬리 = '쾅'(boom) /
    점점 밝아지는 잡음 = '휙'(whoosh) / 말소리(가로 줄무늬)만 있으면 효과음 없음."""
    import subprocess as sp
    from PIL import Image, ImageDraw, ImageFont
    sr = 32000
    raw = sp.run([ffmpeg_bin, "-v", "error", "-i", str(src), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    try:
        fnt = ImageFont.truetype(str(Path(__file__).resolve().parents[1] / "ui" / "fonts" / "Pretendard-Bold.otf"), 20)
    except OSError:
        fnt = ImageFont.load_default()
    cols, w, h1, h2 = 3, 520, 150, 110
    rows = (len(events) + cols - 1) // cols
    im = Image.new("RGB", (cols * (w + 12) + 12, rows * (h1 + h2 + 46) + 14), (15, 15, 15))
    d = ImageDraw.Draw(im)

    def band(t0, t1, n_fft, hop, fmax, hh):
        a = x[max(0, int(t0 * sr)):int(t1 * sr)]
        if len(a) < n_fft:
            a = np.pad(a, (0, n_fft - len(a) + 1))
        fr = np.lib.stride_tricks.sliding_window_view(a, n_fft)[::hop] * np.hanning(n_fft)
        S = 20 * np.log10(np.abs(np.fft.rfft(fr, axis=1)) + 1e-6).T
        S = S[np.fft.rfftfreq(n_fft, 1 / sr) < fmax]
        S = np.clip((S - (S.max() - 65)) / 65, 0, 1)[::-1]
        g = Image.fromarray((S * 255).astype(np.uint8)).resize((w, hh))
        return Image.merge("RGB", [g.point(lambda v: min(255, int(v * 1.3))), g, g.point(lambda v: v // 2)])
    for k, (t, what) in enumerate(events):
        X = 12 + (k % cols) * (w + 12)
        Y = 10 + (k // cols) * (h1 + h2 + 46)
        d.text((X, Y), f"{t:.1f}초  {what}", font=fnt, fill=(235, 235, 235))
        im.paste(band(t - 1, t + 2, 1024, 160, 12000, h1), (X, Y + 28))
        im.paste(band(t - 1, t + 2, 2048, 128, 1500, h2), (X, Y + 30 + h1))
        d.line((X + w / 3, Y + 28, X + w / 3, Y + 30 + h1 + h2), fill=(0, 220, 255), width=2)
    im.save(out, quality=88)
    return out
