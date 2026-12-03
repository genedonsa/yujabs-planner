"""세부 편집용 파일 내보내기(대표 요청 261203): 콘봇이 만든 편집을 회원이 파이널컷·프리미어·캡컷에서 이어서 고칠 수 있게.
- 파이널컷: FCPXML 1.10 (파일 → 가져오기 → XML). 촬영본 컷 순서대로 + 자료·그래픽은 위 트랙에 붙은 클립
- 프리미어: XML(Final Cut Pro 7 XML, 파일 → 가져오기). 비디오 1번 트랙 촬영본 컷, 2번 트랙 자료·그래픽, 오디오 1번 트랙
- 캡컷: 캡컷은 다른 편집기 프로젝트 파일을 불러오지 못한다(캡컷 도움말). 그래서 바로 쓸 수 있는 묶음으로 준다:
  컷만 한 영상(자막·그래픽 없음) + 자막.srt(캡컷 '자막 가져오기') + 그래픽·자료 파일 + 넣을 시간표.
세 가지 모두 자막.srt를 함께 둔다(파이널컷·프리미어도 자막 파일 가져오기로 넣는다). 효과음·배경음악은 완성본에만 들어간다."""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from xml.sax.saxutils import escape

KINDS = {"fcp": "파이널컷", "premiere": "프리미어", "capcut": "캡컷"}


def _fr(t: float, fps: int) -> int:
    return int(round(float(t) * fps))


def _rt(frames: int, fps: int) -> str:
    return f"{frames * 100}/{fps * 100}s" if frames else "0s"


def timeline(d: dict, ins: list[dict]) -> tuple[list[dict], list[dict]]:
    """edit.json(촬영본 구간·멈춤) → 주 트랙 클립 [{src_in, src_out, at}], 위 트랙 클립 [{file, at, dur, start}]."""
    holds = sorted((float(T), float(D)) for T, D in (d.get("holds") or []))
    main, acc = [], 0.0
    for a, b in d["intervals"]:
        a, b = float(a), float(b)
        # 멈춤이 이 구간 안에 있으면 그 자리에서 나눈다(멈춘 동안은 자료만)
        pieces, s = [], a
        for T, D in holds:
            cut_src = a + (T - acc)
            if acc < T < acc + (b - a) - 1e-6:
                pieces.append((s, cut_src))
                s = cut_src
        pieces.append((s, b))
        for p0, p1 in pieces:
            main.append({"src_in": p0, "src_out": p1, "cut_at": acc + (p0 - a)})
        acc += b - a
    for m in main:  # 멈춤 자리 뒤에서 시작하는 컷은 멈춘 길이만큼 뒤로
        m["at"] = m["cut_at"] + sum(D for T, D in holds if m["cut_at"] >= T - 1e-6)
    over = [{"file": x["file"], "at": float(x["at"]), "dur": float(x["dur"]), "start": float(x.get("start") or 0),
             "hold": bool(x.get("hold")), "kind": x.get("kind") or "full"}
            for x in ins if x.get("file") and Path(x["file"]).exists()]
    return main, over


