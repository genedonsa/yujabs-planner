"""자동 업데이트. 새 버전이 GitHub 릴리스에 올라오면, 회원이 버튼 하나로 받아서 바꾸고 다시 연다.

- 앱이 직접 받으므로 브라우저 다운로드와 달리 맥 보안 경고(격리 표시)가 붙지 않는다.
- 설정·경험·지난 기록은 '문서'가 아니라 홈의 '유잡스 기획' 폴더에 있어서 그대로 남는다.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import net
from .version import VERSION

REPO = "genedonsa/cornbot-releases"  # 설치 파일만 올리는 공개 저장소 (코드 저장소는 비공개)
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DL = f"https://github.com/{REPO}/releases/latest/download/"


def _vt(v: str) -> tuple:
    return tuple(int(x) for x in v.lstrip("v").split(".") if x.isdigit())


def tester() -> bool:
    """대표 컴퓨터처럼 '유잡스 기획/.테스트판' 파일이 있으면, 회원에게 풀기 전 시험판(prerelease)까지 받는다."""
    return (Path.home() / "유잡스 기획" / ".테스트판").exists()


def _latest() -> dict:
    url = f"https://api.github.com/repos/{REPO}/releases?per_page=8" if tester() else API
    req = urllib.request.Request(url, headers={"User-Agent": "CornBot", "Accept": "application/vnd.github+json"})
    with net.urlopen(req, timeout=8) as r:
        data = json.loads(r.read().decode("utf-8"))
    if isinstance(data, list):
        data = max(data or [{}], key=lambda d: _vt(d.get("tag_name", "0")))
    return data


def check() -> dict:
    data = _latest()
    latest = data.get("tag_name", "")
    return {"current": VERSION, "latest": latest.lstrip("v"), "notes": data.get("body") or "",
            "available": bool(latest) and _vt(latest) > _vt(VERSION) and getattr(sys, "frozen", False)}


def _asset() -> str:
    if sys.platform == "darwin":
        return "CornBot-macOS.zip" if platform.machine() == "arm64" else "CornBot-macOS-Intel.zip"
    return "CornBot-windows.zip"


def apply() -> None:
    """새 버전을 받아 풀고, 이 앱이 꺼지면 바꿔 끼운 뒤 다시 여는 작은 스크립트를 띄운다."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("개발 모드에서는 업데이트하지 않아요.")
    tmp = Path(tempfile.mkdtemp(prefix="cornbot-upd-"))
    zpath = tmp / _asset()
    base = DL
    if tester():
        base = f"https://github.com/{REPO}/releases/download/{_latest().get('tag_name')}/"
    req = urllib.request.Request(base + _asset(), headers={"User-Agent": "CornBot"})
    with net.urlopen(req, timeout=300) as r, open(zpath, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    new = tmp / "new"
    pid = os.getpid()
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-x", "-k", str(zpath), str(new)], check=True)
        app = Path(sys.executable).resolve().parents[2]  # …/CornBot.app/Contents/MacOS/CornBot
        if "/AppTranslocation/" in str(app) or not os.access(app.parent, os.W_OK):
            # 내려받은 자리에서 바로 연 앱은 맥이 읽기 전용 임시 위치(AppTranslocation)에서 돌린다 — 바꿔 끼울 수 없어 같은 버전이 다시 뜬다
            raise RuntimeError("콘봇을 다운로드 폴더에서 바로 열어서 맥이 업데이트를 막고 있어요. 콘봇을 끄고, Finder에서 CornBot을 "
                               "'응용 프로그램' 폴더로 끌어다 놓은 뒤 거기서 다시 열고 업데이트를 눌러 주세요(한 번만 하면 돼요).")
        script = tmp / "swap.sh"
        script.write_text(f"""#!/bin/bash
while kill -0 {pid} 2>/dev/null; do sleep 0.5; done
rm -rf "{app}"
mv "{new}/CornBot.app" "{app}"
xattr -dr com.apple.quarantine "{app}" 2>/dev/null
# -n: Claude 앱이 띄운 도구용 콘봇이 돌고 있어도 새 창용 콘봇을 연다 (그냥 open은 그쪽만 깨워서 창이 안 떴음)
open -n "{app}" || nohup "{app}/Contents/MacOS/CornBot" >/dev/null 2>&1 &
""", encoding="utf-8")
        subprocess.Popen(["/bin/bash", str(script)], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(new)
        home = Path(sys.executable).resolve().parent
        exe = Path(sys.executable).resolve()
        script = tmp / "swap.bat"
        script.write_text(f"""@echo off
:wait
tasklist /FI "PID eq {pid}" | find "{pid}" >nul && (timeout /t 1 /nobreak >nul & goto wait)
rem stop CornBot --mcp started by the Claude app (it locks the files)
taskkill /F /IM "{exe.name}" >nul 2>&1
timeout /t 1 /nobreak >nul
robocopy "{new}" "{home}" /MIR /R:5 /W:2 /NFL /NDL /NJH /NJS >nul
start "" "{exe}"
""", encoding="mbcs")
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)
