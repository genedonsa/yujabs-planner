"""회원 '시리즈': 회원마다 만드는 콘텐츠 시리즈(예: 해외 유튜브 성공 사례 소개).

- 시리즈는 회원 컴퓨터 설정(settings.json의 series)에 저장된다. 예전 '포맷'은 이름만 있는 시리즈로 옮긴다.
- 찾는 기준은 모든 시리즈가 같다(유잡스 기준: 그 채널 평소의 몇 배 이상 · 조회 몇 이상). 대표 시트 '콘봇 찾기방식'의
  base 행에서 문지기로 받아 오므로 업데이트 없이 바꿀 수 있다. 회원은 시리즈마다 '영상 올라온 기간'(1주·1달·3달)만 고른다.
- 예전 '찾기 방식'(weekly·hidden·big)은 기간으로 옮긴다(7·30·90일).
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
from pathlib import Path

DEFAULT_MODE = "weekly"
DEFAULT_MODES = {
    "weekly": {"name": "이번 주 급상승", "days": 7, "ratio": 3.0, "min_views": 10000,
               "desc": "최근 7일, 그 채널 평소의 3배 이상, 조회 1만 이상. 이슈·트렌드 시리즈에 맞아요."},
    "hidden": {"name": "숨은 사례 발굴", "days": 30, "ratio": 2.0, "min_views": 0,
               "desc": "최근 30일, 그 채널 평소의 2배 이상. 작은 채널에서 소재를 찾는 시리즈(해외 사례 소개 등)에 맞아요."},
    "big": {"name": "검증된 큰 영상", "days": 90, "ratio": 2.0, "min_views": 100000,
            "desc": "최근 90일, 평소의 2배 이상, 조회 10만 이상. 오래 가는 주제 시리즈에 맞아요."},
}
MAX_SERIES = 6
FRAME_MAX = 2  # 시리즈마다 대본 틀 영상 1~2개
PERIODS = {7: "최근 1주", 30: "최근 1달", 90: "최근 3달"}
DEFAULT_DAYS = 30
MODE_DAYS = {"weekly": 7, "hidden": 30, "big": 90}
BASE_DEFAULT = {"ratio": 3.0, "min_views": 3000}
_cache: dict = {"at": 0.0, "modes": None}


def _num(v, default: float) -> float:
    try:
        return float(re.sub(r"[^0-9.]", "", str(v)) or default)
    except ValueError:
        return default


def parse_modes(text: str) -> dict:
    """시트 열: key | name | days | ratio | min_views | desc. 잘못된 값은 안전한 범위로 맞춘다."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return {}
    head = [h.strip().lower() for h in rows[0]]
    if "key" not in head or "ratio" not in head:
        return {}  # 탭이 없어서 다른 탭이 왔거나 형식이 다름
    out = {}
    for r in rows[1:]:
        d = {head[i]: (r[i].strip() if i < len(r) else "") for i in range(len(head))}
        key = re.sub(r"[^a-z0-9_]", "", d.get("key", "").lower())
        if not key or not d.get("name"):
            continue
        base = DEFAULT_MODES.get(key, DEFAULT_MODES[DEFAULT_MODE])
        out[key] = {
            "name": d["name"],
            "days": int(min(max(_num(d.get("days"), base["days"]), 1), 180)),
            "ratio": round(min(max(_num(d.get("ratio"), base["ratio"]), 1.5), 20.0), 1),  # 배수 조건은 꼭 남긴다
            "min_views": int(max(_num(d.get("min_views"), base["min_views"]), 0)),
            "desc": d.get("desc") or base.get("desc", ""),
        }
    return out


