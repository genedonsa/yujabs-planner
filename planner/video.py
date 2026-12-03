"""영상 만들기 (롱폼): 촬영 폴더 하나 → 컷 편집 + 자막 + 강조 + 음량 → 최종.mp4, 자막.srt

유잡스 편집 스킬의 브루 명령문 규칙을 코드로 옮겼다.
- 무음 구간 삭제, 추임새(어·음·아, 망설임으로 쓰인 그·이제·뭐) 삭제
- 촬영 중 "다시"(NG 신호): 그 앞에서 끊긴 문장과 "다시"를 같이 삭제하고 다시 말한 문장을 남김
- 같은 문장을 바로 다시 말한 경우 앞 테이크 삭제
- 자막 한 줄 20자, 흰 글씨 + 검은 테두리, 숫자·금액은 노란색 강조
- 목소리 -15 LUFS
회원 컴퓨터에서만 돌아간다. 음성 받아쓰기 모델은 처음 한 번 자동으로 받는다.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from . import net

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi"}
FILLERS_ALWAYS = {"어", "음", "아", "어어", "음음", "으", "에"}
FILLERS_HESITATE = {"그", "이제", "뭐", "그니까", "약간", "막"}
MODEL_DIR = Path.home() / "유잡스 기획" / "models"

STYLES = {
    "유잡스 기본": {"cut_fillers": True, "cut_ng": True, "cut_repeats": True, "max_gap": 0.25,
                 "sub_color": "&H00FFFFFF", "em_color": "&H0000D2FF", "outline": 5, "box": False,
                 "font": "Black Han Sans", "size": 64, "loudness": -15},
    "깔끔 자막": {"cut_fillers": False, "cut_ng": True, "cut_repeats": False, "max_gap": 0.45,
              "sub_color": "&H00FFFFFF", "em_color": "&H00FFFFFF", "outline": 0, "box": True,
              "font": "Black Han Sans", "size": 54, "loudness": -15},
}


@dataclass
class W:
    s: float
    e: float
    t: str
    seg: int
    sp: bool = True  # 앞에 띄어쓰기가 있는 낱말인지 ('방법'+'을'처럼 붙는 조각은 False)


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: list[str], log: Callable[[str], None] | None = None) -> None:
    flags = 0x08000000 if sys.platform == "win32" else 0  # 윈도우: 검은 창 안 띄우기
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=flags)
    if p.returncode != 0:
        err = p.stderr or ""
        try:  # 전체 기록은 파일로 (문의할 때 보내 달라고 할 수 있게)
            (Path.home() / "유잡스 기획").mkdir(exist_ok=True)
            (Path.home() / "유잡스 기획" / "영상오류.txt").write_text(" ".join(args) + "\n\n" + err, encoding="utf-8")
        except OSError:
            pass
        lines = [l for l in err.splitlines() if ("rror" in l or "Invalid" in l or "No such" in l) and len(l) < 300]
        raise RuntimeError("영상 처리 중 오류: " + (" / ".join(lines[-3:]) or err[-300:]))


def _duration(path: Path) -> float:
    p = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=0x08000000 if sys.platform == "win32" else 0)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", p.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


# ---------- 색: 아이폰 HDR(HLG) 촬영본을 일반 영상 색으로 ----------
_FILTERS: dict[str, bool] = {}


def _has_filter(name: str) -> bool:
    if name not in _FILTERS:
        p = subprocess.run([ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=0x08000000 if sys.platform == "win32" else 0)
        _FILTERS.update({ln.split()[1]: True for ln in p.stdout.splitlines() if len(ln.split()) > 2})
        _FILTERS.setdefault(name, False)
    return _FILTERS.get(name, False)


def _hdr(path: Path) -> str | None:
    """아이폰은 기본이 HDR(HLG) 촬영이다. 그대로 일반 영상으로 바꾸면 색이 하얗게 바래 보인다(실사용 점검에서 발견)."""
    p = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=0x08000000 if sys.platform == "win32" else 0)
    v = next((l for l in p.stderr.splitlines() if "Video:" in l), "")
    if "arib-std-b67" in v:
        return "hlg"
    if "smpte2084" in v:
        return "pq"
    return None


def out_fps(*paths: Path) -> int:
    """완성본 프레임 수: 촬영본이 50프레임 이상(아이폰 60프레임 등)이면 60, 아니면 30.
    60프레임 촬영본을 30으로 뽑으면 움직임이 뚝뚝 끊겨 보인다(대표 점검에서 발견)."""
    best = 0.0
    for p in paths:
        r = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(p)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=0x08000000 if sys.platform == "win32" else 0)
        v = next((l for l in r.stderr.splitlines() if "Video:" in l), "")
        m = re.search(r"([\d.]+) fps", v) or re.search(r"([\d.]+) tbr", v)
        if m:
            best = max(best, float(m[1]))
    return 60 if best >= 49 else 30


def tone(path: Path) -> str:
    """HDR이면 일반 화면 색으로 맞추는 필터(끝에 쉼표). hable·기준 흰색 203: 브루 내보내기와 밝기·대비·색온도가 거의 같다
    (인도소년 촬영본: 밝기 107 vs 109, 대비 72 vs 72, 색온도 9.0 vs 8.7). zscale이 없는 ffmpeg면 비슷하게 맞춘 값."""
    kind = _hdr(path)
    if not kind:
        return ""
    if _has_filter("zscale") and _has_filter("tonemap"):
        return ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")
    return "format=yuv420p,eq=gamma=0.8:contrast=0.87,colorbalance=rm=0.08:bm=-0.08:rh=0.02:bh=-0.02,"


# ---------- 1. 받아쓰기 ----------
HINT_WORDS: list[str] = []  # 이번 영상 받아쓰기에 더 알려 줄 낱말(기획안의 고유명사 등, make()가 채움)


def transcribe(audio: Path, model_size: str, log: Callable[[str], None], language: str | None = "ko") -> list[W]:
    from faster_whisper import WhisperModel
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    log("음성 받아쓰기 모델 준비 중… (처음 한 번은 몇 분 걸려요)")
    model = WhisperModel(model_size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
    # 소리 파일은 직접 읽어 넘긴다(받아쓰기 라이브러리의 소리 읽기 부분이 PyAV 새 버전과 맞지 않음)
    import wave
    import numpy as np
    with wave.open(str(audio), "rb") as wf:
        pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    # 고친 말을 받아쓰기 모델에 미리 알려 주는 방식(hotwords)은 쓰지 않는다: 대표 촬영본으로 재 보니
    # 없는 말을 되풀이해 적었다('영상을 상을 올렸던', '사람이 쓴 글을 사람이 쓴 글의'). 받아쓴 뒤 사전으로만 고친다.
    segs, info = model.transcribe(pcm, language=language, word_timestamps=True, vad_filter=False,
                                  condition_on_previous_text=False)
    words: list[W] = []
    try:
        from . import fixdict
        _d = fixdict.load()
        _fixd = (lambda t: fixdict.apply_word(t, _d)) if _d else (lambda t: t)
    except Exception:  # noqa: BLE001
        _fixd = lambda t: t  # noqa: E731
    for i, sg in enumerate(segs):
        for j, w in enumerate(sg.words or []):
            t = w.word.strip()
            if t:
                t = _fixd(t)
                words.append(W(float(w.start), float(w.end), t, i, j == 0 or w.word[:1] == " "))
        if i % 10 == 0:
            tot = len(pcm) / 16000
            log(f"받아쓰는 중… {int(sg.end // 60)}분 {int(sg.end % 60)}초 / 전체 {int(tot // 60)}분 {int(tot % 60)}초 ({min(99, int(sg.end / max(tot, 1) * 100))}%)")
    return words


# ---------- 2. 무엇을 자를지 ----------
def _bare(t: str) -> str:
    return re.sub(r"[^\w가-힣]", "", t)


# 강조로 일부러 두 번 말하는 낱말(지우지 않음)
REDUP_OK = {"진짜", "정말", "너무", "아주", "계속", "점점", "많이", "빨리", "천천히", "하나", "자꾸", "얼른", "잘", "또", "네", "예", "응", "그래", "어서", "오래"}


_CONFIRM: list[dict] = []  # choose()가 자동으로 지우지 않고 '확인받을 곳'으로 넘긴 것(낱말 번호 a=앞 테이크 첫 낱말, b=다시 말한 첫 낱말)
_REACT_NEXT_GAP = 0.5


def _is_reaction(words: list, i: int, gb: float, ga: float) -> bool:
    """'아'·'어'가 리액션(말 첫머리에서 짧게, 바로 뒤에 말이 이어지거나 ?·!로 끝남)인지.
    '어…'처럼 늘어지거나(0.6초+, 말줄임표) 문장 한가운데서 쉬며 고르는 소리는 머뭇거림으로 본다."""
    w = words[i]
    t = w.t.strip()
    if "..." in t or "…" in t or (w.e - w.s) > 0.6:
        return False
    first = i == 0 or gb >= 0.25 or bool(re.search(r"[.?!]$", words[i - 1].t.strip()))
    if not first:
        return False
    return bool(re.search(r"[?!,]$", t)) or ga <= _REACT_NEXT_GAP


_SOFT_DROP: set[int] = set()
_SOFT_SKIPPED: list[dict] = []  # 바로 이은 같은 말인데 자를 틈이 없어 남긴 곳(speech_intervals) — 확인받을 곳으로 넘긴다  # choose()가 '바로 이은 같은 말'로만 지운 낱말(id) — 소리 경계가 확실할 때만 자른다


def choose(words: list[W], st: dict) -> list[W]:
    _CONFIRM.clear()
    n = len(words)
    drop = [False] * n
    gap_before = [words[i].s - words[i - 1].e if i else 9.0 for i in range(n)]
    gap_after = [words[i + 1].s - words[i].e if i + 1 < n else 9.0 for i in range(n)]
    if st["cut_fillers"]:
        for i, w in enumerate(words):
            b = _bare(w.t)
            if b in FILLERS_ALWAYS:
                if st.get("keep_reactions") and _is_reaction(words, i, gap_before[i], gap_after[i]):
                    continue  # 레퍼런스가 '아 진짜?', '어? 이거 뭐야' 같은 리액션을 살린 편집이면 남긴다
                drop[i] = True
            elif b in FILLERS_HESITATE and (gap_after[i] > 0.3 or gap_before[i] > 0.5):
                drop[i] = True
    if st["cut_ng"]:
        last_ng = -1  # 바로 앞 '다시'(연달아 여러 번 다시 말할 때, 앞에서 이미 고쳐 말한 부분까지 거슬러 지우지 않게)
        for i, w in enumerate(words):
            if _bare(w.t) == "다시":
                nxt = _bare(words[i + 1].t) if i + 1 < n else ""
                if nxt in {"한번", "한", "처음", "말해", "말씀"}:
                    continue
                # '다시' 뒤에 다시 말한 몇 낱말이 바로 앞(25낱말 안)의 어느 자리와 비슷하면 거기서부터 다시 찍은 것.
                # 첫 낱말만 바뀌는 경우('그러니까 그 수요를…' → '그래서 그 수요를…')도 잡도록 몇 낱말을 묶어서 비교
                m_hit = _restart_at(words, i)
                # 받아쓰기는 쉼을 앞 낱말 길이에 붙이므로 '다시'가 길게(0.7초+) 잡히면 쉼이 있었던 것
                paused = gap_before[i] >= 0.6 or gap_after[i] >= 0.3 or (w.e - w.s) >= 0.7 \
                    or (i and words[i - 1].e - words[i - 1].s >= 1.0)
                if m_hit is None and not paused:
                    continue  # 문장 안에서 뜻으로 쓴 '다시'
                if m_hit is not None:
                    j = m_hit
                else:
                    # 끊긴 문장의 시작까지만 거슬러 올라감: 긴 쉼(0.7초)이나 앞 문장 끝('~다.', '~요?')에서 멈추고 최대 15낱말
                    # (예전엔 40낱말까지 가서, 대표 촬영본에서 멀쩡한 앞 문장 13초를 같이 지웠다)
                    j = i - 1
                    while j > 0 and gap_before[j] < 0.7 and i - j < 15 and not re.search(r"[.?!]$", words[j - 1].t) \
                            and not (j < i - 1 and _CLAUSE_END.search(words[j - 1].t) and _bare(words[j - 1].t) not in _CONJ):
                        j -= 1
                    # (이어지는 말 '~해서·~다면·~는데'에서도 멈춤: '상품력을 강화해서 안 팔리고는 못백이게 만들 다시 어떻게 하면…'
                    #  에서 '강화해서'까지는 남기고 고쳐 말한 뒷부분만 지운다 — 대표 촬영본 사람 편집과 같게)
                j = max(j, last_ng + 1)
                for k in range(max(j, 0), i + 1):
                    drop[k] = True
                last_ng = i
    if st["cut_repeats"]:
        # 같은 말을 바로 이어서 두 번('미스터 비스트가 미스터 비스트가', '이 영상의 이 영상의', '본질 본질적인'): 앞의 것을 지움
        # (글자로만 찾은 것이라, 소리에서 자를 자리가 말소리 한가운데면 speech_intervals가 지우지 않고 남긴다)
        soft = _SOFT_DROP
        soft.clear()
        alive = [i for i in range(n) if not drop[i]]
        for L in (6, 5, 4, 3, 2, 1):
            q = 0
            while q + 2 * L <= len(alive):
                A = [alive[q + k] for k in range(L)]
                B = [alive[q + L + k] for k in range(L)]
                ta = "".join(_bare(words[k].t) for k in A)
                tb = "".join(_bare(words[k].t) for k in B)
                gap_ok = words[B[0]].s - words[A[-1]].e < 1.5
                if L == 1:
                    same = len(ta) >= 2 and ta not in REDUP_OK and (ta == tb or (len(tb) > len(ta) and tb.startswith(ta)))
                    same = same and (len(ta) >= 3 or tb.startswith(ta) and ta != tb)
                else:
                    # 받아쓰기가 두 번째를 조금 다르게 적어도('높이에 재방을 싹해 | 터높이에 재방을 싹해', '세계 사람들이 온 | 세계 사람들이 올')
                    # 낱말이 거의 다 같으면 같은 말 두 번으로 본다(가상 원본 점검 261203)
                    def _eq(u, v):
                        return u == v or (min(len(u), len(v)) >= 2 and (u.endswith(v) or v.endswith(u)))
                    m = sum(1 for x, y in zip(A, B) if _eq(_bare(words[x].t), _bare(words[y].t)))
                    from difflib import SequenceMatcher as _SM
                    same = len(ta) >= 4 and (ta == tb or (m == L if L == 2 else (m >= L - 1 and _SM(None, ta, tb).ratio() >= 0.75)))
                if gap_ok and same and not any(drop[k] for k in A):
                    if st.get("repeat_policy") == "confirm" and words[B[0]].s - words[A[-1]].e < 0.35:
                        # 레퍼런스에 바로 이어 같은 말을 한 곳이 남아 있는 편집(브이로그 대화 맞장구·레시피 '살짝 살짝'):
                        # 쉬지 않고 바로 되풀이한 것은 강조일 수 있어 자동으로 지우지 않고 확인받는다
                        _CONFIRM.append({"kind": "같은 말 두 번", "a": A[0], "b": B[0]})
                        q += L
                        continue
                    for k in A:
                        drop[k] = True
                        soft.add(id(words[k]))
                    alive = [i for i in alive if not drop[i]]
                    continue
                q += 1
        # 쉼(0.7초 이상)으로 나눈 문장 단위로, 바로 다음 문장이 같은 말로 시작하면 앞 테이크 삭제
        sents, cur = [], []
        for i in range(n):
            # 쉼 또는 '다시'(지운 것) 바로 뒤에서 문장을 나눈다('…만들 다시 어떻게 하면 안 사고 못백이지? [쉼] 어떻게 하면 다시 …')
            if cur and (gap_before[i] >= 0.7 or (drop[i - 1] and _bare(words[i - 1].t) == "다시")):
                sents.append(cur)
                cur = []
            cur.append(i)
        if cur:
            sents.append(cur)
        for si, a in enumerate(sents[:-1]):
            # 다음 문장이 통째로 지워졌으면(NG만 있던 문장) 그다음 남은 문장과 비교
            b = next((x for x in sents[si + 1:si + 7] if any(not drop[k] for k in x)), sents[si + 1])
            ta = "".join(_bare(words[k].t) for k in a if not drop[k])
            tb = "".join(_bare(words[k].t) for k in b if not drop[k])
            if len(ta) >= 4 and len(tb) >= len(ta) * 0.6 and SequenceMatcher(None, ta, tb[:len(ta) + 4]).ratio() > 0.75:
                for k in a:
                    drop[k] = True
            elif len(ta) >= 2 and tb.startswith(ta) and len(tb) > len(ta):
                for k in a:  # 한두 낱말만 말하고 멈췄다가 같은 말로 다시 시작('어떻게 … 어떻게 하면')
                    drop[k] = True
            else:
                # 앞 문장을 끝맺은 뒤 새 문장을 몇 낱말 꺼냈다가 멈추고, 같은 첫 낱말로 다시 시작한 경우
                # ('…많으실 텐데요 오늘은 전 세계 1위 [쉼] 오늘은 미스터비스트가…' → '오늘은 전 세계 1위'만 지움)
                cut = None
                for q in range(len(a) - 1, 0, -1):
                    if _SENT_END.search(words[a[q - 1]].t):
                        cut = q
                        break
                whole = cut is None  # 문장 첫머리부터 꺼냈다가 멈춘 경우(앞 문장과 쉼으로 떨어져 있음): 다시 말한 것과 비슷할 때만
                if whole:
                    cut = 0
                tail = [k for k in a[cut:] if not drop[k]]
                first_b = next((_bare(words[k].t) for k in b if not drop[k]), "")
                tt = "".join(_bare(words[k].t) for k in tail)
                # 꺼낸 말이 길어도(대표 촬영본: '오늘은 전 세계 1위 유튜버 미스터비스트가 … 활용하는지도' 10낱말) 다시 말한 것과 비슷하면 같은 테이크
                alike = len(tail) <= 15 and SequenceMatcher(None, tt, tb[:len(tt) + 4]).ratio() >= 0.6
                if tail and ((len(tail) <= 6 and not whole) or alike) and len(_bare(words[tail[0]].t)) >= 2 and _bare(words[tail[0]].t) == first_b \
                        and not _SENT_END.search(words[tail[-1]].t):
                    for k in tail:
                        drop[k] = True
    return [w for i, w in enumerate(words) if not drop[i]]


_CLAUSE_END = re.compile(r"(해서|어서|아서|워서|해가지고|하고|으면|다면|는데|은데|지만|거나|니까)[,]?$")
_CONJ = {"그리고", "그래서", "그러면", "그런데", "근데", "그러니까", "그니까", "하지만", "그래가지고"}
_SENT_END = re.compile(r"([.?!]|(요|다|죠|까|네요|군요|니다))[.?!,]?$")


def _restart_at(words: list[W], i: int) -> int | None:
    """'다시'(i번째) 뒤에 다시 말한 낱말들과 가장 비슷하게 시작하는 앞 자리. 없으면 None."""
    n = len(words)
    after = []
    for k in range(i + 1, min(i + 8, n)):
        b = _bare(words[k].t)
        if b == "다시":  # 다음 '다시' 앞까지만(연달아 다시 말한 경우)
            break
        if b not in FILLERS_ALWAYS:
            after.append(b)
    after = after[:4]
    if len("".join(after)) < 3:
        return None
    best, at = 0.0, None
    # 앞쪽 낱말(추임새 '아·어'는 빼고 — '이렇게 아 다시 이렇게'에서 '이렇게아'로 비교하면 못 찾았다)
    prev = [k for k in range(max(i - 26, 0), i) if _bare(words[k].t) not in FILLERS_ALWAYS and _bare(words[k].t) != "다시"]
    for pi in range(len(prev) - 1, -1, -1):
        m = prev[pi]
        for shift in (0, 1):  # shift=1: 첫 낱말이 바뀐 경우, 두 번째 낱말부터 맞춰 보기
            for L in (4, 3, 2):  # 다시 말한 앞 몇 낱말만 비교(뒤는 새로 이어지는 말이라 다를 수 있다)
                r = after[shift:shift + L]
                if len(r) < 2 or len(r) < L or (len(r) == 2 and len("".join(r)) < 5):
                    continue
                for extra in (0, 1):  # 처음 말할 때 낱말 하나가 더 있었던 경우('여기서 이제 핵심은' → '여기서 핵심은')
                    seg = prev[pi:pi + len(r) + extra]
                    cand = "".join(_bare(words[k].t) for k in seg)
                    rj = "".join(r)
                    if pi + len(r) > len(prev) and len(cand) >= 2:
                        # '다시' 바로 앞에서 말이 끊긴 경우: 처음 말한 조각이 다시 말한 것의 앞부분('이렇게 아 다시 이렇게 최종')
                        rj = rj[:len(cand) + 1]
                    ratio = SequenceMatcher(None, rj, cand).ratio()
                    start = prev[pi - 1] if shift and pi > 0 else m
                    if shift and pi >= 2 and _bare(words[prev[pi - 2]].t) == after[0]:
                        # 첫 낱말은 같고 그 뒤에 낱말 하나가 더 있었던 것('여기서 이제 핵심은' → '여기서 핵심은'): 같은 첫 낱말부터 지운다
                        start = prev[pi - 2]
                    if ratio > best + 1e-6:
                        best, at = ratio, start
    if best < 0.8 and len(after) == 1 and len(after[0]) >= 2:  # 다시 말한 낱말이 하나뿐(바로 뒤가 또 '다시'): 같은 낱말이 바로 앞에 있으면
        for pi in range(len(prev) - 1, max(len(prev) - 4, -1), -1):
            if _bare(words[prev[pi]].t) == after[0]:
                return prev[pi]
    return at if best >= 0.8 else None


def _levels(db):
    """바닥 소음(하위 10%)과 말소리(상위 5%) 크기. 완전한 무음(디지털 0, -90dB 아래)은 빼고 잰다:
    음소거·편집으로 생긴 0이 많으면 바닥이 -180dB로 잡혀 숨·방 소음까지 전부 '말소리'로 보던 문제(가상 원본 점검에서 발견)."""
    import numpy as np
    live = db[db > -90]
    if len(live) < max(10, len(db) // 20):
        return float(np.percentile(db, 10)), float(np.percentile(db, 95))
    floor, loud = float(np.percentile(live, 10)), float(np.percentile(live, 95))
    if loud - floor < 15 and len(live) < len(db) * 0.95:  # 0 아닌 곳이 거의 다 말소리뿐이면(조용한 곳이 전부 0) 바닥을 낮춰 잡는다
        floor = max(-90.0, loud - 40.0)
    return floor, loud


def silences(wav: Path, min_len: float = 0.35) -> list[tuple[float, float]]:
    """소리에서 직접 찾은 무음 구간. 받아쓰기 시간은 쉼을 낱말에 붙여 버려서 이걸로 잘라야 한다.
    무음 기준은 그 영상의 소리 크기에 맞춘다: 바닥 소음(하위 10%)과 말소리(상위 5%) 사이 30% 지점.
    (고정 -35dB였을 때, 작게 녹음된 아이폰 촬영본에서 말소리 대부분을 무음으로 보고 잘라 냈다 — 대표 점검에서 발견)"""
    import wave
    import numpy as np
    try:
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except (OSError, wave.Error):
        return []
    hop = max(1, int(sr * 0.02))
    n = len(x) // hop
    if n < 10:
        return []
    db = 20 * np.log10(np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-9)
    floor, loud = _levels(db)
    th = floor + 0.3 * max(loud - floor, 12.0)
    quiet = db < th
    out, i = [], 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.02 >= min_len:
                out.append((round(i * 0.02, 3), round(j * 0.02, 3)))
            i = j
        else:
            i += 1
    return out


def intervals(kept: list[W], st: dict, total: float, pad: float = 0.08,
              sil: list[tuple[float, float]] | None = None, dropped: list[W] | None = None) -> list[tuple[float, float]]:
    """남길 구간. 낱말 사이는 1초까지 이어 붙이고(받아쓰기 낱말 시간이 자주 어긋나서, 그걸로 자르면 말이 잘린다),
    실제로 지울 말(추임새·NG)이 끼어 있을 때만 끊는다. 쉼은 소리로 찾은 무음으로 줄인다."""
    holes = sorted(((w.s + w.e) / 2) for w in dropped or [])
    out: list[list[float]] = []
    import bisect
    for w in kept:
        s, e = max(0.0, w.s - pad), min(total, w.e + pad)
        if out:
            gap = s - out[-1][1]
            k = bisect.bisect_left(holes, out[-1][1] - pad)
            cut_word = k < len(holes) and holes[k] < s + pad
            if gap <= st["max_gap"] or (gap <= 1.0 and not cut_word and dropped is not None):
                out[-1][1] = max(out[-1][1], e)
                continue
        out.append([s, e])
    # 남긴 구간 안의 긴 무음(0.45초 넘게)을 뺀다. 앞뒤로 숨 쉴 틈(각 0.15초)은 남겨 말이 자연스럽게 이어지게
    keep = max(0.15, st["max_gap"] / 2)
    for a, b in sil or []:
        if b - a <= max(st["max_gap"] + 0.1, 0.45):
            continue
        ca, cb = a + keep, b - keep
        nxt: list[list[float]] = []
        for s, e in out:
            if cb <= s or ca >= e:
                nxt.append([s, e])
                continue
            if ca > s:
                nxt.append([s, ca])
            if cb < e:
                nxt.append([cb, e])
        out = nxt
    return [(round(a, 3), round(b, 3)) for a, b in out if b - a > 0.12]


def _db10(wav: Path):
    """10ms마다 소리 크기(dB). 읽지 못하면 None."""
    import wave
    import numpy as np
    try:
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except (OSError, wave.Error):
        return None
    h = max(1, int(sr * 0.01))
    n = len(x) // h
    if n < 50:
        return None
    return 20 * np.log10(np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1)) + 1e-9)


def _quiet_at(db, t: float, lo: float, hi: float) -> float:
    """t 근처(t+lo ~ t+hi)에서 소리가 가장 작은 10ms 지점. 자르는 자리를 말소리가 아니라 골짜기에 맞춘다."""
    import numpy as np
    n = len(db)
    a, b = max(0, int((t + lo) * 100)), min(n - 1, int((t + hi) * 100))
    if b <= a:
        return t
    return (a + int(np.argmin(db[a:b + 1]))) / 100.0


def _edge_fix(db, voice, a: float, b: float, words=None) -> tuple[float, float]:
    """자르는 구간 [a, b]의 양 끝을 실제 말소리로 다시 맞춘다(대표 점검 261203).
    - 말끝 보호: a가 말소리 한가운데면 그 말이 끝나는 곳까지(0.35초 안) 남긴다('있죠'→'있', '좋겠습니다'→'좋겠습니').
    - 남은 조각 지우기: b 뒤 짧은 말소리 덩어리(0.45초 미만) 다음에 쉼이 있고, 받아쓰기가 다음 낱말을 그 쉼 너머까지 늘여 적었으면
      그 덩어리는 지울 말의 끝('다시', '…야')이라 쉼 끝까지 함께 자른다."""
    n = len(voice)
    i = int(a * 100)
    if 0 <= i < n and voice[i]:
        j = i
        while j < n and j - i <= 35 and (voice[j] or voice[min(n - 1, j + 1)] or voice[min(n - 1, j + 2)]):
            j += 1
        if j - i <= 35 and j < b * 100 - 5:
            a = j / 100.0
    k = int(b * 100)
    if 0 <= k < n and words is not None:
        m = k
        while m < n and m - k < 45 and not voice[m]:
            m += 1
        c0 = m
        while m < n and m - k < 45 and voice[m]:
            m += 1
        g0 = m
        while m < n and not voice[m] and m - g0 < 60:
            m += 1
        gap = m - g0
        if c0 < g0 and g0 - c0 < 45 and gap >= 7 and m < n:
            st = next((w for w in words if b - 0.15 <= float(w[0]) <= g0 / 100.0), None)
            if st is not None and float(st[1]) > m / 100.0 - 0.02:
                b = max(b, m / 100.0 - 0.04)
    return a, b


def _syl(t: str) -> int:
    return max(1, len(_bare(t)))


def confirm_items(words: list, confirm: list[dict], wav: Path, start: int = 0) -> list[dict]:
    """choose()가 자동으로 지우지 않고 넘긴 곳(바로 되풀이한 말 — 레퍼런스가 이런 반복을 살린 편집일 때)을
    hidden_repeats와 같은 모양 {id, s, e, heard, written, kind}로. s~e = 앞 테이크(소리 골짜기에 맞춤)."""
    db = _db10(wav)
    out = []
    for c in confirm:
        a, b = int(c["a"]), int(c["b"])
        if not (0 <= a < b < len(words)):
            continue
        s0, e0 = float(words[a].s), float(words[b].s)
        if db is not None:
            s0, e0 = _quiet_at(db, s0, -0.12, 0.05), _quiet_at(db, e0, -0.12, 0.05)
        if e0 - s0 < 0.15:
            continue
        txt = " ".join(w.t for w in words[a:min(len(words), b + (b - a))])
        out.append({"id": f"R{start + len(out) + 1}", "s": round(s0, 2), "e": round(e0, 2), "heard": txt, "written": txt,
                    "kind": c.get("kind", "같은 말 두 번"), "why": "레퍼런스가 바로 되풀이한 말을 살리는 편집이라 자동으로 지우지 않았어요"})
    return out


def hidden_repeats(words: list, wav: Path, model_size: str = "small", log: Callable[[str], None] = lambda m: None,
                   limit: int = 80) -> list[dict]:
    """받아쓰기가 '같은 말 두 번'을 한 낱말로 뭉쳐 적은 곳 찾기(대표 점검 261203: '사람의 쓴 글을 사람의 쓴 글의'가
    '양을' 한 낱말 2.8초로 적혀 놓쳤다). 소리 길이에 비해 너무 긴 낱말이 있으면 그 앞뒤만 떼어 다시 받아쓰고,
    거기서 같은 말이 되풀이되면 '확인할 곳'으로 돌려준다(자동으로 지우지 않음 — 강조 반복일 수도 있어서 회원에게 확인).
    words: [(s, e, t), ...]. 돌려주는 것: [{id, s, e(지울 앞 테이크), heard, written}]"""
    import numpy as np
    import wave
    sus = [i for i, w in enumerate(words) if (float(w[1]) - float(w[0])) >= 0.75 and (float(w[1]) - float(w[0])) / _syl(str(w[2])) > 0.45]
    try:  # 낱말 안에 0.3초 넘는 쉼이 들어 있으면(머뭇거린 첫 말 뒤 쉼을 한 낱말로 적은 경우) 그것도 다시 듣는다
        db = _db10(wav)
        fl, ld = _levels(db)
        vm = db > fl + 0.30 * max(ld - fl, 12.0)
        for i, w in enumerate(words):
            a, b = int(float(w[0]) * 100), int(float(w[1]) * 100)
            run = best = 0
            for v in vm[a:b]:
                run = 0 if v else run + 1
                best = max(best, run)
            if best >= 30 and i not in sus:
                sus.append(i)
        sus.sort()
    except Exception:  # noqa: BLE001
        pass
    if not sus:
        return []
    try:
        from faster_whisper import WhisperModel
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        model = WhisperModel(model_size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
    except Exception:  # noqa: BLE001
        return []
    out, seen = [], set()
    for i in sus[:limit]:
        a = max(0.0, float(words[max(0, i - 3)][0]) - 0.1)
        b = float(words[i][1]) + 0.2
        try:
            segs, _ = model.transcribe(x[int(a * sr):int(b * sr)], language="ko", word_timestamps=True,
                                       condition_on_previous_text=False, vad_filter=False)
            nw = [(a + float(w.start), a + float(w.end), w.word.strip()) for sg in segs for w in (sg.words or []) if w.word.strip()]
        except Exception:  # noqa: BLE001
            continue
        tok = [_bare(w[2]) for w in nw]
        old = [_bare(str(w[2])) for w in words[max(0, i - 3):i + 1]]
        hit = None
        for k in (3, 2, 1):
            for p in range(len(tok) - k):
                q = p + k
                for gap in (0, 1):
                    r = q + gap
                    if r + k > len(tok):
                        continue
                    A, B = tok[p:q], tok[r:r + k]
                    same = sum(len(u) for u in A) >= 2 and all(u == v or (len(u) >= 2 and u[:-1] == v[:-1]) for u, v in zip(A, B))
                    if same and "".join(A) not in "".join(old[:-1]):
                        hit = (p, r)
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            p, r = hit
            s0, e0 = round(nw[p][0], 2), round(nw[r][0], 2)
            key = (round(s0, 1), round(e0, 1))
            if key in seen or e0 - s0 < 0.2:
                continue
            seen.add(key)
            out.append({"id": f"R{len(out) + 1}", "s": s0, "e": e0, "kind": "같은 말 두 번", "heard": " ".join(w[2] for w in nw),
                        "written": " ".join(str(w[2]) for w in words[max(0, i - 3):i + 1])})
            log(f"같은 말 두 번 의심: {out[-1]['heard'][:40]}")
    return out


def speech_intervals(words: list[W], kept: list[W], st: dict, total: float, wav: Path) -> list[tuple[float, float]] | None:
    """남길 구간을 '소리'로 정한다 (대표 촬영본 실측: 낱말 시간으로 자르면 컷 9%가 문장 끝 '다·요'를 먹었다).
    - 지울 것: choose()가 고른 추임새·NG·반복. 단 추임새는 앞뒤가 조용할 때만(붙어 있으면 자르면 앞뒤 말도 잘림)
    - 쉼: 말소리가 없는 곳만, 원래 길이에 비례해 줄인다(일률 0.3초가 아니라)
    - 받아쓰기에 낱말이 없어도 말소리가 있으면 남긴다
    소리를 읽지 못하면 None (예전 방식으로)."""
    import numpy as np
    _SOFT_SKIPPED.clear()
    db = _db10(wav)
    if db is None:
        return None
    n = len(db)
    floor, loud = _levels(db)
    rng = max(loud - floor, 12.0)
    voice = db > floor + 0.30 * rng
    tail = db > floor + 0.12 * rng  # 말끝·숨처럼 약한 소리까지
    kid = {id(w) for w in kept}
    drop = []
    for w in words:
        if id(w) in kid:
            continue
        b = _bare(w.t)
        if b in FILLERS_ALWAYS or b in FILLERS_HESITATE:
            a0, a1 = int(w.s * 100), int(w.e * 100)
            pre = tail[max(0, a0 - 8):a0].mean() if a0 > 0 else 0.0
            post = tail[a1:a1 + 8].mean() if a1 < n else 0.0
            if pre > 0.5 and post > 0.5:
                continue  # 앞뒤 말에 붙은 추임새: 남긴다
        drop.append(w)
    cuts = []
    def _is_voice(t):
        k = min(n - 1, max(0, int(t * 100)))
        return bool(voice[k])
    # 붙어 있는 지울 낱말은 한 덩어리로(덩어리 안쪽 경계를 따로 찾으면 사이에 말 조각이 남는다)
    pos = {id(w): i for i, w in enumerate(words)}
    runs: list[list[W]] = []
    for w in drop:
        if runs and pos[id(w)] == pos[id(runs[-1][-1])] + 1:
            runs[-1].append(w)
        else:
            runs.append([w])
    for run in runs:
        w0, w1 = run[0], run[-1]
        a, b = _quiet_at(db, w0.s, -0.12, 0.05), _quiet_at(db, w1.e, -0.05, 0.15)
        # 받아쓰기 시간이 말소리 한가운데를 가리키면(앞뒤 낱말과 경계가 번진 경우) 지울 낱말 안쪽으로 골짜기를 더 찾아
        # 이웃 낱말의 끝·첫소리를 먹지 않게 한다(가상 원본 점검: '왜 [ai 시대에] ai 시대에'에서 '왜' 끝이 잘림)
        if _is_voice(a):
            a2 = _quiet_at(db, w0.s, -0.12, 0.6 * max(0.0, w0.e - w0.s))
            if not _is_voice(a2):
                a = a2
        if _is_voice(b):
            b2 = _quiet_at(db, w1.e, -0.6 * max(0.0, w1.e - w1.s), 0.15)
            if not _is_voice(b2):
                b = b2
        if all(id(w) in _SOFT_DROP for w in run) and (_is_voice(a) or _is_voice(b)):
            # 쉬지 않고 바로 다시 말한 같은 말: 경계를 조금 넓게(±0.15초) 찾아 소리가 가장 작아지는 곳에서 자른다.
            # 그래도 말소리 한가운데(소리가 절반 넘게 큼)면 앞뒤 말을 먹느니 남긴다(가상 원본 점검 261203: 그냥 남겨서
            # '신발장인데 어차피 비오거나 신발장인데 어차피'가 그대로 나갔다 — PD 검수가 다시 알려 준다)
            a2 = _quiet_at(db, w0.s, -0.15, 0.15) if _is_voice(a) else a
            b2 = _quiet_at(db, w1.e, -0.15, 0.15) if _is_voice(b) else b
            mid = floor + 0.5 * rng
            if db[min(n - 1, int(a2 * 100))] < mid and db[min(n - 1, int(b2 * 100))] < mid:
                a, b = a2, b2
            else:
                # 쉬지 않고 이어 말해 자를 틈이 없음 → 그냥 남기지 말고 '확인받을 곳'에 올린다(가상 원본 점검: 조용히 말하는
                # 캠핑 브이로그에서 '신발장인데 어차피 비오거나 신발장인데 어차피 비오거나'가 그대로 나갔다)
                _SOFT_SKIPPED.append({"s": round(a2, 2), "e": round(b2, 2), "text": " ".join(w.t for w in run)})
                continue
        a, b = _edge_fix(db, voice, a, b, [(w.s, w.e, w.t) for w in words])
        if b > a:
            cuts.append([a, b])
    cuts.sort()
    merged: list[list[float]] = []
    for a, b in cuts:
        if merged and a - merged[-1][1] < 0.25:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep = np.ones(n, bool)
    # 쉼 = 확실한 말소리(voice)가 없는 곳. 말끝의 약한 소리(tail, 최대 0.3초)는 끝까지 남기고,
    # 그 뒤 0.06초 + 다음 말 앞 0.08초만 남긴다(쉼 전체 최소 0.16초). 숨소리·입소리는 쉼으로 보고 지운다.
    # (1차 개선안은 약한 소리까지 말로 보고 쉼을 비례로 남겨 영상이 30~60초 길어졌다 — 대표 지적으로 고침:
    #  대표 촬영본 12분 → 8분 0초, 20분 → 12분 39초, 말끝 잘림 1곳·0곳)
    post, pre, tailcap = PAUSE_POST, PAUSE_PRE, PAUSE_TAILCAP
    mingap = max(PAUSE_MIN, st["max_gap"] * 0.64)
    if st.get("pause"):  # 레퍼런스 편집자의 쉼 길이(스타일에서 잰 값). 쉼 앞뒤 나눔 비율은 그대로
        p = float(st["pause"])
        post, pre = min(PAUSE_POST, p * 0.4), min(PAUSE_PRE, p * 0.6)
        mingap = max(0.06, p)
    # 쉼 길이 분포 맞추기(레퍼런스에서 잰 pause_q가 있을 때): 촬영본의 쉼을 길이 순위로 레퍼런스 쉼 분포에 옮긴다.
    # 짧은 쉼은 레퍼런스의 짧은 쉼만큼, 문장 사이 긴 쉼은 레퍼런스의 긴 쉼만큼(가상 원본 점검 261203:
    # 모든 쉼을 중앙값 0.1초로 줄여 내레이션 영상 쉼 합계가 68초 → 36초, 최종본보다 7% 짧았다)
    runs_ = []
    i = 0
    while i < n:
        if voice[i]:
            i += 1
            continue
        j = i
        while j < n and not voice[j]:
            j += 1
        if i > 0 and j < n:
            runs_.append((i, j))
        i = j
    target = None
    pq = st.get("pause_q")
    if pq and len(pq) == len(PAUSE_PCT) and runs_:
        lens = np.sort(np.array([(j - i) / 100.0 for i, j in runs_ if 0.04 <= (j - i) / 100.0]))
        if len(lens) >= 20:
            pct = np.array(PAUSE_PCT, float) / 100.0
            qv = np.array(pq, float)

            def target(g):  # noqa: F811
                r = float(np.searchsorted(lens, g, side="right")) / len(lens)
                return min(g, float(np.interp(r, pct, qv)))
    for i, j in runs_:
        k = i
        while k < j and k - i < int(tailcap * 100) and tail[k]:
            k += 1
        ka, kb = k + int(post * 100), j - int(pre * 100)
        want = target((j - i) / 100.0) if target else mingap
        if kb > ka and (j - i) / 100.0 > want + 0.05:
            room = (ka - i) + (j - kb)
            if room < int(want * 100):
                kb = max(ka, kb - (int(want * 100) - room))
            keep[ka:kb] = False
    for a, b in merged:
        keep[int(a * 100):int(b * 100)] = False
    for a, b in _orphan_islands(voice, words, wav):  # 받아쓰기가 빠뜨린 '어·음'·혀 차는 소리
        keep[max(0, a - 3):min(n, b + 3)] = False
    if st.get("cut_ng", True):
        for a, b in _audio_repeats(wav, voice):  # 받아쓰기가 한 번만 적은 '같은 말 두 번'(앞 테이크를 지움)
            keep[max(0, a - 2):min(n, b + 2)] = False
    if voice.any():
        keep[:max(0, int(np.argmax(voice)) - 15)] = False
        keep[min(n, n - int(np.argmax(voice[::-1])) + 20):] = False
    out, i = [], 0
    while i < n:
        if keep[i]:
            j = i
            while j < n and keep[j]:
                j += 1
            if j - i >= 8:
                out.append((round(i / 100.0, 3), round(min(j / 100.0, total), 3)))
            i = j
        else:
            i += 1
    return out or None


def keep_silent_motion(ivs, video: Path, words: list, silent_max: float, total: float,
                       min_gap: float = 1.2, thr: float = 2.0, wav: Path | None = None) -> list[tuple[float, float]]:
    """말이 없는 틈 중 화면이 움직이는 곳(요리 과정·걷는 장면·풍경)을 silent_max초까지 살린다.
    가상 원본 점검 261203: 캠핑 브이로그에서 편집자가 살린 무음 장면(말 비율 32%)을 모두 잘라 22분이 15분이 됐다.
    받아쓴 낱말이 하나라도 들어 있는 틈(지운 NG·군말)은 건드리지 않는다. 화면이 거의 안 움직이면(말 고르는 정적) 자른다."""
    import numpy as np
    w, h, fps = 64, 36, 4
    p = subprocess.run([ffmpeg(), "-v", "error", "-i", str(video), "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    fr = np.frombuffer(p.stdout, np.uint8)
    n = len(fr) // (w * h)
    if n < 4:
        return ivs
    fr = fr[: n * w * h].reshape(n, h, w).astype(np.int16)
    mot = np.concatenate([[0.0], np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))])
    ws = sorted((float(x.s), float(x.e)) for x in words)
    try:  # 받아쓰기가 못 적은 말소리(머뭇거린 첫 말·군말)가 든 틈은 살리지 않는다(가상 원본 점검 261203: 실수가 되살아남)
        if wav is not None:
            import wave
            from faster_whisper.vad import VadOptions, get_speech_timestamps
            with wave.open(str(wav), "rb") as wf:
                sr = wf.getframerate()
                xa = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            ws += [(t["start"] / sr, t["end"] / sr) for t in get_speech_timestamps(xa, VadOptions(min_silence_duration_ms=300))
                   if t["end"] - t["start"] > 0.12 * sr]
            ws.sort()
    except Exception:  # noqa: BLE001
        pass
    add = []
    edges = [(0.0, 0.0)] + [tuple(x) for x in ivs] + [(total, total)]
    for (a0, a1), (b0, b1) in zip(edges, edges[1:]):
        g0, g1 = a1, b0
        if g1 - g0 < min_gap or any(g0 < s < g1 or g0 < e < g1 for s, e in ws):
            continue
        k0, k1 = int(g0 * fps), int(g1 * fps)
        if k1 - k0 < 2 or float(np.mean(mot[k0:k1])) < thr:
            continue
        s0 = g0 + 0.05
        add.append((round(s0, 3), round(min(g1 - 0.05, s0 + silent_max), 3)))
    if not add:
        return ivs
    out: list[list[float]] = []
    for a, b in sorted([*ivs, *add]):
        if out and a <= out[-1][1] + 1e-3:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def keep_broll_clips(ivs: list[tuple[float, float]], durs: list[float], words: list, silent_max: float = 6.0,
                     wps: float = 0.35) -> list[tuple[float, float]]:
    """폴더에 함께 넣은 '말 없는 장면 영상'(초당 낱말 wps 미만)을 무음이라고 지우지 않고 살린다.
    공통 규칙: 말하는 촬영본 안의 쉼은 여전히 타이트하게 자른다(그건 실수로 생긴 빈 곳).
    레퍼런스 값: 살린 장면 길이는 silent_max초까지(레퍼런스에서 말 없이 보여 준 가장 긴 장면). 0이면 살리지 않음."""
    if silent_max <= 0 or len(durs) < 2:
        return ivs
    add, off = [], 0.0
    for d in durs:
        a, b = off, off + d
        nw = sum(1 for w in words if a <= w.s < b)
        if d >= 1.0 and nw / d < wps:
            m = min(d, silent_max)
            s0 = a + max(0.0, (d - m) / 2)  # 가운데(움직임이 가장 안정된 곳)를 남긴다
            add.append((round(s0, 3), round(s0 + m, 3)))
        off = b
    if not add:
        return ivs
    out: list[list[float]] = []
    for a, b in sorted([*ivs, *add]):
        if out and a <= out[-1][1] + 1e-3:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


ORPHAN_MAX, ORPHAN_QUIET = 0.7, 0.35
PAUSE_POST, PAUSE_PRE, PAUSE_TAILCAP, PAUSE_MIN = 0.04, 0.06, 0.30, 0.12
PAUSE_PCT = (10, 25, 50, 75, 90, 97)  # style.PAUSE_PCT와 같아야 한다(레퍼런스 쉼 분포 백분위)
SHORT_FALSE_START = True
SHORT_STRICT = 4.0
SHORT_TAIL_COST = 9.2
REPEAT_COST = 17.0  # 대표 촬영본 실측(전체 평균 뺀 MFCC): 진짜 다시 말한 곳 11.7~14.4, 다른 말끼리는 20.9 이상


def _mfcc30(x, sr: int = 16000):
    """30ms 칸 MFCC(13개, 평균 뺀 것). 소리끼리 '같은 말인지' 비교용."""
    import numpy as np
    n_fft, hop = 512, sr // 100
    if len(x) < n_fft + hop * 3:
        return np.zeros((0, 13), np.float32)
    nfr = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(nfr)[:, None]
    P = np.abs(np.fft.rfft(x[idx] * np.hanning(n_fft), axis=1)) ** 2
    m = lambda h: 2595 * np.log10(1 + h / 700)
    hz = 700 * (10 ** (np.linspace(m(80), m(7600), 42) / 2595) - 1)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    fb = np.zeros((40, n_fft // 2 + 1))
    for i in range(40):
        a, b, c = bins[i], bins[i + 1], bins[i + 2]
        fb[i, a:b] = (np.arange(a, b) - a) / max(1, b - a)
        fb[i, b:c] = (c - np.arange(b, c)) / max(1, c - b)
    L = np.log(P @ fb.T + 1e-8)
    k = np.arange(40)
    F = L @ np.cos(np.pi / 40 * (k[:, None] + 0.5) * np.arange(1, 14)[None, :])
    q = len(F) // 3
    F = F[:q * 3].reshape(q, 3, -1).mean(1)
    return F.astype(np.float32)


def _dtw_prefix(A, B) -> float:
    """A 전체가 B의 앞부분과 얼마나 같은지(작을수록 같음, 칸당 평균 거리)."""
    import numpy as np
    na, nb = len(A), len(B)
    d = np.sqrt(((A[:, None, :] - B[None, :, :]) ** 2).sum(-1))
    C = np.full((na + 1, nb + 1), np.inf)
    C[0, 0] = 0.0
    for i in range(1, na + 1):
        prev = C[i - 1]
        diag = np.minimum(prev[:-1], prev[1:])
        row = C[i]
        di = d[i - 1]
        for j in range(1, nb + 1):
            row[j] = di[j - 1] + (diag[j - 1] if diag[j - 1] < row[j - 1] else row[j - 1])
    return float((C[na, 1:] / (na + np.arange(1, nb + 1))).min())


def _audio_repeats(wav: Path, voice) -> list[tuple[int, int]]:
    """말을 하다 멈추고 같은 말로 다시 시작한 앞 테이크(10ms 칸). 받아쓰기는 같은 말이 두 번 나오면 한 번만 적거나
    '다시'를 빼먹는 일이 많아서(가상 원본 점검) 소리 모양을 직접 비교한다. 사이에 짧은 말('아 다시')이 끼어도 본다."""
    import wave
    import numpy as np
    try:
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except (OSError, wave.Error):
        return []
    n = len(voice)
    runs, i = [], 0
    while i < n:
        if voice[i]:
            j = i
            while j < n and (voice[j] or voice[j:j + 30].any()):  # 0.3초 안 끊김은 한 덩어리
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    dbv = _db10(wav)
    # 파일 전체를 한 번에 재고(30ms 칸), 말소리 칸 평균을 빼서 녹음 환경 차이를 지운다
    FF = _mfcc30(x, sr)
    if len(FF) < 10:
        return []
    vm = voice[:len(FF) * 3].reshape(-1, 3).any(1) if len(voice) >= len(FF) * 3 else np.ones(len(FF), bool)
    FF = FF - FF[vm].mean(0) if vm.any() else FF
    feat = lambda a, b: FF[a // 3:b // 3]
    out = []
    for k in range(len(runs) - 1):
        r0, a1 = runs[k]
        # 앞 덩어리의 '끝부분'만 다시 말한 경우가 많다(앞 문장 바로 뒤에 새 문장을 꺼냈다가 멈춤) →
        # 덩어리 안의 짧은 쉼(0.12초+)마다 그 뒤부터 끝까지를 후보로(마지막 4초 안)
        starts = [r0] + [q for q in range(max(r0 + 1, a1 - 400), a1 - 40) if not voice[q - 1] and voice[q]
                         and not voice[max(r0, q - 12):q].any()]
        if dbv is not None and a1 - r0 > 80:  # 배경 소리 때문에 쉼이 '말소리'로 이어져 보일 때: 소리가 푹 꺼지는 자리도 후보로
            seg = dbv[max(r0, a1 - 400):a1 - 40]
            if len(seg) > 10:
                lo = float(np.percentile(dbv[r0:a1], 15))
                off = max(r0, a1 - 400)
                for q in range(5, len(seg) - 5):
                    if seg[q] <= lo and seg[q] == seg[q - 5:q + 6].min():
                        starts.append(off + q + 3)
        hit, best = None, 1e9
        # 짧은 머뭇거림(0.15~0.4초: '그… [쉼] 그래서')도 본다 — 덩어리 전체가 짧고 뒤에 쉼이 있을 때만, 더 엄격하게
        # (가상 원본 점검 261203: 0.2~0.4초 머뭇거림은 받아쓰기에 안 적혀 6곳을 놓쳤다)
        short_ok = SHORT_FALSE_START and 15 <= a1 - r0 < 40 and runs[k + 1][0] - a1 >= 25
        for a0 in sorted(set(s_ for s_ in starts if 40 <= a1 - s_ <= 400 or (short_ok and s_ == r0))):
            for skip in (0, 1):
                if k + 1 + skip >= len(runs):
                    break
                if skip and runs[k + 1][1] - runs[k + 1][0] > 100:
                    break
                b0, b1 = runs[k + 1 + skip]
                if b1 - b0 < 0.7 * (a1 - a0):
                    continue
                A, B = feat(a0, a1), feat(b0, min(b1, b0 + int((a1 - a0) * 1.4)))
                if len(A) < (4 if a1 - a0 < 40 else 5) or len(B) < 4 or float(A.std(0).mean()) < 4.0:  # 소리 모양이 거의 안 변하면(삐-, 웅-) 말이 아님
                    continue
                # 덩어리 중간에서 자른 끝부분은 짧아서 우연히 비슷할 수 있다 → 더 엄격하게. 후보 중 가장 닮은 것 하나
                lim = REPEAT_COST if a0 == r0 else REPEAT_COST - 3.0
                if a1 - a0 < 40:
                    lim = REPEAT_COST - SHORT_STRICT
                if a0 != r0 and a1 - a0 < 60:
                    continue
                c = _dtw_prefix(A, B)
                if c < lim and c < best:
                    best, hit = c, (a0, runs[k + skip][1])
        if not hit and SHORT_FALSE_START and runs[k + 1][0] - a1 >= 25:
            # 앞 말에 붙어 나온 짧은 머뭇거림(0.16~0.35초)이 쉼 뒤 다음 말의 첫소리와 같으면 그 조각만 지운다
            # ('…좋아요그 [쉼] 그래서'). 짧은 소리끼리는 우연히 닮기 쉬워 아주 엄격하게(가상 원본 5개 실측:
            # 진짜 머뭇거림 1.9~9.0, 아닌 곳은 9.8 이상)
            b0 = runs[k + 1][0]
            for L in (16, 20, 25, 30, 35):
                a0 = a1 - L
                if a0 <= r0 + 10:
                    break
                A, B = feat(a0, a1), feat(b0, b0 + int(L * 1.4))
                if len(A) < 4 or len(B) < 4 or float(A.std(0).mean()) < 4.0:
                    continue
                c = _dtw_prefix(A, B)
                if c < SHORT_TAIL_COST and c < best:
                    best, hit = c, (_valley(dbv, a0, 6) if dbv is not None else a0, a1)
        if hit:
            out.append(hit)
    return out


def _valley(dbv, i: int, r: int) -> int:
    """i 앞뒤 r칸(10ms) 안에서 소리가 가장 작은 칸(앞 말 끝을 먹지 않게 자르는 자리)."""
    import numpy as np
    a, b = max(0, i - r), min(len(dbv), i + r + 1)
    return a + int(np.argmin(dbv[a:b])) if b > a else i


def _orphan_islands(voice, words: list[W], wav: Path | None = None) -> list[tuple[int, int]]:
    """앞뒤가 조용한(0.35초+) 짧은(0.7초 이하) 말소리 덩어리 중 받아쓰기 낱말이 아닌 것(10ms 칸 번호) — 지울 '어~·음~'.
    받아쓰기(Whisper)는 추임새를 아예 안 적거나, 옆 낱말 시간을 늘려 덮어 버린다(가상 원본 점검: 끼운 추임새 23개 중 적힌 것 0개).
    - 낱말 '가운데'가 덩어리 안에 있으면 진짜 말 → 남김
    - 소리 모양이 거의 안 변하면(늘어지는 '어~') → 옆 낱말 시간이 걸쳐 있어도 지움
    - 모양이 변하는데 낱말이 하나도 안 걸치면 → 지움(받아쓰기가 놓친 짧은 소리), 걸치면 남김"""
    import numpy as np
    n = len(voice)
    runs, i = [], 0
    while i < n:
        if voice[i]:
            j = i
            while j < n and (voice[j] or (j + 15 < n and voice[j:j + 15].any())):  # 0.15초 안 끊김은 한 덩어리
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    x = _pcm16(wav) if wav is not None else None
    if x is None:
        return []
    spans = np.array([(w.s * 100, w.e * 100) for w in words]) if words else np.zeros((0, 2))
    mids = spans.mean(1) if len(spans) else np.zeros(0)
    q = int(ORPHAN_QUIET * 100)
    out = []
    for k, (a, b) in enumerate(runs):
        if (b - a) > ORPHAN_MAX * 100 or (b - a) < 5:
            continue
        before = a - (runs[k - 1][1] if k else -10**6)
        after = (runs[k + 1][0] if k + 1 < len(runs) else 10**6) - b
        if before < q or after < q:
            continue
        if len(mids) and ((mids >= a - 15) & (mids <= b + 15)).any():
            continue
        F = _mfcc30(x[a * 160:b * 160])
        flat = len(F) < 3 or float(np.abs(np.diff(F, axis=0)).mean()) <= ORPHAN_FLAT
        touched = len(spans) and ((spans[:, 0] < b + 10) & (spans[:, 1] > a - 10)).any()
        if flat or (not touched and ORPHAN_UNTOUCHED):
            out.append((a, b))
    return out


ORPHAN_UNTOUCHED = False  # 받아쓰기가 통째로 놓친 진짜 낱말('근데·그래서')을 지우는 일이 있어 끔(가상 원본 점검)
ORPHAN_FLAT = 4.5  # 가상 원본 점검: 추임새 3.3~4.2, 받아쓰기가 놓친 진짜 말 3.2~7.3(짧은 것만 겹침)


def _pcm16(wav: Path):
    import wave
    import numpy as np
    try:
        with wave.open(str(wav), "rb") as wf:
            if wf.getframerate() != 16000:
                return None
            return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except (OSError, wave.Error):
        return None


def drop_ghost_lines(its: list[dict], ivs: list) -> tuple[list[dict], list]:
    """소리로 지운 곳(같은 말 두 번·추임새)에 걸린 자막 줄 정리: 줄의 소리가 거의 다(80% 넘게) 잘렸으면 그 줄은 빼고,
    그 줄만을 위해 남은 짧은 조각(0.5초 미만)도 뺀다. (대표 촬영본: '어떻게 하면 안 사고 못백이지' 앞 테이크가
    소리로 지워졌는데 0.2초 조각과 자막이 잠깐 번쩍 남았다)"""
    def kept(a, b):
        return sum(max(0.0, min(y, b) - max(x, a)) for x, y in ivs)
    out, ghosts = [], []
    for it in its:
        L = max(1e-3, float(it["e"]) - float(it["s"]))
        k = kept(float(it["s"]), float(it["e"]))
        if L >= 0.8 and k / L < 0.2 and k < 0.5:
            ghosts.append((float(it["s"]), float(it["e"])))
        else:
            out.append(it)
    if not ghosts:
        return its, ivs
    keep_iv = []
    for x, y in ivs:
        inside = any(a - 0.05 <= x and y <= b + 0.05 for a, b in ghosts)
        used = any(max(x, float(it["s"])) < min(y, float(it["e"])) for it in out)
        if inside and not used and (y - x) < 0.5:
            continue
        keep_iv.append((x, y))
    return out, keep_iv or ivs


def quant(ivs: list[tuple[float, float]], fr: int) -> list[tuple[float, float]]:
    """구간 경계를 프레임 칸(1/fr초)에 맞춘다. 안 맞추면 자를 때마다 화면·소리 길이가 조금씩 달라져
    뒤로 갈수록 입 모양·자막이 소리와 어긋난다(10분에 0.7초 — 실사용 점검에서 발견)."""
    out = []
    for a, b in ivs:
        qa, qb = round(a * fr) / fr, round(b * fr) / fr
        if out and qa < out[-1][1]:
            qa = out[-1][1]
        if qb - qa >= 1.0 / fr:
            out.append((round(qa, 6), round(qb, 6)))
    return out


def cut_check(its: list[dict], ivs: list[tuple[float, float]], sil: list[tuple[float, float]]) -> list[dict]:
    """만든 뒤 스스로 점검: 자막 줄의 '실제 말소리'가 잘려 나간 줄을 찾는다(시청자에게 말이 끊겨 들리는 곳)."""
    import bisect
    starts = [a for a, _ in ivs]

    def kept(t):
        k = bisect.bisect_right(starts, t) - 1
        return k >= 0 and t <= ivs[k][1]

    def silent(t):
        return any(a <= t <= b for a, b in sil)
    bad = []
    for n, it in enumerate(its, 1):
        ts = [it["s"] + (it["e"] - it["s"]) * k / 20 for k in range(21)]
        voiced = [t for t in ts if not silent(t)]
        if len(voiced) < 4:
            continue
        lost = sum(1 for t in voiced if not kept(t)) / len(voiced)
        if lost > 0.25:
            bad.append({"line": n, "text": it["t"], "lost": round(lost, 2)})
    return bad


# ---------- 3. 자막 ----------
def _remap(t: float, ivs: list[tuple[float, float]]) -> float:
    acc = 0.0
    for a, b in ivs:
        if t < a:
            return acc
        if t <= b:
            return acc + (t - a)
        acc += b - a
    return acc


# 받아쓰기가 띄어 쓴 조사·어미·단위를 앞말에 붙인다 ('방법 을'→'방법을', '꾸준함 입니다'→'꾸준함입니다', '52 편이'→'52편이')
_ATTACH = re.compile(r"^(을|를|은|는|의|에|에서|에게|께|도|만|로|으로|와|과|랑|이랑|까지|부터|처럼|보다|"
                     r"입니다|이에요|예요|이다|이죠|이고|이라|이라고|인데|이란|이나)[.,?!]*$")
_UNIT = re.compile(r"^(편|개|명|원|만|천|억|년|월|일|주|시간|분|초|배|번|가지|살|위|등|퍼센트|%)")


def _attach(prev: str, cur: str) -> bool:
    return bool(_ATTACH.match(cur)) or (bool(re.search(r"\d$", prev)) and bool(_UNIT.match(cur)))


def _join(cur) -> str:
    t = "".join((" " if k and x[3] and not _attach(cur[k - 1][2], x[2]) else "") + x[2] for k, x in enumerate(cur))
    t = re.sub(r"(?<![\d])[.,]+|[.,]+(?![\d])", " ", t)  # 마침표·쉼표는 자막에서 뺀다 (3.5 같은 숫자는 둠)
    return spell(re.sub(r"\s+", " ", t).strip())


def _has_rieul(ch: str) -> bool:
    return "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 == 8


def spell(t: str) -> str:
    """받아쓰기가 자주 틀리는 맞춤법만 고친다: '드릴께요'→'드릴게요', '할께'→'할게'."""
    return re.sub(r"(?<=[가-힣])께(?=요|\b|\s|$)", lambda m: "게" if _has_rieul(t[m.start() - 1]) else "께", t)


_DETS = {"그", "이", "저", "이런", "그런", "저런", "어떤", "무슨", "한", "두", "세", "몇", "모든", "각", "다른", "같은", "새", "첫", "이번", "저희", "우리", "제", "내", "너무", "정말", "진짜", "더", "아주", "매우", "가장", "제일", "막"}
_ADN = ("하는", "되는", "있는", "없는", "같은", "라는", "다는", "이라는", "던", "할", "한", "된", "쓴", "본", "간", "온", "준", "만든")
_GOOD = ("고", "서", "면", "는데", "지만", "요", "다", "죠", "까", "니까", "데", "은", "는", "이", "가", "을", "를", "에", "에서", "도", "만", "랑", "와", "과", "로", "으로", "까지", "부터")


def _bad_end(w) -> bool:
    t = _bare(w.t)
    return t in _DETS or t.endswith("의") or any(t.endswith(x) for x in _ADN) and not any(t.endswith(g) for g in ("은", "는다", "한다"))


def _phrase_break(cur: list, max_chars: int) -> int:
    """줄을 넘길 때 어디서 끊을지(앞 줄에 남길 낱말 수). 끝 낱말이 뒤를 꾸미는 말이면 최대 3낱말 물러난다."""
    if len(cur) < 2 or not _bad_end(cur[-1]):
        return len(cur)
    for k in range(len(cur) - 1, max(0, len(cur) - 4), -1):
        prev = cur[k - 1]
        gap_ok = (cur[k].s - prev.e) > 0.15
        if not _bad_end(prev) and (gap_ok or any(_bare(prev.t).endswith(g) for g in _GOOD)):
            if len(_join([(0, 0, x.t, x.sp) for x in cur[:k]])) >= max_chars * 0.4:
                return k
    return len(cur)


def _break_cost(w, nxt) -> float:
    """w 뒤에서 줄을 넘기는 값(작을수록 자연스러움)."""
    t = _bare(w.t)
    if nxt is not None and (nxt.sp is False or nxt.t.strip() in ("지", "죠", "요", "게", "네", "다")):
        return 99.0  # '보셨을 | 지'처럼 붙은 조각은 떼지 않는다
    gap = (nxt.s - w.e) if nxt is not None else 1.0
    if re.search(r"[.?!]$", w.t) or gap > 0.45:
        return 0.0
    if _bad_end(w):
        return 6.0  # '그 | 대본을', '사람이 쓴 글의 | 양을'처럼 꾸미는 말과 받는 말을 떼지 않는다
    c = 3.0
    if any(t.endswith(x) for x in ("고", "서", "면", "는데", "지만", "니까", "는데요", "어서", "해서", "요", "다", "죠")):
        c = 0.5
    elif any(t.endswith(x) for x in _GOOD):
        c = 1.5
    if nxt is not None and any(_bare(nxt.t).endswith(x) for x in _ADN) and _bare(nxt.t) not in _DETS:
        c += 2.5  # 'AI가 | 쓴 글의'처럼 꾸미는 말 앞에서 끊으면 '누가 쓴'이 갈라진다
    return c - min(1.0, gap * 3)


def items(kept: list[W], max_chars: int = 20) -> list[dict]:
    """자막 한 줄 단위 묶음. s·e는 원본 영상 기준 시간 (편집 화면에서 줄을 빼면 이 구간을 잘라 낸다).
    한 줄 글자 수는 레퍼런스에서 잰 값 안에서, 뜻 덩어리가 끊기지 않는 자리를 골라 나눈다(대표 요청 261203)."""
    out = []
    # 문장(마침표·긴 쉼·받아쓰기 구간) 단위로 나눈 뒤, 문장마다 가장 자연스러운 줄 나눔을 고른다
    sents, cur = [], []
    for i, w in enumerate(kept):
        if cur and ((w.s - cur[-1].e) > 0.6 or re.search(r"[.?!]$", cur[-1].t)):
            sents.append(cur)
            cur = []
        cur.append(w)
    if cur:
        sents.append(cur)
    for sen in sents:
        n = len(sen)
        best = [0.0] + [1e9] * n
        back = [0] * (n + 1)
        for j in range(1, n + 1):
            for i in range(j - 1, -1, -1):
                txt = _join([(0, 0, x.t, x.sp) for x in sen[i:j]])
                L = len(txt)
                if L > max_chars + (4 if j == n and j - i <= 2 else 0) and j - i > 1:
                    break
                bc = 0.0 if j == n else _break_cost(sen[j - 1], sen[j])
                short = max(0.0, (max_chars * 0.45 - L)) * 0.35
                cost = best[i] + bc + short + 0.8  # 줄 하나당 값: 줄이 너무 잘게 나뉘지 않게
                if cost < best[j]:
                    best[j], back[j] = cost, i
        cuts, j = [], n
        while j > 0:
            cuts.append((back[j], j))
            j = back[j]
        for i, j in reversed(cuts):
            seg = sen[i:j]
            t = _join([(0, 0, w.t, w.sp) for w in seg])
            if t:
                out.append({"s": round(float(seg[0].s), 3), "e": round(float(seg[-1].e), 3), "t": t})
    return out


def place(its: list[dict], ivs: list[tuple[float, float]], max_join: int = 24) -> list[tuple[float, float, str]]:
    """원본 시간의 자막 줄을 잘라 낸 뒤 영상의 시간으로 옮긴다."""
    res = []
    for it in its:
        a, b = _remap(it["s"], ivs), _remap(it["e"], ivs)
        if b - a > 0.05:
            res.append([a, max(b, a + 0.4), it["t"]])
    res.sort(key=lambda x: x[0])
    for i in range(len(res) - 1):  # 앞 줄이 다음 줄과 겹치면 두 줄이 한꺼번에 보이니 앞 줄을 다음 줄 시작에서 끝낸다
        if res[i][1] > res[i + 1][0]:
            res[i][1] = max(res[i][0] + 0.05, res[i + 1][0])
    # 0.5초도 안 보이는 줄('거예요'·'합니다' 같은 꼬리)은 깜빡이기만 하니 앞 줄(안 되면 뒷줄)에 붙인다
    out: list[list] = []
    i = 0
    while i < len(res):
        cur = res[i]
        if cur[1] - cur[0] < 0.5:
            if out and len(out[-1][2]) + 1 + len(cur[2]) <= max_join and cur[0] - out[-1][1] < 0.3:
                out[-1][1], out[-1][2] = cur[1], out[-1][2] + " " + cur[2]
                i += 1
                continue
            if i + 1 < len(res) and len(cur[2]) + 1 + len(res[i + 1][2]) <= max_join and res[i + 1][0] - cur[1] < 0.3:
                res[i + 1][0], res[i + 1][2] = cur[0], cur[2] + " " + res[i + 1][2]
                i += 1
                continue
        out.append(cur)
        i += 1
    for k in range(len(out) - 1):  # 그래도 짧은 줄은 다음 줄을 조금(최대 0.4초) 늦춰서라도 0.5초는 보이게
        if out[k][1] - out[k][0] < 0.5:
            room = out[k + 1][1] - out[k + 1][0] - 0.8
            push = min(0.5 - (out[k][1] - out[k][0]), 0.4, max(room, 0))
            out[k][1] += push
            out[k + 1][0] = max(out[k + 1][0], out[k][1])
    return [tuple(x) for x in out]


def overlays(its: list[dict], ivs: list[tuple[float, float]]) -> list[tuple[float, float, str, str]]:
    """자막 줄에 붙은 강조 문구(emph)·챕터 카드(chapter)를 영상 시간으로. 챕터 번호는 순서대로 01, 02…"""
    out, n = [], 0
    clean = lambda x: str(x).replace("{", "(").replace("}", ")").replace("\\", "/").strip()
    for it in its:
        a, b = _remap(it["s"], ivs), _remap(it["e"], ivs)
        if it.get("chapter"):
            n += 1
            name = re.sub(r"^\s*\d{1,2}\s*[.)·:-]\s*", "", clean(it['chapter'])) or clean(it['chapter'])  # 번호는 콘봇이 붙이니 이름 앞 번호는 뺀다
            out.append((a, a + 2.6, f"{{\\c&H0000D2FF&}}{n:02d}{{\\c&H00FFFFFF&}}  {name}", "chapter"))
        if it.get("emph"):
            out.append((a, max(b, a + 1.8), clean(it["emph"]), "emph"))
            if it.get("emph_kind"):
                out.append((a, max(b, a + 1.8), clean(it["emph_kind"]), "emphkind"))
        if it.get("color") and re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(it["color"]).strip()):
            out.append((a, b, "#" + str(it["color"]).strip().lstrip("#"), "color"))
    return out


def lines(kept: list[W], ivs: list[tuple[float, float]], max_chars: int = 20) -> list[tuple[float, float, str]]:
    return place(items(kept, max_chars), ivs)


def drop_ranges(ivs: list[tuple[float, float]], cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = [list(x) for x in ivs]
    for ca, cb in cuts:
        nxt = []
        for a, b in out:
            if cb <= a or ca >= b:
                nxt.append([a, b])
                continue
            if ca > a:
                nxt.append([a, ca])
            if cb < b:
                nxt.append([cb, b])
        out = nxt
    return [(round(a, 3), round(b, 3)) for a, b in out if b - a > 0.05]


def _ts_srt(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _ts_ass(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_color(hexc: str | None, alpha: int = 0) -> str:
    """'#RRGGBB' → ASS 색 '&HAABBGGRR'."""
    h = str(hexc or "#FFFFFF").lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def grade_filter(look: dict | None) -> str:
    """스타일의 색감 조정(밝기·대비·채도·색온도). 기본값이면 아무것도 안 한다 (끝에 쉼표)."""
    g = (look or {}).get("grade") or {}
    b, c, sat, w = float(g.get("brightness", 0)), float(g.get("contrast", 1)), float(g.get("saturation", 1)), float(g.get("warmth", 0))
    out = ""
    if abs(b) > 0.005 or abs(c - 1) > 0.01 or abs(sat - 1) > 0.01:
        out += f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={sat:.3f},"
    if abs(w) > 0.005:
        out += f"colorbalance=rm={w:.3f}:bm={-w:.3f},"
    rg = g.get("rgb_gain")
    if isinstance(rg, (list, tuple)) and len(rg) == 3 and any(abs(float(x) - 1) > 0.005 for x in rg):
        out += f"colorchannelmixer=rr={float(rg[0]):.3f}:gg={float(rg[1]):.3f}:bb={float(rg[2]):.3f},"
    shp = float(g.get("sharpen") or 0)
    if shp > 0.02:
        out += f"unsharp=5:5:{min(1.5, shp * 1.5):.2f}:5:5:0,"
    return out


def write_subs(subs, folder: Path, st: dict, w: int = 1920, h: int = 1080, extras=None, look: dict | None = None,
               inserts: list[dict] | None = None) -> tuple[Path, Path]:
    """subs: 아래 자막 (시작, 끝, 글). extras: 위쪽 그래픽 (시작, 끝, 글, 'emph'|'chapter').
    look이 있으면 그 스타일의 자막 글꼴·크기·색·테두리·위치, 로고 자리, 강조 방식(big_sub: 그 줄 자막을 크게)을 따른다."""
    srt = folder / "자막.srt"
    srt.write_text("\n".join(f"{i}\n{_ts_srt(a)} --> {_ts_srt(b)}\n{t}\n" for i, (a, b, t) in enumerate(subs, 1)),
                   encoding="utf-8")
    sub = (look or {}).get("subtitle") or {}
    emo = (look or {}).get("emphasis") or {}
    if look:
        font, size = sub.get("font") or st["font"], int(sub.get("size") or st["size"])
        prim, outl = ass_color(sub.get("color")), int(sub.get("outline", st["outline"]))
        oc, shadow = ass_color(sub.get("outline_color") or "#000000"), int(sub.get("shadow", 0))
        box = bool(sub.get("box"))
        y = int(sub.get("y") or 950)
        margin_v = max(10, int(h - y - size * 0.40))  # 가운데 y → 아래 여백 (글자 높이 약 0.8em)
        em_size = int((emo.get("size") or size * 1.45) * float(emo.get("scale") or 1))
        em_col = ass_color(emo.get("color") or sub.get("color"))
        hi = sub.get("highlight_numbers")
        hi_col = ass_color(hi) if hi else None
    else:
        font, size, prim, outl, oc, shadow, box = st["font"], st["size"], st["sub_color"], st["outline"], "&H00000000", 0, st["box"]
        margin_v, em_size, em_col, hi_col = 90, 92, "&H0000D2FF", st["em_color"]
    border = "3" if box else "1"
    back = "&H99000000" if box else "&H80000000"
    if box and look:  # 검은 상자 자막: 상자 여백(테두리 굵기 자리)·불투명도
        outl, shadow = int(sub.get("box_pad", 14)), 0
        back = ass_color(sub.get("box_color") or "#000000", int(255 * (1 - float(sub.get("box_opacity", 0.8)))))
        oc = back
    big_sub = bool(look) and emo.get("mode", "big_sub") == "big_sub"
    # 강조 줄 모양: 글꼴·테두리·높이를 따로 (없으면 아래 자막과 같은 자리에서 크게)
    em_font = emo.get("font") or font
    em_outl = int(emo["outline"]) if look and "outline" in emo and emo.get("font") else max(outl, 3) + 2
    em_shadow = int(emo.get("shadow", shadow + 1)) if look else shadow + 1
    em_mv = max(10, int(h - int(emo["y"]) - em_size * 0.40)) if look and emo.get("y") and emo.get("font") else margin_v
    em_hl = ass_color(emo["highlight"]) if look and emo.get("highlight") else None
    lg = (look or {}).get("logo") or {}
    # 강조 줄 글씨 종류 중 'brush'(빨간 붓글씨). 대표 편집본 실측: East Sea Dokdo, 글자 폭 1293px(크기 약 169), #E61119,
    # 검은 테두리 약 5px, 글자 아래 끝 y 957, 가운데. 스타일의 emphasis_kinds.brush가 있으면 그 값.
    bk = (((look or {}).get("emphasis_kinds") or {}).get("brush") or {}) if isinstance((look or {}).get("emphasis_kinds"), dict) else {}
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},{prim},&H000000FF,{oc},{back},0,0,0,0,100,100,0,0,{border},{outl},{shadow},2,60,60,{margin_v},1
Style: Big,{em_font},{em_size},{em_col},&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,{em_outl},{em_shadow},2,60,60,{em_mv},1
Style: Emph,{st['font']},92,&H0000D2FF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,7,0,8,80,80,150,1
Style: Chapter,{st['font']},120,&H00FFFFFF,&H000000FF,&H00000000,&HB4000000,0,0,0,0,100,100,0,0,3,24,0,5,80,80,0,1
Style: Label,{lg.get('font') or font},{int(((((look or {}).get('broll') or {}).get('label') or {}) if isinstance((look or {}).get('broll'), dict) else {}).get('size') or 24)},&H00FFFFFF,&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,0,2,7,0,0,0,1
Style: Trans,{font},{size if look else 40},{prim if look else '&H00FFFFFF'},&H000000FF,{oc if look and box else '&H00000000'},{back if look and box else '&H99000000'},0,0,0,0,100,100,0,0,3,{outl if look and box else 10},0,2,60,60,{max(10, margin_v)},1
Style: MgTitle,{em_font},{int((((look or {}).get('mg') or {}).get('title_size')) or 64)},{ass_color((((look or {}).get('mg') or {}).get('title_color')) or ((look or {}).get('emphasis') or {}).get('highlight') or '#F5B82E')},&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,0,2,8,0,0,0,1
Style: Brush,{bk.get('font') or 'East Sea Dokdo'},{int(bk.get('size') or 169)},{ass_color(bk.get('color') or '#E61119')},&H000000FF,{ass_color(bk.get('outline_color') or '#000000')},&H80000000,0,0,0,0,100,100,0,0,1,{int(bk.get('outline', 5))},{int(bk.get('shadow', 3))},2,40,40,{max(10, h - int(bk.get('bottom') or 957))},1
Style: Logo,{lg.get('font') or font},{int(lg.get('size') or 28)},{ass_color(lg.get('color') or '#FFFFFF', int(255 * (1 - float(lg.get('opacity', 1)))))},&H000000FF,{ass_color(lg.get('outline_color') or '#000000')},&H90000000,0,0,0,0,{int(lg.get('scale_x', 100))},100,{float(lg.get('spacing', 0)):g},0,1,{int(lg.get('outline', 0))},{int(lg.get('shadow', 2))},7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def em(t: str) -> str:
        t = t.replace("{", "(").replace("}", ")")
        if not hi_col:
            return t
        return re.sub(r"(\d[\d,.]*\s*(?:만|천|억|원|달러|명|개|배|%|퍼센트|년|개월|일|분|초|회)?)",
                      lambda m: "{\\c" + hi_col + "&}" + m[1] + "{\\c" + prim + "&}", t)
    ass = folder / "자막.ass"
    big_at = [(a, b, t) for a, b, t, kind in (extras or []) if kind == "emph"] if big_sub else []
    # 강조 줄은 그 줄 자신만(강조 표시를 1.8초 늘려 둔 것 때문에 다음 줄까지 크게 나오던 것 — 대표 점검에서 발견)
    big_lines = []
    for ea, eb, et in big_at:
        own = next(((a, b) for a, b, _t in subs if abs(a - ea) < 0.25), None)
        big_lines.append((own[0], own[1], et) if own else (ea, eb, et))
    big_at = big_lines
    lines_ = []
    # 모션그래픽(화면 가득)이 떠 있는 동안 강조 줄을 크게 띄우면 그래프 이름표와 겹친다(실사용 점검에서 발견) → 그때는 보통 자막 + 핵심어 색만
    try:
        from . import motion as _M
        mg_win = [(float(x["at"]), float(x["at"]) + float(x["dur"])) for x in inserts or []
                  if x.get("kind") == "mg" and _M.KINDS.get(str(x.get("mg")), {}).get("type") != "overlay"]
    except Exception:  # noqa: BLE001
        mg_win = []
    skip_until = -1.0
    brush_at = [(a, b) for a, b, t, k in (extras or []) if k == "emphkind" and str(t) == "brush"]
    for a, b, t in subs:
        hit = [et for ea, eb, et in big_at if a < eb - 0.05 and b > ea + 0.05]
        if a < skip_until - 0.05:
            continue
        if hit and any(a < bb - 0.05 and b > ba + 0.05 for ba, bb in brush_at):
            et0 = str(hit[0]).strip() or t
            nb = b
            for a2, b2, t2 in subs:  # 강조 문구가 다음 줄까지 걸치면 그 줄은 합쳐서 한 번에
                if a2 >= b - 0.05 and a2 < b + 2.5 and _bare(t2) and _bare(t2) in _bare(et0):
                    nb = max(nb, b2)
            skip_until = nb
            lines_.append(f"Dialogue: 0,{_ts_ass(a)},{_ts_ass(nb)},Brush,,0,0,0,,{{\\fad(80,80)}}{et0.replace('{', '(').replace('}', ')')}")
            continue
        if a < skip_until - 0.05:
            continue  # 강조 문구가 이 줄 말까지 이미 담고 있음
        if hit and big_sub and look:
            et0 = str(hit[0]).strip()
            if et0 and _bare(et0) not in _bare(t):  # 강조 문구가 줄을 넘어가면('…말도 | 안 되죠') 문구 그대로 크게, 이어지는 줄은 합친다
                nb = b
                for a2, b2, t2 in subs:
                    if a2 >= b - 0.05 and a2 < b + 2.5 and _bare(t2) and _bare(t2) in _bare(et0):
                        nb = max(nb, b2)
                skip_until = nb
                b, t = nb, et0
        over_mg = bool(hit) and any(a < y and b > x for x, y in mg_win)
        txt = em(t)
        tint = next((ct for ca, cb, ct, ck in (extras or []) if ck == "color" and ca - 0.05 <= (a + b) / 2 <= cb + 0.05), None)
        if tint:  # 인용·속마음 줄: 글자색만 바꿈(숫자 강조색은 쓰지 않음 — 중간에 색이 돌아가지 않게)
            txt = "{\\c" + ass_color(tint) + "&}" + t.replace("{", "(").replace("}", ")")
        if hit and em_hl:  # 강조 문구가 그 줄 안에 있으면 그 말만 강조색(애드 스타일: 노란 핵심어)
            for et in hit:
                key = str(et).strip()
                if key and key in txt:
                    txt = txt.replace(key, "{\\c" + em_hl + "&\\3c" + em_hl + "&\\3a&H70&\\bord5\\blur6}" + key
                                      + "{\\c" + em_col + "&\\3a&HFF&\\bord0\\blur0}", 1)
        if over_mg:
            lines_.append(f"Dialogue: 0,{_ts_ass(a)},{_ts_ass(b)},Default,,0,0,0,,{txt}")
            continue
        if hit and look and emo.get("reveal") == "word":  # 강조 줄: 낱말이 말하는 속도에 맞춰 하나씩 나타남
            txt = _reveal(t, [str(x).strip() for x in hit], b - a, em_hl, em_col, glow=emo.get("glow", True) is not False,
                          max_chars=int(emo.get("max_chars") or 22), pop=bool(emo.get("pop_keys")))
        lines_.append(f"Dialogue: 0,{_ts_ass(a)},{_ts_ass(b)},{'Big' if hit else 'Default'},,0,0,0,,{txt}")
    ch_mode = ((look or {}).get("chapter") or {}).get("mode", "card") if look else "card"
    for a, b, t, kind in extras or []:  # t는 overlays()에서 이미 { } 를 걸러 둠
        if kind == "chapter" and look and (not ((look.get("chapter") or {}).get("enabled", True)) or ch_mode != "card"):
            continue  # 챕터 카드를 안 띄우거나, 위쪽 탭·검은 제목 화면으로 따로 그린다(compose)
        if kind == "chapter":  # 화면 가운데 위쪽 챕터 카드 (자막 자리 y 820 아래는 피함)
            lines_.append(f"Dialogue: 1,{_ts_ass(a)},{_ts_ass(b)},Chapter,,0,0,0,,{{\\fad(200,200)\\pos({w // 2},{int(h * 0.36)})}}{t}")
        elif kind in ("color", "emphkind"):
            continue
        elif not big_sub:  # 위쪽 강조 문구 (노란 글씨 + 검은 테두리)
            lines_.append(f"Dialogue: 1,{_ts_ass(a)},{_ts_ass(b)},Emph,,0,0,0,,{{\\fad(120,120)}}{t}")
    full = [x for x in inserts or [] if x.get("kind") != "popup"]
    for it in full:  # 끼워 넣은 장면: 왼쪽 위 출처 표시, 외국어 클립은 한국어 번역 자막(검은 상자)
        a, b = float(it["at"]), float(it["at"]) + float(it["dur"])
        if it.get("label"):
            lab = str(it["label"]).replace("{", "(").replace("}", ")")
            lb = (((look or {}).get("broll") or {}).get("label") or {}) if isinstance((look or {}).get("broll"), dict) else {}
            lx, ly = int(lb.get("x", 40)), int(lb.get("y", 30))
            lines_.append(f"Dialogue: 2,{_ts_ass(a)},{_ts_ass(b)},Label,,0,0,0,,{{\\an{1 if ly > h // 2 else 7}\\pos({lx},{ly})}}{lab}")
        for rel, dur, txt in it.get("subs") or []:
            txt = str(txt).replace("{", "(").replace("}", ")")
            lines_.append(f"Dialogue: 1,{_ts_ass(a + float(rel))},{_ts_ass(min(b, a + float(rel) + float(dur)))},Trans,,0,0,0,,{txt}")
        # 모션그래픽 자막(레퍼런스: 화면 가득 그래픽 위쪽에 말하는 핵심어가 노란 굵은 글씨로 서서히 나타났다 사라짐)
        mgl = (look or {}).get("mg") or {}
        pip_on = bool((((look or {}).get("broll") or {}).get("pip") or {}).get("enabled")) and it.get("pip", True) is not False
        kx = int(mgl.get("title_x") or (1012 if pip_on else w // 2))
        ky = int(mgl.get("title_y") or 152)
        for kw in it.get("keywords") or []:
            if isinstance(kw, dict):
                rel, dur, txt = float(kw.get("at", 0)), float(kw.get("dur", 2.0)), kw.get("text", "")
            else:
                rel, dur, txt = float(kw[0]), float(kw[1]), kw[2]
            txt = str(txt).replace("{", "(").replace("}", ")")
            lines_.append(f"Dialogue: 2,{_ts_ass(a + rel)},{_ts_ass(min(b, a + rel + dur))},MgTitle,,0,0,0,,{{\\fad(200,200)\\pos({kx},{ky})}}{txt}")
    if lg.get("text") and subs:  # 로고 자리: 회원 채널 이름(글자 로고). 출처 표시가 있는 장면에서는 오른쪽 위로 비켜 준다
        end = max(b for _, b, _ in subs) + 5
        txt = str(lg["text"]).replace("{", "(").replace("}", ")")
        lx, ly = int(lg.get("x", 48)), int(lg.get("y", 40))
        busy = sorted((float(x["at"]), float(x["at"]) + float(x["dur"])) for x in full if x.get("label"))
        # 말하는 화면에만 로고(레퍼런스: 화면 가득 사진·자료와 설명 도식 위에서는 로고가 없다 — 스타일 logo.only_aroll)
        hide = sorted((float(x["at"]), float(x["at"]) + float(x["dur"])) for x in full
                      if x.get("kind", "full") == "full" or x.get("mg") == "board") if lg.get("only_aroll") else []
        if hide:
            busy = []
        t0 = 0.0
        for a, b in (hide or busy) + [(end, end)]:
            if a > t0:
                lines_.append(f"Dialogue: 2,{_ts_ass(t0)},{_ts_ass(a)},Logo,,0,0,0,,{{\\pos({lx},{ly})}}{txt}")
            if b > a and not hide:
                lines_.append(f"Dialogue: 2,{_ts_ass(a)},{_ts_ass(b)},Logo,,0,0,0,,{{\\an9\\pos({w - lx},{ly})}}{txt}")
            t0 = max(t0, b)
    ass.write_text(head + "\n".join(lines_), encoding="utf-8")
    return srt, ass


def _reveal(t: str, keys: list[str], dur: float, hl: str | None, base: str, glow: bool = True, max_chars: int = 22,
            pop: bool = False) -> str:
    """낱말을 하나씩 나타나게 하는 자막 태그(레퍼런스에서 잰 방식: 낱말마다 0.15초 동안 서서히, 말하는 속도대로).
    낱말이 나오는 때는 글자 수(소리 길이)에 비례해서 줄 길이의 85% 안에 나눈다. 핵심어(keys)는 강조색 + 같은 색 빛번짐."""
    t = t.replace("{", "(").replace("}", ")")
    spans = []
    for k in keys:
        i = t.find(k) if k else -1
        if i >= 0:
            spans.append((i, i + len(k)))
    words = [(m.start(), m.group()) for m in re.finditer(r"\S+", t)]
    if not words:
        return t
    lens = [max(1, len(re.sub(r"[^가-힣A-Za-z0-9]", "", w))) for _, w in words]
    total = sum(lens)
    span = max(0.3, dur * 0.85)
    out, acc = [], 0
    for (pos, w), ln in zip(words, lens):
        key = hl and any(a <= pos < b for a, b in spans)
        ms = int(span * acc / total * 1000)
        acc += ln
        # \\alpha는 테두리(빛번짐) 투명도까지 덮어써서, 글자(1a)·테두리(3a)·그림자(4a)를 따로 서서히 보이게 한다
        if key and glow:
            look, end = f"\\c{hl}&\\3c{hl}&\\bord5\\blur6", "\\1a&H00&\\3a&H70&\\4a&H80&"
        elif key:
            look, end = f"\\c{hl}&", "\\1a&H00&\\4a&H80&"
        else:
            look, end = f"\\c{base}&\\bord0\\blur0", "\\1a&H00&\\4a&H80&"
        bump = (f"\\t({ms},{ms + 110},\\fscx118\\fscy118)\\t({ms + 110},{ms + 260},\\fscx100\\fscy100)" if pop and key else "")
        out.append(f"{{{look}\\1a&HFF&\\3a&HFF&\\4a&HFF&\\t({ms},{ms + 150},{end}){bump}}}{w}")
    # 긴 강조 줄은 두 줄로(레퍼런스: 첫 줄 17자 안팎에서 끊음). 낱말 자리는 처음부터 정해져 있어서 나타나도 글이 밀리지 않는다
    cut = None
    if len(t) > max_chars and len(words) > 1:
        best = None
        for k in range(1, len(words)):
            n1 = words[k][0] - 1  # 앞줄 글자 수(공백 포함)
            n2 = len(t) - words[k][0]  # 뒷줄 글자 수
            # 뒷줄이 '명'·'거예요'처럼 너무 짧거나, 숫자 뒤 단위가 혼자 넘어가면 끊지 않는다
            if n1 <= max_chars and n2 >= 5 and not (re.search(r"\d$", words[k - 1][1]) and len(words[k][1]) <= 2):
                if best is None or n1 > best[1]:
                    best = (k, n1)
        cut = best[0] if best else None
    return "".join(("\\N" if i == cut else " " if i else "") + x for i, x in enumerate(out))


def apply_board(look: dict | None, board: dict | None) -> dict | None:
    """스토리보드에서 회원이 고른 '더 개선된 방식'을 스타일에 얹는다(강조 자막·긴 말하기 구간). 끼워 넣기는 plan_inserts가 컷마다."""
    if not look or not board:
        return look
    lk = json.loads(json.dumps(look))
    if board.get("emph") == "plus":  # 감독판 강조: 얼굴로 확 당기는 컷(1.22) + 더 큰 강조 자막 + 핵심어 튀기 + 주변 어둡게
        e = lk.setdefault("emphasis", {})
        e["pop_keys"] = True
        e["darken"] = max(float(e.get("darken") or 0), 0.75)
        e["zoom"] = True
        e["scale"] = 1.2
        e["max_chars"] = max(12, int(int(e.get("max_chars") or 22) / 1.2))
        lk["zoom"] = {**(lk.get("zoom") or {}), "face": True, "emphasis": "punch", "emph_scale": 1.22, "emph_ease": 0.001}
    if board.get("talk") == "plus":  # 감독판 말하기: 두 줄마다 가까운 컷(1.18, 얼굴 쪽)으로 바꿔 카메라 두 대처럼
        lk["zoom"] = {**(lk.get("zoom") or {}), "face": True, "breath": {"every": 2, "scale": 1.18}}
    return lk


def resolve(style_name: str) -> tuple[dict, dict | None]:
    """스타일 이름 → (자르기 규칙, 화면 스타일). 기본 스타일 두 개 말고는 회원이 저장한 '편집 스타일'(style.py)."""
    if style_name in STYLES:
        return STYLES[style_name], None
    try:
        from . import style as SY
        look = SY.load(style_name)
    except Exception:  # noqa: BLE001
        look = None
    if not look:
        return STYLES["유잡스 기본"], None
    base = dict(STYLES.get(look.get("base") or "유잡스 기본", STYLES["유잡스 기본"]))
    try:  # 회원이 올려 둔 로고 그림(고정 요소)
        from . import myassets
        look = myassets.apply(look)
    except Exception:  # noqa: BLE001
        pass
    return base, look


# ---------- 4. 전체 ----------
DONE_WORDS = ("최종", "완성", "전송용", "편집본", "final", "export")


def clip_list(src: Path) -> tuple[list[Path], list[str]]:
    """폴더의 촬영 원본만 고른다. 이름에 '최종·완성·전송용·편집본'이 들어간 영상(이미 편집한 것)은 뺀다."""
    # 이름 순(대소문자 무시 — 맥·윈도우에서 같은 순서로 이어 붙게)
    allv = sorted([p for p in Path(src).iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT and not p.name.startswith(".")],
                  key=lambda p: p.name.lower())
    import unicodedata
    # 맥은 한글 파일 이름을 자모로 풀어(NFD) 저장해서, 합쳐(NFC) 비교해야 '최종'을 찾는다 (실사용 점검에서 발견)
    done = [p for p in allv if any(w in unicodedata.normalize("NFC", p.stem).lower() for w in DONE_WORDS)]
    return [p for p in allv if p not in done], [p.name for p in done]


def with_cut_look(st: dict, cut_look: dict) -> dict:
    """편집 스타일의 컷 값(레퍼런스에서 잰 것)을 컷 설정에 얹는다: 쉼 길이·쉼 분포·리액션·반복 처리."""
    st = dict(st)
    if cut_look.get("pause"):
        st["pause"] = float(cut_look["pause"])
    for k in ("pause_q", "keep_reactions", "repeat_policy"):
        if cut_look.get(k) is not None:
            st[k] = cut_look[k]
    return st


def make(src_folder: str, style_name: str = "유잡스 기본", model_size: str = "small",
         log: Callable[[str], None] = print, step: Callable[[str], None] = lambda k: None) -> dict:
    src = Path(src_folder)
    log("촬영 폴더 여는 중…")
    import threading
    opened = threading.Event()

    def _hint():  # 맥은 바탕화면·문서·다운로드 폴더를 처음 열 때 허락 창을 띄우고, 누를 때까지 멈춘다(실측: 20분 넘게 멈춤)
        if not opened.wait(8):
            log("맥이 이 폴더를 열어도 되는지 묻고 있을 수 있어요. 화면에 뜬 창에서 '허용'을 눌러 주세요"
                "(창이 안 보이면 Dock의 콘봇을 눌러 보세요).")
    threading.Thread(target=_hint, daemon=True).start()
    try:
        clips, skipped = clip_list(src)
    finally:
        opened.set()
    if not clips:
        raise RuntimeError("폴더에 촬영 원본 영상(mp4, mov)이 없어요." + (f" ('{skipped[0]}'처럼 이미 편집한 영상만 있어요)" if skipped else ""))
    if skipped:
        log(f"이미 편집한 영상으로 보여서 뺐어요: {', '.join(skipped[:3])}{' 외' if len(skipped) > 3 else ''}")
    st, look = resolve(style_name)
    cut_look = (look or {}).get("cut") or {}
    st = with_cut_look(st, cut_look)
    out = src / "콘봇_완성"
    work = out / "작업"
    work.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg()

    step("join"); log(f"영상 {len(clips)}개 이어 붙이는 중…")
    joined = work / "joined.mp4"
    if len(clips) == 1:
        joined = clips[0]
    else:
        inputs, fc = [], ""
        fr = out_fps(*clips)
        for i, c in enumerate(clips):
            inputs += ["-i", str(c)]
            fc += f"[{i}:v]{tone(c)}scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fr}[v{i}];[{i}:a]aresample=48000[a{i}];"
        fc += "".join(f"[v{i}][a{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[v][a]"
        _run([ff, "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k", str(joined)])
    total = _duration(joined)
    wav = work / "voice.wav"
    _run([ff, "-y", "-i", str(joined), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])

    step("stt")
    words = transcribe(wav, model_size, log)
    if not words:
        raise RuntimeError("말소리를 찾지 못했어요. 소리가 녹음된 영상인지 확인해 주세요.")
    step("cut"); log("무음·추임새·NG 구간 고르는 중…")
    kept = choose(words, st)
    confirm = list(_CONFIRM)
    kid = {id(w) for w in kept}
    sil = silences(wav)
    ivs = speech_intervals(words, kept, st, total, wav) \
        or intervals(kept, st, total, sil=sil, dropped=[w for w in words if id(w) not in kid])
    skipped = list(_SOFT_SKIPPED)
    if cut_look.get("keep_silent_scenes"):  # 촬영 파일 안의 '말 없이 움직이는 장면'도 살린다(레퍼런스가 그렇게 편집했을 때)
        try:
            ivs = keep_silent_motion(ivs, joined, words, float(cut_look.get("silent_max") or 6.0), total, wav=wav)
        except Exception:  # noqa: BLE001
            pass
    if len(clips) > 1:  # 말 없는 장면 영상(쇼핑·먹방 등)은 '무음'이라고 통째로 지우지 않는다
        ivs = keep_broll_clips(ivs, [_duration(c) for c in clips], words,
                               silent_max=float(cut_look.get("silent_max") or 6.0)
                               if cut_look.get("keep_silent_scenes", True) else 0.0)
    ivs = quant(ivs, out_fps(joined))
    # 자막 한 줄 글자 수는 스타일(레퍼런스에서 잰 값)을 따른다(전에는 늘 20자: 대표 편집본은 한 줄 평균 14자라 줄이 길었다)
    mc = int((((look or {}).get("subtitle") or {}).get("max_chars")) or 20)
    its, ivs = drop_ghost_lines(items(kept, max(8, min(30, mc))), ivs)
    sus: list = []
    try:  # 받아쓰기가 뭉쳐 적은 '같은 말 두 번' 찾기(확인받을 곳, 자동으로 지우지 않음)
        step("check"); log("같은 말을 두 번 한 곳이 있는지 소리로 다시 확인하는 중…")
        sus = hidden_repeats([(w.s, w.e, w.t) for w in words], wav, model_size, log)
    except Exception:  # noqa: BLE001
        pass
    try:
        sus += confirm_items(words, confirm, wav, start=len(sus))
        for x in skipped:
            if not any(abs(x["s"] - y["s"]) < 0.5 for y in sus):
                sus.append({"id": f"R{len(sus) + 1}", "s": x["s"], "e": x["e"], "heard": x["text"], "written": x["text"],
                            "kind": "같은 말 두 번", "why": "쉬지 않고 이어 말해 자를 틈이 좁아요 — 자르면 앞뒤 말이 조금 먹힐 수 있어요"})
    except Exception:  # noqa: BLE001
        pass
    try:
        (work / "repeat_suspects.json").write_text(json.dumps(sus, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    (work / "edit.json").write_text(json.dumps({"source": str(joined), "style": style_name, "total": total,
                                                 "intervals": ivs, "items": its, "words": len(words),
                                                 "kept": len(kept)}, ensure_ascii=False, indent=1), encoding="utf-8")
    # 받아쓴 낱말과 남긴 여부(컷이 이상할 때 원인 찾기용, 회원 컴퓨터 안에만 남는다)
    try:
        kid = {id(w) for w in kept}
        (work / "words.json").write_text(json.dumps([[round(w.s, 2), round(w.e, 2), w.t, w.seg, id(w) in kid] for w in words],
                                                    ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    step("render"); log("자막 넣고 음량 맞춰서 최종본 만드는 중…")
    res = _render(joined, ivs, place(its, ivs, max_join=int(((look or {}).get("subtitle") or {}).get("max_chars", 20)) + 4), st, out, work, log,
                  look=look)
    bad = cut_check(its, ivs, sil)
    if bad:
        log(f"점검: 말이 잘린 자막 줄 {len(bad)}개 — " + ", ".join(f"{b['line']}번" for b in bad[:5]))
    step("done")
    try:
        pdc = pd_check(Path(res.get("final") or out / "최종.mp4"), its, ivs, [], [], [], work, log)
    except Exception as e:  # noqa: BLE001
        pdc = {"ok": None, "error": str(e)[:200]}
    return {**res, "before": round(float(total), 1), "cut_check": {"lines_with_cut_speech": len(bad), "examples": bad[:8]},
            "pd_check": pdc}


def load_edit(out_folder: str) -> dict:
    """편집 화면용: 만든 영상의 자막 줄 목록."""
    d = json.loads((Path(out_folder) / "작업" / "edit.json").read_text(encoding="utf-8"))
    return {"items": d["items"], "style": d["style"], "before": d["total"],
            "after": round(sum(b - a for a, b in d["intervals"]), 1)}


def _word_time(out: Path, it: dict, word: str) -> float:
    """자막 줄 안에서 이 낱말이 시작하는 촬영본 시간(받아쓴 낱말 기준). 못 찾으면 줄 시작."""
    s0, e0 = float(it["s"]), float(it["e"])
    key = _bare(word)
    try:
        ws = json.loads((out / "작업" / "words.json").read_text(encoding="utf-8"))
        ws = [w for w in ws if s0 - 0.05 <= float(w[0]) <= e0 + 0.05]
        for k in range(len(ws)):
            cat = "".join(_bare(str(w[2])) for w in ws[k:k + 4])
            if key and cat.startswith(key):
                return round(max(s0, float(ws[k][0]) - 0.05), 3)
    except Exception:  # noqa: BLE001
        pass
    return s0


def _after_time(out: Path, it: dict, after: str) -> float:
    """자막 줄 안에서 after 말이 끝나는 촬영본 시간. 받아쓴 낱말(words.json)이 있으면 그 낱말 사이, 없으면 글자 비율."""
    s0, e0, txt = float(it["s"]), float(it["e"]), str(it.get("t") or "")
    key = _bare(after)
    try:
        ws = json.loads((out / "작업" / "words.json").read_text(encoding="utf-8"))
        ws = [w for w in ws if s0 - 0.05 <= float(w[0]) and float(w[1]) <= e0 + 0.3]
        acc = ""
        for k, w in enumerate(ws):
            acc += _bare(str(w[2]))
            if key and acc.endswith(key):
                nxt = float(ws[k + 1][0]) if k + 1 < len(ws) else float(w[1])
                return round((float(w[1]) + nxt) / 2, 3)
    except Exception:  # noqa: BLE001
        pass
    bt = _bare(txt)
    j = bt.find(key)
    if j < 0 or not bt:
        return s0
    return round(s0 + (e0 - s0) * (j + len(key)) / len(bt), 3)


def _split_emph_lines(out: Path, its: list[dict]) -> list[dict]:
    """강조 문구가 자막 줄 중간에서 시작하면('하는 질문에 | 미스터비스트의 답변부터…') 그 앞 말은 보통 자막으로 떼어 낸다.
    전에는 줄 전체가 강조 문구로 바뀌어 앞 말('하는 질문에')이 화면에서 사라졌다(대표 편집본 대조에서 발견).
    줄 번호로 하는 다른 작업(빼기·끼워 넣기)이 다 끝난 뒤에 나눈다."""
    out_its = []
    for it in its:
        et = str(it.get("emph") or "").strip()
        bt, be = _bare(str(it.get("t") or "")), _bare(et)
        j = -1
        if et and bt and be and not bt.startswith(be[:4]):
            j = bt.find(be[:max(4, min(len(be), 6))])
            if j < 0:  # 강조 문구가 줄 끝에서 짧게 시작해 다음 줄로 이어짐('…익숙해졌는데 10만 | 시간은 정말 말도 안 되죠')
                m = next((m for m in range(min(len(be), len(bt)) - 1, 1, -1) if bt.endswith(be[:m])), 0)
                j = len(bt) - m if m else -1
        if j > 0:
            words = str(it["t"]).split()
            acc, pre = "", []
            for w in words:
                if len(acc) >= j:
                    break
                acc += _bare(w)
                pre.append(w)
            if pre and len(pre) < len(words):
                cut = _after_time(out, it, pre[-1])
                if float(it["s"]) + 0.2 < cut < float(it["e"]) - 0.2:
                    first = {k: v for k, v in it.items() if k not in ("emph", "chapter", "emph_kind")}
                    first.update({"t": " ".join(pre), "e": cut})
                    if it.get("chapter"):
                        first["chapter"] = it["chapter"]
                    second = {k: v for k, v in it.items() if k != "chapter"}
                    second.update({"t": " ".join(words[len(pre):]), "s": cut})
                    out_its += [first, second]
                    continue
        out_its.append(it)
    return out_its


def hold_list(ins: list[dict]) -> list[tuple[float, float]]:
    """말을 멈추고 자료만 보여 줄 곳(완성본 시간, 길이). 미루기 전 시간 기준."""
    return sorted((float(x["at"]), float(x["dur"])) for x in ins if x.get("hold") and x.get("kind", "full") != "overlay")


def hold_shift(holds: list[tuple[float, float]], t: float, own: bool = False) -> float:
    """미루기 전 시간 t → 멈춤을 넣은 뒤 시간. 멈춤 자리(T)에서 시작하는 것은 멈춤 뒤로(own=True면 그 멈춤 자체라 앞에 둔다)."""
    add = 0.0
    for T, D in holds:
        if t > T + 1e-6 or (abs(t - T) <= 1e-6 and not own):
            add += D
    return t + add


def apply_holds(holds, subs, extras, inserts, zooms):
    S = lambda t, own=False: round(hold_shift(holds, float(t), own), 3)  # noqa: E731
    # 멈춤 자리가 자막 줄 한가운데면(after로 줄 중간에서 멈춘 경우) 그 말까지와 나머지로 나눈다
    cut_txt = {round(float(x["at"]), 3): str(x.get("after") or "") for x in inserts if x.get("hold")}
    split = []
    for a, b, t, *r in subs:
        T = next((T for T, _ in holds if a + 0.05 < T < b - 0.05), None)
        if T is None:
            # 줄 시작이 멈춤 자리와 거의 같은데 아주 조금 앞이면(반올림 차이) 멈춤을 넘어 이어져 그 위에 번역 자막과 겹쳤다
            # (대표 점검: 멈춤 8.7초 내내 '미스터비스트는 자기 같은…'이 번역 자막 밑에 깔림) → 멈춤 자리에서 시작
            T0 = next((T for T, _ in holds if a - 1e-6 <= T <= a + 0.05 and b > T + 0.05), None)
            split.append((T0 if T0 is not None else a, b, t, *r))
            continue
        key = cut_txt.get(round(T, 3)) or ""
        j = t.find(key) if key else -1
        if j < 0 and not key:  # 줄 시작에서 멈추는데 자막 줄이 조금 일찍 시작(짧은 줄 붙이기 등): 줄 전체를 멈춤 뒤로
            if T - a < (b - a) / 2:
                split.append((T, b, t, *r))
            else:
                split.append((a, T, t, *r))
            continue
        if j < 0:  # 글자 비율로
            j, key = int(len(t) * (T - a) / max(b - a, 1e-3)), ""
        k = j + len(key)
        while k < len(t) and t[k] not in " ":
            k += 1
        first, rest = t[:k].strip(), t[k:].strip()
        if first:
            split.append((a, T, first, *r))
        if rest:
            split.append((T, b, rest, *r))
    subs = [(S(a), S(b, True), *r) for a, b, *r in split]  # 끝이 멈춤 자리와 같으면 멈춤 앞에서 끝난다
    def _clip(a, b, r):  # 강조 문구는 멈춤을 넘어 이어지지 않게(멈춘 8.7초 내내 강조 자막이 남아 있었다 — 대표 점검 261203)
        if r and r[-1] in ("emph", "emphkind"):
            T = next((T for T, _ in holds if a + 0.01 < T < b - 0.01), None)
            if T is not None:
                return a, T
        return a, b
    extras = [(S(a2), S(b2, True), *r) for a, b, *r in (extras or []) for a2, b2 in [_clip(a, b, r)]]
    out = []
    for x in inserts:
        own = bool(x.get("hold")) and x.get("kind", "full") != "overlay"
        out.append({**x, "at": S(x["at"], own), **({"pip": False} if own else {})})  # 멈춘 동안은 말하는 사람이 없다
    zooms = [(S(a), S(b, True)) for a, b in (zooms or [])]
    return subs, extras, out, zooms


def _insert_holds(ff: str, cut: Path, holds: list[tuple[float, float]], fr: int, work: Path) -> Path:
    """잘린 영상의 멈춤 자리마다 D초짜리 빈 화면·무음을 끼워 넣는다(그 위에 자료 영상이 덮인다)."""
    total = _duration(cut)
    pts = [0.0] + [min(max(0.0, T), total) for T, _ in holds] + [total]
    chains, cat = [], []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if b - a > 0.01:
            chains.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
            chains.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]")
            cat += [f"[v{i}]", f"[a{i}]"]
        if i < len(holds):
            D = holds[i][1]
            chains.append(f"color=c=black:s=1920x1080:r={fr}:d={D:.3f},format=yuv420p[hv{i}]")
            chains.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{D:.3f},asetpts=PTS-STARTPTS[ha{i}]")
            cat += [f"[hv{i}]", f"[ha{i}]"]
    chains.append(f"{''.join(cat)}concat=n={len(cat) // 2}:v=1:a=1[v][a]")
    script = work / "hold_filter.txt"
    script.write_text(";\n".join(chains), encoding="utf-8")
    out = work / "잘린영상_멈춤.mp4"
    _fc(ff, ["-y", "-i", str(cut)], script,
        ["-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
         "-c:a", "aac", "-b:a", "256k", "-ar", "48000", str(out)])
    return out


def rerender(out_folder: str, edited: list[dict], log: Callable[[str], None] = print) -> dict:
    """편집 화면에서 고친 자막으로 다시 만든다. keep=False인 줄은 그 구간을 영상에서도 잘라 낸다.
    받아쓰기는 다시 하지 않아서 빠르다."""
    out = Path(out_folder)
    work = out / "작업"
    d = json.loads((work / "edit.json").read_text(encoding="utf-8"))
    st, look = resolve(d["style"])
    keep, cuts = [], []
    for it in edited:
        if it.get("keep", True):
            t = re.sub(r"\s+", " ", str(it.get("t", ""))).strip()
            if t:
                k = {"s": float(it["s"]), "e": float(it["e"]), "t": t}
                for key in ("emph", "chapter", "color", "emph_kind"):  # emph_kind가 빠져 붓글씨 강조가 안 나왔다(대표 편집본 대조)
                    if str(it.get(key) or "").strip():
                        k[key] = str(it[key]).strip()[:40]
                keep.append(k)
        else:
            cuts.append((float(it["s"]) - 0.04, float(it["e"]) + 0.04))
    for a, b in d.get("extra_cuts") or []:  # 회원이 확인한 '같은 말 두 번'의 앞 테이크
        cuts.append((float(a), float(b)))
    db = _db10(work / "voice.wav") if cuts and (work / "voice.wav").exists() else None
    if db is not None:  # 뺀 줄의 경계도 말소리가 아니라 조용한 자리에서
        cuts = [(_quiet_at(db, a + 0.04, -0.12, 0.05), _quiet_at(db, b - 0.04, -0.05, 0.15)) for a, b in cuts]
        try:  # 뺀 줄 경계도 실제 말소리로(말끝 보호·남은 조각 지우기)
            fl, ld = _levels(db)
            vmask = db > fl + 0.30 * max(ld - fl, 12.0)
            ws = json.loads((work / "words.json").read_text(encoding="utf-8"))
            cuts = [_edge_fix(db, vmask, a, b, ws) for a, b in cuts]
        except Exception:  # noqa: BLE001
            pass
    ivs = quant(drop_ranges([tuple(x) for x in d["intervals"]], cuts), out_fps(Path(d["source"])))
    if not ivs:
        raise RuntimeError("남은 장면이 없어요. 한 줄 이상은 남겨 주세요.")
    log("고친 자막으로 다시 만드는 중…")
    look = apply_board(look, d.get("board"))
    d2 = dict(d, intervals=ivs, items=keep)
    lost: list = []
    ins, zms = plan_inserts(d2, look, out.parent, lost)
    from . import compose as _C
    mute = [Path(x["file"]).name for x in ins if x.get("hold") and x.get("file") and not _C._has_audio(x["file"])]
    if mute and not d.get("allow_mute_hold"):
        # 말을 멈추고 보여 주는 자료인데 소리가 없으면 그 몇 초가 무음이 된다(대표 점검 261203: 컨퍼런스 녹화본에 소리 트랙이 없었다)
        raise RuntimeError(f"말을 멈추고 보여 주는 자료에 소리가 없어요: {', '.join(mute[:3])}. 소리가 있는 파일로 바꾸거나"
                           " (원본 장면 가져오기로 소리까지 받기) 그 자료를 말 위에 겹쳐 보여 주기(hold 없이)로 바꿔 주세요.")
    if lost:
        log(f"자료를 찾지 못해 건너뛰었어요: {', '.join(lost[:3])}")
    subs, ex = place(keep, ivs), overlays(keep, ivs)
    holds = hold_list(ins)
    if holds:  # 말을 멈추고 자료 영상만 보여 주는 곳(레퍼런스: '들어보시죠' 뒤 원본 발언 8초): 그 뒤를 모두 미룬다
        subs, ex, ins, zms = apply_holds(holds, subs, ex, ins, zms)
    res = _render(Path(d["source"]), ivs, subs, st, out, work, log, extras=ex, look=look,
                  inserts=ins, zooms=zms, holds=holds)
    d["intervals"], d["items"], d["holds"] = ivs, keep, holds
    (work / "edit.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = cut_check(keep, ivs, silences(work / "voice.wav")) if (work / "voice.wav").exists() else []
    res["cut_check"] = {"lines_with_cut_speech": len(bad), "examples": bad[:8]}
    try:
        res["pd_check"] = pd_check(Path(res.get("final") or out / "최종.mp4"), keep, ivs, holds, ins, ex, work, log)
    except Exception as e:  # noqa: BLE001
        res["pd_check"] = {"ok": None, "error": str(e)[:200]}
    return {**res, "before": round(float(d["total"]), 1), "inserted": len(ins), "zooms": len(zms),
            **({"inserts_missing": lost} if lost else {})}


FILLER_LEFT = {"다시", "아", "어", "음", "에", "그", "엄", "으"}


def pd_check(final: Path, items_: list[dict], ivs, holds, ins, extras, work: Path,
             log: Callable[[str], None] = lambda m: None, model_size: str = "small") -> dict:
    """PD 검수(대표 요청 261203): 완성본을 다시 듣고(받아쓰기) 의도한 자막과 맞춰 본다.
    - 남은 말: 자른 자리 근처에 '다시'·'어' 같은 조각이 들리는지
    - 말끝 잘림: 자른 자리 바로 앞 낱말이 끝까지 들리는지
    - 같은 말 두 번: 완성본에서 같은 말이 연달아 들리는지
    - 멈추고 보여 주는 자료: 그동안 소리가 나는지
    - 강조 자막이 멈춤을 넘어 남는지
    문제가 없으면 ok True. 회원에게 넘기기 전에 Claude가 issues를 보고 고친다."""
    import numpy as np
    import wave
    from difflib import SequenceMatcher
    log("PD 검수: 완성본을 다시 들으며 점검하는 중…")
    qa = work / "qa.wav"
    _run([ffmpeg(), "-y", "-i", str(final), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(qa)])
    with wave.open(str(qa), "rb") as wf:
        x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    from faster_whisper import WhisperModel
    model = WhisperModel(model_size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
    segs, _ = model.transcribe(x, language="ko", word_timestamps=True, condition_on_previous_text=False, vad_filter=False)
    heard = [(float(w.start), float(w.end), w.word.strip()) for sg in segs for w in (sg.words or []) if w.word.strip()]
    issues: list[dict] = []
    # 자른 자리(완성본 시간)
    def shift(t):
        return t + sum(D for T, D in (holds or []) if t > T + 1e-6)
    joins, acc = [], 0.0
    for a, b in ivs:
        acc += b - a
        joins.append(shift(acc))
    ht = [_bare(w[2]) for w in heard]
    want = [_bare(t) for it in items_ for t in str(it.get("t") or "").split()]
    sm = SequenceMatcher(None, want, ht, autojunk=False)
    def near_join(t, r=0.6):
        return any(abs(t - j) <= r for j in joins)
    def mmss(t):
        return f"{int(t // 60)}:{int(t % 60):02d}"
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            for k in range(j1, j2):
                w = heard[k]
                if ht[k] in FILLER_LEFT and near_join(w[0]):
                    issues.append({"kind": "남은 말", "at": mmss(w[0]), "t": round(w[0], 2), "heard": w[2],
                                   "fix": "자른 자리 뒤에 지울 말 조각이 남았어요"})
        if tag == "replace" and i2 - i1 == 1 and j2 - j1 == 1:
            a, b = want[i1], ht[j1]
            if len(a) >= 2 and len(b) < len(a) and a.startswith(b) and near_join(heard[j1][1], 0.5):
                issues.append({"kind": "말끝 잘림", "at": mmss(heard[j1][0]), "t": round(heard[j1][0], 2),
                               "heard": heard[j1][2], "want": a, "fix": "자른 자리 앞 말의 끝음이 잘렸어요"})
    for k in range(len(ht) - 3):  # 같은 말 연달아(2낱말 이상, 사이에 한 낱말까지)
        for g in (2, 3):
            if ht[k] and ht[k:k + 2] == ht[k + g:k + g + 2] and len("".join(ht[k:k + 2])) >= 4:
                issues.append({"kind": "같은 말 두 번", "at": mmss(heard[k][0]), "t": round(heard[k][0], 2),
                               "heard": " ".join(w[2] for w in heard[k:k + g + 2])})
                break
    speech_rms = float(np.median([np.sqrt(np.mean(x[int(w[0] * 16000):int(w[1] * 16000)] ** 2) + 1e-12) for w in heard[:400] if w[1] - w[0] > 0.08] or [0.05]))
    for it in ins or []:  # 멈추고 보여 주는 자료의 소리(말소리 크기의 15%도 안 되면 소리 없음)
        if it.get("hold"):
            a, b = int(float(it["at"]) * 16000), int((float(it["at"]) + float(it["dur"])) * 16000)
            seg = x[a:b]
            if len(seg) and float(np.sqrt(np.mean(seg ** 2))) < 0.15 * speech_rms:
                issues.append({"kind": "자료 소리 없음", "at": mmss(float(it["at"])), "t": float(it["at"]),
                               "fix": "말을 멈추고 보여 주는 동안 소리가 안 나요"})
    for a, b, *r in extras or []:
        if r and r[-1] == "emph" and any(a < T < b and b - a > 4 for T, _ in (holds or [])):
            issues.append({"kind": "강조 자막이 멈춤을 넘음", "at": mmss(a), "t": a})
    rep = {"ok": not issues, "issues": issues[:40], "heard_words": len(heard)}
    try:
        (work / "pd_heard.json").write_text(json.dumps([[round(a, 2), round(b, 2), t] for a, b, t in heard], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    (work / "pd_check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    log("PD 검수: " + ("문제 없음" if not issues else f"확인할 곳 {len(issues)}개"))
    return rep



def plan_inserts(d: dict, look: dict | None, folder: Path | None = None,
                 missing: list | None = None) -> tuple[list[dict], list[tuple[float, float]]]:
    """edit.json의 끼워 넣기(자막 줄 번호 기준)·확대 줄 → 완성본 시간. 파일 경로가 이름뿐이면 촬영 폴더·자료 폴더에서 찾는다."""
    ivs, its = [tuple(x) for x in d["intervals"]], d["items"]
    out, zooms = [], []
    look = look or {}
    avg = float(((look.get("broll") or {}).get("avg_sec")) or 5)
    roots = [r for r in [folder, (folder / "자료") if folder else None, folder.parent if folder else None,
                         (folder.parent / "자료") if folder else None,
                         Path(d.get("src_folder") or "."), Path(d.get("src_folder") or ".") / "자료"] if r]
    board = d.get("board") or {}
    for n, x in enumerate(d.get("inserts") or []):
        if board.get(f"ins:{n}") and not x.get("variant"):  # 스토리보드에서 고른 방식
            x = {**x, "variant": board[f"ins:{n}"]}
        if "s" in x:
            src_s = float(x["s"])
        else:
            i = int(x.get("line", 0)) - 1
            if not (0 <= i < len(its)):
                continue
            src_s = its[i]["s"]
        if (x.get("kind") == "mg") or x.get("mg"):  # 모션그래픽: 파일 없이 틀·데이터로 콘봇이 그린다
            at0 = _remap(src_s, ivs)
            dat = _mg_data(x.get("data") or {}, its, ivs, at0, roots)
            if x.get("end_s") is not None and not x.get("dur"):  # 그 줄이 끝날 때까지(촬영본 시간으로 저장된 것)
                x = {**x, "dur": max(1.0, round(_remap(float(x["end_s"]), ivs) - at0 + 0.25, 2))}
            elif x.get("end_line") and not x.get("dur"):  # 그 줄이 끝날 때까지
                j = int(x["end_line"]) - 1
                if 0 <= j < len(its):
                    x = {**x, "dur": max(1.0, round(_remap(its[j]["e"], ivs) - at0 + 0.25, 2))}
            out.append({"kind": "mg", "mg": x.get("mg"), "data": dat, "at": round(at0, 2),
                        "dur": float(x.get("dur") or 5), "file": "", "label": x.get("label") or "",
                        **{k: x[k] for k in ("x", "y", "pip", "keywords", "sfx", "variant") if k in x}})
            continue
        f = Path(str(x.get("file", "")))
        if not f.is_absolute():
            f = next((r / f for r in roots if (r / f).exists()), f)
        if not f.exists():
            if missing is not None:
                missing.append(str(x.get("file")))
            continue
        at = _remap(src_s, ivs)
        out.append({"kind": x.get("kind") or "full", "file": str(f), "at": round(at, 2),
                    "dur": float(x.get("dur") or avg), "start": float(x.get("start") or 0),
                    "label": x.get("label") or "", "subs": x.get("subs") or [],
                    **{k: x[k] for k in ("x", "y", "frame", "scale", "pip", "crop", "keywords", "aspect", "focus_x", "tilt", "sfx", "variant", "hold", "after") if k in x}})
    for a, b in d.get("zooms") or []:
        zooms.append((round(_remap(float(a), ivs), 2), round(_remap(float(b), ivs), 2)))
    return sorted(out, key=lambda z: z["at"]), zooms


def _lines_to_src(data, its: list):
    """모션그래픽 데이터의 …at_line(지금 자막 줄 번호) → …at_src(그 줄의 촬영본 시작 시간)."""
    if isinstance(data, list):
        return [_lines_to_src(v, its) for v in data]
    if not isinstance(data, dict):
        return data
    out = {}
    for k, v in data.items():
        if k.endswith("at_line") and str(v).strip().isdigit() and 0 < int(v) <= len(its):
            out[k[:-5] + "_src"] = float(its[int(v) - 1]["s"])
            continue
        out[k] = _lines_to_src(v, its)
    return out


def _mg_data(data, its: list, ivs: list, at0: float, roots: list):
    """모션그래픽 데이터 손질: at_line(자막 줄 번호) → 그래픽 시작 기준 초(…_at_line → …_at), 자료 이름 → 파일 경로."""
    if isinstance(data, list):
        return [_mg_data(v, its, ivs, at0, roots) for v in data]
    if not isinstance(data, dict):
        return data
    out = {}
    for k, v in data.items():
        if k.endswith("at_src") and isinstance(v, (int, float)):  # 촬영본 시간(줄 번호를 미리 바꿔 둔 것)
            out[k[:-4]] = round(max(0.0, _remap(float(v), ivs) - at0), 2)
            continue
        if k.endswith("at_line") and isinstance(v, (int, float, str)) and str(v).strip().isdigit():
            i = int(v) - 1
            if 0 <= i < len(its):
                out[k[:-5]] = round(max(0.0, _remap(its[i]["s"], ivs) - at0), 2)
            continue
        if k in ("image", "photo") and isinstance(v, str) and v and not Path(v).is_absolute():
            f = next((r / v for r in roots if (r / v).exists()), None)
            out[k] = str(f) if f else v
            continue
        out[k] = _mg_data(v, its, ivs, at0, roots)
    return out


def source_time(t: float, ivs: list[tuple[float, float]]) -> float:
    """완성본 시간 → 촬영본 시간 (_remap의 반대)."""
    acc = 0.0
    for a, b in ivs:
        if acc + (b - a) >= t:
            return a + (t - acc)
        acc += b - a
    return ivs[-1][1] if ivs else t


def preview(out_folder: str, look: dict | None, times: list[float], dest: str, source: str | None = None,
            fonts: str | None = None, edit_json: Path | None = None) -> list[str]:
    """편집 시안: 영상을 다시 만들지 않고, 고른 순간의 완성 화면(색·챕터 탭·끼워 넣기·작은 창·제목 화면·자막)을 사진으로. 몇 초면 끝난다."""
    from . import compose
    import numpy as np
    from PIL import Image
    out, dst = Path(out_folder), Path(dest)
    dst.mkdir(parents=True, exist_ok=True)
    d = json.loads(Path(edit_json or (out / "작업" / "edit.json")).read_text(encoding="utf-8"))
    ivs, its = [tuple(x) for x in d["intervals"]], d["items"]
    st, _ = resolve(d.get("style") or "유잡스 기본")
    src = Path(source or d["source"])
    ex = overlays(its, ivs)
    lost: list = []
    try:
        ins, zms = plan_inserts(d, look, out.parent, lost)
    except Exception:  # noqa: BLE001
        ins, zms = [], []
    _, ass = write_subs(place(its, ivs), dst, st, extras=ex, look=look, inserts=ins)
    fonts_dir = Path(fonts) if fonts else net.BASE / "ui" / "fonts"
    ass_arg = str(ass).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    fonts_arg = str(fonts_dir).replace("\\", "/").replace(":", "\\:")
    chs = [(a, re.sub(r"^\s*\d{1,2}\s*", "", re.sub(r"\{[^}]*\}", "", t)).strip()) for a, b, t, k in ex if k == "chapter"]
    lk = dict(look or {})
    if (lk.get("zoom") or {}).get("breath"):  # 개선 방식의 '번갈아 당기기'도 시안에 보이게
        lk["_lines"] = [(float(a), float(b)) for a, b, _ in place(its, ivs)]
        lk["_inserts"] = ins
    ch = lk.get("chapter") or {}
    mode = ch.get("mode", "card") if ch.get("enabled", True) else "off"
    tdur = float(ch.get("title_sec", 2.4))
    pipc = ((lk.get("broll") or {}).get("pip") or {}) if isinstance(lk.get("broll"), dict) else {}
    tn, files = tone(src), []
    boxes: dict = {}  # 시안에 실제로 놓인 자료 카드·휴대폰 자리 [x,y,w,h] — 비교판이 레퍼런스와 숫자로 비교

    def _box(img, x, y, i):
        a = np.asarray(img.getchannel("A"))
        ys, xs = np.where(a > 200)
        if len(xs):
            boxes[str(i)] = [int(x + xs.min()), int(y + ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
    for i, t in enumerate(times):
        base = dst / f"_base_{i}.png"
        f = dst / f"시안_{i + 1:02d}.jpg"
        ems = [(a, b) for a, b, tx, k in ex if k == "emph"]
        zoom = compose.zoom_at(compose.zoom_plan(lk, zms, ems), t)
        cx = cy = 0.5
        anc = (lk.get("zoom") or {}).get("anchor")
        if isinstance(anc, (list, tuple)) and len(anc) == 2:
            cx, cy = float(anc[0]), float(anc[1])
        if zoom > 1 and (lk.get("zoom") or {}).get("face"):
            if "_fx" not in lk:
                lk["_fx"] = compose.subject_x(src)
            cx, cy = lk["_fx"], 0.42
        zf = (f"scale={int(1920 * zoom) // 2 * 2}:{int(1080 * zoom) // 2 * 2},crop=1920:1080:'(iw-ow)*{cx:.3f}':'(ih-oh)*{cy:.3f}',"
              if zoom > 1 else "")
        vf = (f"{tn}scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,{zf}"
              f"{grade_filter(look)}format=rgb24")
        _run([ffmpeg(), "-y", "-ss", f"{source_time(t, ivs):.3f}", "-i", str(src), "-frames:v", "1", "-vf", vf, str(base)])
        im = Image.open(base).convert("RGBA")
        if (lk.get("emphasis") or {}).get("darken") and any(a <= t <= b for a, b in ems):
            im.alpha_composite(Image.open(compose.gradient(dst / "_grad.png", float(lk["emphasis"]["darken"]))).convert("RGBA"))
        speaker = im.copy()
        cur = [k for k, (a, _) in enumerate(chs) if a <= t]
        if cur and mode in ("tabs", "tabs+title"):
            tp = compose.tabs_png([c[1] for c in chs], cur[-1], dst / f"_tabs_{i}.png", fonts_dir, ch.get("tabs"))
            tg = Image.open(tp).convert("RGBA")
            tc = ch.get("tabs") or {}
            im.alpha_composite(tg, (int(tc.get("x", 56)), int(tc.get("y", 40))))
        for k, it in enumerate(ins):
            a, b = float(it["at"]), float(it["at"]) + float(it["dur"])
            if not (a <= t <= b):
                continue
            fr = dst / f"_ins_{i}.png"
            if it.get("kind") == "mg":  # 모션그래픽: 그 순간의 한 장
                from . import motion
                st_ = motion.still(str(it.get("mg")), {**({"values": True} if (lk.get("mg") or {}).get("values") else {}),
                                                       **({"director": True} if compose.is_plus(it, lk) else {}), **(it.get("data") or {})},
                                   b - a, at=min(t - a, b - a - 0.05),
                                   look=lk.get("mg")).convert("RGBA")
                if motion.KINDS.get(str(it.get("mg")), {}).get("type") == "overlay":
                    ps = motion.pos(str(it.get("mg"))) or (48, 120)
                    im.alpha_composite(st_, (int(it.get("x", ps[0])), int(it.get("y", ps[1]))))
                    continue
                pic = st_.convert("RGB")
                it = {**it, "kind": "full"}
            fp = Path(it["file"]) if it.get("file") else None
            if it.get("kind") == "mg" or fp is None:
                pass
            elif fp.suffix.lower() in compose.IMG_EXT:
                pic = Image.open(fp).convert("RGB")
            else:
                _run([ffmpeg(), "-y", "-ss", f"{float(it.get('start') or 0) + (t - a):.2f}", "-i", str(fp), "-frames:v", "1", str(fr)])
                pic = Image.open(fr).convert("RGB")
            if it.get("kind") == "popup":
                pop = (lk.get("broll") or {}).get("popup") or {}
                pic.save(fr)
                frm = str(it.get("frame") or pop.get("frame") or "white")
                phone = frm == "phone"
                fx = compose._f(it.get("focus_x"))
                if fx is None and phone and fp is not None and fp.suffix.lower() not in compose.IMG_EXT:
                    fx = compose.subject_x(fp)  # 완성본과 같은 방식(사람 쪽)으로 자른다
                sc = float(it.get("scale") or (pop.get("phone_scale", 0.2) if phone else pop.get("scale", 0.4)))
                plus = compose.is_plus(it, lk)
                D = compose.DIRECTOR
                asp = compose._f(it.get("aspect", None if phone else pop.get("aspect")))
                cw = int(1920 * sc)
                if plus:
                    cw = int(1920 * D["phone_scale"]) if phone else (int(1080 * D["card_h"] * (asp or 0.75)) if (asp or 0) < 1.2 else 960)
                cp = compose.card(fr, dst / f"_card_{i}.png", width=cw,
                                  border=int(pop.get("border", 6) * (1.4 if plus and not phone else 1)), radius=int(pop.get("radius", 14)), frame=frm,
                                  aspect=asp, focus_x=fx,
                                  shadow=pop.get("shadow", True), phone_aspect=float(pop.get("phone_aspect", 2.05)))
                cim = Image.open(cp).convert("RGBA")
                if plus:  # 감독판: 뒤는 어둡고 흐리게, 자료를 크게 왼쪽에
                    from PIL import ImageFilter
                    im = im.filter(ImageFilter.BoxBlur(D["blur"]))
                    im.alpha_composite(Image.new("RGBA", im.size, (0, 0, 0, int(255 * D["dim"]))))
                    cim = cim.rotate(-(D["phone_tilt"] if phone else D["card_tilt"]), resample=Image.BICUBIC, expand=True)
                    cx, cy = (D["phone_cx"], D["phone_cy"]) if phone else (D["card_cx"], D["card_cy"])
                    px_, py_ = int(1920 * cx - cim.width / 2), int(1080 * cy - cim.height / 2)
                    im.alpha_composite(cim, (px_, py_))
                    _box(cim, px_, py_, i)
                    continue
                if phone:  # 완성본처럼 살짝 기울이고 휴대폰 자리에
                    cim = cim.rotate(-float(it.get("tilt", pop.get("phone_tilt", -4))), resample=Image.BICUBIC, expand=True)
                    px_, py_ = int(it.get("x", pop.get("phone_x", 70))), int(it.get("y", pop.get("phone_y", 110)))
                    im.alpha_composite(cim, (px_, py_))
                    _box(cim, px_, py_, i)
                    continue
                def num(v, dflt, wh, cw):
                    try:
                        return int(float(v))
                    except (TypeError, ValueError):
                        return (wh - cw) // 2 + dflt
                x = num(it.get("x", pop.get("x")), 0, 1920, cim.width)
                y = num(it.get("y", pop.get("y")), -60, 1080, cim.height)
                if pop.get("dim", True):
                    im.alpha_composite(Image.new("RGBA", im.size, (0, 0, 0, 90)))
                im.alpha_composite(cim, (x, y))
                _box(cim, x, y, i)
            else:
                cr = it.get("crop")
                if isinstance(cr, (list, tuple)) and len(cr) == 4:
                    pic = pic.crop((int(cr[0]), int(cr[1]), int(cr[0]) + int(cr[2]), int(cr[1]) + int(cr[3])))
                s_ = max(1920 / pic.width, 1080 / pic.height)
                if compose.is_plus(it, lk) and it.get("kind") != "mg" and not it.get("mg"):  # 감독판: 천천히 다가가기(완성본과 같게)
                    s_ *= 1 + 0.08 * min(1.0, max(0.0, (t - a) / max(b - a, 0.5)))
                pic = pic.resize((int(pic.width * s_ + 1), int(pic.height * s_ + 1)))
                pic = pic.crop(((pic.width - 1920) // 2, (pic.height - 1080) // 2, (pic.width - 1920) // 2 + 1920, (pic.height - 1080) // 2 + 1080))
                im = pic.convert("RGBA")
                if compose.is_plus(it, lk) and it.get("kind") != "mg" and not it.get("mg"):
                    yy, xx = np.mgrid[0:1080, 0:1920].astype(np.float32)
                    r2 = ((xx - 960) / 960) ** 2 + ((yy - 540) / 540) ** 2
                    vig = Image.fromarray(np.clip(r2 * 70, 0, 120).astype(np.uint8))
                    im.paste(Image.new("RGBA", im.size, (0, 0, 0, 255)), (0, 0), vig)
                bub = (not it.get("pip", pipc.get("enabled", False)) and compose.is_plus(it, lk)
                       and it.get("kind") != "mg" and not it.get("mg"))
                if it.get("pip", pipc.get("enabled", False)) or bub:
                    pipc_keep = pipc
                    if bub:  # 감독판: 말하는 사람 동그란 창(완성본과 같게)
                        pipc = dict(compose.BUBBLE, _sx=pipc.get("_sx")) if pipc.get("_sx") is not None else dict(compose.BUBBLE)
                    pw, ph = int(pipc.get("w", 424)), int(pipc.get("h", 604))
                    px, py = int(pipc.get("x", 1438)), int(pipc.get("y", 148))
                    r, bd = int(pipc.get("radius", 30)), int(pipc.get("border", 3))
                    cw = int(speaker.height * pw / ph)
                    if pipc.get("center_x") in (None, "auto", ""):
                        if "_sx" not in pipc:
                            pipc = dict(pipc, _sx=compose.subject_x(src))
                        sxv = pipc["_sx"]
                    else:
                        sxv = float(pipc["center_x"])
                    cx = int(min(max(sxv * speaker.width - cw / 2, 0), speaker.width - cw))
                    sp = speaker.crop((cx, 0, cx + cw, speaker.height)).resize((pw, ph))
                    pl = Image.open(compose.plate(pw, ph, r, bd, dst / "_plate.png")).convert("RGBA")
                    im.alpha_composite(pl, (px - bd - 24, py - bd - 24))
                    mk = Image.open(compose.rounded_mask(pw, ph, r, dst / "_mask.png")).convert("L")
                    im.paste(sp.convert("RGB"), (px, py), mk)
                    if bub:
                        pipc = dict(pipc_keep, _sx=pipc.get("_sx")) if pipc.get("_sx") is not None else pipc_keep
        title = False
        for k, (a, name) in enumerate(chs):
            if mode in ("title", "tabs+title") and a <= t <= a + tdur:
                im = Image.open(compose.title_png(k + 1, name, dst / f"_title_{i}.png", fonts_dir, ch.get("title"))).convert("RGBA")
                title = True
        im.convert("RGB").save(base)
        burn = "" if title else f",ass='{ass_arg}':fontsdir='{fonts_arg}'"  # 제목 화면은 자막 위를 덮는다
        _run([ffmpeg(), "-y", "-i", str(base), "-vf", f"setpts=PTS-STARTPTS+{t:.3f}/TB{burn}",
              "-frames:v", "1", "-q:v", "3", str(f)])
        files.append(str(f))
    (dst / "boxes.json").write_text(json.dumps(boxes), encoding="utf-8")
    for junk in dst.glob("_*.png"):
        try:
            junk.unlink()
        except OSError:
            pass
    return files


CHUNK = 40  # 한 번에 자르는 구간 수. 긴 영상(구간 수백 개)을 한 번에 자르면 ffmpeg가 메모리 부족으로 멈춘다.


FADE = 0.008  # 컷 이음새 소리 페이드(초). 없으면 이음새마다 배경 소리가 뚝 끊기고 '틱' 소리가 난다(소음 섞은 실측)


def _audio_cut(ch: list[tuple[float, float]], a0: float) -> str:
    """남길 구간마다 소리를 샘플 단위로 잘라(구간 경계가 프레임 칸이라 화면 길이와 정확히 같다) 앞뒤에 짧은 페이드를 넣고 잇는다."""
    k = len(ch)
    sr = 48000
    parts = [f"[0:a]aresample={sr},asplit={k}" + "".join(f"[x{i}]" for i in range(k))]
    for i, (a, b) in enumerate(ch):
        s0, s1 = int(round((a - a0) * sr)), int(round((b - a0) * sr))
        d = (s1 - s0) / sr
        f = f",afade=t=in:d={FADE},afade=t=out:st={max(0.0, d - FADE):.5f}:d={FADE}" if d > FADE * 3 else ""
        parts.append(f"[x{i}]atrim=start_sample={max(0, s0)}:end_sample={s1},asetpts=PTS-STARTPTS{f}[y{i}]")
    parts.append("".join(f"[y{i}]" for i in range(k)) + f"concat=n={k}:v=0:a=1[a]")
    return ";".join(parts)


def _fc(ff: str, args_before: list[str], script: Path, args_after: list[str]) -> None:
    """필터 스크립트 파일로 ffmpeg 실행 (ffmpeg 7.1+ 방식, 안 되면 옛 방식)."""
    try:
        _run([ff, *args_before, "-/filter_complex", str(script), *args_after])
    except RuntimeError as e:
        if "filter_complex" not in str(e) and "Option not found" not in str(e) and "Unrecognized" not in str(e):
            raise
        _run([ff, *args_before, "-filter_complex_script", str(script), *args_after])


def edit_by_number(out_folder: str, drop=None, fix=None, emphasis=None, chapters=None,
                   log: Callable[[str], None] = print, inserts=None, zoom=None, style: str | None = None,
                   render: bool = True, color=None, emphasis_kind=None, cut_suspects=None) -> dict:
    """자막 줄 번호(1부터)로 한꺼번에 고쳐 다시 만든다. drop: 뺄 줄, fix: {번호: 고친 글},
    emphasis: {번호: 위쪽 강조 문구}, chapters: {번호: 챕터 이름}. 없는 번호는 알려 주고 건너뛴다."""
    d = load_edit(out_folder)
    its = [dict(x, keep=True) for x in d["items"]]
    n = len(its)
    missing = []

    def idx(k):
        try:
            i = int(str(k).strip()) - 1
        except ValueError:
            i = -1
        if 0 <= i < n:
            return i
        missing.append(str(k))
        return None
    for k in drop or []:
        i = idx(k)
        if i is not None:
            its[i]["keep"] = False
    learned = []
    for k, v in (fix or {}).items():
        i = idx(k)
        if i is not None and str(v).strip():
            learned.append((str(its[i]["t"]), str(v).strip()))
            its[i]["t"] = str(v).strip()
    try:  # 고친 낱말을 기억해 다음 영상부터 자동으로(받아쓰기 고침 사전)
        from . import fixdict
        fixdict.learn(learned)
    except Exception:  # noqa: BLE001
        pass
    for k, v in (emphasis or {}).items():
        i = idx(k)
        if i is not None:
            its[i]["emph"] = str(v).strip()
    for k, v in (chapters or {}).items():
        i = idx(k)
        if i is not None:
            its[i]["chapter"] = str(v).strip()
    for k, v in (emphasis_kind or {}).items():  # 강조 줄 글씨 종류(예: 놀람·과장 반응은 빨간 붓글씨 'brush')
        i = idx(k)
        if i is not None and str(v or "").strip():
            its[i]["emph_kind"] = str(v).strip()
    for k, v in (color or {}).items():  # 그 줄 자막 글자색(인용·속마음 줄을 노랗게)
        i = idx(k)
        if i is not None:
            c = str(v or "").strip()
            its[i]["color"] = {"yellow": "#FFE14D", "노랑": "#FFE14D", "red": "#FF4B4B", "빨강": "#FF4B4B"}.get(c, c)
    if cut_suspects:  # 확인받은 '같은 말 두 번' → 앞 테이크를 잘라 낼 구간으로 저장
        work = Path(out_folder) / "작업"
        try:
            sus = {x["id"]: x for x in json.loads((work / "repeat_suspects.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            sus = {}
        dj = json.loads((work / "edit.json").read_text(encoding="utf-8"))
        ex = [list(x) for x in dj.get("extra_cuts") or []]
        for k in cut_suspects:
            x = sus.get(str(k).strip().upper())
            if x and [x["s"], x["e"]] not in ex:
                ex.append([x["s"], x["e"]])
            elif not x:
                missing.append(str(k))
        dj["extra_cuts"] = ex
        (work / "edit.json").write_text(json.dumps(dj, ensure_ascii=False, indent=1), encoding="utf-8")
    if inserts is not None or zoom is not None or style:  # 끼워 넣기·확대·스타일은 edit.json에 남겨 다시 만들 때도 유지
        work = Path(out_folder) / "작업"
        dj = json.loads((work / "edit.json").read_text(encoding="utf-8"))
        def at_line(k):  # 줄 번호 → 촬영본 시간(줄을 빼도 자리가 안 밀리게 시간으로 저장)
            i = idx(k)
            return (its[i]["s"], its[i]["e"]) if i is not None else None
        if inserts is not None:
            keep_ins = []
            for x in inserts:
                if isinstance(x, dict) and (x.get("file") or x.get("kind") == "mg" or x.get("mg")) and x.get("line"):
                    se = at_line(x["line"])
                    if se:
                        s0 = se[0]
                        li = its[idx(x["line"])]
                        if x.get("hold") and not str(x.get("after") or "").strip():
                            # 말 멈추고 보여 주기는 '들어보시죠·보시죠' 같은 말이 끝난 뒤에(대표 점검 261203: 줄 나눔이 바뀌자
                            # '미스터비스트의 | 답변부터 들어보시죠' 줄 앞에 들어가 말이 끊기고 자료 뒤에 '들어보시죠'가 나왔다)
                            cue = re.search(r"(들어\s*보시죠|보시죠|보실까요|보겠습니다|들어\s*볼게요|보세요|볼까요)", str(li.get("t") or ""))
                            if cue:
                                x = {**x, "after": cue.group(1)}
                        if str(x.get("word") or "").strip() and not str(x.get("after") or "").strip():
                            # 사진·자료가 그 낱말을 말하는 순간에(개선판 기본: '금 시세'라고 할 때 금 사진)
                            s0 = _word_time(Path(out_folder), li, str(x["word"]))
                        if str(x.get("after") or "").strip():  # 그 줄 안의 이 말이 끝난 뒤에(줄 중간에서 멈출 때: '한 번 보시죠 | 미스터…')
                            s0 = _after_time(Path(out_folder), its[idx(x["line"])], str(x["after"]))
                        x2 = {**x, "s": s0}
                        # 줄 번호는 지금(줄을 빼기 전) 번호라, 빼고 나면 밀린다 → 촬영본 시간으로 바꿔 저장(대표 점검에서 발견:
                        # 앞에서 4줄을 빼자 뒤 도식들의 등장·끝 시점이 몇 줄씩 늦어졌다)
                        if x.get("end_line"):
                            ee = at_line(x["end_line"])
                            if ee:
                                x2["end_s"] = ee[1]
                        if isinstance(x.get("data"), (dict, list)):
                            x2["data"] = _lines_to_src(x["data"], its)
                        keep_ins.append(x2)
            dj["inserts"] = keep_ins
        if zoom is not None:
            dj["zooms"] = [list(se) for se in (at_line(z) for z in zoom) if se]
        if style:
            dj["style"] = style
        (work / "edit.json").write_text(json.dumps(dj, ensure_ascii=False, indent=1), encoding="utf-8")
    its = _split_emph_lines(Path(out_folder), its)
    if not render:  # 시안·비교판용: 영상은 만들지 않고 고친 내용(강조·챕터·오타)만 저장. 뺄 줄은 영상을 만들 때 반영
        work = Path(out_folder) / "작업"
        dj = json.loads((work / "edit.json").read_text(encoding="utf-8"))
        dj["items"] = [{k: v for k, v in x.items() if k != "keep"} for x in its]
        dj["pending_drop"] = [str(k) for k in (drop or [])]
        (work / "edit.json").write_text(json.dumps(dj, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"saved": True, "rendered": False, "missing": sorted(set(missing)),
                "next": "compare_board로 비교판을 만들어 회원에게 보여 주세요. 좋다고 하면 edit_video를 render 없이 다시 불러 영상을 만들어요."}
    res = rerender(out_folder, its, log)
    res["missing"] = sorted(set(missing))
    return res


def render_mg(inserts: list[dict], work: Path, fps: int, log: Callable[[str], None] = lambda m: None, mg_look: dict | None = None) -> list[dict]:
    """끼워 넣기 중 모션그래픽(kind 'mg')을 영상 파일로 그려 일반 끼워 넣기로 바꾼다."""
    from . import motion
    out = []
    for k, it in enumerate(inserts):
        if it.get("kind") != "mg":
            out.append(it)
            continue
        try:
            log(f"모션그래픽 그리는 중: {it.get('mg')}")
            dat = dict(it.get("data") or {})
            if (mg_look or {}).get("values"):
                dat.setdefault("values", True)
            if it.get("variant") == "plus" or (mg_look or {}).get("director"):  # 감독판 그래프
                dat.setdefault("director", True)
            f, typ = motion.render(str(it.get("mg")), dat, float(it["dur"]), work / f"mg_{k}", fps=30, ffmpeg=ffmpeg(),
                                   look=mg_look)
            ps = motion.pos(str(it.get("mg")))
            extra = {"x": ps[0], "y": ps[1]} if ps and "x" not in it else {}
            out.append({**it, **extra, "file": str(f), "kind": "full" if typ == "full" else "overlay", "start": 0})
        except Exception as e:  # noqa: BLE001
            log(f"모션그래픽을 못 그렸어요({it.get('mg')}): {str(e)[:80]}")
    return out


def bgm_cfg(look: dict | None) -> dict | None:
    """배경음악 설정: 편집 스타일에 있으면 그것, 없으면 앱 설정(영상 만들기 화면에서 고른 것)."""
    if isinstance(look, dict) and isinstance(look.get("bgm"), dict):
        return look["bgm"]
    try:
        from . import run as R
        b = R.load_settings().get("bgm")
    except Exception:  # noqa: BLE001
        return None
    return b if isinstance(b, dict) and any(b.get(k) not in (None, "", "none") for k in ("intro", "outro", "under")) else None


def _render(joined: Path, ivs: list[tuple[float, float]], subs, st: dict, out: Path, work: Path,
            log: Callable[[str], None] = lambda m: None, extras=None, look: dict | None = None,
            inserts: list[dict] | None = None, zooms: list[tuple[float, float]] | None = None,
            holds: list[tuple[float, float]] | None = None) -> dict:
    """1) 남길 구간을 CHUNK개씩 잘라 조각 파일로 2) 조각을 이어 붙이고 3) 자막·음량을 넣어 최종본.
    look: 회원이 고른 편집 스타일(자막 모양·로고·색감 등, planner/style.py)."""
    ff = ffmpeg()
    srt, ass = write_subs(subs, out, st, extras=extras, look=look, inserts=inserts)
    if look and ((look.get("zoom") or {}).get("breath")):  # 개선 방식: 긴 말하기 구간에서 화면 크기를 번갈아(점프컷 느낌)
        look = {**look, "_lines": [(float(a), float(b)) for a, b, _ in subs]}
    tn = tone(joined)
    fr = out_fps(joined)
    parts_dir = work / "조각"
    parts_dir.mkdir(parents=True, exist_ok=True)
    for old in parts_dir.glob("*.mp4"):
        old.unlink()
    chunks = [ivs[i:i + CHUNK] for i in range(0, len(ivs), CHUNK)]
    parts = []
    for n, ch in enumerate(chunks):
        log(f"자르는 중… {n + 1}/{len(chunks)}")
        a0 = max(0.0, ch[0][0] - 0.05)
        dur = ch[-1][1] - a0 + 0.1
        a0 = math.floor(a0 * fr) / fr
        eps = 0.25 / fr
        # 프레임 칸에 맞춘 구간을 [시작, 끝)으로 골라 화면 프레임 수 = 소리 길이가 정확히 같게
        sel = "+".join(f"gte(t,{a - a0 - eps:.5f})*lt(t,{b - a0 - eps:.5f})" for a, b in ch)
        script = work / "cut_filter.txt"
        script.write_text(
            f"[0:v]fps={fr},select='{sel}',setpts=N/FRAME_RATE/TB,{tn}scale=1920:1080:force_original_aspect_ratio=decrease,"
            f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p[v];"
            + _audio_cut(ch, a0), encoding="utf-8")
        part = parts_dir / f"{n:04d}.mp4"
        _fc(ff, ["-y", "-ss", f"{a0:.3f}", "-t", f"{dur:.3f}", "-i", str(joined)], script,
            ["-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
             "-c:a", "aac", "-b:a", "256k", "-ar", "48000", str(part)])
        parts.append(part)
    listing = work / "조각목록.txt"
    listing.write_text("".join("file '" + p.resolve().as_posix().replace("'", "'\\''") + "'\n" for p in parts),
                       encoding="utf-8")
    cut = work / "잘린영상.mp4"
    _run([ff, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(cut)])
    if holds:
        log("자료 영상 자리 만드는 중…")
        cut = _insert_holds(ff, cut, holds, fr, work)
    held = float(sum(D for _, D in (holds or [])))

    log("자막 넣고 음량 맞추는 중…")
    fonts = net.BASE / "ui" / "fonts"
    ass_arg = str(ass).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    fonts_arg = str(fonts).replace("\\", "/").replace(":", "\\:")
    final = out / "최종.mp4"
    bcfg = bgm_cfg(look)
    if bcfg and not (look or {}).get("bgm"):
        look = {**(look or {}), "bgm": bcfg}
    if look or inserts or zooms:
        from . import compose

        def run(args, script=None):
            try:
                _run([ff, *args])
            except RuntimeError as e:
                if script is None or "filter_complex" not in str(e) and "Option not found" not in str(e) and "Unrecognized" not in str(e):
                    raise
                _run([ff, *[("-filter_complex_script" if a == "-/filter_complex" else a) for a in args]])
        inserts = render_mg(inserts or [], work, fr, log, (look or {}).get("mg") if isinstance(look, dict) else None)
        if inserts:
            log(f"자료 {len(inserts)}개 끼워 넣는 중…")
        chs = [(a, re.sub(r"^\s*\d{1,2}\s*", "", re.sub(r"\{[^}]*\}", "", t)).strip()) for a, b, t, k in (extras or []) if k == "chapter"]
        ems = [(a, b) for a, b, t, k in (extras or []) if k == "emph"]
        if isinstance(look, dict) and (look.get("zoom") or {}).get("breath"):  # 말하는 장면 사이사이 확대(레퍼런스 빈도)에 자막 줄 시간이 필요
            look = {**look, "_lines": [(float(x[0]), float(x[1])) for x in subs or []]}
        compose.build(cut, ass, fonts, final, work, look, inserts or [], zooms or [], st["loudness"], grade_filter(look), run,
                      fps=fr, chapters=chs, total=float(sum(b - a for a, b in ivs)) + held, emph=ems)
    else:
        script = work / "filter.txt"
        script.write_text(f"[0:v]ass='{ass_arg}':fontsdir='{fonts_arg}'[v];"
                          f"[0:a]loudnorm=I={st['loudness']}:TP=-1.5:LRA=11[a]", encoding="utf-8")
        _fc(ff, ["-y", "-i", str(cut)], script,
            ["-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final)])
    for p in parts:
        p.unlink(missing_ok=True)
    end_sec = _append_endcard(ff, final, work, fr, log)
    return {"final": str(final), "srt": str(srt), "folder": str(out),
            "after": round(float(sum(b - a for a, b in ivs)) + held, 1), "cuts": len(ivs), "lines": len(subs),
            **({"endcard_sec": end_sec} if end_sec else {})}


def _append_endcard(ff: str, final: Path, work: Path, fr: int, log: Callable[[str], None]) -> float:
    """회원이 올려 둔 '끝 화면 영상'(다음 영상 보기 등)을 최종본 끝에 붙인다. 붙인 길이(초), 없으면 0."""
    try:
        from . import myassets
        ec = myassets.listing().get("endcard")
    except Exception:  # noqa: BLE001
        ec = None
    if not ec or not final.exists():
        return 0.0
    from . import compose
    log("끝 화면 영상 붙이는 중…")
    tmp = work / "끝화면_붙임.mp4"
    has_a = compose._has_audio(ec)
    inputs = ["-y", "-i", str(final), "-i", str(ec)]
    if not has_a:
        inputs += ["-f", "lavfi", "-t", f"{max(0.5, _duration(Path(ec))):.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
    a1 = "[1:a]" if has_a else "[2:a]"
    fc = (f"[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,"
          f"fps={fr},format=yuv420p,setsar=1[ev];{a1}aresample=48000,aformat=channel_layouts=stereo[ea];"
          f"[0:v]setsar=1[v0];[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];"
          f"[v0][a0][ev][ea]concat=n=2:v=1:a=1[v][a]")
    try:
        _run([ff, *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
              "-movflags", "+faststart", str(tmp)])
    except Exception as e:  # noqa: BLE001
        log(f"끝 화면 영상을 붙이지 못했어요({str(e)[:80]}) — 최종본은 그대로예요.")
        return 0.0
    tmp.replace(final)
    return round(_duration(Path(ec)), 1)


# ---------- 스토리보드: 컷마다 '레퍼런스 방식'과 '더 개선된 방식' 사진을 나란히, 회원이 골라서 만든다 ----------
PLUS_WHY = {  # 사진만으로 안 보이는 움직임까지, 개선 방식이 무엇을 바꾸는지 한 줄로
    "talk": "두 줄마다 얼굴 쪽으로 가까운 컷(1.18배)으로 바꿔, 카메라 두 대로 찍은 것처럼 지루함을 덜어요",
    "emph": "강조 줄에서 화면을 확 당기고(1.22배), 강조 자막을 1.2배 크게, 핵심어가 톡 튀어나와요",
    "사진 카드": "자료를 화면 높이의 78%로 크게, 뒤는 흐리고 어둡게 깔아 자료에만 눈이 가요",
    "휴대폰 속 영상": "휴대폰을 크게 왼쪽에 띄우고 뒤는 흐리게, 살짝 둥실 떠 있어요",
    "화면 가득 자료": "자료가 천천히 다가오고 가장자리를 어둡게, 오른쪽 위 동그란 창에 내가 계속 보여요",
    "막대 그래프": "말하는 막대만 빛나고 나머지는 흐리게, 숫자가 올라가며 세어져요",
    "선 그래프": "두 선 사이를 색으로 채우고 '격차'를 짚어 줘서 차이가 한눈에 보여요",
    "아이콘 목록": "아이콘과 글씨를 크게, 왼쪽을 어둡게 깔아 멀리서도 읽혀요",
}


def _plus_why(key: str, label: str) -> str:
    if key in PLUS_WHY:
        return PLUS_WHY[key]
    return next((v for k, v in PLUS_WHY.items() if k in label), "레퍼런스보다 크고 또렷하게 보여 줘요")


MG_NAMES = {"bars": "막대 그래프", "lines": "선 그래프", "counter": "숫자 세기", "title": "큰 글씨", "list": "아이콘 목록", "dots": "점 판",
            "search": "검색창", "compare": "좌우 비교", "tags": "꼬리표", "spec": "라벨 카드", "inset": "동그란 사진 창"}


def _cut_label(x: dict) -> str:
    if x.get("kind") == "mg" or x.get("mg"):
        return "모션그래픽 · " + MG_NAMES.get(str(x.get("mg")), str(x.get("mg")))
    if x.get("kind") == "popup":
        return "휴대폰 속 영상" if str(x.get("frame") or "") == "phone" else "사진 카드"
    return "화면 가득 자료"


def storyboard(out_folder: str, log: Callable[[str], None] = lambda m: None) -> dict:
    """끼워 넣기·강조 자막·긴 말하기 구간을 컷으로 나눠, 컷마다 두 방식의 시안 사진을 만든다(영상은 만들지 않음, 1분 안팎).
    결과는 작업/스토리보드/storyboard.json. 회원이 고른 것은 edit.json의 board에 남고 다시 만들 때 반영된다."""
    from . import compose
    from . import style as SY
    out = Path(out_folder)
    work = out / "작업"
    d = json.loads((work / "edit.json").read_text(encoding="utf-8"))
    _, look = resolve(d.get("style") or "유잡스 기본")
    if not look:
        raise RuntimeError("스토리보드는 레퍼런스로 만든 편집 스타일에서 쓸 수 있어요. 편집 스타일을 먼저 골라 주세요.")
    ivs, its = [tuple(x) for x in d["intervals"]], d["items"]
    board = d.get("board") or {}
    base = {k: v for k, v in look.items() if k != "plus"}
    cuts = []
    for n, x in enumerate(d.get("inserts") or []):
        if "s" in x:
            src_s = float(x["s"])
        else:
            i = int(x.get("line", 0)) - 1
            if not (0 <= i < len(its)):
                continue
            src_s = its[i]["s"]
        at, dur = _remap(src_s, ivs), float(x.get("dur") or 5)
        line = next((it["t"] for it in its if it["s"] <= src_s + 0.05 <= it["e"] + 0.3), "")
        if str(x.get("mg")) in ("dots", "counter", "title"):  # 아직 개선 방식이 없는 틀은 고를 게 없어서 빼요
            continue
        cuts.append({"key": f"ins:{n}", "label": _cut_label(x), "t": round(at + max(0.3, min(dur * 0.75, dur - 0.4)), 2),
                     "line": line, "choice": board.get(f"ins:{n}", "ref")})
    ex = overlays(its, ivs)
    ems = [(a, b, t) for a, b, t, k in ex if k == "emph"]
    if ems:
        a, b, t = ems[0]
        cuts.append({"key": "emph", "label": "강조 자막 (모든 강조 줄에 같이)", "t": round(max(a + 0.2, b - 0.25), 2), "line": t,
                     "choice": board.get("emph", "ref")})
    lines_ = [(a, b) for a, b, _ in place(its, ivs)]
    ins0, zms0 = plan_inserts(d, base, out.parent, [])
    plan = compose.zoom_plan({**apply_board(base, {"talk": "plus"}), "_lines": lines_, "_inserts": ins0},
                             zms0, [(a, b) for a, b, _ in ems])
    talk = next((p for p in plan if p[2] == "cut" and p[0] > 10), None)
    if talk:
        cuts.append({"key": "talk", "label": "긴 말하기 구간 (한자리 촬영)", "t": round((talk[0] + talk[1]) / 2, 2),
                     "line": next((t for a, b, t in place(its, ivs) if a <= (talk[0] + talk[1]) / 2 <= b), ""),
                     "choice": board.get("talk", "ref")})
    cuts.sort(key=lambda c: c["t"])
    dst = work / "스토리보드"
    dst.mkdir(parents=True, exist_ok=True)
    times = [c["t"] for c in cuts]
    log(f"컷 {len(cuts)}개 시안 만드는 중…")
    d_ref = dict(d, board={})
    d_plus = dict(d, board={c["key"]: "plus" for c in cuts})
    (work / "_sb_ref.json").write_text(json.dumps(d_ref, ensure_ascii=False), encoding="utf-8")
    (work / "_sb_plus.json").write_text(json.dumps(d_plus, ensure_ascii=False), encoding="utf-8")
    ref_imgs = preview(str(out), base, times, str(dst / "레퍼런스"), edit_json=work / "_sb_ref.json")
    plus_look = apply_board(SY.with_plus({**base, "plus": {"items": ["numbers"]}}), {"emph": "plus", "talk": "plus"})
    plus_imgs = preview(str(out), plus_look, times, str(dst / "개선"), edit_json=work / "_sb_plus.json")
    for c, r, p in zip(cuts, ref_imgs, plus_imgs):
        c["ref_img"], c["plus_img"] = r, p
        c["time"] = f"{int(c['t'] // 60)}:{int(c['t'] % 60):02d}"
        c["why"] = _plus_why(c["key"], c["label"])
    res = {"cuts": cuts, "folder": str(out), "made": datetime_now()}
    (dst / "storyboard.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def datetime_now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def board_choose(out_folder: str, key: str, choice: str) -> dict:
    """스토리보드에서 컷 하나의 방식을 고른다('ref' 레퍼런스 방식 / 'plus' 더 개선된 방식)."""
    if choice not in ("ref", "plus"):
        raise ValueError("choice는 'ref' 또는 'plus'예요.")
    work = Path(out_folder) / "작업"
    d = json.loads((work / "edit.json").read_text(encoding="utf-8"))
    d.setdefault("board", {})[key] = choice
    (work / "edit.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    sb = work / "스토리보드" / "storyboard.json"
    if sb.exists():
        j = json.loads(sb.read_text(encoding="utf-8"))
        for c in j.get("cuts", []):
            if c["key"] == key:
                c["choice"] = choice
        sb.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
    return d["board"]
