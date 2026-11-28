"""롤모델 점검: 이 분야로 사업이 되는지 판단할 재료.

롤모델(구독자 30만 이상 '닮고 싶은 채널')의 업로드 속도·평소 조회수·잘된 영상, 그리고 최근 영상 설명란 링크로 본
수익 구조(내 상품: 강의·컨설팅·전자책·멤버십 / 남의 상품: 제휴 링크·공구 / 광고·협찬)를 숫자로 보여 준다.
판단(이 분야를 할지)은 회원이 하고, 콘봇은 재료만 준다. 결과는 '유잡스 기획/role_check.json'에 남긴다.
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


def money_kinds(text: str) -> list[str]:
    t = text or ""
    return [name for name, _, rx in _RX if rx.search(t)]


def kind_of(name: str) -> str:
    return next(k for n, k, _ in _RX if n == name)


def check(urls: list[str], log: Callable[[str], None] = print, n_desc: int = 6, today: date | None = None) -> dict:
    """롤모델마다: 구독자·최근 90일 롱폼 수(주 몇 편)·평소 조회수·잘된 영상·설명란 수익 구조."""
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
        out.append({
            "url": url, "name": ch.get("name"), "handle": ch.get("handle"), "avatar": ch.get("avatar"), "subs": ch.get("subs"),
            "uploads_90d": len(recent), "per_week": round(len(recent) / 13, 1), "avg_views": int(base),
            "good": [{"title": v.title, "views": v.views, "ratio": round(v.views / base, 1) if base else None,
                      "url": v.url, "age": (today - v.upload_date).days} for v in good],
            "money": money, "desc_checked": checked,
            "oldest_seen": first.isoformat() if first else None,
        })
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

    def start(self, urls: list[str], home: Path) -> bool:
        import threading
        if self.state["running"]:
            return False
        self.state = {"running": True, "log": [], "error": None}

        def work():
            try:
                save(check(urls, log=self.state["log"].append), home)
            except Exception as e:  # noqa: BLE001
                self.state["error"] = str(e)[:200]
            finally:
                self.state["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return True

    def status(self, home: Path) -> dict:
        return {**self.state, "log": self.state["log"][-3:], "result": None if self.state["running"] else load(home)}
