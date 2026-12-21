/* NES Map Toolkit Studio -- the front end.
 *
 * WHAT THIS FILE IS ALLOWED TO DECIDE: nothing about the engine. Every rule --
 * what a legal map is, which routes must walk, what fits in a bank, whether a
 * save may be promoted -- lives in the Python session, and this file draws its
 * answers and sends it gestures. That is why the whole editing workflow can be
 * tested without a browser, and why there is one implementation of the rules.
 *
 * WHAT IT DOES DECIDE: pixels. Rasterising metatiles from indexed artwork,
 * integer scaling with no smoothing, cursor-centred zoom, pointer-to-cell
 * conversion, and the preview of a gesture before it is committed.
 *
 * No framework, no bundler, no network. One file, sectioned.
 */
'use strict';

const TOKEN = window.STUDIO_TOKEN;
const TILE_PX = 8, MT_PX = 16;
const ZOOMS = [1, 2, 3, 4, 6, 8];

/* The NES screen in metatiles comes from the engine's mirrored limits, served
 * in the snapshot. These are only the fallback for the first paint. */
let VIEW_W = 16, VIEW_H = 15;

const OVERLAY_DEFS = [
  ['collision',   'collision',   'which terrain blocks the player'],
  ['spawn',       'spawn',       "the player's start"],
  ['entrances',   'entrances',   'cells other maps arrive at'],
  ['transitions', 'exits',       'transition triggers'],
  ['npcs',        'NPCs',        'authored NPCs'],
  ['landmarks',   'landmarks',   'editor-only landmarks'],
  ['routes',      'routes',      'declared required routes (terrain-only)'],
  ['viewport',    'NES screen',  'the draggable 16x15 initial view'],
];

const HELP = `Tools            1 pencil · 2 rectangle · 3 fill · 4 pick · 5 select
Paint            left-drag.  Right-click picks up the brush under it.
Fill             click a cell -- it floods from THERE, four-connected.
Select           drag a box, then Ctrl+C.  Ctrl+V previews, click places.
Cancel           Escape cancels a preview or a selection.
Undo / redo      Ctrl+Z / Ctrl+Y.  One gesture is one step, artwork included.
Pan              middle-drag, or hold Space and drag, or the scrollbars.
Zoom             Ctrl+wheel, at the cursor.  F fits the map.  N native scale.
Grid             G.
Save             Ctrl+S.  A refused save writes nothing and keeps your edits.
NES screen       SHIFT-drag the dashed outline to move the initial view.
                 It takes Shift so the outline cannot swallow a brush stroke
                 that merely crosses it. The origin snaps to an even cell,
                 which the attribute grid requires.

Overlays
${OVERLAY_DEFS.map(([, l, m]) => `  ${l.padEnd(12)} ${m}`).join('\n')}

Route checks are TERRAIN-ONLY: a solid NPC standing in a one-tile gap can
still block a route in play, and the overlay cannot see that.`;

/* ===================================================== state and transport */

const S = {
  state: null,          // the last snapshot from the server
  ts: null,             // the tileset snapshot
  routes: [],
  zoom: 2,
  tool: 'pencil',
  overlays: {spawn: true, transitions: true, landmarks: true, viewport: true},
  grid: true,
  hover: null,          // [x, y]
  selected: null,       // the inspected cell
  drag: null,           // the gesture in progress
  pasting: false,
  pastePreview: null,
  spaceHeld: false,
  busy: false,
  mtCache: new Map(),
  artTool: 'pencil',
  colour: 1,
  tileName: null,
  mtName: null,
};

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

async function api(route, body, opts = {}) {
  /* Every mutation carries the token and the revision it was made against.
   * A 409 means another tab moved the project on; we say so and offer to
   * reload rather than quietly overwriting their work. */
  const post = body !== undefined;
  const payload = post ? Object.assign({}, body) : null;
  if (post && payload.revision === undefined && S.state && !opts.noRevision) {
    payload.revision = S.state.map.revision;
  }
  const res = await fetch('/api/' + route, post ? {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Studio-Token': TOKEN},
    body: JSON.stringify(payload),
  } : {});
  let json;
  try { json = await res.json(); } catch (e) {
    throw new Error(`the service returned ${res.status} with no JSON`);
  }
  if (!res.ok || json.ok === false) {
    const err = new Error(json.error || `HTTP ${res.status}`);
    err.status = res.status;
    err.stale = !!json.stale;
    err.payload = json;
    throw err;
  }
  if (json.state) applyState(json.state);
  return json.data;
}

function applyState(snapshot) {
  const prev = S.state;
  const mapChanged = !prev || prev.map.name !== snapshot.map.name;

  /* A CALL THAT CANNOT CHANGE THE CELLS ASKS FOR A SNAPSHOT WITHOUT THEM --
   * picking a brush should not ship 32 KB of rows back for a 255x128 map. The
   * answer then carries `rows: null`, which means "unchanged", NOT "empty", so
   * the rows already held are carried forward. Replacing the state wholesale
   * here is what left the page with a null grid and no way to draw. If the map
   * changed under such a reply we have nothing to carry forward, so the full
   * state is fetched rather than guessed. */
  if (snapshot.map.rows === null) {
    if (mapChanged || !prev) { refresh(); return; }
    snapshot.map.rows = prev.map.rows;
  }

  S.state = snapshot;
  if (snapshot.viewport) { VIEW_W = snapshot.viewport[0];
                           VIEW_H = snapshot.viewport[1]; }
  if (mapChanged) { S.selected = null; S.mtCache.clear(); }
  renderAll();
}

/* ============================================================ rasterising */

function paletteRGB(index) {
  const p = S.ts && S.ts.palettes[index];
  return p ? p.rgb : [[0, 0, 0], [255, 0, 255], [255, 0, 255], [255, 0, 255]];
}

function tileRows(name) {
  if (!S.ts) return null;
  const t = S.ts.tiles.find((x) => x.name === name);
  return t ? t.rows : null;
}

/* One offscreen canvas per (metatile, zoom), drawn once and blitted. A 255x128
 * map at 8x is 32,640 x 16,384 pixels; rebuilding that per stroke is the
 * difference between an editor that paints and one that stutters. */
function metatileCanvas(mtName, zoom) {
  const key = mtName + '@' + zoom;
  const hit = S.mtCache.get(key);
  if (hit) return hit;
  const mt = S.ts && S.ts.metatiles.find((m) => m.name === mtName);
  const c = document.createElement('canvas');
  c.width = MT_PX * zoom; c.height = MT_PX * zoom;
  const g = c.getContext('2d');
  g.imageSmoothingEnabled = false;
  if (!mt) {
    g.fillStyle = '#800080';
    g.fillRect(0, 0, c.width, c.height);
    S.mtCache.set(key, c);
    return c;
  }
  const rgb = paletteRGB(mt.palette);
  for (let q = 0; q < 4; q++) {
    const rows = tileRows(mt.tiles[q]);
    const ox = (q & 1) * TILE_PX, oy = (q >> 1) * TILE_PX;
    for (let y = 0; y < TILE_PX; y++) {
      const row = rows ? rows[y] : '........';
      for (let x = 0; x < TILE_PX; x++) {
        const ch = row[x];
        const i = (ch === '.' || ch === '0') ? 0 : (ch.charCodeAt(0) - 48);
        const [r, gg, b] = rgb[i] || [255, 0, 255];
        g.fillStyle = `rgb(${r},${gg},${b})`;
        g.fillRect((ox + x) * zoom, (oy + y) * zoom, zoom, zoom);
      }
    }
  }
  S.mtCache.set(key, c);
  return c;
}

/* ============================================================== the canvas */

const wrap = $('canvasWrap');
const canvas = $('mapCanvas');
const ctx = canvas.getContext('2d');

function cellPx() { return MT_PX * S.zoom; }

/* Pointer -> cell. Goes through the element rectangle AND the scroll offset,
 * which is the pair of mistakes a naive conversion makes -- it is correct
 * after scrolling, after zooming and after a resize. */
function cellAt(ev) {
  const r = canvas.getBoundingClientRect();
  const px = cellPx();
  return [Math.floor((ev.clientX - r.left) / px),
          Math.floor((ev.clientY - r.top) / px)];
}

function inBounds(x, y) {
  const m = S.state && S.state.map;
  return !!m && x >= 0 && y >= 0 && x < m.width && y < m.height;
}

