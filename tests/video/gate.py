"""새 버전을 회원에게 내보내도 되는지 판정한다 (video-test에서 사용).
영상 만들기 점검 결과와, 실제로 내려받은 앱의 자체 점검(selftest) 결과가 모두 좋아야 통과."""
import json
import re
import sys
from pathlib import Path

res = Path(sys.argv[1])
need_app = len(sys.argv) > 2 and sys.argv[2] == "app"
bad = []
reports = list(res.glob("report_*.json"))
if not reports:
    bad.append("영상 점검 결과 파일이 없음")
for f in reports:
    r = json.loads(f.read_text(encoding="utf-8"))
    if r.get("error"):
        bad.append(f"{f.name}: 오류 {r['error'][:200]}")
    for k, v in (r.get("checks") or {}).items():
        if not v:
            bad.append(f"{f.name}: '{k}' 실패")
if need_app:
    tests = list(res.glob("selftest_*.json"))
    if not tests:
        bad.append("앱 자체 점검 결과가 없음 (앱이 안 열렸을 수 있음)")
    for f in tests:
        s = json.loads(f.read_text(encoding="utf-8"))
        for k in ("ui_exists", "sheet_ok", "system_certificates"):
            if s.get(k) is not True:
                bad.append(f"{f.name}: {k} = {s.get(k)}")
        for k in ("ffmpeg", "whisper", "deno"):
            if not s.get(k):
                bad.append(f"{f.name}: {k} 없음")
        if not str(s.get("clipboard", "ok")).startswith("ok"):  # 복사 버튼이 실제로 복사되는지
            bad.append(f"{f.name}: clipboard = {str(s.get('clipboard'))[:200]}")
        if not str(s.get("helper_window", "ok")).startswith("ok"):  # 편집 중 콘봇 창이 하나 더 열리던 문제
            bad.append(f"{f.name}: helper_window = {s.get('helper_window')}")
        if not str(s.get("mcp", "")).startswith("ok"):  # Claude 앱 연결 통로
            bad.append(f"{f.name}: mcp = {str(s.get('mcp'))[:200]}")
        for k in ("access_error", "tools_error", "video_error"):
            if s.get(k):
                bad.append(f"{f.name}: {s[k][:200]}")
    for f in res.glob("open_*.txt"):  # 맥: Claude 도구용 콘봇이 돌 때 아이콘으로 창이 뜨는지
        t = f.read_text(encoding="utf-8")
        if "open_with_helper=ok" not in t:
            bad.append(f"{f.name}: 콘봇 아이콘을 눌러도 창이 안 떠요 ({t.strip()[:120]})")
        for mode in ("plain", "stale", "old"):  # Claude 도구용 콘봇이 Dock에 '두 번째 콘봇'으로 남지 않는지
            m = re.search(rf"dock_{mode}=(\S+)", t)
            if not m or "Foreground" in m.group(1):
                bad.append(f"{f.name}: 도구용 콘봇이 Dock에 보여요 (dock_{mode}={m.group(1) if m else '기록 없음'})")
print("\n".join(bad) or "통과")
sys.exit(1 if bad else 0)
