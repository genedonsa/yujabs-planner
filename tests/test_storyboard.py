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


def test_emphasis_over_mg_is_plain(tmp_path):
    st = V.STYLES["유잡스 기본"]
    look = {"emphasis": {"mode": "big_sub", "highlight": "#F7C933", "reveal": "word"}, "subtitle": {}}
    subs = [(1.0, 3.0, "그래서 결국 진정성이 없으면"), (10.0, 12.0, "핵심은 가치예요")]
    extras = [(1.0, 3.0, "진정성", "emph"), (10.0, 12.0, "가치", "emph")]
    ins = [{"at": 0.5, "dur": 4.0, "kind": "mg", "mg": "lines"}]
    _, ass = V.write_subs(subs, tmp_path, st, extras=extras, look=look, inserts=ins)
    txt = (tmp_path / "자막.ass").read_text(encoding="utf-8")
    lines = [l for l in txt.splitlines() if l.startswith("Dialogue: 0,")]
    assert ",Default," in lines[0] and ",Big," in lines[1]
