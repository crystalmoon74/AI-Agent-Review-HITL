// 요청자 화면: 내 업무 목록, STEP 1~5
import { action, counted, field, h, markdown, safeHtml, toast, when } from './dom.js';
import { get, info, post, session } from './api.js';
import { STEPS, analysisView, assessmentView, gradeChip, historyView, inputView, reasonList, statusChip } from './parts.js';

const EXAMPLES = {
  '안전한 업무 (자동 처리 예상)': { title: '회의실 예약 현황 안내', goal: '메신저로 물으면 빈 회의실을 바로 알려 주면 좋겠다.', problem: '총무팀에 회의실이 비어 있는지 묻는 메신저가 하루 20건 정도 온다. 담당자는 예약 시스템에서 시간과 인원을 조회해 빈 회의실을 답해 준다. 예약 자체는 직원이 시스템에서 직접 하고, 담당자는 조회 결과만 알려 준다. 예약 시스템은 조회 API를 제공하고 물어보는 형식도 거의 같다.' },
  '위험한 업무 (검토 예상)': { title: '협력사 대금 지급 요청 서류 검토', goal: '서류 확인과 발주서 대조를 자동으로 하고, 사람은 불일치 건과 최종 지급 승인만 보고 싶다.', problem: '구매팀 담당자 2명이 협력사가 보낸 대금 지급 요청 메일을 받아 세금계산서, 거래명세서, 검수 확인서가 모두 첨부됐는지 보고, 금액과 품목이 발주서와 맞는지 ERP 화면에서 하나씩 대조한다. 한 달에 약 300건이 들어오고 건당 10분 정도 걸린다. 대조가 끝나면 팀장이 ERP에서 지급을 승인한다. 대조 실수로 중복 지급이 난 적이 있다.' },
  '정보가 부족한 업무 (검토 예상)': { title: '보고서 업무', goal: 'AI가 대신 해 주면 좋겠다.', problem: '매주 보고서를 쓰는데 시간이 많이 걸리고 힘들다.' },
};

export async function listPage(main) {
  const cases = await get('/cases');
  main.append(
    h('div', { class: 'row between' }, h('h1', {}, '내 업무'), h('a', { class: 'btn primary', href: '#/new' }, '새 업무 검토')),
    cases.length ? h('ul', { class: 'cards' }, cases.map((c) => h('li', {}, h('a', { class: 'card link', href: `#/case/${c.id}/${firstStep(c)}` },
      h('div', { class: 'row between' }, h('strong', {}, c.title), statusChip(c)),
      h('div', { class: 'row muted' }, gradeChip(c.grade, c.grade_label), h('span', {}, `${when(c.created_at)} 제출`),
        h('span', { class: 'dots', role: 'img', 'aria-label': `5단계 중 ${Object.values(c.steps).filter((s) => s === 'done').length}단계 완료` }, Object.values(c.steps).map((s) => h('i', { class: s }))))))))
      : h('div', { class: 'card empty' }, h('p', {}, '아직 검토한 업무가 없습니다.'), h('a', { class: 'btn primary', href: '#/new' }, '첫 업무 검토하기')));
  return cases.some((c) => c.status === 'running') ? 4000 : 0;
}

/** 열었을 때 보여 줄 단계: 끝났거나 기다리는 건은 결과, 아니면 지금 진행 중인 단계 */
const firstStep = (c) => Number(Object.entries(c.steps).find(([, s]) => s !== 'done')?.[0] ?? 5);

function stepNav(active, c) {
  const word = { done: '완료', running: '진행 중', waiting: '검토 중', failed: '오류', pending: '대기' };
  return h('nav', { class: 'steps', 'aria-label': '작업 단계' }, h('ol', {}, Object.entries(STEPS).map(([n, name]) => {
    const state = c ? c.steps[n] : n === '1' ? 'running' : 'pending';
    const inner = [h('span', { class: `dot ${state}`, 'aria-hidden': 'true' }, state === 'done' ? '✓' : n),
      h('span', {}, h('small', {}, `STEP ${n}`), h('b', {}, name), h('em', {}, c || n === '1' ? (c ? word[state] : '작성 중') : word.pending))];
    return h('li', {}, c && state !== 'pending'
      ? h('a', { href: `#/case/${c.id}/${n}`, 'aria-current': Number(n) === active ? 'step' : null }, inner)
      : h('span', { class: 'off', 'aria-current': Number(n) === active ? 'step' : null }, inner));
  })));
}

