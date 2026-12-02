"""콘봇 문지기: 회원 코드를 확인한 뒤에만 회원 전용 자료(주간 급상승 영상·찾기 방식·기획 지시문)를 받는다.

- 문지기는 대표 구글 계정의 Apps Script 웹앱이다. 시트 주소·자료는 앱 코드에 들어 있지 않다.
- 회원 코드(YJ-XXXX-XXXX)는 회원 컴퓨터 설정에 저장한다. 옛 '이번 달 암호' 회원은 지문(fp)으로 확인한다(전환 기간).
- 확인 결과는 10분 동안 다시 묻지 않는다. 인터넷이 끊기면 마지막 확인 뒤 3일까지는 받아 둔 자료로 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import net

# 문지기 주소는 비밀이 아니다(회원 코드 없이는 아무것도 주지 않는다). 시트 주소·자료는 문지기 안에만 있다.
GATE_URL = os.environ.get("YTP_GATE_URL", "https://script.google.com/macros/s/AKfycbw3aL8BTNUTVCjD0aMnFwShDbWoh9s79cLWcJj3m6xdgxu1S9q88DPDkczZDt9zApm4Jw/exec")
CACHE_SEC = 3600          # 회원 확인: 한 시간에 한 번만 묻는다(회원이 많아도 문지기가 버티게)
TEXT_SEC = 2 * 3600       # 지시문·주간 자료: 받아 둔 지 두 시간 안이면 다시 받지 않는다
GRACE_SEC = 3 * 24 * 3600
_mem: dict = {"key": "", "at": 0.0, "who": None}


class GateError(Exception):
    """문지기에 닿지 못함(인터넷 끊김 등). 코드가 틀린 것과 구분한다."""


class Denied(Exception):
    """문지기가 거절함(코드 틀림·중지·기기 초과). 메시지를 회원에게 그대로 보여 준다."""


def _home() -> Path:
    from .engine import HOME
    return HOME


def device_id() -> str:
    raw = f"{uuid.getnode()}|{platform.node()}|{platform.system()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def creds(s: dict) -> dict:
    code = str(s.get("member_code") or "").strip()
    if code:
        return {"code": code}
    fp = str(s.get("password_fp") or "").strip()
    return {"fp": fp} if fp else {}


def _key(c: dict) -> str:
    return hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()[:16]


def _get(params: dict, timeout: int = 25) -> dict:
    if not GATE_URL:
        raise GateError("앱에 문지기 주소가 없어요. 콘봇을 업데이트해 주세요.")
    from .version import VERSION
    q = {**params, "device": device_id(), "app": VERSION}
    req = urllib.request.Request(GATE_URL + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "CornBot"})
    try:
        with net.urlopen(req, timeout=timeout) as r:
            text = r.read().decode("utf-8-sig")
    except Exception as e:  # noqa: BLE001
        raise GateError(f"회원 확인 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요. ({type(e).__name__})") from e
    try:
        d = json.loads(text)
    except ValueError as e:
        raise GateError("회원 확인 서버의 답이 이상해요. 잠시 뒤 다시 해 주세요.") from e
    if not d.get("ok"):
        err = str(d.get("error") or "회원 확인에 실패했어요.")
        if err.startswith("문지기 오류"):
            raise GateError(err)
        raise Denied(err)
    return d


def _state_file() -> Path:
    return _home() / "gate.json"


def _load_state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(d: dict) -> None:
    try:
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def try_code(code: str) -> dict:
    """회원이 화면에 넣은 코드(또는 이번 달 암호)를 확인. 반환: {ok, name, legacy}. 틀리면 Denied."""
    d = _get({"a": "login", "code": code.strip()})
    _mem.update(key=_key({"code": code.strip()}), at=time.time(), who=d)
    return d


def login(s: dict) -> dict | None:
    """저장된 코드로 확인. 맞으면 회원 정보, 틀리면 None. 인터넷이 안 되면 3일 유예, 그 뒤엔 GateError."""
    c = creds(s)
    if not c:
        return None
    k = _key(c)
    if _mem["key"] == k and time.time() - _mem["at"] < CACHE_SEC and _mem["who"]:
        return _mem["who"]
    st = _load_state()
    if st.get("key") == k and time.time() - float(st.get("at") or 0) < CACHE_SEC:
        # 다른 콘봇 프로세스(창·Claude 도구)가 방금 확인했으면 그 결과를 같이 쓴다
        who = {"ok": True, "name": st.get("name", "")}
        _mem.update(key=k, at=float(st.get("at") or 0), who=who)
        return who
    try:
        d = _get({"a": "login", **c})
    except Denied:
        _mem.update(key="", at=0.0, who=None)
        _save_state({})
        return None
    except GateError:
        if st.get("key") == k and time.time() - float(st.get("at") or 0) < GRACE_SEC:
            return {"ok": True, "name": st.get("name", ""), "offline": True}
        raise
    _mem.update(key=k, at=time.time(), who=d)
    _save_state({"key": k, "at": time.time(), "name": d.get("name", "")})
    return d


# ---- 받아 둔 회원 자료 보호 ----
# 1) 이 컴퓨터에서만 풀리게 잠가 둔다(폴더째 복사해 가도 다른 컴퓨터에서는 못 읽음). 2) 노하우 글에는 회원마다 다른
#    보이지 않는 표시를 넣어, 글이 밖으로 돌면 누구 것인지 대표가 tools/find_mark.py로 찾을 수 있게 한다.
_ZW = ("\u200b", "\u200c")  # 0, 1


def _stream(n: int) -> bytes:
    key = hashlib.sha256(("cornbot|" + device_id()).encode()).digest()
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.sha256(key + i.to_bytes(8, "big")).digest()
        i += 1
    return bytes(out[:n])


def seal(text: str) -> bytes:
    b = text.encode("utf-8")
    return b"CB1" + bytes(x ^ y for x, y in zip(b, _stream(len(b))))


def unseal(data: bytes) -> str:
    if not data.startswith(b"CB1"):
        return data.decode("utf-8")  # 예전에 그냥 저장한 것
    b = data[3:]
    return bytes(x ^ y for x, y in zip(b, _stream(len(b)))).decode("utf-8")


def mark(text: str, s: dict) -> str:
    """회원 표시(회원 코드에서 만든 64비트)를 첫 줄 끝에 보이지 않게 붙인다."""
    c = creds(s)
    if not c or not text:
        return text
    bits = "".join(f"{b:08b}" for b in bytes.fromhex(_key(c)))
    zw = "\u2060" + "".join(_ZW[int(x)] for x in bits) + "\u2060"
    first, _, rest = text.partition("\n")
    return first + zw + ("\n" + rest if rest else "")


def read_mark(text: str) -> str | None:
    import re as _re
    m = _re.search("\u2060([\u200b\u200c]{64})\u2060", text)
    if not m:
        return None
    bits = "".join("1" if ch == _ZW[1] else "0" for ch in m[1])
    return bytes(int(bits[i:i + 8], 2) for i in range(0, 64, 8)).hex()


def fetch(action: str, s: dict, cache_name: str, field: str, **extra) -> str:
    """회원 전용 자료 하나를 받아 HOME/회원자료/에 받아 두고 돌려준다. 못 받으면 받아 둔 것(3일 유예 안에서)."""
    c = creds(s)
    f = _home() / "회원자료" / cache_name
    if c and not extra.get("fresh"):
        try:  # 두 시간 안에 받아 둔 자료는 그대로 쓴다(회원 확인이 살아 있을 때만)
            st = _load_state()
            if st.get("key") == _key(c) and time.time() - float(st.get("at") or 0) < GRACE_SEC \
                    and time.time() - f.stat().st_mtime < TEXT_SEC and f.stat().st_size > 0:
                return unseal(f.read_bytes())
        except (OSError, UnicodeDecodeError):
            pass
    extra.pop("fresh", None)
    try:
        if not c:
            raise Denied("회원 코드가 없어요.")
        txt = str(_get({"a": action, **c, **extra}).get(field) or "")
        if txt:
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(seal(txt))
            except OSError:
                pass
        return txt
    except GateError:
        st = _load_state()
        if c and st.get("key") == _key(c) and time.time() - float(st.get("at") or 0) < GRACE_SEC:
            try:
                return unseal(f.read_bytes())
            except (OSError, UnicodeDecodeError):
                pass
        raise


def text(key: str, s: dict) -> str:
    """기획 지시문 등 노하우 글(회원 표시 포함)."""
    return mark(fetch("text", s, f"{key}.md", "text", key=key), s)


def norm_handle(s) -> str:
    """'@핸들'·채널 주소를 같은 모양으로 (문지기와 같은 규칙)."""
    import re
    import unicodedata
    s = urllib.parse.unquote(str(s or "").strip())
    s = unicodedata.normalize("NFC", s).lower()
    s = re.sub(r"^https?://(www\.|m\.)?youtube\.com/", "", s)
    s = re.split(r"[/?#]", s)[0]
    return ("@" + s if s and not s.startswith("@") else s)


def role_rows(handles: list, s: dict) -> list[dict]:
    """유잡스가 정리해 둔 롤모델 내용(회원이 넣은 롤모델만, 최대 5개). 못 받으면 빈 목록."""
    hs = [norm_handle(h) for h in handles if h][:5]
    if not hs or not creds(s):
        return []
    try:
        d = _get({"a": "role", **creds(s), "handles": ",".join(hs)})
    except Exception:  # noqa: BLE001
        return []
    return [x for x in d.get("rows") or [] if isinstance(x, dict)]
