/* The Follow-Through: front end. Reads data.json (built by update.py) and renders
   the front page (#/), section pages (#/section/<id>) and decision pages (#/decision/<celex>). */
'use strict';

let D, BY_ID, SEC, TGT;
const TODAY = new Date().toISOString().slice(0, 10);
const $app = document.getElementById('app');
const usedPhotos = new Map();

// ---------------------------------------------------------------- helpers
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (n, d = 0) => Number(n).toLocaleString('en-GB', { minimumFractionDigits: d, maximumFractionDigits: d });
const dLong = s => new Date(s + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
const dShort = s => new Date(s + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
const eurlex = id => `https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:${encodeURIComponent(id)}`;
const daysAgo = s => Math.round((Date.parse(TODAY) - Date.parse(s)) / 864e5);
const hash = s => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

function photo(key, seed = '') {
  // prefer the section's own photos, avoid repeating one on the same page, fall back to EU institution photos
  const own = (D.photos[key] || []).filter(p => !/\(ZJ914\).*1655/.test(p.title));
  const extra = ['council', 'commission', 'masthead'].flatMap(k => D.photos[k] || []);
  const start = hash(seed + key) % Math.max(1, own.length);
  const ordered = [...own.slice(start), ...own.slice(0, start), ...extra];
  const p = ordered.find(x => !usedPhotos.has(x.url)) || ordered[0];
  if (p) usedPhotos.set(p.url, p);
  return p || null;
}
// photo matching what a decision is about (its topic, set by update.py), else one from its section
function photoFor(d) {
  if (d.photo && !usedPhotos.has(d.photo.url)) { usedPhotos.set(d.photo.url, d.photo); return d.photo; }   // its own photo
  const pool = (D.photos.topics || {})[d.topic] || [];
  if (!pool.length) return photo(d.section, d.id);
  const start = hash(d.id) % pool.length;
  const ordered = [...pool.slice(start), ...pool.slice(0, start)];
  const p = ordered.find(x => !usedPhotos.has(x.url)) || ordered[0];
  usedPhotos.set(p.url, p);
  return p;
}
const img = (p, alt = '', cls = '') => p ? `<img class="${cls}" src="${esc(p.url.replace("/1920px-", "/1280px-"))}" alt="${alt === null ? '' : esc(alt || p.title)}" loading="lazy">` : '';
// newspaper-style caption: what the photo shows, then who took it (the photo illustrates the subject, it is not news coverage)
const credit = p => p ? `<div class="caption">${p.caption ? `<span class="cap-txt">${esc(p.caption)}</span> ` : ''}<span class="cap-by">Photo: ${esc(p.author)} / <a href="${esc(p.source)}" target="_blank" rel="noopener">${esc(p.licence)}</a></span></div>` : '';

// ---------------------------------------------------------------- scoring
function milestones(d) {
  const set = new Map();
  set.set(d.date, 'Adopted');
  d.in_force.forEach((x, i) => { if (!set.has(x)) set.set(x, i === 0 ? 'Enters into force' : 'Next stage starts to apply'); });
  d.deadlines.forEach(x => { if (!set.has(x)) set.set(x, 'Deadline (transposition, review or report)'); });
  return [...set].map(([date, what]) => ({ date, what })).filter(m => m.date < '9999' && m.date >= '1950').sort((a, b) => a.date.localeCompare(b.date));
}

function paceVerdict(t) {
  if (t.progress >= 100) return { cls: 'good', text: 'Goal reached', ratio: 1 };
  const ratio = t.need_rate ? t.real_rate / t.need_rate : 1;
  if (ratio >= 1) return { cls: 'good', text: 'On track', ratio };
  if (ratio >= 0.7) return { cls: 'warn', text: 'Slightly behind', ratio };
  return { cls: 'bad', text: 'Off track', ratio };
}

// the chart a decision is measured against: its own part of the economy when it has one, else the overall goal
const goalOf = d => (d.view && D.views && D.views[d.view]) || TGT[d.targets[0]];
function score(d) {
  if (d.ended) {
    const e = d.ended, by = e.by ? (BY_ID[e.by] ? BY_ID[e.by].ref : e.by_ref) : null;
    return { pct: null, kind: 'status', label: 'Status', cls: 'ended', verdict: 'No longer in force',
      why: `${e.date ? `It stopped applying on ${dLong(e.date)}.` : 'It no longer applies.'}${by ? ` It was replaced by ${by}.` : ''}` };
  }
  if (d.targets && d.targets.length) {
    const t = goalOf(d), v = paceVerdict(t), parent = t.parent && TGT[t.parent];
    if (t.goal == null) {   // a part of the economy with no EU target of its own: show its trend
      const s0 = t.series[t.start_year], s1 = t.series[t.last_year], ch = (s1 / s0 - 1) * 100;
      return { pct: null, kind: 'trend', label: 'Trend', cls: ch > 0 ? 'bad' : 'good', target: t,
        verdict: `${ch > 0 ? 'Up' : 'Down'} ${fmt(Math.abs(ch), 0)}% since ${t.start_year}`,
        why: `In ${t.last_year}: ${fmt(s1, 0)} ${t.unit}, ${ch > 0 ? 'up' : 'down'} ${fmt(Math.abs(ch), 0)}% since ${t.start_year}. The EU has no target for this sector alone; it counts towards the goal “${parent.short}”.` };
    }
    return { pct: t.progress, kind: 'goal', label: 'Goal progress', cls: v.cls, verdict: v.text, target: t,
      why: parent ? `This decision serves a specific EU goal: “${t.title}”. Europe is ${t.progress}% of the way there.`
        : `This decision is one of the EU's tools for the goal “${t.short}”. Europe is ${t.progress}% of the way there.` };
  }
  const ms = milestones(d), passed = ms.filter(m => m.date <= TODAY).length;
  // A percentage only means something when a decision has several legal steps spread over time.
  // Otherwise (most sanctions, missions, one-step acts) we give a plain status instead.
  if (ms.length < 3 || d.kind === 'Foreign policy update') {
    const eif = d.in_force[0], later = ms.find(m => m.date > TODAY);
    if (later) return { pct: null, kind: 'status', label: 'Status', cls: '', verdict: 'Not yet in force',
      why: `Adopted on ${dLong(d.date)}. ${later.what.split(' (')[0]} on ${dLong(later.date)}.` };
    return { pct: null, kind: 'status', label: 'Status', cls: 'good', verdict: eif ? 'In force' : 'Adopted',
      why: eif ? `In force since ${dLong(eif)}.` : `Adopted on ${dLong(d.date)}.` };
  }
  const pct = Math.round(passed / ms.length * 100);
  const next = ms.find(m => m.date > TODAY);
  const verdict = pct >= 100 ? 'Fully in effect' : pct >= 50 ? 'Rolling out' : 'Just starting';
  return { pct, kind: 'rollout', label: 'Rollout', cls: pct >= 100 ? 'good' : '', verdict, passed, total: ms.length, next,
    why: next ? `${passed} of ${ms.length} legal milestones reached. Next: ${next.what.toLowerCase()} on ${dLong(next.date)}.`
              : ms.length === 1 ? 'Its only legal milestone has been reached.' : `All ${ms.length} legal milestones have been reached.` };
}

const steps = (sc, big) => `<div class="steps${big ? ' big' : ''}" aria-hidden="true">${Array.from({ length: sc.total }, (_, i) => `<i class="${i < sc.passed ? 'on' : ''}"></i>`).join('')}</div>`;
const pill = d => { const s = score(d); return `<span class="pill ${s.cls}"><i></i>${s.kind === 'rollout' ? `Step ${s.passed} of ${s.total}` : s.pct == null ? s.verdict : `${s.label}: ${s.pct}%`}</span>`; };
const sideScore = sc => sc.kind === 'rollout' ? `${sc.label}<b>${sc.verdict} · step ${sc.passed} of ${sc.total}</b>${steps(sc)}`
  : `${sc.label}<b>${sc.verdict}${sc.pct == null ? '' : ` · ${sc.pct}%`}</b>${sc.pct == null ? '' : `<div class="mini ${sc.cls}"><span style="width:${sc.pct}%"></span></div>`}`;
const isNew = d => daysAgo(d.date) <= 14;
const kindTag = d => `<span class="tag ${d.kind === 'EU law' ? 'law' : ''}">${esc(d.kind)}</span>`;
const WHO = { 'EU law': 'Passed by the European Parliament and the Council', 'Council act': 'Adopted by the Council of the EU', 'Foreign policy decision': 'Foreign-policy decision by EU governments', 'Foreign policy update': 'EU governments changed an earlier foreign-policy decision' };
const nl = (d, k) => (d.links_n && d.links_n[k] != null) ? d.links_n[k] : d.links[k].length;   // true number of linked acts
function dek(d) {
  if (d.summary) return d.summary;
  const ms = milestones(d), next = ms.find(m => m.date > TODAY), left = ms.filter(m => m.date > TODAY).length;
  let s = `${WHO[d.kind]} on ${dLong(d.date)}.`;
  if (d.kind === 'Foreign policy update') {
    const base = d.links.changes[0];
    return s + (base ? ` It changes ${base.ref}.` : '') + ' Updates like this usually add or remove names, extend a deadline or change a budget: the official text says which.';
  }
  if (next) s += ` Next step: ${next.what.split(' (')[0].toLowerCase()} on ${dLong(next.date)}${left > 1 ? `, with ${left - 1} more milestone${left > 2 ? 's' : ''} after that` : ''}.`;
  else if (d.in_force[0]) s += d.ended && d.ended.date ? ` It applied from ${dLong(d.in_force[0])} to ${dLong(d.ended.date)}.` : ` In force since ${dLong(d.in_force[0])}.`;
  if (nl(d, 'based_on')) s += ` ${nl(d, 'based_on')} follow-up action${nl(d, 'based_on') > 1 ? 's' : ''} so far.`;
  return s;
}
function officialDek(d) {
  const m = d.title.match(/\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}\s+(.*)$/);
  let s = (m ? m[1] : d.title).replace(/\s*\(Text with EEA relevance\)\s*/, '').trim();
  s = s.charAt(0).toUpperCase() + s.slice(1);
  return s.length > 190 ? s.slice(0, 190).replace(/\s+\S*$/, '') + '…' : s;
}

// ---------------------------------------------------------------- what happened next
const EU27 = { AT: 'Austria', BE: 'Belgium', BG: 'Bulgaria', HR: 'Croatia', CY: 'Cyprus', CZ: 'Czechia', DK: 'Denmark',
  EE: 'Estonia', FI: 'Finland', FR: 'France', DE: 'Germany', EL: 'Greece', HU: 'Hungary', IE: 'Ireland', IT: 'Italy',
  LV: 'Latvia', LT: 'Lithuania', LU: 'Luxembourg', MT: 'Malta', NL: 'Netherlands', PL: 'Poland', PT: 'Portugal',
  RO: 'Romania', SK: 'Slovakia', SI: 'Slovenia', ES: 'Spain', SE: 'Sweden' };
const STAGE_RANK = { 'Referred to the Court': 3, 'Reasoned opinion': 2, 'Letter of formal notice': 1 };
const INFR_URL = 'https://ec.europa.eu/implementing-eu-law/search-infringement-decisions/?lang_code=EN';
const actLink = (id, label) => BY_ID[id] ? `<a href="#/decision/${encodeURIComponent(id)}">${esc(label)}</a>`
  : `<a href="${eurlex(id)}" target="_blank" rel="noopener">${esc(label)} ↗</a>`;

function endedNote(d) {
  if (!d.ended) return '';
  const e = d.ended;
  return `<div class="ended-note"><b>No longer in force</b>${e.date ? ` since ${dLong(e.date)}` : ''}.${e.by
    ? ` It was replaced by ${actLink(e.by, BY_ID[e.by] ? BY_ID[e.by].ref : e.by_ref)}${BY_ID[e.by] ? `: ${esc(BY_ID[e.by].headline)}` : ''}.` : ''}
    The page below shows the decision as it was adopted.</div>`;
}

function euSummary(d) {
  const s = d.eu_summary, g = d.gist;
  if (s) return `<div class="eu-sum"><div class="lbl">Summary</div><p>${esc(s.aim)}</p>
    <a href="${esc(s.url)}" target="_blank" rel="noopener">Full summary on EUR-Lex ↗</a></div>`;
  if (g && g.text) return `<div class="eu-sum"><div class="lbl">Summary</div><p>${esc(g.text)}</p>
    <a href="${eurlex(d.id)}" target="_blank" rel="noopener">${g.src === 'art1' ? 'From Article 1 of the act' : 'From the act\'s recitals'} · full text on EUR-Lex ↗</a></div>`;
  return '';
}

const natCount = d => d.nat ? Object.keys(d.nat.countries || {}).length : null;
const openCases = d => (d.infr || []).filter(x => x.open);

let MAP = null;
const loadMap = () => MAP ? Promise.resolve(MAP) : fetch('europe.json?v=1').then(r => r.json()).then(m => (MAP = m));

function drawCountries(d) {
  loadMap().then(m => { const el = document.getElementById('c-map'); if (el) el.innerHTML = countryMap(d, m); })
    .catch(() => { const el = document.getElementById('c-map'); if (el) el.innerHTML = '<p class="c-note">The map could not be loaded.</p>'; });
  return `<div id="c-map"><p class="c-note">Loading the map…</p></div>`;
}

function countryMap(d, m) {
  const cs = d.nat.countries || {}, due = d.nat.due, past = due && due <= TODAY, all = d.infr || [];
  const open = openCases(d).sort((a, b) => (STAGE_RANK[b.stage] || 0) - (STAGE_RANK[a.stage] || 0) || EU27[a.c].localeCompare(EU27[b.c]));
  const openBy = new Map(open.map(x => [x.c, x])), done = Object.keys(cs).length, closed = all.length - open.length;
  const codes = Object.keys(EU27).sort((a, b) => EU27[a].localeCompare(EU27[b]));
  const missing = codes.filter(c => !cs[c]);
  const fill = c => cs[c] ? 'ok' : past ? 'late' : 'none';
  const cls = c => fill(c) + (openBy.has(c) ? ' case' : '');
  const order = [...codes].sort((a, b) => openBy.has(a) - openBy.has(b));   // outlined countries drawn last, so the outline shows
  const tip = c => `${EU27[c]}: ${cs[c] ? `${cs[c].n} national measure${cs[c].n > 1 ? 's' : ''} notified${cs[c].last ? `, latest ${dShort(cs[c].last)}` : ''}` : 'no national measures notified'}${openBy.has(c) ? `. Open infringement case: ${openBy.get(c).stage.toLowerCase()}` : ''}`;
  const small = ['MT', 'LU'].filter(c => m.c[c]).map(c => `<circle class="${cls(c)}" cx="${m.c[c][0]}" cy="${m.c[c][1]}" r="7"><title>${esc(tip(c))}</title></circle>`).join('');
  const lead = due
    ? (past ? `The deadline for national laws was ${dLong(due)}.` : `EU countries have until ${dLong(due)} to bring their national laws in line.`)
    : 'A directive only takes effect once each country writes it into national law.';
  const used = new Set(codes.map(fill));
  return `<p class="c-lead">${done ? `<b>${done} of 27</b> countries have notified` : '<b>No country</b> has yet notified any'} national measures to the European Commission. ${lead}</p>
    <div class="c-wrap"><svg class="c-svg" viewBox="0 0 ${m.w} ${m.h}" role="img" aria-label="Map of the EU countries that have notified national measures">
      <path class="o" d="${m.other}"/>${order.map(c => `<path class="${cls(c)}" d="${m.eu[c]}"><title>${esc(tip(c))}</title></path>`).join('')}${small}</svg>
    <div class="c-key">
      <div class="c-legend">${used.has('ok') ? '<span class="ok">Measures notified</span>' : ''}${used.has('late') ? '<span class="late">Not notified, deadline passed</span>' : ''}${used.has('none') ? '<span class="none">Not notified yet</span>' : ''}${open.length ? '<span class="case">Open infringement case</span>' : ''}</div>
      <h3>${missing.length ? `Not notified (${missing.length})` : 'All 27 countries have notified'}</h3>
      ${missing.length ? `<p class="c-missing">${missing.map(c => esc(EU27[c])).join(', ')}</p>` : ''}
    </div></div>
    ${open.length ? `<h3>Open infringement cases</h3><ul class="c-cases">${open.map(x => `<li><b>${esc(EU27[x.c])}</b><span>${esc(x.stage)} · since ${dShort(x.since)}</span><em>${x.type === 'late' ? 'National law not notified in time' : 'Rules not applied correctly'}${x.no ? ` · case ${esc(x.no)}` : ''}</em></li>`).join('')}</ul>` : ''}
    ${all.length ? `<p class="c-note">${open.length ? `${open.length} case${open.length > 1 ? 's are' : ' is'} still open. A case can stay open after a country has notified some measures, when the Commission considers them incomplete.` : 'No case is open today.'}${closed ? ` ${closed} earlier case${closed > 1 ? 's have' : ' has'} been closed, usually because the country caught up.` : ''} Case numbers can be looked up in <a href="${INFR_URL}" target="_blank" rel="noopener">the Commission's register ↗</a>.</p>` : ''}
    <p class="c-source">Sources: national transposition measures on EUR-Lex; European Commission infringement register. Map: Natural Earth. A notification means a country has reported the laws it uses to apply the directive. It does not show how well they work in practice.</p>`;
}

// How "newsworthy" a decision is, for the front page
function weight(d) {
  let w = 0;
  if (d.kind === 'EU law') w += 4;
  if (d.kind === 'Foreign policy update') w -= 4;   // routine changes never lead the front page
  if (!/^Rules rewritten|^Customs duties|^Fishing quotas|^EU updates its sanctions/.test(d.headline)) w += 2;
  if (/^EU fund steps in|^Disaster aid|^Military aid/.test(d.headline)) w -= 2;
  w += (d.targets || []).length * 2;
  w += Math.min(3, d.in_force.length + d.deadlines.length) * 0.5;
  w -= daysAgo(d.date) / 45;
  return w;
}

// The lead story changes every day. Candidates are the recent decisions that have a proper
// front-page headline (lead_hl, written by update.py), scored on how strong a story they are:
// hand-written headlines and EU laws first, fresher first. The 7 best rotate, one a day, so the
// front page never shows the same lead two days running, and two days in a row never share a section.
// A big law adopted in the last 3 days always leads.
const DAY = Math.floor(Date.now() / 864e5);
function leadScore(d) {
  return (d.lead_pri === 2 ? 6 : 2) + (d.kind === 'EU law' ? 3 : 0) + Math.min(1, (d.targets || []).length)
    - (d.kind === 'Foreign policy update' ? 3 : 0) - daysAgo(d.date) / 30;
}
function pickLead(ranked) {
  const seen = new Set(), per = {};   // no repeated headline, at most 2 stories per section
  const pool = D.decisions.filter(d => d.lead_hl && daysAgo(d.date) <= 120)
    .sort((a, b) => leadScore(b) - leadScore(a))
    .filter(d => !seen.has(d.lead_hl) && seen.add(d.lead_hl) && (per[d.section] = (per[d.section] || 0) + 1) <= 2)
    .slice(0, 7);
  if (!pool.length) return ranked[0];
  const brandNew = pool.find(d => d.lead_pri === 2 && daysAgo(d.date) <= 3);
  if (brandNew) return brandNew;
  // order the week so that neighbouring days come from different sections
  const order = [], left = [...pool], n = sec => left.filter(d => d.section === sec).length;
  while (left.length) {
    const last = order.length ? order[order.length - 1].section : null;
    const ok = left.filter(d => d.section !== last);
    const next = (ok.length ? ok : left).reduce((a, b) => n(b.section) > n(a.section) ? b : a);
    order.push(...left.splice(left.indexOf(next), 1));
  }
  return order[DAY % order.length];
}

// The 4 goals on the front page change every day: first the goals the lead story feeds into,
// then the next 4 of a list where each section's goals are spread evenly, so every goal comes
// round every few days and the cards of one day mostly come from different sections.
function dayGoals(lead) {
  const linked = (lead.targets || []).map(id => D.targets.find(t => t.id === id)).filter(Boolean);
  const pos = t => { const g = D.targets.filter(x => x.section === t.section); return (g.indexOf(t) + 0.5) / g.length; };
  const ring = [...D.targets].sort((a, b) => pos(a) - pos(b));
  const k = (DAY * 4) % ring.length, order = [...linked, ...ring.slice(k), ...ring.slice(0, k)], out = [];
  for (const t of order) if (out.length < 4 && !out.includes(t)) out.push(t);
  return out;
}

// The hemicycle photo of the day, behind the title and the menu
function heroPhoto() {
  const heads = D.photos.masthead || [];
  return heads.length ? heads[DAY % heads.length] : null;
}

// ---------------------------------------------------------------- router
// Anonymous visit count (GoatCounter: no cookie, no IP stored). Search words are never sent.
function countVisit() {
  const path = location.pathname + (location.hash.startsWith('#/search') ? '#/search' : location.hash);
  const go = () => window.goatcounter.count({ path, title: document.title });
  if (window.goatcounter && window.goatcounter.count) go();
  else { const gc = document.getElementById('gc'); if (gc) gc.addEventListener('load', () => window.goatcounter && window.goatcounter.count && go(), { once: true }); }
}

function route() {
  usedPhotos.clear();
  const hp = heroPhoto(); if (hp) usedPhotos.set(hp.url, hp);
  const h = location.hash.replace(/^#\/?/, '').split('/');
  document.querySelectorAll('nav.sections a').forEach(a => a.classList.toggle('on', (h[0] === 'section' && a.dataset.id === h[1]) || (h[0] === 'goals' && a.dataset.id === 'goals') || (h[0] === 'coming' && a.dataset.id === 'coming') || (h[0] === 'country' && a.dataset.id === 'country') || (h[0] === 'search' && a.dataset.id === 'search')));
  if (h[0] === 'section' && SEC[h[1]]) renderSection(SEC[h[1]]);
  else if (h[0] === 'decision' && BY_ID[decodeURIComponent(h[1])]) renderDecision(BY_ID[decodeURIComponent(h[1])]);
  else if (h[0] === 'goals') renderGoals();
  else if (h[0] === 'country' && EU27[h[1]]) renderCountry(h[1]);
  else if (h[0] === 'country') renderCountries();
  else if (h[0] === 'coming') renderComing(h[1]);
  else if (h[0] === 'search') renderSearch(decodeURIComponent(h.slice(1).join('/') || ''));
  else renderFront();
  renderCredits();
  window.scrollTo(0, 0);
  countVisit();
}

function renderCredits() {
  document.getElementById('credits').innerHTML = [...usedPhotos.values()].map(p =>
    `<li>${esc(p.title)}: ${esc(p.author)}, <a href="${esc(p.source)}" target="_blank" rel="noopener">${esc(p.licence)}</a>, via Wikimedia Commons</li>`).join('');
}

// ---------------------------------------------------------------- countries
const NAMED = { AT: 'Austria|Austrian', BE: 'Belgium|Belgian', BG: 'Bulgaria', HR: 'Croatia', CY: 'Cyprus', CZ: 'Czechia|Czech Republic',
  DK: 'Denmark|Danish', EE: 'Estonia', FI: 'Finland|Finnish', FR: 'France|French Republic', DE: 'Germany|Federal Republic of Germany',
  EL: 'Greece|Hellenic Republic', HU: 'Hungary', IE: 'Ireland', IT: 'Italy|Italian Republic', LV: 'Latvia', LT: 'Lithuania',
  LU: 'Luxembourg', MT: 'Malta', NL: 'Netherlands', PL: 'Poland|Republic of Poland', PT: 'Portugal|Portuguese Republic',
  RO: 'Romania', SK: 'Slovakia|Slovak Republic', SI: 'Slovenia', ES: 'Spain|Kingdom of Spain', SE: 'Sweden' };
let CSTATS = null;
function countryStats() {
  if (CSTATS) return CSTATS;
  const dirs = D.decisions.filter(d => d.nat && !d.ended), overdue = dirs.filter(d => d.nat.due && d.nat.due <= TODAY);
  CSTATS = {};
  Object.keys(EU27).forEach(cc => {
    const has = d => !!(d.nat.countries || {})[cc];
    const re = new RegExp(`\\b(?:${NAMED[cc]})\\b`);
    const cases = D.decisions.flatMap(d => (d.infr || []).filter(x => x.c === cc).map(x => ({ ...x, d })));
    CSTATS[cc] = {
      overdue: overdue.length, notified: overdue.filter(has).length,
      late: overdue.filter(d => !has(d)).sort((a, b) => a.nat.due.localeCompare(b.nat.due)),
      upcoming: dirs.filter(d => d.nat.due && d.nat.due > TODAY).sort((a, b) => a.nat.due.localeCompare(b.nat.due)).map(d => ({ d, done: has(d) })),
      open: cases.filter(x => x.open).sort((a, b) => (STAGE_RANK[b.stage] || 0) - (STAGE_RANK[a.stage] || 0) || a.since.localeCompare(b.since)),
      closed: cases.filter(x => !x.open).length,
      named: D.decisions.filter(d => re.test(d.title)).sort((a, b) => b.date.localeCompare(a.date)),
    };
    CSTATS[cc].rate = CSTATS[cc].overdue ? Math.round(CSTATS[cc].notified / CSTATS[cc].overdue * 100) : null;
  });
  const order = Object.keys(EU27).sort((a, b) => CSTATS[b].rate - CSTATS[a].rate);
  order.forEach(cc => { CSTATS[cc].rank = 1 + order.filter(x => CSTATS[x].rate > CSTATS[cc].rate).length; });
  return CSTATS;
}
const rateCls = r => r >= 90 ? 'r5' : r >= 80 ? 'r4' : r >= 70 ? 'r3' : r >= 60 ? 'r2' : 'r1';
const ordinal = n => n + (n % 10 === 1 && n !== 11 ? 'st' : n % 10 === 2 && n !== 12 ? 'nd' : n % 10 === 3 && n !== 13 ? 'rd' : 'th');

function countryBar(cur) {
  const codes = Object.keys(EU27).sort((a, b) => EU27[a].localeCompare(EU27[b]));
  return `<div class="cty-bar"><label for="cty-sel">Choose your country</label>
    <select id="cty-sel" onchange="if(this.value)location.hash='#/country/'+this.value"><option value="">Select a country…</option>${codes.map(c => `<option value="${c}"${c === cur ? ' selected' : ''}>${esc(EU27[c])}</option>`).join('')}</select>
    <div class="cty-chips">${codes.map(c => `<a href="#/country/${c}"${c === cur ? ' class="on" aria-current="page"' : ''}>${esc(EU27[c])}</a>`).join('')}</div></div>`;
}

function renderCountries() {
  document.title = `Your country · ${D.site.name}`;
  const st = countryStats(), codes = Object.keys(EU27).sort((a, b) => EU27[a].localeCompare(EU27[b]));
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › Your country</div>
    <div class="section-title"><h1>Your country</h1></div>
    ${countryBar(null)}
    <p class="dek cty-dek">EU laws are agreed together, but many only take effect once each country writes them into its own law. Pick a country to see what it has done, what it still owes, and the EU decisions that concern it directly.</p>
    <div class="cty-pick">
      <div id="cty-map" class="cty-mapbox"><p class="c-note">Loading the map…</p></div>
      <div>
        <div class="c-legend cty-legend"><b>Directives past their deadline with national laws notified</b>
          <span class="r5">90% or more</span><span class="r4">80–89%</span><span class="r3">70–79%</span><span class="r2">60–69%</span><span class="r1">Under 60%</span></div>
        <ul class="cty-list">${codes.map(cc => `<li><a href="#/country/${cc}"><span>${esc(EU27[cc])}</span><b class="${rateCls(st[cc].rate)}">${st[cc].rate}%</b>${st[cc].open.length ? `<em>${st[cc].open.length} open case${st[cc].open.length > 1 ? 's' : ''}</em>` : '<em></em>'}</a></li>`).join('')}</ul>
      </div>
    </div>
    <p class="c-source">Based on ${st.FR.overdue} directives tracked on this site whose deadline has passed. "Notified" means the country has reported national measures to the European Commission, which does not always mean the directive is fully in place. Sources: EUR-Lex national transposition data, European Commission infringement register.</p>`;
  loadMap().then(m => {
    const el = document.getElementById('cty-map'); if (!el) return;
    const tip = cc => `${EU27[cc]}: ${st[cc].rate}% notified, ${st[cc].open.length} open infringement case${st[cc].open.length === 1 ? '' : 's'}`;
    el.innerHTML = `<svg class="c-svg cty-svg" viewBox="0 0 ${m.w} ${m.h}" role="img" aria-label="Map of the EU: click a country">
      <path class="o" d="${m.other}"/>${codes.map(cc => `<a href="#/country/${cc}" aria-label="${esc(EU27[cc])}"><path class="${rateCls(st[cc].rate)}" d="${m.eu[cc]}"><title>${esc(tip(cc))}</title></path></a>`).join('')}
      ${['MT', 'LU'].filter(c => m.c[c]).map(cc => `<a href="#/country/${cc}" aria-label="${esc(EU27[cc])}"><circle class="${rateCls(st[cc].rate)}" cx="${m.c[cc][0]}" cy="${m.c[cc][1]}" r="8"><title>${esc(tip(cc))}</title></circle></a>`).join('')}</svg>`;
  }).catch(() => {});
}

function renderCountry(cc) {
  const st = countryStats(), c = st[cc], name = EU27[cc];
  document.title = `${name} · ${D.site.name}`;
  const year = new Date(Date.parse(TODAY) + 365 * 864e5).toISOString().slice(0, 10);
  const soon = c.upcoming.filter(x => x.d.nat.due <= year);
  const lateDays = d => Math.round((Date.parse(TODAY) - Date.parse(d.nat.due)) / 864e5);
  const ago = n => n >= 730 ? `${Math.floor(n / 365)} years late` : n >= 60 ? `${Math.round(n / 30.4)} months late` : `${n} days late`;
  const row = (d, right, note) => `<li><a href="#/decision/${encodeURIComponent(d.id)}">${esc(d.headline)}</a><span>${right}</span>${note ? `<em>${note}</em>` : ''}</li>`;
  const tabs = [['glance', 'At a glance'], ['late', `Overdue (${c.late.length})`], ['cases', `Infringement cases (${c.open.length})`], ['soon', `Coming deadlines (${soon.length})`], ['named', `Concerning ${name} (${c.named.length})`]];
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › <a href="#/country">Your country</a> › ${esc(name)}</div>
    ${countryBar(cc)}
    <div class="section-title"><h1>${esc(name)} and EU decisions</h1></div>
    <nav class="cty-tabs" aria-label="Sections of this page">${tabs.map(([id, t]) => `<button data-jump="cty-${id}">${esc(t)}</button>`).join('')}</nav>

    <section id="cty-glance" class="cty-sec">
      <div class="cty-tiles">
        <div class="cty-tile"><b class="${rateCls(c.rate)}">${c.rate}%</b><span>of directives past their deadline have national laws notified</span><em>${ordinal(c.rank)} of 27 countries</em></div>
        <div class="cty-tile"><b>${c.late.length}</b><span>directives overdue with no national law notified</span><em>${c.late[0] ? `oldest: ${ago(lateDays(c.late[0]))}` : 'none overdue'}</em></div>
        <div class="cty-tile"><b>${c.open.length}</b><span>open infringement case${c.open.length === 1 ? '' : 's'} brought by the Commission</span><em>${c.closed} earlier case${c.closed === 1 ? '' : 's'} closed</em></div>
        <div class="cty-tile"><b>${soon.length}</b><span>directive deadline${soon.length === 1 ? '' : 's'} in the next 12 months</span><em>${soon.filter(x => x.done).length} already notified</em></div>
      </div>
      <div class="cty-compare">${Object.keys(EU27).sort((a, b) => st[b].rate - st[a].rate).map(x => `<a href="#/country/${x}" class="${x === cc ? 'me' : ''}" title="${esc(EU27[x])}: ${st[x].rate}%"><i class="${rateCls(st[x].rate)}" style="height:${Math.max((st[x].rate - 40) / 60 * 100, 3)}%"></i><b>${st[x].rate}</b><span>${x}</span></a>`).join('')}</div>
      <p class="c-source">How ${esc(name)} compares: share of the ${c.overdue} overdue directives tracked here for which each country has notified national measures (%, scale starts at 40%).</p>
    </section>

    <section id="cty-late" class="cty-sec"><h2>Overdue: no national law notified yet</h2>
      <p class="sub">The deadline to write these directives into ${esc(name)}'s law has passed, and no national measure has been reported to the Commission.</p>
      ${c.late.length ? `<ul class="cty-rows">${c.late.map(d => row(d, `Due ${dShort(d.nat.due)}`, ago(lateDays(d)))).join('')}</ul>` : `<p>${esc(name)} has notified national measures for every overdue directive tracked here.</p>`}
    </section>

    <section id="cty-cases" class="cty-sec"><h2>Open infringement cases</h2>
      <p class="sub">Formal proceedings opened by the European Commission. They go from a letter of formal notice, to a reasoned opinion, to a referral to the EU Court of Justice.</p>
      ${c.open.length ? `<ul class="cty-rows">${c.open.map(x => row(x.d, esc(x.stage), `${x.type === 'late' ? 'National law not notified in time' : 'Rules not applied correctly'} · since ${dShort(x.since)}${x.no ? ` · case ${esc(x.no)}` : ''}`)).join('')}</ul>` : `<p>No open case against ${esc(name)} on the directives tracked here.</p>`}
    </section>

    <section id="cty-soon" class="cty-sec"><h2>Coming deadlines</h2>
      <p class="sub">Directives that ${esc(name)} must write into national law within the next 12 months.</p>
      ${soon.length ? `<ul class="cty-rows">${soon.map(x => row(x.d, `Due ${dShort(x.d.nat.due)}`, x.done ? '<span class="ok-t">National measures already notified</span>' : 'Nothing notified yet')).join('')}</ul>` : '<p>No deadline in the next 12 months.</p>'}
    </section>

    <section id="cty-named" class="cty-sec"><h2>EU decisions that name ${esc(name)}</h2>
      <p class="sub">Decisions whose official title mentions ${esc(name)}: funding, authorisations, agreements and exceptions.</p>
      ${c.named.length ? `<ul class="cty-rows">${c.named.slice(0, 40).map(d => row(d, dShort(d.date), esc(d.kind))).join('')}</ul>` : `<p>No decision tracked here names ${esc(name)} in its title.</p>`}
      <p class="c-note">Regulations, the other main kind of EU law, apply in ${esc(name)} directly, the same day as everywhere else in the EU, with no national law needed.</p>
    </section>
    <p class="c-source">"Notified" means ${esc(name)} has reported national measures to the European Commission; the Commission may still judge them incomplete. Sources: EUR-Lex, European Commission infringement register.</p>`;
  document.querySelector('.cty-tabs').onclick = e => { const b = e.target.closest('[data-jump]'); if (b) document.getElementById(b.dataset.jump).scrollIntoView({ behavior: 'smooth' }); };
}

// ---------------------------------------------------------------- front page
// a target's value as readers should see it: "76.1%", "19,933 deaths", "10.5 million people", or "−37.5%" vs the start
function tval(t, v) {
  if (t.display === 'change') { const c = (v / t.start - 1) * 100; return `${c > 0 ? '+' : c < 0 ? '−' : ''}${fmt(Math.abs(c), 1)}%`; }
  if (t.unit === '%') return `${fmt(v, t.decimals ?? 1)}%`;
  return `${fmt(v, t.decimals ?? 1)} ${t.unit}`;
}
const verdictTxt = v => `${v.text}${v.ratio > 0 && v.ratio < 1 ? `: needs to move ${fmt(1 / v.ratio, 1)}× faster` : v.ratio <= 0 ? ': going the wrong way' : ''}`;

function scoreCard(t, compact) {
  const v = paceVerdict(t);
  const startTxt = t.display === 'change' ? `vs ${t.start_year}` : `from ${tval(t, t.start)} in ${t.start_year}`;
  return `<div class="score-card">
    <span class="kicker">Goal · ${esc(SEC[t.section].name)}</span>
    <div class="t">${esc(t.title)}</div>
    <div class="bar"><span style="width:${t.progress}%;background:var(--${v.cls === 'good' ? 'good' : v.cls === 'warn' ? 'warn' : 'bad'})"></span></div>
    <div class="bar-row"><span>${tval(t, t.series[t.last_year])} in ${t.last_year}${compact ? '' : ` (${startTxt})`}</span><span><b>${t.progress}%</b> of the way</span></div>
    <div class="verdict ${v.cls}">${verdictTxt(v)}</div>
    ${compact ? '' : `<p class="muted" style="font-size:14px;margin:6px 0 0">Set by: ${esc(t.basis)}${t.law ? ` (<a href="${eurlex(t.law)}" target="_blank" rel="noopener">text</a>)` : ''}. Data: ${esc(t.source)}.</p>`}
  </div>`;
}

function renderFront() {
  document.title = `${D.site.name}: ${D.site.tagline}`;
  const ranked = [...D.decisions].sort((a, b) => weight(b) - weight(a));
  const lead = pickLead(ranked);
  const rest = ranked.filter(d => d !== lead), top = rest.slice(0, 3), more = rest.slice(3, 11);
  const used = new Set([lead, ...top, ...more].map(d => d.id));
  // newest first, but at most 2 routine updates so new decisions stay visible
  let nUpd = 0;
  const latest = D.decisions.filter(d => d.kind !== 'Foreign policy update' || ++nUpd <= 3).slice(0, 16);
  const leadPhoto = photoFor(lead);

  let html = `
  <section class="lead">
    <article class="lead-story">
      <div class="lead-split">
        <div>
          <span class="kicker">${esc(SEC[lead.section].name)}<span class="k2">${esc(lead.kind)}</span></span>
          <a href="#/decision/${encodeURIComponent(lead.id)}"><h1 class="hl">${esc(lead.lead_hl || lead.headline)}</h1></a>
          <p class="dek">${esc(lead.lead_dek || dek(lead))}</p>
          <div class="meta">${pill(lead)}<span>Adopted ${dLong(lead.date)}</span><span>${esc(lead.ref)}</span></div>
        </div>
        <div>
          <a href="#/decision/${encodeURIComponent(lead.id)}">${img(leadPhoto, lead.lead_hl || lead.headline).replace(' loading="lazy"', '')}</a>
          ${credit(leadPhoto)}
        </div>
      </div>
      <div class="lead-goals">
        <h2 class="h-small">The Scorecard</h2>
        <div class="lead-goals-grid">${dayGoals(lead).map(t => scoreCard(t, true)).join('')}</div>
        ${D.targets.length > 4 ? `<a class="more-goals" href="#/goals">All ${D.targets.length} goals we track →</a>` : ''}
      </div>
    </article>
    <div class="rail">
      <h2 class="h-small">Just in</h2>
      <ul class="plain justin">${latest.map(d => `<li>
        <span class="kicker">${esc(SEC[d.section].kicker)}${isNew(d) ? '<span class="tag new">New</span>' : ''}</span>
        <a href="#/decision/${encodeURIComponent(d.id)}"><div class="hl">${esc(d.headline)}</div></a>
        <div class="meta">${dShort(d.date)}</div></li>`).join('')}</ul>
    </div>
  </section>

  <div class="section-title"><h2>Top stories</h2></div>
  <section class="top3">${top.map(d => { const p = photoFor(d); return `<article class="card">
      <a href="#/decision/${encodeURIComponent(d.id)}">${img(p, d.headline)}</a>
      <div style="margin-top:12px"><span class="kicker">${esc(SEC[d.section].name)}</span></div>
      <a href="#/decision/${encodeURIComponent(d.id)}"><h2 class="hl">${esc(d.headline)}</h2></a>
      <p class="dek">${esc(dek(d))}</p>
      <div class="meta">${pill(d)}<span>${dShort(d.date)}</span></div></article>`; }).join('')}
  </section>

  <div class="section-title"><h2>More headlines</h2></div>
  <ul class="plain more">${more.map(d => `<li>
      <span class="kicker">${esc(SEC[d.section].kicker)}</span>
      <a href="#/decision/${encodeURIComponent(d.id)}"><div class="hl">${esc(d.headline)}</div></a>
      <div class="meta">${pill(d)}</div></li>`).join('')}</ul>`;

  const council = photo('commission', 'band');
  html += `<section class="band">${img(council, 'Berlaymont, European Commission headquarters')}
    <div><span class="kicker" style="color:var(--gold)">About this site</span>
      <h2>Following EU decisions beyond the vote.</h2>
      <p>Every week, the European Union adopts laws, targets and sanctions. The Follow-Through records each one and follows its implementation over time: when it takes effect, which measures follow, and how the related indicators evolve, using official sources only. <a href="about.html" style="text-decoration:underline">Our method</a></p>
      <p style="font:500 13px var(--sans);color:#9fb0d6">${D.decisions.length} decisions tracked since ${dLong(D.since)} · updated ${dLong(D.updated)}</p>
    </div></section>`;

  html += `<div class="section-title"><h2>The sections</h2></div><section class="sec-grid">`;
  D.sections.forEach(s => {
    const list = D.decisions.filter(d => d.section === s.id && !used.has(d.id)).sort((a, b) => weight(b) - weight(a)).slice(0, 3);
    const all = D.decisions.filter(d => d.section === s.id).length;
    if (!all) return;
    const p = list[0] ? photoFor(list[0]) : photo(s.id, 'sec');   // matches the first headline beside it
    html += `<div class="sec-block"><header><a href="#/section/${s.id}"><h3 class="hl" style="margin:0">${esc(s.name)}</h3></a><span class="count">${all} decisions</span></header>
      <div class="sec-inner"><a href="#/section/${s.id}">${img(p, s.name)}</a>
      <ul class="plain">${list.map(d => `<li><a href="#/decision/${encodeURIComponent(d.id)}"><div class="hl">${esc(d.headline)}</div></a><div class="meta">${dShort(d.date)}</div></li>`).join('')}
      <li><a href="#/section/${s.id}" class="kicker">All ${esc(s.name)} decisions →</a></li></ul></div></div>`;
  });
  html += `</section>`;
  $app.innerHTML = html;
  fitJustIn();
}

// "Just in" shows as many headlines as fit beside the lead story (7 on narrow screens, where the columns stack)
function fitJustIn() {
  const lead = document.querySelector('.lead-story'), items = [...document.querySelectorAll('.justin li')];
  if (!lead || !items.length) return;
  items.forEach(li => li.hidden = false);
  if (innerWidth <= 960) { items.forEach((li, i) => li.hidden = i >= 7); return; }
  const limit = Math.max(...[...lead.children].map(c => c.getBoundingClientRect().bottom));
  for (let i = items.length - 1; i >= 5 && items[i].getBoundingClientRect().bottom > limit; i--) items[i].hidden = true;
}
// "Embed": a dialog with a live preview of the box and the one line a news site pastes into its article
document.addEventListener('click', e => {
  const a = e.target.closest('a.embed-btn'); if (!a) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const url = new URL(a.getAttribute('href'), location.href).href;
  let dlg = document.getElementById('embed-dlg');
  if (!dlg) { dlg = document.createElement('dialog'); dlg.id = 'embed-dlg'; dlg.className = 'embed-dlg'; document.body.appendChild(dlg);
    dlg.addEventListener('click', ev => { if (ev.target === dlg) dlg.close(); }); }
  dlg.innerHTML = `<div class="in"><h3>Embed this tracking box</h3>
    <p>Paste this line into an article or web page. The box updates itself every day: readers always see where the decision stands.</p>
    <iframe title="Preview" src="${esc(url)}" height="260"></iframe>
    <textarea readonly aria-label="Code to copy"></textarea>
    <div class="btns"><button type="button" class="close">Close</button><button type="button" class="pri copy">Copy the code</button></div></div>`;
  const fr = dlg.querySelector('iframe'), ta = dlg.querySelector('textarea');
  const code = h => `<iframe src="${url}" title="The Follow-Through: where is this decision now?" width="100%" height="${h}" style="border:0;max-width:680px" loading="lazy"></iframe>`;
  ta.value = code(260);
  fr.onload = () => { try { const h = fr.contentDocument.querySelector('.box').offsetHeight + 4; fr.height = h; ta.value = code(h + 30); } catch (_) {} };
  dlg.querySelector('.close').onclick = () => dlg.close();
  dlg.querySelector('.copy').onclick = ev => { ta.select(); navigator.clipboard.writeText(ta.value).then(() => { ev.target.textContent = 'Copied ✓'; }); };
  dlg.showModal();
}, true);
// "Share": the phone's share sheet when there is one, else copy the link (the page it points to has its own preview image)
document.addEventListener('click', e => {
  const a = e.target.closest('a.share'); if (!a) return;
  e.preventDefault();
  const url = new URL(a.getAttribute('href'), location.href).href;
  if (navigator.share) navigator.share({ title: a.dataset.share, url }).catch(() => {});
  else navigator.clipboard.writeText(url).then(() => { a.textContent = 'Link copied ✓'; setTimeout(() => a.textContent = 'Share ↗', 2000); }, () => window.open(url, '_blank'));
});
window.addEventListener('resize', () => { clearTimeout(fitJustIn.t); fitJustIn.t = setTimeout(fitJustIn, 150); });

// ---------------------------------------------------------------- goals page (#/goals)
function renderGoals() {
  document.title = `The Scorecard · ${D.site.name}`;
  const n = D.targets.length, on = D.targets.filter(t => paceVerdict(t).cls === 'good').length;
  const bySec = D.sections.map(s => [s, D.targets.filter(t => t.section === s.id)]).filter(([, ts]) => ts.length);
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › The Scorecard</div>
    <div class="section-title"><h1>The Scorecard</h1></div>
    <p class="dek" style="max-width:760px">The EU has set itself numbers to hit by 2030. We check each one against the latest official statistics from Eurostat, every day. <b>${on} of ${n}</b> ${on === 1 ? 'is' : 'are'} on track.</p>
    ${bySec.map(([s, ts]) => `<div class="month"><a href="#/section/${s.id}">${esc(s.name)}</a></div>
      <div class="goals">${ts.map(t => scoreCard(t)).join('')}</div>`).join('')}
    <p class="muted" style="font-size:14px;margin-top:24px">“% of the way” compares the latest figure with the starting year shown on each card. “Needs to move × faster” compares the pace of the last ten years with the pace needed to reach the goal by 2030.</p>`;
}

// ---------------------------------------------------------------- coming up (#/coming, #/coming/<section>)
const STEPS = ['Proposed', 'Committee', 'Parliament vote', 'Negotiation', 'Deal'];
const comingHl = x => x.headline.replace(/^Rules rewritten: /, 'Rule change: ').replace(/^New EU law: /, 'New law on ');
function renderComing(sec) {
  document.title = `Coming up · ${D.site.name}`;
  const all = D.coming || [];
  const list = all.filter(x => !sec || x.section === sec);
  const soon = list.filter(x => x.next_vote);
  const secs = D.sections.filter(s => all.some(x => x.section === s.id));
  const item = x => {
    const dots = STEPS.map((n, i) => `<span class="step ${i <= x.stage ? 'done' : ''}" title="${n}"><i></i><em>${n}</em></span>`).join('');
    return `<article class="row coming">
      <div class="day">${x.next_vote ? `${new Date(x.next_vote + 'T12:00').getDate()}<small>${new Date(x.next_vote + 'T12:00').toLocaleDateString('en-GB', { month: 'short' })}</small>` : '<small>no vote<br>set</small>'}</div>
      <div><span class="kicker">${x.section ? esc(SEC[x.section].kicker) : 'EU law'}<span class="k2">${esc(x.ref)}</span></span>
        <a href="${esc(x.url)}" target="_blank" rel="noopener"><h2 class="hl">${esc(comingHl(x))}</h2></a>
        <div class="steps">${dots}</div>
        <p class="dek" style="font-size:15px;margin-top:8px">${esc(x.stage_label)}. Last step on ${dLong(x.last)}${x.next_vote ? `. <b>Parliament votes on ${dLong(x.next_vote)}.</b>` : '.'}</p></div>
    </article>`;
  };
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › Coming up</div>
    <div class="section-title"><h1>Coming up</h1></div>
    <p class="dek" style="max-width:760px">Laws still being negotiated between the European Parliament and EU governments, how far each one has got, and the next vote on each. Once a law is signed, it moves to its section as a decision.</p>
    <div class="filters" id="cfilters"><a class="${sec ? '' : 'on'}" href="#/coming">All (${all.length})</a>${secs.map(s => `<a class="${sec === s.id ? 'on' : ''}" href="#/coming/${s.id}">${esc(s.name)} (${all.filter(x => x.section === s.id).length})</a>`).join('')}</div>
    ${soon.length ? `<div class="month">Votes coming up in Parliament</div>${soon.map(item).join('')}` : ''}
    <div class="month">Still in the works</div>${list.filter(x => !x.next_vote).sort((a, b) => b.stage - a.stage || b.last.localeCompare(a.last)).map(item).join('') || '<p class="muted">Nothing in the works here right now.</p>'}
    <p class="muted" style="font-size:14px;margin-top:24px">Source: European Parliament open data (Legislative Observatory). Each headline links to the official procedure file.</p>`;
}

// ---------------------------------------------------------------- search page (#/search/<words>)
const norm = t => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
let SEARCH_INDEX = null;
function searchIndex() {
  if (!SEARCH_INDEX) SEARCH_INDEX = D.decisions.map(d => ({ d,
    head: norm([d.headline, d.lead_hl].join(' ')),
    all: norm([d.headline, d.lead_hl, d.title, d.ref, d.id, d.kind, SEC[d.section].name, d.topic, d.summary].join(' ')) }));
  return SEARCH_INDEX;
}
function searchFor(q) {
  const words = norm(q).split(/[^a-z0-9]+/).filter(w => w.length > 1);
  if (!words.length) return null;
  return searchIndex()
    .filter(x => words.every(w => x.all.includes(w)))
    .map(x => ({ d: x.d, s: words.reduce((n, w) => n + (x.head.includes(w) ? 3 : 1), 0) }))
    .sort((a, b) => b.s - a.s || b.d.date.localeCompare(a.d.date))
    .map(x => x.d);
}
function renderSearch(q) {
  document.title = `Search · ${D.site.name}`;
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › Search</div>
    <div class="section-title"><h1>Search ${D.decisions.length} EU decisions</h1></div>
    <input id="q" class="search-box" type="search" placeholder="Try: Ukraine sanctions, asylum, steel, Mauritania, 2026/2332…" value="${esc(q)}" autocomplete="off" aria-label="Search decisions">
    <p class="muted" id="count" style="font:500 14px var(--sans);margin:10px 0 0"></p>
    <div id="results"></div>`;
  const input = document.getElementById('q');
  const show = () => {
    const res = searchFor(input.value);
    const box = document.getElementById('results'), count = document.getElementById('count');
    if (!res) { count.textContent = 'Type a country, a topic, a word from a headline or an official reference.'; box.innerHTML = ''; return; }
    count.textContent = res.length ? `${res.length} decision${res.length > 1 ? 's' : ''} found${res.length > 100 ? ', showing the 100 most relevant' : ''}` : 'No decision found. Try another word.';
    box.innerHTML = res.slice(0, 100).map(d => {
      const sc = score(d), dt = new Date(d.date + 'T12:00');
      return `<article class="row">
        <div class="day">${dt.getDate()}<small>${dt.toLocaleDateString('en-GB', { month: 'short', year: '2-digit' })}</small></div>
        <div><span class="kicker">${esc(SEC[d.section].kicker)}<span class="k2">${esc(d.kind)} · ${esc(d.ref)}</span></span>
          <a href="#/decision/${encodeURIComponent(d.id)}"><h2 class="hl">${esc(d.lead_hl || d.headline)}</h2></a></div>
        <div class="side">${sideScore(sc)}</div>
      </article>`;
    }).join('');
  };
  input.addEventListener('input', () => {
    show();
    history.replaceState(null, '', '#/search/' + encodeURIComponent(input.value.trim()));   // shareable, without filling the history
  });
  show();
  input.focus();
}

// ---------------------------------------------------------------- section page
function renderSection(s) {
  document.title = `${s.name} · ${D.site.name}`;
  const list = D.decisions.filter(d => d.section === s.id);
  const p = photo(s.id, 'hero');
  const inEffect = list.filter(d => { const s = score(d); return s.pct == null ? s.verdict === 'In force' : s.pct >= 100; }).length;
  const follow = list.reduce((n, d) => n + nl(d, 'based_on') + nl(d, 'amended_by'), 0);
  const goals = D.targets.filter(t => t.section === s.id);
  $app.innerHTML = `
    <div class="crumbs"><a href="#/">Front page</a> › ${esc(s.name)}</div>
    <section class="sec-hero">${img(p, s.name)}
      <div class="over"><span class="kicker">${esc(s.kicker)}</span><h1>${esc(s.name)}</h1>
      <p>${esc(s.about || '')}</p>
      <p class="since">Every decision since ${dLong(s.since || D.since)}, newest first. New ones appear here automatically.</p></div>
    </section>
    ${credit(p)}
    <div class="sec-stats" style="margin-top:14px">
      <div><strong>${list.length}</strong>decisions since ${new Date((s.since || D.since) + 'T12:00').getFullYear()}</div>
      <div><strong>${inEffect}</strong>in force</div>
      <div><strong>${list.length - inEffect}</strong>still being rolled out</div>
      <div><strong>${follow}</strong>follow-up acts and reports</div>
    </div>
    ${goals.length ? `<div class="section-title" style="margin-top:22px"><h2>The goals</h2></div><div class="goals">${goals.map(t => scoreCard(t)).join('')}</div>` : ''}
    <div class="filters" id="filters">
      ${['All', 'EU law', 'Council act', 'Foreign policy decision', 'Foreign policy update'].filter(k => k === 'All' || list.some(d => d.kind === k))
        .map((k, i) => `<button data-k="${k}" class="${i ? '' : 'on'}">${k === 'All' ? 'All decisions' : k === 'EU law' ? 'Laws (Parliament + Council)' : k === 'Foreign policy update' ? 'Updates (sanctions, missions, aid)' : k + 's'}</button>`).join('')}
    </div>
    <div id="list"></div>`;
  const draw = k => {
    let html = '', month = '';
    list.filter(d => k === 'All' || d.kind === k).forEach(d => {
      const m = new Date(d.date + 'T12:00').toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
      if (m !== month) { html += `<div class="month">${m}</div>`; month = m; }
      const sc = score(d), dt = new Date(d.date + 'T12:00');
      html += `<article class="row">
        <div class="day">${dt.getDate()}<small>${dt.toLocaleDateString('en-GB', { month: 'short' })}</small></div>
        <div><span class="kicker">${kindTag(d)}${isNew(d) ? '<span class="tag new">New</span>' : ''}<span class="k2">${esc(d.ref)}</span></span>
          <a href="#/decision/${encodeURIComponent(d.id)}"><h2 class="hl">${esc(d.headline)}</h2></a>
          <p class="dek">${esc(dek(d))}</p></div>
        <div class="side">${sideScore(sc)}</div>
      </article>`;
    });
    document.getElementById('list').innerHTML = html || '<p class="muted">Nothing here yet.</p>';
  };
  draw('All');
  document.getElementById('filters').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    document.querySelectorAll('#filters button').forEach(x => x.classList.toggle('on', x === b));
    draw(b.dataset.k);
  };
}

