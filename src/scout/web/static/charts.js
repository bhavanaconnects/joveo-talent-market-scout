// Chart components. They only draw numbers that the backend computed.
import {h, svg, card, num, day} from './lib.js';

// Categorical order validated for colour-blind separation. Overflow folds into a neutral "Other".
export const CAT = ['#4f46e5', '#ea580c', '#0d9488', '#c026d3', '#2563eb'];
const OTHER = '#94a3b8';
const noData = text => h('p', {class: 'muted'}, text || 'No data for this run.');

/** Horizontal bars for magnitude. `key` is the field drawn (pct or count). */
export function bars(heading, items, key = 'pct', unit = '%', limit = 8) {
  const rows = (items || []).filter(i => i[key] != null).slice(0, limit);
  if (!rows.length) return card(heading, noData());
  const max = Math.max(1, ...rows.map(i => i[key]));
  return card(heading, h('div', {class: 'hbars'}, rows.map(i => h('div', {class: 'hbar', tabindex: 0, title: `${i.name}: ${num(i.count)} postings`},
    h('span', {class: 'hbar-name'}, i.name),
    h('span', {class: 'hbar-track'}, h('i', {style: `width:${Math.max(2, i[key] / max * 100)}%`})),
    h('span', {class: 'hbar-val'}, `${num(i[key])}${unit}`)))));
}

/** Donut with an interactive centre readout and a text legend (identity is never colour-only). */
export function donut(heading, items, centreLabel = 'postings') {
  const all = (items || []).filter(i => i.count > 0);
  if (!all.length) return card(heading, noData());
  const shown = all.slice(0, CAT.length);
  const rest = all.slice(CAT.length);
  const data = rest.length ? [...shown, {name: 'Other', count: rest.reduce((n, i) => n + i.count, 0), pct: rest.reduce((n, i) => n + (i.pct || 0), 0)}] : shown;
  const total = data.reduce((n, i) => n + i.count, 0);
  const color = (i, n) => i.name === 'Other' && n === CAT.length ? OTHER : CAT[n];
  const R = 52, C = 2 * Math.PI * R;
  let at = 0;
  const big = h('strong', {}, num(total)), small = h('small', {}, centreLabel);
  const show = (a, b) => { big.textContent = a; small.textContent = b; };
  const reset = () => show(num(total), centreLabel);
  const arcs = data.map((i, n) => {
    const len = i.count / total * C, gap = data.length > 1 ? 2 : 0;
    const arc = svg('circle', {cx: 70, cy: 70, r: R, fill: 'none', stroke: color(i, n), 'stroke-width': 16,
      'stroke-dasharray': `${Math.max(0, len - gap)} ${C}`, 'stroke-dashoffset': -at, transform: 'rotate(-90 70 70)'});
    at += len;
    return arc;
  });
  const pct = i => `${i.pct ?? Math.round(i.count / total * 100)}%`;
  return card(heading, h('div', {class: 'donut-wrap'},
    h('div', {class: 'donut'}, svg('svg', {viewBox: '0 0 140 140', role: 'img', 'aria-label': `${heading}: ${data.map(i => `${i.name} ${i.count}`).join(', ')}`},
      svg('circle', {cx: 70, cy: 70, r: R, fill: 'none', stroke: 'var(--track)', 'stroke-width': 16}), ...arcs),
      h('div', {class: 'donut-centre'}, big, small)),
    h('ul', {class: 'legend'}, data.map((i, n) => h('li', {tabindex: 0, onmouseenter: () => show(pct(i), i.name), onfocus: () => show(pct(i), i.name), onmouseleave: reset, onblur: reset},
      h('i', {style: `background:${color(i, n)}`}), h('span', {}, i.name), h('b', {}, num(i.count)))))));
}

/** Postings by week posted. Weeks start on Monday; the first and latest weeks may be partial. */
export function weekly(sources) {
  const weeks = {};
  for (const s of sources || []) if (s.posted) {
    const d = new Date(s.posted);
    if (Number.isNaN(+d)) continue;
    d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
    const k = d.toISOString().slice(0, 10);
    weeks[k] = (weeks[k] || 0) + 1;
  }
  const keys = Object.keys(weeks).sort();
  if (!keys.length) return [];
  const out = [];
  for (let t = Date.parse(keys[0]); t <= Date.parse(keys.at(-1)); t += 6048e5)
    out.push({date: day(t), count: weeks[new Date(t).toISOString().slice(0, 10)] || 0});
  return out;
}
export function trend(sources) {
  const data = weekly(sources);
  if (!data.length) return card('Weekly posting trend', noData('No dated postings in this run.'));
  const max = Math.max(...data.map(d => d.count), 1);
  return card('Weekly posting trend', h('div', {class: 'cols', role: 'list'}, data.map(d => h('div', {class: 'col', role: 'listitem', tabindex: 0, 'data-tip': `Week of ${d.date}: ${num(d.count)} postings`},
    h('small', {class: 'col-n'}, d.count), h('i', {style: `height:${Math.max(3, d.count / max * 100)}%`}), h('small', {class: 'col-d'}, d.date)))),
    h('p', {class: 'footnote'}, 'Relevant postings by week posted (weeks start Monday). The first and latest weeks may be partial.'));
}

/** Stacked-free "funnel": three counts as single-hue bars. */
export function funnel(run) {
  const n = run.brief?.run_notes;
  if (!n || n.postings_fetched == null) return false;
  return bars('From search to analysis', [
    ['Fetched', n.postings_fetched],
    ['After removing duplicates', n.postings_fetched - (n.duplicates_removed || 0)],
    ['Relevant and analyzed', n.postings_analysed],
  ].map(([name, count]) => ({name, count})), 'count', '');
}