def modes(home: Path | None = None, refresh: bool = False) -> dict:
    """대표 시트의 찾기 방식(10분 캐시) → 지난번 받아 둔 것 → 기본값."""
    from .engine import HOME
    home = home or HOME
    if not refresh and _cache["modes"] and time.time() - _cache["at"] < 600:
        return _cache["modes"]
    from . import gate
    from . import run as R
    try:
        got = parse_modes(str(gate._get({"a": "modes", **gate.creds(R.load_settings())}).get("csv") or ""))
    except Exception:  # noqa: BLE001 — 인터넷·코드 문제면 아래로
        got = {}
    f = home / "modes.json"
    if got:
        try:
            home.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    else:
        try:
            got = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            got = {}
    # 시트를 따르되, 기본 방식(이번 주 급상승)은 늘 있게 한다
    m = ({DEFAULT_MODE: DEFAULT_MODES[DEFAULT_MODE], **got} if DEFAULT_MODE not in got else got) if got else dict(DEFAULT_MODES)
    _cache.update(at=time.time(), modes=m)
    return m


def _clean_list(v, limit: int) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[\n,]", v)
    out = []
    for x in v or []:
        x = str(x).strip()
        if x and x not in out:
            out.append(x)
    return out[:limit]


def normalize(items, mode_keys=None) -> list[dict]:
    """화면·Claude에서 받은 시리즈 목록을 저장 형식으로. 이름 없는 것·중복 이름은 뺀다."""
    out, names = [], set()
    for it in items or []:
        if isinstance(it, str):
            it = {"name": it}
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()[:40]
        if not name or name in names or name in ("급상승 영상", "롤모델 채널", "시리즈 미정"):
            continue
        names.add(name)
        who, src, act = (str(it.get(k) or "").strip()[:80] for k in ("who", "source", "action"))
        desc = str(it.get("desc") or "").strip()[:200] or (sentence(who, src, act) if (src and act) else "")
        out.append({"name": name, "desc": desc, "who": who, "source": src, "action": act, "days": snap_days(it),
                    "examples": [u for u in _clean_list(it.get("examples"), 10) if re.search(r"youtu\.?be", u)],
                    "channels": _clean_list(it.get("channels"), 8),
                    # 검색어 늘리기를 여러 번 눌러도 새 검색어가 잘려 나가지 않게 40개까지(261204: 24개에서 잘려 세 번째부터 안 늘었다)
                    "keywords": _clean_list(it.get("keywords"), 40),
                    "kw_seeds_used": _clean_list(it.get("kw_seeds_used"), 30),
                    "kw_auto": _clean_list(it.get("kw_auto"), 60),  # 콘봇이 늘린 검색어(회원이 넣은 것과 구분 — 넘치면 이것부터 밀려남)
                    # 대본 틀: 이 시리즈를 '어떻게 말할지' 배울 영상(레퍼런스와 별개)과, Claude가 그 영상에서 뽑아 둔 틀 카드
                    "frames": [u for u in _clean_list(it.get("frames"), 10) if re.search(r"youtu\.?be", u)][:FRAME_MAX],
                    "frame_card": str(it.get("frame_card") or "").strip()[:6000],
                    "frame_from": _clean_list(it.get("frame_from"), FRAME_MAX)})
        if len(out) >= MAX_SERIES:
            break
    return out


def _josa(w: str, a: str, b: str) -> str:
    w = w.strip()
    c = ord(w[-1]) if w else 0
    return w + (a if not 0xAC00 <= c <= 0xD7A3 else (b if (c - 0xAC00) % 28 else a))


def sentence(who: str, source: str, action: str) -> str:
    """시리즈 한 줄: '누가 / 어떤 원본 / 보고 나서 할 행동'을 한 문장으로(화면 미리보기와 같은 규칙).
    예) 회사 다니며 부업을 고민하는 30~40대가 해외 AI 석학 인터뷰를 보고 이번 주에 AI 부업 하나 시험해 보게 돕는 시리즈"""
    act = action.strip().rstrip(".")
    act = act[:-1] + "게" if act.endswith("기") else _josa(act, "를", "을") + " 하게"
    head = _josa(who, "가", "이") + " " if who.strip() else ""
    return f"{head}{_josa(source, '를', '을')} 보고 {act} 돕는 시리즈"