// ---------------------------------------------------------------- decision page
function ring(pct, cls) {
  const r = 84, c = 2 * Math.PI * r, col = { good: 'var(--good)', warn: 'var(--warn)', bad: 'var(--bad)' }[cls] || 'var(--eu)';
  return `<svg viewBox="0 0 190 190"><circle cx="95" cy="95" r="${r}" fill="none" stroke="#ece7dc" stroke-width="14"/>
    <circle cx="95" cy="95" r="${r}" fill="none" stroke="${col}" stroke-width="14" stroke-linecap="round"
      stroke-dasharray="${c * pct / 100} ${c}"/></svg>`;
}

function renderDecision(d) {
  document.title = `${d.headline} · ${D.site.name}`;
  const s = SEC[d.section], sc = score(d), ms = milestones(d), p = photoFor(d);
  const next = ms.find(m => m.date > TODAY);
  const nFollow = nl(d, 'based_on');
  const related = D.decisions.filter(x => x.section === d.section && x.id !== d.id).sort((a, b) => weight(b) - weight(a)).slice(0, 4);

  $app.innerHTML = `
  <div class="crumbs"><a href="#/">Front page</a> › <a href="#/section/${s.id}">${esc(s.name)}</a></div>
  <div class="article">
    <article>
      <span class="kicker">${esc(s.name)}<span class="k2">${esc(d.kind)} · ${esc(d.ref)}</span>${isNew(d) ? '<span class="tag new">New</span>' : ''}</span>
      <h1 class="hl${d.headline.length > 120 ? ' xlong' : d.headline.length > 75 ? ' long' : ''}">${esc(d.headline)}</h1>
      ${endedNote(d)}
      <p class="dek">${esc(dek(d))}</p>
      <div class="meta"><span>Adopted ${dLong(d.date)}</span><span>·</span><span>Tracked by ${esc(D.site.name)}</span><span>·</span><a class="share" href="decision/${encodeURIComponent(d.id)}.html" data-share="${esc(d.headline)}">Share ↗</a><span>·</span><a class="share embed-btn" href="decision/${encodeURIComponent(d.id)}-embed.html">Embed &lt;/&gt;</a></div>
      ${euSummary(d)}
      <figure class="art-fig">${img(p)}${credit(p)}</figure>
      <div class="official"><b>Official title</b>${esc(d.title)}</div>
    </article>
    <aside><div class="scorebox">
      <div class="lbl">${sc.label}</div>
      ${sc.kind === 'rollout' ? `<div class="stepbox"><div class="num">${sc.passed}<span>/${sc.total}</span></div><small>legal steps reached</small>${steps(sc, true)}</div>`
        : sc.pct == null ? `<div class="status-big ${sc.cls}">${sc.kind === 'trend' ? (sc.verdict.startsWith('Up') ? '↑' : '↓') : sc.cls === 'good' ? '✓' : sc.cls === 'ended' ? '–' : '…'}</div>`
        : `<div class="ring">${ring(sc.pct, sc.cls)}<div class="num">${sc.pct}%<small>${sc.kind === 'goal' ? 'of the way to the goal' : 'of milestones reached'}</small></div></div>`}
      <div class="verdict ${sc.cls}">${sc.verdict}</div>
      <p class="why">${esc(sc.why)}</p>
      <dl class="facts">
        <div><dt>Adopted</dt><dd>${dShort(d.date)}</dd></div>
        <div><dt>In force</dt><dd>${d.in_force[0] ? dShort(d.in_force[0]) : 'n/a'}</dd></div>
        <div><dt>Next milestone</dt><dd>${next ? dShort(next.date) : 'None left'}</dd></div>
        <div><dt>Follow-up actions</dt><dd>${nFollow}</dd></div>
        <div><dt>Later amended</dt><dd>${nl(d, 'amended_by') ? nl(d, 'amended_by') + '×' : 'No'}</dd></div>
        ${d.nat ? `<div><dt>National laws</dt><dd>${natCount(d)} of 27 countries</dd></div>
        <div><dt>Open infringement cases</dt><dd>${openCases(d).length || 'None'}</dd></div>` : ''}
      </dl>
    </div></aside>
  </div>

  <section class="dig">
    <div class="section-title"><h2>Dig deeper</h2></div>
    <div class="dig-buttons">
      <button data-p="chart" aria-expanded="false" aria-controls="p-chart">Progress chart<span>${sc.kind === 'goal' ? 'Promises vs. reality, in numbers' : sc.kind === 'trend' ? 'The figures this decision acts on' : 'How far the rollout has come'}</span></button>
      <button data-p="map" aria-expanded="false" aria-controls="p-map">Decision map<span>Everything connected to this decision</span></button>
      <button data-p="timeline" aria-expanded="false" aria-controls="p-timeline">Timeline<span>Every step, past and future</span></button>
      ${d.nat ? '<button data-p="countries" aria-expanded="false" aria-controls="p-countries">Country map<span>Which EU countries have applied it</span></button>' : ''}
      <a href="${eurlex(d.id)}" target="_blank" rel="noopener">Official text ↗<span>Read it on EUR-Lex</span></a>
    </div>
    <div class="panel" id="p-chart"></div>
    <div class="panel" id="p-map"></div>
    <div class="panel" id="p-timeline"></div>
    <div class="panel" id="p-countries"></div>
  </section>

  ${related.length ? `<div class="section-title"><h2>More in ${esc(s.name)}</h2><a href="#/section/${s.id}">See all →</a></div>
  <section class="related">${related.map(x => { const ph = photoFor(x); return `<article>
    <a href="#/decision/${encodeURIComponent(x.id)}">${img(ph, null)}<div class="hl">${esc(x.headline)}</div></a>
    <div class="meta">${pill(x)}</div></article>`; }).join('')}</section>` : ''}`;

  const panels = { chart: () => drawChart(d, sc), map: () => drawMap(d, sc), timeline: () => drawTimeline(d), countries: () => drawCountries(d) };
  document.querySelector('.dig-buttons').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    const el = document.getElementById('p-' + b.dataset.p), open = !el.classList.contains('on');
    document.querySelectorAll('.dig-buttons button').forEach(x => { x.classList.toggle('on', open && x === b); x.setAttribute('aria-expanded', String(open && x === b)); });
    document.querySelectorAll('.panel').forEach(x => x.classList.remove('on'));
    if (open) { el.innerHTML = panels[b.dataset.p](); el.classList.add('on'); el.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
  };
}

