"""화면·Claude 도구 점검이 함께 쓰는 가짜 세상: 유튜브·회원 확인 서버만 가짜, 나머지는 실제 콘봇 코드."""
import json
import sys
import types
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.modules.setdefault("webview", types.SimpleNamespace(windows=[], OPEN_DIALOG=0, FOLDER_DIALOG=0))
from planner import engine as E, run as R, collect, gate, rolecheck  # noqa: E402,F401
from planner.surge import Video  # noqa: E402

TODAY = date.today()
CALLS = []


def vids(cid, name, titles, views, hot=None, hot_age=3, hot_x=6, n=40):
    out = [Video(f"{cid[:6]}{i:05d}"[:11], titles[i % len(titles)], cid, name, views, TODAY - timedelta(days=10 + i * 3), 700) for i in range(n)]
    if hot:
        out.insert(0, Video(f"{cid[:5]}HOT01"[:11], hot, cid, name, views * hot_x, TODAY - timedelta(days=hot_age), 800))
    return out


YT = ["유튜브 수익화 3가지", "구독자 1만 썸네일", "조회수 안 나올 때", "유튜브 편집 순서", "알고리즘 롱폼"]
CH = {
    "@me": ({"id": "UCme", "name": "나의채널", "subs": 120, "handle": "@me"}, vids("UCme", "나의채널", YT, 200)),
    "@role": ({"id": "UCrole", "name": "큰롤모델", "subs": 900_000, "handle": "@role", "desc": "강의 신청 https://class101.net/x"},
              vids("UCrole", "큰롤모델", YT, 50_000, hot="유튜브로 월 1천 버는 구조", hot_x=4)),
    "UCex": ({"id": "UCex", "name": "해외사례", "subs": 40_000}, vids("UCex", "해외사례", ["How I grew"] * 3, 3000, hot="He quit his job and got 1M views", hot_age=20)),
    "UCsrc": ({"id": "UCsrc", "name": "소재채널", "subs": 20_000}, vids("UCsrc", "소재채널", YT, 2000, hot="구독자 0명에서 1만 된 썸네일", hot_age=5)),
}


def channel_videos(url, limit=60, original_titles=True):
    key = next((k for k in CH if url.rstrip("/").endswith(k)), None) or url.rstrip("/").rsplit("/", 1)[-1]
    if key not in CH:
        raise RuntimeError("채널을 찾지 못했어요")
    ch, v = CH[key]
    return dict(ch, url=url), list(v)[:limit]


collect.channel_videos = channel_videos
collect.search = lambda q, n=20, days=30, **k: [CH["UCsrc"][1][0]] if "썸네일" in q or "유튜브" in q else ([CH["UCex"][1][0]] if "quit" in q.lower() else [])
collect.video_info = lambda url, original=False: {"id": "EXAMPLEVID1", "title": "Quit my job youtube story", "channel": "해외사례", "channel_id": "UCex",
                                                  "views": 900000, "upload_date": (TODAY - timedelta(days=60)).isoformat(), "description": "class101 강의"}
collect.video_detail = lambda url, n=40: {"id": "X", "title": "t", "channel": "c", "duration": 600, "views": 1000, "upload_date": "20261101",
                                          "description": "d", "comments": [{"text": "40대 직장인인데 도움 됐어요", "likes": 12, "by_uploader": False}],
                                          "comment_count": 1, "transcript": [{"start": 1.0, "text": "안녕하세요"}], "thumbnail": ""}
collect.video_transcript = lambda url, **k: {"transcript": [{"text": "저는 회사를 다니며 유튜브를 했어요."}]}
def _thumb(vid, dest):  # 원본 썸네일 대신 회색 그림(인터넷 없이 '우리 썸네일 시안'을 만들 수 있게)
    from PIL import Image
    Image.new("RGB", (1280, 720), (90, 110, 130)).save(dest, "JPEG")
    return dest


collect.save_thumbnail = _thumb
WEEKLY = 'id,url,title,channel,views,ratio,note,post_date,post_title\n"abcdefghijk","","주간 급상승 영상","채널A","50000","5.2","왜 터졌나: 테스트","2026-11-27","11월 4주차"\n'


def fake_gate(p, timeout=25):
    CALLS.append(p.get("a"))
    code = p.get("code") or ""
    if p["a"] == "login" and code and code.upper() not in ("YJ-TEST-0001",):
        raise gate.Denied("회원 코드가 맞지 않아요. 학원월드에서 받은 코드를 다시 확인해 주세요.")
    if not code and not p.get("fp"):
        raise gate.Denied("회원 코드를 넣어 주세요.")
    return {"ok": True, "name": "테스트", "mark": "0001", "csv": WEEKLY if p["a"] == "weekly" else
            "key,name,days,ratio,min_views,desc\nbase,유잡스 기준,30,3,3000,\n" if p["a"] == "modes" else "",
            "text": "# 기획안 요청문(테스트)\n— 회원 표시 0001", "rows": []}




def install(home: Path) -> None:
    for m in (E, R):
        m.HOME = home
    R.SETTINGS, R.BACKUP = home / "settings.json", home / "settings.bak.json"
    gate._get = fake_gate
