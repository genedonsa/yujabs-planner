"""내가 찾은 영상: 유튜브를 보다가 발견한 영상의 링크를 넣으면, 자동으로 찾은 영상과 똑같이
'그 채널 평소 대비 몇 배'를 붙여 카드로 만들고 기획하기로 이어 준다. 넣은 영상은 my_links.json에 남는다."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

FORMAT = "내가 찾은 영상"
SOURCE = "링크로 넣음"
MAX_KEEP = 60
YT = re.compile(r"(?:https?://)?(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:[^\s\"'<>]*&)?v=|shorts/|live/|embed/)|youtu\.be/)"
                r"([A-Za-z0-9_-]{11})")


def video_id(text: str) -> str | None:
    m = YT.search(text or "")
    return m.group(1) if m else None


def _file(home: Path) -> Path:
    return home / "my_links.json"


def load(home: Path) -> list[dict]:
    try:
        d = json.loads(_file(home).read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _save(home: Path, items: list[dict]) -> None:
    home.mkdir(parents=True, exist_ok=True)
    _file(home).write_text(json.dumps(items[:MAX_KEEP], ensure_ascii=False, indent=1), encoding="utf-8")


def remove(home: Path, vid: str) -> list[dict]:
    items = [x for x in load(home) if x.get("id") != vid]
    _save(home, items)
    return items


def build(url: str, today: date | None = None) -> dict:
    """링크 한 개 → 레퍼런스 카드(dict). 채널 평소는 자동 찾기와 같은 기준(surge.channel_baseline)."""
    from . import collect, surge
    vid = video_id(url)
    if not vid:
        raise ValueError("유튜브 영상 주소가 아니에요. 유튜브에서 영상의 '공유 → 복사'나 주소창 주소를 넣어 주세요.")
    today = today or date.today()
    clean = f"https://youtu.be/{vid}"
    v = collect.video_info(clean)
    up = v.get("upload_date")
    age = (today - date.fromisoformat(up)).days if up else None
    ref = {"id": vid, "title": v.get("title") or "(제목을 못 읽었어요)", "channel": v.get("channel") or "",
           "channel_id": v.get("channel_id") or "", "views": v.get("views"), "upload_date": up, "age": age,
           "duration": v.get("duration"), "url": clean, "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
           "source": SOURCE, "format": FORMAT, "added": today.isoformat()}
    if v.get("channel_id") and v.get("views") is not None:
        try:
            _, vids = collect.channel_videos(f"https://www.youtube.com/channel/{v['channel_id']}", 40, original_titles=False)
            base = surge.channel_baseline([x for x in vids if x.id != vid], today)
            if base > 0:
                ref["baseline"] = round(base)
                ref["ratio"] = round(v["views"] / base, 1)
        except Exception:  # noqa: BLE001 — 배수를 못 구해도 기획은 할 수 있다
            pass
    return ref


def add(url: str, home: Path, today: date | None = None) -> dict:
    ref = build(url, today)
    items = [ref] + [x for x in load(home) if x.get("id") != ref["id"]]
    _save(home, items)
    return ref
