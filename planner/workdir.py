"""영상 작업 폴더: 촬영본·자료를 '유잡스 기획/영상작업/<영상 이름>' 하나에 모은다.
맥은 바탕화면·문서·다운로드 폴더를 열 때 앱마다 허락을 묻고, 콘봇은 업데이트할 때마다 새 앱으로 보여
매번 다시 묻는다(대표 맥 실측: 업데이트마다 허용 창). 이 세 곳 밖이면 묻지 않는다."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path


def root(settings: dict | None = None) -> Path:
    from .engine import HOME
    r = str((settings or {}).get("work_root") or "").strip()
    p = Path(os.path.expanduser(r)) if r else HOME / "영상작업"
    p.mkdir(parents=True, exist_ok=True)
    return p


def protected(p: Path) -> bool:
    """맥이 따로 지키는 폴더(바탕화면·문서·다운로드) 안인지."""
    home = Path.home()
    p = Path(p).expanduser()
    for x in ("Desktop", "Documents", "Downloads"):
        try:
            p.resolve().relative_to((home / x).resolve())
            return sys.platform == "darwin"
        except (ValueError, OSError):
            continue
    return False


def new_folder(name: str = "", settings: dict | None = None) -> Path:
    base = root(settings)
    name = re.sub(r'[\\/:*?"<>|]+', " ", (name or "").strip()).strip()[:40] or time.strftime("%Y-%m-%d 영상")
    d, k = base / name, 2
    def busy(x: Path) -> bool:  # 빈 '자료' 폴더만 있으면 아직 안 쓴 폴더
        return x.exists() and any(k.name != "자료" or any(k.iterdir()) for k in x.iterdir() if not k.name.startswith("."))
    while busy(d):
        d, k = base / f"{name} ({k})", k + 1
    (d / "자료").mkdir(parents=True, exist_ok=True)
    return d
