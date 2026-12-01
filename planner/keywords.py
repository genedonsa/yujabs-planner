"""시리즈 검색어 넓히기: 예시 영상 1편에서 짧은 검색어 여러 개를 뽑는다(인터넷·AI 없이, 회원 컴퓨터에서).

예전에는 예시 영상의 긴 원래 제목 하나로만 검색해서, 그 영상과 재업로드만 걸리고 비슷한 다른 영상은 거의 안 나왔다
(실사용 점검: 예시 1개짜리 '해외 AI 시리즈'에 레퍼런스 0편). 이제 아래 다섯 곳에서 검색어를 모은다.
  ① 제목을 구절로 나눈 짧은 말   ② 영상 태그   ③ 설명란 해시태그
  ④ 자막에 자주 나온 두 낱말 묶음(그 영상이 실제로 다루는 주제)   ⑤ 회원이 쓴 '어떤 원본을 가져오나요'
썸네일 글자·썸네일 인물처럼 눈으로 봐야 하는 것은 Claude가 맡는다(series_search_material → edit_series keywords).
"""
from __future__ import annotations

import re
from collections import Counter

STOP = set("""a an the and or but of to in on for with at by from as is are was were be been being it its this that these those
i you he she we they me my your our their his her them us do does did done have has had not no yes so if then than too very
can could will would should may might must just also only even more most much many some any all every each how what why who whom
when where which there here about into over under after before again out up down off new now one two three first last best top
full video videos episode ep part official live shorts short vlog podcast interview reaction react explained explain watch
channel subscribe ft feat vs via get got make makes made way ways thing things really actually like know think going
let lets let's don't doesn't i'm it's you're we're they're that's what's there's here's he's she's isn't aren't wasn't
need sure want wanna gonna yeah okay ok right kind lot mean said say says saying look looking good great well maybe
because something someone people person everyone everything anything nothing always never still already would've
go going goes went come coming came see seen tell told talk talking said thank thanks hey guys gonna gotta stuff
""".split())
KO_STOP = set("영상 이야기 방법 이유 사람 진짜 정말 오늘 지금 우리 그냥 이렇게 저렇게 무조건 완벽 정리 총정리 풀버전 하이라이트".split())
GENERIC_TAGS = {"youtube", "video", "videos", "shorts", "podcast", "interview", "news", "vlog", "funny", "viral", "trending"}
MAX_TERMS = 10


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z][A-Za-z0-9'+.-]*|[0-9]+|[가-힣]+", text or "")


def _keep(w: str) -> bool:
    lw = w.lower().strip(".'-")
    return len(lw) >= 2 and lw not in STOP and w not in KO_STOP and not lw.isdigit()


def title_phrases(title: str) -> list[str]:
    """'Nobel Economist: Where He Sees the Real Money in AI' → ['Nobel Economist', 'Real Money AI']."""
    out = []
    for seg in re.split(r"[|:–—()\[\]!?,·/]+|\s-\s|\s#\S+", title or ""):
        allw = _words(seg)
        ws = [w for w in allw if _keep(w)]
        if not ws or (len(ws) == 1 and (len(ws[0]) < 3 or not (ws[0][:1].isupper() or re.match(r"[가-힣]", ws[0])))):
            continue  # 'My Journey'처럼 뜻 없는 한 낱말 구절은 뺀다
        if len(allw) <= 8:  # 짧은 구절은 원래 말 그대로(유튜브 검색은 자연스러운 말을 더 잘 찾는다)
            out.append(re.sub(r"\s+", " ", re.sub(r"[^\w\s'+.&-]", " ", seg)).strip())
        else:  # 긴 구절은 군더더기 말을 빼고 줄인다(숫자는 남김: 'at 56', '20 Days')
            out.append(" ".join(w for w in allw if _keep(w) or w.isdigit())[:60])
    return out


def hashtags(description: str) -> list[str]:
    tags = re.findall(r"#([^\s#]{2,40})", description or "")
    return [t for t in tags if t.lower() not in GENERIC_TAGS and not t.isdigit()]


def _squash(t: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", str(t or "").lower())


def _brand(t: str, channel: str) -> bool:
    """채널 이름이 들어간 태그·해시태그('silicon valley girl podcast', '#siliconvalleygirl')는 그 채널 자기 영상만 찾게 해서 뺀다."""
    a, b = _squash(t), _squash(channel)
    return bool(a and b and (a in b or b in a))


def good_tags(tags: list[str], channel: str = "") -> list[str]:
    out = []
    for t in tags or []:
        t = str(t).strip()
        lt = t.lower()
        if not t or lt in GENERIC_TAGS or _brand(t, channel) or len(t) > 40:
            continue
        if len([w for w in _words(t) if _keep(w)]) >= 1:
            out.append(t)
    # 여러 낱말 태그(주제가 분명함)를 먼저
    return sorted(out, key=lambda t: -len(t.split()))


KO_TAIL = re.compile(r"(에서는|에서|으로|에게|까지|부터|이라는|라는|이랑|하고|이고|들이|들을|들은|이|가|을|를|은|는|의|에|로|와|과|도|만)$")


def transcript_topics(texts: list[str], n: int = 3, anchor: set[str] | None = None) -> list[str]:
    """자막에서 자주 나온 두 낱말 묶음. 세 번 넘게 나와야 하고, 제목·태그와 겹치는 말이 있으면 앞으로
    (자막에 우연히 많이 나온 'need sure', 'steve jobs' 같은 말이 검색어가 되지 않게 — 실사용 점검)."""
    words = []
    for w in _words(" ".join(texts or [])):
        if re.match(r"[가-힣]", w):
            w = KO_TAIL.sub("", w)
            if len(w) < 2 or w in KO_STOP:
                continue
        elif not _keep(w) or len(w) < 3:
            continue
        words.append(w.lower())
    pairs = Counter(zip(words, words[1:]))
    anchor = {a.lower() for a in (anchor or set())}
    ranked = sorted(pairs.items(), key=lambda kv: -(kv[1] * (3 if anchor and (kv[0][0] in anchor or kv[0][1] in anchor) else 1)))
    out = []
    for (a, b), c in ranked[:60]:
        if c < 3 or a == b:
            continue
        if anchor and not (a in anchor or b in anchor) and c < 6:
            continue  # 제목·태그와 상관없는 말은 아주 자주 나올 때만
        term = f"{a} {b}"
        if any(term in o or o in term for o in out):
            continue
        out.append(term)
        if len(out) >= n:
            break
    return out


def series_terms(examples: list[dict], user_keywords: list[str] | None = None, source: str = "",
                 limit: int = MAX_TERMS) -> list[dict]:
    """시리즈 하나의 검색어 목록 [{term, from}]. examples: [{title, tags, description, transcript(글 목록), channel}]."""
    pools: list[tuple[str, list[str]]] = [("회원이 넣은 검색어", list(user_keywords or []))]
    if source.strip():
        pools.append(("회원이 쓴 원본 설명", [source.strip()]))
    titles, tag_l, hash_l, tr_l = [], [], [], []
    for i, ex in enumerate(examples):
        ph = title_phrases(ex.get("title") or "")
        titles += ph[:2]
        tag_l += good_tags(ex.get("tags") or [], ex.get("channel") or "")[:3]
        hash_l += [h for h in hashtags(ex.get("description") or "") if not _brand(h, ex.get("channel") or "")][:2]
        anchor = {w for w in _words(" ".join([ex.get("title") or ""] + [str(t) for t in (ex.get("tags") or [])] + [source])) if _keep(w) or re.match(r"[가-힣]", w)}
        tr_l += transcript_topics(ex.get("transcript") or [], 2, anchor)
    pools += [("예시 제목", titles), ("예시 태그", tag_l), ("설명란 해시태그", hash_l), ("자막에 자주 나온 말", tr_l)]
    # 출처를 번갈아 가며 고른다(한 출처가 검색어를 독차지하지 않게)
    out, seen = [], set()
    queues = [(name, [t for t in items if t]) for name, items in pools]
    while len(out) < limit and any(q for _, q in queues):
        for name, q in queues:
            while q:
                t = re.sub(r"\s+", " ", q.pop(0)).strip()[:80]
                key = t.lower()
                if key and key not in seen and not any(key in s_ and len(key) < len(s_) * 0.6 for s_ in seen):
                    seen.add(key)
                    out.append({"term": t, "from": name})
                    break
            if len(out) >= limit:
                break
    # 긴 원래 제목은 맨 끝에 한 번(그 영상의 해설·반응 영상을 찾는 데는 여전히 쓸모 있음)
    for ex in examples[:1]:
        t = (ex.get("title") or "").strip()[:90]
        if t and t.lower() not in seen:
            out.append({"term": t, "from": "예시 원래 제목"})
    return out


TOPIC_STOP = {"how", "why", "what", "life", "changed", "months", "years", "days", "matter", "most", "skills", "become", "best",
              "real", "sees", "members", "dangerously", "where", "with",
              # 혼자서는 너무 넓은 말('Germany's future'에도 걸림 — 실사용 점검). 'future of work'처럼 구절로는 남긴다.
              "future", "work", "education", "business", "school", "money", "board", "world", "people", "story", "growth"}


def topic_words(texts: list[str]) -> set[str]:
    """시리즈 주제 낱말·구절(검색어·예시 제목·'어떤 원본'에서). 'AI'처럼 짧아도 대문자 약어는 남긴다.
    너무 넓은 낱말은 혼자서는 안 쓰고, 검색어 구절('future of work')로만 쓴다."""
    out = set()
    for t in texts:
        ws = _words(t)
        if 2 <= len(ws) <= 4 and not re.search(r"[가-힣]", t):
            out.add(" ".join(w.lower() for w in ws))
        for w in ws:
            lw = w.lower()
            if re.match(r"[가-힣]", w):
                w2 = KO_TAIL.sub("", w)
                if len(w2) >= 2 and w2 not in KO_STOP:
                    out.add(w2)
            elif (len(lw) >= 4 and lw not in STOP and lw not in TOPIC_STOP) or (w.isupper() and 2 <= len(w) <= 4):
                out.add(lw)
    return out


def on_topic(title: str, words: set[str]) -> bool:
    if not words:
        return True
    low = (title or "").lower()
    for w in words:
        if re.match(r"[가-힣]", w):
            if w in title:
                return True
        elif re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low):
            return True
    return False


ALIASES = {"ai": {"인공지능"}, "youtube": {"유튜브", "유튜버"}, "youtuber": {"유튜버"}, "money": {"돈"},
           "business": {"사업", "비즈니스"}, "startup": {"스타트업", "창업"}}


def core_words(example_titles: list[str], source: str = "") -> set[str]:
    """시리즈의 '핵심 주제 말': 참고 영상 제목 2개 이상에 함께 나온 말(+ '어떤 원본' 칸의 말).
    예) 참고 영상 세 개 제목에 모두 'AI' → 'ai'. 검색어 한 개에서 온 말('Nobel', 'self improvement')로
    노벨상 발표·자기계발 영상이 끼지 않게 한다. 참고 영상이 1개뿐이면 빈 집합(그땐 검색어 전체로 본다)."""
    cnt: Counter = Counter()
    for t in example_titles or []:
        for w in {x for x in topic_words([t]) if " " not in x}:
            cnt[w] += 1
    core = {w for w, c in cnt.items() if c >= 2}
    for w in list(core):  # 한국어 제목(자동 번역 포함)에서도 알아보게
        core |= ALIASES.get(w, set())
    if source.strip():
        core |= {x for x in topic_words([source]) if " " not in x}
    return core
