// 화면 전수 점검: 회원처럼 모든 화면·버튼을 눌러 보고, 눌렀는데 아무 일도 없거나 오류가 나면 기록한다.
import pw from 'playwright';
import fs from 'fs';
const BASE = process.env.QA_URL || 'http://127.0.0.1:8799';
const OUT = process.env.QA_OUT || 'qa_out'; fs.mkdirSync(OUT, { recursive: true });
const issues = [], log = [];
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1100, height: 780 } });
p.on('pageerror', e => issues.push('JS 오류: ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) issues.push('콘솔 오류: ' + m.text()); });  // 썸네일(인터넷) 못 받는 건 점검 환경 탓
await p.addInitScript(() => {
  const call = (n) => async (...a) => { const r = await (await fetch('/api/' + n, { method: 'POST', body: JSON.stringify(a) })).json(); if (!r.ok) throw new Error(r.err); return r.res; };
  window.pywebview = { api: new Proxy({}, { get: (_, n) => call(n) }) };
  window.addEventListener('DOMContentLoaded', () => setTimeout(() => window.dispatchEvent(new Event('pywebviewready')), 30));
  window.addEventListener('unhandledrejection', e => console.error('처리 안 된 오류: ' + (e.reason && e.reason.message || e.reason)));
});
let n = 0;
const shot = async (name) => { await p.screenshot({ path: `${OUT}/${String(++n).padStart(2, '0')}_${name}.png`, fullPage: true }); };
const vis = async (sel) => p.isVisible(sel);
const expect = (ok, msg) => { log.push((ok ? 'OK  ' : 'FAIL') + ' ' + msg); if (!ok) issues.push(msg); };
const screen = async () => p.evaluate(() => [...document.querySelectorAll('.screen')].find(s => !s.hidden)?.id);
const waitFor = async (fn, ms = 20000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await fn()) return true; await p.waitForTimeout(300); } return false; };
const toastText = async () => p.evaluate(() => [...document.querySelectorAll('.toast')].map(t => t.textContent).join(' | '));

await p.goto(BASE + '/index.html'); await p.waitForTimeout(800);
expect(await screen() === 's-lock', '처음엔 회원 코드 화면');
await p.fill('#code', 'YJ-NOPE-0000'); await p.click('#codeBtn'); await p.waitForTimeout(500);
expect(await vis('#codeErr'), '틀린 코드 → 오류 문구');
await p.fill('#code', 'yj-test-0001'); await p.press('#code', 'Enter'); await p.waitForTimeout(1200);
expect(await screen() === 's-setup', '맞는 코드(Enter) → 입력 화면'); await shot('setup_empty');

// 입력 화면
await p.fill('#likes', '사람들 이야기 듣기'); await p.fill('#strengths', '회계 10년'); await p.fill('#hours', '주 10시간');
await p.fill('#models .chrow:nth-child(1) input', 'https://www.youtube.com/@role');
await p.click('#addModel'); expect(await p.locator('#models .chrow').count() === 3, '＋ 채널 추가 → 칸 하나 늘어남');
await p.click('#models .chrow:nth-child(3) button'); expect(await p.locator('#models .chrow').count() === 2, '삭제 → 칸 줄어듦');
await p.click('#addLink'); expect(await p.locator('#links .chrow').count() === 2, '＋ 링크 추가');
await p.fill('#serList .sercard:nth-child(1) [data-k=name]', '해외 사례');
await p.fill('#serList .sercard:nth-child(1) [data-k=ex]', 'https://youtu.be/EXAMPLEVID1'); await p.press('#serList .sercard:nth-child(1) [data-k=ex]', 'Tab');
expect(await waitFor(async () => /맞췄어요|Quit/.test(await p.textContent('#exi-0-0') || ''), 8000), '예시 영상 넣으면 제목 미리보기');
expect(await p.getAttribute('#serList .sercard:nth-child(1) [data-days="90"]', 'aria-pressed') === 'true', '오래된 예시 → 기간 3달로 자동');
await p.click('#serList .sercard:nth-child(1) [data-days="30"]');
expect(await p.getAttribute('#serList .sercard:nth-child(1) [data-days="30"]', 'aria-pressed') === 'true', '기간 버튼 누르면 바뀜');
expect(await p.inputValue('#serList .sercard:nth-child(1) [data-k=ex]') === 'https://youtu.be/EXAMPLEVID1', '기간 바꿔도 예시 영상 그대로');
await p.click('#addSer'); expect(await p.locator('#serList .sercard').count() === 2, '＋ 시리즈 추가');
await p.click('#serList [data-del="1"]'); expect(await p.locator('#serList .sercard').count() === 1, '시리즈 빼기');
expect(!(await p.$('#modeList')) && !(await p.$('[data-mode]')), '예전 찾기 방식 3가지가 화면에 없음');
await shot('setup_filled');
await p.click('#runBtn'); await p.waitForTimeout(300);
expect(await vis('#setupErr'), '내 채널 없이 분석 시작 → 안내 문구');
await p.click('#saveOnly'); await p.waitForTimeout(800);
expect(await screen() === 's-role', '저장만 하기 → 롤모델 점검 화면');
expect(/사람들 이야기/.test(await p.textContent('#meBox')), '롤모델 화면에 좋아하는 일 보임');
await shot('role_before');

