from datetime import date

from planner import linkref
from planner.surge import Video


def test_video_id_forms():
    assert linkref.video_id("https://www.youtube.com/watch?v=abcdefghijk&t=10s") == "abcdefghijk"
    assert linkref.video_id("https://youtu.be/abcdefghijk?si=x") == "abcdefghijk"
    assert linkref.video_id("https://youtube.com/shorts/abcdefghijk") == "abcdefghijk"
    assert linkref.video_id("그냥 글") is None


def test_add_ratio_and_keep(tmp_path, monkeypatch):
    from planner import collect
    monkeypatch.setattr(collect, "video_info", lambda url, original=False: {
        "id": "abcdefghijk", "title": "t", "channel": "c", "channel_id": "UC1", "views": 30000, "upload_date": "2026-11-28"})
    olds = [Video(f"v{i:010d}", "x", "UC1", "c", 3000, date(2026, 10, 1)) for i in range(10)]
    monkeypatch.setattr(collect, "channel_videos", lambda url, n, original_titles=True: ({}, olds))
    r = linkref.add("https://youtu.be/abcdefghijk", tmp_path, date(2026, 12, 1))
    assert r["ratio"] == 10.0 and r["baseline"] == 3000 and r["format"] == linkref.FORMAT and r["age"] == 3
    linkref.add("https://youtu.be/abcdefghijk", tmp_path, date(2026, 12, 1))
    assert len(linkref.load(tmp_path)) == 1  # 같은 영상은 한 번만
    assert linkref.remove(tmp_path, "abcdefghijk") == []


def test_bad_link(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        linkref.add("https://example.com", tmp_path)
