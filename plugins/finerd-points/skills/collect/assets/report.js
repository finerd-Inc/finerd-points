/* The report page. Every number is already in the file as finished HTML, written by report_page.py: this script swaps
   the pieces for another period or source of values, filters the deadlines, opens the details and recalculates what
   follows from the cash-back rate and from trip prices the reader changes. If it does not run, the page still shows the latest year in full. Plain old JavaScript on purpose. */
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
    if (D.rates[x[0]]) el.textContent = (D.symbol === '$' ? '$' : 'US$') + Math.round(x[1] * D.rates[x[0]][state.view] / 100).toLocaleString('en-US');
  });
}
function recalc() {
  var more = {}, benefit = {}, k, y;
  for (k in D.trips) { y = D.trips[k].year; more[y] = (more[y] || 0) + extra(k); benefit[y] = (benefit[y] || 0) + byCard(k, avoided(k)) - byCard(k, D.trips[k].cash); }
  all('#year [data-cell]').forEach(function (el) {
    var y = el.dataset.year, r = D.results[y], cost = (r.personal + (state.business ? r.business : 0)) * state.rate, spent = r.bought + r.fees + r.other + cost;
    var income = r.income + (more[y] || 0);
    el.textContent = money({personal: r.personal, business: state.business ? r.business : 0, cost: cost, expenses: spent, trips: r.trips + (more[y] || 0) - (benefit[y] || 0), credits: r.credits + (benefit[y] || 0), income: income, profit: income - spent}[el.dataset.cell]);
  });
}

/* Trip prices the reader changed. They are kept in this browser, each with the price it replaced: once the records
   hold another price, theirs counts again and the kept one is ignored. */
