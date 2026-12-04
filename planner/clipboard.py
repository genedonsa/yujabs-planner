"""클립보드(복사·붙여넣기). 복사한 뒤 실제로 다시 읽어 보고, 똑같을 때만 '복사됐다'고 답한다.

맥: Finder에서 연 앱은 LANG(글자 설정)이 없어서 pbcopy가 한글을 깨뜨리거나 비울 수 있다
    → UTF-8을 직접 지정해 pbcopy, 안 되면 맥 기본 클립보드(NSPasteboard)를 직접 쓴다.
윈도우: clip.exe는 한글이 깨질 수 있다 → 윈도우 클립보드 API(CF_UNICODETEXT)를 직접 쓴다.
"""
from __future__ import annotations

import os
import subprocess
import sys

_ENV = {**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "LC_CTYPE": "UTF-8"}


def _same(a: str, b: str) -> bool:
    n = lambda s: (s or "").replace("\r\n", "\n").rstrip("\n")  # noqa: E731
    return n(a) == n(b)


# ---------- 맥 ----------
def _objc():
    import ctypes
    import ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    return objc, addr


def _ns_copy(text: str) -> bool:
    import ctypes
    objc, addr = _objc()
    vp = ctypes.c_void_p
    send = ctypes.CFUNCTYPE(vp, vp, vp)(addr)
    send_s = ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_char_p)(addr)
    send_2 = ctypes.CFUNCTYPE(ctypes.c_bool, vp, vp, vp, vp)(addr)
    sel = objc.sel_registerName
    pb = send(objc.objc_getClass(b"NSPasteboard"), sel(b"generalPasteboard"))
    send(pb, sel(b"clearContents"))
    s = send_s(objc.objc_getClass(b"NSString"), sel(b"stringWithUTF8String:"), text.encode("utf-8"))
    kind = send_s(objc.objc_getClass(b"NSString"), sel(b"stringWithUTF8String:"), b"public.utf8-plain-text")
    return bool(send_2(pb, sel(b"setString:forType:"), s, kind))


def _ns_read() -> str:
    import ctypes
    objc, addr = _objc()
    vp = ctypes.c_void_p
    send = ctypes.CFUNCTYPE(vp, vp, vp)(addr)
    send_s = ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_char_p)(addr)
    send_p = ctypes.CFUNCTYPE(vp, vp, vp, vp)(addr)
    utf8 = ctypes.CFUNCTYPE(ctypes.c_char_p, vp, vp)(addr)
    sel = objc.sel_registerName
    pb = send(objc.objc_getClass(b"NSPasteboard"), sel(b"generalPasteboard"))
    kind = send_s(objc.objc_getClass(b"NSString"), sel(b"stringWithUTF8String:"), b"public.utf8-plain-text")
    s = send_p(pb, sel(b"stringForType:"), kind)
    if not s:
        return ""
    raw = utf8(s, sel(b"UTF8String"))
    return raw.decode("utf-8") if raw else ""


def _mac_copy(text: str) -> bool:
    try:
        subprocess.run(["/usr/bin/pbcopy"], input=text.encode("utf-8"), env=_ENV, check=True, timeout=10)
        if _same(read(), text):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        _ns_copy(text)
        return _same(read(), text)
    except Exception:  # noqa: BLE001
        return False


def _mac_read() -> str:
    # pbpaste가 정상으로 끝났는데 비어 있으면 클립보드에 글이 없는 것(캡처 사진 등)이다. 그때 맥 클립보드를 직접(ctypes) 읽으면
    # 화면 스레드가 아닌 곳에서 AppKit을 불러 콘봇이 통째로 꺼질 수 있다(261204: 화면 캡처를 복사한 뒤 콘봇 창으로 돌아오면
    # '복사한 링크 확인'이 돌면서 튕김) → pbpaste 자체가 실패했을 때만 직접 읽는다.
    try:
        r = subprocess.run(["/usr/bin/pbpaste", "-Prefer", "txt"], capture_output=True, env=_ENV, timeout=10)
        if r.returncode == 0:
            return r.stdout.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        pass
    try:
        return _ns_read()
    except Exception:  # noqa: BLE001
        return ""


# ---------- 윈도우 ----------
def _win():
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    return ctypes, u, k


def _win_open(u) -> bool:
    import time
    for _ in range(20):  # 다른 프로그램이 잠깐 잡고 있으면 조금 기다린다
        if u.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def _win_copy(text: str) -> bool:
    try:
        ctypes, u, k = _win()
        data = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
        h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        if not _win_open(u):
            return False
        try:
            u.EmptyClipboard()
            u.SetClipboardData(13, h)  # CF_UNICODETEXT
        finally:
            u.CloseClipboard()
        return _same(read(), text)
    except Exception:  # noqa: BLE001
        return False


def _win_read() -> str:
    try:
        ctypes, u, k = _win()
        if not _win_open(u):
            return ""
        try:
            h = u.GetClipboardData(13)
            if not h:
                return ""
            p = k.GlobalLock(h)
            try:
                return ctypes.wstring_at(p)
            finally:
                k.GlobalUnlock(h)
        finally:
            u.CloseClipboard()
    except Exception:  # noqa: BLE001
        return ""


# ---------- 공통 ----------
def copy(text: str) -> bool:
    """복사하고, 다시 읽어서 똑같으면 True."""
    if sys.platform == "darwin":
        return _mac_copy(text)
    if os.name == "nt":
        return _win_copy(text)
    try:  # 리눅스(개발용)
        subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode("utf-8"), check=True, timeout=10)
        return _same(read(), text)
    except Exception:  # noqa: BLE001
        return False


def read() -> str:
    if sys.platform == "darwin":
        return _mac_read()
    if os.name == "nt":
        return _win_read()
    try:
        return subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, timeout=10).stdout.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""
