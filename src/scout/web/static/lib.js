// Shared helpers: DOM builder, API client, formatting, icons and small UI pieces.
// All data goes into the page as text nodes, so posting content can never inject HTML.

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith('on')) el[k] = v;
    else if (v != null && v !== false) el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(Infinity).filter(k => k != null && k !== false));
  return el;
}

export function svg(tag, attrs = {}, ...kids) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

/** Returned by a page that updated itself in place, so the router must not rebuild the view. */
export const KEEP = Symbol('keep');

// API
export async function api(path, body) {
  let res;
  try {
    res = await fetch('/api/runs' + path, body && {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  } catch {
    throw new Error('Cannot reach the Scout server. Check that it is still running, then try again.');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `The request failed (${res.status}). Check your inputs and the server log.`);
  return data;
}

// The run list is read by the sidebar badge and by the page itself; share one request.
let listCache = {at: 0, promise: null};
export function runs(fresh = false) {
  if (fresh || Date.now() - listCache.at > 2500) listCache = {at: Date.now(), promise: api('')};
  return listCache.promise;
}

/** Remove every failed, errored or interrupted run on the server. Resolves to how many were deleted. */
export async function clearFailedRuns() {
  const {deleted} = await api('/clear-failed', {});
  runs(true);
  return deleted;
}

// icons (24px stroke paths)
const ICONS = {
  grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zm5 12 4 4',
  plus: 'M12 5v14M5 12h14',
  sparkle: 'M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8zM18 15l.8 2.2L21 18l-2.2.8L18 21l-.8-2.2L15 18l2.2-.8z',
  chart: 'M4 20V10m6 10V4m6 16v-7m4 7H2',
  file: 'M6 3h9l4 4v14H6zM9 12h7M9 16h7',
  briefcase: 'M4 8h16v12H4zM9 8V4h6v4',
  gauge: 'M4 18a8 8 0 1 1 16 0M12 18l4-6',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 4v5l3 2',
  shield: 'M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6zM9 12l2 2 4-4',
  wallet: 'M3 7h18v12H3zM3 7l12-3v3M16 13h2',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  checkCircle: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.5l2.7 2.7L16 9.5',
  alert: 'M12 3l10 18H2zM12 10v5M12 18v.01',
  info: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v5M12 8v.01',
  x: 'M6 6l12 12M18 6L6 18',
  menu: 'M4 7h16M4 12h16M4 17h16',
  download: 'M12 4v11m-5-4 5 5 5-5M5 20h14',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  refresh: 'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  inbox: 'M3 13l3-8h12l3 8v6H3zM3 13h5l1 3h6l1-3h5',
  external: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  pin: 'M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21zM12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z',
};
export const icon = (name, cls = '') =>
  svg('svg', {viewBox: '0 0 24 24', class: ('icon ' + cls).trim(), 'aria-hidden': 'true', focusable: 'false'}, svg('path', {d: ICONS[name] || ICONS.info}));

// formatting
export const MIN_SALARIES = 4; // same minimum the backend uses for quartiles
export const num = n => (n == null || Number.isNaN(Number(n))) ? '—' : new Intl.NumberFormat('en').format(n);
export const day = d => { const t = new Date(d); return Number.isNaN(+t) ? '' : t.toLocaleDateString('en-GB', {day: 'numeric', month: 'short', timeZone: 'UTC'}); };
export function ago(iso) {
  const t = Date.parse(iso);
  if (!iso || Number.isNaN(t)) return '';
  const s = Math.max(0, (Date.now() - t) / 1000);
  for (const [limit, unit, label] of [[60, 1, 'just now'], [3600, 60, 'min'], [86400, 3600, 'h'], [2592000, 86400, 'd']])
    if (s < limit) return unit === 1 ? label : `${Math.floor(s / unit)} ${label} ago`;
  return new Date(t).toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
}
export const money = (v, currency) => {
  try { return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en', {style: 'currency', currency, maximumFractionDigits: 0}).format(v); }
  catch { return num(v); }
};
export const title = r => `${r?.request?.role || 'Untitled role'}${r?.request?.location ? ' in ' + r.request.location : ''}`;

export const STATUS = {
  running: {label: 'Analyzing', tone: 'info'},
  clarification: {label: 'Needs your answers', tone: 'warn'},
  plan_approval: {label: 'Plan to approve', tone: 'warn'},
  completed: {label: 'Completed', tone: 'ok'},
  rejected: {label: 'Rejected', tone: 'muted'},
  failed: {label: 'Failed', tone: 'bad'},
  error: {label: 'Error', tone: 'bad'},
  interrupted: {label: 'Interrupted', tone: 'bad'},
};
export const needsYou = s => s === 'clarification' || s === 'plan_approval';
export const badge = (label, tone = 'muted') => h('span', {class: `badge ${tone}`}, tone === 'info' && h('i', {class: 'pulse-dot'}), label);
export const statusBadge = s => badge(STATUS[s]?.label || s || 'Unknown', STATUS[s]?.tone || 'muted');
export const confidenceBadge = level => badge(level || 'Unknown', {High: 'ok', Medium: 'info', Low: 'warn'}[level] || 'muted');

// building blocks
export const card = (heading, ...kids) => h('section', {class: 'panel'}, heading && h('h2', {class: 'panel-title'}, heading), kids);
export const head = (heading, sub, ...actions) => h('header', {class: 'page-head'},
  h('div', {}, h('h1', {}, heading), sub && h('p', {class: 'lede'}, sub)), actions.length > 0 && h('div', {class: 'actions'}, actions));
export const btn = (label, props = {}, glyph) => h(props.href ? 'a' : 'button', {class: 'btn ' + (props.variant || ''), ...(props.href ? {} : {type: 'button'}), ...props, variant: null}, glyph && icon(glyph), label);
export const newButton = () => btn('New search', {href: '#/new'}, 'plus');
export const empty = (glyph, heading, text, ...actions) =>
  h('div', {class: 'empty'}, h('div', {class: 'empty-art'}, icon(glyph)), h('h3', {}, heading), text && h('p', {}, text), actions.length > 0 && h('div', {class: 'actions center'}, actions));
export const note = (tone, text, heading) => h('div', {class: `note ${tone}`, role: tone === 'bad' ? 'alert' : 'status'},
  icon({bad: 'alert', warn: 'alert', ok: 'checkCircle', info: 'info'}[tone]), h('div', {}, heading && h('strong', {}, heading), h('p', {}, text)));
export const errorPanel = (message, retry) => h('div', {class: 'panel error-panel', role: 'alert'},
  empty('alert', 'Something went wrong', message, retry && btn('Try again', {onclick: retry}, 'refresh')));

export function skeleton(kind = 'page') {
  const block = (cls = '') => h('div', {class: `skeleton ${cls}`});
  if (kind === 'list') return h('div', {class: 'stack'}, block('line'), block('line'), block('line'));
  return h('div', {class: 'stack', 'aria-busy': 'true', 'aria-label': 'Loading'},
    block('title'), h('div', {class: 'kpi-grid'}, [1, 2, 3, 4].map(() => block('kpi'))), h('div', {class: 'grid two'}, block('panel-sk'), block('panel-sk')));
}

export const stat = (label, value, sub, glyph = 'briefcase') => h('div', {class: 'panel stat'},
  h('div', {class: 'stat-icon'}, icon(glyph)), h('span', {class: 'stat-label'}, label),
  h('strong', {class: 'stat-value'}, value ?? 'No data'), sub ? h('small', {}, sub) : false);

export function toast(text, tone = 'ok') {
  const t = h('div', {class: `toast ${tone}`}, icon({ok: 'checkCircle', bad: 'alert', info: 'info'}[tone] || 'info'), h('span', {}, text),
    h('button', {class: 'toast-x', 'aria-label': 'Dismiss', onclick: () => t.remove()}, icon('x')));
  document.getElementById('toasts').append(t);
  setTimeout(() => t.remove(), tone === 'bad' ? 8000 : 4500);
}

// Run an async action from a form or card: lock its buttons, show failures inline and as a toast.
export async function act(box, fn) {
  const buttons = box.querySelectorAll('button');
  buttons.forEach(b => b.disabled = true);
  box.classList.add('busy');
  box.querySelector(':scope .action-error')?.remove();
  try { await fn(); }
  catch (e) {
    toast(e.message, 'bad');
    box.append(h('div', {class: 'action-error'}, note('bad', e.message, 'That did not work')));
    buttons.forEach(b => b.disabled = false);
  } finally { box.classList.remove('busy'); }
}
