"""컷편집 점검용 '가상 원본' 만들기 + 채점.

잘 편집된 레퍼런스(사람이 컷편집한 최종본)의 소리를 거꾸로 '찍은 그대로의 원본'처럼 만든다:
문장 사이 쉼마다 긴 무음·'어/음' 추임새·'다시' NG(다음 문장 앞부분을 한 번 틀리게 말하고 '다시')를 끼워
전체 길이를 약 2배로 늘린다. 무엇을 어디에 끼웠는지(정답)를 같이 저장한다.

그다음 콘봇 컷편집(받아쓰기 → choose → speech_intervals)을 돌려,
- 레퍼런스에 있던 말소리를 잃었는지(말 잘림),
- 끼운 쓰레기(쉼·추임새·NG)를 얼마나 남겼는지,
- 결과 길이가 레퍼런스(사람 편집) 길이와 얼마나 같은지
를 숫자로 낸다. 레퍼런스를 여러 개 넣어 같은 기준으로 비교한다.

쓰는 법(개발용, 회원 데이터는 저장소에 올리지 않는다):
  python tools/synth_raw.py make ref.wav junk_raw.wav junk_words.json out_dir --seed 1
  python tools/synth_raw.py score out_dir words.json
"""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import numpy as np

SR = 16000


def load(p) -> np.ndarray:
    with wave.open(str(p), "rb") as wf:
        assert wf.getframerate() == SR and wf.getnchannels() == 1, "16kHz 모노 wav만"
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def save(p, x: np.ndarray):
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def db10(x: np.ndarray) -> np.ndarray:
    h = SR // 100
    n = len(x) // h
    return 20 * np.log10(np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1)) + 1e-9)


def gaps(x: np.ndarray, min_ms: int = 90) -> list[tuple[float, float]]:
    """레퍼런스 안의 짧은 쉼(문장·구 사이) — 여기에 쓰레기를 끼운다."""
    d = db10(x)
    fl, ld = np.percentile(d, 10), np.percentile(d, 95)
    quiet = d < fl + 0.25 * max(ld - fl, 12)
    out, i = [], 0
    while i < len(d):
        if quiet[i]:
            j = i
            while j < len(d) and quiet[j]:
                j += 1
            if (j - i) * 10 >= min_ms:
                out.append((i / 100, j / 100))
            i = j
        else:
            i += 1
    return out


def room_noise(x: np.ndarray, sec: float, rng) -> np.ndarray:
    """그 촬영의 방 소음: 레퍼런스에서 가장 조용한 순간(하위 2%)의 크기로, 부드러운 잡음(조각 이어 붙이기는 '틱' 소리가 생겨서 안 씀).
    편집본의 디지털 무음(0)이면 실제 촬영에 가까운 -64dB 정도로."""
    d = db10(x)
    live = d[d > -90]
    lvl = float(np.percentile(live if len(live) > 100 else d, 2))
    rms = max(10 ** (lvl / 20), 6e-4)
    n = int(sec * SR)
    w = rng.normal(0, 1, n + 64).astype(np.float32)
    k = np.ones(8, np.float32) / 8  # 살짝 낮은 소리 쪽으로(방 소음 느낌)
    w = np.convolve(w, k, mode="same")[:n]
    w = w / (np.sqrt((w ** 2).mean()) + 1e-9) * rms
    return w.astype(np.float32)


