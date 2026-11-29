"""롤모델 점검: 이 분야로 사업이 되는지, 롤모델이 간 길을 나에게 대입해 볼 재료.

롤모델(구독자 30만 이상 '닮고 싶은 채널')마다
- 운영 기간(첫 영상)·지금 업로드 속도(최근 4주 롱폼)·평소 조회수·잘된 영상
- 최근 영상 설명란 링크로 본 수익 구조(내 상품: 강의·컨설팅·전자책·멤버십 / 남의 상품: 제휴 링크·공구 / 광고·협찬)
- 잘된 영상의 상위 댓글(시청자가 누구고 무엇을 얻었나 추정 재료)
- 유잡스가 정리해 둔 롤모델이면 그 내용(시청자·시청자의 문제·주는 가치·운영자의 일과·필요한 성격 등, 문지기에서 받음)
을 모은다. 이 재료로 Claude가 '나의 미래 채널'(회원의 좋아하는 일·잘하는 일·경험을 대입)을 그려 save_future로 남긴다.
판단(이 분야를 할지)은 회원이 하고, 콘봇은 재료만 준다. 결과는 '유잡스 기획/role_check.json', 'future_me.json'.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

# 설명란에서 찾는 수익화 방법. own=내 상품, other=남의 상품, ad=광고·협찬
KINDS = [
    ("강의·클래스", "own", r"class101|클래스101|inflearn|인프런|fastcampus|패스트캠퍼스|coloso|콜로소|liveklass|라이브클래스|teachable|kajabi|thinkific|udemy|강의|수강|온라인 ?클래스|course|masterclass|academy|아카데미|챌린지|challenge|부트캠프|bootcamp|기수 ?모집|수강생|사전 ?신청|대기 ?명단|waitlist|waiting list"),
    ("컨설팅·코칭", "own", r"컨설팅|코칭|1:1|1대1|상담 ?신청|consult|coaching|calendly|mentoring|멘토링"),
    ("전자책·자료", "own", r"전자책|ebook|e-book|kmong|크몽|gumroad|탈잉|템플릿|template|노션 ?템플릿|pdf"),
    ("멤버십·커뮤니티", "own", r"멤버십|/join\b|patreon|skool|discord|디스코드|오픈채팅|open\.kakao|네이버 ?카페|cafe\.naver|community|커뮤니티"),
    ("뉴스레터", "own", r"newsletter|뉴스레터|substack|stibee|스티비|maily|메일리"),
    ("내 스토어", "own", r"smartstore|스마트스토어|shopify|내 ?쇼핑몰|공식 ?스토어"),
    ("제휴 링크(남의 상품)", "other", r"link\.coupang|coupa\.ng|쿠팡 ?파트너스|파트너스 ?활동|일정액의 ?수수료|amzn\.to|amazon\.|affiliate|제휴 ?링크|어필리에이트|수수료를 ?제공"),
    ("공동구매(남의 상품)", "other", r"공구|공동 ?구매|할인 ?코드|쿠폰 ?코드|discount code|promo code|use code"),
    ("광고·협찬", "ad", r"유료 ?광고|협찬|광고 ?포함|sponsored|sponsor|paid promotion|제작 ?지원|비즈니스 ?문의|business inquir"),
]
_RX = [(name, kind, re.compile(rx, re.I)) for name, kind, rx in KINDS]
DEEP_LIMIT = 600  # 운영 기간을 볼 때 읽는 최대 영상 수 (그보다 많으면 '600편 넘게')


def money_kinds(text: str) -> list[str]:
    t = text or ""
    return [name for name, _, rx in _RX if rx.search(t)]


def kind_of(name: str) -> str:
    return next(k for n, k, _ in _RX if n == name)


CRITICAL = ("광고", "실망", "별로", "사기", "거짓", "팔이", "돈벌이", "뻔한", "구독 취소", "구취", "변했", "예전이 낫", "지겹", "노잼", "어그로", "과장")


INTERVIEW = re.compile(r"인터뷰|게스트|초대|대담|만나|만났|님과|님이|님의|대표[^님]|ft\.|feat|with |편\)|\bvs\b|토크|썰|모셨", re.I)
URL = re.compile(r"https?://[^\s)>\]]+")
MONEY_SENT = re.compile(r"(\d[\d,.]*\s*(?:억|천만|백만|만\s?원|만원|만 명|만명|%|배)|자산|매출|순이익|영업이익|연봉|월급|직원|법인|회사를|사업을|창업|투자)")


def format_mix(longs: list) -> dict:
    """최근 롱폼 30편 제목으로 '인터뷰·게스트' 대 '혼자 말하기' 비율(제목만 보고 하는 추정 — samples로 확인할 것)."""
    xs = longs[:30]
    iv = [v.title for v in xs if INTERVIEW.search(v.title or "")]
    durs = sorted(v.duration for v in xs if v.duration)
    return {"checked": len(xs), "interview_like": len(iv), "interview_examples": iv[:4],
            "median_min": round(durs[len(durs) // 2] / 60, 1) if durs else None}


def sample_of(d: dict, v) -> dict:
    """대표 영상 1편: 앞부분 자막(형식 판단용), 고정 댓글, 설명란 링크, 본인이 밝힌 숫자 문장(사업 단서)."""
    tr = d.get("transcript") or []
    head = " ".join(x["text"] for x in tr if x.get("start", 0) <= 90)[:700]
    pinned = next((c["text"][:300] for c in d.get("comments") or [] if c.get("pinned")), "")
    links = list(dict.fromkeys(URL.findall(d.get("description") or "")))[:6]
    said = []
    for x in tr:
        t = (x.get("text") or "").strip()
        if MONEY_SENT.search(t) and len(said) < 6:
            m = int(x.get("start", 0))
            said.append(f"[{m // 60}:{m % 60:02d}] {t[:140]}")
    return {"title": v.title, "url": v.url, "views": v.views, "min": round((d.get("duration") or v.duration or 0) / 60, 1),
            "opening": head or "(자막 없음)", "pinned_comment": pinned, "links": links, "said_numbers": said}


def hard_signals(longs: list, base: float, comments: list[dict], today: date) -> dict:
    """이 분야의 '힘든 일'을 상상할 재료: 쉬었던 기간, 평소 절반도 안 나온 영상 비율, 의심·불만 댓글."""
    ds = sorted({v.upload_date for v in longs if v.upload_date})
    gap, gap_end = 0, None
    for a, b in zip(ds, ds[1:]):
        if (b - a).days > gap:
            gap, gap_end = (b - a).days, b
    gap_end = gap_end or (ds[-1] if ds else None)
    if ds and (today - ds[-1]).days > gap:  # 지금 쉬고 있는 중
        gap, gap_end = (today - ds[-1]).days, today
    flops = [v for v in longs if base and v.views and v.views < base * 0.5 and (today - v.upload_date).days >= 14]
    seen = [v for v in longs if v.upload_date and (today - v.upload_date).days >= 14]
    crit = [c for c in comments if any(w in c.get("text", "") for w in CRITICAL)]
    return {"longest_gap_days": gap, "gap_until": gap_end.isoformat() if gap_end else None,
            "flop_share": round(len(flops) / len(seen), 2) if seen else None, "flops_of": len(seen),
            "flop_examples": [{"title": v.title, "views": v.views} for v in sorted(flops, key=lambda v: v.views)[:3]],
            "critical_comments": crit[:5]}


def check(urls: list[str], log: Callable[[str], None] = print, n_desc: int = 6, today: date | None = None,
          s: dict | None = None, deep: bool = True, prev: dict | None = None) -> dict:
    """롤모델마다: 구독자·운영 기간·최근 4주 롱폼(주 몇 편)·평소 조회수·잘된 영상·설명란 수익 구조·댓글·유잡스 정리."""
    from . import collect
    from .engine import baseline
    today = today or date.today()
    out = []
    for url in urls[:5]:
        log(f"롤모델 점검 중: {url}")
        try:
            ch, vids = collect.channel_videos(url, 60)
        except Exception as e:  # noqa: BLE001
            out.append({"url": url, "error": str(e)[:120]})
            continue
        longs = [v for v in vids if not v.is_short and v.upload_date]
        recent = [v for v in longs if (today - v.upload_date).days <= 90]
        base = baseline(vids, today, 7)
        good = sorted((v for v in recent if base and v.views >= base * 2), key=lambda v: -v.views / base)[:3]
        # 업로드 속도: 목록의 날짜는 'N주 전·N개월 전'을 날짜로 바꾼 근사치라 '3개월 전'이 90일 안에 섞인다.
        # 주 단위로 표시되는 최근 4주(28일)만 세면 실제와 거의 같다.
        recent4 = [v for v in longs if (today - v.upload_date).days <= 28]
        counts: Counter = Counter()
        checked = 0
        for v in longs[:n_desc]:
            try:
                d = collect.video_info(v.url, original=True)
            except Exception:  # noqa: BLE001
                continue
            checked += 1
            counts.update(money_kinds(d.get("description") or ""))
        counts.update({k: 0 for k in money_kinds(ch.get("desc") or "")})  # 채널 소개에만 있는 것도 표시
        chan_kinds = set(money_kinds(ch.get("desc") or ""))
        money = [{"kind": k, "type": kind_of(k), "videos": counts.get(k, 0), "in_channel_about": k in chan_kinds}
                 for k in [n for n, _, _ in KINDS] if counts.get(k) or k in chan_kinds]
        first = min((v.upload_date for v in longs), default=None)
        total_seen, capped = len(longs), False
        was = next((r for r in (prev or {}).get("roles") or [] if r.get("url") == url and r.get("first_upload")), None)
        do_deep = deep
        if do_deep and was:  # 첫 영상 날짜는 바뀌지 않으니 지난 점검 것을 쓴다(긴 목록을 매번 다시 읽지 않기)
            try:
                first = min(first, date.fromisoformat(was["first_upload"])) if first else date.fromisoformat(was["first_upload"])
                total_seen = max(int(was.get("videos_seen") or 0), len(longs))
                capped = bool(was.get("videos_capped"))
                do_deep = False
            except ValueError:
                pass
        if do_deep:  # 첫 영상(운영 기간)을 알려고 목록을 더 길게 읽는다 (제목 번역 없이 날짜만)
            log(f"  운영 기간 확인 중: {ch.get('name') or url}")
            try:
                _, allv = collect.channel_videos(url, DEEP_LIMIT, original_titles=False)
                al = [v for v in allv if v.upload_date]
                if al:
                    first = min(v.upload_date for v in al)
                    total_seen, capped = len(allv), len(allv) >= DEEP_LIMIT
            except Exception:  # noqa: BLE001 — 못 읽으면 최근 목록 기준
                pass
        comments, samples = [], []
        # 대표 영상 3편(잘된 영상 · 가장 최근 · 평소 조회수에 가까운 영상): 제목만 보고 형식을 판단하면 틀린다
        # (주언규 채널을 '인터뷰 채널'로 잘못 본 일 — 대표 점검에서 발견). 앞부분 자막·고정 댓글·링크·본인이 밝힌 숫자를 본다.
        pool = recent or longs
        picks = []
        for v in [good[0] if good else None, pool[0] if pool else None,
                  min(pool, key=lambda v: abs((v.views or 0) - base)) if pool and base else None] + sorted(pool, key=lambda v: -(v.views or 0)):
            if v is not None and v.id not in {p.id for p in picks}:
                picks.append(v)
            if len(picks) >= 3:
                break
        for v in picks:
            log(f"  대표 영상 읽는 중: {v.title[:30]}")
            try:
                d = collect.video_detail(v.url, 15)
            except Exception:  # noqa: BLE001
                continue
            samples.append(sample_of(d, v))
            if len(comments) < 10:
                comments += [{"video": v.title, "text": c["text"][:200], "likes": c["likes"]}
                             for c in d.get("comments", []) if not c.get("by_uploader")][:10]
        top_titles = [v.title for v in sorted(recent or longs, key=lambda v: -(v.views or 0))[:10]]
        hard = hard_signals(longs, base, comments, today)
        out.append({
            "url": url, "name": ch.get("name"), "handle": ch.get("handle"), "avatar": ch.get("avatar"), "subs": ch.get("subs"),
            "uploads_90d": len(recent), "uploads_4w": len(recent4), "per_week": round(len(recent4) / 4, 1),
            "avg_views": int(base), "first_upload": first.isoformat() if first else None,
            "years": round((today - first).days / 365, 1) if first else None,
            "videos_seen": total_seen, "videos_capped": capped,
            "age_note": ("공개된 롱폼은 이때부터예요. 예전 영상을 내렸거나 쇼츠·다른 채널로 컸을 수 있어서 실제 운영 기간은 더 길 수 있어요."
                         if first and (today - first).days < 550 and (ch.get("subs") or 0) >= 100_000 else ""),
            "top_titles": top_titles, "comments": comments[:20],
            "good": [{"title": v.title, "views": v.views, "ratio": round(v.views / base, 1) if base else None,
                      "url": v.url, "age": (today - v.upload_date).days} for v in good],
            "money": money, "desc_checked": checked, "hard": hard,
            "samples": samples, "format_mix": format_mix(longs),
            "about_links": list(dict.fromkeys(URL.findall(ch.get("desc") or "")))[:6],
            "research": {"queries": [f"{ch.get('name')} 사업", f"{ch.get('name')} 회사 대표 매출", f"{ch.get('name')} 자산 인터뷰 기사"],
                         "rule": "웹 검색은 롤모델마다 최대 3번. samples의 pinned_comment·links·said_numbers와 about_links에서 본 사업 이름으로 검색하고, 출처(기사·공식 사이트·영상 시간)를 붙여요."},
        })
    if s is not None:  # 유잡스가 정리해 둔 롤모델이면 그 내용(문지기에서, 회원 확인 뒤)
        from . import gate
        rows = gate.role_rows([r.get("handle") or r.get("url") for r in out if not r.get("error")], s)
        by = {gate.norm_handle(x.get("handle")): x for x in rows}
        for r in out:
            if not r.get("error"):
                x = by.get(gate.norm_handle(r.get("handle"))) or by.get(gate.norm_handle(r.get("url")))
                if x:
                    r["yujabs"] = {k: val for k, val in x.items() if k != "handle"}
    others = [r for r in out if any(m["type"] == "other" for m in r.get("money", []))]
    return {"date": today.isoformat(), "roles": out,
            "summary": {"checked": len([r for r in out if not r.get("error")]),
                        "sell_others": [r["name"] for r in others]}}


def save(result: dict, home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "role_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


def load(home: Path) -> dict:
    try:
        return json.loads((home / "role_check.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def money_text(result: dict) -> str:
    """기획 자료에 넣을 한 단락: 롤모델들은 영상에서 무엇으로 연결하나."""
    lines = []
    for r in result.get("roles", []):
        if r.get("error") or not r.get("money"):
            continue
        parts = [f"{m['kind']}({m['videos']}/{r['desc_checked']}편)" if m["videos"] else f"{m['kind']}(채널 소개)" for m in r["money"]]
        lines.append(f"- {r['name']}: " + ", ".join(parts))
    return "\n".join(lines)


class Job:
    """화면·Claude에서 함께 쓰는 백그라운드 점검 (몇십 초 걸림)."""

    def __init__(self):
        self.state = {"running": False, "log": [], "error": None}

    def start(self, urls: list[str], home: Path, s: dict | None = None) -> bool:
        import threading
        if self.state["running"]:
            return False
        self.state = {"running": True, "log": [], "error": None}

        def work():
            try:
                save(check(urls, log=self.state["log"].append, s=s, prev=load(home)), home)
            except Exception as e:  # noqa: BLE001
                self.state["error"] = str(e)[:200]
            finally:
                self.state["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return True

    def status(self, home: Path) -> dict:
        return {**self.state, "log": self.state["log"][-3:], "result": None if self.state["running"] else load(home)}


# ---------- 나의 미래 채널 (Claude가 점검 재료 + 회원 정보로 그려서 남김) ----------
FUTURE_KEYS = ("role", "me_channel", "target", "problems", "value", "money", "day", "calling", "roadmap", "questions", "basis",
               "fit", "hard_times", "earn", "my_steps", "future")


def save_future(report: dict, home: Path, today: date | None = None) -> dict:
    """롤모델 하나당 하나. 같은 롤모델로 다시 그리면 바꿔 끼운다. 최대 5개."""
    if not isinstance(report, dict) or not str(report.get("role") or "").strip():
        raise ValueError("report.role(어느 롤모델 기준인지)이 필요해요.")
    r = {k: report[k] for k in FUTURE_KEYS if k in report}
    r["date"] = (today or date.today()).isoformat()
    old = next((x for x in load_future(home) if x.get("role") == r["role"]), {})
    if old.get("answers"):  # 회원이 '그래도 괜찮은지' 골라 둔 답은 다시 그려도 남긴다
        r["answers"] = old["answers"]
    cur = [x for x in load_future(home) if x.get("role") != r["role"]]
    cur = [r] + cur
    home.mkdir(parents=True, exist_ok=True)
    (home / "future_me.json").write_text(json.dumps(cur[:5], ensure_ascii=False, indent=1), encoding="utf-8")
    return r


def answer_future(home: Path, role: str, key: str, value: str) -> dict:
    """회원이 '이 길이 나와 맞나요' 질문마다 고른 답(괜찮아요/모르겠어요/힘들어요)을 남긴다."""
    cur = load_future(home)
    for x in cur:
        if x.get("role") == role:
            x.setdefault("answers", {})[str(key)[:40]] = str(value)[:20]
            (home / "future_me.json").write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
            return x["answers"]
    raise ValueError("그 롤모델로 그린 미래 채널이 없어요.")


def load_future(home: Path) -> list[dict]:
    try:
        d = json.loads((home / "future_me.json").read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def remove_role(s: dict, key: str, home: Path) -> dict:
    """롤모델 하나를 뺀다: 설정의 롤모델 주소, 지난 점검 결과, 그 롤모델로 그린 미래 채널까지. key = 주소·이름·@핸들."""
    key = str(key or "").strip()
    if not key:
        raise ValueError("뺄 롤모델을 알려 주세요.")
    try:
        rc = json.loads((home / "role_check.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rc = {}
    roles = rc.get("roles") or []

    def norm(u: str) -> str:
        return str(u or "").strip().rstrip("/").lower()
    hit = next((r for r in roles if key in (r.get("name"), r.get("handle"), r.get("url")) or norm(key) == norm(r.get("url"))), None)
    urls = [u for u in s.get("role_models", []) if str(u).strip()]
    targets = {norm(key)}
    if hit:
        targets |= {norm(hit.get("url")), norm("https://www.youtube.com/" + str(hit.get("handle") or ""))}
    keep = [u for u in urls if norm(u) not in targets and not (hit and hit.get("handle") and str(hit["handle"]).lower() in norm(u))]
    if len(keep) == len(urls) and not hit:
        raise ValueError(f"'{key}' 롤모델을 찾지 못했어요.")
    s["role_models"] = keep
    name = (hit or {}).get("name") or key
    if hit:
        rc["roles"] = [r for r in roles if r is not hit]
        (home / "role_check.json").write_text(json.dumps(rc, ensure_ascii=False, indent=1), encoding="utf-8")
    fu = [x for x in load_future(home) if x.get("role") != name]
    if len(fu) != len(load_future(home)):
        (home / "future_me.json").write_text(json.dumps(fu, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"removed": name, "role_models": keep}
