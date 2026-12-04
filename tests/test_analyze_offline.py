"""분석 전체(engine.analyze)를 인터넷 없이 끝까지 돌려 본다: 키워드 → 검색 → 벤치마킹(전부 구독) → 레퍼런스."""
from datetime import date, timedelta

import pytest

from planner import access, collect
from planner import engine as E
from planner.surge import Video

TODAY = date(2026, 11, 28)
YT = ["유튜브 수익화 3가지 방법", "구독자 1만 만든 썸네일", "조회수 안 나올 때 알고리즘", "유튜브 수익화 현실",
      "썸네일 바꾸고 조회수 2배", "구독자 0명에서 시작하기", "알고리즘이 좋아하는 롱폼", "유튜브 편집 순서"]


def _vids(cid, name, titles, views=5000, hot=None, n_hot=1):
    out = []
    for i in range(40):
        d = TODAY - timedelta(days=10 + i * 3)
        out.append(Video(f"{cid}{i:02d}xxxxxxxx"[:11], titles[i % len(titles)], cid, name, views, d, 600))
    for j in range(n_hot if hot else 0):
        out.insert(0, Video(f"{cid}HOT{j}xxxxxx"[:11], hot, cid, name, views * 6, TODAY - timedelta(days=2), 600))
    return out


TRAVEL = ["제주 캠핑 브이로그", "농막 생활 3일차", "부산 먹방 여행", "낚시 브이로그", "일본 여행 첫날"] * 7 + \
         ["구독자 1천 기념 Q&A", "구독자 감사 캠핑"]
KOR = ["외국인 유튜버가 본 한국 음식", "한국 여행 외국인 반응", "유튜버 친구와 한국 시장", "외국인 반응 김치",
       "한국 편의점 외국인", "외국인 유튜버 서울 여행", "한국어 공부 외국인", "유튜버 한국 지하철"]
CH = {
    "me": ({"id": "UCme", "name": "나", "subs": 88}, _vids("UCme", "나", YT, 300)),
    "role": ({"id": "UCrole", "name": "롤모델", "subs": 140_000}, _vids("UCrole", "롤모델", YT, 20_000)),
    "role2": ({"id": "UCrole2", "name": "큰롤모델", "subs": 900_000}, _vids("UCrole2", "큰롤모델", YT, 200_000)),
    "UCedu": ({"id": "UCedu", "name": "유튜브교육", "subs": 20_000}, _vids("UCedu", "유튜브교육", YT, 3000, hot="유튜브 수익화 구독자 1천 달성기", n_hot=4)),
    "UCmid": ({"id": "UCmid", "name": "중간교육", "subs": 300_000}, _vids("UCmid", "중간교육", YT, 30_000)),
    "UCkor": ({"id": "UCkor", "name": "한국어때", "subs": 20_000}, _vids("UCkor", "한국어때", KOR, 3000, hot="외국인 유튜버 한국 반응", n_hot=4)),
    "UCtrv": ({"id": "UCtrv", "name": "여행", "subs": 20_000}, _vids("UCtrv", "여행", TRAVEL, 3000)),
    "UCold": ({"id": "UCold", "name": "예전자동", "subs": 20_000}, _vids("UCold", "예전자동", TRAVEL, 3000)),
    "UCmine": ({"id": "UCmine", "name": "직접넣음", "subs": 20_000}, _vids("UCmine", "직접넣음", TRAVEL, 3000)),
}


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(E, "_today", lambda: TODAY)
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    from planner import series as SR
    monkeypatch.setattr(SR, "modes", lambda home=None, refresh=False: dict(SR.DEFAULT_MODES))

    def channel_videos(url, limit=60, original_titles=True):
        key = "me" if url.endswith("@me") else "role2" if url.endswith("@role2") else "role" if url.endswith("@role") else url.rsplit("/", 1)[-1]
        ch, v = CH[key]
        return dict(ch), list(v)
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "search", lambda q, n=20, days=30, **k: [CH["UCedu"][1][0], CH["UCtrv"][1][-1], CH["UCkor"][1][0], CH["UCmid"][1][0]])
    monkeypatch.setattr(collect, "video_transcript", lambda url: {"transcript": [{"text": "저는 회사를 다니며 유튜브를 했어요."}]})
    s = {"my_channel": "https://www.youtube.com/@me", "role_models": ["https://www.youtube.com/@role", "https://www.youtube.com/@role2"],
         "formats": [], "subs": {"UCold": {"name": "예전자동", "auto": True}, "UCmine": {"name": "직접넣음"}},
         "kw_added": ["수익화"]}
    return E.analyze(s, log=lambda m: None)


