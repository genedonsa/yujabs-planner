"""콘봇 배경음악: 녹음·샘플 없이 코드로 직접 연주해 만드는 음악이라 저작권 걱정이 없다(회원 누구나 유튜브에 써도 됨).

유튜브에서 가장 많이 쓰는 분위기 8가지(잔잔한 피아노, 밝은 팝, 로파이, 시네마틱, 희망 엔딩, 테크, 어쿠스틱, 긴장감)를
코드 진행·박자·악기 구성으로 만든다. render(이름, 파일)은 이어 붙여도 끊김 없는 한 바퀴(loop)를 wav로 쓴다.
compose.build가 인트로·아웃트로(또는 영상 전체 밑)에 깔고, 말소리가 나오면 저절로 작아지게(덕킹) 섞는다.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8,
        "A": 9, "A#": 10, "Bb": 10, "B": 11}
QUAL = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "m7": (0, 3, 7, 10), "maj7": (0, 4, 7, 11),
        "m9": (0, 3, 7, 10, 14), "maj9": (0, 4, 7, 11, 14), "13": (0, 4, 10, 14, 21), "sus2": (0, 2, 7), "add9": (0, 4, 7, 14)}


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def chord(name: str, octave: int = 4) -> list[int]:
    """'Am7' → MIDI 음 목록."""
    root = name[:2] if len(name) > 1 and name[1] in "#b" else name[:1]
    q = name[len(root):]
    base = 12 * (octave + 1) + NOTE[root]
    return [base + i for i in QUAL[q]]


# ---------- 소리 재료 ----------
def _t(sec: float) -> np.ndarray:
    return np.arange(int(SR * sec)) / SR


def _filt(x: np.ndarray, lo: float = 0.0, hi: float = 0.0, order: int = 2) -> np.ndarray:
    """FFT로 하는 부드러운 띠 필터(빠름: 긴 음악도 한 번에)."""
    if not len(x):
        return x
    n = 1 << (len(x) - 1).bit_length()
    X = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(f)
    if hi:
        g /= np.sqrt(1 + (f / hi) ** (2 * order))
    if lo:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** (2 * order))
    return np.fft.irfft(X * g, n)[:len(x)]


def _env(n: int, a: float, d: float, s: float = 0.0, r: float = 0.05, hold: float | None = None) -> np.ndarray:
    """ADSR: a초 올라가고 d 시간상수로 s까지 내려가 머물다, 끝 r초에 사라짐."""
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4))
    e = np.where(t < a, e, s + (1 - s) * np.exp(-(t - a) / max(d, 1e-4)))
    if r > 0:
        tail = int(r * SR)
        if 0 < tail < n:
            e[-tail:] *= np.linspace(1, 0, tail) ** 1.5
    return e


def piano(m: float, sec: float, vel: float = 0.7, bright: float = 1.0) -> np.ndarray:
    """피아노 비슷한 소리: 배음이 위로 갈수록 빨리 사라지고 살짝 어긋남(현의 성질)."""
    f, t = hz(m), _t(sec)
    y = np.zeros_like(t)
    for k in range(1, 9):
        fk = f * k * (1 + 0.0004 * k * k)
        if fk > 12000:
            break
        amp = (0.9 ** (k - 1)) / k ** (1.2 - 0.3 * bright)
        y += amp * np.sin(2 * np.pi * fk * t) * np.exp(-t * (0.9 + 0.55 * k) * (1 + (m - 60) / 60))
    y *= np.minimum(1, t / 0.004)
    rel = int(0.08 * SR)
    if len(y) > rel:
        y[-rel:] *= np.linspace(1, 0, rel)
    return vel * y / 2.2


def rhodes(m: float, sec: float, vel: float = 0.6) -> np.ndarray:
    """전자 피아노(로파이): 둥근 소리 + 살짝 흔들림."""
    f, t = hz(m), _t(sec)
    y = np.sin(2 * np.pi * f * t + 0.9 * np.exp(-t * 3) * np.sin(2 * np.pi * f * 1 * t))
    y += 0.25 * np.sin(2 * np.pi * f * 2 * t) * np.exp(-t * 4)
    y *= np.exp(-t * 0.9) * (1 + 0.15 * np.sin(2 * np.pi * 4.5 * t)) * np.minimum(1, t / 0.006)
    rel = int(0.1 * SR)
    if len(y) > rel:
        y[-rel:] *= np.linspace(1, 0, rel)
    return vel * y * 0.6


def pad(notes: list[int], sec: float, vel: float = 0.35, cut: float = 2200, attack: float = 0.8) -> tuple[np.ndarray, np.ndarray]:
    """부드러운 깔림 소리(현악·신스 패드): 조금씩 어긋난 톱니파 여러 개 → 좌우로 넓게."""
    t = _t(sec)
    L, R = np.zeros_like(t), np.zeros_like(t)
    for i, m in enumerate(notes):
        f = hz(m)
        for det, side in ((-0.09, 0), (0.0, 2), (0.09, 1)):
            ff = f * 2 ** (det / 12)
            ph = np.random.default_rng(m * 7 + i).uniform(0, 6.28)
            w = sum(np.sin(2 * np.pi * ff * k * t + ph * k) / k for k in range(1, 7) if ff * k < 9000)
            if side in (0, 2):
                L += w
            if side in (1, 2):
                R += w
    e = _env(len(t), attack, 9, 0.85, min(0.9, sec * 0.4))
    L, R = _filt(L * e, hi=cut), _filt(R * e, hi=cut)
    k = vel / max(1, len(notes)) / 2.0
    return L * k, R * k


def pluck(m: float, sec: float, vel: float = 0.6, bright: float = 1.0) -> np.ndarray:
    """기타·플럭: 줄을 튕긴 소리(높은 배음이 먼저 사라짐)."""
    f, t = hz(m), _t(sec)
    y = np.zeros_like(t)
    for k in range(1, 14):
        fk = f * k
        if fk > 11000:
            break
        y += (1 / k ** (1.1 - 0.3 * bright)) * np.sin(2 * np.pi * fk * t) * np.exp(-t * (2.2 + 1.6 * k))
    y *= np.minimum(1, t / 0.002)
    rel = int(0.05 * SR)
    if len(y) > rel:
        y[-rel:] *= np.linspace(1, 0, rel)
    return vel * y / 2.0


def synth(m: float, sec: float, vel: float = 0.5, cut: float = 2500) -> np.ndarray:
    """테크 아르페지오: 톱니파 + 필터가 빨리 닫힘."""
    f, t = hz(m), _t(sec)
    y = sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 16) if f * k < 12000)
    y *= _env(len(t), 0.003, 0.12, 0.25, 0.03)
    return vel * _filt(y, hi=cut) * 0.5


def bell(m: float, sec: float, vel: float = 0.4) -> np.ndarray:
    f, t = hz(m), _t(sec)
    y = sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * d) for r, a, d in ((1, 1, 1.6), (2.0, 0.5, 2.5), (3.0, 0.25, 4), (4.16, 0.2, 6)))
    return vel * y * np.minimum(1, t / 0.002) * 0.45


def bass(m: float, sec: float, vel: float = 0.7, round_: bool = True) -> np.ndarray:
    f, t = hz(m), _t(sec)
    y = np.sin(2 * np.pi * f * t) + (0.25 if round_ else 0.5) * np.sin(2 * np.pi * 2 * f * t) + (0 if round_ else 0.2) * np.sin(2 * np.pi * 3 * f * t)
    return vel * y * _env(len(t), 0.006, 0.5, 0.5, 0.06) * 0.55


def kick(vel: float = 1.0, sub: bool = False) -> np.ndarray:
    t = _t(0.5 if sub else 0.35)
    f = 45 + 95 * np.exp(-t * 28)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * (5 if sub else 9))
    y += 0.25 * _filt(np.random.default_rng(3).uniform(-1, 1, len(t)), lo=1500) * np.exp(-t * 200)
    return vel * y * 0.9


def snare(vel: float = 0.7, soft: bool = False) -> np.ndarray:
    t = _t(0.25)
    nz = _filt(np.random.default_rng(5).uniform(-1, 1, len(t)), lo=1200 if not soft else 600, hi=8000 if not soft else 3500)
    y = 0.75 * nz * np.exp(-t * (16 if not soft else 20)) + 0.4 * np.sin(2 * np.pi * 185 * t) * np.exp(-t * 25)
    return vel * y * 0.8


def clap(vel: float = 0.6) -> np.ndarray:
    t = _t(0.25)
    nz = _filt(np.random.default_rng(9).uniform(-1, 1, len(t)), lo=900, hi=6000)
    e = np.zeros_like(t)
    for d in (0, 0.011, 0.022):
        e += (t >= d) * np.exp(-np.maximum(t - d, 0) * 60)
    e += (t >= 0.03) * np.exp(-np.maximum(t - 0.03, 0) * 14)
    return vel * nz * e * 0.5


def hat(vel: float = 0.35, open_: bool = False) -> np.ndarray:
    t = _t(0.3 if open_ else 0.06)
    nz = _filt(np.random.default_rng(11).uniform(-1, 1, len(t)), lo=7000)
    return vel * nz * np.exp(-t * (9 if open_ else 70)) * 0.7


def shaker(vel: float = 0.25) -> np.ndarray:
    t = _t(0.09)
    nz = _filt(np.random.default_rng(13).uniform(-1, 1, len(t)), lo=4500, hi=11000)
    return vel * nz * np.sin(np.pi * np.minimum(1, t / 0.09)) ** 2


def taiko(vel: float = 1.0) -> np.ndarray:
    t = _t(1.4)
    f = 55 + 50 * np.exp(-t * 12)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.6)
    y += 0.3 * _filt(np.random.default_rng(17).uniform(-1, 1, len(t)), hi=400) * np.exp(-t * 8)
    return vel * y


# ---------- 곡 만들기 ----------
class Track:
    """한 바퀴짜리 곡 버퍼(스테레오). 박자(beat) 단위로 소리를 놓는다."""

    def __init__(self, bpm: float, bars: int, beats: int = 4, swing: float = 0.0):
        self.bpm, self.bars, self.beats, self.swing = bpm, bars, beats, swing
        self.spb = 60 / bpm
        self.len = bars * beats * self.spb
        n = int(self.len * SR) + SR * 4  # 끝 꼬리 자리
        self.L, self.R = np.zeros(n), np.zeros(n)

    def at(self, beat: float) -> float:
        if self.swing and abs((beat * 2) % 2 - 1) < 1e-6:  # 8분 뒷박을 늦게(스윙)
            beat += self.swing * 0.5
        return beat * self.spb

    def add(self, y, beat: float, pan: float = 0.0, gain: float = 1.0) -> None:
        if isinstance(y, tuple):
            l_, r_ = y
        else:
            l_ = r_ = y
        i = int(self.at(beat) * SR)
        if i >= len(self.L):
            return
        m = min(len(l_), len(self.L) - i)
        gl, gr = gain * np.sqrt(0.5 * (1 - pan)), gain * np.sqrt(0.5 * (1 + pan))
        self.L[i:i + m] += l_[:m] * gl
        self.R[i:i + m] += r_[:m] * gr

    def loop(self) -> np.ndarray:
        """끝 꼬리를 앞에 겹쳐 이어 돌려도 끊기지 않게."""
        n = int(self.len * SR)
        out = np.stack([self.L[:n].copy(), self.R[:n].copy()])
        tail = np.stack([self.L[n:], self.R[n:]])
        k = min(tail.shape[1], n)
        out[:, :k] += tail[:, :k]
        return out


def _room(x: np.ndarray, amt: float = 0.18, size: float = 1.0) -> np.ndarray:
    """간단한 공간감(되울림): 여러 지연을 겹쳐서. 이어 돌려도 끊기지 않게 원형으로."""
    y = x.copy()
    for k, (d, g) in enumerate(((0.029, 0.6), (0.047, 0.5), (0.071, 0.42), (0.113, 0.33), (0.167, 0.25), (0.241, 0.18))):
        s = int(d * size * SR)
        side = 1 if k % 2 else 0
        y[side] += amt * g * _filt(np.roll(x[side], s), hi=5000)
        y[1 - side] += amt * g * 0.7 * _filt(np.roll(x[1 - side], s + 97), hi=5000)
    return y


def _master(x: np.ndarray, lp: float = 0.0, crackle: float = 0.0) -> np.ndarray:
    if lp:
        x = np.stack([_filt(x[0], hi=lp, order=2), _filt(x[1], hi=lp, order=2)])
    if crackle:
        n = x.shape[1]
        rng = np.random.default_rng(21)
        c = np.zeros(n)
        idx = rng.integers(0, n, int(n / SR * 9))
        c[idx] = rng.uniform(-1, 1, len(idx))
        c = _filt(c, lo=900, hi=7000) * 4 + _filt(rng.uniform(-1, 1, n), lo=300, hi=3500) * 0.08
        x = x + crackle * np.stack([c, np.roll(c, 37)])
    x = x - x.mean(axis=1, keepdims=True)
    peak = np.abs(x).max() or 1
    x = np.tanh(1.4 * x / peak) / np.tanh(1.4)
    return x * 0.8


def _melody(tr: Track, prog: list[str], inst, rhythm: list[float], octave: int, seed: int, vel: float = 0.5, pan: float = 0.15,
            dur: float = 0.9) -> None:
    """화음 음 위주로 정해진 리듬의 짧은 선율(매번 같은 결과)."""
    rng = np.random.default_rng(seed)
    beats = tr.beats
    prev = None
    for b, ch in enumerate(prog * (tr.bars // len(prog))):
        tones = sorted({n % 12 for n in chord(ch)})
        for r in rhythm:
            if rng.random() < 0.18 and r:  # 가끔 쉼(숨 쉬는 선율)
                continue
            cand = [12 * (octave + 1) + p for p in tones] + [12 * (octave + 2) + p for p in tones[:2]]
            if prev is not None:
                cand.sort(key=lambda m: abs(m - prev) + rng.random() * 3)
                m = cand[0] if rng.random() < 0.7 else cand[min(1, len(cand) - 1)]
            else:
                m = cand[0]
            prev = m
            tr.add(inst(m, dur * tr.spb * 2, vel), b * beats + r, pan)


def _drums(tr: Track, kick_at, snare_at, hat_at, kv=0.9, sv=0.6, hv=0.25, clap_=False, soft=False, skip_first=0):
    for bar in range(skip_first, tr.bars):
        o = bar * tr.beats
        for b in kick_at:
            tr.add(kick(kv), o + b)
        for b in snare_at:
            tr.add(clap(sv) if clap_ else snare(sv, soft), o + b, 0.05)
        for i, b in enumerate(hat_at):
            tr.add(hat(hv * (1 if i % 2 == 0 else 0.7)), o + b, 0.25)


def _calm_piano():
    prog = ["C", "G", "Am", "F"]
    tr = Track(78, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 3)
        tr.add(pad(chord(ch, 4), 4 * tr.spb + 0.6, 0.32, 1600, 1.2), o)
        tr.add(bass(ns[0] - 12, 4 * tr.spb, 0.45), o)
        arp = [ns[0], ns[1] + 12, ns[2] + 12, ns[1] + 24, ns[2] + 12, ns[1] + 12, ns[0] + 12, ns[2]]
        for i, m in enumerate(arp):
            tr.add(piano(m, 2.4, 0.42 + 0.08 * (i == 0)), o + i * 0.5, -0.15)
    _melody(tr, prog, piano, [0, 1.5, 3], 5, 1, 0.38, 0.2, 1.4)
    return _master(_room(tr.loop(), 0.32, 1.4), lp=9000)


def _bright_pop():
    prog = ["G", "D", "Em", "C"]
    tr = Track(112, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 4)
        for i in range(8):
            tr.add(pluck(ns[i % 3] + (12 if i % 4 == 3 else 0), 0.5, 0.42), o + i * 0.5 + 0.0, -0.3 if i % 2 else 0.3)
        for i in range(8):
            tr.add(bass(ns[0] - 24, 0.45 * tr.spb * 2, 0.55, False), o + i * 0.5)
        tr.add(pad(chord(ch, 4), 4 * tr.spb, 0.18, 3000, 0.2), o)
    _drums(tr, [0, 1, 2, 3], [1, 3], [i * 0.5 for i in range(8)], 0.85, 0.55, 0.22, clap_=True)
    _melody(tr, prog, bell, [0, 0.5, 1.5, 2.5, 3], 5, 2, 0.32, 0.1, 0.7)
    return _master(_room(tr.loop(), 0.16), lp=12000)


def _lofi():
    prog = ["Dm9", "G13", "Cmaj9", "Am7"]
    tr = Track(74, 8, swing=0.33)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 3)
        for k, m in enumerate(ns[:4]):
            tr.add(rhodes(m + 12, 3.4 * tr.spb, 0.32), o + k * 0.02, -0.1 + 0.08 * k)
        tr.add(rhodes(ns[1] + 12, 1.2 * tr.spb, 0.18), o + 2.5)
        tr.add(bass(ns[0] - 12, 1.6 * tr.spb, 0.6), o)
        tr.add(bass(ns[0] - 12, 0.9 * tr.spb, 0.45), o + 2.5)
    for bar in range(tr.bars):
        o = bar * 4
        tr.add(kick(0.85), o)
        tr.add(kick(0.6), o + 1.5)
        tr.add(kick(0.75), o + 2.5)
        tr.add(snare(0.45, True), o + 1)
        tr.add(snare(0.45, True), o + 3)
        for i in range(8):
            tr.add(hat(0.18 if i % 2 == 0 else 0.11), o + i * 0.5, 0.3)
    _melody(tr, prog, rhodes, [0.5, 2, 3], 5, 3, 0.2, 0.25, 0.8)
    return _master(_room(tr.loop(), 0.2), lp=4200, crackle=0.025)


def _cinematic():
    prog = ["Am", "F", "C", "G"]
    tr = Track(68, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        lift = 0.22 + 0.04 * bar
        tr.add(pad(chord(ch, 3) + [chord(ch, 4)[0]], 4 * tr.spb + 1.2, lift, 1300 + 250 * bar, 1.6), o)
        tr.add(bass(chord(ch, 2)[0], 4 * tr.spb, 0.55), o)
        tr.add(taiko(0.75 if bar % 2 == 0 else 0.5), o)
        if bar >= 4:
            tr.add(taiko(0.4), o + 2.5)
            for i in range(4):
                tr.add(piano(chord(ch, 5)[i % 3], 1.6, 0.18), o + i, 0.3)
    return _master(_room(tr.loop(), 0.4, 2.0), lp=8000)


def _hopeful():
    prog = ["G", "D", "Em", "C"]
    tr = Track(96, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 4)
        tr.add(pad(chord(ch, 4), 4 * tr.spb + 0.4, 0.26, 2400, 0.6), o)
        for i in range(8):
            m = [ns[0], ns[1], ns[2], ns[1] + 12][i % 4]
            tr.add(piano(m, 1.6, 0.34), o + i * 0.5, -0.2)
        tr.add(bass(ns[0] - 24, 2 * tr.spb, 0.55), o)
        tr.add(bass(ns[0] - 24, 2 * tr.spb, 0.45), o + 2)
        if bar >= 2:
            tr.add(kick(0.6), o)
            tr.add(kick(0.5), o + 2)
            tr.add(clap(0.32), o + 1, 0.05)
            tr.add(clap(0.32), o + 3, 0.05)
            for i in range(8):
                tr.add(shaker(0.16), o + i * 0.5, 0.35)
    _melody(tr, prog, bell, [0, 1, 2, 2.5], 5, 5, 0.3, 0.15, 0.9)
    return _master(_room(tr.loop(), 0.24, 1.2), lp=11000)


def _tech():
    prog = ["Em", "C", "G", "D"]
    tr = Track(122, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 4)
        seq = [ns[0], ns[1], ns[2], ns[0] + 12]
        for i in range(16):
            tr.add(synth(seq[i % 4], 0.22, 0.34, 1800 + 300 * (i % 4)), o + i * 0.25, -0.35 if i % 2 else 0.35)
        for i in range(4):
            tr.add(bass(ns[0] - 24, 0.4 * tr.spb, 0.6, False), o + i + 0.5)
        tr.add(pad(chord(ch, 4), 4 * tr.spb, 0.14, 2600, 0.3), o)
    _drums(tr, [0, 1, 2, 3], [1, 3], [i * 0.5 + 0.5 for i in range(0, 8, 2)] + [i * 0.25 for i in range(16) if i % 2], 0.9, 0.42, 0.18,
           clap_=True)
    return _master(_room(tr.loop(), 0.12), lp=13000)


def _acoustic():
    prog = ["C", "Am", "F", "G"]
    tr = Track(100, 8)
    strum = [0, 1, 1.5, 2.5, 3, 3.5]
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        ns = chord(ch, 3) + [chord(ch, 4)[0], chord(ch, 4)[1]]
        for k, b in enumerate(strum):
            down = k % 2 == 0
            order = ns if down else ns[::-1]
            for j, m in enumerate(order):
                tr.add(pluck(m, 1.2, 0.26 if down else 0.18, 0.7), o + b + j * 0.012 * 1.6, -0.25 + 0.1 * j)
        tr.add(bass(ns[0] - 12, 1.8 * tr.spb, 0.45), o)
        tr.add(bass(ns[2] - 12, 1.8 * tr.spb, 0.4), o + 2)
        for i in range(8):
            tr.add(shaker(0.18 if i % 2 else 0.12), o + i * 0.5, 0.4)
        if bar >= 4:
            tr.add(kick(0.45), o)
            tr.add(snare(0.25, True), o + 2)
    _melody(tr, prog, piano, [0.5, 2, 3.5], 5, 7, 0.22, 0.2, 1.0)
    return _master(_room(tr.loop(), 0.22), lp=10000)


def _tension():
    prog = ["Am", "Am", "F", "E"]
    tr = Track(100, 8)
    for bar, ch in enumerate(prog * 2):
        o = bar * 4
        root = chord(ch, 3)[0]
        for i in range(16):
            tr.add(synth(root + (12 if i % 8 == 7 else 0), 0.16, 0.3 if i % 4 == 0 else 0.2, 1400), o + i * 0.25, 0.2)
        tr.add(pad([root - 12, root - 5], 4 * tr.spb + 0.5, 0.3, 900, 1.0), o)
        for i in range(4):
            tr.add(hat(0.12), o + i + 0.5, -0.3)
        if bar % 2 == 0:
            tr.add(taiko(0.6), o)
        tr.add(kick(0.55, sub=True), o + 2)
    return _master(_room(tr.loop(), 0.25, 1.5), lp=7000)


# 이름 → (분위기 설명, 어울리는 자리, 만드는 함수)
CATALOG = {
    "잔잔한 피아노": ("차분한 피아노와 패드, 78BPM", "강의·설명 인트로, 영상 전체 밑", _calm_piano),
    "밝은 팝": ("경쾌한 플럭·박수, 112BPM", "밝은 인트로, 브이로그", _bright_pop),
    "로파이": ("느긋한 전자피아노·LP 잡음, 74BPM", "공부·작업·일상 영상 전체 밑", _lofi),
    "시네마틱": ("점점 커지는 현악·큰북, 68BPM", "사례 소개·반전 인트로", _cinematic),
    "희망 엔딩": ("따뜻한 피아노·종소리, 96BPM", "아웃트로·마무리 메시지", _hopeful),
    "테크": ("빠른 신스 아르페지오, 122BPM", "AI·IT·도구 소개 인트로", _tech),
    "어쿠스틱": ("통기타 스트럼·셰이커, 100BPM", "편안한 이야기, 아웃트로", _acoustic),
    "긴장감": ("낮은 맥박과 큰북, 100BPM", "문제 제기·뉴스 브리핑 인트로", _tension),
}


# ---------- 내 음악: 회원이 올린 파일(인트로·아웃트로에 내 채널 음악을 쓰고 싶을 때) ----------
MY = "내 음악: "
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}


def my_dir() -> Path:
    return Path.home() / "유잡스 기획" / "음악"


def my_tracks() -> list[Path]:
    d = my_dir()
    return sorted([p for p in d.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXT]) if d.exists() else []


def add_mine(src: str | Path) -> str:
    """회원 컴퓨터의 음악 파일을 '음악' 폴더에 복사하고 고를 때 쓰는 이름을 돌려준다."""
    import shutil
    src = Path(src).expanduser()
    if not src.exists() or src.suffix.lower() not in AUDIO_EXT:
        raise ValueError("mp3·m4a·wav 음악 파일을 골라 주세요.")
    d = my_dir()
    d.mkdir(parents=True, exist_ok=True)
    dst = d / src.name
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    return MY + dst.name


def known(name: str) -> bool:
    return name in CATALOG or (name.startswith(MY) and (my_dir() / name[len(MY):]).exists())


def names() -> list[dict]:
    return [{"name": k, "mood": v[0], "use": v[1]} for k, v in CATALOG.items()] + \
           [{"name": MY + p.name, "mood": "내가 올린 음악", "use": "내 파일"} for p in my_tracks()]


def render(name: str, out: Path) -> Path:
    """한 바퀴(8마디, 17~28초)를 44.1kHz 스테레오 wav로. 이어 돌려도 끊기지 않는다."""
    if name not in CATALOG:
        raise KeyError(f"없는 배경음악이에요: {name}. 있는 것: {', '.join(CATALOG)}")
    x = CATALOG[name][2]()
    pcm = (np.clip(x.T, -1, 1) * 32767).astype("<i2")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return out


def cached(name: str, folder: Path) -> Path:
    """작업 폴더에 한 번만 만든다(이름이 같으면 다시 쓰기). 내 음악이면 파일을 wav로 바꿔 둔다."""
    safe = "".join(c for c in name if c.isalnum()) or "bgm"
    p = Path(folder) / f"bgm_{safe}.wav"
    if name.startswith(MY):
        src = my_dir() / name[len(MY):]
        if not src.exists():
            raise FileNotFoundError(f"내 음악 파일이 없어요: {src}")
        if not p.exists() or p.stat().st_mtime < src.stat().st_mtime:
            import subprocess
            from .video import ffmpeg
            p.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR), str(p)],
                           check=True, capture_output=True, creationflags=0x08000000 if __import__("sys").platform == "win32" else 0)
        return p
    if not p.exists() or p.stat().st_size < 1000:
        render(name, p)
    return p


def reel(out: Path, sec: float = 12.0) -> Path:
    """모든 배경음악을 앞 sec초씩 이어 붙인 들어보기 파일(사이 0.8초 쉼)."""
    parts = []
    for k, v in CATALOG.items():
        x = v[2]()
        n = int(sec * SR)
        x = x[:, :n].copy()
        f = int(1.0 * SR)
        x[:, -f:] *= np.linspace(1, 0, f)
        parts += [x, np.zeros((2, int(0.8 * SR)))]
    y = np.concatenate(parts, axis=1)
    pcm = (np.clip(y.T, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return Path(out)
