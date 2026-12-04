"""버튼 하나로 Claude에 보내기(261204): 허락이 없으면 복사로 물러서고 허락 안내."""
from types import SimpleNamespace

import pytest

from planner import claude_send as CS


@pytest.fixture(autouse=True)
def _no_real_mac_permission(monkeypatch):
    """CI 맥에서는 진짜 '손쉬운 사용' 허락 상태(False)를 읽어 버리므로, 테스트마다 정한 값만 쓰게 한다."""
    monkeypatch.setattr(CS, "ax_trusted", lambda prompt=False: None)
    CS._prompted["ax"] = False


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


def test_mac_uses_own_keys_when_trusted_and_never_types_when_not(monkeypatch, tmp_path):
    """261205: 손쉬운 사용 허락이 있으면 콘봇이 직접 ⌘V·Return(자동화 허락 불필요), 허락이 안 먹으면 아무 키도 안 누르고 안내."""
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    monkeypatch.setattr(CS, "ax_trusted", lambda prompt=False: True)
    ran, posted = [], []
    r = CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: ran.append(1), post_fn=lambda: posted.append(1) or True)
    assert r["sent"] and r["how"] == "cgevent" and posted and not ran
    prompts = []
    monkeypatch.setattr(CS, "ax_trusted", lambda prompt=False: prompts.append(prompt) or False)
    CS._prompted["ax"] = False
    posted.clear()
    r = CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: ran.append(1), post_fn=lambda: posted.append(1) or True)
    assert not r["sent"] and r["need_permission"] and r["reason"] == "accessibility" and not posted and not ran
    assert True in prompts  # 맥 허락 창을 한 번 띄운다(지금 버전 콘봇을 목록에 넣음)
    prompts.clear()
    CS.send("x", lambda t: True, lambda: True, run=lambda *a, **k: ran.append(1), post_fn=lambda: True)
    assert True not in prompts  # 한 번 실행에 한 번만
    CS.log_line(tmp_path, r, "cgevent", "trusted=False ")
    assert "reason=accessibility" in (tmp_path / "콘봇_오류.log").read_text(encoding="utf-8")


def test_timeout_is_reported(monkeypatch):
    import subprocess
    monkeypatch.setattr(CS.sys, "platform", "darwin")
    monkeypatch.setattr(CS, "ax_trusted", lambda prompt=False: None)

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("osascript", 20)
    r = CS.send("x", lambda t: True, lambda: True, run=slow)
    assert not r["sent"] and r["reason"] == "automation" and "Timeout" in r["detail"]