def load(s: dict) -> list[dict]:
    """설정에서 시리즈를 읽는다. 시리즈가 없고 예전 '포맷'만 있으면 이름만 있는 시리즈로 바꿔 준다."""
    if isinstance(s.get("series"), list):
        return normalize(s["series"])
    return normalize([{"name": f} for f in s.get("formats", []) if str(f).strip()])


def snap_days(it: dict) -> int:
    """시리즈의 기간: days가 있으면 1주·1달·3달 중 가까운 것, 없으면 예전 찾기 방식에서, 그것도 없으면 1달."""
    d = it.get("days")
    try:
        d = int(float(d)) if d not in (None, "") else MODE_DAYS.get(str(it.get("mode") or ""), DEFAULT_DAYS)
    except (TypeError, ValueError):
        d = DEFAULT_DAYS
    return min(PERIODS, key=lambda k: abs(k - d))


def base_from(m: dict) -> dict:
    b = (m or {}).get("base")
    if isinstance(b, dict) and b.get("ratio"):
        return {"ratio": float(b["ratio"]), "min_views": int(b.get("min_views") or 0)}
    return dict(BASE_DEFAULT)


def base(home: Path | None = None) -> dict:
    """모든 시리즈에 같은 유잡스 기준 (대표 시트 base 행 · 10분 캐시)."""
    return base_from(modes(home))


def criteria_for(days: int, b: dict) -> dict:
    return {"days": int(days), "min_views": int(b["min_views"]), "ratio": float(b["ratio"]), "region": "all"}


def rule_label(b: dict) -> str:
    v = int(b["min_views"])
    views = f" · 조회 {v // 10000}만+" if v >= 10000 and v % 10000 == 0 else (f" · 조회 {v:,}+" if v else "")
    return f"그 채널 평소의 {float(b['ratio']):g}배 이상{views}"


def period_label(days: int, b: dict) -> str:
    return f"{PERIODS.get(int(days), f'최근 {days}일')} · {rule_label(b)}"


def suggest_days(age_days: int | None) -> int:
    """예시 영상이 올라온 때로 기간 추천: 1주 안 → 1주, 한 달 안 → 1달, 그보다 오래 → 3달."""
    if age_days is None:
        return DEFAULT_DAYS
    return 7 if age_days <= 7 else 30 if age_days <= 30 else 90


def criteria(mode: dict) -> dict:
    return {"days": int(mode["days"]), "min_views": int(mode["min_views"]), "ratio": float(mode["ratio"]), "region": "all"}


def mode_label(mode: dict) -> str:
    v = mode["min_views"]
    views = f" · 조회 {v // 10000}만+" if v >= 10000 else (f" · 조회 {v:,}+" if v else "")
    return f"{mode['name']} · 최근 {mode['days']}일 · 평소의 {mode['ratio']:g}배{views}"


def cached(home: Path | None = None) -> dict:
    """인터넷을 쓰지 않고 지금 아는 찾기 방식 (화면을 빨리 띄울 때)."""
    from .engine import HOME
    if _cache["modes"]:
        return _cache["modes"]
    try:
        got = json.loads(((home or HOME) / "modes.json").read_text(encoding="utf-8"))
        if isinstance(got, dict) and got:
            return got if DEFAULT_MODE in got else {DEFAULT_MODE: DEFAULT_MODES[DEFAULT_MODE], **got}
    except (OSError, ValueError):
        pass
    return dict(DEFAULT_MODES)


def suggest_mode(age_days: int | None, views: int | None) -> str:
    """예시 영상으로 찾기 방식 추천: 1주 안 → 이번 주 급상승, 한 달 안 → 숨은 사례 발굴, 그보다 오래되고 큰 영상 → 검증된 큰 영상."""
    if age_days is None:
        return "hidden"
    if age_days <= 7:
        return "weekly"
    if age_days <= 30 or (views or 0) < 100000:
        return "hidden"
    return "big"


