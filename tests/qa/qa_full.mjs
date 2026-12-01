// 기능 전수 점검: 화면의 버튼·입력칸을 하나씩 회원처럼 눌러 보고, 결과를 표(qa_out/results.json)로 남긴다.
// 실제 콘봇 화면 + 실제 앱 코드. 유튜브·회원 확인 서버·받아쓰기만 가짜(qa_server.py).
import pw from 'playwright';
import fs from 'fs';
const BASE = process.env.QA_URL || 'http://127.0.0.1:8799';
const OUT = process.env.QA_OUT || 'qa_out'; fs.mkdirSync(OUT, { recursive: true });
const FOLDER = process.env.QA_FOLDER || '/tmp/qa_clip';
const R = [], errs = [];
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1100, height: 780 } });
p.on('pageerror', e => errs.push('JS 오류: ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errs.push('콘솔 오류: ' + m.text()); });
await p.addInitScript(() => {
  const call = (n) => async (...a) => { const r = await (await fetch('/api/' + n, { method: 'POST', body: JSON.stringify(a) })).json(); if (!r.ok) throw new Error(r.err); return r.res; };
  window.pywebview = { api: new Proxy({}, { get: (_, n) => call(n) }) };
  window.addEventListener('DOMContentLoaded', () => setTimeout(() => window.dispatchEvent(new Event('pywebviewready')), 30));
  window.addEventListener('unhandledrejection', e => console.error('처리 안 된 오류: ' + (e.reason && e.reason.message || e.reason)));
});
let n = 0;
const shot = async (name) => { await p.screenshot({ path: `${OUT}/${String(++n).padStart(2, '0')}_${name}.png`, fullPage: true }); };
const api = async (name, ...a) => p.evaluate(async ([name, a]) => (await (await fetch('/api/' + name, { method: 'POST', body: JSON.stringify(a) })).json()).res, [name, a]);
const calls = async () => api('__log');
const clearCalls = async () => api('__log', 'clear');
const vis = async (sel) => p.isVisible(sel).catch(() => false);
const txt = async (sel) => (await p.textContent(sel).catch(() => '')) || '';
const screen = async () => p.evaluate(() => [...document.querySelectorAll('.screen')].find(s => !s.hidden)?.id);
const waitFor = async (fn, ms = 20000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await fn()) return true; await p.waitForTimeout(250); } return false; };
const toast = async () => p.evaluate(() => { const t = document.getElementById('toast'); return t && !t.hidden ? t.textContent : ''; });
let SCR = '';
const rec = (item, action, expect, ok, got = '') => { R.push({ screen: SCR, item, action, expect, ok: !!ok, got: String(got).slice(0, 160) }); };
const called = async (name) => (await calls()).filter(c => c[0] === name);
const clip = async () => api('__clip');  // 지금 클립보드에 실제로 든 글
const step = async (n) => { await p.click(`[data-step-go="${n}"]`); await p.waitForTimeout(150); };
const curStep = async () => p.evaluate(() => [...document.querySelectorAll('#s-setup [data-step]')].find(d => !d.hidden)?.dataset.step);
const run = async () => { await step(4); await p.click('#runBtn'); };

await p.goto(BASE + '/index.html'); await p.waitForTimeout(900);

// ── 회원 코드 화면 ──
SCR = '회원 코드';
rec('첫 화면', '콘봇을 처음 연다', '회원 코드 화면이 나온다', await screen() === 's-lock', await screen());
rec('상단 메뉴', '코드 넣기 전', '메뉴가 숨어 있다', !(await vis('.nav[data-nav="refs"]')));
await p.click('#codeBtn'); await p.waitForTimeout(500);
rec('시작하기', '빈 칸으로 누른다', '코드를 넣으라는 안내', await vis('#codeErr'), await txt('#codeErr'));
await p.fill('#code', 'YJ-NOPE-0000'); await p.click('#codeBtn'); await p.waitForTimeout(500);
rec('시작하기', '틀린 코드', '코드가 맞지 않다는 안내', /맞지 않/.test(await txt('#codeErr')), await txt('#codeErr'));
await p.fill('#code', 'yj-test-0001'); await p.press('#code', 'Enter'); await p.waitForTimeout(1200);
rec('코드 칸 Enter', '맞는 코드(소문자)를 넣고 Enter', '입력 화면으로 넘어간다', await screen() === 's-setup', await screen());
rec('상단 메뉴', '처음 입력 중', '메뉴를 숨겨 입력에만 집중(중간에 딴 데로 새지 않음)', (await p.locator('.nav:visible').count()) === 0, await p.locator('.nav:visible').count());
rec('입력 단계', '처음 입력 화면', '1단계(내 채널·롤모델)만 보인다', await curStep() === '1' && !(await vis('#runBtn')), await curStep());

