"""Claude 앱이 켜 둔 콘봇 도구 통로가, 콘봇 업데이트 뒤 스스로 새 버전으로 갈아타는지 (맥·리눅스)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="윈도우는 업데이트 때 도구 통로를 끄고 바꾼다")


def _exe(path: Path, tag: str, log: Path) -> None:
    code = (f"import sys,os; sys.path.insert(0,{str(ROOT)!r}); sys.frozen=True; sys.executable={str(path)!r}; "
            f"open({str(log)!r},'a').write(str(os.getpid())+' {tag}\\n'); from planner.mcp_server import serve; serve()")
    tmp = path.with_suffix(".new")
    tmp.write_text(f"#!/bin/bash\nexec {sys.executable} -c \"{code}\" \"$@\"\n", encoding="utf-8")
    tmp.chmod(0o755)
    tmp.replace(path)


def test_reload_after_update(tmp_path):
    exe, log = tmp_path / "CornBot", tmp_path / "starts.txt"
    _exe(exe, "old", log)
    p = subprocess.Popen([str(exe), "--mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        def send(m):
            p.stdin.write((json.dumps(m) + "\n").encode())
            p.stdin.flush()

        def read():
            return json.loads(p.stdout.readline())
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        assert read()["id"] == 1
        time.sleep(1.1)
        _exe(exe, "new", log)  # 업데이트: 앱 파일이 바뀜
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        got = [read(), read()]
        assert got[0].get("method") == "notifications/tools/list_changed"
        assert got[1]["id"] == 2 and len(got[1]["result"]["tools"]) > 5
        send({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        assert read()["id"] == 3
        starts = log.read_text().split("\n")
        assert [s.split()[1] for s in starts if s] == ["old", "new"]
        assert len({s.split()[0] for s in starts if s}) == 1  # 같은 통로(프로세스) 그대로
    finally:
        p.kill()
