from pathlib import Path

import planner.mcp_server as M


def _home(tmp_path, monkeypatch):
    d = tmp_path / "Library" / "CloudStorage" / "GoogleDrive-me@example.com" / "내 드라이브" / "유튜브" / "1202 촬영"
    d.mkdir(parents=True)
    (d / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return d


def test_cloud_roots_finds_google_drive(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)
    roots = M.cloud_roots()
    assert roots and roots[0].name == "내 드라이브"


def test_folder_alias_google_drive(tmp_path, monkeypatch):
    d = _home(tmp_path, monkeypatch)
    assert M.Server._folder("구글 드라이브/유튜브/1202 촬영") == d.resolve()


def test_find_folders_includes_drive(tmp_path, monkeypatch):
    d = _home(tmp_path, monkeypatch)
    srv = M.Server.__new__(M.Server)
    r = srv.t_find_folders({"name": "1202"})
    assert isinstance(r, dict) and r["found"][0]["folder"] == str(d) and r["found"][0]["videos"] == 1
    assert "오프라인" in r["note"]