function clampCell(x, y) {
  const m = S.state.map;
  return [Math.min(Math.max(x, 0), m.width - 1),
          Math.min(Math.max(y, 0), m.height - 1)];
}

function drawMap() {
  const st = S.state;
  if (!st || !S.ts) return;
  const m = st.map, px = cellPx();
  canvas.width = m.width * px;
  canvas.height = m.height * px;
  ctx.imageSmoothingEnabled = false;
  for (let y = 0; y < m.height; y++) {
    const row = m.rows[y];
    for (let x = 0; x < m.width; x++) {
      const name = m.legend[row[x]];
      ctx.drawImage(metatileCanvas(name || '\u0000missing', S.zoom),
                    x * px, y * px);
    }
  }
  if (S.grid && px >= 24) {
    ctx.strokeStyle = 'rgba(255,255,255,.12)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = 0; x <= m.width; x++) {
      ctx.moveTo(x * px + .5, 0); ctx.lineTo(x * px + .5, canvas.height);
    }
    for (let y = 0; y <= m.height; y++) {
      ctx.moveTo(0, y * px + .5); ctx.lineTo(canvas.width, y * px + .5);
    }
    ctx.stroke();
  }
  drawOverlays();
  drawPending();
}

function markCell(x, y, colour, label, width) {
  const px = cellPx();
  ctx.strokeStyle = colour;
  ctx.lineWidth = width || 2;
  ctx.strokeRect(x * px + 1.5, y * px + 1.5, px - 3, px - 3);
  if (px >= 18 && label) {
    ctx.fillStyle = colour;
    ctx.font = '9px ' + getComputedStyle(document.body).fontFamily;
    ctx.fillText(label[0], x * px + 3, y * px + 11);
  }
}

function drawOverlays() {
  const m = S.state.map, px = cellPx(), o = S.overlays;
  /* COLLISION IS A WASH, NOT AN OUTLINE. An outline per blocked cell turned
   * the river and every tree into a wall of boxes and hid the artwork
   * underneath -- and the artwork is what the author is judging. A translucent
   * fill says the same thing and still lets the picture through. */
  if (o.collision && S.ts) {
    const byName = new Map(S.ts.metatiles.map((t) => [t.name, t]));
    const tint = {solid: 'rgba(239,95,95,.30)', boundary: 'rgba(239,95,95,.45)',
                  water: 'rgba(64,128,255,.28)'};
    for (let y = 0; y < m.height; y++) {
      for (let x = 0; x < m.width; x++) {
        const mt = byName.get(m.legend[m.rows[y][x]]);
        const c = mt && tint[mt.collision];
        if (!c) continue;
        ctx.fillStyle = c;
        ctx.fillRect(x * px, y * px, px, px);
      }
    }
  }
  if (o.spawn && m.spawn) markCell(m.spawn[0], m.spawn[1], '#4ec98a', 'S');
  if (o.transitions) {
    m.transitions.forEach((t) => t.at &&
      markCell(t.at[0], t.at[1], '#e0d03c', (t.to || '?')[0].toUpperCase()));
  }
  if (o.entrances) {
    m.entrances.forEach((e) => markCell(e.cell[0], e.cell[1], '#4ea1ff', 'E'));
  }
  if (o.npcs) {
    m.npcs.forEach((n) => n.at &&
      markCell(n.at[0], n.at[1], '#d36bd3', (n.name || 'n')[0]));
  }
  if (o.landmarks) {
    Object.entries(m.landmarks).forEach(([k, v]) =>
      markCell(v[0], v[1], '#45d3d3', k[0].toUpperCase()));
  }
  if (o.routes) drawRoutes();
  if (o.viewport) {
    const [vx, vy] = m.init_view || [0, 0];
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 2;
    ctx.strokeRect(vx * px + 1, vy * px + 1, VIEW_W * px - 2, VIEW_H * px - 2);
    ctx.restore();
  }
}

function drawRoutes() {
  const px = cellPx();
  S.routes.forEach((r) => {
    let colour = {required: '#4ec98a', optional: '#9aa4ae',
                  gated: '#e0a33c'}[r.requirement];
    if (r.requirement === 'required' && !r.reachable) colour = '#ef5f5f';
    if (r.path && r.path.length > 1) {
      ctx.save();
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.beginPath();
      r.path.forEach(([x, y], i) => {
        const cx = x * px + px / 2, cy = y * px + px / 2;
        if (i === 0) ctx.moveTo(cx, cy); else ctx.lineTo(cx, cy);
      });
      ctx.stroke();
      ctx.restore();
    }
    markCell(r.to_cell[0], r.to_cell[1], colour, '*');
  });
}

function drawPending() {
  const px = cellPx();
  const sel = S.state.selection;
  if (sel) {
    const [x0, y0, x1, y1] = sel;
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 2;
    ctx.strokeRect(Math.min(x0, x1) * px + 1, Math.min(y0, y1) * px + 1,
                   (Math.abs(x1 - x0) + 1) * px - 2,
                   (Math.abs(y1 - y0) + 1) * px - 2);
    ctx.restore();
  }
  if (S.drag && S.drag.preview) {
    ctx.strokeStyle = '#e0a33c';
    ctx.lineWidth = 2;
    S.drag.preview.forEach(([x, y]) =>
      ctx.strokeRect(x * px + 2, y * px + 2, px - 4, px - 4));
  }
  if (S.pasting && S.state.clip && S.hover) {
    ctx.strokeStyle = '#e0a33c';
    ctx.lineWidth = 2;
    ctx.strokeRect(S.hover[0] * px, S.hover[1] * px,
                   S.state.clip.width * px, S.state.clip.height * px);
  }
  /* A preview of the strokes still in flight, so painting feels immediate
   * while the request is on the wire. */
  if (S.drag && S.drag.cells && S.drag.cells.length && S.state.brush) {
    const name = S.state.map.legend[S.state.brush];
    S.drag.cells.forEach(([x, y]) =>
      ctx.drawImage(metatileCanvas(name, S.zoom), x * px, y * px));
  }
}

/* ======================================================== zoom and panning */

function setZoom(z, anchor) {
  const next = Math.min(Math.max(z, ZOOMS[0]), ZOOMS[ZOOMS.length - 1]);
  if (next === S.zoom) return;
  /* CURSOR-CENTRED: the cell under the pointer stays under it. Zooming about
   * the origin slides the thing being looked at off screen, and the author
   * then hunts for it with the scrollbars. */
  let keep = null;
  if (anchor) {
    const r = wrap.getBoundingClientRect();
    keep = {cx: anchor[0], cy: anchor[1],
            dx: anchor[0] * cellPx() - wrap.scrollLeft,
            dy: anchor[1] * cellPx() - wrap.scrollTop};
  }
  S.zoom = next;
  S.mtCache.clear();
  drawMap();
  if (keep) {
    wrap.scrollLeft = Math.max(0, keep.cx * cellPx() - keep.dx);
    wrap.scrollTop = Math.max(0, keep.cy * cellPx() - keep.dy);
  }
  $('zoomChip').textContent = S.zoom + '\u00d7' + (S.zoom === 1 ? ' native' : '');
}

function stepZoom(d, anchor) {
  const i = ZOOMS.indexOf(S.zoom);
  setZoom(ZOOMS[Math.min(Math.max((i < 0 ? 1 : i) + d, 0), ZOOMS.length - 1)],
          anchor);
}

function fitMap() {
  const m = S.state && S.state.map;
  if (!m) return;
  const w = wrap.clientWidth - 4, h = wrap.clientHeight - 4;
  let best = ZOOMS[0];
  ZOOMS.forEach((z) => {
    if (m.width * MT_PX * z <= w && m.height * MT_PX * z <= h) best = z;
  });
  S.zoom = best;
  S.mtCache.clear();
  drawMap();
  wrap.scrollLeft = 0; wrap.scrollTop = 0;
  $('zoomChip').textContent = S.zoom + '\u00d7' + (S.zoom === 1 ? ' native' : '');
  say(`fit map at ${best}\u00d7`);
}

function centreOn(x, y) {
  const px = cellPx();
  wrap.scrollLeft = Math.max(0, (x + .5) * px - wrap.clientWidth / 2);
  wrap.scrollTop = Math.max(0, (y + .5) * px - wrap.clientHeight / 2);
}

