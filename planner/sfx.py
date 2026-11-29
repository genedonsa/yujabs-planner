"""콘봇 효과음 모음: 전부 코드로 직접 만든 소리라 저작권 걱정이 없다(녹음·샘플을 하나도 쓰지 않음).

이름 → (분류, 쓰는 자리, 만드는 함수). compose.sfx(이름)이 처음 한 번 wav로 만들어 작업 폴더에 둔다.
Claude는 레퍼런스의 소리 그림(sound_check)을 보고 장면마다 가장 비슷한 이름을 style.sfx에 적는다.
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 48000


# ---------- 재료 ----------
def _t(sec: float) -> np.ndarray:
    return np.arange(int(SR * sec)) / SR


def _env(n: int, a: float = 0.005, d: float = 0.1, curve: float = 1.0) -> np.ndarray:
    """빠르게 올라가고(a초) d초 시간상수로 사라지는 모양."""
    t = np.arange(n) / SR
    att = np.clip(t / max(a, 1e-4), 0, 1)
    return att * np.exp(-t / max(d, 1e-4)) ** curve


def _adsr(n: int, a: float, peak_at: float) -> np.ndarray:
    """가운데가 볼록한 모양(휙 소리): peak_at(0~1)에서 가장 크다."""
    x = np.linspace(0, 1, n)
    up = np.clip(x / max(peak_at, 1e-3), 0, 1) ** 2
    dn = np.clip((1 - x) / max(1 - peak_at, 1e-3), 0, 1) ** 1.5
    return np.minimum(up, dn)


def _noise(n: int, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).uniform(-1, 1, n)


def _lp(x: np.ndarray, cut) -> np.ndarray:
    """한 극 저역 필터. cut은 Hz(숫자 또는 시간에 따라 바뀌는 배열)."""
    cut = np.broadcast_to(np.asarray(cut, dtype=float), x.shape)
    a = 1 - np.exp(-2 * np.pi * cut / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def _hp(x: np.ndarray, cut) -> np.ndarray:
    return x - _lp(x, cut)


def _bp(x: np.ndarray, lo, hi, steep: int = 3) -> np.ndarray:
    """띠 필터. 한 극 필터를 여러 번 겹쳐 가파르게(휙 소리가 '쉬-' 잡음이 아니라 바람처럼 들리게)."""
    y = _hp(_hp(x, lo), lo)
    for _ in range(steep):
        y = _lp(y, hi)
    return y


def _sweep(f0: float, f1: float, sec: float, shape: str = "exp") -> np.ndarray:
    """주파수가 f0→f1로 바뀌는 사인파."""
    n = int(SR * sec)
    x = np.linspace(0, 1, n)
    f = f0 * (f1 / f0) ** x if shape == "exp" else f0 + (f1 - f0) * x
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


def _tone(f: float, sec: float, harm=(1.0,), decay: float = 0.3, a: float = 0.004) -> np.ndarray:
    t = _t(sec)
    y = sum(h * np.sin(2 * np.pi * f * (k + 1) * t) for k, h in enumerate(harm))
    return y * _env(len(t), a, decay)


def _bell(f: float, sec: float = 1.2, decay: float = 0.5) -> np.ndarray:
    """종·차임: 정수배가 아닌 배음(2.76, 5.4…)이 종소리 느낌."""
    t = _t(sec)
    y = (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t / (decay * 0.5))
         + 0.25 * np.sin(2 * np.pi * f * 5.40 * t) * np.exp(-t / (decay * 0.25)))
    return y * _env(len(t), 0.002, decay)


def _seq(*parts, gap: float = 0.0) -> np.ndarray:
    out = []
    for p in parts:
        out.append(p)
        if gap:
            out.append(np.zeros(int(SR * gap)))
    return np.concatenate(out)


def _mix(*parts) -> np.ndarray:
    n = max(len(p) for p in parts)
    y = np.zeros(n)
    for p in parts:
        y[:len(p)] += p
    return y


def _at(x: np.ndarray, sec: float, n: int | None = None) -> np.ndarray:
    pad = np.zeros(int(SR * sec))
    y = np.concatenate([pad, x])
    return y if n is None else np.pad(y, (0, max(0, n - len(y))))[:n]


# ---------- 소리들 ----------
def whoosh(sec=0.45, lo=300, hi=6000, peak=0.6, seed=2):
    n = int(SR * sec)
    cut = np.linspace(lo, hi, n) ** 1.0
    return _bp(_noise(n, seed), 150, cut) * _adsr(n, 0, peak) * 2.2


def riser(sec=1.2):
    n = int(SR * sec)
    noise = _bp(_noise(n, 5), 200, np.geomspace(400, 9000, n)) * np.linspace(0, 1, n) ** 2 * 1.6
    tone = _sweep(180, 900, sec) * np.linspace(0, 1, n) ** 3 * 0.35
    y = noise + tone
    y[-int(SR * 0.02):] *= np.linspace(1, 0, int(SR * 0.02))
    return y


def downer(sec=1.0):
    n = int(SR * sec)
    return (_bp(_noise(n, 6), 100, np.geomspace(8000, 300, n)) * np.linspace(1, 0, n) ** 1.5 * 1.6
            + _sweep(700, 90, sec) * np.linspace(1, 0, n) ** 2 * 0.4)


def pop(f0=720, f1=360, sec=0.12, d=0.03):
    t = _t(sec)
    ph = 2 * np.pi * np.cumsum(np.linspace(f0, f1, len(t))) / SR
    return np.sin(ph) * _env(len(t), 0.003, d)


def bubble(f0=380, f1=1100, sec=0.14):
    t = _t(sec)
    ph = 2 * np.pi * np.cumsum(np.geomspace(f0, f1, len(t))) / SR
    return np.sin(ph) * _env(len(t), 0.004, 0.05)


def click(hi=3500, d=0.004, seed=3):
    n = int(SR * 0.03)
    return _bp(_noise(n, seed), 800, hi) * _env(n, 0.0003, d) * 3 + _tone(1800, 0.03, decay=0.004) * 0.4


def thud(f=60, sec=0.5, d=0.12):
    t = _t(sec)
    body = np.sin(2 * np.pi * np.cumsum(f + 90 * np.exp(-t * 30)) / SR) * _env(len(t), 0.002, d)
    return body + _lp(_noise(len(t), 7), 900) * _env(len(t), 0.001, 0.02) * 1.5


def boom(sec=2.2):
    n = int(SR * sec)
    t = np.arange(n) / SR
    noise = _lp(_lp(_noise(n, 8), 1600 * np.exp(-t * 2.2) + 70), 1400 * np.exp(-t * 2.2) + 60) * 5
    body = np.sin(2 * np.pi * np.cumsum(55 + 25 * np.exp(-t * 6)) / SR) * np.exp(-t * 2.2) * 0.6
    return (noise + body) * np.clip(t / 0.01, 0, 1) * np.exp(-t * 1.5)


def sub_drop(sec=1.2):
    t = _t(sec)
    return np.sin(2 * np.pi * np.cumsum(np.geomspace(140, 32, len(t))) / SR) * np.exp(-t * 2.5) * np.clip(t / 0.01, 0, 1)


def kick():
    t = _t(0.35)
    return np.sin(2 * np.pi * np.cumsum(50 + 150 * np.exp(-t * 40)) / SR) * _env(len(t), 0.001, 0.09)


def snare():
    n = int(SR * 0.25)
    return _mix(_hp(_noise(n, 9), 1200) * _env(n, 0.001, 0.05) * 1.2, _tone(190, 0.25, decay=0.04) * 0.5)


def cinematic_hit():
    return _mix(boom(1.6) * 0.8, _hp(_noise(int(SR * 0.4), 10), 2500) * _env(int(SR * 0.4), 0.001, 0.08) * 0.8, kick() * 0.9)


def chime(f=1320):
    return _bell(f, 1.2, 0.45) * 0.8


def ding(f=1568):
    return _tone(f, 0.9, (1, 0.35, 0.1), decay=0.25)


def success():
    return _seq(_tone(784, 0.12, (1, 0.3), 0.08), _tone(1047, 0.12, (1, 0.3), 0.08), _tone(1319, 0.5, (1, 0.3), 0.2))


def coin():
    return _seq(_tone(988, 0.07, (1, 0.5), 0.05), _tone(1319, 0.45, (1, 0.5), 0.15))


def sparkle():
    rng = np.random.default_rng(11)
    out = np.zeros(int(SR * 0.9))
    for k in range(9):
        s = _bell(float(rng.uniform(2200, 4200)), 0.4, 0.12) * (0.6 - k * 0.05)
        i = int(SR * k * 0.06)
        out[i:i + len(s)] += s[:len(out) - i]
    return out


def notify():
    return _seq(_tone(880, 0.1, (1, 0.2), 0.06), _tone(1175, 0.35, (1, 0.2), 0.12), gap=0.02)


def wrong():
    return _seq(_tone(392, 0.16, (1, 0.6, 0.3), 0.1), _tone(311, 0.4, (1, 0.6, 0.3), 0.18))


def buzzer():
    t = _t(0.5)
    sq = np.sign(np.sin(2 * np.pi * 120 * t)) * 0.5 + np.sign(np.sin(2 * np.pi * 123 * t)) * 0.5
    return _lp(sq, 2500) * _env(len(t), 0.01, 0.35) * 0.7


def fail_slide():
    t = _t(1.1)
    f = 440 * (220 / 440) ** (t / 1.1)
    vib = 1 + 0.02 * np.sin(2 * np.pi * 6 * t)
    return np.sin(2 * np.pi * np.cumsum(f * vib) / SR) * _env(len(t), 0.02, 0.6) * 0.8


def swipe(sec=0.2):
    return whoosh(sec, 1500, 9000, 0.4, 12) * 0.8


def whip():
    n = int(SR * 0.22)
    return _bp(_noise(n, 13), 600, np.geomspace(1500, 12000, n)) * _adsr(n, 0, 0.85) * 2.4


def snap():
    return _mix(click(9000, 0.006, 14) * 1.3, _tone(2600, 0.05, decay=0.01) * 0.3)


def zoom_in():
    n = int(SR * 0.35)
    return whoosh(0.35, 400, 7000, 0.85, 15) + _sweep(300, 1200, 0.35) * np.linspace(0, 1, n) ** 2 * 0.25


def zoom_out():
    n = int(SR * 0.35)
    return whoosh(0.35, 6000, 500, 0.2, 16) + _sweep(1100, 250, 0.35) * np.linspace(1, 0, n) ** 2 * 0.25


def typewriter():
    return _mix(click(5000, 0.006, 17) * 1.2, _tone(2200, 0.04, decay=0.008) * 0.3)


def type_burst():
    rng = np.random.default_rng(18)
    out = np.zeros(int(SR * 0.8))
    for k in range(7):
        s = click(float(rng.uniform(3000, 6000)), 0.005, 18 + k)
        i = int(SR * (k * 0.1 + rng.uniform(0, 0.03)))
        out[i:i + len(s)] += s[:len(out) - i]
    return out


def keyboard():
    return type_burst() * 0.8


def mouse_click():
    return _seq(click(4000, 0.003, 19), click(3000, 0.003, 20), gap=0.05)


def toggle():
    return _seq(_tone(1200, 0.04, decay=0.012), _tone(1800, 0.05, decay=0.015), gap=0.03)


def tick():
    return _mix(_tone(2000, 0.03, decay=0.006), click(6000, 0.002, 21) * 0.5)


def tick_tock():
    return _seq(tick(), _tone(1500, 0.03, decay=0.006), gap=0.45)


def count_blips(n=6):
    return _seq(*[_tone(900 + k * 110, 0.05, (1, 0.3), 0.02) for k in range(n)], gap=0.04)


def cash():
    return _mix(_seq(_bell(2637, 0.6, 0.25) * 0.6, gap=0), _at(coin() * 0.8, 0.08), _at(_bp(_noise(int(SR * 0.15), 22), 2000, 8000) * 0.5, 0.0))


def camera():
    n1 = int(SR * 0.06)
    return _seq(_bp(_noise(n1, 23), 1500, 9000) * _env(n1, 0.001, 0.015) * 2,
                _bp(_noise(n1, 24), 1000, 6000) * _env(n1, 0.001, 0.02) * 1.5, gap=0.06)


def page_turn():
    n = int(SR * 0.4)
    return _bp(_noise(n, 25), 800, np.linspace(3000, 7000, n)) * _adsr(n, 0, 0.4) * 1.5


def paper():
    n = int(SR * 0.25)
    return _bp(_noise(n, 26), 2000, 9000) * _adsr(n, 0, 0.3) * 1.2


def glitch():
    rng = np.random.default_rng(27)
    out = np.zeros(int(SR * 0.4))
    i = 0
    while i < len(out):
        L = int(SR * rng.uniform(0.01, 0.04))
        kind = rng.integers(0, 3)
        seg = (np.sign(np.sin(2 * np.pi * rng.uniform(200, 2000) * np.arange(L) / SR)) if kind == 0
               else _noise(L, int(rng.integers(0, 999))) if kind == 1 else np.zeros(L))
        out[i:i + L] = seg[:len(out) - i] * 0.5
        i += L
    return out


def static_burst():
    n = int(SR * 0.3)
    return _hp(_noise(n, 28), 500) * _env(n, 0.002, 0.12) * 0.9


def laser():
    t = _t(0.35)
    return _sweep(2400, 300, 0.35) * _env(len(t), 0.002, 0.12)


def beep(f=1000, sec=0.18):
    t = _t(sec)
    return np.sin(2 * np.pi * f * t) * np.clip(np.minimum(t, sec - t) / 0.005, 0, 1) * 0.7


def radar():
    return _bell(1400, 1.4, 0.6) * 0.6


def water_drop():
    t = _t(0.25)
    return np.sin(2 * np.pi * np.cumsum(np.geomspace(500, 1600, len(t))) / SR) * _env(len(t), 0.002, 0.05)


def pluck(f=440):
    """기타 줄 튕기기(카플러스-스트롱)."""
    n = int(SR * 0.8)
    p = int(SR / f)
    buf = _noise(p, 29)
    out = np.zeros(n)
    for i in range(n):
        out[i] = buf[i % p]
        buf[i % p] = 0.5 * (buf[i % p] + buf[(i + 1) % p]) * 0.996
    return out


def marimba_up():
    return _seq(*[_tone(f, 0.15, (1, 0.0, 0.25), 0.06) for f in (523, 659, 784, 1047)], gap=0.0)


def marimba_down():
    return _seq(*[_tone(f, 0.15, (1, 0.0, 0.25), 0.06) for f in (1047, 784, 659, 523)], gap=0.0)


def stamp():
    return _mix(thud(90, 0.3, 0.05) * 1.2, click(2500, 0.01, 30) * 0.8)


def heartbeat():
    return _seq(thud(55, 0.18, 0.05), thud(50, 0.5, 0.06) * 0.8, gap=0.12)


def swoosh_up():
    return whoosh(0.5, 300, 9000, 0.75, 31)


def swoosh_down():
    return whoosh(0.5, 8000, 300, 0.25, 32)


def reverse_swell():
    n = int(SR * 1.0)
    return _bp(_noise(n, 33), 200, 5000) * np.linspace(0, 1, n) ** 3 * 1.4 + _bell(660, 1.0, 2.0)[::-1] * 0.25


def tension():
    t = _t(2.0)
    return (np.sin(2 * np.pi * 110 * t) + np.sin(2 * np.pi * 116.5 * t)) * 0.25 * np.clip(t / 1.2, 0, 1) * np.clip((2 - t) / 0.2, 0, 1)


def blip_up():
    return _sweep(600, 1400, 0.09) * _env(int(SR * 0.09), 0.002, 0.04)


def blip_down():
    return _sweep(1400, 600, 0.09) * _env(int(SR * 0.09), 0.002, 0.04)


def wood_tap():
    return _mix(_tone(820, 0.12, (1, 0, 0.4), 0.025), click(3000, 0.004, 34) * 0.4)


def glass():
    return _bell(2093, 1.0, 0.35) * 0.6


def gong():
    return _bell(98, 3.0, 1.4) * 0.9


def drumroll_hit():
    rng = np.random.default_rng(35)
    roll = np.zeros(int(SR * 1.0))
    for k in range(28):
        s = snare() * (0.25 + k / 40)
        i = int(SR * k * 0.033 + rng.uniform(0, 30))
        roll[i:i + len(s)] += s[:len(roll) - i]
    return _seq(roll * 0.6, cinematic_hit())


CATALOG: dict[str, tuple[str, str, callable]] = {
    # 화면이 바뀔 때
    "whoosh": ("전환", "화면 가득 자료·모션그래픽이 들어올 때", lambda: whoosh()),
    "whoosh_short": ("전환", "빠른 전환·작은 요소가 미끄러져 들어올 때", lambda: whoosh(0.25, 800, 8000, 0.5, 40)),
    "whoosh_long": ("전환", "큰 장면 전환", lambda: whoosh(0.9, 200, 5000, 0.6, 41)),
    "whoosh_low": ("전환", "묵직한 전환", lambda: whoosh(0.6, 120, 1800, 0.55, 42)),
    "swoosh_up": ("전환", "위로 올라가는 느낌(성장·상승)", swoosh_up),
    "swoosh_down": ("전환", "아래로 떨어지는 느낌(하락)", swoosh_down),
    "swipe": ("전환", "카드·화면 넘기기", swipe),
    "whip": ("전환", "아주 빠른 휙(채찍)", whip),
    "riser": ("전환", "긴장감이 올라가다 터지기 직전", riser),
    "downer": ("전환", "힘이 빠지는 전환", downer),
    "reverse_swell": ("전환", "빨려 들어가는 느낌, 챕터 직전", reverse_swell),
    "page_turn": ("전환", "책·문서 장면 넘기기", page_turn),
    "paper": ("전환", "종이 스치는 소리", paper),
    # 작은 요소가 나타날 때
    "pop": ("나타남", "작은 창·휴대폰·아이콘이 뿅 나타날 때(레퍼런스 측정)", lambda: pop()),
    "pop_high": ("나타남", "작은 아이콘·글자", lambda: pop(1100, 600, 0.1)),
    "pop_low": ("나타남", "큰 카드", lambda: pop(480, 220, 0.14, 0.04)),
    "bubble": ("나타남", "말풍선·귀여운 요소", bubble),
    "blip_up": ("나타남", "항목이 하나씩 켜질 때", blip_up),
    "blip_down": ("나타남", "항목이 꺼질 때", blip_down),
    "water_drop": ("나타남", "물방울처럼 톡", water_drop),
    "wood_tap": ("나타남", "나무 톡(차분한 목록)", wood_tap),
    "click": ("나타남", "버튼·커서 클릭", lambda: click()),
    "mouse_click": ("나타남", "마우스 딸깍딸깍(화면 녹화)", mouse_click),
    "toggle": ("나타남", "스위치 켜기", toggle),
    "snap": ("나타남", "손가락 딱", snap),
    # 강조·임팩트
    "boom": ("임팩트", "챕터 화면·큰 반전(레퍼런스 측정: 쾅 뒤 2초 꼬리)", lambda: boom()),
    "hit": ("임팩트", "강조 줄 '쿵'", lambda: thud(70, 0.5, 0.14)),
    "thud": ("임팩트", "묵직한 쿵", lambda: thud()),
    "kick": ("임팩트", "짧고 단단한 쿵", kick),
    "cinematic_hit": ("임팩트", "영화 예고편 같은 큰 한 방", cinematic_hit),
    "sub_drop": ("임팩트", "낮게 꺼지는 소리(충격적인 숫자)", sub_drop),
    "stamp": ("임팩트", "도장 쾅(확정·결론)", stamp),
    "gong": ("임팩트", "징(시작·끝)", gong),
    "drumroll_hit": ("임팩트", "두구두구 쾅(발표)", drumroll_hit),
    "heartbeat": ("임팩트", "두근(긴장)", heartbeat),
    "tension": ("임팩트", "불안하게 웅웅(위기 설명)", tension),
    # 확대
    "zoom_in": ("확대", "화면을 확 당길 때", zoom_in),
    "zoom_out": ("확대", "원래로 빠질 때", zoom_out),
    # 좋은 일·정답
    "ding": ("좋음", "핵심 숫자·포인트", lambda: ding()),
    "chime": ("좋음", "부드러운 알림", lambda: chime()),
    "glass": ("좋음", "맑은 유리 띵", glass),
    "success": ("좋음", "성공·정답(올라가는 세 음)", success),
    "coin": ("좋음", "돈·수익 이야기", coin),
    "cash": ("좋음", "매출·결제", cash),
    "sparkle": ("좋음", "반짝(좋은 결과·변신)", sparkle),
    "notify": ("좋음", "알림이 왔을 때", notify),
    "marimba_up": ("좋음", "밝게 올라가는 네 음(시작·희망)", marimba_up),
    "pluck": ("좋음", "기타 튕김(가벼운 포인트)", lambda: pluck()),
    "radar": ("좋음", "핑(찾았다)", radar),
    # 나쁜 일·오답
    "wrong": ("나쁨", "틀렸어요(내려가는 두 음)", wrong),
    "buzzer": ("나쁨", "삐-익 오답", buzzer),
    "fail_slide": ("나쁨", "망했다(축 처지는 음)", fail_slide),
    "marimba_down": ("나쁨", "기운 빠지는 네 음", marimba_down),
    "glitch": ("나쁨", "오류·버그·AI 이상함", glitch),
    "static_burst": ("나쁨", "지직(끊김)", static_burst),
    # 글자·숫자
    "typewriter": ("글자", "글자가 하나 찍힐 때", typewriter),
    "type_burst": ("글자", "글자가 주르륵(타이핑)", type_burst),
    "keyboard": ("글자", "키보드 치는 장면", keyboard),
    "tick": ("숫자", "째깍 한 번", tick),
    "tick_tock": ("숫자", "시간이 흐름", tick_tock),
    "count_blips": ("숫자", "숫자가 올라가는 동안(카운트업)", lambda: count_blips()),
    "beep": ("숫자", "삑(확인)", lambda: beep()),
    "laser": ("숫자", "슝(미래·기술)", laser),
    "camera": ("기타", "찰칵(사진·캡처)", camera),
}


def names() -> list[dict]:
    return [{"name": k, "group": v[0], "use": v[1]} for k, v in CATALOG.items()]


def render(kind: str, out: Path, gain: float = 1.0) -> Path | None:
    """이름으로 소리를 만들어 out(wav, 48kHz 모노 16비트)에 쓴다. 모르는 이름이면 None."""
    if kind not in CATALOG:
        return None
    y = np.asarray(CATALOG[kind][2](), dtype=float)
    y = y - np.mean(y)
    fade = min(len(y) // 4, int(SR * 0.004))
    if fade:
        y[:fade] *= np.linspace(0, 1, fade)
        y[-fade:] *= np.linspace(1, 0, fade)
    peak = float(np.max(np.abs(y))) or 1.0
    y = y / peak * 0.7 * gain  # 약 -3dB
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())
    return out


def reel(out: Path, gap: float = 0.7) -> list[tuple[float, str]]:
    """모든 소리를 차례로 이어 붙인 들어 보기용 파일과 (시작 초, 이름) 목록."""
    parts, marks, pos = [], [], 0.0
    for k in CATALOG:
        y = np.asarray(CATALOG[k][2](), dtype=float)
        y = y / (np.max(np.abs(y)) or 1) * 0.7
        marks.append((round(pos, 2), k))
        parts += [y, np.zeros(int(SR * gap))]
        pos += len(y) / SR + gap
    allv = np.concatenate(parts)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(allv, -1, 1) * 32767).astype(np.int16).tobytes())
    return marks
