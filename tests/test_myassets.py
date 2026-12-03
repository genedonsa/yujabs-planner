"""회원 고정 요소: 로고 그림·끝 화면 영상·내 효과음을 한 번 올리면 모든 영상에."""
import subprocess
from pathlib import Path

from planner import myassets as MA
from planner import video as V


def _mk(tmp_path, monkeypatch):
    monkeypatch.setattr(MA, "folder", lambda: (tmp_path / "고정").mkdir(exist_ok=True) or tmp_path / "고정")


def test_logo_endcard_sfx_registry(tmp_path, monkeypatch):
    _mk(tmp_path, monkeypatch)
    logo = tmp_path / "my.png"
    from PIL import Image
    Image.new("RGBA", (200, 60), (255, 255, 255, 255)).save(logo)
    MA.add("logo", str(logo))
    snd = tmp_path / "ding.wav"
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=880:d=0.3", str(snd)], check=True)
    r = MA.add("sfx", str(snd), "띵")
    assert MA.sfx_path("내 효과음: 띵") and r["name"] == "띵"
    lk = MA.apply({"logo": {"text": "유튜브잡스"}})
    assert lk["logo"]["image"].endswith(".png")
    import pytest
    with pytest.raises(ValueError):
        MA.add("endcard", str(logo))  # 그림은 끝 화면 영상이 될 수 없음


def test_endcard_is_appended(tmp_path, monkeypatch):
    _mk(tmp_path, monkeypatch)
    ec = tmp_path / "end.mp4"
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=640x360:d=2", "-c:v", "libx264", str(ec)], check=True)
    MA.add("endcard", str(ec))
    final = tmp_path / "최종.mp4"
    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=1920x1080:d=3:r=30",
                    "-f", "lavfi", "-i", "sine=f=440:d=3", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(final)], check=True)
    sec = V._append_endcard(V.ffmpeg(), final, tmp_path, 30, lambda m: None)
    assert sec >= 1.9 and 4.8 <= V._duration(final) <= 5.3