/* ============================================================== rendering */

function renderAll() {
  if (!S.state) return;
  renderChrome();
  renderPalette();
  renderInspector();
  renderCapacity();
  renderDiagnostics();
  renderProposal();
  renderHistory();
  renderCoords();
  drawMap();
}

function renderChrome() {
  const st = S.state;
  /* The selector marks WHICH maps have unsaved edits with a dot, because
   * switching no longer discards them and an author needs to see that three
   * periods are waiting rather than one. */
  const edited = st.dirty.maps || [];
  const mapSel = $('mapSel');
  const mapKey = st.maps.map((m) => m.name).join() + '|' + edited.join();
  if (mapSel.dataset.key !== mapKey) {
    mapSel.innerHTML = '';
    st.maps.forEach((m) => mapSel.append(
      new Option(m.name + (edited.includes(m.name) ? '  •' : ''), m.name)));
    mapSel.dataset.key = mapKey;
  }
  mapSel.value = st.map.name;

  const pSel = $('periodSel');
  const key = st.periods.map((p) => p.map).join();
  if (pSel.dataset.key !== key) {
    pSel.innerHTML = '';
    if (!st.periods.length) {
      pSel.append(new Option('(not a period)', ''));
      pSel.disabled = true;
    } else {
      pSel.disabled = false;
      st.periods.forEach((p) => pSel.append(
        new Option(`${p.period}: ${p.map}`, p.map)));
    }
    pSel.dataset.key = key;
  }
  if (st.periods.length) pSel.value = st.map.name;

  const chip = $('stateChip');
  const d = st.dirty;
  const bits = [];
  if (edited.length === 1) bits.push('1 map');
  else if (edited.length > 1) bits.push(`${edited.length} maps`);
  if (d.tileset) bits.push('tileset');
  if (d.art) bits.push('art');
  if (d.legend.length) bits.push(`${d.legend.length} legend`);
  chip.className = 'chip ' + st.state;
  chip.textContent = bits.length ? 'UNSAVED: ' + bits.join(', ')
                                 : st.state.toUpperCase();
  document.title = `${st.map.name}${bits.length ? ' *' : ''} — Studio`;
  $('btnUndo').disabled = !st.history.can_undo;
  $('btnRedo').disabled = !st.history.can_redo;
  if (st.message) say(st.message);
  if (st.external_changes && st.external_changes.length) {
    say(`CHANGED ON DISK outside Studio: ${st.external_changes.join(', ')}` +
        ' — Reopen to pick them up, or save to refuse and keep yours.');
  }
}

function renderPalette() {
  const list = $('paletteList');
  const filter = $('paletteFilter').value.trim().toLowerCase();
  list.innerHTML = '';
  S.state.palette
    .filter((p) => !filter || p.metatile.toLowerCase().includes(filter)
                   || p.terrain.toLowerCase().includes(filter)
                   || p.collision.toLowerCase().includes(filter))
    .forEach((p) => {
      const b = el('button', 'pal-item');
      b.type = 'button';
      b.setAttribute('role', 'option');
      b.setAttribute('aria-selected', p.char === S.state.brush);
      b.title = `${p.metatile} — ${p.collision} / ${p.terrain}`;
      const c = metatileCanvas(p.metatile, 2);
      const img = el('canvas');
      img.width = c.width; img.height = c.height;
      img.getContext('2d').drawImage(c, 0, 0);
      b.append(img);
      const box = el('span');
      box.append(el('div', 'nm', `'${p.char}'  ${p.metatile}`));
      box.append(el('div', 'sub',
                    `${p.collision} / ${p.terrain}  pal ${p.palette}`));
      b.append(box);
      b.onclick = () => api('brush', {char: p.char, rows: false})
                        .then(() => renderPalette());
      list.append(b);
    });

  const prev = $('brushPreview');
  prev.innerHTML = '';
  const name = S.state.map.legend[S.state.brush];
  if (name) {
    const c = metatileCanvas(name, 4);
    const img = el('canvas');
    img.width = c.width; img.height = c.height;
    img.getContext('2d').drawImage(c, 0, 0);
    prev.append(img);
    const mt = S.ts && S.ts.metatiles.find((m) => m.name === name);
    $('brushLabel').textContent =
      `'${S.state.brush}' → ${name}` +
      (mt ? `\n${mt.collision} / ${mt.terrain}` : '');
  }
}

function renderInspector() {
  const box = $('inspector');
  const cell = S.selected || S.hover;
  box.innerHTML = '';
  if (!cell || !inBounds(cell[0], cell[1])) {
    box.append(el('p', 'muted', 'Click a cell to inspect it.'));
    return;
  }
  const [x, y] = cell;
  const m = S.state.map;
  const ch = m.rows[y][x];
  const name = m.legend[ch];
  const mt = S.ts && S.ts.metatiles.find((t) => t.name === name);
  const marks = Object.entries(m.landmarks)
    .filter(([, v]) => v[0] === x && v[1] === y).map(([k]) => k);
  const rows = [
    ['cell', `(${x}, ${y})`],
    ['legend', `'${ch}'`],
    ['metatile', name || '(unresolved)'],
  ];
  if (mt) {
    rows.push(['tiles', mt.tiles.join(', ')]);
    rows.push(['palette', String(mt.palette)]);
    rows.push(['collision', mt.collision]);
    rows.push(['terrain', mt.terrain]);
    const u = mt.usage || {};
    rows.push(['used by', `${u.total_cells || 0} cell(s) in ` +
                          `${(u.maps || []).join(', ') || 'no map'}`]);
    const per = Object.entries(u.periods || {})
      .map(([p, ns]) => `${p}: ${ns.join(', ')}`).join('; ');
    if (per) rows.push(['periods', per]);
  }
  if (marks.length) rows.push(['landmarks', marks.join(', ')]);
  const t = el('table');
  rows.forEach(([k, v]) => {
    const tr = el('tr');
    tr.append(Object.assign(el('th'), {textContent: k}));
    tr.append(Object.assign(el('td'), {textContent: v}));
    t.append(tr);
  });
  box.append(t);
  if (marks.length) {
    const b = el('button', '', `Move ${marks[0]} here…`);
    b.type = 'button';
    b.onclick = () => moveLandmarkFlow(marks[0]);
    box.append(b);
  } else if (Object.keys(m.landmarks).length) {
    const sel = el('select');
    sel.setAttribute('aria-label', 'landmark to move here');
    Object.keys(m.landmarks).forEach((k) => sel.append(new Option(k, k)));
    const b = el('button', '', 'Move here…');
    b.type = 'button';
    b.onclick = () => moveLandmarkFlow(sel.value, [x, y]);
    const r = el('div', 'row tight');
    r.append(sel, b);
    box.append(r);
  }
}

function renderCapacity() {
  const c = S.state.capacity, l = S.state.ledger;
  const pad = (n, w) => String(n).padStart(w);
  $('capacity').textContent =
    `tiles        ${pad(c.tiles.used, 4)} of ${pad(c.tiles.cap, 4)}` +
      `  ${pad(c.tiles.free, 4)} free\n` +
    `metatiles    ${pad(c.metatiles.used, 4)} of ${pad(c.metatiles.cap, 4)}` +
      `  ${pad(c.metatiles.free, 4)} free\n` +
    `bg CHR bytes ${pad(c.background_chr.used, 4)} of ` +
      `${pad(c.background_chr.cap, 4)}  ${pad(c.background_chr.free, 4)} free\n` +
    `\nRESMAP (a separate bank)\n` +
    `map bytes    ${pad(l.used, 4)} of ${pad(l.bank_bytes, 4)}` +
      `  ${pad(l.free, 4)} free\n` +
    `map table    ${pad(l.map_table_bytes, 4)} bytes (2 per map)\n` +
    `\n${c.tiles.why}`;
}

