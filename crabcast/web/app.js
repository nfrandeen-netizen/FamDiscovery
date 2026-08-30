/* Crabcast front end.
   No framework and no build step on purpose: this is a page you might load on
   a phone with one bar of signal at a trailhead, so it stays one HTML file,
   one stylesheet and this. Charts are hand-rolled SVG for the same reason. */

'use strict';

const API = {
  spots: '/api/spots',
  conditions: (id, days) => `/api/conditions/${encodeURIComponent(id)}?days=${days}`,
  leaderboard: (days) => `/api/leaderboard?days=${days}`,
};

const FORECAST_DAYS = 4;
const STORAGE_KEY = 'crabcast.spot';

const VERDICT_COLORS = {
  prime: '#37d67a', good: '#8fd14f', fair: '#f2c744',
  marginal: '#f2954a', poor: '#e8603c', bad: '#d13c3c', unknown: '#64798a',
};

const SAFETY_COLORS = {
  low: '#37d67a', moderate: '#f2c744', high: '#f2703c', extreme: '#e63946',
};

const SVG_NS = 'http://www.w3.org/2000/svg';

/* Remembering the last spot is a convenience. Some embedded and private
   browsing contexts throw on any access to storage, so neither reading nor
   writing it is allowed to take the page down. */
function rememberSpot(id) {
  try { localStorage.setItem(STORAGE_KEY, id); } catch (err) { /* not fatal */ }
}

function rememberedSpot() {
  try { return localStorage.getItem(STORAGE_KEY) || ''; } catch (err) { return ''; }
}

let spotsById = new Map();
let currentRequest = 0;

/* ---------------- small helpers ---------------- */

const $ = (sel) => document.querySelector(sel);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function svg(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    node.setAttribute(key, value);
  }
  return node;
}

/* The API sends Pacific-offset ISO strings. Date parses the offset correctly,
   but every label must be rendered back in Pacific time regardless of where
   the browser thinks it is — somebody planning a trip from out of state
   should not see their own timezone. */
const TZ = 'America/Los_Angeles';

function parseTime(iso) { return new Date(iso); }

function fmtTime(date) {
  return date.toLocaleTimeString('en-US', {
    hour: 'numeric', minute: '2-digit', timeZone: TZ,
  });
}

function fmtDayTime(date) {
  return date.toLocaleString('en-US', {
    weekday: 'short', hour: 'numeric', minute: '2-digit', timeZone: TZ,
  });
}

function fmtDay(date) {
  return date.toLocaleDateString('en-US', { weekday: 'short', timeZone: TZ });
}

function verdictColor(key) { return VERDICT_COLORS[key] || VERDICT_COLORS.unknown; }

function colorForScore(score) {
  if (score >= 80) return VERDICT_COLORS.prime;
  if (score >= 65) return VERDICT_COLORS.good;
  if (score >= 50) return VERDICT_COLORS.fair;
  if (score >= 35) return VERDICT_COLORS.marginal;
  if (score >= 20) return VERDICT_COLORS.poor;
  return VERDICT_COLORS.bad;
}

function show(node, visible) { node.hidden = !visible; }

/* ---------------- boot ---------------- */

async function boot() {
  wireTabs();

  try {
    const data = await fetchJSON(API.spots);
    spotsById = new Map(data.spots.map((s) => [s.id, s]));
    populateSpotSelect(data.spots);
  } catch (err) {
    fail($('#spot-error'), `Could not load the spot list: ${err.message}`);
    show($('#spot-loading'), false);
    return;
  }

  const select = $('#spot-select');
  select.addEventListener('change', () => {
    rememberSpot(select.value);
    location.hash = select.value;
    loadSpot(select.value);
  });

  window.addEventListener('hashchange', () => {
    const id = location.hash.replace(/^#/, '');
    if (id && spotsById.has(id) && id !== select.value) {
      select.value = id;
      loadSpot(id);
    }
  });

  const initial = location.hash.replace(/^#/, '') || rememberedSpot();
  const chosen = spotsById.has(initial) ? initial : select.value;
  select.value = chosen;
  loadSpot(chosen);
}

async function fetchJSON(url) {
  const response = await fetch(url);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && (body.error || body.detail);
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return body;
}

function fail(node, message) {
  node.textContent = message;
  show(node, true);
}

function wireTabs() {
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((t) => t.classList.remove('is-active'));
      tab.classList.add('is-active');
      const view = tab.dataset.view;
      show($('#view-spot'), view === 'spot');
      show($('#view-board'), view === 'board');
      if (view === 'board') loadBoard();
    });
  });
}

