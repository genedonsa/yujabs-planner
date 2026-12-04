"""기획 흐름(보기 → 잘된 이유 → 내 아이디어 → 확인 → 기획안)과 내 상품 정보.

콘봇 화면과 Claude(콘봇 도구)가 기획 폴더의 파일로 주고받는다.
  잘된이유.json  Claude가 save_why로 씀      → 화면 3단계
  아이디어.json  회원이 화면에서 보냄(n이 하나씩 늘어남, kind: idea | make_plan)
  확인.json      Claude가 save_idea_check로 씀 → 화면 4단계
  기획안.md      Claude가 save_plan으로 씀     → 화면 5단계
Claude는 wait_member로 회원이 보낸 것을 기다린다(대화 한 번 부탁으로 끝까지).

내 상품 정보는 회원 컴퓨터의 설정(settings['product'])에만 둔다. 단계별 자세한 안내 글은 문지기(회원 전용 시트)에서 받는다.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

PRODUCT_TYPES = {"edu": "교육 (강의·코칭·전자책)", "goods": "실물 상품 (음식·책·도구)", "service": "서비스 (PT·컨설팅·대행)"}
STAGES = {1: "수익성 검토", 2: "본인 검증", 3: "고객 검증", 4: "본격 판매", 5: "가치 강화·확장"}
ENDINGS = {"subscribe": "구독 유도", "affiliate": "제휴 상품 소개"}
TEXT_MAX = 1500


def _s(v, n=TEXT_MAX) -> str:
    return re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]


# ---------- 내 상품 ----------
def load_product(s: dict) -> dict:
    p = s.get("product") if isinstance(s.get("product"), dict) else {}
    t = p.get("type") if p.get("type") in PRODUCT_TYPES else ""
    try:
        st = int(p.get("stage") or 0)
    except (TypeError, ValueError):
        st = 0
    aff = p.get("affiliate") if isinstance(p.get("affiliate"), dict) else {}
    return {"type": t, "stage": st if st in STAGES else 0,
            "ending": p.get("ending") if p.get("ending") in ENDINGS else "subscribe",
            "name": _s(p.get("name"), 80), "price": _s(p.get("price"), 60), "link": _s(p.get("link"), 300),
            "desc": _s(p.get("desc"), 200), "progress": _s(p.get("progress")), "my_result": _s(p.get("my_result")),
            "customer_result": _s(p.get("customer_result")),
            "affiliate": {"name": _s(aff.get("name"), 80), "used": _s(aff.get("used"), 300), "link": _s(aff.get("link"), 300),
                          "code": _s(aff.get("code"), 60), "paid": bool(aff.get("paid", True))}}


def save_product(s: dict, data: dict) -> dict:
    cur = load_product(s)
    data = dict(data or {})
    if isinstance(data.get("affiliate"), dict):
        data["affiliate"] = {**cur["affiliate"], **data["affiliate"]}
    s["product"] = load_product({"product": {**cur, **data}})
    return s["product"]


def has_product(p: dict) -> bool:
    return bool(p.get("type") and p.get("stage"))


def product_text(s: dict) -> str:
    """Claude에게 줄 '내 상품' 칸. 규칙은 지시문(문지기)에, 여기는 회원이 적은 사실만."""
    p = load_product(s)
    L = ["## 내 상품 (회원이 '내 상품 로드맵'에 직접 적은 것만. 없는 기록을 지어내지 말 것)"]
    if not has_product(p):
        L += ["- 아직 정하지 않음 → 대본에 내 상품 사례를 넣지 않는다. 마무리는 구독 유도.", ""]
    else:
        L += [f"- 종류: {PRODUCT_TYPES[p['type']]} · 현재 단계: {p['stage']}. {STAGES[p['stage']]}",
              f"- 영상 마무리: {ENDINGS[p['ending']]}"]
        for k, lab in (("name", "상품 이름(설명란에만)"), ("desc", "한 줄 소개"), ("price", "가격(설명란에만)"), ("link", "구매·신청 링크(설명란에만)"),
                       ("progress", "만드는 중 · 진행 상황"), ("my_result", "내가 직접 해 본 결과"), ("customer_result", "고객 결과·후기(공개 동의받은 것)")):
            if p[k]:
                L.append(f"- {lab}: {p[k]}")
        L.append("")
    a = p["affiliate"]
    if p["ending"] == "affiliate" and a["name"]:
        L += ["## 소개하는 제휴 상품",
              f"- 상품: {a['name']}" + (f" · 써 본 경험: {a['used']}" if a["used"] else " · 써 본 경험: (비어 있음 — 소개하지 말 것)"),
              f"- 링크: {a['link'] or '(비어 있음)'}" + (f" · 할인 코드: {a['code']}" if a["code"] else ""),
              f"- 대가를 받음: {'예 → 설명란 첫 줄과 영상에 광고 포함 표시' if a['paid'] else '아니요'}", ""]
    return "\n".join(L)


# ---------- 기획 폴더 ----------
def plan_dir(home: Path, video: dict, today) -> Path:
    root = home / "기획"
    vid = str(video.get("id") or "")
    olds = sorted(root.glob(f"*_{vid}")) if (root.exists() and vid) else []
    folder = olds[-1] if olds else root / f"{today.isoformat()}_{vid or 'video'}"
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "video.json").exists():
        (folder / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    return folder


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p: Path, d: dict) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def state(folder: Path) -> dict:
    f = Path(folder)
    plan = f / "기획안.md"
    idea = _read(f / "아이디어.json") or None
    if idea and idea.get("kind") == "reset":  # '처음부터 다시' 표시만 남은 상태 = 아이디어 없음
        idea = None
    return {"folder": str(f), "why": _read(f / "잘된이유.json") or None, "idea": idea,
            "check": _read(f / "확인.json") or None, "got": _read(f / "받음.json") or None,
            "plan": plan.read_text(encoding="utf-8") if plan.exists() else "",
            "plan_mtime": plan.stat().st_mtime if plan.exists() else 0}


def norm_why(w: dict) -> dict:
    if not isinstance(w, dict):
        raise ValueError("why는 {headline, cells, ideas …} 모양이어야 해요.")
    cells = []
    for c in (w.get("cells") or [])[:6]:
        if isinstance(c, dict) and _s(c.get("text")):
            cells.append({"k": _s(c.get("k"), 12), "star": bool(c.get("star")), "text": _s(c.get("text"), 200), "evidence": _s(c.get("evidence"), 160)})
    ideas = []
    for i in (w.get("ideas") or [])[:3]:
        if isinstance(i, dict) and _s(i.get("name")):
            ideas.append({"name": _s(i.get("name"), 30), "example": _s(i.get("example"), 120), "why": _s(i.get("why"), 40)})
    out = {"headline": _s(w.get("headline"), 120), "cells": cells, "if_missing": _s(w.get("if_missing"), 200),
           "original_has": [_s(x, 80) for x in (w.get("original_has") or [])[:5] if _s(x)],
           "ideas": ideas, "more": [_s(x, 30) for x in (w.get("more") or [])[:6] if _s(x)], "ts": time.time()}
    if not out["headline"] or len(cells) < 3 or len(ideas) < 3:
        raise ValueError("headline 한 줄, cells 3칸 이상, ideas 3개가 꼭 있어야 해요.")
    return out


def norm_check(c: dict) -> dict:
    if not isinstance(c, dict):
        raise ValueError("check는 {verdict, summary, compare, flow, ask} 모양이어야 해요.")
    v = c.get("verdict")
    if v not in ("ok", "almost", "no"):
        raise ValueError("verdict는 'ok'(좋아요) | 'almost'(조금만 더) | 'no'(이대로면 원본이 나아요) 중 하나예요.")
    comp = [{"orig": _s(x.get("orig"), 80), "mine": _s(x.get("mine"), 120), "quote": _s(x.get("quote"), 120)}
            for x in (c.get("compare") or [])[:6] if isinstance(x, dict) and _s(x.get("mine"))]
    flow = [{"text": _s(x.get("text"), 100), "find": bool(x.get("find")), "mine": bool(x.get("mine"))}
            for x in (c.get("flow") or [])[:8] if isinstance(x, dict) and _s(x.get("text"))]
    if v != "no" and not flow:
        raise ValueError("flow(영상 순서)를 적어 주세요.")
    return {"verdict": v, "summary": _s(c.get("summary"), 160), "compare": comp, "flow": flow,
            "ask": _s(c.get("ask"), 200), "methods": [_s(x, 30) for x in (c.get("methods") or [])[:3] if _s(x)], "ts": time.time()}


def save_why(folder: Path, why: dict) -> dict:
    w = norm_why(why)
    _write(Path(folder) / "잘된이유.json", w)
    return w


def submit(folder: Path, text: str, kind: str = "idea") -> dict:
    """회원이 화면에서 보낸 아이디어(kind idea) 또는 '기획안 만들기'(kind make_plan)."""
    f = Path(folder)
    cur = _read(f / "아이디어.json")
    text = str(text or "").strip()[:4000] or cur.get("text", "")
    if kind not in ("idea", "make_plan"):
        raise ValueError("kind는 idea 또는 make_plan이에요.")
    if len(text) < 10:
        raise ValueError("아이디어를 조금 더 적어 주세요(10자 이상).")
    d = {"n": int(cur.get("n") or 0) + 1, "kind": kind, "text": text, "ts": time.time()}
    _write(f / "아이디어.json", d)
    return d


def mark_got(folder: Path, n: int, kind: str) -> None:
    """Claude가 wait_member로 회원 아이디어(또는 기획안 만들기)를 받아 간 때. 화면이 '받았어요' 단계를 보여 준다
    (261204 대표 점검: 돌아가는 중인지 멈춘 건지 알 수 없어서 '다시 시도'를 눌러야 하나 헷갈렸다)."""
    _write(Path(folder) / "받음.json", {"n": int(n), "kind": kind, "ts": time.time()})


def save_check(folder: Path, check: dict, n: int) -> dict:
    c = norm_check(check)
    c["for_n"] = int(n or 0)
    cur = _read(Path(folder) / "아이디어.json")
    if cur and (cur.get("kind") == "reset" or int(cur.get("n") or 0) != c["for_n"]):
        c["stale"] = True  # 회원이 그사이 아이디어를 다시 쓰기로 했거나 새 아이디어를 보냈다 → 옛 확인 결과는 화면에 올리지 않는다
        return c
    _write(Path(folder) / "확인.json", c)
    return c


def reset(folder: Path, archive: Path, stamp: str, full: bool = False) -> int:
    """아이디어·확인 결과를 archive로 옮기고 '내 아이디어' 단계부터 다시. 번호(n)는 이어 간다 —
    Claude가 wait_member(after=옛 n)로 기다리고 있어도 새 아이디어(n+1)를 받을 수 있게.
    (261204 대표 점검: 예전 다시 만들기가 남긴 아이디어 기록 때문에 '아이디어를 확인하고 있어요'에서 빠져나올 수 없었다)"""
    f = Path(folder)
    n = int(_read(f / "아이디어.json").get("n") or 0)
    # full: '잘된 이유'까지 옮겨 원본 보기(1단계)부터 처음처럼 다시(261205 대표 점검: 다시 기획은 처음 작업부터 다시)
    for name in ("아이디어.json", "확인.json") + (("잘된이유.json", "받음.json") if full else ()):
        q = f / name
        if q.exists():
            archive.mkdir(exist_ok=True)
            q.rename(archive / f"{q.stem}_{stamp}.json")
    if n:
        _write(f / "아이디어.json", {"n": n, "kind": "reset", "text": "", "ts": time.time()})
    return n


def wait(folder: Path, after: int, timeout: float = 40, step: float = 1.0) -> dict:
    """회원이 아이디어나 '기획안 만들기'를 보낼 때까지(최대 timeout초) 기다린다."""
    f = Path(folder) / "아이디어.json"
    end = time.time() + timeout
    while True:
        d = _read(f)
        if int(d.get("n") or 0) > int(after or 0) and d.get("kind") != "reset":
            return d
        if time.time() >= end:
            return {}
        time.sleep(step)


# ---------- 대본 길이: Claude가 짐작해 적은 '예상 길이'가 아니라 글자 수로 계산 ----------
# 30명 점검: 6건 모두 '약 8~9분'이라 적었지만 실제 대본은 900~1,250음절(2분 30초~3분 30초)이었다.
# 말 속도는 대표 완성본 실측(1분 369음절)과 천천히 말하는 회원(280음절) 사이로 잡는다.
SYL_PER_MIN = 350
MIDROLL_MIN = 8.0


def script_part(md: str) -> str:
    """기획안에서 '## 대본' 부분만."""
    m = re.search(r"^##\s*대본[^\n]*\n(.*?)(?=^##\s|\Z)", md or "", re.S | re.M)
    return m.group(1) if m else ""


def script_length(md: str, per_min: int = SYL_PER_MIN) -> dict | None:
    body = script_part(md)
    if not body.strip():
        return None
    body = re.sub(r"^#{3,}.*$", "", body, flags=re.M)               # 구간 제목
    body = re.sub(r"\[[^\]]*\]\([^)]*\)", "", body)                  # [원본 1:23](링크)
    body = re.sub(r"\[(?:자료|△|회원 확인|화면)[^\]]*\]", "", body)      # 채울 자리 표시
    syl = len(re.findall(r"[가-힣]", body)) + len(re.findall(r"\d", body))
    sec = int(round(syl / per_min * 60))
    return {"syllables": syl, "seconds": sec, "label": f"{sec // 60}분 {sec % 60:02d}초",
            "midroll": sec >= MIDROLL_MIN * 60, "short_by": max(0, int(MIDROLL_MIN * 60) - sec)}


def stamp_length(md: str) -> tuple[str, dict | None]:
    """기획안의 '예상 길이 약 N분'을 계산한 길이로 바꾸고, 8분이 안 되면 맨 위에 한 줄 알린다."""
    L = script_length(md)
    if not L:
        return md, None
    calc = f"대본 길이 약 {L['label']}(콘봇 계산: {L['syllables']:,}음절 ÷ 1분 {SYL_PER_MIN}음절)"
    out, n = re.subn(r"예상 길이\s*약?\s*[^·\n]*?(\s*(?=·)|$)", calc + r"\1", md, count=1, flags=re.M)
    if not L["midroll"]:
        warn = (f"> ⚠ 이 대본은 약 {L['label']} 분량이에요. 중간 광고는 8분부터 붙일 수 있어요. "
                f"'촬영 전 답할 것'에 답하면 그 구간을 늘릴 수 있어요.\n\n")
        if "중간 광고는 8분부터" not in out:
            lines = out.split("\n", 1)
            out = lines[0] + "\n\n" + warn + (lines[1] if len(lines) > 1 else "")
    elif n == 0:
        lines = out.split("\n", 1)
        out = lines[0] + "\n\n" + f"> {calc}\n\n" + (lines[1] if len(lines) > 1 else "")
    return out, L
