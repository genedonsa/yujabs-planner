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
rec('상단 메뉴', '코드 확인 뒤', '메뉴 5개가 보인다', (await p.locator('.nav:visible').count()) === 5, await p.locator('.nav:visible').count());

// ── 입력 화면 ──
SCR = '내 정보 입력';
await shot('setup_empty');
await p.fill('#likes', '사람들 이야기 듣기'); await p.fill('#strengths', '회계 10년'); await p.fill('#hours', '주 10시간');
await p.fill('#intro', '회계사 10년, 유튜브 1년차'); await p.fill('#aud', '30~40대 직장인');
await p.click('#addModel');
rec('롤모델 ＋ 채널 추가', '누른다', '롤모델 칸이 하나 늘어난다', await p.locator('#models .chrow').count() === 3, await p.locator('#models .chrow').count());
await p.click('#models .chrow:nth-child(3) button');
rec('롤모델 삭제', '세 번째 칸의 삭제', '칸이 줄어든다', await p.locator('#models .chrow').count() === 2);
await p.click('#addLink');
rec('＋ 링크 추가', '누른다', '링크 칸이 늘어난다', await p.locator('#links .chrow').count() === 2);
await p.click('#links .chrow:nth-child(2) button');
rec('링크 삭제', '누른다', '링크 칸이 줄어든다', await p.locator('#links .chrow').count() === 1);
await p.fill('#links .chrow:nth-child(1) input', 'https://class101.net/me');
// 검사 문구
await p.click('#runBtn'); await p.waitForTimeout(300);
rec('분석 시작', '내 채널 없이', '내 채널이 필요하다는 안내', /내 채널 주소가 필요/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#myCh', 'https://naver.com/x'); await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('내 채널 칸', '유튜브가 아닌 주소', '유튜브 주소를 넣으라는 안내', /유튜브 채널 주소/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#myCh', '');
await p.click('#saveOnly'); await p.waitForTimeout(300);
rec('저장만 하기', '롤모델 없이', '롤모델을 넣으라는 안내', /롤모델 채널을 하나 이상/.test(await txt('#setupErr')), await txt('#setupErr'));
await p.fill('#myCh', 'x'); await p.fill('#myCh', '');
rec('안내 문구', '칸을 고치기 시작', '안내 문구가 사라진다', !(await vis('#setupErr')));
await p.fill('#models .chrow:nth-child(1) input', 'https://www.youtube.com/@role');
// 시리즈
const S1 = '#serList .sercard:nth-child(1)';
await p.fill(`${S1} [data-k=name]`, '해외 사례'); await p.fill(`${S1} [data-k=desc]`, '해외 성공 사례 소개');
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
rec('저장만 하기', '내 채널 없이 롤모델만', "'저장했어요' 뒤 롤모델 점검 화면", await screen() === 's-role', await screen());
const st1 = await api('get_state');
rec('저장 내용', '저장 뒤 앱 설정 확인', '좋아하는 일·잘하는 일·시간·소개·시청자·링크·시리즈 기간이 저장됨',
  st1.settings.likes === '사람들 이야기 듣기' && st1.settings.strengths === '회계 10년' && st1.settings.hours === '주 10시간' && st1.settings.audience === '30~40대 직장인' && st1.settings.links[0] === 'https://class101.net/me' && st1.series[0].days === 30,
  JSON.stringify({ l: st1.settings.likes, d: st1.series[0] && st1.series[0].days }));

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
rec('Claude로 그리기', '점검 뒤 누른다', '할 말이 복사되고 Claude 앱이 열린다는 안내', /복사/.test(await toast()), await toast());
await api('__future', { role: '큰롤모델', calling: '숫자에 막힌 직장인을 돕는 사람', me_channel: { name: '엑셀 언니', tagline: '퇴근 1시간 당기기', videos: ['a', 'b', 'c'] }, target: { age: '30대', gender: '여성' }, problems: ['야근'], value: ['자동화'], money: [{ step: '1단계', how: '광고' }], day: ['06:30 메모'], roadmap: [{ period: '1~3달', do: '주 1편', check: '구독자 1천' }] });
rec('나의 미래 채널', 'Claude가 결과를 저장하면', '화면에 저절로 뜬다(새로고침 없이)', await waitFor(async () => /엑셀 언니/.test(await txt('#fuBody')), 9000), (await txt('#fuBody')).slice(0, 80));
await api('__future', { role: '두번째롤모델', calling: '두 번째', me_channel: { name: '두번째 채널' } });
await p.click('.nav[data-nav="role"]'); await p.waitForTimeout(800);
const fuTabs = await p.locator('#fuBody [data-fu]').count();
if (fuTabs > 1) { await p.click('#fuBody [data-fu="1"]'); await p.waitForTimeout(200); }
rec('미래 채널 탭', '롤모델 2개 기준 결과 중 두 번째를 누른다', '두 번째 결과로 바뀐다', fuTabs === 2 && /엑셀 언니|두번째/.test(await txt('#fuBody')), `탭 ${fuTabs}개 / ` + (await txt('#fuBody')).slice(0, 60));
await shot('role_future');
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
await p.click('#runBtn');
const failShown = await waitFor(async () => await vis('#perr'), 30000);
rec('분석 시작', '없는 채널로', "'분석을 마치지 못했어요'와 이유", failShown && /마치지 못/.test(await txt('#progH')), await txt('#perrMsg'));
await p.click('#retry');
rec('다시 시도', '누른다', '분석을 다시 돌린다(같은 이유로 다시 실패 표시)', await waitFor(async () => await vis('#perr'), 30000));
await p.click('#perr [data-start]');
rec('입력 고치기', '누른다', '입력 화면으로 간다', await screen() === 's-setup');

// ── 분석 성공 ──
await p.fill('#myCh', 'https://www.youtube.com/@me');
await p.click('#runBtn');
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
for (const t of await p.$$eval('#ftabs .pill', e => e.map(x => x.textContent))) {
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
// 0편 시리즈 → 기간 늘리기
await p.click('.nav[data-nav="settings"]'); await p.click('#editSetup'); await p.click(`${S1} [data-days="7"]`);
await p.click('#runBtn'); await waitFor(async () => await screen() === 's-refs', 60000);
rec('0편 시리즈 안내', "기간 '최근 1주'로 찾아 0편", "'기간 늘려 다시 찾기'와 '예시 영상 고치기' 버튼", !!(await p.$('[data-widen]')) && !!(await p.$('[data-goedit]')), await txt('#fmts .warn'));
await shot('refs_empty_series');
await p.click('[data-goedit]');
rec('예시 영상 고치기', '누른다', '입력 화면으로 간다', await screen() === 's-setup');
await p.click('.nav[data-nav="refs"]'); await p.waitForTimeout(600);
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
rec('자료 복사 버튼', '내 이야기가 비었을 때', '꺼져 있다', await p.isDisabled('#mkMat'));
await p.fill('#story', '나도 처음 6개월은 수익이 0원이었다. 조회수보다 상품이 먼저였다.');
rec('내 이야기 칸', '10자 넘게 쓴다', '자료 복사 버튼이 켜진다', !(await p.isDisabled('#mkMat')));
await clearCalls();
await p.click('#mkMat');
const matOk = await waitFor(async () => /복사했어요/.test(await txt('#matMsg')), 20000);
const cp = await called('copy_text');
rec('자료 복사', '누른다', '원본·내 경험·내 이야기·지시문이 한 번에 복사되고 완료 문구', matOk && cp.length === 1 && cp[0][1][0].includes('6개월은 수익이 0원') && cp[0][1][0].includes('기획안 요청문'), `${await txt('#matMsg')} / 복사 ${cp.length ? cp[0][1][0].length : 0}자`);
await clearCalls();
await p.click('#openC'); await p.waitForTimeout(300);
rec('Claude 열기', '누른다', 'Claude 앱을 연다', (await called('open_claude_app')).length === 1);
rec('기획안 불러오기', '붙여 넣기 전', '꺼져 있다', await p.isDisabled('#savePlan'));
await p.fill('#paste', '짧음');
rec('기획안 불러오기', '50자 미만', '여전히 꺼져 있다', await p.isDisabled('#savePlan'));
const PLAN = '# 기획안\n\n## 제목\n**저도 처음 6개월은 0원이었어요**\n\n| 구간 | 내용 |\n|---|---|\n| 훅 | 0원 이야기 |\n\n- 첫째\n- 둘째\n\n[원본 영상](https://youtu.be/abcdefghijk)\n\n## 대본\n### 훅 · 0:00\n저도 처음 6개월은 수익이 0원이었어요.';
await p.fill('#paste', PLAN);
rec('기획안 불러오기', '50자 넘게 붙여 넣는다', '켜진다', !(await p.isDisabled('#savePlan')));
await p.click('#savePlan'); await p.waitForTimeout(900);
rec('기획안 불러오기', '누른다', '저장되고 기획안이 표·목록·굵은 글씨로 보인다', await vis('#cpPlan') && (await p.locator('#planBody .md table').count()) === 1 && (await p.locator('#planBody .md strong').count()) >= 1, await toast());
await shot('plan_saved');
await clearCalls();
await p.click('#planBody .md a[data-ext]'); await p.waitForTimeout(300);
rec('기획안 속 링크', '누른다', '브라우저에서 연다(앱 화면이 바뀌지 않음)', (await called('open_url')).length === 1 && await screen() === 's-plan');
await clearCalls();
await p.click('#cpPlan'); await p.waitForTimeout(300);
const cp2 = await called('copy_text');
rec('기획안 복사', '누른다', '기획안 전체가 복사된다', cp2.length === 1 && cp2[0][1][0] === PLAN && /복사했어요/.test(await toast()));
await p.click('#rePlan');
rec('다시 만들기', '누른다', '내 이야기는 남고 붙여 넣기 화면으로 돌아간다', await vis('#paste') && /6개월/.test(await p.inputValue('#story')));
// 두 번째 기획 + 목록
await p.click('.nav[data-nav="refs"]'); await p.waitForTimeout(600);
const nCards = await p.locator('.card [data-plan]').count();
await p.click(`.card [data-plan] >> nth=${nCards - 1}`);
await p.fill('#story', '두 번째 기획용 내 이야기입니다. 충분히 길게.'); await p.fill('#paste', '# 두 번째 기획안\n\n' + 'x'.repeat(60));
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
rec('폴더 고르기', '폴더를 고른다', '고른 폴더가 보이고 안내가 사라진다', (await txt('#vFolder')).includes(FOLDER) && !(await vis('#vErr')), await txt('#vFolder'));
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
for (const [nav, scr] of [['refs', 's-refs'], ['role', 's-role'], ['plans', 's-plan'], ['video', 's-video'], ['settings', 's-settings']]) {
  await p.click(`.nav[data-nav="${nav}"]`); await p.waitForTimeout(400);
  rec(`메뉴 '${await txt(`.nav[data-nav="${nav}"]`)}'`, '누른다', '그 화면이 열리고 메뉴에 표시', await screen() === scr && await p.getAttribute(`.nav[data-nav="${nav}"]`, 'aria-current') === 'true', await screen());
}
// 다시 열기(앱 재시작과 같은 상황) → 마지막 결과 유지
await p.reload(); await p.waitForTimeout(1500);
rec('콘봇 다시 열기', '창을 새로 연다', '코드를 다시 묻지 않고 마지막 레퍼런스가 바로 보인다', await screen() === 's-refs' && (await p.locator('.card').count()) >= 2);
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
rec('초기화 뒤 다시 시작', '코드를 다시 넣는다', '빈 입력 화면', await screen() === 's-setup' && await p.inputValue('#likes') === '');
await p.click('.nav[data-nav="settings"]'); await p.waitForTimeout(300);
await p.click('#resetBtn'); await p.check('#resetAll'); await p.click('#resetGo'); await p.waitForTimeout(1800);
rec('초기화하기 (만든 자료까지)', '체크하고 누른다', '회원 코드 화면, 기획안·자료 폴더도 휴지통으로', await screen() === 's-lock' && (await api('list_plans')).length === 0, `${await screen()}`);

rec('화면 오류', '점검 전체', 'JS 오류·처리 안 된 오류 없음', errs.length === 0, errs.join(' | '));
fs.writeFileSync(`${OUT}/results.json`, JSON.stringify(R, null, 1));
const bad = R.filter(x => !x.ok);
for (const x of R) console.log((x.ok ? 'OK  ' : 'FAIL') + ` [${x.screen}] ${x.item} — ${x.action} → ${x.expect}${x.ok ? '' : '  ⟵ ' + x.got}`);
console.log(`\n${R.length}개 중 실패 ${bad.length}개`);
await b.close();