function populateSpotSelect(spots) {
  const select = $('#spot-select');
  select.innerHTML = '';
  let county = null;
  let group = null;
  for (const spot of spots) {
    if (spot.county !== county) {
      county = spot.county;
      group = el('optgroup');
      group.label = `${county} County`;
      select.appendChild(group);
    }
    const option = el('option', null, `${spot.name} — ${spot.shore_type_label}`);
    option.value = spot.id;
    group.appendChild(option);
  }
}

/* ---------------- single spot ---------------- */

async function loadSpot(spotId) {
  const token = ++currentRequest;
  show($('#spot-content'), false);
  show($('#spot-error'), false);
  show($('#spot-loading'), true);

  let data;
  try {
    data = await fetchJSON(API.conditions(spotId, FORECAST_DAYS));
  } catch (err) {
    if (token !== currentRequest) return;
    show($('#spot-loading'), false);
    fail($('#spot-error'), `Could not load conditions: ${err.message}`);
    return;
  }
  if (token !== currentRequest) return;

  show($('#spot-loading'), false);
  show($('#demo-banner'), Boolean(data.demo));
  renderSpot(data);
  show($('#spot-content'), true);
}

function renderSpot(data) {
  renderSafety(data.current.safety);
  renderVerdict(data);
  renderNow(data);
  renderFactors(data.current.factors);
  renderTide(data);
  renderHourly(data);
  renderWindows(data.windows);
  renderSpotNotes(data.spot);
  renderRegulations(data.regulations);
  renderSources(data.sources);
}

function renderSafety(safety) {
  const banner = $('#safety-banner');
  banner.dataset.level = safety.level;
  $('#safety-label').textContent = `Safety: ${safety.label}`;
  $('#safety-advice').textContent = safety.advice;

  const list = $('#safety-reasons');
  list.innerHTML = '';
  for (const reason of safety.reasons) list.appendChild(el('li', null, reason));
}

function renderVerdict(data) {
  const current = data.current;
  const score = current.score;

  const circumference = 2 * Math.PI * 52;
  const arc = $('#dial-arc');
  arc.setAttribute('stroke-dasharray', circumference.toFixed(1));
  arc.setAttribute(
    'stroke-dashoffset',
    (circumference * (1 - Math.max(0, Math.min(100, score)) / 100)).toFixed(1)
  );
  arc.setAttribute('stroke', verdictColor(current.verdict));

  $('#dial-score').textContent = Math.round(score);
  $('#verdict-label').textContent = current.verdict_label;
  $('#verdict-label').style.color = verdictColor(current.verdict);
  $('#verdict-advice').textContent = current.verdict_advice;

  const parts = [`Scored ${fmtDayTime(parseTime(data.generated_at))} for ${data.spot.name}`];
  if (current.limited_by_safety) {
    parts.push(`capped by safety from ${Math.round(current.raw_score)}`);
  }
  if (current.coverage < 0.999) {
    parts.push(`${Math.round(current.coverage * 100)}% of factors had data`);
  }
  $('#verdict-meta').textContent = parts.join(' · ');
}

function stat(label, value, note) {
  const box = el('div', 'stat');
  box.appendChild(el('div', 'stat-label', label));
  box.appendChild(el('div', 'stat-value', value));
  if (note) box.appendChild(el('div', 'stat-note', note));
  return box;
}

