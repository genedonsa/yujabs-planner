"""v0.2 분석 흐름.

1. 내 경험 익히기: 내 채널 영상 대본 + 내가 쓴 소개 + 정보 링크 → '내가 나에 대해 말한 문장'만 모아 둔다.
2. 키워드: 롤모델·내 영상 제목에서 자동으로 뽑고, 회원이 뺀 것은 다시 넣지 않고 더한 것은 유지한다.
3. 소재 채널: 내 시리즈(예시 영상·소재 채널·검색어)로 먼저 찾고, 시리즈 소재가 없을 때만 롤모델 제목 키워드로 찾는다.
4. 레퍼런스: 롤모델 + 구독 리스트 + 검색에서 본 채널의 영상 중
   최근 N일(기본 7) · 조회수 M 이상(기본 1만) · 그 채널 평소(최근 3개월 롱폼 평균, 최근 N일 제외)의 K배 이상(기본 3).
   구독자 수는 보지 않는다. 지난번에 보여 준 영상은 뺀다.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
import urllib.request
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from . import access, collect, net
from .discover import anchor_word, field_keywords, keywords as auto_keywords, shared_keywords, topic_words
from .surge import Video

HOME = Path.home() / "유잡스 기획"
DEFAULT_CRITERIA = {"days": 30, "min_views": 3000, "ratio": 3.0, "region": "all"}  # 시트 base 행이 없을 때의 유잡스 기준(시리즈 미정 · 최근 1달)
BASELINE_DAYS = 90
SELF_MARK = re.compile(r"(저는|제가|저도|저희|제\s|나는|내가|우리\s?회사|저한테|제\s?채널|저 같은|저처럼|제 경험|해\s?봤|했었|했는데|였는데)")


def _friendly(e: Exception) -> str:
    """유튜브 오류를 회원이 알아들을 말로."""
    m = str(e)
    if "does not exist" in m or "404" in m:
        return "이 주소로 채널을 찾지 못했어요"
    if "confirm you" in m or "bot" in m:
        return "유튜브가 잠깐 막았어요. 조금 뒤 다시 해 주세요"
    if "timed out" in m or "Connection" in m or "Network" in m or "urlopen error" in m:
        return "인터넷 연결이 불안정해요"
    if "decompress" in m or "compression" in m:
        return "유튜브에서 받은 내용이 깨져서 왔어요. 잠시 뒤 다시 해 주세요"
    if re.search(r"[가-힣]", m):
        return m[:300]  # 이미 회원용 문장
    return "알 수 없는 오류가 났어요 (" + m[:80] + ")"


def _no_videos(e: Exception) -> bool:
    m = str(e).lower()
    return "does not have a videos tab" in m or "no videos" in m or "has no videos" in m


def _today() -> date:
    return date.today()


# ---------- 1. 내 경험 ----------
def _page_text(url: str, limit: int = 6000) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (CornBot)"})
    with net.urlopen(req, timeout=20) as r:
        raw = r.read(800_000).decode("utf-8", "ignore")
    raw = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
    meta = " ".join(re.findall(r'(?i)<meta[^>]+(?:name|property)="(?:description|og:description|og:title)"[^>]+content="([^"]*)"', raw))
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
    text = re.sub(r"\s+", " ", meta + " " + text).strip()
    return text[:limit]


# 기획에 쓸모없는 말버릇 문장(인사·안내·맞장구)은 '내 경험'에서 뺀다
FILLER = re.compile(r"말씀드리|소개해 드릴|보도록 하겠|댓글에 적어|구독(과|이랑| 버튼| 부탁|해 ?주)|좋아요 ?(와|랑|버튼|눌러|부탁)|알림 설정|첨부한 화면|나와 있을 거|그렇죠|그렇습니다\.?$|있을 거예요\.?$")
DEED = re.compile(r"\d|했|였|됐|었|만들|운영|벌|키웠|시작|그만|퇴사|회사|실패|성공|경험|처음|년|개월|명|원")


def _meaty(t: str) -> bool:
    """경험으로 쓸 만한 문장인지: 군말이 아니고, 한 일·숫자·겪은 일이 들어 있고, 너무 짧지 않다."""
    t = (t or "").strip()
    return len(t) >= 18 and not FILLER.search(t) and bool(DEED.search(t))


def _self_sentences(text: str, cap: int) -> list[str]:
    sents = re.split(r"(?<=[.!?요다])\s+", text)
    out = [s.strip() for s in sents if 12 <= len(s.strip()) <= 220 and SELF_MARK.search(s) and _meaty(s)]
    return out[:cap]


def _yt_id(url: str) -> str:
    m = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/live/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def learn_me(s: dict, log: Callable[[str], None], max_videos: int = 12) -> dict:
    """내 영상 대본·내가 넣은 링크에서 '내 경험' 문장을 익힌다.
    한 번 읽은 영상·링크는 me.json에 기억해 두고 다시 읽지 않는다(분석할 때마다 수십 번씩 유튜브를 읽어 막히는 것 방지)."""
    try:
        me_ch, vids = collect.channel_videos(s["my_channel"], 60)
    except Exception as e:  # noqa: BLE001
        # 롱폼이 하나도 없는 채널(처음 시작·쇼츠만)은 유튜브가 '동영상 탭이 없다'는 오류를 준다.
        # 여기서 멈추면 분석 전체가 끝나 버리므로(30명 점검에서 18명), 내 채널 없이 롤모델로 계속한다.
        log("내 채널에는 아직 롱폼이 없어서, 롤모델 채널로 내 분야를 찾을게요" if _no_videos(e)
            else "내 채널을 읽지 못해 건너뛰어요 (" + _friendly(e) + ")")
        me_ch, vids = {}, []
    longs = [v for v in vids if not v.is_short]
    top = sorted(longs, key=lambda v: v.views, reverse=True)[:6]
    try:
        old = json.loads((HOME / "me.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    learned: dict = dict(old.get("learned") or {})  # 영상 ID 또는 링크 → 익힌 문장들
    exp: list[dict] = []
    intro = (s.get("intro") or "").strip()
    if intro:
        exp.append({"src": "내가 쓴 소개", "text": intro})

    def from_video(vid: str, title: str, src: str, cap: int):
        if vid not in learned:
            log(f"내 영상 대본 읽는 중: {title[:30]}")
            try:
                d = collect.video_transcript(f"https://www.youtube.com/watch?v={vid}")
            except Exception as e:  # noqa: BLE001
                log("  건너뜀 (" + _friendly(e) + ")")
                return
            text = " ".join(x["text"] for x in d.get("transcript") or [])
            if not text:  # 자막을 못 받았으면 기억하지 않고 다음 분석 때 다시 시도
                return
            learned[vid] = _self_sentences(text, cap)
        exp.extend({"src": src, "text": x} for x in learned[vid])

    for v in longs[:max_videos]:
        from_video(v.id, v.title, f"내 영상 · {v.title[:40]}", 12)
    for url in [u for u in s.get("links", []) if u.strip()]:
        vid = _yt_id(url)
        if vid:  # 유튜브 영상 링크는 페이지가 아니라 대본에서 익힌다
            from_video(vid, url, url, 15)
            continue
        if url not in learned:
            log(f"링크 읽는 중: {url[:50]}")
            try:
                t = _page_text(url)
                learned[url] = _self_sentences(t, 15) or ([t[:600]] if t else [])
            except Exception as e:  # noqa: BLE001
                log(f"  못 읽었어요 ({str(e)[:60]})")
                continue
        exp += [{"src": url, "text": x} for x in learned[url]]
    me = {"name": me_ch.get("name"), "url": s["my_channel"], "handle": me_ch.get("handle"),
          "subs": me_ch.get("subs"), "avatar": me_ch.get("avatar"), "video_count": len(vids),
          "long_count": len(longs), "titles": [v.title for v in vids],
          "top": [{"id": v.id, "title": v.title, "views": v.views} for v in top],
          "experience": exp, "learned": learned}
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "me.json").write_text(json.dumps(me, ensure_ascii=False, indent=2), encoding="utf-8")
    return me


def experience_text(me: dict, limit: int = 9000) -> str:
    lines, n, seen = [], 0, []
    for e in me.get("experience", []):
        if e.get("src") != "내가 쓴 소개" and not _meaty(e.get("text", "")):
            continue  # 예전에 익혀 둔 말버릇 문장도 자료에는 넣지 않는다
        key = re.sub(r"[\W_]+", "", e.get("text", ""))
        if not key or any(key in k for k in seen):
            continue  # 같은 문장이 여러 영상에서 겹쳐 들어온 것(내용은 그대로, 중복만 뺌)
        seen.append(key)
        line = f"- ({e['src']}) {e['text']}"
        if n + len(line) > limit:
            break
        lines.append(line)
        n += len(line)
    return "\n".join(lines) or "(아직 익힌 경험이 없어요)"


# ---------- 2. 키워드 ----------
def merge_keywords(auto: list[str], s: dict) -> list[str]:
    nf = lambda k: unicodedata.normalize("NFC", str(k)).strip()
    removed = {nf(k) for k in s.get("kw_removed", [])}
    out: list[str] = []
    for k in [nf(k) for k in auto if nf(k) not in removed] + [nf(k) for k in s.get("kw_added", [])]:
        if k and k not in out:
            out.append(k)
    return out


# ---------- 3·4. 채널 평소, 벤치마킹, 레퍼런스 ----------
def baseline(vids: list[Video], today: date, recent_days: int) -> float:
    lo = today - timedelta(days=BASELINE_DAYS)
    pool = [v.views for v in vids if not v.is_short and v.views >= 10 and v.upload_date
            and lo <= v.upload_date and (today - v.upload_date).days > recent_days]
    if len(pool) < 3:  # 3개월 안 영상이 적으면 최근 30편으로 대신
        pool = [v.views for v in vids if not v.is_short and v.views >= 10 and v.upload_date
                and (today - v.upload_date).days > recent_days][:30]
    return sum(pool) / len(pool) if pool else 0.0


def hits(ch: dict, vids: list[Video], base: float, today: date, c: dict) -> list[dict]:
    out = []
    for v in vids:
        if v.is_short or not v.upload_date or base <= 0:
            continue
        age = (today - v.upload_date).days
        if age > c["days"] or v.views < c["min_views"]:
            continue
        r = v.views / base
        if base < 1000:  # 평소 조회수가 너무 적은 채널은 배수가 부풀어서 뺀다 (평소 288회 → 287배 같은 경우)
            continue
        if r >= c["ratio"]:
            out.append({"id": v.id, "title": v.title, "channel": ch.get("name") or v.channel_name,
                        "channel_id": ch.get("id"), "views": v.views, "ratio": round(r, 1),
                        "baseline": int(base), "upload_date": v.upload_date.isoformat(), "age": age,
                        "duration": v.duration, "url": f"https://youtu.be/{v.id}",
                        "thumb": f"https://i.ytimg.com/vi/{v.id}/mqdefault.jpg", "orig_title": v.extra.get("orig_title") or ""})
    return out


def _tag_format(ref: dict, formats: list[str], found_by: dict, words_of: dict | None = None) -> str:
    if ref["id"] in found_by:
        return found_by[ref["id"]]
    title = ref["title"].lower()
    best, score = "", 0
    for f in formats:
        words = [w for w in re.findall(r"[가-힣A-Za-z]{2,}", (words_of or {}).get(f, f).lower())]
        sc = sum(1 for w in words if w in title)
        if sc > score:
            best, score = f, sc
    return best


def _same_channel(a: str, b: str) -> bool:
    import urllib.parse as up
    norm = lambda u: up.unquote((u or "").strip().lower()).split("?")[0].rstrip("/").replace("https://", "").replace("http://", "").replace("m.youtube", "www.youtube").replace("www.", "").removesuffix("/videos").removesuffix("/featured")
    return bool(a and b) and norm(a) == norm(b)


def _me_roles_cache(s: dict, max_age: float = 3 * 86400) -> dict | None:
    import time as _t
    try:
        d = json.loads((HOME / "cache_me_roles.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if _t.time() - float(d.get("at") or 0) > max_age or d.get("role_models") != list(s.get("role_models", [])) \
            or d.get("my_channel") != s.get("my_channel", ""):
        return None
    return d if d.get("me") and isinstance(d.get("groups"), list) else None


def _save_me_roles(s: dict, me: dict, roles: list, groups: list) -> None:
    import time as _t
    try:
        (HOME / "cache_me_roles.json").write_text(json.dumps(
            {"at": _t.time(), "role_models": list(s.get("role_models", [])), "my_channel": s.get("my_channel", ""),
             "me": me, "roles": roles, "groups": groups}, ensure_ascii=False, default=str), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        pass


def analyze(s: dict, log: Callable[[str], None] = print, step: Callable[[str], None] = lambda k: None,
            only: str | None = None, fresh: list[str] | None = None) -> dict:
    """only=시리즈 이름이면 '이 시리즈 더 찾기': 그 시리즈만 더 깊게(검색어 20개·검색마다 40편·두 가지 정렬) 찾고,
    다른 시리즈 영상은 지난 결과 그대로 둔다."""
    if not access.check_saved(s):
        raise PermissionError("회원 확인이 안 됐어요. 콘봇 창에서 학원월드에서 받은 회원 코드를 넣어 주세요.")
    today = _today()
    from . import series as SR
    ser = SR.load(s)  # 회원 시리즈 (예전 '포맷'은 이름만 있는 시리즈로)
    if only and not any(x["name"] == only for x in ser):
        raise ValueError(f"'{only}' 시리즈를 찾지 못했어요.")
    try:
        prev_all = json.loads((HOME / "last_result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev_all = {}
    prev_ser = {x.get("name"): x for x in prev_all.get("series") or [] if isinstance(x, dict)}
    work = [x for x in ser if not only or x["name"] == only]  # 이번에 찾을 시리즈
    for x in ser:
        if x not in work:  # 더 찾지 않는 시리즈는 지난 결과의 검색어·예시 제목을 그대로 보여 준다
            for k in ("search_terms", "example_titles", "channels"):
                if prev_ser.get(x["name"], {}).get(k):
                    x[k] = prev_ser[x["name"]][k]
            x.setdefault("example_titles", [])
    mds = SR.modes(HOME)  # 유잡스 기준(배수·조회수)은 대표 시트에서 (업데이트 없이 바뀜)
    b = SR.base_from(mds)
    # 시리즈가 정해지지 않은 영상: 같은 유잡스 기준, 최근 1달 (회원이 바꿀 수 없음)
    c = SR.criteria_for(SR.DEFAULT_DAYS, b)
    for x in ser:
        x["mode_label"] = SR.period_label(x["days"], b)
    formats = [x["name"] for x in ser]
    crit_of = {x["name"]: SR.criteria_for(x["days"], b) for x in ser}
    loose = {"days": max([c["days"]] + [v["days"] for v in crit_of.values()]),
             "min_views": min([c["min_views"]] + [v["min_views"] for v in crit_of.values()]),
             "ratio": min([c["ratio"]] + [v["ratio"] for v in crit_of.values()]), "region": "all"}

    # '이 시리즈 더 찾기·검색어 늘리기'에는 내 채널·롤모델을 다시 읽을 필요가 없다(261204 대표 점검: 누를 때마다
    # '내 채널과 내 경험 읽기'·'롤모델 채널 읽기'로 시간이 걸렸다). 최근(3일 안) 읽은 것을 그대로 쓴다.
    cached = _me_roles_cache(s) if only else None
    channel_vids: dict = {}
    if cached:
        me, roles, groups = cached["me"], cached["roles"], cached["groups"]
        titles = [t for g in groups for t in g]
        failed_roles = []
        step("search")
        log("내 채널·롤모델은 지난번에 읽은 것을 그대로 써요(이 시리즈 영상만 더 찾아요).")
        role_urls: list = []
    else:
        step("me"); log("내 채널과 내 경험을 읽는 중…")
        me = learn_me(s, log)
        step("models")
        roles, titles = [], list(me["titles"])
        groups = [list(me["titles"])]
        failed_roles = []
        role_urls = list(s.get("role_models", []))
    for url in role_urls:
        log(f"롤모델 채널 읽는 중: {url}")
        try:
            ch, vids = collect.channel_videos(url, 60)
        except Exception as e:
            log("  건너뜀 (" + _friendly(e) + ")")
            failed_roles.append(url)
            continue
        ch["avg"] = int(baseline(vids, today, c["days"]))
        ch["video_count"] = len(vids)
        ch["is_me"] = _same_channel(url, s.get("my_channel", ""))
        roles.append(ch)
        channel_vids[ch["id"]] = (ch, vids)
        titles += [v.title for v in vids]
        groups.append([v.title for v in vids])

    if not roles and failed_roles:
        raise RuntimeError("롤모델 채널을 하나도 읽지 못했어요. 주소가 맞는지 확인해 주세요: " + ", ".join(failed_roles[:3]))
    if not cached:
        _save_me_roles(s, me, roles, groups)
    anchor = anchor_word(groups[1:] or groups)  # 롤모델 제목 기준 분야 대표 말
    from .discover import YOUTUBE_FIELD_WORDS
    yt_field = anchor in ("유튜브", "youtube", "유튜버")
    if yt_field:  # 유튜브 교육 분야면 '유튜브' 대신 더 좁은 말을 검색어 앞에 붙이지 않는다(키워드가 이미 유튜브 용어)
        anchor = "유튜브"
    keep = YOUTUBE_FIELD_WORDS if yt_field else frozenset()
    auto = field_keywords(groups, keep, yt_field)  # '유튜브 수익화'처럼 분야를 나타내는 구문 먼저
    # 롤모델들이 주로 다루는 낱말 — 찾은 채널이 이 중 2개 이상을 다뤄야 같은 분야로 본다
    role_topic = topic_words([t for g in (groups[1:] or groups) for t in g], keep, 60)
    kws = merge_keywords(auto, s)
    role_ids = {r["id"] for r in roles}
    # 롤모델 칸에 내 채널을 넣었으면 '나보다 작은 채널'만 찾으면 거의 없다 → 나와 비슷한 규모(5배까지)로 찾는다
    # 내 채널이 아직 작으면(구독자 수백 명) 5배로도 거의 없으니, 최소 구독자 10만·평소 조회 5만까지는 본보기로 삼는다
    role_subs = [max(r["subs"] * 5, 100_000) if r.get("is_me") else r["subs"] for r in roles if r.get("subs")]
    role_avg = [max(r["avg"] * 5, 50_000) if r.get("is_me") else r["avg"] for r in roles if r.get("avg")]
    # 롤모델 중 가장 큰 채널보다 작으면 본보기로 삼는다 (롤모델을 늘리면 찾는 범위도 넓어짐)
    max_subs = max(role_subs) if role_subs else None
    max_avg = max(role_avg) if role_avg else None

    step("search"); log(f"키워드: {', '.join(kws)} (분야: {anchor or '-'})")
    found_count: Counter = Counter()
    found_kw: dict[str, set] = {}
    found_by_format: dict[str, str] = {}
    found_vids: set[str] = set()
    def q(k: str) -> str:  # '비즈니스' 대신 '유튜브 비즈니스'처럼 분야 말을 붙여 검색
        return f"{anchor} {k}" if anchor and anchor not in k.lower() and not k.startswith(anchor[:2]) else k
    # 시리즈 예시 영상(소재로 쓰고 싶은 원본): 그 채널은 소재 채널로, 원래 제목은 검색어로
    example_ids: set[str] = set()
    for x in ser:
        for url in x.get("examples") or []:
            m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url)
            if m:
                example_ids.add(m.group(1))
    for x in work:
        x["channels"] = list(x["channels"])
        x["example_titles"] = []
        for url in x.get("examples") or []:
            log(f"시리즈 '{x['name']}' 예시 영상 읽는 중: {url}")
            try:
                info = collect.video_info(url, original=True)
            except Exception as e:  # noqa: BLE001
                log("  건너뜀 (" + _friendly(e) + ")")
                continue
            if info.get("id"):
                example_ids.add(info["id"])
            ch_url = (f"https://www.youtube.com/channel/{info['channel_id']}" if info.get("channel_id")
                      else info.get("channel_url"))
            if ch_url and ch_url not in x["channels"]:
                x["channels"].append(ch_url)
            if info.get("title"):
                x["example_titles"].append(info["title"])
            meta = {"title": info.get("title") or "", "tags": info.get("tags") or [], "description": info.get("description") or "",
                    "channel": info.get("channel") or "", "transcript": []}
            if len(x.setdefault("_ex_meta", [])) < 4:  # 예시 4편까지는 자막도 읽어 그 영상이 실제로 다루는 주제를 검색어로
                try:
                    t = collect.video_transcript(url, original=True)
                    meta["transcript"] = [r.get("text", "") for r in (t.get("transcript") or [])][:1500]
                    meta["tags"] = meta["tags"] or t.get("tags") or []
                    meta["description"] = meta["description"] or t.get("description") or ""
                except Exception:  # noqa: BLE001 — 자막을 못 읽어도 제목·태그로 찾는다
                    pass
            x["_ex_meta"].append(meta)
    # 레퍼런스는 시리즈(예시 영상·소재 채널·검색어)로 찾는 게 먼저. 롤모델은 '이 분야로 사업이 되나'를 보는 기준이라,
    # 롤모델 제목에서 뽑은 키워드 검색은 소재가 정해진 시리즈가 하나도 없을 때만 쓴다(회원이 직접 넣은 키워드는 늘 씀).
    has_material = any(x.get("examples") or x.get("keywords") or x.get("channels") for x in ser)
    added = {unicodedata.normalize("NFC", str(k)).strip() for k in s.get("kw_added", [])}
    search_kws = [k for k in kws if k in added] if has_material else kws
    if only:
        search_kws = []  # 시리즈 하나만 더 찾을 땐 롤모델·회원 키워드 검색은 건너뛴다
    search_mode = "series" if has_material else "role"
    if has_material:
        log("시리즈 소재(예시 영상·소재 채널·검색어)로 찾아요. 롤모델 키워드는 시리즈 소재가 없을 때만 써요.")
    search_terms = [(q(k), k, None, 30, "KR", "relevance", None) for k in search_kws]
    for x in work:  # 시리즈 이름·검색어·예시 제목으로도 찾고, 찾은 영상은 그 시리즈로 묶는다
        d = crit_of[x["name"]]["days"]
        # 시리즈 이름은 예시 영상·검색어가 없을 때만 검색어로 쓴다(이름은 '해외 사례 소개'처럼 검색에 약한 말이 많음)
        from . import keywords as KW
        x["search_terms"] = KW.series_terms(x.pop("_ex_meta", []), x["keywords"], x.get("source") or "", limit=20 if only else KW.MAX_TERMS)
        if fresh and only and x["name"] == only:  # 방금 늘린 검색어는 빠짐없이 먼저 검색한다(전엔 다른 출처와 번갈아 골라 절반이 안 쓰였다)
            fk = {t.lower() for t in fresh}
            x["search_terms"] = [{"term": t, "from": "새로 늘린 검색어"} for t in fresh] + \
                [t for t in x["search_terms"] if t["term"].lower() not in fk][:8]
        if not x["search_terms"]:
            x["search_terms"] = [{"term": x["name"], "from": "시리즈 이름"}]
        log(f"시리즈 '{x['name']}' 검색어 {len(x['search_terms'])}개: " + ", ".join(f"{t['term']}({t['from']})" for t in x["search_terms"]))
        # 해외 시리즈(참고 영상 제목이 한글이 아님)는 영어 검색어를 미국·영어 기준으로, 한국어 검색어는 한국 기준으로 찾는다.
        # 앞쪽 검색어 6개는 '관련도 순'과 '조회수 순'으로 두 번 본다(상위 20편만 보는 치우침을 줄임).
        overseas = any(t and not _hangul(t) for t in x["example_titles"])
        abroad = collect.region_of([t for t in x["example_titles"] if t and not _hangul(t)]) if overseas else "KR"
        for i, t in enumerate(x["search_terms"]):
            # 한글 검색어는 한국, 그 밖은 검색어 자체의 언어로(일본어 검색어 → 일본 유튜브). 영어면 참고 영상 나라 기준
            own = collect.region_of([t["term"]])
            t["region"] = "KR" if _hangul(t["term"]) or not overseas else (own if own != "US" else abroad if abroad != "KR" else "US")
            for sort in (("relevance", "views") if (i < 6 or only) else ("relevance",)):
                search_terms.append((t["term"][:90], x["name"], x["name"], d, t["region"], sort, t))
    series_found: list[str] = []  # 시리즈 검색에서 나온 채널 (주제가 롤모델과 달라도 그 영상은 본다)
    ser_hits: dict[tuple[str, str], set] = {}  # (시리즈, 채널) → 걸린 검색어들
    for term, label, fmt, days, region, sort, tref in search_terms:
        log(f"검색 중: {term} ({'해외·영어' if region == 'US' else '한국'}{' · 조회수 순' if sort == 'views' else ''})")
        try:
            res = collect.search(term, 40 if only else 20, days=max(days, 7), region=region, sort=sort)
        except Exception as e:
            log(f"  검색 실패 ({str(e)[:60]})")
            continue
        if tref is not None:
            tref["found"] = tref.get("found", 0) + len(res)
        for v in res:
            if fmt and v.channel_id and v.channel_id not in role_ids and not v.is_short:
                ser_hits.setdefault((fmt, v.channel_id), set()).add(term)
            if not v.channel_id or v.channel_id in role_ids or v.is_short:
                continue
            found_count[v.channel_id] += 1
            found_vids.add(v.id)
            found_kw.setdefault(v.channel_id, set()).add(label)
            if fmt:
                found_by_format.setdefault(v.id, fmt)
                if v.channel_id not in series_found:
                    series_found.append(v.channel_id)

    # 시리즈마다 회원이 넣은 '소재 채널' — 그 시리즈의 찾기 방식으로 영상을 고른다
    series_ch: dict[str, str] = {}
    for x in ser:
        for url in x["channels"]:
            if x not in work:
                continue  # 더 찾지 않는 시리즈 채널은 읽지 않는다(그 영상은 지난 결과에서 그대로)
            log(f"시리즈 '{x['name']}' 채널 읽는 중: {url}")
            try:
                ch, vids = collect.channel_videos(url, 60)
            except Exception as e:  # noqa: BLE001
                log("  건너뜀 (" + _friendly(e) + ")")
                continue
            ch["avg"] = int(baseline(vids, today, 7))
            ch["video_count"] = len(vids)
            channel_vids.setdefault(ch["id"], (ch, vids))
            series_ch.setdefault(ch["id"], x["name"])

    # 한 시리즈의 서로 다른 검색어 2개 이상에 걸린 채널은 그 시리즈를 꾸준히 다루는 채널로 보고, 검색에 안 걸린 영상까지
    # 최신순 목록에서 고른다(검색 순위와 상관없는 가장 중립적인 경로).
    explicit_ser = set(series_ch)  # 회원이 넣은 참고 영상·소재 채널(이 채널 영상은 주제 거르기 없이 다 본다)
    auto_ser: set[str] = set()  # 검색으로 넓힌 시리즈 채널(회원이 넣은 채널이 아님) → 주제 맞는 영상만
    for (fmt_, cid), terms_ in ser_hits.items():
        if len(terms_) >= 2 and cid not in series_ch and cid not in role_ids:
            series_ch[cid] = fmt_
            auto_ser.add(cid)
            log(f"시리즈 '{fmt_}' 채널로 더함: 검색어 {len(terms_)}개에 걸린 채널")
    subs = s.get("subs")  # 회원이 고른 구독 리스트 (채널 id → 정보)
    subs = dict(subs) if isinstance(subs, dict) else {}
    removed_subs = set(s.get("subs_removed", []))
    step("bench")
    bench = []
    check_ids = [cid for cid, _ in found_count.most_common(25)] if not only else []
    why: Counter = Counter()
    topic_ok: dict[str, bool] = {}
    check_ids += [cid for cid in series_found[:12] if cid not in check_ids]
    check_ids += [cid for cid in series_ch if cid not in check_ids and cid not in channel_vids]  # 검색어 2개 이상에 걸린 시리즈 채널
    check_ids += [cid for cid in subs if cid not in check_ids] if not only else []
    for cid in check_ids:
        try:
            ch, vids = collect.channel_videos(f"https://www.youtube.com/channel/{cid}", 40)
        except Exception:
            continue
        ch["avg"] = int(baseline(vids, today, c["days"]))
        ch["video_count"] = len(vids)
        ch["keywords"] = sorted(found_kw.get(cid, set()))[:4]
        channel_vids[cid] = (ch, vids)
        smaller = (ch.get("subs") is not None and max_subs and ch["subs"] < max_subs) or \
                  (ch.get("subs") is None and max_avg and ch["avg"] and ch["avg"] < max_avg)
        recent_long = sum(1 for v in vids if not v.is_short and v.upload_date and (today - v.upload_date).days <= 30)
        ch["recent_30"] = recent_long
        # 같은 분야인지: 그 채널 영상 제목 2개 이상에 분야 말이나 키워드가 들어 있어야 한다
        terms = [t.lower() for t in ([anchor] if anchor else []) + kws + formats if t]
        if yt_field:  # 유튜브 교육 분야는 제목에 유튜브 이야기가 있어야 같은 분야 ('회사'·'시대' 같은 말로는 부족)
            terms = sorted(YOUTUBE_FIELD_WORDS | {"유튜브", "youtube"} | {f.lower() for f in formats})
        n_hit = sum(1 for v in vids if any(t in v.title.lower() for t in terms))
        on_topic = n_hit >= 2 and (not yt_field or n_hit >= 0.25 * len(vids))  # 여행 브이로그가 '구독자 1만 기념' 몇 편으로 끼지 않게
        shared = topic_words([v.title for v in vids], keep) & role_topic
        ch["shared_topic"] = sorted(shared)[:6]
        topic_ok[cid] = on_topic and (len(shared) >= 2 or not role_topic)
        # 너무 작은 채널(구독자 1천 미만이거나 평소 조회수 1천 미만)은 참고가 어려워 뺀다
        big_enough = (ch.get("subs") or 0) >= 1000 and (ch["avg"] or 0) >= 1000
        manual = cid in subs and not (subs.get(cid) or {}).get("auto")  # 회원이 직접 넣은 채널은 늘 포함
        if manual or (smaller and big_enough and recent_long >= 1 and topic_ok[cid] and cid not in removed_subs):
            bench.append(ch)
        else:
            why[("롤모델보다 큼" if not smaller else "너무 작음" if not big_enough else
                 "최근 30일 롱폼 없음" if recent_long < 1 else "분야 다름" if not on_topic else
                 "롤모델과 주제 다름" if not topic_ok[cid] else "직접 뺀 채널")] += 1
    log(f"벤치마킹 후보 {len(check_ids)}곳 → {len(bench)}곳" + (" (빠진 이유: " + ", ".join(f"{k} {n}" for k, n in why.most_common()) + ")" if why else "")
        + (f" · 기준 구독자 {max_subs:,}명 미만" if max_subs else ""))
    # 롤모델과 같은 분야로 찾은 채널은 전부 구독 리스트에 (회원이 직접 뺀 채널은 다시 넣지 않음)
    bench_ids = {ch["id"] for ch in bench}
    for cid in [k for k, v in subs.items() if isinstance(v, dict) and v.get("auto") and k not in bench_ids]:
        subs.pop(cid)  # 콘봇이 넣었던 채널이 이번엔 분야 기준에 안 맞으면 뺀다
    for ch in bench:
        if ch["id"] not in removed_subs:
            subs.setdefault(ch["id"], {"name": ch["name"], "auto": True})
    for ch in bench:
        ch["subscribed"] = ch["id"] in subs

    step("pick")
    shown = set()
    if HOME.exists():
        for d in HOME.iterdir():
            f = d / "refs.json"
            if d.is_dir() and d.name != today.isoformat() and f.exists():
                try:
                    shown |= {r["id"] for r in json.loads(f.read_text(encoding="utf-8"))}
                except (OSError, ValueError, KeyError):
                    pass
    refs, seen = [], set()
    words_of = {x["name"]: " ".join([x["name"]] + x["keywords"]) for x in ser}
    from . import keywords as KW
    topic_of = {x["name"]: (KW.core_words(x.get("example_titles") or [], x.get("source") or "")
                            or KW.topic_words([t["term"] for t in x.get("search_terms") or []] + (x.get("example_titles") or []) + [x.get("source") or ""]))
                for x in ser}
    for cid, (ch, vids) in channel_vids.items():
        source = ("롤모델" if cid in role_ids else "시리즈 채널" if cid in series_ch else
                  "구독 리스트" if cid in subs else "키워드 검색")
        for h in hits(ch, vids, baseline(vids, today, 7), today, loose):
            if h["id"] in seen:
                continue  # (회원이 참고 영상으로 넣은 영상도 조건을 넘으면 보여 준다 — 261204 대표 요청)
            # 지난번에 보여 준 영상은 빼지 않고 뒤로 보낸다(빼면 다시 찾을 때마다 목록이 줄어서 '못 찾았어요'가 됨, 실사용 점검에서 발견)
            h["seen_before"] = h["id"] in shown
            fmt = series_ch.get(cid) or found_by_format.get(h["id"])
            if not fmt and source != "롤모델":  # 롤모델 영상은 제목 낱말이 겹친다고 시리즈에 넣지 않는다('AI'가 겹쳐 '해외 AI 시리즈'에 롤모델 영상만 들어가던 문제)
                fmt = _tag_format(h, formats, {}, words_of)
            fmt = fmt or ""
            cc = crit_of.get(fmt, c)  # 그 시리즈의 찾기 방식 (시리즈가 없으면 유잡스 기본)
            if h["age"] > cc["days"] or h["views"] < cc["min_views"] or h["ratio"] < cc["ratio"]:
                continue
            if fmt in topic_of and (cid in auto_ser or source == "키워드 검색") and \
                    not KW.on_topic(h["title"] + " " + h.get("orig_title", ""), topic_of[fmt]):
                continue  # 검색으로 찾거나 넓힌 채널의 영상은 그 시리즈 주제 말이 제목에 있을 때만(유튜브 검색이 'future of work'에
                #           "Germany's future" 정치 인터뷰를 섞어 주는 경우가 있었음 — 실사용 점검). 회원이 넣은 참고 영상 채널은 그대로.
            if source == "키워드 검색" and not topic_ok.get(cid) and h["id"] not in found_by_format:
                continue  # 롤모델과 주제가 다른 채널(키워드 하나만 걸린 채널)의 영상은 레퍼런스로 쓰지 않는다
            if source == "키워드 검색" and h["id"] not in found_vids:
                continue  # 검색으로만 알게 된 채널은 검색에 걸린 그 영상만 (채널의 다른 주제 영상은 뺌)
            if source == "키워드 검색" and yt_field and h["id"] not in found_by_format and \
                    not any(w in h["title"].lower() for w in YOUTUBE_FIELD_WORDS | {"유튜브", "youtube"}):
                continue  # 유튜브 교육 분야인데 제목에 유튜브 얘기가 없는 영상(퇴직·여행 등)은 뺀다
            seen.add(h["id"])
            h["source"] = source
            h["format"] = fmt
            refs.append(h)
    refs.sort(key=lambda r: (bool(r.get("seen_before")), -r["ratio"], r["age"]))
    # 채널당 편수 제한 없음: 조건(기간·배수·조회수)을 넘은 영상은 모두 보여 준다(261204 대표 요청). 정렬은 배수 높은 순.
    # 다시 찾아도 지난번에 찾은 영상은 그대로 둔다(회원이 ✕로 지운 것만 빠짐). 이번에 다시 걸린 영상은 새 숫자로.
    hidden = set(s.get("refs_hidden") or [])
    refs = [r for r in refs if r["id"] not in hidden]
    prev = prev_all.get("refs") or []
    prev_days = {x.get("name"): x.get("days") for x in prev_all.get("series") or [] if isinstance(x, dict)}
    have = {r["id"] for r in refs}
    fmt_names = {x["name"] for x in ser}
    for r in prev:
        if not isinstance(r, dict) or not r.get("id") or r["id"] in have or r["id"] in hidden:
            continue
        if r.get("format") and fmt_names and r["format"] not in fmt_names and r["format"] not in ("롤모델 채널", "시리즈 미정"):
            continue  # 지운 시리즈의 영상은 다시 넣지 않는다
        f_ = r.get("format")
        if f_ in crit_of and prev_days.get(f_) and crit_of[f_]["days"] < prev_days[f_] and (r.get("age") or 0) > crit_of[f_]["days"]:
            continue  # 회원이 기간을 줄였으면 새 기간 밖 영상은 다시 넣지 않는다
        if r.get("channel_id") not in explicit_ser and r.get("source") in ("시리즈 채널", "키워드 검색") and f_ in topic_of and \
                not KW.on_topic(str(r.get("title", "")) + " " + str(r.get("orig_title", "")), topic_of.get(f_, set())):
            continue  # 지난번에 넓힌 채널에서 들어온 주제 밖 영상은 다시 넣지 않는다
        r = dict(r) if (only and r.get("format") != only) else dict(r, seen_before=True)  # 더 찾지 않은 시리즈는 그대로
        refs.append(r)
        have.add(r["id"])

    if not only:
        for r in refs:
            r.pop("new", None)
    if only:  # 이번에 새로 찾은 영상 표시('이 시리즈 더 찾기')
        prev_ids = {r.get("id") for r in prev if isinstance(r, dict)}
        for r in refs:
            r.pop("new", None)
            if r.get("format") == only and r["id"] not in prev_ids:
                r["new"] = True
        log(f"'{only}' 시리즈에서 새 영상 {sum(1 for r in refs if r.get('new'))}편을 더 찾았어요.")
    out_dir = HOME / today.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "refs.json").write_text(json.dumps(refs, ensure_ascii=False, indent=2), encoding="utf-8")
    result = {"date": today.isoformat(), "folder": str(out_dir), "me": {k: me[k] for k in ("name", "handle", "subs", "avatar", "video_count", "long_count")},
              "exp_count": len(me["experience"]), "keywords": kws, "auto_keywords": auto,
              "search_mode": search_mode,
              "roles": roles, "failed_roles": failed_roles, "bench": bench, "bench_why": dict(why), "bench_checked": len(check_ids), "subs": subs, "refs": refs, "criteria": c, "formats": formats,
              "series": ser, "rule": SR.rule_label(b), "base": b}
    (HOME / "last_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    step("done"); log("완료!")
    return result


def _hangul(t: str) -> bool:
    return any("가" <= ch <= "힣" for ch in str(t or ""))


# ---------- 자막이 막힐 때: 원본 소리를 직접 받아쓰기 (뒤에서, 한 번만) ----------
_HEARING: dict = {}
HEAR_MSG = "원본 소리를 받아쓰는 중"
HEAR_MAX_SEC = 5400  # 90분까지(전에는 앞 25분만 받아써서 70분 인터뷰의 뒷부분이 빠졌음 — 실사용 점검)


def _hear_file(vid: str) -> Path:
    return HOME / "받아쓰기" / f"{vid}.json"


def hearing(vid: str) -> dict:
    """{'tr': [...]} 받아쓰기 끝 / {'running': True} 하는 중 / {'error': '...'} 실패 / {} 아직 안 함."""
    import time as _t
    th = _HEARING.get(vid)
    if th is not None and th.is_alive():
        return {"running": True}
    try:
        d = json.loads(_hear_file(vid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if d.get("error") and _t.time() - d.get("at", 0) > 3600:
        return {}  # 한 시간 지난 실패는 다시 해 본다
    tr = d.get("tr") or []
    if tr and d.get("max_sec", 1500) < HEAR_MAX_SEC and tr[-1].get("start", 0) > d.get("max_sec", 1500) - 60:
        return {}  # 예전에 앞 25분만 받아쓴 긴 영상은 끝까지 다시 받아쓴다
    return d


def start_hearing(url: str, vid: str) -> None:
    import threading
    import time as _t
    if hearing(vid):
        return

    def work():
        f = _hear_file(vid)
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            tr = collect.audio_transcript(url, max_sec=HEAR_MAX_SEC)
            f.write_text(json.dumps({"tr": tr, "at": _t.time(), "max_sec": HEAR_MAX_SEC}, ensure_ascii=False), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            f.write_text(json.dumps({"error": str(e)[:300], "at": _t.time()}, ensure_ascii=False), encoding="utf-8")
    th = threading.Thread(target=work, daemon=True)
    _HEARING[vid] = th
    th.start()


# ---------- 기획하기: 영상 1편 자료 ----------
MATERIAL_MAX = 70_000  # 넘치면 뒷부분은 transcript_from으로 이어 받는다. Claude 앱 연결이 한 번에 넘기는 글은 약 10만 자에서 잘린다(70분 인터뷰 자막이 뒤 6분 잘림 — 실사용 점검)


def transcript_block(tr: list[dict], budget: int, vid: str = "") -> str:
    """자막을 짧은 조각 대신 몇 초씩 묶은 문단으로(시간은 문단 앞에 한 번). 길면 묶는 시간을 늘려 끝까지 담고,
    그래도 넘치면 어디까지 넣었는지 밝히고, 뒷부분을 이어 받는 방법(transcript_from)을 적는다.
    (실사용 점검: 73분 인터뷰가 40분에서 잘려, 회원이 고른 '뒷부분' 이야기가 기획에서 빠졌음)"""
    from .bundle import ts
    if not tr:
        return ""
    for win in (12, 20, 30, 45, 60, 90):
        out, cur, t0 = [], [], None
        for x in tr:
            st = float(x.get("start") or 0)
            if t0 is None:
                t0 = st
            cur.append(str(x.get("text") or "").replace("\n", " ").strip())
            if st - t0 >= win:
                out.append(f"[{ts(t0)}] " + " ".join(cur))
                cur, t0 = [], None
        if cur:
            out.append(f"[{ts(t0)}] " + " ".join(cur))
        text = "\n".join(out)
        if len(text) <= budget:
            return text
    cut = text[:budget]
    last = cut.rfind("\n[")
    kept = cut[:last] if last > 0 else cut
    nxt = out[kept.count("\n") + 1] if kept.count("\n") + 1 < len(out) else ""
    m = re.match(r"\[([0-9:]+)\]", nxt)
    if not m:
        return kept + "\n(자막이 너무 길어 여기까지만 넣었어요. 뒷부분은 원본 영상에서 확인할 것)"
    sec = sum(int(p) * 60 ** i for i, p in enumerate(reversed(m.group(1).split(":"))))
    end = ts(tr[-1].get("start") or 0)
    how = (f"get_planning_material(video='https://youtu.be/{vid}', transcript_from={sec})" if vid
           else f"get_planning_material(같은 영상, transcript_from={sec})")
    return kept + (f"\n(자막이 길어 {m.group(1)} 앞까지만 넣었어요. 영상 끝은 {end}. "
                   f"Claude라면: 기획을 쓰기 전에 {how}로 뒷부분을 끝까지 이어 읽을 것 — 회원이 말한 내용이 뒷부분에 있을 수 있어요)")


def plan_material(video: dict, story: str, s: dict, stage: str = "plan") -> tuple[str, Path]:
    """기획 자료. stage='why'면 '잘된 이유'만 먼저 쓰는 지시문(새 기획 흐름의 2단계), 'plan'이면 기획안 지시문."""
    from . import series as SR
    from .bundle import ts
    try:
        d = collect.video_detail(video["url"], 40)
        partial = ""
        if d.get("transcript_error"):  # 설명란·댓글은 받았고 자막만 막힘
            partial = ("(유튜브가 이번엔 영상 페이지를 일부만 읽게 해서 자막을 못 가져왔어요: "
                       f"{d['transcript_error'][:300]}. 설명란·댓글은 위에 있어요)")
    except Exception as e:  # 유튜브가 영상 페이지 읽기를 막는 경우: 아는 정보만으로 자료를 만든다
        d = {"id": video.get("id"), "title": video.get("title"), "channel": video.get("channel"),
             "duration": video.get("duration"), "views": video.get("views"),
             "thumbnail": f"https://i.ytimg.com/vi/{video.get('id')}/hqdefault.jpg", "description": "",
             "comments": [], "comment_count": 0, "transcript": []}
        partial = f"(유튜브가 이번엔 영상 페이지를 읽지 못하게 막아서 설명란·댓글·자막을 못 가져왔어요: {str(e)[:80]})"
    heard = False
    if not d.get("transcript") and video.get("id"):  # 자막이 막혔으면 원본 소리를 직접 받아쓴다
        h = hearing(video["id"])
        if h.get("tr"):
            d["transcript"], heard = h["tr"], True
        elif h.get("error"):
            partial = (partial + f" (콘봇이 원본 소리를 직접 받아쓰려 했지만 못 했어요: {h['error'][:120]})").strip()
        else:
            start_hearing(video.get("url") or f"https://youtu.be/{video['id']}", video["id"])
            partial = (f"({HEAR_MSG}이에요. 유튜브가 자막을 막아서 콘봇이 원본 소리를 직접 받아쓰고 있어요(영상 길이에 따라 2~15분, 1시간짜리는 10분 안팎). "
                       "Claude라면: 지금 이 자료로 바로 쓰지 말고 2~3분 뒤 같은 영상으로 get_planning_material을 다시 부르세요. "
                       "그때도 받아쓰는 중이면 1~2분 더 기다리고, 받아쓰기가 실패했다고 나오면 그때는 이 자료로 쓰세요.) " + partial).strip()
    me = json.loads((HOME / "me.json").read_text(encoding="utf-8")) if (HOME / "me.json").exists() else {}
    from . import gate
    # 지시문은 회원 코드 확인 뒤 문지기에서 받는다(앱에 들어 있지 않음)
    prompt = gate.text("why_prompt", s) if stage == "why" else gate.text("plan_prompt", s) + "\n\n" + gate.text("plan_flow_rules", s)
    L = [prompt, "", "---", "", "# 기획 자료", "",
         "## 내 채널", f"- 채널: {me.get('name','')} ({s.get('my_channel','')})",
         f"- 내 시청자와 상품: {s.get('audience') or '(비어 있음)'}",
         f"- 내 끝인사(대본의 마지막 문장, 글자 그대로): {s.get('sign_off') or '(비어 있음 — 대본 틀의 마무리를 따름)'}", "",
         "### 내 채널 조회수 상위 (썸네일 스타일 기준)"]
    for t in me.get("top", []):
        L.append(f"- {t['title']} · 조회 {t['views']:,} · https://youtu.be/{t['id']} · 썸네일 https://i.ytimg.com/vi/{t['id']}/hqdefault.jpg")
    L += ["", "## 내 경험 노트 (콘봇이 내 영상 대본·소개·링크에서 익힌 것. 여기 있는 건 질문하지 말고 바로 쓸 것)",
          experience_text(me), "",
          "## 이 영상에 대한 내 이야기 (회원이 직접 쓴 것. 반드시 대본에 녹일 것)",
          story.strip() or ("(아직 없음 — 회원이 '잘된 이유'를 본 뒤 콘봇 화면에서 아이디어를 보내요)" if stage == "why" else "(비어 있음)"), ""]
    from . import rolecheck
    fu = rolecheck.load_future(HOME)
    if fu:  # 롤모델 점검에서 그린 '나의 미래 채널' — 기획이 이 방향에서 벗어나지 않게
        f = fu[0]
        t = f.get("target") or {}
        L += ["## 내가 가려는 방향 (롤모델 점검의 '나의 미래 채널', " + str(f.get("role", "")) + " 기준)",
              f"- 소명: {f.get('calling', '')}",
              f"- 타깃: {' · '.join(x for x in [t.get('age'), t.get('gender'), t.get('who')] if x)}",
              "- 타깃의 문제: " + " / ".join(map(str, (f.get("problems") or [])[:4])),
              "- 내가 줄 가치: " + " / ".join(map(str, (f.get("value") or [])[:4])), ""]
    from . import planflow
    L += [planflow.product_text(s)]
    rm = rolecheck.money_text(rolecheck.load(HOME))
    if rm:
        L += ["## 롤모델은 영상에서 무엇으로 연결했나 (롤모델 점검 결과, 최근 영상 설명란 기준. 참고만 할 것 — "
              "내 영상에서 상품을 어떻게 다룰지는 위 '내 상품' 칸과 지시문 규칙을 따른다)", rm, ""]
    L += frame_section(video, s)
    L += [
          f"## 레퍼런스: {d.get('title')}",
          f"- 링크: https://youtu.be/{d.get('id')}",
          f"- 채널: {d.get('channel')} · 길이 {ts(d.get('duration') or 0)} · 조회 {d.get('views') or 0:,} · 업로드 {video.get('upload_date') or '(모름)'}"
          + (f" · 오늘 {_today().isoformat()} (올라온 지 {(_today() - date.fromisoformat(video['upload_date'])).days}일 — 이슈형이면 '최초' 효과가 얼마나 남았는지 판단할 것)"
             if re.match(r"\d{4}-\d{2}-\d{2}$", str(video.get("upload_date") or "")) else f" · 오늘 {_today().isoformat()}"),
          (f"- 채널 평소 대비 {video.get('ratio')}배" + (f" (평소 {video['baseline']:,}회 = 최근 3개월 롱폼 평균)" if video.get("baseline") else ""))
          if video.get("ratio") else "- 채널 평소 대비 배수: (모름)",
          f"- 내 시리즈: {video.get('format') or '(미정)'}" + next(
              (f" — {x['desc']}" for x in SR.load(s) if x["name"] == video.get("format") and x.get("desc")), ""),
          f"- 썸네일: {d.get('thumbnail')}", ""]
    if video.get("note"):
        L += ["### 학원월드 주간 게시글 분석 (대표가 쓴 분석. 기획의 출발점으로 삼고, 이 분석이 짚은 '왜 터졌나'를 내 영상에서 살릴 것)",
              video["note"][:2500], ""]
    L += ["### 설명란", (d.get("description") or "")[:1500], "",
          f"### 댓글 상위 {len(d.get('comments') or [])}개 (총 {d.get('comment_count') or 0:,}개)"]
    for cm in d.get("comments") or []:
        tag = ("고정 댓글 · " if cm.get("pinned") else "") + ("채널 주인 · " if cm.get("by_uploader") else "")
        L.append(f"- ({tag}좋아요 {cm['likes']}) {cm['text'].replace(chr(10), ' ')[:300]}")
    if d.get("channel_url"):  # '누가'의 권위: 이 채널이 평소 무엇을 얼마나 오래 다뤘나(조회수가 낮아도 쌓인 전문성)
        try:
            _, cv = collect.channel_videos(d["channel_url"], 25, original_titles=False)
            cv = [v for v in cv if not v.is_short and v.id != d.get("id")][:15]
            if cv:
                L += ["", "### 이 채널의 평소 영상 (최근 롱폼 · '누가' 판단용: 한 분야를 오래 다뤄 쌓은 전문성이 있는지, 이번 영상이 그 전문 분야를 대중 소재에 섞은 것인지 볼 것)"]
                L += [f"- {v.title} · 조회 {v.views:,}" + (f" · {v.upload_date.isoformat()}" if v.upload_date else "") for v in cv]
        except Exception:  # noqa: BLE001 — 못 받아도 기획은 한다
            pass
    lang = d.get("transcript_lang") or ""
    lang_note = f" — 원래 언어({lang}) 자막. 원문 한 줄은 여기서 그대로 인용하고 한국어 번역은 직접 쓸 것" if lang and lang != "ko" else ""
    L += ["", "### 자막 (시간 포함)" + (" — 유튜브 자막이 막혀 콘봇이 원본 소리를 직접 받아쓴 것. 고유명사·숫자는 틀릴 수 있으니 대사 인용 때 '받아쓰기'라고 적을 것" if heard else lang_note)]
    tr = d.get("transcript") or []
    if not tr:
        L.append(partial or "(자막 없음 — 설명란·댓글로 분석하고 그 사실을 적을 것)")
        if partial:
            L.append("(원본 대사를 지어내지 말 것. 제목·썸네일·내 이야기로 기획하고, 원본 대사가 필요한 곳은 '원본 확인 필요'로 표시할 것)")
    head = "\n".join(L)
    L.append(transcript_block(tr, max(20_000, MATERIAL_MAX - len(head)), video.get("id") or ""))
    text = "\n".join(L)
    folder = planflow.plan_dir(HOME, video, _today())  # 같은 영상은 같은 기획 폴더(화면·Claude가 함께 씀)
    if tr:  # 긴 영상의 뒷부분을 이어 받을 수 있게(transcript_rest)
        (folder / "원본자막.json").write_text(json.dumps({"tr": tr, "heard": heard}, ensure_ascii=False), encoding="utf-8")
    from .gate import seal  # 회원 전용 지시문이 들어 있어 이 컴퓨터에서만 풀리게 잠가 둔다
    (folder / "기획자료.bin").write_bytes(seal(text))
    (folder / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    if video.get("id") and not (folder / "원본썸네일.jpg").exists():  # Claude가 썸네일 문구를 직접 읽게(이미지로 보냄)
        try:
            collect.save_thumbnail(video["id"], folder / "원본썸네일.jpg")
        except Exception:  # noqa: BLE001
            pass
    return text, folder


def plan_instructions(folder: Path, s: dict, video: dict | None = None) -> str:
    """새 기획 흐름의 마지막 단계: 회원이 '기획안 만들기'를 누른 뒤 Claude에게 줄 지시문과 회원 아이디어·확인 결과.
    원본 자막·댓글은 앞 단계(get_planning_material stage 'why')에서 이미 받았으므로 다시 보내지 않는다."""
    from . import gate, planflow
    st = planflow.state(folder)
    idea, chk = st.get("idea") or {}, st.get("check") or {}
    L = [gate.text("plan_prompt", s), "", gate.text("plan_flow_rules", s), "", "---", "",
         "## 이 영상에 대한 내 이야기 (회원이 콘봇 화면에서 직접 말하거나 쓴 것. 반드시 대본에 녹일 것)", idea.get("text") or "(비어 있음)", ""]
    # 대본 틀(말하는 방식)을 대본 쓰는 순간에도 다시 준다 — 앞 단계 대화를 잊었거나 새 대화여도 틀대로 쓰게(261207 대표 요청)
    try:
        L += frame_section(video or {}, s, final=True)
    except Exception:  # noqa: BLE001
        pass
    if chk.get("flow"):
        L += ["## 회원이 확인한 영상 순서 (이 순서 그대로 대본을 쓸 것. '찾아올 것'은 웹 검색·similar_videos로 찾아 출처를 붙일 것)"]
        L += [f"{i}. {x['text']}" + (" (찾아올 것)" if x.get("find") else "") + (" (회원 기록)" if x.get("mine") else "")
              for i, x in enumerate(chk["flow"], 1)]
        L.append("")
    if chk.get("compare"):
        L += ["## 원본에 없는 내용 (확인 화면에서 정리한 것)"] + [f"- 원본: {x['orig']} → 내 영상: {x['mine']}" for x in chk["compare"]] + [""]
    L += [planflow.product_text(s),
          f"## 내 채널\n- 내 시청자와 상품: {s.get('audience') or '(비어 있음)'}\n"
          f"- 내 끝인사: {s.get('sign_off') or '(비어 있음 — 대본 틀의 마무리를 따름)'}", ""]
    return "\n".join(L)


def transcript_rest(vid: str, from_sec: float, budget: int = 60_000) -> str:
    """get_planning_material로 받은 자막의 뒷부분(from_sec초부터). 먼저 기획 자료를 한 번 받아야 있다."""
    from .bundle import ts
    root = HOME / "기획"
    for d in sorted(root.glob(f"*_{vid}"), reverse=True) if root.exists() else []:
        f = d / "원본자막.json"
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
            tr = [x for x in data.get("tr") or [] if x.get("start", 0) >= float(from_sec) - 0.5]
            if not tr:
                return f"(자막은 {ts(from_sec)} 전에 끝나요. 더 읽을 부분이 없어요)"
            head = f"### 자막 이어서 ({ts(tr[0]['start'])}부터, 영상 끝 {ts(tr[-1]['start'])})" + (
                " — 콘봇이 원본 소리를 받아쓴 것" if data.get("heard") else "")
            return head + "\n" + transcript_block(tr, budget, vid)
    raise ValueError("이 영상의 기획 자료를 아직 안 받았어요. 먼저 get_planning_material(video=…)을 transcript_from 없이 부르세요.")


# ---------- 대본 틀: '어떻게 말할지'는 레퍼런스와 따로, 시리즈마다 회원이 고른 영상에서 배운다 ----------
FRAME_BUDGET = 26_000  # 틀 영상 한 편당 자막 글자(두 편이면 약 5만 자)
FRAME_FALLBACK = ("이 자막들에서 '말하는 방식'만 뽑아 틀 카드를 쓰세요(내용은 버림): 구간 순서와 각 구간의 역할, 구간별 시간 비율, "
                  "인트로 첫 문장 패턴, 공감을 끄는 방식, 근거를 놓는 순서, 구간을 넘기는 전환 문장, 마무리·구독 유도 방식, "
                  "자주 쓰는 말투·문장 길이. 각 항목에 자막 속 실제 문장 예시를 짧게(시간 포함) 붙이세요.")


def _vid_of(u: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})", u or "")
    return m.group(1) if m else ""


def frame_sources(name: str, s: dict) -> tuple[list[str], str]:
    """틀을 배울 영상 주소와 어디서 왔는지. 시리즈에 넣은 틀 영상 → 없으면 회원 채널 조회수 상위 영상 2편."""
    from . import series as SR
    x = next((y for y in SR.load(s) if y["name"] == name), None) if name else None
    if x and x.get("frames"):
        return x["frames"][:SR.FRAME_MAX], "회원이 고른 대본 틀 영상"
    me = json.loads((HOME / "me.json").read_text(encoding="utf-8")) if (HOME / "me.json").exists() else {}
    return [f"https://youtu.be/{t['id']}" for t in (me.get("top") or [])[:2] if t.get("id")], "내 채널 조회수 상위 영상(틀 영상을 안 넣어서)"


def frame_state(name: str, s: dict) -> dict:
    """{card, stale, urls, origin}. 카드를 만든 뒤 틀 영상을 바꿨으면 stale."""
    from . import series as SR
    urls, origin = frame_sources(name, s)
    x = next((y for y in SR.load(s) if y["name"] == name), None) if name else None
    if x:
        card, made = x.get("frame_card") or "", x.get("frame_from") or []
    else:
        d = s.get("frame_default") or {}
        card, made = str(d.get("card") or ""), list(d.get("from") or [])
    ids = [_vid_of(u) for u in urls]
    return {"card": card, "stale": bool(card) and sorted(ids) != sorted(made), "urls": urls, "origin": origin}


def frame_material(name: str) -> str:
    from . import gate, run as R
    s = R.load_settings()
    urls, origin = frame_sources(name, s)
    if not urls:
        raise ValueError("틀을 배울 영상이 없어요. 시리즈의 '대본 틀 영상'에 말하는 방식을 따라 하고 싶은 영상 링크를 넣거나, 설정에서 내 채널을 넣어 주세요.")
    try:
        how = gate.text("frame_prompt", s) or FRAME_FALLBACK
    except Exception:  # noqa: BLE001
        how = FRAME_FALLBACK
    L = [how, "", "---", "", f"# 대본 틀 자료 — {'시리즈: ' + name if name else '기본 틀(시리즈 없는 영상용)'}", f"- 틀을 배울 영상: {origin}", ""]
    from .bundle import ts
    for u in urls:
        try:
            t = collect.video_transcript(u, original=True)
        except Exception as e:  # noqa: BLE001
            L += [f"## {u}", f"(자막을 못 받았어요: {_friendly(e)})", ""]
            continue
        tr = t.get("transcript") or []
        L += [f"## {t.get('title') or u}", f"- 링크: {u} · 길이 {ts(t.get('duration') or 0)}", "",
              transcript_block(tr, FRAME_BUDGET) if tr else "(자막 없음)", ""]
    L.append(f"(콘봇 메모: 틀 카드를 다 쓰면 script_frame(series='{name}', card=카드 전문)으로 저장하세요. "
             "그다음 기획은 get_planning_material을 다시 부르면 이 카드가 함께 와요.)")
    return "\n".join(L)


def save_frame_card(name: str, card: str) -> dict:
    from . import run as R, series as SR
    s = R.load_settings()
    urls, origin = frame_sources(name, s)
    ids = [_vid_of(u) for u in urls]
    if name:
        x = next((y for y in SR.load(s) if y["name"] == name), None)
        if not x:
            raise ValueError(f"'{name}' 시리즈를 찾지 못했어요. list_series로 이름을 확인하세요.")
        SR.upsert(s, {**x, "frame_card": card, "frame_from": ids}, name, HOME)
    else:
        s["frame_default"] = {"card": card[:6000], "from": ids}
    R.save_settings(s)
    return {"saved": name or "기본 틀", "from": origin, "videos": urls,
            "next": "이제 get_planning_material로 기획 자료를 받으면 이 틀 카드가 함께 와요. 대본은 카드의 구간 순서·문장 패턴을 따르세요."}


def frame_section(video: dict, s: dict, final: bool = False) -> list[str]:
    """기획 자료에 넣을 '대본 틀' 칸."""
    name = video.get("format") or ""
    from . import series as SR
    if name and not any(x["name"] == name for x in SR.load(s)):
        name = ""
    st = frame_state(name, s)
    label = f"'{name}' 시리즈" if name else "기본 틀"
    if st["card"] and not st["stale"]:
        return [f"## 대본 틀 ({label}의 말하는 방식 — {st['origin']}에서 배움. 레퍼런스는 '무슨 내용', 이 틀은 '어떻게 말할지'. 대본은 이 틀의 구간 순서·문장 패턴을 따를 것)",
                st["card"], ""]
    why = "틀 영상을 바꿔서 카드를 다시 만들어야 해요" if st["stale"] else "아직 대본 틀 카드가 없어요"
    return [f"## 대본 틀 ({label})",
            f"({why}. Claude라면: 기획을 쓰기 전에 script_frame(series='{name}')으로 틀 카드를 먼저 만들어 저장하고, "
            + ("그 카드의 구간 순서·문장 패턴대로 대본을 쓸 것(get_planning_material은 다시 부르지 않아도 돼요). "
               if final else "get_planning_material을 다시 부를 것. ")
            + "회원이 지금 바로 원하면 틀 없이 써도 되지만 그 사실을 기획안 맨 위에 적을 것)", ""]


def similar_videos(query: str, n: int = 10) -> list[dict]:
    """같은 소재 조합의 다른 영상(최근 1년, 조회수 순). '빼 보기'의 근거: 다른 사람·채널도 같은 조합으로 떴다면
    그 영상이 뜬 가장 큰 이유는 '누가'가 아니라 '무엇'(검증된 소재 조합)이다."""
    q = re.sub(r"\s+", " ", str(query or "")).strip()[:60]
    if not q:
        raise ValueError("찾을 소재를 2~4단어로 넣어 주세요. 예: '치매 계란 전문의'")
    region = "KR" if re.search(r"[가-힣]", q) else "US"
    out = []
    for v in collect.search(q, n=max(n * 2, 20), days=365, region=region, sort="views"):
        if v.is_short:
            continue
        out.append({"title": v.title, "channel": v.channel_name, "views": v.views,
                    "upload_date": v.upload_date.isoformat() if v.upload_date else None, "url": v.url})
        if len(out) >= n:
            break
    return out
