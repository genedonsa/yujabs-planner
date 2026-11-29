import wave
import numpy as np
from planner import bgm as B, compose


def test_catalog_and_render(tmp_path):
    assert len(B.CATALOG) >= 8
    p = B.render("테크", tmp_path / "t.wav")
    with wave.open(str(p)) as w:
        assert w.getnchannels() == 2 and w.getframerate() == B.SR
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32767
    assert 10 < len(x) / 2 / B.SR < 40
    assert 0.3 < np.abs(x).max() <= 0.81  # 깎이지 않게
    assert B.cached("테크", tmp_path).exists()


def test_parts():
    assert compose.bgm_parts(None, 60) == []
    p = compose.bgm_parts({"intro": "로파이", "outro": "희망 엔딩"}, 60)
    assert [x[1] for x in p] == ["intro", "outro"] and p[0][3] == 8 and p[1][2] == 50
    assert [x[1] for x in compose.bgm_parts({"under": "로파이", "intro": "테크"}, 60)] == ["under"]
    short = compose.bgm_parts({"intro": "로파이", "outro": "테크"}, 12)
    assert short[1][2] >= short[0][3]  # 짧은 영상: 겹치지 않음
    assert compose.bgm_parts({"intro": "none"}, 60) == []


def test_chains(tmp_path):
    inputs, chains = [], []
    tags = compose.bgm_chains({"intro": "테크", "outro": "테크"}, tmp_path, 40.0, inputs, chains, 3)
    assert tags == ["[bgd0]", "[bgd1]"]
    assert inputs.count("-stream_loop") == 2
    j = ";".join(chains)
    assert "asplit=3[voice][sc0][sc1]" in j and "sidechaincompress" in j and "adelay=30000|30000" in j
    assert "[3:a]" in j and "[4:a]" in j