// ── 입력 화면 ──
SCR = '내 정보 입력';
await shot('setup_empty');
await p.click('#stepNext'); await p.waitForTimeout(200);
rec('다음', '롤모델 없이 1단계에서 누른다', '롤모델을 넣으라는 안내, 1단계에 머문다', /롤모델 채널을 하나 이상/.test(await txt('#setupErr')) && await curStep() === '1', await txt('#setupErr'));
await step(2);
rec('단계 버튼', "'2 좋아하는 일·잘하는 일'을 누른다", '2단계로 바뀐다', await curStep() === '2' && await vis('#likes'));
await p.fill('#likes', '사람들 이야기 듣기'); await p.fill('#strengths', '회계 10년'); await p.fill('#hours', '주 10시간');
await step(4);
rec('4단계', '마지막 단계', "'저장하고 분석 시작' 버튼이 보이고 '다음'은 숨는다", await vis('#runBtn') && !(await vis('#stepNext')));
await p.fill('#intro', '회계사 10년, 유튜브 1년차'); await p.fill('#aud', '30~40대 직장인');
await p.click('#stepPrev');
rec('이전', '4단계에서 누른다', '3단계로', await curStep() === '3');
await step(1);
await p.click('#addModel');
rec('롤모델 ＋ 채널 추가', '누른다', '롤모델 칸이 하나 늘어난다', await p.locator('#models .chrow').count() === 3, await p.locator('#models .chrow').count());
await p.click('#models .chrow:nth-child(3) button');
rec('롤모델 삭제', '세 번째 칸의 삭제', '칸이 줄어든다', await p.locator('#models .chrow').count() === 2);
await step(4); await p.click('#addLink');
rec('＋ 링크 추가', '누른다', '링크 칸이 늘어난다', await p.locator('#links .chrow').count() === 2);
await p.click('#links .chrow:nth-child(2) button');
rec('링크 삭제', '누른다', '링크 칸이 줄어든다', await p.locator('#links .chrow').count() === 1);
await p.fill('#links .chrow:nth-child(1) input', 'https://class101.net/me');
// 검사 문구
await p.click('#runBtn'); await p.waitForTimeout(300);
rec('저장하고 분석 시작', '내 채널 없이', '내 채널이 필요하다는 안내와 함께 1단계로 돌아간다', /내 채널 주소가 필요/.test(await txt('#setupErr')) && await curStep() === '1', await txt('#setupErr'));
await p.fill('#myCh', 'https://naver.com/x'); await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('내 채널 칸', '유튜브가 아닌 주소', '유튜브 주소를 넣으라는 안내', /유튜브 채널 주소/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#myCh', '');
await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('저장만 하기', '롤모델 없이', '롤모델을 넣으라는 안내', /롤모델 채널을 하나 이상/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#myCh', 'x'); await p.fill('#myCh', '');
rec('안내 문구', '칸을 고치기 시작', '안내 문구가 사라진다', !(await vis('#setupErr')));
await p.fill('#models .chrow:nth-child(1) input', 'https://www.youtube.com/@role');
// 시리즈
await step(3);
const S1 = '#serList .sercard:nth-child(1)';
await p.fill(`${S1} [data-k=name]`, '해외 사례'); await p.fill(`${S1} [data-k=source]`, '해외 퇴사 성공 사례'); await p.fill(`${S1} [data-k=action]`, '첫 영상 주제 3개 정하기');
await p.fill(`${S1} [data-k=ex]`, 'https://naver.com/v'); await p.press(`${S1} [data-k=ex]`, 'Tab'); await p.waitForTimeout(300);
rec('예시 영상 칸', '유튜브가 아닌 주소', '유튜브 영상 주소를 넣으라는 안내', /유튜브 영상 주소/.test(await txt('#exi-0-0')), await txt('#exi-0-0'));
await p.fill(`${S1} [data-k=ex] >> nth=0`, 'https://youtu.be/EXAMPLEVID1'); await p.press(`${S1} [data-k=ex] >> nth=0`, 'Tab');
const exOk = await waitFor(async () => /Quit/.test(await txt('#exi-0-0')), 8000);
rec('예시 영상 칸', '유튜브 영상 주소를 넣고 칸을 나감', '영상 제목·채널·조회수 미리보기', exOk, await txt('#exi-0-0'));
rec('기간 자동 맞춤', '60일 전 예시 영상', "기간이 '최근 3달'로 바뀌고 그렇게 알려 준다", await p.getAttribute(`${S1} [data-days="90"]`, 'aria-pressed') === 'true' && /3달/.test(await txt('#exi-0-0')), await txt('#exi-0-0'));
for (const d of ['7', '30', '90']) {
  await p.click(`${S1} [data-days="${d}"]`);
  rec(`기간 버튼 (${{ 7: '최근 1주', 30: '최근 1달', 90: '최근 3달' }[d]})`, '누른다', '그 기간이 선택되고 아래 설명이 바뀐다', await p.getAttribute(`${S1} [data-days="${d}"]`, 'aria-pressed') === 'true' && (await txt(`${S1} .hint`)).includes({ 7: '1주', 30: '1달', 90: '3달' }[d]), await txt(`${S1} .hint`));
}
await p.click(`${S1} [data-days="30"]`);
rec('기간 버튼', '기간을 바꾼 뒤', '이름·설명·예시 영상이 그대로', await p.inputValue(`${S1} [data-k=name]`) === '해외 사례' && await p.inputValue(`${S1} [data-k=ex] >> nth=0`) === 'https://youtu.be/EXAMPLEVID1');
rec('찾기 기준 안내', '시리즈 카드', "통일 기준 '평소의 3배'가 보인다", /3배/.test(await txt(`${S1} .hint`)), await txt(`${S1} .hint`));
for (let i = 2; i <= 6; i++) await p.click('#addSer');
rec('＋ 시리즈 추가', '여섯 번 누른다', '시리즈가 6개까지 늘고 버튼이 사라진다', await p.locator('#serList .sercard').count() === 6 && !(await vis('#addSer')), await p.locator('#serList .sercard').count());
for (let i = 6; i >= 3; i--) await p.click(`#serList [data-del="${i - 1}"]`);
rec('시리즈 빼기', '네 번 누른다', '2개가 남고 첫 시리즈 내용은 그대로', await p.locator('#serList .sercard').count() === 2 && await p.inputValue(`${S1} [data-k=name]`) === '해외 사례');
await p.fill('#serList .sercard:nth-child(2) [data-k=name]', '해외 사례'); await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('저장', '시리즈 이름이 겹칠 때', '이름이 겹친다는 안내', /겹쳐요/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#serList .sercard:nth-child(2) [data-k=name]', '급상승 영상'); await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('저장', "시리즈 이름이 '급상승 영상'", '쓸 수 없는 이름이라는 안내', /급상승 영상/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.click('#serList [data-del="1"]');
rec('예전 찾기 방식', '입력 화면 전체', '찾기 방식 3가지·채널·키워드 칸이 없다', !(await p.$('[data-mode]')) && !(await p.$('[data-k=channels]')) && !(await p.$('[data-k=keywords]')));
await shot('setup_filled');
await p.click('#saveOnly'); await p.waitForTimeout(900);
rec('저장하고 홈으로', '내 채널 없이 롤모델만', "'저장했어요' 뒤 홈 화면", await screen() === 's-home', await screen());
// ── 홈 ──
SCR = '홈';
await p.waitForTimeout(500);
rec('할 일 3개', '홈을 연다', '이번 주 영상 기획하기·촬영본 편집하기·나의 미래 채널', (await p.locator('.task').count()) === 3 && /기획하기/.test(await txt('#tPlan')) && /편집/.test(await txt('#tVideo')) && /미래 채널/.test(await txt('#tRole')));
rec('준비 상태', '홈을 연다', '롤모델·좋아하는 일은 ✓, 내 채널·분석은 비어 있다', await p.locator('#ready li.on').count() >= 3 && /내 채널/.test(await txt('#ready li:not(.on)')), await txt('#readyN'));
await shot('home');
await p.click('#ready li:not(.on) [data-goto-step] >> nth=0');
rec('채우기', '빈 항목의 채우기를 누른다', '그 단계의 입력 화면이 열린다', await screen() === 's-setup' && await curStep() === '1', await curStep());
await p.click('.nav[data-nav="home"]'); await p.waitForTimeout(300);
await p.click('#tRole .btn');
rec('미래 채널 보기', '홈에서 누른다', '나의 미래 채널 화면', await screen() === 's-role');
rec('상단 메뉴', '처음 저장한 뒤', '메뉴 6개(홈·영상 고르기·내 기획안·영상 편집·나의 미래 채널·설정)', (await p.locator('.nav:visible').count()) === 6, await p.locator('.nav:visible').count());
rec('점검하기 강조', '점검 전', "'점검하기'가 노란 큰 버튼, 'Claude로 그리기'는 아직 보조 버튼", /go/.test(await p.getAttribute('#rcBtn', 'class')) && !/go/.test(await p.getAttribute('#fuBtn', 'class')));
const st1 = await api('get_state');
rec('저장 내용', '저장 뒤 앱 설정 확인', '좋아하는 일·잘하는 일·시간·소개·시청자·링크·시리즈 기간이 저장됨',
  st1.settings.likes === '사람들 이야기 듣기' && st1.settings.strengths === '회계 10년' && st1.settings.hours === '주 10시간' && st1.settings.audience === '30~40대 직장인' && st1.settings.links[0] === 'https://class101.net/me' && st1.series[0].days === 30,
  JSON.stringify({ l: st1.settings.likes, d: st1.series[0] && st1.series[0].days }));
rec('시리즈 세 칸', '누가·어떤 원본·보고 나서 할 행동을 쓰고 저장', '세 칸이 저장되고 한 줄 설명이 자연스러운 문장으로 만들어진다',
  st1.series[0].source === '해외 퇴사 성공 사례' && st1.series[0].action === '첫 영상 주제 3개 정하기' && /해외 퇴사 성공 사례를 보고 첫 영상 주제 3개 정하게 돕는 시리즈$/.test(st1.series[0].desc || ''), st1.series[0].desc);

// ── 롤모델 점검 ──
SCR = '롤모델 점검';
rec('내 재료 상자', '화면을 연다', '넣은 좋아하는 일·잘하는 일·시간·롤모델이 보인다', /사람들 이야기/.test(await txt('#meBox')) && /주 10시간/.test(await txt('#meBox')) && /@role/.test(await txt('#meBox')));
rec('내 채널 없음', '내 채널 없이', "'가상의 채널로 그려요' 안내", /가상의 채널/.test(await txt('#meBox')));
await shot('role_before');
await p.click('#fuBtn'); await p.waitForTimeout(300);
rec('Claude로 그리기', '점검 전에 누른다', "먼저 '점검하기'를 누르라는 안내", /점검하기/.test(await toast()), await toast());
await clearCalls();
await p.click('#rcBtn');
rec('점검하기', '누른다', '점검 중 표시', await waitFor(async () => /점검 중|큰롤모델/.test(await txt('#rcBody')), 5000), (await txt('#rcBody')).slice(0, 60));
const rcOk = await waitFor(async () => /큰롤모델/.test(await txt('#rcBody')), 30000);
rec('점검하기', '끝날 때까지 기다린다', '롤모델 이름·구독자·운영 기간·업로드 속도·수익 구조·잘된 영상', rcOk && /주 [\d.]+편/.test(await txt('#rcBody')) && /구독자/.test(await txt('#rcBody')), (await txt('#rcBody')).slice(0, 120));
await shot('role_checked');
await clearCalls();
const goodLink = await p.$('#rcBody [data-url]');
if (goodLink) { await goodLink.click(); await p.waitForTimeout(300); }
rec('잘된 영상 제목', '누른다', '유튜브에서 그 영상을 연다', !!goodLink && (await called('open_url')).length === 1, JSON.stringify(await called('open_url')));
await clearCalls();
await p.click('#fuBtn'); await p.waitForTimeout(500);
rec('Claude로 그리기', '점검 뒤 누른다', '할 말이 실제로 클립보드에 들어가고 Claude 앱이 열린다', /복사/.test(await toast()) && /미래 채널을 그려/.test(await clip()) && (await called('open_claude_app')).length === 1, await toast());
await api('__future', { role: '큰롤모델', calling: '숫자에 막힌 직장인을 돕는 사람', me_channel: { name: '엑셀 언니', tagline: '퇴근 1시간 당기기', videos: ['a', 'b', 'c'] }, target: { age: '30대', gender: '여성' }, problems: ['야근'], value: ['자동화'], money: [{ step: '1단계', how: '광고' }], day: ['06:30 메모'], roadmap: [{ period: '1~3달', do: '주 1편', check: '구독자 1천' }] });
rec('나의 미래 채널', 'Claude가 결과를 저장하면', '화면에 저절로 뜬다(새로고침 없이)', await waitFor(async () => /엑셀 언니/.test(await txt('#fuBody')), 9000), (await txt('#fuBody')).slice(0, 80));
await api('__future', { role: '두번째롤모델', calling: '두 번째', me_channel: { name: '두번째 채널' } });
await p.click('.nav[data-nav="role"]'); await p.waitForTimeout(800);
const fuTabs = await p.locator('#fuBody [data-fu]').count();
if (fuTabs > 1) { await p.click('#fuBody [data-fu="1"]'); await p.waitForTimeout(200); }
rec('미래 채널 탭', '롤모델 2개 기준 결과 중 두 번째를 누른다', '두 번째 결과로 바뀐다', fuTabs === 2 && /엑셀 언니|두번째/.test(await txt('#fuBody')), `탭 ${fuTabs}개 / ` + (await txt('#fuBody')).slice(0, 60));
await shot('role_future');
// 유튜브 채널 페이지처럼 + '이 길이 나와 맞나요' 세 질문 + 힘든 날 + 답 남기기
await api('__future', { role: '큰롤모델', calling: '숫자에 막힌 직장인을 돕는 사람',
  me_channel: { name: '엑셀 언니', identity: '야근 탈출 코치', handle: '@excel_unni', tagline: '퇴근 1시간 당기는 엑셀', about: '야근에 지친 직장인을 위해 주 2편', subs_goal: '10만명', video_count: '약 200개', when: '주 2편으로 약 3년 뒤',
    videos: [{ title: '야근 3시간 줄인 함수 하나', thumb: '야근 3시간/삭제', views: '조회수 3.2만회', when: '8개월 뒤', length: '12:40' }, { title: '두번째 영상', thumb: '두번째', views: '조회수 1만회', when: '1년 뒤', length: '9:10' }] },
  fit: [{ q: '이런 하루를 매일 살 만큼 좋아하는 일인가요?', read: '자료 찾기는 좋아하지만 촬영은 낯설어요', try: '2주 살아 보기' }, { q: '돈이 생각보다 안 벌려도 계속할 이유가 있나요?', read: '첫 1년 광고 수익은 거의 0원', try: '' }, { q: '이 분야에서 힘든 일이 터져도 괜찮나요?', read: '조회수 두 자리가 몇 달', try: '' }],
  hard_times: [{ event: '석 달째 조회수가 50회예요', evidence: '롤모델도 최근 영상 30%는 평소 절반', ask: '그래도 할 건가요?' }] });
await waitFor(async () => /야근 3시간 줄인/.test(await txt('#fuBody')), 9000);
if (await p.locator('#fuBody [data-fu]').count()) { const i = await p.locator('#fuBody [data-fu]').evaluateAll(b => b.findIndex(x => /큰롤모델/.test(x.textContent))); if (i >= 0) { await p.click(`#fuBody [data-fu="${i}"]`); await p.waitForTimeout(200); } }
const order = await p.evaluate(() => { const s = document.getElementById('s-role'); return [...s.children].map(x => x.id || x.className).join(','); });
rec('미래 채널 맨 위', '미래 채널이 있으면', "맨 위 큰 문장 '3년 뒤, 나는 ○○가 돼요'와 숫자 줄, 미래 영상 카드, 내 재료·롤모델 점검은 아래", /lhead,fuBox/.test(order) && /3년 뒤, 나는 야근 탈출 코치가 돼요/.test(await txt('#fuBody .fhero h2')) && /구독자 10만명/.test(await txt('#fuBody .fhero')) && (await p.locator('#fuBody .fvids > *').count()) === 2, order + ' / ' + await txt('#fuBody .fhero h2'));
const secCards = async id => p.evaluate(i => { const h = document.getElementById(i); let n = h && h.nextElementSibling; while (n && !n.classList.contains('cps2')) n = n.nextElementSibling; return n ? n.querySelectorAll('.cp2').length : 0; }, id);
rec('세 가지 질문', '미래 채널 화면', '하루·돈·힘든 일 질문과 힘든 날 장면이 보인다', (await secCards('fu-fit')) === 3 && (await secCards('fu-hard')) === 1, `${await secCards('fu-fit')} / ${await secCards('fu-hard')}`);
await p.click('#fuBody [data-ans="h0"][data-v="hard"]'); await p.waitForTimeout(400);
const fsaved = await api('future_list'); const big = (fsaved || []).find(x => x.role === '큰롤모델') || {};
rec('답 남기기', "힘든 날에 '힘들 것 같아요'를 누른다", '답이 저장되고 요약에 반영된다', big.answers && big.answers.h0 === 'hard' && /힘들 것 같아요/.test(await txt('#fuSum')), JSON.stringify(big.answers));
await shot('role_future_yt');
await p.click('#roleEdit');
rec('내 정보·롤모델 고치기', '누른다', '입력 화면에 저장한 값 그대로', await screen() === 's-setup' && await p.inputValue('#likes') === '사람들 이야기 듣기' && await p.inputValue('#models .chrow:nth-child(1) input') === 'https://www.youtube.com/@role');

// ── 레퍼런스 (분석 전) ──
SCR = '레퍼런스';
await p.click('.nav[data-nav="refs"]'); await p.waitForTimeout(700);
rec('분석 전 레퍼런스', '메뉴로 들어간다', '급상승 영상(공통)은 보이고 내 분야는 분석 후라는 안내', /급상승 영상/.test(await txt('#fmts')) && /분석 후에/.test(await txt('#fmts')));
const startBtn = await p.$('#fmts [data-start]');
if (startBtn) await startBtn.click();
rec('분석 시작하러 가기', '누른다', '입력 화면으로 간다', !!startBtn && await screen() === 's-setup');

// ── 분석 실패 → 다시 시도 / 입력 고치기 ──
SCR = '분석 진행';
await p.fill('#myCh', 'https://www.youtube.com/@nobody');
await run();
const failShown = await waitFor(async () => await vis('#perr'), 30000);
rec('분석 시작', '없는 채널로', "'분석을 마치지 못했어요'와 이유", failShown && /마치지 못/.test(await txt('#progH')), await txt('#perrMsg'));
await p.click('#retry');
rec('다시 시도', '누른다', '분석을 다시 돌린다(같은 이유로 다시 실패 표시)', await waitFor(async () => await vis('#perr'), 30000));
await p.click('#perr [data-start]');
rec('입력 고치기', '누른다', '입력 화면으로 간다', await screen() === 's-setup');

// ── 분석 성공 ──
await p.fill('#myCh', 'https://www.youtube.com/@me');
await run();
rec('진행 표시', '분석 중', '단계 5개가 차례로 표시', await waitFor(async () => (await p.locator('#plist li').count()) === 5, 5000));
const done = await waitFor(async () => await screen() === 's-refs', 60000);
rec('분석 시작', '내 채널을 넣고 누른다', '끝나면 레퍼런스 화면으로', done);
SCR = '레퍼런스';
await shot('refs');
const groups = await p.$$eval('#fmts .fmt h2', e => e.map(x => x.textContent));
rec('레퍼런스 묶음', '분석 뒤', '급상승 영상 + 내 시리즈 묶음', groups.includes('급상승 영상') && groups.includes('해외 사례'), groups.join(', '));
rec('롤모델 영상 묶음', '분석 뒤', "롤모델이 잘된 영상은 '시리즈 미정'이 아니라 '롤모델 채널' 묶음", groups.includes('롤모델 채널') && !(await p.$$eval('#fmts .fmt', e => e.filter(x => x.querySelector('h2').textContent === '시리즈 미정' && /큰롤모델/.test(x.textContent)).length)), groups.join(', '));
rec('찾는 기준 표시', '화면 위', "'평소의 3배' 통일 기준이 보인다", /3배/.test(await txt('#refCrit')), await txt('#refCrit'));
rec('편 수', '화면 위', '전체 편 수가 카드 수와 같다', parseInt(await txt('#refN')) === await p.locator('.card').count(), await txt('#refN'));
for (const t of await p.$$eval('#ftabs .pill[data-f]', e => e.map(x => x.textContent))) {
  await p.click(`#ftabs .pill:text-is("${t}")`); await p.waitForTimeout(150);
  const hs = await p.$$eval('#fmts .fmt h2', e => e.map(x => x.textContent));
  rec(`시리즈 탭 '${t}'`, '누른다', t === '전체' ? '모든 묶음이 보인다' : '그 묶음만 보인다', await p.getAttribute(`#ftabs .pill:text-is("${t}")`, 'aria-pressed') === 'true' && (t === '전체' ? hs.length >= 2 : hs.length === 1 && hs[0] === t), hs.join(','));
}
await p.click('#ftabs .pill:text-is("전체")');
await clearCalls();
await p.click('.card .ctitle >> nth=0'); await p.waitForTimeout(300);
rec('카드 제목', '누른다', '유튜브에서 그 영상을 연다', (await called('open_url')).length === 1, JSON.stringify(await called('open_url')));
await p.click('#rerun2');
rec('다시 찾기', '누른다', '분석을 다시 돌리고 레퍼런스로 돌아온다', await waitFor(async () => await screen() === 's-prog', 3000) && await waitFor(async () => await screen() === 's-refs', 60000));
await p.click('[data-sermore] >> nth=0');
const moreTitle = await txt('#progH');
const moreDone = await waitFor(async () => await screen() === 's-refs', 60000);
rec('이 시리즈 더 찾기', '시리즈 이름 옆 버튼을 누른다', "그 시리즈만 더 찾는 중이라고 보이고, 끝나면 그 시리즈 탭으로 돌아와 새로 찾은 편 수를 알려 준다",
  /시리즈 영상을 더 찾는 중/.test(moreTitle) && moreDone && /더 찾았어요|새로 찾은 영상이 없어요/.test(await toast()) && await p.getAttribute('#ftabs .pill[aria-pressed="true"]', 'data-f') !== '전체', moreTitle + ' / ' + await toast());
await p.click('#ftabs .pill:text-is("전체")');
// 0편 시리즈 → 기간 늘리기
await p.click('.nav[data-nav="settings"]'); await p.click('#editSetup'); await step(3); await p.click(`${S1} [data-days="7"]`);
await run(); await waitFor(async () => await screen() === 's-refs', 60000);
rec('0편 시리즈 안내', "기간 '최근 1주'로 찾아 0편", "'기간 늘려 다시 찾기'와 '예시 영상 고치기' 버튼", !!(await p.$('[data-widen]')) && !!(await p.$('[data-goedit]')), await txt('#fmts .warn'));
await shot('refs_empty_series');
await p.click('[data-goedit]');
rec('참고 영상 더 넣기', '누른다', '그 자리에서 시리즈 창이 열리고 참고 영상 칸이 보인다', await vis('#serBox') && (await p.locator('#sbEx input').count()) >= 1, await p.locator('#sbEx input').count());
rec('대본 틀 영상', '시리즈 창을 연다', "'대본 틀 영상' 칸 2개와 안내가 보인다", (await p.locator('#sbFr input').count()) === 2 && /말하는 방식|배워/.test(await txt('#sbFrSt')), await txt('#sbFrSt'));
await p.fill('#sbFr input >> nth=0', '아무 글');
await p.click('#sbSave'); await p.waitForTimeout(300);
rec('대본 틀 영상', '유튜브 주소가 아닌 글을 넣고 저장', '저장하지 않고 고치라고 알려 준다', await vis('#serBox') && /대본 틀 영상/.test(await txt('#sbErr')), await txt('#sbErr'));
await p.fill('#sbFr input >> nth=0', 'https://youtu.be/FRAMEvid001');
await p.click('#sbSave'); await waitFor(async () => !(await vis('#serBox')), 5000);
const stF = await api('get_state');
rec('대본 틀 영상', '유튜브 주소를 넣고 저장', '시리즈에 틀 영상이 저장되고 다른 칸(참고 영상)은 그대로', (stF.series[0].frames || [])[0] === 'https://youtu.be/FRAMEvid001' && (stF.series[0].examples || []).length >= 1, JSON.stringify(stF.series[0].frames));
await p.click('[data-widen]');
const widened = await waitFor(async () => await screen() === 's-refs' && (await p.locator('.card').count()) >= 2 && !(await p.$('[data-widen]')), 60000);
const st2 = await api('get_state');
rec('기간 늘려 다시 찾기', '누른다', '기간이 1달로 저장되고 다시 분석해서 영상이 나온다', widened && st2.series[0].days === 30, `days=${st2.series[0].days}`);

// ── 기획 ──
SCR = '기획';
await p.click('.card [data-plan] >> nth=0');
rec('이 영상으로 기획하기', '급상승 영상 카드에서 누른다', '기획 화면이 열린다', await screen() === 's-plan');
await clearCalls();
await p.click('#planBody [data-u]'); await p.waitForTimeout(300);
rec('유튜브에서 보기', '누른다', '유튜브에서 원본을 연다', (await called('open_url')).length === 1);
await api('__knob', { open_fail: true }); await p.click('#planBody [data-u]'); await p.waitForTimeout(300);
rec('유튜브에서 보기', '브라우저가 안 열릴 때', '열었다고 하지 않고 주소를 복사할 수 있는 창', await vis('#cpBox') && /youtu/.test(await p.inputValue('#cpText')), await txt('#cpWhy'));
await p.click('#cpClose'); await api('__knob', { open_fail: false });
await p.waitForTimeout(300);
rec('기획 순서', '처음 열었을 때', "'원본 끝까지 보기'가 먼저, 하고 싶은 말·내 의견 칸은 잠겨 있고 부탁하기는 꺼져 있다", await p.isDisabled('#askC') && (await p.locator('.pstep.locked').count()) === 2 && /끝까지 봤어요/.test(await txt('#storyN')), await txt('#storyN'));
rec('직접 하기', 'Claude 앱이 연결돼 있을 때', '접혀 있다(추천 길 하나만 보임)', !(await vis('#mkMat')));
await p.click('#watchedBtn'); await p.waitForTimeout(200);
rec('끝까지 봤어요', '누른다', '2·3단계가 열리고 하고 싶은 말부터 쓰라는 안내', (await p.locator('.pstep.locked').count()) === 0 && /하고 싶은 말/.test(await txt('#storyN')), await txt('#storyN'));
await p.fill('#story', '나도 처음 6개월은 수익이 0원이었다. 조회수보다 상품이 먼저였다.');
rec('내 의견 칸만', '하고 싶은 말 없이 쓴다', '아직 부탁하기는 꺼져 있다', await p.isDisabled('#askC'));
await p.fill('#msg', '회사 다니면서 시작해도 늦지 않다');
rec('하고 싶은 말 + 내 의견', '둘 다 쓴다', 'Claude에게 부탁하기 버튼이 켜진다', !(await p.isDisabled('#askC')));
await clearCalls();
await p.click('#askC'); await p.waitForTimeout(600);
const ask = await clip();
rec('Claude에게 부탁하기', '누른다', '영상 주소와 하고 싶은 말·내 의견이 실제로 클립보드에 들어가고 Claude 앱이 열린다', /youtu/.test(ask) && ask.includes('6개월은 수익이 0원') && ask.includes('하고 싶은 말]\n회사 다니면서') && /save_plan/.test(ask) && (await called('open_claude_app')).length === 1, ask.slice(0, 80));
rec('기다림 표시', '부탁한 뒤', "'Claude가 쓰고 있어요' 표시", await vis('.waiting'));
const curV = await p.evaluate(() => curPlan.video);
const CPLAN = '# Claude가 쓴 기획안\n\n## 제목\n**처음 6개월 0원**\n\n## 대본\n저도 처음 6개월은 0원이었어요.';
await api('__claude_save', curV, CPLAN);
const arrived = await waitFor(async () => await vis('#cpPlan') && /Claude가 쓴 기획안/.test(await txt('#planBody .md')), 12000);
rec('Claude가 저장하면', 'Claude 앱이 save_plan을 부른다', '기획안이 이 화면에 저절로 나타난다(새로고침 없이)', arrived && /도착/.test(await toast()), await toast());
await shot('plan_from_claude');
const ABPLAN = CPLAN + '\n\n## 썸네일 시안용 문구\n```\nA. 처음 6개월 / 0원이었다\nB. 6개월 0원 / 그래도 한다\n```\n';
await p.waitForTimeout(1100);
await api('__claude_save', curV, ABPLAN);
await p.evaluate(() => window.dispatchEvent(new Event('focus')));  // Claude 앱에서 콘봇으로 돌아온 것처럼
const abShown = await waitFor(async () => (await p.locator('#planBody [data-to]').count()) === 2, 12000);
rec('썸네일 A안·B안', 'Claude가 두 안을 넣어 저장한다', "'A안'·'B안' 버튼 두 개가 보이고 A안 문구로 시안이 먼저 만들어진다", abShown && /A안/.test(await txt('#planBody .thopts')) && (await p.inputValue('#thTop')) === '처음 6개월', await txt('#planBody .thopts'));
await p.click('#planBody [data-to="1"]');
const bMade = await waitFor(async () => (await p.inputValue('#thTop')) === '6개월 0원' && (await p.getAttribute('#planBody [data-to="1"]', 'aria-pressed')) === 'true', 12000);
rec('썸네일 A안·B안', 'B안을 누른다', 'B안 문구로 시안을 다시 만들고 B안이 눌린 표시', bMade, await p.inputValue('#thBot'));
await p.click('#rePlan');
await p.click('#manual summary'); await p.waitForTimeout(200);
rec('직접 하기', '펼친다', '자료 복사·Claude 열기·붙여 넣기 3단계', await vis('#mkMat') && await vis('#openC') && await vis('#paste'));
await clearCalls();
await p.click('#mkMat');
const matOk = await waitFor(async () => /복사했어요/.test(await txt('#matMsg')), 20000);
const c1 = await clip();
rec('자료 복사', '누른다', '원본·내 경험·내 이야기·지시문이 실제로 클립보드에 들어가고 완료 문구', matOk && c1.includes('6개월은 수익이 0원') && c1.includes('기획안 요청문'), `${await txt('#matMsg')} / 클립보드 ${c1.length}자`);
await api('__knob', { copy_fail: true });
await p.click('#mkMat');
const fb = await waitFor(async () => await vis('#cpBox'), 20000);
rec('자료 복사', '자동 복사가 실패할 때(클립보드가 비어 있음)', "'복사했어요'라고 하지 않고, 직접 복사할 글 상자를 띄운다", fb && !/복사했어요/.test(await txt('#matMsg')) && (await p.inputValue('#cpText')).includes('6개월은 수익이 0원'), await txt('#matMsg'));
await shot('copy_fallback');
await p.click('#cpRetry'); await p.waitForTimeout(400);
rec('다시 복사하기', '여전히 안 될 때', '창이 남고 직접 ⌘C 하라는 안내', await vis('#cpBox') && /직접/.test(await txt('#cpMsg')), await txt('#cpMsg'));
await api('__knob', { copy_fail: false });
await p.click('#cpRetry'); await p.waitForTimeout(400);
rec('다시 복사하기', '복사가 되면', '창이 닫히고 클립보드에 자료가 들어 있다', !(await vis('#cpBox')) && (await clip()).includes('기획안 요청문'));
await clearCalls();
await p.click('#openC'); await p.waitForTimeout(300);
rec('Claude 열기', '누른다', 'Claude 앱을 연다', (await called('open_claude_app')).length === 1);
await api('__knob', { open_fail: true }); await p.click('#openC'); await p.waitForTimeout(300);
rec('Claude 열기', 'Claude 앱이 안 열릴 때', '직접 열라는 안내', /직접 열어/.test(await toast()), await toast());
await api('__knob', { open_fail: false });
rec('기획안 저장', '붙여 넣기 전', '꺼져 있다', await p.isDisabled('#savePlan'));
await p.fill('#paste', '짧음');
rec('기획안 저장', '50자 미만', '여전히 꺼져 있다', await p.isDisabled('#savePlan'));
const PLAN = '# 기획안\n\n## 제목\n**저도 처음 6개월은 0원이었어요**\n\n| 구간 | 내용 |\n|---|---|\n| 훅 | 0원 이야기 |\n\n- 첫째\n- 둘째\n\n[원본 영상](https://youtu.be/abcdefghijk)\n\n## 대본\n### 훅 · 0:00\n저도 처음 6개월은 수익이 0원이었어요.';
await p.fill('#paste', PLAN);
rec('기획안 저장', '50자 넘게 붙여 넣는다', '켜진다', !(await p.isDisabled('#savePlan')));
await p.click('#savePlan'); await p.waitForTimeout(900);
const saved = (await api('list_plans')).find(x => x.video.id === curV.id);
rec('기획안 저장', '누른다', '파일로 저장되고(다시 읽어 확인) 표·목록·굵은 글씨로 보인다', await vis('#cpPlan') && saved && saved.plan === PLAN && (await p.locator('#planBody .md table').count()) === 1 && (await p.locator('#planBody .md strong').count()) >= 1, await toast());
await shot('plan_saved');
await clearCalls();
await p.click('#planBody .md a[data-ext]'); await p.waitForTimeout(300);
rec('기획안 속 링크', '누른다', '브라우저에서 연다(앱 화면이 바뀌지 않음)', (await called('open_url')).length === 1 && await screen() === 's-plan');
await clearCalls();
await p.click('#planBody [data-f]'); await p.waitForTimeout(300);
rec('저장된 폴더 열기', '누른다', '기획안 폴더를 연다', (await called('open_folder')).length === 1 && /기획/.test(JSON.stringify(await called('open_folder'))));
await p.click('#cpPlan'); await p.waitForTimeout(300);
rec('기획안 복사', '누른다', '기획안 전체가 실제로 클립보드에 들어간다', (await clip()) === PLAN && /복사했어요/.test(await toast()), await toast());
await p.click('#rePlan');
rec('다시 만들기', '누른다', '내 이야기는 남고 부탁하기 화면으로 돌아간다', await vis('#askC') && /6개월/.test(await p.inputValue('#story')));
// 두 번째 기획 + 목록
await p.click('.nav[data-nav="refs"]'); await p.waitForTimeout(600);
const nCards = await p.locator('.card [data-plan]').count();
await p.click(`.card [data-plan] >> nth=${nCards - 1}`);
await p.click('#watchedBtn'); await p.fill('#msg', '두 번째 하고 싶은 말'); await p.fill('#story', '두 번째 기획용 내 이야기입니다. 충분히 길게.'); await p.click('#manual summary'); await p.fill('#paste', '# 두 번째 기획안\n\n' + 'x'.repeat(60));
await p.click('#savePlan'); await p.waitForTimeout(900);
await p.click('.nav[data-nav="plans"]'); await p.waitForTimeout(700);
SCR = '내 기획안';
const nPlans = await p.locator('#planSide [data-pi]').count();
rec('내 기획안 메뉴', '누른다', '저장한 기획안 2개가 왼쪽 목록에 보인다', nPlans === 2, nPlans);
await p.click('#planSide [data-pi="1"]'); await p.waitForTimeout(300);
const a1 = await txt('#planBody .md');
await p.click('#planSide [data-pi="0"]'); await p.waitForTimeout(300);
const a0 = await txt('#planBody .md');
rec('기획안 목록 항목', '하나씩 누른다', '누른 기획안으로 바뀐다', a0 !== a1 && a0.length > 0 && a1.length > 0, `${a0.slice(0, 12)} / ${a1.slice(0, 12)}`);
const plansApi = await api('list_plans');
rec('기획안 저장 위치', '앱 기록 확인', '기획안 파일 2개가 자료 폴더에 남아 있다', plansApi.length === 2 && plansApi.every(x => x.plan && x.folder), plansApi.length);

// ── 영상 만들기 ──
SCR = '영상 만들기';
await p.click('.nav[data-nav="video"]'); await p.waitForTimeout(600);
const styles = await p.$$eval('#vStyle option', e => e.map(x => x.textContent));
rec('편집 스타일', '목록을 연다', "'유잡스 기본'·'깔끔 자막' 2가지", styles.length === 2 && styles.includes('유잡스 기본'), styles.join(', '));
await p.click('#vGo'); await p.waitForTimeout(400);
rec('영상 만들기', '폴더 없이 누른다', '폴더를 먼저 고르라는 안내', /폴더를 먼저/.test(await txt('#vErr')), await txt('#vErr'));
await api('__knob', { folder: '' }); await p.click('#vPick'); await p.waitForTimeout(300);
rec('폴더 고르기', '고르는 창에서 취소', '아무것도 바뀌지 않는다', (await txt('#vFolder')).indexOf(FOLDER) < 0);
await api('__knob', { folder: FOLDER }); await p.click('#vPick'); await p.waitForTimeout(300);
rec('폴더 고르기', '폴더를 고른다', '폴더 이름과 이어 붙일 촬영 원본 수가 보이고, 이미 편집한 영상(최종)은 뺀다고 알려 준다', (await txt('#vFolder')).includes(FOLDER.split('/').pop()) && /촬영 원본 1개/.test(await txt('#vFolder')) && /이미 편집한 영상 1개/.test(await txt('#vFolder')) && !(await vis('#vErr')), await txt('#vFolder'));
await p.click('#vGo');
rec('영상 만들기', '누른다', '진행 4단계가 보이고 버튼이 잠긴다', await waitFor(async () => await vis('#vRun'), 3000) && await p.isDisabled('#vGo') && await p.isDisabled('#vPick'));
const vdone = await waitFor(async () => await vis('#vDone'), 20000);
rec('영상 만들기', '끝날 때까지', '줄인 길이·자막 줄 수가 나오고 버튼이 다시 켜진다', vdone && /줄였어요/.test(await txt('#vSum')) && !(await p.isDisabled('#vGo')), await txt('#vSum'));
await shot('video_done');
await clearCalls();
await p.click('#vOpen'); await p.waitForTimeout(300);
const of = await called('open_folder');
rec('완성 폴더 열기', '누른다', "'콘봇_완성' 폴더를 연다", of.length === 1 && /콘봇_완성/.test(of[0][1][0]), JSON.stringify(of));
await p.click('#vEditBtn'); await p.waitForTimeout(500);
rec('자막·장면 고치기', '누른다', '자막 줄 목록이 열린다', await vis('#vEdit') && (await p.locator('#vLines li').count()) === 2);
await p.fill('#vLines input[data-i="0"]:not([data-k])', '안녕하세요 콘봇이에요');
await p.click('#vLines [data-deco="0"]'); await p.waitForTimeout(200);
rec('꾸미기', '누른다', '강조 문구·챕터 칸이 열린다', await vis('#vLines [data-k=emph][data-i="0"]') && await vis('#vLines [data-k=chapter][data-i="0"]'));
await p.fill('#vLines [data-k=emph][data-i="0"]', '핵심'); await p.fill('#vLines [data-k=chapter][data-i="0"]', '인사');
await p.click('#vLines [data-drop="1"]'); await p.waitForTimeout(200);
rec('빼기', '두 번째 줄', "줄이 흐려지고 버튼이 '되살리기'로", /되살리기/.test(await txt('#vLines [data-drop="1"]')));
await p.click('#vLines [data-drop="1"]'); await p.waitForTimeout(200);
rec('되살리기', '누른다', "다시 '빼기'로", /빼기/.test(await txt('#vLines [data-drop="1"]')));
await p.click('#vLines [data-drop="1"]');
await p.click('#vEditClose');
rec('닫기', '누른다', '고치기 목록이 닫힌다', !(await vis('#vEdit')));
await p.click('#vEditBtn'); await p.waitForTimeout(400);
await p.fill('#vLines input[data-i="0"]:not([data-k])', '안녕하세요 콘봇이에요');
await p.click('#vLines [data-deco="0"]'); await p.fill('#vLines [data-k=emph][data-i="0"]', '핵심'); await p.fill('#vLines [data-k=chapter][data-i="0"]', '인사');
await p.click('#vLines [data-drop="1"]');
await clearCalls();
await p.click('#vRe');
const reOk = await waitFor(async () => await vis('#vDone'), 15000);
const rr = await called('video_rerender');
const items = rr.length ? rr[0][1][1] : [];
rec('고친 대로 다시 만들기', '글자 고침·강조·챕터·빼기 후 누른다', '고친 내용 그대로 다시 만들고 결과가 나온다', reOk && items[0] && items[0].t === '안녕하세요 콘봇이에요' && items[0].emph === '핵심' && items[0].chapter === '인사' && items[1].keep === false, JSON.stringify(items).slice(0, 150));

// ── 설정 ──
SCR = '설정';
await p.click('.nav[data-nav="settings"]'); await p.waitForTimeout(600);
await shot('settings');
rec('Claude 앱 연결 상태', '설정을 연다', '연결 상태 문구와 버튼', /연결됨/.test(await txt('#linkLine')) && /다시 연결/.test(await txt('#linkBtn')), await txt('#linkLine'));
await clearCalls();
await p.click('#linkBtn'); await p.waitForTimeout(500);
rec('다시 연결(연결하기)', '누른다', 'Claude 앱에 등록하고 Claude 앱을 껐다 켜라는 안내', (await called('claude_link')).length === 1 && /껐다|끄고/.test(await toast()), await toast());
await clearCalls();
await p.click('#openHome'); await p.waitForTimeout(300);
rec('자료 폴더 열기', '누른다', "'유잡스 기획' 폴더를 연다", (await called('open_folder')).length === 1, JSON.stringify(await called('open_folder')));
rec('버전', '설정을 연다', '지금 버전이 보인다', /v\d/.test(await txt('#verLine')), await txt('#verLine'));
await p.click('#checkUpd'); await p.waitForTimeout(500);
rec('업데이트 확인', '최신일 때', "'최신 버전이에요'", /최신/.test(await toast()), await toast());
await api('__knob', { update: true, update_fail: true });
await p.click('#checkUpd'); await p.waitForTimeout(500);
rec('업데이트 확인', '새 버전이 있을 때', '새 버전·바뀐 점 창이 뜬다', await vis('#upd') && /0\.2\.999/.test(await txt('#updVer')) && /새 기능/.test(await txt('#updNotes')), await txt('#updVer'));
await p.click('#updLater');
rec('다음에 할게요', '누른다', '창이 닫힌다', !(await vis('#upd')));
await p.click('#checkUpd'); await p.waitForTimeout(400);
await p.click('#updGo'); await p.waitForTimeout(600);
rec('지금 업데이트', '받기에 실패하면', "이유가 보이고 버튼이 '다시 시도'로", await vis('#updErr') && /다시 시도/.test(await txt('#updGo')) && !(await p.isDisabled('#updGo')), await txt('#updErr'));
await api('__knob', { update_fail: false }); await clearCalls();
await p.click('#updGo'); await p.waitForTimeout(500);
rec('지금 업데이트', '받기에 성공하면', "'받는 중…'으로 바뀌고 앱이 새 버전으로 다시 열린다(실제 교체는 맥미니에서 확인)", (await called('do_update')).length === 1 && /받는 중/.test(await txt('#updGo')), await txt('#updGo'));
await p.evaluate(() => { document.getElementById('upd').hidden = true; }); await api('__knob', { update: false });
await p.click('#editSetup');
rec('고치기', '누른다', '입력 화면에 저장한 값(시리즈 기간 1달 포함)', await screen() === 's-setup' && await p.getAttribute(`${S1} [data-days="30"]`, 'aria-pressed') === 'true' && await p.inputValue('#myCh') === 'https://www.youtube.com/@me');
// 상단 메뉴
SCR = '상단 메뉴';
for (const [nav, scr] of [['home', 's-home'], ['refs', 's-refs'], ['role', 's-role'], ['plans', 's-plan'], ['video', 's-video'], ['settings', 's-settings']]) {
  await p.click(`.nav[data-nav="${nav}"]`); await p.waitForTimeout(400);
  rec(`메뉴 '${await txt(`.nav[data-nav="${nav}"]`)}'`, '누른다', '그 화면이 열리고 메뉴에 표시', await screen() === scr && await p.getAttribute(`.nav[data-nav="${nav}"]`, 'aria-current') === 'true', await screen());
}
// 다시 열기(앱 재시작과 같은 상황) → 마지막 결과 유지
await p.reload(); await p.waitForTimeout(1500);
rec('콘봇 다시 열기', '창을 새로 연다', '코드를 다시 묻지 않고 홈이 보이고, 분석·기획안 수가 반영된다', await screen() === 's-home' && /기획안 2개/.test(await txt('#tPlanSt')) && (await p.locator('#ready li.on').count()) >= 5, await txt('#tPlanSt'));
// 시작할 때 새 버전 알림
await api('__knob', { update: true }); await p.reload(); await p.waitForTimeout(1500);
rec('새 버전 알림', '새 버전이 있을 때 콘봇을 연다', '바뀐 점 창이 저절로 뜬다', await vis('#upd'));
await p.click('#updLater'); await api('__knob', { update: false });

// ── 초기화 ──
SCR = '설정 · 초기화';
await p.click('.nav[data-nav="settings"]'); await p.waitForTimeout(400);
await p.click('#resetBtn');
rec('초기화', '누른다', '되돌릴지 묻는 창(전체 지우기는 기본 꺼짐)', await vis('#resetBox') && !(await p.isChecked('#resetAll')));
await p.click('#resetNo');
rec('그만두기', '누른다', '창이 닫히고 아무것도 안 지워진다', !(await vis('#resetBox')) && (await api('get_state')).code_ok);
await p.click('#resetBtn'); await p.click('#resetGo');
await p.waitForTimeout(1800);
const plansAfter = await api('list_plans');
rec('초기화하기 (기본)', '누른다', '회원 코드 화면부터 다시, 만든 기획안은 남는다', await screen() === 's-lock' && plansAfter.length === 2, `${await screen()} / 기획안 ${plansAfter.length}개`);
await p.fill('#code', 'YJ-TEST-0001'); await p.click('#codeBtn'); await p.waitForTimeout(1200);
rec('초기화 뒤 다시 시작', '코드를 다시 넣는다', '빈 입력 화면(메뉴 숨김)', await screen() === 's-setup' && await p.inputValue('#likes') === '' && (await p.locator('.nav:visible').count()) === 0);
await p.fill('#models .chrow:nth-child(1) input', 'https://www.youtube.com/@role'); await p.click('#saveOnly'); await p.waitForTimeout(800);
await p.click('.nav[data-nav="settings"]'); await p.waitForTimeout(300);
await p.click('#resetBtn'); await p.check('#resetAll'); await p.click('#resetGo'); await p.waitForTimeout(1800);
rec('초기화하기 (만든 자료까지)', '체크하고 누른다', '회원 코드 화면, 기획안·자료 폴더도 휴지통으로', await screen() === 's-lock' && (await api('list_plans')).length === 0, `${await screen()}`);

rec('화면 오류', '점검 전체', 'JS 오류·처리 안 된 오류 없음', errs.length === 0, errs.join(' | '));
fs.writeFileSync(`${OUT}/results.json`, JSON.stringify(R, null, 1));
const bad = R.filter(x => !x.ok);
for (const x of R) console.log((x.ok ? 'OK  ' : 'FAIL') + ` [${x.screen}] ${x.item} — ${x.action} → ${x.expect}${x.ok ? '' : '  ⟵ ' + x.got}`);
console.log(`\n${R.length}개 중 실패 ${bad.length}개`);
await b.close();