def test_analyze_end_to_end(run):
    r = run
    ids = {b["id"] for b in r["bench"]}
    assert "UCedu" in ids                      # 같은 분야 → 벤치마킹 + 자동 구독
    assert "UCtrv" not in ids                  # 여행 브이로그는 '구독자' 몇 편으로 끼지 않음
    assert r["subs"]["UCedu"].get("auto")
    assert "UCold" not in r["subs"]            # 콘봇이 넣었던 채널이 기준에 안 맞으면 빠짐
    assert "UCmine" in r["subs"] and "UCmine" in ids  # 회원이 직접 넣은 채널은 그대로
    assert len(r["keywords"]) == len(set(r["keywords"]))
    assert r["criteria"] == E.DEFAULT_CRITERIA
    assert sum(1 for x in r["refs"] if x["id"].startswith("UCeduHOT")) == 4  # 채널당 제한 없이 조건을 넘은 영상은 모두(261204)
    assert "UCkor" not in ids and not any(x["id"].startswith("UCkorHOT") for x in r["refs"])  # '유튜버' 하나만 걸린 다른 분야
    assert "UCmid" in ids  # 롤모델을 늘리면(큰 롤모델) 그 규모까지 찾는다
    assert any(" " in k for k in r["auto_keywords"]) and not {"조회수", "구독자", "채널"} & set(r["auto_keywords"])


def test_series_modes_and_channels(tmp_path, monkeypatch):
    """회원 시리즈: 시리즈 채널은 그 시리즈의 기간(예전 '숨은 사례'=최근 1달)과 같은 유잡스 기준(평소의 3배·조회 3천+)으로 고른다."""
    from planner import series as SR
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(E, "_today", lambda: TODAY)
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    monkeypatch.setattr(SR, "modes", lambda home=None, refresh=False: dict(SR.DEFAULT_MODES))
    vids = _vids("UCcase", "사례채널", ["How I grew my YouTube channel"] * 8, 4000)
    vids.insert(0, Video("UCcaseOLD20", "He Got 6 Million Subscribers", "UCcase", "사례채널", 13000, TODAY - timedelta(days=20), 900))
    chans = dict(CH, **{"UCcase": ({"id": "UCcase", "name": "사례채널", "subs": 50_000}, vids)})

    def channel_videos(url, limit=60, original_titles=True):
        key = "me" if url.endswith("@me") else "role" if url.endswith("@role") else "UCcase" if url.endswith("@case") else url.rsplit("/", 1)[-1]
        ch, v = chans[key]
        return dict(ch), list(v)
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "search", lambda q, n=20, days=30, **k: [])
    monkeypatch.setattr(collect, "video_transcript", lambda url: {"transcript": []})
    base = {"my_channel": "https://www.youtube.com/@me", "role_models": ["https://www.youtube.com/@role"], "formats": ["옛 포맷"]}
    s = dict(base, series=[{"name": "해외 성공 사례", "desc": "해외 유튜브 성공 사례 소개", "mode": "hidden",
                            "channels": ["https://www.youtube.com/@case"]}])
    r = E.analyze(s, log=lambda m: None)
    got = [x for x in r["refs"] if x["id"] == "UCcaseOLD20"]
    assert got and got[0]["format"] == "해외 성공 사례" and got[0]["source"] == "시리즈 채널"
    assert r["series"][0]["days"] == 30 and r["series"][0]["mode_label"].startswith("최근 1달 · 그 채널 평소의 3배")
    s2 = dict(base, series=[dict(s["series"][0], mode=None, days=7)])  # 같은 영상도 기간이 '최근 1주'면 20일 전이라 빠짐
    assert not [x for x in E.analyze(s2, log=lambda m: None)["refs"] if x["id"] == "UCcaseOLD20"]
    assert [x["name"] for x in SR.load(base)] == ["옛 포맷"]  # 예전 포맷은 시리즈로 옮겨짐
    # 다시 찾아도 지난번 영상은 남고(뒤로, '지난번에도 나온 영상'), ✕로 뺀 영상만 사라진다(회원 요청)
    r1 = E.analyze(s, log=lambda m: None)
    assert [x for x in r1["refs"] if x["id"] == "UCcaseOLD20"]
    chans["UCcase"] = (chans["UCcase"][0], [v for v in chans["UCcase"][1] if v.id != "UCcaseOLD20"])  # 이번엔 안 걸림
    r2 = E.analyze(s, log=lambda m: None)
    kept = [x for x in r2["refs"] if x["id"] == "UCcaseOLD20"]
    assert kept and kept[0]["seen_before"]
    r3 = E.analyze(dict(s, refs_hidden=["UCcaseOLD20"]), log=lambda m: None)
    assert not [x for x in r3["refs"] if x["id"] == "UCcaseOLD20"]


