"""유튜브 원본에서 짧은 장면 가져오기(인용). 대표 결정(2026-12-03):
- 장면당 최대 10초(10초 장면 여러 개는 가능), 한 영상(작업 폴더) 합계 60초, 같은 원본은 그 원본 길이의 10%까지.
- 음악·뮤직비디오·영화·드라마·방송사 예능·스포츠는 받지 않는다(유튜브 자동 저작권 검사에 거의 다 걸리는 종류).
- 출처(채널·제목)를 자동으로 붙이고, 무엇을 몇 초 썼는지 작업 폴더 '자료/인용기록.json'에 남긴다.
- 재사용 허용(크리에이티브 커먼즈) 영상인지도 읽어 알려 준다. 나머지는 '인용 범위로만'.
회원 동의 단계는 없다(대표 결정: 3번). 올리기 전에 유튜브 '확인' 단계로 저작권 문제를 먼저 보라고 안내한다."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

SCENE_MAX = 10.0
TOTAL_MAX = 60.0
SHARE_MAX = 0.10
LEDGER = "인용기록.json"

BLOCK_CATEGORIES = {"Music", "Film & Animation", "Sports"}
_BLOCK_TITLE = re.compile(r"official\s+(music\s+)?video|\bm/?v\b|뮤직\s*비디오|lyrics?|가사|full\s+movie|풀\s*버전|"
                          r"highlights?|하이라이트|trailer|예고편|\bep\.?\s*\d+|\d+\s*화\b", re.I)
# 방송사·영화·스포츠 리그 채널(이름에 들어 있으면): 원작자가 직접 신고하는 경우가 잦다
_BLOCK_CHANNELS = ["KBS", "MBC", "SBS", "JTBC", "tvN", "Mnet", "ENA", "TV조선", "TV CHOSUN", "채널A", "MBN", "EBS",
                   "CJ ENM", "TVING", "티빙", "Netflix", "넷플릭스", "Disney", "디즈니", "HBO", "Warner", "Universal",
                   "Paramount", "Sony Pictures", "ESPN", "NBA", "NFL", "FIFA", "UFC", "KBO", "K리그", "SPOTV", "쿠팡플레이",
                   "Coupang Play", "VEVO", "HYBE", "SMTOWN", "JYP", "YG ENTERTAINMENT", "1theK", "Stone Music"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def blocked_reason(info: dict) -> str | None:
    """받지 않는 종류면 그 이유(쉬운 말), 아니면 None."""
    cats = set(info.get("categories") or [])
    if cats & BLOCK_CATEGORIES:
        kind = {"Music": "음악", "Film & Animation": "영화·애니메이션", "Sports": "스포츠"}[sorted(cats & BLOCK_CATEGORIES)[0]]
        return f"{kind} 영상이라 받지 않아요(유튜브 자동 저작권 검사에 거의 다 걸려요)."
    if info.get("track") or info.get("artist") or info.get("album"):
        return "음악(곡 정보가 붙은 영상)이라 받지 않아요."
    title = _norm(info.get("title"))
    if _BLOCK_TITLE.search(title):
        return f"제목('{title[:40]}')을 보면 뮤직비디오·영화·방송 회차·하이라이트 영상이라 받지 않아요."
    ch = _norm(info.get("channel") or info.get("uploader"))
    for b in _BLOCK_CHANNELS:
        if re.search(r"(?<![A-Za-z])" + re.escape(b) + r"(?![A-Za-z])", ch, re.I):
            return f"방송사·영화사·리그 채널('{ch}') 영상이라 받지 않아요."
    return None


def license_of(info: dict) -> dict:
    lic = _norm(info.get("license"))
    cc = "creative commons" in lic.lower() or "크리에이티브 커먼즈" in lic
    return {"cc": cc, "text": "재사용 허용(크리에이티브 커먼즈) — 출처만 밝히면 돼요" if cc
            else "표준 유튜브 라이선스 — 출처를 밝히고 인용 범위(짧게, 내 설명이 중심)로만 쓰세요"}


def label_of(info: dict) -> str:
    ch = _norm(info.get("channel") or info.get("uploader")) or "유튜브"
    title = _norm(info.get("title"))
    if len(title) > 40:
        title = title[:39] + "…"
    return f"출처: {ch} · {title}" if title else f"출처: {ch}"


def ledger_path(folder: Path) -> Path:
    return Path(folder) / "자료" / LEDGER


def load_ledger(folder: Path) -> list[dict]:
    try:
        d = json.loads(ledger_path(folder).read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def used(folder: Path, url_id: str | None = None) -> float:
    return round(sum(float(x.get("sec", 0)) for x in load_ledger(folder) if url_id is None or x.get("id") == url_id), 1)


def check_limits(folder: Path, vid: str, sec: float, src_sec: float | None) -> str | None:
    """장면 길이·합계·원본 비율 제한. 넘으면 이유, 아니면 None."""
    if sec <= 0:
        return "끝 시간이 시작 시간보다 뒤여야 해요."
    if sec > SCENE_MAX + 1e-6:
        return f"한 장면은 최대 {SCENE_MAX:.0f}초예요({sec:.1f}초를 달라고 했어요). 필요하면 {SCENE_MAX:.0f}초 이하 장면 여러 개로 나눠 주세요."
    tot = used(folder)
    if tot + sec > TOTAL_MAX + 1e-6:
        return f"한 영상에 넣는 인용 장면은 합계 {TOTAL_MAX:.0f}초까지예요(지금 {tot:.0f}초 씀, 남은 {max(0, TOTAL_MAX - tot):.0f}초)."
    if src_sec:
        cap = float(src_sec) * SHARE_MAX
        same = used(folder, vid)
        if same + sec > cap + 1e-6:
            return (f"같은 원본은 원본 길이의 {int(SHARE_MAX * 100)}%({cap:.0f}초)까지만 쓸 수 있어요"
                    f"(이 원본에서 지금 {same:.0f}초 씀).")
    return None


def _safe(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|#%&{}$!\'@+`=]+', " ", _norm(s))
    return re.sub(r"\s+", "_", s).strip("_")[:30] or "원본"


def _mmss(t: float) -> str:
    t = int(round(t))
    return f"{t // 60:02d}{t % 60:02d}"


def fetch(url: str, start: float, end: float, folder: str | Path, log=lambda m: None, _ydl=None) -> dict:
    """원본 영상의 start~end초만(소리 포함) 작업 폴더 '자료'에 받는다. 제한·종류 검사를 먼저 한다."""
    from . import collect as C
    from . import video as V
    folder = Path(folder)
    start, end = float(start), float(end)
    sec = round(end - start, 2)
    YDL = _ydl or C.YoutubeDL
    with YDL({**C.BASE_OPTS}) as ydl:
        info = ydl.extract_info(url, download=False)
    why = blocked_reason(info)
    if why:
        return {"ok": False, "error": why}
    vid = str(info.get("id") or url)
    dur = info.get("duration")
    if dur and end > float(dur) + 0.5:
        return {"ok": False, "error": f"원본 길이는 {float(dur):.0f}초예요. 끝 시간을 그 안으로 주세요."}
    err = check_limits(folder, vid, sec, dur)
    if err:
        return {"ok": False, "error": err}
    dest = folder / "자료"
    dest.mkdir(parents=True, exist_ok=True)
    name = f"{_safe(info.get('title') or vid)}_{_mmss(start)}-{_mmss(end)}.mp4"
    out = dest / name
    from yt_dlp.utils import download_range_func
    last = None
    for pc in ([], ["tv", "web_safari"], ["mweb"]):
        opts = {**C.BASE_OPTS, "skip_download": False, "noplaylist": True,
                "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                "merge_output_format": "mp4", "ffmpeg_location": V.ffmpeg(),
                "download_ranges": download_range_func([], [(start, end)]), "force_keyframes_at_cuts": True,
                "outtmpl": str(dest / (out.stem + ".%(ext)s"))}
        if pc:
            opts["extractor_args"] = {"youtube": {"player_client": pc}}
        try:
            log(f"원본 {start:.0f}~{end:.0f}초 받는 중…")
            with YDL(opts) as ydl:
                ydl.extract_info(url, download=True)
            got = [f for f in dest.glob(out.stem + ".*") if not f.name.endswith((".part", ".ytdl"))]
            if got:
                if got[0] != out and got[0].suffix.lower() != ".mp4":
                    import subprocess
                    subprocess.run([V.ffmpeg(), "-y", "-loglevel", "error", "-i", str(got[0]), "-c", "copy", str(out)], check=True)
                    got[0].unlink(missing_ok=True)
                elif got[0] != out:
                    got[0].rename(out)
                break
        except Exception as e:  # noqa: BLE001
            last = e
    if not out.exists():
        return {"ok": False, "error": f"원본 장면을 받지 못했어요 ({str(last)[:150]})"}
    real = V._duration(out) or sec
    if real > SCENE_MAX + 1.0:  # 키프레임 때문에 길게 받아졌으면 잘라 맞춘다
        import subprocess
        tmp = out.with_suffix(".cut.mp4")
        subprocess.run([V.ffmpeg(), "-y", "-loglevel", "error", "-i", str(out), "-t", str(sec), "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "18", "-c:a", "aac", str(tmp)], check=True)
        tmp.replace(out)
        real = V._duration(out) or sec
    lic = license_of(info)
    entry = {"file": name, "id": vid, "url": info.get("webpage_url") or url, "title": _norm(info.get("title")),
             "channel": _norm(info.get("channel") or info.get("uploader")), "license": "cc" if lic["cc"] else "standard",
             "start": start, "end": end, "sec": round(min(real, sec + 0.5), 1), "source_sec": dur,
             "label": label_of(info), "at": time.strftime("%Y-%m-%d %H:%M")}
    led = [x for x in load_ledger(folder) if x.get("file") != name] + [entry]
    ledger_path(folder).write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "file": name, "seconds": entry["sec"], "label": entry["label"], "license": lic["text"],
            "used_total": used(folder), "left_total": round(max(0.0, TOTAL_MAX - used(folder)), 1)}


def sources_text(folder: Path, files: list[str] | None = None) -> list[str]:
    """유튜브 설명란에 넣을 출처 줄(쓴 장면만)."""
    out = []
    for x in load_ledger(folder):
        if files is not None and x.get("file") not in files:
            continue
        s, e = float(x.get("start", 0)), float(x.get("end", 0))
        out.append(f"{x.get('channel')} · {x.get('title')} ({int(s // 60)}:{int(s % 60):02d}~{int(e // 60)}:{int(e % 60):02d}) {x.get('url')}")
    return out


UPLOAD_CHECK = ("올리기 전에: 유튜브에 '일부 공개'나 '비공개'로 먼저 올리면 업로드 중 '확인' 단계에서 저작권 문제가 있는지 "
                "몇 분 안에 알려 줘요. 걸린 장면이 있으면 그 장면만 빼고 다시 만든 뒤 공개하세요(공개 전이라 경고가 쌓이지 않아요).")
