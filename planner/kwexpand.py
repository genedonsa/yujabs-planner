"""시리즈 검색어 한 번에 늘리기 — 버튼 하나로 회원 컴퓨터에서 끝낸다(Claude·복붙·API 키 없이).

예전에는 'Claude로 검색어 늘리기'가 부탁할 말을 복사 → Claude 앱에 붙여 넣기였다. 회원 쪽 Claude 앱이 옛 콘봇 도구를
물고 있으면 아예 안 됐고(실사용 점검), 되더라도 번거로웠다. 이제 콘봇이 직접:
  ① 예시 영상의 제목·태그·해시태그·자막에서 뽑은 말(keywords.series_terms)
  ② 유튜브 검색창 자동완성(사람들이 실제로 치는 검색어, 로그인 없이)
  ③ 그 검색어로 찾은 비슷한 영상들의 제목 구절
을 후보로 모으고, 후보마다 유튜브에서 한 번씩 검색해 '이 시리즈 주제 영상이 실제로 걸리는' 검색어만 남긴다.
목표는 새 검색어 10개 이상. 검증된 것이 모자라면 덜 걸린 것도 채우되 표시해 둔다.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import keywords as KW

WANT = 10
MAX_CHECK = 28
SUGGEST = "https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&oe=utf-8&ie=utf-8&hl={hl}&gl={gl}&q={q}"


def _hangul(t: str) -> bool:
    return bool(re.search(r"[가-힣]", t or ""))


def suggest(q: str, region: str = "KR", timeout: float = 8) -> list[str]:
    """유튜브 검색창 자동완성. 실패하면 빈 목록(검색어 늘리기 전체를 막지 않는다)."""
    from .collect import REGIONS
    gl, hl = REGIONS.get(region, REGIONS["US"])
    url = SUGGEST.format(hl=hl, gl=gl, q=urllib.parse.quote(q))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            cs = r.headers.get_content_charset() or "utf-8"
        try:
            d = json.loads(raw.decode(cs, errors="replace"))
        except (LookupError, ValueError):
            d = json.loads(raw.decode("utf-8", errors="replace"))
        return [str(x) for x in (d[1] if isinstance(d, list) and len(d) > 1 else []) if str(x).strip()]
    except Exception:  # noqa: BLE001
        return []


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _key(t: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", t.lower())


def _bag(t: str) -> frozenset:
    """낱말 묶음(순서·숫자 무시): '수익 유튜브' = '유튜브 수익', '유튜브 수익 1개월 공개' = '유튜브 수익 2개월 공개'."""
    return frozenset(w for w in re.findall(r"[0-9a-z가-힣]+", t.lower()) if not re.search(r"[0-9]", w))


def _short_enough(t: str) -> bool:
    return 2 <= len(t) <= 40 and len(t.split()) <= 6


def candidates(metas: list[dict], series: dict, region: str, log=lambda m: None, search=None, suggest_fn=suggest,
               found_titles: list[str] | None = None, used: list[str] | None = None, used_seeds: list[str] | None = None) -> tuple[list[dict], set]:
    """검색어 후보 [{term, from}]와 시리즈 주제 말(core).
    found_titles: 지난번 이 시리즈로 찾은 영상 제목(참고 영상 다음 출발점 — 누를 때마다 새 채널 쪽으로 넓어지게)
    used: 이미 검색해 본 말(다시 넣지 않음), used_seeds: 지난번 자동완성 출발점(이번엔 다른 말로 출발)"""
    from . import collect
    search = search or collect.search
    source = series.get("source") or ""
    titles = [m.get("title") or "" for m in metas]
    base = KW.series_terms(metas, [], source, limit=14)
    core = KW.core_words(titles, source) or KW.topic_words([b["term"] for b in base] + titles + [source])
    old_kw = list(series.get("keywords") or []) + list(used or [])
    have = {_key(k) for k in old_kw}
    bags = {_bag(k) for k in old_kw}
    out, seen = [], set(have)

    def add(t, src):
        t = _norm(t)
        k, b = _key(t), _bag(t)
        if not k or k in seen or not b or b in bags or not _short_enough(t):
            return
        if region == "KR" and not _hangul(t) and any(_hangul(x) for x in titles):
            return  # 한국 시리즈에 영어 자동완성이 섞이지 않게
        seen.add(k)
        bags.add(b)
        out.append({"term": t, "from": src})

    for b in base:
        if b["from"] != "예시 원래 제목":
            add(b["term"], b["from"])
    # 지난번에 찾은 영상들의 제목 구절(참고 영상과 비슷한 다른 채널이 쓰는 말 — 같은 버튼을 다시 눌러도 새 쪽으로 넓어진다)
    for t in (found_titles or [])[:20]:
        if KW.on_topic(t, core):
            for ph in KW.title_phrases(t)[:2]:
                if KW.on_topic(ph, core):
                    add(ph, "지난번 찾은 영상 제목")
    done_seeds = {_key(x) for x in used_seeds or []}
    # 출발점: 이번 후보 + 지난번에 늘린 검색어(그 검색어의 자동완성 = 더 구체적인 말 → 다른 채널)
    pool = [c["term"] for c in out if len(c["term"].split()) <= 4] + \
        [k for k in (series.get("kw_auto") or []) if len(k.split()) <= 4]
    seeds = [t for t in pool if _key(t) not in done_seeds][:5] or pool[:5] or list(series.get("keywords") or [])[:3]
    if source.strip() and _short_enough(source.strip()) and _key(source.strip()) not in done_seeds:
        seeds = [source.strip()] + seeds
    log(f"유튜브 자동완성에서 사람들이 실제로 치는 검색어를 모으는 중… (기준 {len(seeds)}개)")
    asked = set()

    def ask(seeds_):
        seeds_ = [x for x in seeds_ if _key(x) not in asked]
        asked.update(_key(x) for x in seeds_)
        with ThreadPoolExecutor(4) as ex:
            for seed, sug in zip(seeds_, ex.map(lambda s: suggest_fn(s, region), seeds_)):
                for s_ in sug[:10]:
                    if _key(s_) != _key(seed) and KW.on_topic(s_, core):
                        add(s_, "유튜브 자동완성")
    ask(seeds)
    if len(out) < WANT * 2:  # 모자라면 자동완성으로 얻은 말로 한 번 더(사람들이 이어서 치는 말)
        ask([c["term"] for c in out if c["from"] == "유튜브 자동완성"][:6] + list(series.get("keywords") or [])[:3])
    log("비슷한 영상 제목에서 검색어를 더 찾는 중…")
    for seed in seeds[:2]:
        try:
            vids = search(seed, n=15, days=180, region=region)
        except Exception:  # noqa: BLE001
            continue
        for v in vids:
            t = getattr(v, "title", "") or (v.get("title") if isinstance(v, dict) else "")
            if not KW.on_topic(t, core):
                continue
            for ph in KW.title_phrases(t)[:2]:
                if KW.on_topic(ph, core):
                    add(ph, "비슷한 영상 제목")
    candidates.seeds = seeds  # type: ignore[attr-defined]  # 이번 출발점(다음엔 다른 말로)
    return out, core


def check(cands: list[dict], core: set, region: str, days: int, log=lambda m: None, search=None,
          known_channels: set | None = None) -> list[dict]:
    """후보마다 유튜브에서 한 번 검색해, 주제에 맞는 영상이 몇 편 걸리는지(found)와
    그중 이 시리즈에서 아직 못 본 채널이 몇 곳인지(new_ch) 센다. 새 채널을 데려오는 검색어가 먼저."""
    from . import collect
    search = search or collect.search
    known = set(known_channels or ())
    todo = cands[:MAX_CHECK]
    log(f"후보 {len(todo)}개를 유튜브에서 하나씩 검색해 보는 중… (1분 안팎)")

    def one(c):
        try:
            vids = search(c["term"], n=12, days=max(30, min(int(days or 90), 365)), region=region)
        except Exception:  # noqa: BLE001
            return {**c, "found": None}
        g = lambda v, k: getattr(v, k, None) if not isinstance(v, dict) else v.get(k)  # noqa: E731
        hit = [v for v in vids if KW.on_topic(g(v, "title") or "", core)]
        chans = {g(v, "channel_id") for v in hit if g(v, "channel_id")}
        return {**c, "found": len(hit), "new_ch": len(chans - known)}

    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, todo))


def pick(checked: list[dict], want: int = WANT) -> list[dict]:
    """잘 걸리는 순서로 고른다. 2편 이상 걸린 것 → 1편 → 검색이 막혀 못 확인한 것 순으로 채워 want개를 맞춘다."""
    good = sorted([c for c in checked if (c.get("found") or 0) >= 2], key=lambda c: (-(c.get("new_ch") or 0), -c["found"]))
    one = [c for c in checked if c.get("found") == 1]
    unk = [c for c in checked if c.get("found") is None]
    out = good[:max(want, min(len(good), 14))]
    for pool in (one, unk):
        for c in pool:
            if len(out) >= want:
                break
            out.append(c)
    return out


def _previous(name: str, home) -> tuple[list[str], set, list[str]]:
    """지난 결과에서 이 시리즈로 찾은 영상 제목(조회 배수 높은 순)·이미 본 채널·이미 검색한 말."""
    try:
        d = json.loads((home / "last_result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], set(), []
    refs = [r for r in d.get("refs") or [] if isinstance(r, dict) and r.get("format") == name]
    refs.sort(key=lambda r: -(r.get("ratio") or 0))
    titles = [str(r.get("orig_title") or r.get("title") or "") for r in refs if r.get("title")]
    known = {r.get("channel_id") for r in refs if r.get("channel_id")}
    ser = next((x for x in d.get("series") or [] if isinstance(x, dict) and x.get("name") == name), {})
    used = [t.get("term") for t in ser.get("search_terms") or [] if isinstance(t, dict) and t.get("term")]
    return titles, known, used


def expand(name: str, log=lambda m: None, want: int = WANT, search=None, suggest_fn=suggest, transcript=None,
           step=lambda k: None) -> dict:
    """시리즈 하나의 검색어를 늘려 저장한다. 돌려주는 값: {ok, added:[{term,from,found}], keywords, error}"""
    from . import collect, run as R, series as SR
    from .engine import HOME
    transcript = transcript or (lambda u: collect.video_transcript(u, original=True))
    s = R.load_settings()
    x = next((y for y in SR.load(s) if y["name"] == name), None)
    if not x:
        return {"ok": False, "error": f"'{name}' 시리즈를 찾지 못했어요."}
    if not x.get("examples") and not x.get("keywords") and not (x.get("source") or "").strip():
        return {"ok": False, "error": "이 시리즈엔 참고 영상이 없어요. '참고 영상 더 넣기'로 소재로 쓰고 싶은 영상 링크를 먼저 넣어 주세요."}
    prev_titles, known, used = _previous(name, HOME)
    metas = []
    for i, url in enumerate((x.get("examples") or [])[:4]):
        step("kw")
        log(f"참고 영상 {i + 1}편의 제목·태그·자막을 읽는 중…")
        try:
            t = transcript(url)
        except Exception:  # noqa: BLE001
            continue
        metas.append({"title": t.get("title") or "", "tags": t.get("tags") or [], "description": t.get("description") or "",
                      "channel": t.get("channel") or "",
                      "transcript": [r.get("text", "") for r in (t.get("transcript") or [])][:1500]})
    titles = [m["title"] for m in metas if m["title"]]
    region = collect.region_of(titles) if titles else "KR"  # 해외면 그 나라 말·그 나라 유튜브로(일본 영상이면 일본어)
    if prev_titles:
        log(f"지난번 이 시리즈로 찾은 영상 {len(prev_titles)}편의 제목에서도 검색어를 찾아요(아직 못 본 채널 쪽으로).")
    cands, core = candidates(metas, x, region, log, search, suggest_fn, found_titles=prev_titles, used=used,
                             used_seeds=x.get("kw_seeds_used") or [])
    if not cands:
        return {"ok": False, "error": "검색어 후보를 찾지 못했어요. 참고 영상을 1~2편 더 넣고 다시 눌러 주세요."}
    step("kwcheck")
    chosen = pick(check(cands, core, region, x.get("days") or 90, log, search, known_channels=known), want)
    # 새 검색어를 앞에 둔다: 다음 찾기에서 먼저 쓰이고, 40개를 넘으면 오래된 자동 검색어부터 밀려난다
    fresh = [c["term"] for c in chosen]
    auto = {_key(k) for k in x.get("kw_auto") or []}
    rest = [k for k in (x.get("keywords") or []) if _key(k) not in {_key(t) for t in fresh}]
    mine = [k for k in rest if _key(k) not in auto]  # 회원이 넣은 검색어는 늘 남긴다
    new_kw = (mine + fresh + [k for k in rest if _key(k) in auto])[:40]
    seeds_used = (list(x.get("kw_seeds_used") or []) + list(getattr(candidates, "seeds", []) or []))[-30:]
    SR.upsert(s, {**x, "keywords": new_kw, "kw_seeds_used": seeds_used,
                  "kw_auto": (fresh + list(x.get("kw_auto") or []))[:60]}, name, HOME)
    R.save_settings(s)
    saved = next((y for y in SR.load(R.load_settings()) if y["name"] == name), {})
    log(f"검색어 {len(chosen)}개를 더했어요.")
    return {"ok": True, "added": chosen, "keywords": saved.get("keywords") or new_kw, "region": region, "fresh": fresh}