function renderNow(data) {
  const detail = data.current_detail;
  const grid = $('#now-grid');
  grid.innerHTML = '';

  const surf = detail.effective_surf_ft;
  const offshore = detail.wave_height_ft;
  const surfNote =
    surf !== null && offshore !== null && Math.abs(surf - offshore) > 0.3
      ? `${offshore.toFixed(1)} ft offshore, sheltered here`
      : 'at the spot';
  grid.appendChild(stat('Surf', surf === null ? '—' : `${surf.toFixed(1)} ft`, surfNote));

  grid.appendChild(stat(
    'Swell',
    detail.swell_period_s === null ? '—' : `${Math.round(detail.swell_period_s)} s`,
    detail.swell_direction ? `from the ${detail.swell_direction}` : null
  ));

  grid.appendChild(stat(
    'Wind',
    detail.wind_speed_mph === null ? '—' : `${Math.round(detail.wind_speed_mph)} mph`,
    [detail.wind_direction, detail.wind_gust_mph ? `gusting ${Math.round(detail.wind_gust_mph)}` : null]
      .filter(Boolean).join(' · ') || null
  ));

  grid.appendChild(stat(
    'Water',
    detail.water_temp_f === null ? '—' : `${Math.round(detail.water_temp_f)}°F`,
    detail.air_temp_f === null ? null : `air ${Math.round(detail.air_temp_f)}°F`
  ));

  if (detail.tide) {
    const tide = detail.tide;
    const next = tide.next_event;
    const note = next
      ? `${next.kind === 'H' ? 'High' : 'Low'} ${next.height_ft.toFixed(1)} ft at ${fmtTime(parseTime(next.time))}`
      : null;
    grid.appendChild(stat('Tide', `${tide.height_ft.toFixed(1)} ft`, `${tide.direction} · ${note || ''}`));
  }

  grid.appendChild(stat(
    'Light',
    { night: 'Dark', twilight: 'Twilight', low_sun: 'Low sun', day: 'Daylight' }[detail.light] || '—',
    `${data.moon.phase}, ${Math.round(data.moon.illumination * 100)}% lit`
  ));

  const sources = new Set(Object.values(detail.provenance || {}));
  $('#now-provenance').textContent = sources.size
    ? `Observations from ${[...sources].join(', ')}.`
    : '';
}

function renderFactors(factors) {
  const host = $('#factors');
  host.innerHTML = '';

  for (const factor of factors) {
    const row = el('div', 'factor' + (factor.available ? '' : ' is-unavailable'));

    const head = el('div', 'factor-head');
    head.appendChild(el('span', 'factor-name', factor.label));
    head.appendChild(el('span', 'factor-score',
      factor.available ? `${Math.round(factor.score)}` : 'no data'));
    row.appendChild(head);

    // The track's width encodes the factor's weight, so a wide bar is a factor
    // that actually moves the score. The fill inside it is the sub-score.
    const bar = el('div', 'factor-bar');
    const track = el('div', 'factor-track');
    track.style.width = `${Math.max(6, factor.weight * 100 * 2.6)}%`;
    const fill = el('div', 'factor-fill');
    fill.style.width = factor.available ? `${factor.score}%` : '0%';
    fill.style.background = factor.available ? colorForScore(factor.score) : 'transparent';
    track.appendChild(fill);
    bar.appendChild(track);
    row.appendChild(bar);

    row.appendChild(el('div', 'factor-summary', factor.summary));
    host.appendChild(row);
  }
}

/* ---------------- charts ---------------- */

/* Both charts share an x-axis: hours since the first point, at a fixed pixel
   width per hour, inside a horizontally scrolling container. */
const HOUR_PX = 13;
const NIGHT_FILL = 'rgba(10, 22, 34, 0.62)';

function nightBands(sunDays, start, end) {
  /* Turn per-day sun events into [from, to] dark spans clipped to the chart
     range. Dusk of one day to dawn of the next is one continuous band. */
  const bands = [];
  const days = (sunDays || []).filter((d) => d.dusk && d.dawn);
  for (let i = 0; i < days.length; i += 1) {
    const dusk = parseTime(days[i].dusk);
    const nextDawn = days[i + 1] ? parseTime(days[i + 1].dawn) : end;
    if (nextDawn > start && dusk < end) {
      bands.push([new Date(Math.max(dusk, start)), new Date(Math.min(nextDawn, end))]);
    }
  }
  // The dark hours before the first dusk in range.
  if (days.length) {
    const firstDawn = parseTime(days[0].dawn);
    if (firstDawn > start) bands.push([start, new Date(Math.min(firstDawn, end))]);
  }
  return bands;
}

