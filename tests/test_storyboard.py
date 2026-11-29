import json
from planner import video as V, compose


def test_apply_board_director():
    lk = V.apply_board({"emphasis": {"max_chars": 22}, "zoom": {"scale": 1.1}}, {"emph": "plus", "talk": "plus"})
    e, z = lk["emphasis"], lk["zoom"]
    assert e["zoom"] and e["pop_keys"] and e["scale"] == 1.2 and e["max_chars"] == 18
    assert z["emphasis"] == "punch" and z["emph_scale"] == 1.22 and z["face"]
    assert z["breath"] == {"every": 2, "scale": 1.18}
    plan = compose.zoom_plan(lk, [], [(5.0, 7.0)])
    assert (5.0, 7.0, "punch", 1.22, 0.001) in plan
    assert compose.zoom_at(plan, 5.5) > 1.2
    # 레퍼런스 방식은 손대지 않음
    assert V.apply_board({"zoom": {}}, {"emph": "ref"}) == {"zoom": {}}


def test_why_and_choose(tmp_path):
    assert "동그란 창" in V._plus_why("ins:1", "화면 가득 자료")
    assert "격차" in V._plus_why("ins:7", "모션그래픽 · 선 그래프")
    w = tmp_path / "작업"
    (w / "스토리보드").mkdir(parents=True)
    (w / "edit.json").write_text(json.dumps({"items": []}), encoding="utf-8")
    (w / "스토리보드" / "storyboard.json").write_text(json.dumps({"cuts": [{"key": "emph", "choice": "ref"}]}), encoding="utf-8")
    assert V.board_choose(str(tmp_path), "emph", "plus") == {"emph": "plus"}
    assert json.loads((w / "스토리보드" / "storyboard.json").read_text(encoding="utf-8"))["cuts"][0]["choice"] == "plus"
    import pytest
    with pytest.raises(ValueError):
        V.board_choose(str(tmp_path), "emph", "old")