function renderDiagnostics() {
  const ul = $('diagnostics');
  ul.innerHTML = '';
  const f = S.state.findings;
  const errs = f.filter((x) => x.severity === 'error').length;
  const warns = f.filter((x) => x.severity === 'warning').length;
  $('diagCount').textContent = `${errs} error · ${warns} warn`;
  $('diagCount').className = 'chip ' + (errs ? 'failed' : 'saved');
  if (!f.length) { ul.append(el('li', 'info', 'no findings')); return; }
  f.forEach((x) => {
    const li = el('li', x.severity + (x.cell ? ' clickable' : ''));
    li.textContent = `${x.severity[0].toUpperCase()} ${x.code} ` +
      `${x.map || '<set>'}${x.cell ? ` (${x.cell[0]},${x.cell[1]})` : ''}`;
    li.title = x.message;
    if (x.cell || (x.map && x.map !== S.state.map.name)) {
      li.tabIndex = 0;
      const go = async () => {
        if (x.map && x.map !== S.state.map.name) {
          await api('open_map', {map: x.map});
        }
        if (x.cell) {
          S.selected = x.cell;
          centreOn(x.cell[0], x.cell[1]);
          renderInspector();
          drawMap();
        }
        say(`${x.code}: ${x.message}`);
      };
      li.onclick = go;
      li.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    }
    ul.append(li);
  });
}

function renderProposal() {
  const p = S.state.proposal;
  const box = $('proposal');
  if (!p) { box.textContent = 'no proposal loaded'; return; }
  box.innerHTML = '';
  box.append(el('p', '', p.summary || '(no summary)'));
  box.append(el('p', 'muted', `${p.changed} cell(s) would change, ` +
                              `${p.unchanged} already match`));
  const st = el('p', p.staleness.stale ? 'chip failed' : 'chip saved',
                p.staleness.state.toUpperCase());
  box.append(st);
  if (p.staleness.stale) box.append(el('p', 'muted small', p.staleness.message));
}

function renderHistory() {
  const ul = $('history');
  ul.innerHTML = '';
  S.state.history.entries.slice(-20).forEach((h) =>
    ul.append(el('li', 'info', h)));
  ul.scrollTop = ul.scrollHeight;
}

function say(text) { $('message').textContent = text; }

/* ============================================================== gestures */

function pointerCell(ev) {
  const [x, y] = cellAt(ev);
  return inBounds(x, y) ? [x, y] : clampCell(x, y);
}

/* The readout for whatever cell the pointer is over. Called on every move AND
 * after every state change: painting a cell without redrawing this left the
 * bar still naming the terrain that USED to be there, which is a small lie in
 * the one place an author checks what they just did. */
function renderCoords() {
  const m = S.state && S.state.map;
  if (!m || !S.hover) return;
  const [rx, ry] = S.hover;
  if (!inBounds(rx, ry)) {
    $('coords').textContent =
      `(${rx}, ${ry}) outside the ${m.width}\u00d7${m.height} map`;
    return;
  }
  const ch = m.rows[ry][rx];
  const mt = S.ts && S.ts.metatiles.find((t) => t.name === m.legend[ch]);
  const marks = Object.entries(m.landmarks)
    .filter(([, v]) => v[0] === rx && v[1] === ry).map(([k]) => k);
  $('coords').textContent =
    `(${String(rx).padStart(3)}, ${String(ry).padStart(3)})  '${ch}' ` +
    `${m.legend[ch] || '?'}  ${mt ? mt.collision : ''}` +
    (marks.length ? `  [${marks.join(', ')}]` : '');
}

wrap.addEventListener('pointermove', (ev) => {
  S.hover = cellAt(ev);
  renderCoords();
  if (S.drag) continueDrag(ev);
  else if (S.pasting) drawMap();
});

wrap.addEventListener('pointerdown', (ev) => {
  if (ev.button === 1 || S.spaceHeld) {          // pan
    S.pan = {x: ev.clientX, y: ev.clientY,
             left: wrap.scrollLeft, top: wrap.scrollTop};
    wrap.classList.add('panning');
    wrap.setPointerCapture(ev.pointerId);
    ev.preventDefault();
    return;
  }
  if (ev.button === 2) return;                   // handled on contextmenu
  if (ev.button !== 0) return;
  const [x, y] = cellAt(ev);
  if (S.pasting) { commitPaste([x, y]); return; }
  if (!inBounds(x, y)) { say(`(${x}, ${y}) is outside the map`); return; }

  /* The NES screen outline is draggable, which is how the initial view is set
   * -- it is a property of the map, not of the editor. IT TAKES SHIFT. The
   * outline is 58 cells long and sits wherever the author put it, so grabbing
   * it on a bare press silently ate every pencil stroke that crossed it; on
   * this fixture that was all of row 16 and both of columns 0 and 15. */
  if (ev.shiftKey && S.overlays.viewport && onViewportEdge(x, y)) {
    S.drag = {kind: 'viewport', start: [x, y], last: [x, y]};
    wrap.setPointerCapture(ev.pointerId);
    say('drag the NES screen, release to place it');
    return;
  }
  if (S.tool === 'eyedropper') {
    api('eyedropper', {at: [x, y], rows: false}).then(renderPalette)
      .catch(fail);
    return;
  }
  if (S.tool === 'fill') { api('fill', {at: [x, y]}).catch(fail); return; }
  S.drag = {kind: S.tool, start: [x, y], last: [x, y],
            cells: S.tool === 'pencil' ? [[x, y]] : [], preview: []};
  if (S.tool !== 'pencil') S.drag.preview = [[x, y]];
  wrap.setPointerCapture(ev.pointerId);
  drawMap();
});

function continueDrag(ev) {
  const [x, y] = clampCell(...cellAt(ev));
  const d = S.drag;
  if (!d || (d.last && d.last[0] === x && d.last[1] === y)) return;
  if (d.kind === 'pencil') {
    line(d.last[0], d.last[1], x, y).forEach((c) => {
      if (inBounds(c[0], c[1]) &&
          !d.cells.some((p) => p[0] === c[0] && p[1] === c[1])) {
        d.cells.push(c);
      }
    });
  } else if (d.kind === 'rectangle' || d.kind === 'select') {
    d.preview = rectCells(d.start[0], d.start[1], x, y);
  } else if (d.kind === 'viewport') {
    d.preview = [];
  }
  d.last = [x, y];
  drawMap();
}

wrap.addEventListener('pointerup', (ev) => {
  if (S.pan) {
    S.pan = null;
    wrap.classList.remove('panning');
    return;
  }
  const d = S.drag;
  if (!d) return;
  S.drag = null;
  if (d.kind === 'pencil') {
    if (d.cells.length) api('stroke', {points: d.cells}).catch(fail);
  } else if (d.kind === 'rectangle') {
    api('rectangle', {a: d.start, b: d.last, filled: true}).catch(fail);
  } else if (d.kind === 'select') {
    api('select', {a: d.start, b: d.last, rows: false}).catch(fail);
  } else if (d.kind === 'viewport') {
    moveViewport(d.start, d.last);
  }
  drawMap();
});

wrap.addEventListener('pointermove', (ev) => {
  if (!S.pan) return;
  wrap.scrollLeft = S.pan.left - (ev.clientX - S.pan.x);
  wrap.scrollTop = S.pan.top - (ev.clientY - S.pan.y);
});

wrap.addEventListener('contextmenu', (ev) => {
  ev.preventDefault();
  const [x, y] = cellAt(ev);
  if (inBounds(x, y)) {
    api('eyedropper', {at: [x, y], rows: false}).then(renderPalette)
      .catch(fail);
  }
});

wrap.addEventListener('click', (ev) => {
  const [x, y] = cellAt(ev);
  if (inBounds(x, y) && (S.tool === 'eyedropper' || ev.detail === 1)) {
    S.selected = [x, y];
    renderInspector();
  }
});

wrap.addEventListener('wheel', (ev) => {
  if (ev.ctrlKey) {
    ev.preventDefault();
    stepZoom(ev.deltaY < 0 ? 1 : -1, cellAt(ev));
  }
}, {passive: false});

function line(x0, y0, x1, y1) {
  const out = [];
  let dx = Math.abs(x1 - x0), dy = Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
  let err = dx - dy, x = x0, y = y0;
  for (;;) {
    out.push([x, y]);
    if (x === x1 && y === y1) break;
    const e2 = 2 * err;
    if (e2 > -dy) { err -= dy; x += sx; }
    if (e2 < dx) { err += dx; y += sy; }
  }
  return out;
}

function rectCells(x0, y0, x1, y1) {
  const out = [];
  for (let y = Math.min(y0, y1); y <= Math.max(y0, y1); y++) {
    for (let x = Math.min(x0, x1); x <= Math.max(x0, x1); x++) out.push([x, y]);
  }
  return out;
}

