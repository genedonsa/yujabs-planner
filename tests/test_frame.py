"""대본 틀: 레퍼런스('무슨 내용')와 따로, 시리즈마다 '어떻게 말할지'를 배워 기획 자료에 넣는다."""
import json

from planner import engine as E, series as SR, thumbnail as TH


def _setup(tmp_path, monkeypatch, series):
    st = {"series": series}
    monkeypatch.setattr(E, "HOME", tmp_path)
    from planner import run as R
    monkeypatch.setattr(R, "load_settings", lambda: json.loads(json.dumps(st)))
    monkeypatch.setattr(R, "save_settings", lambda s: st.update(s))
    (tmp_path / "me.json").write_text(json.dumps({"top": [{"id": "AAAAAAAAAAA", "title": "내 인기 1"}, {"id": "BBBBBBBBBBB", "title": "내 인기 2"}]}), encoding="utf-8")
    return st


def test_series_keeps_frames():
    x = SR.normalize([{"name": "해외 AI", "frames": ["https://youtu.be/CCCCCCCCCCC", "아무 글", "https://youtu.be/DDDDDDDDDDD", "https://youtu.be/EEEEEEEEEEE"],
                       "frame_card": "카드", "frame_from": ["CCCCCCCCCCC"]}])[0]
    assert x["frames"] == ["https://youtu.be/CCCCCCCCCCC", "https://youtu.be/DDDDDDDDDDD"] and x["frame_card"] == "카드"


def test_frame_sources_fallback_to_my_top(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, [{"name": "해외 AI"}])
    from planner import run as R
    urls, origin = E.frame_sources("해외 AI", R.load_settings())
    assert urls == ["https://youtu.be/AAAAAAAAAAA", "https://youtu.be/BBBBBBBBBBB"] and "내 채널" in origin


def test_card_saved_and_goes_into_material(tmp_path, monkeypatch):
    st = _setup(tmp_path, monkeypatch, [{"name": "해외 AI", "frames": ["https://youtu.be/CCCCCCCCCCC"]}])
    from planner import run as R
    sec = "\n".join(E.frame_section({"format": "해외 AI"}, R.load_settings()))
    assert "script_frame(series='해외 AI')" in sec  # 카드가 없으면 먼저 만들라고 안내
    E.save_frame_card("해외 AI", "## 틀 카드\n1. 인트로: 질문으로 연다")
    sec = "\n".join(E.frame_section({"format": "해외 AI"}, R.load_settings()))
    assert "인트로: 질문으로 연다" in sec and "어떻게 말할지" in sec
    # 틀 영상을 바꾸면 카드를 다시 만들라고 한다
    st["series"][0]["frames"] = ["https://youtu.be/DDDDDDDDDDD"]
    sec = "\n".join(E.frame_section({"format": "해외 AI"}, R.load_settings()))
    assert "다시 만들어야" in sec


def test_default_frame_for_no_series(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, [])
    from planner import run as R
    E.save_frame_card("", "기본 카드")
    assert "기본 카드" in "\n".join(E.frame_section({"format": "내가 찾은 영상"}, R.load_settings()))


def test_thumb_options_a_b():
    md = "## 썸네일 시안용 문구\n```\nA. 2031년, / 혼자 버는 경제 — 원본 규칙 ✓\nB. 2031년 / 1인 창업 경제\n```\n"
    o = TH.options_from_plan(md)
    assert [x["label"] for x in o] == ["A", "B"] and o[0]["bottom"] == "혼자 버는 경제"
    assert TH.lines_from_plan(md) == ("2031년,", "혼자 버는 경제")


def test_similar_videos_uses_views_sort_and_korean_region(monkeypatch):
    from datetime import date
    from planner import collect
    from planner.surge import Video
    seen = {}

    def fake_search(q, n=20, days=30, region=None, sort="relevance"):
        seen.update(q=q, days=days, region=region, sort=sort)
        return [Video("a" * 11, "계란과 치매", "c1", "채널1", 900000, date(2026, 5, 1)),
                Video("b" * 11, "쇼츠", "c2", "채널2", 5, date(2026, 5, 1), 30, True)]
    monkeypatch.setattr(collect, "search", fake_search)
    rows = E.similar_videos("치매 계란 전문의")
    assert seen == {"q": "치매 계란 전문의", "days": 365, "region": "KR", "sort": "views"}
    assert [r["channel"] for r in rows] == ["채널1"]  # 쇼츠는 뺀다