def test_parse_modes_guards():
    from planner import series as SR
    m = SR.parse_modes("key,name,days,ratio,min_views,desc\nhidden,숨은 사례,999,1,0,x\nweekly,급상승,7,3배,\"10,000\",\n,빈줄,1,1,1,\n")
    assert m["hidden"]["days"] == 180 and m["hidden"]["ratio"] == 1.5  # 배수 조건은 최소 1.5배로 지킴
    assert m["weekly"]["min_views"] == 10000 and "" not in m
    assert SR.parse_modes("id,title\nabc,영상\n") == {}  # 다른 탭이 오면 무시


def test_series_examples(tmp_path, monkeypatch):
    """예시 영상: 그 채널을 소재 채널로, 원래 제목으로 검색. 예시 자체는 레퍼런스에서 빼고,
    검색으로 찾은 해외 채널 영상은 롤모델과 주제가 달라도 그 시리즈 레퍼런스로 넣는다."""
    from planner import series as SR
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(E, "_today", lambda: TODAY)
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    monkeypatch.setattr(SR, "modes", lambda home=None, refresh=False: dict(SR.DEFAULT_MODES))
    ex = _vids("UCex", "예시채널", ["Daily vlog"] * 8, 4000)
    ex.insert(0, Video("EXAMPLE0001", "Failed Small Channel Got 650K Views", "UCex", "예시채널", 15000, TODAY - timedelta(days=10), 900))
    other = _vids("UCfor", "해외채널", ["Farm equipment news"] * 8, 3000)
    hit = Video("FOREIGNHIT1", "Small channel no editing 1M views", "UCfor", "해외채널", 12000, TODAY - timedelta(days=12), 800)
    other.insert(0, hit)
    chans = dict(CH, UCex=({"id": "UCex", "name": "예시채널", "subs": 30_000}, ex), UCfor=({"id": "UCfor", "name": "해외채널", "subs": 30_000}, other))

    def channel_videos(url, limit=60, original_titles=True):
        key = "me" if url.endswith("@me") else "role" if url.endswith("@role") else url.rsplit("/", 1)[-1]
        ch, v = chans[key]
        return dict(ch), list(v)
    searched = []
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"id": "EXAMPLE0001", "title": "Failed Small Channel Got 650K Views",
                                                                            "channel_id": "UCex", "views": 15000})
    monkeypatch.setattr(collect, "search", lambda q, n=20, days=30, **k: (searched.append((q, days)) or ([hit] if "650K" in q else [])))
    monkeypatch.setattr(collect, "video_transcript", lambda url: {"transcript": []})
    s = {"my_channel": "https://www.youtube.com/@me", "role_models": ["https://www.youtube.com/@role"],
         "series": [{"name": "해외 성공 사례", "mode": "hidden", "examples": ["https://youtu.be/EXAMPLE0001"]}]}
    r = E.analyze(s, log=lambda m: None)
    ids = {x["id"]: x for x in r["refs"]}
    assert "EXAMPLE0001" in ids                                  # 회원이 넣은 참고 영상도 조건을 넘으면 보여 줘요(261204)
    assert ids["FOREIGNHIT1"]["format"] == "해외 성공 사례"       # 예시 제목 검색으로 찾은 해외 영상
    assert ("Failed Small Channel Got 650K Views", 30) in searched  # 원래 제목으로, 시리즈 방식 기간(30일)