def fcpxml(src: Path, main: list[dict], over: list[dict], fps: int, name: str) -> str:
    assets = {str(src): "r2"}
    for o in over:
        assets.setdefault(o["file"], f"r{len(assets) + 2}")
    total = max([_fr(m["at"] + m["src_out"] - m["src_in"], fps) for m in main] + [_fr(o["at"] + o["dur"], fps) for o in over] + [1])
    res = [f'<format id="r1" name="FFVideoFormat1080p{fps}" frameDuration="{_rt(1, fps)}" width="1920" height="1080"/>']
    for f, rid in assets.items():
        p = Path(f)
        still = p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        res.append(f'<asset id="{rid}" name="{escape(p.stem)}" start="0s" hasVideo="1" hasAudio="{0 if still else 1}" format="r1">'
                   f'<media-rep kind="original-media" src="{escape(p.resolve().as_uri())}"/></asset>')
    spine = []
    pos = 0
    for m in main:
        at = _fr(m["at"], fps)
        if at > pos:  # 멈춤 자리: 말을 멈추고 보여 주는 자료를 주 트랙에(없으면 빈칸)
            h = next((o for o in over if o["hold"] and abs(_fr(o["at"], fps) - pos) <= 2 and not o.get("_done")), None)
            if h is not None:
                spine.append(f'<asset-clip ref="{assets[h["file"]]}" offset="{_rt(pos, fps)}" name="{escape(Path(h["file"]).stem)}" '
                             f'start="{_rt(_fr(h["start"], fps), fps)}" duration="{_rt(at - pos, fps)}"/>')
                h["_done"] = True
            else:
                spine.append(f'<gap name="멈춤" offset="{_rt(pos, fps)}" duration="{_rt(at - pos, fps)}" start="0s"/>')
            pos = at
        dur = max(1, _fr(m["src_out"], fps) - _fr(m["src_in"], fps))
        conn = []
        for o in over:  # 이 컷과 겹치는 자료는 이 클립에 붙인다(lane 1)
            oa = _fr(o["at"], fps)
            if pos <= oa < pos + dur and not o["hold"] and not o.get("_done"):
                off = _fr(m["src_in"], fps) + (oa - pos)
                conn.append(f'<asset-clip ref="{assets[o["file"]]}" lane="1" offset="{_rt(off, fps)}" name="{escape(Path(o["file"]).stem)}" '
                            f'start="{_rt(_fr(o["start"], fps), fps)}" duration="{_rt(_fr(o["dur"], fps), fps)}"/>')
                o["_done"] = True
        spine.append(f'<asset-clip ref="r2" offset="{_rt(pos, fps)}" name="촬영본" start="{_rt(_fr(m["src_in"], fps), fps)}" '
                     f'duration="{_rt(dur, fps)}" tcFormat="NDF">{"".join(conn)}</asset-clip>')
        pos += dur
    for o in over:  # 어느 컷에도 못 붙은 자료(영상 끝 뒤 등)
        if not o.get("_done"):
            spine.append(f'<asset-clip ref="{assets[o["file"]]}" offset="{_rt(_fr(o["at"], fps), fps)}" name="{escape(Path(o["file"]).stem)}" '
                         f'start="{_rt(_fr(o["start"], fps), fps)}" duration="{_rt(_fr(o["dur"], fps), fps)}"/>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.10">\n<resources>' + "".join(res) +
            f'</resources>\n<library><event name="콘봇"><project name="{escape(name)}"><sequence format="r1" duration="{_rt(total, fps)}" '
            f'tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k"><spine>' + "".join(spine) +
            '</spine></sequence></project></event></library>\n</fcpxml>\n')


def xmeml(src: Path, main: list[dict], over: list[dict], fps: int, name: str) -> str:
    """Final Cut Pro 7 XML — 프리미어 프로가 그대로 불러온다."""
    rate = f"<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>"
    files: dict[str, str] = {}

    def fileref(f: str) -> str:
        p = Path(f)
        if f in files:
            return f'<file id="{files[f]}"/>'
        files[f] = f"file-{len(files) + 1}"
        still = p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        media = "<media><video/>" + ("" if still else "<audio><channelcount>2</channelcount></audio>") + "</media>"
        return (f'<file id="{files[f]}"><name>{escape(p.name)}</name><pathurl>{escape(p.resolve().as_uri())}</pathurl>{rate}{media}</file>')

    v1, a1, v2 = [], [], []
    for k, m in enumerate(main):
        st, en = _fr(m["at"], fps), _fr(m["at"], fps) + max(1, _fr(m["src_out"], fps) - _fr(m["src_in"], fps))
        clip = (f'<name>촬영본</name><duration>{en - st}</duration>{rate}<start>{st}</start><end>{en}</end>'
                f'<in>{_fr(m["src_in"], fps)}</in><out>{_fr(m["src_in"], fps) + en - st}</out>{fileref(str(src))}')
        v1.append(f'<clipitem id="v1-{k}">{clip}</clipitem>')
        a1.append(f'<clipitem id="a1-{k}">{clip}<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack></clipitem>')
    for k, o in enumerate(over):
        st = _fr(o["at"], fps)
        en = st + _fr(o["dur"], fps)
        v2.append(f'<clipitem id="v2-{k}"><name>{escape(Path(o["file"]).stem)}</name><duration>{en - st}</duration>{rate}'
                  f'<start>{st}</start><end>{en}</end><in>{_fr(o["start"], fps)}</in><out>{_fr(o["start"], fps) + en - st}</out>'
                  f'{fileref(o["file"])}</clipitem>')
    total = max([_fr(m["at"], fps) + _fr(m["src_out"] - m["src_in"], fps) for m in main] + [1])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5"><sequence id="seq-1">'
            f'<name>{escape(name)}</name><duration>{total}</duration>{rate}<media>'
            f'<video><format><samplecharacteristics>{rate}<width>1920</width><height>1080</height></samplecharacteristics></format>'
            f'<track>{"".join(v1)}</track><track>{"".join(v2)}</track></video>'
            f'<audio><track>{"".join(a1)}</track></audio></media></sequence></xmeml>\n')


