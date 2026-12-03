"""받아쓰기 고침 사전: 회원(또는 Claude)이 한 번 고친 말은 다음 영상부터 자동으로 고친다.
예) '컴퍼넌스에'를 '컨퍼런스에'로 고치면 → 말뿌리 '컴퍼넌스'→'컨퍼런스'를 기억해 '컴퍼넌스가'·'컴퍼넌스는'도 고친다.
그리고 받아쓰기 모델에 이 낱말들(고친 쪽)을 미리 알려 줘서(힌트) 처음부터 맞게 받아쓰게 한다.
저장 위치: 유잡스 기획/받아쓰기_고침사전.json (회원 컴퓨터에만)."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from pathlib import Path

PARTICLES = ("에서", "에게", "으로", "이랑", "까지", "부터", "처럼", "보다", "에", "가", "이", "는", "은", "를", "을", "의", "도", "로", "와", "과", "만", "랑")


def _path() -> Path:
    from .engine import HOME
    return HOME / "받아쓰기_고침사전.json"


def load() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _bare(t: str) -> str:
    return re.sub(r"[^\w가-힣]", "", t)


def _stem(a: str, b: str) -> tuple[str, str]:
    """같은 조사로 끝나면 조사를 뗀 말뿌리끼리('컴퍼넌스에'/'컨퍼런스에' → '컴퍼넌스'/'컨퍼런스')."""
    for p in PARTICLES:
        if a.endswith(p) and b.endswith(p) and len(a) > len(p) + 1 and len(b) > len(p) + 1:
            return a[: -len(p)], b[: -len(p)]
    return a, b


def _grammar_or_split(x: str, y: str) -> bool:
    """사전에 넣으면 안 되는 짝: 조사만 바뀜('사람의'→'사람이', 문맥 따라 맞는 말) 또는
    줄 경계에 걸친 말을 한쪽 줄에 몰아 고친 것('시행이'→'시행착오'). 둘 다 다른 영상에서 멀쩡한 말을 망친다."""
    for p in PARTICLES:
        if x.endswith(p) and len(x) > len(p):
            root = x[: -len(p)]
            if y.startswith(root):
                return True
    return False


def pairs(old: str, new: str) -> list[tuple[str, str]]:
    """고치기 전·후 줄에서 바뀐 낱말 짝. 말투·띄어쓰기만 바뀐 것, 통째로 다시 쓴 줄은 빼고 '한두 낱말 오타 고침'만."""
    a, b = old.split(), new.split()
    if not a or not b:
        return []
    sm = SequenceMatcher(None, a, b, autojunk=False)
    if sm.ratio() < 0.5:
        return []
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace" or (i2 - i1) != (j2 - j1) or i2 - i1 > 2:
            continue
        for x, y in zip(a[i1:i2], b[j1:j2]):
            bx, by = _bare(x), _bare(y)
            if len(bx) < 2 or bx == by or SequenceMatcher(None, bx, by).ratio() < 0.4:
                continue
            sx, sy = _stem(bx, by)
            if _grammar_or_split(sx, sy):
                continue
            if len(sx) >= 2 and sx != sy:
                out.append((sx, sy))
    return out


def learn(changes: list[tuple[str, str]]) -> int:
    """고친 줄들(전, 후)에서 짝을 배워 사전에 더한다. 새로 배운 개수."""
    d = load()
    n = 0
    for old, new in changes:
        for x, y in pairs(old, new):
            e = d.get(x) or {"to": y, "n": 0}
            if e.get("to") != y:
                e = {"to": y, "n": 0}
            e["n"] = int(e.get("n", 0)) + 1
            if e["n"] == 1:
                n += 1
            d[x] = e
    if n or changes:
        try:
            _path().parent.mkdir(parents=True, exist_ok=True)
            _path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    return n


def apply_word(t: str, d: dict | None = None) -> str:
    """낱말 하나에 사전 적용(말뿌리 + 조사 그대로). 문장부호는 남긴다."""
    d = load() if d is None else d
    if not d:
        return t
    m = re.match(r"^(\W*)(.*?)(\W*)$", t)
    pre, core, post = m.group(1), m.group(2), m.group(3)
    for x, e in d.items():
        y = e.get("to") if isinstance(e, dict) else str(e)
        if not y:
            continue
        if core == x:
            return pre + y + post
        if len(x) >= 3 and core.startswith(x):  # 두 글자 말뿌리는 다른 낱말 앞부분과 겹치기 쉬워 통째로 같을 때만
            rest = core[len(x):]
            if rest in PARTICLES:
                return pre + y + rest + post
    return t


def hints(extra: list[str] | None = None, limit: int = 60) -> str:
    """받아쓰기 모델에 미리 알려 줄 낱말(고친 쪽 + 채널 고유명사)."""
    d = load()
    words = [e.get("to") for _, e in sorted(d.items(), key=lambda kv: -int((kv[1] or {}).get("n", 0))) if isinstance(e, dict)]
    words += [w for w in (extra or []) if w]
    seen, out = set(), []
    for w in words:
        if w and w not in seen:
            seen.add(w)
            out.append(w)
    return " ".join(out[:limit])


def repeat_suspects(lines: list[str]) -> list[dict]:
    """실수로 두 번 말한 것 같은 곳(레퍼런스 편집본에도 남아 있던 종류): 줄 안이나 이웃 줄 사이에서
    같은 낱말 2~4개가 바로 다시 나오는 곳. 강조 반복('진짜 진짜')은 뺀다. Claude가 읽고 drop·fix로 정한다."""
    from .video import REDUP_OK
    out = []
    flat = []
    for i, t in enumerate(lines):
        for w in t.split():
            flat.append((i, _bare(w)))
    for n in (4, 3, 2):
        for k in range(len(flat) - 2 * n + 1):
            a = [w for _, w in flat[k:k + n]]
            b = [w for _, w in flat[k + n:k + 2 * n]]
            if a == b and all(a) and not (n == 1 and a[0] in REDUP_OK) and len("".join(a)) >= 4:
                ln = sorted({flat[k][0] + 1, flat[k + 2 * n - 1][0] + 1})
                item = {"lines": ln, "repeated": " ".join(a)}
                if item not in out and not any(set(ln) <= set(o["lines"]) for o in out):
                    out.append(item)
    return out[:30]