// ---------- chart
function drawChart(d, sc) {
  if (sc.kind !== 'goal' && sc.kind !== 'trend') return rolloutChart(d);
  const t = sc.target, series = Object.entries(t.series).map(([y, v]) => [+y, v]).sort((a, b) => a[0] - b[0]);
  const hasGoal = t.goal != null, parent = t.parent && TGT[t.parent];
  const W = 860, H = 340, m = { l: 58, r: 24, t: 24, b: 34 };
  const x0 = series[0][0], x1 = hasGoal ? Math.max(t.goal_year, ...t.later.map(l => l.year)) : 2030;
  const [ly, lv] = series[series.length - 1];
  const projEnd = x1, projRaw = lv + t.real_rate * (projEnd - ly);
  const vals = series.map(s => s[1]).concat(hasGoal ? [t.goal, ...t.later.map(l => l.value)] : [projRaw]);
  // axis: start at zero when the data is close to it, otherwise zoom in so small changes stay visible
  let lo = Math.min(...vals), hi = Math.max(...vals) * 1.08;
  lo = lo < hi * 0.4 ? 0 : lo - (hi - lo) * 0.25;
  const raw = (hi - lo) / 5, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(k => k * mag).find(s => s >= raw);
  const yMin = Math.floor(lo / step) * step, yMax = Math.ceil(hi / step) * step;
  const X = y => m.l + (y - x0) / (x1 - x0) * (W - m.l - m.r), Y = v => m.t + (1 - (v - yMin) / (yMax - yMin)) * (H - m.t - m.b);
  const projV = Math.min(yMax, Math.max(yMin, projRaw));
  const promised = [[ly, lv], [t.goal_year, t.goal], ...t.later.map(l => [l.year, l.value])];
  const axis = v => t.unit === '%' ? `${fmt(v, step < 1 ? 1 : 0)}%` : fmt(v, step < 1 ? 1 : 0);
  let g = '';
  for (let v = yMin; v <= yMax + step / 2; v += step) g += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#ece7dc"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end" font-size="12" fill="#6f6a60">${axis(v)}</text>`;
  const ystep = x1 - x0 > 12 ? 5 : x1 - x0 > 6 ? 2 : 1;
  for (let y = Math.ceil(x0 / ystep) * ystep; y <= x1; y += ystep) g += `<text x="${X(y)}" y="${H - 10}" text-anchor="middle" font-size="12" fill="#6f6a60">${y}</text>`;
  const path = pts => 'M' + pts.map(([a, v]) => `${X(a).toFixed(1)},${Y(v).toFixed(1)}`).join('L');
  const goals = hasGoal ? [[t.goal_year, t.goal, `Goal ${t.goal_year}: ${tval(t, t.goal)}`], ...t.later.map(l => [l.year, l.value, l.label])] : [];
  const up = hasGoal ? t.goal > t.start : lv > t.start;   // which way the line is meant to go (or, without a goal, where it went)
  const v = paceVerdict(t);
  const per = t.unit === '%' ? 'percentage points' : t.unit;
  const dp = Math.abs(t.need_rate) < 10 ? 1 : 0;
  return `<h3>${esc(t.title)}</h3>
    <p class="sub">${esc(t.label)}${t.unit === '%' ? '' : ` (${esc(t.unit)})`}.${t.basis ? ` Goal set by: ${esc(t.basis)}.` : ''} Data: ${esc(t.source)}.</p>
    ${whyGoal(d, t)}
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}
      ${hasGoal ? `<path d="${path(promised)}" fill="none" stroke="var(--good)" stroke-width="2.5" stroke-dasharray="7 5"/>` : ''}
      <path d="M${X(ly)},${Y(lv)}L${X(projEnd)},${Y(projV)}" fill="none" stroke="var(--bad)" stroke-width="2" stroke-dasharray="2 4"/>
      <path d="${path(series)}" fill="none" stroke="var(--eu)" stroke-width="3"/>
      <circle cx="${X(ly)}" cy="${Y(lv)}" r="5" fill="var(--eu)"/>
      <text x="${X(ly) - 10}" y="${Y(lv) + (up ? -14 : 24)}" text-anchor="end" font-size="13" font-weight="700" fill="var(--eu)">${ly}: ${tval(t, lv)}</text>
      ${goals.map(([a, val, l], i) => `<circle cx="${X(a)}" cy="${Y(val)}" r="6" fill="#fff" stroke="var(--good)" stroke-width="3"/>
        <text x="${X(a) + (a === x1 ? -10 : 10)}" y="${Y(val) + (i === 0 && !up ? 26 : -12)}" text-anchor="${a === x1 ? 'end' : 'start'}" font-size="13" font-weight="700" fill="var(--good)">${esc(l)}</text>`).join('')}
    </svg>
    <div class="legend"><span><i style="border-color:var(--eu)"></i>What actually happened</span>${hasGoal ? '<span><i style="border-color:var(--good);border-top-style:dashed"></i>What was promised</span>' : ''}<span><i style="border-color:var(--bad);border-top-style:dotted"></i>If the current pace continues</span></div>
    ${hasGoal ? `<p style="margin:16px 0 0"><b class="verdict ${v.cls}" style="display:inline">${verdictTxt(v)}.</b> Over the last decade the figure moved by ${fmt(Math.abs(t.real_rate), dp)} ${esc(per)} a year${(t.real_rate > 0) !== up && t.real_rate ? ' in the wrong direction' : ''}; reaching the goal needs ${fmt(Math.abs(t.need_rate), dp)} ${esc(per)} a year${up ? ' up' : ' down'}.</p>`
      : `<p style="margin:16px 0 0"><b class="verdict ${sc.cls}" style="display:inline">${esc(sc.verdict)}.</b> Over the last decade the figure moved by ${fmt(Math.abs(t.real_rate), dp)} ${esc(per)} a year${t.real_rate > 0 ? ' up' : ' down'}. The EU has no target for this sector alone.</p>`}
    ${parent ? `<p class="sub" style="margin-top:10px">This counts towards the EU's overall goal, “${esc(parent.title)}”: Europe is ${parent.progress}% of the way there. <a href="#/goals">See the scorecard →</a></p>` : ''}
    ${t.sectors ? sectorBars(t, d) : ''}`;
}

// "Why this goal?": the words in the decision's title that tie it to the target, in plain English
const GLOSS = { 'climate': 'EU climate policy, whose yardstick is greenhouse gas emissions', 'climate neutrality': 'reaching net-zero greenhouse gas emissions',
  'emission': 'greenhouse gas emissions', 'emissions': 'greenhouse gas emissions', '2018/841': 'the carbon absorbed by forests and land, which counts towards the emissions goal',
  'market stability reserve': 'the EU carbon market, which makes polluters pay for each tonne of CO₂',
  'ETS': 'the EU carbon market', 'allowance': 'carbon-market allowances', 'carbon': 'carbon emissions',
  'Globalisation Adjustment Fund': 'EU support to help laid-off workers find new jobs', 'Common Agricultural Policy': 'EU farm subsidies',
  'conditionality': 'the environmental conditions attached to EU farm subsidies', 'strategic plans': 'national plans for EU farm subsidies' };
function whyGoal(d, t) {
  if (t.parent) return `<p class="why-goal"><b>Why this chart?</b> This decision acts on ${esc(/^[A-Z][a-z]/.test(t.label) ? t.label.charAt(0).toLowerCase() + t.label.slice(1) : t.label)}. This is how those figures have moved.</p>`;
  const kw = d.target_why, g = kw && (GLOSS[kw] || GLOSS[kw.toLowerCase()] || Object.entries(GLOSS).find(([k]) => k.toLowerCase() === kw.toLowerCase())?.[1]);
  if (!kw) return '<p class="sub">This decision is one of the tools meant to get there.</p>';
  return `<p class="why-goal"><b>Why this goal?</b> This decision deals with “${esc(kw)}”${g ? ` (${esc(g)})` : ''}, one of the levers for this target.${t.sectors && affected(d).length ? ` Sectors it covers are highlighted below.` : ''}</p>`;
}
// sectors of the emissions chart that a decision's title names
function affected(d) {
  const low = d.title.toLowerCase(), out = [];
  if (/building|heating/.test(low)) out.push('Buildings');
  if (/road transport|vehicle|cars?\b|aviation|maritime|transport|fuels?\b/.test(low)) out.push('Transport');
  if (/industr|steel|cement/.test(low)) out.push('Industry');
  if (/power|electricity/.test(low)) out.push('Power plants');
  if (/agricultur|farm/.test(low)) out.push('Farming');
  if (/waste|landfill/.test(low)) out.push('Waste');
  return out;
}
function sectorBars(t, d) {
  const hit = d ? affected(d) : [];
  const rows = Object.entries(t.sectors).map(([name, s]) => {
    const ys = Object.keys(s).map(Number).sort((a, b) => a - b), ly = ys[ys.length - 1];
    return { name, ch: (s[ly] / s[2005] - 1) * 100, ly };
  }).sort((a, b) => a.ch - b.ch);
  const max = Math.max(...rows.map(r => Math.abs(r.ch)));
  return `<h3 style="margin-top:26px">Who is cutting, who is not</h3><p class="sub">Change in emissions since 2005, by sector (Eurostat).</p>
    ${rows.map(r => `<div style="display:grid;grid-template-columns:140px 1fr 64px;gap:10px;align-items:center;font:500 13.5px var(--sans);margin:7px 0">
      <span style="${hit.includes(r.name) ? 'font-weight:800;color:var(--eu)' : ''}">${esc(r.name)}${hit.includes(r.name) ? ' ◀' : ''}</span><div style="background:#f1ede4;height:14px;border-radius:3px;position:relative">
      <span style="position:absolute;right:${r.ch < 0 ? 0 : 'auto'};left:${r.ch < 0 ? 'auto' : 0};width:${Math.abs(r.ch) / max * 100}%;height:100%;border-radius:3px;background:${r.ch <= -30 ? 'var(--good)' : r.ch <= -10 ? 'var(--warn)' : 'var(--bad)'}"></span></div>
      <b style="text-align:right">${r.ch > 0 ? '+' : ''}${fmt(r.ch, 0)}%</b></div>`).join('')}`;
}

function rolloutChart(d) {
  const ms = milestones(d);
  const first = Date.parse(ms[0].date), last = Date.parse(ms[ms.length - 1].date), now = Date.parse(TODAY);
  const end = Math.max(last, now) + 864e5 * 30, start = first - 864e5 * 15;
  const W = 860, X = t => 30 + (t - start) / (end - start) * (W - 60);
  // milestones too close to tell apart share one dot
  const groups = [];
  ms.forEach(m => { const x = X(Date.parse(m.date)), g = groups[groups.length - 1];
    if (g && x - g.x1 < 16) { g.ms.push(m); g.x1 = x; } else groups.push({ ms: [m], x0: x, x1: x }); });
  const items = groups.map(g => {
    const a = g.ms[0], z = g.ms[g.ms.length - 1], whats = [...new Set(g.ms.map(m => m.what.split(' (')[0]))];
    const date = g.ms.length > 1 ? `${dShort(a.date)} – ${dShort(z.date)}` : dShort(a.date);
    const what = whats.length > 2 ? `${g.ms.length} milestones` : whats.join(' + ');
    const w = Math.max(date.length * 7.2, what.length * 6.4) + 14;
    return { x: (g.x0 + g.x1) / 2, date, what, w, past: z.date <= TODAY, part: a.date <= TODAY && z.date > TODAY };
  });
  items.push({ x: X(now), today: true, w: 52 });
  items.sort((p, q) => p.x - q.x);
  // each label goes to the first row (above, below, further above, further below…) where it does not overlap
  const ends = [];
  items.forEach(it => {
    it.left = Math.min(Math.max(it.x - it.w / 2, 2), W - 2 - it.w);
    let r = 0; while (ends[r] != null && it.left < ends[r] + 8) r++;
    if (it.today && r % 2 === 0) { r++; while (ends[r] != null && it.left < ends[r] + 8) r++; }   // "today" sits below the line
    ends[r] = it.left + it.w; it.row = r;
  });
  const up = Math.ceil((ends.length) / 2), down = Math.floor((ends.length) / 2) || 1;
  const lineY = 22 + up * 36, H = lineY + 22 + down * 36;
  const rowY = r => r % 2 === 0 ? lineY - 18 - (r / 2) * 36 : lineY + 30 + ((r - 1) / 2) * 36;
  const leads = items.filter(it => it.row > 1).map(it => { const y = rowY(it.row), above = it.row % 2 === 0;
    return `<line x1="${it.x}" x2="${it.x}" y1="${above ? y + 6 : lineY + 12}" y2="${above ? lineY - 12 : y - 14}" stroke="#d9d3c7" stroke-width="1"/>`; }).join('');
  const svgItems = leads + items.map(it => {
    const y = rowY(it.row), cx = it.left + it.w / 2, above = it.row % 2 === 0;
    const lead = '';
    if (it.today) return `${lead}<text x="${cx}" y="${y}" text-anchor="middle" font-size="11" font-weight="700" fill="var(--bad)">TODAY</text>`;
    return `${lead}<circle cx="${it.x}" cy="${lineY}" r="9" fill="${it.past ? 'var(--eu)' : it.part ? 'url(#half)' : '#fff'}" stroke="var(--eu)" stroke-width="3"><title>${esc(it.date)}: ${esc(it.what)}</title></circle>
      <text x="${cx}" y="${above ? y : y}" text-anchor="middle" font-size="12" font-weight="700" fill="#141414" stroke="#fff" stroke-width="4" paint-order="stroke">${esc(it.date)}</text>
      <text x="${cx}" y="${above ? y - 15 : y + 15}" text-anchor="middle" font-size="11.5" fill="#6f6a60" stroke="#fff" stroke-width="4" paint-order="stroke">${esc(it.what)}</text>`;
  }).join('');
  const sc0 = score(d);
  return `<h3>${sc0.pct == null ? `Legal milestones: ${sc0.verdict.toLowerCase()}` : `Rollout: ${sc0.passed} of ${sc0.total} legal milestones reached`}</h3>
    <p class="sub">This decision has no single number to track yet, so we follow its legal milestones. Filled = done, hollow = still to come.</p>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img" aria-label="Timeline of legal milestones">
      <defs><linearGradient id="half"><stop offset="50%" stop-color="var(--eu)"/><stop offset="50%" stop-color="#fff"/></linearGradient></defs>
      <line x1="30" x2="${W - 30}" y1="${lineY}" y2="${lineY}" stroke="#d9d3c7" stroke-width="4"/>
      <line x1="${X(start)}" x2="${X(Math.min(now, end))}" y1="${lineY}" y2="${lineY}" stroke="var(--eu)" stroke-width="4"/>
      ${svgItems}
      <line x1="${X(now)}" x2="${X(now)}" y1="${lineY - 18}" y2="${lineY + 18}" stroke="var(--bad)" stroke-width="2"/>
    </svg>
    <p style="margin:12px 0 0">${nl(d, 'based_on') ? `Since adoption, <b>${nl(d, 'based_on')} follow-up act${nl(d, 'based_on') > 1 ? 's and reports' : ' or report'}</b> have built on this decision. Open the decision map to see them.` : 'No follow-up acts have been published yet.'}</p>`;
}

// ---------- mind map
function wrap(txt, max) {
  const out = []; let cur = '';
  txt.split(' ').forEach(w => { if ((cur + ' ' + w).trim().length > max && cur) { out.push(cur); cur = w; } else cur = (cur + ' ' + w).trim(); });
  out.push(cur); return out;
}
// at most n lines; the last one ends with … when text had to be cut
function wrapN(txt, max, n) {
  const ls = wrap(txt, max);
  if (ls.length <= n) return ls;
  const out = ls.slice(0, n), last = out[n - 1];
  out[n - 1] = (last.length > max - 1 ? last.slice(0, max - 1).replace(/\s+\S*$/, '') : last) + '…';
  return out;
}
function svgText(lines, x, y, anchor, size, weight, fill = '#141414') {
  const lh = size * 1.18, y0 = y - (lines.length - 1) * lh / 2 + size * 0.35;
  return `<text x="${x}" y="${y0}" text-anchor="${anchor}" font-size="${size}" font-weight="${weight}" fill="${fill}">${lines.map((l, i) => `<tspan x="${x}" dy="${i ? lh : 0}">${esc(l)}</tspan>`).join('')}</text>`;
}

const tidyDoc = s => s.replace(/^(?:Proposal for an? |Report from the Commission to the )/i, '').replace(/\b[A-Z]{3,}\b/g, w => /^(EU|EEA|CFSP|ECB|NATO|UN|OJ)$/.test(w) ? w : w[0] + w.slice(1).toLowerCase());
function drawMap(d, sc) {
  const link = id => BY_ID[id] ? `#/decision/${encodeURIComponent(id)}` : eurlex(id);
  const leaf = x => ({ label: x.label || x.ref, sub: dShort(x.date), href: link(x.id), ext: !BY_ID[x.id] });
  const acts = d.links.based_on.filter(x => x.type === 'act'), docs = d.links.based_on.filter(x => x.type !== 'act');
  const branches = [];
  if (sc.target) branches.push({ name: 'The goal', color: '#1e7d4f', items: [{ label: sc.target.short, sub: sc.target.progress == null ? sc.verdict : `${sc.target.progress}% there`, href: null }] });
  branches.push({ name: 'Milestones', color: '#1f3a93', items: milestones(d).map(m => ({ label: m.what.split(' (')[0], sub: dShort(m.date) + (m.date > TODAY ? ' (upcoming)' : ''), href: null })) });
  if (acts.length) branches.push({ name: 'Follow-up rules', color: '#c27c0e', items: acts.map(leaf) });
  if (docs.length) branches.push({ name: 'Reports & votes', color: '#8a5cc2', items: docs.map(x => ({ ...leaf(x), label: (x.id.includes('IP') ? 'Parliament vote' : x.id.includes('DC') ? 'Commission report' : x.id.includes('PC') ? 'Proposal' : 'Document') + ': ' + tidyDoc(x.label || x.ref) })) });
  if (nl(d, 'changes')) branches.push({ name: 'Laws it changes', color: '#5f6b7a', items: d.links.changes.map(leaf) });
  if (nl(d, 'amended_by')) branches.push({ name: 'Later amended by', color: '#b3261e', items: d.links.amended_by.map(leaf) });

  // two columns of branches around the centre; leaves stacked beside each branch
  const W = 1160, cx = W / 2, LEAF_H = 48, GAP = 34;
  const sides = [[], []];
  branches.forEach((b, i) => {
    const shown = b.items.slice(0, 5), extra = b.items.length - shown.length;
    b.leaves = extra > 0 ? [...shown, { label: `+${extra} more (see timeline)`, sub: '', href: null }] : shown;
    b.h = Math.max(110, b.leaves.length * LEAF_H);
    sides[i % 2].push(b);
  });
  const colH = sides.map(c => c.reduce((n, b) => n + b.h, 0) + GAP * (c.length - 1));
  const H = Math.max(420, ...colH) + 60, cy = H / 2;
  let lines = '', nodes = '';
  sides.forEach((col, si) => {
    const dir = si === 0 ? 1 : -1;
    let y = (H - colH[si]) / 2;
    col.forEach(b => {
      const by = y + b.h / 2, bx = cx + dir * 215, lx = cx + dir * 318;
      lines += `<path d="M${cx},${cy} C${cx + dir * 110},${cy} ${bx - dir * 90},${by} ${bx},${by}" stroke="${b.color}" stroke-width="3" fill="none" opacity=".55"/>`;
      b.leaves.forEach((l, j) => {
        const ly = by + (j - (b.leaves.length - 1) / 2) * LEAF_H;
        const anchor = dir > 0 ? 'start' : 'end', tx = lx + dir * 11;
        const ls = wrapN(l.label, 34, 2);
        lines += `<path d="M${bx},${by} C${bx + dir * 50},${by} ${lx - dir * 50},${ly} ${lx},${ly}" stroke="${b.color}" stroke-width="1.4" fill="none" opacity=".4"/>`;
        const label = svgText(ls, tx, ly - (l.sub ? 6 : 0), anchor, 12, 600);
        const sub = l.sub ? `<text x="${tx}" y="${ly + (ls.length > 1 ? 18 : 11)}" text-anchor="${anchor}" font-size="10.5" fill="#6f6a60">${esc(l.sub)}</text>` : '';
        const dot = `<circle cx="${lx}" cy="${ly}" r="5" fill="${b.color}"/>`;
        nodes += l.href ? `<a href="${esc(l.href)}"${l.ext ? ' target="_blank" rel="noopener"' : ''}>${dot}${label}${sub}</a>` : `<g>${dot}${label}${sub}</g>`;
      });
      nodes += `<g><circle cx="${bx}" cy="${by}" r="46" fill="#fff" stroke="${b.color}" stroke-width="3.5"/>
        ${svgText(wrap(b.name, 11), bx, by - 7, 'middle', 12.5, 700)}
        <text x="${bx}" y="${by + 27}" text-anchor="middle" font-size="11.5" font-weight="800" fill="${b.color}">${b.items.length}</text></g>`;
      y += b.h + GAP;
    });
  });
  const short = d.headline.length > 80 ? d.headline.slice(0, 80).replace(/\s+\S*$/, '') + '…' : d.headline;
  const center = `<circle cx="${cx}" cy="${cy}" r="96" fill="#141414"/>${svgText(wrapN(short, 20, 5), cx, cy - 10, 'middle', 13, 700, '#faf8f3')}
    <text x="${cx}" y="${cy + 62}" text-anchor="middle" font-size="11" fill="#f2c230" font-weight="700">${esc(d.ref)}</text>`;
  return `<h3>Decision map</h3><p class="sub">The decision at the centre; around it, its milestones, the rules and reports that followed, and the laws it touches. Click a node to open it.</p>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${lines}${nodes}${center}</svg>`;
}

