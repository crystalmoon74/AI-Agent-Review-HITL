// 관리자 화면: 사용자, 부서
import { action, confirmBox, field, h, toast, when } from './dom.js';
import { del, get, patch, post, session } from './api.js';

const STATUS = { pending: ['승인 대기', 'wait'], active: ['활성', 'ok'], suspended: ['정지', 'off'] };

export async function usersPage(main) {
  const search = h('input', { type: 'search', placeholder: '이름, 이메일, 부서' });
  const status = h('select', {}, h('option', { value: '' }, '모든 상태'), Object.entries(STATUS).map(([k, [t]]) => h('option', { value: k }, t)));
  const onlyAx = h('input', { type: 'checkbox' });
  const slot = h('div');
  let data;

  const change = async (u, body, title, text) => {
    if (!(await confirmBox(title, text, title))) return;
    await patch(`/admin/users/${u.id}`, body);
    toast(`${u.name}: ${title} 완료`);
    await load();
  };
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const rows = data.users.filter((u) => (!status.value || u.status === status.value) && (!onlyAx.checked || u.is_ax) && [u.name, u.email, u.department].join(' ').toLowerCase().includes(q));
    slot.replaceChildren(
      ...(data.ax_count < 2 ? [h('div', { class: 'panel wait' }, data.ax_count ? 'AX 담당자가 1명입니다. 본인이 요청한 건은 승인할 수 없으므로 2명 이상 지정하기를 권합니다.' : 'AX 담당자가 없습니다. 멈춘 건을 처리할 사람을 지정해 주세요.')] : []),
      ...(data.stuck ? [h('div', { class: 'panel err' }, `처리할 수 있는 AX 담당자가 없어 기다리는 건이 ${data.stuck}건 있습니다.`)] : []),
      h('div', { class: 'card scroll', tabindex: '0', role: 'region', 'aria-label': '사용자 목록' }, h('table', { class: 'wide' },
        h('thead', {}, h('tr', {}, ['이름', '부서', '상태', '역할', 'AX 담당자', '가입일', '관리'].map((t) => h('th', { scope: 'col' }, t)))),
        h('tbody', {}, rows.length ? rows.map((u) => h('tr', {},
          h('td', {}, h('strong', {}, u.name), h('span', { class: 'muted block' }, u.email), h('span', { class: 'muted block' }, u.email_verified ? '이메일 확인됨' : '이메일 확인 전')), h('td', {}, u.department ?? '-'),
          h('td', {}, h('span', { class: `chip ${STATUS[u.status][1]}` }, STATUS[u.status][0])), h('td', {}, u.role === 'admin' ? '관리자' : '일반'),
          h('td', {}, u.is_ax ? h('span', { class: 'chip run' }, 'AX 담당자') : '-'), h('td', {}, when(u.created_at)),
          h('td', {}, u.id === session.user.id ? h('span', { class: 'muted' }, '본인') : h('div', { class: 'row' }, buttons(u)))))
          : h('tr', {}, h('td', { colspan: 7, class: 'muted' }, '조건에 맞는 사용자가 없습니다.'))))));
  };
  const buttons = (u) => {
    if (u.status === 'pending') return action('가입 승인', 'small primary', () => change(u, { status: 'active' }, '가입 승인', `${u.name}님이 로그인할 수 있게 됩니다.${u.email_verified ? '' : ' 이 이메일이 본인 것인지는 확인되지 않았습니다.'}`), { disabled: data.mail_on && !u.email_verified });
    if (u.status === 'suspended') return action('정지 해제', 'small', () => change(u, { status: 'active' }, '정지 해제', `${u.name}님이 다시 로그인할 수 있게 됩니다.`));
    return [
      u.is_ax ? action('AX 해제', 'small', () => change(u, { is_ax: false }, 'AX 담당자 해제', `${u.name}님은 더 이상 멈춘 건을 승인할 수 없습니다.`))
        : action('AX 지정', 'small primary', () => change(u, { is_ax: true }, 'AX 담당자 지정', `${u.name}님이 멈춘 건을 보고 승인할 수 있게 됩니다.`)),
      u.role === 'admin' ? action('관리자 해제', 'small', () => change(u, { role: 'user' }, '관리자 해제', `${u.name}님은 관리자 화면을 쓸 수 없게 됩니다.`))
        : action('관리자 지정', 'small', () => change(u, { role: 'admin' }, '관리자 지정', `${u.name}님이 사용자와 권한을 관리할 수 있게 됩니다.`)),
      action('정지', 'small danger', () => change(u, { status: 'suspended' }, '정지', `${u.name}님은 바로 로그아웃되고 AX 담당자 권한도 없어집니다.`))];
  };
  const load = async () => { data = await get('/admin/users'); draw(); };
  [search, status, onlyAx].forEach((el) => el.addEventListener('input', draw));
  main.append(h('h1', {}, '사용자'), h('div', { class: 'row filters' }, field('검색', search), field('상태', status), h('label', { class: 'check' }, onlyAx, 'AX 담당자만 보기')), slot);
  await load();
  return 0;
}

export async function departmentsPage(main) {
  const slot = h('div');
  const load = async () => {
    const rows = await get('/departments');
    slot.replaceChildren(h('ul', { class: 'card plain' }, rows.map((d) => h('li', { class: 'row between' }, d.name, action('삭제', 'small danger', async () => {
      if (!(await confirmBox('부서 삭제', `${d.name} 부서를 지웁니다.`, '삭제'))) return;
      await del(`/admin/departments/${d.id}`);
      await load();
    }, { 'aria-label': `${d.name} 삭제` })))));
  };
  const name = h('input', { maxlength: 50 });
  main.append(h('h1', {}, '부서'), h('p', { class: 'muted' }, '회원가입할 때 고르는 부서입니다.'), slot,
    h('div', { class: 'row filters' }, field('새 부서 이름', name), action('추가', 'primary', async () => { await post('/admin/departments', { name: name.value }); name.value = ''; toast('추가했습니다'); await load(); })));
  await load();
  return 0;
}