function onViewportEdge(x, y) {
  const [vx, vy] = S.state.map.init_view || [0, 0];
  const onX = x === vx || x === vx + VIEW_W - 1;
  const onY = y === vy || y === vy + VIEW_H - 1;
  const inX = x >= vx && x < vx + VIEW_W;
  const inY = y >= vy && y < vy + VIEW_H;
  return (onX && inY) || (onY && inX);
}

/* The engine anchors the attribute grid to the nametable, so an odd origin
 * shifts every attribute cell by half a cell. Snapped here, and the validator
 * refuses it anyway -- two places, because an author should not have to
 * discover it from a refusal. */
async function moveViewport(from, to) {
  const m = S.state.map;
  const [vx, vy] = m.init_view || [0, 0];
  /* THE DELTA IS PASSED IN. Reading it back off `S.drag` -- which pointerup
   * has already cleared by the time this runs -- made every drag compute a
   * zero move and return silently, so the outline could not be moved at all. */
  const d = [to[0] - from[0], to[1] - from[1]];
  let nx = Math.round((vx + d[0]) / 2) * 2, ny = Math.round((vy + d[1]) / 2) * 2;
  nx = Math.min(Math.max(nx, 0), Math.max(0, m.width - VIEW_W));
  ny = Math.min(Math.max(ny, 0), Math.max(0, m.height - VIEW_H));
  if (nx === vx && ny === vy) return;
  say(`init_view \u2192 (${nx}, ${ny}) — snapped to an even boundary, which ` +
      `the attribute grid requires`);
  /* The initial view is part of the map, and the session owns map edits, so
   * this goes through the same gate as everything else. */
  await api('move_viewport', {to: [nx, ny]}).catch((e) => {
    if (e.status === 404) say('moving the NES screen is not available in this build');
    else fail(e);
  });
}

async function commitPaste(at) {
  S.pasting = false;
  try {
    const r = await api('paste', {at});
    say(`pasted ${r.changed} cell(s)` +
        (r.clipped ? `; ${r.clipped} fell outside and were CLIPPED` : ''));
  } catch (e) { fail(e); }
}

/* ================================================================ actions */

function fail(err) {
  if (err.stale) {
    ask('Another tab changed this project',
        `${err.message}\n\nReload to see the current state? Your edit is not ` +
        `lost until you discard it.`)
      .then((yes) => { if (yes) refresh(); });
    return;
  }
  say('refused: ' + err.message);
}

async function refresh() {
  const [state, ts, routes] = await Promise.all(
    ['state', 'tileset', 'routes'].map((r) =>
      fetch('/api/' + r).then((x) => x.json()).then((j) => j.data)));
  S.ts = ts;
  S.routes = routes.routes;
  S.mtCache.clear();
  applyState(state);     // sets S.state, the viewport size, and redraws
}

async function reloadRoutes() {
  const j = await (await fetch('/api/routes')).json();
  S.routes = j.data.routes;
  drawMap();
}

function ask(title, body) {
  return new Promise((resolve) => {
    $('askTitle').textContent = title;
    $('askBody').textContent = body;
    const dlg = $('askDialog');
    const done = (v) => { dlg.close(); resolve(v); };
    $('askYes').onclick = () => done(true);
    $('askNo').onclick = () => done(false);
    dlg.showModal();
  });
}

async function doSave() {
  say('validating\u2026');
  $('stateChip').className = 'chip validating';
  let r;
  try {
    r = await api('save', {});
  } catch (e) { return fail(e); }
  if (r.ok) {
    say(r.message);
    await reloadRoutes();
    return;
  }
  /* A destructive confirmation authorises the destructive change and nothing
   * else; a shared confirmation authorises a LOCAL COPY and nothing else. A
   * route or compiler error has no override: a draft is offered instead. */
  if (r.stage === 'destructive') {
    if (await ask('This save deletes authored content',
                  r.errors.join('\n') + '\n\nSave anyway?')) {
      const again = await api('save', {allow_destructive: true});
      if (again.ok) { say(again.message); await reloadRoutes(); return; }
      r = again;
    } else { say('destructive save refused; the previous export is intact'); return; }
  }
  if (r.stage === 'shared') {
    if (await ask('Shared resources',
                  r.errors.join('\n') +
                  `\n\nTake a LOCAL COPY of ${(r.links || []).join(', ')} ` +
                  `into this project? The original is left exactly as it is. ` +
                  `Writing into the other project is not offered: an ` +
                  `interruption part-way could not be recovered.`)) {
      const again = await api('save', {allow_destructive: true, localize: true});
      if (again.ok) { say(again.message); await reloadRoutes(); return; }
      r = again;
    } else { say('shared-resource save cancelled; nothing was written'); return; }
  }
  const detail = (r.errors || []).join('\n');
  if (await ask(`Refused by ${r.by} — nothing was written`,
                `${detail}\n\nThe live project is unchanged and your edits ` +
                `are still open.\n\nSave a DRAFT outside the live project?`)) {
    const d = await api('save_draft', {});
    say(`draft written to ${d.path}`);
  } else {
    say(`refused by ${r.by}; live project unchanged, edits retained`);
  }
}

async function moveLandmarkFlow(lid, at) {
  const to = at || S.selected || S.hover;
  if (!to || !inBounds(to[0], to[1])) { say('hover or click the cell first'); return; }
  const m = S.state.map;
  const mt = S.ts && S.ts.metatiles.find((t) => t.name === m.legend[m.rows[to[1]][to[0]]]);
  if (!await ask('Move landmark',
                 `Move '${lid}' from (${m.landmarks[lid]}) to (${to})?\n\n` +
                 `The terrain there is ${mt ? mt.name : '?'} ` +
                 `(${mt ? mt.collision : '?'}).\n\nNothing else moves: the ` +
                 `other periods keep their own '${lid}' where it is.`)) return;
  try {
    const r = await api('move_landmark', {landmark: lid, to});
    say(`moved '${r.landmark}' to (${r.now}) on ${r.terrain}`);
    await reloadRoutes();
  } catch (e) { fail(e); }
}

/* =============================================================== wiring */

