"""Claude 앱 입력창에 말을 넣고 보내기까지(회원이 붙여 넣기·보내기를 따로 하지 않게).

대표 점검(261204): '계속'을 복사해 붙여 넣으라는 안내가 번거롭고 헷갈렸다 → 버튼 하나로 Claude에게 바로 보낸다.
- 맥: Claude 앱을 앞으로 → ⌘V → Return (System Events). 처음 한 번 '손쉬운 사용'에서 콘봇을 허락해야 한다.
  허락이 없으면 보내지 못하고 need_permission=True — 화면은 '복사했어요, 붙여 넣어 주세요'로 물러서고 허락 방법을 보여 준다.
- 윈도우: Claude 창을 앞으로(WScript.Shell AppActivate) → Ctrl+V → Enter.
보내기 전에 늘 클립보드에 넣어 두므로, 자동 보내기가 안 돼도 회원은 붙여 넣기만 하면 된다.
"""
from __future__ import annotations

import os
import subprocess
import sys

_MAC = """
delay 1.0
tell application "System Events"
  tell process "Claude" to set frontmost to true
  delay 0.2
  keystroke "v" using command down
  delay 0.35
  key code 36
end tell
"""

_WIN = (
    "$ws = New-Object -ComObject WScript.Shell; "
    "$ok = $ws.AppActivate('Claude'); "
    "if (-not $ok) { exit 3 }; "
    "Start-Sleep -Milliseconds 900; $ws.SendKeys('^v'); Start-Sleep -Milliseconds 350; $ws.SendKeys('~'); exit 0"
)

SETTINGS_URL_MAC = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"


def send(text: str, copy_fn, open_fn, run=subprocess.run) -> dict:
    """copy_fn(text)->bool, open_fn()->bool. 돌려주는 값: {copied, opened, sent, need_permission}."""
    copied = bool(copy_fn(text))
    opened = bool(open_fn())
    out = {"copied": copied, "opened": opened, "sent": False, "need_permission": False}
    if not copied:
        return out  # 클립보드에 없으면 붙여 넣을 게 없다(다른 글이 보내질 수 있어 위험)
    try:
        if sys.platform == "darwin":
            r = run(["/usr/bin/osascript", "-e", _MAC], capture_output=True, text=True, timeout=20)
            err = (r.stderr or "") + (r.stdout or "")
            if r.returncode == 0:
                out["sent"] = True
            elif any(k in err for k in ("1002", "1719", "1743", "25211", "not allowed", "허용되지", "보조 접근", "assistive")):
                out["need_permission"] = True
        elif os.name == "nt":
            r = run(["powershell", "-NoProfile", "-Command", _WIN], capture_output=True, text=True, timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out["sent"] = r.returncode == 0
    except Exception:  # noqa: BLE001 — 자동 보내기가 안 돼도 복사는 돼 있다
        pass
    return out
