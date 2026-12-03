"""회원 '고정 요소': 한 번 올려 두면 모든 영상에 쓰는 것 — 로고 그림, 끝 화면 영상(다음 영상 보기 등 15초 안팎), 내 효과음.
(인트로·아웃트로 음악은 bgm.py의 '내 음악'.) 파일은 '유잡스 기획/내 고정 요소'에 복사해 둔다(원본을 옮겨도 그대로)."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

KINDS = {"logo": "로고 그림", "endcard": "끝 화면 영상", "sfx": "내 효과음"}
IMG = {".png", ".jpg", ".jpeg", ".webp"}
VID = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
AUD = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}


def folder() -> Path:
    from .engine import HOME
    d = HOME / "내 고정 요소"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cfg_path() -> Path:
    return folder() / "설정.json"


def load() -> dict:
    try:
        d = json.loads(_cfg_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    _cfg_path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def add(kind: str, src: str, name: str = "") -> dict:
    """kind 'logo'(그림) | 'endcard'(영상) | 'sfx'(소리, name = 효과음 이름). 같은 종류는 바꿔 끼운다(효과음은 이름마다)."""
    if kind not in KINDS:
        raise ValueError("kind는 logo·endcard·sfx 중 하나예요.")
    p = Path(src).expanduser()
    if not p.is_file():
        raise ValueError(f"파일을 찾지 못했어요: {src}")
    ext = p.suffix.lower()
    if (kind == "logo" and ext not in IMG) or (kind == "endcard" and ext not in VID) or (kind == "sfx" and ext not in AUD):
        raise ValueError(f"{KINDS[kind]}로 쓸 수 없는 파일 형식이에요({ext}).")
    d = load()
    if kind == "sfx":
        nm = re.sub(r"[^\w가-힣 -]", "", (name or p.stem)).strip()[:30] or p.stem
        dst = folder() / f"효과음_{nm}{ext}"
        shutil.copy2(p, dst)
        d.setdefault("sfx", {})[nm] = dst.name
        _save(d)
        return {"kind": kind, "name": nm, "file": str(dst), "use": f"스타일 sfx 칸에 '내 효과음: {nm}'"}
    dst = folder() / f"{'로고' if kind == 'logo' else '끝화면'}{ext}"
    for old in folder().glob(("로고" if kind == "logo" else "끝화면") + ".*"):
        if old != dst:
            old.unlink(missing_ok=True)
    shutil.copy2(p, dst)
    d[kind] = dst.name
    _save(d)
    return {"kind": kind, "file": str(dst)}


def remove(kind: str, name: str = "") -> dict:
    d = load()
    if kind == "sfx":
        f = (d.get("sfx") or {}).pop(name, None)
        if f:
            (folder() / f).unlink(missing_ok=True)
    elif d.pop(kind, None):
        for old in folder().glob(("로고" if kind == "logo" else "끝화면") + ".*"):
            old.unlink(missing_ok=True)
    _save(d)
    return listing()


def listing() -> dict:
    d = load()
    out = {"folder": str(folder())}
    for k in ("logo", "endcard"):
        if d.get(k) and (folder() / d[k]).exists():
            out[k] = str(folder() / d[k])
    out["sfx"] = {n: str(folder() / f) for n, f in (d.get("sfx") or {}).items() if (folder() / f).exists()}
    return out


def sfx_path(kind: str) -> Path | None:
    """스타일 sfx 칸의 '내 효과음: 이름' → 파일."""
    m = re.match(r"^\s*내\s*효과음\s*:\s*(.+)$", str(kind or ""))
    if not m:
        return None
    f = (load().get("sfx") or {}).get(m.group(1).strip())
    p = folder() / f if f else None
    return p if p and p.exists() else None


def apply(look: dict | None) -> dict | None:
    """스타일에 회원 고정 요소를 입힌다: 로고 그림이 있으면 글자 로고 대신 그림(스타일에 따로 그림이 없을 때)."""
    li = listing()
    if not li.get("logo"):
        return look
    lk = dict(look or {})
    lg = dict(lk.get("logo") or {})
    if not lg.get("image"):
        lg["image"] = li["logo"]
        lk["logo"] = lg
    return lk
