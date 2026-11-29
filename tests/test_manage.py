"""화면·Claude에서 시리즈 더하기·고치기·지우기, 편집 스타일 이름 바꾸기·지우기, 롤모델 빼기."""
import json

import pytest

from planner import rolecheck, series as SR


def _last(home, refs):
    (home / "last_result.json").write_text(json.dumps({"refs": refs, "formats": ["A"]}), encoding="utf-8")


def test_series_add_rename_delete(tmp_path):
    s = {"series": [{"name": "A", "examples": []}]}
    _last(tmp_path, [{"id": "1", "format": "A"}, {"id": "2", "format": ""}])
    SR.upsert(s, {"name": "B", "examples": ["https://youtu.be/x"], "days": 90}, None, tmp_path)
    assert [x["name"] for x in s["series"]] == ["A", "B"] and s["formats"] == ["A", "B"]
    with pytest.raises(ValueError):
        SR.upsert(s, {"name": "B"}, None, tmp_path)  # 같은 이름
    SR.upsert(s, {"name": "A2", "desc": "설명"}, "A", tmp_path)
    d = json.loads((tmp_path / "last_result.json").read_text(encoding="utf-8"))
    assert d["refs"][0]["format"] == "A2"  # 찾은 영상도 새 이름으로
    r = SR.remove(s, "A2", tmp_path)
    assert r["dropped"] == 1 and [x["name"] for x in s["series"]] == ["B"]
    d = json.loads((tmp_path / "last_result.json").read_text(encoding="utf-8"))
    assert [x["id"] for x in d["refs"]] == ["2"]
    with pytest.raises(ValueError):
        SR.upsert(s, {"name": "급상승 영상"}, None, tmp_path)


def test_style_rename_delete(tmp_path, monkeypatch):
    from planner import run as R, style as SY, engine
    monkeypatch.setattr(SY, "styles_dir", lambda: tmp_path / "st")
    monkeypatch.setattr(engine, "HOME", tmp_path)
    store = {"edit_style": "애드 스타일"}
    monkeypatch.setattr(R, "load_settings", lambda: dict(store))
    monkeypatch.setattr(R, "save_settings", lambda s: store.update(s) or [store.pop(k) for k in list(store) if k not in s])
    monkeypatch.setattr(SY.Path, "home", lambda: tmp_path)  # 테스트에서 진짜 휴지통을 건드리지 않게
    import sys
    monkeypatch.setattr(sys, "platform", "linux")  # 맥·윈도우 CI에서도 진짜 휴지통 대신 HOME/휴지통으로
    (tmp_path / "st" / "애드 스타일").mkdir(parents=True)
    (tmp_path / "st" / "애드 스타일" / "style.json").write_text(json.dumps({"name": "애드 스타일"}), encoding="utf-8")
    assert SY.rename("애드 스타일", "내 애드") == "내 애드"
    assert store["edit_style"] == "내 애드"
    assert SY.load("애드 스타일")["name"] == "내 애드"  # 예전 이름으로 만든 영상도 찾는다
    with pytest.raises(ValueError):
        SY.rename("내 애드", "유잡스 기본")
    SY.remove("내 애드")
    assert not (tmp_path / "st" / "내 애드").exists() and "edit_style" not in store
    assert any(p.name.startswith("편집 스타일 - 내 애드") for p in (tmp_path / "휴지통").iterdir())


def test_remove_role(tmp_path):
    (tmp_path / "role_check.json").write_text(json.dumps({"roles": [
        {"name": "애드(ED)", "handle": "@edward98777", "url": "https://www.youtube.com/@edward98777"},
        {"name": "주언규", "handle": "@주언규PD", "url": "https://www.youtube.com/channel/UCo3"}]}), encoding="utf-8")
    (tmp_path / "future_me.json").write_text(json.dumps([{"role": "애드(ED)"}, {"role": "주언규"}]), encoding="utf-8")
    s = {"role_models": ["https://www.youtube.com/channel/UCo3", "https://www.youtube.com/@edward98777/"]}
    r = rolecheck.remove_role(s, "애드(ED)", tmp_path)
    assert r["removed"] == "애드(ED)" and s["role_models"] == ["https://www.youtube.com/channel/UCo3"]
    assert [x["role"] for x in rolecheck.load_future(tmp_path)] == ["주언규"]
    assert [x["name"] for x in json.loads((tmp_path / "role_check.json").read_text(encoding="utf-8"))["roles"]] == ["주언규"]
    with pytest.raises(ValueError):
        rolecheck.remove_role(s, "없는 사람", tmp_path)
