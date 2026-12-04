"""데스크톱 앱 진입점. pywebview로 창을 띄우고 ui/index.html을 보여 준다.

화면(JS)은 window.pywebview.api.<함수> 로 아래 Api 메서드를 부른다.
PyInstaller로 묶으면 아이콘 더블클릭으로 이 창이 열린다.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

# 설치본(PyInstaller)에서 받아쓰기 라이브러리가 내부 도우미 프로세스(multiprocessing)를 띄우면 sys.executable = 콘봇이라
# 콘봇 창이 하나 더 열렸다(실사용 점검에서 발견). freeze_support가 그 도우미 실행을 받아 처리하고 끝낸다.
if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    # 그래도 파이썬처럼 불렸으면(-B -s -c "코드": 도우미 프로세스) 창을 열지 않고 그 코드만 실행하고 끝낸다
    if getattr(sys, "frozen", False) and "-c" in sys.argv[1:]:
        _i = sys.argv.index("-c")
        _code = sys.argv[_i + 1] if _i + 1 < len(sys.argv) else ""
        sys.argv = ["-c"] + sys.argv[_i + 2:]
        exec(compile(_code, "<cornbot-helper>", "exec"), {"__name__": "__main__"})  # noqa: S102
        sys.exit(0)
    if getattr(sys, "frozen", False) and any(a.startswith("--multiprocessing") for a in sys.argv[1:]):
        sys.exit(0)

if __name__ == "__main__" and "--mcp" in sys.argv:  # Claude 앱이 도구로 부를 때: 창 없이 대화 통로만 연다
    from planner.mcp_server import serve
    serve()
    sys.exit(0)

import webview

from planner import access, collect
from planner import engine as E
from planner import run as R
from planner import series as SR
from planner import updater as U
from planner.version import VERSION

APP_NAME = "콘봇"
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UI = BASE / "ui" / "index.html"


def _data_uri(path: Path) -> str:
    try:
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()
    except OSError:
        return ""


class Api:
    def __init__(self):
        self.progress = {"running": False, "step": None, "log": [], "error": None, "result": None}
        self.window = None
        self.vprog = {"running": False, "step": None, "log": [], "error": None, "result": None}

    # ---- 시작 / 설정 ----
    def get_state(self) -> dict:
        s = R.load_settings()
        try:
            ok, access_error = access.check_saved(s), ""
        except access.AccessError as e:
            ok, access_error = False, str(e)
        last = None
        f = E.HOME / "last_result.json"
        if f.exists():
            try:
                last = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                last = None
        safe = {k: v for k, v in s.items() if k not in ("password", "password_fp", "member_code")}
        return {"code_ok": ok, "access_error": access_error, "had_password": bool(s.get("password_fp") or s.get("password") or s.get("member_code")),
                "legacy_password": bool(s.get("password_fp") and not s.get("member_code")),
                "settings": safe, "criteria": dict(E.DEFAULT_CRITERIA),
                "series": SR.load(s), "rule": SR.rule_label(SR.base_from(SR.cached())), "periods": SR.PERIODS,
                "last": last, "version": VERSION, "home": str(E.HOME), "month": f"{datetime.now().year}년 {datetime.now().month}월"}

    def check_code(self, password: str) -> dict:
        """회원 코드(또는 전환 기간의 이번 달 암호) 확인 → 맞으면 저장."""
        try:
            r = access.enter(password)
        except access.AccessError as e:
            return {"ok": False, "error": str(e)}
        if r["ok"]:
            s = R.load_settings()
            s.update(r["save"])
            s.pop("password", None)
            R.save_settings(s)
        return {"ok": r["ok"], "error": r["error"], "name": r.get("name", "")}

    def save_settings(self, data: dict) -> bool:
        s = R.load_settings()
        data = dict(data)
        if "series" in data:  # 시리즈를 저장하면 예전 '포맷' 칸도 이름으로 맞춰 둔다(옛 코드·Claude 호환)
            data["series"] = SR.normalize(data["series"])
            data["formats"] = [x["name"] for x in data["series"]]
        elif "formats" in data:  # 레퍼런스 화면에서 이름만 더한 경우 → 시리즈에도 추가
            have = {x["name"]: x for x in SR.load(s)}
            data["series"] = SR.normalize([have.get(f, {"name": f}) for f in data["formats"]])
            data["formats"] = [x["name"] for x in data["series"]]
        s.update({k: v for k, v in data.items() if k not in ("password", "password_fp", "member_code")})
        R.save_settings(s)
        return True

    # ---- 시리즈·편집 스타일·롤모델 관리 (화면에서 바로) ----
    def series_save(self, item: dict, old_name: str = "") -> dict:
        s = R.load_settings()
        try:
            cur = SR.upsert(s, item or {}, old_name or None, E.HOME)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        R.save_settings(s)
        return {"ok": True, "series": cur}

    def series_delete(self, name: str) -> dict:
        s = R.load_settings()
        try:
            r = SR.remove(s, name, E.HOME)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        R.save_settings(s)
        return {"ok": True, **r}

    def style_list(self) -> dict:
        from planner import style as SY
        return {"mine": SY.list_styles(), "default": self._settings_or_empty().get("edit_style") or ""}

    def style_rename(self, old: str, new: str) -> dict:
        from planner import style as SY
        try:
            return {"ok": True, "name": SY.rename(old, new)}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def style_delete(self, name: str) -> dict:
        from planner import style as SY
        try:
            return {"ok": True, "where": SY.remove(name)}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    # ---- 말로 쓰기(내 이야기) ----
    def _dict(self):
        if not hasattr(self, "_dictation"):
            from planner import dictate as D
            from planner import video as V
            self._dictation = D.Dictation(V.ffmpeg())
        return self._dictation

    def dictate_start(self, owner: str = "") -> dict:
        try:
            return self._dict().start(str(owner or ""))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    def dictate_stop(self) -> dict:
        from planner import dictate as D
        try:
            return self._dict().stop(None)  # 말하는 동안 이미 옮긴 글 + 남은 끝부분만(261204)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    def dictate_retry(self) -> dict:
        try:
            return self._dict().retry_last()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    def dictate_cancel(self) -> dict:
        try:
            return self._dict().cancel()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    def dictate_take(self) -> dict:
        try:
            return self._dict().take()
        except Exception as e:  # noqa: BLE001
            return {"step": "done", "text": "", "error": str(e)[:200]}

    def dictate_status(self) -> dict:
        try:
            return self._dict().status()
        except Exception as e:  # noqa: BLE001
            return {"step": "done", "text": "", "error": str(e)[:200]}

    def ref_hide(self, vid: str) -> dict:
        """영상 고르기에서 ✕: 이 영상을 목록에서 빼고, 다시 찾아도 나오지 않게 기억한다."""
        try:
            vid = str(vid or "").strip()
            if not vid:
                return {"ok": False, "error": "영상을 찾지 못했어요."}
            s = R.load_settings()
            hid = [x for x in (s.get("refs_hidden") or []) if x != vid] + [vid]
            s["refs_hidden"] = hid[-500:]
            R.save_settings(s)
            f = E.HOME / "last_result.json"
            if f.exists():
                last = json.loads(f.read_text(encoding="utf-8"))
                last["refs"] = [r for r in last.get("refs") or [] if r.get("id") != vid]
                f.write_text(json.dumps(last, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:120]}

    def ref_unhide_all(self) -> dict:
        s = R.load_settings()
        n = len(s.get("refs_hidden") or [])
        s["refs_hidden"] = []
        R.save_settings(s)
        return {"ok": True, "count": n}

    def role_remove(self, key: str) -> dict:
        from planner import rolecheck
        s = R.load_settings()
        try:
            r = rolecheck.remove_role(s, key, E.HOME)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        R.save_settings(s)
        return {"ok": True, **r}

    # ---- 키워드·구독 리스트·포맷 ----
    def set_keywords(self, kws: list, auto: list) -> bool:
        s = R.load_settings()
        import unicodedata
        kws = list(dict.fromkeys(unicodedata.normalize("NFC", k).strip() for k in kws if k.strip()))
        s["kw_removed"] = sorted(set(s.get("kw_removed", [])) | {a for a in auto if a not in kws})
        s["kw_removed"] = [k for k in s["kw_removed"] if k not in kws]
        s["kw_added"] = [k for k in kws if k not in auto]
        R.save_settings(s)
        return True

    def toggle_sub(self, cid: str, name: str, on: bool) -> dict:
        s = R.load_settings()
        subs = s.get("subs") if isinstance(s.get("subs"), dict) else {}
        removed = set(s.get("subs_removed", []))
        if on:
            subs[cid] = {"name": name}
            removed.discard(cid)
        else:
            subs.pop(cid, None)
            removed.add(cid)
        s["subs"], s["subs_removed"] = subs, sorted(removed)
        R.save_settings(s)
        return subs

    def add_sub_url(self, url: str) -> dict:
        try:
            ch, vids = collect.channel_videos(url, 40)
        except Exception as e:
            return {"ok": False, "error": "채널을 찾지 못했어요. 유튜브에서 채널을 열고 주소창의 주소(https://www.youtube.com/@…)를 그대로 붙여 넣어 주세요." if "does not exist" in str(e) or "Unsupported URL" in str(e) or "is not a valid URL" in str(e) else f"채널을 읽지 못했어요. 잠시 뒤 다시 해 주세요. ({E._friendly(e)})"}
        ch["avg"] = int(E.baseline(vids, datetime.now().date(), 7))
        ch["video_count"] = len(vids)
        ch["keywords"] = ["직접 추가"]
        ch["subscribed"] = True
        self.toggle_sub(ch["id"], ch["name"], True)
        return {"ok": True, "channel": ch}

    # ---- 분석 ----
    # ---- 연관 검색어 펼치기(시리즈 검색어를 자동완성으로 하나씩 넓히기) ----
    def _kwt_ctx(self, name: str) -> dict:
        from planner import collect
        s = R.load_settings()
        x = next((y for y in SR.load(s) if y["name"] == name), None)
        if not x:
            raise ValueError(f"'{name}' 시리즈를 찾지 못했어요.")
        try:
            last = json.loads((E.HOME / "last_result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}
        ls = next((y for y in last.get("series") or [] if isinstance(y, dict) and y.get("name") == name), {})
        titles = [t for t in ls.get("example_titles") or [] if t]
        region = collect.region_of(titles) if titles else "KR"
        known = {r.get("channel_id") for r in last.get("refs") or [] if isinstance(r, dict) and r.get("format") == name and r.get("channel_id")}
        used = [t.get("term") for t in ls.get("search_terms") or [] if isinstance(t, dict) and t.get("term")]
        return {"s": s, "x": x, "region": region, "known": known, "used": used}

    def kwtree_seeds(self, name: str) -> dict:
        from planner import collect
        try:
            c = self._kwt_ctx(name)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        seeds = []
        for t in list(c["x"].get("keywords") or []) + c["used"]:
            if t and t not in seeds and len(t) <= 40:
                seeds.append(t)
        return {"ok": True, "region": c["region"], "region_name": collect.REGION_NAMES.get(c["region"], c["region"]), "seeds": seeds[:30]}

    def kwtree_expand(self, name: str, seed: str) -> dict:
        from planner import kwtree
        try:
            c = self._kwt_ctx(name)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        items = kwtree.expand_one(seed, c["region"], have=set(c["x"].get("keywords") or []))
        return {"ok": True, "seed": seed, "items": items}

    def kwtree_check(self, name: str, terms: list, people: dict | None = None) -> dict:
        from planner import kwtree
        try:
            c = self._kwt_ctx(name)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        terms = [str(t) for t in (terms or [])][:12]
        return {"ok": True, "results": kwtree.check_terms(terms, c["region"], c["x"].get("days") or 90, c["known"], people=people or {})}

    def kwtree_save(self, name: str, terms: list, channels: list | None = None) -> dict:
        """고른 연관 검색어를 시리즈 검색어로(회원이 고른 것이라 콘봇이 밀어내지 않음), 확인된 채널은 소재 채널로."""
        try:
            c = self._kwt_ctx(name)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        x, s = c["x"], c["s"]
        kws = list(x.get("keywords") or [])
        auto = set(x.get("kw_auto") or [])
        add = [t for t in (terms or []) if t and t not in kws]
        mine = [k for k in kws if k not in auto]
        new_kw = (mine + add + [k for k in kws if k in auto])[:40]
        chs = list(x.get("channels") or [])
        full = []
        for u in channels or []:
            if u and u not in chs:
                if len(chs) >= 8:
                    full.append(u)
                    continue
                chs.append(u)
        try:
            SR.upsert(s, {**x, "keywords": new_kw, "channels": chs}, name, E.HOME)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        R.save_settings(s)
        return {"ok": True, "added": add, "channels_full": full, "keywords": new_kw}

    def start(self, only: str | None = None, expand: bool = False, fresh: list | None = None) -> bool:
        """분석 시작. only=시리즈 이름이면 그 시리즈만 더 깊게 찾는다('이 시리즈 더 찾기').
        expand=True면 먼저 그 시리즈 검색어를 콘봇이 직접 10개 이상 늘려 저장하고(kwexpand) 바로 그 검색어로 찾는다."""
        if self.progress["running"]:
            return False
        s = R.load_settings()
        self.progress = {"running": True, "step": "kw" if (expand and only) else "me", "log": [], "error": None, "result": None,
                         "only": only or "", "expand": bool(expand and only)}
        setstep = lambda k: self.progress.__setitem__("step", k)  # noqa: E731

        def work():
            try:
                added = None
                fresh_ = list(fresh or []) or None
                if expand and only:
                    from planner import kwexpand
                    r = kwexpand.expand(only, log=self.progress["log"].append, step=setstep)
                    if not r.get("ok"):
                        raise RuntimeError(r.get("error") or "검색어를 늘리지 못했어요.")
                    added = r["added"]
                    fresh_ = r.get("fresh")
                    self.progress["kw_added"] = added
                    s2 = R.load_settings()
                else:
                    s2 = s
                res = E.analyze(s2, log=self.progress["log"].append, step=setstep, only=only or None, fresh=fresh_)
                st = R.load_settings()
                st["subs"] = res["subs"]
                R.save_settings(st)
                if added is not None:
                    res["kw_added"] = added
                self.progress["result"] = res
            except Exception as e:  # 회원이 알아들을 말로 바꿔 화면에 보여 준다
                self.progress["error"] = E._friendly(e)
            finally:
                self.progress["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return True

    def get_progress(self) -> dict:
        p = dict(self.progress)
        p["log"] = p["log"][-6:]
        return p

    # ---- 기획하기 ----
    def make_material(self, video: dict, story: str) -> dict:
        try:
            text, folder = E.plan_material(video, story, R.load_settings())
        except Exception as e:
            return {"ok": False, "error": f"영상 정보를 가져오지 못했어요. ({str(e)[:80]})"}
        copied = self.copy_text(text)
        return {"ok": True, "folder": str(folder), "chars": len(text), "copied": copied,
                "text": "" if copied else text, "partial": "유튜브가 이번엔 영상 페이지를" in text, "hearing": E.HEAR_MSG in text,
                "only_subs": "자막을 못 가져왔어요" in text and "영상 페이지를 읽지 못하게" not in text}

    def _plan_dir(self, video: dict) -> Path:
        """이 영상의 기획 폴더(있으면 그것, 없으면 오늘 날짜로 새로). Claude 앱 저장(save_plan)과 같은 규칙."""
        from planner import planflow
        return planflow.plan_dir(E.HOME, video, E._today())

    def save_plan(self, folder: str, md: str, video: dict | None = None) -> dict:
        """기획안 저장. 저장한 뒤 다시 읽어서 똑같을 때만 ok."""
        try:
            f = Path(folder) if folder else self._plan_dir(video or {})
            f.mkdir(parents=True, exist_ok=True)
            p = f / "기획안.md"
            from planner import planflow as PF
            md, _ = PF.stamp_length(md)
            p.write_text(md, encoding="utf-8")
            ok = p.read_text(encoding="utf-8") == md
            try:  # 기획안의 '썸네일 시안용 문구'로 우리 썸네일 시안을 만든다
                from planner import thumbnail as TH
                top, bot = TH.lines_from_plan(md)
                vid = (video or {}).get("id") or json.loads((f / "video.json").read_text(encoding="utf-8")).get("id")
                if (top or bot) and vid:
                    TH.make_plan_thumb(f, vid, top, bot, R.load_settings())
            except Exception:  # noqa: BLE001
                pass
            return {"ok": ok, "folder": str(f), "path": str(p), **({} if ok else {"error": "저장한 파일을 다시 읽어 보니 내용이 달라요."})}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"기획안을 저장하지 못했어요. ({str(e)[:80]})"}

    PLAN_ASK = ("콘봇으로 이 영상 기획안이랑 대본 써 줘.\n영상: {url} ({title})\n\n내 이야기:\n{story}\n\n"
                "다 쓰면 콘봇에 저장해 줘(save_plan).")

    KW_ASK = ("콘봇 '{name}' 시리즈 검색어를 늘려 줘. series_keywords로 예시 영상(썸네일 사진 포함)을 보고, "
              "썸네일 글자·인물, 제목, 자막 주제에서 검색어를 만들어 edit_series로 저장해 줘. 어디서 뽑았는지도 알려 줘.")

    def ask_claude_keywords(self, name: str) -> dict:
        """Claude 앱에 '이 시리즈 검색어 늘려 줘'를 복사하고 Claude 앱을 연다(썸네일 글자·인물은 Claude가 봐야 알 수 있어서)."""
        text = self.KW_ASK.format(name=str(name or "").strip())
        return {"ok": True, **self.send_to_claude(text)}

    def ask_claude_plan(self, video: dict, story: str) -> dict:
        """Claude 앱에 보낼 부탁을 복사하고 Claude 앱을 연다. 기획 폴더도 미리 만들어 둔다."""
        text = self.PLAN_ASK.format(url=video.get("url", ""), title=video.get("title", ""), story=(story or "").strip())
        try:
            folder = str(self._plan_dir(video))
        except Exception:  # noqa: BLE001
            folder = ""
        return {"ok": True, **self.send_to_claude(text), "folder": folder}

    # ---- 새 기획 흐름: 보기 → 잘된 이유 → 내 아이디어 → 확인 → 기획안 ----
    FLOW_ASK = ("콘봇으로 이 영상 기획 같이 해 줘.\n영상: {url} ({title})\n\n"
                "get_planning_material(stage 'why')로 잘된 이유부터 봐 줘. 내 아이디어는 콘봇 화면에서 보낼게.")

    def flow_start(self, video: dict) -> dict:
        """'다 봤어요': 기획 폴더를 만들고, Claude에게 '잘된 이유부터' 부탁할 말을 복사한 뒤 Claude 앱을 연다(한 번만)."""
        try:
            folder = str(self._plan_dir(video))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"기획 폴더를 만들지 못했어요. ({str(e)[:80]})"}
        text = self.FLOW_ASK.format(url=video.get("url", ""), title=video.get("title", ""))
        return {"ok": True, "folder": folder, **self.send_to_claude(text)}

    def flow_state(self, video: dict) -> dict:
        from planner import planflow
        try:
            st = planflow.state(self._plan_dir(video))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:120]}
        if st["plan"]:
            st.update(self._thumb_of(Path(st["folder"])))
        st["claude"] = self._claude_activity()
        return {"ok": True, **st}

    def _claude_activity(self) -> dict:
        """Claude가 콘봇 도구를 쓰는 중인지(busy), 마지막으로 쓴 지 몇 초 됐는지(idle)."""
        import time
        try:
            d = json.loads((E.HOME / "claude_activity.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"busy": False, "idle": None}
        now = time.time()
        busy = d.get("end") is None and now - float(d.get("start") or 0) < 1800
        last = float(d.get("end") or d.get("start") or 0)
        return {"busy": busy, "idle": None if busy else round(now - last), "tool": d.get("tool")}

    def flow_restart(self, video: dict, tell: bool = False, full: bool = True) -> dict:
        # 기본: 처음(원본 보기)부터 다시, Claude에게는 아직 보내지 않는다 — '다 봤어요'를 누를 때 처음처럼 부탁한다
        # (261205 대표 점검: 다시 기획하면 중간에 끼어들지 말고 처음 작업부터 다시)
        """기획안 '다시 만들기': 지금 기획안을 '이전 기획안' 폴더로 옮겨 둔다(지우지 않음).
        (261204 대표 점검: 다시 만들기 → 새 아이디어를 보내도 화면이 3초마다 옛 기획안을 다시 읽어 와서 새 기획안이 안 나왔다)"""
        import time as _t
        try:
            f = self._plan_dir(video)
            p = f / "기획안.md"
            stamp = _t.strftime('%m%d_%H%M%S')
            d = f / "이전 기획안"
            if p.exists():
                d.mkdir(exist_ok=True)
                p.rename(d / f"기획안_{stamp}.md")
            # 지난 아이디어·확인 결과도 함께 옮겨 '내 아이디어' 단계부터 다시 시작한다(261204 대표 점검: 다시 만들기를 누르자
            # 지난 아이디어 기록 때문에 '아이디어를 확인하고 있어요'에서 10분 넘게 돌았다). 지난 아이디어 글은 화면이 입력 칸에 다시 채운다.
            from planner import planflow
            n = planflow.reset(f, d, stamp, full=full)
            if not tell:
                return {"ok": True, "n": n, "sent": False}
            sent = self.send_to_claude(f"이 영상 기획안을 새로 만들 거야. 새 아이디어를 콘봇 화면에서 보낼게. "
                                       f"wait_member(video '{video.get('url', '')}', after {n})로 기다렸다가 처음처럼 확인부터 해 줘.")
            return {"ok": True, **sent}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"이전 기획안을 옮기지 못했어요. ({str(e)[:80]})"}

    def flow_submit(self, video: dict, text: str, kind: str = "idea", wake: bool = True) -> dict:
        from planner import planflow
        try:
            d = planflow.submit(self._plan_dir(video), text, kind)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        out = {"ok": True, "n": d["n"], "ts": d["ts"], "woke": False}
        # Claude가 wait_member로 기다리는 중이 아니면(10분 넘게 기다리다 멈췄거나 대화가 끝남) 콘봇이 바로 깨운다.
        # 기다리는 중(도구 사용 중)이거나 방금 도구를 썼으면(곧 다시 기다림) 보내지 않는다 — 같은 아이디어를 두 번 확인하지 않게.
        # (261204 대표 점검: 아이디어를 다시 쓰는 동안 Claude가 기다리기를 멈춰서, 보낸 뒤 아무 일도 안 일어나고 '다시 시도'만 떴다)
        if wake:
            c = self._claude_activity()
            if not c.get("busy") and (c.get("idle") is None or c["idle"] > self.WAKE_IDLE):
                what = "기획안 만들기를 눌렀어" if kind == "make_plan" else "아이디어를 보냈어"
                out.update(self.send_to_claude(f"콘봇 화면에서 {what}. wait_member(video '{video.get('url', '')}', after {d['n'] - 1})로 받아서 이어 해 줘."))
                out["woke"] = True
        return out

    WAKE_IDLE = 30
    RETRY_ASK = ("다시 시도해 줘. 콘봇 작업을 멈춘 데서부터 이어서 해 줘. "
                 "이미 저장한 건 다시 하지 말고, 할 게 없으면 wait_member로 돌아가 기다려 줘.")

    def send_to_claude(self, text: str) -> dict:
        """Claude 앱 입력창에 넣고 보내기까지. 안 되면 복사만(화면이 붙여 넣기 안내)."""
        from planner import claude_send
        r = claude_send.send(text, self.copy_text, self.open_claude_app)
        r["text"] = "" if r["copied"] else text
        if r.get("detail"):  # 왜 못 보냈는지 남겨 둔다(회원이 '허락했는데 안 돼요' 할 때 확인용, 글 내용은 남기지 않음)
            try:
                import time as _t
                with open(E.HOME / "콘봇_오류.log", "a", encoding="utf-8") as fh:
                    fh.write(f"{_t.strftime('%Y-%m-%d %H:%M:%S')} Claude 보내기 실패 reason={r.get('reason')} {r['detail']}\n")
            except OSError:
                pass
        return r

    def open_accessibility_settings(self, reason: str = "accessibility") -> bool:
        """허락 설정 열기. 손쉬운 사용이면 맥 허락 창도 띄워 지금 버전의 콘봇을 목록에 넣는다."""
        from planner import claude_send
        if sys.platform != "darwin":
            return False
        if reason == "automation":
            url = claude_send.SETTINGS_URL_AUTOMATION
        else:
            url = claude_send.SETTINGS_URL_MAC
            claude_send.ax_trusted(prompt=True)
        return subprocess.run(["/usr/bin/open", url], capture_output=True, timeout=15).returncode == 0

    def send_permission(self) -> dict:
        """화면이 '허락했어요, 다시 확인' 할 때: 지금 손쉬운 사용 허락이 실제로 먹고 있는지."""
        from planner import claude_send
        return {"mac": sys.platform == "darwin", "trusted": claude_send.ax_trusted()}

    def flow_nudge(self, video: dict | None = None) -> dict:
        """Claude가 멈췄을 때: 'Claude에게 다시 시도 요청' — Claude 창에 바로 보낸다(안 되면 복사).
        아이디어를 아직 안 받아 갔으면 어디서부터 받으면 되는지(after)까지 알려 준다."""
        text = self.RETRY_ASK
        if video:
            from planner import planflow
            try:
                st = planflow.state(self._plan_dir(video))
                i, g = st.get("idea") or {}, st.get("got") or {}
                if i and int(g.get("n") or 0) < int(i.get("n") or 0):
                    text = (f"콘봇 화면에서 보낸 게 아직 안 넘어갔어. wait_member(video '{video.get('url', '')}', after {int(i['n']) - 1})로 "
                            "받아서 이어 해 줘.")
            except Exception:  # noqa: BLE001
                pass
        return self.send_to_claude(text)

    # ---- 내 상품 로드맵 ----
    def product_get(self) -> dict:
        from planner import gate, planflow
        s = R.load_settings()
        guide = {}
        try:  # 상품 종류·단계별 자세한 안내(회원 전용 시트). 못 받으면 단계 이름만 보여 준다
            raw = gate.text("product_roadmap", s)
            guide = json.loads(raw[raw.index("{"):raw.rindex("}") + 1]) if "{" in raw else {}
        except Exception:  # noqa: BLE001
            guide = {}
        return {"product": planflow.load_product(s), "types": planflow.PRODUCT_TYPES,
                "stages": {str(k): v for k, v in planflow.STAGES.items()}, "endings": planflow.ENDINGS, "guide": guide}

    def product_save(self, data: dict) -> dict:
        from planner import planflow
        s = R.load_settings()
        p = planflow.save_product(s, data or {})
        R.save_settings(s)
        return {"ok": True, "product": p}

    def hearing_status(self, video_id: str) -> dict:
        """자막이 막혀 원본 소리를 받아쓰는 중인지 / 끝났는지."""
        h = E.hearing(video_id)
        return {"running": bool(h.get("running")), "done": bool(h.get("tr")), "error": (h.get("error") or "")[:120]}

    def plan_for(self, video_id: str) -> dict:
        """이 영상의 기획안이 저장됐는지(Claude 앱이 저장했는지) 확인."""
        root = E.HOME / "기획"
        for d in sorted(root.glob(f"*_{video_id}"), reverse=True) if (root.exists() and video_id) else []:
            p = d / "기획안.md"
            if p.exists():
                out = {"plan": p.read_text(encoding="utf-8"), "mtime": p.stat().st_mtime, "folder": str(d)}
                out.update(self._thumb_of(d))
                return out
        return {"plan": "", "mtime": 0, "folder": ""}

    def home_status(self) -> dict:
        """홈 화면: 할 일 3개의 지금 상태."""
        s = R.load_settings()
        plans = self.list_plans()
        try:
            fu = self.future_list()
        except Exception:  # noqa: BLE001
            fu = []
        return {"has_channel": bool(s.get("my_channel")), "has_models": bool([u for u in s.get("role_models", []) if u.strip()]),
                "has_likes": bool(s.get("likes") and s.get("strengths")), "series": len(s.get("series") or []),
                "plans": len(plans), "plans_done": sum(1 for p in plans if p["plan"]), "future": len(fu),
                "analyzed": (E.HOME / "last_result.json").exists(), "video_running": bool(self.vprog.get("running")),
                "video_done": bool(self.vprog.get("result"))}

    @staticmethod
    def _thumb_of(d: Path) -> dict:
        """기획 폴더의 '우리 썸네일 시안'(화면에 바로 보이게 data URL)과 문구."""
        th = d / "우리썸네일.jpg"
        if not th.exists():
            return {}
        try:
            from planner import thumbnail as TH
            lines = json.loads((d / "썸네일.json").read_text(encoding="utf-8")) if (d / "썸네일.json").exists() else {}
            return {"our_thumb": TH.data_url(th), "thumb_lines": lines, "thumb_mtime": th.stat().st_mtime}
        except Exception:  # noqa: BLE001
            return {}

    def make_plan_thumb(self, folder: str, top: str, bottom: str) -> dict:
        """화면에서 문구를 고쳐 썸네일 시안을 다시 만든다."""
        try:
            from planner import thumbnail as TH
            f = Path(folder)
            vid = json.loads((f / "video.json").read_text(encoding="utf-8")).get("id")
            TH.make_plan_thumb(f, vid, (top or "").strip(), (bottom or "").strip(), R.load_settings())
            return {"ok": True, **self._thumb_of(f)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"썸네일 시안을 못 만들었어요. ({str(e)[:80]})"}

    # ---------- 내 썸네일 템플릿 ----------
    def thumb_template(self) -> dict:
        s = R.load_settings()
        from planner import thumbnail as TH
        return {"template": s.get("template") if TH.template_of(s) else "", "text_position": s.get("text_position", "bottom"),
                "color1": s.get("color1", "#FFFFFF"), "color2": s.get("color2", "#FFD21F"),
                "thumb_font": s.get("thumb_font", "Black Han Sans"), "thumb_band": bool(s.get("thumb_band", False)),
                "thumb_shade": bool(s.get("thumb_shade", True)), "fonts": list(TH.FONTS)}

    def pick_thumb_template(self) -> dict:
        """내 썸네일 템플릿 그림(PNG, 사진 들어갈 자리는 투명) 고르기 → 자료 폴더에 복사."""
        try:
            import webview
            win = webview.windows[0]
            res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                         file_types=("그림 파일 (*.png;*.jpg;*.jpeg;*.webp)",))
            if not res:
                return {"ok": False, "cancel": True}
            src = Path(res[0] if isinstance(res, (list, tuple)) else res)
            from PIL import Image
            d = E.HOME / "썸네일 템플릿"
            d.mkdir(parents=True, exist_ok=True)
            dst = d / "template.png"
            Image.open(src).convert("RGBA").resize((1280, 720)).save(dst)
            s = R.load_settings()
            s["template"] = str(dst)
            R.save_settings(s)
            return {"ok": True, "template": str(dst)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"템플릿을 넣지 못했어요. ({str(e)[:80]})"}

    def save_thumb_style(self, data: dict) -> dict:
        s = R.load_settings()
        for k in ("text_position", "color1", "color2", "thumb_font", "thumb_band", "thumb_shade"):
            if k in (data or {}):
                s[k] = data[k]
        if (data or {}).get("clear_template"):
            s.pop("template", None)
        R.save_settings(s)
        return {"ok": True}

    def thumb_preview(self) -> dict:
        """템플릿 미리보기: 최근 기획의 원본 썸네일(없으면 회색 배경) + 보기 문구."""
        try:
            from planner import thumbnail as TH
            from PIL import Image
            root = E.HOME / "기획"
            bg = next((d / "원본썸네일.jpg" for d in sorted(root.iterdir(), reverse=True) if (d / "원본썸네일.jpg").exists()), None) \
                if root.exists() else None
            if bg is None:
                bg = E.HOME / "썸네일 템플릿" / "_sample_bg.jpg"
                bg.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (1280, 720), (92, 84, 76)).save(bg)
            s = R.load_settings()
            out = TH.compose(bg, "원본 썸네일 문구를", "내 스타일로 바꿔요!", E.HOME / "썸네일 템플릿" / "_preview.jpg",
                             TH.template_of(s), TH.style_from(s))
            return {"ok": True, "img": TH.data_url(out)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:120]}

    def list_plans(self) -> list:
        root = E.HOME / "기획"
        out = []
        if root.exists():
            for d in sorted(root.iterdir(), reverse=True):
                v, p = d / "video.json", d / "기획안.md"
                if v.exists():
                    try:
                        vid = json.loads(v.read_text(encoding="utf-8"))
                    except ValueError:
                        continue
                    item = {"folder": str(d), "video": vid, "plan": p.read_text(encoding="utf-8") if p.exists() else ""}
                    item.update(self._thumb_of(d))
                    out.append(item)
        return out[:30]

    def clipboard_has(self, text: str) -> bool:
        """화면에서 직접 복사(⌘C)한 뒤 정말 들어갔는지 확인."""
        from planner import clipboard
        return clipboard._same(clipboard.read(), text)

    def copy_text(self, text: str) -> bool:
        """복사하고 실제로 다시 읽어 확인. 확인됐을 때만 True."""
        from planner import clipboard
        return clipboard.copy(text)

    # ---- Claude 앱 연결 (MCP) ----
    def claude_link_status(self) -> dict:
        from planner import claude_link
        try:
            st = claude_link.status() if getattr(sys, "frozen", False) else {"linked": False, "dev": True}
        except Exception as e:
            st = {"linked": False, "error": str(e)[:120]}
        st["auto"] = getattr(self, "link_result", None)
        return st

    def claude_link(self) -> dict:
        from planner import claude_link
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "개발용 실행에서는 연결하지 않아요."}
        return claude_link.register()

    # ---- 학원월드 주간 급상승 영상 (모든 회원 공통, 운영자가 시트에 올림) ----
    def weekly_list(self) -> dict:
        from planner import weekly
        import time
        c = getattr(self, "_weekly_cache", None)
        if c and time.time() - c[0] < 600:
            return c[1]
        d = weekly.fetch_feed(E.HOME)
        if not d.get("offline") and d.get("items"):  # 못 받은 결과는 기억하지 않는다(코드 넣은 직후 바로 다시 받게)
            self._weekly_cache = (time.time(), d)
        return d

    def role_check_start(self) -> dict:
        """롤모델 점검 시작 (업로드 속도·평소 조회·수익 구조)."""
        from planner import rolecheck
        urls = [u for u in R.load_settings().get("role_models", []) if u.strip()]
        if not urls:
            return {"ok": False, "error": "롤모델 채널을 먼저 넣어 주세요 (설정 → 고치기)."}
        if not hasattr(self, "_rc"):
            self._rc = rolecheck.Job()
        self._rc.start(urls, E.HOME, R.load_settings())
        return {"ok": True}

    def role_check_status(self) -> dict:
        from planner import rolecheck
        if not hasattr(self, "_rc"):
            self._rc = rolecheck.Job()
        return self._rc.status(E.HOME)

    # ---- 내가 찾은 영상 (링크로 기획하기) ----
    def link_list(self) -> list:
        from planner import linkref
        return linkref.load(E.HOME)

    def link_add(self, url: str) -> dict:
        """유튜브 링크 → 평소 대비 배수까지 붙인 카드. 넣은 영상은 '내가 찾은 영상'에 남는다."""
        from planner import linkref
        try:
            return {"ok": True, "ref": linkref.add(url, E.HOME)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"영상을 읽지 못했어요. 주소를 확인하거나 잠시 뒤 다시 해 주세요. ({str(e)[:60]})"}

    def link_remove(self, vid: str) -> dict:
        from planner import linkref
        linkref.remove(E.HOME, str(vid or ""))
        return {"ok": True}

    def clipboard_link(self) -> dict:
        """방금 복사한 글이 유튜브 영상 링크면 그 주소(창으로 돌아올 때 '이 영상으로 기획할까요?'를 묻기 위해).
        유튜브 링크가 아니면 아무것도 돌려주지 않는다(다른 복사 내용은 보지도 남기지도 않음)."""
        from planner import clipboard, linkref
        try:
            t = (clipboard.read() or "").strip()
        except Exception:  # noqa: BLE001
            return {}
        if len(t) > 300:
            return {}
        vid = linkref.video_id(t)
        return {"id": vid, "url": f"https://youtu.be/{vid}"} if vid else {}

    def example_info(self, url: str) -> dict:
        """시리즈 예시 영상 미리 보기 + 찾기 방식 추천."""
        return SR.example_info(url)

    def get_rule(self) -> dict:
        """모든 시리즈에 같은 유잡스 찾는 기준을 새로 읽는다 (시리즈 편집 화면을 열 때)."""
        return {"rule": SR.rule_label(SR.base_from(SR.modes(refresh=True))), "periods": SR.PERIODS}

    def reset(self, everything: bool = False) -> dict:
        """설정 → 처음 상태로. 기본은 암호·채널·구독 리스트만, everything이면 '유잡스 기획' 폴더 전체를 휴지통으로."""
        if self.progress.get("running") or self.vprog.get("running"):
            return {"ok": False, "error": "분석이나 영상 만들기가 끝난 뒤에 해 주세요."}
        try:
            return R.reset(bool(everything))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"지우지 못했어요 ({e}). 콘봇을 껐다 켠 뒤 다시 해 주세요."}

    def open_claude(self) -> None:
        webbrowser.open("https://claude.ai/new")

    def open_claude_app(self) -> bool:
        """Claude 데스크톱 앱 열기 (콘봇 도구가 연결된 곳). 없으면 웹."""
        try:
            if sys.platform == "darwin":
                return subprocess.run(["/usr/bin/open", "-a", "Claude"], capture_output=True, timeout=15).returncode == 0 \
                    or self.open_url("https://claude.ai/new")
            if os.name == "nt":
                os.startfile("claude://")  # noqa: S606 — Claude 앱이 등록한 주소
                return True
        except Exception:  # noqa: BLE001
            pass
        return self.open_url("https://claude.ai/new")

    # ---- 나의 미래 채널 (롤모델 점검) ----
    FUTURE_PROMPT = ("콘봇 롤모델 점검으로 내 미래 채널을 그려 줘. 롤모델마다 지금 수익 구조, 타깃과 타깃의 문제, 내가 줄 가치, "
                     "운영자의 하루, 미래의 내 모습을 나에게 대입하고, 이 하루를 살 만큼 좋아하는 일인지, 돈이 생각보다 안 벌려도 괜찮은지, "
                     "이 분야에서 힘든 일이 터져도 괜찮은지 솔직하게 짚어서 콘봇에 저장해 줘.")

    def future_list(self) -> list:
        from planner import rolecheck
        return rolecheck.load_future(E.HOME)

    def future_answer(self, role: str, key: str, value: str) -> dict:
        from planner import rolecheck
        try:
            return {"ok": True, "answers": rolecheck.answer_future(E.HOME, role, key, value)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    def ask_claude_future(self) -> dict:
        """Claude 앱에 붙여 넣을 말을 복사하고 Claude 앱을 연다."""
        return {"ok": True, **self.send_to_claude(self.FUTURE_PROMPT)}

    # ---- 영상 만들기 ----
    def pick_folder(self) -> str:
        """촬영 폴더 고르기. 처음 열리는 곳은 콘봇 작업 폴더(유잡스 기획/영상작업)."""
        try:
            from planner import workdir as WD
            start = str(WD.root(self._work_settings()))
        except Exception:  # noqa: BLE001
            start = ""
        try:
            win = webview.windows[0]
            res = win.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
        except Exception:
            return ""
        return res[0] if res else ""

    @staticmethod
    def _work_settings() -> dict:
        try:
            from planner import run as R
            return R.load_settings()
        except Exception:  # noqa: BLE001
            return {}

    def new_work_folder(self) -> dict:
        """새 작업 폴더(유잡스 기획/영상작업/오늘 날짜 영상)를 만들고 열어 준다. 여기 넣으면 업데이트해도 맥이 허락을 다시 묻지 않는다."""
        try:
            from planner import workdir as WD
            d = WD.new_folder("", self._work_settings())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"작업 폴더를 만들지 못했어요 ({str(e)[:80]})"}
        self.open_folder(str(d))
        return {"ok": True, "folder": str(d), "name": d.name}

    def folder_info(self, folder: str) -> dict:
        """고른 촬영 폴더에서 이어 붙일 원본 영상과, 이미 편집한 것 같아 뺄 영상."""
        from planner import video as V
        try:
            use, skipped = V.clip_list(Path(folder))
        except OSError as e:
            return {"ok": False, "error": f"폴더를 읽지 못했어요 ({str(e)[:60]})"}
        return {"ok": True, "name": Path(folder).name, "use": [p.name for p in use], "skipped": skipped}

    def video_styles(self) -> list:
        """내가 저장한 편집 스타일(링크로 따라 만든 것)을 먼저, 그다음 기본 스타일. 첫 번째가 기본 선택."""
        from planner import video as V
        try:
            from planner import style as SY
            mine = [x["name"] for x in SY.list_styles()]
        except Exception:  # noqa: BLE001
            mine = []
        default = (self._settings_or_empty().get("edit_style") or "")
        names = mine + [x for x in V.STYLES if x not in mine]
        if default in names:
            names.remove(default)
            names.insert(0, default)
        return names

    def _settings_or_empty(self) -> dict:
        try:
            from planner import run as R
            return R.load_settings()
        except Exception:  # noqa: BLE001
            return {}

    def start_video(self, folder: str, style: str) -> dict:
        if self.vprog.get("running"):
            return {"ok": False, "error": "이미 영상을 만들고 있어요."}
        if not folder or not Path(folder).is_dir():
            return {"ok": False, "error": "촬영한 영상이 들어 있는 폴더를 먼저 골라 주세요."}
        self.vprog = {"running": True, "step": "join", "log": [], "error": None, "result": None}

        def work():
            try:
                from planner import video as V
                self.vprog["result"] = V.make(folder, style, log=self.vprog["log"].append,
                                              step=lambda k: self.vprog.__setitem__("step", k))
                kinds = self.export_nle_get()
                if kinds:  # 설정에서 고른 편집기용 파일도 함께
                    self.vprog["result"]["export"] = self.export_nle_now(folder, kinds)
            except Exception as e:
                self.vprog["error"] = str(e)[:300]
            finally:
                self.vprog["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def video_edit_load(self, folder: str) -> dict:
        from planner import video as V
        try:
            return {"ok": True, **V.load_edit(folder)}
        except Exception as e:
            return {"ok": False, "error": f"편집 정보를 찾지 못했어요. ({str(e)[:80]})"}

    def video_rerender(self, folder: str, items: list) -> dict:
        if self.vprog.get("running"):
            return {"ok": False, "error": "이미 영상을 만들고 있어요."}
        self.vprog = {"running": True, "step": "render", "log": [], "error": None, "result": None}

        def work():
            try:
                from planner import video as V
                self.vprog["result"] = V.rerender(folder, items, log=self.vprog["log"].append)
                self.vprog["step"] = "done"
            except Exception as e:
                self.vprog["error"] = str(e)[:300]
            finally:
                self.vprog["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    # ---- 배경음악(코드로 연주한 저작권 없는 음악) ----
    def bgm_list(self) -> dict:
        from planner import bgm as B
        cur = (self._settings_or_empty().get("bgm") or {})
        return {"list": B.names(), "intro": cur.get("intro") or "", "outro": cur.get("outro") or ""}

    def bgm_save(self, intro: str, outro: str) -> dict:
        from planner import bgm as B
        for x in (intro, outro):
            if x and not B.known(x):
                return {"ok": False, "error": f"없는 배경음악이에요: {x}"}
        s = R.load_settings()
        b = dict(s.get("bgm") or {})
        b.update(intro=intro or "", outro=outro or "")
        s["bgm"] = b
        R.save_settings(s)
        return {"ok": True}

    def bgm_add(self) -> dict:
        """내 음악 올리기: 음악 파일을 골라 '유잡스 기획/음악'에 복사하고 이름을 돌려준다."""
        try:
            import webview
            from planner import bgm as B
            win = webview.windows[0]
            res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                         file_types=("음악 파일 (*.mp3;*.m4a;*.wav;*.aac;*.flac;*.ogg)",))
            if not res:
                return {"ok": False, "cancel": True}
            return {"ok": True, "name": B.add_mine(res[0] if isinstance(res, (list, tuple)) else res)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"음악을 넣지 못했어요. ({str(e)[:80]})"}

    def export_nle_get(self) -> list:
        """세부 편집용 파일 설정(파이널컷·프리미어·캡컷 중 고른 것)."""
        return [k for k in (R.load_settings().get("export_nle") or []) if k in ("fcp", "premiere", "capcut")]

    def export_nle_set(self, kinds: list) -> dict:
        s = R.load_settings()
        s["export_nle"] = [k for k in (kinds or []) if k in ("fcp", "premiere", "capcut")]
        R.save_settings(s)
        return {"ok": True, "kinds": s["export_nle"]}

    def export_nle_now(self, folder: str, kinds: list) -> dict:
        """이미 만든 영상의 편집기용 파일을 지금 만들기(콘봇_완성/편집기용)."""
        try:
            from planner import nle_export as NE
            out = Path(folder)
            if out.name != "콘봇_완성":
                out = out / "콘봇_완성"
            return {"ok": True, **NE.export(str(out), [k for k in kinds if k in ("fcp", "premiere", "capcut")])}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"만들지 못했어요. ({str(e)[:120]})"}

    def my_assets(self) -> dict:
        """회원 고정 요소 목록(로고 그림·끝 화면 영상·내 효과음)."""
        try:
            from planner import myassets as MA
            return MA.listing()
        except Exception:  # noqa: BLE001
            return {}

    def my_asset_add(self, kind: str) -> dict:
        """고정 요소 올리기: 파일을 골라 '유잡스 기획/내 고정 요소'에 복사."""
        try:
            import webview
            from planner import myassets as MA
            types = {"logo": ("그림 파일 (*.png;*.jpg;*.jpeg;*.webp)",), "endcard": ("영상 파일 (*.mp4;*.mov;*.m4v)",),
                     "sfx": ("소리 파일 (*.wav;*.mp3;*.m4a;*.aac)",)}
            win = webview.windows[0]
            res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=types.get(kind, ()))
            if not res:
                return {"ok": False, "cancel": True}
            r = MA.add(kind, res[0] if isinstance(res, (list, tuple)) else res)
            return {"ok": True, **r}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"넣지 못했어요. ({str(e)[:80]})"}

    def bgm_sample(self, name: str) -> dict:
        """들어보기: 앞 15초를 작은 소리 파일(m4a)로 만들어 화면에서 바로 재생."""
        import base64
        import subprocess
        import tempfile
        from planner import bgm as B
        from planner import video as V
        try:
            d = Path(tempfile.gettempdir()) / "cornbot_bgm"
            wav = B.cached(name, d)
            m4a = d / (wav.stem + ".m4a")
            if not m4a.exists():
                subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-i", str(wav), "-t", "15", "-af", "afade=t=out:st=13:d=2",
                                "-c:a", "aac", "-b:a", "96k", str(m4a)], check=True, capture_output=True)
            return {"ok": True, "src": "data:audio/mp4;base64," + base64.b64encode(m4a.read_bytes()).decode()}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"음악을 만들지 못했어요. ({str(e)[:80]})"}

    # ---- 스토리보드: 컷마다 레퍼런스 방식 / 더 개선된 방식 사진을 보고 고른다 ----
    @staticmethod
    def _board_view(res: dict) -> dict:
        from planner import thumbnail as TH
        cuts = []
        for c in res.get("cuts") or []:
            x = {k: c.get(k) for k in ("key", "label", "time", "line", "choice", "why")}
            for k in ("ref_img", "plus_img"):
                try:
                    x[k] = TH.data_url(Path(c[k]), 560)
                except Exception:  # noqa: BLE001
                    x[k] = ""
            cuts.append(x)
        return {"cuts": cuts, "made": res.get("made", "")}

    def storyboard_get(self, folder: str) -> dict:
        f = Path(folder) / "작업" / "스토리보드" / "storyboard.json"
        if not f.exists():
            return {"ok": True, "cuts": []}
        try:
            return {"ok": True, **self._board_view(json.loads(f.read_text(encoding="utf-8")))}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"스토리보드를 읽지 못했어요. ({str(e)[:80]})"}

    def storyboard_make(self, folder: str) -> dict:
        if self.vprog.get("running"):
            return {"ok": False, "error": "이미 영상을 만들고 있어요. 끝난 뒤에 눌러 주세요."}
        self.vprog = {"running": True, "step": "board", "log": [], "error": None, "result": None}

        def work():
            try:
                from planner import video as V
                V.storyboard(folder, log=self.vprog["log"].append)
                self.vprog["step"] = "board_done"
            except Exception as e:
                self.vprog["error"] = str(e)[:300]
            finally:
                self.vprog["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def storyboard_choose(self, folder: str, key: str, choice: str) -> dict:
        from planner import video as V
        try:
            return {"ok": True, "board": V.board_choose(folder, key, choice)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:120]}

    def video_progress(self) -> dict:
        p = dict(self.vprog)
        p["log"] = p["log"][-4:]
        return p

    # ---- 업데이트 ----
    def check_update(self) -> dict:
        try:
            return U.check()
        except Exception as e:
            return {"available": False, "error": str(e)[:120], "current": VERSION}

    def do_update(self) -> dict:
        try:
            U.apply()
        except Exception as e:
            if str(e).startswith("콘봇을"):  # 회원이 할 일을 알려 주는 안내는 그대로
                return {"ok": False, "error": str(e)}
            return {"ok": False, "error": f"업데이트를 받지 못했어요. 인터넷 연결을 확인해 주세요. ({str(e)[:80]})"}
        threading.Timer(0.6, lambda: os._exit(0)).start()
        return {"ok": True}

    # ---- 열기 ----
    def open_folder(self, folder: str) -> bool:
        """폴더 열기. 실제로 열렸는지(명령이 성공했는지) 돌려준다."""
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin":
                return subprocess.run(["/usr/bin/open", folder], capture_output=True, timeout=15).returncode == 0
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
                return True
            return subprocess.run(["xdg-open", folder], capture_output=True, timeout=15).returncode == 0
        except Exception:  # noqa: BLE001
            return False

    def open_url(self, url: str) -> bool:
        """기본 브라우저로 열기. 맥은 'open' 명령(파이썬 기본 방식은 자동화 권한에 막힐 수 있음)."""
        if not str(url).startswith(("http://", "https://")):
            return False
        try:
            if sys.platform == "darwin":
                return subprocess.run(["/usr/bin/open", url], capture_output=True, timeout=15).returncode == 0
            if os.name == "nt":
                os.startfile(url)  # type: ignore[attr-defined]
                return True
            return bool(webbrowser.open(url))
        except Exception:  # noqa: BLE001
            return False


WEBVIEW2_ID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _has_webview2() -> bool:
    import winreg  # type: ignore
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
    ]
    for root, key in keys:
        try:
            with winreg.OpenKey(root, key) as k:
                v, _ = winreg.QueryValueEx(k, "pv")
                if v and v != "0.0.0.0":
                    return True
        except OSError:
            pass
    return False


def ensure_webview2() -> None:
    """윈도우: 화면을 그리는 WebView2가 없으면 앱에 든 설치기로 조용히 깔아 둔다(회원이 따로 할 일 없음)."""
    if os.name != "nt":
        return
    try:
        if _has_webview2():
            return
        setup = BASE / "bin" / "MicrosoftEdgeWebview2Setup.exe"
        if setup.exists():
            subprocess.run([str(setup), "/silent", "/install"], timeout=600)
    except Exception:
        pass


def selftest(out: str) -> None:
    """빌드 서버에서 실제 앱으로 돌려 보는 점검. 결과를 파일로 남긴다."""
    import platform
    import ssl
    rep = {"version": VERSION, "platform": platform.platform(), "python": sys.version.split()[0], "base": str(BASE),
           "ui_exists": UI.exists(), "openssl": ssl.OPENSSL_VERSION}
    try:
        import certifi
        rep["certifi"] = certifi.where()
        rep["certifi_exists"] = Path(certifi.where()).exists()
    except Exception as e:
        rep["certifi"] = f"ERR {e}"
    try:
        from planner import gate
        try:  # 문지기에 닿는지만 본다: 없는 코드를 보내 '맞지 않아요' 답이 오면 정상
            gate._get({"a": "login", "code": "YJ-SELF-TEST"})
            rep["sheet_ok"] = False
        except gate.Denied:
            rep["sheet_ok"] = True
    except Exception as e:
        rep["access_error"] = f"{type(e).__name__}: {e}"
    try:
        from planner import net
        rep["deno"] = net.bundled_deno()
        if rep["deno"]:
            rep["deno_version"] = subprocess.run([rep["deno"], "--version"], capture_output=True, text=True,
                                                 timeout=30).stdout.splitlines()[0]
        import yt_dlp
        rep["yt_dlp"] = yt_dlp.version.__version__
    except Exception as e:
        rep["tools_error"] = f"{type(e).__name__}: {e}"
    try:
        import truststore  # noqa: F401
        rep["system_certificates"] = True
    except Exception as e:
        rep["system_certificates"] = f"ERR {e}"
    try:  # 유튜브 채널 목록 읽기(실제 수집 경로). 서버 컴퓨터는 유튜브가 막을 수 있어 참고용.
        from planner import collect
        ch, vids = collect.channel_videos("https://www.youtube.com/@유튜브-잡스", 5)
        rep["youtube_channel"] = f"ok {ch.get('name')} {len(vids)}편, 첫 영상 업로드일 {vids[0].upload_date if vids else None}"
    except Exception as e:
        rep["youtube_channel"] = f"ERR {type(e).__name__}: {str(e)[:200]}"
    try:  # 영상 만들기 도구가 앱 안에 들어 있는지
        from planner import video as V
        ff = V.ffmpeg()
        rep["ffmpeg"] = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=30).stdout.split("\n")[0]
        import faster_whisper
        import ctranslate2
        rep["whisper"] = f"{faster_whisper.__version__} / ct2 {ctranslate2.__version__}"
    except Exception as e:
        rep["video_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    try:  # Claude 앱이 부르는 도구 통로(--mcp)가 이 앱에서 실제로 열리는지
        from planner import mcp_server
        cmd = [sys.executable, "--mcp"] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve()), "--mcp"]
        rep["mcp"] = mcp_server.probe(cmd)
        from planner import claude_link
        rep["claude_config"] = claude_link.config_paths()[0].as_posix() if claude_link.config_paths() else ""
    except Exception as e:
        rep["mcp"] = f"ERR {type(e).__name__}: {str(e)[:200]}"
    try:  # 복사 버튼이 실제로 복사하는지: 한글 긴 글을 복사하고 다시 읽어 비교(맥은 LANG 없는 Finder 실행처럼)
        from planner import clipboard
        os.environ.pop("LANG", None)
        os.environ.pop("LC_ALL", None)
        sample = "콘봇 복사 점검 ✓ 한글·영어 mixed\n" + "가나다라마바사 " * 3000
        ok = clipboard.copy(sample)
        back = clipboard.read()
        rep["clipboard"] = f"ok {len(sample)}자" if ok else f"ERR 다시 읽은 글 {len(back)}자: {back[:40]!r}"
    except Exception as e:
        rep["clipboard"] = f"ERR {type(e).__name__}: {str(e)[:200]}"
    try:  # 받아쓰기 라이브러리처럼 도우미 프로세스를 띄워도 콘봇 창이 하나 더 열리지 않는지
        import multiprocessing as mp
        import time as _t
        if R.WINDOW.exists():
            R.WINDOW.unlink()
        lock = mp.get_context("spawn").Lock()  # 맥·윈도우에서 도우미(resource tracker 등)를 띄울 수 있다
        _t.sleep(6)
        other = False
        if R.WINDOW.exists():
            other = json.loads(R.WINDOW.read_text(encoding="utf-8")).get("pid") != os.getpid()
        rep["helper_window"] = "FAIL 창이 하나 더 열림" if other else "ok"
        del lock
    except Exception as e:  # noqa: BLE001
        rep["helper_window"] = f"ok (도우미 없음: {type(e).__name__})"
    Path(out).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")


def _crash_log() -> None:
    """콘봇이 갑자기 꺼질 때(파이썬 밖에서 터지는 오류 포함) 어디서 멈췄는지 남긴다: '유잡스 기획/기록/콘봇_오류.log'.
    (261204 대표 점검: 기획 중 '예기치 않게 종료'됐는데 원인을 알 수 없었다)"""
    try:
        import faulthandler
        import time as _t
        d = E.HOME / "기록"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "콘봇_오류.log"
        if f.exists() and f.stat().st_size > 2_000_000:
            f.write_text("", encoding="utf-8")
        fh = open(f, "a", encoding="utf-8")  # noqa: SIM115 — 꺼질 때까지 열어 둔다
        fh.write(f"\n=== 콘봇 시작 {_t.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} ===\n")
        fh.flush()
        faulthandler.enable(file=fh, all_threads=True)
        import threading

        def _hook(a):  # 뒤에서 도는 작업의 파이썬 오류도 남긴다
            import traceback
            fh.write(f"[{_t.strftime('%H:%M:%S')}] thread {a.thread.name if a.thread else '?'}:\n")
            traceback.print_exception(a.exc_type, a.exc_value, a.exc_traceback, file=fh)
            fh.flush()
        threading.excepthook = _hook
    except Exception:  # noqa: BLE001
        pass


def main():
    from planner import net
    net.use_system_certificates()
    _crash_log()
    for a in sys.argv[1:]:
        if a.startswith("--selftest="):
            selftest(a.split("=", 1)[1])
            return
    ensure_webview2()
    api = Api()
    from planner import claude_link
    api.link_result = claude_link.auto()
    win = webview.create_window(APP_NAME, str(UI), js_api=api, width=1100, height=780, min_size=(900, 640))
    import atexit
    win.events.shown += lambda *a: R.mark_window(True)  # Claude의 '콘봇 창 열기'가 창이 떴는지 확인하는 표시
    win.events.closed += lambda *a: R.mark_window(False)
    atexit.register(R.mark_window, False)
    webview.start()


if __name__ == "__main__":
    main()
