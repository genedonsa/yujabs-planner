"""대표용: 밖에서 발견한 콘봇 노하우 글이 어느 회원 것인지 찾는다.

쓰는 법:  python tools/find_mark.py 발견한글.txt 회원코드목록.txt
- 발견한글.txt: 복사해 온 글 그대로(보이지 않는 표시가 지워지지 않게 '서식 없이 붙여넣기' 말고 그대로 저장)
- 회원코드목록.txt: '콘봇 회원' 시트의 코드 열을 한 줄에 하나씩
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner.gate import read_mark  # noqa: E402


def key(code: str) -> str:
    return hashlib.sha256(json.dumps({"code": code.strip()}, sort_keys=True).encode()).hexdigest()[:16]


if __name__ == "__main__":
    mark = read_mark(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not mark:
        print("표시가 없어요(지워졌거나 콘봇 글이 아니에요).")
        sys.exit(1)
    codes = [c.strip() for c in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines() if c.strip()]
    hit = [c for c in codes if key(c) == mark]
    print(f"표시: {mark}")
    print("해당 회원 코드: " + (", ".join(hit) if hit else "목록에 없음"))
