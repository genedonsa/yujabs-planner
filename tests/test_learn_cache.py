"""'내 경험 익히기'가 한 번 읽은 영상·링크를 기억해서 분석할 때마다 유튜브를 다시 읽지 않는지."""
from datetime import date

from planner import collect, engine as E
from planner.surge import Video


def test_learn_me_remembers(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME", tmp_path)
    vids = [Video(f"vid{i:08d}", f"내 영상 {i}", "UCme", "나", 100, date(2026, 11, 1), 700) for i in range(3)]
    monkeypatch.setattr(collect, "channel_videos", lambda url, n=60, original_titles=True: ({"name": "나"}, vids))
    reads = []

    def tr(url):
        reads.append(url)
        return {"transcript": [{"text": "저는 회사를 10년 다니다가 유튜브를 시작했어요."}]}
    monkeypatch.setattr(collect, "video_transcript", tr)
    pages = []
    monkeypatch.setattr(E, "_page_text", lambda url: pages.append(url) or "저는 강의를 3년째 하고 있어요. 수강생이 500명이에요.")
    s = {"my_channel": "https://www.youtube.com/@me", "links": ["https://youtu.be/abcdefghijk?si=x", "https://class101.net/me"]}
    me1 = E.learn_me(s, log=lambda m: None)
    assert len(reads) == 4 and pages == ["https://class101.net/me"]  # 내 영상 3 + 유튜브 링크 1(대본으로), 다른 링크 1
    assert any("abcdefghijk" in r for r in reads)
    n1 = len(me1["experience"])
    reads.clear(), pages.clear()

    def boom(url):
        raise RuntimeError("HTTP Error 429: Too Many Requests")
    monkeypatch.setattr(collect, "video_transcript", boom)
    me2 = E.learn_me(s, log=lambda m: None)
    assert pages == [] and len(me2["experience"]) == n1  # 다시 읽지 않고 기억한 것으로


def test_learn_me_retries_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME", tmp_path)
    vids = [Video("vid00000001", "내 영상", "UCme", "나", 100, date(2026, 11, 1), 700)]
    monkeypatch.setattr(collect, "channel_videos", lambda url, n=60, original_titles=True: ({"name": "나"}, vids))
    monkeypatch.setattr(collect, "video_transcript", lambda url: {"transcript": []})  # 자막 못 받음
    E.learn_me({"my_channel": "x", "links": []}, log=lambda m: None)
    calls = []
    monkeypatch.setattr(collect, "video_transcript", lambda url: calls.append(url) or {"transcript": [{"text": "저는 처음엔 조회수가 0이었어요."}]})
    me = E.learn_me({"my_channel": "x", "links": []}, log=lambda m: None)
    assert calls and me["experience"]


def test_role_check_reuses_first_upload(monkeypatch):
    from planner import rolecheck
    vids = [Video(f"r{i:010d}", "t", "UCr", "롤", 5000, date(2026, 11, 1 + i), 700) for i in range(10)]
    deep_calls = []

    def cv(url, n=60, original_titles=True):
        if n > 60:
            deep_calls.append(url)
        return {"name": "롤", "subs": 1000}, vids
    monkeypatch.setattr(collect, "channel_videos", cv)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"description": ""})
    monkeypatch.setattr(collect, "video_detail", lambda url, n=15: {"comments": []})
    prev = {"roles": [{"url": "https://www.youtube.com/@a", "first_upload": "2020-01-01", "videos_seen": 300}]}
    r = rolecheck.check(["https://www.youtube.com/@a", "https://www.youtube.com/@b"], log=lambda m: None, today=date(2026, 11, 29), prev=prev)
    assert deep_calls == ["https://www.youtube.com/@b"]  # @a는 지난 점검 것을 씀, @b는 새로 읽음
    assert r["roles"][0]["first_upload"] == "2020-01-01" and r["roles"][0]["years"] > 6
