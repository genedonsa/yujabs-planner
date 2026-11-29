"""실사용 점검용 서버: 실제 콘봇 화면(ui/)과 실제 Api(실제 유튜브)를 브라우저로 연결한다.
암호 확인만 건너뛴다(암호 자체는 selftest에서 따로 점검). 앱에는 들어가지 않는 파일."""
import json, os, sys, types
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.modules["webview"] = types.SimpleNamespace(windows=[], OPEN_DIALOG=0)
from planner import access, net  # noqa: E402
net.use_system_certificates()
access.check = lambda pw, expected=None: True
access.check_saved = lambda s: True
# 회원 전용 자료(급상승 영상·지시문)는 문지기에서 받는다: 깃허브 비밀값 CORNBOT_CODE(점검용 회원 코드)
from planner import gate  # noqa: E402
if os.environ.get("CORNBOT_CODE"):
    gate.creds = lambda s: {"code": os.environ["CORNBOT_CODE"]}
import desktop  # noqa: E402
API = desktop.Api()
# 기획 자료(학원월드 분석·지시문 포함)는 회원 전용이라 공개되는 결과 폴더(e2e_out)에 절대 두지 않는다
COPY = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "cornbot_copied.md"
_real_copy = API.copy_text


def _copy(text):
    """진짜 클립보드로 복사(앱과 같은 코드) → 다시 읽은 글을 점검용 파일로. 결과(성공·글자 수)만 공개 기록에."""
    from planner import clipboard
    ok = _real_copy(text)
    got = clipboard.read()
    COPY.write_text(got, encoding="utf-8")
    with open("e2e_out/clipboard.txt", "a", encoding="utf-8") as f:
        f.write(f"{'ok' if ok and clipboard._same(got, text) else 'FAIL'} {len(text)}자 → 붙여넣기 {len(got)}자\n")
    return ok


API.copy_text = _copy
API.open_url = lambda url: True
API.open_claude = lambda: None
API.open_claude_app = lambda: True
API.open_folder = lambda f: True
import os  # noqa: E402
API.pick_folder = lambda: os.environ.get("CLIP_DIR", "")


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(REPO / "ui"), **k)
    def log_message(self, *a):
        pass
    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"[]")
        try:
            body = json.dumps({"ok": True, "res": getattr(API, name)(*args)}, ensure_ascii=False, default=str)
        except Exception as e:
            body = json.dumps({"ok": False, "err": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
        self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8"); self.end_headers()
        self.wfile.write(body.encode("utf-8"))

if __name__ == "__main__":
    Path("e2e_out").mkdir(exist_ok=True)
    from planner import engine as E, collect
    _orig = E.analyze
    def _logged(s, log, step):  # 분석 진행 기록을 파일로도 남긴다
        f = open("e2e_out/analyze.log", "a", encoding="utf-8")
        def l(m):
            log(m); f.write(m + "\n"); f.flush()
        try:
            return _orig(s, l, step)
        except Exception as e:
            l(f"분석 오류: {type(e).__name__}: {e}"); raise
    E.analyze = _logged
    with open("e2e_out/probe.txt", "w", encoding="utf-8") as f:  # 검색이 되는지 바로 확인
        for q in ["유튜브 수익화", "youtube growth"]:
            try:
                r = collect.search(q, 8)
                f.write(f"{q}: {len(r)}개\n" + "".join(f"  {v.channel_id} {v.channel_name} {v.duration} {v.is_short} {v.upload_date} {v.title[:40]}\n" for v in r))
            except Exception as e:
                f.write(f"{q}: 실패 {type(e).__name__}: {str(e)[:300]}\n")
    ThreadingHTTPServer(("127.0.0.1", 8765), H).serve_forever()
