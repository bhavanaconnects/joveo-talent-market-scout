// Run detail (market intelligence) and the written report.
import {h, api, icon, card, head, btn, note, empty, newButton, stat, num, day, money, title, statusBadge, confidenceBadge, badge, MIN_SALARIES, KEEP} from './lib.js';
import {bars, donut, trend, funnel} from './charts.js';
import {progressPanel, updateProgress, clarification, approval, retryPanel} from './agent.js';

const grid = (cls, ...kids) => h('div', {class: `grid ${cls}`}, kids);
const salaryThin = run => (run.stats?.salary?.disclosed_count || 0) < MIN_SALARIES;

export function salaryCard(pay = {}) {
  const n = pay.disclosed_count || 0, ok = n >= MIN_SALARIES && pay.p25 != null && pay.currency;
  const count = h('p', {class: 'muted'}, `${num(n)} of ${num(pay.total_postings ?? 0)} postings disclose a salary (${pay.disclosure_pct ?? 0}%).`);
  if (!ok) return card('Salary intelligence', h('div', {class: 'insufficient'}, icon('alert'), h('strong', {}, 'Insufficient data')), count,
    h('p', {class: 'muted'}, `A benchmark is shown only with at least ${MIN_SALARIES} disclosed salaries.`),
    h('div', {class: 'meter', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': MIN_SALARIES, 'aria-valuenow': Math.min(n, MIN_SALARIES), 'aria-label': 'Disclosed salaries'},
      h('i', {style: `width:${Math.min(100, n / MIN_SALARIES * 100)}%`})));
  return card('Salary intelligence', h('div', {class: 'trio'}, [['P25', pay.p25], ['Median', pay.median], ['P75', pay.p75]].map(([k, v]) =>
    h('div', {}, h('small', {}, k + ' per year'), h('strong', {}, v == null ? '—' : money(v, pay.currency))))), count);
}

function activity(run) {
  const r = run.stats?.overview?.recent || {};
  const latest = (run.brief?.sources || []).filter(p => p.posted).sort((a, b) => Date.parse(b.posted) - Date.parse(a.posted)).slice(0, 5);
  return card('Recent hiring activity', h('div', {class: 'trio'}, [['Last 7 days', r.last_7_days], ['Last 14 days', r.last_14_days], ['Last 30 days', r.last_30_days]]
    .map(([k, v]) => h('div', {}, h('small', {}, k), h('strong', {}, v == null ? '—' : num(v))))),
    latest.length > 0 && h('div', {class: 'list'}, latest.map(p => h('div', {class: 'row'},
      h('div', {}, h('div', {class: 'row-title'}, p.title), h('small', {}, p.company || 'Employer not named')), h('small', {}, day(p.posted))))));
}

/** The statistics view. Used on the dashboard (selected run) and on the run page. */
export function intelligence(run) {
  const s = run.stats, pay = s.salary || {}, o = s.overview || {}, recent = o.recent || {}, fetched = run.brief?.run_notes?.postings_fetched;
  const outlook = s.outlook || {}, conf = s.confidence?.overall || {};
  return [h('div', {class: 'kpi-grid'},
    stat('Relevant postings', num(o.total_relevant), fetched != null && `from ${num(fetched)} fetched`, 'briefcase'),
    stat('Hiring outlook', outlook.label, outlook.insufficient_evidence ? 'Insufficient evidence' : outlook.max_score != null && `Difficulty score ${outlook.score} of ${outlook.max_score}`, 'gauge'),
    stat('Posted in last 7 days', num(recent.last_7_days), recent.share_last_7_days_pct != null && `${recent.share_last_7_days_pct}% of dated postings`, 'clock'),
    stat('Overall confidence', conf.level, conf.reasons?.[0], 'shield'),
    stat('Salary disclosure', pay.disclosure_pct == null ? null : pay.disclosure_pct + '%', `${pay.disclosed_count ?? 0} postings with pay`, 'wallet')),
  grid('wide', trend(run.brief?.sources), salaryCard(pay)),
  grid('two', donut('Work mode', o.work_mode_mix), donut('Seniority', o.seniority_mix)),
  grid('two', bars('Top technical skills', s.skills?.technical), bars('Professional skills', s.skills?.professional)),
  grid('three', bars('Top employers', s.employers?.top, 'count', ''), activity(run), funnel(run)),
  outlook.rationale?.length > 0 && card('Why this outlook', h('ul', {class: 'bullets'}, outlook.rationale.map(t => h('li', {}, t)))),
  s.limitations?.length > 0 && h('details', {class: 'panel details'}, h('summary', {}, 'Limitations of this data'), s.limitations.map(t => h('p', {class: 'muted'}, t)))];
}

const TOPICS = {demand: 'Demand', recency: 'Recency', compensation: 'Compensation', salary_transparency: 'Pay transparency', skills: 'Skills', employers: 'Employers', seniority: 'Seniority', work_mode: 'Work mode', outlook: 'Outlook'};

export function report(run) {
  const b = run.brief;
  if (!b) return empty('file', 'No report for this run', 'This run finished without producing a brief.', newButton());
  const thin = salaryThin(run), pay = run.stats?.salary || {};
  const band = b.recommendations?.salary_band;
  const insights = (b.insights || []).filter(i => !(thin && i.topic === 'compensation'));
  const rec = b.recommendations || {}, qa = b.run_notes?.questions_and_answers || [], assumptions = b.run_notes?.assumptions || [];
  return [
    card('Summary', h('p', {class: 'summary'}, b.summary || 'No summary was written.'),
      h('div', {class: 'meta'}, b.hiring_outlook?.label && h('span', {}, 'Outlook ', badge(b.hiring_outlook.label, 'info')),
        b.overall_confidence && h('span', {}, 'Confidence ', confidenceBadge(b.overall_confidence)),
        b.window_days > 0 && h('span', {class: 'muted'}, `Last ${b.window_days} days`))),
    thin && note('warn', `Only ${pay.disclosed_count || 0} postings disclose a salary. Do not treat any salary figure in this report or its downloads as a benchmark.`, 'Salary data is insufficient'),
    card('Key insights', insights.length ? h('div', {class: 'list'}, insights.map(i => h('div', {class: 'row top'},
      h('div', {}, h('div', {class: 'row-title'}, i.finding), i.implication && h('p', {class: 'muted'}, i.implication),
        h('small', {}, [TOPICS[i.topic], i.postings_behind != null && `${num(i.postings_behind)} postings`].filter(Boolean).join(' · '))),
      confidenceBadge(i.confidence)))) : h('p', {class: 'muted'}, 'No insights were generated for this run.')),
    card('Recommendation', h('p', {class: 'summary'}, [rec.suggested_title, rec.rationale].filter(Boolean).join('. ') || 'No recommendation was produced.'),
      rec.lead_skills?.length > 0 && h('div', {class: 'chips'}, rec.lead_skills.map(s => h('span', {class: 'chip'}, s))),
      !thin && band?.median != null && band.currency && h('div', {class: 'trio'}, [['Low (P25)', band.low], ['Median', band.median], ['High (P75)', band.high]].map(([k, v]) =>
        h('div', {}, h('small', {}, k), h('strong', {}, v == null ? '—' : money(v, band.currency)))))),
    (qa.length > 0 || assumptions.length > 0) && h('details', {class: 'panel details'}, h('summary', {}, 'How this brief was made'),
      qa.map(x => h('p', {}, h('strong', {}, x.question), h('br'), x.answer)), assumptions.map(a => h('p', {class: 'muted'}, a))),
    b.limitations?.length > 0 && h('details', {class: 'panel details'}, h('summary', {}, 'Limitations'), b.limitations.map(t => h('p', {class: 'muted'}, t))),
    card(`Source postings${(b.sources || []).length > 25 ? ' (first 25)' : ''}`, (b.sources || []).length ? h('div', {class: 'table-wrap'}, h('table', {},
      h('thead', {}, h('tr', {}, ['Title', 'Employer', 'Posted', ''].map(t => h('th', {}, t)))),
      h('tbody', {}, b.sources.slice(0, 25).map(p => h('tr', {},
        h('td', {}, p.title), h('td', {}, p.company || 'Employer not named'), h('td', {}, day(p.posted) || '—'),
        h('td', {class: 'end'}, /^https?:/.test(p.url || '') ? h('a', {href: p.url, target: '_blank', rel: 'noopener noreferrer', 'aria-label': `Open posting: ${p.title}`}, icon('external')) : null)))))) : h('p', {class: 'muted'}, 'No source postings were recorded.')),
  ];
}

const downloads = id => [btn('Markdown', {href: `/api/runs/${id}/report.md`, variant: 'ghost'}, 'download'), btn('JSON', {href: `/api/runs/${id}/report.json`, variant: 'ghost'}, 'download')];

/** One page for a run: progress, questions, plan approval, statistics or report. */
export async function runPage(id, mode, ctx) {
  const run = await api('/' + id);
  if (ctx.stale()) return [];
  const crumb = h('a', {class: 'crumb', href: mode === 'report' ? '#/reports' : '#/intelligence'}, icon('arrow', 'flip'), mode === 'report' ? 'Reports' : 'Market intelligence');
  const heading = (...actions) => [crumb, head(title(run), h('span', {class: 'inline-badge'}, statusBadge(run.status), run.brief?.generated_at && h('small', {}, 'Generated ' + day(run.brief.generated_at))), ...actions)];
  ctx.watch(run.status, id);
  if (run.status === 'running') {
    ctx.poll();
    const live = ctx.fresh && ctx.view.querySelector(`[data-live="${id}"]`);
    if (live) { updateProgress(live, run); return KEEP; } // same run, same page: patch in place
    return [...heading(), progressPanel(run)];
  }
  if (run.status === 'clarification') return [...heading(), clarification(run)];
  if (run.status === 'plan_approval') return [...heading(), approval(run)];
  if (run.status === 'error' || run.status === 'interrupted') return [...heading(), retryPanel(run)];
  if (mode === 'report') return [...heading(...(run.brief ? downloads(id) : [])), ...report(run)].flat();
  if (run.stats) return [...heading(btn('View report', {href: '#/report/' + id}, 'file')), ...intelligence(run)].flat();
  return [...heading(), card('Run notes', (run.notes || []).length ? h('ul', {class: 'bullets'}, run.notes.map(n => h('li', {}, n))) : h('p', {class: 'muted'}, 'No notes were recorded.')),
    h('div', {class: 'actions'}, newButton())];
}
