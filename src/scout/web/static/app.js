// Entry point: hash router, mobile drawer, polling and success notifications.
import {h, runs, icon, toast, skeleton, errorPanel, needsYou} from './lib.js';
import {dashboard} from './dashboard.js';
import {searchForm} from './search.js';
import {index} from './pages.js';
import {runPage} from './run.js';

const view = document.getElementById('view');
let turn = 0, timer, lastStatus = {}, lastHash = null, quiet = false;

// Per-navigation context handed to pages: stale-guard, polling and status-change watching.
function context(mine, reload) {
  return {
    stale: () => mine !== turn,
    reload,
    poll: () => { clearTimeout(timer); timer = setTimeout(() => { quiet = true; reload(); }, 2500); },
    watch: (status, id) => {
      const before = lastStatus[id];
      lastStatus[id] = status;
      if (before === 'running' && status === 'completed') toast('Your report is ready.');
      else if (before === 'running' && needsYou(status)) toast('The agent needs your input.', 'info');
      else if (before === 'running' && ['error', 'failed'].includes(status)) toast('The run stopped. Open it to resume.', 'bad');
    },
  };
}

const NAV = [['', 'Dashboard', 'grid'], ['new', 'New Search', 'plus'], ['intelligence', 'Market Intelligence', 'chart'], ['reports', 'Reports', 'file']];
const PARENT = {run: 'intelligence', report: 'reports'};

function buildNav() {
  document.getElementById('nav').replaceChildren(...NAV.map(([key, label, glyph]) => h('a', {href: '#/' + key, 'data-key': key},
    icon(glyph), h('span', {}, label), key === '' && h('b', {class: 'nav-badge', id: 'nav-badge', hidden: true}))));
}
async function updateBadge() {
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
  clearTimeout(timer);
  const mine = ++turn, [page = '', id] = location.hash.slice(2).split('/');
  const key = PARENT[page] || page;
  document.querySelectorAll('#nav a').forEach(a => a.toggleAttribute('aria-current', a.dataset.key === key));
  setDrawer(false);
  const ctx = context(mine, route);
  const silent = quiet; // true when this render came from the polling timer
  quiet = false;
  try {
    let out;
    if (id && (page === 'run' || page === 'report')) out = await runPage(id, page, ctx);
    else if (page === 'new') out = searchForm();
    else if (page === 'reports' || page === 'intelligence') out = await index(page);
    else out = await dashboard();
    if (mine === turn) {
      const nodes = [out].flat(3).filter(Boolean);
      const probe = document.createElement('div');
      probe.append(...nodes);
      if (silent && probe.innerHTML === view.innerHTML) { updateBadge(); return; } // nothing changed: leave the page alone
      view.replaceChildren(...nodes);
      if (location.hash !== lastHash) { view.classList.remove('enter'); void view.offsetWidth; view.classList.add('enter'); } // not on poll refreshes
      lastHash = location.hash;
    }
  } catch (e) {
    if (mine === turn) view.replaceChildren(errorPanel(e.message, () => { runs(true); route(); }));
  }
  updateBadge();
}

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
