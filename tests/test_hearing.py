"""유튜브가 자막을 막을 때: 콘봇이 원본 소리를 뒤에서 받아쓰고, 다시 부르면 그 대사가 기획 자료에 들어가는지."""
import time

from planner import collect, engine as E, gate


def test_hearing_fills_transcript_on_second_call(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(gate, "text", lambda key, s: "지시문")
    monkeypatch.setattr(collect, "video_detail", lambda url, n=40: {
        "id": "abcdefghijk", "title": "t", "channel": "c", "duration": 600, "views": 10, "description": "설명",
        "comments": [], "comment_count": 0, "transcript": [], "transcript_error": "HTTP Error 429", "thumbnail": ""})
    calls = []

    def hear(url, max_sec=1500, log=lambda m: None):
        calls.append(url)
        time.sleep(0.2)
        return [{"start": 3.0, "text": "I got monetised in two months"}]
    monkeypatch.setattr(collect, "audio_transcript", hear)
    v = {"id": "abcdefghijk", "url": "https://youtu.be/abcdefghijk", "title": "t"}
    t1, _ = E.plan_material(v, "내 이야기", {})
    assert E.HEAR_MSG in t1 and "다시 부르세요" in t1
    E.plan_material(v, "내 이야기", {})  # 하는 중에 또 불러도 두 번 받지 않는다
    for _ in range(50):
        if E.hearing(v["id"]).get("tr"):
            break
        time.sleep(0.05)
    t2, _ = E.plan_material(v, "내 이야기", {})
    assert len(calls) == 1
    assert "I got monetised in two months" in t2 and "직접 받아쓴 것" in t2 and E.HEAR_MSG not in t2


def test_hearing_failure_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME", tmp_path)
    monkeypatch.setattr(gate, "text", lambda key, s: "지시문")
    monkeypatch.setattr(collect, "video_detail", lambda url, n=40: {
        "id": "zzzzzzzzzzz", "title": "t", "channel": "c", "duration": 60, "views": 1, "description": "",
        "comments": [], "comment_count": 0, "transcript": [], "transcript_error": "429", "thumbnail": ""})
    monkeypatch.setattr(collect, "audio_transcript", lambda url, **k: (_ for _ in ()).throw(RuntimeError("원본 소리를 받지 못했어요")))
    v = {"id": "zzzzzzzzzzz", "url": "https://youtu.be/zzzzzzzzzzz"}
    E.plan_material(v, "", {})
    for _ in range(50):
        if E.hearing(v["id"]).get("error"):
            break
        time.sleep(0.05)
    t, _ = E.plan_material(v, "", {})
    assert "직접 받아쓰려 했지만 못 했어요" in t and E.HEAR_MSG not in t
