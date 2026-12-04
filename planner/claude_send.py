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
SETTINGS_URL_AUTOMATION = "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"

# 맥이 막은 이유 두 가지(261204 대표 점검: 허락했는데도 같은 안내가 계속 떴다)
#  - accessibility: 손쉬운 사용. 콘봇은 업데이트마다 서명이 바뀌어(애드혹 서명) 예전 허락이 새 버전에 안 먹는다 →
#    목록에서 CornBot을 지우고(−) 다시 허락해야 한다. 스위치는 켜져 보여도 실제로는 꺼진 것과 같다.
#  - automation: 자동화. 'CornBot이 System Events를 제어하려고 합니다' 창에서 '허용 안 함'을 한 번 누르면 계속 막힌다.
_AUTOMATION = ("-1743", "1743", "not authorized to send apple events", "Apple 이벤트를 보낼 권한")
_ACCESS = ("1002", "-1719", "1719", "25211", "not allowed", "assistive", "허용되지", "보조 접근", "손쉬운 사용")


def reason_of(err: str, trusted: bool | None) -> str | None:
    e = (err or "").lower()
    if any(k.lower() in e for k in _AUTOMATION):
        return "automation"
    if trusted is False or any(k.lower() in e for k in _ACCESS):
        return "accessibility"
    return None


def ax_trusted(prompt: bool = False) -> bool | None:
    """콘봇(이 프로세스)이 손쉬운 사용 허락을 받았는지. prompt=True면 맥이 허락 창을 띄우고 목록에 지금 버전의 콘봇을 넣는다.
    맥이 아니거나 확인할 수 없으면 None."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        if not prompt:
            ax.AXIsProcessTrusted.restype = ctypes.c_bool
            return bool(ax.AXIsProcessTrusted())
        cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        V = ctypes.c_void_p
        key = V.in_dll(ax, "kAXTrustedCheckOptionPrompt")
        yes = V.in_dll(cf, "kCFBooleanTrue")
        cf.CFDictionaryCreate.restype = V
        cf.CFDictionaryCreate.argtypes = [V, ctypes.POINTER(V), ctypes.POINTER(V), ctypes.c_long, V, V]
        keys, vals = (V * 1)(key.value), (V * 1)(yes.value)
        kcb = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
        vcb = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
        d = cf.CFDictionaryCreate(None, keys, vals, 1, kcb, vcb)
        ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        ax.AXIsProcessTrustedWithOptions.argtypes = [V]
        r = bool(ax.AXIsProcessTrustedWithOptions(d))
        cf.CFRelease.argtypes = [V]
        cf.CFRelease(d)
        return r
    except Exception:  # noqa: BLE001
        return None


def post_paste_enter() -> bool:
    """맥: 콘봇이 직접 ⌘V → Return 키를 누른다(CGEvent). System Events(자동화 허락)가 필요 없고 손쉬운 사용 허락만 있으면 된다.
    (261205 대표 점검: 손쉬운 사용을 켰는데도 System Events를 거치는 방법은 계속 막혔다)"""
    import ctypes
    import time
    V = ctypes.c_void_p
    q = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    q.CGEventCreateKeyboardEvent.restype = V
    q.CGEventCreateKeyboardEvent.argtypes = [V, ctypes.c_uint16, ctypes.c_bool]
    q.CGEventSetFlags.argtypes = [V, ctypes.c_uint64]
    q.CGEventPost.argtypes = [ctypes.c_uint32, V]
    cf.CFRelease.argtypes = [V]

    def key(code: int, flags: int = 0) -> None:
        for down in (True, False):
            e = q.CGEventCreateKeyboardEvent(None, code, down)
            if not e:
                raise OSError("키 이벤트를 만들지 못했어요")
            if flags:
                q.CGEventSetFlags(e, flags)
            q.CGEventPost(0, e)  # kCGHIDEventTap
            cf.CFRelease(e)
            time.sleep(0.04)

    key(9, 1 << 20)  # V + Command
    time.sleep(0.35)
    key(36)  # Return
    return True


def log_line(home, out: dict, how: str, extra: str = "") -> None:
    """보내기 결과를 남긴다(글 내용은 남기지 않음). '허락했는데 안 돼요'를 확인할 때 쓴다."""
    try:
        import time
        with open(os.path.join(str(home), "콘봇_오류.log"), "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} Claude 보내기 how={how} sent={out.get('sent')} copied={out.get('copied')} "
                     f"opened={out.get('opened')} reason={out.get('reason')} {extra}{out.get('detail', '')}\n")
    except OSError:
        pass


_prompted = {"ax": False}


def send(text: str, copy_fn, open_fn, run=subprocess.run, post_fn=post_paste_enter) -> dict:
    """copy_fn(text)->bool, open_fn()->bool. 돌려주는 값: {copied, opened, sent, need_permission}."""
    copied = bool(copy_fn(text))
    opened = bool(open_fn())
    out = {"copied": copied, "opened": opened, "sent": False, "need_permission": False, "reason": None, "detail": ""}
    if not copied:
        return out  # 클립보드에 없으면 붙여 넣을 게 없다(다른 글이 보내질 수 있어 위험)
    try:
        if sys.platform == "darwin":
            trusted = ax_trusted()
            out["trusted"] = trusted
            if trusted is False:
                # 손쉬운 사용 허락이 지금 버전 콘봇에 안 먹고 있다 → 키를 눌러도 아무 일도 안 일어난다. 맥 허락 창을 한 번 띄운다.
                out["reason"], out["need_permission"] = "accessibility", True
                out["detail"] = "AXIsProcessTrusted=False"
                if not _prompted["ax"]:
                    _prompted["ax"] = True
                    ax_trusted(prompt=True)
                return out
            if trusted is True and post_fn is not None:
                import time
                time.sleep(1.0)  # Claude 창이 앞으로 올 때까지
                out["sent"] = bool(post_fn())
                out["how"] = "cgevent"
                return out
            r = run(["/usr/bin/osascript", "-e", _MAC], capture_output=True, text=True, timeout=20)
            err = (r.stderr or "") + (r.stdout or "")
            if r.returncode == 0:
                out["sent"] = True
            else:
                out["detail"] = err.strip()[:300]
                out["reason"] = reason_of(err, ax_trusted())
                out["need_permission"] = out["reason"] is not None
        elif os.name == "nt":
            r = run(["powershell", "-NoProfile", "-Command", _WIN], capture_output=True, text=True, timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out["sent"] = r.returncode == 0
    except Exception as e:  # noqa: BLE001 — 자동 보내기가 안 돼도 복사는 돼 있다
        out["detail"] = f"{type(e).__name__}: {str(e)[:200]}"
        if "Timeout" in type(e).__name__:  # 맥 '제어 허락' 창이 떠서 기다리는 중일 수 있다
            out["reason"], out["need_permission"] = "automation", True
    return out
