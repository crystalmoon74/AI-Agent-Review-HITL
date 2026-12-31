// 주소에 맞는 화면을 그리고, 진행 중인 건은 주기적으로 새로 그린다. 권한은 서버가 확인하고 여기서는 메뉴만 가린다.
import { action, h, toast } from './dom.js';
import { get, hasToken, leave, post, session } from './api.js';
import { casePage, listPage, newPage } from './requester.js';
import { outboxPage, queuePage, reviewPage } from './reviewer.js';
import { departmentsPage, usersPage } from './admin.js';
import { criteriaPage, homePage, loginPage, signupPage, verifyPage } from './public.js';

const PAGES = { '': homePage, login: loginPage, signup: signupPage, verify: verifyPage, criteria: criteriaPage, cases: listPage, new: newPage, case: casePage, reviews: queuePage, review: reviewPage, outbox: outboxPage, users: usersPage, departments: departmentsPage };
const OPEN = ['', 'login', 'signup', 'verify', 'criteria'];
const app = document.getElementById('app');
let timer, turn = 0;

function topbar(page) {
  const u = session.user;
  const demo = u?.role === 'demo';
  const links = !u ? [] : [['cases', '내 업무'], ...(u.is_ax || demo ? [['reviews', '승인 대기함']] : []), ...(u.is_ax || demo || u.role === 'admin' ? [['outbox', '발송함']] : []), ...(u.role === 'admin' ? [['users', '사용자'], ['departments', '부서']] : [])];
  links.push(['criteria', '기준 검증']);
  const now = { new: 'cases', case: 'cases', review: 'reviews' }[page] ?? page;
  return h('header', { class: 'topbar' },
    h('a', { class: 'brand', href: u ? '#/cases' : '#/' }, h('span', { class: 'mark', 'aria-hidden': 'true' }), 'AI Agent 전환 검토'),
    h('nav', { 'aria-label': '주 메뉴' }, links.map(([p, t]) => h('a', { href: `#/${p}`, 'aria-current': now === p ? 'page' : null }, t))),
    h('div', { class: 'who' }, u ? [demo
      ? h('span', { class: 'switch', role: 'group', 'aria-label': '보는 역할' }, h('a', { href: '#/cases', 'aria-current': now === 'cases' ? 'true' : null }, '요청자로 보기'), h('a', { href: '#/reviews', 'aria-current': now === 'reviews' ? 'true' : null }, 'AX 담당자로 보기'))
      : h('span', {}, u.name, u.is_ax ? h('span', { class: 'chip run' }, 'AX') : null, u.role === 'admin' ? h('span', { class: 'chip run' }, '관리자') : null),
    action(demo ? '체험 끝내기' : '로그아웃', 'small', async () => { await leave(); location.hash = '#/'; draw(); })] : h('a', { class: 'btn small', href: '#/login' }, '로그인')));
}

async function draw(refresh = false) {
  clearTimeout(timer);
  const mine = ++turn;
  let [page, ...args] = location.hash.replace(/^#\/?/, '').split('/');
  if (!(page in PAGES)) page = '';
  if (hasToken() && !session.user) session.user = await get('/me').catch(() => null);
  if (!session.user && !OPEN.includes(page)) return location.replace('#/login');
  if (session.user && ['', 'login', 'signup'].includes(page)) return location.replace('#/cases');
  const main = h('main', { id: 'main', tabindex: '-1' });
  let wait = 0;
  try {
    wait = await PAGES[page](main, ...args);
  } catch (e) {
    if (refresh) wait = 5000;   // 잠깐 끊긴 것이면 보던 화면을 두고 다시 시도한다
    else main.replaceChildren(h('div', { class: 'card empty' }, h('p', {}, e.message), h('a', { class: 'btn', href: '#/' }, '처음으로')));
    if (refresh) { if (mine === turn) timer = setTimeout(() => draw(true), wait); return; }
  }
  if (mine !== turn) return;   // 그사이 다른 화면으로 옮겼다
  const u = session.user;
  if (page === 'cases' && u?.mail_on && u.role !== 'demo' && !u.email_verified) {
    main.prepend(h('div', { class: 'note row between' }, '이메일을 확인하면 검토 결과를 메일로 받을 수 있습니다.', action('확인 메일 받기', 'small', async () => toast((await post('/me/confirm-mail')).message))));
  }
  const old = document.getElementById('main');
  if (!refresh || old?.innerHTML !== main.innerHTML) {   // 바뀐 것이 없으면 펼친 표나 초점을 그대로 둔다
    const y = window.scrollY;
    app.replaceChildren(topbar(page), main);
    document.title = `${main.querySelector('h1')?.textContent ?? ''} · AI Agent 전환 검토`;
    if (refresh) window.scrollTo(0, y);
    else { window.scrollTo(0, 0); main.focus({ preventScroll: true }); }
  }
  if (wait) timer = setTimeout(() => draw(true), wait);
}

if (window.top !== window.self) app.textContent = '새 창에서 열어 주세요.';   // 다른 사이트 안에 끼워 넣지 못하게 한다
else {
  window.addEventListener('hashchange', () => draw());
  draw();
}