def test_role_check(tmp_path, monkeypatch):
    from planner import rolecheck
    assert rolecheck.money_kinds("▶ 클래스101 강의 바로가기\n이 영상은 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를") == ["강의·클래스", "제휴 링크(남의 상품)"]
    assert rolecheck.money_kinds("유료 광고 포함 · 1:1 컨설팅 신청 https://calendly.com/x") == ["컨설팅·코칭", "광고·협찬"]
    vids = _vids("UCbig", "큰채널", YT, 50_000)
    vids.insert(0, Video("BIGHIT00001", "유튜브 수익화 대박", "UCbig", "큰채널", 300_000, TODAY - timedelta(days=5), 900))
    monkeypatch.setattr(collect, "channel_videos", lambda url, limit=60, original_titles=True: ({"id": "UCbig", "name": "큰채널", "subs": 400_000, "desc": "비즈니스 문의 a@b.com"}, list(vids)))
    descs = iter(["클래스101 강의", "쿠팡 파트너스 활동의 일환으로 수수료", "강의 수강 신청", "", "", ""] * 2)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"description": next(descs)})
    r = rolecheck.check(["https://www.youtube.com/@big"], log=lambda m: None, today=TODAY)
    role = r["roles"][0]
    m = {x["kind"]: x for x in role["money"]}
    assert m["강의·클래스"]["videos"] == 2 and m["제휴 링크(남의 상품)"]["type"] == "other" and m["광고·협찬"]["in_channel_about"]
    assert role["good"][0]["title"] == "유튜브 수익화 대박" and role["per_week"] > 0
    assert r["summary"]["sell_others"] == ["큰채널"]
    rolecheck.save(r, tmp_path)
    assert "강의·클래스(2/6편)" in rolecheck.money_text(rolecheck.load(tmp_path))


def test_series_first_search(tmp_path, monkeypatch):
    """시리즈 소재(예시 영상)가 있으면 롤모델 키워드로는 검색하지 않는다(회원이 직접 넣은 검색어만). 없으면 롤모델 키워드로."""
    from planner import series as SR
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(E, "_today", lambda: TODAY)
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    monkeypatch.setattr(SR, "modes", lambda home=None, refresh=False: dict(SR.DEFAULT_MODES))

    def channel_videos(url, limit=60, original_titles=True):
        key = "me" if url.endswith("@me") else "role" if url.endswith("@role") else url.rsplit("/", 1)[-1]
        ch, v = CH.get(key, CH["UCedu"])
        return dict(ch), list(v)
    searched = []
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"id": "EXAMPLE0002", "title": "My Example Title", "channel_id": "UCedu"})
    monkeypatch.setattr(collect, "search", lambda q, n=20, days=30, **k: (searched.append(q) or []))
    monkeypatch.setattr(collect, "video_transcript", lambda url: {"transcript": []})
    base = {"my_channel": "https://www.youtube.com/@me", "role_models": ["https://www.youtube.com/@role"], "kw_added": ["내가넣은말"]}
    r = E.analyze({**base, "series": [{"name": "사례", "mode": "hidden", "examples": ["https://youtu.be/EXAMPLE0002"]}]}, log=lambda m: None)
    auto = [k for k in r["auto_keywords"] if k != "내가넣은말"]
    assert r["search_mode"] == "series" and "My Example Title" in searched
    assert not any(any(k in q for k in auto) and q not in ("사례", "My Example Title") for q in searched)
    assert any("내가넣은말" in q for q in searched)
    searched.clear()
    r2 = E.analyze({**base, "series": [{"name": "이름만", "mode": "weekly"}]}, log=lambda m: None)
    assert r2["search_mode"] == "role" and any(auto[0] in q for q in searched)


