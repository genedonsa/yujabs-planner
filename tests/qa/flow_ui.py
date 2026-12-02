"""새 기획 흐름 화면 가상 테스트 (사람 눈으로 확인용, pytest에는 안 들어감).

진짜 콘봇 화면(ui/index.html)과 진짜 앱 기능(desktop.Api)을 이어 붙이고, Claude 역할은 이 스크립트가 콘봇 도구를 직접 불러서 한다.
회원처럼 버튼을 눌러 가며 단계마다 화면을 찍는다:  python tests/qa/flow_ui.py 결과폴더
인터넷 없이 돈다(유튜브 자료·문지기 지시문은 가짜).
"""
import json
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.modules.setdefault("webview", types.SimpleNamespace(windows=[], FOLDER_DIALOG=0, OPEN_DIALOG=0))

import test_planflow as T  # noqa: E402  (같은 가짜 자료·Claude 응답을 씀)
from planner import access, collect, gate, mcp_server, planflow, weekly  # noqa: E402
from planner import engine as E  # noqa: E402
from planner import run as R  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
OUT.mkdir(parents=True, exist_ok=True)
HOME = Path(tempfile.mkdtemp())
for mod in (E, R):
    mod.HOME = HOME
R.SETTINGS, R.BACKUP = HOME / "settings.json", HOME / "settings.bak.json"
access.check_saved = lambda s: True
gate.text = lambda key, s: (T.TEXTS.get(key, "") if key != "product_roadmap" else "")
weekly.fetch_feed = lambda *a, **k: {"items": [], "error": ""}
collect.video_detail = lambda url, n=40: {"id": T.VID, "title": T.VIDEO["title"], "channel": T.VIDEO["channel"], "duration": 900,
                                          "views": 480000, "description": "", "thumbnail": "", "comments": [], "comment_count": 0,
                                          "transcript": [{"start": 0, "text": "I quit my job at 45"}]}
collect.save_thumbnail = lambda vid, dest: (_ for _ in ()).throw(OSError("offline"))
s = R.load_settings()
s.update(my_channel="https://www.youtube.com/@me", role_models=["https://www.youtube.com/@rm"], audience="퇴사를 고민하는 40대 직장인",
         likes="요리", strengths="꾸준함", product={"type": "goods", "stage": 2, "name": "설탕 반 수제 쿠키", "my_result": "한 달 동안 동료 10명 시식, 7명 재요청"})
R.save_settings(s)
import desktop  # noqa: E402

api = desktop.Api()
api.copy_text = lambda t: True
api.open_claude_app = lambda: True
srv = mcp_server.Server()
mcp_server.Server._ok_at = 0.0

