"""생활·리뷰·브이로그 레퍼런스에 자주 나오는 그래픽 틀(261203 검증에서 못 만들던 것).

모두 투명 배경 1920×1080 overlay(촬영 화면 위에 얹음). at은 그래픽 시작 기준 초
(edit_video에서는 at 대신 at_line을 주면 그 자막 줄이 나올 때로 맞춘다).

- search  : 화면을 어둡게 깔고 가운데 검색창에 글자가 쳐지고, 결과 줄이 하나씩 나온 뒤 정답 줄이 노랗게 체크(회 리뷰 레퍼런스)
- compare : 화면 왼쪽·오른쪽에 이름표(큰 이름+작은 설명)와 값 칩(380g · 20,000원). 말하는 쪽만 밝고 다른 쪽은 어둡게
- tags    : 걸린 꼬리표가 하나씩(순위 '5위→1위', 가격표 '공식 매장 30만 원+'). 지금 말하는 꼬리표가 커지며 앞으로
- spec    : 라벨 카드(제조자·수입자·제조연월…)가 펼쳐지고, 말할 때 그 줄에 돋보기·노란 형광펜
- inset   : 동그란 사진 창 + 이름(태방어) + 물음표·느낌표 표시가 톡 튀어나옴
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter

from .board import F, YEL, WHITE, _a, _photo, _rgb, ease

W, H = 1920, 1080
DARK = (24, 24, 26)
ACC = YEL


def _layer() -> Image.Image:
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def _al(c, a: float, base: int = 255):
    return tuple(c[:3]) + (int(base * max(0.0, min(1.0, a))),)


def _shadow(im: Image.Image, box, r: int, a: float, blur: int = 16):
    sh = _layer()
    ImageDraw.Draw(sh).rounded_rectangle(box, r, fill=(0, 0, 0, int(150 * a)))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    im.alpha_composite(sh)


def _pop(t: float, at, d: float = 0.35) -> float:
    """톡 튀어나옴(1.0을 살짝 넘었다가 돌아옴)."""
    if at is None:
        return 1.0
    x = (t - float(at)) / d
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    return 1 + 0.18 * math.sin(math.pi * x) - (1 - ease(x)) * 1.0


# ---------- search ----------
def frame_search(t: float, dur: float, data: dict) -> Image.Image:
    im = _layer()
    a0 = ease(t / 0.35) * ease((dur - t) / 0.3)
    im.paste(Image.new("RGBA", (W, H), (8, 8, 10, int(190 * a0))), (0, 0))
    d = ImageDraw.Draw(im)
    q = str(data.get("query", ""))
    t_type = float(data.get("type_at", 0.4))
    per = float(data.get("type_speed", 0.09))
    shown = q[:max(0, min(len(q), int((t - t_type) / per) + 1))] if t >= t_type else ""
    pw, ph = 1100, 96
    x0, y0 = (W - pw) // 2, int(data.get("y", 250))
    d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), 22, fill=_al(WHITE, a0, 245))
    d.ellipse((x0 + 34, y0 + 28, x0 + 66, y0 + 60), outline=_al((60, 60, 60), a0), width=5)
    d.line((x0 + 62, y0 + 56, x0 + 76, y0 + 70), fill=_al((60, 60, 60), a0), width=6)
    d.text((x0 + 100, y0 + ph // 2), shown, font=F(50, "b"), fill=_al((20, 20, 20), a0), anchor="lm")
    if shown and len(shown) < len(q) or (shown == q and int(t * 2) % 2 == 0 and t < t_type + per * len(q) + 1.0):
        cx = x0 + 100 + d.textlength(shown, font=F(50, "b")) + 6
        d.line((cx, y0 + 24, cx, y0 + ph - 24), fill=_al((20, 20, 20), a0), width=4)
    items = data.get("results") or []
    pick = data.get("pick")
    pick_at = data.get("pick_at")
    for i, it in enumerate(items[:6]):
        it = it if isinstance(it, dict) else {"text": str(it)}
        at = it.get("at", t_type + per * len(q) + 0.3 + i * 0.35)
        a = _a(t, at, 0.25) * a0
        if a <= 0:
            continue
        y = y0 + ph + 30 + i * 92
        hit = pick is not None and int(pick) == i and pick_at is not None and t >= float(pick_at)
        ha = _a(t, pick_at, 0.3) if hit else 0.0
        if hit:
            _shadow(im, (x0 - 10, y - 6, x0 + pw + 10, y + 82), 18, ha)
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((x0 - 10, y - 6, x0 + pw + 10, y + 82), 18, fill=_al(ACC, ha * a))
        else:
            d.rounded_rectangle((x0, y, x0 + pw, y + 76), 14, fill=_al((50, 50, 54), a, 235))
        bx = x0 + 34
        d.rounded_rectangle((bx, y + 22, bx + 32, y + 54), 6, outline=_al((20, 20, 20) if hit else (170, 170, 170), a), width=4)
        if hit:
            d.line((bx + 6, y + 38, bx + 14, y + 47, bx + 27, y + 28), fill=_al((20, 20, 20), a), width=5)
        d.text((bx + 60, y + 38), str(it.get("text", "")), font=F(44, "eb" if hit else "sb"),
               fill=_al((20, 20, 20) if hit else (225, 225, 225), a), anchor="lm")
    return im


# ---------- compare ----------
def _plate(im: Image.Image, cx: int, cy: int, name: str, sub: str, a: float, big: int = 110):
    d = ImageDraw.Draw(im)
    nw = d.textlength(name, font=F(big, "bhs"))
    sw = d.textlength(sub, font=F(34, "m")) if sub else 0
    w_ = int(max(nw, sw) + 90)
    h_ = big + (70 if sub else 40)
    box = (cx - w_ // 2, cy - h_ // 2, cx + w_ // 2, cy + h_ // 2)
    _shadow(im, box, 20, a)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(box, 20, fill=_al((18, 18, 20), a, 225))
    d.text((cx, cy - (18 if sub else 0)), name, font=F(big, "bhs"), fill=_al(WHITE, a), anchor="mm")
    if sub:
        d.text((cx, cy + big // 2 + 4), sub, font=F(34, "m"), fill=_al((200, 200, 200), a), anchor="mm")


def frame_compare(t: float, dur: float, data: dict) -> Image.Image:
    im = _layer()
    sides = (data.get("left") or {}, data.get("right") or {})
    focus = data.get("focus") or []  # [{side:'left'|'right'|'both', at}]
    cur = "both"
    for f in sorted(focus, key=lambda f: float(f.get("at", 0))):
        if t >= float(f.get("at", 0)):
            cur = f.get("side", "both")
    for k, (side, s) in enumerate(zip(("left", "right"), sides)):
        if not s:
            continue
        a = _a(t, s.get("at", 0.1 + k * 0.4), 0.3)
        if a <= 0:
            continue
        x0 = 0 if side == "left" else W // 2
        if cur not in ("both", side):  # 말하지 않는 쪽은 어둡게
            im.alpha_composite(Image.new("RGBA", (W // 2, H), (0, 0, 0, int(150 * a))), (x0, 0))
        cx = x0 + W // 4
        cy = int(data.get("y", 760))
        _plate(im, cx, cy, str(s.get("name", "")), str(s.get("sub", "")), a)
        chip = s.get("chip")
        if chip:
            ca = _a(t, s.get("chip_at", s.get("at", 0.1 + k * 0.4) + 0.5), 0.25)
            if ca > 0:
                d = ImageDraw.Draw(im)
                tw = d.textlength(str(chip), font=F(38, "eb"))
                box = (cx - tw / 2 - 28, cy - 190, cx + tw / 2 + 28, cy - 126)
                d.rounded_rectangle(box, 32, fill=_al(ACC, ca * a))
                d.text((cx, cy - 158), str(chip), font=F(38, "eb"), fill=_al((20, 20, 20), ca * a), anchor="mm")
    return im


# ---------- tags ----------
def frame_tags(t: float, dur: float, data: dict) -> Image.Image:
    im = _layer()
    items = data.get("items") or []
    n = max(1, len(items[:8]))
    y = int(data.get("y", 330))
    span = int(data.get("width", 1100))
    x_start = int(data.get("x", (W - span) // 2))
    step = span / n
    act = None
    for i, it in enumerate(items[:8]):
        if it.get("focus_at") is not None and t >= float(it["focus_at"]):
            act = i
    if data.get("bar", True):  # 꼬리표를 거는 막대
        a = ease(t / 0.3)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((x_start - 30, y - 70, x_start + span + 10, y - 50), 10, fill=_al((200, 60, 60), a))
    for i, it in enumerate(items[:8]):
        at = it.get("at", 0.2 + i * 0.25)
        p = _pop(t, at)
        if p <= 0:
            continue
        sc = p * (1.25 if act == i else (0.92 if act is not None else 1.0))
        col = _rgb(it.get("color"), [(78, 186, 92), (61, 158, 170), (232, 128, 46), (90, 118, 210), (222, 52, 58)][i % 5])
        tw, th = int(150 * sc), int(120 * sc)
        cx = int(x_start + step * (i + 0.5))
        cy = y + int(th / 2) + 10 + int(6 * math.sin(t * 2 + i))
        d = ImageDraw.Draw(im)
        d.line((cx, y - 50, cx, cy - th // 2), fill=_al((235, 235, 235), min(1, p)), width=3)
        box = (cx - tw // 2, cy - th // 2, cx + tw // 2, cy + th // 2)
        _shadow(im, box, 16, min(1, p), 10)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle(box, 16, fill=_al(col, min(1, p)))
        d.ellipse((cx - 9, cy - th // 2 + 12, cx + 9, cy - th // 2 + 30), fill=_al(WHITE, min(1, p)))
        d.text((cx, cy + 8), str(it.get("text", "")), font=F(int(48 * sc), "bhs"), fill=_al(WHITE, min(1, p)), anchor="mm",
               stroke_width=2, stroke_fill=_al((0, 0, 0), 0.35 * min(1, p)))
        if it.get("sub"):
            d.text((cx, cy + th // 2 + 30), str(it["sub"]), font=F(int(34 * sc), "eb"), fill=_al(WHITE, min(1, p)), anchor="mm",
                   stroke_width=4, stroke_fill=_al((0, 0, 0), 0.8 * min(1, p)))
    return im


# ---------- spec ----------
def frame_spec(t: float, dur: float, data: dict) -> Image.Image:
    im = _layer()
    rows = data.get("rows") or []
    cw, rh = int(data.get("w", 760)), 92
    ch = 120 + rh * max(1, len(rows[:6]))
    x0 = int(data.get("x", (W - cw) // 2))
    y0 = int(data.get("y", (H - ch) // 2 - 60))
    a = ease(t / 0.35) * ease((dur - t) / 0.3)
    s = 0.85 + 0.15 * ease(t / 0.35)
    box = (int(x0 + cw * (1 - s) / 2), int(y0 + ch * (1 - s) / 2), int(x0 + cw * (1 + s) / 2), int(y0 + ch * (1 + s) / 2))
    _shadow(im, box, 18, a)
    d = ImageDraw.Draw(im)
    frame_c = _rgb(data.get("frame"), (196, 50, 140))
    d.rounded_rectangle(box, 18, fill=_al(frame_c, a))
    inner = (box[0] + 22, box[1] + 22, box[2] - 22, box[3] - 22)
    d.rounded_rectangle(inner, 10, fill=_al((250, 250, 250), a))
    if data.get("title"):
        d.text((inner[0] + 30, inner[1] + 46), str(data["title"]), font=F(46, "eb"), fill=_al((30, 30, 30), a), anchor="lm")
    for i, r in enumerate(rows[:6]):
        r = r if isinstance(r, dict) else {"label": str(r)}
        ra = _a(t, r.get("at", 0.3 + i * 0.2), 0.25) * a
        y = inner[1] + 96 + i * rh
        chip = _rgb(r.get("color"), [(230, 70, 70), (70, 120, 220), (60, 170, 90), (240, 160, 40)][i % 4])
        d.rounded_rectangle((inner[0] + 30, y, inner[0] + 190, y + 56), 8, fill=_al(chip, ra))
        d.text((inner[0] + 110, y + 28), str(r.get("label", "")), font=F(32, "eb"), fill=_al(WHITE, ra), anchor="mm")
        hl = r.get("mark_at")
        ha = _a(t, hl, 0.3) if hl is not None else 0.0
        vx = inner[0] + 220
        if ha > 0:
            vw = d.textlength(str(r.get("value", "")), font=F(46, "bhs"))
            d.rectangle((vx - 8, y + 8, vx + int((vw + 16) * ease((t - float(hl)) / 0.35)), y + 52), fill=_al(ACC, ha * ra))
        d.text((vx, y + 30), str(r.get("value", "")), font=F(46, "bhs"), fill=_al((25, 25, 25), ra), anchor="lm")
        if ha > 0:  # 돋보기
            mx, my = vx + d.textlength(str(r.get("value", "")), font=F(46, "bhs")) + 70, y + 20
            m = _layer()
            md = ImageDraw.Draw(m)
            md.ellipse((mx - 48, my - 48, mx + 48, my + 48), outline=(40, 170, 160, int(255 * ha)), width=12)
            md.ellipse((mx - 40, my - 40, mx + 40, my + 40), fill=(255, 255, 255, int(70 * ha)))
            md.line((mx + 34, my + 34, mx + 84, my + 84), fill=(40, 170, 160, int(255 * ha)), width=18)
            im.alpha_composite(m)
            d = ImageDraw.Draw(im)
    return im


# ---------- inset ----------
def frame_inset(t: float, dur: float, data: dict) -> Image.Image:
    im = _layer()
    p = _pop(t, data.get("at", 0.0))
    if p <= 0:
        return im
    r = int(int(data.get("size", 130)) * p)
    cx, cy = int(data.get("x", 1500)), int(data.get("y", 380))
    a = min(1.0, p) * ease((dur - t) / 0.25)
    ph = _photo(str(data["photo"]), 2 * r, 2 * r) if data.get("photo") and r > 4 else None
    _shadow(im, (cx - r, cy - r, cx + r, cy + r), r, a, 12)
    if ph is not None:
        m = Image.new("L", (2 * r, 2 * r), 0)
        ImageDraw.Draw(m).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=int(255 * a))
        im.paste(ph.convert("RGBA"), (cx - r, cy - r), m)
    d = ImageDraw.Draw(im)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=_al(WHITE, a), width=8, fill=None if ph is not None else _al((60, 60, 60), a))
    if data.get("name"):
        d.text((cx, cy + r + 40), str(data["name"]), font=F(48, "bhs"), fill=_al(WHITE, a), anchor="mm",
               stroke_width=5, stroke_fill=_al((0, 0, 0), 0.85 * a))
    mk = data.get("mark")
    if mk:
        ma = _pop(t, data.get("mark_at", float(data.get("at", 0)) + 0.4))
        if ma > 0:
            d.text((cx + r + 40, cy - r + 10), str(mk)[:1], font=F(int(150 * ma), "bhs"), fill=_al(ACC, min(1, ma)), anchor="mm",
                   stroke_width=6, stroke_fill=_al((0, 0, 0), 0.5 * min(1, ma)))
    return im


FRAMES = {"search": frame_search, "compare": frame_compare, "tags": frame_tags, "spec": frame_spec, "inset": frame_inset}

KINDS = {
    "search": {"type": "overlay", "pos": [0, 0],
               "data": "{query:'밀치회', type_at:0.4, results:['보리숭어회','개숭어회','숭어회 세트',{text:'가숭어 = 밀치', at:2.6}], pick:3, pick_at:3.2}",
               "use": "검색해 보니 이렇더라: 화면이 어두워지고 검색창에 글자가 쳐지고 결과 줄이 나온 뒤 정답 줄이 노랗게 체크"},
    "compare": {"type": "overlay", "pos": [0, 0],
                "data": "{left:{name:'밀치', sub:'가숭어 횟감', chip:'380g · 20,000원', at:0.2, chip_at:2.0}, right:{name:'삼치', sub:'현필 금지 삼치회', chip:'600g · 26,250원'}, focus:[{side:'left', at:1.0}, {side:'right', at:3.0}, {side:'both', at:5.0}], y:760}",
                "use": "화면 왼쪽·오른쪽 두 가지 비교(이름표·값 칩). 말하는 쪽만 밝게"},
    "tags": {"type": "overlay", "pos": [0, 0],
             "data": "{items:[{text:'5위', at:0.2}, {text:'4위'}, {text:'3위'}, {text:'2위'}, {text:'1위', color:'#DE343A', focus_at:3.0, sub:'커클랜드'}], y:330, bar:true}",
             "use": "순위·가격 꼬리표가 하나씩 걸림. focus_at에 그 꼬리표가 커지며 앞으로"},
    "spec": {"type": "overlay", "pos": [0, 0],
             "data": "{title:'(없어도 됨)', rows:[{label:'제조자', value:'WEATHERPROOF', mark_at:2.0}, {label:'수입자', value:'코스트코코리아'}, {label:'제조연월', value:'2024.08'}]}",
             "use": "라벨·성분표·사양 카드가 펼쳐지고, 말할 때 그 줄에 형광펜과 돋보기"},
    "inset": {"type": "overlay", "pos": [0, 0],
              "data": "{photo:'태방어.jpg'(자료 이름), name:'태방어', mark:'?'|'!', x:1500, y:380, size:130, at:0.2, mark_at:0.8}",
              "use": "동그란 사진 창 + 이름 + 물음표·느낌표가 톡 튀어나옴(이게 뭐지? / 이거다!)"},
}


def key(kind: str, t: float, dur: float, data: dict):
    """움직임이 끝난 뒤(마지막 등장 + 0.6초 ~ 끝나기 0.3초 전)는 같은 그림이라 다시 그리지 않는다.
    글자 치기 커서 깜빡임이 있는 search는 늘 다시 그림."""
    ts = [0.6]

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.endswith("at") and isinstance(v, (int, float)):
                    ts.append(float(v) + 0.6)
                walk(v)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                ts.append(0.2 + i * 0.4 + 0.6)
                walk(v)
    walk(data)
    if kind == "search":
        q = str(data.get("query", ""))
        ts.append(float(data.get("type_at", 0.4)) + float(data.get("type_speed", 0.09)) * len(q) + 1.2 + 0.35 * len(data.get("results") or []))
    if kind == "tags":
        return None  # 꼬리표가 살랑살랑 흔들림
    if max(ts) < t < dur - 0.35:
        return ("still", kind)
    return None