function drawNight(group, bands, xOf, height) {
  for (const [from, to] of bands) {
    const x0 = xOf(from);
    const x1 = xOf(to);
    if (x1 <= x0) continue;
    group.appendChild(svg('rect', {
      x: x0, y: 0, width: x1 - x0, height, fill: NIGHT_FILL,
    }));
  }
}

function drawDayTicks(group, start, end, xOf, height) {
  const cursor = new Date(start);
  cursor.setMinutes(0, 0, 0);
  while (cursor <= end) {
    const hour = Number(cursor.toLocaleString('en-US', { hour: 'numeric', hour12: false, timeZone: TZ }));
    if (hour === 0) {
      const x = xOf(cursor);
      group.appendChild(svg('line', {
        x1: x, y1: 0, x2: x, y2: height, stroke: '#24384a', 'stroke-width': 1,
      }));
      const label = svg('text', {
        x: x + 5, y: 12, fill: '#64798a', 'font-size': 10,
      });
      label.textContent = fmtDay(cursor);
      group.appendChild(label);
    }
    cursor.setHours(cursor.getHours() + 1);
  }
}

function renderTide(data) {
  const host = $('#tide-chart');
  host.innerHTML = '';

  const curve = (data.tides.curve || []).map((p) => ({
    time: parseTime(p.time), height: p.height_ft,
  }));

  const note = $('#tide-station-note');
  const stationText = `Predictions from NOAA station ${data.tides.station} (${data.tides.station_name}).`;
  note.textContent = data.tides.is_reference
    ? `${stationText} This is the nearest reference station, not the spot itself — expect the timing to drift by tens of minutes.`
    : stationText;

  if (!curve.length) {
    host.appendChild(el('p', 'empty', 'No tide predictions available for this station right now.'));
    $('#tide-events').innerHTML = '';
    return;
  }

  const start = curve[0].time;
  const end = curve[curve.length - 1].time;
  const hours = Math.max(1, (end - start) / 3600000);
  const width = Math.max(320, hours * HOUR_PX);
  const height = 170;
  const pad = { top: 16, bottom: 22, left: 34, right: 10 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const heights = curve.map((p) => p.height);
  const lo = Math.min(...heights) - 0.5;
  const hi = Math.max(...heights) + 0.5;

  const xOf = (t) => pad.left + ((t - start) / (end - start)) * plotW;
  const yOf = (h) => pad.top + plotH - ((h - lo) / (hi - lo)) * plotH;

  const chart = svg('svg', {
    width, height, viewBox: `0 0 ${width} ${height}`, role: 'img',
    'aria-label': 'Predicted tide height over the forecast period',
  });

  // xOf and yOf already return absolute chart coordinates, so the background
  // layer is drawn untransformed and simply sits underneath everything else.
  const bg = svg('g', {});
  drawNight(bg, nightBands(data.sun_days, start, end), xOf, height);
  drawDayTicks(bg, start, end, xOf, height);
  chart.appendChild(bg);

  // Horizontal reference lines at whole feet.
  for (let h = Math.ceil(lo); h <= Math.floor(hi); h += 1) {
    const y = yOf(h);
    chart.appendChild(svg('line', {
      x1: pad.left, y1: y, x2: width - pad.right, y2: y,
      stroke: '#1a2c3b', 'stroke-width': 1,
    }));
    const label = svg('text', { x: 4, y: y + 3.5, fill: '#64798a', 'font-size': 9 });
    label.textContent = `${h}′`;
    chart.appendChild(label);
  }

  const linePoints = curve.map((p) => `${xOf(p.time).toFixed(1)},${yOf(p.height).toFixed(1)}`);
  const areaPath =
    `M${xOf(curve[0].time).toFixed(1)},${(pad.top + plotH).toFixed(1)} ` +
    `L${linePoints.join(' L')} ` +
    `L${xOf(end).toFixed(1)},${(pad.top + plotH).toFixed(1)} Z`;

  chart.appendChild(svg('path', { d: areaPath, fill: 'rgba(53, 200, 216, 0.16)' }));
  chart.appendChild(svg('polyline', {
    points: linePoints.join(' '), fill: 'none',
    stroke: '#35c8d8', 'stroke-width': 2, 'stroke-linejoin': 'round',
  }));

  // "Now" marker.
  const now = parseTime(data.generated_at);
  if (now >= start && now <= end) {
    const x = xOf(now);
    chart.appendChild(svg('line', {
      x1: x, y1: pad.top - 6, x2: x, y2: pad.top + plotH,
      stroke: '#f2c744', 'stroke-width': 1.5, 'stroke-dasharray': '3 3',
    }));
    const label = svg('text', { x: x + 4, y: pad.top - 8, fill: '#f2c744', 'font-size': 9 });
    label.textContent = 'now';
    chart.appendChild(label);
  }

  // High/low dots.
  for (const event of data.tides.events || []) {
    const time = parseTime(event.time);
    if (time < start || time > end) continue;
    chart.appendChild(svg('circle', {
      cx: xOf(time), cy: yOf(event.height_ft), r: 3,
      fill: event.kind === 'H' ? '#35c8d8' : '#7fa8c4',
    }));
  }

  host.appendChild(chart);

  // Pills for the next few turns.
  const pills = $('#tide-events');
  pills.innerHTML = '';
  const upcoming = (data.tides.events || [])
    .map((e) => ({ ...e, date: parseTime(e.time) }))
    .filter((e) => e.date >= now)
    .slice(0, 8);
  for (const event of upcoming) {
    const pill = el('span', `tide-pill${event.kind === 'L' ? ' low' : ''}`);
    pill.appendChild(el('b', null, event.kind === 'H' ? 'High' : 'Low'));
    pill.appendChild(document.createTextNode(
      ` ${event.height_ft.toFixed(1)}′ · ${fmtDayTime(event.date)}`
    ));
    pills.appendChild(pill);
  }
}

function renderHourly(data) {
  const host = $('#hourly-chart');
  host.innerHTML = '';

  const points = (data.hourly || []).map((h) => ({
    time: parseTime(h.time),
    score: h.score,
    verdict: h.verdict,
    safety: h.safety.level,
  }));

  if (!points.length) {
    host.appendChild(el('p', 'empty', 'No hourly forecast available for this spot.'));
    return;
  }

  const start = points[0].time;
  const end = points[points.length - 1].time;
  const width = Math.max(320, points.length * HOUR_PX);
  const height = 150;
  const pad = { top: 16, bottom: 20 };
  const plotH = height - pad.top - pad.bottom;
  const xOf = (t) => ((t - start) / Math.max(1, end - start)) * (width - HOUR_PX);

  const chart = svg('svg', {
    width, height, viewBox: `0 0 ${width} ${height}`, role: 'img',
    'aria-label': 'Hourly conditions score for the next few days',
  });

  // Hatch pattern marks hours the safety model rates dangerous.
  const defs = svg('defs', {});
  const pattern = svg('pattern', {
    id: 'danger-hatch', width: 5, height: 5,
    patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)',
  });
  pattern.appendChild(svg('rect', { width: 5, height: 5, fill: '#2b1113' }));
  pattern.appendChild(svg('line', { x1: 0, y1: 0, x2: 0, y2: 5, stroke: '#e63946', 'stroke-width': 2 }));
  defs.appendChild(pattern);
  chart.appendChild(defs);

  const bg = svg('g', {});
  drawNight(bg, nightBands(data.sun_days, start, end), xOf, height);
  drawDayTicks(bg, start, end, xOf, height);
  chart.appendChild(bg);

  for (const point of points) {
    const barHeight = Math.max(2, (point.score / 100) * plotH);
    const dangerous = point.safety === 'high' || point.safety === 'extreme';
    chart.appendChild(svg('rect', {
      x: xOf(point.time) + 1.5,
      y: pad.top + plotH - barHeight,
      width: HOUR_PX - 3,
      height: barHeight,
      rx: 2,
      fill: dangerous ? 'url(#danger-hatch)' : verdictColor(point.verdict),
      opacity: dangerous ? 1 : 0.92,
    }));
  }

  // Baseline plus the 65 "good" threshold, so the eye has something to read against.
  chart.appendChild(svg('line', {
    x1: 0, y1: pad.top + plotH, x2: width, y2: pad.top + plotH,
    stroke: '#24384a', 'stroke-width': 1,
  }));
  const goodY = pad.top + plotH - (65 / 100) * plotH;
  chart.appendChild(svg('line', {
    x1: 0, y1: goodY, x2: width, y2: goodY,
    stroke: '#8fd14f', 'stroke-width': 1, 'stroke-dasharray': '4 4', opacity: 0.5,
  }));

  host.appendChild(chart);

  const legend = $('#hourly-legend');
  legend.innerHTML = '';
  const entries = [
    ['Prime', VERDICT_COLORS.prime], ['Good', VERDICT_COLORS.good],
    ['Fair', VERDICT_COLORS.fair], ['Marginal', VERDICT_COLORS.marginal],
    ['Poor', VERDICT_COLORS.poor],
  ];
  for (const [label, color] of entries) {
    const item = el('span');
    const swatch = el('span', 'swatch');
    swatch.style.background = color;
    item.appendChild(swatch);
    item.appendChild(document.createTextNode(label));
    legend.appendChild(item);
  }
  const danger = el('span');
  const hatch = el('span', 'swatch');
  hatch.style.background =
    'repeating-linear-gradient(45deg, #e63946 0 2px, #2b1113 2px 5px)';
  danger.appendChild(hatch);
  danger.appendChild(document.createTextNode('Rated dangerous'));
  legend.appendChild(danger);
}

