"""콘봇 MCP 서버: 회원의 Claude 데스크톱 앱이 회원 컴퓨터의 콘봇을 '도구'로 쓰게 한다.

Claude 앱이 `CornBot --mcp`를 실행하고, 표준입출력으로 JSON-RPC(한 줄에 메시지 하나)를 주고받는다.
기획안·대본은 회원 본인의 Claude가 쓰고, 콘봇은 유튜브 수집·자료 만들기·저장·영상 편집을 맡는다.
외부 패키지 없이 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import json
import re
import os
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import series as SR

PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]

# 자세한 사용법(노하우)은 앱에 넣지 않는다: 회원 코드 확인 뒤 문지기에서 받아 cornbot_status의 how_to_use로 준다.
INSTRUCTIONS = """콘봇은 유잡스 커뮤니티 회원의 컴퓨터에 깔린 유튜브 기획·편집 도우미예요. 회원은 왕초보이니 쉬운 말로, 짧게 안내하세요.
무엇을 하든 먼저 cornbot_status를 부르고, 결과의 how_to_use(자세한 사용법)를 그대로 따르세요.
회원 확인이 안 됐으면 open_cornbot_window로 콘봇 창을 열고 '학원월드에서 받은 회원 코드를 콘봇 창에 넣어 주세요'라고 안내하세요. 코드를 대화창에 받지 마세요.
"""


FLOW_HINT = ("\n\n새 기획 흐름(우선): 회원이 콘봇 화면에서 '다 봤어요'를 누르고 'get_planning_material(stage why)로 잘된 이유부터'라고 부탁하면, "
             "get_planning_material(video, stage='why') → save_why → wait_member 반복(회원 아이디어가 오면 save_idea_check, '기획안 만들기'가 오면 save_plan) 순서로 한 대화에서 끝까지 하세요. "
             "회원에게 대화창에서 따로 묻지 말고(아이디어는 콘봇 화면에서 받아요), 기다리는 동안은 아무 말 없이 wait_member를 다시 부르세요.")


def _instructions() -> str:
    """받아 둔 자세한 사용법이 있으면 그것을, 없으면 짧은 안내를."""
    try:
        from .engine import HOME
        from .gate import unseal
        t = unseal((HOME / "회원자료" / "mcp_instructions.md").read_bytes())
        return (t if len(t) > 200 else INSTRUCTIONS) + FLOW_HINT
    except (OSError, UnicodeDecodeError):
        return INSTRUCTIONS + FLOW_HINT


def _o(props: dict, req: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": req or []}


S = {"type": "string"}
ROLE_COACH_SHORT = "이 숫자로 회원과 함께 이 분야의 사업성을 따져 주세요(결정은 회원이 해요). 숫자는 설명란에서 추정한 것이라 실제 매출이 아니에요."
NO_REFS = ("분석은 끝났지만 최근 7일 안에 기준(조회 1만·평소의 3배)을 넘은 영상이 아직 없어요. "
           "list_weekly_videos의 급상승 영상(W1…)으로 기획하거나, 며칠 뒤 다시 분석하거나, 롤모델 채널을 더 넣어 보세요.")

TOOLS = [
    {"name": "cornbot_status", "description": "콘봇 상태와 자세한 사용법(how_to_use): 버전, 회원 확인 여부, 내 채널·롤모델 설정, 마지막 분석 날짜, 레퍼런스·주간 게시글·기획안 개수.",
     "inputSchema": _o({})},
    {"name": "open_cornbot_window", "description": "회원 화면에 콘봇 창을 연다. 회원 코드 입력이나 화면 확인이 필요할 때.", "inputSchema": _o({})},
    {"name": "update_profile", "description": "내 채널·롤모델 채널·내 시청자와 상품·좋아하는 일·잘하는 일·주당 시간을 바꾼다. 주소는 https://www.youtube.com/@… 형식.",
     "inputSchema": _o({"my_channel": S, "role_models": {"type": "array", "items": S}, "audience": S,
                        "likes": {"type": "string", "description": "좋아하는 일 (오래 해도 안 지치는 일)"},
                        "strengths": {"type": "string", "description": "잘하는 일 (남보다 잘하거나 성과·경력이 있는 일)"},
                        "hours": {"type": "string", "description": "일주일에 유튜브에 쓸 수 있는 시간 (예: 주 10시간)"},
                        "sign_off": {"type": "string", "description": "내 끝인사: 모든 대본의 마지막 문장 (예: 모두 부자 되세요. 감사합니다.)"}})},
    {"name": "list_series", "description": "회원의 시리즈(이름·한 줄 설명·영상 기간·예시 영상·소재 채널·검색어)와 고를 수 있는 기간, 모든 시리즈에 같은 유잡스 찾는 기준.",
     "inputSchema": _o({})},
    {"name": "edit_series", "description": "시리즈 하나만 더하기·고치기·지우기(회원이 '시리즈 추가해 줘', '이 시리즈에 이 영상도 참고해 줘', '시리즈 이름 바꿔 줘', '시리즈 지워 줘'라고 할 때). action 'add'|'update'|'delete'. add·update는 series {name, who(누가 보나요 — 예: 회사 다니며 부업을 고민하는 30~40대), source(어떤 원본 영상을 가져오나요 — 예: 해외 AI 석학·창업자 인터뷰), action(보고 나서 시청자가 바로 해 볼 행동 하나, '~하기'로 — 예: 이번 주에 AI 부업 하나 시험해 보기), days(7|30|90), examples:[유튜브 영상 주소 1~10, 3개 이상 권장], keywords:[]}. 새 시리즈는 who·source·action을 회원에게 물어서 채워요(한 줄 설명은 콘봇이 이 셋으로 만들어요). update는 바꿀 칸만 보내도 돼요, update·delete는 name(지금 이름). update로 이름을 바꾸면 지난 분석에서 찾은 영상도 새 이름으로 옮겨요. 지우면 그 시리즈로 찾은 영상도 목록에서 빠지고 기획안은 남아요. 지우기 전에 회원에게 한 번 확인하세요. 더하거나 참고 영상을 바꿨으면 start_analysis로 다시 찾아야 새 레퍼런스가 나와요.",
     "inputSchema": _o({"action": S, "name": S, "series": {"type": "object"}}, ["action"])},
    {"name": "series_keywords", "description": "시리즈 검색어 늘리기. 그 시리즈의 예시 영상(썸네일 사진·제목·태그·해시태그·자막에 자주 나온 말)과 콘봇이 자동으로 만든 검색어를 준다. 썸네일 글자와 썸네일 인물(유명한 사람이면 이름), 제목·자막의 핵심 주제를 보고 유튜브에서 비슷한 영상을 찾을 짧은 검색어(2~5단어, 원본 언어와 한국어 섞어) 6~10개를 만들어 edit_series(action 'update', name, series {keywords:[...]})로 저장한다. 자동 검색어와 겹치는 말은 빼고, 너무 넓은 말('AI', 'money')만 단독으로 쓰지 않는다.",
     "inputSchema": _o({"name": S}, ["name"])},
    {"name": "script_frame", "description": "대본 틀(말하는 방식) 만들기·저장. 레퍼런스 영상은 '무슨 내용'만 맡고, '어떻게 말할지'(인트로 문장 패턴·공감 끄는 법·근거 놓는 순서·전환 문장·마무리)는 시리즈마다 회원이 고른 '대본 틀 영상'에서 배운다. card 없이 부르면 틀 영상(없으면 회원 채널 인기 영상)의 자막과 '틀 카드' 쓰는 법을 준다. 카드를 다 쓰면 같은 series로 card를 넣어 다시 불러 저장한다. series를 비우면 시리즈 없는 영상에 쓰는 기본 틀. get_planning_material이 '대본 틀이 없어요'라고 하면 먼저 이걸 하세요.",
     "inputSchema": _o({"series": S, "card": {"type": "string", "description": "완성한 틀 카드(마크다운). 넣으면 저장한다"}}, [])},
    {"name": "similar_videos", "description": "같은 소재 조합의 다른 영상(최근 1년, 조회수 순 10편). 기획안 '원본은 왜 떴나'에서 ★를 붙이기 전에 빼 보기 근거로 쓴다: 다른 사람·채널도 같은 조합으로 많이 봤다면 ★는 '누가'가 아니라 '무엇'(검증된 소재 조합). query는 핵심 소재 조합 2~4단어(예: '치매 계란 전문의', '코스트코 와인').",
     "inputSchema": _o({"query": S}, ["query"])},
    {"name": "manage_edit_style", "description": "편집 스타일 이름 바꾸기·지우기. action 'rename'(name→new_name) | 'delete'(name, 회원에게 먼저 확인. 폴더는 휴지통으로 가서 되살릴 수 있어요). 기본 스타일('유잡스 기본'·'깔끔 자막')은 못 바꿔요.",
     "inputSchema": _o({"action": S, "name": S, "new_name": S}, ["action", "name"])},
    {"name": "remove_role_model", "description": "롤모델 하나 빼기(주소·이름·@핸들). 설정, 지난 점검 결과, 그 롤모델로 그린 미래 채널까지 같이 빠져요. 회원에게 먼저 확인하세요.",
     "inputSchema": _o({"role": S}, ["role"])},
    {"name": "save_series", "description": "회원의 시리즈 목록을 통째로 저장한다(최대 6개). 바꾸기 전에 list_series로 지금 목록을 읽고, 바꾼 목록 전체를 보낸다. 다음 분석부터 적용.",
     "inputSchema": _o({"series": {"type": "array", "items": _o({
         "name": S, "desc": {"type": "string", "description": "한 줄 설명"},
         "days": {"type": "integer", "description": "찾을 영상이 올라온 기간: 7(최근 1주)·30(최근 1달)·90(최근 3달). 예시 영상이 오래됐으면 90"},
         "examples": {"type": "array", "items": S, "description": "소재로 쓰고 싶은 원본 영상 주소 1~10개(많을수록 더 많이 찾아요)(회원이 만든 영상 말고 재료가 될 영상). 콘봇이 이런 영상을 더 찾는다"},
         "channels": {"type": "array", "items": S, "description": "이 시리즈 소재가 자주 나오는 유튜브 채널 주소"},
         "keywords": {"type": "array", "items": S, "description": "검색어. 해외 소재면 영어"}}, ["name"])}}, ["series"])},
    {"name": "check_role_models", "description": "롤모델 점검: 롤모델마다 운영 기간·최근 4주 업로드(주 몇 편)·평소 조회수·잘된 영상·설명란으로 본 수익 구조·시청자 댓글·유잡스 정리 내용, 그리고 회원의 좋아하는 일·잘하는 일·주당 시간·경험. how_to_use대로 회원에게 대입한 '나의 미래 채널'을 그려 save_future_me로 저장한다. 처음엔 1~3분 걸려서 '점검 중'이 오면 1분 뒤 다시 부른다.",
     "inputSchema": _o({"refresh": {"type": "boolean", "description": "지난 점검을 무시하고 새로 점검"}})},
    {"name": "save_future_me", "description": "롤모델 하나를 기준으로 그린 '나의 미래 채널'을 콘봇 '롤모델 점검' 화면에 저장한다(같은 롤모델이면 바꿔 끼움). 형식은 check_role_models의 how_to_use를 따른다.",
     "inputSchema": _o({"report": {"type": "object", "description": "role(기준 롤모델 이름), earn{headline[{label,value,source}], streams[{name,how,amount,amount_note,weight}], takeaway, sources[{title,url}]}, my_steps[{title,when,condition,income,first}], future{title,day_title,basis,grow[{label,now,then}], week{hours,parts[{label,hours}],note}, day[{time,tag:job|channel|money|rest,text,why}]}, hard_times[{when,event,evidence,do,why_happy,ask}], fit[{q,read,try}], me_channel{...}, target, problems[], value[], money[], day[], calling, roadmap[], questions[], basis"}}, ["report"])},
    {"name": "start_analysis", "description": "내 시리즈(예시 영상·소재 채널·검색어) 기준으로 최근 평소보다 터진 영상(레퍼런스)과 소재 채널을 새로 찾기 시작한다. 시리즈 소재가 없으면 롤모델 제목 키워드로 찾는다. 몇 분 걸린다. series(시리즈 이름)를 주면 '이 시리즈 더 찾기': 그 시리즈만 검색어를 늘려 더 깊게 찾고 다른 시리즈는 그대로 둔다(회원이 '○○ 시리즈 영상 더 찾아 줘'라고 할 때).",
     "inputSchema": _o({"series": S})},
    {"name": "analysis_status", "description": "start_analysis 진행 상황. 끝나면 레퍼런스 개수를 알려 준다.", "inputSchema": _o({})},
    {"name": "list_references", "description": "마지막 분석의 레퍼런스 영상 목록(R1, R2…). 평소 대비 배수가 높은 순.",
     "inputSchema": _o({"format": {"type": "string", "description": "시리즈 이름으로 거르기(선택)"}, "limit": {"type": "integer"}})},
    {"name": "list_benchmark_channels", "description": "레퍼런스 찾는 범위: 분석에서 찾은 소재 채널과 검색어(search_mode: series=시리즈 소재로 찾음, role=롤모델 키워드로 찾음).", "inputSchema": _o({})},
    {"name": "change_keywords", "description": "레퍼런스 검색 키워드를 더하거나 뺀다. 다음 분석부터 적용.",
     "inputSchema": _o({"add": {"type": "array", "items": S}, "remove": {"type": "array", "items": S}})},
    {"name": "add_benchmark_channel", "description": "소재 채널(구독 리스트)을 직접 추가한다(채널 주소).", "inputSchema": _o({"url": S}, ["url"])},
    {"name": "list_weekly_videos", "description": "이번 주 학원월드 '급상승 영상' 목록(W1, W2…)과 대표가 쓴 분석. 모든 회원에게 같은 목록.", "inputSchema": _o({})},
    {"name": "get_planning_material", "description": "영상 1편의 기획 자료(기획안 작성 지시문 + 내 채널·경험 + 원본 자막·댓글 + 게시글 분석). video는 'R3', 'W2' 또는 유튜브 주소.",
     "inputSchema": _o({"video": S, "my_story": {"type": "string", "description": "회원 본인의 이야기. 먼저 회원에게 원본을 요약 말고 끝까지 본 뒤 ① 이 영상으로 우리 시청자에게 하고 싶은 말 한 문장 ② 그에 대한 내 의견·내 사례를 물어서, '[하고 싶은 말] … [내 의견·사례] …' 형태로 넣는다"},
                                      "transcript_from": {"type": "integer", "description": "긴 영상 자막의 뒷부분만 이어 받을 때: 이 초부터(자료 끝에 적힌 숫자). 이때는 자막만 돌려준다"},
                                      "stage": {"type": "string", "enum": ["why", "plan"], "description": "'why' = 새 기획 흐름의 시작(콘봇 화면에서 '다 봤어요'를 누른 뒤 부탁받았을 때): '잘된 이유'만 먼저 쓰는 지시문과 자료를 준다. 'plan'(기본) = 예전 방식(회원 이야기를 받아 바로 기획안)"}}, ["video"])},
    {"name": "save_why", "description": "새 기획 흐름 2단계: 이 영상이 잘된 이유와 회원에게 추천할 '내 아이디어' 방법 3가지를 콘봇 화면에 띄운다. why = {headline(잘된 이유 한 줄, 쉬운 말), cells:[{k:'누가'|'무엇을'|'언제'|'어떻게'|'보고 나면', star:빠지면 안 떴을 칸이면 true, text, evidence}], if_missing(이게 없었다면? 한 줄), original_has:[원본이 이미 준 것 2~4개], ideas:[{name(방법 이름), example(이 회원·이 영상에 맞춘 예시 문장, 큰따옴표 없이), why(추천 이유 짧게, 예: '내 경험 노트에서')} 정확히 3개], more:[나머지 방법 이름들]}. 저장한 뒤 바로 wait_member를 부르세요.",
     "inputSchema": _o({"video": S, "why": {"type": "object"}}, ["video", "why"])},
    {"name": "wait_member", "description": "새 기획 흐름: 회원이 콘봇 화면에서 아이디어를 보내거나 '기획안 만들기'를 누를 때까지 최대 40초 기다린다. event 'waiting'이면 아무 말 없이 다시 부르세요(after 그대로). 'idea'면 지시대로 확인해서 save_idea_check, 'make_plan'이면 함께 온 지시문대로 기획안을 써서 save_plan. after = 지금까지 받은 마지막 n(처음엔 0).",
     "inputSchema": _o({"video": S, "after": {"type": "integer"}}, ["video"])},
    {"name": "save_idea_check", "description": "새 기획 흐름 4단계: 회원 아이디어를 확인한 결과를 콘봇 화면에 띄운다. check = {verdict:'ok'|'almost'|'no', summary(한 문장, 쉬운 말), compare:[{orig(원본에 있는 것), mine(내 영상에만 있는 것), quote(회원이 한 말 그대로)}], flow:[{text(영상 순서 한 줄), find:Claude가 자료를 찾아올 칸이면 true, mine:회원 상품 기록을 사례로 쓰는 칸이면 true}], ask(더 말하면 좋아지는 것 하나, 없으면 빈칸), methods:[쓴 방법 이름]}. n = wait_member가 준 n. 저장한 뒤 다시 wait_member(after=n).",
     "inputSchema": _o({"video": S, "check": {"type": "object"}, "n": {"type": "integer"}}, ["video", "check", "n"])},
    {"name": "save_plan", "description": "완성한 기획안·대본(마크다운)을 콘봇 '내 기획안'에 저장한다. thumb_top·thumb_bottom(원본 썸네일 문구의 한국어판 윗줄·아랫줄)을 주면 회원 썸네일 템플릿으로 '우리 썸네일 시안'을 만들어 화면에 원본과 나란히 보여 주고 사진을 돌려준다.",
     "inputSchema": _o({"video": S, "plan_markdown": S, "thumb_top": S, "thumb_bottom": S}, ["video", "plan_markdown"])},
    {"name": "thumb_reference", "description": "썸네일 템플릿 1단계: 회원이 쓰고 싶은 레퍼런스 썸네일(유튜브 영상 주소 또는 이미지 파일 경로)을 0.1 눈금 사진으로 돌려주고, 대략의 상자를 잡는 방법(guide)을 알려 준다.",
     "inputSchema": _o({"reference": S}, ["reference"])},
    {"name": "save_thumb_template", "description": "썸네일 템플릿 2단계: thumb_reference의 guide대로 잡은 대략의 상자(rough)를 픽셀로 재서(글자 높이·위치·색·굵기·자간·띠·강조 상자) 템플릿으로 저장하고, 레퍼런스와 다시 그린 것을 나란히 보여 준다.",
     "inputSchema": _o({"name": S, "reference": S, "rough": {"type": "object"}}, ["name", "reference", "rough"])},
    {"name": "list_thumb_templates", "description": "저장된 썸네일 템플릿: 줄마다 역할·원본 문구·글자 수·글꼴, 인물·배경·제목과의 관계, 필요한 사진 안내.", "inputSchema": _o({})},
    {"name": "make_thumbs", "description": "기획안 썸네일: 템플릿마다 회원 문구·사진으로 썸네일을 만들어 기획안 폴더 '썸네일'에 저장하고 한 장으로 모아 보여 준다. 줄마다 글자 수를 템플릿 원본과 맞추면 원본과 같은 크기로 나온다.",
     "inputSchema": _o({"video": S, "items": {"type": "array", "items": {"type": "object", "description":
                        "{template, texts:[줄마다 문자열 또는 [[조각,'main'|'accent'|'hl']...]], title, tags?:[{text, flag?}], "
                        "photo?: 배경 사진 경로 또는 {file, sec}(영상의 한 장면), person?: 인물 사진 경로 또는 {file, sec}, "
                        "face?: [x,y,w,h] 인물 사진 안 얼굴(0~1), cutout?: true면 인물만 오려 냄, stickers?: 붙임 그림마다 그림 경로 또는 null(빼기) — 안 주면 레퍼런스 것}"}}}, ["video", "items"])},
    {"name": "adjust_thumb", "description": "make_thumbs로 만든 썸네일 하나를 회원 말대로 고쳐 같은 퀄리티로 다시 그리고, 고치기 전·후를 나란히 보여 준다. 좌표는 0~1 비율(dx +오른쪽, dy +아래; '조금'≈0.02, '많이'≈0.06). 같은 값을 다시 주면 누적된다.",
     "inputSchema": _o({"video": S, "number": {"type": "integer", "description": "몇 번째 썸네일(1부터)"},
                        "texts": {"type": "array", "description": "문구를 바꿀 때만: make_thumbs와 같은 형식(줄마다)"},
                        "lines": {"type": "object", "description": "줄 번호별 고치기: {\"2\": {dx, dy, scale(1.1=10% 크게), color, accent(두 번째 색), hl(강조 상자 색), bolder(+1 더 굵게/-1 덜 굵게), stroke, stroke_color, shadow}}"},
                        "person": {"type": "object", "description": "{dx, dy, scale}"},
                        "tags": {"type": "object", "description": "라벨 번호별 {dx, dy, hide, bg}"},
                        "background": {"type": "object", "description": "{darken 0~0.8, blur 0~20, focus [x,y]}"},
                        "title": S, "reset": {"type": "boolean"}}, ["video", "number"])},
    {"name": "list_plans", "description": "저장된 기획안 목록(최근 순).", "inputSchema": _o({"read": {"type": "integer", "description": "이 번호의 기획안 전문을 함께 돌려줌(1부터)"}})},
    {"name": "find_folders", "description": "회원 컴퓨터에서 이름으로 폴더를 찾는다(바탕화면·다운로드·문서·동영상·영상편집 등). 예: '촬영'.",
     "inputSchema": _o({"name": S}, ["name"])},
    {"name": "make_video", "description": "촬영본 폴더의 영상(mp4·mov)을 이어 붙여 받아쓰기 → 무음·추임새·NG 컷 → 자막·음량 맞춘 최종본을 만들기 시작한다. 결과는 그 폴더 안 '콘봇_완성'.",
     "inputSchema": _o({"folder": S, "style": {"type": "string", "description": "'유잡스 기본'(기본) 또는 '깔끔 자막'"}}, ["folder"])},
    {"name": "video_status", "description": "make_video / edit_video 진행 상황.", "inputSchema": _o({})},
    {"name": "analyze_edit_style", "description": "편집 스타일 따라 하기 1단계: 회원이 준 유튜브 링크(또는 내 컴퓨터 영상 파일)를 받아 1초 2장씩 재서 자막 위치·크기·테두리, 로고 자리, 색감, 확대 빈도, 화면 가득 B롤·작은 창의 빈도와 길이, 효과음을 숫자로 내고, 대표 장면 사진을 돌려준다. 처음 부르면 시작하고(2~5분), 다시 부르면 결과. 결과에는 처음부터 끝까지 1초마다 한 장씩 모은 '전체 흐름' 사진(timeline)도 있다: 한 장도 건너뛰지 말고 모두 보고 편집 요소 목록(inventory)을 만든 뒤, 애매한 순간은 look_at_reference로 프레임 단위로 확대해 본다. 그다음 how_to_use대로 스타일을 정해 save_edit_style로 저장한다.",
     "inputSchema": _o({"url": S, "file": S, "name": {"type": "string", "description": "스타일 이름(예: '인도소년 스타일')"}}, ["name"])},
    {"name": "compare_board", "description": "작업 전 확인용 '좌·우 비교판': 레퍼런스 요소마다 왼쪽에 레퍼런스 장면(ref_t초), 오른쪽에 회원 영상에 이 스타일을 입힌 시안(our_t초, 완성본 시간)을 나란히 놓은 사진을 만든다. rows: [{what: '강조 자막', ref_t: 103.5, our_t: 76.8, status: '같음'|'비슷'|'다름'|'못 함', note: '다른 점', ref_box: [x,y,w,h], our_box: [x,y,w,h]}]. ref_box(1920×1080 기준, look_at_reference t로 잰 값)를 주면(자료 카드·휴대폰의 our_box는 콘봇이 놓은 자리를 자동으로 씀) 크기·비율·자리 차이를 계산해 적고, 크기·비율이 10% 넘게 또는 자리가 60px 넘게 다르면 '같음/비슷'이라 적어도 '다름'으로 바꾼다. 정직하게 status를 적고, 회원에게 줄마다 '좋아요/고쳐 주세요'를 받은 뒤 영상을 만든다. 사진은 스타일 폴더 '비교판'에도 저장돼 회원이 볼 수 있다. three:true면 '레퍼런스 원본 | 레퍼런스 방식 | 더 개선된 방식' 세 칸으로 보여 주고(행마다 ref_note·plus_note, 콘봇 기본 방식은 보여 주지 않음), 회원이 레퍼런스 방식과 개선 방식 중 고르게 한다.",
     "inputSchema": _o({"name": S, "folder": S, "rows": {"type": "array", "items": {"type": "object"}}, "three": {"type": "boolean"},
                        "plus_items": {"type": "array", "items": {"type": "string"}}}, ["name", "folder", "rows"])},
    {"name": "storyboard", "description": "스토리보드: 회원 영상의 자료 장면·강조 자막·긴 말하기 구간마다 '레퍼런스 방식'(왼쪽)과 '더 개선된 방식'(오른쪽, 감독판: 자료를 크게·뒤 흐리게, 그래프 강조, 말하는 사람 동그란 창, 강조 줄 확 당기기 등) 사진을 나란히 만든다. action 'make'(1~2분, 사진 돌려줌) → 회원에게 장면마다 고르게 하고 → action 'choose'(choices: {key: 'ref'|'plus'}) → edit_video나 콘봇 앱 '고른 대로 영상 만들기'로 반영. action 'get'은 만든 것 다시 보기. 콘봇 기본(기존 방식)은 보여 주지 않는다.",
     "inputSchema": _o({"folder": S, "action": {"type": "string", "enum": ["make", "get", "choose"]},
                        "choices": {"type": "object"}}, ["folder", "action"])},
    {"name": "measure_graphic", "description": "레퍼런스 모션그래픽 장면 한 장(t초)에서 배경 질감(밝기·고운 입자·얼룩·가장자리 어둡기)과 x 세로줄을 지나는 선들의 굵기·색·빛번짐을 숫자로 잰다. 결과 look을 save_edit_style의 style.mg에 넣으면 콘봇이 그리는 그래프 선 두께·빛번짐·배경 질감이 레퍼런스와 같아진다(line_w, white, yellow, glow_white, glow_yellow, glow_r, glow_r_yellow, axis_w, bg_mean, grain, blotch, vignette).",
     "inputSchema": _o({"name": S, "t": {"type": "number"}, "x": {"type": "integer"}}, ["name", "t"])},
    {"name": "sound_check", "description": "효과음 확인: 장면마다 앞 1초~뒤 2초 소리를 그림으로 본다. source 'reference'면 편집 스타일 레퍼런스 영상(name 필요), 'mine'이면 회원 완성본(folder 필요). events: [{t: 초, what: '챕터 화면'}]. 레퍼런스에서 장면 종류마다(작은 창·휴대폰·아이콘 목록 항목·화면 가득 자료·강조 줄·챕터) 효과음이 있는지와 종류를 보고 style.sfx에 그대로 적고(없으면 'none'), 영상을 만든 뒤 mine으로 같은 자리에 소리가 들어갔는지 확인하세요.",
     "inputSchema": _o({"source": S, "name": S, "folder": S, "events": {"type": "array", "items": {"type": "object"}}}, ["source", "events"])},
    {"name": "sfx_list", "description": "콘봇 효과음 모음(60가지 넘음, 모두 콘봇이 코드로 만든 저작권 없는 소리): 이름·분류(전환·나타남·임팩트·확대·좋음·나쁨·글자·숫자)·쓰는 자리. style.sfx 칸(popup·item·overlay·broll·emphasis·zoom·chapter)에 이 이름을 적는다. 레퍼런스 소리 그림과 가장 비슷한 것을 고르고, 같은 소리만 반복되지 않게 장면 성격(좋은 소식=coin·success, 나쁜 소식=wrong·downer, 숫자=count_blips·ding)에 맞춰 inserts의 sfx로 하나씩 바꿀 수도 있다.",
     "inputSchema": _o({})},
    {"name": "background_music", "description": "콘봇 배경음악(콘봇이 코드로 직접 연주해 만든 저작권 없는 음악 8가지: 잔잔한 피아노·밝은 팝·로파이·시네마틱·희망 엔딩·테크·어쿠스틱·긴장감). action 'list'는 목록과 지금 설정, 'set'은 앞으로 만들 영상에 넣을 음악을 저장(intro·outro: 이름 또는 '' 또는 회원이 준 음악 파일 전체 경로 — 파일이면 '내 음악'으로 넣어요 / under: 영상 전체 밑에 깔 이름, intro_sec·outro_sec 초), 'reel'은 전부 12초씩 이어 붙인 들어보기 파일을 회원 폴더(folder)에 만든다. 말이 나오면 음악이 저절로 작아진다(덕킹). 편집 스타일마다 다르게 하려면 save_edit_style의 style.bgm에 같은 모양으로 적는다.",
     "inputSchema": _o({"action": {"type": "string", "enum": ["list", "set", "reel"]}, "intro": S, "outro": S, "under": S,
                        "intro_sec": {"type": "number"}, "outro_sec": {"type": "number"}, "folder": S}, ["action"])},
    {"name": "motion_kinds", "description": "콘봇이 직접 그리는 모션그래픽 틀 목록(이름·화면 가득/얹기·데이터 모양·쓰는 때). edit_video inserts의 kind 'mg'에 쓴다.", "inputSchema": _o({})},
    {"name": "look_at_reference", "description": "편집 스타일 레퍼런스 영상을 프레임 단위로 본다. page를 주면 '전체 흐름' 사진 그 장(1부터), start·end·every(초, 최소 0.04=프레임 하나)를 주면 그 구간을 촘촘히(최대 24장, 크게). 자막이 어떻게 나타나는지, 모션 그래픽이 어떻게 움직이는지, 컷·확대가 언제 들어가는지 등을 확인할 때. t(초)만 주면 그 장면 한 장을 1920×1080 좌표 눈금과 함께 — 요소의 자리·크기·비율·테두리를 눈대중 말고 재서 스타일에 넣을 때(zoom [x,y,w,h]로 일부만 크게).",
     "inputSchema": _o({"name": S, "page": {"type": "integer"}, "start": {"type": "number"}, "end": {"type": "number"}, "every": {"type": "number"},
                        "t": {"type": "number"}, "zoom": {"type": "array", "items": {"type": "number"}}}, ["name"])},
    {"name": "save_edit_style", "description": "편집 스타일 저장(회원의 '내 편집 스타일'). style: {name, subtitle{font,size,color,outline_color,outline,shadow,y,max_chars,highlight_numbers}, emphasis{mode:'big_sub',size,color}, logo{text 또는 image(회원 로고 파일 경로),x,y,size}, grade{brightness,contrast,saturation,warmth}, zoom{scale}, broll{per_min,avg_sec,popup{scale,x,y,dim}}, sfx{broll,popup,emphasis,chapter: whoosh|pop|hit|ding, gain_db, off}, chapter{mode: card|tabs|title|tabs+title, tabs{x,y,size}, title_sec}, inventory(전체 흐름에서 찾은 편집 요소 목록), notes}. 저장하면 다음 영상부터 이 스타일을 고를 수 있다.",
     "inputSchema": _o({"style": {"type": "object"}, "make_default": {"type": "boolean"}}, ["style"])},
    {"name": "list_edit_styles", "description": "회원이 저장한 편집 스타일 목록과 지금 기본 스타일.", "inputSchema": _o({})},
    {"name": "preview_edit_style", "description": "편집 시안: 영상을 다시 만들기 전에, 이 스타일을 회원의 완성본 장면에 입힌 사진(자막·로고·색감·강조·확대)을 만들어 돌려준다(몇 초). 회원에게 항목별(자막 글꼴·크기·위치 / 강조·확대 / 로고 / 색감 / 효과음 / 끼워 넣기)로 보여 주고 피드백을 받아 save_edit_style로 고친다.",
     "inputSchema": _o({"name": S, "folder": S, "times": {"type": "array", "items": {"type": "number"}}}, ["name", "folder"])},
    {"name": "look_at_material", "description": "자료 영상 하나를 every초마다 한 장씩 시간을 적은 사진으로 돌려준다. 보고 끼워 넣을 장면의 시작 초(start)와, 화면 녹화라면 잘라 낼 영역(crop [x,y,w,h], 원본 픽셀 — size 참고)을 정한다.",
     "inputSchema": _o({"folder": S, "file": S, "every": {"type": "number"}, "start": {"type": "number"}}, ["folder", "file"])},
    {"name": "list_materials", "description": "촬영 폴더와 그 안 '자료' 폴더의 끼워 넣을 자료(영상·사진) 목록과 길이. edit_video의 inserts에 이름 그대로 쓴다.",
     "inputSchema": _o({"folder": S}, ["folder"])},
    {"name": "work_folder", "description": "영상 작업 폴더. 촬영본·자료는 '유잡스 기획/영상작업' 안에 영상마다 폴더 하나로 모은다(바탕화면·문서·다운로드 밖이라 콘봇을 업데이트해도 맥이 폴더 허락을 다시 묻지 않아요). action 'new'(name: 영상 이름 — 폴더와 그 안 '자료' 폴더를 만들고 회원 화면에 열어 줘요. 회원에게 '촬영 원본은 이 폴더에, 끼워 넣을 영상·사진은 자료 폴더에 넣어 주세요'라고 안내) | 'list'(만든 작업 폴더 목록) | 'set_root'(path: 회원이 다른 곳을 작업 위치로 쓰고 싶을 때만).",
     "inputSchema": _o({"action": {"type": "string", "enum": ["new", "list", "set_root"]}, "name": S, "path": S}, ["action"])},
    {"name": "my_assets", "description": "회원 '고정 요소'(한 번 올려 두면 모든 영상에 자동): 로고 그림(logo — 글자 로고 대신 화면 구석에), 끝 화면 영상(endcard — 다음 영상 보기 등 15초 안팎, 최종본 끝에 붙음), 내 효과음(sfx — 이름을 붙여 두면 편집 스타일 sfx 칸에 '내 효과음: 이름'으로 씀). 인트로·아웃트로 음악은 background_music. action 'list' | 'add'(kind, path: 회원 컴퓨터 파일 전체 경로, sfx면 name) | 'remove'(kind, sfx면 name). 회원이 '내 로고 넣어 줘', '끝에 항상 이 영상 붙여 줘'라고 할 때.",
     "inputSchema": _o({"action": {"type": "string", "enum": ["list", "add", "remove"]}, "kind": {"type": "string", "enum": ["logo", "endcard", "sfx"]},
                        "path": S, "name": S}, ["action"])},
    {"name": "fetch_clip", "description": "유튜브 원본에서 짧은 장면을 소리까지 받아 작업 폴더 '자료'에 넣는다(인용용). 기본은 회원이 자료를 직접 폴더에 넣는 것이고, 회원이 '원본은 네가 찾아 와'라고 할 때만 쓴다. 규칙(콘봇이 지킴): 장면당 최대 10초(필요하면 10초 이하 여러 장면), 한 영상 합계 60초, 같은 원본은 원본 길이의 10%까지. 음악·뮤직비디오·영화·드라마·방송사 예능·스포츠는 받지 않는다. 받은 장면은 edit_video inserts에 file 이름 그대로 쓰고, 꼭 회원이 그 장면을 소개·해석하는 말 바로 앞뒤에 넣는다(내 설명이 중심, 인용은 보조). 출처 표시(label)는 콘봇이 자동으로 붙인다. 결과의 license가 '표준 유튜브 라이선스'면 회원에게 인용 범위로만 쓴다고 한 줄 알려 주세요.",
     "inputSchema": _o({"folder": S, "url": S, "start": {"type": "number", "description": "원본에서 시작 초"},
                        "end": {"type": "number", "description": "원본에서 끝 초(시작+10초 이내)"}}, ["folder", "url", "start", "end"])},
    {"name": "get_video_lines", "description": "만든 영상의 자막 줄 목록(번호·시간·글·강조·챕터). folder는 촬영 폴더 또는 그 안 '콘봇_완성'.",
     "inputSchema": _o({"folder": S}, ["folder"])},
    {"name": "edit_video", "description": "자막 줄 번호로 한꺼번에 고쳐 다시 만든다(받아쓰기는 다시 안 해서 빠름). drop: 뺄 줄 번호들, fix/emphasis/chapters: {\"줄번호\": \"글\"}. color: {\"줄번호\": \"#FFE14D\"} 그 줄 자막 글자색(레퍼런스에서 남의 말·속마음 인용 줄만 노란 자막일 때). style: 입힐 편집 스타일 이름. zoom: 순간 확대할 줄 번호들. inserts: 끼워 넣기 [{line: 시작 줄 번호, file: list_materials의 이름, kind: 'full'(화면 가득)|'popup'(작은 창), dur: 초, start: 자료 영상의 시작 초, label: '출처: 채널 · 제목'(남의 영상이면 꼭), subs: [[자료 안 시작 초, 길이, 한국어 번역]], crop: [x,y,w,h], pip: 말하는 사람 작은 창, frame: 'phone'(세로 영상이 휴대폰 목업 안에서 재생)|'white'|'none', hold: true — 말을 멈추고 그 자리에 자료 영상만 dur초 보여 줌(레퍼런스에서 '들어보시죠' 뒤 원본 발언이 나오는 장면. 자료 영상에 소리가 있으면 그 소리도 나옴, subs로 번역 자막. 줄 중간의 말 뒤에서 멈추려면 after: '보시죠'처럼 그 줄 안의 말을 주면 거기서 자막 줄도 나눠요. after를 안 주면 그 줄의 '들어보시죠·보시죠' 뒤로 자동으로 맞춰요. 소리 없는 자료는 hold로 못 넣어요 — 원본 장면 가져오기로 소리까지 받으세요), word: '금 시세' — 사진·자료가 그 줄에서 이 말을 시작하는 순간에 나오게(기본: 자료가 보여 주는 대상을 말하는 순간. 사진을 그 말보다 늦게 띄우지 말 것), keywords: [[그래픽 안 시작 초, 길이, '풀 자동화']] — 화면 가득 그래픽·자료 위쪽에 말하는 핵심어를 노란 굵은 글씨로(모션그래픽 자막)}]. 모션그래픽은 파일 없이 {line, kind:'mg', mg: 틀 이름, data: 틀 데이터, dur} — 틀은 motion_kinds로 확인. 레퍼런스에 있는 요소는 같은 방식으로 넣고, 콘봇이 못 하는 요소를 다른 것으로 바꿔 넣지 말 것(바꿔야 하면 회원에게 먼저 말하기). render:false면 영상을 만들지 않고 저장만(compare_board 시안용).",
     "inputSchema": _o({"folder": S, "drop": {"type": "array", "items": {"type": "integer"}},
                        "fix": {"type": "object", "additionalProperties": S},
                        "emphasis": {"type": "object", "additionalProperties": S},
                        "chapters": {"type": "object", "additionalProperties": S},
                        "color": {"type": "object", "additionalProperties": S},
                        "emphasis_kind": {"type": "object", "additionalProperties": S,
                                          "description": "강조 줄의 글씨 종류 {\"줄번호\": \"brush\"}. 레퍼런스가 강조 줄마다 다른 글씨를 쓰면(예: 대표 편집본은 놀람·과장 반응 '말도 안 되죠'만 빨간 붓글씨, 핵심 결론은 흰 굵은 글씨) 그 대사의 성격에 맞춰 고른다. 종류는 스타일의 emphasis_kinds(없으면 brush 기본값)."},
                        "export": {"type": "array", "items": S,
                                   "description": "세부 편집용 파일도 만들기: 'fcp'(파이널컷 .fcpxml) · 'premiere'(프리미어 .xml) · 'capcut'(캡컷용 묶음). 회원이 원할 때만. 콘봇_완성/편집기용 폴더에 생겨요."},
                        "cut_suspects": {"type": "array", "items": S,
                                         "description": "get_video_lines의 heard_repeats 중 회원이 '지워 줘'라고 확인한 id(['R1'])만. 앞 테이크를 잘라 낸다."},
                        "style": S, "render": {"type": "boolean"}, "zoom": {"type": "array", "items": {"type": "integer"}},
                        "inserts": {"type": "array", "items": {"type": "object"}}}, ["folder"])},
]
FREE = {"cornbot_status", "open_cornbot_window", "analysis_status", "video_status", "find_folders"}


def _box_diff(ref, our) -> dict | None:
    """레퍼런스와 우리 요소 상자([x,y,w,h], 1920×1080)의 차이. 크기·비율 10%, 자리 60px 넘으면 bad."""
    try:
        rx, ry, rw, rh = [float(v) for v in ref]
        ox, oy, ow, oh = [float(v) for v in our]
    except (TypeError, ValueError):
        return None
    if min(rw, rh, ow, oh) <= 0:
        return None
    dw, dh = ow / rw - 1, oh / rh - 1
    da = (ow / oh) / (rw / rh) - 1
    dp = ((ox + ow / 2 - rx - rw / 2) ** 2 + (oy + oh / 2 - ry - rh / 2) ** 2) ** 0.5
    bad = abs(dw) > 0.1 or abs(dh) > 0.1 or abs(da) > 0.1 or dp > 60
    return {"bad": bad, "text": f"폭 {dw:+.0%} · 높이 {dh:+.0%} · 비율 {da:+.0%} · 자리 {dp:.0f}px"}



def cloud_roots() -> list[Path]:
    """구글 드라이브(데스크톱 앱) 폴더. 맥: ~/Library/CloudStorage/GoogleDrive-메일/내 드라이브, 윈도우: G: 같은 드라이브의 '내 드라이브'."""
    out: list[Path] = []
    cs = Path.home() / "Library" / "CloudStorage"
    try:
        for g in sorted(cs.glob("GoogleDrive-*")):
            mine = [g / n for n in ("My Drive", "내 드라이브") if (g / n).is_dir()]
            out += mine or [g]
    except OSError:
        pass
    if sys.platform.startswith("win"):
        import string
        for L in string.ascii_uppercase[3:]:
            for n in ("My Drive", "내 드라이브"):
                d = Path(f"{L}:/") / n
                try:
                    if d.is_dir():
                        out.append(d)
                except OSError:
                    pass
    return out


class Need(Exception):
    """회원에게 보여 줄 안내 (오류 표시와 함께 돌려준다)."""


class Server:
    def __init__(self):
        self.job = {"running": False, "log": [], "error": None, "done_at": None}
        self.vjob = {"running": False, "log": [], "error": None, "result": None, "folder": None}
        self._ok_at = 0.0

    # ---------- 공통 ----------
    def _settings(self) -> dict:
        from . import run as R
        return R.load_settings()

    def _check(self) -> None:
        if time.time() - self._ok_at < 600:
            return
        from . import access
        try:
            ok = access.check_saved(self._settings())
        except access.AccessError as e:
            raise Need(f"회원 확인 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요. ({e})")
        if not ok:
            raise Need("콘봇 회원 확인이 아직 안 됐어요. open_cornbot_window로 콘봇 창을 열고, "
                       "회원에게 학원월드에서 받은 회원 코드를 콘봇 창에 넣어 달라고 안내하세요(대화창에 코드를 받지 마세요).")
        self._ok_at = time.time()

    def _last(self) -> dict:
        from .engine import HOME
        try:
            return json.loads((HOME / "last_result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _weekly(self) -> dict:
        from . import weekly
        from .engine import HOME
        now = time.time()
        if getattr(self, "_wk", None) and now - self._wk[0] < 600:
            return self._wk[1]
        d = weekly.fetch_feed(HOME)
        if not d.get("offline") and d.get("items"):  # 못 받은 결과(코드 넣기 전·인터넷 끊김)는 기억하지 않는다
            self._wk = (now, d)
        return d

    @staticmethod
    def _short(v: dict, code: str) -> dict:
        out = {"code": code, "title": v.get("title"), "channel": v.get("channel"), "views": v.get("views"),
               "ratio_vs_usual": v.get("ratio"), "url": v.get("url") or f"https://www.youtube.com/watch?v={v.get('id')}",
               "uploaded": v.get("upload_date"), "format": v.get("format")}
        return {k: x for k, x in out.items() if x not in (None, "")}

    def _video(self, key: str) -> dict:
        key = (key or "").strip()
        k = key.upper()
        if len(k) >= 2 and k[0] in "RW" and k[1:].isdigit():
            n = int(k[1:]) - 1
            lst = (self._last().get("refs") or []) if k[0] == "R" else (self._weekly().get("items") or [])
            if not 0 <= n < len(lst):
                raise Need(f"{key}번 영상이 목록에 없어요. 먼저 {'list_references' if k[0] == 'R' else 'list_weekly_videos'}로 번호를 확인하세요.")
            return dict(lst[n])
        from . import weekly
        found = weekly.parse(text=key)
        if not found:
            raise Need("영상을 찾지 못했어요. 'R3', 'W2' 같은 번호나 유튜브 영상 주소를 주세요.")
        vid = found[0]["id"]
        for v in (self._weekly().get("items") or []) + (self._last().get("refs") or []):
            if v.get("id") == vid:
                return dict(v)
        try:  # 회원이 유튜브에서 직접 찾은 영상: 평소 대비 배수를 붙이고 '내가 찾은 영상'에 남긴다
            from . import linkref
            from .engine import HOME
            return linkref.add(found[0]["url"], HOME)
        except Exception:  # noqa: BLE001
            return weekly.enrich([found[0]])[0]

    @staticmethod
    def _folder(p: str) -> Path:
        home = Path.home()
        names = {"바탕화면": "Desktop", "바탕 화면": "Desktop", "데스크톱": "Desktop", "다운로드": "Downloads",
                 "문서": "Documents", "동영상": "Movies" if sys.platform == "darwin" else "Videos", "영화": "Movies"}
        raw = (p or "").strip().strip("'\"")
        cands = [Path(os.path.expanduser(raw))]
        parts = [x for x in raw.replace("\\", "/").split("/") if x]
        if parts:
            parts = [names.get(x, x) for x in parts]
            cands += [home.joinpath(*parts), home / "Desktop" / Path(*parts)]
        if parts and parts[0].replace(" ", "").lower() in ("구글드라이브", "googledrive", "내드라이브", "mydrive", "드라이브"):
            cands += [r.joinpath(*parts[1:]) for r in cloud_roots()]
        for c in cands:
            if c.is_dir():
                return c.resolve()
        raise Need(f"'{raw}' 폴더를 찾지 못했어요. find_folders로 폴더 이름을 찾아보세요.")

    # ---------- 도구 ----------
    def t_cornbot_status(self, a):
        from . import access
        from .engine import HOME
        from .version import VERSION
        s = self._settings()
        try:
            ok = access.check_saved(s)
            err = ""
        except access.AccessError as e:
            ok, err = False, str(e)
        last = self._last()
        plans = len([d for d in (HOME / "기획").iterdir() if d.is_dir()]) if (HOME / "기획").exists() else 0
        how = ""
        if ok:
            try:
                from . import gate
                how = gate.text("mcp_instructions", s)
            except Exception:  # noqa: BLE001
                how = _instructions()
        return {"version": VERSION, "member_ok": ok, "password_ok": ok, "member_problem": err or None,
                "how_to_use": how or "회원 확인이 안 됐어요. open_cornbot_window로 창을 열고 회원 코드를 넣게 안내하세요.",
                "my_channel": s.get("my_channel") or "(아직 없음 — update_profile로 넣기)",
                "role_models": s.get("role_models") or [], "audience": s.get("audience") or "",
                "series": [x["name"] for x in SR.load(s)],
                "last_analysis": last.get("date"), "references": len(last.get("refs") or []),
                "weekly_post_date": self._weekly().get("date"), "weekly_videos": len(self._weekly().get("items") or []),
                "saved_plans": plans, "data_folder": str(HOME),
                "analysis_running": self.job["running"], "video_running": self.vjob["running"],
                "helper": {"pid": os.getpid(), "dock": _dock_type()} if sys.platform == "darwin" else None}

    def t_check_role_models(self, a):
        from . import rolecheck
        from .engine import HOME
        if not hasattr(self, "_rc"):
            self._rc = rolecheck.Job()
        st = self._rc.status(HOME)
        if st["running"]:
            return {"status": "점검 중", "recent_log": st["log"], "next": "1분쯤 뒤 check_role_models를 다시 부르세요."}
        res = st.get("result") or {}
        fresh = res.get("date") and (datetime.now().date() - datetime.fromisoformat(res["date"]).date()).days <= 7 \
            and all("samples" in r for r in res.get("roles") or [] if not r.get("error"))  # 대표 영상 3편 분석 전 결과면 다시
        if a.get("refresh") or not fresh:
            urls = [u for u in self._settings().get("role_models", []) if str(u).strip()]
            if not urls:
                raise Need("롤모델 채널이 없어요. 회원에게 '닮고 싶은 30만 이상 채널'을 1~3개 물어보고 update_profile(role_models=…)로 넣으세요.")
            self._rc.start(urls, HOME, self._settings())
            return {"status": "점검 시작", "next": "1분쯤 뒤 check_role_models를 다시 부르세요."}
        try:
            from . import gate
            coach = gate.text("role_coach", self._settings()) or ROLE_COACH_SHORT
            more = gate.text("role_coach_screen", self._settings())  # 화면 구성(이렇게 벌어요·나는 이 순서로·2년 뒤의 나)
            if more:
                coach = coach + "\n\n" + more
        except Exception:  # noqa: BLE001
            coach = ROLE_COACH_SHORT
        s = self._settings()
        member = {"likes": s.get("likes") or "(비어 있음 — 회원에게 물어보고 update_profile로 넣기)",
                  "strengths": s.get("strengths") or "(비어 있음 — 회원에게 물어보고 update_profile로 넣기)",
                  "hours_per_week": s.get("hours") or "(비어 있음)", "my_channel": s.get("my_channel") or "(아직 없음)",
                  "audience_and_product": s.get("audience") or "", "experience": (s.get("intro") or "")[:1500]}
        me = self._me()
        if me:
            member["my_channel_now"] = {"name": me.get("name"), "subs": me.get("subs"), "long_videos": me.get("long_count"),
                                        "experience_notes": [x.get("text", "")[:200] for x in (me.get("experience") or [])[:12]]}
        from . import planflow
        pr = planflow.load_product(s)
        member["product_roadmap"] = ({"type": planflow.PRODUCT_TYPES[pr["type"]], "stage": f"{pr['stage']}. {planflow.STAGES[pr['stage']]}",
                                      "name": pr["name"], "desc": pr["desc"], "my_result": pr["my_result"], "customer_result": pr["customer_result"],
                                      "rule": "나의 미래 채널의 '나는 이 순서로'는 이 현재 단계 다음부터 그리고, 상품 종류에 맞는 말로 쓸 것"}
                                     if planflow.has_product(pr) else "(아직 정하지 않음 — 1. 수익성 검토부터. 상품을 강요하지 말 것)")
        saved = [x.get("role") for x in rolecheck.load_future(HOME)]
        return {**res, "member": member, "saved_futures": saved, "how_to_use": coach}

    def _me(self) -> dict:
        from .engine import HOME
        try:
            return json.loads((HOME / "me.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def t_save_future_me(self, a):
        from . import rolecheck
        from .engine import HOME
        r = a.get("report")
        if isinstance(r, str):
            try:
                r = json.loads(r)
            except ValueError:
                raise Need("report는 JSON 객체로 보내 주세요.")
        try:
            saved = rolecheck.save_future(r, HOME)
        except ValueError as e:
            raise Need(str(e))
        return {"saved": saved["role"], "note": "콘봇 창 '롤모델 점검' 화면의 '나의 미래 채널'에서 볼 수 있어요."}

    def t_list_series(self, a):
        b = SR.base()
        ser = SR.load(self._settings())
        for x in ser:
            x["period"] = SR.period_label(x["days"], b)
        return {"series": ser, "periods": {str(k): v for k, v in SR.PERIODS.items()}, "rule": SR.rule_label(b) + " (모든 시리즈 같음)",
                "note": "시리즈는 회원마다 달라요. 모든 회원 공통인 학원월드 '급상승 영상'(list_weekly_videos)은 시리즈가 아니에요."}

    def t_edit_series(self, a):
        from . import run as R
        from .engine import HOME
        act, s = str(a.get("action") or ""), R.load_settings()
        try:
            if act == "delete":
                r = SR.remove(s, str(a.get("name") or ""), HOME)
                R.save_settings(s)
                return {"deleted": a.get("name"), "dropped_refs": r["dropped"], "series": [x["name"] for x in r["series"]]}
            item = _jsonish(a.get("series")) or {}
            if act == "update":  # 바꾼 칸만 보내도 나머지(예시 영상 등)는 그대로 두기
                old = next((x for x in SR.load(s) if x["name"] == str(a.get("name") or "")), None)
                if old:
                    item = {**old, **{k: v for k, v in item.items() if v not in (None, "")}}
                    if any(k in (_jsonish(a.get("series")) or {}) for k in ("who", "source", "action")) and "desc" not in (_jsonish(a.get("series")) or {}):
                        item["desc"] = ""  # 세 칸을 바꿨으면 한 줄 설명을 새로 만든다
                if not item.get("name"):
                    item["name"] = a.get("name")
            cur = SR.upsert(s, item, str(a.get("name") or "") if act == "update" else None, HOME)
        except ValueError as e:
            raise Need(str(e))
        R.save_settings(s)
        return {"series": cur, "next": "참고 영상·검색어를 바꿨으면 회원에게 묻고 start_analysis로 다시 찾으세요(몇 분)."}

    def t_similar_videos(self, a):
        from . import engine as E
        try:
            rows = E.similar_videos(str(a.get("query") or ""))
        except ValueError as e:
            raise Need(str(e))
        return {"query": a.get("query"), "videos": rows,
                "how_to_use": "이 소재 조합으로 다른 채널·다른 사람의 영상도 크게 봤다면 원본이 뜬 ★는 '무엇'(검증된 조합)이다. 원본만 유독 높다면 '누가'·'언제'·'어떻게'를 의심해 본다."}

    def t_script_frame(self, a):
        from . import engine as E
        name = str(a.get("series") or "").strip()
        card = str(a.get("card") or "").strip()
        try:
            if card:
                return E.save_frame_card(name, card)
            return E.frame_material(name)
        except ValueError as e:
            raise Need(str(e))

    def t_series_keywords(self, a):
        from . import collect, engine as E, keywords as KW, run as R
        from .engine import HOME
        name = str(a.get("name") or "").strip()
        x = next((y for y in SR.load(R.load_settings()) if y["name"] == name), None)
        if not x:
            raise Need(f"'{name}' 시리즈를 찾지 못했어요. list_series로 이름을 확인하세요.")
        if not x["examples"]:
            raise Need("이 시리즈엔 예시 영상이 없어요. 회원에게 소재로 쓰고 싶은 원본 영상 링크를 받아 edit_series로 먼저 넣으세요.")
        tmp = HOME / "회원자료" / "검색어"
        tmp.mkdir(parents=True, exist_ok=True)
        exs, metas, imgs = [], [], []
        for url in x["examples"][:5]:
            try:
                t = collect.video_transcript(url, original=True)
            except Exception as e:  # noqa: BLE001
                exs.append({"url": url, "error": E._friendly(e)})
                continue
            texts = [r.get("text", "") for r in (t.get("transcript") or [])][:1500]
            meta = {"title": t.get("title") or "", "tags": t.get("tags") or [], "description": t.get("description") or "", "transcript": texts}
            metas.append(meta)
            row = {"url": url, "title": meta["title"], "tags": meta["tags"][:15], "hashtags": KW.hashtags(meta["description"])[:8],
                   "transcript_topics": KW.transcript_topics(texts, 6), "description_start": meta["description"][:300]}
            if t.get("id"):
                try:
                    imgs.append(str(collect.save_thumbnail(t["id"], tmp / f"{t['id']}.jpg")))
                    row["thumbnail"] = f"사진 {len(imgs)}번째"
                except Exception:  # noqa: BLE001
                    pass
            exs.append(row)
        auto = KW.series_terms(metas, [], x.get("source") or "")
        return {"series": {k: x.get(k) for k in ("name", "desc", "who", "source", "action", "keywords")},
                "examples": exs, "auto_terms": auto,
                "next": "썸네일 사진의 글자·인물과 위 정보를 보고 새 검색어를 10개 이상 만들어 edit_series(action 'update', name, series {keywords:[...]})로 저장하세요. "
                        "회원에게 어떤 검색어를 어디서 뽑았는지(썸네일 글자·인물·제목·자막) 짧게 알려 주고, start_analysis로 다시 찾을지 물어보세요.",
                "_images": imgs}

    def t_manage_edit_style(self, a):
        from . import style as SY
        try:
            if a.get("action") == "delete":
                return {"deleted": a["name"], "moved_to": SY.remove(a["name"])}
            if a.get("action") == "rename":
                return {"renamed": SY.rename(a["name"], a.get("new_name") or "")}
        except (ValueError, OSError) as e:
            raise Need(str(e))
        raise Need("action은 'rename' 또는 'delete'예요.")

    def t_remove_role_model(self, a):
        from . import rolecheck
        from . import run as R
        from .engine import HOME
        s = R.load_settings()
        try:
            r = rolecheck.remove_role(s, a.get("role") or "", HOME)
        except ValueError as e:
            raise Need(str(e))
        R.save_settings(s)
        return r

    def t_save_series(self, a):
        from . import run as R
        ser = SR.normalize(a.get("series") or [])
        if not ser:
            raise Need("시리즈 이름이 하나 이상 있어야 해요. ('급상승 영상'은 공통 목록 이름이라 쓸 수 없어요)")
        s = R.load_settings()
        s["series"], s["formats"] = ser, [x["name"] for x in ser]
        R.save_settings(s)
        return {"saved": [x["name"] for x in ser], "next": "start_analysis로 다시 찾으면 시리즈마다 따로 레퍼런스가 나와요."}

    def t_open_cornbot_window(self, a):
        """콘봇 창을 띄우고, 창이 정말 떴는지 확인한 뒤에만 '열었다'고 답한다."""
        from .run import window_alive
        if window_alive():
            return "콘봇 창이 이미 열려 있어요. 회원에게 Dock(윈도우는 작업 표시줄)의 콘봇 아이콘을 눌러 창을 앞으로 가져와 달라고 안내하세요."
        exe = Path(sys.executable)
        if not getattr(sys, "frozen", False):
            raise Need("개발용 실행이라 창을 열 수 없어요. 콘봇 앱을 직접 열어 주세요.")
        app = next((p for p in exe.parents if p.suffix == ".app"), None)
        if sys.platform == "darwin" and app:
            # Claude가 띄운 콘봇(창 없는 도구용)이 이미 돌고 있어서 그냥 'open'은 그쪽만 깨운다 → 새 창용 콘봇을 따로 연다
            subprocess.Popen(["open", "-n", str(app)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            subprocess.Popen([str(exe)], creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 25
        while time.time() < end:
            if window_alive():
                return "콘봇 창을 열었어요(화면에 떠 있어요). 회원에게 콘봇 창을 확인해 달라고 안내하세요."
            time.sleep(0.5)
        raise Need("콘봇 창을 띄우지 못했어요. 회원에게 '응용 프로그램(윈도우는 바탕화면) → CornBot'을 직접 눌러 열어 달라고 안내하세요.")

    def t_update_profile(self, a):
        from . import run as R
        s = R.load_settings()
        yt = ("youtube.com", "youtu.be")
        if a.get("my_channel"):
            u = a["my_channel"].strip()
            if not any(x in u for x in yt):
                raise Need("내 채널 칸에는 유튜브 채널 주소(https://www.youtube.com/@…)를 넣어야 해요. 회원에게 유튜브에서 내 채널을 열고 주소를 복사해 달라고 하세요.")
            s["my_channel"] = u
        if a.get("role_models") is not None:
            ms = [x.strip() for x in a["role_models"] if str(x).strip()]
            bad = [x for x in ms if not any(y in x for y in yt)]
            if bad:
                raise Need(f"롤모델에는 유튜브 채널 주소만 넣을 수 있어요: {', '.join(bad)[:200]}")
            s["role_models"] = ms
        for k in ("audience", "likes", "strengths", "hours", "sign_off"):
            if a.get(k) is not None:
                s[k] = str(a[k]).strip()[:1000]
        R.save_settings(s)
        return {"saved": True, "my_channel": s.get("my_channel"), "role_models": s.get("role_models")}

    def t_start_analysis(self, a):
        if self.job["running"]:
            return "이미 분석 중이에요. analysis_status로 확인하세요."
        s = self._settings()
        if not s.get("my_channel"):
            raise Need("레퍼런스 분석에는 내 채널 주소가 필요해요(콘봇 창과 같은 규칙). update_profile(my_channel=…)로 먼저 넣으세요. "
                       "채널이 아직 없는 회원이면 check_role_models로 롤모델 점검과 '나의 미래 채널'부터 하세요.")
        self.job = {"running": True, "log": [], "error": None, "done_at": None}

        def work():
            from . import engine as E
            from . import run as R
            try:
                res = E.analyze(s, log=self.job["log"].append, only=str(a.get("series") or "").strip() or None)
                st = R.load_settings()
                st["subs"] = res["subs"]
                R.save_settings(st)
            except Exception as e:
                self.job["error"] = E._friendly(e) if hasattr(E, "_friendly") else str(e)
            finally:
                self.job["running"] = False
                self.job["done_at"] = datetime.now().strftime("%H:%M")
        threading.Thread(target=work, daemon=True).start()
        return "분석을 시작했어요. 보통 3~10분 걸려요. 1분쯤 뒤 analysis_status로 확인하세요."

    def t_analysis_status(self, a):
        j = self.job
        if j["running"]:
            return {"running": True, "recent_log": j["log"][-4:]}
        if j["error"]:
            return {"running": False, "error": j["error"]}
        if j["done_at"]:
            n = len(self._last().get("refs") or [])
            return {"running": False, "finished_at": j["done_at"], "references": n,
                    "next": "list_references로 목록을 보여 주세요." if n else NO_REFS}
        return {"running": False, "note": "이번 대화에서 시작한 분석이 없어요.", "last_analysis": self._last().get("date")}

    def t_list_references(self, a):
        last = self._last()
        refs = last.get("refs") or []
        if not last.get("date"):
            raise Need("아직 분석 결과가 없어요. start_analysis로 시작하세요.")
        if not refs:
            return {"analysis_date": last.get("date"), "references": [], "total": 0,
                    "note": NO_REFS}
        out = [self._short(r, f"R{i}") for i, r in enumerate(refs, 1)
               if not a.get("format") or a["format"] in (r.get("format") or "")]
        return {"analysis_date": last.get("date"), "criteria": last.get("criteria"),
                "references": out[: int(a.get("limit") or 15)], "total": len(out)}

    def t_list_benchmark_channels(self, a):
        last = self._last()
        bench = [{k: b.get(k) for k in ("name", "url", "subs", "avg", "keywords") if b.get(k) is not None}
                 for b in last.get("bench") or []]
        return {"analysis_date": last.get("date"), "search_mode": last.get("search_mode", "role"), "keywords": last.get("keywords"), "channels": bench[:30]}

    def t_change_keywords(self, a):
        from . import run as R
        s = R.load_settings()
        add = [k.strip() for k in a.get("add") or [] if k.strip()]
        rem = [k.strip() for k in a.get("remove") or [] if k.strip()]
        s["kw_added"] = [k for k in dict.fromkeys((s.get("kw_added") or []) + add) if k not in rem]
        s["kw_removed"] = sorted((set(s.get("kw_removed") or []) | set(rem)) - set(add))
        R.save_settings(s)
        return {"added": s["kw_added"], "removed": s["kw_removed"], "note": "다음 분석(start_analysis)부터 적용돼요."}

    def t_add_benchmark_channel(self, a):
        from . import collect
        from . import engine as E
        from . import run as R
        try:
            ch, vids = collect.channel_videos(a["url"].strip(), 40)
        except Exception as e:
            raise Need(f"채널을 읽지 못했어요. 채널 주소(https://www.youtube.com/@…)를 확인해 주세요. ({E._friendly(e)})")
        s = R.load_settings()
        subs = s.get("subs") if isinstance(s.get("subs"), dict) else {}
        subs[ch["id"]] = {"name": ch["name"]}
        s["subs"] = subs
        s["subs_removed"] = [x for x in s.get("subs_removed") or [] if x != ch["id"]]
        R.save_settings(s)
        return {"added": ch["name"], "usual_views": int(E.baseline(vids, datetime.now().date(), 7))}

    def t_list_weekly_videos(self, a):
        w = self._weekly()
        if not w.get("items"):
            raise Need("이번 주 급상승 영상이 아직 올라오지 않았어요(대표가 학원월드 게시글을 올리면 자동으로 보여요). list_references로 내 분야 레퍼런스를 대신 볼 수 있어요.")
        return {"post_date": w.get("date"), "videos": [{**self._short(v, f"W{i}"), "post_analysis": (v.get("note") or "")[:600]}
                                                       for i, v in enumerate(w["items"], 1)]}

    def t_get_planning_material(self, a):
        from . import engine as E
        v = self._video(a["video"])
        if a.get("transcript_from") is not None:  # 긴 영상: 자막 뒷부분만
            return E.transcript_rest(v["id"], float(a["transcript_from"]))
        stage = "why" if a.get("stage") == "why" else "plan"
        text, folder = (E.plan_material(v, "", self._settings(), stage="why") if stage == "why"
                        else E.plan_material(v, a.get("my_story") or "", self._settings()))
        if stage == "why":
            th = folder / "원본썸네일.jpg"
            memo = (f"\n\n(콘봇 메모: 원본 썸네일 이미지를 함께 보냈어요. 위 지시문대로 '잘된 이유'를 정리해 save_why(video='{a['video']}', why)로 저장하고, "
                    "바로 wait_member(video, after=0)를 부르세요. 기획안은 아직 쓰지 마세요 — 회원이 화면에서 아이디어를 보낸 뒤예요.)")
            return {"_text": text + memo, "_images": [str(th)] if th.exists() else []}
        th = folder / "원본썸네일.jpg"
        memo = (f"\n\n(콘봇 메모: 자료 폴더 {folder}. 원본 썸네일 이미지를 아래에 함께 보냈어요 — 이미지에 적힌 문구를 직접 읽고 한국어로 옮기세요(비워 두지 말 것). "
                f"기획안을 다 쓰면 save_plan(video='{a['video']}', plan_markdown, thumb_top=윗줄, thumb_bottom=아랫줄(강조))으로 저장하세요. "
                "콘봇이 회원의 썸네일 템플릿으로 '우리 썸네일 시안'을 만들어 화면에 원본과 나란히 보여 주고, 시안 사진을 돌려줘요.)")
        return {"_text": text + memo, "_images": [str(th)] if th.exists() else []}

    def _flow_dir(self, video_ref):
        from . import planflow
        from .engine import HOME, _today
        return planflow.plan_dir(HOME, self._video(video_ref), _today())

    def t_save_why(self, a):
        from . import planflow
        try:
            planflow.save_why(self._flow_dir(a["video"]), _jsonish(a.get("why")) or {})
        except ValueError as e:
            raise Need(str(e))
        return {"saved": True, "next": "콘봇 화면에 '잘된 이유'가 떴어요. 회원에게는 '콘봇 화면에서 내 아이디어를 말해 주세요' 한 줄만 말하고, 바로 wait_member(video, after=0)를 부르세요."}

    def t_wait_member(self, a):
        from . import engine as E, gate, planflow
        folder = self._flow_dir(a["video"])
        d = planflow.wait(folder, int(a.get("after") or 0), timeout=40)
        if not d:
            return {"event": "waiting", "after": int(a.get("after") or 0),
                    "next": "회원이 아직 쓰는 중이에요. 대화에 아무것도 쓰지 말고 같은 after로 wait_member를 다시 부르세요. 15번(약 10분) 넘게 기다렸으면 멈추고 '다 쓰면 여기에 계속이라고 보내 주세요'라고 한 줄 말하세요."}
        try:
            planflow.mark_got(folder, d["n"], d["kind"])
        except OSError:
            pass
        if d["kind"] == "idea":
            how = gate.text("idea_check_prompt", self._settings())
            return {"_text": f"event: idea · n={d['n']}\n\n{how}\n\n---\n\n## 회원이 보낸 아이디어 (n={d['n']})\n{d['text']}\n\n"
                             f"(다음: 위 기준대로 확인해서 save_idea_check(video, check, n={d['n']})로 저장하고, 다시 wait_member(after={d['n']})를 부르세요. "
                             "대화에는 결과를 길게 쓰지 마세요 — 콘봇 화면에 떠요.)"}
        return {"_text": f"event: make_plan · n={d['n']}\n\n" + E.plan_instructions(folder, self._settings(), self._video(a["video"]))
                         + "\n\n(다음: 위 지시문대로 기획안과 대본을 써서 save_plan(video, plan_markdown, thumb_top, thumb_bottom)으로 저장하세요. "
                           "원본 자막·댓글·썸네일은 앞에서 받은 자료를 쓰세요.)"}

    def t_save_idea_check(self, a):
        from . import planflow
        try:
            c = planflow.save_check(self._flow_dir(a["video"]), _jsonish(a.get("check")) or {}, int(a.get("n") or 0))
        except ValueError as e:
            raise Need(str(e))
        if c.get("stale"):
            return {"saved": False, "next": f"회원이 그사이 아이디어를 다시 쓰기로 해서 이 확인 결과는 화면에 올리지 않았어요. 대화에 아무것도 쓰지 말고 "
                                             f"wait_member(video, after={int(a.get('n') or 0)})로 새 아이디어를 기다리세요."}
        return {"saved": True, "next": f"콘봇 화면에 확인 결과가 떴어요. 바로 wait_member(video, after={int(a.get('n') or 0)})를 부르세요."}

    def t_save_plan(self, a):
        from .engine import HOME, _today
        v = self._video(a["video"])
        folder = self._flow_dir(a["video"])
        from . import planflow as PF
        md, L = PF.stamp_length(a["plan_markdown"])
        (folder / "기획안.md").write_text(md, encoding="utf-8")
        out = {"saved": str(folder / "기획안.md"), "note": "콘봇 창의 '내 기획안'에서도 볼 수 있어요."}
        if L:
            out["script_length"] = L
            if not L["midroll"]:
                out["length_next"] = (f"대본이 약 {L['label']}({L['syllables']}음절)이라 8분 중간 광고를 못 붙여요. "
                                      "지어내서 늘리지 말고, 회원에게 '촬영 전 답할 것' 3개(답하면 늘어날 구간 표시)를 기획안 맨 위에 넣어 다시 save_plan 하세요. "
                                      "회원에게도 길이를 그대로 알려 주세요.")
        top, bot = str(a.get("thumb_top") or "").strip(), str(a.get("thumb_bottom") or "").strip()
        from . import thumbnail as TH
        if not (top or bot):
            top, bot = TH.lines_from_plan(a["plan_markdown"])
        if top or bot:
            try:
                p = TH.make_plan_thumb(folder, v["id"], top, bot, self._settings())
                out.update(thumbnail=str(p), _images=[str(p)],
                           thumb_note="회원 썸네일 템플릿으로 만든 시안이에요. 직접 보고 글씨가 잘리거나 어색하면 문구를 고쳐 다시 save_plan 하세요.")
            except Exception as e:  # noqa: BLE001
                out["thumb_error"] = f"썸네일 시안을 못 만들었어요: {str(e)[:120]}"
        else:
            out["thumb_note"] = "썸네일 문구(thumb_top·thumb_bottom)가 없어서 시안을 못 만들었어요. 원본 썸네일 문구를 옮겨 다시 저장하세요."
        return out

    # ---------- 썸네일 템플릿 ----------
    def _thumb_src(self, ref: str) -> Path:
        """유튜브 주소·영상 ID면 썸네일을 받아 두고, 아니면 회원 컴퓨터의 이미지 파일."""
        from . import collect
        ref = (ref or "").strip()
        m = re.search(r"(?:v=|youtu\.be/|shorts/|live/)([A-Za-z0-9_-]{11})", ref) or re.fullmatch(r"([A-Za-z0-9_-]{11})", ref)
        if m:
            p = Path(tempfile_dir()) / f"thumbref_{m[1]}.jpg"
            if not p.exists():
                collect.save_thumbnail(m[1], p)
            return p
        p = Path(ref).expanduser()
        if not p.exists():
            raise Need(f"'{ref}' 이미지를 못 찾았어요. 유튜브 영상 주소나 이미지 파일의 전체 경로를 주세요(find_folders로 폴더를 찾을 수 있어요).")
        return p

    def _thumb_pic(self, v, tag: str) -> Path | None:
        """사진 경로 또는 {file, sec}(영상의 한 장면)."""
        if not v:
            return None
        if isinstance(v, dict):
            from . import video as V
            f = Path(v["file"]).expanduser()
            if not f.exists():
                raise Need(f"'{v['file']}' 영상을 못 찾았어요.")
            out = Path(tempfile_dir()) / f"thumbframe_{tag}_{abs(hash((str(f), v.get('sec')))) % 10**8}.png"
            V._run([V.ffmpeg(), "-y", "-ss", str(float(v.get("sec") or 0)), "-i", str(f), "-frames:v", "1", str(out)])
            return out
        p = Path(str(v)).expanduser()
        if not p.exists():
            raise Need(f"'{v}' 사진을 못 찾았어요. 전체 경로를 주세요.")
        return p

    def t_thumb_reference(self, a):
        from . import thumbtpl as TT
        src = self._thumb_src(a["reference"])
        g = TT.grid_image(src, Path(tempfile_dir()) / f"thumbgrid_{abs(hash(str(src))) % 10**8}.jpg")
        return {"reference": str(src), "guide": TT.ROUGH_GUIDE, "_images": [str(g)]}

    def t_save_thumb_template(self, a):
        from .engine import HOME
        from . import thumbtpl as TT
        src = self._thumb_src(a["reference"])
        rough = a["rough"] if isinstance(a["rough"], dict) else json.loads(a["rough"])
        if not rough.get("texts"):
            raise Need("rough.texts(글줄 상자)가 비어 있어요. thumb_reference의 guide를 보고 잡아 주세요.")
        tpl = TT.refine(src, rough)
        TT.save(HOME, a["name"], src, tpl)
        comp, rep = TT.self_check(HOME, a["name"], Path(tempfile_dir()))
        lines = [{"line": i + 1, "role": t.get("role", ""), "font": TT.font_label(t.get("font", "")), "color": t.get("color") or t.get("segments"),
                  "글자높이": t.get("ink_h"), "자간": t.get("tracking"), "테두리": t.get("stroke_color") if t.get("stroke") else None,
                  "warn": t.get("warn")} for i, t in enumerate(tpl["texts"])]
        return {"saved": a["name"], "lines": TT.jsonable(lines), "bands": TT.jsonable(tpl.get("bands")),
                "check": "왼쪽(레퍼런스)과 오른쪽(다시 그림)의 글자 크기·위치·색·굵기를 비교하세요. 다르면 rough에서 그 줄의 상자·color_hint를 고치거나 "
                         "값(color, font: 'gothic-700' 등, tracking, stroke)을 직접 적어 다시 저장하세요. 같으면 회원에게 템플릿이 준비됐다고 알리세요.",
                "warnings": rep["warnings"], "_images": [str(comp)]}

    def t_list_thumb_templates(self, a):
        from .engine import HOME
        from . import thumbtpl as TT
        items = TT.listing(HOME)
        if not items:
            return {"templates": [], "note": "아직 썸네일 템플릿이 없어요. 회원에게 쓰고 싶은 썸네일(영상 주소)을 받아 thumb_reference → save_thumb_template 하세요."}
        return {"templates": items, "how": TT.FILL_GUIDE}

    def t_make_thumbs(self, a):
        from .engine import HOME, _today
        from . import thumbtpl as TT
        import shutil
        v = self._video(a["video"])
        root = HOME / "기획"
        olds = sorted(root.glob(f"*_{v['id']}")) if root.exists() else []
        folder = olds[-1] if olds else root / f"{_today().isoformat()}_{v['id']}"
        out_dir = folder / "썸네일"
        mats = out_dir / "_재료"
        only = a.get("_only")
        files, names, report, md, slides, jobs = [], [], [], ["# 썸네일 안", ""], [], []
        for k, it in enumerate(a["items"]):
            try:
                tpl0 = TT.load(HOME, it["template"])
            except FileNotFoundError:
                raise Need(f"'{it.get('template')}' 템플릿이 없어요. list_thumb_templates로 이름을 확인하세요.") from None
            photo = self._thumb_pic(it.get("photo"), f"bg{k}")
            person = self._thumb_pic(it.get("person"), f"p{k}")
            face = it.get("face")
            if person is not None and it.get("cutout"):
                try:
                    person = TT.cutout(person, Path(tempfile_dir()) / f"cut_{k}_{abs(hash(str(person))) % 10**8}.png", HOME)
                except Exception as e:  # noqa: BLE001
                    report.append({"template": it["template"], "note": f"인물 오려내기를 못 했어요({str(e)[:80]}). 인물 사진을 배경으로만 썼어요."})
                    photo, person = photo or person, None
            if person is not None and not face:
                raise Need("인물 사진(person)을 쓰려면 사진 안 얼굴 위치 face [x,y,w,h](0~1)가 필요해요. look_at_material로 사진을 보고 적어 주세요.")
            # 고치기(adjust_thumb)에서 다시 쓰려고 재료를 썸네일 폴더에 둔다
            mats.mkdir(parents=True, exist_ok=True)
            keep = {}
            for key, pth in (("photo", photo), ("person", person)):
                if pth is not None and Path(pth).parent != mats:
                    dst = mats / f"{k + 1}_{key}{Path(pth).suffix.lower()}"
                    shutil.copyfile(pth, dst)
                    pth = dst
                keep[key] = str(pth) if pth is not None else None
            photo = Path(keep["photo"]) if keep["photo"] else None
            person = Path(keep["person"]) if keep["person"] else None
            tpl = TT.apply_adjust(tpl0, it.get("adjust"))
            tags = []
            for j, g in enumerate(tpl.get("tags", [])):
                mine = (it.get("tags") or [])[j] if j < len(it.get("tags") or []) else {}
                if g.get("_hide") or mine is None or mine == {} and not g.get("text"):
                    continue
                tags.append(dict(g, **({"text": mine} if isinstance(mine, str) else mine)))
            name = TT.safe_name(f"{k + 1}_{it['template']}")
            r = TT.render(tpl, it.get("texts") or [], out_dir / f"{name}.jpg", photo=photo, person=person, face=face, tags=tags,
                          stickers=it.get("stickers"), folder=TT.tpl_root(HOME) / TT.safe_name(it["template"]), layers=True)
            slides.append(r.pop("_layers"))
            files.append(Path(r["file"]))
            names.append(f"{k + 1}. {it['template']}" + (f" — {it['title']}" if it.get("title") else ""))
            report.append({"no": k + 1, "template": it["template"], "file": r["file"], "warnings": r["warnings"]})
            jobs.append({kk: vv for kk, vv in it.items() if kk not in ("photo", "person", "cutout")} | keep)
            md += [f"## {k + 1}. {it['template']}", f"- 제목: {it.get('title', '')}",
                   "- 문구: " + " / ".join(x if isinstance(x, str) else "".join(s[0] for s in x) for x in (it.get("texts") or [])),
                   f"- 완성본(최상 퀄리티): 썸네일/{name}.jpg"]
            spec = TT.line_specs(tpl, it.get("texts") or [], r.get("lines", []))
            if spec:  # 미리캔버스에서 손볼 때 원래 값으로 되돌리는 표(가져오기는 일부 굵기·글꼴을 보통으로 바꿈)
                md.append("- 미리캔버스에서 손볼 때 원래 값(글꼴 · 크기 · 색):")
                md += [f"  - {x}" for x in spec]
            if photo is None and person is None and tpl.get("photo_guide"):
                md.append(f"- 넣을 사진: {tpl['photo_guide']}")
            md.append("")
        if not files:
            raise Need("만들 썸네일이 없어요. items를 확인하세요.")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "썸네일안.md").write_text("\n".join(md), encoding="utf-8")
        (out_dir / "작업.json").write_text(json.dumps({"video": a["video"], "items": jobs}, ensure_ascii=False, indent=1), encoding="utf-8")
        sheet = TT.contact(files, out_dir / "_모아보기.jpg", names)
        pptx = None
        try:  # 미리캔버스·캔바에서 'PPTX 가져오기'로 올리면 글자를 눌러 고칠 수 있는 파일
            pptx = str(TT.to_pptx(slides, out_dir / "썸네일_편집용.pptx"))
        except Exception as e:  # noqa: BLE001
            report.append({"note": f"편집용 파워포인트를 못 만들었어요({str(e)[:80]})."})
        if only is not None:
            return {"files": files, "report": report, "pptx": pptx}
        return {"folder": str(out_dir), "made": report, "_images": [str(sheet)], "editable_pptx": pptx,
                "fix_note": "회원이 말로 고치고 싶어 하면(문구·위치·크기·색·굵기·인물 위치) adjust_thumb으로 그 썸네일만 고쳐 다시 그리세요. 같은 최상 퀄리티로 나와요.",
                "pptx_note": ("완성본은 콘봇 그림(jpg)이에요 — 이게 최상 퀄리티예요. 회원이 미리캔버스에서 직접 더 손보고 싶어 하면 썸네일_편집용.pptx를 미리캔버스 편집 화면 → 업로드 → "
                              "'PDF·PPTX 가져오기'로 올리게 안내하세요. 가져오기는 일부 굵기·글꼴을 미리캔버스 기본으로 바꾸니, 썸네일안.md의 "
                              "'원래 값'(글꼴·크기·색)을 보고 미리캔버스 글꼴 메뉴에서 맞추면 완성도가 올라간다고 알려 주세요. 다른 프로그램(키노트·파워포인트)으로 바로 열면 글꼴이 없어 어긋나 보여요."),
                "check": "글씨가 인물과 겹치거나, 원본보다 작아졌다는 경고가 있으면 그 줄 글자 수를 원본에 맞춰 다시 만드세요. 사진이 없는 칸은 회원에게 어떤 사진이 필요한지 알려 주세요."}

    def t_adjust_thumb(self, a):
        """만든 썸네일 하나를 말로 고친다: 문구·위치·크기·색·굵기·인물 위치. 고치기 전 그림은 _이전 폴더에 남긴다."""
        from .engine import HOME
        from . import thumbtpl as TT
        import shutil
        v = self._video(a["video"])
        root = HOME / "기획"
        olds = sorted(root.glob(f"*_{v['id']}")) if root.exists() else []
        job_p = olds[-1] / "썸네일" / "작업.json" if olds else None
        if not job_p or not job_p.exists():
            raise Need("이 영상으로 만든 썸네일이 없어요. 먼저 make_thumbs로 만드세요.")
        job = json.loads(job_p.read_text(encoding="utf-8"))
        n = int(a["number"]) - 1
        if not 0 <= n < len(job["items"]):
            raise Need(f"{a['number']}번 썸네일이 없어요(1~{len(job['items'])}).")
        it = job["items"][n]
        if a.get("reset"):
            it["adjust"] = {}
        if a.get("texts"):
            it["texts"] = a["texts"]
        if a.get("title"):
            it["title"] = a["title"]
        if a.get("tags") is not None:
            it["tags"] = a["tags"]
        adj = it.setdefault("adjust", {})
        for part in ("lines", "tags"):  # 줄 번호별로 누적(같은 값은 더한다: '조금 더 위로'를 두 번 하면 두 번 올라감)
            for k, ch in (a.get(part) or {}).items():
                cur = adj.setdefault(part, {}).setdefault(str(k), {})
                for key, val in ch.items():
                    if key in ("dx", "dy"):
                        cur[key] = round(float(cur.get(key, 0)) + float(val), 4)
                    elif key == "scale":
                        cur[key] = round(float(cur.get(key, 1)) * float(val), 4)
                    elif key == "bolder":
                        cur[key] = int(cur.get(key, 0)) + int(val)
                    else:
                        cur[key] = val
        if a.get("person"):
            cur = adj.setdefault("person", {})
            for key, val in a["person"].items():
                cur[key] = round(float(cur.get(key, 0)) + float(val), 4) if key in ("dx", "dy") else round(float(cur.get(key, 1)) * float(val), 4)
        if a.get("background"):
            adj.setdefault("background", {}).update(a["background"])
        out_dir = job_p.parent
        name = TT.safe_name(f"{n + 1}_{it['template']}")
        before = out_dir / f"{name}.jpg"
        prev = out_dir / "_이전" / f"{name}_{time.strftime('%H%M%S')}.jpg"
        if before.exists():
            prev.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(before, prev)
        res = self.t_make_thumbs({"video": a["video"], "items": job["items"], "_only": n})
        rep = res["report"][n] if n < len(res["report"]) else {}
        comp = TT.compare_image(prev if prev.exists() else before, before, out_dir / "_이전" / "_비교.jpg", ("고치기 전", "고친 뒤"))
        return {"file": str(before), "warnings": rep.get("warnings", []), "adjust_now": adj, "_images": [str(comp)],
                "note": "회원에게 고친 뒤 모습을 보여 주고 더 고칠지 물어보세요. 되돌리려면 reset: true(템플릿 기본으로) — 고치기 전 그림은 썸네일/_이전 폴더에 있어요."}

    def t_list_plans(self, a):
        from .engine import HOME
        root = HOME / "기획"
        out = []
        for d in sorted(root.iterdir(), reverse=True) if root.exists() else []:
            try:
                v = json.loads((d / "video.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            p = d / "기획안.md"
            out.append({"no": len(out) + 1, "date": d.name[:10], "reference": v.get("title"), "has_plan": p.exists(),
                        "folder": str(d), "_p": p})
        n = int(a.get("read") or 0)
        full = out[n - 1]["_p"].read_text(encoding="utf-8") if 0 < n <= len(out) and out[n - 1]["has_plan"] else None
        for o in out:
            o.pop("_p")
        return {"plans": out[:30], **({"plan": full} if full else {})}

    def t_find_folders(self, a):
        name = (a.get("name") or "").strip().lower()
        if not name:
            raise Need("찾을 폴더 이름을 주세요.")
        home = Path.home()
        # 콘봇 작업 폴더(유잡스 기획/영상작업)를 먼저: 여기는 맥이 폴더 허락을 묻지 않는다
        roots = [self._work_root()] + [home / x for x in ("Desktop", "Downloads", "Documents", "Movies", "Videos", "영상편집")] + cloud_roots() + [home]
        seen, out = set(), []

        def walk(d: Path, depth: int):
            if depth > 3 or len(out) >= 15:
                return
            try:
                kids = [k for k in d.iterdir() if k.is_dir() and not k.name.startswith(".")]
            except OSError:
                return
            for k in kids:
                if k.name in ("Library", "AppData", "node_modules", "콘봇_완성", "작업", "models"):
                    continue
                if name in k.name.lower() and k not in seen:
                    seen.add(k)
                    try:
                        vids = sum(1 for f in k.iterdir() if f.suffix.lower() in (".mp4", ".mov", ".m4v", ".mkv"))
                    except OSError:
                        vids = 0
                    out.append({"folder": str(k), "videos": vids, "made": (k / "콘봇_완성" / "최종.mp4").exists()})
                walk(k, depth + 1)
        def scan():
            for r in roots:
                if r.is_dir():
                    walk(r, 1 if r != home else 3)
        # 맥은 '데스크탑·문서 폴더 접근 허용'을 처음 물을 때 회원이 누를 때까지 멈춘다 → 오래 기다리지 않고 안내한다
        th = threading.Thread(target=scan, daemon=True)
        th.start()
        th.join(20)
        if th.is_alive():
            note = ("맥이 회원 화면에서 '폴더 접근 허용'을 묻고 있을 수 있어요. 회원에게 화면에 뜬 알림에서 '허용'을 눌러 달라고 "
                    "안내한 뒤 다시 찾아보세요. 폴더 위치를 알면 make_video에 바로 주소를 넣어도 돼요.")
            return {"found": list(out), "note": note} if out else note
        if out:
            if any("CloudStorage" in o["folder"] or "드라이브" in o["folder"] or "My Drive" in o["folder"] for o in out):
                return {"found": out, "note": "구글 드라이브 폴더예요. 영상이 '온라인 전용'이면 콘봇이 처음 읽을 때 내려받느라 시간이 더 걸려요(1GB에 몇 분). 회원에게 그 폴더를 '오프라인 사용 가능'으로 해 두면 빠르다고 알려 주세요."}
            return {"found": out}
        return "그 이름의 폴더를 못 찾았어요. 회원에게 폴더가 어디 있는지 물어보세요(구글 드라이브라면 구글 드라이브 데스크톱 앱이 깔려 있어야 해요)."

    def t_make_video(self, a):
        if self.vjob["running"]:
            return "이미 영상을 만들고 있어요. video_status로 확인하세요."
        folder = self._folder(a["folder"])
        style = a.get("style") or self._settings().get("edit_style") or "유잡스 기본"
        self.vjob = {"running": True, "log": [], "error": None, "result": None, "folder": str(folder), "started": time.time()}

        def work():
            from . import video as V
            try:
                self.vjob["result"] = V.make(str(folder), style, log=self.vjob["log"].append)
            except Exception as e:
                self.vjob["error"] = str(e)[:400]
            finally:
                self.vjob["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return f"'{folder}' 편집을 시작했어요. 촬영 길이에 따라 수 분~수십 분 걸려요(처음 한 번은 받아쓰기 모델도 받아요). 30초~1분 간격으로 video_status로 확인하세요."

    def t_video_status(self, a):
        j = self.vjob
        if j["running"]:
            return {"running": True, "folder": j["folder"], "minutes": round((time.time() - j.get("started", time.time())) / 60, 1),
                    "recent_log": j["log"][-3:]}
        if j["error"]:
            return {"running": False, "error": j["error"], "detail_log": str(Path.home() / "유잡스 기획" / "영상오류.txt")}
        if j["result"]:
            r = j["result"]
            return {"running": False, "done": True, **r,
                    "next": ("get_video_lines로 자막을 읽고 오타·강조·챕터를 edit_video로 반영하세요. 편집 전에 회원에게 '편집 전 분석 보고'"
                             "(쓰이는 기능·새 기준·못 하는 것·heard_repeats 확인)를 보여 주고 확인받으세요. "
                             "결과의 pd_check(PD 검수)에 issues가 있으면 회원에게 넘기기 전에 고쳐 다시 만드세요. "
                             "회원이 파이널컷·프리미어·캡컷에서 더 고치고 싶다고 하면 edit_video의 export로 편집기용 파일을 만드세요.")}
        return {"running": False, "note": "이번 대화에서 만든 영상이 없어요."}

    def _out(self, folder: str) -> Path:
        f = self._folder(folder)
        if (f / "작업" / "edit.json").exists():
            return f
        if (f / "콘봇_완성" / "작업" / "edit.json").exists():
            return f / "콘봇_완성"
        raise Need("이 폴더에서 콘봇이 만든 영상을 찾지 못했어요. 먼저 make_video로 만드세요.")

    def t_get_video_lines(self, a):
        from . import video as V
        out = self._out(a["folder"])
        d = V.load_edit(str(out))
        lines = []
        for i, it in enumerate(d["items"], 1):
            x = {"no": i, "time": f"{int(it['s'] // 60)}:{int(it['s'] % 60):02d}", "text": it["t"]}
            for k, name in (("emph", "emphasis"), ("chapter", "chapter"), ("color", "color")):
                if it.get(k):
                    x[name] = it[k]
            lines.append(x)
        from . import fixdict
        sus = fixdict.repeat_suspects([x["text"] for x in lines])
        try:  # 소리로 다시 확인한 '같은 말 두 번'(받아쓰기가 한 번만 적은 곳) — 회원에게 확인받고 cut_suspects로 자른다
            heard = json.loads((Path(out) / "작업" / "repeat_suspects.json").read_text(encoding="utf-8"))
            for h in heard:
                h["line"] = next((i for i, it in enumerate(d["items"], 1) if it["s"] - 0.3 <= h["s"] <= it["e"] + 0.3), None)
        except (OSError, ValueError):
            heard = []
        return {"folder": str(out), "final": str(out / "최종.mp4"), "minutes_before": round(d["before"] / 60, 1),
                "minutes_after": round(d["after"] / 60, 1), "lines": lines,
                **({"repeat_suspects": sus} if sus else {}),
                **({"heard_repeats": heard} if heard else {}),
                "note": ("time은 원본 촬영 기준 시간이에요. 설명란 챕터 시간은 edit_video 결과의 chapters_at을 쓰세요. "
                         "모든 줄을 처음부터 끝까지 읽고 받아쓰기 오타(고유명사·외래어·전문용어, 예: 컴퍼넌스→컨퍼런스)는 fix로 고치세요 — "
                         "고친 말은 콘봇이 기억해 다음 영상부터 자동으로 고쳐요. repeat_suspects는 실수로 두 번 말한 것 같은 곳이에요: "
                         "읽어 보고 강조를 위한 반복이 아니면 drop(줄 통째) 또는 fix(그 줄에서 반복만 빼기)로 정리하세요. "
                         "heard_repeats는 확인받을 곳이에요: kind '같은 말 두 번'(받아쓰기는 한 번만 적었지만 소리로 다시 들어 보니 두 번, 또는 레퍼런스가 바로 되풀이한 말을 살리는 편집이라 자동으로 안 지운 곳). heard는 실제로 들린 말. "
                         "자동으로 지우지 않으니 회원에게 줄 번호와 들린 말을 보여 주고 확인받은 것만 edit_video의 cut_suspects(['R1'…])로 자르세요.")}

    STYLE_HOW = ("사진을 직접 보고 아래를 정해 save_edit_style로 저장하세요. 숫자(measured)는 출발점이에요.\n"
                 "- 자막: 글꼴 느낌(굵은 고딕이면 'Pretendard Black', 둥근 글씨면 'Jua', 두꺼운 제목체면 'Black Han Sans'), 크기(size≈글자 높이×1.3), 색, 테두리·그림자, 위치 y(1080 기준 가운데).\n"
                 "- 강조: 핵심 숫자·결론 줄을 자막 자체를 크게 하는지(mode 'big_sub'), 크기, 색. 그때 화면이 살짝 커지면 zoom.scale(1.05~1.15).\n"
                 "- 로고: 레퍼런스의 로고·채널 이름은 절대 가져오지 마세요. 자리(x,y)와 크기만 쓰고, 내용은 회원 것(logo.text = 회원 채널 이름, 회원이 로고 파일을 주면 logo.image = 파일 경로).\n"
                 "- 끼워 넣기: 화면 가득 B롤·작은 창 빈도와 길이(broll.per_min, avg_sec), 작은 창(캡처 카드) 크기·자리(popup.x·y는 픽셀 또는 '(W-w)/2' 같은 식, 왼쪽 위면 x 40·y 100), 뒤를 어둡게 하는지(popup.dim), 남의 영상일 때 출처 표시.\n"
                 "- 강조 줄 빈도: 큰 자막이 전체 줄의 몇 %인지 사진으로 세어 emphasis.per_min에 적고, 편집할 때 그만큼 강조 줄을 고르세요.\n"
                 "- 자막 상자: 글자 뒤에 검은 상자가 있으면 subtitle.box true, box_opacity(0~1), box_pad(상자 여백 px). 보통 굵기 글씨면 font 'Pretendard Medium'(굵으면 'Pretendard Bold').\n"
                 "- 강조 줄이 아래 자막과 다른 모양이면(예: 상자 없이 굵은 흰 글씨 + 핵심어만 노랑, 자막보다 위) emphasis.font·size·y·outline·shadow·highlight('#F5B82E')를 따로 주세요. highlight가 있으면 edit_video의 emphasis 문구(그 줄 안의 말)만 그 색이 돼요. 낱말이 하나씩 나타나면 emphasis.reveal 'word', 그때 화면 아래가 어두워지면 emphasis.darken(0~1, 보통 0.55), 살짝 확대되면 emphasis.zoom true.\n"
                 "- 챕터: chapter.mode — 'card'(가운데 카드), 'tabs'(왼쪽 위 번호 알약 탭, 지금 챕터 노랑·다음 챕터 이름 흐림), 'title'(검은 화면 'CHAPTER n'+제목), 'tabs+title'. 탭 자리 chapter.tabs.x·y·size.\n"
                 "- 자료 화면 위 말하는 사람 작은 창(오른쪽 둥근 창)이면 broll.pip = {enabled:true, x, y, w, h, radius, border}(1920×1080 기준). 끼워 넣기마다 pip:false로 끌 수 있어요.\n"
                 "- 작은 창(캡처 카드)에 흰 테두리가 없으면 popup.border 0, 모서리 둥글기 popup.radius. 휴대폰 화면 모양이면 frame 'phone', 테두리 없는 둥근 판이면 frame 'none'(끼워 넣기마다 frame·scale로 바꿀 수 있어요).\n"
                 "- 남의 영상 출처 표시 위치: broll.label {x, y, size}(아래 왼쪽이면 y 1050).\n"
                 "- 효과음(아주 중요): 레퍼런스에서 장면 종류마다 sound_check(source 'reference')로 소리 그림을 보고, 종류별 칸(popup·item·overlay·broll·emphasis·zoom·chapter)에 같은 소리(pop·whoosh·hit·ding·boom)를, 소리가 없는 자리는 'none'을 적으세요. 짐작으로 아무 데나 넣지 않기. 영상을 만든 뒤 sound_check(source 'mine')로 같은 자리에 들어갔는지 확인해요. 회원이 끄라고 할 때만 sfx.off true. 콘봇이 직접 만든 소리라 저작권 걱정이 없어요.\n"
                 "- 레퍼런스에 로고가 없으면 logo는 null로 두세요(회원 이름을 억지로 넣지 않기). 회원이 원하면 그때 넣기.\n"
                 "- 눈대중 금지: 레퍼런스에 나오는 요소(자료 카드·휴대폰·작은 창·탭·그래프)마다 look_at_reference(t)로 좌표 눈금 장면을 보고 [x,y,w,h]·그림 비율·테두리 두께·모서리·기울기를 재서 그 숫자를 그대로 저장하세요(popup.scale = w/1920, popup.aspect = 안쪽 그림 w/h, popup.border·radius는 px, 휴대폰은 phone_x·phone_y·phone_scale(=폭/1920)·phone_aspect(=높이/폭)·phone_tilt(도, 위가 왼쪽으로 기울면 -)). 자료 비율이 레퍼런스와 다르면 콘봇이 주인공 쪽으로 잘라 맞춰요.\n"
                 "- 휴대폰 목업에는 세로 영상(쇼츠)을 넣으세요. list_materials에 세로 자료가 없으면 회원에게 쇼츠 파일(또는 링크)을 달라고 하고, 그때까지 비교판에 '다름'으로 솔직히 표시하세요. 가로 자료를 넣으면 사람 쪽을 세로로 잘라요.\n"
                 "- 확대(줌)는 레퍼런스를 재서 규칙으로: zoom.emphasis 'push'(강조 줄 동안 1.0→push_to까지 초당 push_rate로 천천히 당기고 줄 끝에 바로 원래대로) 또는 'punch'(순간 확대 scale, ease초), zoom.open {from, sec}(첫 장면에서 확대된 채 시작해 빠지기). 강조 줄이 아닌 곳의 순간 확대는 edit_video zoom 줄 번호로, 그 소리는 sfx.zoom. 애드 스타일 잰 값: 강조 줄 push 1.0→1.2(초당 0.06), 첫 2초 1.2→1.0, 그 밖엔 확대 없음, 확대에 효과음 없음.\n"
                 "- 모션그래픽 자막: 레퍼런스의 화면 가득 그래픽 위에 핵심어가 따로 뜨면(예: 위쪽 노란 '풀 자동화', 그래프 선 끝 '조회수'·'매출') inserts의 keywords와 mg 데이터의 at·up_at·down_at으로 말이 나오는 때에 맞춰 넣으세요.\n"
                 "- 모션그래픽(그래프) 장면은 measure_graphic(t, x)으로 선 굵기·빛번짐·배경 질감을 재서 style.mg에 넣으세요.\n"
                 "- 숫자로 못 재는 것(모션 그래픽 모양, 손글씨 강조 등)은 notes에 적어 두세요.\n"
                 "- 먼저 '전체 흐름' 사진을 모두(건너뛰지 말고) 보고 inventory를 만드세요: 시간 / 요소(자막·강조 자막·챕터 표시·자료 화면·작은 창·말하는 사람 작은 창·확대·컷·전환·글자 그래픽·효과음 자리) / 모양 / 위치 / 크기 / 움직임. 애매한 순간은 look_at_reference(start, end, every 0.1)로 확대해 보세요.\n"
                 "- inventory에서 콘봇이 아직 못 만드는 요소는 cannot_do에 적고 회원에게 솔직히 말하세요.\n"
                 "- 편집 전 분석 보고(261203, 꼭): 스타일을 저장한 뒤 편집에 들어가기 전에 회원에게 장면 사진(look_at_reference)과 함께 네 칸으로 보여 주고 확인받으세요. "
                 "① 콘봇에 원래 있는 기능 중 이 레퍼런스에 쓰이는 것 ② 이 레퍼런스에서 새로 잰 기준과 값(쉼 길이·컷 박자(cuts.shot_median)·확대 배율·사진 나오는 때·효과음 자리) "
                 "③ 콘봇이 아직 못 하는 것(cannot_do) ④ 촬영본에서 애매한 곳(get_video_lines의 heard_repeats — 지울지 회원이 정함). 회원이 '좋아요'라고 한 뒤에 edit_video.\n"
                 "- 영상 형식(261203+): measured.format(고정 카메라·들고 찍는 브이로그·자료 화면+목소리)을 먼저 보고 보고서 ①에 적으세요. 브이로그·자료 화면이면 확대(zoom)는 숫자로 재지 않았으니(카메라 흔들림을 확대로 잘못 잼) 사진을 보고 정말 펀치 확대가 있을 때만 켜세요.\n"
                 "- 말버릇(261203+): measured.pace.habits의 reaction_per_min(남은 '아·어' 리액션)·repeat_per_min(바로 되풀이한 말)으로 cut.keep_reactions·cut.repeat_policy가 정해져요. "
                 "keep_reactions true면 '아 진짜?' 같은 리액션은 남기고 늘어지는 '어…'만 지워요. repeat_policy 'confirm'이면 쉬지 않고 바로 되풀이한 말은 자동으로 지우지 않고 heard_repeats에 올려 확인받아요. 보고서 ②에 이 두 값과 이유를 적으세요.\n"
                 "- 쉼 길이(261203+): cut.pause_q는 레퍼런스 쉼 길이 분포(10·25·50·75·90·97%)예요. 짧은 쉼은 짧게, 문장 사이 쉼은 레퍼런스 긴 쉼만큼 남겨요(중앙값 하나로 다 줄이던 것보다 최종본 길이가 91~98% → 96~101%로 맞음).\n"
                 "- 자막 확인(261203+): measured.subtitle.found가 false이고 static_text true면 같은 글씨가 계속 떠 있는 이름표·로고, unsure true면 자리가 들쭉날쭉해 무늬·라벨을 글씨로 잡은 것이에요(그때 기본 자막 모양이 쓰이니 꼭 직접 재기). 자막_확인.jpg(찾은 자막 줄 6곳)를 꼭 보고, 자막이 아닌 것(무늬·이름표)을 잡았으면 subtitle 값을 장면 사진에서 직접 재서 고치세요. steady가 0.6보다 낮으면 자리가 들쭉날쭉한 것이라 의심하세요.\n"
                 "- 생활·리뷰 그래픽(261203+): 검색창에 글자가 쳐지고 결과가 뜸 → mg 'search', 왼쪽·오른쪽 두 가지 비교 이름표·값 칩 → 'compare', 순위·가격 꼬리표 → 'tags', 라벨·성분표 카드+돋보기 → 'spec', 동그란 사진 창+물음표 → 'inset'. "
                 "이 틀로도 안 되는 그래픽(3D로 돌아가는 카드, 실제 앱 화면 녹화 등)은 비슷한 틀로 몰래 바꾸지 말고 보고서 ③에 '직접 만들어 넣을 그래픽'으로 시간·장면 사진과 함께 적고, 회원이 만든 그림·영상 파일을 주면 inserts로 넣으세요.\n"
                 "- 사진·자료는 그 대상을 말하는 순간에(개선판 기본): edit_video inserts에 word로 그 낱말을 주세요(레퍼런스가 늦게 띄워도).\n"
                 "- 모션그래픽: 레퍼런스의 모션그래픽 장면마다 motion_kinds의 틀 중 같은 방식(막대 비교·벌어지는 그래프·카운트업·큰 글씨·아이콘 목록·점 판)을 골라 inventory에 적어 두고, 편집할 때 inserts kind 'mg'로 넣어요. 휴대폰 안에서 쇼츠가 재생되는 장면은 popup + frame 'phone'(세로 영상이 실제로 재생돼요).\n"
                 "저장한 뒤: edit_video로 회원 영상에 넣을 자리를 정하고(아직 만들지 않아도 돼요), storyboard(make)로 장면마다 '레퍼런스 방식·더 개선된 방식' 사진을 만들어 회원이 장면마다 고르게 하고(콘봇 앱 '스토리보드로 고르기'에서도 고를 수 있어요, 기존 방식은 보여 주지 않아요), compare_board로 레퍼런스(왼쪽)와 시안(오른쪽)을 요소마다 나란히 보여 주고(ref_box·our_box를 꼭 재서 넣기) '같음/비슷/다름/못 함'을 정직하게 표시해요. 회원이 줄마다 좋다고 하면 그때 영상을 만들어요. 콘봇이 못 하는 요소를 다른 것으로 몰래 바꾸지 마세요.")

    def t_analyze_edit_style(self, a):
        from . import style as SY
        name = SY.safe(a.get("name") or "내 스타일")
        d = SY.styles_dir() / name
        job = getattr(self, "_sjob", None)
        if job and job["name"] == name and job["running"]:
            return {"status": "재는 중", "recent_log": job["log"][-3:], "next": "1분쯤 뒤 다시 부르세요."}
        if job and job["name"] == name and job.get("error"):
            err = job["error"]
            self._sjob = None
            raise Need(err)
        rep_p = d / "report.json"
        if rep_p.exists() and not (a.get("url") or a.get("file")) or (job and job["name"] == name and job.get("done")):
            rep = json.loads(rep_p.read_text(encoding="utf-8"))
            draft = SY.draft_style(rep, name)
            draft["source_url"] = a.get("url") or rep.get("source")
            if draft.get("logo"):  # 레퍼런스에 로고가 있을 때만 그 자리에 회원 채널 이름
                draft["logo"]["text"] = (self._me().get("name") or "")
            self._sjob = None
            shots = [str(d / x["file"]) for x in rep.get("shots", [])][:4]
            tl = [str(d / x) for x in rep.get("timeline") or []]
            return {"status": "다 쟀어요", "measured": {k: rep.get(k) for k in ("duration", "format", "a_roll_share", "subtitle", "logo", "grade", "zoom", "sfx", "cuts", "pace")},
                    "broll": rep.get("broll"),
                    "draft_style": draft, "photos": [Path(p).name for p in shots], "timeline_pages": len(tl),
                    "how_to_use": self.STYLE_HOW, "_images": tl[:9] + shots}
        if not (a.get("url") or a.get("file")):
            raise Need("레퍼런스 영상 링크(url)나 파일(file)을 주세요.")
        self._sjob = {"name": name, "running": True, "log": [], "error": None, "done": False}

        def work():
            from . import collect
            try:
                src = Path(a["file"]).expanduser() if a.get("file") else collect.download_video(a["url"], d, log=self._sjob["log"].append)
                SY.analyze(src, d, log=self._sjob["log"].append)
                self._sjob["done"] = True
            except Exception as e:  # noqa: BLE001
                self._sjob["error"] = f"스타일을 재지 못했어요: {str(e)[:200]}"
            finally:
                self._sjob["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return {"status": "시작", "next": "2~5분 걸려요. 1분쯤 뒤 같은 이름으로 다시 부르세요(url 없이)."}

    def t_compare_board(self, a):
        from PIL import Image, ImageDraw, ImageFont
        from . import style as SY
        from . import video as V
        from . import compose
        rows = _jsonish(a.get("rows")) or []
        if not rows:
            raise Need("rows가 비었어요. 레퍼런스 요소마다 {what, ref_t, our_t, status, note}를 주세요.")
        if a.get("three"):
            return self._board_three(a, rows)
        look = SY.load(a["name"])
        if not look:
            raise Need(f"'{a['name']}' 스타일이 없어요.")
        d = SY.styles_dir() / SY.safe(a["name"])
        rep = json.loads((d / "report.json").read_text(encoding="utf-8")) if (d / "report.json").exists() else {}
        ref = Path(rep.get("source") or d / "ref.mp4")
        if not ref.exists():  # 분석한 뒤 폴더를 옮겼으면 스타일 폴더 안 사본으로
            ref = d / "ref.mp4"
        out = self._out(a["folder"])
        dst = d / "비교판"
        ours = V.preview(str(out), look, [float(r.get("our_t") or 0) for r in rows], str(dst / "_ours"))
        fnt = ImageFont.truetype(str(compose.Path(compose.__file__).resolve().parents[1] / "ui" / "fonts" / "Pretendard-Bold.otf"), 30)
        tw, th, head = 800, 450, 64
        color = {"같음": (60, 170, 90), "비슷": (230, 160, 30), "다름": (220, 100, 40), "못 함": (210, 60, 60)}
        checked = []
        try:  # 시안에 콘봇이 실제로 놓은 자리(자료 카드·휴대폰)는 직접 잰 값을 쓴다 — 눈대중보다 정확
            placed = json.loads((dst / "_ours" / "boxes.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            placed = {}
        for k, r in enumerate(rows):
            if r.get("ref_box") and not r.get("our_box") and placed.get(str(k)):
                r["our_box"] = placed[str(k)]
            dif = _box_diff(r.get("ref_box"), r.get("our_box"))
            if dif:
                r["diff"] = dif["text"]
                if dif["bad"] and r.get("status") in ("같음", "비슷"):
                    r["status"] = "다름"
                checked.append({"what": r.get("what"), "status": r.get("status"), "diff": dif["text"]})
        pages, per = [], 4
        for pi in range(0, len(rows), per):
            chunk = rows[pi:pi + per]
            gap = 44  # 잰 차이 글 자리
            page = Image.new("RGB", (tw * 2 + 30, (th + head + gap) * len(chunk) + 70), (24, 24, 24))
            dr = ImageDraw.Draw(page)
            dr.text((10, 18), "레퍼런스 (왼쪽)   ·   내 영상에 입힌 시안 (오른쪽)", font=fnt, fill=(255, 210, 0))
            for k, r in enumerate(chunk):
                y = 70 + k * (th + head + gap)
                st = str(r.get("status") or "")
                dr.rectangle((0, y, page.width, y + head - 8), fill=(40, 40, 40))
                dr.text((14, y + 12), f"{pi + k + 1}. {r.get('what', '')}", font=fnt, fill=(255, 255, 255))
                if st:
                    w_ = int(dr.textlength(st, font=fnt)) + 28
                    dr.rounded_rectangle((page.width - w_ - 14, y + 8, page.width - 14, y + head - 16), 10, fill=color.get(st, (90, 90, 90)))
                    dr.text((page.width - w_ - 14 + 14, y + 12), st, font=fnt, fill=(255, 255, 255))
                if r.get("note"):  # 제목과 겹치지 않게 제목 뒤에
                    nx = max(420, int(dr.textlength(f"{pi + k + 1}. {r.get('what', '')}", font=fnt)) + 50)
                    dr.text((nx, y + 14), str(r["note"])[:40], font=fnt, fill=(190, 190, 190))
                try:
                    fr = Path(tempfile_dir()) / f"_ref_{pi + k}.jpg"  # 회원이 보는 비교판 폴더에 찌꺼기를 남기지 않게
                    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-ss", f"{float(r.get('ref_t') or 0):.2f}", "-i", str(ref),
                                    "-frames:v", "1", "-vf", f"scale={tw}:{th}", str(fr)], check=True)
                    page.paste(Image.open(fr).convert("RGB").resize((tw, th)), (0, y + head))
                except Exception:  # noqa: BLE001
                    dr.text((20, y + head + 20), "레퍼런스 장면을 못 꺼냈어요", font=fnt, fill=(200, 80, 80))
                page.paste(Image.open(ours[pi + k]).convert("RGB").resize((tw, th)), (tw + 30, y + head))
                for bx, ox in ((r.get("ref_box"), 0), (r.get("our_box"), tw + 30)):  # 잰 자리 표시
                    if isinstance(bx, (list, tuple)) and len(bx) == 4:
                        sx = tw / 1920
                        dr.rectangle((ox + bx[0] * sx, y + head + bx[1] * sx, ox + (bx[0] + bx[2]) * sx, y + head + (bx[1] + bx[3]) * sx),
                                     outline=(0, 220, 255), width=2)
                if r.get("diff"):  # 사진 아래 줄에(자막을 가리지 않게)
                    tf = ImageFont.truetype(fnt.path, 24)
                    dr.text((tw + 40, y + head + th + 6), "잰 차이: " + str(r["diff"])[:60], font=tf, fill=(0, 220, 255))
            p = dst / f"비교판_{pi // per + 1:02d}.jpg"
            page.save(p, quality=85)
            pages.append(str(p))
        return {"pages": [Path(p).name for p in pages], "folder": str(dst), "measured": checked,
                "next": "회원에게 비교판을 보여 주고 줄마다 '좋아요/고쳐 주세요'를 물어보세요. '못 함'이 남아 있으면 숨기지 말고 그대로 알려요.",
                "_images": pages}

    def t_measure_graphic(self, a):
        from PIL import Image
        from . import motion
        from . import style as SY
        from . import video as V
        d = SY.styles_dir() / SY.safe(a["name"])
        rep = json.loads((d / "report.json").read_text(encoding="utf-8")) if (d / "report.json").exists() else {}
        src = Path(rep.get("source") or d / "ref.mp4")
        if not src.exists():
            src = d / "ref.mp4"
        if not src.exists():
            raise Need("레퍼런스 영상이 없어요. analyze_edit_style을 먼저 불러 주세요.")
        fr = Path(tempfile_dir()) / f"mg_{abs(hash((str(src), a['t']))) % 10**8}.png"
        subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-ss", f"{float(a['t']):.3f}", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=1920:1080", str(fr)], check=True)
        m = motion.measure(Image.open(fr), int(a["x"]) if a.get("x") is not None else None)
        look = {"bg_mean": m["bg_mean"], "grain": m["grain"], "blotch": round(m["blotch"] * 1.15, 2),
                "vignette": round(max(0.3, m["vignette"] - 0.07), 2)}
        ls = sorted(m["lines"], key=lambda l: -sum(l["color"]))
        whites = [l for l in m["lines"] if max(l["color"]) - min(l["color"]) < 30 and l["width"] >= 5]
        yellows = [l for l in m["lines"] if l["color"][0] - l["color"][2] > 80]
        if whites:
            look.update(line_w=whites[0]["width"], white=whites[0]["color"])
        if yellows:
            y = yellows[0]
            look.update(yellow=[y["color"][0], y["color"][1], min(y["color"][2], 60)], glow_yellow=round(min(2.0, y["glow"] * 12), 2),
                        glow_r_yellow=max(8, y["glow_px"] // 2 - 3))
        return {"measured": m, "look": look, "_images": [str(fr)],
                "how": "look을 save_edit_style의 style.mg로 저장하세요(다른 값은 그대로 두기). 선이 하나도 안 잡히면 x를 선이 지나는 세로줄로 다시 주세요(look_at_reference t로 눈금을 보고)."}

    def t_storyboard(self, a):
        from . import video as V
        out = self._out(a["folder"])
        act = a.get("action") or "get"
        if act == "choose":
            ch = _jsonish(a.get("choices")) or {}
            if not isinstance(ch, dict) or not ch:
                raise Need("choices를 {key: 'ref' 또는 'plus'}로 주세요. key는 storyboard get의 cuts[].key예요.")
            board = {}
            for k, v in ch.items():
                board = V.board_choose(str(out), str(k), "plus" if str(v) in ("plus", "개선", "더 개선된 방식") else "ref")
            return {"board": board, "next": "edit_video(또는 콘봇 앱 '고른 대로 영상 만들기')로 다시 만들면 고른 방식이 들어가요."}
        sb = out / "작업" / "스토리보드" / "storyboard.json"
        if act == "make" or not sb.exists():
            res = V.storyboard(str(out))
        else:
            res = json.loads(sb.read_text(encoding="utf-8"))
        cuts = res.get("cuts") or []
        pages = self._board_pages(cuts, out / "작업" / "스토리보드")
        return {"cuts": [{k: c.get(k) for k in ("key", "time", "label", "line", "choice", "why")} for c in cuts], "_images": pages,
                "how": "사진마다 왼쪽=레퍼런스 방식, 오른쪽=더 개선된 방식. 회원에게 장면마다 why(개선 방식이 바꾸는 것)를 한 줄로 설명하고 고르게 하세요."}

    @staticmethod
    def _board_pages(cuts, dst: Path) -> list[str]:
        from PIL import Image, ImageDraw, ImageFont
        from . import compose
        fp = str(compose.Path(compose.__file__).resolve().parents[1] / "ui" / "fonts" / "Pretendard-Bold.otf")
        f26 = ImageFont.truetype(fp, 26)
        tw, th, head, gap, per = 720, 405, 52, 14, 4
        pages = []
        for pi in range(0, len(cuts), per):
            chunk = cuts[pi:pi + per]
            page = Image.new("RGB", (tw * 2 + gap * 3, (head + th + gap) * len(chunk) + gap), (24, 24, 24))
            dr = ImageDraw.Draw(page)
            for k, c in enumerate(chunk):
                y = gap + k * (head + th + gap)
                dr.text((gap, y + 10), f"{c.get('time', '')}  {c.get('label', '')}  [{c.get('key')}]", font=f26, fill=(255, 255, 255))
                for j, key in enumerate(("ref_img", "plus_img")):
                    x = gap + j * (tw + gap)
                    try:
                        page.paste(Image.open(c[key]).convert("RGB").resize((tw, th)), (x, y + head))
                    except Exception:  # noqa: BLE001
                        pass
                    if (c.get("choice") == "plus") == (j == 1):
                        dr.rectangle((x - 3, y + head - 3, x + tw + 2, y + head + th + 2), outline=(252, 201, 86), width=4)
            p = dst / f"스토리보드_{pi // per + 1:02d}.jpg"
            page.save(p, quality=82)
            pages.append(str(p))
        return pages

    def t_sound_check(self, a):
        from . import style as SY
        from . import video as V
        evs = [(float(e.get("t") or 0), str(e.get("what") or "")) for e in (_jsonish(a.get("events")) or []) if isinstance(e, dict)]
        if not evs:
            raise Need("events가 비었어요. [{t: 초, what: '무슨 장면'}]으로 주세요.")
        if a.get("source") == "mine":
            src = self._out(a.get("folder") or "") / "최종.mp4"
        else:
            d = SY.styles_dir() / SY.safe(a.get("name") or "")
            rep = json.loads((d / "report.json").read_text(encoding="utf-8")) if (d / "report.json").exists() else {}
            src = Path(rep.get("source") or d / "ref.mp4")
            if not src.exists():
                src = d / "ref.mp4"
        if not src.exists():
            raise Need("소리를 볼 영상을 찾지 못했어요.")
        out = Path(tempfile_dir()) / f"sound_{abs(hash((str(src), tuple(evs)))) % 10**8}.jpg"
        SY.sound_picture(src, evs[:18], out, V.ffmpeg())
        return {"_images": [str(out)], "how": "위=전체 소리, 아래=낮은 소리 확대, 하늘색 선=장면 시작. 짧은 한 음 덩어리=pop, 넓게 터진 뒤 길게 꼬리=boom, "
                "점점 밝아지는 잡음=whoosh, 낮게 '쿵'=hit, 말소리 줄무늬만=없음('none'). style.sfx 칸: popup(작은 창·휴대폰), item(아이콘 목록 항목마다), "
                "overlay(점 판 등 얹는 그래픽), broll(화면 가득 자료·모션그래픽), emphasis(강조 줄), zoom(순간 확대), chapter(챕터 화면)."}

    def t_background_music(self, a):
        from . import bgm as B
        from . import run as R
        act = a.get("action") or "list"
        s = R.load_settings()
        cur = dict(s.get("bgm") or {})
        if act == "set":
            for k in ("intro", "outro", "under"):
                if k in a:
                    v = str(a.get(k) or "")
                    if v and not B.known(v) and Path(v).expanduser().suffix.lower() in B.AUDIO_EXT:
                        v = B.add_mine(v)  # 회원 컴퓨터의 음악 파일 경로를 주면 '내 음악'으로 넣는다
                    if v and not B.known(v):
                        raise Need(f"없는 음악이에요: {v}. 있는 것: {', '.join(x['name'] for x in B.names())}. 회원 음악 파일이면 전체 경로를 주세요.")
                    cur[k] = v
            for k in ("intro_sec", "outro_sec"):
                if a.get(k) is not None:
                    cur[k] = max(2.0, min(60.0, float(a[k])))
            s["bgm"] = cur
            R.save_settings(s)
            return {"saved": cur, "next": "다음에 만드는(또는 edit_video로 다시 만드는) 영상부터 들어가요."}
        if act == "reel":
            f = self._folder(a.get("folder") or "")
            p = B.reel(f / "콘봇_배경음악_들어보기.wav")
            return {"file": str(p), "order": list(B.CATALOG), "how": "회원에게 파일을 열어 들어 보라고 하세요. 12초씩 목록 순서대로 나와요."}
        return {"music": B.names(), "now": cur}

    def t_sfx_list(self, a):
        from . import sfx
        return {"sounds": sfx.names(), "count": len(sfx.CATALOG)}

    def _board_three(self, a, rows):
        """비교: 레퍼런스 원본 | 레퍼런스 방식 | 더 개선된 방식(감독판). 회원이 레퍼런스 방식과 개선 방식 중 고른다.
        콘봇 기본(기존 방식)은 회원에게 보여 주지 않는다(회원 요청)."""
        from PIL import Image, ImageDraw, ImageFont
        from . import style as SY
        from . import video as V
        from . import compose
        look = SY.load(a["name"])
        if not look:
            raise Need(f"'{a['name']}' 스타일이 없어요.")
        base_look = {k: v for k, v in look.items() if k != "plus"}
        plus_look = SY.with_plus({**base_look, "plus": {"items": _jsonish(a.get("plus_items")) or list(SY.PLUS)}})
        d = SY.styles_dir() / SY.safe(a["name"])
        rep = json.loads((d / "report.json").read_text(encoding="utf-8")) if (d / "report.json").exists() else {}
        ref = Path(rep.get("source") or d / "ref.mp4")
        if not ref.exists():
            ref = d / "ref.mp4"
        out = self._out(a["folder"])
        dst = d / "비교판"
        ts = [float(r.get("our_t") or 0) for r in rows]
        mine = V.preview(str(out), base_look, ts, str(dst / "_ref"))
        ej = out / "작업" / "edit.json"
        ed = json.loads(ej.read_text(encoding="utf-8"))
        tmp = out / "작업" / "_three_plus.json"
        tmp.write_text(json.dumps(dict(ed, board={f"ins:{n}": "plus" for n in range(len(ed.get("inserts") or []))}),
                                  ensure_ascii=False), encoding="utf-8")
        plus = V.preview(str(out), V.apply_board(plus_look, {"emph": "plus", "talk": "plus"}), ts, str(dst / "_plus"), edit_json=tmp)
        fp = str(compose.Path(compose.__file__).resolve().parents[1] / "ui" / "fonts" / "Pretendard-Bold.otf")
        f30, f22 = ImageFont.truetype(fp, 30), ImageFont.truetype(fp, 22)
        tw, th, head, gap = 600, 338, 60, 12
        cols = ["레퍼런스 원본", "레퍼런스 방식", "더 개선된 방식"]
        pages, per = [], 3
        for pi in range(0, len(rows), per):
            chunk = rows[pi:pi + per]
            W = tw * 3 + gap * 4
            page = Image.new("RGB", (W, 110 + (head + th + 70) * len(chunk)), (24, 24, 24))
            dr = ImageDraw.Draw(page)
            for c, name in enumerate(cols):
                dr.text((gap + c * (tw + gap), 30), name, font=f30, fill=(255, 210, 0) if c == 2 else (255, 255, 255))
            for k, r in enumerate(chunk):
                y = 90 + k * (head + th + 70)
                dr.rectangle((0, y, W, y + head - 10), fill=(40, 40, 40))
                dr.text((14, y + 12), f"{pi + k + 1}. {r.get('what', '')}", font=f30, fill=(255, 255, 255))
                imgs = []
                try:
                    fr = Path(tempfile_dir()) / f"_r3_{pi + k}.jpg"
                    subprocess.run([V.ffmpeg(), "-v", "error", "-y", "-ss", f"{float(r.get('ref_t') or 0):.2f}", "-i", str(ref),
                                    "-frames:v", "1", "-vf", f"scale={tw}:{th}", str(fr)], check=True)
                    imgs.append(str(fr))
                except Exception:  # noqa: BLE001
                    imgs.append(None)
                imgs += [mine[pi + k], plus[pi + k]]
                for c, p in enumerate(imgs):
                    x = gap + c * (tw + gap)
                    if p:
                        page.paste(Image.open(p).convert("RGB").resize((tw, th)), (x, y + head))
                    if c == 2:
                        dr.rectangle((x - 3, y + head - 3, x + tw + 2, y + head + th + 2), outline=(255, 210, 0), width=3)
                for c, key in ((1, "ref_note"), (2, "plus_note")):
                    if r.get(key):
                        dr.text((gap + c * (tw + gap), y + head + th + 10), str(r[key])[:30], font=f22, fill=(200, 200, 200))
            p = dst / f"세가지비교_{pi // per + 1:02d}.jpg"
            page.save(p, quality=85)
            pages.append(str(p))
        return {"pages": [Path(p).name for p in pages], "folder": str(dst), "plus": SY.PLUS, "_images": pages,
                "next": "회원에게 줄마다 '레퍼런스 방식'과 '더 개선된 방식' 중 고르게 하세요. 개선 방식을 고르면 save_edit_style로 "
                        "style.plus = {use: true, items: [고른 것: keyword_pop·face_zoom·breath·numbers]}를 저장해요(레퍼런스 방식이면 use: false)."}

    def t_motion_kinds(self, a):
        from . import motion
        return {"kinds": motion.KINDS, "note": "full은 화면 가득(스타일에 pip가 켜져 있으면 말하는 사람 작은 창이 같이 나와요), overlay는 말하는 화면 위에 얹어요(list·dots는 왼쪽, board·subscribe는 화면 전체; x·y로 자리 조정). board는 레퍼런스의 설명 도식(어둡게 깐 말하는 화면 위 카드·화살표·패널·사진 카드)을 같은 자리·크기로 그려요: 레퍼런스 장면을 look_at_reference(t)로 보고 layout·카드 글·순서를 그대로 옮기고, 카드마다 at_line(그 말이 나오는 자막 줄)을 주세요. 그래픽 길이는 dur 대신 end_line(그 줄이 끝날 때까지)으로 줄 수 있어요. 카드 사진은 list_materials의 자료 이름을 image·photo에 쓰면 돼요."}

    def t_look_at_reference(self, a):
        from . import style as SY
        from . import compose
        from . import video as V
        d = SY.styles_dir() / SY.safe(a["name"])
        rep = json.loads((d / "report.json").read_text(encoding="utf-8")) if (d / "report.json").exists() else {}
        if a.get("page"):
            tl = rep.get("timeline") or []
            k = int(a["page"]) - 1
            if not (0 <= k < len(tl)):
                raise Need(f"전체 흐름 사진은 1~{len(tl)}장이에요.")
            return {"page": k + 1, "of": len(tl), "_images": [str(d / tl[k])]}
        src = Path(rep.get("source") or d / "ref.mp4")
        if not src.exists():
            src = d / "ref.mp4"
        if not src.exists():
            raise Need("레퍼런스 영상이 없어요. analyze_edit_style을 먼저 불러 주세요.")
        if a.get("t") is not None:  # 한 장면을 원래 크기 + 좌표 눈금으로: 요소의 자리·크기·테두리를 재는 용도
            out = Path(tempfile_dir()) / f"grid_{abs(hash((str(src), a['t']))) % 10**8}.jpg"
            compose.grid_frame(src, float(a["t"]), out, ffmpeg=V.ffmpeg(), zoom=a.get("zoom"))
            return {"t": float(a["t"]), "_images": [str(out)],
                    "how": "눈금은 1920×1080 기준(굵은 선 100px, 가는 선 50px). 요소마다 [x, y, w, h], 테두리 두께, 모서리 둥글기, 기울기를 재서 "
                           "스타일 값(popup.x·y·scale(=w/1920)·aspect(=그림 w/h)·border·radius, phone_x·phone_y·phone_scale·phone_tilt 등)에 그대로 넣고, "
                           "compare_board의 ref_box에도 적으세요. 작은 요소는 zoom [x, y, w, h]로 그 부분만 크게 볼 수 있어요."}
        start = float(a.get("start") or 0)
        every = max(0.04, float(a.get("every") or 0.5))
        end = float(a["end"]) if a.get("end") is not None else start + every * 23
        out = Path(tempfile_dir()) / f"ref_{abs(hash((str(src), start, end, every))) % 10**8}.jpg"
        compose.contact_sheet(src, out, every=every, start=start, cols=4, max_tiles=24, ffmpeg=V.ffmpeg(), tile_w=480, end=end)
        return {"start": start, "end": end, "every": every, "_images": [str(out)]}

    def t_save_edit_style(self, a):
        from . import style as SY
        st = a.get("style")
        if isinstance(st, str):
            try:
                st = json.loads(st)
            except ValueError:
                raise Need("style은 JSON 객체로 보내 주세요.")
        if not isinstance(st, dict) or not st.get("name"):
            raise Need("style.name(스타일 이름)이 필요해요.")
        p = SY.save(st)
        if a.get("make_default", True):
            from . import run as R
            s = R.load_settings()
            s["edit_style"] = SY.safe(st["name"])
            R.save_settings(s)
        return {"saved": SY.safe(st["name"]), "file": str(p), "next": "preview_edit_style로 시안을 만들어 회원에게 보여 주세요."}

    def t_list_edit_styles(self, a):
        from . import style as SY
        return {"styles": SY.list_styles(), "default": self._settings().get("edit_style") or "유잡스 기본",
                "built_in": ["유잡스 기본", "깔끔 자막"]}

    def t_preview_edit_style(self, a):
        from . import style as SY
        from . import video as V
        look = SY.load(a["name"])
        if not look:
            raise Need(f"'{a['name']}' 스타일이 없어요. list_edit_styles로 이름을 확인하세요.")
        out = self._out(a["folder"])
        d = json.loads((Path(out) / "작업" / "edit.json").read_text(encoding="utf-8"))
        times = a.get("times")
        if not times:  # 보통 줄 · 강조 줄 · 긴 줄을 골라 4장
            ivs = [tuple(x) for x in d["intervals"]]
            its = d["items"]
            pick = [its[len(its) // 5], its[len(its) // 2], its[(len(its) * 4) // 5]] if its else []
            pick += [x for x in its if x.get("emph")][:1]
            times = [round((V._remap(x["s"], ivs) + V._remap(x["e"], ivs)) / 2, 2) for x in pick]
        files = V.preview(str(out), look, [float(t) for t in times][:6], str(SY.styles_dir() / SY.safe(a["name"]) / "시안"))
        return {"times": times, "note": "회원에게 사진과 함께 항목별로 물어보세요: 자막 글꼴·크기·위치, 강조 방식, 로고, 색감, 효과음, 끼워 넣기.",
                "_images": files}

    def t_look_at_material(self, a):
        from . import compose
        from . import video as V
        folder = self._folder(a["folder"])
        f = Path(a["file"]).expanduser()
        if not f.is_absolute():
            f = next((r / a["file"] for r in (folder, folder / "자료", folder.parent, folder.parent / "자료") if (r / a["file"]).exists()), folder / a["file"])
        if not f.exists():
            raise Need(f"'{a['file']}' 파일을 못 찾았어요. list_materials로 이름을 확인하세요.")
        dur = V._duration(f)
        every = float(a.get("every") or max(2.0, round(dur / 40, 1)))
        out = Path(tempfile_dir()) / f"sheet_{abs(hash(str(f))) % 10**8}.jpg"
        compose.contact_sheet(f, out, every=every, start=float(a.get("start") or 0), ffmpeg=V.ffmpeg())
        size = None
        try:
            import subprocess as sp
            m = re.search(r"Video: .*?(\d{3,5})x(\d{3,5})", sp.run([V.ffmpeg(), "-hide_banner", "-i", str(f)], capture_output=True, text=True).stderr)
            size = [int(m[1]), int(m[2])] if m else None
        except Exception:  # noqa: BLE001
            pass
        return {"file": str(f), "seconds": round(dur, 1), "every": every, "size": size, "_images": [str(out)]}

    def t_list_materials(self, a):
        from . import video as V
        folder = self._folder(a["folder"])
        out = []
        pics = {".png", ".jpg", ".jpeg", ".webp"}
        seen = set()
        # 촬영 폴더 바로 안의 파일 + 촬영 폴더 안 '자료' + 한 단계 위 '자료'(여러 촬영이 자료를 같이 쓰는 경우 — 실사용 점검에서 발견)
        roots = [(folder, False, folder), (folder / "자료", True, folder / "자료"), (folder.parent / "자료", True, folder.parent / "자료")]
        clips = {c.name for c in V.clip_list(folder)[0]} if folder.is_dir() else set()
        for root, deep, base in roots:
            if not root.is_dir():
                continue
            for p in sorted(root.rglob("*") if deep else root.iterdir()):
                if p.is_file() and not p.name.startswith(".") and "콘봇_완성" not in p.parts and p.name not in clips and \
                        p.suffix.lower() in V.VIDEO_EXT | pics and p.resolve() not in seen:
                    seen.add(p.resolve())
                    item = {"file": str(p.relative_to(base)), "where": "촬영 폴더" if base == folder else str(base),
                            "kind": "사진" if p.suffix.lower() in pics else "영상"}
                    if item["kind"] == "영상":
                        item["seconds"] = round(V._duration(p), 1)
                    out.append(item)
        return {"folder": str(folder), "materials": out[:120],
                "note": "촬영 원본(IMG_…)은 넣지 마세요. 남의 영상이면 label에 출처를, 외국어면 subs에 한국어 번역을 넣어요."}

    def _work_root(self) -> Path:
        from . import workdir as WD
        return WD.root(self._settings())

    def t_work_folder(self, a):
        from . import run as R
        act = (a.get("action") or "").strip()
        if act == "set_root":
            p = Path(os.path.expanduser((a.get("path") or "").strip().strip("'\"")))
            if not str(a.get("path") or "").strip():
                raise Need("path에 작업 위치(폴더 전체 경로)를 주세요.")
            p.mkdir(parents=True, exist_ok=True)
            s = R.load_settings()
            s["work_root"] = str(p)
            R.save_settings(s)
            from . import workdir as WD
            return {"work_root": str(p), **({"note": "바탕화면·문서·다운로드 안이라 콘봇을 업데이트할 때마다 맥이 폴더 허락을 다시 물을 수 있어요."} if WD.protected(p) else {})}
        root = self._work_root()
        if act == "list":
            out = []
            for d in sorted([x for x in root.iterdir() if x.is_dir()], key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
                from . import video as V
                try:
                    n = len(V.clip_list(d)[0])
                except OSError:
                    n = 0
                out.append({"folder": str(d), "videos": n, "made": (d / "콘봇_완성" / "최종.mp4").exists()})
            return {"work_root": str(root), "folders": out}
        if act != "new":
            raise Need("action은 'new'·'list'·'set_root' 중 하나예요.")
        from . import workdir as WD
        d = WD.new_folder(a.get("name") or "", self._settings())
        opened = False
        if not os.environ.get("CORNBOT_NO_OPEN"):
            try:
                subprocess.Popen(["open", str(d)] if sys.platform == "darwin" else ["explorer", str(d)])
                opened = True
            except Exception:  # noqa: BLE001
                pass
        return {"folder": str(d), "materials_folder": str(d / "자료"), "opened": opened,
                "tell_member": "촬영 원본(mp4·mov)은 이 폴더에, 끼워 넣을 영상·사진은 안의 '자료' 폴더에 넣어 주세요. 다 넣으면 '편집해 줘'라고 말해 주세요."}

    def t_my_assets(self, a):
        from . import myassets as MA
        act = (a.get("action") or "list").strip()
        try:
            if act == "add":
                p = Path(os.path.expanduser(str(a.get("path") or "").strip().strip("'\"")))
                r = MA.add(str(a.get("kind") or ""), str(p), str(a.get("name") or ""))
                return {**r, "all": MA.listing()}
            if act == "remove":
                return MA.remove(str(a.get("kind") or ""), str(a.get("name") or ""))
        except ValueError as e:
            raise Need(str(e))
        return MA.listing()

    def t_fetch_clip(self, a):
        from . import clipfetch as CF
        folder = self._folder(a["folder"])
        if folder.name == "콘봇_완성":
            folder = folder.parent
        try:
            start, end = float(a["start"]), float(a["end"])
        except (TypeError, ValueError, KeyError):
            raise Need("start·end는 원본의 초(숫자)로 주세요.")
        r = CF.fetch(str(a.get("url") or "").strip(), start, end, folder)
        if not r.get("ok"):
            raise Need(r.get("error") or "장면을 받지 못했어요.")
        r["how"] = ("edit_video inserts에 {file: '" + r["file"] + "', line: 회원이 이 장면을 소개하는 줄, kind: 'full', dur: 길이, hold: true(말 멈추고 보여 줄 때)} 처럼 넣으세요. "
                    "label은 비워도 콘봇이 출처를 붙여요. 외국어면 subs에 한국어 번역.")
        return r

    def _quote_rules(self, out: Path, inserts) -> tuple[list, list[str], list[str]]:
        """인용 장면(fetch_clip으로 받은 것) 규칙을 edit_video 전에 적용: 장면당 10초, 합계 60초, 출처 자동, 앞뒤에 내 말."""
        from . import clipfetch as CF
        shoot = out.parent if out.name == "콘봇_완성" else out
        led = {x["file"]: x for x in CF.load_ledger(shoot)}
        if not led or not isinstance(inserts, list):
            return inserts, [], []
        notes, used_files, total, keep = [], [], 0.0, []
        for x in inserts:
            f = Path(str((x or {}).get("file") or "")).name if isinstance(x, dict) else ""
            e = led.get(f)
            if not e:
                keep.append(x)
                continue
            x = dict(x)
            if float(x.get("dur") or e["sec"]) > CF.SCENE_MAX:
                notes.append(f"'{f}'은 인용 장면이라 {CF.SCENE_MAX:.0f}초로 줄였어요.")
                x["dur"] = CF.SCENE_MAX
            x.setdefault("dur", min(CF.SCENE_MAX, float(e["sec"])))
            if not str(x.get("label") or "").strip():
                x["label"] = e["label"]
            if x.get("hold") and int(x.get("line") or 1) < 2:
                notes.append(f"'{f}'은 앞에 회원이 소개하는 말이 없어서 넣지 않았어요(인용 장면은 내 설명 뒤에).")
                continue
            if total + float(x["dur"]) > CF.TOTAL_MAX + 1e-6:
                notes.append(f"인용 장면 합계가 {CF.TOTAL_MAX:.0f}초를 넘어서 '{f}'은 넣지 않았어요.")
                continue
            total += float(x["dur"])
            used_files.append(f)
            keep.append(x)
        return keep, notes, CF.sources_text(shoot, used_files) if used_files else []

    def t_edit_video(self, a):
        if self.vjob["running"]:
            return "이미 영상을 만들고 있어요. video_status로 확인하세요."
        out = self._out(a["folder"])
        args = {k: _jsonish(a.get(k)) for k in ("drop", "fix", "emphasis", "chapters", "color", "inserts", "zoom", "style", "emphasis_kind", "cut_suspects")}
        args["inserts"], qnotes, qsources = self._quote_rules(out, args.get("inserts"))
        if a.get("render") is False or str(a.get("render")).lower() == "false":  # 비교판용: 저장만
            from . import video as V
            return V.edit_by_number(str(out), log=lambda m: None, render=False, **args)
        self.vjob = {"running": True, "log": [], "error": None, "result": None, "folder": str(out), "started": time.time()}

        def work():
            from . import video as V
            try:
                r = V.edit_by_number(str(out), log=self.vjob["log"].append, **args)
                r["chapters_at"] = chapter_times(str(out))
                kinds = [k for k in (_jsonish(a.get("export")) or self._settings().get("export_nle") or []) if k in ("fcp", "premiere", "capcut")]
                if kinds:  # 세부 편집용 파일(회원이 고른 편집기)
                    from . import nle_export as NE
                    try:
                        r["export"] = NE.export(str(out), kinds, self.vjob["log"].append)
                    except Exception as e:  # noqa: BLE001
                        r["export"] = {"error": str(e)[:200]}
                if r.get("pd_check") and r["pd_check"].get("issues"):
                    r["pd_note"] = ("PD 검수에서 확인할 곳이 나왔어요. 회원에게 넘기기 전에 issues를 보고 고칠 수 있는 것은 고쳐 다시 만드세요 "
                                    "(남은 말·말끝 잘림은 그 줄 앞뒤 확인, 같은 말 두 번은 회원 확인 후 cut_suspects, 자료 소리 없음은 소리 있는 파일로).")
                if qnotes:
                    r["quote_notes"] = qnotes
                if qsources:
                    from . import clipfetch as CF
                    r["sources_for_description"] = qsources
                    r["before_upload"] = CF.UPLOAD_CHECK
                self.vjob["result"] = r
            except Exception as e:
                self.vjob["error"] = str(e)[:400]
            finally:
                self.vjob["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return "고친 내용으로 다시 만들기 시작했어요(받아쓰기는 다시 안 해서 몇 분이면 돼요). video_status로 확인하세요."


def chapter_times(out_folder: str) -> list[dict]:
    """완성본 기준 챕터 시작 시간 (유튜브 설명란용)."""
    from . import video as V
    d = json.loads((Path(out_folder) / "작업" / "edit.json").read_text(encoding="utf-8"))
    ivs = [tuple(x) for x in d["intervals"]]
    res = []
    for it in d["items"]:
        if it.get("chapter"):
            t = V.hold_shift([tuple(h) for h in d.get("holds") or []], V._remap(float(it["s"]), ivs))
            res.append({"time": f"{int(t // 60):02d}:{int(t % 60):02d}", "chapter": it["chapter"]})
    if res and res[0]["time"] != "00:00":
        res.insert(0, {"time": "00:00", "chapter": "인트로"})
    return res


# ---------- JSON-RPC ----------
def _streams():
    """표준입출력. 윈도우 창 모드 빌드는 sys.stdin/stdout이 None이라 OS 핸들에서 직접 연다."""
    if sys.stdin is not None and sys.stdout is not None:
        try:
            return sys.stdin.buffer, sys.stdout.buffer
        except AttributeError:
            pass
    if os.name != "nt":
        return os.fdopen(0, "rb", buffering=0), os.fdopen(1, "wb", buffering=0)
    import msvcrt
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.GetStdHandle.restype = ctypes.c_void_p
    fin = msvcrt.open_osfhandle(k32.GetStdHandle(-10), os.O_RDONLY | os.O_BINARY)
    fout = msvcrt.open_osfhandle(k32.GetStdHandle(-11), os.O_BINARY)
    return os.fdopen(fin, "rb", buffering=0), os.fdopen(fout, "wb", buffering=0)


def _set_policy(policy: int) -> None:
    """맥 NSApplication 활성화 정책. 0=Dock에 보임, 2=숨김(창 없는 백그라운드)."""
    import ctypes
    import ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    send0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
    send1 = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(addr)
    app = send0(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
    send1(app, objc.sel_registerName(b"setActivationPolicy:"), policy)


def _hide_from_dock() -> None:
    """맥: Claude 앱이 띄운 도구용 콘봇이 Dock에 '두 번째 콘봇'으로 보이지 않게 한다 (창 없는 백그라운드 프로세스로)."""
    if sys.platform != "darwin":
        return
    try:
        _set_policy(2)  # NSApplicationActivationPolicyProhibited
    except Exception:
        pass  # 못 숨겨도 기능에는 지장 없다


def _lsinfo() -> str:
    try:
        return subprocess.run(["/usr/bin/lsappinfo", "list"], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return ""


def _dock_type(pid: int | None = None, listing: str | None = None) -> str | None:
    """맥: 이 프로세스가 '실행 중인 앱'으로 등록된 종류. Foreground = Dock에 보임, UIElement·BackgroundOnly = 안 보임, None = 등록 안 됨.
    AppKit을 건드리지 않고 lsappinfo로만 본다. 한 프로세스가 두 번 등록된 경우(옛 버전에서 이어진 경우)엔 Foreground를 먼저 알려 준다."""
    import re
    if listing is None:
        if sys.platform != "darwin" or not getattr(sys, "frozen", False):
            return None
        listing = _lsinfo()
    types = re.findall(rf"\bpid\s*=\s*{pid or os.getpid()}\b[^\n]*?type=\"?([A-Za-z]+)", listing or "")
    if not types:
        return "Unknown" if re.search(rf"\bpid\s*=\s*{pid or os.getpid()}\b", listing or "") else None
    return "Foreground" if "Foreground" in types else types[0]


def _in_dock(pid: int | None = None, listing: str | None = None) -> bool:
    return _dock_type(pid, listing) is not None


def _transform_background() -> int:
    """옛 방식(Carbon) TransformProcessType: 지금 프로세스의 등록을 '백그라운드'로 바꾼다. 다른 실행본이 남긴 등록에도 먹는다."""
    import ctypes
    import ctypes.util

    class PSN(ctypes.Structure):
        _fields_ = [("high", ctypes.c_uint32), ("low", ctypes.c_uint32)]
    lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    psn = PSN(0, 2)  # kCurrentProcess
    lib.TransformProcessType.argtypes = [ctypes.POINTER(PSN), ctypes.c_uint32]
    lib.TransformProcessType.restype = ctypes.c_int32
    return int(lib.TransformProcessType(ctypes.byref(psn), 2))  # kProcessTransformToBackgroundApplication


_DOCK_FIXED = False
_DOCK_SEEN = 0.0


def _dock_log(msg: str) -> None:
    """무엇을 해 봤는지 남긴다 (회원 컴퓨터에서 Dock에 남는 문제를 확인하려고). ~/유잡스 기획/dock.txt"""
    try:
        from .engine import HOME
        with open(HOME / "dock.txt", "a", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + f"pid {os.getpid()} " + msg + "\n")
    except Exception:  # noqa: BLE001
        pass


def _leave_dock() -> None:
    """옛 버전에서 이어져 온 도구용 콘봇이 Dock에 '두 번째 콘봇'으로 보이면 숨긴다.
    등록돼 있을 때만 손댄다(등록 안 된 깨끗한 프로세스는 AppKit을 건드리지 않아야 아이콘 열기를 막지 않는다).
    1) NSApplication 숨김 정책 2) 그래도 Dock에 있으면 TransformProcessType(백그라운드)."""
    global _DOCK_FIXED, _DOCK_SEEN
    if _DOCK_FIXED or time.time() - _DOCK_SEEN < 30:
        return
    _DOCK_SEEN = time.time()
    t0 = _dock_type()
    if t0 in (None, "BackgroundOnly"):
        if not getattr(_leave_dock, "said", False) and sys.platform == "darwin":
            _leave_dock.said = True
            lst = _lsinfo()
            _dock_log(f"시작: 등록 {t0} (목록 {len(lst)}자, 내 pid 줄 {'있음' if f'pid = {os.getpid()}' in lst else '없음'}, 부모 {os.getppid()})")
        return
    _dock_log(f"등록 종류 {t0}")
    if t0 == "Foreground" or t0 == "Unknown":
        _hide_from_dock()
        time.sleep(0.5)
        t1 = _dock_type()
        _dock_log(f"숨김 정책 뒤 {t1}")
        if t1 == "Foreground":
            try:
                rc = _transform_background()
            except Exception as e:  # noqa: BLE001
                rc = f"오류 {e}"
            time.sleep(0.5)
            _dock_log(f"TransformProcessType {rc} 뒤 {_dock_type()}")
    _DOCK_FIXED = _dock_type() != "Foreground"


def _exe_sig():
    """설치된 콘봇 실행 파일의 지문. 업데이트로 앱이 바뀌면 달라진다(설치본에서만)."""
    if not getattr(sys, "frozen", False) or os.name == "nt":
        return None
    try:
        st = os.stat(sys.executable)
        return (st.st_ino, int(st.st_mtime))
    except OSError:
        return None


REPLAY = "CORNBOT_MCP_REPLAY"


_moved_at = [0.0]


def _moved_exe() -> str | None:
    """콘봇을 다른 곳(다운로드 → 응용 프로그램)으로 옮기면 새 콘봇이 Claude 앱 설정의 실행 파일 경로를 새 곳으로 바꿔 둔다.
    그래도 이미 떠 있는 이 통로는 옛 곳(맥이 다운로드에서 연 임시 사본 등) 그대로라 옛 도구만 보였다(실사용 점검:
    0.2.379로 옮겼는데 Claude에 series_keywords가 안 보임). 설정의 경로가 지금 나와 다르고 그 파일이 있으면 그쪽을 돌려준다."""
    if not getattr(sys, "frozen", False) or os.name == "nt":  # 윈도우는 exec가 새 프로세스라 통로가 끊길 수 있어 안 한다
        return None
    now = time.time()
    if now - _moved_at[0] < 20:
        return None
    _moved_at[0] = now
    try:
        from . import claude_link
        for f in claude_link.config_paths():
            cur = ((claude_link._read(f).get("mcpServers") or {}).get(claude_link.KEY) or {}).get("command")
            if cur and os.path.realpath(cur) != os.path.realpath(sys.executable) and os.path.isfile(cur) and os.access(cur, os.X_OK):
                return cur
    except Exception:  # noqa: BLE001
        return None
    return None


def _maybe_reload(sig0, raw: bytes) -> None:
    """Claude 앱이 켜 둔 콘봇 도구 통로는 콘봇을 업데이트해도 옛 버전 그대로 남는다(Claude 앱을 껐다 켜기 전까지).
    앱이 바뀐 걸 알아채면 받은 요청을 들고 새 버전으로 갈아탄다. 표준입출력은 그대로 이어지므로 Claude 앱은 끊김을 모른다.
    콘봇을 다른 폴더로 옮긴 경우도 같다(Claude 앱 설정에 적힌 새 경로의 콘봇으로 갈아탄다)."""
    target = None
    if sig0 is not None:
        now = _exe_sig()
        if now is not None and now != sig0:  # 바꿔 끼우는 도중(파일 없음)이면 이번엔 그대로
            target = sys.executable
    target = target or _moved_exe()
    if not target:
        return
    try:
        os.environ[REPLAY] = raw.decode("utf-8")
        os.execv(target, [target, "--mcp"])
    except Exception:
        os.environ.pop(REPLAY, None)


def serve() -> None:
    # 맥: 예전엔 여기서 NSApplication을 만들어 Dock에서 숨겼는데, 그러면 이 도구용 콘봇이 '실행 중인 콘봇 앱'으로
    # 등록돼서 회원이 콘봇 아이콘을 눌러도(또는 업데이트 뒤 다시 열 때) 맥이 창 없는 이쪽만 깨워 창이 안 떴다.
    # AppKit을 아예 건드리지 않으면 평범한 백그라운드 프로그램이라 Dock에도 안 보이고 아이콘 열기도 막지 않는다.
    rin, rout = _streams()
    sig0 = _exe_sig()
    replay = os.environ.pop(REPLAY, "")
    lock = threading.Lock()
    # 도구가 print로 남기는 글이 대화 통로를 망치지 않게 표준출력을 오류 출력(또는 버림)으로 돌린다
    if sys.stderr is None:  # 윈도우 창 모드 빌드
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stderr
    try:
        from . import net
        net.use_system_certificates()
    except Exception:
        pass
    srv = Server()
    test = os.environ.pop("CORNBOT_TEST_DOCK", "")
    if test and sys.platform == "darwin":  # 점검용: 옛 버전처럼 Dock에 올라온 상태를 만든다
        try:
            if test == "old":  # 옛 버전 흉내: 숨김 정책으로 등록한 뒤 업데이트된 새 실행본으로 갈아탄다(exec)
                _set_policy(2)
                time.sleep(1.5)
                os.environ["CORNBOT_TEST_DOCK_EXECED"] = "1"
                os.execv(sys.executable, [sys.executable, "--mcp"])
            _set_policy(0)
            time.sleep(1.5)  # 등록이 lsappinfo에 보일 때까지
        except Exception:
            pass
    if os.environ.pop("CORNBOT_TEST_DOCK_EXECED", ""):
        _dock_log(f"점검: 갈아탄 뒤 처음 {_dock_type()}")
    _leave_dock()  # AppKit은 메인 스레드에서만

    def send(msg: dict):
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with lock:
            rout.write(data)
            rout.flush()

    def handle(req: dict):
        mid, method, p = req.get("id"), req.get("method"), req.get("params") or {}
        if mid is None:  # 알림(notifications/…)은 답하지 않는다
            return
        try:
            if method == "initialize":
                from .version import VERSION
                ver = p.get("protocolVersion")
                res = {"protocolVersion": ver if ver in PROTOCOLS else PROTOCOLS[0],
                       "capabilities": {"tools": {"listChanged": True}},
                       "serverInfo": {"name": "cornbot", "title": "콘봇", "version": VERSION},
                       "instructions": _instructions()}
            elif method == "ping":
                res = {}
            elif method == "tools/list":
                res = {"tools": TOOLS}
            elif method == "tools/call":
                res = call(srv, p.get("name"), p.get("arguments") or {})
            elif method in ("resources/list", "prompts/list"):
                res = {method.split("/")[0]: []}
            else:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"없는 기능: {method}"}})
                return
            send({"jsonrpc": "2.0", "id": mid, "result": res})
        except Exception as e:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)[:300]}})

    def lines():
        if replay:  # 옛 버전이 받아 두고 넘겨준 요청부터
            send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
            yield replay.encode("utf-8")
        yield from iter(rin.readline, b"")

    for raw in lines():
        raw = raw.strip()
        if not raw:
            continue
        _maybe_reload(sig0, raw)
        _leave_dock()  # 도구가 맥 기능을 쓰다 Dock에 올라왔으면 숨긴다(30초에 한 번만 확인)
        try:
            req = json.loads(raw.decode("utf-8"))
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        for r in req if isinstance(req, list) else [req]:
            # 오래 걸리는 도구(자료 만들기 등)가 ping을 막지 않도록 요청마다 스레드
            threading.Thread(target=handle, args=(r,), daemon=True).start()


def tempfile_dir() -> str:
    import tempfile
    return tempfile.gettempdir()


def _jsonish(v):
    """Claude 앱(또는 중간 연결)이 목록·객체를 글자로 보내는 경우가 있다('[35, 54]'). JSON이면 풀어서 쓴다."""
    if isinstance(v, str) and v.strip()[:1] in ("[", "{"):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _image(path) -> dict | None:
    """Claude가 직접 볼 수 있게 사진을 대화에 넣는다(긴 변 1280px JPEG)."""
    try:
        import base64
        import io
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((1280, 1280))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=82)
        return {"type": "image", "data": base64.b64encode(b.getvalue()).decode(), "mimeType": "image/jpeg"}
    except Exception:  # noqa: BLE001
        return None


def _activity(name: str, start: float, end: float | None) -> None:
    """Claude가 콘봇 도구를 쓰는 중인지 콘봇 창이 알 수 있게(대기 화면이 '멈춘 것 같아요'를 잘못 띄우지 않게)."""
    try:
        import time as _t
        from .engine import HOME
        (HOME / "claude_activity.json").write_text(json.dumps({"tool": name, "start": start, "end": end, "at": _t.time()}),
                                                   encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def call(srv: Server, name: str, args: dict) -> dict:
    import time as _t
    t0 = _t.time()
    _activity(name, t0, None)
    try:
        return _call(srv, name, args)
    finally:
        _activity(name, t0, _t.time())


def _call(srv: Server, name: str, args: dict) -> dict:
    fn = getattr(srv, f"t_{name}", None)
    if fn is None:
        return {"isError": True, "content": [{"type": "text", "text": f"콘봇에 '{name}' 도구가 없어요."}]}
    try:
        if name not in FREE:
            srv._check()
        out = fn(args)
        imgs = out.pop("_images", []) if isinstance(out, dict) else []
        if isinstance(out, dict) and "_text" in out:  # 긴 글(마크다운)은 JSON으로 감싸지 않고 그대로
            out = out["_text"]
        text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        return {"content": [{"type": "text", "text": text}] + [_image(p) for p in imgs if _image(p)]}
    except Need as e:
        return {"isError": True, "content": [{"type": "text", "text": str(e)}]}
    except Exception as e:
        traceback.print_exc()
        return {"isError": True, "content": [{"type": "text", "text": f"콘봇 오류: {str(e)[:300]}"}]}


if __name__ == "__main__":
    serve()


def probe(cmd: list[str], timeout: float = 60) -> str:
    """점검용: 실제로 `cmd`(콘봇 --mcp)를 띄워 Claude 앱처럼 인사 → 도구 목록 → 상태 도구를 불러 본다."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "probe", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "cornbot_status", "arguments": {}}}]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    got: dict = {}

    def reader():
        for line in p.stdout:
            try:
                m = json.loads(line.decode("utf-8"))
            except ValueError:
                got.setdefault("junk", line[:80])
                continue
            got[m.get("id")] = m
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    for m in msgs:
        p.stdin.write((json.dumps(m) + "\n").encode())
        p.stdin.flush()
    end = time.time() + timeout
    while time.time() < end and not all(k in got for k in (1, 2, 3)):
        time.sleep(0.2)
    p.stdin.close()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
    if not all(k in got for k in (1, 2, 3)):
        return f"ERR no answer (got {sorted(k for k in got if k)}) stderr={p.stderr.read()[-300:]!r}"
    if "junk" in got:
        return f"ERR junk on stdout: {got['junk']!r}"
    n = len(got[2]["result"]["tools"])
    st = got[3]["result"]["content"][0]["text"]
    ok = '"version"' in st
    return f"ok {got[1]['result']['serverInfo']['version']} tools={n}" if ok else f"ERR status: {st[:200]}"