var FIELDS = ['fallback', 'normalized', 'fees'], NAMES = ['cash fallback price', 'normalized cash price', 'fees and copay'], BOX = 'points-report-prices', kept = true, mine = {};
try { mine = JSON.parse(localStorage.getItem(BOX)) || {}; } catch (e) { mine = {}; }
function price(key, i) {
  var was = D.trips[key].was[i], m = mine[key] && mine[key][FIELDS[i]];
  return m && m.was === was && typeof m.now === 'number' && isFinite(m.now) && m.now >= 0 && m.now !== was ? m.now : was;
}
function changed(key, i) { return price(key, i) !== D.trips[key].was[i]; }
function touched(key) { return changed(key, 0) || changed(key, 1) || changed(key, 2); }
function avoided(key) { var p = price(key, 0); return !changed(key, 0) && !changed(key, 2) ? D.trips[key].cash : p === null ? null : p - (price(key, 2) || 0); }
function extra(key) { return (avoided(key) || 0) - (D.trips[key].cash || 0); }
/* the part of a trip that a card gave for its annual fee: a benefit of the card, not cash avoided */
function byCard(key, cash) { return Math.max(0, cash || 0) * D.trips[key].byCard; }
function own(key) { return (avoided(key) || 0) - byCard(key, avoided(key)); }
function keep(key, i, value) {
  var was = D.trips[key].was[i];
  mine[key] = mine[key] || {};
  if (value === null || value === was) delete mine[key][FIELDS[i]]; else mine[key][FIELDS[i]] = {now: value, was: was};
  if (!Object.keys(mine[key]).length) delete mine[key];
  try { localStorage.setItem(BOX, JSON.stringify(mine)); kept = true; } catch (e) { kept = false; }
}
function inputs(row) {
  all('[data-price]', row).forEach(function (el) { var v = price(row.dataset.trip, FIELDS.indexOf(el.dataset.price)); el.value = v === null ? '' : +v.toFixed(2); });
}
function prices() {
  var total = 0, any = Object.keys(D.trips).filter(touched), noPrice = 0;
  all('#redeemTable [data-trip]').forEach(function (row) {
    var key = row.dataset.trip, t = D.trips[key], normal = price(key, 1), net = normal === null ? null : normal - (price(key, 2) || 0), on = touched(key), cash = avoided(key);
    var out = {cash: cash === null ? '—' : money(t.byCard === 1 ? cash : own(key)), card: money(byCard(key, cash)), cpp: net !== null && t.points ? (100 * net / t.points).toFixed(2) : '—', value: net === null ? '—' : money(net - t.cost)};
    all('[data-out]', row).forEach(function (el) { el.textContent = out[el.dataset.out]; });
    all('[data-price]', row).forEach(function (el) { var c = changed(key, FIELDS.indexOf(el.dataset.price)); up(el, 'label').className = c ? 'mine' : ''; up(el, 'label').querySelector('small').hidden = !c; });
    row.querySelector('.mine:not(label)').hidden = !on;
    row.querySelector('[data-back]').hidden = !on;
    if (!row.classList.contains('earlier')) total += own(key);
  });
  all('#redeemTable [data-sum]').forEach(function (el) {
    var sum = 0, row = up(el, 'tbody').nextElementSibling;
    for (; row && !row.classList.contains('rhGroup'); row = row.nextElementSibling) sum += own(row.dataset.trip);
    el.textContent = money(sum);
  });
  if ($('#avoided')) $('#avoided').textContent = money(total);
  for (var k in D.trips) if ((!state.period || D.trips[k].year === state.period) && avoided(k) === null) noPrice++;
  if ($('#unpriced')) $('#unpriced').hidden = !noPrice;
  if ($('#unpriced') && noPrice) $('#unpriced').textContent = noPrice + (noPrice === 1 ? ' trip without a cash price is' : ' trips without a cash price are') + ' not in the income yet.';
  if ($('#changed')) {
    $('#changed').hidden = !any.length;
    $('#changed span').textContent = 'You changed the prices of ' + any.length + (any.length === 1 ? ' trip' : ' trips') + '. ' + (kept ? 'This browser remembers them.' : 'They are kept only until you close this page.');
  }
  awards(); recalc();
}
/* a card's free night covered what its trip cost, so it follows the trip's price */
function night(key, nights) { return Math.max(0, avoided(key) || 0) / nights; }
function awards() {
  all('#overlap [data-used]').forEach(function (el) {
    var x = el.dataset.used.split('|'), n = +x[2];
    D.awards.forEach(function (a) {
      if ((!state.period || a.year === state.period) && (!x[0] || a.card === x[0]) && (!x[1] || a.group === x[1]) && extra(a.trip)) n += x[3] * (night(a.trip, a.nights) - a.used);
    });
    el.textContent = money(n);
    var small = el.nextElementSibling && el.nextElementSibling.querySelector('[data-covered]');
    if (small) small.textContent = (100 - n / small.dataset.covered * 100).toFixed(1);
  });
}
function words() {
  return 'Please save these trip prices in my points records, then build the report again.\n\n' + Object.keys(D.trips).filter(touched).map(function (key) {
    var t = D.trips[key], on = [0, 1, 2].filter(function (i) { return changed(key, i); });
    return t.name + ', booked ' + t.month + ': ' + on.map(function (i) { return NAMES[i] + ' ' + D.symbol + price(key, i).toLocaleString('en-US'); }).join(', ') +
      ' [' + key + on.map(function (i) { return ' ' + FIELDS[i] + '=' + price(key, i); }).join('') + ']';
  }).join('\n');
}
function save() {
  $('#detailsBody').className = '';
  open('Save to my records', '<p>This page cannot write to your records by itself. Copy this text and paste it into the chat where you use the points plugin. ' +
    'It saves your prices, and the next report starts from them.</p><textarea readonly rows="7" aria-label="Your changes"></textarea><p><button type="button" class="back" data-copy>Copy</button></p>');
  $('#detailsBody textarea').value = words();
}
function copy(b) {
  var box = $('#detailsBody textarea'), done = function (ok) { b.textContent = ok ? 'Copied' : 'Press Ctrl or ⌘ and C to copy'; };
  box.focus(); box.select();
  var old = function () { var ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; } done(ok); };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(box.value).then(function () { done(true); }, old); else old();
}
function edges() {
  all('.mxScroll').forEach(function (s) {
    var more = function () { s.classList.toggle('more', s.scrollLeft + s.clientWidth < s.scrollWidth - 4); };
    s.onscroll = more; more();
  });
}
function fill() { all('#redeemTable [data-trip]').forEach(inputs); prices(); }
function draw() {
  var p = state.period, at = '/' + p + '/' + state.view, now = !p || p === last;
  put('year', 'year/' + p); put('wallet', 'wallet' + at); put('inflow', 'inflow' + at); put('overlap', 'overlap' + at); put('redemptions', 'redemptions/' + p);
  if ($('#costRate')) $('#costRate').value = +(state.rate * 100).toFixed(4);
  if ($('#ownBusiness')) $('#ownBusiness').checked = state.business;
  worths($('#redemptions')); fill(); edges(); picked = null;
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
  all('[data-award]', box).forEach(function (el) { var x = el.dataset.award.split('|'); if (D.trips[x[0]] && extra(x[0])) el.textContent = money(night(x[0], x[1])); });
  if (box.showModal) box.showModal(); else box.setAttribute('open', '');
}
function credits(card, group, kind) {
  var rows = D.credits.filter(function (r) { return (!state.period || r.year === state.period) && (!card || r.card === card) && (!group || r.group === group); });
  open([D.cards[card], group].filter(Boolean).join(' · '), (kind === null ? '' : D.why[kind]) + rows.map(function (r) { return r.html; }).join(''));
  $('#detailsBody').className = (card ? 'oneCard' : '') + (state.period ? ' oneYear' : '');
}
function flip(b) { var on = b.getAttribute('aria-expanded') !== 'true'; b.setAttribute('aria-expanded', String(on)); return on; }
document.addEventListener('click', function (e) {
  var b, on, row;
  if ((b = up(e.target, '.flowSide button'))) { picked = picked === b ? null : b; light(up(b, '.flowChart'), picked); }
  else if ((b = up(e.target, '#overlap button[data-card]'))) credits(b.dataset.card, b.dataset.group, b.parentNode.classList.contains('matrixCell') ? b.parentNode.className.replace(/matrixCell|theirs|first/g, '').trim() : null);
  else if ((b = up(e.target, '[data-info]'))) { $('#detailsBody').className = ''; open(D.infos[b.dataset.info].title, D.infos[b.dataset.info].html); }
  else if ((b = up(e.target, '[data-back]'))) {
    row = up(b, '[data-trip]');
    FIELDS.forEach(function (f, i) { keep(row.dataset.trip, i, null); });
    inputs(row); prices(); row.querySelector('[data-price]').focus();
  }
  else if (up(e.target, '[data-save]')) save();
  else if ((b = up(e.target, '[data-copy]'))) copy(b);
  else if ((b = up(e.target, '[data-soon]'))) { state.soon = b.dataset.soon === '1'; dates(); }
  else if ((b = up(e.target, '.rhGroup button'))) {
    on = flip(b);
    for (row = up(b, 'tbody').nextElementSibling; row && !row.classList.contains('rhGroup'); row = row.nextElementSibling) row.hidden = !on;
  }
  else if ((b = up(e.target, '.bookLine'))) b.nextElementSibling.hidden = !flip(b.querySelector('.bookToggle'));
  else if (e.target === $('#details') || up(e.target, '.mxClose')) { if ($('#details').close) $('#details').close(); else $('#details').removeAttribute('open'); }
});
document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && picked) { var c = up(picked, '.flowChart'); picked = null; light(c, null); } });
document.addEventListener('input', function (e) {
  var t = e.target;
  if (!t.dataset.price || !t.validity.valid) return;
  keep(up(t, '[data-trip]').dataset.trip, FIELDS.indexOf(t.dataset.price), t.value === '' ? null : +t.value);
  prices();
});
document.addEventListener('change', function (e) {
  var t = e.target;
  if (t.dataset.price) inputs(up(t, '[data-trip]'));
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
dates(); fill(); mark(); edges();
document.documentElement.className = 'js';
})();
