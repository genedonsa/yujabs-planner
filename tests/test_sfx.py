"""효과음: 레퍼런스처럼 장면 종류마다 정한 소리가 그 자리에 들어가는지, 'none'은 정말 비는지."""
import json
from pathlib import Path

import numpy as np

from planner import compose, style


def test_sfx_kinds(tmp_path):
    for k in ("pop", "boom", "whoosh", "hit", "ding"):
        assert compose.sfx(k, tmp_path) is not None
    for k in ("none", "off", "", None):
        assert compose.sfx(k, tmp_path) is None


def test_none_is_kept_on_load(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "styles_dir", lambda: tmp_path)
    d = tmp_path / "s"
    d.mkdir()
    (d / "style.json").write_text(json.dumps({"name": "s", "sfx": {"emphasis": "none", "chapter": "boom"}}), encoding="utf-8")
    fx = style.load("s")["sfx"]
    assert fx["emphasis"] == "none" and fx["chapter"] == "boom" and fx["popup"] == "pop"


def test_events_follow_kinds(tmp_path):
    """build가 만드는 효과음 목록: 아이콘 목록은 항목마다, 강조는 none이면 없음, 챕터는 boom."""
    cap = {}

    def run(args, script=None):
        cap["script"] = Path(args[args.index("-/filter_complex") + 1]).read_text(encoding="utf-8")
        cap["inputs"] = [a for a in args if str(a).endswith(".wav")]
    look = {"sfx": {"popup": "pop", "item": "pop", "broll": "none", "emphasis": "none", "chapter": "boom", "gain_db": -4},
            "chapter": {"mode": "card"}}
    ins = [{"kind": "overlay", "mg": "list", "data": {"items": [{"text": "a"}, {"text": "b"}, {"text": "c"}]}, "at": 10.0, "dur": 4,
            "file": str(tmp_path / "x.mov")},
           {"kind": "full", "at": 20.0, "dur": 4, "file": str(tmp_path / "y.mp4")}]
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(b"")
    try:
        compose.build(cut, tmp_path / "a.ass", tmp_path, tmp_path / "f.mp4", tmp_path, look, ins, [], -14, "", run,
                      chapters=[(30.0, "하나")], total=60, emph=[(40.0, 42.0)])
    except Exception:
        pass
    sc = cap.get("script", "")
    assert sc.count("adelay=10100") == 1 and sc.count("adelay=10550") == 1 and sc.count("adelay=11000") == 1
    assert "adelay=20000" not in sc  # 화면 가득 자료 none
    assert "adelay=40000" not in sc  # 강조 none
    assert "adelay=30000" in sc and any("boom" in p for p in cap["inputs"])


def test_library_has_50_plus_and_all_render(tmp_path):
    from planner import sfx
    assert len(sfx.CATALOG) >= 50
    for k in sfx.CATALOG:
        p = sfx.render(k, tmp_path / f"{k}.wav")
        assert p and p.stat().st_size > 1000, k
    assert compose.sfx("coin", tmp_path / "c") is not None  # compose도 모음의 소리를 쓴다