// ---------- timeline
function drawTimeline(d) {
  const ev = milestones(d).map(m => ({ date: m.date, what: m.what, cls: m.date > TODAY ? 'future' : '' }));
  d.links.based_on.forEach(x => ev.push({ date: x.date, cls: 'follow', what: `${x.type === 'act' ? 'Follow-up rule' : 'Report or resolution'}: <a href="${BY_ID[x.id] ? '#/decision/' + encodeURIComponent(x.id) : eurlex(x.id)}" ${BY_ID[x.id] ? '' : 'target="_blank" rel="noopener"'}>${esc(x.label || x.id)}</a>`, html: true }));
  d.links.amended_by.forEach(x => ev.push({ date: x.date, cls: 'follow', what: `Amended by <a href="${eurlex(x.id)}" target="_blank" rel="noopener">${esc(x.ref)}</a>`, html: true }));
  ev.sort((a, b) => a.date.localeCompare(b.date));
  return `<h3>Timeline</h3><p class="sub">Blue: legal milestones. Gold: what happened next. Hollow: still to come.</p>
    <ul class="tl">${ev.map(e => `<li class="${e.cls}"><div class="d">${dLong(e.date)}${e.date > TODAY ? ' · upcoming' : ''}</div><div class="w">${e.html ? e.what : esc(e.what)}</div></li>`).join('')}</ul>`;
}

