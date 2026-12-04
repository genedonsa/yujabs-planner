"""연관 검색어 펼치기(261204 대표 요청): 시리즈 검색어 하나를 유튜브 자동완성으로 하나씩 넓혀 본다.

자동완성은 한 번 물으면 10개뿐이지만, 뒤에 초성·글자를 붙이면(유튜브 수익 ㄱ / 유튜브 수익 바 …) 매번 다른 10개가 나온다
(실측: '유튜브 수익 ㄱ' → 계산·계좌 등록·기준·감소, '유튜브 수익 바' → 받는법·음원 수익·'김치와 바게트 유튜브 수익'·'박위 유튜브 수익').
앞에 질문 말(왜·어떻게)을 붙이면 사람들이 궁금해하는 쪽이 나온다. 사람·채널 이름이 섞여 나오면 그게 새 채널을 찾는 가장 빠른 길.
해외 시리즈는 그 나라 말·그 나라 유튜브 자동완성으로(일본이면 あかさ…, 영어면 a~z).
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

SUFFIX = {
    "ko": list("ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"),
    "ja": list("あかさたなはまやらわ"),
    "latin": list("abcdefghijklmnoprstuvwy"),
}
PREFIX = {"ko": ["왜", "어떻게", "얼마"], "ja": ["なぜ", "どうやって"], "en": ["how", "why", "what", "best"],
          "es": ["cómo", "por qué"], "pt": ["como", "por que"], "de": ["wie", "warum"], "fr": ["comment", "pourquoi"],
          "id": ["cara", "kenapa"], "vi": ["cách", "tại sao"]}
GROUPS = [  # (이름, 한국어 말, 외국어 말)
    ("돈", ("수익", "돈", "월급", "수입", "매출", "얼마", "계좌", "달러", "연봉", "부업", "정산", "단가"),
     ("income", "money", "revenue", "salary", "how much", "paid", "pay", "earn", "profit", "dollar")),
    ("방법", ("방법", "하는법", "하는 법", "받는법", "는법", "조건", "신청", "늘리기", "만들기", "팁", "시작", "기준", "설정", "순서", "준비"),
     ("how to", "tips", "guide", "tutorial", "step", "start", "setup", "beginner", "strategy")),
    ("후기·경험", ("후기", "현실", "공개", "경험", "실패", "브이로그", "1년", "한달", "솔직", "직접"),
     ("review", "honest", "experience", "reality", "vlog", "year", "month", "journey", "truth", "story")),
    ("문제·걱정", ("감소", "정지", "안됨", "안 됨", "오류", "떨어", "막힘", "단점", "주의", "위험", "사기"),
     ("fail", "stopped", "mistake", "problem", "scam", "warning", "declin", "drop", "not working")),
]
COMMON_LEAD = {"왜", "어떻게", "얼마", "쇼츠", "라이브", "유튜버", "유튜브", "how", "why", "what", "best", "my", "the"}


def lang_of(region: str) -> str:
    from .collect import REGIONS
    return (REGIONS.get(region) or REGIONS["US"])[1].split("-")[0]


def _key(t: str) -> str:
    return re.sub(r"[^0-9a-zà-ÿ가-힣぀-ヿ一-鿿]", "", str(t).lower())


def group_of(term: str, seed: str) -> str:
    extra = term.lower().replace(seed.lower(), " ")
    for name, ko, fo in GROUPS:
        if any(w in extra for w in ko) or any(w in extra for w in fo):
            return name
    return "그 밖"


def person_hint(term: str, seed: str) -> str | None:
    """'박위 유튜브 수익'처럼 검색어 앞에 붙은 이름(사람·채널일 수 있음). 확실하지 않아 검색 결과 채널 이름으로 다시 확인한다."""
    i = term.lower().find(seed.lower())
    if i <= 0:
        return None
    lead = term[:i].strip()
    if not lead or len(lead) > 18 or lead.lower() in COMMON_LEAD or re.fullmatch(r"[0-9 .,]+(만|천|억|k|m)?", lead.lower()):
        return None
    if any(lead.lower().startswith(p) for ps in PREFIX.values() for p in ps):
        return None
    return lead


def expand_one(seed: str, region: str, suggest_fn=None, have: set | None = None) -> list[dict]:
    """검색어 하나 → 연관 검색어 [{term, group, person}] (자동완성 1 + 초성·글자 + 질문 말, 동시에)."""
    from .kwexpand import suggest
    suggest_fn = suggest_fn or suggest
    seed = re.sub(r"\s+", " ", str(seed or "")).strip()
    if not seed:
        return []
    lang = lang_of(region)
    tails = SUFFIX["ko"] if lang == "ko" else SUFFIX["ja"] if lang == "ja" else SUFFIX["latin"] if lang not in ("zh", "th") else []
    qs = [seed] + [f"{seed} {t}" for t in tails] + [f"{p} {seed}" for p in PREFIX.get(lang, [])]
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda q: suggest_fn(q, region), qs))
    have = {_key(x) for x in (have or set())}
    seen, out = {_key(seed)}, []
    for sug in res:
        for t in sug[:10]:
            t = re.sub(r"\s+", " ", str(t)).strip()
            k = _key(t)
            if not k or k in seen or len(t) > 60:
                continue
            seen.add(k)
            out.append({"term": t, "group": group_of(t, seed), "person": person_hint(t, seed), "saved": k in have})
    order = {g[0]: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda x: (0 if x["person"] else 1, order.get(x["group"], 9)))
    return out


def check_terms(terms: list[str], region: str, days: int, known: set | None = None, search=None, people: dict | None = None) -> list[dict]:
    """검색어마다 유튜브에서 한 번 검색: 걸린 영상 수(found), 이 시리즈에서 아직 못 본 채널 수(new_ch),
    사람·채널 이름으로 보였던 것은 그 이름의 채널이 실제로 나오면 channel로 알려 준다."""
    from . import collect
    search = search or collect.search
    known = set(known or ())

    def one(t):
        try:
            vids = search(t, n=12, days=max(30, min(int(days or 90), 365)), region=region)
        except Exception:  # noqa: BLE001
            return {"term": t, "found": None}
        g = lambda v, k: getattr(v, k, None) if not isinstance(v, dict) else v.get(k)  # noqa: E731
        vids = [v for v in vids if not g(v, "is_short")]
        chans = {g(v, "channel_id"): g(v, "channel_name") or g(v, "channel") for v in vids if g(v, "channel_id")}
        out = {"term": t, "found": len(vids), "new_ch": len(set(chans) - known)}
        name = (people or {}).get(t)
        if name:
            nk = _key(name)
            hit = next(((cid, cn) for cid, cn in chans.items() if cn and nk and (nk in _key(cn) or _key(cn) in nk)), None)
            if hit:
                out["channel"] = {"id": hit[0], "name": hit[1], "url": f"https://www.youtube.com/channel/{hit[0]}"}
        return out

    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, terms))
