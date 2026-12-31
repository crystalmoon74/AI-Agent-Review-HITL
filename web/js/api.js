import { API } from './config.js';
import { toast } from './dom.js';

const KEY = 'agent-review-token';
export const session = { user: null };
export const hasToken = () => !!localStorage.getItem(KEY);

async function call(method, path, body) {
  const token = localStorage.getItem(KEY);
  const slow = setTimeout(() => toast('서버를 깨우는 중입니다. 최대 1분쯤 걸릴 수 있습니다.', 'info'), 4000);
  let res;
  try {
    res = await fetch(`${API}/api${path}`, {
      method,
      headers: { ...(body && { 'Content-Type': 'application/json' }), ...(token && { Authorization: `Bearer ${token}` }) },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error('서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요');
  } finally {
    clearTimeout(slow);
  }
  if (res.status === 401 && token && path !== '/login') {
    localStorage.removeItem(KEY);
    session.user = null;
    location.hash = '#/login';
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    const err = new Error(typeof detail === 'string' ? detail : '입력한 내용을 확인해 주세요');
    err.status = res.status;
    throw err;
  }
  return res.headers.get('content-type')?.includes('json') ? res.json() : res.text();
}

export const get = (p) => call('GET', p);
export const post = (p, b) => call('POST', p, b);
export const patch = (p, b) => call('PATCH', p, b);
export const del = (p) => call('DELETE', p);

export async function enter(path, body) {
  const { token, user } = await post(path, body);
  localStorage.setItem(KEY, token);
  session.user = user;
}
export async function leave() {
  await post('/logout').catch(() => {});
  localStorage.removeItem(KEY);
  session.user = null;
}
let infoCache;
export const info = () => (infoCache ??= get('/info').catch((e) => { infoCache = null; throw e; }));
