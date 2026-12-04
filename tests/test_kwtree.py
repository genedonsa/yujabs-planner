"""연관 검색어 펼치기(261204): 초성·글자·질문 말로 자동완성을 펼치고, 사람·채널 이름은 검색 결과 채널로 확인."""
from types import SimpleNamespace

from planner import collect, kwtree


def fake_suggest(q, region):
    if q.endswith(" ㅂ"):
        return ["유튜브 수익 받는법", "박위 유튜브 수익"]
    if q.endswith(" ㄱ"):
        return ["유튜브 수익 계산", "유튜브 수익 감소"]
    if q.startswith("왜"):
        return ["유튜브 수익 정지"]
    return ["유튜브 수익", "유튜브 수익 공개"]


def test_expand_one_uses_initials_and_groups():
    out = kwtree.expand_one("유튜브 수익", "KR", suggest_fn=fake_suggest, have={"유튜브 수익 공개"})
    terms = {x["term"]: x for x in out}
    assert {"유튜브 수익 받는법", "유튜브 수익 계산", "유튜브 수익 감소", "유튜브 수익 정지", "박위 유튜브 수익"} <= set(terms)
    assert "유튜브 수익" not in terms                      # 출발한 말은 빼고
    assert terms["유튜브 수익 공개"]["saved"]                # 이미 있는 검색어는 표시
    assert terms["박위 유튜브 수익"]["person"] == "박위" and out[0]["term"] == "박위 유튜브 수익"  # 사람·채널 먼저
    assert terms["유튜브 수익 받는법"]["group"] == "방법" and terms["유튜브 수익 감소"]["group"] == "문제·걱정"


def test_check_terms_confirms_channel_and_counts_new():
    def search(q, n=12, days=90, region=None):
        return [SimpleNamespace(title="x", channel_id="C1", channel_name="박위 WeeBak", is_short=False),
                SimpleNamespace(title="y", channel_id="OLD", channel_name="옛 채널", is_short=False)]
    r = kwtree.check_terms(["박위 유튜브 수익"], "KR", 90, known={"OLD"}, search=search, people={"박위 유튜브 수익": "박위"})[0]
    assert r["found"] == 2 and r["new_ch"] == 1 and r["channel"]["id"] == "C1"


def test_region_of_languages():
    assert collect.region_of(["日本のYouTuberが月収を公開"]) == "JP"
    assert collect.region_of(["Cómo ganar dinero en YouTube"]) == "MX"
    assert collect.region_of(["How I made money on YouTube"]) == "US"
    assert collect.region_of(["유튜브 수익 공개"]) == "KR"
    assert kwtree.lang_of("JP") == "ja"
