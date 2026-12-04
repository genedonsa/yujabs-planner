"""유튜브 수집. API 키 없이 yt-dlp를 쓴다.

주의: 이 파일은 유튜브 접속이 막힌 환경에서 작성되어 아직 실제로 돌려 보지 않았다.
첫 실행에서 필드 이름(view_count, upload_date 등)과 자막 형식을 확인하고 고칠 것.
유튜브가 바뀌어 깨지면 먼저 `pip install -U yt-dlp` 를 해 본다.

    python -m planner.collect --channel https://www.youtube.com/@유튜브-잡스
    python -m planner.collect --video https://youtu.be/0bO9HVfewUo
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

from yt_dlp import YoutubeDL as _YoutubeDL

from .net import js_runtimes, urlopen
from .surge import Video

BASE_OPTS = {"quiet": True, "no_warnings": True, "skip_download": True,
             "js_runtimes": js_runtimes()}


_PLAIN = {"on": False}  # 한 번이라도 압축이 깨져 오면 그 뒤로는 압축 없이 받는다


class YoutubeDL(_YoutubeDL):
    """일부 회선·보안 프로그램에서 유튜브 응답의 압축이 깨져 오면('Error -3 while decompressing data')
    압축 없이(Accept-Encoding: identity) 다시 받는다."""

    def __init__(self, params=None, *a, **k):
        params = dict(params or {})
        self._orig_params = dict(params)
        if _PLAIN["on"]:
            params["http_headers"] = {**(params.get("http_headers") or {}), "Accept-Encoding": "identity"}
        super().__init__(params, *a, **k)

    def extract_info(self, *a, **k):
        try:
            return super().extract_info(*a, **k)
        except Exception as e:
            if "decompress" not in str(e).lower() and "compression" not in str(e).lower():
                raise
            if _PLAIN["on"] and "identity" in str(self.params.get("http_headers", {}).get("Accept-Encoding", "")):
                raise  # 이미 압축 없이 받았는데도 실패
            _PLAIN["on"] = True
            with YoutubeDL(self._orig_params) as again:  # 새 연결로 압축 없이
                return again.extract_info(*a, **k)


def _date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        return None


def _to_video(e: dict, channel_id: str = "", channel_name: str = "") -> Video:
    dur = e.get("duration")
    url = e.get("url") or ""
    is_short = "/shorts/" in url or (dur is not None and dur <= 180)  # 쇼츠는 최대 3분
    upload = _date(e.get("upload_date"))
    if not upload and e.get("timestamp"):
        upload = datetime.fromtimestamp(e["timestamp"]).date()
    return Video(
        id=e.get("id", ""),
        title=e.get("title") or "",
        channel_id=e.get("channel_id") or channel_id,
        channel_name=e.get("channel") or e.get("uploader") or channel_name,
        views=int(e.get("view_count") or 0),
        upload_date=upload,
        duration=dur,
        is_short=is_short,
    )


def channel_videos(channel_url: str, limit: int = 60, original_titles: bool = True) -> tuple[dict, list[Video]]:
    """채널 '동영상' 탭 최근 영상. approximate_date로 목록에서도 업로드일을 받는다."""
    url = channel_url.rstrip("/")
    if not url.endswith("/videos"):
        url += "/videos"
    opts = {**BASE_OPTS, "extract_flat": "in_playlist", "playlistend": limit,
            "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    thumbs = info.get("thumbnails") or []
    avatar = next((t.get("url") for t in thumbs if (t.get("id") or "").startswith("avatar")), None) \
        or next((t.get("url") for t in thumbs if t.get("width") and t.get("width") == t.get("height")), None)
    ch = {"id": info.get("channel_id") or info.get("id"),
          "name": (info.get("channel") or info.get("title") or "").replace(" - Videos", "").replace(" - 동영상", ""),
          "url": channel_url, "handle": info.get("uploader_id") or "",
          "subs": info.get("channel_follower_count"), "desc": (info.get("description") or "")[:300],
          "avatar": avatar}
    vids = [_to_video(e, ch["id"], ch["name"]) for e in info.get("entries") or [] if e]
    if original_titles:
        _korean_titles(url, limit, ch, vids)
    return ch, vids


def _korean_titles(url: str, limit: int, ch: dict, vids: list[Video]) -> None:
    """유튜브는 기본(영어)으로 물으면 채널이 달아 둔 '영어 번역 제목'을 준다.
    한국어로 한 번 더 물어 원래 제목·채널 이름으로 바꾼다. (날짜는 한국어로 물으면 못 읽어서 첫 요청 것을 쓴다)"""
    opts = {**BASE_OPTS, "extract_flat": "in_playlist", "playlistend": limit,
            "extractor_args": {"youtube": {"lang": ["ko"]}}}
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        return  # 실패해도 영어 제목으로 계속
    ko = {e.get("id"): e.get("title") for e in info.get("entries") or [] if e and e.get("title")}
    for v in vids:
        if ko.get(v.id):
            if ko[v.id] != v.title:
                v.extra["orig_title"] = v.title  # 원래(영어) 제목은 주제 맞는지 볼 때 쓴다
            v.title = ko[v.id]
    name = (info.get("channel") or info.get("title") or "").replace(" - Videos", "").replace(" - 동영상", "")
    if name:
        ch["name"] = name
        for v in vids:
            v.channel_name = name


def video_info(url: str, original: bool = False) -> dict:
    """영상 한 편의 기본 정보(제목·채널·조회수·길이·업로드일). 댓글·자막은 읽지 않아 빠르다.
    original=True면 번역하지 않은 원래 제목(해외 영상을 같은 말로 검색할 때).
    영상 페이지가 막히면 oEmbed(제목·채널만)로 대신한다."""
    try:
        opts = dict(BASE_OPTS) if original else {**BASE_OPTS, "extractor_args": {"youtube": {"lang": ["ko"]}}}
        with YoutubeDL(opts) as ydl:
            e = ydl.extract_info(url, download=False, process=False)
        return {"id": e.get("id"), "title": e.get("title"), "channel": e.get("channel") or e.get("uploader"),
                "channel_id": e.get("channel_id"), "views": e.get("view_count"), "duration": e.get("duration"),
                "upload_date": (_date(e.get("upload_date")) or date.today()).isoformat() if e.get("upload_date") else None,
                "description": (e.get("description") or "")[:4000], "tags": (e.get("tags") or [])[:30]}
    except Exception:
        q = urllib.parse.quote(url, safe="")
        with urlopen(f"https://www.youtube.com/oembed?url={q}&format=json", timeout=15) as r:
            o = json.loads(r.read().decode("utf-8"))
        return {"title": o.get("title"), "channel": o.get("author_name"), "channel_url": o.get("author_url")}


# 유튜브 검색 '업로드 날짜' 필터 (유튜브가 최신순 정렬을 없애서 yt-dlp의 ytsearchdate도 사라졌다)
_DATE_SP = [(1, "EgIIAg%3D%3D"), (7, "EgIIAw%3D%3D"), (31, "EgIIBA%3D%3D"), (366, "EgIIBQ%3D%3D")]
# 같은 기간 필터 + '조회수 순' 정렬 (관련도 순 상위 20편만 보면 큰 채널·오래 쌓인 영상 쪽으로 기운다)
_DATE_SP_VIEWS = [(1, "CAMSAggC"), (7, "CAMSAggD"), (31, "CAMSAggE"), (366, "CAMSAggF")]
# 검색 나라·언어: 콘봇은 로그인·시청 기록 없이 검색하지만, 유튜브는 접속한 나라·언어로 순서를 정한다.
# 해외 영상을 찾을 땐 미국·영어 기준으로, 한국어 검색어는 한국·한국어 기준으로 찾는다.
# 나라 → (유튜브 지역 gl, 언어 hl). 해외 시리즈는 참고 영상 제목의 언어로 그 나라 유튜브를 본다(261204: 전엔 한국 아니면 늘 미국·영어)
REGIONS = {"KR": ("KR", "ko"), "US": ("US", "en"), "JP": ("JP", "ja"), "TW": ("TW", "zh-TW"), "MX": ("MX", "es"),
           "BR": ("BR", "pt"), "DE": ("DE", "de"), "FR": ("FR", "fr"), "VN": ("VN", "vi"), "ID": ("ID", "id"), "TH": ("TH", "th")}
REGION_NAMES = {"KR": "한국", "US": "미국·영어", "JP": "일본", "TW": "대만·중국어", "MX": "스페인어권", "BR": "브라질·포르투갈어",
                "DE": "독일", "FR": "프랑스", "VN": "베트남", "ID": "인도네시아", "TH": "태국"}
_LATIN_WORDS = {
    "MX": {"el", "la", "los", "las", "que", "y", "por", "para", "cómo", "como", "con", "una", "un", "es", "mi", "qué", "del"},
    "BR": {"o", "os", "as", "que", "e", "em", "para", "como", "com", "uma", "um", "não", "você", "do", "da", "meu"},
    "DE": {"der", "die", "das", "und", "ist", "ich", "mit", "nicht", "für", "wie", "ein", "eine", "zu", "auf", "warum"},
    "FR": {"le", "la", "les", "des", "et", "est", "pour", "comment", "avec", "une", "un", "je", "pas", "du", "mon"},
    "ID": {"yang", "dan", "di", "untuk", "dengan", "ini", "itu", "cara", "aku", "tidak", "saya", "dari", "kenapa"},
    "US": {"the", "and", "to", "of", "how", "why", "what", "i", "my", "you", "is", "in", "for", "with", "this", "your"},
}


def region_of(texts: list[str]) -> str:
    """참고 영상 제목들의 언어로 나라를 고른다(한글이 있으면 한국)."""
    import re as _re
    t = " ".join(str(x or "") for x in texts)
    if _re.search(r"[가-힣]", t):
        return "KR"
    if _re.search(r"[\u3040-\u30ff]", t):
        return "JP"
    if _re.search(r"[\u0e00-\u0e7f]", t):
        return "TH"
    if _re.search(r"[\u4e00-\u9fff]", t):
        return "TW"
    if _re.search(r"[ơưđạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", t.lower()):
        return "VN"
    words = _re.findall(r"[a-zà-ÿ]+", t.lower())
    if not words:
        return "US"
    score = {k: sum(1 for w in words if w in v) for k, v in _LATIN_WORDS.items()}
    if _re.search(r"[ñ¿¡]", t):
        score["MX"] += 3
    if _re.search(r"[ãõ]", t):
        score["BR"] += 3
    if _re.search(r"[ßäöü]", t.lower()):
        score["DE"] += 3
    best = max(score, key=lambda k: (score[k], k == "US"))
    return best if score[best] > 0 else "US"


def search_url(query: str, days: int = 30, sort: str = "relevance") -> str:
    table = _DATE_SP_VIEWS if sort == "views" else _DATE_SP
    sp = next((v for d, v in table if days <= d), table[-1][1])
    return f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}&sp={sp}"


def _set_region(ydl, region: str | None) -> None:
    """로그아웃 상태 유튜브의 나라·언어 설정(PREF 쿠키). 회원 계정·시청 기록과는 상관없다."""
    if not region or region not in REGIONS:
        return
    import http.cookiejar
    gl, hl = REGIONS[region]
    ydl.cookiejar.set_cookie(http.cookiejar.Cookie(
        0, "PREF", f"gl={gl}&hl={hl}", None, False, ".youtube.com", True, True, "/", True, True,
        None, False, None, None, {}))


def search(query: str, n: int = 20, days: int = 30, region: str | None = None, sort: str = "relevance") -> list[Video]:
    """최근 days일 안에 올라온 영상 검색. 로그인·쿠키 없이(회원 시청 기록과 무관), region이면 그 나라·언어 기준으로.
    sort='views'면 조회수 순."""
    opts = {**BASE_OPTS, "extract_flat": True, "playlistend": n}
    if region in REGIONS:
        opts["extractor_args"] = {"youtube": {"lang": [REGIONS[region][1]]}}
    with YoutubeDL(opts) as ydl:
        _set_region(ydl, region)
        info = ydl.extract_info(search_url(query, days, sort), download=False)
    return [_to_video(e) for e in (info.get("entries") or [])[:n] if e]


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=30) as r:
        return r.read()


def _pick_caption(info: dict, langs=("ko", "en")) -> tuple[str, str, list[dict]] | None:
    """수동 자막 우선, 없으면 자동 자막. (언어, 종류, 포맷 목록)
    자동 자막은 '<언어>-orig'(그 언어로 말한 소리를 받아쓴 것)를 먼저 고른다. 유튜브 자동 더빙이 있는 영상은
    더빙 소리마다 자동 자막이 따로 있어서, 그냥 'en'은 네덜란드어·힌디어 더빙 자막을 영어로 다시 번역한 글이
    섞여 온다(실사용 점검: OpenAI 수석 경제학자 영상의 'en' 자막이 원래 대사와 전혀 다른 번역투였음).
    같은 언어 안에서도 번역(tlang=)이 아닌 포맷을 먼저 둔다."""
    for kind in ("subtitles", "automatic_captions"):
        tracks = info.get(kind) or {}
        for lang in langs:
            keys = [k for k in tracks if k == lang or k.startswith(lang + "-")]
            if kind == "automatic_captions":
                keys.sort(key=lambda k: 0 if k == f"{lang}-orig" else 1)
            for key in keys:
                fmts = sorted(tracks[key] or [], key=lambda f: "tlang=" in str(f.get("url") or ""))
                if fmts:
                    return key, kind, fmts
    return None


def _busy(e: Exception) -> bool:
    """유튜브가 잠깐 막은 것(너무 많은 요청·로봇 확인)인지."""
    t = str(e)
    return "429" in t or "Too Many" in t or "not a bot" in t or "confirm you" in t


def _get_caption(url: str, ydl=None, waits=(0, 3, 8)) -> bytes:
    """자막 파일 받기. 유튜브가 '요청이 너무 많다(429)'로 잠깐 막으면 조금 쉬었다가 다시 받는다.
    yt-dlp 연결(브라우저와 같은 머리글·쿠키)로 먼저 받고, 안 되면 일반 연결로."""
    last = None
    for w in waits:
        if w:
            time.sleep(w)
        for get in ([lambda: ydl.urlopen(url).read()] if ydl else []) + [lambda: _fetch(url)]:
            try:
                return get()
            except Exception as e:  # noqa: BLE001
                last = e
                if not _busy(e):
                    continue
    raise last or RuntimeError("자막을 받지 못했어요")


def transcript(info: dict, ydl=None, waits=(0, 3, 8), langs=("ko", "en")) -> list[dict]:
    """[{start: 초, text: 문장}] — json3 형식을 읽는다. langs 순서로 자막 언어를 고른다."""
    picked = _pick_caption(info, langs)
    if not picked:
        return []
    _, _, formats = picked
    fmt = next((f for f in formats if f.get("ext") == "json3"), None)
    if not fmt:
        return []
    data = json.loads(_get_caption(fmt["url"], ydl, waits))
    out = []
    for ev in data.get("events", []):
        text = "".join(s.get("utf8", "") for s in ev.get("segs") or []).strip()
        if text:
            out.append({"start": ev.get("tStartMs", 0) / 1000, "text": text})
    return out


CAPTION_CLIENTS = (["tv"], ["android_vr"], ["mweb"], ["ios"])


def _segments(node) -> list[dict]:
    """유튜브 '스크립트 보기' 응답에서 대사 조각(시작 ms·글)을 모두 찾는다(응답 모양이 바뀌어도 찾도록 전체를 뒤짐)."""
    out = []
    stack = [node]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            seg = x.get("transcriptSegmentRenderer")
            if isinstance(seg, dict):
                runs = ((seg.get("snippet") or {}).get("runs")) or []
                text = "".join(r.get("text", "") for r in runs if isinstance(r, dict)).strip()
                if not text:
                    text = ((seg.get("snippet") or {}).get("simpleText") or "").strip()
                if text:
                    out.append({"start": int(seg.get("startMs") or 0) / 1000, "text": text})
                continue
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return sorted(out, key=lambda t: t["start"])


def _transcript_panel(video_url: str, ydl) -> list[dict]:
    """유튜브 영상 화면의 '스크립트 보기' 창이 쓰는 길(get_transcript)로 대사를 받는다.
    자막 파일 주소(timedtext)가 '요청이 너무 많다(429)'로 막힐 때 쓰는 다른 길."""
    import re
    from yt_dlp.networking import Request
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})", video_url)
    if not m:
        return []
    vid = m.group(1)
    page = ydl.urlopen(Request(f"https://www.youtube.com/watch?v={vid}&hl=ko",
                               headers={"Accept-Language": "ko-KR,ko;q=0.9"})).read().decode("utf-8", "ignore")
    pm = re.search(r'"getTranscriptEndpoint":\{"params":"([^"]+)"', page)
    if not pm:
        return []
    key = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', page)
    ver = re.search(r'"INNERTUBE_CONTEXT_CLIENT_VERSION":"([^"]+)"', page)
    visitor = re.search(r'"VISITOR_DATA":"([^"]+)"', page)

    def unesc(x: str) -> str:  # 페이지 안 값은 '='가 \u003d처럼 적혀 있다
        try:
            return json.loads(f'"{x}"')
        except ValueError:
            return x
    version = unesc(ver.group(1)) if ver else "2.20251120.00.00"
    client = {"clientName": "WEB", "clientVersion": version, "hl": "ko", "gl": "KR"}
    if visitor:
        client["visitorData"] = unesc(visitor.group(1))
    body = {"context": {"client": client}, "params": unesc(pm.group(1))}
    url = "https://www.youtube.com/youtubei/v1/get_transcript?prettyPrint=false" + (f"&key={unesc(key.group(1))}" if key else "")
    headers = {"Content-Type": "application/json", "Origin": "https://www.youtube.com",
               "Referer": f"https://www.youtube.com/watch?v={vid}",
               "X-Youtube-Client-Name": "1", "X-Youtube-Client-Version": version}
    if visitor:
        headers["X-Goog-Visitor-Id"] = client["visitorData"]
    res = ydl.urlopen(Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)).read()
    return _segments(json.loads(res.decode("utf-8")))


def _transcript_other_clients(video_url: str, err: str) -> tuple[list[dict], str]:
    """웹 방식 자막 주소가 '요청이 너무 많다(429)'로 막힐 때, 다른 접속 방식(TV·모바일 앱 등)이 주는 자막 주소로 다시 받는다."""
    errs = []
    try:  # 1) 유튜브 '스크립트 보기' 창이 쓰는 길
        with YoutubeDL({**BASE_OPTS}) as ydl:
            tr = _transcript_panel(video_url, ydl)
        if tr:
            return tr, ""
        errs.append("스크립트 창: 없음")
    except Exception as e:  # noqa: BLE001
        why = str(e)
        try:  # 유튜브가 돌려준 이유(진단용)
            why += " " + e.response.read(300).decode("utf-8", "ignore").replace("\n", " ")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        errs.append(f"스크립트 창: {why[:140]}")
    for pc in CAPTION_CLIENTS:  # 2) 다른 접속 방식(TV·모바일 앱)이 주는 자막 주소
        try:
            # 이 방식들은 영상 파일 주소를 안 줄 때가 많다 → '형식 없음' 오류를 무시하고 자막 정보만 쓴다
            opts = {**BASE_OPTS, "ignore_no_formats_error": True, "extractor_args": {"youtube": {"player_client": pc}}}
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(video_url, download=False, process=False)
                tr = transcript(info, ydl, waits=(0, 2))
            if tr:
                return tr, ""
            errs.append(f"{pc[0]}: 자막 없음")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{pc[0]}: {str(e)[-60:]}")
    return [], (err[:60] + " / " + " / ".join(errs))[:400]


def video_detail(video_url: str, max_comments: int = 40) -> dict:
    """제목·길이·조회수·설명란·자막·상위 댓글.
    유튜브가 잠깐 막으면(429·로봇 확인) 쉬었다가 다른 접속 방식으로 다시 읽고, 그래도 안 되면 댓글 없이라도 읽는다.
    자막만 못 받은 경우엔 설명란·댓글은 살리고 transcript_error에 이유를 남긴다."""
    tries = [(0, {}, True), (4, {"player_client": ["tv", "web_safari"]}, True), (10, {"player_client": ["mweb"]}, False)]
    info, last, tr, tr_err, tr_lang = None, None, [], "", ""
    for wait, extra, with_comments in tries:
        if wait:
            time.sleep(wait)
        yargs = {**extra}
        if with_comments:
            yargs.update(max_comments=[str(max_comments), "all", "0"], comment_sort=["top"])
        opts = {**BASE_OPTS, "getcomments": with_comments, "extractor_args": {"youtube": yargs}}
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(video_url, download=False)
                # 원래 언어 자막을 먼저(해외 영상의 한국어 자동 번역 자막은 뜻이 틀린 곳이 많고, 기획안은 원문 한 줄을 인용해야 한다)
                lang0 = str(info.get("language") or "").split("-")[0]
                langs = tuple(dict.fromkeys([lang0, "ko", "en"])) if lang0 else ("ko", "en")
                try:
                    tr = transcript(info, ydl, langs=langs)
                    if tr:
                        tr_lang = lang0 or "ko"
                except Exception as e:  # noqa: BLE001 — 자막만 실패: 나머지는 살린다
                    tr, tr_err = [], str(e)[:120]
            break
        except Exception as e:  # noqa: BLE001
            last = e
            if not _busy(e):
                raise
    if info is None:
        raise last
    if tr_err and _busy(RuntimeError(tr_err)):
        tr, tr_err = _transcript_other_clients(video_url, tr_err)
    comments = [c for c in info.get("comments") or [] if c.get("parent") == "root"]
    comments.sort(key=lambda c: c.get("like_count") or 0, reverse=True)
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("channel"),
        "channel_url": info.get("channel_url"),
        "duration": info.get("duration"),
        "views": info.get("view_count"),
        "upload_date": info.get("upload_date"),
        "description": info.get("description") or "",
        "thumbnail": f"https://i.ytimg.com/vi/{info.get('id')}/maxresdefault.jpg",
        "comment_count": info.get("comment_count"),
        "comments": [{"text": c.get("text", ""), "likes": c.get("like_count") or 0,
                      "pinned": bool(c.get("is_pinned")), "by_uploader": bool(c.get("author_is_uploader"))}
                     for c in comments[:max_comments]],
        "transcript": tr,
        "transcript_lang": tr_lang,
        "transcript_error": tr_err,
    }


def video_transcript(video_url: str, original: bool = False) -> dict:
    """댓글 없이 제목·길이·자막만 (내 경험 익히기용, 빠르게). original=True면 원래 언어 자막을 먼저
    (해외 영상의 검색어는 한국어 번역 자막이 아니라 원래 말에서 뽑아야 한다)."""
    with YoutubeDL({**BASE_OPTS}) as ydl:
        info = ydl.extract_info(video_url, download=False)
        lang0 = str(info.get("language") or "").split("-")[0]
        langs = tuple(dict.fromkeys([lang0, "en", "ko"])) if original and lang0 else (("en", "ko") if original else ("ko", "en"))
        try:
            tr = transcript(info, ydl, langs=langs)
        except Exception as e:  # noqa: BLE001 — 자막이 막혀도 제목·설명란은 쓴다
            tr = _transcript_other_clients(video_url, str(e))[0] if _busy(e) else []
    return {"id": info.get("id"), "title": info.get("title"), "duration": info.get("duration"),
            "description": info.get("description") or "", "tags": (info.get("tags") or [])[:30], "transcript": tr}


def save_thumbnail(video_id: str, dest: Path) -> Path:
    for name in ("maxresdefault", "hqdefault"):
        try:
            dest.write_bytes(_fetch(f"https://i.ytimg.com/vi/{video_id}/{name}.jpg"))
            return dest
        except Exception:
            continue
    raise RuntimeError(f"썸네일을 받지 못했습니다: {video_id}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel")
    ap.add_argument("--video")
    ap.add_argument("--search")
    a = ap.parse_args()
    if a.channel:
        ch, vids = channel_videos(a.channel, 15)
        print(ch)
        for v in vids:
            print(v.upload_date, v.views, v.is_short, v.title)
    if a.video:
        d = video_detail(a.video, 5)
        print({k: d[k] for k in ("title", "views", "duration", "upload_date", "comment_count")})
        print("자막 줄 수:", len(d["transcript"]), d["transcript"][:3])
        print("댓글:", d["comments"][:3])
    if a.search:
        for v in search(a.search, 10):
            print(v.upload_date, v.views, v.channel_name, v.title)


def audio_transcript(url: str, max_sec: int = 1500, log=lambda m: None) -> list[dict]:
    """유튜브가 자막 파일을 막을 때: 원본 소리를 받아 콘봇이 직접 받아쓴다(영상 편집에 쓰는 받아쓰기 모델).
    앞 max_sec초까지만. 말은 자동으로 알아낸다(해외 영상도). 돌려주는 형식은 자막과 같다: [{start, text}]."""
    import shutil
    import subprocess
    import tempfile
    from . import video as V
    tmp = Path(tempfile.mkdtemp(prefix="cornbot-audio-"))
    try:
        last = None
        for pc in ([], ["tv", "web_safari"], ["mweb"]):
            opts = {**BASE_OPTS, "skip_download": False, "format": "ba[ext=m4a]/ba/b[height<=360]/b",
                    "outtmpl": str(tmp / "a.%(ext)s"), "noplaylist": True}
            if pc:
                opts["extractor_args"] = {"youtube": {"player_client": pc}}
            try:
                with YoutubeDL(opts) as ydl:
                    ydl.extract_info(url, download=True)
                if any(f.name.startswith("a.") for f in tmp.iterdir()):
                    break
            except Exception as e:  # noqa: BLE001
                last = e
        files = [f for f in tmp.iterdir() if f.name.startswith("a.") and not f.name.endswith(".part")]
        if not files:
            raise RuntimeError(f"원본 소리를 받지 못했어요 ({str(last)[:150]})")
        wav = tmp / "a.wav"
        subprocess.run([V.ffmpeg(), "-y", "-loglevel", "error", "-i", str(files[0]), "-t", str(max_sec),
                        "-ac", "1", "-ar", "16000", str(wav)], check=True, timeout=900)
        words = V.transcribe(wav, "small", log, language=None)
        segs: dict[int, list] = {}
        for w in words:
            segs.setdefault(w.seg, []).append(w)
        out = []
        for k in sorted(segs):
            text = ""
            for w in segs[k]:
                text += (" " if text and w.sp else "") + w.t
            if text.strip():
                out.append({"start": round(segs[k][0].s, 1), "text": text.strip()})
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def download_video(url: str, dest: Path, max_height: int = 1080, log=lambda m: None) -> Path:
    """편집 스타일 따라 하기용: 레퍼런스 영상을 화질 그대로(최대 1080p) 받는다. 자막 크기·위치를 재려면 원래 해상도가 필요하다."""
    import subprocess
    from . import video as V
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    last = None
    for pc in ([], ["tv", "web_safari"], ["mweb"]):
        opts = {**BASE_OPTS, "skip_download": False, "noplaylist": True,
                "format": f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
                "merge_output_format": "mp4", "ffmpeg_location": V.ffmpeg(), "outtmpl": str(dest / "ref.%(ext)s")}
        if pc:
            opts["extractor_args"] = {"youtube": {"player_client": pc}}
        try:
            log("레퍼런스 영상 받는 중…")
            with YoutubeDL(opts) as ydl:
                ydl.extract_info(url, download=True)
            got = [f for f in dest.iterdir() if f.name.startswith("ref.") and not f.name.endswith((".part", ".ytdl"))]
            if got:
                f = got[0]
                if f.suffix.lower() != ".mp4":  # 합치기가 안 된 경우 mp4로
                    mp4 = dest / "ref.mp4"
                    subprocess.run([V.ffmpeg(), "-y", "-loglevel", "error", "-i", str(f), "-c", "copy", str(mp4)], check=True)
                    f = mp4
                return f
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"레퍼런스 영상을 받지 못했어요 ({str(last)[:150]})")