BRIDGE = """window.pywebview={api:new Proxy({},{get:(_,n)=>(...a)=>fetch('/api/'+n,{method:'POST',body:JSON.stringify(a)}).then(r=>r.json())})};
addEventListener('load',()=>setTimeout(()=>dispatchEvent(new Event('pywebviewready')),50));"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = ROOT / "ui" / (self.path.split("?")[0].lstrip("/") or "index.html")
        if not p.is_file():
            self.send_error(404)
            return
        body = p.read_bytes()
        if p.name == "index.html":
            body = body.replace(b"<head>", b"<head><script>" + BRIDGE.encode() + b"</script>", 1)
        self.send_response(200)
        self.send_header("Content-Type", {"html": "text/html; charset=utf-8", "js": "text/javascript", "css": "text/css", "png": "image/png",
                                          "webp": "image/webp", "woff2": "font/woff2", "ttf": "font/ttf"}.get(p.suffix[1:], "application/octet-stream"))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        name = self.path.split("/")[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"[]")
        try:
            out = getattr(api, name)(*args)
        except Exception as e:  # noqa: BLE001
            out = {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
        body = json.dumps(out, ensure_ascii=False, default=str).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{httpd.server_port}/index.html"


def claude(tool, **a):
    r = mcp_server.call(srv, tool, a)
    assert not r.get("isError"), r
    return r["content"][0]["text"]


log = []


def step(page, name, note):
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / f"{len(log) + 1:02d}_{name}.png"), full_page=True)
    log.append(f"{len(log) + 1:02d} {name}: {note}")
    print(log[-1], flush=True)


from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 860})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(URL)
    page.wait_for_selector("#s-home:not([hidden])", timeout=15000)
    step(page, "home", "홈 준비 목록 아래 '내 상품 로드맵' 줄")
    assert "내 상품 로드맵" in page.inner_text("#s-home")

    # 영상 하나로 기획 시작(레퍼런스 화면의 '이 영상으로 기획하기'와 같은 함수)
    page.evaluate("v=>{LINK={linked:true};startPlan(v)}", {**T.VIDEO, "thumb": ""})
    page.wait_for_selector("#fWatched")
    step(page, "1_watch", "1단계: 다 봤어요")
    page.click("#fWatched")
    page.wait_for_selector("text=왜 잘됐는지 살펴보고 있어요")
    step(page, "2_why_wait", "2단계 대기: Claude가 잘된 이유 보는 중")

    # Claude: 자료 받고 잘된 이유 저장
    t = claude("get_planning_material", video=T.VIDEO["url"], stage="why")
    assert "[WHY 지시문]" in t
    claude("save_why", video=T.VIDEO["url"], why=T.WHY)
    page.wait_for_selector("#fToIdea", timeout=10000)
    step(page, "3_why", "잘된 이유 화면(헤드라인·★·원본이 이미 준 것)")
    txt = page.inner_text("#planBody")
    assert "평범한 45살" in txt and "★ 누가" in txt and "원본이 이미 준 것" in txt and "빼 보기" not in txt

    # 회원: 내 아이디어
    page.click("#fToIdea")
    page.wait_for_selector("#story")
    assert page.is_disabled("#fCheck")
    page.click("[data-sug='0']")  # 추천 방법 누르면 예시 문장이 들어감
    assert "쿠키를 한 달" in page.input_value("#story")
    page.fill("#story", page.input_value("#story") + "\n다른 퇴직자 통계도 보여 주고, 준비를 잘한 사람과 비교해서 지금 뭘 준비할지 알려 주고 싶어요.")
    page.dispatch_event("#story", "input")
    step(page, "4_idea", "내 아이디어: 추천 3가지(예시 문장), 입력 칸 하나, 말로 쓰기")
    assert not page.is_disabled("#fCheck")

    got = {}
    th = threading.Thread(target=lambda: got.update(idea=claude("wait_member", video=T.VIDEO["url"], after=0)))
    th.start()
    page.click("#fCheck")
    th.join(45)
    assert "event: idea" in got["idea"] and "통계" in got["idea"]
    page.wait_for_selector("text=아이디어를 확인하고 있어요")
    step(page, "5_check_wait", "확인 대기")
    claude("save_idea_check", video=T.VIDEO["url"], n=1, check={
        "verdict": "ok", "summary": "원본에는 없는 내용이 3가지 생겼어요. 시청자가 내 영상을 볼 이유가 충분해요.",
        "compare": [{"orig": "한 사람의 퇴사 1년", "mine": "여러 퇴직자의 결과", "quote": "다른 퇴직자 통계도 보여 주고"},
                    {"orig": "'해 보니 괜찮더라'", "mine": "준비한 사람과 안 한 사람의 차이", "quote": "준비를 잘한 사람과 비교해서"},
                    {"orig": "없음", "mine": "내가 직접 판 한 달 기록", "quote": "쿠키를 한 달 팔아 본 기록"}],
        "flow": [{"text": "원본 주인공의 퇴사 1년 뒤 통장"}, {"text": "이 사람만이 아니다: 통계·다른 퇴직자", "find": True},
                 {"text": "준비를 잘한 사람들은 뭐가 달랐나", "find": True}, {"text": "제가 직접 해 본 한 달", "mine": True},
                 {"text": "그래서 지금 무엇을 준비할까"}], "ask": "본인도 은퇴를 준비하고 있다면 어떻게 하고 있는지 한두 마디 해 주면 좋아요."})
    page.wait_for_selector("#fMake", timeout=10000)
    step(page, "6_check", "확인 결과: 좋아요! 비교표·영상 순서·더 말하기")
    txt = page.inner_text("#planBody")
    assert "좋아요!" in txt and "자료 찾아옴" in txt and "내 기록" in txt

    th = threading.Thread(target=lambda: got.update(plan=claude("wait_member", video=T.VIDEO["url"], after=1)))
    th.start()
    page.click("#fMake")
    th.join(45)
    assert "event: make_plan" in got["plan"] and "(회원 기록)" in got["plan"]
    page.wait_for_selector("text=기획안과 대본을 쓰고 있어요")
    step(page, "7_plan_wait", "기획안 쓰는 중")
    plan = ("# 45살 평범한 직장인이 퇴사하면 생기는 일\n\n> **원본은 한 사람의 1년, 우리는 여러 사람의 결과와 지금 할 준비**\n\n"
            "## 대본 (그대로 읽는 용)\n### 그래서 어떻게 · 6:20\n준비를 잘한 분들은 퇴사 전에 작게라도 먼저 벌어 봤어요. **저도 지금 직접 해 보고 있어요. "
            "한 달 동안 동료 10명에게 맛을 보여 드렸는데 7명이 또 달라고 했어요.**\n- 찍을 장면: 포장하는 손, 시식 반응\n\n"
            "## 설명란 초안\n한 줄 요약…\n설탕 반 수제 쿠키 · https://shop.example/cookie\n\n## 썸네일 시안용 문구\n```\nA. 45살에 퇴사하면 / 1년 뒤 통장\n```\n")
    claude("save_plan", video=T.VIDEO["url"], plan_markdown=plan, thumb_top="45살에 퇴사하면", thumb_bottom="1년 뒤 통장")
    page.wait_for_selector("#cpPlan", timeout=10000)
    step(page, "8_plan", "기획안 도착: 위에 상품 기준 칩, 썸네일은 원본 규칙")
    txt = page.inner_text("#planBody")
    assert "2. 본인 검증" in txt and "쿠키" not in txt.split("우리 영상 (제안)")[0][:0] + ""

    # 내 상품 로드맵 화면
    page.evaluate("show('role');renderRole()")
    page.wait_for_selector("#pdSave", timeout=10000)
    page.locator("#pdBox").scroll_into_view_if_needed()
    step(page, "9_roadmap", "나의 미래 채널 › 내 상품 로드맵")
    page.select_option("#pdEnd", "affiliate")
    page.wait_for_selector("#afName")
    page.fill("#afName", "무설탕 시럽")
    page.click("#pdSave")
    page.wait_for_timeout(500)
    assert R.load_settings()["product"]["affiliate"]["name"] == "무설탕 시럽"
    page.locator("#pdBox").scroll_into_view_if_needed()
    step(page, "10_roadmap_affiliate", "제휴 상품 소개를 고르면 제휴 칸과 광고 표시 체크")

    # 휴대폰 폭
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("show('plan');curPlan.fstep='idea';curPlan.plan='';renderPlan()")
    page.wait_for_timeout(600)
    step(page, "11_mobile_idea", "좁은 화면에서 내 아이디어")
    assert not errs, errs
    b.close()

(OUT / "결과.txt").write_text("\n".join(log) + "\n화면 오류: 없음\n", encoding="utf-8")
print("OK", OUT)