function wire() {
  $('mapSel').onchange = (e) => guard(() => api('open_map',
    {map: e.target.value}).then(reloadRoutes));
  $('periodSel').onchange = (e) => e.target.value && guard(() =>
    api('open_map', {map: e.target.value}).then(reloadRoutes));
  $('btnUndo').onclick = () => api('undo', {}).then(reloadRoutes).catch(fail);
  $('btnRedo').onclick = () => api('redo', {}).then(reloadRoutes).catch(fail);
  $('btnSave').onclick = doSave;
  $('btnDraft').onclick = () => api('save_draft', {})
    .then((d) => say(`draft written to ${d.path}`)).catch(fail);
  $('btnReopen').onclick = async () => {
    if (S.state.dirty.map || S.state.dirty.art || S.state.dirty.tileset) {
      if (!await ask('Discard edits?',
                     'Reopen reloads from disk and discards every unsaved ' +
                     'edit.\n\nDiscard them?')) return;
    }
    await api('reopen', {});
    await refresh();
  };
  $('btnCopy').onclick = () => api('copy', {rows: false})
    .then((c) => say(`copied ${c.width}\u00d7${c.height}` +
                     ` — Ctrl+V, then click to place`)).catch(fail);
  $('btnPaste').onclick = () => {
    if (!S.state.clip) { say('the clipboard is empty'); return; }
    S.pasting = true;
    say('click to place, Escape to cancel');
    drawMap();
  };
  $('btnCancel').onclick = () => {
    S.pasting = false; S.drag = null;
    api('cancel', {rows: false}).then(() => { say('cancelled'); drawMap(); })
      .catch(fail);
  };
  $('zoomIn').onclick = () => stepZoom(1, S.hover);
  $('zoomOut').onclick = () => stepZoom(-1, S.hover);
  $('btnFit').onclick = fitMap;
  $('btnNative').onclick = () => setZoom(1, S.hover);
  $('paletteFilter').oninput = renderPalette;
  $('btnHelp').onclick = () => { $('helpText').textContent = HELP;
                                 $('helpDialog').showModal(); };
  $('helpClose').onclick = () => $('helpDialog').close();
  $('btnArt').onclick = openArt;
  $('artClose').onclick = () => $('artDialog').close();

  document.querySelectorAll('.tool').forEach((b) => {
    b.onclick = () => setTool(b.dataset.tool);
  });

  const ov = $('overlays');
  OVERLAY_DEFS.forEach(([key, label, meaning]) => {
    const w = el('label');
    const cb = el('input');
    cb.type = 'checkbox';
    cb.checked = !!S.overlays[key];
    cb.onchange = () => { S.overlays[key] = cb.checked;
                          if (key === 'routes' && cb.checked) reloadRoutes();
                          else drawMap(); };
    w.append(cb, document.createTextNode(' ' + label));
    w.title = meaning;
    ov.append(w);
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.target.matches('input, select, textarea')) return;
    const k = ev.key.toLowerCase();
    if (ev.ctrlKey && k === 'z') { ev.preventDefault(); $('btnUndo').click(); }
    else if (ev.ctrlKey && (k === 'y' || (k === 'z' && ev.shiftKey))) {
      ev.preventDefault(); $('btnRedo').click();
    } else if (ev.ctrlKey && k === 's') { ev.preventDefault(); doSave(); }
    else if (ev.ctrlKey && k === 'c') { ev.preventDefault(); $('btnCopy').click(); }
    else if (ev.ctrlKey && k === 'v') { ev.preventDefault(); $('btnPaste').click(); }
    else if (k === 'escape') $('btnCancel').click();
    else if (k === ' ') { S.spaceHeld = true; }
    else if (k === 'g') { S.grid = !S.grid; drawMap(); }
    else if (k === 'f') fitMap();
    else if (k === 'n') setZoom(1, S.hover);
    else if ('12345'.includes(k)) {
      setTool(['pencil', 'rectangle', 'fill', 'eyedropper', 'select'][+k - 1]);
    }
  });
  document.addEventListener('keyup', (ev) => {
    if (ev.key === ' ') S.spaceHeld = false;
  });

  /* WARN BEFORE DISCARDING. A reload, a navigation or a closed tab throws
   * away unsaved edits, and the browser will not ask unless we say so. */
  window.addEventListener('beforeunload', (ev) => {
    const d = S.state && S.state.dirty;
    if (d && (d.map || d.art || d.tileset || d.legend.length)) {
      ev.preventDefault();
      ev.returnValue = '';
    }
  });

  window.addEventListener('resize', () => drawMap());
}

/* Switching maps KEEPS the edits -- the session holds a document per map and
 * saves every one that changed -- so there is nothing to warn about here. It
 * is a plain switch, and the selector's dot is what reports the rest. */
function guard(fn) { fn(); }

function setTool(t) {
  S.tool = t;
  document.querySelectorAll('.tool').forEach((b) =>
    b.classList.toggle('active', b.dataset.tool === t));
  wrap.classList.toggle('picking', t === 'eyedropper' || t === 'fill');
  say({pencil: 'pencil: drag to paint',
       rectangle: 'rectangle: drag two corners',
       fill: 'fill: click a cell to flood from THERE',
       eyedropper: 'pick: click to take the brush under the cursor',
       select: 'select: drag a box, then Ctrl+C'}[t]);
}

/* ============================================================== artwork */

let ART = null;

async function openArt() {
  await refreshArt();
  const dlg = $('artDialog');
  if (!dlg.open) dlg.showModal();
}

/* Re-read the artwork and redraw the dialog WITHOUT reopening it. Calling
 * showModal() on a dialog that is already modal throws, which is what every
 * tile and metatile button used to do after its edit succeeded. */
async function refreshArt() {
  S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
  const has = (list, n) => list.some((x) => x.name === n);
  if (!ART || !has(S.ts.tiles, ART.tile) || !has(S.ts.metatiles, ART.mt)) {
    /* Open on the BRUSH's own artwork: the author clicked Artwork while
     * looking at a brush, and that is the thing they mean -- not whichever
     * metatile happens to be first in the file. */
    const brushMt = S.state.map.legend[S.state.brush];
    const mt = S.ts.metatiles.find((m) => m.name === brushMt);
    const keepTile = ART && has(S.ts.tiles, ART.tile) ? ART.tile : null;
    const keepMt = ART && has(S.ts.metatiles, ART.mt) ? ART.mt : null;
    ART = {tile: keepTile || (mt && mt.tiles[0]) || S.ts.tiles[0].name,
           mt: keepMt || brushMt || (S.ts.metatiles[0] || {}).name};
  }
  buildArt();
  S.mtCache.clear();
  drawMap();
}

function artTile() { return S.ts.tiles.find((t) => t.name === ART.tile); }
function artMt() { return S.ts.metatiles.find((m) => m.name === ART.mt); }

function artPaletteIndex() {
  const mt = artMt();
  if (mt && mt.tiles.includes(ART.tile)) return mt.palette;
  const other = S.ts.metatiles.find((m) => m.tiles.includes(ART.tile));
  return other ? other.palette : 0;
}

function buildArt() {
  const tSel = $('tileSel');
  tSel.innerHTML = '';
  S.ts.tiles.forEach((t) => tSel.append(new Option(
    t.index === null ? `${t.name}  (not listed)` : t.name, t.name)));
  tSel.value = ART.tile;
  /* Choosing a tile moves the metatile view to one that USES it, so the
   * assembled 16x16 beside it shows the edit in context instead of whichever
   * metatile happened to be first in the file. */
  tSel.onchange = () => {
    ART.tile = tSel.value;
    S.tileName = ART.tile;
    const user = S.ts.metatiles.find((m) => m.tiles.includes(ART.tile));
    if (user && !(artMt() || {}).tiles?.includes(ART.tile)) {
      ART.mt = user.name;
      S.mtName = ART.mt;
    }
    buildArt();
  };

  const mSel = $('mtSel');
  mSel.innerHTML = '';
  S.ts.metatiles.forEach((m) => mSel.append(new Option(m.name, m.name)));
  mSel.value = ART.mt;
  mSel.onchange = () => { ART.mt = mSel.value; S.mtName = ART.mt; buildArt(); };

  document.querySelectorAll('.artTool').forEach((b) => {
    b.classList.toggle('active', b.dataset.tool === S.artTool);
    b.onclick = () => { S.artTool = b.dataset.tool; buildArt(); };
  });
  $('tileGrid').onchange = drawTile;

  drawTile();
  drawSwatches();
  drawNative();
  drawMetatile();
  drawQuadrants();
  drawMtFields();
  drawMtContext();
  drawPaletteEditor();
  drawSharing();
  drawVariant();
  drawArtCapacity();

  $('artState').className = 'chip ' + S.state.state;
  $('artState').textContent = (S.state.dirty.art || S.state.dirty.tileset)
    ? 'UNSAVED artwork' : S.state.state.toUpperCase();

  $('tileNew').onclick = async () => {
    const n = prompt('New tile name'); if (!n) return;
    try { await api('add_tile', {tile: n}); ART.tile = n; await refreshArt(); }
    catch (e) { fail(e); alert(e.message); }
  };
  $('tileDup').onclick = async () => {
    const n = prompt('Duplicate as', ART.tile + '_copy'); if (!n) return;
    try { await api('duplicate_tile', {tile: ART.tile, as: n}); ART.tile = n;
          await refreshArt(); } catch (e) { fail(e); alert(e.message); }
  };
  $('tileRename').onclick = async () => {
    const n = prompt('Rename to', ART.tile); if (!n || n === ART.tile) return;
    try { await api('rename_tile', {tile: ART.tile, to: n}); ART.tile = n;
          await refreshArt(); } catch (e) { fail(e); alert(e.message); }
  };
  $('tileRemove').onclick = async () => {
    try { await api('remove_tile', {tile: ART.tile});
          ART.tile = S.ts.tiles[0].name; await refreshArt(); }
    catch (e) { fail(e); alert(e.message); }
  };
  $('mtNew').onclick = async () => {
    const n = prompt('New metatile name'); if (!n) return;
    try { await api('add_metatile', {metatile: n}); ART.mt = n;
          await refreshArt(); } catch (e) { fail(e); alert(e.message); }
  };
  $('mtDup').onclick = async () => {
    const n = prompt('Duplicate as', ART.mt + '_copy'); if (!n) return;
    try { await api('duplicate_metatile', {metatile: ART.mt, as: n});
          ART.mt = n; await refreshArt(); } catch (e) { fail(e); alert(e.message); }
  };
  $('mtRemove').onclick = async () => {
    try { await api('remove_metatile', {metatile: ART.mt});
          ART.mt = (S.ts.metatiles[0] || {}).name; await refreshArt(); }
    catch (e) { fail(e); alert(e.message); }
  };
}