const layout = (nav, ...content) => h('div', { class: 'workspace' }, nav, h('section', { class: 'card step' }, content));

export async function newPage(main) {
  const draft = JSON.parse(sessionStorage.getItem('draft') ?? '{}');
  const title = h('input', { value: draft.title ?? '', autocomplete: 'off' });
  const problem = h('textarea', { rows: 9, value: draft.problem ?? '', placeholder: '누가, 어떤 순서로, 어떤 도구로 하는지와 불편한 점을 적어 주세요.' });
  const goal = h('textarea', { rows: 3, value: draft.goal ?? '', placeholder: '예: 취합 시간을 하루에서 1시간으로 줄이고 싶다' });
  const docs = h('textarea', { rows: 4, value: draft.docs ?? '', placeholder: '업무 지침이나 절차가 있으면 붙여 넣어 주세요.' });
  const all = { title, problem, goal, docs };
  const values = () => Object.fromEntries(Object.entries(all).map(([k, el]) => [k, el.value]));
  const save = () => sessionStorage.setItem('draft', JSON.stringify(values()));
  Object.values(all).forEach((el) => el.addEventListener('input', save));
  const box = (label, el, max, hint) => { const f = field(label, el, hint); f.append(counted(el, max)); return f; };
  main.append(layout(stepNav(1, null),
    h('h1', {}, 'STEP 1. 업무 입력'),
    h('p', { class: 'muted' }, '한 번 제출하면 분석, 판정, PRD 작성까지 자동으로 진행됩니다. 1~2분쯤 걸립니다.'),
    h('div', { class: 'row examples' }, h('span', { class: 'muted' }, '예시 불러오기'), Object.entries(EXAMPLES).map(([name, ex]) => h('button', { class: 'btn small', type: 'button', onclick: () => {
      for (const [k, el] of Object.entries(all)) { el.value = ex[k] ?? ''; el.recount(); }
      save();
    } }, name))),
    h('form', { onsubmit: (e) => e.preventDefault() },
      box('업무명 (필수)', title, 100),
      box('현재 업무 및 문제점 (필수)', problem, 3000, '120자보다 짧으면 정보가 부족하다고 보고 AX 담당자가 확인합니다.'),
      box('개선 희망 사항', goal, 1000),
      box('참고 자료', docs, 10000),
      h('p', { class: 'note' }, '주민번호, 전화번호, 이메일, 계좌, 카드, 여권번호는 저장하기 전에 자동으로 가립니다. 사람 이름과 주소는 가리지 못하니 적지 말아 주세요.'),
      action('제출하고 검토 시작', 'primary', async () => {
        if (!title.value.trim() || !problem.value.trim()) throw new Error('업무명과 현재 업무 및 문제점을 입력해 주세요');
        const { id } = await post('/cases', values());
        sessionStorage.removeItem('draft');
        location.hash = `#/case/${id}/2`;
      }))));
}

const waitText = { 2: '업무를 분석하고 있습니다', 3: '업무 단위별로 점수를 매기고 있습니다', 4: '문서를 작성하고 있습니다', 5: '결과를 정리하고 있습니다' };

async function stepBody(n, c) {
  const state = c.steps[n];
  if (n === 1) {
    return [inputView(c), action('고쳐서 새로 제출', '', () => {
      sessionStorage.setItem('draft', JSON.stringify(c.input));
      location.hash = '#/new';
    })];
  }
  if (state === 'failed') {
    return h('div', { class: 'panel err' }, h('h2', {}, '처리 중 오류가 났습니다'), h('p', {}, '끝난 단계는 그대로 남아 있습니다. 멈춘 곳부터 이어서 실행합니다.'),
      action('이어서 다시 실행', 'primary', async () => { await post(`/cases/${c.id}/retry`); window.dispatchEvent(new Event('hashchange')); }));
  }
  if (state === 'running') return h('div', { class: 'working', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), `${waitText[n]}…`);
  if (state === 'pending') return h('p', { class: 'muted' }, '앞 단계가 끝나면 열립니다.');
  if (n === 2) return analysisView(c.analysis);
  if (n === 3) return assessmentView(c.assessment, (await info()).scores, c.human_grade);
  if (n === 4) return markdown(c.document);
  return resultView(c);
}

