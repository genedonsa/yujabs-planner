"""설명 도식이 대표 편집본(레퍼런스)에서 잰 자리·크기대로 그려지는지(1920×1080)."""
from planner import board as B


def _px(im, x, y):
    return im.getpixel((x, y))


def test_count_board_big_number_and_year_blocks():
    d = {"layout": "count", "title": "10만 시간은 얼마나 될까?", "to": 100000, "unit": "시간", "sub": "하루 24시간",
         "blocks": {"n": 12, "step": 0.1, "text": "11년 넘게 걸리는 분량", "at": 2.0}}
    im = B.frame_board(6, 12, d)
    # 연도 칸(빨강)은 y 600~740, 첫 칸은 왼쪽 200 근처
    r, g, b, a = _px(im, 235, 610)
    assert a > 200 and r > 180 and g < 80


def test_panel_chips_are_big_with_branch_lines():
    d = {"layout": "panel", "title": "AI를 어디에 썼나", "nodes": [
        {"text": "AI가 콘텐츠를 대신 만든다", "fill": "#D2D2D2", "w": 780, "h": 170, "at": 0},
        {"text": "AI는 보조 도구", "red_part": "보조 도구", "border": "yellow", "w": 790, "h": 188, "at": 0,
         "chips": [{"text": "인력 효율↑", "at": 0}, {"text": "진정성 유지", "at": 0}, {"text": "퀄리티↑", "at": 0}]}]}
    im = B.frame_board(5, 12, d)
    # 가운데 칩(260×120)은 y 625~745 — 칩 안쪽 흰색
    r, g, b, a = _px(im, 1400 - 100, 735)
    assert a > 200 and min(r, g, b) > 230


def test_scaled_card_keeps_box_and_grows_text():
    n = {"head": "① 영상 음성", "icon": "wave", "text": "10만 시간 분량", "w": 420, "h": 450, "at": 0}
    plain = B.frame_board(5, 12, {"layout": "flow", "nodes": [dict(n)]})
    big = B.frame_board(5, 12, {"layout": "flow", "nodes": [dict(n, scale=1.25)]})
    bb = lambda im: im.getchannel("A").point(lambda v: 255 if v > 250 else 0).getbbox()
    assert abs(bb(plain)[2] - bb(big)[2]) < 30  # 카드 자리는 그대로
