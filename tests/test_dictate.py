import time
import imageio_ffmpeg
from planner import dictate as D


def test_parse_dshow_new_and_old():
    new = '[dshow @ 0] "HD Webcam" (video)\n[dshow @ 0] "마이크(Realtek Audio)" (audio)\n[dshow @ 0]   Alternative name "@device_cm_x"'
    assert D.parse_dshow(new) == "마이크(Realtek Audio)"
    old = ('[dshow @ 0] DirectShow video devices\n[dshow @ 0]  "Cam"\n[dshow @ 0] DirectShow audio devices\n'
           '[dshow @ 0]  "Microphone (USB)"\n[dshow @ 0]     Alternative name "@device_cm_{x}"')
    assert D.parse_dshow(old) == "Microphone (USB)"
    assert D.parse_dshow("nothing") is None


def test_record_stop_transcribe(monkeypatch):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    monkeypatch.setattr(D, "_input_args", lambda f: ["-re", "-f", "lavfi", "-i", "sine=f=440"])
    d = D.Dictation(ff)
    assert d.start()["ok"]
    time.sleep(1.2)
    assert d.status()["step"] == "recording"
    got = {}
    r = d.stop(lambda wav: got.setdefault("size", wav.stat().st_size) and "안녕하세요 테스트")
    assert r["ok"]
    for _ in range(50):
        if d.status()["step"] == "done":
            break
        time.sleep(0.1)
    st = d.status()
    assert st["step"] == "done" and st["text"] == "안녕하세요 테스트" and got["size"] > 16000


def test_friendly():
    assert "마이크 사용이 허용" in D.friendly("AVFoundation: not authorized")
    assert "찾지 못했어요" in D.friendly("Error opening input: No such device")