// 롤모델 점검
await p.click('#fuBtn'); await p.waitForTimeout(300);
expect(/점검하기/.test(await toastText()), '점검 전에 Claude로 그리기 → 먼저 점검 안내');
await p.click('#rcBtn');
expect(await waitFor(async () => /큰롤모델/.test(await p.textContent('#rcBody') || ''), 20000), '점검하기 → 롤모델 결과');
expect(/주 [\d.]+편/.test(await p.textContent('#rcBody')), '업로드 속도 표시'); await shot('role_checked');
await p.click('#fuBtn'); await p.waitForTimeout(400);
expect(/복사/.test(await toastText()), 'Claude로 그리기 → 복사 안내');
await p.evaluate(async () => fetch('/api/__future', { method: 'POST', body: JSON.stringify([{ role: '큰롤모델', calling: '숫자에 막힌 직장인을 돕는 사람', me_channel: { name: '엑셀 언니', tagline: '퇴근 1시간 당기기', videos: ['a', 'b', 'c'] }, problems: ['야근'], value: ['자동화'], day: ['06:30 메모'] }]) }));
expect(await waitFor(async () => /엑셀 언니/.test(await p.textContent('#fuBody') || ''), 8000), 'Claude가 저장하면 미래 채널이 화면에 저절로 뜸');
await shot('role_future');
await p.click('#roleEdit'); expect(await screen() === 's-setup', '내 정보 고치기 → 입력 화면');
expect(await p.inputValue('#likes') === '사람들 이야기 듣기', '입력 화면에 저장한 값 그대로');

// 분석
await p.fill('#myCh', 'https://www.youtube.com/@me');
await p.click('#runBtn');
expect(await waitFor(async () => await screen() === 's-refs', 60000), '분석 시작 → 끝나면 레퍼런스 화면'); await shot('refs');
const groups = await p.$$eval('#fmts .fmt h2', e => e.map(x => x.textContent));
expect(groups.includes('급상승 영상') && groups.includes('해외 사례'), '레퍼런스에 급상승 영상·내 시리즈 묶음: ' + groups.join(','));
const cards = await p.locator('.card').count(); expect(cards >= 2, '레퍼런스 카드 ' + cards + '장');
expect(!(await p.$('#scopeBtn')) && !(await p.$('#addF')) && !(await p.$('.hov')), '필요 없는 버튼(찾는 범위·시리즈 추가 칸·겹치는 기획하기) 없음');
for (const t of await p.$$eval('#ftabs .pill', e => e.map(x => x.textContent))) {
  await p.click(`#ftabs .pill:text-is("${t}")`); await p.waitForTimeout(150);
  expect(await p.getAttribute(`#ftabs .pill:text-is("${t}")`, 'aria-pressed') === 'true', `시리즈 탭 '${t}' 누르면 선택됨`);
}
await p.click('#ftabs .pill:text-is("전체")');
// 기간이 짧아 0편인 시리즈 → '기간 늘려 다시 찾기' 한 번에
await p.click('.nav[data-nav="settings"]'); await p.click('#editSetup'); await p.click('#serList .sercard:nth-child(1) [data-days="7"]');
await p.click('#runBtn'); await waitFor(async () => await screen() === 's-refs', 60000);
expect(!!(await p.$('[data-widen]')), '1주로 찾아 0편 → 기간 늘려 다시 찾기 버튼'); await shot('refs_empty_series');
await p.click('[data-widen]'); await p.waitForTimeout(500);
expect(await waitFor(async () => await screen() === 's-refs' && !(await p.$('[data-widen="해외 사례"][data-days="30"]')) && (await p.locator('.card').count()) >= 2, 60000), '기간 늘려 다시 찾기 → 다시 분석해서 영상 나옴');

