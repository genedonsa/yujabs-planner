"""Claude 앱 도구(콘봇 MCP) 전수 점검: 22개 도구를 Claude가 부르는 순서대로 하나씩 불러 결과를 표로 남긴다.
유튜브·회원 확인 서버·받아쓰기만 가짜(fakes.py), 나머지는 실제 콘봇 코드.
python tests/qa/mcp_full.py OUT_DIR"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HOMEDIR = Path(tempfile.mkdtemp(prefix="mcpqa-"))
os.environ["HOME"] = str(HOMEDIR)  # find_folders가 찾는 집 폴더
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fakes  # noqa: E402

DATA = HOMEDIR / "유잡스 기획"
DATA.mkdir()
fakes.install(DATA)
from planner import mcp_server as M, video as V, run as RUN  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "mcp_out")
OUT.mkdir(parents=True, exist_ok=True)


def fake_make(folder, style, log=print, step=lambda k: None):
    out = Path(folder) / "콘봇_완성"
    (out / "작업").mkdir(parents=True, exist_ok=True)
    items = [{"s": 1.0, "e": 3.0, "t": "안녕하세요 콘봇입니다"}, {"s": 3.0, "e": 6.0, "t": "오늘은 수익하 이야기"},
             {"s": 6.0, "e": 9.0, "t": "음 그러니까"}, {"s": 70.0, "e": 74.0, "t": "첫 번째 방법"}]
    (out / "작업" / "edit.json").write_text(json.dumps({"items": items, "style": style, "total": 95.0,
                                                       "intervals": [[0, 10], [60, 80]]}, ensure_ascii=False), encoding="utf-8")
    (out / "최종.mp4").write_bytes(b"x")
    time.sleep(0.5)
    return {"folder": str(out), "before": 95.0, "after": 30.0, "lines": len(items)}


def fake_rerender(out_folder, edited, log=print):
    f = Path(out_folder) / "작업" / "edit.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    d["items"] = [{k: v for k, v in x.items() if k != "keep"} for x in edited if x.get("keep", True)]
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return {"folder": out_folder, "before": 95.0, "after": 28.0, "lines": len(d["items"])}


V.make, V.rerender = fake_make, fake_rerender
RES = []
srv = M.Server()


def tool(name, args=None):
    r = M.call(srv, name, args or {})
    t = r["content"][0]["text"]
    try:
        body = json.loads(t)
    except ValueError:
        body = t
    return (not r.get("isError")), body


def rec(item, action, expect, ok, got=""):
    RES.append({"screen": "Claude 앱 도구", "item": item, "action": action, "expect": expect, "ok": bool(ok), "got": str(got)[:160]})


def wait(name, key="running", ms=30):
    t = time.time()
    while time.time() - t < ms:
        ok, b = tool(name)
        if isinstance(b, dict) and not b.get(key):
            return b
        time.sleep(0.4)
    return b


# 1) 회원 확인 전
ok, b = tool("cornbot_status")
rec("cornbot_status", "회원 코드 없이", "상태와 함께 '회원 확인 안 됨'", ok and isinstance(b, dict) and not b.get("member_ok"), b if not isinstance(b, dict) else b.get("member_ok"))
ok, b = tool("list_references")
rec("회원 전용 도구", "회원 코드 없이 list_references", "막히고 '콘봇 창에 코드를 넣어 달라'는 안내(대화창으로 코드 받지 않기)", not ok and "회원 코드" in str(b) and "대화창에 코드를 받지" in str(b), b)
ok, b = tool("open_cornbot_window")
rec("open_cornbot_window", "설치본이 아닌 곳에서", "창을 못 열면 회원이 직접 여는 방법 안내(열었다고 거짓말하지 않음)", not ok and "열" in str(b), b)

# 2) 코드 저장(회원이 콘봇 창에 넣은 것과 같음)
RUN.save_settings({**RUN.load_settings(), "member_code": "YJ-TEST-0001"})
ok, b = tool("cornbot_status")
rec("cornbot_status", "회원 코드 확인 뒤", "버전·회원 확인됨·사용 안내", ok and b.get("member_ok") and b.get("version") and b.get("how_to_use"), {k: b.get(k) for k in ("version", "member_ok")})

# 3) 프로필·롤모델
ok, b = tool("update_profile", {"role_models": ["https://www.youtube.com/@role"], "likes": "사람 이야기", "strengths": "회계 10년", "hours": "주 10시간", "audience": "30대 직장인"})
s = RUN.load_settings()
rec("update_profile", "롤모델·좋아하는 일·잘하는 일·시간", "콘봇 설정에 저장", ok and s.get("likes") == "사람 이야기" and s.get("role_models") == ["https://www.youtube.com/@role"], b)
ok, b = tool("update_profile", {"my_channel": "https://naver.com/x"})
rec("update_profile", "유튜브가 아닌 내 채널 주소", "거절하고 이유를 알려 줌", not ok or "유튜브" in str(b), b)
ok, b = tool("check_role_models")
b = b if isinstance(b, dict) else {}
roles = b.get("roles") or (b.get("result") or {}).get("roles") or []
if not roles:
    for _ in range(60):
        time.sleep(0.5)
        ok, b = tool("check_role_models")
        roles = (b.get("roles") or (b.get("result") or {}).get("roles") or []) if isinstance(b, dict) else []
        if roles:
            break
rec("check_role_models", "부른다(끝날 때까지 다시 부름)", "롤모델 구독자·운영 기간·업로드 속도·수익 구조·잘된 영상 + 미래 채널 그리는 법", bool(roles) and roles[0].get("name") == "큰롤모델" and "per_week" in roles[0] and b.get("how_to_use"), [r.get("name") for r in roles])
ok, b = tool("save_future_me", {"report": {"role": "큰롤모델", "calling": "숫자에 막힌 직장인을 돕는 사람", "me_channel": {"name": "엑셀 언니"}, "day": ["06:30 메모"]}})
rec("save_future_me", "미래 채널 결과를 저장", "콘봇 롤모델 화면에 뜨도록 저장", ok and (DATA / "future_me.json").exists(), b)
ok, b = tool("save_future_me", {"report": {}})
rec("save_future_me", "빈 결과", "저장하지 않고 이유를 알려 줌", not ok, b)

# 4) 시리즈
ok, b = tool("list_series")
rec("list_series", "부른다", "시리즈 목록 + 고를 수 있는 기간(1주·1달·3달) + 통일 기준", ok and b.get("periods") and "3배" in str(b.get("rule")), {k: b.get(k) for k in ("periods", "rule")})
ok, b = tool("save_series", {"series": [{"name": "해외 사례", "desc": "해외 성공 사례", "examples": ["https://youtu.be/EXAMPLEVID1"], "days": 7}]})
ok2, b2 = tool("list_series")
ser = (b2.get("series") or [{}])[0] if isinstance(b2, dict) else {}
rec("save_series", "시리즈 1개(기간 1주)", "저장되고 기간이 그대로", ok and ser.get("name") == "해외 사례" and (ser.get("days") == 7 or "1주" in str(ser.get("period"))), ser)
ok, b = tool("save_series", {"series": [{"name": "급상승 영상"}]})
rec("save_series", "이름이 '급상승 영상'", "거절", not ok or "쓸 수 없" in str(b), b)
tool("save_series", {"series": [{"name": "해외 사례", "desc": "해외 성공 사례", "examples": ["https://youtu.be/EXAMPLEVID1"], "days": 90}]})

# 5) 분석
ok, b = tool("start_analysis")
rec("start_analysis", "내 채널 없이", "내 채널이 필요하다는 안내", not ok or "채널" in str(b), b)
tool("update_profile", {"my_channel": "https://www.youtube.com/@me"})
ok, b = tool("start_analysis")
rec("start_analysis", "내 채널을 넣고", "분석 시작", ok, b)
ok, b2 = tool("start_analysis")
rec("start_analysis", "도는 중에 또 부름", "이미 도는 중이라고 알려 줌(두 번 돌지 않음)", "이미" in str(b2) or "진행" in str(b2) or "중" in str(b2), b2)
st = wait("analysis_status")
rec("analysis_status", "끝날 때까지", "끝났다는 결과와 레퍼런스 수", isinstance(st, dict) and not st.get("running") and not st.get("error"), st)
ok, b = tool("list_references")
refs = b.get("references") or b.get("refs") or [] if isinstance(b, dict) else []
rec("list_references", "전체", "급상승 영상 + 내 시리즈 영상, 각각 평소의 몇 배인지", ok and len(refs) >= 2, f"{len(refs)}편")
ok, b = tool("list_references", {"format": "해외 사례", "limit": 1})
r1 = b.get("references") or b.get("refs") or [] if isinstance(b, dict) else []
rec("list_references", "시리즈 '해외 사례'만, 1편", "그 시리즈 1편만", ok and len(r1) == 1 and r1[0].get("format") == "해외 사례", r1[:1])
ok, b = tool("list_benchmark_channels")
rec("list_benchmark_channels", "부른다", "분석에 쓴 소재 채널 목록", ok, str(b)[:100])
ok, b = tool("change_keywords", {"add": ["유튜브 수익화"], "remove": []})
rec("change_keywords", "검색어 추가", "추가했다고 알려 줌", ok and "유튜브 수익화" in str(b), b)
ok, b = tool("add_benchmark_channel", {"url": "https://www.youtube.com/channel/UCsrc"})
rec("add_benchmark_channel", "소재 채널 주소", "구독 리스트에 넣음", ok, b)
ok, b = tool("add_benchmark_channel", {"url": "https://naver.com"})
rec("add_benchmark_channel", "유튜브가 아닌 주소", "거절하고 이유를 알려 줌", not ok or "유튜브" in str(b) or "못" in str(b), b)

# 6) 주간 급상승 + 기획
ok, b = tool("list_weekly_videos")
wk = (b.get("videos") or b.get("items") or []) if isinstance(b, dict) else []
rec("list_weekly_videos", "부른다", "대표가 고른 이번 주 급상승 영상 + 분석 글", ok and len(wk) >= 1 and "왜 터졌나" in json.dumps(b, ensure_ascii=False), f"{len(wk)}편")
code = (wk[0].get("code") or wk[0].get("id")) if wk else "W1"
ok, b = tool("get_planning_material", {"video": code, "my_story": "나도 처음 6개월은 0원이었다"})
txt = json.dumps(b, ensure_ascii=False)
rec("get_planning_material", f"영상 '{code}' + 내 이야기", "원본 자막·댓글·내 경험·내 이야기·기획 지시문(회원 표시 포함)", ok and "6개월은 0원" in txt and "기획안 요청문" in txt, f"{len(txt)}자")
rec("get_planning_material", "대본 틀 카드가 아직 없을 때", "기획 전에 script_frame으로 틀부터 만들라고 안내", ok and "script_frame(series=" in txt, "")
ok, b = tool("script_frame", {"series": "해외 사례"})
rec("script_frame", "틀 영상을 안 넣은 시리즈", "내 채널 인기 영상 자막 + 틀 카드 쓰는 법을 준다", ok and "내 채널 조회수 상위" in str(b) and "틀 카드" in str(b), str(b)[:120])
ok, b = tool("script_frame", {"series": "해외 사례", "card": "## 대본 틀 — 해외 사례\n### 구간 순서\n1. 훅 — 결과 먼저"})
rec("script_frame", "카드를 넣어 저장", "시리즈에 저장됨", ok and b.get("saved") == "해외 사례", b)
ok, b = tool("get_planning_material", {"video": code, "my_story": "나도 처음 6개월은 0원이었다"})
txt = json.dumps(b, ensure_ascii=False)
rec("get_planning_material", "틀 카드를 만든 뒤", "기획 자료에 그 시리즈의 틀 카드가 같이 온다(시리즈 영상일 때) 또는 기본 틀 안내", ok and ("결과 먼저" in txt or "기본 틀" in txt), "")
ok, b = tool("script_frame", {"series": "없는 시리즈", "card": "x"})
rec("script_frame", "없는 시리즈에 저장", "못 찾았다고 알려 줌", not ok, b)
ok, b = tool("get_planning_material", {"video": "없는영상"})
rec("get_planning_material", "없는 영상 이름", "못 찾았다고 알려 줌", not ok, b)
ok, b = tool("save_plan", {"video": code, "plan_markdown": "# 기획안\n\n## 대본\n저도 처음 6개월은 0원이었어요." + "." * 60})
rec("save_plan", "기획안 저장", "콘봇 '내 기획안'에 저장(파일로 남음)", ok and any(DATA.rglob("기획안*.md")), b)
ok, b = tool("list_plans")
rec("list_plans", "목록", "저장한 기획안 1개(날짜·원본 영상·기획안 있음)", ok and len(b.get("plans", [])) == 1 and b["plans"][0].get("has_plan"), str(b)[:120])
ok, b = tool("list_plans", {"read": 1})
rec("list_plans", "1번 읽기", "기획안 본문", ok and "6개월은 0원" in json.dumps(b, ensure_ascii=False), str(b)[:80])

# 7) 영상
shoot = HOMEDIR / "Desktop" / "1201 촬영"
shoot.mkdir(parents=True)
(shoot / "01.mp4").write_bytes(b"x")
ok, b = tool("find_folders", {"name": "촬영"})
found = (b.get("found") or []) if isinstance(b, dict) else []
rec("find_folders", "'촬영'", "바탕화면의 촬영 폴더와 영상 수", ok and found and found[0]["videos"] == 1, found)
ok, b = tool("find_folders", {"name": "없는폴더이름"})
rec("find_folders", "없는 이름", "못 찾았다며 회원에게 물어보라는 안내", ok and "못 찾" in str(b), b)
ok, b = tool("get_video_lines", {"folder": str(shoot)})
rec("get_video_lines", "만들기 전", "먼저 make_video로 만들라는 안내", not ok and "make_video" in str(b), b)
ok, b = tool("make_video", {"folder": str(shoot)})
rec("make_video", "촬영 폴더", "편집 시작", ok and "시작" in str(b), b)
ok, b2 = tool("make_video", {"folder": str(shoot)})
rec("make_video", "만드는 중에 또 부름", "이미 만드는 중이라고 알려 줌", "이미" in str(b2), b2)
vs = wait("video_status")
rec("video_status", "끝날 때까지", "완성 폴더·줄인 길이·자막 줄 수 + 다음 할 일", isinstance(vs, dict) and vs.get("done") and vs.get("lines") == 4, vs)
ok, b = tool("get_video_lines", {"folder": str(shoot)})
lines = b.get("lines") if isinstance(b, dict) else []
rec("get_video_lines", "만든 뒤", "자막 줄 번호·시간·글", ok and len(lines) == 4 and lines[1]["text"] == "오늘은 수익하 이야기", [l["text"] for l in lines or []])
ok, b = tool("edit_video", {"folder": str(shoot), "drop": [3], "fix": {"2": "오늘은 수익화 이야기"}, "emphasis": {"1": "핵심"}, "chapters": {"4": "첫 번째 방법"}, })
vs = wait("video_status")
ok2, b2 = tool("get_video_lines", {"folder": str(shoot)})
L = b2.get("lines") if isinstance(b2, dict) else []
rec("edit_video", "3번 빼기·2번 오타·1번 강조·4번 챕터", "고친 대로 다시 만들고 설명란용 챕터 시간까지", ok and vs.get("done") and len(L) == 3 and L[1]["text"] == "오늘은 수익화 이야기" and L[0].get("emphasis") == "핵심" and vs.get("chapters_at"), {"lines": [l["text"] for l in L], "chapters_at": vs.get("chapters_at")})
ok, b = tool("edit_video", {"folder": str(shoot), "fix": {"99": "없는 줄"}})
vs = wait("video_status")
rec("edit_video", "없는 줄 번호", "건너뛰고 어떤 번호가 없었는지 알려 줌", "99" in str(vs.get("missing")), vs.get("missing"))
ok, b = tool("make_video", {"folder": str(HOMEDIR / "없는폴더")})
rec("make_video", "없는 폴더", "폴더를 못 찾았다는 안내", not ok, b)
ok, b = tool("no_such_tool")
rec("없는 도구", "Claude가 잘못 부름", "없는 도구라고 알려 줌(멈추지 않음)", not ok and "없어요" in str(b), b)

(OUT / "mcp_results.json").write_text(json.dumps(RES, ensure_ascii=False, indent=1), encoding="utf-8")
for x in RES:
    print(("OK  " if x["ok"] else "FAIL") + f" {x['item']} — {x['action']} → {x['expect']}" + ("" if x["ok"] else f"  ⟵ {x['got']}"))
print(f"\n{len(RES)}개 중 실패 {sum(not x['ok'] for x in RES)}개")