def test_role_check_path_and_future(tmp_path, monkeypatch):
    """운영 기간(긴 목록의 첫 영상)·최근 4주 속도·댓글·유잡스 정리, 그리고 '나의 미래 채널' 저장."""
    from planner import gate, rolecheck
    vids = _vids("UCbig", "큰채널", YT, 50_000)          # 10일 전부터 3일 간격 → 28일 안 7편
    old = [Video(f"OLD{i:08d}", "옛 영상", "UCbig", "큰채널", 1000, date(2019, 3, 1) + timedelta(days=i), 600) for i in range(5)]
    calls = []

    def channel_videos(url, limit=60, original_titles=True):
        calls.append(limit)
        return ({"id": "UCbig", "name": "큰채널", "handle": "@BigCh", "subs": 400_000, "desc": ""},
                list(vids) + (old if limit >= rolecheck.DEEP_LIMIT else []))
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"description": "클래스101 강의"})
    monkeypatch.setattr(collect, "video_detail", lambda url, n=40: {"comments": [{"text": "40대 직장인인데 도움 됐어요", "likes": 30, "by_uploader": False},
                                                                                 {"text": "고정", "likes": 1, "by_uploader": True}]})
    monkeypatch.setattr(gate, "role_rows", lambda handles, s: [{"handle": "@bigch", "시청자 (나이·성별)": "30~40대(추정)", "힘든 점": "준비량"}])
    r = rolecheck.check(["https://www.youtube.com/@BigCh"], log=lambda m: None, today=TODAY, s={"member_code": "YJ-A"})
    role = r["roles"][0]
    assert role["uploads_4w"] == 7 and role["per_week"] == 1.8
    assert role["first_upload"] == "2019-03-01" and role["years"] > 7 and rolecheck.DEEP_LIMIT in calls
    assert role["comments"] and all("고정" != c["text"] for c in role["comments"])
    assert role["yujabs"]["시청자 (나이·성별)"] == "30~40대(추정)"
    with pytest.raises(ValueError):
        rolecheck.save_future({"me_channel": {}}, tmp_path)
    rolecheck.save_future({"role": "큰채널", "calling": "첫", "junk": 1}, tmp_path, today=TODAY)
    rolecheck.save_future({"role": "다른", "calling": "둘"}, tmp_path, today=TODAY)
    rolecheck.save_future({"role": "큰채널", "calling": "새로"}, tmp_path, today=TODAY)
    fu = rolecheck.load_future(tmp_path)
    assert [x["role"] for x in fu] == ["큰채널", "다른"] and fu[0]["calling"] == "새로" and "junk" not in fu[0]


def test_more_for_one_series(tmp_path, monkeypatch):
    """'이 시리즈 더 찾기': 그 시리즈 검색어만, 검색마다 40편·두 가지 정렬로. 롤모델 키워드·다른 시리즈는 검색하지 않는다."""
    from planner import series as SR
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(E, "_today", lambda: TODAY)
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    monkeypatch.setattr(SR, "modes", lambda home=None, refresh=False: dict(SR.DEFAULT_MODES))

    def channel_videos(url, limit=60, original_titles=True):
        key = "me" if url.endswith("@me") else "role" if url.endswith("@role") else url.rsplit("/", 1)[-1]
        ch, v = CH.get(key, CH["UCedu"])
        return dict(ch), list(v)
    calls = []
    monkeypatch.setattr(collect, "channel_videos", channel_videos)
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {"id": url[-11:], "title": "Title " + url[-11:], "channel_id": "UCedu"})
    monkeypatch.setattr(collect, "search", lambda q, n=20, days=30, **k: (calls.append((q, n, k.get("sort"))) or []))
    base = {"my_channel": "https://www.youtube.com/@me", "role_models": ["https://www.youtube.com/@role"], "kw_added": ["내가넣은말"],
            "series": [{"name": "A", "examples": ["https://youtu.be/AAAAAAAAAAA"]}, {"name": "B", "examples": ["https://youtu.be/BBBBBBBBBBB"]}]}
    E.analyze(base, log=lambda m: None)
    calls.clear()
    with pytest.raises(ValueError):
        E.analyze(base, log=lambda m: None, only="없는 시리즈")
    r = E.analyze(base, log=lambda m: None, only="A")
    qs = [q for q, _, _ in calls]
    assert any("AAAAAAAAAAA" in q for q in qs) and not any("BBBBBBBBBBB" in q for q in qs)
    assert not any("내가넣은말" in q for q in qs)
    assert all(n == 40 for _, n, _ in calls) and {"relevance", "views"} <= {s for _, _, s in calls}
    assert [x["name"] for x in r["series"]] == ["A", "B"]
