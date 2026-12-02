"""콘봇 문지기 클라이언트: 회원 코드·옛 암호 지문·캐시·인터넷 끊김 유예."""
import time

import pytest

from planner import access, gate


@pytest.fixture
def fake(tmp_path, monkeypatch):
    calls = []
    good = {"YJ-AAAA-BBBB"}

    def _get(p, timeout=25):
        calls.append(dict(p))
        if fake.down:
            raise gate.GateError("인터넷")
        ok = p.get("code", "").upper() in good or p.get("fp") == access.fingerprint("겨울") or p.get("code") == "겨울"
        if not ok:
            raise gate.Denied("회원 코드가 맞지 않아요.")
        if p["a"] == "text":
            return {"ok": True, "text": "지시문 " + p["key"] + "\n— 회원 표시 BBBB"}
        if p["a"] == "weekly":
            return {"ok": True, "csv": 'id,url,title,channel,views,ratio,note,post_date,post_title\n"abcdefghijk","","제목","채널","1000","3.1","분석","2026-11-27","글"'}
        return {"ok": True, "name": "회원", "legacy": p.get("code") == "겨울" or "fp" in p}

    fake.down = False
    monkeypatch.setattr(gate, "_get", _get)
    monkeypatch.setattr(gate, "_home", lambda: tmp_path)
    gate._mem.update(key="", at=0.0, who=None)
    fake.calls = calls
    return fake


def test_enter_member_code_saves_code(fake):
    r = access.enter(" yj-aaaa-bbbb ")
    assert r["ok"] and r["save"]["member_code"] == "YJ-AAAA-BBBB"
    assert not access.enter("YJ-XXXX-XXXX")["ok"]


def test_enter_monthly_password_saves_only_fingerprint(fake):
    r = access.enter("겨울")
    assert r["ok"] and r["save"]["password_fp"] == access.fingerprint("겨울") and not r["save"]["member_code"]
    assert "겨울" not in str(r["save"])


def test_saved_login_cached_and_offline_grace(fake, tmp_path):
    s = {"member_code": "YJ-AAAA-BBBB"}
    assert access.check_saved(s)
    n = len(fake.calls)
    assert access.check_saved(s) and len(fake.calls) == n  # 한 시간 캐시
    gate._mem.update(at=0.0)
    assert access.check_saved(s) and len(fake.calls) == n  # 다른 프로세스가 확인한 결과(상태 파일)도 한 시간 같이 쓴다
    gate._mem.update(at=0.0)
    fake.down = True
    assert access.check_saved(s)  # 3일 유예
    st = (tmp_path / "gate.json").read_text(encoding="utf-8")
    assert "YJ-AAAA" not in st  # 코드 원문을 상태 파일에 남기지 않는다
    import json
    d = json.loads(st)
    d["at"] = time.time() - 4 * 24 * 3600
    (tmp_path / "gate.json").write_text(json.dumps(d), encoding="utf-8")
    gate._mem.update(at=0.0)
    with pytest.raises(access.AccessError):
        access.check_saved(s)


def test_wrong_saved_code_is_false(fake):
    assert not access.check_saved({"member_code": "YJ-ZZZZ-ZZZZ"})
    assert not access.check_saved({})


def test_text_and_weekly_through_gate(fake, tmp_path):
    from planner import weekly
    s = {"member_code": "YJ-AAAA-BBBB"}
    access.check_saved(s)
    assert gate.text("plan_prompt", s).startswith("지시문 plan_prompt")
    fake.down = True
    assert gate.text("plan_prompt", s).startswith("지시문")  # 받아 둔 것
    fake.down = False
    d = weekly.fetch_feed(tmp_path, s)
    assert d["items"][0]["note"] == "분석" and not d["offline"]


def test_no_sheet_ids_in_code():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for f in list((root / "planner").glob("*.py")) + [root / "desktop.py"]:
        t = f.read_text(encoding="utf-8")
        assert "docs.google.com/spreadsheets" not in t, f


def test_texts_cached_two_hours(fake, tmp_path):
    s = {"member_code": "YJ-AAAA-BBBB"}
    access.check_saved(s)
    gate.text("plan_prompt", s)
    n = len(fake.calls)
    assert gate.text("plan_prompt", s).startswith("지시문") and len(fake.calls) == n  # 다시 묻지 않음


def test_cache_sealed_and_text_marked(fake, tmp_path):
    s = {"member_code": "YJ-AAAA-BBBB"}
    access.check_saved(s)
    t = gate.text("plan_prompt", s)
    assert gate.read_mark(t) == gate._key({"code": "YJ-AAAA-BBBB"})
    raw = (tmp_path / "회원자료" / "plan_prompt.md").read_bytes()
    assert raw.startswith(b"CB1") and "지시문".encode() not in raw  # 그냥 열면 못 읽음
    assert gate.unseal(raw).startswith("지시문")
