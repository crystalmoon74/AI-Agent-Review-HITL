// AX 담당자 화면: 승인 대기함, 검토 상세, 발송함
import { action, ago, confirmBox, field, h, markdown, toast, when } from './dom.js';
import { get, info, post, session } from './api.js';
import { analysisView, assessmentView, gradeChip, historyView, inputView, reasonList, statusChip } from './parts.js';

export async function queuePage(main) {
  const cases = await get('/reviews');
  main.append(h('h1', {}, '승인 대기함'), h('p', { class: 'muted' }, '모호하거나 고위험이라 결과를 내보내기 전에 멈춘 건입니다. 오래 기다린 건부터 보입니다.'),
    cases.length ? h('ul', { class: 'cards' }, cases.map((c) => h('li', {}, h('a', { class: 'card link', href: `#/review/${c.id}` },
      h('div', { class: 'row between' }, h('strong', {}, c.title), h('span', { class: 'chip wait' }, `${ago(c.updated_at)} 대기`)),
      h('div', { class: 'row muted' }, gradeChip(c.grade, c.grade_label), h('span', {}, [c.requester, c.department].filter(Boolean).join(' · ')), c.own ? h('span', { class: 'chip off' }, '내가 요청한 건(승인 불가)') : null),
      h('div', { class: 'row' }, c.reasons.map((r) => h('span', { class: `chip ${r.group === '고위험' ? 'risk' : 'wait'}` }, r.label)))))))
      : h('div', { class: 'card empty' }, h('p', {}, '기다리는 건이 없습니다.')));
  return 10000;
}

function decision(c, grades) {
  const notice = h('textarea', { rows: 8, value: c.notice });
  const doc = h('textarea', { rows: 14, value: c.document });
  const grade = h('select', {}, h('option', { value: '' }, '새 등급 고르기'), Object.entries(grades).filter(([g]) => g !== c.grade).map(([g, label]) => h('option', { value: g }, label)));
  const why = h('textarea', { rows: 2, maxlength: 1000 });
  const order = h('textarea', { rows: 3, maxlength: 1000, placeholder: '예: 지급 단계는 사람이 한다는 점을 반영해 줘' });
  const reject = h('textarea', { rows: 2, maxlength: 1000 });
  const options = {
    approve: ['승인', '화면에서 본 내용 그대로 내보냅니다.', null, () => ({})],
    edit: ['수정 후 승인', '통보문이나 문서를 고쳐서 내보냅니다.', [field('통보문', notice), field('문서 (Markdown)', doc)], () => {
      const out = { ...(notice.value !== c.notice && { notice: notice.value }), ...(doc.value !== c.document && { document: doc.value }) };
      if (!Object.keys(out).length) throw new Error('고친 내용이 없습니다. 그대로 내보내려면 승인을 골라 주세요');
      if (!notice.value.trim() || !doc.value.trim()) throw new Error('통보문과 문서는 비울 수 없습니다');
      return out;
    }],
    regrade: ['등급 조정', '문서를 새로 만들고, 내보내기 전에 다시 확인받습니다.', [field('새 등급', grade), field('사유 (10자 이상, 요청자에게 보입니다)', why)], () => ({ grade: grade.value, reason: why.value })],
    rejudge: ['다시 판정', `지시를 넣어 AI가 다시 판정하고, 다시 확인받습니다. ${c.rejudge_left}회 남았습니다.`, field('AI에게 줄 지시', order), () => ({ instruction: order.value })],
    reject: ['반려', '아무것도 내보내지 않고 끝냅니다.', field('반려 사유 (요청자에게 보입니다)', reject), () => ({ reason: reject.value })],
  };
  let picked = null;
  const slot = h('div', { class: 'choice' });
  const pick = (key) => {
    picked = key;
    slot.replaceChildren(h('p', {}, options[key][1]), ...[options[key][2] ?? []].flat(), send);
    send.textContent = `${options[key][0]} 처리하기`;
    send.className = `btn ${key === 'reject' ? 'danger' : 'primary'}`;
  };
  const send = action('', 'primary', async () => {
    const body = options[picked][3]();
    if (['approve', 'edit', 'reject'].includes(picked) && !(await confirmBox(options[picked][0], picked === 'reject' ? '반려하면 되돌릴 수 없습니다.' : '내보내면 되돌릴 수 없습니다. 요청자에게 결과가 보입니다.', options[picked][0]))) return;
    await post(`/cases/${c.id}/respond`, { checkpoint_id: c.checkpoint_id, action: picked, ...body });
    toast(['regrade', 'rejudge'].includes(picked) ? '다시 만들고 있습니다. 끝나면 이 화면에서 다시 확인해 주세요' : '처리했습니다');
    window.dispatchEvent(new Event('hashchange'));
  });
  return h('fieldset', { class: 'decision' }, h('legend', {}, '어떻게 할까요?'),
    h('div', { class: 'row' }, Object.entries(options).map(([key, [label]]) => h('label', { class: 'radio' },
      h('input', { type: 'radio', name: 'decision', value: key, disabled: key === 'rejudge' && !c.rejudge_left, onchange: () => pick(key) }), label))), slot);
}

