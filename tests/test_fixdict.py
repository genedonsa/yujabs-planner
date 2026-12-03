"""받아쓰기 고침 사전: 한 번 고친 말은 다음부터 자동으로, 실수 반복 후보."""
from planner import fixdict as F


def test_learn_stem_and_apply(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "_path", lambda: tmp_path / "d.json")
    assert F.learn([("사우디아라비아에서 열린 한 컴퍼넌스에", "사우디아라비아에서 열린 한 컨퍼런스에")]) == 1
    assert F.apply_word("컴퍼넌스가") == "컨퍼런스가"
    assert F.apply_word("컴퍼넌스.") == "컨퍼런스."
    assert F.apply_word("컨퍼런스") == "컨퍼런스"
    assert "컨퍼런스" in F.hints()


def test_rewritten_line_is_not_learned(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "_path", lambda: tmp_path / "d.json")
    assert F.learn([("하는 질문에 미스터 비스트의", "미스터비스트의 답변부터 들어보시죠")]) == 0  # 통째로 다시 쓴 줄
    assert F.learn([("이럴 때 이수록 사람들은", "이럴 때 이수록 사람들은")]) == 0


def test_repeat_suspects():
    s = F.repeat_suspects(["그리고 저의 실제 기획안과", "저의 실제 기획안과 저의 생각", "가치가 계속 높아질 거라고요"])
    assert s and s[0]["repeated"].startswith("저의 실제")
    assert not F.repeat_suspects(["진짜 진짜 맛있어요"])


def test_pairs_skip_particle_only_and_line_split_fixes():
    from planner import fixdict
    assert fixdict.pairs("양이 이미 사람의 쓴 그레", "양이 이미 사람이 쓴 글의") == [("그레", "글의")] or \
        all(x != "사람의" for x, _ in fixdict.pairs("양이 이미 사람의 쓴 그레", "양이 이미 사람이 쓴 글의"))
    assert all(x != "시행이" for x, _ in fixdict.pairs("궁금하신 분들은 제가 시행이", "궁금하신 분들은 제가 시행착오"))
    assert ("미스터비스", "미스터비스트") in fixdict.pairs("미스터비스는 자기", "미스터비스트는 자기") or \
        ("미스터비스는", "미스터비스트는") in fixdict.pairs("미스터비스는 자기", "미스터비스트는 자기")
    assert ("컴퍼넌스", "컨퍼런스") in fixdict.pairs("컴퍼넌스에 미스터비스트가", "컨퍼런스에 미스터비스트가")