const TILE_SCALE = 32;

function drawTile() {
  const c = $('tileCanvas'), g = c.getContext('2d');
  const t = artTile();
  const rgb = paletteRGB(artPaletteIndex());
  g.imageSmoothingEnabled = false;
  for (let y = 0; y < TILE_PX; y++) {
    for (let x = 0; x < TILE_PX; x++) {
      const ch = t.rows[y][x];
      const i = ch === '.' ? 0 : ch.charCodeAt(0) - 48;
      const [r, gg, b] = rgb[i];
      g.fillStyle = `rgb(${r},${gg},${b})`;
      g.fillRect(x * TILE_SCALE, y * TILE_SCALE, TILE_SCALE, TILE_SCALE);
      if ($('tileGrid').checked) {
        g.strokeStyle = 'rgba(255,255,255,.18)';
        g.strokeRect(x * TILE_SCALE + .5, y * TILE_SCALE + .5,
                     TILE_SCALE - 1, TILE_SCALE - 1);
      }
    }
  }
  /* ONE GESTURE IS ONE UNDO STEP, here as much as on the map. A drag paints
   * into a local copy of the eight rows and posts ONCE on release, so undoing
   * a stroke across the tile takes it back in one step rather than eight, and
   * the wire carries one request instead of one per pixel. */
  const pixelAt = (ev) => {
    const r = c.getBoundingClientRect();
    const x = Math.floor((ev.clientX - r.left) / (r.width / TILE_PX));
    const y = Math.floor((ev.clientY - r.top) / (r.height / TILE_PX));
    return (x < 0 || y < 0 || x >= TILE_PX || y >= TILE_PX) ? null : [x, y];
  };
  let stroke = null;

  const paintLocal = (x, y) => {
    const ch = S.colour === 0 ? '.' : String(S.colour);
    if (stroke.rows[y][x] === ch) return false;
    stroke.rows[y] = stroke.rows[y].slice(0, x) + ch + stroke.rows[y].slice(x + 1);
    return true;
  };

  const paintPreview = () => {
    const rgb = paletteRGB(artPaletteIndex());
    for (let y = 0; y < TILE_PX; y++) {
      for (let x = 0; x < TILE_PX; x++) {
        const chr = stroke.rows[y][x];
        const i = chr === '.' ? 0 : chr.charCodeAt(0) - 48;
        g.fillStyle = `rgb(${rgb[i].join(',')})`;
        g.fillRect(x * TILE_SCALE, y * TILE_SCALE, TILE_SCALE, TILE_SCALE);
      }
    }
  };

  c.onpointerdown = async (ev) => {
    const p = pixelAt(ev);
    if (!p || ev.button !== 0) return;
    const [x, y] = p;
    if (S.artTool === 'pick') {
      const chr = artTile().rows[y][x];
      S.colour = chr === '.' ? 0 : chr.charCodeAt(0) - 48;
      drawSwatches();
      return;
    }
    if (S.artTool === 'fill') {
      /* D10: the fill is SEEDED AT THE CLICKED PIXEL. MAP-2 flooded from
       * (0,0) unconditionally, so filling a shape anywhere else was
       * impossible and the button was a trap. */
      try {
        await api('fill_tile', {tile: ART.tile, at: [x, y], colour: S.colour});
        await afterArtEdit();
      } catch (e) { fail(e); alert(e.message); }
      return;
    }
    stroke = {rows: artTile().rows.slice(), dirty: false, last: [x, y]};
    if (paintLocal(x, y)) stroke.dirty = true;
    paintPreview();
    c.setPointerCapture(ev.pointerId);
  };

  c.onpointermove = (ev) => {
    if (!stroke) return;
    const p = pixelAt(ev);
    if (!p) return;
    line(stroke.last[0], stroke.last[1], p[0], p[1])
      .forEach(([x, y]) => { if (paintLocal(x, y)) stroke.dirty = true; });
    stroke.last = p;
    paintPreview();
  };

  c.onpointerup = async () => {
    const s = stroke;
    stroke = null;
    if (!s) return;
    if (!s.dirty) { drawTile(); return; }
    try {
      await api('set_tile', {tile: ART.tile, rows: s.rows});
      await afterArtEdit();
    } catch (e) { fail(e); alert(e.message); drawTile(); }
  };
  c.onpointercancel = c.onpointerup;
}

/* Artwork is shared: a tile edit can change several maps at once, so the map
 * view and both capacity panes are rebuilt from the server's own answer rather
 * than patched locally. */
async function afterArtEdit() {
  S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
  S.mtCache.clear();
  buildArt();
  drawMap();
}

function drawSwatches() {
  const box = $('swatches');
  box.innerHTML = '';
  const pi = artPaletteIndex();
  const rgb = paletteRGB(pi);
  for (let i = 0; i < 4; i++) {
    const b = el('button', 'swatch');
    b.type = 'button';
    b.setAttribute('aria-pressed', i === S.colour);
    b.setAttribute('aria-label', `colour index ${i}`);
    b.style.background = `rgb(${rgb[i].join(',')})`;
    b.onclick = () => { S.colour = i; drawSwatches(); };
    box.append(b);
  }
  const hex = S.ts.palettes[pi].colours[S.colour];
  $('colourNote').textContent =
    `index ${S.colour} · palette ${pi} (${S.ts.palettes[pi].name}) = $${hex}` +
    (S.colour === 0
      ? ' — the UNIVERSAL BACKDROP, shared by all four palettes'
      : '');
}

function drawNative() {
  const c = $('tileNative'), g = c.getContext('2d');
  const t = artTile(), rgb = paletteRGB(artPaletteIndex());
  g.imageSmoothingEnabled = false;
  for (let ty = 0; ty < 6; ty++) {
    for (let tx = 0; tx < 6; tx++) {
      for (let y = 0; y < TILE_PX; y++) {
        for (let x = 0; x < TILE_PX; x++) {
          const ch = t.rows[y][x];
          const i = ch === '.' ? 0 : ch.charCodeAt(0) - 48;
          g.fillStyle = `rgb(${rgb[i].join(',')})`;
          g.fillRect(tx * TILE_PX + x, ty * TILE_PX + y, 1, 1);
        }
      }
    }
  }
}

function drawMetatile() {
  const c = $('mtCanvas'), g = c.getContext('2d');
  g.clearRect(0, 0, c.width, c.height);
  const mt = artMt();
  if (!mt) return;
  g.imageSmoothingEnabled = false;
  g.drawImage(metatileCanvas(mt.name, 1), 0, 0, MT_PX, MT_PX,
              0, 0, c.width, c.height);
  g.strokeStyle = 'rgba(255,255,255,.45)';
  g.beginPath();
  g.moveTo(c.width / 2, 0); g.lineTo(c.width / 2, c.height);
  g.moveTo(0, c.height / 2); g.lineTo(c.width, c.height / 2);
  g.stroke();
}

function drawQuadrants() {
  const box = $('quadrants');
  box.innerHTML = '';
  const mt = artMt();
  if (!mt) return;
  ['tl', 'tr', 'bl', 'br'].forEach((q, i) => {
    box.append(el('label', '', q));
    const sel = el('select');
    sel.setAttribute('aria-label', `${q} quadrant tile`);
    S.ts.tiles.forEach((t) => sel.append(new Option(t.name, t.name)));
    sel.value = mt.tiles[i];
    sel.onchange = async () => {
      const tiles = mt.tiles.slice();
      tiles[i] = sel.value;
      try {
        await api('metatile_field',
                  {metatile: mt.name, field: 'tiles', value: tiles});
        S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
        S.mtCache.clear(); buildArt(); drawMap();
      } catch (e) { fail(e); alert(e.message); }
    };
    box.append(sel);
  });
}

