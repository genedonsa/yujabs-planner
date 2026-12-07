"""새 기획 흐름 가상 테스트: 회원(콘봇 화면)과 Claude(콘봇 도구)가 한 영상을 처음부터 기획안까지 주고받는다.
보기 → 잘된 이유(save_why) → 내 아이디어(화면) → 확인(save_idea_check) → 기획안 만들기(화면) → save_plan.
인터넷·Claude 없이: 유튜브 자료와 문지기 지시문은 가짜, 기다리기는 실제 스레드로."""
import json
import sys
import threading
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.modules.setdefault("webview", types.SimpleNamespace(windows=[], FOLDER_DIALOG=0, OPEN_DIALOG=0))

from planner import access, collect, gate, mcp_server, planflow  # noqa: E402
from planner import engine as E  # noqa: E402
from planner import run as R  # noqa: E402

VID = "abcdefghijk"
VIDEO = {"id": VID, "url": f"https://youtu.be/{VID}", "title": "45살에 회사를 그만두고 1년 뒤", "channel": "해외 인터뷰", "views": 480000, "ratio": 6.2}
TEXTS = {"why_prompt": "[WHY 지시문]", "idea_check_prompt": "[확인 지시문]", "plan_prompt": "[기획 지시문]",
         "plan_flow_rules": "[새 흐름 규칙: 내 상품은 대본 속 사례로, 제목·썸네일엔 넣지 않음]", "mcp_instructions": "", "frame_prompt": ""}
