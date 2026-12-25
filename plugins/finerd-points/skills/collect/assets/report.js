/* The report page. Every number is already in the file as finished HTML, written by report_page.py: this script swaps
   the pieces for another period or source of values, filters the deadlines, opens the details and recalculates the
   cash-back rate. If it does not run, the page still shows the latest year in full. Plain old JavaScript on purpose. */
(function () {
var D = JSON.parse(document.getElementById('data').textContent);
var $ = function (s) { return document.querySelector(s); };
var all = function (s, from) { return Array.prototype.slice.call((from || document).querySelectorAll(s)); };
var state = {period: D.start, view: 0, rate: D.rate, business: true, soon: true}, last = D.years[D.years.length - 1];
var money = function (n) { n = Math.round(n) || 0; return (n < 0 ? '-' : '') + D.symbol + Math.abs(n).toLocaleString('en-US'); };
var up = function (el, sel) { while (el && el !== document) { if (el.matches(sel)) return el; el = el.parentNode; } return null; };

function put(id, key) {
  var html = D.pieces[D.book[key]], box = $('#' + id);
  box.querySelector('.piece').innerHTML = html;
  box.hidden = !html;
}
function worths(box) {
  all('[data-worth]', box).forEach(function (el) {
    var x = el.dataset.worth.split('|');
    if (D.rates[x[0]]) el.textContent = '$' + Math.round(x[1] * D.rates[x[0]][state.view] / 100).toLocaleString('en-US');
  });
}
function recalc() {
  all('#year [data-cell]').forEach(function (el) {
    var r = D.results[el.dataset.year], cost = (r.personal + (state.business ? r.business : 0)) * state.rate, spent = r.bought + r.fees + r.other + cost;
    el.textContent = money({personal: r.personal, business: state.business ? r.business : 0, cost: cost, expenses: spent, profit: r.income - spent}[el.dataset.cell]);
  });
}
function edges() {
  all('.mxScroll').forEach(function (s) {
    var more = function () { s.classList.toggle('more', s.scrollLeft + s.clientWidth < s.scrollWidth - 4); };
    s.onscroll = more; more();
  });
}
function draw() {
  var p = state.period, at = '/' + p + '/' + state.view, now = !p || p === last;
  put('year', 'year/' + p); put('wallet', 'wallet' + at); put('inflow', 'inflow' + at); put('overlap', 'overlap' + at); put('redemptions', 'redemptions/' + p);
  if ($('#costRate')) $('#costRate').value = +(state.rate * 100).toFixed(4);
  if ($('#ownBusiness')) $('#ownBusiness').checked = state.business;
  worths($('#redemptions')); recalc(); edges(); picked = null;
  $('#status').hidden = !now || !$('#status .piece').innerHTML;
  $('#awards').hidden = !now || !$('#awards .piece').innerHTML;
  $('#overview').hidden = $('#year').hidden && $('#wallet').hidden;
  $('#overview').className = $('#wallet').hidden ? 'alone' : '';
  var only = p && D.resultYears.indexOf(p) < 0;
  $('#noResult').hidden = !only;
  $('#noResult').textContent = only ? 'For ' + p + ' only points sources and card fees are on record. Spending and trips start in ' + D.resultYears[0] + '.' : '';
  links.forEach(function (a) { a.hidden = $(a.hash).hidden; });
}

/* deadlines: days are counted from the day the page is opened */
function dates() {
  var today = new Date(), midnight = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()), rows = all('#dates tbody tr');
  if (!rows.length) return;
  rows.forEach(function (tr) { tr.left = Math.round((Date.parse(tr.dataset.date + 'T00:00:00Z') - midnight) / 864e5); });
  var near = rows.filter(function (tr) { return tr.left <= 90; }), soon = state.soon && near.length;
  rows.forEach(function (tr) {
    var n = tr.left, months = Math.round(n / 30.44), chip = tr.querySelector('.chip');
    tr.hidden = soon ? n > 90 : false;
    chip.textContent = n < 0 ? 'Passed' : n === 0 ? 'Today' : n < 91 ? n + (n === 1 ? ' day' : ' days') : months + ' months';
    chip.className = 'chip' + (n <= 30 ? ' soon' : '');
  });
  all('#awards .segments button').forEach(function (b) { b.setAttribute('aria-pressed', String((b.dataset.soon === '1') === !!soon)); });
  $('#shown').textContent = 'Showing ' + (soon ? near.length : rows.length) + ' of ' + rows.length;
}

/* the points diagram: a node lights up its own bands */
var picked = null;
function light(chart, node) {
  var k = node && node.dataset.k, v = node && node.dataset.v, paths = all('path', chart);
  var mine = paths.filter(function (p) { return node && p.dataset[k] === v; });
  paths.forEach(function (p) { p.style.opacity = !node || mine.indexOf(p) >= 0 ? '' : .065; });
  all('button', chart).forEach(function (b) {
    var near = !node || b === node || mine.some(function (p) { return b.dataset.k !== k && p.dataset[b.dataset.k] === b.dataset.v; });
    b.style.opacity = near ? '' : .35;
    b.setAttribute('aria-pressed', String(b === picked));
  });
}
['mouseover', 'mouseout'].forEach(function (kind) {
  $('#inflow').addEventListener(kind, function (e) {
    var b = up(e.target, '.flowSide button');
    if (b) light(up(b, '.flowChart'), picked || (kind === 'mouseover' ? b : null));
  });
});

/* details */
function open(title, html) {
  var box = $('#details');
  $('#detailsTitle').textContent = title;
  $('#detailsBody').innerHTML = html || '<p>Nothing on record.</p>';
  worths(box);
  if (box.showModal) box.showModal(); else box.setAttribute('open', '');
}
function credits(card, group) {
  var rows = D.credits.filter(function (r) { return (!state.period || r.year === state.period) && (!card || r.card === card) && (!group || r.group === group); });
  open([D.cards[card], group].filter(Boolean).join(' · '), rows.map(function (r) { return r.html; }).join(''));
  $('#detailsBody').className = (card ? 'oneCard' : '') + (state.period ? ' oneYear' : '');
}
function flip(b) { var on = b.getAttribute('aria-expanded') !== 'true'; b.setAttribute('aria-expanded', String(on)); return on; }
document.addEventListener('click', function (e) {
  var b, on, row;
  if ((b = up(e.target, '.flowSide button'))) { picked = picked === b ? null : b; light(up(b, '.flowChart'), picked); }
  else if ((b = up(e.target, '#overlap button[data-card]'))) credits(b.dataset.card, b.dataset.group);
  else if ((b = up(e.target, '[data-info]'))) { $('#detailsBody').className = ''; open(D.infos[b.dataset.info].title, D.infos[b.dataset.info].html); }
  else if ((b = up(e.target, '[data-soon]'))) { state.soon = b.dataset.soon === '1'; dates(); }
  else if ((b = up(e.target, '.rhGroup button'))) {
    on = flip(b);
    for (row = up(b, 'tbody').nextElementSibling; row && !row.classList.contains('rhGroup'); row = row.nextElementSibling) row.hidden = !on;
  }
  else if ((b = up(e.target, '.bookLine'))) b.nextElementSibling.hidden = !flip(b.querySelector('.bookToggle'));
  else if (e.target === $('#details') || up(e.target, '.mxClose')) { if ($('#details').close) $('#details').close(); else $('#details').removeAttribute('open'); }
});
document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && picked) { var c = up(picked, '.flowChart'); picked = null; light(c, null); } });
document.addEventListener('change', function (e) {
  var t = e.target;
  if (t.id === 'reportPeriod') { state.period = +t.value; draw(); }
  else if (t.id === 'pwChoice') { state.view = +t.value; draw(); }
  else if (t.id === 'costRate' && t.value !== '' && t.validity.valid) { state.rate = t.value / 100; recalc(); }
  else if (t.id === 'ownBusiness') { state.business = t.checked; recalc(); }
});

/* menu */
var links = all('nav a');
function mark() {
  var on = links.filter(function (a) { return !a.hidden; }), at = on[0];
  on.forEach(function (a) { if ($(a.hash).getBoundingClientRect().top < 160) at = a; });
  links.forEach(function (a) { a.classList.toggle('selected', a === at); });
}
window.addEventListener('scroll', mark, {passive: true});
window.addEventListener('resize', edges);
dates(); mark(); edges();
document.documentElement.className = 'js';
})();
