"""복사·기획안 저장이 '됐다'고 말할 때 실제로 됐는지 (거짓 성공 금지)."""
import json

from planner import clipboard


def test_copy_reports_false_when_clipboard_stays_empty(monkeypatch):
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.setattr(clipboard.os, "name", "posix")
    monkeypatch.setattr(clipboard.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": b""})())
    assert clipboard.copy("한글 자료 4,000자") is False  # 복사 명령은 성공했지만 다시 읽으니 비어 있음


def test_copy_true_only_when_read_back_matches(monkeypatch):
    box = {}
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.setattr(clipboard.os, "name", "posix")

    def run(cmd, input=None, **k):
        if input is not None:
            box["t"] = input
        return type("R", (), {"stdout": box.get("t", b"")})()
    monkeypatch.setattr(clipboard.subprocess, "run", run)
    assert clipboard.copy("내 이야기: 처음 6개월은 0원\n") is True


def test_mac_falls_back_when_pbcopy_garbles(monkeypatch):
    """Finder에서 연 앱처럼 pbcopy가 한글을 깨뜨리면 NSPasteboard로 다시 복사한다."""
    monkeypatch.setattr(clipboard.sys, "platform", "darwin")
    box = {"t": ""}
    monkeypatch.setattr(clipboard.subprocess, "run", lambda *a, **k: box.__setitem__("t", "???") or type("R", (), {"stdout": b"???"})())
    monkeypatch.setattr(clipboard, "_mac_read", lambda: box["t"])
    monkeypatch.setattr(clipboard, "_ns_copy", lambda text: box.__setitem__("t", text) or True)
    assert clipboard.copy("한글") is True and box["t"] == "한글"


def test_same_ignores_line_endings():
    assert clipboard._same("a\r\nb\n", "a\nb")
    assert not clipboard._same("", "a")


def _api(tmp_path, monkeypatch):
    import desktop
    from planner import engine as E
    monkeypatch.setattr(E, "HOME", tmp_path)
    return desktop.Api()


def test_ask_claude_plan_copies_request_and_prepares_folder(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    got = {}
    monkeypatch.setattr(api, "copy_text", lambda t: got.setdefault("t", t) and True)
    monkeypatch.setattr(api, "open_claude_app", lambda: True)
    v = {"id": "abcdefghijk", "url": "https://youtu.be/abcdefghijk", "title": "원본"}
    r = api.ask_claude_plan(v, "처음 6개월은 0원")
    assert r["copied"] and r["opened"] and r["text"] == ""
    assert "https://youtu.be/abcdefghijk" in got["t"] and "처음 6개월은 0원" in got["t"]
    assert json.loads((tmp_path / "기획" / r["folder"].split("/")[-1] / "video.json").read_text(encoding="utf-8"))["id"] == v["id"]


def test_ask_claude_plan_gives_text_when_copy_fails(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "copy_text", lambda t: False)
    monkeypatch.setattr(api, "open_claude_app", lambda: False)
    r = api.ask_claude_plan({"id": "x1", "url": "https://youtu.be/x1", "title": "t"}, "이야기")
    assert not r["copied"] and not r["opened"] and "이야기" in r["text"]


def test_plan_saved_by_claude_is_found(tmp_path, monkeypatch):
    """Claude 앱(MCP save_plan)이 저장한 기획안을 콘봇 화면이 찾는다 — 같은 폴더 규칙."""
    api = _api(tmp_path, monkeypatch)
    from planner.mcp_server import Server
    v = {"id": "abcdefghijk", "url": "https://youtu.be/abcdefghijk", "title": "원본"}
    folder = api._plan_dir(v)
    assert api.plan_for(v["id"])["plan"] == ""
    s = Server()
    s._video = lambda key: v
    s.t_save_plan({"video": v["url"], "plan_markdown": "# 기획안\n대본"})
    r = api.plan_for(v["id"])
    assert r["plan"] == "# 기획안\n대본" and r["folder"] == str(folder) and r["mtime"] > 0


def test_save_plan_verifies_file(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    r = api.save_plan("", "# 기획안 " + "가" * 60, {"id": "zz", "url": "u", "title": "t"})
    assert r["ok"] and (tmp_path / "기획").exists()
    assert open(r["path"], encoding="utf-8").read().startswith("# 기획안")
    assert api.list_plans()[0]["plan"].startswith("# 기획안")