function renderWindows(windows) {
  const host = $('#windows');
  host.innerHTML = '';

  if (!windows || !windows.length) {
    host.appendChild(el('p', 'empty',
      'Nothing in the next few days clears the bar. Check back after the swell drops.'));
    return;
  }

  for (const window of windows) {
    const row = el('div', 'window');

    const badge = el('div', 'window-score', String(Math.round(window.peak_score)));
    badge.style.background = colorForScore(window.peak_score);
    row.appendChild(badge);

    const body = el('div', 'window-body');
    const start = parseTime(window.start);
    const end = parseTime(window.end);

    const when = el('div', 'window-when');
    when.textContent = `${fmtDayTime(start)} – ${fmtTime(end)}`;
    if (window.safety_level === 'moderate' || window.safety_level === 'high') {
      const flag = el('span', `window-flag flag-${window.safety_level}`,
        window.safety_level === 'high' ? 'dangerous' : 'caution');
      when.appendChild(flag);
    }
    body.appendChild(when);

    body.appendChild(el('div', 'window-detail',
      `${window.hours} h · best around ${fmtTime(parseTime(window.peak_time))} · ${window.summary}`));

    row.appendChild(body);
    host.appendChild(row);
  }
}

function renderSpotNotes(spot) {
  $('#spot-notes').textContent = spot.notes || '';
  $('#spot-access').textContent = spot.access ? `Access: ${spot.access}` : '';

  const list = $('#spot-warnings');
  list.innerHTML = '';
  for (const warning of spot.warnings || []) list.appendChild(el('li', null, warning));
}

