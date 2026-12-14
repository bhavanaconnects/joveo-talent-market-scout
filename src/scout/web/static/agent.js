// Everything where the agent talks to the person: progress, clarification, plan approval, conversation thread.
import {h, api, icon, card, btn, note, toast, act, title, statusBadge, badge} from './lib.js';

export const refresh = () => dispatchEvent(new Event('scout:refresh'));

export const STAGES = [
  ['Understand', 'Reading your request', 'intake assess_request ask_user merge_answers'],
  ['Plan', 'Drafting the search plan', 'plan_search approve_plan'],
  ['Collect', 'Fetching job postings', 'fetch_postings filter_postings broaden_search fetch_complete'],
  ['Analyze', 'Analyzing the market', 'analyze_batch analyze_market'],
  ['Report', 'Writing the brief', 'write_brief'],
];
export const stageIndex = step => Math.max(0, STAGES.findIndex(s => s[2].split(' ').includes(step)));

export function stepper(run) {
  const at = stageIndex(run.step);
  return h('ol', {class: 'stepper', 'aria-label': 'Progress'}, STAGES.map(([name], i) =>
    h('li', {class: i < at ? 'done' : i === at ? 'now' : '', 'aria-current': i === at ? 'step' : null},
      h('span', {class: 'dot'}, i < at ? icon('check') : i + 1), h('span', {}, name))));
}

const progressSig = run => `${stageIndex(run.step)}|${(run.notes || []).length}`;

export function progressPanel(run) {
  const at = stageIndex(run.step);
  const panel = card('', h('div', {class: 'progress-head'}, h('div', {class: 'spinner', 'aria-hidden': 'true'}),
    h('div', {}, h('h2', {class: 'panel-title flush'}, STAGES[at][1] + '…'), h('p', {class: 'muted'}, 'This page updates on its own. You can leave and come back; the run keeps going.'))),
    stepper(run), activityLog(run));
  Object.assign(panel.dataset, {live: run.id, stage: String(at), sig: progressSig(run)});
  return panel;
}

/**
 * Bring an already-visible progress panel up to date WITHOUT rebuilding it. Rebuilding on every poll
 * restarted the spinner animation and collapsed the activity log the person had open.
 * Returns true if anything changed.
 */
export function updateProgress(panel, run) {
  const sig = progressSig(run);
  if (panel.dataset.sig === sig) return false; // nothing new: touch nothing
  const at = stageIndex(run.step);
  if (panel.dataset.stage !== String(at)) {
    panel.querySelector('.panel-title').textContent = STAGES[at][1] + '…';
    panel.querySelector('.stepper').replaceWith(stepper(run));
    panel.dataset.stage = String(at);
  }
  const fresh = activityLog(run), old = panel.querySelector('.log');
  if (fresh) {
    if (old) { fresh.open = old.open; old.replaceWith(fresh); } // keep it open or closed as the person left it
    else panel.append(fresh);
  }
  panel.dataset.sig = sig;
  return true;
}

export function activityLog(run) {
  const notes = run.notes || [];
  if (!notes.length) return false;
  return h('details', {class: 'log', open: run.status === 'running'}, h('summary', {}, `Activity log (${notes.length})`),
    h('ul', {}, notes.map(n => h('li', {}, n))));
}

async function send(box, run, path, body, success) {
  await act(box, async () => { await api(`/${run.id}/${path}`, body); toast(success); refresh(); });
}

/** Questions the agent needs answered before it searches. */
export function clarification(run, {embedded = false} = {}) {
  const {round, questions = []} = run.pause;
  const inputs = questions.map((q, i) => h('textarea', {rows: 2, id: `q${round}-${i}`, placeholder: 'Type your answer. Leave blank to let the agent decide.'}));
  const box = h('div', {class: embedded ? 'composer' : 'panel composer'},
    !embedded && h('h2', {class: 'panel-title'}, `Clarification round ${round}`),
    questions.map((q, i) => h('div', {class: 'field'}, h('label', {for: `q${round}-${i}`}, q), inputs[i])),
    h('div', {class: 'actions'}, btn('Send answers', {onclick: () => send(box, run, 'clarify', {round, answers: inputs.map(i => i.value)}, 'Answers sent. The agent is continuing.')}, 'arrow')));
  return box;
}

const PLAN_FIELDS = [
  ['title_variants', 'Job titles', 'Comma separated. Each title is searched.', {}],
  ['location', 'Location', 'City or region to search.', {}],
  ['country', 'Country code', 'Two letters, for example in or us.', {maxlength: 2}],
  ['max_days_old', 'Posting age (days)', 'Ignore postings older than this.', {type: 'number', min: 1, max: 365}],
  ['target_postings', 'Target postings', 'Stop collecting around this many.', {type: 'number', min: 10, max: 1000}],
  ['max_pages_per_title', 'Pages per title', 'More pages means a longer run.', {type: 'number', min: 1, max: 20}],
  ['broader_location', 'Fallback location', 'Used if the first search finds too little.', {}],
];

