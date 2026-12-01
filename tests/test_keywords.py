from planner import keywords as K
from planner import series as SR


def test_title_phrases_are_short_and_natural():
    assert K.title_phrases("Nobel Economist: Where He Sees the Real Money in AI") == ["Nobel Economist", "Where He Sees the Real Money in AI"]
    assert K.title_phrases("코스트코 추천템 10가지 | 이건 꼭 사세요")[0] == "코스트코 추천템 10가지"


def test_series_terms_mix_sources():
    ex = [{"title": "Nobel Economist: Where He Sees the Real Money in AI", "tags": ["Daron Acemoglu", "AI economy"],
           "description": "#economics", "channel": "Bloomberg",
           "transcript": ["real money", "the real money is", "real money again", "need sure", "need sure", "need sure", "need sure"]}]
    terms = K.series_terms(ex, [], "해외 AI 석학 인터뷰")
    froms = {t["from"] for t in terms}
    assert {"회원이 쓴 원본 설명", "예시 제목", "예시 태그", "설명란 해시태그", "자막에 자주 나온 말"} <= froms
    assert any(t["term"] == "Daron Acemoglu" for t in terms)
    assert any(t["term"] == "real money" for t in terms) and not any(t["term"] == "need sure" for t in terms)
    assert terms[-1]["from"] == "예시 원래 제목"  # 긴 원래 제목은 맨 끝에 한 번만
    assert len({t["term"].lower() for t in terms}) == len(terms)


def test_series_sentence_reads_naturally():
    assert SR.sentence("회사 다니며 부업을 고민하는 30~40대", "해외 AI 석학·창업자 인터뷰", "이번 주에 AI 부업 하나 시험해 보기") == \
        "회사 다니며 부업을 고민하는 30~40대가 해외 AI 석학·창업자 인터뷰를 보고 이번 주에 AI 부업 하나 시험해 보게 돕는 시리즈"
    assert SR.sentence("유튜브를 막 시작한 직장인", "해외 유튜버 성공 사례", "첫 영상 주제 3개 정하기").startswith("유튜브를 막 시작한 직장인이 ")
    x = SR.normalize([{"name": "a", "who": "40대", "source": "AI 뉴스", "action": "툴 써 보기"}])[0]
    assert x["desc"].endswith("AI 뉴스를 보고 툴 써 보게 돕는 시리즈") and x["source"] == "AI 뉴스"


def test_brand_tags_dropped():
    assert K.good_tags(["silicon valley girl podcast", "future of work"], "Silicon Valley Girl") == ["future of work"]


def test_expanded_channel_topic_filter():
    W = K.topic_words(["Nobel Economist", "future of work", "Where He Sees the Real Money in AI", "harvard business school"])
    assert K.on_topic("Kai-Fu Lee on the US-China AI Race", W)
    assert K.on_topic("Nobel economist on AI's threat to the middle class", W)
    assert not K.on_topic("AfD co-leader Alice Weidel on Ukraine, migration", W)
    assert not K.on_topic("Ex-Navy SEAL who killed Osama bin Laden", W)
    assert not K.on_topic("I said it again", K.topic_words(["AI"]))  # 'ai'는 낱말 단위로만


def test_broad_word_alone_is_not_topic():
    W = K.topic_words(["future of work", "Nobel Economist"])
    assert not K.on_topic("AfD co-leader Alice Weidel on Ukraine, migration and Germany's future", W)
    assert K.on_topic("The future of work is here", W)


def test_transcript_block_fits_and_keeps_end():
    from planner import engine as E
    tr = [{"start": i * 2.5, "text": "word " * 5} for i in range(1800)]  # 75분 인터뷰(말 약 1만 개)
    b = E.transcript_block(tr, 60_000)
    assert len(b) <= 60_000 and "[1:14:" in b and "여기까지만" not in b  # 끝까지 담는다
    tiny = E.transcript_block(tr, 3_000, "ZBGh-Mw7UV0")
    assert "앞까지만" in tiny and "transcript_from=" in tiny and "1:14:" in tiny  # 이어 받는 법과 영상 끝을 알려 줌
    sec = int(tiny.split("transcript_from=")[1].split(")")[0])
    last = tiny.split("\n(자막이 길어")[0].splitlines()[-1]
    assert 0 < sec and last.startswith("[")  # 넣은 마지막 문단 다음부터 이어진다


def test_transcript_rest(tmp_path, monkeypatch):
    import json
    from planner import engine as E
    monkeypatch.setattr(E, "HOME", tmp_path)
    d = tmp_path / "기획" / "2026-12-01_abcdefghijk"
    d.mkdir(parents=True)
    tr = [{"start": i * 2.5, "text": "word " * 5} for i in range(1800)]
    (d / "원본자막.json").write_text(json.dumps({"tr": tr}), encoding="utf-8")
    first = E.transcript_block(tr, 20_000, "abcdefghijk")
    sec = int(first.split("transcript_from=")[1].split(")")[0])
    rest = E.transcript_rest("abcdefghijk", sec, 60_000)
    assert "자막 이어서" in rest and "[1:14:" in rest and "앞까지만" not in rest


def test_pick_caption_prefers_original_over_dub_translation():
    from planner import collect as C
    info = {"automatic_captions": {
        "en": [{"ext": "json3", "url": "https://x/?lang=nl&tlang=en"}, {"ext": "json3", "url": "https://x/?lang=en"}],
        "en-orig": [{"ext": "json3", "url": "https://x/?lang=en&kind=asr"}],
        "ko": [{"ext": "json3", "url": "https://x/?lang=nl&tlang=ko"}]}}
    key, kind, fmts = C._pick_caption(info, ("en", "ko"))
    assert key == "en-orig" and "tlang" not in fmts[0]["url"]
    info["automatic_captions"].pop("en-orig")
    key, _, fmts = C._pick_caption(info, ("en", "ko"))
    assert key == "en" and "tlang" not in fmts[0]["url"]  # 같은 언어 안에서도 번역 아닌 것 먼저


def test_core_words_shared_by_examples():
    c = K.core_words(["Nobel Economist: Where He Sees the Real Money in AI",
                      "The Leadership Skills for CEOs That Will Matter Most in the Age of AI",
                      "How To Become Dangerously Self-Educated (with AI)"])
    assert "ai" in c and "nobel" not in c
    assert not K.on_topic("First reactions | Anne Carson, Nobel Prize in Literature", c)
    assert not K.on_topic("7 years of self improvement lessons in 4 min", c)
    assert K.on_topic("인공지능이 인류를 멸망시킬 수 있는 방법", c)
    assert K.core_words(["one title only about AI"]) == set()