function renderRegulations(regs) {
  const host = $('#regulations');
  host.innerHTML = '';

  const zone = el('p', 'card-sub',
    `${regs.county} County · ${regs.zone.name} (${regs.zone.bounds})`);
  host.appendChild(zone);

  // What you are actually going to catch here, before the rules for it.
  if (regs.shore_target_label) {
    host.appendChild(el('p', 'reg-target', regs.shore_target_label));
  }

  for (const species of regs.species) {
    const status = regs.season[species.key];
    const block = el('div', 'reg-block');

    const title = el('div', 'reg-title');
    title.appendChild(el('span', null, species.name));
    const badge = el('span',
      `reg-status ${status.in_normal_season ? 'reg-open' : 'reg-closed'}`,
      status.in_normal_season ? 'in season' : 'out of season');
    title.appendChild(badge);
    block.appendChild(title);

    block.appendChild(el('p', 'reg-text',
      `${species.daily_limit} · minimum ${species.minimum_size}.`));
    block.appendChild(el('p', 'reg-text', status.message));
    host.appendChild(block);
  }

  host.appendChild(el('p', 'reg-text', regs.gear_note));
  host.appendChild(el('p', 'reg-text', regs.licence));

  const verify = el('div', 'reg-verify', regs.verify);
  host.appendChild(verify);

  const links = el('div', 'reg-links');
  const linkLabels = {
    cdfw_crab: 'CDFW crab rules',
    cdfw_entanglement: 'Trap restrictions',
    cdph_biotoxin: 'Health advisories',
    cdfw_mpa: 'Protected areas',
    buy_licence: 'Buy a licence',
  };
  for (const [key, label] of Object.entries(linkLabels)) {
    if (!regs.links[key]) continue;
    const link = el('a', null, label);
    link.href = regs.links[key];
    link.target = '_blank';
    link.rel = 'noopener';
    links.appendChild(link);
  }
  host.appendChild(links);
}

