"""실사용 점검에서 나온 자막·폴더 문제: 꼬리 말 깜빡임, 자막 겹침, 챕터 번호 중복, 이미 편집한 영상 섞임."""
from planner.video import W, clip_list, items, overlays, place


def test_short_tail_joins_previous_line():
    ws = [W(0, .5, "그리고", 0), W(.5, 1, "막상", 0), W(1, 1.4, "봤는데", 0), W(1.4, 1.8, "영상이", 0),
          W(1.8, 2.1, "너무", 0), W(2.1, 2.5, "구린", 0), W(2.5, 2.9, "거예요", 0), W(3.5, 4, "그래서", 1)]
    lines = [x["t"] for x in items(ws)]
    assert lines[0].endswith("거예요") and "거예요" not in lines[1:]


def test_no_overlapping_subtitles():
    res = place([{"s": 0, "e": 1, "t": "a"}, {"s": .9, "e": 2, "t": "b"}, {"s": 2.05, "e": 2.1, "t": "c"}], [(0, 10)])
    assert all(res[i][1] <= res[i + 1][0] + 1e-9 for i in range(len(res) - 1))


def test_chapter_number_not_doubled():
    names = [x[2] for x in overlays([{"s": 1, "e": 2, "chapter": "1. 독창성"}, {"s": 3, "e": 4, "chapter": "2024년 계획"}], [(0, 10)])]
    assert names[0].endswith("  독창성") and names[1].endswith("  2024년 계획")


def test_clip_list_skips_finished_edits(tmp_path):
    for n in ("IMG_1548.MOV", "유잡스_인도소년_최종_v9.mp4", "전송용.mp4", "b.mp4", "메모.txt"):
        (tmp_path / n).write_bytes(b"x")
    use, skipped = clip_list(tmp_path)
    assert [p.name for p in use] == ["b.mp4", "IMG_1548.MOV"] and len(skipped) == 2  # 대소문자 무시 이름 순
