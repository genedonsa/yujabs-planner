"""원본 장면 가져오기(인용): 장면당 10초·합계 60초·원본 10%, 받지 않는 종류, 출처 자동, 인용 기록."""
import json
import subprocess
from pathlib import Path

from planner import clipfetch as CF
from planner import video as V


def test_blocked_kinds():
    assert CF.blocked_reason({"categories": ["Music"], "title": "x"})
    assert CF.blocked_reason({"track": "Song", "title": "x"})
    assert CF.blocked_reason({"title": "NewJeans 'Ditto' Official MV", "channel": "HYBE LABELS"})
    assert CF.blocked_reason({"title": "런닝맨 하이라이트", "channel": "SBS Entertainment"})
    assert CF.blocked_reason({"title": "뉴스", "channel": "KBS News"})
    assert CF.blocked_reason({"title": "Movie Trailer", "channel": "x"})
    # 인터뷰·강연·일반 크리에이터 영상은 받는다(제목의 '1만 회' 같은 숫자는 방송 회차가 아님)
    assert CF.blocked_reason({"categories": ["Entertainment"], "title": "MrBeast at Joy Forum", "channel": "Riyadh Season"}) is None
    assert CF.blocked_reason({"categories": ["Education"], "title": "조회수 1만 회 나온 비결", "channel": "유튜브잡스"}) is None
    assert CF.blocked_reason({"title": "MrBeast", "channel": "MBCrafts"}) is None  # 'MBC'가 낱말 일부일 뿐


def test_limits(tmp_path):
    assert "최대 10초" in CF.check_limits(tmp_path, "a", 10.5, 600)
    (tmp_path / "자료").mkdir()
    CF.ledger_path(tmp_path).write_text(json.dumps([{"file": f"c{i}.mp4", "id": "z", "sec": 10} for i in range(5)]), encoding="utf-8")
    assert CF.check_limits(tmp_path, "a", 10, 600) is None          # 50 + 10 = 60
    led = CF.load_ledger(tmp_path) + [{"file": "c9.mp4", "id": "y", "sec": 5}]
    CF.ledger_path(tmp_path).write_text(json.dumps(led), encoding="utf-8")
    assert "60초" in CF.check_limits(tmp_path, "a", 10, 600)          # 55 + 10 > 60
    assert "10%" in CF.check_limits(tmp_path, "z", 2, 100)           # 같은 원본 100초 → 10초까지인데 이미 50초


class _FakeYDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        info = {"id": "abc", "title": "MrBeast on authenticity", "channel": "Joy Forum", "duration": 300,
                "categories": ["Entertainment"], "license": "Creative Commons Attribution license (reuse allowed)",
                "webpage_url": url}
        if download:
            out = self.opts["outtmpl"].replace("%(ext)s", "mp4")
            subprocess.run([V.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=6",
                            "-f", "lavfi", "-i", "sine=f=440:d=6", "-shortest", "-c:v", "libx264", "-c:a", "aac", out], check=True)
        return info


def test_fetch_writes_clip_ledger_and_label(tmp_path):
    r = CF.fetch("https://youtu.be/abc", 36, 42, tmp_path, _ydl=_FakeYDL)
    assert r["ok"] and (tmp_path / "자료" / r["file"]).exists()
    assert r["label"] == "출처: Joy Forum · MrBeast on authenticity" and "재사용 허용" in r["license"]
    led = CF.load_ledger(tmp_path)
    assert led[0]["start"] == 36 and led[0]["end"] == 42 and led[0]["license"] == "cc"
    assert "0:36~0:42" in CF.sources_text(tmp_path)[0]
    bad = CF.fetch("https://youtu.be/abc", 0, 12, tmp_path, _ydl=_FakeYDL)
    assert not bad["ok"] and "10초" in bad["error"]


def test_edit_video_applies_quote_rules(tmp_path):
    from planner.mcp_server import Server
    shoot = tmp_path / "촬영"
    (shoot / "자료").mkdir(parents=True)
    CF.ledger_path(shoot).write_text(json.dumps([
        {"file": "a.mp4", "id": "x", "sec": 10, "label": "출처: 채널 · 제목", "url": "u", "title": "제목", "channel": "채널", "start": 0, "end": 10},
    ]), encoding="utf-8")
    ins = [{"file": "a.mp4", "line": 5, "dur": 15, "hold": True},
           {"file": "a.mp4", "line": 1, "dur": 5, "hold": True},
           {"file": "내사진.jpg", "line": 3, "dur": 3}] + [{"file": "a.mp4", "line": 9, "dur": 10}] * 6
    keep, notes, src = Server()._quote_rules(shoot / "콘봇_완성", ins)
    a = keep[0]
    assert a["dur"] == 10 and a["label"] == "출처: 채널 · 제목"
    assert not any(x.get("line") == 1 for x in keep)                # 앞에 내 말이 없는 인용은 뺌
    assert any(x["file"] == "내사진.jpg" for x in keep)               # 회원 자료는 그대로
    assert sum(x["dur"] for x in keep if x["file"] == "a.mp4") <= 60  # 합계 60초
    assert notes and src and "채널 · 제목" in src[0]


def test_work_folder_outside_protected_folders(tmp_path):
    from planner import workdir as WD
    d = WD.new_folder("미스터비스트 AI", {"work_root": str(tmp_path / "영상작업")})
    assert (d / "자료").is_dir() and d.parent == tmp_path / "영상작업"
    d2 = WD.new_folder("미스터비스트 AI", {"work_root": str(tmp_path / "영상작업")})
    assert d2 == d  # 비어 있으면 같은 폴더를 다시 씀
    (d / "IMG_1.mov").write_bytes(b"x")
    assert WD.new_folder("미스터비스트 AI", {"work_root": str(tmp_path / "영상작업")}).name == "미스터비스트 AI (2)"
