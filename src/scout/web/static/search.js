// New market search form.
import {h, api, icon, head, btn, act, toast, note} from './lib.js';

const segmented = (name, label, options, hint) => h('fieldset', {class: 'field segmented'}, h('legend', {}, label),
  h('div', {class: 'seg'}, [['', 'Not specified'], ...options.map(o => [o, o])].map(([value, text], i) => {
    const id = `${name}-${i}`;
    return [h('input', {type: 'radio', name, id, value, checked: i === 0}), h('label', {for: id}, text)];
  })), hint && h('small', {}, hint));

const NEXT = [
  ['Understand', 'The assistant checks your request and asks about anything vague.'],
  ['Plan', 'It drafts a search plan. You review and approve it before anything is fetched.'],
  ['Collect', 'Job postings are fetched, de-duplicated and filtered for relevance.'],
  ['Analyze', 'Python counts skills, salaries and employers. The AI only interprets.'],
  ['Report', 'You get a brief with every figure traceable to real postings.'],
];

export function searchForm() {
  const text = (name, label, attrs, hint) => h('div', {class: 'field'}, h('label', {for: name}, label), h('input', {id: name, name, autocomplete: 'off', ...attrs}), hint && h('small', {}, hint));
  const submit = btn('Start analysis', {type: 'submit'}, 'arrow');
  const form = h('form', {class: 'panel form', novalidate: true, onsubmit: e => {
    e.preventDefault();
    const body = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim() || (k === 'role' || k === 'location' ? '' : null)]));
    act(form, async () => { const {id} = await api('', body); toast('Analysis started'); location.hash = '#/run/' + id; });
  }},
    h('h2', {class: 'panel-title'}, 'What do you want to hire for?'),
    h('div', {class: 'form-grid'}, text('role', 'Job role', {placeholder: 'Data Analyst', autofocus: true}), text('location', 'Location', {placeholder: 'Bangalore'})),
    note('info', 'Leave out anything you are unsure about. The assistant will ask before it searches.'),
    segmented('experience_level', 'Experience level', ['Entry-level', 'Mid-level', 'Senior', 'Lead']),
    segmented('work_mode', 'Work mode', ['remote', 'hybrid', 'on-site', 'any']),
    h('div', {class: 'form-grid'}, text('currency', 'Salary currency (optional)', {placeholder: 'INR', maxlength: 3, style: 'text-transform:uppercase'}, 'ISO code such as INR or USD.')),
    h('div', {class: 'actions'}, submit));
  const aside = h('aside', {class: 'panel next'}, h('h2', {class: 'panel-title'}, 'What happens next'),
    h('ol', {class: 'timeline'}, NEXT.map(([t, d]) => h('li', {}, h('strong', {}, t), h('p', {class: 'muted'}, d)))));
  return [head('New market search', 'Describe a role and a place. Scout turns it into an evidence-backed talent market brief.'), h('div', {class: 'grid form-layout'}, form, aside)];
}
