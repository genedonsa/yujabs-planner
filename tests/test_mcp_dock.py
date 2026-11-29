"""Claude 앱이 띄운 도구용 콘봇이 Dock에 '두 번째 콘봇'으로 보이는지 알아보는 부분."""
from planner import mcp_server as M

LISTING = '''
 3) "CornBot" ASN:0x0-0x2c02c:
    bundleID="CornBot"
    pid = 83903 type="Foreground" flavor=3 Version="0.0.0"
 4) "CornBot" ASN:0x0-0x2e02e:
    pid = 85426 type="Foreground" flavor=3
'''


def test_in_dock_matches_exact_pid():
    assert M._in_dock(83903, LISTING) and M._dock_type(83903, LISTING) == "Foreground"
    assert not M._in_dock(8390, LISTING) and not M._in_dock(839030, LISTING)


def test_leave_dock_only_hides_when_registered(monkeypatch):
    hid = []
    monkeypatch.setattr(M, "_hide_from_dock", lambda: hid.append(1))
    monkeypatch.setattr(M, "_DOCK_FIXED", False)
    monkeypatch.setattr(M, "_DOCK_SEEN", 0.0)
    monkeypatch.setattr(M, "_dock_log", lambda m: None)
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    monkeypatch.setattr(M, "_dock_type", lambda *a, **k: None)
    M._leave_dock()
    assert hid == []  # 깨끗한 프로세스는 AppKit을 건드리지 않는다
    monkeypatch.setattr(M, "_DOCK_SEEN", 0.0)
    seq = iter(["Foreground", "BackgroundOnly", "BackgroundOnly"])
    monkeypatch.setattr(M, "_dock_type", lambda *a, **k: next(seq))
    M._leave_dock()
    M._leave_dock()
    assert hid == [1] and M._DOCK_FIXED


def test_leave_dock_falls_back_to_transform(monkeypatch):
    """옛 버전에서 이어진 등록은 숨김 정책이 안 먹어서, TransformProcessType까지 해 본다."""
    tr = []
    monkeypatch.setattr(M, "_hide_from_dock", lambda: None)
    monkeypatch.setattr(M, "_transform_background", lambda: tr.append(1) or 0)
    monkeypatch.setattr(M, "_dock_log", lambda m: None)
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    monkeypatch.setattr(M, "_DOCK_FIXED", False)
    monkeypatch.setattr(M, "_DOCK_SEEN", 0.0)
    seq = iter(["Foreground", "Foreground", "BackgroundOnly", "BackgroundOnly"])
    monkeypatch.setattr(M, "_dock_type", lambda *a, **k: next(seq))
    M._leave_dock()
    assert tr == [1] and M._DOCK_FIXED