// 기획
await p.click('.card [data-plan]'); expect(await screen() === 's-plan', '이 영상으로 기획하기 → 기획 화면');
expect(await p.isDisabled('#mkMat'), '내 이야기 없으면 자료 복사 버튼 꺼져 있음');
await p.fill('#story', '나도 처음 6개월은 수익이 0원이었다. 조회수보다 상품이 먼저였다.');
expect(!(await p.isDisabled('#mkMat')), '내 이야기 쓰면 자료 복사 켜짐');
await p.click('#mkMat'); expect(await waitFor(async () => /복사했어요/.test(await p.textContent('#matMsg') || ''), 15000), '자료 복사 → 완료 문구');
await p.fill('#paste', '# 기획안\n\n## 대본\n### 훅 · 0:00\n저도 처음 6개월은 수익이 0원이었어요. 이 문장은 오십 자를 넘기려고 길게 씁니다.');
await p.click('#savePlan'); await p.waitForTimeout(800);
expect(/기획안을 저장했어요/.test(await toastText()) || await p.isVisible('#cpPlan'), '기획안 불러오기 → 저장'); await shot('plan_saved');
await p.click('.nav[data-nav="plans"]'); await p.waitForTimeout(600);
expect(await p.locator('#planSide [data-pi]').count() >= 1, '내 기획안 목록에 보임');

// 영상
await p.click('.nav[data-nav="video"]'); await p.waitForTimeout(500);
expect(await p.locator('#vStyle option').count() >= 1, '편집 스타일 목록');
await p.click('#vGo'); await p.waitForTimeout(400);
expect(await vis('#vErr'), '폴더 안 고르고 영상 만들기 → 안내'); await shot('video');

// 설정
await p.click('.nav[data-nav="settings"]'); await p.waitForTimeout(500); await shot('settings');
expect(!(await p.$('#setModes')) && !(await p.$('[data-nav="bench"]')), '설정에 찾기 방식·찾는 범위 없음');
const setBtns = await p.$$eval('#s-settings button', e => e.map(x => x.textContent.trim()));
log.push('설정 버튼: ' + setBtns.join(', '));
await p.click('#checkUpd'); await p.waitForTimeout(500); expect(/최신/.test(await toastText()), '업데이트 확인 → 결과 안내');
await p.click('#linkBtn'); await p.waitForTimeout(500); expect(/연결/.test(await toastText()), 'Claude 연결 → 안내');
await p.click('#resetBtn'); expect(await vis('#resetBox'), '초기화 → 확인 창'); await p.click('#resetNo'); expect(!(await vis('#resetBox')), '취소 → 닫힘');
await p.click('#editSetup'); expect(await screen() === 's-setup', '고치기 → 입력 화면');
expect(await p.getAttribute('#serList .sercard:nth-child(1) [data-days="30"]', 'aria-pressed') === 'true', '시리즈 기간이 저장돼 있음');

// 모든 화면 버튼 목록(쓸모 점검용)
const all = await p.$$eval('button', e => e.map(x => (x.id || '') + ':' + x.textContent.trim().slice(0, 20)));
fs.writeFileSync(`${OUT}/buttons.txt`, all.join('\n'));
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify({ issues, log }, null, 1));
console.log(log.join('\n')); console.log('\n문제 ' + issues.length + '개'); issues.forEach(i => console.log(' - ' + i));
await b.close();
