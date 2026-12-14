// Entry point: hash router, mobile drawer, polling and success notifications.
import {h, runs, icon, toast, skeleton, errorPanel, needsYou, title, KEEP} from './lib.js';
import {dashboard} from './dashboard.js';
import {searchForm} from './search.js';
import {assistant, index} from './pages.js';
import {runPage} from './run.js';

const view = document.getElementById('view');
let turn = 0, timer, lastStatus = {}, lastHash = null, ticks = 0, polling = false, badgeAt = 0;

// Per-navigation context handed to pages: stale-guard, polling and status-change watching.
function context(mine, reload, fresh) {
  return {
    stale: () => mine !== turn,
    reload, view, fresh, // fresh: this is a refresh of the page already on screen, not a navigation
    poll: () => {
      // Every 2 s at first, easing to every 5 s on long runs; a hidden tab only checks every 10 s.
      polling = true; clearTimeout(timer);
      timer = setTimeout(reload, document.hidden ? 10000 : Math.min(2000 + ticks++ * 150, 5000));
    },
    watch: (status, id) => {
      const before = lastStatus[id];
      lastStatus[id] = status;
      if (before === 'running' && status === 'completed') toast('Your report is ready.');
      else if (before === 'running' && needsYou(status)) toast('The assistant needs your input.', 'info');
      else if (before === 'running' && ['error', 'failed'].includes(status)) toast('The run stopped. Open it to resume.', 'bad');
    },
  };
}

const NAV = [['', 'Dashboard', 'grid'], ['new', 'New Search', 'plus'], ['assistant', 'AI Assistant', 'sparkle'], ['intelligence', 'Market Intelligence', 'chart'], ['reports', 'Reports', 'file']];
const PARENT = {run: 'intelligence', report: 'reports'};

function buildNav() {
  document.getElementById('nav').replaceChildren(...NAV.map(([key, label, glyph]) => h('a', {href: '#/' + key, 'data-key': key},
    icon(glyph), h('span', {}, label), key === 'assistant' && h('b', {class: 'nav-badge', id: 'nav-badge', hidden: true}))));
}
async function updateBadge() {
  badgeAt = Date.now();
  try {
    const n = (await runs()).filter(r => needsYou(r.status)).length, el = document.getElementById('nav-badge');
    if (el) { el.hidden = !n; el.textContent = n; el.setAttribute('aria-label', `${n} waiting for you`); }
  } catch { /* the page itself reports connection problems */ }
}

function setDrawer(open) {
  document.body.classList.toggle('drawer-open', open);
  document.getElementById('menu-btn').setAttribute('aria-expanded', String(open));
}

async function route() {
  clearTimeout(timer); polling = false;
  const fresh = location.hash === lastHash;
  if (!fresh) ticks = 0;
  const mine = ++turn, [page = '', id] = location.hash.slice(2).split('/');
  const key = PARENT[page] || page;
  document.querySelectorAll('#nav a').forEach(a => a.toggleAttribute('aria-current', a.dataset.key === key));
  setDrawer(false);
  const ctx = context(mine, route, fresh);
  let out;
  try {
    if (page === 'assistant') out = await assistant(id, ctx);
    else if (id && (page === 'run' || page === 'report')) out = await runPage(id, page, ctx);
    else if (page === 'new') out = searchForm();
    else if (page === 'reports' || page === 'intelligence') out = await index(page);
    else out = await dashboard();
    if (mine === turn && out !== KEEP) {
      view.replaceChildren(...[out].flat(3).filter(Boolean));
      if (location.hash !== lastHash) { view.classList.remove('enter'); void view.offsetWidth; view.classList.add('enter'); } // not on poll refreshes
    }
    if (mine === turn) lastHash = location.hash;
  } catch (e) {
    if (mine === turn) view.replaceChildren(errorPanel(e.message, () => { runs(true); route(); }));
  }
  // The sidebar badge needs the run list; refresh it on real changes, not on every poll tick.
  if (out !== KEEP || Date.now() - badgeAt > 15000) updateBadge();
}

// Coming back to a tab that was paused: refresh straight away instead of waiting out the slow timer.
document.addEventListener('visibilitychange', () => { if (!document.hidden && polling) route(); });
addEventListener('hashchange', () => { view.replaceChildren(skeleton()); window.scrollTo(0, 0); route(); });
addEventListener('scout:refresh', () => { runs(true); route(); });
addEventListener('keydown', e => {
  if (e.key === 'Escape') setDrawer(false);
  const box = document.getElementById('search');
  if (box && (e.ctrlKey || e.metaKey) && e.key === 'k') { e.preventDefault(); box.focus(); }
});
document.getElementById('menu-btn').addEventListener('click', () => setDrawer(!document.body.classList.contains('drawer-open')));
document.getElementById('scrim').addEventListener('click', () => setDrawer(false));

/** Load the bundled official Joveo logo locally; keep the text mark if the asset cannot load. */
async function useOfficialLogo() {
  for (const file of ['joveo-logo.png']) {
    try {
      const res = await fetch(file, {method: 'HEAD'});
      if (!res.ok || !(res.headers.get('content-type') || '').startsWith('image/')) continue;
      document.querySelectorAll('.logo-mark').forEach(mark => mark.replaceWith(h('img', {class: 'logo-img', src: file, alt: 'Joveo'})));
      document.body.classList.add('has-logo');
      return;
    } catch { /* offline or blocked: keep the text mark */ }
  }
}

buildNav();
useOfficialLogo();
view.replaceChildren(skeleton());
route();
