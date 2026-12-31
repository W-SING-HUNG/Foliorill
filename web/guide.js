import { play, stagger, cancelWithin } from './public-motion.js';

import {t, tn, onLocaleChange} from "./locale.js";
const search = document.querySelector('#guide-search');
const clear = document.querySelector('#clear-search');
const state = document.querySelector('#search-state');
const sections = [...document.querySelectorAll('.guide-section')];
const links = [...document.querySelectorAll('.guide-index nav a')];
const normalize = text => text.trim().toLocaleLowerCase().replace(/\s+/gu, ' ');
const searchText = node => normalize([node.textContent,...[...node.matches("[data-l10n]")?[node]:[],...node.querySelectorAll("[data-l10n]")].flatMap(el=>[t(el.dataset.l10n,{},"zh-CN"),t(el.dataset.l10n,{},"en")])].join(" "));
const buildIndex = () => sections.map(section => ({
  section,
  corpus: normalize([searchText(section),t(section.dataset.termsKey,{},"zh-CN"),t(section.dataset.termsKey,{},"en")].join(" ")),
  body: normalize([...section.children].filter(node => !node.matches('details')).map(searchText).join(' ')),
  answers: [...section.querySelectorAll('details')].map(node => ({ node, text: searchText(node) })),
}));
let index = buildIndex();
const openedBySearch = new Set();
const match = new Map();
function reveal(answer) {
  if (answer && !answer.open) {
    answer.open = true;
    openedBySearch.add(answer);
  }
}
// Browser-native highlights do not split links, alter accessible names, or add tab stops.
function markMatches(found, terms) {
  if (!globalThis.CSS?.highlights || typeof Highlight !== 'function') return;
  CSS.highlights.delete('guide-result');
  if (!terms.length) return;
  const escape = word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(terms.map(escape).join('\\s+'), 'giu');
  const highlight = new Highlight();
  for (const section of found) {
    const text = document.createTreeWalker(section, NodeFilter.SHOW_TEXT);
    for (let node; (node = text.nextNode());) {
      for (const result of node.textContent.matchAll(pattern)) {
        const range = new Range();
        range.setStart(node, result.index);
        range.setEnd(node, result.index + result[0].length);
        highlight.add(range);
      }
    }
  }
  if (highlight.size) CSS.highlights.set('guide-result', highlight);
}
function filter(animate=true) {
  const query = normalize(search.value);
  const terms = query.split(' ').filter(Boolean);
  const matches = text => terms.every(term => text.includes(term));
  const found = [], newly = [];
  for (const answer of openedBySearch) answer.open = false;
  openedBySearch.clear();
  match.clear();
  for (const { section, corpus, body, answers } of index) {
    const visible = matches(corpus);
    if (visible && section.hidden) newly.push(section);
    if (!visible && !section.hidden) cancelWithin(section);
    section.hidden = !visible;
    if (!visible) continue;
    found.push(section);
    if (query) {
      const exact = !body.includes(query) && answers.find(({text})=>text.includes(query));
      const answer = exact || (!matches(body) && answers.find(({ text }) => matches(text)));
      if (answer) match.set(section, answer.node);
    }
  }
  markMatches(found, terms);
  if (query && found.length === 1) reveal(match.get(found[0]));
  const delay = stagger(22);
  if(animate)newly.forEach((section, i) => play(section.querySelector('h2'),
    [{opacity: .9, transform: 'translateY(3px)'}, {opacity: 1, transform: 'translateY(0)'}],
    {duration: 260, delay: delay(i, newly.length)}));
  for (const link of links) link.hidden = document.getElementById(link.hash.slice(1)).hidden;
  clear.hidden = !query;
  state.textContent = query ? tn("public.guide.results",found.length) : '';
  document.querySelector('#no-results').hidden = found.length !== 0;
}
function activate() {
  for (const link of links) {
    if (link.hash === location.hash && !link.hidden) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
}
let navigationFrame = 0;
function arrive(hash) {
  const section = sections.find(section => `#${section.id}` === hash);
  if (!section) return;
  // A direct chapter link or browser Back can point outside the current results.
  if (section.hidden) { search.value = ''; filter(); }
  const answer = match.get(section);
  reveal(answer);
  const target = answer?.querySelector('summary') ?? section.querySelector('h2');
  cancelAnimationFrame(navigationFrame);
  navigationFrame = requestAnimationFrame(() => {
    if (location.hash !== hash || !target.isConnected || section.hidden) return;
    if (target.matches('h2')) target.tabIndex = -1;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: 'start', behavior: 'instant'});
    activate();
  });
}
clear.addEventListener('click', () => { search.value = ''; filter(); activate(); search.focus(); });
search.addEventListener('input', () => { filter(); activate(); });
search.addEventListener('keydown', event => {
  if (event.key !== 'Enter' || event.isComposing || event.keyCode === 229 || !normalize(search.value)) return;
  const results = links.filter(link => !link.hidden);
  if (results.length === 1) { event.preventDefault(); results[0].click(); }
});
document.addEventListener('click', event => {
  const summary = event.target.closest('.guide-section details > summary');
  if (summary) openedBySearch.delete(summary.parentElement);
  const link = event.target.closest('a[href^="#"]');
  if (link && !event.defaultPrevented && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) arrive(link.hash);
});
window.addEventListener('hashchange', () => { activate(); if (location.hash) arrive(location.hash); });
filter();
activate();

onLocaleChange(()=>{index=buildIndex();filter(false);activate();});
