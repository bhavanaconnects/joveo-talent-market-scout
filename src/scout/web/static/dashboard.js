// Dashboard: portfolio KPIs from real runs, what needs attention, and a market snapshot of one completed run.
import {h, api, runs, clearFailedRuns, toast, icon, card, head, btn, empty, errorPanel, newButton, stat, num, ago, title, statusBadge, badge, needsYou, skeleton} from './lib.js';
import {bars, donut} from './charts.js';
import {intelligence} from './run.js';

const target = r => needsYou(r.status) ? `#/assistant/${r.id}` : r.status === 'completed' ? `#/run/${r.id}` : `#/run/${r.id}`;

/** Searchable table of recent runs. */
export function runsTable(all, {limit = 8} = {}) {
  const body = h('tbody', {}), wrap = h('div', {class: 'table-wrap'});
  const draw = q => {
    const rows = all.filter(r => title(r).toLowerCase().includes(q.toLowerCase())).slice(0, limit);
    if (!rows.length) { wrap.replaceChildren(empty('search', 'No matching searches', 'Try a different role or city.')); return; }
    body.replaceChildren(...rows.map(r => h('tr', {},
      h('td', {}, h('a', {class: 'row-title', href: target(r)}, title(r))),
      h('td', {}, statusBadge(r.status)),
      h('td', {class: 'num'}, r.postings == null ? '—' : num(r.postings)),
      h('td', {}, r.outlook ? badge(r.outlook, 'info') : h('span', {class: 'muted'}, '—')),
      h('td', {class: 'muted'}, ago(r.updated_at) || '—'),
      h('td', {class: 'end'}, r.status === 'completed' ? btn('Report', {href: `#/report/${r.id}`, variant: 'ghost sm'}) : needsYou(r.status) ? btn('Respond', {href: `#/assistant/${r.id}`, variant: 'sm'}) : null))));
    wrap.replaceChildren(h('table', {}, h('thead', {}, h('tr', {}, ['Search', 'Status', 'Postings', 'Outlook', 'Updated', ''].map((t, i) => h('th', {class: i === 2 ? 'num' : ''}, t)))), body));
  };
  const input = h('input', {id: 'search', type: 'search', placeholder: 'Filter by role or city (Ctrl+K)', 'aria-label': 'Filter searches', oninput: e => draw(e.target.value)});
  draw('');
  return [h('div', {class: 'search-box'}, icon('search'), input), wrap];
}

export async function dashboard() {
  const all = await runs();
  if (!all.length) return [head('Dashboard', 'Hiring demand, skills and pay signals from your real job-posting searches.', newButton()),
    h('div', {class: 'panel'}, empty('chart', 'No searches yet', 'Start your first market search. Results, charts and reports will appear here once the analysis finishes.', newButton()))];

  const done = all.filter(r => r.status === 'completed');
  const waiting = all.filter(r => needsYou(r.status));
  const active = all.filter(r => r.status === 'running');
  const analysed = done.reduce((n, r) => n + (r.postings || 0), 0);

  // Outlook mix across completed searches, counted from the real run list.
  const outlookCounts = {};
  done.forEach(r => { if (r.outlook) outlookCounts[r.outlook] = (outlookCounts[r.outlook] || 0) + 1; });
  const outlookItems = Object.entries(outlookCounts).map(([name, count]) => ({name, count, pct: Math.round(count / Object.values(outlookCounts).reduce((a, b) => a + b, 0) * 100)}));
  const perSearch = done.filter(r => r.postings != null).sort((a, b) => b.postings - a.postings).map(r => ({name: title(r), count: r.postings, pct: r.postings}));

  const attention = card('Needs your attention', waiting.length ? h('div', {class: 'list'}, waiting.map(r => h('a', {class: 'row link', href: `#/assistant/${r.id}`},
    h('div', {}, h('div', {class: 'row-title'}, title(r)), h('small', {}, ago(r.updated_at))), statusBadge(r.status), icon('arrow'))))
    : h('div', {class: 'calm'}, icon('checkCircle'), h('div', {}, h('strong', {}, 'You are all caught up'), h('p', {class: 'muted'}, active.length ? `${active.length} search${active.length > 1 ? 'es are' : ' is'} running in the background.` : 'No search is waiting for an answer.'))));

  const snapshot = h('div', {class: 'stack'}), picker = done.length ? h('select', {id: 'snapshot-run', 'aria-label': 'Choose a completed search', onchange: e => show(e.target.value)},
    done.map(r => h('option', {value: r.id}, title(r)))) : null;
  const show = async id => {
    snapshot.replaceChildren(skeleton('list'));
    try { const run = await api('/' + id); snapshot.replaceChildren(...(run.stats ? intelligence(run) : [empty('chart', 'No statistics for this run', 'This run finished without market statistics.')]).flat(3)); }
    catch (e) { snapshot.replaceChildren(errorPanel(e.message, () => show(id))); }
  };
  if (done.length) show(done[0].id);

  const failed = all.filter(r => ['failed', 'error', 'interrupted'].includes(r.status));
  const clearButton = failed.length > 0 && btn(`Clear ${failed.length} failed run${failed.length > 1 ? 's' : ''}`, {variant: 'ghost', onclick: async () => {
    if (!confirm(`Delete ${failed.length} failed or interrupted run${failed.length > 1 ? 's' : ''}? Completed reports and runs waiting for you are kept.`)) return;
    try { toast(`Removed ${await clearFailedRuns()} failed run(s).`); } catch (e) { toast(e.message, 'bad'); }
    dispatchEvent(new Event('scout:refresh'));
  }}, 'x');

  return [head('Dashboard', 'Hiring demand, skills and pay signals from your real job-posting searches.', newButton(), clearButton),
    h('div', {class: 'kpi-grid'}, stat('Total searches', num(all.length), active.length ? `${active.length} running now` : 'All finished or paused', 'search'),
      stat('Completed reports', num(done.length), done.length ? 'Ready to read' : 'None finished yet', 'file'),
      stat('Postings analyzed', num(analysed), 'Across completed searches', 'briefcase'),
      stat('Waiting for you', num(waiting.length), waiting.length ? 'Answer to continue' : 'Nothing pending', 'clock')),
    h('div', {class: 'grid wide'}, attention, outlookItems.length ? donut('Hiring outlook across searches', outlookItems, 'searches') : card('Hiring outlook across searches', h('p', {class: 'muted'}, 'Outlooks appear once a search completes.'))),
    perSearch.length > 1 && bars('Postings analyzed per search', perSearch, 'count', '', 6),
    h('section', {class: 'section'}, h('div', {class: 'section-head'}, h('h2', {}, 'Market snapshot'), picker), snapshot),
    card('Recent searches', ...runsTable(all))];
}
