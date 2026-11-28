"""화면 전수 점검(QA)용 서버: 실제 콘봇 화면(ui/) + 실제 Api, 유튜브·문지기만 가짜.
python tests/qa/qa_server.py PORT HOME_DIR"""
import json, sys
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fakes  # noqa: E402
from fakes import REPO, rolecheck  # noqa: E402

PORT, HOMEDIR = int(sys.argv[1]), Path(sys.argv[2])
fakes.install(HOMEDIR)
import desktop  # noqa: E402
from planner import video as V  # noqa: E402

# 화면 점검용 조절 손잡이: /api/__knob 로 바꾼다 (업데이트 있음/없음, 업데이트 실패, 고를 폴더)
KNOB = {"update": False, "update_fail": True, "folder": ""}
desktop.Api.check_update = lambda self: ({"available": True, "current": "0.2.156", "latest": "0.2.999", "notes": "- 테스트용 새 기능"}
                                         if KNOB["update"] else {"available": False, "current": "0.2.156", "latest": "0.2.156"})
API = desktop.Api()
LOG = []  # 화면이 부른 앱 기능 기록: [이름, 인자]


def logged(name, fn):
    def w(*a):
        LOG.append([name, list(a)])
        return fn(*a)
    return w


API.copy_text = logged("copy_text", lambda text: True)
API.open_url = logged("open_url", lambda url: None)
API.open_claude = logged("open_claude", lambda: None)
API.open_claude_app = logged("open_claude_app", lambda: True)
API.open_folder = logged("open_folder", lambda f: None)
API.pick_folder = logged("pick_folder", lambda: KNOB["folder"])
API.claude_link_status = lambda: {"linked": True}
API.claude_link = logged("claude_link", lambda: {"ok": True})
API.do_update = logged("do_update", lambda: {"ok": False, "error": "업데이트를 받지 못했어요. (테스트)"} if KNOB["update_fail"] else {"ok": True})


# 영상: 받아쓰기 모델 없이 화면 흐름만 (실제 편집은 깃허브 맥·윈도우 검문에서 진짜 모델로 점검)
def fake_make(folder, style, log=print, step=lambda k: None):
    import time
    for k in ("join", "stt", "cut", "render"):
        step(k); log(f"{k} 하는 중"); time.sleep(0.4)
    out = Path(folder) / "콘봇_완성"; out.mkdir(exist_ok=True)
    (out / "edit.json").write_text(json.dumps({"items": [{"s": 1.0, "e": 3.0, "t": "안녕하세요 콘봇입니다"}, {"s": 3.0, "e": 6.0, "t": "오늘은 수익화 이야기"}]}, ensure_ascii=False), encoding="utf-8")
    step("done")
    return {"folder": str(out), "before": 95.0, "after": 61.0, "lines": 2}


V.make = fake_make
V.load_edit = lambda folder: json.loads((Path(folder) / "edit.json").read_text(encoding="utf-8"))


def fake_rerender(folder, items, log=print):
    import time
    LOG.append(["video_rerender", [folder, items]]); time.sleep(0.5)
    kept = [x for x in items if x.get("keep", True) is not False]
    return {"folder": folder, "before": 95.0, "after": 50.0, "lines": len(kept)}


V.rerender = fake_rerender


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(REPO / "ui"), **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"[]")
        if name == "__future":  # Claude가 save_future_me를 부른 것처럼
            rolecheck.save_future(args[0], HOMEDIR)
            body = json.dumps({"ok": True, "res": True})
        elif name == "__knob":
            KNOB.update(args[0])
            body = json.dumps({"ok": True, "res": KNOB})
        elif name == "__log":
            body = json.dumps({"ok": True, "res": LOG}, ensure_ascii=False, default=str)
            if args and args[0] == "clear":
                LOG.clear()
        else:
            try:
                body = json.dumps({"ok": True, "res": getattr(API, name)(*args)}, ensure_ascii=False, default=str)
            except Exception as e:  # noqa: BLE001
                body = json.dumps({"ok": False, "err": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