def export(out_folder: str | Path, kinds: list[str], log=lambda m: None) -> dict:
    """완성본 폴더(콘봇_완성)에 '편집기용' 폴더를 만들고 고른 편집기 파일을 넣는다."""
    from . import video as V
    out = Path(out_folder)
    work = out / "작업"
    d = json.loads((work / "edit.json").read_text(encoding="utf-8"))
    st, look = V.resolve(d["style"])
    look = V.apply_board(look, d.get("board"))
    ins, _ = V.plan_inserts(d, look, out.parent, [])
    try:  # 모션그래픽은 그려 둔 영상 파일로
        ins = V.render_mg(ins, work, V.out_fps(Path(d["source"])), log, mg_look=(look or {}).get("mg"))
    except Exception:  # noqa: BLE001
        ins = [x for x in ins if x.get("kind") != "mg"]
    holds = [tuple(h) for h in d.get("holds") or []]
    if holds:
        ins = V.apply_holds(holds, [], [], ins, [])[2]
    src = Path(d["source"])
    fps = V.out_fps(src)
    main, over = timeline(d, ins)
    dst = out / "편집기용"
    dst.mkdir(exist_ok=True)
    name = out.parent.name
    made = []
    srt = out / "자막.srt"
    if srt.exists():
        shutil.copy2(srt, dst / "자막.srt")
    if "fcp" in kinds:
        (dst / f"{name}_파이널컷.fcpxml").write_text(fcpxml(src, main, [dict(o) for o in over], fps, name), encoding="utf-8")
        made.append("파이널컷")
    if "premiere" in kinds:
        (dst / f"{name}_프리미어.xml").write_text(xmeml(src, main, over, fps, name), encoding="utf-8")
        made.append("프리미어")
    if "capcut" in kinds:
        cc = dst / "캡컷용"
        (cc / "그래픽·자료").mkdir(parents=True, exist_ok=True)
        cut = work / "잘린영상_멈춤.mp4" if (work / "잘린영상_멈춤.mp4").exists() else work / "잘린영상.mp4"
        if cut.exists():
            shutil.copy2(cut, cc / "1_컷편집본(자막없음).mp4")
        rows = []
        for k, o in enumerate(over, 1):
            p = Path(o["file"])
            nm = f"{k:02d}_{p.name}"
            shutil.copy2(p, cc / "그래픽·자료" / nm)
            rows.append([f"{int(o['at'] // 60)}:{o['at'] % 60:05.2f}", f"{o['dur']:.2f}", nm, "말 멈추고 보여 주기" if o["hold"] else "위에 겹치기"])
        with open(cc / "2_넣을_시간표.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["시작(분:초)", "길이(초)", "파일", "방법"])
            w.writerows(rows)
        if srt.exists():
            shutil.copy2(srt, cc / "3_자막.srt")
        (cc / "읽어 주세요.txt").write_text(
            "캡컷은 다른 편집기 프로젝트 파일을 불러오지 못해서, 바로 쓸 수 있게 나눠 드려요.\n"
            "1) '1_컷편집본(자막없음).mp4'를 캡컷에 올리세요(컷편집이 끝난 말하는 장면).\n"
            "2) '2_넣을_시간표.csv'의 시간에 '그래픽·자료' 폴더 파일을 위 트랙에 올리세요.\n"
            "3) 자막 → 자막 가져오기(파일)로 '3_자막.srt'를 넣으세요.\n"
            "효과음·배경음악은 완성본(최종.mp4)에만 들어 있어요.\n", encoding="utf-8")
        made.append("캡컷")
    (dst / "읽어 주세요.txt").write_text(
        "세부 편집용 파일이에요(최종.mp4는 그대로 두세요).\n"
        "- 파이널컷: 파일 → 가져오기 → XML에서 .fcpxml을 고르세요. 자막은 파일 → 가져오기 → 자막에서 자막.srt.\n"
        "- 프리미어: 파일 → 가져오기에서 .xml을 고르세요. 자막은 자막.srt를 가져와 타임라인에 끌어 놓으세요.\n"
        "- 캡컷: '캡컷용' 폴더의 '읽어 주세요'를 보세요.\n"
        "촬영본·자료 파일을 옮기거나 이름을 바꾸면 편집기가 파일을 못 찾아요(그때는 다시 연결하세요).\n"
        "효과음·배경음악·강조 자막 모양은 편집기 파일에 들어가지 않아요(완성본에만).\n", encoding="utf-8")
    return {"folder": str(dst), "made": made, "clips": len(main), "overlays": len(over)}