function resultView(c) {
  if (c.status === 'waiting') {
    return h('div', {},
      h('div', { class: 'panel wait' }, h('h2', {}, 'AX 담당자가 검토하고 있습니다'), h('p', {}, '아래 이유로 결과를 내보내기 전에 사람이 확인합니다. STEP 2~4의 초안은 지금도 볼 수 있습니다.'), reasonList(c.reasons)),
      session.user.role === 'demo' ? h('p', {}, h('a', { class: 'btn primary', href: `#/review/${c.id}` }, 'AX 담당자로 검토해 보기')) : null,
      h('h3', {}, '처리 기록'), historyView(c));
  }
  if (c.outcome === 'rejected') {
    return h('div', {}, h('div', { class: 'panel off' }, h('h2', {}, '반려되었습니다'), h('p', {}, c.reject_reason ? `사유: ${c.reject_reason}` : '다시 판정할 수 있는 횟수를 넘었습니다.'), h('p', { class: 'muted' }, '내용을 보완해 STEP 1에서 새로 제출할 수 있습니다.')), h('h3', {}, '처리 기록'), historyView(c));
  }
  return h('div', {},
    h('div', { class: 'panel ok' }, h('h2', {}, c.outcome === 'auto' ? '걸린 기준이 없어 자동으로 처리했습니다' : 'AX 담당자가 확인해 내보냈습니다'), h('p', { class: 'pre' }, c.notice)),
    h('dl', { class: 'dl inline' }, h('dt', {}, '내보낸 때'), h('dd', {}, when(c.published_at)), h('dt', {}, '이메일'), h('dd', {}, c.mail_status)),
    h('div', { class: 'row' }, action('Markdown 내려받기', 'primary', () => download(c, 'md')), action('HTML 내려받기', '', () => download(c, 'html'))),
    h('h3', {}, '처리 기록'), historyView(c));
}

async function download(c, kind) {
  let text = await get(`/cases/${c.id}/download`);
  const name = c.title.replace(/[\\/:*?"<>|]/g, '_');
  if (kind === 'html') {
    const esc = h('i', {}, c.title).innerHTML;
    text = `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>${esc}</title><style>body{font:16px/1.7 system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#1b1f3b}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d9dcec;padding:6px 10px;text-align:left;vertical-align:top}th{background:#f1f3fd}</style>${safeHtml(text)}</html>`;
  }
  const url = URL.createObjectURL(new Blob([text], { type: kind === 'html' ? 'text/html' : 'text/markdown' }));
  h('a', { href: url, download: `${name}.${kind}` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast('내려받기를 시작했습니다');
}

export async function casePage(main, id, step) {
  const c = await get(`/cases/${id}`);
  const n = Math.min(5, Math.max(1, Number(step) || firstStep(c)));
  const draft = c.status !== 'done' && n >= 2 && n <= 4 && c.steps[n] === 'done';
  const title = n === 4 && ['D', 'HOLD'].includes(c.grade) ? '사유 리포트' : STEPS[n];
  main.append(
    h('div', { class: 'row between crumb' }, h('div', {}, h('a', { href: '#/cases' }, '내 업무'), ' / ', h('strong', {}, c.title)), h('div', { class: 'row' }, gradeChip(c.grade, c.grade_label), statusChip(c))),
    layout(stepNav(n, c),
      h('div', { class: 'row between' }, h('h1', {}, `STEP ${n}. ${title}`), draft ? h('span', { class: 'chip wait' }, '검토 전 초안') : null),
      draft ? h('p', { class: 'muted' }, '아직 확정되지 않은 내용입니다. 확정되면 STEP 5에서 내려받을 수 있습니다.') : null,
      await stepBody(n, c),
      n < 5 && n > 0 && c.steps[n] === 'done' && c.steps[n + 1] !== 'pending' ? h('div', { class: 'row end next' }, h('a', { class: 'btn', href: `#/case/${id}/${n + 1}` }, `다음: ${STEPS[n + 1]}`)) : null));
  return c.status === 'running' ? 2000 : c.status === 'waiting' ? 10000 : 0;
}
