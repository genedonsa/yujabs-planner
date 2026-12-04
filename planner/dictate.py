"""말로 쓰기: 마이크로 말한 것을 녹음해 글로 받아 적는다(기획안 '내 이야기 쓰기'용).

녹음은 ffmpeg(콘봇에 들어 있음)로 컴퓨터의 기본 마이크에서, 받아쓰기는 영상 편집과 같은 faster-whisper 모델로 회원 컴퓨터에서 한다.
인터넷으로 소리를 보내지 않는다. 처음 한 번은 받아쓰기 모델(약 500MB)을 받느라 오래 걸린다(영상 편집을 해 봤으면 이미 있음).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

MAX_SEC = 600  # 한 번에 최대 10분(말하는 동안 글로 옮기니 길어도 기다리지 않는다)


def _last_path() -> Path:
    from .engine import HOME
    return HOME / "기록" / "마지막_녹음.wav"


class _Last:
    def exists(self) -> bool:
        try:
            return _last_path().exists()
        except Exception:  # noqa: BLE001
            return False

    def __fspath__(self) -> str:
        return str(_last_path())


LAST = _Last()


def _keep(wav: Path) -> None:
    import shutil
    try:
        p = _last_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wav, p)
    except Exception:  # noqa: BLE001
        pass


def _input_args(ff: str) -> list[str]:
    """운영체제별 기본 마이크 입력."""
    if sys.platform == "darwin":
        return ["-f", "avfoundation", "-i", ":default"]
    if sys.platform.startswith("win"):
        name = windows_mic(ff)
        if not name:
            raise RuntimeError("마이크를 찾지 못했어요. 마이크가 연결돼 있는지 확인해 주세요.")
        return ["-f", "dshow", "-i", f"audio={name}"]
    return ["-f", "pulse", "-i", "default"]


def windows_mic(ff: str) -> str | None:
    r = subprocess.run([ff, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return parse_dshow(r.stderr)


def parse_dshow(text: str) -> str | None:
    """ffmpeg dshow 장치 목록에서 첫 번째 소리 입력 장치 이름."""
    audio = False
    for line in text.splitlines():
        if "DirectShow audio devices" in line:
            audio = True
            continue
        m = re.search(r'"([^"]+)"\s*\(audio\)', line)  # 새 ffmpeg: 줄마다 (audio)/(video) 표시
        if m:
            return m.group(1)
        if audio:
            m = re.search(r'\]\s+"([^"]+)"', line)
            if m and "Alternative name" not in line:
                return m.group(1)
    return None


_MODEL = {"m": None, "size": None, "lock": threading.Lock()}


def model(size: str = "small"):
    """받아쓰기 모델을 한 번만 불러 둔다(전엔 멈출 때마다 새로 불러 몇십 초씩 걸렸다)."""
    with _MODEL["lock"]:
        if _MODEL["m"] is None or _MODEL["size"] != size:
            from faster_whisper import WhisperModel
            from .video import MODEL_DIR
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            _MODEL["m"] = WhisperModel(size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
            _MODEL["size"] = size
        return _MODEL["m"]


def model_ready(size: str = "small") -> bool:
    from .video import MODEL_DIR
    return _MODEL["m"] is not None or any(MODEL_DIR.glob(f"models--Systran--faster-whisper-{size}/snapshots/*/model.bin"))


def _pcm(wav: Path, a: int, b: int | None):
    """녹음 중인 wav에서 a~b번째 샘플(16kHz)을 읽는다(머리 44바이트 뒤가 바로 소리)."""
    import numpy as np
    with open(wav, "rb") as f:
        f.seek(44 + a * 2)
        raw = f.read(None if b is None else max(0, (b - a) * 2))
    raw = raw[: len(raw) // 2 * 2]
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _cut_point(x, sr: int = 16000, min_sec: float = 2.0, max_sec: float = 12.0) -> int | None:
    """조각을 자를 자리: 2초 넘게 말한 뒤 나온 가장 마지막 쉼(0.3초+) 가운데. 12초 넘게 쉼이 없으면 12초에서."""
    import numpy as np
    hop = sr // 50
    n = len(x) // hop
    if n < int(min_sec * 50):
        return None
    e = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(1) + 1e-12)
    th = max(0.004, min(float(np.percentile(e, 20)) * 2.0, float(np.percentile(e, 90)) * 0.15))
    quiet = e < th
    best, i = None, int(min_sec * 50)
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if j - i >= 15 and j < n:  # 0.3초 넘는 쉼(끝까지 이어지는 쉼은 아직 말하는 중일 수 있어 빼고)
                best = (i + j) // 2
            i = j
        else:
            i += 1
    if best is None and n >= int(max_sec * 50):
        best = int(max_sec * 50)
    return best * hop if best is not None else None


def _say(x, prompt: str = "") -> str:
    m = model()
    segs, _ = m.transcribe(x, language="ko", vad_filter=True, condition_on_previous_text=False,
                           initial_prompt=(prompt[-200:] or None), beam_size=1)
    return " ".join(sg.text.strip() for sg in segs if sg.text.strip())


class Dictation:
    """녹음 시작 → 멈춤 → 받아쓰기(뒤에서). status()로 상태와 소리 크기(파동)를 본다.

    화면이 바뀌어도 녹음은 콘봇이 붙잡고 있으므로, 화면은 다시 그릴 때 status()로 지금 상태를 이어받는다
    (실사용 점검: 녹음 중에 '다시 찾기'로 화면이 바뀐 뒤 돌아오면 버튼이 꼬여 '이미 녹음 중'이 뜨던 문제)."""

    def __init__(self, ffmpeg: str):
        self.ff = ffmpeg
        self.proc: subprocess.Popen | None = None
        self.wav: Path | None = None
        self.t0 = 0.0
        self.levels: list[float] = []
        self.state = {"step": "idle", "text": "", "error": None, "sec": 0, "owner": ""}

    def _read_levels(self, p: subprocess.Popen) -> None:
        """ffmpeg가 1/20초마다 내보내는 소리 크기(RMS dB)를 0~1로 바꿔 모은다."""
        try:
            for raw in iter(p.stdout.readline, b""):
                line = raw.decode("utf-8", "replace")
                if "RMS_level=" in line:
                    try:
                        db = float(line.rsplit("=", 1)[1])
                    except ValueError:
                        db = -90.0
                    self.levels.append(max(0.0, min(1.0, (db + 60) / 45)))
                    if len(self.levels) > 400:
                        del self.levels[:200]
        except Exception:  # noqa: BLE001
            pass

    def start(self, owner: str = "") -> dict:
        if self.proc and self.proc.poll() is None:  # 이미 녹음 중이면 그 녹음을 이어서 보여 준다
            return {"ok": True, "already": True, "owner": self.state.get("owner", ""), "sec": round(time.time() - self.t0, 1)}
        if self.state["step"] == "writing":
            return {"ok": False, "error": "받아쓰는 중이에요. 잠깐만 기다려 주세요."}
        self.wav = Path(tempfile.gettempdir()) / f"cornbot_dictate_{int(time.time())}.wav"
        try:
            inputs = [_input_args(self.ff)]
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}
        if inputs[0][-1] == ":default":  # 옛 ffmpeg는 'default'를 모를 수 있어 첫 번째 마이크로 한 번 더
            inputs.append(inputs[0][:-1] + [":0"])
        err = ""
        self.levels = []
        meter = ["-af", "asetnsamples=n=800:p=0,astats=metadata=1:reset=1,"
                        "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-:direct=1"]
        tries = [(inp, af) for inp in inputs for af in (meter, [])]  # 파동 필터를 모르는 ffmpeg면 파동 없이라도 녹음
        for inp, af in tries:
            if af == [] and err and not any(k in err for k in ("ametadata", "astats", "direct", "Option", "filter", "Filter")):
                continue  # 마이크 문제면 파동을 빼도 소용없으니 다음 마이크로
            try:
                args = [self.ff, "-hide_banner", "-loglevel", "error", "-y", *inp, "-t", str(MAX_SEC), *af,
                        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(self.wav)]
                self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"녹음을 시작하지 못했어요. ({str(e)[:80]})"}
            time.sleep(0.8)
            if self.proc.poll() is None:
                break
            err = (self.proc.stderr.read() or b"").decode("utf-8", "replace") if self.proc.stderr else ""
            self.proc = None
        if not self.proc:  # 바로 끝났으면 마이크 권한·장치 문제
            mics = list_mics(self.ff)
            msg = friendly(err)
            if mics is not None:
                msg += (" (이 컴퓨터에서 찾은 마이크: " + ", ".join(mics[:3]) + ")") if mics else " (이 컴퓨터에서 찾은 마이크가 없어요. 맥 미니처럼 마이크가 없는 컴퓨터는 이어폰 마이크나 USB 마이크를 연결해 주세요)"
            return {"ok": False, "error": msg, "detail": err.strip()[-300:]}
        threading.Thread(target=self._read_levels, args=(self.proc,), daemon=True).start()
        self.t0 = time.time()
        self.state = {"step": "recording", "text": "", "partial": "", "error": None, "sec": 0, "owner": owner,
                      "note": "" if model_ready() else "받아쓰기 모델을 처음 한 번 받는 중이에요(약 500MB). 말은 계속하셔도 돼요 — 녹음은 남아요."}
        self.done = 0  # 글로 옮긴 데까지(샘플)
        self.live = threading.Thread(target=self._live, args=(self.proc, self.wav), daemon=True)
        self.live.start()
        return {"ok": True, "owner": owner}

    def _live(self, proc, wav) -> None:
        """말하는 동안 3초마다, 쉼에서 끊어 그때그때 글로 옮긴다(261204 대표 요청: 다 말한 뒤 3분 넘게 기다리다 내용을 잊었다)."""
        try:
            model()
            self.state["note"] = ""
        except Exception as e:  # noqa: BLE001
            self.state["note"] = f"받아쓰기 모델을 불러오지 못했어요({str(e)[:60]}). 녹음은 남아 있어요."
            return
        while proc.poll() is None and self.proc is proc:
            time.sleep(3)
            try:
                x = _pcm(wav, self.done, None)
                cut = _cut_point(x[:-int(16000 * 0.3)] if len(x) > 4800 else x[:0])
                if cut is None:
                    continue
                t = _say(x[:cut], self.state.get("partial", ""))
                self.done += cut
                if t:
                    self.state["partial"] = (self.state.get("partial", "") + " " + t).strip()
            except Exception:  # noqa: BLE001
                continue

    def _halt(self) -> None:
        p = self.proc
        if not p:
            return
        try:
            if p.poll() is None:
                p.stdin.write(b"q")  # ffmpeg를 깔끔하게 멈춰야 wav 머리가 제대로 써진다
                p.stdin.flush()
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            p.kill()
        self.proc = None

    def cancel(self) -> dict:
        """녹음을 버린다(받아쓰지 않음)."""
        self._halt()
        try:
            if self.wav:
                self.wav.unlink()
        except Exception:  # noqa: BLE001
            pass
        self.state = {"step": "idle", "text": "", "error": None, "sec": 0, "owner": ""}
        return {"ok": True}

    def stop(self, transcribe=None) -> dict:
        """녹음을 멈추고 뒤에서 받아쓴다. transcribe(wav) → 글."""
        if not self.proc:
            return {"ok": False, "error": "녹음 중이 아니에요."}
        self._halt()
        sec = round(time.time() - self.t0, 1)
        owner = self.state.get("owner", "")
        self.state = {"step": "writing", "text": "", "partial": self.state.get("partial", ""), "error": None, "sec": sec, "owner": owner}
        wav = self.wav

        live = getattr(self, "live", None)

        def work():
            try:
                if not wav or not wav.exists() or wav.stat().st_size < 3200:
                    raise RuntimeError("소리가 녹음되지 않았어요. 마이크를 확인해 주세요.")
                _keep(wav)  # 받아쓰기가 잘못돼도 말한 것을 잃지 않게 마지막 녹음을 남긴다
                if live is not None:
                    live.join(timeout=60)
                done_text = self.state.get("partial", "")
                if transcribe is not None:  # 예전 방식(통째로) — 테스트·대체용
                    text = transcribe(wav).strip()
                else:
                    tail = _pcm(wav, getattr(self, "done", 0), None)
                    t = _say(tail, done_text) if len(tail) > 16000 * 0.4 else ""
                    text = (done_text + " " + t).strip()
                self.state["text"] = text
                if not text:
                    self.state["error"] = "말소리를 알아듣지 못했어요. 조금 더 크게, 마이크 가까이에서 말해 주세요."
            except Exception as e:  # noqa: BLE001
                self.state["error"] = str(e)[:200] + (" — 말한 내용은 '마지막 녹음 다시 받아쓰기'로 되살릴 수 있어요." if LAST.exists() else "")
                if self.state.get("partial"):
                    self.state["text"] = self.state["partial"]
            finally:
                self.state["step"] = "done"
                try:
                    wav.unlink()
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True, "sec": sec}

    def retry_last(self) -> dict:
        """마지막 녹음을 다시 받아쓴다(받아쓰기가 실패했거나 글이 사라졌을 때)."""
        if not LAST.exists():
            return {"ok": False, "error": "남아 있는 녹음이 없어요."}
        if self.state["step"] in ("recording", "writing"):
            return {"ok": False, "error": "지금 녹음·받아쓰기 중이에요."}
        self.state = {"step": "writing", "text": "", "partial": "", "error": None, "sec": 0, "owner": self.state.get("owner", "")}

        def work():
            try:
                self.state["text"] = _say(_pcm(LAST, 0, None))
                if not self.state["text"]:
                    self.state["error"] = "말소리를 알아듣지 못했어요."
            except Exception as e:  # noqa: BLE001
                self.state["error"] = str(e)[:200]
            finally:
                self.state["step"] = "done"
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def status(self) -> dict:
        st = dict(self.state)
        if st["step"] == "recording":
            st["sec"] = round(time.time() - self.t0, 1)
            st["levels"] = [round(x, 2) for x in self.levels[-48:]]
            if self.proc and self.proc.poll() is not None:  # 5분이 지나 스스로 멈춤
                st["limit"] = True
        return st

    def take(self) -> dict:
        """받아쓴 글을 화면이 가져간다(한 번만). 가져가면 처음 상태로."""
        st = dict(self.state)
        if st["step"] == "done":
            self.state = {"step": "idle", "text": "", "error": None, "sec": 0, "owner": ""}
        return st


def list_mics(ff: str) -> list[str] | None:
    """소리 입력 장치 이름들(못 알아내면 None)."""
    try:
        if sys.platform == "darwin":
            r = subprocess.run([ff, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
            out, audio = [], False
            for line in r.stderr.splitlines():
                if "audio devices" in line:
                    audio = True
                    continue
                m = re.search(r"\]\s*\[(\d+)\]\s*(.+)$", line)
                if audio and m:
                    out.append(m.group(2).strip())
            return out
        if sys.platform.startswith("win"):
            m = windows_mic(ff)
            return [m] if m else []
    except Exception:  # noqa: BLE001
        return None
    return None


def friendly(err: str) -> str:
    e = (err or "").lower()
    if "permission" in e or "not authorized" in e or "denied" in e or "tcc" in e:
        return ("마이크 사용이 허용되지 않았어요. 맥: 시스템 설정 → 개인정보 보호 및 보안 → 마이크에서 CornBot을 켜 주세요. "
                "윈도우: 설정 → 개인 정보 → 마이크에서 앱 사용을 켜 주세요.")
    if "no such" in e or "could not find" in e or "error opening input" in e or "i/o error" in e:
        return "마이크를 찾지 못했어요. 마이크(이어폰 마이크도 돼요)가 연결돼 있는지 확인해 주세요."
    return "녹음을 시작하지 못했어요." + (f" ({err.strip()[-160:]})" if err.strip() else "")


def text_of(wav: Path, model_size: str = "small") -> str:
    """영상 편집과 같은 받아쓰기 모델로 한국어 글을 만든다(문장 사이 띄어쓰기만)."""
    from . import video as V
    words = V.transcribe(wav, model_size, lambda m: None)
    out, seg = [], None
    for w in words:
        if seg is not None and w.seg != seg:
            out.append(" ")
        elif out and w.sp:
            out.append(" ")
        out.append(w.t)
        seg = w.seg
    return re.sub(r"\s+", " ", "".join(out)).strip()