def example_info(url: str) -> dict:
    """화면에서 예시 영상을 넣었을 때 미리 보기 + 찾기 방식 추천."""
    from datetime import date
    from . import collect
    try:
        v = collect.video_info(url, original=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"영상을 읽지 못했어요 ({str(e)[:60]}). 주소를 확인해 주세요."}
    age = None
    if v.get("upload_date"):
        try:
            age = (date.today() - date.fromisoformat(v["upload_date"])).days
        except ValueError:
            age = None
    return {"ok": True, "title": v.get("title"), "channel": v.get("channel"), "views": v.get("views"),
            "age": age, "suggest_days": suggest_days(age)}


# ---------- 회원이 화면·Claude에서 시리즈를 더하고·고치고·지울 때 ----------
def _last(home: Path) -> tuple[Path, dict]:
    f = home / "last_result.json"
    try:
        return f, json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f, {}


def upsert(s: dict, item: dict, old_name: str | None = None, home: Path | None = None) -> list[dict]:
    """시리즈 하나를 더하거나(old_name 없음) 바꾼다(이름을 바꾸면 지난 분석에서 찾은 영상도 새 이름으로 옮긴다).
    설정 dict s를 고쳐서 돌려준다(저장은 부르는 쪽)."""
    cur = load(s)
    new = normalize([item])
    if not new:
        raise ValueError("시리즈 이름을 넣어 주세요. ('급상승 영상'·'롤모델 채널'·'시리즈 미정'은 쓸 수 없어요)")
    new = new[0]
    if old_name:
        if not any(x["name"] == old_name for x in cur):
            raise ValueError(f"'{old_name}' 시리즈를 찾지 못했어요.")
        if new["name"] != old_name and any(x["name"] == new["name"] for x in cur):
            raise ValueError(f"'{new['name']}' 시리즈가 이미 있어요. 다른 이름으로 해 주세요.")
        cur = [new if x["name"] == old_name else x for x in cur]
        if home and new["name"] != old_name:
            f, d = _last(home)
            if d.get("refs"):
                for r in d["refs"]:
                    if r.get("format") == old_name:
                        r["format"] = new["name"]
                d["formats"] = [new["name"] if x == old_name else x for x in d.get("formats", [])]
                f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    else:
        if any(x["name"] == new["name"] for x in cur):
            raise ValueError(f"'{new['name']}' 시리즈가 이미 있어요. 참고 영상을 더 넣으려면 그 시리즈 제목 옆 '참고 영상 더 넣기'를 눌러 주세요.")
        if len(cur) >= 6:
            raise ValueError("시리즈는 6개까지예요. 안 쓰는 시리즈를 하나 지우고 더해 주세요.")
        cur.append(new)
    s["series"], s["formats"] = cur, [x["name"] for x in cur]
    return cur


def remove(s: dict, name: str, home: Path | None = None) -> dict:
    """시리즈를 지운다. 지난 분석에서 이 시리즈로 찾은 영상도 목록에서 빼고(기획안 폴더는 그대로), 몇 편 뺐는지 돌려준다."""
    cur = load(s)
    if not any(x["name"] == name for x in cur):
        raise ValueError(f"'{name}' 시리즈를 찾지 못했어요.")
    cur = [x for x in cur if x["name"] != name]
    s["series"], s["formats"] = cur, [x["name"] for x in cur]
    dropped = 0
    if home:
        f, d = _last(home)
        if d.get("refs"):
            keep = [r for r in d["refs"] if r.get("format") != name]
            dropped = len(d["refs"]) - len(keep)
            d["refs"] = keep
            d["formats"] = [x for x in d.get("formats", []) if x != name]
            f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return {"series": cur, "dropped": dropped}
