"""버튼 하나로 Claude에 보내기(261204): 허락이 없으면 복사로 물러서고 허락 안내."""
from types import SimpleNamespace

from planner import claude_send as CS


def test_sent_when_osascript_ok(monkeypatch):
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    r = CS.send("다시 시도해 줘", lambda t: True, lambda: True, run=lambda *a, **k: SimpleNamespace(returncode=0, stderr="", stdout=""))
    assert r["sent"] and r["copied"] and r["opened"] and not r["need_permission"] and r["reason"] is None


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


def test_reason_tells_automation_from_accessibility(monkeypatch):
    """261204: 허락했는데 계속 떴다 → 막힌 곳(자동화/손쉬운 사용)을 구분해서 맞는 곳을 안내한다."""
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    auto = "execution error: Not authorized to send Apple events to System Events. (-1743)"
    r = CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: SimpleNamespace(returncode=1, stderr=auto, stdout=""))
    assert r["need_permission"] and r["reason"] == "automation" and "1743" in r["detail"]
    acc = "System Events got an error: osascript is not allowed to send keystrokes. (1002)"
    r = CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: SimpleNamespace(returncode=1, stderr=acc, stdout=""))
    assert r["reason"] == "accessibility"
    assert CS.reason_of("something else", False) == "accessibility"  # 맥이 '허락 안 됨'이라고 하면 손쉬운 사용
    assert CS.reason_of("something else", None) is None
    assert CS.ax_trusted() is None or isinstance(CS.ax_trusted(), bool)
