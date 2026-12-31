// 로그인 전에도 볼 수 있는 화면: 첫 화면, 로그인, 회원가입, 기준 검증
import { action, field, h, toast } from './dom.js';
import { enter, get, info, post, session } from './api.js';

export async function homePage(main) {
  main.append(h('section', { class: 'hero' },
    h('p', { class: 'kicker' }, 'LangGraph · Human-in-the-Loop'),
    h('h1', {}, '이 업무, AI Agent로 바꿔도 될까요?'),
    h('p', { class: 'lead' }, '업무를 적으면 AI가 분석하고 판정해 PRD까지 만듭니다. 판정이 모호하거나 위험한 건은 내보내기 전에 AX 담당자가 확인합니다.'),
    h('div', { class: 'row' }, action('가입 없이 체험하기', 'primary big', async () => { await enter('/demo'); location.hash = '#/new'; }), h('a', { class: 'btn big', href: '#/login' }, '로그인')),
    h('p', { class: 'muted' }, '체험에서 만든 건은 본인만 볼 수 있고 7일 뒤 지워집니다. 하루 5번까지 실행할 수 있습니다.')),
  h('ol', { class: 'how' }, [['업무 입력', '한 번만 제출합니다'], ['분석·판정·PRD', 'AI가 끝까지 진행합니다'], ['멈춤 기준 확인', '코드가 위험과 모호함을 찾습니다'], ['AX 담당자 검토', '걸린 건만 사람이 봅니다'], ['결과 내보내기', '확정된 문서를 받습니다']].map(([a, b], n) => h('li', { class: n === 3 ? 'human' : null }, h('b', {}, a), h('span', {}, b)))));
}

const form = (title, fields, label, fn, foot) => h('form', { class: 'card auth', onsubmit: (e) => { e.preventDefault(); fn(); } }, h('h1', {}, title), fields, h('button', { class: 'btn primary', type: 'submit' }, label), foot);
const guard = (fn) => async () => { try { await fn(); } catch (e) { toast(e.message, 'err'); } };

export async function loginPage(main) {
  const email = h('input', { type: 'email', autocomplete: 'username', required: true });
  const pw = h('input', { type: 'password', autocomplete: 'current-password', required: true });
  main.append(form('로그인', [field('이메일', email), field('비밀번호', pw)], '로그인', guard(async () => { await enter('/login', { email: email.value, password: pw.value }); location.hash = '#/cases'; }),
    h('p', { class: 'muted' }, '계정이 없으면 ', h('a', { href: '#/signup' }, '회원가입'), '해 주세요.')));
}

export async function signupPage(main) {
  const deps = await get('/departments');
  const email = h('input', { type: 'email', autocomplete: 'username', required: true });
  const name = h('input', { autocomplete: 'name', required: true, maxlength: 50 });
  const dep = h('select', { required: true }, h('option', { value: '' }, '부서 고르기'), deps.map((d) => h('option', { value: d.id }, d.name)));
  const pw = h('input', { type: 'password', autocomplete: 'new-password', required: true, minlength: 10 });
  main.append(form('회원가입', [field('이름', name), field('부서', dep), field('이메일', email), field('비밀번호', pw, '10자 이상')], '가입 신청', guard(async () => {
    const r = await post('/signup', { email: email.value, password: pw.value, name: name.value, department_id: dep.value });
    toast(r.message);
    location.hash = '#/login';
  }), h('p', { class: 'muted' }, '관리자가 승인하면 로그인할 수 있습니다.')));
}

export async function verifyPage(main, token) {
  const pw = h('input', { type: 'password', autocomplete: 'current-password', required: true });
  main.append(form('이메일 확인', [h('p', {}, '가입할 때 정한 비밀번호를 넣으면 확인이 끝납니다.'), field('비밀번호', pw)], '이메일 확인', guard(async () => {
    toast((await post('/confirm', { token, password: pw.value })).message);
    location.hash = session.user ? '#/cases' : '#/login';
  }), h('p', { class: 'muted' }, '가입한 적이 없다면 이 화면을 닫아 주세요.')));
}

export async function criteriaPage(main) {
  const { criteria, evaluation: e } = await info();
  const pair = (rs, f) => rs.map(f).join(' / ');
  const group = (name) => h('div', { class: 'card' }, h('h2', {}, name), h('ul', {}, Object.values(criteria).filter((c) => c.group === name).map((c) => h('li', {}, c.label))));
  main.append(h('h1', {}, '멈춤 기준과 검증'), h('p', { class: 'muted' }, '하나라도 걸리면 결과를 내보내기 전에 AX 담당자가 확인합니다.'),
    h('div', { class: 'two' }, group('모호'), group('고위험')),
    h('h2', {}, '기준 비교'), h('p', { class: 'muted' }, `가상 업무 ${e.cases}건(사람이 봐야 할 건 ${e.need}건)을 실제 AI로 두 번 돌린 결과입니다(1회 / 2회).`),
    h('div', { class: 'card scroll', tabindex: '0', role: 'region', 'aria-label': '기준 비교표' }, h('table', {}, h('thead', {}, h('tr', {}, ['기준', '멈춘 건', '놓친 건', '괜히 멈춘 건'].map((t) => h('th', { scope: 'col' }, t)))),
      h('tbody', {}, e.policies.map((p, n) => h('tr', { class: n === 0 ? 'pick' : null }, h('th', { scope: 'row' }, p.name), h('td', {}, pair(p.runs, (r) => r.stop)), h('td', {}, pair(p.runs, (r) => r.miss.length)), h('td', {}, pair(p.runs, (r) => r.extra.length))))))),
    h('p', { class: 'note' }, '같은 24건으로 기준을 고르고 평가했으므로 실제보다 좋게 나온 결과일 수 있습니다.'));
}
