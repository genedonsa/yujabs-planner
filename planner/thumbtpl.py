"""회원이 고른 '레퍼런스 썸네일'을 재서 템플릿으로 저장하고, 기획안 문구·회원 사진으로 같은 모양의 썸네일을 만든다.

나누는 일
- Claude: 레퍼런스를 눈으로 보고 대략의 상자(글줄·강조 상자·띠·얼굴·라벨)와 역할·의미(누가, 왜, 제목과의 관계)를 적는다.
- 이 코드: 그 상자 안을 픽셀로 재서 정확한 값으로 바꾼다 — 글자 잉크 높이·위치, 글자색·테두리색, 획 굵기(→ 글꼴 굵기),
  자간, 강조 상자·띠의 색과 높이. 그리고 그 값 그대로 회원 문구를 그린다(글자 수가 늘면 크기를 줄이고 알려 줌,
  인물과 겹치면 옮기거나 줄임).
좌표는 모두 0~1(가로 1280, 세로 720 기준 비율).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 1280, 720
FONT_DIR = Path(__file__).resolve().parents[1] / "ui" / "fonts"
GOTHIC = [("Pretendard-Light.otf", 300), ("Pretendard-Regular.otf", 400), ("Pretendard-Medium.otf", 500),
          ("Pretendard-SemiBold.otf", 600), ("Pretendard-Bold.otf", 700), ("Pretendard-ExtraBold.otf", 800),
          ("Pretendard-Black.otf", 900)]
FAMILY = {"display": "BlackHanSans-Regular.ttf", "round": "Jua-Regular.ttf",
          "serif": "NanumMyeongjo-ExtraBold.ttf", "pen": "NanumPenScript-Regular.ttf"}
FONT_LABEL = {"display": "블랙한산스(두꺼운 제목체)", "round": "주아(둥근 글씨)", "serif": "나눔명조 ExtraBold(명조)",
              "pen": "나눔펜(손글씨)"}
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"


def font_path(name: str) -> str:
    """'gothic-800' · 'display' · 'Pretendard-Bold.otf' 어느 쪽이든 실제 파일 경로로."""
    if name in FAMILY:
        name = FAMILY[name]
    m = re.fullmatch(r"gothic-(\d{3})", name or "")
    if m:
        name = min(GOTHIC, key=lambda g: abs(g[1] - int(m[1])))[0]
    p = FONT_DIR / name
    return str(p if p.exists() else FONT_DIR / "Pretendard-Bold.otf")


def font_label(name: str) -> str:
    m = re.fullmatch(r"gothic-(\d{3})", name or "")
    if m:
        return f"프리텐다드 {dict((w, f.split('-')[1][:-4]) for f, w in GOTHIC)[int(m[1])]}"
    return FONT_LABEL.get(name, name)


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path(name), max(6, int(size)))


# ---------- 픽셀 재기 ----------
def _rgb(img) -> np.ndarray:
    return np.asarray(img.convert("RGB").resize((W, H)) if img.size != (W, H) else img.convert("RGB")).astype(np.int32)


def _px(box):
    x0, y0, x1, y1 = box
    return int(round(x0 * W)), int(round(y0 * H)), int(round(x1 * W)), int(round(y1 * H))


def _hex(c) -> str:
    return "#%02X%02X%02X" % tuple(int(v) for v in c[:3])


def _cdist(a: np.ndarray, c) -> np.ndarray:
    return np.sqrt(((a - np.asarray(c[:3], dtype=np.int32)) ** 2).sum(-1))


def _mode_color(a: np.ndarray):
    """가장 많이 나오는 색(16단계로 묶어 센 뒤, 그 묶음의 중앙값)."""
    q = (a.reshape(-1, 3) // 16)
    keys, cnt = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    k = keys[cnt.argmax()]
    sel = a.reshape(-1, 3)[(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]) == k]
    return np.median(sel, 0)


def _dist(mask: np.ndarray) -> np.ndarray:
    """가장자리까지 몇 칸인지(체스판 거리) — 획 굵기·안쪽 픽셀 고르기에 쓴다."""
    d = np.zeros(mask.shape, np.int32)
    cur = mask.copy()
    k = 0
    while cur.any() and k < 120:
        k += 1
        d[cur] = k
        p = np.pad(cur, 1)
        cur = cur & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return d


def stroke_ratio(mask: np.ndarray, ink_h: float) -> float:
    """획 굵기 ÷ 글자 높이. 거리 지도의 '능선'(주변보다 크거나 같은 점) 값의 중앙값 × 2."""
    d = _dist(mask)
    if not d.any() or ink_h <= 0:
        return 0.0
    p = np.pad(d, 1)
    mx = np.max([p[i:i + d.shape[0], j:j + d.shape[1]] for i in range(3) for j in range(3)], axis=0)
    ridge = d[(d >= mx) & (d > 0)]
    return float(2 * np.median(ridge) / ink_h) if len(ridge) else 0.0


def _ink_rows(mask: np.ndarray):
    rows = mask.sum(1)
    if rows.max() == 0:
        return None
    on = rows > rows.max() * 0.03
    runs, i = [], 0
    while i < len(on):  # 이어진 줄 묶음 중 잉크가 가장 많은 것(위아래 다른 글줄의 끝자락 빼기)
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            runs.append([i, j])
            i = j
        else:
            i += 1
    best = max(runs, key=lambda r: rows[r[0]:r[1]].sum())
    merged = [best]
    for r in runs:  # 큰 묶음 바로 옆(글자 높이의 15% 안)에 붙은 작은 조각(점·따옴표)은 합친다
        if r is not best and (abs(r[1] - best[0]) < .15 * (best[1] - best[0]) or abs(r[0] - best[1]) < .15 * (best[1] - best[0])):
            merged.append(r)
    ys = np.arange(min(r[0] for r in merged), max(r[1] for r in merged))
    cols = np.where(mask[ys[0]:ys[-1] + 1].any(0))[0]
    return cols[0], ys[0], cols[-1] + 1, ys[-1] + 1


def _render_mask(text: str, font: str, size: int, tracking: float = 0.0):
    """글자를 흰 바탕 없이 그려 잉크 마스크와 상자를 돌려준다(측정과 같은 방법으로 비교하려고)."""
    f = _font(font, size)
    cv = Image.new("L", (int(size * (len(text) + 2) * 1.3), int(size * 2)), 0)
    d = ImageDraw.Draw(cv)
    x = size * 0.5
    for ch in text:
        d.text((x, size * 0.4), ch, font=f, fill=255)
        x += d.textlength(ch, font=f) + tracking * size
    m = np.asarray(cv) > 128
    return m, _ink_rows(m)


def _size_for(text: str, font: str, ink_px: float) -> int:
    probe = re.sub(r"[\s,.·]", "", text) or text
    size = max(8, int(ink_px * 1.3))
    for _ in range(3):
        _, b = _render_mask(probe, font, size)
        if not b:
            break
        size = max(6, int(round(size * ink_px / max(1, b[3] - b[1]))))
    return size


def _kmeans(px: np.ndarray, k: int = 6, it: int = 10) -> np.ndarray:
    """색 묶기(결정적): 가장 먼 색부터 차례로 중심으로 잡고 몇 번 다듬는다."""
    px = px.reshape(-1, 3).astype(np.float32)
    if len(px) > 6000:
        px = px[:: len(px) // 6000]
    cs = [np.median(px, 0)]
    for _ in range(k - 1):
        dd = np.min([((px - c) ** 2).sum(1) for c in cs], 0)
        if dd.max() < 30 ** 2:
            break
        cs.append(px[dd.argmax()])
    cs = np.array(cs)
    for _ in range(it):
        lab = np.argmin([((px - c) ** 2).sum(1) for c in cs], 0)
        cs = np.array([np.median(px[lab == i], 0) if (lab == i).any() else cs[i] for i in range(len(cs))])
    return cs


def _textlike(crop: np.ndarray, c, inner: tuple, box_h: float, exclude=()):
    """색 c가 '글자'처럼 생겼는지 점수: 상자 가로를 고르게 덮고, 획이 가늘고, 너무 꽉 차지도 비지도 않음."""
    m = _cdist(crop, c) < 48
    for e in exclude:
        if _cdist(np.asarray([c]), e)[0] < 110:
            return 0.0, m
    ix0, iy0, ix1, iy1 = inner
    mi = m[iy0:iy1, ix0:ix1]
    if mi.sum() < 30:
        return 0.0, m
    fill = mi.mean()
    spread = mi.any(0).mean()
    d = _dist(mi)
    thick = np.percentile(d[mi], 95) / max(1, box_h)
    thin = 1.0 if thick < .12 else max(0.0, 1 - (thick - .12) * 8)
    ok = 1.0 if .06 < fill < .7 else .2
    # 바탕은 상자 좌우 바깥까지 이어지고, 글자는 상자 안에 갇혀 있다(위아래는 이웃 글줄이 들어올 수 있어 안 본다)
    side = np.concatenate([m[iy0:iy1, :max(1, ix0)].ravel(), m[iy0:iy1, min(m.shape[1] - 1, ix1):].ravel()])
    outside = side.mean() if side.size else 0
    ratio = outside / max(1e-3, fill)
    return float(spread * thin * ok * max(0.0, 1 - ratio) ** 2), m


def measure_text(a: np.ndarray, t: dict, bg_of, ignore=()) -> dict:
    """글줄 하나: 대략의 상자 → 잉크 상자·색·테두리·굵기·자간."""
    x0, y0, x1, y1 = _px(t["box"])
    pad = int(0.012 * W)
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    crop = a[Y0:Y1, X0:X1]
    inner = (x0 - X0, y0 - Y0, x1 - X0, y1 - Y0)
    out = dict(t)
    segs = t.get("segments")
    text = "".join(s[0] for s in segs) if segs else t.get("text", "")
    excl = [np.asarray(c) for c in bg_of(X0, Y0, X1, Y1)]
    cs = _kmeans(crop[inner[1]:inner[3], inner[0]:inner[2]])

    def best_in(sub_inner):
        """글자 같은 색 중 위쪽 점수 묶음에서, 상자를 가장 많이 채우는 색(테두리보다 속 글자색)."""
        sc = [(_textlike(crop, c, sub_inner, y1 - y0, excl), c) for c in cs]
        top = max(z[0][0] for z in sc)
        ix0, iy0, ix1, iy1 = sub_inner
        good = [z for z in sc if top and z[0][0] >= .6 * top] or sc
        (score, m), c = max(good, key=lambda z: z[0][1][iy0:iy1, ix0:ix1].mean())
        return score, m, c

    def hint_of(v):
        v = v[0] if isinstance(v, list) else v
        return np.asarray(_rgb_of(v)) if isinstance(v, str) and v.startswith("#") else None

    def nearest(h, sub_inner):
        """Claude가 눈으로 본 대략의 색(h)에 가장 가까운, 이 구간에 실제로 있는 색."""
        ix0, iy0, ix1, iy1 = sub_inner
        ok = []
        for c in cs:
            m = _cdist(crop, c) < 48
            if m[iy0:iy1, ix0:ix1].any(0).mean() > .25:
                ok.append(c)
        return min(ok or list(cs), key=lambda c: _cdist(np.asarray([c]), h)[0])

    if t.get("color"):
        colors = [np.asarray(_rgb_of(t["color"]))]
    elif segs:  # 색이 다른 조각: 글자 수 비율로 가로를 나눠 조각마다 색
        hints = [hint_of(sg[1]) for sg in segs]
        sc = [_textlike(crop, c, inner, y1 - y0, excl) for c in cs]
        top = max(z[0] for z in sc)
        m0 = np.zeros(crop.shape[:2], bool)
        for z, c in zip(sc, cs):
            if (top and z[0] > .25 * top) or any(h is not None and _cdist(np.asarray([c]), h)[0] < 90 for h in hints):
                m0 |= z[1]
        cols = np.where(m0[inner[1]:inner[3], inner[0]:inner[2]].any(0))[0]
        lo, hi = inner[0] + (cols[0] if len(cols) else 0), inner[0] + (cols[-1] + 1 if len(cols) else inner[2] - inner[0])
        n = [len(re.sub(r"\s", "", sg[0])) or 1 for sg in segs]
        cuts = np.cumsum([0] + n) / sum(n)
        like = [(z, c) for z, c in zip(sc, cs) if top and z[0] > .25 * top]
        colors = []
        for i in range(len(segs)):
            a0, a1 = int(lo + (hi - lo) * cuts[i]), int(lo + (hi - lo) * cuts[i + 1])
            a1 = max(a0 + 2, a1)
            sub = (a0, inner[1], a1, inner[3])
            if hints[i] is not None:
                colors.append(nearest(hints[i], sub))
            else:
                colors.append(max(like, key=lambda zc: zc[0][1][inner[1]:inner[3], a0:a1].sum())[1] if like else cs[0])
    elif hint_of(t.get("color_hint")) is not None:
        colors = [nearest(hint_of(t["color_hint"]), inner)]
    else:
        colors = [best_in(inner)[2]]
    keep = np.zeros(crop.shape[:2], bool)
    keep[inner[1]:inner[3], max(0, inner[0] - pad):inner[2] + pad] = True
    for ig in ignore:  # 재생 시간 상자 등 글자가 아닌 곳
        bx0_, by0_, bx1_, by1_ = _px(ig)
        keep[max(0, by0_ - Y0):max(0, by1_ - Y0), max(0, bx0_ - X0):max(0, bx1_ - X0)] = False
    core = np.zeros_like(keep)
    for c in colors:
        core |= _cdist(crop, c) < 40
    around = keep & ~core
    bgc = np.median(crop[around], 0) if around.any() else np.zeros(3)
    fill = np.zeros_like(keep)
    for c in colors:  # 글자색과 바탕색의 딱 중간에서 자른다(글자를 그릴 때와 같은 기준)
        thr = float(np.clip(_cdist(np.asarray([c]), bgc)[0] * .5, 40, 140))
        fill |= _cdist(crop, c) < thr
    fill &= keep
    b = _ink_rows(fill)
    if not b:
        out["warn"] = "상자 안에서 글자를 못 찾았어요. 상자를 다시 잡거나 color를 직접 적어 주세요."
        return out
    bx0, by0, bx1, by1 = b
    ink_h = by1 - by0
    al = t.get("align", "l")
    left, right = (X0 + bx0) / W, (X0 + bx1) / W
    out.update(ink_h=round(ink_h / H, 4), top=round((Y0 + by0) / H, 4),
               x=round(left if al == "l" else right if al == "r" else (left + right) / 2, 4),
               ink_w=round(right - left, 4), align=al)
    if segs:
        out["segments"] = [[s[0], _hex(c) if not isinstance(s[1], list) else [_hex(c), s[1][1]]]
                           for s, c in zip(segs, colors)]
    else:
        out["color"] = _hex(colors[0])
    # 테두리: 글자 바로 바깥 고리가 한 가지 색으로 고르게 둘러싸고, 그보다 바깥과는 다른 색이면
    if "stroke" not in t:
        def grown(k):
            p_ = np.pad(fill, k)
            g = np.zeros_like(fill)
            for i in range(0, 2 * k + 1, max(1, k // 2)):
                for j in range(0, 2 * k + 1, max(1, k // 2)):
                    g |= p_[i:i + fill.shape[0], j:j + fill.shape[1]]
            return g
        prev, rc, px_w = fill, None, 0
        for k in range(1, 12):
            gk = grown(k)
            ring = gk & ~prev & keep
            if ring.sum() < 20:
                break
            if rc is None:
                rc = np.median(crop[ring], 0)
                if _cdist(np.asarray([rc]), colors[0])[0] < 90:
                    break
            if (_cdist(crop[ring], rc) < 50).mean() < .6:
                break
            px_w, prev = k, gk
        if px_w >= 2 and rc is not None:
            outer = grown(px_w + 6) & ~grown(px_w + 2) & keep
            if outer.sum() and (_cdist(crop[outer], rc) < 50).mean() < .5:
                out["stroke"] = round(px_w / max(1.0, ink_h * 1.3), 3)
                out["stroke_color"] = _hex(rc)
    if "stroke" not in out and t.get("outline"):
        # 어두운 바탕 위 검은 테두리처럼 픽셀로는 안 보이는 테두리: Claude가 본 색 + 보통 두께(글자 크기의 6% — 미리캔버스 기본 테두리와 같은 비율)
        out["stroke"] = float(t.get("outline_w", .06))
        out["stroke_color"] = t["outline"] if isinstance(t["outline"], str) else "#000000"
        out["stroke_from"] = "눈으로 본 값"
    # 굵기: 같은 글자를 굵기별로 그려 획 굵기 비율이 가장 가까운 것
    ref_sr = stroke_ratio(fill[by0:by1, bx0:bx1], ink_h)
    fam = t.get("font", "gothic")
    probe = re.sub(r"\s", "", text)[:14] or "가나다라마바사"
    if fam == "gothic" and not re.fullmatch(r"gothic-\d{3}", t.get("font_fixed", "")):
        best = None
        for fn, w in GOTHIC:
            sz = _size_for(probe, f"gothic-{w}", ink_h)
            m, bb = _render_mask(probe, f"gothic-{w}", sz)
            sr = stroke_ratio(m[bb[1]:bb[3], bb[0]:bb[2]], bb[3] - bb[1]) if bb else 0
            if best is None or abs(sr - ref_sr) < best[0]:
                best = (abs(sr - ref_sr), w, sr)
        out["font"] = f"gothic-{best[1]}"
        out["stroke_h"] = {"레퍼런스": round(ref_sr, 3), "고른 글꼴": round(best[2], 3)}
    elif fam == "gothic":
        out["font"] = t["font_fixed"]
    # 자간: 원문을 자간 0으로 그렸을 때 폭과 실제 폭의 차이
    if text and "tracking" not in t:
        sz = _size_for(text, out["font"], ink_h)
        _, bb = _render_mask(text, out["font"], sz)
        n = len(text) - 1
        if bb and n > 0:
            out["tracking"] = round(float(np.clip(((bx1 - bx0) - (bb[2] - bb[0])) / n / sz, -0.07, 0.12)), 3)
    out["chars"] = len(re.sub(r"\s", "", text))
    out.pop("box", None)
    return out


def _rgb_of(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def measure_band(a: np.ndarray, box) -> dict:
    """색 띠·강조 상자: 가장 흔한 색, 그 색이 60% 이상인 줄·칸으로 위아래·좌우를 다시 잡는다."""
    x0, y0, x1, y1 = _px(box)
    pad = int(0.02 * H)
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    inner = a[y0:y1, x0:x1]
    ey, ex = max(1, (y1 - y0) // 10), max(1, (x1 - x0) // 20)  # 가장자리 고리(가운데 글자 빼고)
    ring = np.concatenate([inner[:ey].reshape(-1, 3), inner[-ey:].reshape(-1, 3), inner[:, :ex].reshape(-1, 3), inner[:, -ex:].reshape(-1, 3)])
    c = _mode_color(ring)
    m = _cdist(a[Y0:Y1, X0:X1], c) < 40
    rows = np.where(m.mean(1) > 0.5)[0]
    cols = np.where(m.mean(0) > 0.5)[0]
    if len(rows) and len(cols):
        box = [(X0 + cols[0]) / W, (Y0 + rows[0]) / H, (X0 + cols[-1] + 1) / W, (Y0 + rows[-1] + 1) / H]
    return {"x0": round(box[0], 4), "y0": round(box[1], 4), "x1": round(box[2], 4), "y1": round(box[3], 4), "color": _hex(c)}


def refine(ref_img: Path, rough: dict) -> dict:
    """Claude가 잡은 대략의 상자(rough) → 정확한 템플릿."""
    im = Image.open(ref_img)
    im = ImageOps.fit(im.convert("RGB"), (W, H)) if abs(im.width / im.height - 16 / 9) > 0.02 else im.convert("RGB").resize((W, H))
    a = _rgb(im)
    tpl = {k: v for k, v in rough.items() if k not in ("texts", "bands", "tags", "ignore")}
    tpl["bands"] = [dict(measure_band(a, b["box"]), **{k: v for k, v in b.items() if k != "box"}) for b in rough.get("bands", [])]
    hls = []
    for t in rough.get("texts", []):
        if t.get("highlight"):
            hb = measure_band(a, t["highlight"])
            hls.append(hb)

    def bg_of(X0, Y0, X1, Y1):  # 이 상자와 겹치는 띠·강조 상자 색은 글자색 후보에서 뺀다
        out = []
        for b in tpl["bands"] + hls:
            bx0, by0, bx1, by1 = _px((b["x0"], b["y0"], b["x1"], b["y1"]))
            ov = max(0, min(bx1, X1) - max(bx0, X0)) * max(0, min(by1, Y1) - max(by0, Y0))
            if ov > .35 * (X1 - X0) * (Y1 - Y0):
                out.append(_rgb_of(b["color"]))
        return out

    texts = []
    for t in rough.get("texts", []):
        mt = measure_text(a, t, bg_of, rough.get("ignore", []))
        if t.get("highlight"):
            hb = measure_band(a, t["highlight"])
            mt["hl"] = hb
            mt.pop("highlight", None)
            if mt.get("segments"):  # 강조 상자 색은 잰 값으로
                mt["segments"] = [[sg[0], [sg[1][0], hb["color"]]] if isinstance(sg[1], list) else sg for sg in mt["segments"]]
        texts.append(mt)
    tpl["texts"] = texts
    tags = []
    for g in rough.get("tags", []):
        b = measure_band(a, g["box"])
        tags.append(dict(g, box=[b["x0"], b["y0"], b["x1"], b["y1"]], bg=g.get("bg") or b["color"]))
    tpl["tags"] = tags
    tpl["stickers"] = [dict(g, box=[round(float(v), 4) for v in g["box"]]) for g in rough.get("stickers", [])]
    bgk = tpl.setdefault("background", {"kind": "photo"})
    if bgk.get("kind") == "solid" and not bgk.get("color"):
        bgk["color"] = _hex(_mode_color(a))
    rights = [t["x"] + (t["ink_w"] if t.get("align") == "l" else 0) for t in texts if "ink_w" in t]
    if rough.get("block_right") is True and rights:
        tpl["block_right"] = round(max(rights), 4)
    return tpl


# ---------- 그리기 ----------
def _ink(f, s, tr, d):
    x = 0
    X0 = Y0 = 1e9
    X1 = Y1 = -1e9
    for ch in s:
        if ch.strip():
            b = f.getbbox(ch)
            X0, Y0, X1, Y1 = min(X0, x + b[0]), min(Y0, b[1]), max(X1, x + b[2]), max(Y1, b[3])
        x += d.textlength(ch, font=f) + tr
    return X0, Y0, X1, Y1


def _layout(t: dict, d) -> dict:
    """글자 크기·위치 계산(그리지는 않음)."""
    segs = t.get("segments") or [[t["text"], t.get("color", "#FFFFFF")]]
    full = "".join(s[0] for s in segs)
    hfull = re.sub(r"[,.·\s]", "", full) or full
    trk = t.get("tracking", 0)
    size = 200
    for _ in range(3):
        f = _font(t["font"], size)
        X0, Y0, X1, Y1 = _ink(f, hfull, trk * size, d)
        size = max(8, int(size * t["ink_h"] * H / max(1, Y1 - Y0)))
    scale = 1.0
    maxw = t.get("max_w")
    f = _font(t["font"], size)
    X0, Y0, X1, Y1 = _ink(f, full, trk * size, d)
    if maxw and X1 - X0 > maxw * W:
        scale = maxw * W / (X1 - X0)
        size = max(8, int(size * scale))
        f = _font(t["font"], size)
    tr = trk * size
    X0, _, X1, _ = _ink(f, full, tr, d)
    Y0, Y1 = _ink(f, hfull, tr, d)[1], _ink(f, hfull, tr, d)[3]
    al = t.get("align", "l")
    ox = t["x"] * W - (X0 if al == "l" else X1 if al == "r" else (X0 + X1) / 2)
    oy = t["top"] * H - Y0 + (t["ink_h"] * H - (Y1 - Y0)) / 2 * (scale < 1)
    return {"segs": segs, "f": f, "size": size, "tr": tr, "ox": ox, "oy": oy, "scale": scale,
            "ink": [(ox + X0) / W, (oy + Y0) / H, (ox + X1) / W, (oy + Y1) / H]}


def draw_text(cv: Image.Image, t: dict, L: dict | None = None) -> dict:
    d = ImageDraw.Draw(cv)
    L = L or _layout(t, d)
    f, size, tr, ox, oy = L["f"], L["size"], L["tr"], L["ox"], L["oy"]
    sw = int(round(size * t.get("stroke", 0)))
    if t.get("shadow"):
        sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        x = ox
        for seg, _ in L["segs"]:
            for ch in seg:
                sd.text((x + size * .03, oy + size * .05), ch, font=f, fill=(0, 0, 0, int(255 * t.get("shadow_a", .6))),
                        stroke_width=sw, stroke_fill=(0, 0, 0, 200))
                x += d.textlength(ch, font=f) + tr
        cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(max(1, size * .06))))
        d = ImageDraw.Draw(cv)
    x = ox
    hl = t.get("hl")
    L["seg_x"] = []
    for seg, col in L["segs"]:
        L["seg_x"].append(x)
        if isinstance(col, list):
            col, hlc = col
            sx0, _, sx1, _ = _ink(f, seg, tr, d)
            px = size * t.get("hl_pad", .13)
            y0, y1 = (hl["y0"], hl["y1"]) if hl else (L["ink"][1] - .02, L["ink"][3] + .02)
            d.rectangle((x + sx0 - px, y0 * H, x + sx1 + px, y1 * H), fill=hlc)
            L.setdefault("hl_rects", []).append(((x + sx0 - px, y0 * H, x + sx1 + px, y1 * H), hlc))
        for ch in seg:
            d.text((x, oy), ch, font=f, fill=col, stroke_width=sw, stroke_fill=t.get("stroke_color", "#000000"))
            x += d.textlength(ch, font=f) + tr
    return L


FLAGS = {  # 간단한 국기(라벨 안 작은 칸). 없는 나라는 글자만.
    "jp": lambda d, b: (d.rectangle(b, fill="#FFFFFF"), d.ellipse(_circle(b, .3), fill="#BC002D")),
    "kr": lambda d, b: (d.rectangle(b, fill="#FFFFFF"), d.pieslice(_circle(b, .3), 180, 360, fill="#CD2E3A"),
                        d.pieslice(_circle(b, .3), 0, 180, fill="#0047A0")),
    "th": lambda d, b: _stripes(d, b, ["#A51931", "#F4F5F8", "#2D2A4A", "#2D2A4A", "#F4F5F8", "#A51931"]),
    "vn": lambda d, b: (d.rectangle(b, fill="#DA251D"), d.ellipse(_circle(b, .22), fill="#FFFF00")),
    "id": lambda d, b: _stripes(d, b, ["#CE1126", "#FFFFFF"]),
    "de": lambda d, b: _stripes(d, b, ["#000000", "#DD0000", "#FFCE00"]),
    "fr": lambda d, b: _vstripes(d, b, ["#0055A4", "#FFFFFF", "#EF4135"]),
    "it": lambda d, b: _vstripes(d, b, ["#009246", "#FFFFFF", "#CE2B37"]),
    "us": lambda d, b: (_stripes(d, b, ["#B22234", "#FFFFFF"] * 3 + ["#B22234"]),
                        d.rectangle((b[0], b[1], b[0] + (b[2] - b[0]) * .42, b[1] + (b[3] - b[1]) * .55), fill="#3C3B6E")),
}


def _circle(b, r):
    cx, cy, h = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[3] - b[1]
    return (cx - h * r * 1.6, cy - h * r * 1.6, cx + h * r * 1.6, cy + h * r * 1.6)


def _stripes(d, b, cols):
    h = (b[3] - b[1]) / len(cols)
    for i, c in enumerate(cols):
        d.rectangle((b[0], b[1] + i * h, b[2], b[1] + (i + 1) * h), fill=c)


def _vstripes(d, b, cols):
    w = (b[2] - b[0]) / len(cols)
    for i, c in enumerate(cols):
        d.rectangle((b[0] + i * w, b[1], b[0] + (i + 1) * w, b[3]), fill=c)


def draw_tag(cv: Image.Image, g: dict) -> None:
    d = ImageDraw.Draw(cv)
    x0, y0, _, y1 = g["box"]
    h = (y1 - y0) * H
    x, y = x0 * W, y0 * H
    f = _font(g.get("font", "gothic-700"), int(h * .62))
    fw = h * 1.05 if g.get("flag") in FLAGS else 0
    tw = d.textlength(g.get("text", ""), font=f)
    d.rectangle((x, y, x + fw + tw + h * (.55 if fw else .5), y + h), fill=g.get("bg", "#111111"))
    if fw:
        FLAGS[g["flag"]](d, (x + h * .18, y + h * .22, x + h * .18 + fw - h * .1, y + h * .78))
    d.text((x + (fw + h * .3 if fw else h * .25), y + h / 2), g.get("text", ""), font=f, fill=g.get("fg", "#FFFFFF"), anchor="lm")


def background(spec: dict, photo: Path | None, guide: str = "", dark_text: bool = False) -> Image.Image:
    if spec.get("kind") == "solid" or photo is None:
        im = Image.new("RGB", (W, H), spec.get("color") or ("#D9DCE1" if dark_text else "#3A3D44"))
        if photo is None and spec.get("kind") != "solid":
            d = ImageDraw.Draw(im)
            d.rectangle((0, 0, W - 1, H - 1), outline="#8A8F99", width=6)
            if guide:
                d.text((W / 2, H * .93), f"배경 사진 자리: {guide}"[:60], font=_font("gothic-500", 26), fill="#5A5F69" if dark_text else "#C9CDD4", anchor="mm")
    else:
        im = ImageOps.fit(Image.open(photo).convert("RGB"), (W, H), centering=tuple(spec.get("focus", (.5, .5))))
        if spec.get("blur"):
            im = im.filter(ImageFilter.GaussianBlur(spec["blur"]))
        if spec.get("darken"):
            k = 1 - float(spec["darken"])
            im = Image.eval(im, lambda v: int(v * k))
    if spec.get("vignette"):
        m = Image.new("L", (W, H), 0)
        dd = ImageDraw.Draw(m)
        cx, cy = spec["vignette"]
        for r in range(1000, 0, -8):
            dd.ellipse((cx * W - r, cy * H - r * .75, cx * W + r, cy * H + r * .75), fill=int(255 * max(0, 1 - r / 900)))
        im = Image.composite(im, Image.eval(im, lambda v: int(v * .45)), m.filter(ImageFilter.GaussianBlur(40)))
    if spec.get("top_shade"):
        e0, al = spec["top_shade"]
        m = Image.new("L", (W, H), 0)
        dd = ImageDraw.Draw(m)
        for yy in range(0, int(H * e0)):
            dd.line((0, yy, W, yy), fill=int(al * (1 - yy / (H * e0))))
        im = Image.composite(Image.new("RGB", (W, H), 0), im, m)
    if spec.get("bottom_shade"):
        s0, al = spec["bottom_shade"]
        m = Image.new("L", (W, H), 0)
        dd = ImageDraw.Draw(m)
        for yy in range(int(H * s0), H):
            dd.line((0, yy, W, yy), fill=int(al * (yy - H * s0) / (H * (1 - s0))))
        im = Image.composite(Image.new("RGB", (W, H), 0), im, m)
    return im.convert("RGBA")


def place_person(cv: Image.Image, cut: Image.Image, face: list, sp: dict) -> Image.Image:
    """얼굴 기준 배치: 템플릿의 얼굴 중심·높이에 회원 사진의 얼굴을 맞춘다. 실루엣 마스크를 돌려준다."""
    fx, fy, fw, fh = face[0] * cut.width, face[1] * cut.height, face[2] * cut.width, face[3] * cut.height
    s = sp["face_h"] * H / max(1, fh)
    p = cut.resize((max(1, int(cut.width * s)), max(1, int(cut.height * s))), Image.LANCZOS)
    x, y = int(sp["face_cx"] * W - (fx + fw / 2) * s), int(sp["face_cy"] * H - (fy + fh / 2) * s)
    if sp.get("rim"):
        a = p.split()[3].filter(ImageFilter.GaussianBlur(12))
        g = Image.new("RGBA", p.size, tuple(sp["rim"]))
        g.putalpha(a)
        _paste(cv, g, x, y)
    a = p.split()[3].filter(ImageFilter.GaussianBlur(16))
    sh = Image.new("RGBA", p.size, (0, 0, 0, 0))
    sh.putalpha(a.point(lambda v: int(v * .5)))
    _paste(cv, sh, x + 12, y + 14)
    _paste(cv, p, x, y)
    m = Image.new("L", (W, H), 0)
    m.paste(p.split()[3], (x, y))
    return m


def _paste(cv, im, x, y):
    layer = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    layer.paste(im, (x, y))
    cv.alpha_composite(layer)


def _person_cols(pm: np.ndarray, y0: float, y1: float):
    rows = pm[max(0, int(y0 * H)):int(y1 * H)]
    cols = np.where(rows.any(0))[0] if rows.size else []
    return (cols[0] / W, cols[-1] / W) if len(cols) else None


def draw_stickers(cv: Image.Image, tpl: dict, mine: list | None, folder: Path | None) -> list:
    placed = []
    for k, g in enumerate(tpl.get("stickers", [])):
        v = (mine or [None] * 99)[k] if mine is not None and k < len(mine) else "keep"
        if v is None or v == "":
            continue  # 회원이 빼기로 함
        src = Path(v) if v != "keep" else (folder / g["file"] if folder and g.get("file") else None)
        if not src or not src.exists():
            continue
        x0, y0, x1, y1 = _px(g["box"])
        im = Image.open(src).convert("RGBA")
        im = ImageOps.contain(im, (max(1, x1 - x0), max(1, y1 - y0))) if v != "keep" else im.resize((x1 - x0, y1 - y0))
        if g.get("rot"):
            im = im.rotate(g["rot"], expand=True, resample=Image.BICUBIC)
        _paste(cv, im, x0 + (x1 - x0 - im.width) // 2, y0 + (y1 - y0 - im.height) // 2)
        placed.append((im, x0 + (x1 - x0 - im.width) // 2, y0 + (y1 - y0 - im.height) // 2))
    return placed


def render(tpl: dict, texts: list, out: Path, photo: Path | None = None, person: Path | None = None,
           face: list | None = None, tags: list | None = None, stickers: list | None = None, folder: Path | None = None,
           layers: bool = False) -> dict:
    """템플릿 + 회원 문구(texts: 줄마다 문자열 또는 [[조각, 색|'hl']...]) → 썸네일. 줄별 결과·경고를 돌려준다."""
    def lum(h):
        r, g, b = _rgb_of(h)
        return .3 * r + .59 * g + .11 * b
    tc = [x.get("color") or next((sg[1] for sg in x.get("segments", []) if isinstance(sg[1], str)), "#FFFFFF") for x in tpl.get("texts", [])]
    dark = bool(tc) and sum(lum(c) for c in tc) / len(tc) < 110
    cv = background(tpl.get("background", {}), photo, tpl.get("photo_guide", ""), dark)
    for b in tpl.get("bands", []):
        ImageDraw.Draw(cv).rectangle(_px((b["x0"], b["y0"], b["x1"], b["y1"])), fill=b["color"])
    pm = None
    if person is not None and tpl.get("person") and face:
        cut = Image.open(person).convert("RGBA")
        pm = np.asarray(place_person(cv, cut, face, tpl["person"])) > 40
    elif tpl.get("person") and person is None and photo is None:
        sp = tpl["person"]
        r = sp["face_h"] * H / 2
        ImageDraw.Draw(cv).ellipse((sp["face_cx"] * W - r * .8, sp["face_cy"] * H - r, sp["face_cx"] * W + r * .8,
                                    sp["face_cy"] * H + r), outline="#C9CDD4", width=5)
    d = ImageDraw.Draw(cv)
    lines = []
    warns = []
    for i, t in enumerate(tpl.get("texts", [])):
        v = texts[i] if i < len(texts) else None
        if v is None or v == "":
            continue
        tt = {k: x for k, x in t.items() if k not in ("text", "segments", "color")}
        if isinstance(v, list):  # 조각: 색 자리에 'hl'이면 템플릿 강조 상자, 'accent'면 템플릿의 두 번째 색
            base = t.get("segments") or [[t.get("text", ""), t.get("color", "#FFFFFF")]]
            cols = [s[1] for s in base]
            segs = []
            for j, (s, c) in enumerate(v):
                if c in ("hl", "accent", "main", None):
                    hlc = next((x for x in cols if isinstance(x, list)), None)
                    plain = [x for x in cols if not isinstance(x, list)]
                    c = hlc if c == "hl" and hlc else (plain[-1] if c == "accent" and plain else plain[0] if plain else "#FFFFFF")
                segs.append([s, c])
            tt["segments"] = segs
        else:
            tt["text"] = v
            tt["color"] = t.get("color") or next((s[1] for s in t.get("segments", []) if not isinstance(s[1], list)), "#FFFFFF")
        al = t.get("align", "l")
        room = (.985 - t["x"]) if al == "l" else (t["x"] - .015) if al == "r" else 2 * min(t["x"], 1 - t["x"]) - .03
        tt["max_w"] = min(room, t["ink_w"] * 1.12) if t.get("ink_w") else room
        lines.append(tt)
    # 줄 묶음 오른쪽 맞춤
    if tpl.get("block_right") and lines:
        ws = [(_layout(dict(t, x=0, align="l"), d)["ink"][2] - _layout(dict(t, x=0, align="l"), d)["ink"][0]) for t in lines]
        left = tpl["block_right"] - max(ws)
        for t in lines:
            t["x"], t["align"] = left, "l"
    rep = []
    base = cv.copy()  # 글자 없는 바탕(배경·띠·인물) — 파워포인트에서는 이 위에 글상자를 얹는다
    laid = []
    for i, t in enumerate(lines):
        L = _layout(t, d)
        if pm is not None:  # 인물과 겹치면: 왼쪽 정렬 글은 인물 오른쪽으로 밀고, 그래도 넘치면 줄인다
            pc = _person_cols(pm, L["ink"][1], L["ink"][3])
            if pc and L["ink"][0] < pc[1] + .025 and L["ink"][2] > pc[0] and t.get("align") == "l" and pc[0] < .5:
                shift = pc[1] + .025 - L["ink"][0]
                t["x"] += shift
                if L["ink"][2] + shift > .975:
                    t["max_w"] = .975 - t["x"]
                L = _layout(t, d)
        draw_text(cv, t, L)
        laid.append((t, L))
        r = {"line": i + 1, "size": L["size"], "ink": [round(v, 3) for v in L["ink"]]}
        if L["scale"] < .97:
            r["shrunk"] = round(L["scale"], 2)
            warns.append(f"{i + 1}번째 줄이 원본보다 길어서 글씨가 {int(round((1 - L['scale']) * 100))}% 작아졌어요"
                         f"(원본 {tpl['texts'][i].get('chars', '?')}자). 글자 수를 원본에 맞추면 원본과 같은 크기가 돼요.")
        ref_edge = t.get("x", .5) < .02 or t.get("x", .5) + t.get("ink_w", 0) > .98
        if (L["ink"][2] > .99 or L["ink"][0] < .01) and not ref_edge:
            warns.append(f"{i + 1}번째 줄이 화면 끝에 닿아요.")
        if pm is not None:
            pc = _person_cols(pm, L["ink"][1], L["ink"][3])
            if pc and L["ink"][0] < pc[1] and L["ink"][2] > pc[0]:
                r["overlap_person"] = True
                warns.append(f"{i + 1}번째 줄이 인물과 겹쳐요.")
        rep.append(r)
    placed = draw_stickers(cv, tpl, stickers, folder)
    for g in (tags if tags is not None else []):
        draw_tag(cv, g)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv.convert("RGB").save(out, quality=92)
    res = {"file": str(out), "lines": rep, "warnings": warns}
    if layers:  # 파워포인트로 만들 때 쓰는 층(바탕·글줄·붙임 그림·라벨)
        res["_layers"] = (base, laid, placed, tags or [])
    return res


# ---------- 파워포인트(글자를 고칠 수 있는 파일) ----------
# 파워포인트에 적을 글꼴 이름과 '굵게' 여부 — 미리캔버스 'PPTX 가져오기'에서 실제로 알아듣는 것만 (2026-12 시험).
# 미리캔버스는 프리텐다드를 Thin·보통·굵게(Bold)·Black 네 가지로만 받는다: Light·Medium·SemiBold·ExtraBold라고 적으면 보통 굵기로 바뀐다.
# 그래서 가까운 것으로 보낸다(획 굵기 비율로 보면 ExtraBold는 Black과 거의 같다).
# '굵게'(b=1)는 편집 화면에서만 조금 굵어 보이고 내려받은 그림에서는 보통 굵기로 나와서 쓰지 않는다 — SemiBold·Bold도 Black으로 보낸다
# (획 굵기 비율: 보통 .096, Bold .133, Black .156 — Bold는 보통보다 Black에 가깝다).
FONT_FAMILY = {
    "gothic-300": ("Pretendard", False), "gothic-400": ("Pretendard", False), "gothic-500": ("Pretendard", False),
    "gothic-600": ("Pretendard Black", False), "gothic-700": ("Pretendard Black", False), "gothic-800": ("Pretendard Black", False),
    "gothic-900": ("Pretendard Black", False), "display": ("Black Han Sans", False), "round": ("BM JUA", False),
    "serif": ("나눔명조", False), "pen": ("Nanum Pen Script", False)}
# 시험 결과 메모: 'Jua'·'주아'·'Do Hyeon'·'Nanum Pen'·'NanumMyeongjoExtraBold'·'Noto Serif KR'은 미리캔버스가 못 알아듣고(기본 고딕으로 바뀜),
# 나눔명조는 굵게·ExtraBold를 줘도 보통 굵기로만 들어온다. 테두리(a:ln)·그림자·자간(spc)·정렬·투명도·도형 회전은 그대로 들어온다.
# 그림(picture) 회전은 무시되므로 기울인 사진은 그림 자체를 돌려서 넣는다. 일본어·태국어·중국어·베트남어는 미리캔버스가 Noto 글꼴로 대신 보여 준다.


def _slide_layers(base: Image.Image, laid: list, placed: list, tags: list):
    from pptx.util import Emu, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR
    from pptx.oxml.ns import qn
    from lxml import etree
    E = 9525  # 1px = 9525 EMU (1280px 너비 = 13.333인치 16:9)
    return Emu, Pt, RGBColor, MSO_ANCHOR, qn, etree, E


def _half_gap(font: str) -> float:
    """파워포인트는 글꼴의 줄 사이 여백(lineGap) 절반을 첫 줄 위에 둔다 — 그만큼 상자를 올려 그림과 같은 높이에 맞춘다."""
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(font_path(font), lazy=True)
        return f["hhea"].lineGap / 2 / f["head"].unitsPerEm
    except Exception:  # noqa: BLE001
        return 0.0


def to_pptx(slides: list, out: Path) -> Path:
    """썸네일마다 한 장: 바탕 그림 + 줄마다 글상자(글꼴·크기·색·자간·테두리·그림자 그대로) + 강조 상자·라벨은 도형 + 붙임 그림은 그림."""
    from pptx import Presentation
    from pptx.util import Emu
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(W * 9525), Emu(H * 9525)
    for base, laid, placed, tags in slides:
        _add_slide(prs, base, laid, placed, tags)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    return out


def _add_slide(prs, base: Image.Image, laid: list, placed: list, tags: list) -> None:
    import io
    Emu, Pt, RGBColor, MSO_ANCHOR, qn, etree, E = _slide_layers(base, laid, placed, tags)
    from pptx.enum.shapes import MSO_SHAPE
    sl = prs.slides.add_slide(prs.slide_layouts[6])

    def pic(im: Image.Image, x, y):
        b = io.BytesIO()
        im.save(b, "PNG" if im.mode == "RGBA" else "JPEG", quality=92)
        b.seek(0)
        sl.shapes.add_picture(b, Emu(int(x * E)), Emu(int(y * E)), Emu(im.width * E), Emu(im.height * E))

    def box(x0, y0, x1, y1, color):
        sh = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(int(x0 * E)), Emu(int(y0 * E)), Emu(int((x1 - x0) * E)), Emu(int((y1 - y0) * E)))
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor.from_string(color.lstrip("#")[:6])
        sh.line.fill.background()
        sh.shadow.inherit = False
        return sh

    def rgb(c):
        return RGBColor.from_string(c.lstrip("#")[:6].upper())

    def textbox(x, y, w, h, runs, font, size_px, tr_px, stroke, stroke_color, shadow, anchor_left=True):
        tb = sl.shapes.add_textbox(Emu(int(x * E)), Emu(int(y * E)), Emu(int(w * E)), Emu(int(h * E)))
        tf = tb.text_frame
        tf.word_wrap = True  # 줄바꿈 없음(wrap=none)이면 프로그램마다 가운데로 늘어나는 차이가 있어, 넉넉한 상자 + 왼쪽 맞춤으로 고정
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.TOP
        p = tf.paragraphs[0]
        p.line_spacing = 1.0
        from pptx.enum.text import PP_ALIGN
        p.alignment = PP_ALIGN.LEFT
        for txt, col in runs:
            r = p.add_run()
            r.text = txt
            f = r.font
            f.size = Pt(size_px * .75)  # 크기를 먼저 적는다: 미리캔버스는 b 속성이 sz보다 앞에 있으면 굵게·테두리를 놓친다(시험으로 확인)
            f.name, bold = FONT_FAMILY.get(font, ("Pretendard", False))
            if bold:
                f.bold = True
            f.color.rgb = rgb(col)
            rPr = r._r.get_or_add_rPr()
            for tag_ in ("a:latin", "a:ea", "a:cs"):  # 한글도 같은 글꼴로
                el = rPr.find(qn(tag_))
                if el is None:
                    el = etree.SubElement(rPr, qn(tag_))
                el.set("typeface", f.name)
            if tr_px:
                rPr.set("spc", str(int(round(tr_px * .75 * 100))))
            if stroke:
                ln = etree.Element(qn("a:ln"), w=str(int(stroke * 2 * E)))
                sf = etree.SubElement(ln, qn("a:solidFill"))
                etree.SubElement(sf, qn("a:srgbClr"), val=stroke_color.lstrip("#")[:6].upper())
                rPr.insert(0, ln)
            if shadow:
                eff = etree.SubElement(rPr, qn("a:effectLst"))
                sh = etree.SubElement(eff, qn("a:outerShdw"), blurRad=str(int(size_px * .06 * E)), dist=str(int(size_px * .05 * E)),
                                      dir="3600000", algn="tl", rotWithShape="0")
                c = etree.SubElement(sh, qn("a:srgbClr"), val="000000")
                etree.SubElement(c, qn("a:alpha"), val="60000")
            # 순서 맞추기: ln → solidFill → effectLst → latin/ea/cs (파워포인트 스키마 순서)
            order = {qn("a:ln"): 0, qn("a:solidFill"): 1, qn("a:effectLst"): 2, qn("a:latin"): 3, qn("a:ea"): 4, qn("a:cs"): 5}
            kids = sorted(list(rPr), key=lambda k: order.get(k.tag, 9))
            for k in kids:
                rPr.remove(k)
            for k in kids:
                rPr.append(k)
        return tb

    pic(base.convert("RGB"), 0, 0)
    for t, L in laid:
        for (x0, y0, x1, y1), c in L.get("hl_rects", []):
            box(x0, y0, x1, y1, c)
        runs = [(seg, col[0] if isinstance(col, list) else col) for seg, col in L["segs"]]
        sw = int(round(L["size"] * t.get("stroke", 0)))
        top = L["oy"] - _half_gap(t["font"]) * L["size"]
        if len({c for _, c in runs}) == 1:  # 한 색이면 한 줄 = 글상자 하나
            x0i, _, x1i, _ = L["ink"]
            w = max((x1i - x0i) * W + L["size"] * 1.2, W - L["ox"] - 4)  # 넉넉히(글꼴이 조금 달라도 줄이 안 넘어가게)
            textbox(L["ox"], top, w, L["size"] * 1.6, [("".join(r[0] for r in runs), runs[0][1])], t["font"], L["size"], L["tr"], sw,
                    t.get("stroke_color", "#000000"), t.get("shadow"))
        else:  # 색이 다른 조각은 조각마다 글상자(미리캔버스가 한 상자 안 여러 색을 옮기며 간격이 벌어짐) — 콘봇이 잰 자리에 하나씩
            sx = L.get("seg_x") or [L["ox"]] * len(runs)
            fnt = _font(t["font"], L["size"])
            dd = ImageDraw.Draw(Image.new("L", (1, 1)))
            for (seg, col), x in zip(runs, sx):
                lead = len(seg) - len(seg.lstrip(" "))
                x += sum(dd.textlength(ch, font=fnt) + L["tr"] for ch in seg[:lead])
                seg = seg.strip(" ")
                if not seg:
                    continue
                w = sum(dd.textlength(ch, font=fnt) + L["tr"] for ch in seg) + L["size"] * .8
                textbox(x, top, w, L["size"] * 1.6, [(seg, col)], t["font"], L["size"], L["tr"], sw, t.get("stroke_color", "#000000"), t.get("shadow"))
    for im, x, y in placed:
        pic(im, x, y)
    for g in tags:
        x0, y0, _, y1 = g["box"]
        h = (y1 - y0) * H
        fw = h * 1.05 if g.get("flag") in FLAGS else 0
        f = _font(g.get("font", "gothic-700"), int(h * .62))
        tw = ImageDraw.Draw(Image.new("L", (1, 1))).textlength(g.get("text", ""), font=f)
        box(x0 * W, y0 * H, x0 * W + fw + tw + h * (.55 if fw else .5), y0 * H + h, g.get("bg", "#111111"))
        if fw:
            fl = Image.new("RGB", (int(fw - h * .1), int(h * .56)), "#FFFFFF")
            FLAGS[g["flag"]](ImageDraw.Draw(fl), (0, 0, fl.width, fl.height))
            pic(fl, x0 * W + h * .18, y0 * H + h * .22)
        textbox(x0 * W + (fw + h * .3 if fw else h * .25), y0 * H + h * .14, tw + h, h * .8, [(g.get("text", ""), g.get("fg", "#FFFFFF"))],
                g.get("font", "gothic-700"), int(h * .62), 0, 0, "#000000", False)


# ---------- 인물 오려내기(선택) ----------
def model_path(home: Path) -> Path:
    return home / "모델" / "u2net_human_seg.onnx"


def cutout(src: Path, out: Path, home: Path) -> Path:
    """사진에서 사람만 오려 낸다(투명 PNG). 처음 한 번 오려내기 모델(약 170MB)을 받는다."""
    import onnxruntime as ort
    mp = model_path(home)
    if not mp.exists():
        from . import net
        mp.parent.mkdir(parents=True, exist_ok=True)
        tmp = mp.with_suffix(".part")
        with net.urlopen(MODEL_URL, timeout=600) as r, open(tmp, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
        tmp.replace(mp)
    im = Image.open(src).convert("RGB")
    x = np.asarray(im.resize((320, 320), Image.LANCZOS)).astype(np.float32)
    x = x / max(1.0, x.max())
    x = (x - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    sess = ort.InferenceSession(str(mp), providers=["CPUExecutionProvider"])
    pred = sess.run(None, {sess.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
    pred = (pred - pred.min()) / max(1e-6, pred.max() - pred.min())
    a = Image.fromarray((pred * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)
    rgba = im.copy()
    rgba.putalpha(a)
    bb = a.point(lambda v: 255 if v > 30 else 0).getbbox()
    if bb:
        rgba = rgba.crop(bb)
    out.parent.mkdir(parents=True, exist_ok=True)
    rgba.save(out)
    return out


# ---------- 보조 이미지 ----------
def grid_image(src: Path, out: Path) -> Path:
    """레퍼런스를 1280x720으로 맞추고 0.1 간격 눈금을 그린 사진(Claude가 대략의 상자를 잡을 때 본다)."""
    im = Image.open(src).convert("RGB")
    im = ImageOps.fit(im, (W, H)) if abs(im.width / im.height - 16 / 9) > 0.02 else im.resize((W, H))
    d = ImageDraw.Draw(im, "RGBA")
    f = _font("gothic-600", 18)
    for i in range(1, 10):
        x, y = W * i / 10, H * i / 10
        d.line((x, 0, x, H), fill=(0, 255, 255, 110), width=1)
        d.line((0, y, W, y), fill=(0, 255, 255, 110), width=1)
        d.text((x + 3, 3), f".{i}", font=f, fill=(0, 255, 255, 230), stroke_width=2, stroke_fill=(0, 0, 0, 200))
        d.text((3, y + 2), f".{i}", font=f, fill=(0, 255, 255, 230), stroke_width=2, stroke_fill=(0, 0, 0, 200))
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, quality=88)
    return out


def compare_image(ref: Path, made: Path, out: Path, labels=("레퍼런스", "템플릿으로 다시 그림")) -> Path:
    """두 장을 나란히(가로 1280) — 크기·색·위치를 눈으로 맞춰 보기."""
    a = Image.open(ref).convert("RGB").resize((636, 358))
    b = Image.open(made).convert("RGB").resize((636, 358))
    cv = Image.new("RGB", (1280, 398), "#16181D")
    cv.paste(a, (0, 40))
    cv.paste(b, (644, 40))
    d = ImageDraw.Draw(cv)
    f = _font("gothic-700", 22)
    d.text((8, 8), labels[0], font=f, fill="#FFFFFF")
    d.text((652, 8), labels[1], font=f, fill="#FFFFFF")
    cv.save(out, quality=88)
    return out


def contact(files: list[Path], out: Path, names: list[str]) -> Path:
    """여러 썸네일을 한 장에(2열) — 한 번에 보여 주려고."""
    n = len(files)
    cols = 1 if n == 1 else 2
    rows = (n + cols - 1) // cols
    r0 = Image.open(files[0])
    tw = 1280 if n == 1 else 636
    th = int(tw * r0.height / r0.width)
    cv = Image.new("RGB", (cols * tw + (cols - 1) * 8, rows * (th + 34)), "#16181D")
    d = ImageDraw.Draw(cv)
    f = _font("gothic-700", 22)
    for k, (p, nm) in enumerate(zip(files, names)):
        x, y = (k % cols) * (tw + 8), (k // cols) * (th + 34)
        d.text((x + 6, y + 5), nm, font=f, fill="#FFFFFF")
        cv.paste(Image.open(p).convert("RGB").resize((tw, th)), (x, y + 34))
    cv.save(out, quality=88)
    return out


# ---------- 저장 ----------
def tpl_root(home: Path) -> Path:
    return home / "썸네일템플릿"


def safe_name(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", "_", name).strip() or "템플릿"


def save(home: Path, name: str, ref: Path, tpl: dict) -> Path:
    d = tpl_root(home) / safe_name(name)
    d.mkdir(parents=True, exist_ok=True)
    im = Image.open(ref).convert("RGB")
    im = ImageOps.fit(im, (W, H)) if abs(im.width / im.height - 16 / 9) > 0.02 else im.resize((W, H))
    im.save(d / "레퍼런스.jpg", quality=92)
    for k, g in enumerate(tpl.get("stickers", [])):  # 아이콘·로고 같은 붙임 그림: 레퍼런스에서 잘라 기본값으로 둔다
        x0, y0, x1, y1 = _px(g["box"])
        im.crop((x0, y0, x1, y1)).save(d / f"붙임{k + 1}.png")
        g["file"] = f"붙임{k + 1}.png"
    tpl = dict(tpl, name=name)
    (d / "template.json").write_text(json.dumps(tpl, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def load(home: Path, name: str) -> dict:
    p = tpl_root(home) / safe_name(name) / "template.json"
    if not p.exists():
        raise FileNotFoundError(name)
    return json.loads(p.read_text(encoding="utf-8"))


def listing(home: Path) -> list[dict]:
    out = []
    root = tpl_root(home)
    for d in sorted(root.iterdir()) if root.exists() else []:
        p = d / "template.json"
        if not p.exists():
            continue
        t = json.loads(p.read_text(encoding="utf-8"))
        out.append({"name": t.get("name", d.name), "analysis": t.get("analysis", ""), "title_relation": t.get("title_relation", ""),
                    "photo_guide": t.get("photo_guide", ""), "person": t.get("person_desc", "") if t.get("person") else "인물 없음",
                    "lines": [{"role": x.get("role", ""), "original": x.get("text") or "".join(s[0] for s in x.get("segments", [])),
                               "chars": x.get("chars"), "font": font_label(x.get("font", "")),
                               "colors": "강조 상자 있음" if x.get("hl") or any(isinstance(s[1], list) for s in x.get("segments", [])) else
                               ("두 가지 색" if len(x.get("segments", [])) > 1 else "")}
                              for x in t.get("texts", [])],
                    "tags": [g.get("role") or g.get("text", "") for g in t.get("tags", [])],
                    "stickers": [g.get("role", "붙임 그림") for g in t.get("stickers", [])],
                    "folder": str(d)})
    return out


def self_check(home: Path, name: str, tmp: Path) -> tuple[Path, dict]:
    """저장한 템플릿을 원래 문구로 다시 그려 레퍼런스와 나란히 놓는다(배경은 레퍼런스를 흐리게)."""
    d = tpl_root(home) / safe_name(name)
    tpl = load(home, name)
    t2 = dict(tpl, background={"kind": "photo", "blur": 14, "darken": .35})
    texts = [x.get("segments") and [[s[0], s[1]] for s in x["segments"]] or x.get("text", "") for x in tpl["texts"]]
    for i, x in enumerate(tpl["texts"]):  # 강조 조각은 템플릿 색 그대로
        if x.get("segments"):
            texts[i] = [[s[0], s[1]] for s in x["segments"]]
    made = tmp / f"tplcheck_{abs(hash(name)) % 10**8}.jpg"
    rep = render(dict(t2, person=None), texts, made, photo=d / "레퍼런스.jpg", tags=tpl.get("tags"), folder=d)
    comp = compare_image(d / "레퍼런스.jpg", made, tmp / f"tplcmp_{abs(hash(name)) % 10**8}.jpg")
    return comp, rep


def apply_adjust(tpl: dict, adj: dict | None) -> dict:
    """'말로 고치기' 값을 템플릿 사본에 반영한다. 좌표는 0~1 비율(dx +면 오른쪽, dy +면 아래).
    adj = {"lines": {"1": {dx, dy, scale, color, accent, hl, font, bolder, stroke, stroke_color, shadow}},
           "person": {dx, dy, scale}, "background": {darken, blur, focus}, "tags": {"1": {dx, dy, hide, bg}}}"""
    import copy
    t = copy.deepcopy(tpl)
    adj = adj or {}
    weights = [w for _, w in GOTHIC]
    for k, a in (adj.get("lines") or {}).items():
        i = int(k) - 1
        if not 0 <= i < len(t.get("texts", [])):
            continue
        x = t["texts"][i]
        x["x"] = x.get("x", 0) + float(a.get("dx", 0))
        x["top"] = x.get("top", 0) + float(a.get("dy", 0))
        if a.get("scale"):
            sc = float(a["scale"])
            x["ink_h"] = x["ink_h"] * sc
            if x.get("ink_w"):
                x["ink_w"] = x["ink_w"] * sc
            x["top"] -= x["ink_h"] * (1 - 1 / sc) / 2  # 가운데를 기준으로 키우고 줄이기
        if a.get("font"):
            x["font"] = a["font"]
        if a.get("bolder") and re.fullmatch(r"gothic-\d{3}", x.get("font", "")):
            w = int(x["font"][-3:])
            j = min(range(len(weights)), key=lambda n: abs(weights[n] - w))
            x["font"] = f"gothic-{weights[max(0, min(len(weights) - 1, j + int(a['bolder'])))]}"
        if a.get("color"):
            if x.get("segments"):
                x["segments"] = [[sg[0], a["color"] if isinstance(sg[1], str) and n == 0 else sg[1]] for n, sg in enumerate(x["segments"])]
            x["color"] = a["color"]
        if a.get("accent") and x.get("segments"):
            plain = [n for n, sg in enumerate(x["segments"]) if isinstance(sg[1], str)]
            if len(plain) > 1:
                x["segments"][plain[-1]][1] = a["accent"]
        if a.get("hl"):
            x["segments"] = [[sg[0], [sg[1][0], a["hl"]] if isinstance(sg[1], list) else sg[1]] for sg in x.get("segments", [])]
            if x.get("hl"):
                x["hl"]["color"] = a["hl"]
        for key in ("stroke", "stroke_color", "shadow"):
            if key in a:
                x[key] = a[key]
        if x.get("hl") and (a.get("dy") or a.get("scale")):  # 강조 상자도 글줄을 따라 움직인다
            h0, h1 = x["hl"]["y0"], x["hl"]["y1"]
            c = (h0 + h1) / 2 + float(a.get("dy", 0))
            half = (h1 - h0) / 2 * float(a.get("scale") or 1)
            x["hl"].update(y0=c - half, y1=c + half)
    if t.get("block_right") and any(float(a.get("dx", 0)) for a in (adj.get("lines") or {}).values()):
        t.pop("block_right")  # 회원이 직접 옮기면 오른쪽 맞춤을 풀고 옮긴 자리 그대로
    pa = adj.get("person") or {}
    if t.get("person") and pa:
        sp = t["person"]
        sp["face_cx"] += float(pa.get("dx", 0))
        sp["face_cy"] += float(pa.get("dy", 0))
        sp["face_h"] *= float(pa.get("scale") or 1)
    if adj.get("background"):
        t.setdefault("background", {}).update(adj["background"])
    for k, a in (adj.get("tags") or {}).items():
        i = int(k) - 1
        if 0 <= i < len(t.get("tags", [])):
            g = t["tags"][i]
            if a.get("hide"):
                g["_hide"] = True
            b = list(g["box"])
            b[0] += float(a.get("dx", 0)); b[1] += float(a.get("dy", 0)); b[3] += float(a.get("dy", 0))
            g["box"] = b
            if a.get("bg"):
                g["bg"] = a["bg"]
    return t


def line_specs(tpl: dict, texts: list, lines: list) -> list[str]:
    """줄마다 '문구 — 글꼴 굵기 · 크기(pt, 1280×720 기준) · 색' (미리캔버스에서 원래대로 맞출 때 보는 표)."""
    out = []
    for i, t in enumerate(tpl.get("texts", [])):
        v = texts[i] if i < len(texts) else None
        if not v:
            continue
        txt = v if isinstance(v, str) else "".join(x[0] for x in v)
        size = next((r["size"] for r in lines if r.get("line") == len(out) + 1), None)
        cols = t.get("color") or ", ".join(c if isinstance(c, str) else f"{c[0]}(상자 {c[1]})" for _, c in t.get("segments", []))
        extra = f" · 테두리 {t['stroke_color']}" if t.get("stroke") else ""
        out.append(f"{txt} — {font_label(t.get('font', ''))}" + (f" · {round(size * .75)}pt" if size else "") + f" · {cols}{extra}")
    return out


def jsonable(v):
    return json.loads(json.dumps(v, ensure_ascii=False, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


ROUGH_GUIDE = """눈금 사진(0.1 간격, 가로·세로 0~1)을 보고 rough를 적어 save_thumb_template에 넘기세요. 상자는 대략이면 됩니다 — 정확한 값은 콘봇이 픽셀로 잽니다.
{
 "texts": [  // 글줄마다 하나(위에서 아래로)
  {"role": "이 줄이 하는 일(예: 강조 키워드 / 숨긴 숫자 / 약속 / 상황 / 인용)",
   "text": "원본 글자 그대로(띄어쓰기·문장부호 포함 — 굵기·자간을 이 글자로 비교함)",
   "box": [x0,y0,x1,y1],      // 그 줄 글자를 넉넉히 감싸되 다른 줄·재생 시간 상자는 안 들어가게
   "font": "gothic"(고딕 — 굵기는 콘봇이 고름) | "display"(블랙한산스 같은 두꺼운 제목체) | "round"(둥근 글씨) | "serif"(명조) | "pen"(손글씨),
   "align": "l" | "c" | "r",  // 줄 묶음이 어느 쪽에 맞춰져 있나
   "color_hint": "#FFFFFF",   // 눈으로 본 대략의 글자색
   "shadow": true,            // 글자 그림자가 보이면
   "outline": "#000000",      // 글자 테두리가 보이면 그 색(어두운 바탕 위 검은 테두리처럼 잘 안 보여도 있으면 적기)
   // 한 줄에 색이 둘 이상이면 text 대신: "segments": [["Stop Being ", "#000000"], ["Nice", "#FF0000"]]
   // 글자 뒤에 색 상자(강조 상자)가 있으면 그 조각을 ["2 months.", ["#FFFFFF", "#FF0000"]]로, 그리고 "highlight": [x0,y0,x1,y1]
  }],
 "bands": [{"box": [x0,y0,x1,y1], "role": "글줄 뒤 색 띠"}],   // 글줄 뒤 가로 띠(있으면)
 "tags": [{"box": [x0,y0,x1,y1], "text": "아내", "flag": "jp", "role": "누구 이야기인지"}],  // 작은 라벨(국기: jp kr th vn id de fr it us)
 "stickers": [{"box": [x0,y0,x1,y1], "role": "아이콘·로고 등 붙임 그림(예: 유튜브 로고)", "rot": 0}],  // 레퍼런스에서 잘라 기본값으로 쓰고, 회원 그림으로 바꿀 수 있음
 "ignore": [[x0,y0,x1,y1]],     // 오른쪽 아래 재생 시간 상자처럼 썸네일 디자인이 아닌 것
 "block_right": true,           // 왼쪽 정렬 줄 묶음의 오른쪽 끝을 원본처럼 맞출 때
 "person": {"face_cx": 0.2, "face_cy": 0.46, "face_h": 0.45} 또는 null,  // 인물 얼굴 중심·얼굴 높이(이마~턱)
 "background": {"kind": "photo" | "solid", "blur": 0~20, "darken": 0~0.7, "vignette": [cx,cy], "bottom_shade": [시작y, 0~255]},
 "person_desc": "인물: 나이대·성별·표정·손짓·옷(예: 30대 일본인 여성, 놀란 표정, 정면)",
 "photo_guide": "회원이 넣을 사진: 배경은 무엇(예: 강조 키워드의 실제 장소), 인물은 누구·어떤 표정",
 "analysis": "글줄·인물·배경이 서로 어떻게 맞물리는지(예: 인물 시선이 강조 키워드를 향함, 숫자는 숨겨 클릭 유도, 배경은 키워드의 실물)",
 "title_relation": "제목과의 관계(예: 썸네일은 결과 숫자, 제목은 방법 — 겹치지 않고 이어짐)"
}"""

FILL_GUIDE = ("기획안 썸네일을 만들 때: 템플릿마다 줄의 '역할'을 회원 이야기로 바꿔 채우세요(원본의 장소·사람·숫자 자리에 회원의 장소·사람·숫자). "
              "글자 수는 각 줄의 chars와 같게(±1) 맞추면 원본과 같은 크기로 나옵니다. 제목은 title_relation대로 썸네일과 겹치지 않게 짓고, "
              "사진은 photo_guide에 맞는 회원 사진·촬영본 장면(look_at_material로 찾기)을 photo/person에 넣으세요. 사진이 없으면 자리만 표시된 시안이 나오니 "
              "회원에게 어떤 사진이 필요한지 알려 주세요. 강조 조각은 [[조각,'main'],[조각,'hl']]처럼 'main'(기본색)·'accent'(두 번째 색)·'hl'(강조 상자)로 적습니다.")
