"""얼굴 찾기(영상 형식 가르기용). 작은 얼굴 감지 모델(Ultra-Light-Fast-Generic-Face-Detector-1MB, MIT, 1.2MB)을
faster-whisper가 이미 쓰는 onnxruntime으로 돌린다. 인터넷·추가 설치 없음.

쓰는 곳: style.video_format — '혼자 말하기(얼굴이 늘 같은 자리)'인지 '브이로그'·'자료 화면+목소리'인지 가른다.
(261203 검증: 말하는 장면 비율이 브이로그 0.97, 코스트코 내레이션 1.0으로 잘못 나와 확대·효과음 기준이 틀어졌다.)"""
from __future__ import annotations

from pathlib import Path

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "assets" / "face_rfb320.onnx"
_sess = None


def _session():
    global _sess
    if _sess is None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.log_severity_level = 3
        so.intra_op_num_threads = 2
        _sess = ort.InferenceSession(str(MODEL), so, providers=["CPUExecutionProvider"])
    return _sess


def available() -> bool:
    try:
        return MODEL.exists() and _session() is not None
    except Exception:  # noqa: BLE001
        return False


def detect(rgb: np.ndarray, thr: float = 0.75) -> list[tuple[float, float, float, float, float]]:
    """가로 320 x 세로 240 RGB 그림 한 장 → [(x0, y0, x1, y1, 점수)] (0~1 비율, 큰 얼굴부터)."""
    x = (rgb.astype(np.float32) - 127.0) / 128.0
    x = np.transpose(x, (2, 0, 1))[None]
    s = _session()
    scores, boxes = s.run(None, {s.get_inputs()[0].name: x})
    sc = scores[0][:, 1]
    keep = np.nonzero(sc > thr)[0]
    if not len(keep):
        return []
    bx = boxes[0][keep]
    sc = sc[keep]
    order = np.argsort(-sc)
    out = []
    for i in order:  # 겹치는 상자 하나로(간단한 NMS)
        b = bx[i]
        dup = False
        for o in out:
            ix = max(0, min(b[2], o[2]) - max(b[0], o[0]))
            iy = max(0, min(b[3], o[3]) - max(b[1], o[1]))
            inter = ix * iy
            u = (b[2] - b[0]) * (b[3] - b[1]) + (o[2] - o[0]) * (o[3] - o[1]) - inter
            if u > 0 and inter / u > 0.3:
                dup = True
                break
        if not dup:
            out.append((float(b[0]), float(b[1]), float(b[2]), float(b[3]), float(sc[i])))
    out.sort(key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
    return out