/** Review (and optionally edit) the search plan, then approve or reject it. */
export function approval(run, {embedded = false} = {}) {
  const plan = run.pause.plan || {}, attempt = run.pause.attempt, inputs = {};
  const initial = k => [plan[k]].flat().filter(v => v != null).join(', ');
  const changes = () => Object.fromEntries(Object.entries(inputs)
    .filter(([k, i]) => i.value !== initial(k) && !(plan[k] == null && !i.value)).map(([k, i]) => [k, i.value || null]));
  const dirty = h('span', {class: 'dirty', hidden: true}, 'Edited');
  const update = () => { const n = Object.keys(changes()).length; dirty.hidden = !n; dirty.textContent = `${n} edited`; };
  const chips = h('div', {class: 'chips'});
  const drawChips = () => chips.replaceChildren(...inputs.title_variants.value.split(',').map(s => s.trim()).filter(Boolean).map(s => h('span', {class: 'chip'}, s)));

  const fields = PLAN_FIELDS.map(([k, label, hint, attrs]) => {
    const id = `plan-${k}`;
    inputs[k] = h('input', {id, value: initial(k), oninput: () => { update(); if (k === 'title_variants') drawChips(); }, ...attrs});
    return h('div', {class: 'field' + (k === 'title_variants' ? ' span' : '')}, h('label', {for: id}, label), inputs[k], h('small', {}, hint));
  });
  drawChips();

  const box = h('div', {class: embedded ? 'composer' : 'panel composer'},
    !embedded && h('h2', {class: 'panel-title'}, 'Review the search plan'),
    h('p', {class: 'muted'}, 'Nothing is fetched until you approve. Change any field below and approve to use your version.'),
    run.pause.error && note('warn', run.pause.error, 'The last reply was not accepted'),
    h('div', {class: 'form-grid'}, fields), chips,
    h('div', {class: 'actions between'}, h('div', {class: 'actions'},
      btn('Approve and search', {onclick: () => { const edit = changes(); send(box, run, 'plan', Object.keys(edit).length ? {attempt, action: 'edit', plan: edit} : {attempt, action: 'approve'}, 'Plan approved. Searching now.'); }}, 'check'),
      btn('Reject plan', {variant: 'ghost', onclick: () => send(box, run, 'plan', {attempt, action: 'reject'}, 'Plan rejected. No postings were fetched.')})), dirty));
  return box;
}

export const retryPanel = run => {
  const box = h('div', {class: 'panel'});
  box.append(note('bad', run.error || 'This run stopped before it finished.', 'Run stopped'),
    h('div', {class: 'actions'}, btn('Resume run', {onclick: () => send(box, run, 'retry', {}, 'Run resumed.')}, 'refresh')));
  return box;
};

// conversation thread (AI Assistant)
const msg = (who, ...kids) => h('div', {class: `msg ${who}`},
  h('div', {class: 'avatar', 'aria-hidden': 'true'}, icon(who === 'agent' ? 'sparkle' : 'user')),
  h('div', {class: 'bubble'}, kids));

export function thread(run) {
  const r = run.request || {}, out = [];
  const facts = [r.experience_level, r.work_mode, r.currency].filter(Boolean);
  out.push(msg('user', h('p', {}, `Find the talent market for ${r.role || 'a role'}${r.location ? ' in ' + r.location : ''}.`),
    facts.length > 0 && h('div', {class: 'chips'}, facts.map(f => h('span', {class: 'chip'}, f)))));
  const qa = run.clarifications?.length ? run.clarifications : (run.brief?.run_notes?.questions_and_answers || []);
  for (const {question, answer} of qa) {
    out.push(msg('agent', h('p', {}, question)));
    out.push(msg('user', h('p', {}, answer || 'No answer given.')));
  }
  const s = run.status;
  if (s === 'clarification') out.push(msg('agent', h('p', {}, 'I need a little more detail before I search.'), clarification(run, {embedded: true})));
  else if (s === 'plan_approval') out.push(msg('agent', h('p', {}, 'Here is the search I plan to run.'), approval(run, {embedded: true})));
  else if (s === 'running') out.push(msg('agent', h('p', {}, STAGES[stageIndex(run.step)][1] + '…'), stepper(run)));
  else if (s === 'completed') out.push(msg('agent', h('p', {}, run.brief?.summary || 'The analysis is complete.'),
    h('div', {class: 'actions'}, btn('Open report', {href: `#/report/${run.id}`}, 'file'), btn('See market data', {href: `#/run/${run.id}`, variant: 'ghost'}, 'chart'))));
  else if (s === 'error' || s === 'interrupted') out.push(msg('agent', note('bad', run.error || 'This run stopped before it finished.', 'Run stopped'), retryPanelActions(run)));
  else out.push(msg('agent', h('p', {}, s === 'rejected' ? 'You rejected the plan, so nothing was searched.' : 'This run did not produce a report.'),
    h('div', {class: 'actions'}, btn('Start a new search', {href: '#/new'}, 'plus'))));
  return h('div', {class: 'thread'}, out, activityLog(run));
}
const retryPanelActions = run => {
  const box = h('div', {class: 'actions'});
  box.append(btn('Resume run', {onclick: () => send(box, run, 'retry', {}, 'Run resumed.')}, 'refresh'));
  return box;
};

export const runHeading = run => [h('h1', {}, title(run)), statusBadge(run.status)];
export { badge };