def stretch(x: np.ndarray, f: float) -> np.ndarray:
    """빠르기만 f배(목소리 높이·음색은 그대로): 40ms 조각을 겹쳐 이어 붙이기(OLA)."""
    n, hin = 640, 160
    if len(x) < n + hin:
        return x.astype(np.float32)
    hout = int(round(hin / f))
    win = np.hanning(n).astype(np.float32)
    m = max(1, (len(x) - n) // hin)
    out = np.zeros(m * hout + n, np.float32)
    norm = np.zeros_like(out)
    for k in range(m):
        out[k * hout:k * hout + n] += x[k * hin:k * hin + n] * win
        norm[k * hout:k * hout + n] += win
    return (out / np.maximum(norm, 1e-3)).astype(np.float32)


def clips(raw: np.ndarray, words: list, want: set[str]) -> dict[str, list[np.ndarray]]:
    """다른 촬영 원본에서 '어'·'음'·'다시' 소리 조각을 꺼낸다(앞뒤 40ms 여유)."""
    out: dict[str, list] = {}
    for s, e, t, *_ in words:
        b = "".join(c for c in t if c.isalnum())
        if b in want and 0.12 < e - s < 1.2:
            out.setdefault(b, []).append(raw[int((s - 0.04) * SR):int((e + 0.04) * SR)].copy())
    return out


def make(ref_wav, junk_raw, junk_words, out_dir, seed: int = 1, ratio: float = 2.0):
    rng = np.random.default_rng(seed)
    x = load(ref_wav)
    raw = load(junk_raw)
    words = json.load(open(junk_words))["words"]
    cl = clips(raw, words, {"어", "음", "그", "다시"})
    fill = (cl.get("어") or []) + (cl.get("음") or [])
    dasi = cl.get("다시") or []
    g = gaps(x)
    total_ref = len(x) / SR
    budget = total_ref * (ratio - 1)
    # 쓰레기 종류: 긴 무음 55%, 추임새 15%, NG 30% (시간 기준)
    plan = []
    used = 0.0
    order = rng.permutation(len(g))
    for k in order:
        if used >= budget:
            break
        a, b = g[k]
        r = rng.random()
        if r < 0.55:
            L = float(rng.uniform(0.7, 3.2))
            plan.append({"at": (a + b) / 2, "kind": "silence", "sec": L})
            used += L
        elif r < 0.72 and fill:
            plan.append({"at": (a + b) / 2, "kind": "filler", "clip": int(rng.integers(len(fill)))})
            used += 0.9
        elif dasi:
            L = float(rng.uniform(0.8, 2.0))  # 다음 말의 앞부분을 한 번 말하다 멈춤
            plan.append({"at": b, "kind": "ng", "sec": L, "clip": int(rng.integers(len(dasi)))})
            used += L + 1.3
    plan.sort(key=lambda p: p["at"])
    parts, truth, pos, last = [], [], 0.0, 0.0  # truth: 원본 시간 구간마다 kind(ref = 남겨야 할 것)
    for p in plan:
        cut = p["at"]
        seg = x[int(last * SR):int(cut * SR)]
        parts.append(seg)
        truth.append({"kind": "ref", "s": round(pos, 3), "e": round(pos + len(seg) / SR, 3), "ref_s": last, "ref_e": cut})
        pos += len(seg) / SR
        last = cut
        if p["kind"] == "silence":
            j = room_noise(x, p["sec"], rng)
        elif p["kind"] == "filler":
            j = np.concatenate([room_noise(x, 0.35, rng), fill[p["clip"]] * 0.9, room_noise(x, 0.35, rng)])
        else:  # ng: 다음 말 앞부분(조용한 자리에서 끊음) + 짧은 쉼 + '다시' + 쉼
            nxt = x[int(cut * SR):int((cut + p["sec"]) * SR)]
            d = db10(nxt)
            if len(d) > 20:
                k = int(np.argmin(d[len(d) // 2:])) + len(d) // 2
                nxt = nxt[:k * SR // 100]
            # 처음 말한 조각: 같은 말을 조금 작게(빠르기를 바꾸면 소리가 뭉개져 실제 다시 찍기보다 훨씬 달라진다 —
            # 대표 촬영본의 진짜 다시 찍기는 소리 비교 거리 11.7~14.4, 늘인 복사본은 21~27로 비현실적이었다)
            nxt = nxt * float(rng.uniform(0.75, 0.95))
            j = np.concatenate([nxt, room_noise(x, 0.45, rng), dasi[p["clip"]], room_noise(x, 0.5, rng)])
        parts.append(j.astype(np.float32))
        truth.append({"kind": p["kind"], "s": round(pos, 3), "e": round(pos + len(j) / SR, 3)})
        pos += len(j) / SR
    seg = x[int(last * SR):]
    parts.append(seg)
    truth.append({"kind": "ref", "s": round(pos, 3), "e": round(pos + len(seg) / SR, 3), "ref_s": last, "ref_e": total_ref})
    # 맨 앞·뒤 녹화 준비 무음
    head, tail = room_noise(x, 2.5, rng), room_noise(x, 3.0, rng)
    y = np.concatenate([head] + parts + [tail])
    for t in truth:
        t["s"] += len(head) / SR
        t["e"] += len(head) / SR
    truth = [{"kind": "silence", "s": 0.0, "e": round(len(head) / SR, 3)}] + truth + \
            [{"kind": "silence", "s": round((len(y) - len(tail)) / SR, 3), "e": round(len(y) / SR, 3)}]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    save(out / "synth.wav", y)
    json.dump({"ref_sec": round(total_ref, 2), "raw_sec": round(len(y) / SR, 2), "truth": truth,
               "counts": {k: sum(1 for t in truth if t["kind"] == k) for k in ("silence", "filler", "ng")}},
              open(out / "truth.json", "w"), ensure_ascii=False, indent=0)
    return out / "synth.wav"


def score(out_dir, words_json, ivs=None) -> dict:
    """콘봇 컷편집 결과(ivs)를 정답과 비교."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from planner import video as V
    out = Path(out_dir)
    tr = json.load(open(out / "truth.json"))
    wav = out / "synth.wav"
    if ivs is None:
        ws = [V.W(s, e, t, seg, *rest) for s, e, t, seg, *rest in json.load(open(words_json))["words"]]
        st = V.STYLES["유잡스 기본"]
        total = tr["raw_sec"]
        ivs = V.speech_intervals(ws, V.choose(ws, st), st, total, wav)
    x = load(wav)
    d = db10(x)
    fl, ld = V._levels(d)
    voice = d > fl + 0.30 * max(ld - fl, 12)
    keep = np.zeros(len(d), bool)
    for a, b in ivs:
        keep[int(a * 100):int(b * 100)] = True

    def frac(s, e, mask):
        a, b = int(s * 100), int(e * 100)
        return float(mask[a:b].mean()) if b > a else 0.0
    lost_voice = 0.0
    for t in tr["truth"]:
        if t["kind"] == "ref":
            a, b = int(t["s"] * 100), int(t["e"] * 100)
            lost_voice += float((voice[a:b] & ~keep[a:b]).sum()) / 100
    ref_voice = sum(float(voice[int(t["s"] * 100):int(t["e"] * 100)].sum()) / 100 for t in tr["truth"] if t["kind"] == "ref")
    res = {"레퍼런스_길이": tr["ref_sec"], "가상원본_길이": tr["raw_sec"], "콘봇_결과_길이": round(sum(b - a for a, b in ivs), 1)}
    res["길이_비율(콘봇/사람)"] = round(res["콘봇_결과_길이"] / tr["ref_sec"], 3)
    res["말소리_잃음_초"] = round(lost_voice, 2)
    res["말소리_잃음_%"] = round(100 * lost_voice / max(ref_voice, 1), 2)
    for k in ("silence", "filler", "ng"):
        items = [t for t in tr["truth"] if t["kind"] == k]
        kept_sec = sum(frac(t["s"], t["e"], keep) * (t["e"] - t["s"]) for t in items)
        if k == "silence":  # 쉼은 0.35초까지는 남아도 자연스러움
            over = sum(max(0.0, frac(t["s"], t["e"], keep) * (t["e"] - t["s"]) - 0.35) for t in items)
            res["긴무음_남김_초(0.35초 넘는 것)"] = round(over, 1)
        else:
            vk = [t for t in items if (voice[int(t["s"] * 100):int(t["e"] * 100)] & keep[int(t["s"] * 100):int(t["e"] * 100)]).sum() >= 15]
            res[f"{'추임새' if k == 'filler' else 'NG'}_남김"] = f"{len(vk)}/{len(items)}"
        res[f"{k}_남긴_초"] = round(kept_sec, 1)
    return res


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "make":
        args = sys.argv[2:]
        seed = int(args[args.index("--seed") + 1]) if "--seed" in args else 1
        print(make(args[0], args[1], args[2], args[3], seed=seed))
    else:
        print(json.dumps(score(sys.argv[2], sys.argv[3]), ensure_ascii=False, indent=1))
