"""레퍼런스를 재서 똑같이: 자료 비율 맞춰 자르기(주인공 쪽), 상자 차이 판정, 좌표 눈금 장면."""
import subprocess

from PIL import Image, ImageDraw

from planner import compose
from planner.mcp_server import _box_diff


def test_crop_aspect_keeps_subject_side():
    im = Image.new("RGB", (1600, 900), (200, 200, 200))
    d = ImageDraw.Draw(im)
    for k in range(0, 300, 6):  # 오른쪽에 무늬(주인공) 몰림
        d.line((1100 + k, 100, 1100 + k, 800), fill=(0, 0, 0), width=2)
    c = compose.crop_aspect(im, 0.75)
    assert abs(c.width / c.height - 0.75) < 0.01
    assert c.width < 1600 and compose.focus_of(im) > 0.6
    # 오른쪽을 잘라 냈어야 함: 잘린 그림 안에 무늬가 있음
    assert min(c.convert("L").getdata()) < 50


def test_card_outer_width_and_border(tmp_path):
    src = tmp_path / "s.png"
    Image.new("RGB", (1600, 900), (30, 90, 200)).save(src)
    out = compose.card(src, tmp_path / "c.png", width=450, border=17, aspect=0.75)
    im = Image.open(out)
    assert im.width == 450 + 60  # 그림자 여백 30씩
    assert abs((im.height - 60) - (round((450 - 34) / 0.75) + 34)) <= 2


def test_box_diff_flags_wrong_shape():
    ref = [90, 400, 450, 590]
    assert _box_diff(ref, [92, 402, 455, 585])["bad"] is False
    bad = _box_diff(ref, [80, 140, 480, 280])  # 가로로 납작하고 위로 올라감 (실제로 있었던 실수)
    assert bad["bad"] and "비율" in bad["text"]
    assert _box_diff(None, ref) is None


def test_grid_frame(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run([compose_ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=1280x720:d=1", str(v)], check=True)
    out = compose.grid_frame(v, 0.5, tmp_path / "g.jpg", ffmpeg=compose_ff())
    assert Image.open(out).size == (1920, 1080)
    z = compose.grid_frame(v, 0.5, tmp_path / "z.jpg", ffmpeg=compose_ff(), zoom=[100, 100, 200, 120])
    assert Image.open(z).width >= 1900


def compose_ff():
    from planner.video import ffmpeg
    return ffmpeg()
