// AI Assistant inbox and the Reports / Market intelligence indexes.
import {h, api, runs, icon, card, head, btn, empty, newButton, num, ago, title, statusBadge, badge, needsYou, skeleton, errorPanel} from './lib.js';
import {thread} from './agent.js';

export async function assistant(id, ctx) {
  const all = await runs();
  if (ctx.stale()) return [];
  if (!all.length) return [head('AI Assistant', 'Your conversations with the market research agent.'),
    h('div', {class: 'panel'}, empty('sparkle', 'No conversations yet', 'Start a search and the assistant will ask for anything it needs, then show its plan for your approval.', newButton()))];

  // Runs that need you come first, then the most recent.
  const ordered = [...all].sort((a, b) => needsYou(b.status) - needsYou(a.status));
  const current = all.find(r => r.id === id) || ordered[0];
  const list = h('nav', {class: 'convos', 'aria-label': 'Conversations'}, ordered.map(r => h('a', {href: `#/assistant/${r.id}`, class: 'convo', 'aria-current': r.id === current.id ? 'true' : null},
    h('div', {class: 'convo-top'}, h('span', {class: 'row-title'}, title(r)), needsYou(r.status) && h('i', {class: 'attn', title: 'Needs you'})),
    h('div', {class: 'convo-sub'}, statusBadge(r.status), h('small', {}, ago(r.updated_at))))));

  const pane = h('div', {class: 'panel chat'}, skeleton('list'));
  (async () => {
    try {
      const run = await api('/' + current.id);
      if (ctx.stale()) return;
      ctx.watch(run.status, run.id);
      if (run.status === 'running') ctx.poll();
      pane.replaceChildren(h('div', {class: 'chat-head'}, h('div', {}, h('h2', {class: 'panel-title flush'}, title(run)), statusBadge(run.status)),
        btn('Open run', {href: `#/run/${run.id}`, variant: 'ghost sm'}, 'external')), thread(run));
    } catch (e) { pane.replaceChildren(errorPanel(e.message, ctx.reload)); }
  })();
  return [head('AI Assistant', 'Answer the agent\'s questions and approve its search plans.'), h('div', {class: 'assistant'}, list, pane)];
}

/** Index of completed searches that links to either the statistics view or the written report. */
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