// ---------------------------------------------------------------- boot
fetch('data.json?d=' + new Date().toISOString().slice(0, 13))   /* new copy every hour, never a stale one */.then(r => r.json()).then(data => {
  D = data;
  D.decisions.forEach(d => {   // EUR-Lex writes 1001-01-01 when a date is unknown
    if (d.nat && d.nat.due && d.nat.due < '1950') d.nat.due = null;
    d.in_force = (d.in_force || []).filter(x => x >= '1950'); d.deadlines = (d.deadlines || []).filter(x => x >= '1950');
  });
  BY_ID = Object.fromEntries(D.decisions.map(d => [d.id, d]));
  SEC = Object.fromEntries(D.sections.map(s => [s.id, s]));
  TGT = Object.fromEntries(D.targets.map(t => [t.id, t]));
  document.getElementById('tagline').textContent = D.site.tagline;
  const hp = heroPhoto();
  if (hp) {
    document.getElementById('hero').style.backgroundImage = `url("${hp.url}")`;
    document.getElementById('hero-credit').innerHTML = `Photo: ${esc(hp.author)} / <a href="${esc(hp.source)}" target="_blank" rel="noopener">${esc(hp.licence)}</a>`;
  }
  document.getElementById('today').textContent = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  document.getElementById('tracking').textContent = `Tracking ${D.decisions.length} EU decisions since ${dShort(D.since)}`;
  document.getElementById('updated').textContent = `Updated ${dShort(D.updated)} from EUR-Lex & Eurostat`;
  document.getElementById('nav').innerHTML = `<div class="wrap nav-tools"><a href="#/">Front page</a><a href="#/country" data-id="country" class="tool">Your country</a><a href="#/goals" data-id="goals" class="tool">Scorecard</a><a href="#/coming" data-id="coming" class="tool">Coming up</a><a href="#/search" data-id="search" class="tool">Search</a></div>
    <div class="wrap nav-secs"><span class="nav-lbl">Topics</span>${D.sections.map(s => `<a href="#/section/${s.id}" data-id="${s.id}">${esc(s.name)}</a>`).join('')}</div>`;
  window.addEventListener('hashchange', route);
  route();
}).catch(e => { $app.innerHTML = `<p class="loading">Could not load data.json (${esc(e.message)}). Serve this folder with a local web server.</p>`; });
