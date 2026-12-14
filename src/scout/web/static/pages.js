// Reports and Market intelligence indexes.
import {h, api, runs, head, btn, empty, newButton, num, ago, title, badge} from './lib.js';

export async function index(kind) {
  const done = (await runs()).filter(r => r.status === 'completed');
  const reports = kind === 'reports';
  const heading = head(reports ? 'Reports' : 'Market intelligence', reports ? 'Written briefs you can read and download.' : 'Charts and statistics for each completed search.', newButton());
  if (!done.length) return [heading, h('div', {class: 'panel'}, empty(reports ? 'file' : 'chart', reports ? 'No reports yet' : 'No market data yet',
    'A search appears here once its analysis has finished.', newButton()))];
  return [heading, h('div', {class: 'panel flush'}, h('div', {class: 'table-wrap'}, h('table', {},
    h('thead', {}, h('tr', {}, ['Search', 'Postings', 'Outlook', 'Updated', ''].map((t, i) => h('th', {class: i === 1 ? 'num' : ''}, t)))),
    h('tbody', {}, done.map(r => h('tr', {},
      h('td', {}, h('a', {class: 'row-title', href: `#/${reports ? 'report' : 'run'}/${r.id}`}, title(r))),
      h('td', {class: 'num'}, r.postings == null ? '—' : num(r.postings)),
      h('td', {}, r.outlook ? badge(r.outlook, 'info') : h('span', {class: 'muted'}, '—')),
      h('td', {class: 'muted'}, ago(r.updated_at) || '—'),
      h('td', {class: 'end'}, reports ? [btn('Markdown', {href: `/api/runs/${r.id}/report.md`, variant: 'ghost sm'}, 'download'), btn('JSON', {href: `/api/runs/${r.id}/report.json`, variant: 'ghost sm'}, 'download')]
        : btn('Open', {href: `#/run/${r.id}`, variant: 'ghost sm'}))))))))];
}