export async function reviewPage(main, id) {
  const [c, i] = await Promise.all([get(`/cases/${id}`), info()]);
  main.append(h('div', { class: 'crumb' }, h('a', { href: '#/reviews' }, '승인 대기함'), ' / ', h('strong', {}, c.title)));
  const head = h('div', { class: 'row between' }, h('h1', {}, c.title), h('div', { class: 'row' }, gradeChip(c.grade, c.grade_label), statusChip(c)));
  const who = h('p', { class: 'muted' }, `${[c.requester, c.department].filter(Boolean).join(' · ')} · ${when(c.created_at)} 제출`);
  if (c.status === 'running') {
    main.append(h('section', { class: 'card' }, head, who, h('div', { class: 'working', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), '처리하고 있습니다. 1~2분쯤 걸릴 수 있습니다…')));
    return 2000;
  }
  if (c.status === 'failed') {
    main.append(h('section', { class: 'card' }, head, who, h('div', { class: 'panel err' }, h('p', {}, '처리 중 오류가 났습니다. 멈춘 곳부터 이어서 실행할 수 있습니다.'),
      action('이어서 다시 실행', 'primary', async () => { await post(`/cases/${id}/retry`); window.dispatchEvent(new Event('hashchange')); }))));
    return 0;
  }
  if (c.status === 'done') {
    main.append(h('section', { class: 'card' }, head, who, h('p', {}, c.outcome === 'rejected' ? '반려한 건입니다.' : '내보낸 건입니다.'), h('h2', {}, '처리 기록'), historyView(c), h('a', { class: 'btn', href: '#/reviews' }, '대기함으로')));
    return 0;
  }
  const fold = (title, body, open) => h('details', { class: 'card fold', open }, h('summary', {}, title), body);
  main.append(
    h('section', { class: 'card' }, head, who,
      h('div', { class: 'two' },
        h('div', { class: 'panel wait' }, h('h2', {}, '멈춘 이유'), reasonList(c.reasons)),
        h('div', { class: 'panel' }, h('h2', {}, '통과시키면 일어날 일'), h('ul', {},
          h('li', {}, `요청자 ${c.requester}에게 결과와 문서가 공개됩니다.`),
          h('li', {}, c.backlog ? '개발 백로그에 등록됩니다.' : '전환 대상이 아니므로 개발 백로그에는 등록하지 않습니다.'),
          h('li', {}, c.mails ? '요청자에게 결과 메일이 나갑니다.' : '이메일은 보내지 않습니다.')))),
      c.approval_tasks?.length ? h('p', { class: 'note' }, `참고: 사람의 결재가 필요한 작업이 있습니다(${c.approval_tasks.join(', ')}). PRD의 승인 게이트에 담겼는지 확인해 주세요.`) : null,
      c.can_respond ? decision(c, i.grades) : h('p', { class: 'note' }, c.own ? '본인이 요청한 건은 승인할 수 없습니다. 다른 AX 담당자가 처리합니다.' : '응답할 수 없는 건입니다.')),
    c.can_respond ? fold('요청자에게 보일 통보문', h('p', { class: 'pre' }, c.notice), true) : null,
    fold('입력 원문 (개인정보는 가려짐)', inputView(c), true),
    fold('적합성 판정', assessmentView(c.assessment, i.scores, c.human_grade), true),
    fold(['D', 'HOLD'].includes(c.grade) ? '내보낼 문서: 사유 리포트' : '내보낼 문서: PRD', markdown(c.document), false),
    fold('업무 분석', analysisView(c.analysis), false),
    fold('처리 기록', historyView(c), false));
  return 0;   // 작성 중인 응답이 지워지지 않게 자동으로 새로 그리지 않는다. 그사이 바뀌면 서버가 거부한다
}

async function resend(r) {
  if (r.mail === 'unknown' && !(await confirmBox('다시 보내기', '이미 나갔을 수도 있는 메일입니다. 다시 보내면 요청자가 두 번 받을 수 있습니다.', '다시 보내기'))) return;
  const { mail, mail_status } = await post(`/outbox/${r.case_id}/mail`);
  toast(`메일: ${mail_status}`, mail === 'sent' ? 'ok' : 'err');
  window.dispatchEvent(new Event('hashchange'));
}

export async function outboxPage(main) {
  const rows = await get('/outbox');
  main.append(h('h1', {}, '발송함'), h('p', { class: 'muted' }, session.user.role === 'demo' ? '체험에서는 이메일을 보내지 않습니다.' : '요청자에게 나간 결과입니다.'),
    rows.length ? h('div', { class: 'card scroll', tabindex: '0', role: 'region', 'aria-label': '발송함' }, h('table', {}, h('thead', {}, h('tr', {}, ['내보낸 때', '업무', '요청자', '등급', '백로그', '이메일'].map((t) => h('th', { scope: 'col' }, t)))),
      h('tbody', {}, rows.map((r) => h('tr', {}, h('td', {}, when(r.published_at)), h('td', {}, r.title), h('td', {}, r.requester ?? '-'), h('td', {}, gradeChip(r.grade)), h('td', {}, r.backlog ? '등록' : '-'), h('td', {}, r.mail_status, ['failed', 'unknown'].includes(r.mail) ? action('다시 보내기', 'small', () => resend(r)) : null))))))
      : h('div', { class: 'card empty' }, h('p', {}, '아직 나간 결과가 없습니다.')));
  return 0;
}
