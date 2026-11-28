"""회원 확인. 실제 확인은 콘봇 문지기(planner/gate.py)가 한다.

- 새 방식: 회원마다 다른 회원 코드(YJ-XXXX-XXXX). 컴퓨터 2대까지.
- 전환 기간: 예전 '이번 달 암호'를 넣은 회원은 지문(password_fp)으로 확인한다. 암호 원문은 저장하지 않는다.
"""
from __future__ import annotations

import hashlib

from . import gate

SALT = "yujabs-planner-v1:"
AccessError = gate.GateError
LAST_ERROR = ""


def fingerprint(password: str) -> str:
    return hashlib.sha256((SALT + password.strip()).encode("utf-8")).hexdigest()


def check_saved(s: dict) -> bool:
    """저장해 둔 회원 코드(또는 옛 암호 지문)로 지금 회원인지 확인. 인터넷이 안 되면 AccessError(3일 유예 뒤)."""
    return bool(gate.login(s))


def enter(code: str) -> dict:
    """회원이 화면에 넣은 코드를 확인하고, 설정에 넣을 값을 돌려준다.
    반환: {"ok": bool, "error": str, "save": {...}} — 옛 공통 암호면 원문 대신 지문만 저장한다."""
    code = (code or "").strip()
    if not code:
        return {"ok": False, "error": "회원 코드를 넣어 주세요.", "save": {}}
    try:
        d = gate.try_code(code)
    except gate.Denied as e:
        return {"ok": False, "error": str(e), "save": {}}
    if d.get("legacy"):
        return {"ok": True, "error": "", "save": {"password_fp": fingerprint(code), "member_code": ""}, "name": d.get("name", "")}
    return {"ok": True, "error": "", "save": {"member_code": code.upper().replace(" ", ""), "password_fp": ""}, "name": d.get("name", "")}