function drawMtFields() {
  const mt = artMt();
  if (!mt) return;
  const mk = (id, values, value, field) => {
    const sel = $(id);
    sel.innerHTML = '';
    values.forEach((v) => sel.append(new Option(String(v), String(v))));
    sel.value = String(value);
    sel.onchange = async () => {
      const v = field === 'palette' ? +sel.value : sel.value;
      try {
        const r = await api('metatile_field',
                            {metatile: mt.name, field, value: v});
        S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
        S.mtCache.clear(); buildArt(); drawMap(); await reloadRoutes();
        if (r.note) say(`${mt.name} ${field} = ${v}${r.note}`);
      } catch (e) { fail(e); alert(e.message); }
    };
  };
  mk('mtPalette', [0, 1, 2, 3], mt.palette, 'palette');
  mk('mtCollision', S.ts.collisions, mt.collision, 'collision');
  mk('mtTerrain', S.ts.terrains, mt.terrain, 'terrain');
}

function drawMtContext() {
  const c = $('mtContext'), g = c.getContext('2d');
  g.clearRect(0, 0, c.width, c.height);
  const mt = artMt();
  const m = S.state.map;
  if (!mt) return;
  const chars = Object.entries(m.legend).filter(([, n]) => n === mt.name)
    .map(([ch]) => ch);
  g.fillStyle = '#9aa4ae';
  g.font = '10px sans-serif';
  if (!chars.length) {
    g.fillText(`${mt.name} is not in`, 4, 14);
    g.fillText(`${m.name}'s legend`, 4, 26);
    return;
  }
  let found = null;
  for (let y = 0; y < m.height && !found; y++) {
    for (let x = 0; x < m.width; x++) {
      if (chars.includes(m.rows[y][x])) { found = [x, y]; break; }
    }
  }
  if (!found) { g.fillText(`no cell in ${m.name} uses it`, 4, 14); return; }
  const z = 2, px = MT_PX * z;
  g.imageSmoothingEnabled = false;
  for (let dy = 0; dy < 3; dy++) {
    for (let dx = 0; dx < 5; dx++) {
      const x = found[0] - 2 + dx, y = found[1] - 1 + dy;
      if (x < 0 || y < 0 || x >= m.width || y >= m.height) continue;
      g.drawImage(metatileCanvas(m.legend[m.rows[y][x]], z), dx * px, dy * px);
      if (x === found[0] && y === found[1]) {
        g.strokeStyle = '#e0d03c'; g.lineWidth = 2;
        g.strokeRect(dx * px + 1, dy * px + 1, px - 2, px - 2);
      }
    }
  }
}

function drawPaletteEditor() {
  const box = $('paletteEditor');
  box.innerHTML = '';
  S.ts.palettes.forEach((p, pi) => {
    const row = el('div', 'pal-row');
    row.append(el('span', 'muted small', `${pi} ${p.name}`));
    p.colours.forEach((hex, ei) => {
      const sw = el('span', 'pe-swatch');
      sw.style.background = `rgb(${p.rgb[ei].join(',')})`;
      row.append(sw);
      const inp = el('input');
      inp.value = hex;
      inp.size = 3;
      inp.setAttribute('aria-label',
        `palette ${pi} entry ${ei}` + (ei === 0 ? ' (universal backdrop)' : ''));
      inp.title = ei === 0
        ? 'entry 0 is the UNIVERSAL BACKDROP: changing it changes all four'
        : `palette ${pi} entry ${ei}`;
      inp.onchange = async () => {
        try {
          const r = await api('palette',
                              {palette: pi, entry: ei, value: inp.value});
          S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
          S.mtCache.clear(); buildArt(); drawMap();
          if (ei === 0) {
            say(`entry 0 is the universal backdrop — applied to palettes ` +
                `${r.applied_to.join(', ')}`);
          }
        } catch (e) { alert(e.message); }
      };
      row.append(inp);
    });
    box.append(row);
  });
}

function drawSharing() {
  const box = $('sharing');
  box.innerHTML = '';
  const t = artTile(), mt = artMt();
  const line = (label, u) => {
    const d = el('div');
    d.append(el('div', 'mono', label));
    d.append(el('div', 'muted small',
      `${u.total_cells || 0} map cell(s)` +
      (Object.keys(u.cells || {}).length
        ? ': ' + Object.entries(u.cells).map(([k, v]) => `${k} \u00d7${v}`)
                   .join(', ') : '')));
    Object.entries(u.periods || {}).forEach(([place, ns]) =>
      d.append(el('div', 'muted small',
                  `place '${place}': period(s) ${ns.join(', ')}`)));
    box.append(d);
  };
  if (t) {
    line(`tile '${t.name}'`, t.usage);
    box.append(el('div', 'muted small',
      (t.usage.metatiles || []).length
        ? `metatiles: ${t.usage.metatiles.join(', ')}`
        : 'used by NO metatile — editing it changes nothing on screen'));
  }
  if (mt) line(`metatile '${mt.name}'`, mt.usage);
  box.append(el('p', 'muted small',
    'Painting the tile above is a PROJECT-WIDE edit: every period that ' +
    'shares it changes. Use a local copy below to change one period only.'));
}

function drawVariant() {
  const box = $('variantScope');
  box.innerHTML = '';
  S.state.maps.forEach((m) => {
    const w = el('label', 'small');
    const cb = el('input');
    cb.type = 'checkbox';
    cb.value = m.name;
    cb.className = 'variantMap';
    w.append(cb, document.createTextNode(' ' + m.name));
    box.append(w);
  });
  const scope = () => Array.from(document.querySelectorAll('.variantMap'))
    .filter((c) => c.checked).map((c) => c.value);
  $('variantPlan').onclick = async () => {
    try {
      const r = await api('plan_variant',
        {tile: ART.tile, scope: scope(), suffix: $('variantSuffix').value,
         rows: false});
      $('variantPlanText').textContent =
        r.text + (r.problems.length ? '\n\n' + r.problems.join('\n') : '');
    } catch (e) { $('variantPlanText').textContent = e.message; }
  };
  $('variantApply').onclick = async () => {
    /* The scope is read BEFORE the call: applying it rebuilds this panel, and
     * reading the boxes afterwards reported an empty scope in the very message
     * that is supposed to say which periods were changed. */
    const chosen = scope();
    if (!chosen.length) { say('tick the period(s) the local copy is for'); return; }
    try {
      const r = await api('apply_variant',
        {tile: ART.tile, scope: chosen, suffix: $('variantSuffix').value});
      S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
      ART.tile = r.new_tile;
      S.mtCache.clear();
      buildArt();
      drawMap();
      say(`local copy ${r.new_tile} for ${chosen.join(', ')}; ` +
          `${r.untouched_maps.join(', ') || 'nothing'} left on the shared art`);
    } catch (e) { alert(e.message); }
  };
}

function drawArtCapacity() {
  const c = S.ts.capacity;
  const pad = (n, w) => String(n).padStart(w);
  $('artCapacity').textContent =
    `tiles        ${pad(c.tiles.used, 4)} of ${pad(c.tiles.cap, 4)}  ` +
      `${pad(c.tiles.free, 4)} free\n` +
    `metatiles    ${pad(c.metatiles.used, 4)} of ${pad(c.metatiles.cap, 4)}  ` +
      `${pad(c.metatiles.free, 4)} free\n` +
    `bg CHR bytes ${pad(c.background_chr.used, 4)} of ` +
      `${pad(c.background_chr.cap, 4)}  ` +
      `${pad(c.background_chr.free, 4)} free\n\n${c.tiles.why}`;
  const ul = $('artFindings');
  ul.innerHTML = '';
  if (!S.ts.findings.length) ul.append(el('li', 'info', 'no findings'));
  S.ts.findings.forEach((f) => {
    const li = el('li', f.severity);
    li.textContent = `${f.code}: ${f.message}`;
    ul.append(li);
  });
}

/* ================================================================= start */

(async function start() {
  wire();
  setTool('pencil');
  try {
    await refresh();
  } catch (e) {
    say('could not reach the Studio service: ' + e.message);
    return;
  }
  fitMap();
  say(`Watermill project loaded — ${S.state.maps.length} maps. Press Help for keys.`);
  window.__studioReady = true;
})();

/* Exposed for the automated browser checks: a test driving real pointer
 * events still needs to read what the page believes. Nothing here mutates. */
window.__studio = {
  S, cellAt, cellPx, api, refresh, drawMap, metatileCanvas,
  get state() { return S.state; },
  get ts() { return S.ts; },
};
