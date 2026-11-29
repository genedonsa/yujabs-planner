"""나의 미래 채널: 힘든 일 재료(쉰 기간·안 된 영상·불만 댓글), 세 가지 질문 답 남기기."""
from datetime import date, timedelta
from types import SimpleNamespace as NS

from planner import rolecheck as RC


def test_hard_signals_gap_flops_comments():
    t = date(2026, 11, 29)
    vids = [NS(title=f"v{i}", views=v, upload_date=t - timedelta(days=d))
            for i, (v, d) in enumerate([(10000, 20), (3000, 30), (12000, 40), (2000, 160), (9000, 170)])]
    h = RC.hard_signals(vids, 10000, [{"text": "요즘 광고만 하네요 실망", "likes": 3}, {"text": "감사해요"}], t)
    assert h["longest_gap_days"] == 120 and h["gap_until"] == (t - timedelta(days=40)).isoformat()
    assert h["flop_share"] == 0.4 and [x["title"] for x in h["flop_examples"]] == ["v3", "v1"]
    assert len(h["critical_comments"]) == 1


def test_answers_survive_redraw(tmp_path):
    RC.save_future({"role": "A", "fit": [{"q": "하루?"}], "hard_times": [{"event": "조회수 50회"}]}, tmp_path)
    assert RC.answer_future(tmp_path, "A", "h0", "hard") == {"h0": "hard"}
    r = RC.save_future({"role": "A", "calling": "다시 그림"}, tmp_path)
    assert r["answers"] == {"h0": "hard"} and RC.load_future(tmp_path)[0]["calling"] == "다시 그림"
