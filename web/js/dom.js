// 화면을 만드는 도구. 서버와 LLM 이 준 글은 h() 로 글자로만 넣고, Markdown 은 정화한 뒤에만 넣는다.
import { marked } from '../vendor/marked.esm.js';
import DOMPurify from '../vendor/purify.es.mjs';

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

export const safeHtml = (text) => DOMPurify.sanitize(marked.parse(text ?? ''), { FORBID_TAGS: ['style', 'form', 'input', 'img'], FORBID_ATTR: ['style'] });

export function markdown(text) {
  const el = h('div', { class: 'md' });
  el.innerHTML = safeHtml(text);
  for (const t of el.querySelectorAll('table')) {   // 넓은 표는 표만 옆으로 밀리게 한다
    const box = h('div', { class: 'scroll', tabindex: '0', role: 'region', 'aria-label': '표' });
    t.replaceWith(box);
    box.append(t);
  }
  return el;
}

let timer;
export function toast(text, kind = 'ok') {
  const el = document.getElementById('toast');
  el.textContent = text;
  el.className = `show ${kind}`;
  clearTimeout(timer);
  timer = setTimeout(() => (el.className = ''), Math.max(5000, text.length * 120));   // 긴 안내는 읽을 시간을 더 준다
}

export function confirmBox(title, text, ok = '확인') {
  return new Promise((done) => {
    const box = h('dialog', { class: 'dialog', 'aria-label': title },
      h('h2', {}, title), h('p', {}, text),
      h('div', { class: 'row end' },
        h('button', { class: 'btn', onclick: () => box.close() }, '취소'),
        h('button', { class: 'btn primary', onclick: () => box.close('ok') }, ok)));
    box.addEventListener('close', () => { box.remove(); done(box.returnValue === 'ok'); });
    document.body.append(box);
    box.showModal();
  });
}

export function field(label, control, hint) {
  const id = `f${Math.random().toString(36).slice(2)}`;
  control.id = id;
  const note = hint && h('p', { class: 'hint', id: `${id}h` }, hint);
  if (hint) control.setAttribute('aria-describedby', `${id}h`);
  return h('div', { class: 'field' }, h('label', { for: id }, label), control, note);
}

export function counted(control, max) {
  control.setAttribute('maxlength', max);
  const n = h('span', { class: 'count' });
  const draw = () => (n.textContent = `${control.value.length.toLocaleString()} / ${max.toLocaleString()}자`);
  control.addEventListener('input', draw);
  control.recount = draw;
  draw();
  return n;
}

export const when = (iso) => (iso ? new Date(iso).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '-');
export function ago(iso) {
  const m = Math.floor((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? '방금' : m < 60 ? `${m}분` : m < 1440 ? `${Math.floor(m / 60)}시간` : `${Math.floor(m / 1440)}일`;
}

/** 버튼을 누르는 동안 다시 누르지 못하게 하고, 오류는 알림으로 보여 준다. */
export function action(label, cls, fn, extra = {}) {
  const btn = h('button', { class: `btn ${cls}`, type: 'button', ...extra, onclick: async () => {
    btn.disabled = true;
    try { await fn(); } catch (e) { toast(e.message, 'err'); } finally { btn.disabled = false; }
  } }, label);
  return btn;
}