function renderSources(sources) {
  const host = $('#sources');
  host.innerHTML = '';
  for (const source of sources || []) {
    const row = el('li');
    const dot = el('span', `source-dot ${source.ok ? 'source-ok' : 'source-bad'}`);
    row.appendChild(dot);
    let text = source.name;
    if (!source.ok) {
      text += ` — unavailable (${source.detail})`;
    } else if (source.age_minutes !== null && source.age_minutes >= 1) {
      text += ` — cached ${Math.round(source.age_minutes)} min ago`;
    }
    row.appendChild(document.createTextNode(text));
    host.appendChild(row);
  }
}

/* ---------------- leaderboard ---------------- */

let boardLoaded = false;

async function loadBoard(force) {
  if (boardLoaded && !force) return;

  show($('#board-error'), false);
  show($('#board-intro'), false);
  show($('#board-loading'), true);

  let data;
  try {
    data = await fetchJSON(API.leaderboard(2));
  } catch (err) {
    show($('#board-loading'), false);
    fail($('#board-error'), `Could not score the coast: ${err.message}`);
    return;
  }

  show($('#board-loading'), false);
  show($('#board-intro'), true);
  show($('#demo-banner'), Boolean(data.demo));
  renderBoard(data.results);
  boardLoaded = true;
}

function renderBoard(results) {
  const host = $('#board');
  host.innerHTML = '';

  if (!results.length) {
    host.appendChild(el('p', 'empty', 'No spots could be scored right now.'));
    return;
  }

  // Dangerous spots sink to the bottom no matter how they would otherwise fish.
  const ordered = [...results].sort((a, b) => {
    const rank = { low: 0, moderate: 0, high: 1, extreme: 2 };
    const safetyDelta = rank[a.rating.safety.level] - rank[b.rating.safety.level];
    if (safetyDelta !== 0) return safetyDelta;
    return b.rating.score - a.rating.score;
  });

  for (const entry of ordered) {
    const row = el('button', 'board-row');
    row.type = 'button';

    const badge = el('div', 'board-score', String(Math.round(entry.rating.score)));
    badge.style.background = verdictColor(entry.rating.verdict);
    row.appendChild(badge);

    const body = el('div', 'board-body');
    body.appendChild(el('div', 'board-name', entry.spot.name));

    const sub = el('div', 'board-sub');
    sub.textContent = `${entry.spot.county} County · ${entry.rating.verdict_label} · safety: ${entry.rating.safety.label}`;
    body.appendChild(sub);

    body.appendChild(el('div', 'board-sub', entry.headline));

    if (entry.best_window) {
      const w = entry.best_window;
      // On a spot that is unfishable right now this is the useful line on
      // the card: not "go here", but "this is when it comes good".
      body.appendChild(el('div', 'board-window',
        `Next good window: ${fmtDayTime(parseTime(w.start))} – ${fmtTime(parseTime(w.end))} (${Math.round(w.peak_score)})`));
    }

    row.appendChild(body);
    row.addEventListener('click', () => {
      const select = $('#spot-select');
      select.value = entry.spot.id;
      rememberSpot(entry.spot.id);
      location.hash = entry.spot.id;
      document.querySelector('.tab[data-view="spot"]').click();
      loadSpot(entry.spot.id);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });

    host.appendChild(row);
  }
}

boot();
