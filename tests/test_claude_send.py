"""버튼 하나로 Claude에 보내기(261204): 허락이 없으면 복사로 물러서고 허락 안내."""
from types import SimpleNamespace

from planner import claude_send as CS


def test_sent_when_osascript_ok(monkeypatch):
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    r = CS.send("다시 시도해 줘", lambda t: True, lambda: True, run=lambda *a, **k: SimpleNamespace(returncode=0, stderr="", stdout=""))
    assert r == {"copied": True, "opened": True, "sent": True, "need_permission": False}


def test_permission_missing_falls_back_to_copy(monkeypatch):
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    err = "System Events got an error: osascript is not allowed to send keystrokes. (1002)"
    r = CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: SimpleNamespace(returncode=1, stderr=err, stdout=""))
    assert r["copied"] and not r["sent"] and r["need_permission"]


def test_never_pastes_when_copy_failed(monkeypatch):
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    called = []
    r = CS.send("x", lambda t: False, lambda: True, run=lambda *a, **k: called.append(1))
    assert not r["sent"] and not called  # 클립보드에 다른 글이 있을 수 있어 붙여 넣지 않는다
