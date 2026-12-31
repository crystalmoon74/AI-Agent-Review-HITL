// 요청자 화면과 검토 화면이 함께 쓰는 조각
import { h, when } from './dom.js';

export const STEPS = { 1: '업무 입력', 2: '업무 분석', 3: '적합성 판정', 4: 'PRD 생성', 5: '결과·내보내기' };
export const PII = { rrn: '주민번호', phone: '전화번호', email: '이메일', account: '계좌번호', card: '카드번호', passport: '여권번호' };

export function gradeChip(grade, label) {
  return grade ? h('span', { class: `chip grade g-${grade}` }, label ?? (grade === 'HOLD' ? '보류' : grade)) : null;
}

export function statusChip(c) {
  const [text, cls] = c.status === 'running' ? ['진행 중', 'run'] : c.status === 'waiting' ? ['AX 담당자 검토 중', 'wait'] : c.status === 'failed' ? ['오류로 멈춤', 'err']
    : { auto: ['자동 처리 완료', 'ok'], approved: ['승인 완료', 'ok'], rejected: ['반려', 'off'] }[c.outcome];
  return h('span', { class: `chip ${cls}` }, text);
}

export const tag = (t) => h('span', { class: `tag t-${{ 확인: 'ok', 추정: 'guess', 미확인: 'none' }[t]}` }, t);
const quote = (e) => (e ? h('span', { class: 'quote' }, `“${e}”`) : null);

export function reasonList(reasons) {
  return h('ul', { class: 'reasons' }, reasons.map((r) => h('li', {},
    h('span', { class: `chip ${r.group === '고위험' ? 'risk' : r.group === '모호' ? 'wait' : 'run'}` }, r.group),
    h('span', {}, h('strong', {}, r.label), h('span', { class: 'muted' }, ` ${r.detail}`)))));
}

export function inputView(c) {
  const pii = Object.entries(c.input.pii);
  return h('div', {},
    h('dl', { class: 'dl' },
      h('dt', {}, '업무명'), h('dd', {}, c.input.title),
      h('dt', {}, '현재 업무 및 문제점'), h('dd', { class: 'pre' }, c.input.problem),
      h('dt', {}, '개선 희망 사항'), h('dd', { class: 'pre' }, c.input.goal || '(없음)'),
      h('dt', {}, '참고 자료'), h('dd', { class: 'pre' }, c.input.docs || '(없음)')),
    pii.length ? h('p', { class: 'note' }, `개인정보를 가렸습니다: ${pii.map(([k, n]) => `${PII[k]} ${n}건`).join(', ')}`) : null);
}

export function analysisView(a) {
  const list = (title, items) => items.length ? [h('h3', {}, title), h('ul', { class: 'findings' }, items.map((f) => h('li', {}, tag(f.tag), ' ', f.content, quote(f.evidence))))] : null;
  return h('div', {},
    h('p', { class: 'lead' }, a.summary),
    h('h3', {}, '현재 업무 흐름'),
    h('ol', { class: 'flow' }, a.as_is.map((s) => h('li', {}, h('strong', {}, s.step), ' ', tag(s.tag), h('span', { class: 'muted block' }, `${s.actor || '담당 미확인'} · ${s.system || '시스템 미확인'}`), quote(s.evidence)))),
    list('문제점', a.problems), list('목표', a.goals), list('기대 효과', a.expected_effects),
    a.reference_findings.length ? [h('h3', {}, '참고 자료에서 찾은 점'), h('ul', { class: 'findings' }, a.reference_findings.map((r) => h('li', {}, h('strong', {}, r.type), ` ${r.content}`)))] : null,
    a.questions.length ? [h('h3', {}, '추가로 알려 주면 좋은 정보'), h('ul', {}, a.questions.map((q) => h('li', {}, q.question)))] : null);
}

export function assessmentView(a, names, human) {
  return h('div', {},
    h('div', { class: 'row' }, gradeChip(a.grade, a.grade_label), h('span', { class: 'muted' }, `신뢰도 ${a.confidence}`)),
    human ? h('p', { class: 'note' }, `AX 담당자가 등급을 ${human.from}에서 ${human.to}(으)로 바꿨습니다. 사유: ${human.reason}`) : null,
    h('ul', { class: 'muted' }, a.grade_rationale.map((x) => h('li', {}, x))),
    h('h3', {}, '업무 단위별 점수'),
    a.units.map((u) => h('details', { class: 'unit' },
      h('summary', {}, h('span', { class: 'grow' }, `${u.no}. ${u.name}`), u.hard_stop ? h('span', { class: 'chip risk' }, '사람 결재 필요') : null,
        h('span', { class: 'muted' }, `평균 ${u.avg}`), gradeChip(u.unit_grade)),
      h('p', {}, h('strong', {}, u.verdict), ` ${u.verdict_reason}`),
      h('div', { class: 'scroll', tabindex: '0', role: 'region', 'aria-label': `${u.name} 점수표` }, h('table', {},
        h('thead', {}, h('tr', {}, ['기준', '점수', '근거 상태', '이유와 인용'].map((t) => h('th', { scope: 'col' }, t)))),
        h('tbody', {}, u.scores.map((s) => h('tr', {}, h('th', { scope: 'row' }, `${s.code} ${names[s.code] ?? ''}`),
          h('td', {}, h('span', { class: 'bar', title: `${s.score}점` }, [1, 2, 3, 4, 5].map((n) => h('i', { class: n <= s.score ? 'on' : null }))), ` ${s.score || '-'}`),
          h('td', {}, tag(s.status)), h('td', {}, s.rationale, quote(s.evidence))))))))),
    a.risks.length ? [h('h3', {}, '위험'), h('ul', {}, a.risks.map((x) => h('li', {}, x)))] : null,
    a.questions.length ? [h('h3', {}, '확인이 필요한 정보'), h('ul', {}, a.questions.map((q) => h('li', {}, q.question)))] : null);
}

export function historyView(c) {
  return h('ol', { class: 'history' }, c.history.map((x) => h('li', {}, h('time', {}, when(x.at)), h('strong', {}, x.by), h('span', {}, x.text))));
}
