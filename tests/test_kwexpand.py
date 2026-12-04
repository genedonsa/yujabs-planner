"""검색어 한 번에 늘리기: 버튼 한 번에 새 검색어 10개 이상, 실제로 걸리는 것 먼저."""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner import kwexpand as KX, run as R, series as SR  # noqa: E402

TOPIC = ["유튜브 수익", "유튜브 수익창출", "유튜브 수익 늘리기", "유튜브 수익창출 조건", "유튜브 수익구조", "유튜브 수익 공개",
         "유튜브 쇼츠 수익", "유튜브 광고 수익", "유튜브 구독자 늘리기", "유튜브 알고리즘", "유튜브 채널 키우기", "유튜브 초보"]


def fake_suggest(q, region):
    return [q] + [t for t in TOPIC if t != q] + ["오늘 날씨"]


def fake_search(q, n=12, days=90, region=None):
    if "날씨" in q:
        return [SimpleNamespace(title="오늘 날씨 예보")] * 5
    if q.endswith("초보"):
        return [SimpleNamespace(title="초보 요리")] * 5   # 주제 밖 → 덜 걸림
    return [SimpleNamespace(title=f"{q} 실제로 해 본 유튜브 이야기 {i}") for i in range(6)]


def fake_tr(url):
    i = url[-1]
    return {"title": f"유튜브 수익 {i}개월 공개 | 유튜브 초보 현실", "tags": ["유튜브 수익", "유튜브 부업"],
            "description": "#유튜브수익 #부업", "transcript": [{"text": "유튜브 수익 이야기"}] * 5}


def setup(tmp_path, monkeypatch, keywords=None):
    monkeypatch.setattr(R, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(R, "BACKUP", tmp_path / "settings.bak.json")
    s = {}
    SR.upsert(s, {"name": "수익 공개", "examples": ["https://youtu.be/a1", "https://youtu.be/a2"], "keywords": keywords or []}, None, tmp_path)
    R.save_settings(s)


def test_one_click_adds_ten_checked_terms(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, ["유튜브 수익"])
    logs = []
    r = KX.expand("수익 공개", log=logs.append, search=fake_search, suggest_fn=fake_suggest, transcript=fake_tr)
    assert r["ok"], r
    assert len(r["added"]) >= 10
    terms = [a["term"] for a in r["added"]]
    assert "유튜브 수익" not in terms          # 이미 있던 건 다시 안 넣음
    assert not any("날씨" in t for t in terms)  # 주제 밖 자동완성은 뺌
    assert all((a.get("found") or 0) >= 2 for a in r["added"][:10])
    saved = next(x for x in SR.load(R.load_settings()) if x["name"] == "수익 공개")
    assert saved["keywords"][0] == "유튜브 수익" and len(saved["keywords"]) >= 11
    assert any("자동완성" in a["from"] for a in r["added"])
    assert logs


def test_blocked_network_still_gives_terms_or_clear_error(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)

    def down(*a, **k):
        raise OSError("Connection reset")
    r = KX.expand("수익 공개", search=down, suggest_fn=lambda q, rg: [], transcript=fake_tr)
    assert r["ok"] and r["added"]               # 검색이 막혀도 예시 영상에서 뽑은 후보는 넣는다
    r2 = KX.expand("없는 시리즈", search=down, suggest_fn=lambda q, rg: [], transcript=fake_tr)
    assert not r2["ok"] and "찾지 못했어요" in r2["error"]


def test_repeat_presses_keep_adding_and_prefer_new_channels(tmp_path, monkeypatch):
    """261204: 여러 번 눌러도 의미가 있게 — 새 검색어가 24개 제한에 잘리지 않고, 아직 못 본 채널을 데려오는 검색어가 먼저."""
    import json
    from planner import engine
    monkeypatch.setattr(engine, "HOME", tmp_path)
    setup(tmp_path, monkeypatch, ["유튜브 수익"])
    (tmp_path / "last_result.json").write_text(json.dumps({"refs": [
        {"id": "x1", "format": "수익 공개", "title": "유튜브 수익 공개 첫 달 현실", "channel_id": "OLD", "ratio": 5}],
        "series": [{"name": "수익 공개", "search_terms": [{"term": "유튜브 수익창출", "from": "x"}]}]}), encoding="utf-8")

    def chan_search(q, n=12, days=90, region=None):
        cid = "NEW" if "조건" in q else "OLD"
        return [SimpleNamespace(title=f"{q} 유튜브 이야기 {i}", channel_id=f"{cid}{i if cid == 'NEW' else ''}") for i in range(4)]
    def deep_suggest(q, region):  # 실제 자동완성처럼 출발점마다 더 구체적인 말이 나온다
        return [f"{q} {t}" for t in ("현실", "후기", "방법", "조건", "공개")]
    total = []
    for _ in range(4):
        r = KX.expand("수익 공개", search=chan_search, suggest_fn=deep_suggest, transcript=fake_tr)
        assert r["ok"]
        total += [a["term"] for a in r["added"]]
    saved = next(x for x in SR.load(R.load_settings()) if x["name"] == "수익 공개")
    assert saved["keywords"][0] == "유튜브 수익"          # 회원이 넣은 검색어는 늘 남는다
    assert len(saved["keywords"]) <= 40 and len(saved["keywords"]) > 24
    assert "유튜브 수익창출" not in total                  # 지난번 이미 검색한 말은 다시 안 넣음
    first = KX.pick([{"term": "a", "found": 6, "new_ch": 0}, {"term": "b", "found": 3, "new_ch": 3}])
    assert first[0]["term"] == "b"                        # 새 채널을 데려오는 검색어가 먼저