WHY = {"headline": "평범한 45살 직장인이 직접 통장 숫자를 보여 줘서", "if_missing": "30대 사업가였다면 남 얘기",
       "cells": [{"k": "누가", "star": True, "text": "평범한 당사자", "evidence": "댓글 좋아요 1.2천"},
                 {"k": "무엇을", "star": True, "text": "퇴사 뒤 돈 × 45살", "evidence": "비슷한 영상 2편"},
                 {"k": "언제", "text": "유행 안 타는 주제"}, {"k": "어떻게", "text": "숫자 먼저"}, {"k": "보고 나면", "text": "안심"}],
       "original_has": ["한 사람의 퇴사 1년", "줄어든 수입 숫자"],
       "ideas": [{"name": "내가 직접 해 보기", "example": "저도 쿠키를 한 달 팔아 본 기록을 보여 드릴게요", "why": "내 상품 기록에서"},
                 {"name": "다른 사람들도 그런지 보여 주기", "example": "다른 40대 퇴직자들은 어땠는지 볼게요", "why": "이 영상과 잘 맞아요"},
                 {"name": "따라 할 순서 알려 주기", "example": "퇴사 전에 이것부터 해 보세요", "why": "내 시청자에 맞춤"}],
       "more": ["잘된 사람과 비교하기", "우리 상황에 맞춰 보기", "내 생각 말하기", "그 뒤 소식 알려 주기", "비슷한 영상 모아 보기"]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    for mod in (E, R):
        monkeypatch.setattr(mod, "HOME", tmp_path)
    monkeypatch.setattr(R, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(R, "BACKUP", tmp_path / "settings.bak.json")
    monkeypatch.setattr(access, "check_saved", lambda s: True)
    monkeypatch.setattr(mcp_server.Server, "_ok_at", 0.0, raising=False)
    monkeypatch.setattr(gate, "text", lambda key, s: TEXTS.get(key, ""))
    monkeypatch.setattr(collect, "video_detail", lambda url, n=40: {
        "id": VID, "title": VIDEO["title"], "channel": VIDEO["channel"], "duration": 900, "views": 480000, "description": "설명란",
        "thumbnail": "", "comments": [{"likes": 1200, "text": "나랑 나이가 같아서", "pinned": False, "by_uploader": False}], "comment_count": 300,
        "transcript": [{"start": 0, "text": "I quit my job at 45"}, {"start": 30, "text": "my bank account after one year"}]})
    monkeypatch.setattr(collect, "save_thumbnail", lambda vid, dest: (_ for _ in ()).throw(OSError("offline")))
    s = R.load_settings()
    s.update(audience="퇴사를 고민하는 40대 직장인", product={"type": "goods", "stage": 2, "name": "설탕 반 수제 쿠키", "price": "12,000원",
                                                                  "link": "https://shop.example/cookie", "my_result": "한 달 동안 동료 10명 시식, 7명 재요청",
                                                                  "ending": "subscribe"})
    R.save_settings(s)
    import desktop
    api = desktop.Api()
    monkeypatch.setattr(api, "copy_text", lambda t: True)
    monkeypatch.setattr(api, "open_claude_app", lambda: True)
    monkeypatch.setattr(planflow, "wait", _fast_wait(planflow.wait))
    return api, mcp_server.Server(), tmp_path


def _fast_wait(orig):
    def w(folder, after, timeout=40, step=1.0):  # 테스트에서는 최대 6초, 0.1초 간격으로
        return orig(folder, after, timeout=min(timeout, 20), step=0.1)
    return w


def _call(srv, tool, **a):
    r = mcp_server.call(srv, tool, a)
    return r.get("isError", False), r["content"][0]["text"]


def test_full_flow_member_and_claude(env):
    api, srv, home = env
    # 1) 회원: '다 봤어요' → 부탁할 말 복사 + Claude 앱 열기
    r = api.flow_start(VIDEO)
    assert r["ok"] and r["copied"] and r["opened"]
    folder = Path(r["folder"])
    assert api.flow_state(VIDEO)["why"] is None

    # 2) Claude: 잘된 이유 자료 → 지시문은 why_prompt, 회원 상품 기록이 들어 있고, 기획안 지시문은 아직 없음
    err, t = _call(srv, "get_planning_material", video=VIDEO["url"], stage="why")
    assert not err, t
    assert "[WHY 지시문]" in t and "[기획 지시문]" not in t
    assert "한 달 동안 동료 10명 시식" in t and "2. 본인 검증" in t
    assert "save_why" in t and "wait_member" in t
    assert Path(next(home.glob(f"기획/*_{VID}"))) == folder  # 화면과 Claude가 같은 폴더

    # 잘못된 why는 막는다(추천 방법 3개 필수)
    err, t = _call(srv, "save_why", video=VIDEO["url"], why={**WHY, "ideas": WHY["ideas"][:1]})
    assert err and "ideas 3개" in t
    err, t = _call(srv, "save_why", video=VIDEO["url"], why=WHY)
    assert not err, t
    st = api.flow_state(VIDEO)
    assert st["why"]["headline"].startswith("평범한") and len(st["why"]["ideas"]) == 3 and st["why"]["cells"][0]["star"]

    # 3) Claude는 기다리고, 회원이 화면에서 아이디어를 보낸다
    got = {}

    def claude_wait(after, key):
        got[key] = _call(srv, "wait_member", video=VIDEO["url"], after=after)

    th = threading.Thread(target=claude_wait, args=(0, "idea"))
    th.start()
    time.sleep(0.4)
    assert api.flow_submit(VIDEO, "짧음", "idea")["ok"] is False  # 10자 미만은 안 보냄
    idea = ("시청자는 '나도 퇴사하면 저렇게 될까'가 궁금할 거예요. 다른 퇴직자 통계도 보여 주고, "
            "준비를 잘한 사람과 비교해서 지금 뭘 준비할지 알려 주고 싶어요. 저도 쿠키를 한 달 팔아 본 기록이 있어요.")
    r = api.flow_submit(VIDEO, idea, "idea")
    assert r["ok"] and r["n"] == 1 and r["woke"] is False  # Claude가 기다리는 중이면 깨우지 않는다(두 번 확인 막기)
    th.join(180)  # 느린 CI(인텔 맥·윈도우)에서 45초 안에 못 끝나 실패한 적 있음(첫 불러오기가 느림)
    err, t = got["idea"]
    assert not err and "event: idea" in t and "[확인 지시문]" in t and "쿠키를 한 달" in t and "n=1" in t
    assert api.flow_state(VIDEO)["got"]["n"] == 1  # 화면에 'Claude가 받아 감'

    # 4) Claude: 확인 결과 저장 → 화면에 뜸
    check = {"verdict": "ok", "summary": "원본에는 없는 내용이 3가지 생겼어요.", "methods": ["다른 사람들도 그런지 보여 주기", "잘된 사람과 비교하기"],
             "compare": [{"orig": "한 사람의 퇴사 1년", "mine": "여러 퇴직자의 결과", "quote": "다른 퇴직자 통계도 보여 주고"}],
             "flow": [{"text": "원본 주인공의 퇴사 1년 뒤 통장"}, {"text": "통계·다른 퇴직자", "find": True},
                      {"text": "준비를 잘한 사람은 뭐가 달랐나", "find": True}, {"text": "내가 해 본 한 달 기록", "mine": True},
                      {"text": "그래서 지금 무엇을 준비할까"}], "ask": ""}
    err, t = _call(srv, "save_idea_check", video=VIDEO["url"], check={**check, "verdict": "great"}, n=1)
    assert err and "verdict" in t
    err, t = _call(srv, "save_idea_check", video=VIDEO["url"], check=check, n=1)
    assert not err, t
    st = api.flow_state(VIDEO)
    assert st["check"]["for_n"] == 1 and st["check"]["verdict"] == "ok" and st["check"]["flow"][3]["mine"]

    # 5) 아무도 안 보내면 Claude는 'waiting'을 받고 다시 부른다
    err, t = _call(srv, "wait_member", video=VIDEO["url"], after=1)
    assert not err and json.loads(t)["event"] == "waiting"

    # 6) 회원: '기획안 만들기' → Claude가 기획안 지시문(새 흐름 규칙·순서·상품 기록 포함)을 받는다
    th = threading.Thread(target=claude_wait, args=(1, "plan"))
    th.start()
    time.sleep(0.3)
    r = api.flow_submit(VIDEO, "", "make_plan")  # 글이 비면 마지막 아이디어를 그대로
    assert r["ok"] and r["n"] == 2
    th.join(180)  # 느린 CI(인텔 맥·윈도우)에서 45초 안에 못 끝나 실패한 적 있음(첫 불러오기가 느림)
    err, t = got["plan"]
    assert not err and "event: make_plan" in t
    for must in ("[기획 지시문]", "[새 흐름 규칙", "쿠키를 한 달 팔아 본", "1. 원본 주인공의 퇴사 1년 뒤 통장", "(찾아올 것)",
                 "(회원 기록)", "한 달 동안 동료 10명 시식", "설명란에만", "save_plan"):
        assert must in t, must
    assert "I quit my job" not in t  # 원본 자막은 다시 보내지 않음(토큰 절약)
    assert "## 대본 틀" in t and "get_planning_material은 다시 부르지 않아도" in t  # 261207: 대본 쓰는 순간에도 틀 안내

    # 7) Claude: 기획안 저장 → 화면에서 기획안 단계
    plan = "# 45살 평범한 직장인이 퇴사하면 생기는 일\n\n## 썸네일 시안용 문구\n```\nA. 45살에 퇴사하면 / 1년 뒤 통장\n```\n"
    err, t = _call(srv, "save_plan", video=VIDEO["url"], plan_markdown=plan)
    assert not err, t
    st = api.flow_state(VIDEO)
    assert st["plan"].startswith("# 45살") and st["idea"]["kind"] == "make_plan"
    assert [p["folder"] for p in api.list_plans()] == [str(folder)]


def test_no_product_means_no_product_case(env):
    api, srv, home = env
    s = R.load_settings()
    s.pop("product")
    R.save_settings(s)
    t = planflow.product_text(R.load_settings())
    assert "아직 정하지 않음" in t and "넣지 않는다" in t
    # 1단계(수익성 검토)라도 기록만 넘기고 규칙은 지시문이 정한다. 제휴는 써 본 경험이 없으면 소개하지 말라고 적는다
    api.product_save({"type": "edu", "stage": 1, "ending": "affiliate", "affiliate": {"name": "무설탕 시럽", "link": "https://x", "paid": True}})
    t = planflow.product_text(R.load_settings())
    assert "1. 수익성 검토" in t and "제휴 상품" in t and "소개하지 말 것" in t and "광고 포함" in t


def test_product_save_validates(env):
    api, _, _ = env
    r = api.product_save({"type": "nope", "stage": 9, "ending": "x", "name": "a" * 300})
    p = r["product"]
    assert p["type"] == "" and p["stage"] == 0 and p["ending"] == "subscribe" and len(p["name"]) == 80
    r = api.product_save({"type": "service", "stage": "3", "affiliate": {"code": "SAVE10"}})
    assert r["product"]["stage"] == 3 and r["product"]["affiliate"]["code"] == "SAVE10" and r["product"]["affiliate"]["paid"] is True
    g = api.product_get()
    assert g["stages"]["3"] == "고객 검증" and "service" in g["types"]


def test_role_coach_gets_product_stage(env, monkeypatch):
    _, srv, _ = env
    from planner import rolecheck
    monkeypatch.setattr(rolecheck, "run", lambda *a, **k: {"roles": []}, raising=False)
    s = R.load_settings()
    member_src = mcp_server.Server.t_check_role_models.__code__.co_consts
    assert any(isinstance(c, str) and "현재 단계 다음부터" in c for c in member_src)
    assert planflow.has_product(planflow.load_product(s))


def test_reset_keeps_numbering_and_blocks_stale_check(tmp_path):
    """261204: 아이디어 다시 쓰기 → 아이디어 단계로, 번호는 이어 가고 옛 확인 결과는 화면에 안 올라간다."""
    from planner import planflow as PF
    f = tmp_path
    PF.submit(f, "첫 번째 아이디어를 길게 적어요", "idea")
    PF.submit(f, "두 번째 아이디어를 길게 적어요", "idea")  # n=2, 확인 없음 = check_wait에 갇힌 상태
    n = PF.reset(f, f / "이전 기획안", "x")
    assert n == 2 and PF.state(f)["idea"] is None and PF.state(f)["check"] is None
    assert (f / "이전 기획안" / "아이디어_x.json").exists()
    assert PF.wait(f, 1, timeout=0.01) == {}  # 표시만 남은 건 새 아이디어로 치지 않는다
    c = PF.save_check(f, {"verdict": "ok", "summary": "옛 확인", "flow": [{"text": "a"}]}, 2)  # Claude가 뒤늦게 옛 아이디어 확인을 저장
    assert c.get("stale") and PF.state(f)["check"] is None
    d = PF.submit(f, "새로 쓴 아이디어를 길게 적어요", "idea")
    assert d["n"] == 3 and PF.wait(f, 2, timeout=0.01)["n"] == 3  # 옛 after(2)로 기다리던 Claude도 받는다
    PF.save_check(f, {"verdict": "ok", "summary": "새 확인", "flow": [{"text": "a"}]}, 3)
    assert PF.state(f)["check"]["for_n"] == 3


def test_reset_on_empty_folder(tmp_path):
    from planner import planflow as PF
    assert PF.reset(tmp_path, tmp_path / "a", "x") == 0 and PF.state(tmp_path)["idea"] is None


def _api(tmp_path, activity):
    import desktop
    a = desktop.Api.__new__(desktop.Api)
    a._plan_dir = lambda v: tmp_path
    a._claude_activity = lambda: activity
    a.sent = []
    a.send_to_claude = lambda t: (a.sent.append(t), {"copied": True, "opened": True, "sent": True})[1]
    return a


def test_submit_wakes_claude_only_when_not_waiting(tmp_path):
    """261204: Claude가 기다리기를 멈췄으면 콘봇이 바로 깨우고, 기다리는 중이면 보내지 않는다(두 번 확인 막기)."""
    v = {"url": "https://y/v"}
    a = _api(tmp_path, {"busy": True, "idle": None, "tool": "wait_member"})
    r = a.flow_submit(v, "첫 아이디어 열 글자 넘게", "idea")
    assert r["ok"] and not r["woke"] and not a.sent
    a = _api(tmp_path, {"busy": False, "idle": 5, "tool": "wait_member"})  # 막 한 번 기다리고 곧 다시 기다림
    assert not a.flow_submit(v, "두번째 아이디어 열 글자", "idea")["woke"]
    a = _api(tmp_path, {"busy": False, "idle": 700, "tool": "wait_member"})  # 10분 넘게 기다리다 멈춤
    r = a.flow_submit(v, "세번째 아이디어 열 글자", "idea")
    assert r["woke"] and r["sent"] and "after 2" in a.sent[0] and "https://y/v" in a.sent[0]


def test_nudge_points_to_unreceived_idea_and_got_marks(tmp_path):
    from planner import planflow as PF
    v = {"url": "https://y/v"}
    a = _api(tmp_path, {"busy": False, "idle": 900})
    PF.submit(tmp_path, "아이디어 열 글자 넘게 적음", "idea")
    a.flow_nudge(v)
    assert "after 0" in a.sent[-1]  # 아직 안 받아 감 → 어디서부터 받을지 알려 줌
    PF.mark_got(tmp_path, 1, "idea")
    assert PF.state(tmp_path)["got"]["n"] == 1
    a.flow_nudge(v)
    assert "이미 저장한 건 다시 하지 말고" in a.sent[-1]  # 받아 간 뒤 → 이어서(겹치지 않게)


def test_restart_goes_back_to_first_step(tmp_path):
    """261205: 다시 기획은 원본 보기(1단계)부터. 잘된 이유까지 보관하고, Claude에게는 아직 보내지 않는다."""
    from planner import planflow as PF
    (tmp_path / "잘된이유.json").write_text('{"headline": "h"}', encoding="utf-8")
    PF.submit(tmp_path, "아이디어 열 글자 넘게 적음", "idea")
    PF.mark_got(tmp_path, 1, "idea")
    (tmp_path / "기획안.md").write_text("# 옛", encoding="utf-8")
    a = _api(tmp_path, {"busy": False, "idle": 900})
    r = a.flow_restart({"url": "https://y/v"})
    st = PF.state(tmp_path)
    assert r["ok"] and not a.sent and st["why"] is None and st["idea"] is None and st["got"] is None and not st["plan"]
    names = {x.name.split("_")[0] for x in (tmp_path / "이전 기획안").iterdir()}
    assert {"기획안", "잘된이유", "아이디어", "받음"} <= names
    assert PF.submit(tmp_path, "새 아이디어 열 글자 넘게", "idea")["n"] == 2  # 번호는 이어 감


def test_plan_instructions_carry_series_frame_card(tmp_path):
    """261207: '기획안 만들기' 지시문에도 시리즈의 대본 틀 카드가 들어간다(새 대화에서 써도 틀대로)."""
    from planner import engine as E
    s = {"series": [{"name": "해외 AI 시리즈", "frames": ["https://youtu.be/AAAAAAAAAAA"],
                     "frame_card": "구간1 공감 질문 → 구간2 근거 셋 → 마무리 한 줄 요약 (틀카드XYZ)", "frame_from": ["AAAAAAAAAAA"]}]}
    import planner.gate as G
    orig = G.text
    G.text = lambda k, s=None: f"[{k}]"
    try:
        t = E.plan_instructions(tmp_path, s, {"format": "해외 AI 시리즈"})
    finally:
        G.text = orig
    assert "틀카드XYZ" in t and "'해외 AI 시리즈' 시리즈의 말하는 방식" in t
    s["series"][0]["frames"] = ["https://youtu.be/BBBBBBBBBBB"]  # 틀 영상을 바꾸면 옛 카드 대신 다시 만들라는 안내
    G.text = lambda k, s=None: f"[{k}]"
    try:
        t = E.plan_instructions(tmp_path, s, {"format": "해외 AI 시리즈"})
    finally:
        G.text = orig
    assert "틀카드XYZ" not in t and "다시 만들어야" in t and "script_frame(series='해외 AI 시리즈')" in t
