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
NES screen       6, then drag ANYWHERE inside the dashed outline -- or
                 Shift-drag it with any tool. The proposed position is drawn
                 solid in amber, labelled, while you drag. The screen moves in
                 TWOS: the attribute grid is anchored to pairs of squares, so
                 there is no odd position to land on.

Overlays
${OVERLAY_DEFS.map(([, l, m]) => `  ${l.padEnd(12)} ${m}`).join('\n')}

Route checks are TERRAIN-ONLY: a solid NPC standing in a one-tile gap can
still block a route in play, and the overlay cannot see that.`;

/* ===================================================== state and transport */

const S = {
  state: null,          // the last snapshot from the server
  seq: 0,               // and the order it was answered in, so an older
                        // answer cannot put the page back
  reviewIssues: false,  // Design Mode keeps the issue list collapsed until
                        // the designer opens it ON PURPOSE
  doorPicking: null,    // the map whose canvas an arrival is being picked on
  /* MAP-5-R1: the next left-click starts a playtest on the square it lands on.
   * This is the VISIBLE equivalent of Shift+right-click, because every
   * shortcut in this build has to have one. */
  playtestPicking: false,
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
  refusal: null,        // the last refused save, until dismissed
  highlight: null,      // {cell, until} -- what "Show on map" pointed at
  guideTopic: null,     // the page being read, kept across panel switches
  panel: 'work',
  build: {w: 5, h: 4, door: null},   // the footprint being dragged out
  npc: null,                         // the selected character's index
  deferred: [],                      // conflicts put off until later
  tileName: null,
  mtName: null,
  inflight: 0,          // see api(): outstanding answers, for the checks
  //: MAP-6. `propShowBefore` swaps the canvas between the map as it is and
  //: the map as the proposal would leave it; `propExcluded` is the squares the
  //: designer has ticked off. Neither touches the document.
  propShowBefore: false,
  propExcluded: [],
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
  /* HOW MANY ANSWERS ARE STILL OUTSTANDING. Nothing in the interface reads
   * this -- it is here so that an automated check can wait for the page to be
   * QUIET instead of sleeping for a guessed interval and reading a state that
   * had not arrived yet. Two groups of checks failed intermittently for
   * exactly that reason before it existed. */
  S.inflight = (S.inflight || 0) + 1;
  let res;
  try {
    res = await fetch('/api/' + route, post ? {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Studio-Token': TOKEN},
      body: JSON.stringify(payload),
    } : {});
  } catch (e) {
    S.inflight--;
    throw e;
  }
  S.inflight--;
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
  if (json.state) applyState(json.state, json.seq);
  return json.data;
}

function applyState(snapshot, seq) {
  /* AN OLDER ANSWER MUST NOT PUT THE PAGE BACK. Every reply carries the whole
   * state, so without an ordering number the reply that arrives last wins even
   * when the service answered it first -- two checkboxes toggled in the same
   * tick was enough to make the second one appear to undo itself. */
  if (typeof seq === 'number') {
    if (S.seq && seq < S.seq) return;
    S.seq = seq;
  }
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
  /* MAP-6: THE PROPOSED MAP IS DRAWN IN PLACE, at the same zoom and the same
   * scroll position, so before and after are compared without anything
   * moving. The toggle swaps which rows are drawn; it changes nothing else,
   * and the document itself is untouched either way. */
  const showProposed = PROP && !S.propShowBefore && PROP.rows_after;
  const rows = showProposed ? PROP.rows_after : m.rows;
  const legend = showProposed ? PROP.legend_after : m.legend;
  for (let y = 0; y < m.height; y++) {
    const row = rows[y] || m.rows[y];
    for (let x = 0; x < m.width; x++) {
      const name = legend[row[x]] || m.legend[row[x]];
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
  drawPins();
  drawPending();
  drawAutoPreview();
  drawProposal();
}

/* What a proposal would change, marked ON the map: the squares, the ones more
 * than one operation writes, the ones that fall outside the selection, and the
 * selection itself. */
function drawProposal() {
  if (!PROP) return;
  const px = cellPx();
  const sel = PROP.selection;
  if (sel) {
    ctx.save();
    ctx.strokeStyle = '#6fd3ff';
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2;
    ctx.strokeRect(sel[0] * px + 1, sel[1] * px + 1,
                   (sel[2] - sel[0] + 1) * px - 2,
                   (sel[3] - sel[1] + 1) * px - 2);
    ctx.restore();
  }
  (PROP.cells || []).forEach((c) => {
    markCell(c.cell[0], c.cell[1],
             c.overwrites ? '#ffc14d' : 'rgba(120,220,160,.95)', '', 2);
  });
  (PROP.outside_selection || []).forEach((cell) => {
    markCell(cell[0], cell[1], '#ff7b7b', '!', 2);
  });
  (PROP.operations || []).forEach((op) => {
    (op.conflicts || []).forEach((c) => {
      markCell(c.cell[0], c.cell[1], '#ff5a5a', '×', 3);
    });
  });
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
  /* THE PLAYER'S START, drawn as a distinctive marker rather than another
   * letter in a row of letters: this is the one square a designer hunts for.
   * An UNASSIGNED start draws NOTHING -- a marker at a plausible-looking cell
   * would be the invented coordinate the whole design refuses to make up. */
  if (o.spawn && m.spawn) {
    markCell(m.spawn[0], m.spawn[1], '#4ec98a', 'S');
    const sp = cellPx();
    ctx.save();
    ctx.strokeStyle = '#4ec98a';
    ctx.lineWidth = 2;
    ctx.strokeRect(m.spawn[0] * sp + 1.5, m.spawn[1] * sp + 1.5,
                   sp - 3, sp - 3);
    ctx.beginPath();
    ctx.arc((m.spawn[0] + 0.5) * sp, (m.spawn[1] + 0.5) * sp,
            Math.max(3, sp * 0.22), 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }
  if (o.transitions) {
    m.transitions.forEach((t) => t.at &&
      markCell(t.at[0], t.at[1], '#e0d03c', (t.to || '?')[0].toUpperCase()));
  }
  if (o.entrances) {
    m.entrances.forEach((e) => markCell(e.cell[0], e.cell[1], '#4ea1ff', 'E'));
  }
  /* PLANNING MARKERS, drawn hollow and dashed because they are not there.
   * A solid marker would read as a thing in the game; this reads as a note,
   * which is what it is. */
  ((PLANNING && PLANNING.markers) || []).forEach((mk) => {
    const px = cellPx();
    ctx.save();
    ctx.strokeStyle = '#d08cff';
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 2;
    ctx.strokeRect(mk.at[0] * px + 2.5, mk.at[1] * px + 2.5, px - 5, px - 5);
    ctx.setLineDash([]);
    ctx.fillStyle = '#d08cff';
    ctx.font = `${Math.max(7, px * 0.34)}px ui-monospace, monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(mk.kind.slice(0, 1).toUpperCase(),
                 (mk.at[0] + 0.5) * px, (mk.at[1] + 0.5) * px);
    ctx.restore();
  });
  /* THE CHARACTERS LAYER. Drawn whenever it is not hidden, independently of
   * the old NPC overlay toggle, because a character is a thing in the project
   * rather than an annotation on it. One that is stuck reads red; the selected
   * one reads white, so moving it is aimed rather than guessed. */
  const chars = S.state.characters || {npcs: [], hidden: false};
  if (!chars.hidden) {
    chars.npcs.forEach((n) => {
      if (!n.at) return;
      const colour = n.walkable === false ? '#ef5f5f'
                   : n.index === S.npc ? '#ffffff' : '#d36bd3';
      markCell(n.at[0], n.at[1], colour,
               (n.name || 'n')[0].toUpperCase(), n.index === S.npc ? 3 : 2);
      if (n.index === S.npc) {
        ctx.save();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1;
        ctx.strokeRect(n.at[0] * px - 3, n.at[1] * px - 3, px + 6, px + 6);
        ctx.restore();
      }
    });
  }
  if (o.npcs && chars.hidden) {
    // The old overlay stays honest: with the layer hidden it says so rather
    // than quietly drawing them anyway.
    ctx.save();
    ctx.fillStyle = '#9aa4ae';
    ctx.font = '11px ' + getComputedStyle(document.body).fontFamily;
    ctx.fillText('characters hidden (still in the project)', 6, 14);
    ctx.restore();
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

function sayViewDrag(d, to) {
  const at = to ? proposedView(d.start, to) : (d.from || [0, 0]);
  const from = d.from || [0, 0];
  say(`NES screen → (${at[0]}, ${at[1]})` +
      (at[0] === from[0] && at[1] === from[1]
        ? ' — unchanged so far; it moves in TWOS, so drag further'
        : ` — from (${from[0]}, ${from[1]}). Release to place it.`) +
      ' Moves in TWOS: the attribute grid needs an even square.');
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

  /* THE GHOST. A screen drag that draws nothing until release is a drag an
   * author cannot tell is happening -- the outline stayed put and only the
   * status line changed. The proposed position is drawn solid and tinted,
   * from the same function that will commit it, and the current position is
   * left dashed underneath so the move is legible as a move. */
  if (S.drag && S.drag.kind === 'viewport') {
    const [gx, gy] = S.drag.proposed || S.drag.from || [0, 0];
    ctx.save();
    ctx.fillStyle = 'rgba(224, 163, 60, .13)';
    ctx.fillRect(gx * px, gy * px, VIEW_W * px, VIEW_H * px);
    ctx.strokeStyle = '#e0a33c';
    ctx.lineWidth = 3;
    ctx.strokeRect(gx * px + 1.5, gy * px + 1.5,
                   VIEW_W * px - 3, VIEW_H * px - 3);
    if (px >= 20) {
      ctx.fillStyle = '#e0a33c';
      ctx.font = `bold ${Math.min(14, px / 2)}px ` +
                 getComputedStyle(document.body).fontFamily;
      ctx.fillText(`NES screen (${gx}, ${gy})`, gx * px + 6, gy * px + 16);
    }
    ctx.restore();
  }
  if (S.pasting && S.state.clip && S.hover) {
    ctx.strokeStyle = '#e0a33c';
    ctx.lineWidth = 2;
    ctx.strokeRect(S.hover[0] * px, S.hover[1] * px,
                   S.state.clip.width * px, S.state.clip.height * px);
  }
  /* WHAT "SHOW ON MAP" POINTED AT. A centred cell is not enough on a 32x24
   * map at 2x -- the eye needs telling which one. Drawn last so nothing
   * covers it, and it fades rather than staying for ever. */
  if (S.highlight) {
    if (Date.now() > S.highlight.until) {
      S.highlight = null;
    } else {
      const [hx, hy] = S.highlight.cell;
      ctx.save();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 3;
      ctx.strokeRect(hx * px - 2, hy * px - 2, px + 4, px + 4);
      ctx.strokeStyle = '#e0a33c';
      ctx.lineWidth = 2;
      ctx.strokeRect(hx * px + 1, hy * px + 1, px - 2, px - 2);
      ctx.restore();
      setTimeout(() => { if (S.highlight) drawMap(); }, 700);
    }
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
  renderIssues();
  renderStart();
  renderConnections();
  renderPlanning();
  renderMode();
  renderProject();
  renderCharacters();
  renderDeferred();
  renderTerrain();
  renderStamps();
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

  /* TERRAIN THIS MAP DOES NOT CARRY YET. A blank water map has one legend
   * entry, and without this there was no way to paint anything else on it --
   * an island of grass could not be drawn at all. Adding one is one undoable
   * step and paints nothing. */
  const spare = (S.state.available_terrain || [])
    .filter((tr) => !filter || tr.metatile.toLowerCase().includes(filter)
                    || (tr.collision || '').toLowerCase().includes(filter));
  if (spare.length) {
    const head = el('div', 'pal-more');
    head.append(el('div', 'sub',
      `${spare.length} more in this project's tileset — click to add one to `
      + `this map`));
    list.append(head);
    spare.forEach((tr) => {
      const b = el('button', 'pal-item spare');
      b.type = 'button';
      b.title = `add ${tr.metatile} to this map's legend and select it`;
      const c = metatileCanvas(tr.metatile, 2);
      const img = el('canvas');
      img.width = c.width; img.height = c.height;
      img.getContext('2d').drawImage(c, 0, 0);
      b.append(img);
      const box = el('span');
      box.append(el('div', 'nm', `+  ${tr.metatile}`));
      box.append(el('div', 'sub',
        `${tr.collision}${tr.walkable ? '' : ' — not walkable'}  pal `
        + `${tr.palette}`));
      b.append(box);
      b.onclick = () => api('add_legend', {metatile: tr.metatile})
        .then((r) => { say(r.message); renderPalette(); }).catch(fail);
      list.append(b);
    });
  }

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

/* ======================================================== issue cards ====
 *
 * The SAME findings as before, read as a designer reads them. The grouping,
 * the headline, the consequence and the repair are all computed in
 * `nesmap/diagnostics.py`, because that is where the project's structure
 * lives; this function draws them and wires three actions.
 *
 * NOTHING IS HIDDEN BY BEING GROUPED. Every underlying finding is under
 * Technical details, verbatim, with its code, severity, map, coordinates and
 * full metadata, and the raw list is still in the snapshot, the logs and the
 * save decision.
 */
function renderIssues() {
  const box = $('issues');
  const issues = S.state.issues || [];
  const findings = S.state.findings || [];
  const errs = findings.filter((x) => x.severity === 'error').length;
  const warns = findings.filter((x) => x.severity === 'warning').length;
  const blocking = issues.filter((i) => i.blocking).length;

  /* The count says BOTH numbers -- how many things to fix, and how many
   * checks are behind them -- because grouping four checks into one issue
   * should not look like three checks going missing. */
  $('diagCount').textContent =
    `${blocking} to fix · ${errs} error${errs === 1 ? '' : 's'}` +
    (warns ? ` · ${warns} warning${warns === 1 ? '' : 's'}` : '');
  $('diagCount').className = 'chip ' + (errs ? 'failed' : 'saved');
  $('diagCount').title =
    `${issues.length} issue(s) presented from ${findings.length} check(s)`;

  box.innerHTML = '';
  renderReadiness();

  /* DESIGN MODE DOES NOT EXPAND THE LIST. The collapsed summary above is the
   * whole of it unless the designer opens Review issues, or unless something
   * URGENT is outstanding -- a refused save, a corrupt record, an unsafe
   * write. Those are not gameplay readiness and are never summarised away. */
  const design = (S.state.mode === 'design');
  const ready = S.state.readiness || {count: 0, urgent: []};
  const urgent = new Set();
  (ready.urgent || []).forEach((i) => (i.codes || []).forEach(
    (c) => urgent.add(c)));

  if (S.refusal) box.append(refusalCard(S.refusal));
  if (design && !S.reviewIssues) {
    const shown = issues.filter(
      (i) => (i.codes || []).some((c) => urgent.has(c)));
    shown.forEach((iss) => box.append(issueCard(iss)));
    box.hidden = !shown.length && !S.refusal;
    return;
  }
  box.hidden = false;
  if (!issues.length) {
    box.append(el('p', 'none',
      errs ? '' : 'Nothing to fix — this map is ready to save.'));
    return;
  }
  const order = {error: 0, warning: 1, info: 2};
  issues.slice()
    .sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3))
    .forEach((iss) => box.append(issueCard(iss)));
}

/* ONE LINE, COLLAPSED, AND IT STAYS COLLAPSED. No alert, no focus change, no
 * canvas movement, and never a failed-save indicator for something that saves
 * perfectly well. */
function renderReadiness() {
  const r = S.state.readiness || {summary: '—', count: 0};
  const sum = $('readySummary');
  sum.textContent = r.summary || '—';
  sum.className = r.errors ? 'warn' : 'ok';
  const body = $('readyBody');
  body.innerHTML = '';
  if (r.count) {
    body.append(el('p', 'small',
      `${r.errors} must be fixed before this can be exported, ` +
      `${r.warnings} to look at. The project saves either way.`));
    const b = el('button', 'primary', 'Review issues');
    b.type = 'button';
    b.title = 'show every issue in full, with repairs';
    b.onclick = () => { S.reviewIssues = true; renderIssues(); };
    body.append(b);
    if (S.reviewIssues) {
      const h = el('button', '', 'Hide again');
      h.type = 'button';
      h.onclick = () => { S.reviewIssues = false; renderIssues(); };
      body.append(h);
    }
  } else {
    body.append(el('p', 'small',
      'Nothing outstanding for gameplay. Capacity and save state are below.'));
  }
  if (r.urgent_count) {
    body.append(el('p', 'warn small',
      `${r.urgent_count} thing(s) are NOT gameplay readiness and are shown ` +
      `in full below.`));
  }
  /* IT IS NEVER REOPENED BY A REDRAW. A details element that re-expanded on
   * every repaint would be exactly the repeated alert this replaced. */
  $('readyBox').open = !!S.reviewIssues;
}

/* The starting position, said plainly, with no invented coordinate. */
function renderStart() {
  const st = (S.state && S.state.start) || {assigned: false, text: '—'};
  const chip = $('spawnChip');
  chip.textContent = st.assigned
    ? `(${st.cell[0]},${st.cell[1]})` + (st.walkable ? '' : ' BLOCKED')
    : 'unassigned';
  chip.className = 'chip ' + (st.assigned && st.walkable ? 'saved' : 'failed');
  chip.title = st.text || '';
  $('btnClearSpawn').disabled = !st.assigned;
  $('startChip').textContent = st.assigned
    ? (st.walkable ? 'SET' : 'BLOCKED') : 'UNASSIGNED';
  $('startChip').className = 'chip ' + (st.assigned && st.walkable
    ? 'saved' : 'failed');
  const box = $('startPanel');
  box.innerHTML = '';
  box.append(el('p', 'small', st.text || '—'));
  if (!st.assigned) {
    box.append(el('p', 'muted small',
      'Nothing is chosen for you. Press S, then click a walkable square. '
      + 'The project saves without one; it cannot be exported.'));
  } else if (!st.walkable) {
    box.append(el('p', 'warn small',
      'The player would start inside that and be unable to move. Paint the '
      + 'square walkable, or press S and move the start.'));
  }
  const set = el('button', st.assigned ? '' : 'primary',
                 st.assigned ? 'Move it (S)' : 'Set Starting Position (S)');
  set.type = 'button';
  set.onclick = () => setTool('spawn');
  box.append(set);
  if (st.assigned) {
    const clr = el('button', '', 'Clear');
    clr.type = 'button';
    clr.title = 'unassign it; the project still saves';
    clr.onclick = clearSpawn;
    box.append(clr);
  }
}

function issueCard(iss) {
  const card = el('div', 'issue ' + iss.severity);
  const h = el('h3');
  h.append(Object.assign(el('span', 'sev', iss.severity_label),
                         {title: `severity: ${iss.severity}`}));
  h.append(document.createTextNode(iss.headline));
  card.append(h);
  if (iss.where) card.append(el('p', 'where', iss.where));
  card.append(el('p', 'why', iss.consequence));
  card.append(el('p', 'fix', iss.repair));

  const acts = el('div', 'acts');
  if (iss.locate) {
    const b = el('button', '', 'Show on map');
    b.type = 'button';
    b.title = 'open that map and period, centre on the square and highlight it';
    b.onclick = () => showOnMap(iss);
    acts.append(b);
  } else if (iss.action) {
    const b = el('button', '', iss.action.label);
    b.type = 'button';
    b.title = iss.action.why;
    b.onclick = () => runIssueAction(iss);
    acts.append(b);
  }
  const lm = el('button', '', 'Learn more');
  lm.type = 'button';
  lm.title = 'open the guide page for this, beside the issue';
  lm.onclick = () => openGuide(iss.topic);
  acts.append(lm);
  card.append(acts);

  /* Technical details: every underlying finding, in full, and copyable. The
   * presentation above is a convenience; THIS is the record. */
  const det = el('details');
  det.append(el('summary', '',
    `Technical details — ${iss.checks} check${iss.checks === 1 ? '' : 's'}` +
    ` (${iss.codes.join(', ')})`));
  const pre = el('pre', 'mono');
  pre.textContent = iss.technical.map(technicalText).join('\n\n');
  det.append(pre);
  const copy = el('button', '', 'Copy');
  copy.type = 'button';
  copy.onclick = () => {
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(pre);
    sel.removeAllRanges();
    sel.addRange(range);
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    if (!ok && navigator.clipboard) {
      navigator.clipboard.writeText(pre.textContent).then(
        () => say('technical details copied'),
        () => say('select the text and copy it with Ctrl+C'));
    } else {
      say(ok ? 'technical details copied'
             : 'select the text and copy it with Ctrl+C');
    }
  };
  det.append(copy);
  card.append(det);
  return card;
}

/* One finding, with nothing dropped. Route identity is spelled out so two
 * routes that share a code AND a cell stay distinguishable -- which they must,
 * because a map can declare several paths ending on the same square. */
function technicalText(f) {
  const d = f.detail || {};
  const lines = [
    `[${(f.severity || '?').toUpperCase()} ${f.code}] ` +
    `${f.map || '<map set>'}` +
    (f.cell ? ` cell (${f.cell[0]},${f.cell[1]})` : ''),
    f.message,
  ];
  if (d.route !== undefined || d.start_label || d.goal_label) {
    lines.push(`route: ${d.route !== undefined ? '#' + d.route : '(implicit)'}` +
      `  ${d.start_label || '?'} ${d.start ? `(${d.start})` : ''}` +
      ` -> ${d.goal_label || d.destination || '?'}` +
      `${d.goal ? ` (${d.goal})` : ''}` +
      `  requirement=${d.requirement || '?'}`);
  }
  lines.push('detail: ' + JSON.stringify(d));
  return lines.join('\n');
}

async function showOnMap(iss) {
  const loc = iss.locate;
  if (!loc) return;
  try {
    if (loc.map !== S.state.map.name) await api('open_map', {map: loc.map});
    S.selected = loc.cell.slice();
    S.highlight = {cell: loc.cell.slice(), until: Date.now() + 6000};
    centreOn(loc.cell[0], loc.cell[1]);
    renderInspector();
    drawMap();
    const walk = loc.walkable === true ? 'walkable'
               : loc.walkable === false ? 'NOT walkable' : 'unknown';
    say(`(${loc.cell[0]},${loc.cell[1]}) — ${loc.terrain || '?'}, ${walk}` +
        (loc.landmarks.length ? `, landmark ${loc.landmarks.join(', ')}` : ''));
  } catch (e) { fail(e); }
}

function runIssueAction(iss) {
  const kind = iss.action && iss.action.kind;
  if (kind === 'artwork') openArt();
  else if (kind === 'capacity') {
    $('capacity').scrollIntoView({block: 'center'});
    say(iss.action.why);
  } else if (kind === 'periods') {
    say(iss.action.why);
    openGuide('periods');
  } else openGuide(iss.topic);
}

/* The refused-save card. The three facts a designer needs first, before any
 * detail: was anything written, what happened to the edits, and is there a
 * draft. Studio knows all three for certain, so it states them. */
function refusalCard(r) {
  const card = el('div', 'refusal');
  card.append(el('h3', '', r.headline));
  card.append(el('p', 'kept', r.guarantee));
  if (r.draft) {
    card.append(el('p', 'kept',
      `A draft WAS written to ${r.draft}. It is outside the project and ` +
      `labelled DRAFT — NOT A PROJECT.`));
  } else {
    card.append(el('p', 'why',
      'No draft has been written. Press Draft to keep this work outside the ' +
      'project.'));
  }
  card.append(el('p', 'why', `Refused by ${r.by}.`));
  if ((r.errors || []).length) {
    const det = el('details');
    det.append(el('summary', '', `Technical details — ${r.errors.length} line(s)`));
    const pre = el('pre', 'mono');
    pre.textContent = r.errors.join('\n');
    det.append(pre);
    card.append(det);
  }
  const acts = el('div', 'acts');
  const lm = el('button', '', 'Learn more');
  lm.type = 'button';
  lm.onclick = () => openGuide(r.topic || 'saving');
  acts.append(lm);
  const dismiss = el('button', '', 'Dismiss');
  dismiss.type = 'button';
  dismiss.onclick = () => { S.refusal = null; renderIssues(); };
  acts.append(dismiss);
  card.append(acts);
  return card;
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
  /* A MOVE CURSOR WHERE A GRAB WOULD WORK. Without it the only way to find out
   * whether Shift+drag had caught the screen was to try it, and a miss painted
   * terrain. */
  wrap.classList.toggle('grabView',
    !S.drag && canGrabView(S.hover[0], S.hover[1], ev.shiftKey));
  if (S.drag) continueDrag(ev);
  else if (S.pasting) drawMap();
  /* THE SQUARE IS CHECKED BEFORE THE CLICK. Moving a character is the one
   * gesture whose target can be refused outright -- another character, the
   * scanline budget -- so the answer is on screen before the commit rather
   * than after it. */
  else if (S.tool === 'npc' && S.npc !== null
           && inBounds(S.hover[0], S.hover[1])) {
    previewNpcAt(S.hover);
  }
  /* THE SAME BARGAIN FOR THE PLAYER'S START: the square is named and judged
   * before the click, because this is the other gesture that can be refused
   * outright and an author should not have to click to find out. */
  else if (S.tool === 'spawn' && inBounds(S.hover[0], S.hover[1])) {
    previewSpawnAt(S.hover);
  }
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

  /* Moving the NES screen is a property of the map, not of the editor, and
   * there are two ways in: the SCREEN TOOL, where a plain drag moves it and
   * nothing else, and SHIFT+DRAG as a shortcut for anyone who knows it. Shift
   * is needed for the shortcut because a bare press would otherwise swallow
   * every brush stroke crossing the box -- on this fixture, a third of the
   * map. */
  if (canGrabView(x, y, ev.shiftKey)) {
    S.drag = {kind: 'viewport', start: [x, y], last: [x, y],
              from: (S.state.map.init_view || [0, 0]).slice()};
    wrap.setPointerCapture(ev.pointerId);
    sayViewDrag(S.drag);
    drawMap();
    return;
  }
  if (S.playtestPicking) {
    /* BEFORE EVERY TOOL. The designer asked for this square and nothing else
     * should happen to it -- a playtest pick must not also paint. */
    S.playtestPicking = false;
    $('canvasWrap').classList.remove('picking');
    playtestFrom([x, y]);
    return;
  }
  if (S.tool === 'spawn') {
    setSpawnAt([x, y]);
    return;
  }
  if (S.tool === 'door') {
    if (S.doorPicking) finishArrivalPick([x, y]);
    else startDoorAt([x, y]);
    return;
  }
  if (S.tool === 'plan') {
    openPlanAt([x, y]);
    return;
  }
  if (S.tool === 'eyedropper') {
    api('eyedropper', {at: [x, y], rows: false}).then(renderPalette)
      .catch(fail);
    return;
  }
  if (S.tool === 'terrain') {
    S.drag = {kind: 'terrain', start: [x, y], last: [x, y], cells: [[x, y]]};
    wrap.setPointerCapture(ev.pointerId);
    previewTerrain(S.drag.cells);
    return;
  }
  if (S.tool === 'building') {
    /* DRAG OUT THE FOOTPRINT. The press is the top-left corner and the drag
     * sets the size, clamped to the preset's own limits -- which is why a
     * cottage stops growing at 10x8 instead of being refused afterwards. */
    S.drag = {kind: 'building', start: [x, y], last: [x, y]};
    wrap.setPointerCapture(ev.pointerId);
    previewBuilding([x, y], [x, y]);
    return;
  }
  if (S.tool === 'npc') {
    const idx = findNpcIndexAt([x, y]);
    if (idx !== null && idx !== S.npc) { selectNpc(idx); return; }
    if (S.npc === null) {
      say('no character selected -- click one, or pick it from the panel');
      return;
    }
    moveNpcTo([x, y]);
    return;
  }
  if (S.tool === 'stamp') {
    const name = $('stampPick').value;
    if (!name) { say('no stamp is saved yet'); return; }
    fetchPreview('stamp_preview', {name, at: [x, y]}, (p) => p.ok
      ? `${name} ${p.size[0]}×${p.size[1]} at (${x},${y})`
        + (p.conflicts.length ? ` — ${p.conflicts.length} thing(s) under it: `
           + p.conflicts.map((c) => c.what).join('; ') : '')
        + '. Release to place, Escape to cancel.'
      : 'cannot place: ' + p.blocked[0]);
    S.drag = {kind: 'stamp', start: [x, y], last: [x, y], name};
    wrap.setPointerCapture(ev.pointerId);
    return;
  }
  if (S.tool === 'fill') {
    /* A flood's extent is not known until the server has run it, so this one
     * warns AFTER the fact, on what was actually painted. */
    api('fill', {at: [x, y]})
      .then((r) => warnAbout(r.cells || [[x, y]], {after: true}))
      .catch(fail);
    return;
  }
  S.drag = {kind: S.tool, start: [x, y], last: [x, y],
            cells: S.tool === 'pencil' ? [[x, y]] : [], preview: []};
  if (S.tool !== 'pencil') S.drag.preview = [[x, y]];
  if (S.tool === 'pencil') warnAbout([[x, y]]);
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
    d.proposed = proposedView(d.start, [x, y]);
    sayViewDrag(d, [x, y]);
  } else if (d.kind === 'terrain') {
    line(d.last[0], d.last[1], x, y).forEach((c) => {
      if (inBounds(c[0], c[1])
          && !d.cells.some((p) => p[0] === c[0] && p[1] === c[1])) {
        d.cells.push(c);
      }
    });
    previewTerrain(d.cells);
  } else if (d.kind === 'building') {
    previewBuilding(d.start, [x, y]);
  } else if (d.kind === 'stamp') {
    fetchPreview('stamp_preview', {name: d.name, at: [x, y]},
                 (p) => p.ok ? `${d.name} at (${x},${y})`
                             : 'cannot place: ' + p.blocked[0]);
  }
  d.last = [x, y];
  drawMap();
  /* Warn about what the gesture COVERS SO FAR, as it grows. */
  if (d.kind === 'pencil') warnAbout(d.cells);
  else if (d.kind === 'rectangle') warnAbout(d.preview);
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
    if (d.cells.length) {
      api('stroke', {points: d.cells})
        .then(() => warnAbout(d.cells, {after: true})).catch(fail);
    } else clearWarn();
  } else if (d.kind === 'rectangle') {
    api('rectangle', {a: d.start, b: d.last, filled: true})
      .then(() => warnAbout(d.preview, {after: true})).catch(fail);
  } else if (d.kind === 'select') {
    api('select', {a: d.start, b: d.last, rows: false}).catch(fail);
  } else if (d.kind === 'viewport') {
    moveViewport(d.start, d.last);
  } else if (d.kind === 'terrain') {
    applyTerrain(d.cells);
  } else if (d.kind === 'building') {
    placeBuilding(d.start, d.last);
  } else if (d.kind === 'stamp') {
    clearPreview();
    api('stamp_place', {name: d.name, at: d.last})
      .then((p) => {
        if (!p.applied) { say('refused: ' + p.blocked[0]); return; }
        say(p.message);
        showNotice(p.conflicts, `the stamp ${d.name}`);
        return reloadRoutes();
      }).catch(fail);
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
  if (!inBounds(x, y)) return;
  /* SHIFT+RIGHT-CLICK IS PLAYTEST FROM HERE. Plain right-click keeps picking
   * up terrain, which designers have been using since MAP-2; the shortcut is
   * additive and the Playtest button offers the same thing visibly. */
  if (ev.shiftKey) {
    playtestFrom([x, y]);
    return;
  }
  api('eyedropper', {at: [x, y], rows: false}).then(renderPalette)
    .catch(fail);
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

/* ANYWHERE INSIDE THE BOX, not just its one-cell perimeter. The outline is a
 * thin rectangle on a 32-pixel grid; asking an author to hit it exactly, while
 * holding a modifier, is asking for a miss -- and a miss painted terrain
 * instead. The whole 16x15 area is the handle. */
function inViewportBox(x, y) {
  const [vx, vy] = S.state.map.init_view || [0, 0];
  return x >= vx && x < vx + VIEW_W && y >= vy && y < vy + VIEW_H;
}

function onViewportEdge(x, y) {
  const [vx, vy] = S.state.map.init_view || [0, 0];
  const onX = x === vx || x === vx + VIEW_W - 1;
  const onY = y === vy || y === vy + VIEW_H - 1;
  return inViewportBox(x, y) && (onX || onY);
}

/* Where the screen WOULD land for a drag from `from` to `to`, snapped to an
 * even square and clamped inside the map. The ghost and the commit both call
 * this, so what is drawn is exactly what is written -- a preview computed
 * separately from the action it previews is a preview that can lie. */
function proposedView(from, to) {
  const m = S.state.map;
  const [vx, vy] = m.init_view || [0, 0];
  let nx = Math.round((vx + (to[0] - from[0])) / 2) * 2;
  let ny = Math.round((vy + (to[1] - from[1])) / 2) * 2;
  nx = Math.min(Math.max(nx, 0), Math.max(0, m.width - VIEW_W));
  ny = Math.min(Math.max(ny, 0), Math.max(0, m.height - VIEW_H));
  return [nx, ny];
}

/* Could a press here start a screen drag? Used for the cursor as well as the
 * gesture, so the affordance and the behaviour cannot disagree. */
function canGrabView(x, y, shift) {
  return !!S.state && S.overlays.viewport && inBounds(x, y)
      && inViewportBox(x, y) && (shift || S.tool === 'screen');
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
  if (nx === vx && ny === vy) {
    say(`the NES screen stayed at (${vx}, ${vy}) — it moves in TWOS, ` +
        `because the attribute grid is anchored to pairs of squares, and ` +
        `this drag either ended where it began or is already hard against ` +
        `the edge of the map`);
    return;
  }
  /* The initial view is part of the map, and the session owns map edits, so
   * this goes through the same gate as everything else. */
  try {
    await api('move_viewport', {to: [nx, ny]});
    say(`NES screen moved from (${vx}, ${vy}) to (${nx}, ${ny}). ` +
        `Ctrl+Z puts it back.`);
  } catch (e) {
    if (e.status === 404) say('moving the NES screen is not available in this build');
    else fail(e);
  }
}

async function commitPaste(at) {
  S.pasting = false;
  try {
    const r = await api('paste', {at});
    say(`pasted ${r.changed} cell(s)` +
        (r.clipped ? `; ${r.clipped} fell outside and were CLIPPED` : ''));
    if (r.cells) await warnAbout(r.cells, {after: true});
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

/* ===================================================== MAP-6: proposals ===
 *
 * THE WHOLE WORKFLOW IS LOCAL, and the shape of this code is the argument for
 * it: there is no provider, no key, no upload and no fetch to anywhere but
 * Studio's own loopback service. A brief is DOWNLOADED or COPIED by the
 * designer; a reply is PASTED or read from a file inside the project. The
 * review below is the point of the feature -- nothing is applied that the
 * designer has not seen square by square.
 */

let PROP = null;        // the current plan, as the service computed it
let PROP_BRIEF = null;  // the last brief made, for the dialog's buttons
let PROP_BEFORE = null; // the rows as they were, for the before/after toggle

function propRegion() {
  if ($('propRegion').value !== 'selection') return null;
  const sel = S.state && S.state.selection;
  return sel ? sel.slice() : null;
}

function renderPropRegion() {
  const sel = S.state && S.state.selection;
  const note = $('propRegionNote');
  if ($('propRegion').value !== 'selection') {
    const m = S.state ? S.state.map : null;
    note.textContent = m ? `${m.width}×${m.height} squares` : '';
    note.className = 'muted small';
    return;
  }
  if (!sel) {
    note.textContent = 'nothing selected — press 5 and drag';
    note.className = 'warn small';
    return;
  }
  const w = Math.abs(sel[2] - sel[0]) + 1;
  const h = Math.abs(sel[3] - sel[1]) + 1;
  note.textContent = `(${Math.min(sel[0], sel[2])},${Math.min(sel[1], sel[3])})`
                   + ` ${w}×${h}`;
  note.className = 'muted small';
}

async function makeBrief() {
  if ($('propRegion').value === 'selection' && !propRegion()) {
    return say('select a region first: press 5 for Select and drag a box, or '
               + 'choose "the whole map"');
  }
  try {
    PROP_BRIEF = await api('proposal_brief', {
      selection: propRegion(), ask: $('propAsk').value, rows: false,
    }, {noRevision: true});
  } catch (e) { return fail(e); }
  const b = PROP_BRIEF;
  $('propBriefWhere').textContent =
    `${b.brief.map.name} · revision ${b.base_revision} · `
    + (b.whole_map ? 'the whole map' : `the rectangle [${b.selection}]`)
    + ` · brief ${b.brief_id}`;
  $('propPromptText').value = b.prompt;
  $('propBriefText').value = JSON.stringify(b.brief, null, 1);
  $('propPrivacy').textContent = b.privacy_note;
  $('propBriefDialog').showModal();
}

function downloadText(name, text, type) {
  /* A LOCAL DOWNLOAD, through a blob. No request leaves the page: the file is
   * built here out of text the page already has. */
  const blob = new Blob([text], {type: type || 'application/json'});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  say(`${name} saved to your downloads`);
}

async function copyText(text, what) {
  /* Clipboard first, and a selected textarea as the fallback -- a browser
   * that refuses the clipboard without a permission should not leave the
   * designer with nothing to copy. */
  try {
    await navigator.clipboard.writeText(text);
    say(`${what} copied`);
  } catch (e) {
    say(`${what} is selected below — press Ctrl+C`);
  }
}

function openPropImport(kind) {
  $('propImportPaste').hidden = kind !== 'paste';
  $('propImportFile').hidden = kind !== 'file';
  $('propImportWhy').hidden = true;
  $('propImportDialog').dataset.kind = kind;
  $('propImportDialog').showModal();
}

async function importProposal() {
  const kind = $('propImportDialog').dataset.kind;
  const body = {selection: propRegion()};
  if (kind === 'file') body.path = $('propImportPath').value.trim();
  else body.text = $('propImportText').value;
  try {
    PROP = await api('proposal_import', body);
  } catch (e) {
    /* A REFUSAL IS THE POINT, so it is shown IN the dialog beside the text
     * that caused it rather than in a status line the designer has to go
     * looking for. */
    const why = $('propImportWhy');
    why.textContent = String(e.message || e);
    why.hidden = false;
    return;
  }
  $('propImportDialog').close();
  PROP_BEFORE = S.state.map.rows.slice();
  renderProposal();
  showPanel('work');
  drawMap();
}

async function chooseProposal(enabled, excluded) {
  const body = {};
  if (enabled !== undefined) body.enabled = enabled;
  if (excluded !== undefined) body.excluded = excluded;
  try {
    PROP = await api('proposal_choose', body);
  } catch (e) { return fail(e); }
  renderProposal();
  drawMap();
}

async function discardProposal() {
  try { await api('proposal_discard', {}); } catch (e) { /* gone anyway */ }
  PROP = null;
  PROP_BEFORE = null;
  renderProposal();
  drawMap();
  say('proposal discarded — nothing was changed by looking at it');
}

async function applyProposal() {
  if (!PROP) return;
  const ok = await ask(
    'Apply this proposal?',
    `${PROP.enabled.length} operation(s), ${PROP.changed} square(s). It `
    + 'arrives as ONE undo step. Nothing is saved or exported.');
  if (!ok) return;
  try {
    const done = await api('proposal_apply', {
      enabled: PROP.enabled,
      excluded: (S.propExcluded || []),
      expect_revision: PROP.expect_revision || S.state.map.revision,
    });
    PROP = null;
    PROP_BEFORE = null;
    S.propExcluded = [];
    S.propShowBefore = false;
    renderProposal();
    await afterMapChange();
    drawMap();
    say(done.message || 'applied');
  } catch (e) { fail(e); }
}

function renderProposal() {
  const box = $('propReview');
  const chip = $('propChip');
  box.innerHTML = '';
  if (!PROP) {
    box.hidden = true;
    chip.textContent = '—';
    chip.className = 'chip';
    return;
  }
  box.hidden = false;
  chip.textContent = `${PROP.changed} square(s)`;
  chip.className = 'chip ' + (PROP.applicable ? 'saved' : 'failed');

  if (PROP.summary) box.append(el('p', 'small', PROP.summary));
  box.append(el('p', 'muted small',
    `${PROP.source === 'file' ? 'from a file' : 'pasted'} · `
    + `${PROP.operations.length} operation(s) · `
    + (PROP.whole_map ? 'the whole map' : `inside [${PROP.selection}]`)));
  if (PROP.brief_mismatch) {
    box.append(el('p', 'warn small', PROP.brief_mismatch));
  }
  if (PROP.staleness && PROP.staleness.stale) {
    box.append(el('p', 'warn small', PROP.staleness.message));
  }

  /* ---- the before/after toggle ------------------------------------- */
  const row = el('div', 'row tight');
  const toggle = el('button', S.propShowBefore ? '' : 'active',
                    S.propShowBefore ? 'Showing: before' : 'Showing: after');
  toggle.type = 'button';
  toggle.id = 'propToggle';
  toggle.title = 'show the map as it is, or as it would be';
  toggle.onclick = () => {
    S.propShowBefore = !S.propShowBefore;
    renderProposal();
    drawMap();
  };
  row.append(toggle);
  const all = el('button', '', 'Accept all');
  all.type = 'button';
  all.id = 'propAcceptAll';
  all.onclick = () => chooseProposal(PROP.operations.map((o) => o.id), []);
  const none = el('button', '', 'Reject all');
  none.type = 'button';
  none.id = 'propRejectAll';
  none.onclick = () => chooseProposal([], []);
  row.append(all, none);
  box.append(row);

  /* ---- one card per operation -------------------------------------- */
  PROP.operations.forEach((op) => {
    const card = el('div', 'conn prop-op'
      + (op.state === 'blocked' || op.state === 'outside' ? ' broken' : ''));
    const head = el('div', 'row tight');
    const tick = document.createElement('input');
    tick.type = 'checkbox';
    tick.id = `propOp-${op.id}`;
    tick.checked = op.state === 'enabled';
    tick.disabled = op.state === 'blocked' || op.state === 'outside';
    tick.onchange = () => {
      const want = new Set(PROP.operations
        .filter((o) => o.state === 'enabled').map((o) => o.id));
      if (tick.checked) want.add(op.id); else want.delete(op.id);
      chooseProposal([...want], S.propExcluded || []);
    };
    const lab = document.createElement('label');
    lab.htmlFor = tick.id;
    lab.textContent = op.label;
    head.append(tick, lab);
    card.append(head);
    card.append(el('div', 'sub muted',
      `${op.action}${op.brush ? ' · ' + op.brush : ''}`
      + `${op.preset ? ' · ' + op.preset : ''} · ${op.changed} square(s)`
      + (op.excluded ? ` · ${op.excluded} excluded` : '')));
    if (op.state === 'orphaned') {
      card.append(el('div', 'warn small',
        'held back: ' + op.orphan_because.join('; ')
        + '. Accept what it needs, or reject it.'));
    }
    (op.blocked || []).forEach((why) =>
      card.append(el('div', 'warn small', why)));
    (op.warnings || []).forEach((why) =>
      card.append(el('div', 'muted small', why)));
    if (op.unit_note) card.append(el('div', 'muted small', op.unit_note));
    if (op.state === 'enabled' && op.divisible && op.changed) {
      const show = el('button', '', 'Show the squares…');
      show.type = 'button';
      show.onclick = () => showOpCells(op);
      card.append(show);
    }
    if (op.door_note) card.append(el('div', 'muted small', op.door_note));
    if (op.approach_note) {
      card.append(el('div', 'warn small', op.approach_note));
    }
    box.append(card);
  });

  /* ---- what it does to the project's own checks --------------------- */
  const f = PROP.findings || {};
  const fbox = el('div', 'panel small');
  fbox.append(el('h3', '', 'What the checks say'));
  fbox.append(el('p', 'muted small',
    `${f.unchanged_count || 0} problem(s) were already there and still are`));
  (f.new || []).forEach((n) => fbox.append(el('p', 'warn small',
    `NEW: ${n.code}${n.cell ? ' at (' + n.cell + ')' : ''} — ${n.message}`)));
  (f.fixed || []).forEach((n) => fbox.append(el('p', 'small',
    `fixed: ${n.code}${n.cell ? ' at (' + n.cell + ')' : ''}`)));
  if (!(f.new || []).length) {
    fbox.append(el('p', 'small', 'this proposal adds no new problems'));
  }
  box.append(fbox);

  if (PROP.outside_selection && PROP.outside_selection.length) {
    box.append(el('p', 'warn small',
      `${PROP.outside_selection.length} square(s) fall outside your `
      + 'selection. Studio will not widen it: expand the selection and make a '
      + 'fresh brief, or ask for the work to move.'));
  }
  if (PROP.overlaps && PROP.overlaps.length) {
    box.append(el('p', 'muted small',
      `${PROP.overlaps.length} square(s) are written by more than one `
      + 'operation; the later one wins and both are named on the map.'));
  }

  const foot = el('div', 'row tight');
  const apply = el('button', 'primary', `Apply ${PROP.changed} square(s)`);
  apply.type = 'button';
  apply.id = 'propApply';
  apply.disabled = !PROP.applicable
                || (PROP.staleness && PROP.staleness.stale);
  apply.onclick = applyProposal;
  const drop = el('button', '', 'Discard');
  drop.type = 'button';
  drop.id = 'propDiscard';
  drop.onclick = discardProposal;
  foot.append(apply, drop);
  box.append(foot);
  box.append(el('p', 'muted small', PROP.note));
}

function showOpCells(op) {
  /* EXCLUDING ONE SQUARE AT A TIME. The list is the operation's own squares;
   * ticking one off re-plans the whole proposal, because the shaping around
   * the gap has to be recomputed rather than trimmed. */
  const box = $('propReview');
  const list = el('div', 'panel small');
  list.append(el('h3', '', `${op.label}: ${op.cells.length} square(s)`));
  list.append(el('p', 'muted small',
    'Untick a square to leave it out. The rest is shaped again around the '
    + 'gap.'));
  op.cells.slice(0, 200).forEach((c) => {
    const rowEl = el('div', 'row tight');
    const tick = document.createElement('input');
    tick.type = 'checkbox';
    tick.checked = !(S.propExcluded || [])
      .some((e) => e[0] === c.cell[0] && e[1] === c.cell[1]);
    tick.onchange = () => {
      const out = (S.propExcluded || []).filter(
        (e) => !(e[0] === c.cell[0] && e[1] === c.cell[1]));
      if (!tick.checked) out.push(c.cell.slice());
      S.propExcluded = out;
      chooseProposal(undefined, out);
    };
    const lab = el('span', 'small mono',
      `(${c.cell[0]},${c.cell[1]}) ${c.before || '—'} → ${c.after}`
      + (c.reason === 'shaped' ? '  (shaped by the rule)' : ''));
    rowEl.append(tick, lab);
    list.append(rowEl);
  });
  if (op.cells.length > 200) {
    list.append(el('p', 'muted small',
      `${op.cells.length - 200} more not listed`));
  }
  box.append(list);
  list.scrollIntoView({block: 'nearest'});
}

async function showSchema() {
  let sch;
  try {
    sch = await api('proposal_schema', {rows: false}, {noRevision: true});
  } catch (e) { return fail(e); }
  $('propSchemaText').value = JSON.stringify(sch, null, 1);
  $('propSchemaDialog').showModal();
}

async function afterMapChange() {
  await reloadRoutes();
  await Promise.all([refreshConnections(), refreshPlanning()]);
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
  /* RECORD THE REFUSAL so the right-hand panel can explain it properly. A
   * modal that is dismissed takes its explanation with it, and the three
   * things a designer needs to know -- nothing written, edits kept, draft or
   * no draft -- are exactly the things they will want to re-read. */
  noteRefusal(r, null);
  const detail = (r.errors || []).join('\n');
  if (await ask(`Refused by ${r.by} — nothing was written`,
                `${detail}\n\n${REFUSAL_GUARANTEE}\n\n` +
                `Save a DRAFT outside the live project?`)) {
    try {
      const d = await api('save_draft', {});
      noteRefusal(r, d.path);
      say(`draft written to ${d.path}`);
    } catch (e) { fail(e); }
  } else {
    say(`refused by ${r.by}; nothing written, edits retained, no draft`);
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
  // SWITCHING MAPS CHANGES BOTH CROSS-MAP PANELS, because both are about
  // this map's relationship to the others.
  $('mapSel').onchange = (e) => guard(() => api('open_map',
    {map: e.target.value}).then(afterMapChange));
  $('periodSel').onchange = (e) => e.target.value && guard(() =>
    api('open_map', {map: e.target.value}).then(afterMapChange));
  /* UNDO CAN TAKE BACK A DOOR OR A MARKER, and neither is in the snapshot:
   * connections are found by scanning every other map and planning markers
   * are editor metadata. A redraw that refreshed only the routes left the
   * connections panel showing a door that had just been undone. */
  $('btnUndo').onclick = () => api('undo', {})
    .then(() => { clearWarn(); return afterMapChange(); }).catch(fail);
  $('btnRedo').onclick = () => api('redo', {})
    .then(() => { clearWarn(); return afterMapChange(); }).catch(fail);
  $('btnSave').onclick = saveProject;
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
  /* Help opens the PANEL, on the page for whatever tool is in hand. The old
   * modal key list is still there, one click deeper, for someone who wants
   * only the keys. */
  $('btnHelp').onclick = () => openGuide(toolHelpTopic());
  $('btnKeys').onclick = () => { $('helpText').textContent = HELP;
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
    /* HELP SHORTCUTS STAY OUT OF TEXT FIELDS. `?` is a character someone may
     * legitimately type into the guide's own search box, and `g` and `f` are
     * letters. A shortcut that fires while a field has focus is a shortcut
     * that eats typing. */
    if (ev.target.matches('input, select, textarea')) return;
    const k = ev.key.toLowerCase();
    /* F5 IS PLAYTEST, and the browser must not reload -- a reload would
     * throw away the unsaved editing session this exists to let you walk. */
    if (k === 'f5') {
      ev.preventDefault();
      startPlaytest();
      return;
    }
    if (ev.key === '?' || (k === '/' && ev.shiftKey)) {
      ev.preventDefault();
      openGuide(toolHelpTopic());
      return;
    }
    if (k === 'escape' && S.panel === 'guide') {
      ev.preventDefault();
      showPanel('work');
      return;
    }
    if (ev.ctrlKey && k === 'z') { ev.preventDefault(); $('btnUndo').click(); }
    else if (ev.ctrlKey && (k === 'y' || (k === 'z' && ev.shiftKey))) {
      ev.preventDefault(); $('btnRedo').click();
    } else if (ev.ctrlKey && k === 's') { ev.preventDefault(); doSave(); }
    else if (ev.ctrlKey && k === 'c') { ev.preventDefault(); $('btnCopy').click(); }
    else if (ev.ctrlKey && k === 'v') { ev.preventDefault(); $('btnPaste').click(); }
    else if (k === 'escape') {
      /* Escape cancels an automatic preview first: it is the thing most
       * likely to be on screen and most alarming to leave there. */
      if (S.playtestPicking) {
        S.playtestPicking = false;
        $('canvasWrap').classList.remove('picking');
        say('playtest pick cancelled -- nothing was changed');
      }
      else if (S.doorPicking) {
        /* BACK TO THE DOOR, not out of the gesture: the designer went to
         * another map to look at it, and cancelling should return them. */
        S.doorPicking = null;
        if (DOOR && DOOR.pending) {
          finishArrivalPick(DOOR.pending.enter || [0, 0]);
        }
        say('arrival pick cancelled');
      }
      else if (PREVIEW || S.drag) { clearPreview(); S.drag = null; drawMap();
                               say('cancelled'); }
      else $('btnCancel').click();
    }
    else if (k === ' ') { S.spaceHeld = true; }
    else if (ev.key === 'Shift' && S.hover) {
      wrap.classList.toggle('grabView',
        !S.drag && canGrabView(S.hover[0], S.hover[1], true));
    }
    else if (k === 'g') { S.grid = !S.grid; drawMap(); }
    else if (k === 'f') fitMap();
    else if (k === 'n') setZoom(1, S.hover);
    else if ('123456789'.includes(k)) {
      setTool(['pencil', 'rectangle', 'fill', 'eyedropper', 'select',
               'screen', 'terrain', 'building', 'stamp'][+k - 1]);
    }
    else if (k === '0') setTool('npc');
    else if (k === 's' && !ev.ctrlKey) setTool('spawn');
    else if (k === 'd' && !ev.ctrlKey) setTool('door');
    else if (k === 'm' && !ev.ctrlKey) setTool('plan');
    else if (k === 'delete' || k === 'backspace') {
      if (S.tool === 'npc' && S.npc !== null) {
        ev.preventDefault();
        removeNpcFlow(S.npc);
      }
    }
    else if (k === 'p' && S.hover && inBounds(S.hover[0], S.hover[1])) {
      /* PIN OR RELEASE the cell under the cursor. A pin is the designer
       * overruling the rule, so it is one key and it reports which way it
       * went rather than toggling silently. */
      const [hx, hy] = S.hover;
      const already = (S.state.pins || [])
        .some((c) => c[0] === hx && c[1] === hy);
      api('pin', {cell: [hx, hy], pinned: !already})
        .then((r) => say(r.changed
          ? (r.pinned
             ? `(${hx},${hy}) pinned on ${r.terrain} — terrain brushes will `
               + `leave it alone`
             : `(${hx},${hy}) released; brushes may shape it again`)
          : 'no change')).catch(fail);
    }
  });
  document.addEventListener('keyup', (ev) => {
    if (ev.key === ' ') S.spaceHeld = false;
    if (ev.key === 'Shift' && S.hover) {
      wrap.classList.toggle('grabView',
        !S.drag && canGrabView(S.hover[0], S.hover[1], false));
    }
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
  /* CONTEXTUAL, not intrusive: if the guide is open it follows the tool; if
   * it is not, choosing a tool does not yank the panel open. */
  if (S.panel === 'guide' && GUIDE_BY_TOOL[t]) renderGuide(GUIDE_BY_TOOL[t]);
  document.querySelectorAll('.tool').forEach((b) =>
    b.classList.toggle('active', b.dataset.tool === t));
  wrap.classList.toggle('picking', t === 'eyedropper' || t === 'fill');
  wrap.classList.toggle('screenTool', t === 'screen');
  if (!['terrain', 'building', 'stamp', 'npc', 'spawn', 'door',
        'plan'].includes(t)) {
    clearPreview();
  }
  say({pencil: 'pencil: drag to paint',
       rectangle: 'rectangle: drag two corners',
       fill: 'fill: click a cell to flood from THERE',
       eyedropper: 'pick: click to take the brush under the cursor',
       select: 'select: drag a box, then Ctrl+C',
       screen: 'screen: drag anywhere inside the dashed outline to move the ' +
               'first screen the player sees. No modifier needed here.',
       terrain: 'terrain: drag to paint, and the rule shapes what follows. ' +
                'Green is what you drew, amber is what the rule reached.',
       building: 'building: drag out a footprint. The door and the square in ' +
                 'front of it are shown before you release.',
       stamp: 'stamp: click to place the saved stamp, whole or not at all.',
       npc: 'characters: click one to select it, then click a square to move '
            + 'it. Every other field stays exactly as it is. Delete removes '
            + 'one, with its references checked first.',
       door: 'door: click the square the door is ON, then choose where it '
             + 'goes. A door lives on two maps at once, so Studio makes both '
             + 'ends in one step -- and one undo takes both back.',
       plan: 'plan: click a square to plan a chest, a searchable, a trigger '
             + 'or an encounter area. NONE OF IT IS PLAYABLE -- the engine '
             + 'has no runtime for any of them -- but the intent is kept.',
       spawn: 'player start: click a WALKABLE square to set where the player '
              + 'arrives. The square under the pointer is named and checked '
              + 'before you click. Ctrl+Z takes it back; Clear unassigns it.'
      }[t]);
  /* The start marker is what this tool edits, so it comes on with the tool --
   * the same bargain the screen tool makes. */
  /* A door is a transition, and the transition overlay is what shows them. */
  if (t === 'door' && !S.overlays.transitions) {
    S.overlays.transitions = true;
    const box = $('overlays').querySelectorAll('input')[
      OVERLAY_DEFS.findIndex(([k]) => k === 'transitions')];
    if (box) box.checked = true;
    drawMap();
  }
  if (t === 'spawn' && !S.overlays.spawn) {
    S.overlays.spawn = true;
    const box = $('overlays').querySelectorAll('input')[
      OVERLAY_DEFS.findIndex(([k]) => k === 'spawn')];
    if (box) box.checked = true;
    drawMap();
  }
  /* The tool only works with its own overlay on, so turning it on is part of
   * choosing it rather than a second thing to remember. */
  if (t === 'screen' && !S.overlays.viewport) {
    S.overlays.viewport = true;
    const box = $('overlays').querySelectorAll('input')[
      OVERLAY_DEFS.findIndex(([k]) => k === 'viewport')];
    if (box) box.checked = true;
    drawMap();
  }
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

/* ============================ MAP-4-R2: modes, the project, the characters ==
 *
 * THE ONE IDEA. Saving a project and exporting a playable result are different
 * acts with different guarantees, and giving them one button is what made a
 * designer unable to keep an unfinished village. They are two buttons now, and
 * the panel says which of four states the project is in rather than one word.
 */

/* ------------------------------------------------------------- the modes -- */

async function setMode(mode) {
  try {
    const out = await api('mode', {mode, rows: false});
    say(out.message || `${mode} mode`);
  } catch (e) { fail(e); }
}

function renderMode() {
  const mode = (S.state && S.state.mode) || 'design';
  $('modeDesign').setAttribute('aria-checked', String(mode === 'design'));
  $('modePlayable').setAttribute('aria-checked', String(mode === 'playable'));
  $('modeDesign').classList.toggle('active', mode === 'design');
  $('modePlayable').classList.toggle('active', mode === 'playable');
  document.body.classList.toggle('playable', mode === 'playable');
}

/* ----------------------------------------------------------- the project -- */

function renderProject() {
  const p = (S.state && S.state.project) || {};
  const box = $('projectPanel');
  const chip = $('projectChip');
  box.innerHTML = '';
  /* WHICH PROJECT, by name, at the top of its own panel. After New Project or
   * Open, this is the only thing on screen that says where the work is
   * going. */
  box.append(el('p', 'small mono', projectLabel()));

  /* FOUR STATES, TOLD APART. Unsaved edits, a saved project, outstanding
   * export blockers and the last successful export are four different facts
   * and used to be one word. */
  if (p.unsaved) {
    chip.className = 'chip dirty';
    chip.textContent = 'unsaved';
  } else if (p.project_saved) {
    chip.className = 'chip saved';
    chip.textContent = p.exportable ? 'saved · ready' : 'saved';
  } else {
    chip.className = 'chip';
    chip.textContent = 'not saved yet';
  }

  const line = (cls, text) => box.append(el('p', cls, text));
  if (p.unsaved) {
    line('warn', `Unsaved edits in ${p.unsaved_maps.join(', ') || 'this map'}.`
                 + ' Save project keeps them, conflicts and all.');
  } else if (p.project_saved) {
    line('', `Project saved${p.project_saved_at
      ? ' at ' + p.project_saved_at.replace('T', ' ').replace('Z', ' UTC')
      : ''}.`);
  } else {
    line('muted', 'Nothing saved yet. Save project keeps your work whether or '
                  + 'not it is playable.');
  }

  if (p.export_blockers) {
    line('warn', `${p.export_blockers} thing(s) must be fixed before this can `
                 + `be exported: ${p.export_blocker_codes.join(', ')}.`);
    const b = el('button', '', 'Show me what');
    b.type = 'button';
    b.onclick = () => { setMode('playable'); $('issues').scrollIntoView(
      {block: 'center'}); };
    box.append(b);
  } else if (!p.compiler_available) {
    line('warn', 'No engine compiler is available here, so nothing can be '
                 + 'exported. Editing and saving work as normal.');
  } else {
    line('ok', 'Nothing is blocking an export.');
  }

  const last = p.last_export || {};
  if (last.at) {
    line('muted small',
         `Last playable export: ${last.at.replace('T', ' ').replace('Z', '')}`
         + ` UTC, ${(last.maps || []).length} map(s), revision `
         + `${(last.revision || '').slice(0, 8)}.`);
  } else {
    line('muted small', 'Nothing has been exported from this project yet.');
  }
  const attempt = p.last_export_attempt;
  if (attempt && attempt.ok === false) {
    line('warn small',
         `The last export attempt was refused by ${attempt.refused_by}. `
         + `The previous export is untouched.`);
  }
  line('muted small', p.rom_note || '');
}

async function saveProject() {
  say('saving the project…');
  try {
    const out = await api('save_project', {});
    say(out.message);
  } catch (e) { fail(e); }
}

async function exportPlayable() {
  const p = (S.state && S.state.project) || {};
  if (p.export_blockers) {
    const go = await ask(
      'There are things to fix first',
      `${p.export_blockers} thing(s) will stop this exporting:\n` +
      `${p.export_blocker_codes.join(', ')}\n\n` +
      `Trying anyway is safe -- a refused export changes nothing and loses ` +
      `nothing. Try it?`);
    if (!go) { setMode('playable'); return; }
  }
  say('validating and compiling…');
  $('projectChip').className = 'chip validating';
  let r;
  try {
    r = await api('export_playable', {});
  } catch (e) { return fail(e); }
  if (r.ok) {
    say(`${r.message} — ${r.rom_note}`);
    S.refusal = null;
    await reloadRoutes();
    return;
  }
  noteRefusal(r, null);
  const detail = (r.errors || []).join('\n');
  if (r.stage === 'destructive' || r.stage === 'shared') {
    // Unchanged from before: these two have a deliberate confirmation.
    return doSaveConfirmations(r);
  }
  if (await ask(`Not exported — refused by ${r.by}`,
                `${detail}\n\nYour work is safe: the editable project is `
                + `exactly as it was and so is the last playable export.\n\n`
                + `Save a DRAFT outside the project as well?`)) {
    try {
      const d = await api('save_draft', {});
      noteRefusal(r, d.path);
      say(`draft written to ${d.path}`);
    } catch (e) { fail(e); }
  } else {
    say(`not exported; nothing was written and nothing was lost`);
  }
}

async function doSaveConfirmations(r) {
  if (r.stage === 'destructive') {
    if (await ask('This export deletes authored content',
                  r.errors.join('\n') + '\n\nExport anyway?')) {
      const again = await api('export_playable', {allow_destructive: true});
      if (again.ok) { say(again.message); await reloadRoutes(); return; }
      r = again;
    } else { say('export refused; the previous one is intact'); return; }
  }
  if (r.stage === 'shared') {
    if (await ask('Shared resources',
                  r.errors.join('\n') +
                  `\n\nTake a LOCAL COPY of ${(r.links || []).join(', ')} ` +
                  `into this project?`)) {
      const again = await api('export_playable',
                              {allow_destructive: true, localize: true});
      if (again.ok) { say(again.message); await reloadRoutes(); return; }
      r = again;
    } else { say('export cancelled; nothing was written'); return; }
  }
  say(`not exported: refused by ${r.by}`);
}

/* -------------------------------------------------------- the characters -- */

function renderCharacters() {
  const c = (S.state && S.state.characters) || {npcs: [], limits: {}};
  const box = $('charsPanel');
  const chip = $('charsChip');
  box.innerHTML = '';
  const stuck = c.npcs.filter((n) => n.walkable === false);
  chip.className = 'chip ' + (stuck.length ? 'dirty' : 'saved');
  chip.textContent = `${c.npcs.length}`
    + (stuck.length ? ` · ${stuck.length} stuck` : '')
    + (c.hidden ? ' · hidden' : '')
    + (c.locked ? ' · locked' : '');
  $('charsHidden').checked = !c.hidden;
  $('charsLocked').checked = !!c.locked;

  if (c.hidden) {
    box.append(el('p', 'warn small',
      'Characters are hidden. They are STILL in the project and still checked '
      + 'when you export — hiding changes the picture, not the data.'));
  }
  if (c.locked) {
    box.append(el('p', 'muted small',
      'Locked: characters cannot be edited. The scenery beneath them still '
      + 'can. (A lock is not a terrain pin — those are separate.)'));
  }
  if (!c.npcs.length) {
    box.append(el('p', 'muted', 'No characters on this map.'));
  }
  c.npcs.forEach((n) => {
    const row = el('div', 'npc' + (n.walkable === false ? ' stuck' : '')
                   + (S.npc === n.index ? ' active' : ''));
    const b = el('button', 'npc-pick');
    b.type = 'button';
    b.innerHTML = '';
    b.append(el('span', 'nm', `${n.name}`));
    b.append(el('span', 'sub',
      `#${n.index} · ${n.at ? `(${n.at[0]},${n.at[1]})` : 'no position'}`
      + ` · ${n.facing} · ${n.behaviour} · interact ${n.interact}`
      + (n.flags.length ? ` · ${n.flags.join(',')}` : '')
      + (n.walkable === false ? ` · STUCK on ${n.terrain}` : '')
      + (n.inside_map === false ? ' · OFF THE MAP' : '')));
    if (Object.keys(n.other || {}).length) {
      b.append(el('span', 'sub',
        'also carries: ' + Object.keys(n.other).join(', ')
        + ' (preserved, not understood by this build)'));
    }
    b.onclick = () => selectNpc(n.index);
    row.append(b);
    /* THE FIELDS THE RUNTIME ACTUALLY READS, on the selected character only --
     * five controls under every character would be a wall of dropdowns. Each
     * one says what the engine does with it. */
    if (S.npc === n.index && !c.locked) row.append(npcFields(n));
    box.append(row);
  });

  const lim = c.limits || {};
  box.append(el('p', 'muted small',
    `This engine keeps ${lim.per_map_active} active per map, `
    + `${lim.per_scanline} per scanline, ${lim.per_map_format} in the format.`));
  if (!c.locked) {
    const add = el('button', '', 'Add a character…');
    add.type = 'button';
    add.onclick = addNpcFlow;
    box.append(add);
  }
}

/* The editable fields of one character. The options and the explanations come
 * from the service -- `npc_field_options` -- because what the runtime reads is
 * the engine's business and not this file's. */
function npcFields(n) {
  const box = el('div', 'npc-fields');
  const opts = NPC_OPTS || {};
  const field = (name, node, hint) => {
    const row = el('div', 'row tight');
    row.append(el('label', '', name));
    row.append(node);
    if (hint) {
      const q = el('span', 'muted small hint', ' ?');
      q.title = hint;
      row.append(q);
    }
    box.append(row);
  };

  const face = el('select');
  fillSelect(face, ((opts.facing || {}).values || []).map((v) => [v, v]),
             n.facing);
  face.onchange = () => setNpcField(n.index, 'facing', face.value);
  field('Facing', face, (opts.facing || {}).means);

  const beh = el('select');
  fillSelect(beh, ((opts.behaviour || {}).values || []).map((v) => [v, v]),
             n.behaviour);
  beh.onchange = () => setNpcField(n.index, 'behaviour', beh.value);
  field('Behaviour', beh, (opts.behaviour || {}).means);

  const look = el('select');
  const looks = (opts.appearance || {}).values || [];
  fillSelect(look, looks.map((v) => [v, v]), n.appearance || looks[0]);
  look.disabled = looks.length <= 1;
  look.onchange = () => setNpcField(n.index, 'appearance', look.value);
  field('Appearance', look, (opts.appearance || {}).means);
  if ((opts.appearance || {}).single_valued) {
    box.append(el('p', 'muted small',
      'This project has one compiled sprite set, which is the engine\'s rule '
      + '— the byte is read, it just cannot express a difference yet.'));
  }

  const solid = el('input');
  solid.type = 'checkbox';
  solid.checked = (n.flags || []).includes('solid');
  solid.onchange = () => setNpcField(n.index, 'solid', solid.checked);
  field('Solid', solid, (opts.solid || {}).means);

  const inter = el('input');
  inter.type = 'number';
  inter.min = 0;
  inter.max = 255;
  inter.size = 4;
  inter.value = n.interact || 0;
  inter.onchange = () => setNpcField(n.index, 'interact', +inter.value || 0);
  field('Interaction id', inter, (opts.interact || {}).means);
  box.append(el('p', 'warn small',
    'Pressing A beside this character publishes the id and flashes the '
    + 'screen. NOTHING DISPLAYS TEXT: this engine has no dialogue '
    + 'interpreter, so a line you write here is a draft, not something a '
    + 'player will see.'));

  const draft = el('button', '', 'Dialogue draft…');
  draft.type = 'button';
  draft.title = 'kept with the project, never exported, not playable';
  draft.onclick = () => draftDialogueFor(n.index);
  box.append(draft);
  return box;
}

let NPC_OPTS = null;

async function npcOptions() {
  if (NPC_OPTS) return NPC_OPTS;
  try {
    NPC_OPTS = await api('npc_field_options', {rows: false},
                         {noRevision: true});
  } catch (e) { NPC_OPTS = {}; }
  return NPC_OPTS;
}

async function setNpcField(index, field, value) {
  try {
    const r = await api('npc_field', {index, field, value});
    say(r.message);
    await reloadRoutes();
    renderCharacters();
  } catch (e) { fail(e); }
}

function selectNpc(index) {
  S.npc = index;
  const n = ((S.state.characters || {}).npcs || [])
    .find((x) => x.index === index);
  if (n && n.at) {
    S.highlight = {cell: n.at.slice(), until: Date.now() + 6000};
    centreOn(n.at[0], n.at[1]);
  }
  setTool('npc');
  npcOptions().then(renderCharacters);
  renderCharacters();
  drawMap();
  if (n) {
    say(`${n.name} selected — click a square to move, or use the panel. `
        + `Every other field stays exactly as it is.`);
  }
}

async function addNpcFlow() {
  const name = prompt('Name for the new character');
  if (!name) return;
  if (!S.hover || !inBounds(S.hover[0], S.hover[1])) {
    say('hover the square you want them on, then add');
    return;
  }
  try {
    const out = await api('npc_add', {name, at: S.hover});
    clearWarn();            // see moveNpcTo: the old caution is now a lie
    say(out.message);
    S.npc = out.index;
  } catch (e) { say('refused: ' + e.message); }
}

async function previewNpcAt(cell) {
  if (S.npc === null) return null;
  return fetchPreview('npc_preview', {index: S.npc, at: cell}, (p) => {
    if (p.blocked && p.blocked.length) return 'cannot move there: ' + p.blocked[0];
    const bits = [`(${cell[0]},${cell[1]}) ${p.terrain || '?'}`];
    bits.push(p.walkable === false ? 'NOT walkable' : 'walkable');
    (p.warnings || []).forEach((w) => bits.push(w.what));
    return bits.join(' · ') + '. Click to move.';
  });
}

/* ======================================= MAP-4-R3: the player's start ==== */

async function previewSpawnAt(cell) {
  return fetchPreview('spawn_preview', {at: cell}, (p) => {
    if (p.blocked && p.blocked.length) {
      return 'cannot start there: ' + p.blocked[0];
    }
    const bits = [`(${cell[0]},${cell[1]}) ${p.terrain || '?'}`,
                  p.walkable === false ? 'NOT walkable' : 'walkable'];
    (p.warnings || []).forEach((w) => bits.push(w));
    return bits.join(' · ') + '. Click to start the player here.';
  });
}

async function setSpawnAt(cell) {
  clearPreview();
  try {
    const out = await api('set_spawn', {at: cell});
    clearWarn();
    say(out.message);
    await reloadRoutes();
    await refreshConnections();
  } catch (e) { say('refused: ' + e.message); }
}

async function clearSpawn() {
  if (!(S.state.start || {}).assigned) {
    say('there is no starting position to clear');
    return;
  }
  if (!await ask('Unassign the starting position?',
                 'The project still saves, and Ctrl+Z takes it back. It '
                 + 'cannot be EXPORTED until a start is set again.')) return;
  try {
    const out = await api('clear_spawn', {});
    clearWarn();
    say(out.message);
    await reloadRoutes();
  } catch (e) { fail(e); }
}

async function moveNpcTo(cell) {
  if (S.npc === null) { say('select a character first'); return; }
  clearPreview();
  try {
    const out = await api('npc_move', {index: S.npc, at: cell});
    /* THE OLD WARNING IS NOW A LIE. "Painting here would block a character at
     * (6,10)" stops being true the moment that character is somewhere else,
     * and a stale caution in the one bar an author trusts is worse than none. */
    clearWarn();
    say(out.changed ? out.message : 'already there');
    await reloadRoutes();
  } catch (e) { say('refused: ' + e.message); }
}

async function removeNpcFlow(index) {
  let refs;
  try {
    refs = await api('npc_references', {index, rows: false});
  } catch (e) { return fail(e); }
  if (!refs.safe) {
    await ask('Cannot remove this one',
      `${refs.name} carries field(s) this build does not understand `
      + `(${refs.unknown_fields.join(', ')}), which may be references to it. `
      + `Integrity cannot be established, so the removal is refused rather `
      + `than risked.\n\nIt can still be moved, with the field intact.`);
    return;
  }
  const shiftNote = refs.shifts.length
    ? `\n\n${refs.shifts.length} later character(s) shift down one index: `
      + refs.shifts.map((r) => `${r.name} #${r.index}→#${r.becomes}`).join(', ')
      + `\n\n${refs.why}`
    : '\n\nNothing after it, so no index shifts.';
  if (!await ask(`Remove ${refs.name}?`, `This cannot be undone except with `
                 + `Ctrl+Z.${shiftNote}`)) return;
  try {
    const out = await api('npc_remove', {index, confirm: true});
    clearWarn();            // see moveNpcTo: the old caution is now a lie
    say(out.message);
    S.npc = null;
    await reloadRoutes();
  } catch (e) { say('refused: ' + e.message); }
}

/* ---------------------------------------------- the quiet grouped notice -- */
/*
 * NOT A MODAL. The gesture already happened and was correct; this says what to
 * deal with later, offers to deal with it now, and gets out of the way.
 */

function showNotice(conflicts, what) {
  const npcs = (conflicts || []).filter((c) => c.kind === 'npc');
  if (!npcs.length) { hideNotice(); return; }
  const names = npcs.map((c) => (c.what.split(' is ')[0] || 'a character'));
  const pretty = names.map((n) => n.charAt(0).toUpperCase() + n.slice(1));
  $('noticeText').textContent =
    `${npcs.length} character${npcs.length === 1 ? '' : 's'} need`
    + `${npcs.length === 1 ? 's' : ''} repositioning. `
    + `${pretty.join(' and ')} ${npcs.length === 1 ? 'is' : 'are'} standing `
    + `inside ${what || 'what you just placed'}.`;
  const first = npcs[0];
  const idx = findNpcIndexAt(first.cell);
  $('noticeFix').textContent = `Move ${pretty[0]}`;
  $('noticeFix').onclick = () => {
    hideNotice();
    if (idx !== null) selectNpc(idx);
    else say('that character could not be found in the list');
  };
  $('noticeLater').onclick = () => {
    npcs.forEach((c) => deferConflict(c, what));
    hideNotice();
    say(`${npcs.length} item(s) added to "To do later". They are still `
        + `checked when you export.`);
  };
  $('conflictNotice').hidden = false;
}

function hideNotice() {
  $('conflictNotice').hidden = true;
}

function findNpcIndexAt(cell) {
  const n = ((S.state.characters || {}).npcs || []).find(
    (x) => x.at && x.at[0] === cell[0] && x.at[1] === cell[1]);
  return n ? n.index : null;
}

function deferConflict(c, what) {
  const key = `${S.state.map.name}:${c.cell}`;
  if (S.deferred.some((d) => d.key === key)) return;
  S.deferred.push({key, cell: c.cell.slice(), what: c.what,
                   map: S.state.map.name, inside: what || ''});
  renderDeferred();
}

function renderDeferred() {
  const box = $('deferredPanel');
  const chip = $('deferredChip');
  box.innerHTML = '';
  /* RECOMPUTED, not remembered: an item whose character is no longer stuck is
   * dropped, so repairing one in any way at all clears it -- a move, an undo,
   * a redo, a terrain repair or a reopen. */
  const npcs = (S.state.characters || {}).npcs || [];
  S.deferred = S.deferred.filter((d) => {
    if (d.map !== S.state.map.name) return true;
    const n = npcs.find((x) => x.at && x.at[0] === d.cell[0]
                              && x.at[1] === d.cell[1]);
    return !!n && n.walkable === false;
  });
  chip.className = 'chip ' + (S.deferred.length ? 'dirty' : 'saved');
  chip.textContent = S.deferred.length ? `${S.deferred.length}` : 'nothing';
  if (!S.deferred.length) {
    box.append(el('p', 'muted',
      'Nothing put off. Things you choose to "Review later" appear here and '
      + 'are still checked when you export.'));
    return;
  }
  S.deferred.forEach((d) => {
    const row = el('div', 'row tight');
    row.append(el('span', 'small',
      `${d.what}${d.inside ? ` (inside ${d.inside})` : ''}`));
    const go = el('button', '', 'Fix');
    go.type = 'button';
    go.onclick = () => {
      const idx = findNpcIndexAt(d.cell);
      if (idx !== null) selectNpc(idx);
    };
    row.append(go);
    box.append(row);
  });
}

/* ------------------------------------------------------- the start screen -- */

/* ------------------------------------- MAP-4-R3: creating things ---------- */

/* THE DIALOGS ASK THE SERVICE WHAT TO OFFER. The kinds, the periods, the size
 * presets, the terrain list and the tileset all come from the project and the
 * engine; a copy of any of them in this file would be a second place to be
 * wrong -- which is exactly how the height maximum came to be a literal 128. */
let OPTS = null;

/* WHICH PROJECT IS OPEN NOW, not which one Studio was launched with. The page
 * is told the launch path once, at load; after a switch that string is a
 * different project's name, which is the most confusing possible label. */
function projectLabel() {
  return (S.state && (S.state.project_root || S.state.project_name))
    || window.STUDIO_PROJECT;
}

async function creationOptions() {
  OPTS = await api('creation_options', {rows: false}, {noRevision: true});
  return OPTS;
}

function fillSelect(sel, items, selected) {
  sel.innerHTML = '';
  items.forEach(([value, label]) => sel.append(new Option(label, value)));
  if (selected !== undefined) sel.value = selected;
}

function kindLabel(k) {
  return k.charAt(0).toUpperCase() + k.slice(1);
}

function periodLabel(p) {
  return p === 'independent' ? 'Independent (no period)'
                             : `Period ${['', 'I', 'II', 'III'][p] || p}`;
}

/* The terrain list, with what each one MEANS for a player. An illustrated
 * choice is not decoration here: "water" and "grass" look identical in a
 * dropdown and behave completely differently under the player's feet. */
function terrainOptions(o) {
  return (o.terrains || []).map((tr) => [
    tr.name,
    `${tr.name} — ${tr.collision}${tr.walkable ? '' : ' (cannot be walked on)'}`,
  ]);
}

async function openStart() {
  await creationOptions();
  const box = $('startProjects');
  box.innerHTML = '';
  let list = {projects: [], open: ''};
  try {
    list = await api('projects', {rows: false}, {noRevision: true});
  } catch (e) { /* listed below as unavailable */ }
  box.append(el('p', 'small',
    `Open now: ${S.state.project && S.state.project.mode === 'design'
      ? 'Design' : 'Playable'} — ${projectLabel()}`));
  (list.projects || []).forEach((pr) => {
    const row = el('div', 'row tight');
    const b = el('button', '', `Open ${pr.name}`);
    b.type = 'button';
    b.title = `${pr.maps} map(s) in ${pr.root}`;
    b.onclick = () => openProject(pr.identifier);
    row.append(b);
    row.append(el('span', 'muted small',
      `${pr.maps} map(s)${pr.has_project_save ? ' · has unfinished work' : ''}`));
    box.append(row);
  });
  if (!(list.projects || []).length) {
    box.append(el('p', 'muted small',
      'No projects yet. New Project makes one.'));
  }
  box.append(el('p', 'muted small',
    'The Watermill maps are a DEMONSTRATION and a regression fixture. '
    + 'Whatever is open now is a writable copy; the originals are never '
    + 'edited.'));
  $('startDialog').showModal();
}

async function openProject(identifier, force) {
  try {
    const out = await api('open_project',
                          {project: identifier, force: !!force},
                          {noRevision: true});
    $('startDialog').close();
    S.reviewIssues = false;
    await refresh();
    say(out.message);
  } catch (e) {
    if (!force && /unsaved work/.test(e.message)) {
      if (await ask('There is unsaved work here', e.message
            + '\n\nOpen the other project anyway? The edits in memory would '
            + 'be lost; what is on disk is untouched.')) {
        return openProject(identifier, true);
      }
      return;
    }
    fail(e);
  }
}

/* ---- New Map ------------------------------------------------------------ */

async function openNewMap() {
  const o = await creationOptions();
  fillSelect($('newKind'), o.kinds.map((k) => [k, kindLabel(k)]), 'village');
  fillSelect($('newPeriod'), o.periods.map((p) => [p, periodLabel(p)]),
             'independent');
  fillSelect($('newPreset'),
             o.presets.map((pr) => [pr.key, `${pr.label} — ${pr.width}×${pr.height}`])
               .concat([['custom', 'Custom — your own size']]),
             'small_village');
  fillSelect($('newTerrain'), terrainOptions(o),
             (o.terrains.find((tr) => tr.name === 'grass') || {}).name
             || (o.terrains[0] || {}).name);
  $('newTileset').textContent =
    `${o.tileset.name} — ${o.tileset.metatiles} map tiles (active)`;
  $('newTilesetNote').textContent = o.tileset.note;
  $('newName').value = '';
  $('newIdent').textContent = '';
  applyPreset();
  $('mapDialog').showModal();
  updateGuidance();
}

function applyPreset() {
  const key = $('newPreset').value;
  const pr = (OPTS.presets || []).find((x) => x.key === key);
  const custom = !pr;
  $('newW').disabled = !custom;
  $('newH').disabled = !custom;
  if (pr) { $('newW').value = pr.width; $('newH').value = pr.height; }
  updateGuidance();
}

async function previewIdentifier(input, out) {
  const name = ($(input).value || '').trim();
  if (!name) { $(out).textContent = ''; return null; }
  try {
    const r = await api('identifier_preview', {name, rows: false},
                        {noRevision: true});
    $(out).textContent = r.identifier
      ? `stored as ${r.identifier}.json`
      : (r.reason || '');
    return r;
  } catch (e) { $(out).textContent = e.message; return null; }
}

/* THE GUIDANCE IS THE SERVICE'S ANSWER, reconciled rather than summarised: the
 * new map's own cost, the map-table entry it adds, what the project already
 * uses, the projected total, and either what is left or the exact excess. */
let guidanceSeq = 0;

async function updateGuidance() {
  /* A STALE ANSWER MUST NOT OVERWRITE A NEWER ONE. Typing a width and then a
   * height is two calls, and the first can land last -- which showed "This
   * size is fine" for a size that had already been replaced by one that was
   * not. The same ordering problem the snapshot has, in one field. */
  const seq = ++guidanceSeq;
  const w = +$('newW').value || 0;
  const h = +$('newH').value || 0;
  let g;
  try {
    g = await api('map_guidance', {width: w, height: h, rows: false},
                  {noRevision: true});
  } catch (e) {
    if (seq === guidanceSeq) $('newGuidance').textContent = String(e.message || e);
    return;
  }
  if (seq !== guidanceSeq) return;
  const vp = g.viewport || [16, 15];
  $('newScreens').textContent =
    `${g.screens[0]} × ${g.screens[1]} NES screens (${vp[0]}×${vp[1]} each)`;
  const lines = [
    `this map            ${String(g.bytes).padStart(6)} bytes`,
    `its map-table entry ${String(g.plus_table).padStart(6)}`,
    `already used        ${String(g.existing_bytes).padStart(6)} ` +
    `(${g.existing_maps} map(s))`,
    `projected total     ${String(g.projected_total).padStart(6)} of ` +
    `${g.bank_bytes}`,
  ];
  lines.push(g.ok
    ? `remaining           ${String(g.remaining).padStart(6)} bytes free`
    : (g.excess
        ? `OVER BY             ${String(g.excess).padStart(6)} bytes`
        : `remaining           ${String(g.remaining).padStart(6)} bytes free`));
  (g.problems || []).forEach((pb) => lines.push(`WILL NOT DO: ${pb}`));
  if (!g.problems.length) lines.push('This size is fine.');
  else if (g.fits_empty && (g.failed || []).includes('bank')) {
    lines.push('This size WOULD fit an empty project. It is this project\'s '
               + 'existing maps that leave too little room — make it smaller, '
               + 'or start a separate project.');
  }
  $('newGuidance').textContent = lines.join('\n');
  $('newCreate').disabled = !g.ok;
  return g;
}

async function createMap() {
  const name = ($('newName').value || '').trim();
  const warn = $('newWarn');
  warn.hidden = true;
  const period = $('newPeriod').value === 'independent'
    ? 'independent' : +$('newPeriod').value;
  try {
    const r = await api('new_map', {
      name,
      width: +$('newW').value || 0,
      height: +$('newH').value || 0,
      terrain: $('newTerrain').value || undefined,
      kind: $('newKind').value || undefined,
      period,
    }, {noRevision: true});
    $('mapDialog').close();
    S.deferred = [];
    S.reviewIssues = false;
    await reloadRoutes();
    say(r.message);
    if (await ask('Save this new map now?',
                  `${r.display_name} exists in this session only until the `
                  + `project is saved. Saving keeps it, with no validation `
                  + `and no compiler, and does not touch the last playable `
                  + `export.`)) {
      await saveProject();
    }
  } catch (e) {
    warn.textContent = String(e.message || e);
    warn.hidden = false;
  }
}

/* ---- New Project -------------------------------------------------------- */

async function openNewProject() {
  const o = await creationOptions();
  const box = $('projFirstMap');
  box.innerHTML = '';
  const mk = (label, node) => {
    const row = el('div', 'row tight');
    row.append(el('label', '', label));
    row.append(node);
    box.append(row);
    return node;
  };
  const name = el('input');
  name.id = 'projMapName';
  name.size = 22;
  name.placeholder = 'Blue Water';
  mk('Name', name);
  const preset = el('select');
  preset.id = 'projMapPreset';
  mk('Size', preset);
  fillSelect(preset,
             o.presets.map((pr) => [pr.key,
                                    `${pr.label} — ${pr.width}×${pr.height}`]),
             'small_village');
  const terrain = el('select');
  terrain.id = 'projMapTerrain';
  mk('Filled with', terrain);
  fillSelect(terrain, terrainOptions(o), 'grass');
  const kind = el('select');
  kind.id = 'projMapKind';
  mk('Type', kind);
  fillSelect(kind, o.kinds.map((k) => [k, kindLabel(k)]), 'village');
  const per = el('select');
  per.id = 'projMapPeriod';
  mk('Period', per);
  fillSelect(per, o.periods.map((pp) => [pp, periodLabel(pp)]), 'independent');

  const describe = () => {
    const pr = o.presets.find((x) => x.key === preset.value) || {};
    const tr = (o.terrains || []).find((x) => x.name === terrain.value) || {};
    $('projGuidance').textContent =
      `${pr.width}×${pr.height} map tiles, filled with ${tr.name}`
      + `${tr.walkable ? '' : ' (cannot be walked on)'}\n`
      + `starter tileset: ${o.tileset.name}\n`
      + 'characters: none · starting position: Unassigned';
  };
  preset.onchange = describe;
  terrain.onchange = describe;
  describe();
  name.oninput = () => previewIdentifier('projMapName', 'projIdent');
  $('projName').value = '';
  $('projIdent').textContent = '';
  $('projWarn').hidden = true;
  $('projDialog').showModal();
}

async function createProject(force) {
  const o = OPTS || await creationOptions();
  const pr = o.presets.find((x) => x.key === $('projMapPreset').value) || {};
  const warn = $('projWarn');
  warn.hidden = true;
  const period = $('projMapPeriod').value === 'independent'
    ? 'independent' : +$('projMapPeriod').value;
  try {
    const r = await api('new_project', {
      name: ($('projName').value || '').trim(),
      force: !!force,
      first_map: {
        name: ($('projMapName').value || '').trim(),
        width: pr.width, height: pr.height,
        terrain: $('projMapTerrain').value || undefined,
        kind: $('projMapKind').value || undefined,
        period,
      },
    }, {noRevision: true});
    $('projDialog').close();
    $('startDialog').close();
    S.reviewIssues = false;
    await refresh();
    say(r.message);
    if (await ask('Save this new project now?',
                  `${r.display_name} and its first map exist in this session `
                  + `only until the project is saved.`)) {
      await saveProject();
    }
  } catch (e) {
    if (!force && /unsaved work/.test(e.message)) {
      if (await ask('There is unsaved work here', e.message
            + '\n\nCreate the new project anyway? Nothing in this one is '
            + 'written or removed; the edits in memory would be lost.')) {
        return createProject(true);
      }
      return;
    }
    warn.textContent = String(e.message || e);
    warn.hidden = false;
  }
}

/* ======================================= MAP-5: connections and planning === */

/* WHAT THE ENGINE ACTUALLY DOES is the whole basis of this panel, and it is
 * worth saying once here: a transition lives on the map it LEAVES, so what
 * arrives here can only be found by looking at every other map. A designer who
 * sees only outbound links cannot tell whether anyone can get back. */

let CONN = null;
let DOOR = null;          // the link being built, mid-gesture
let PLAN_AT = null;       // the square a planning marker is being pinned to

async function refreshConnections() {
  try {
    CONN = await api('connections', {rows: false}, {noRevision: true});
  } catch (e) { CONN = null; }
  renderConnections();
  return CONN;
}

function cellText(sq) {
  if (!sq || !sq.cell) return '—';
  const bits = [`(${sq.cell[0]},${sq.cell[1]})`];
  if (sq.terrain) bits.push(sq.terrain);
  if (sq.walkable === false) bits.push('NOT walkable');
  return bits.join(' ');
}

function renderConnections() {
  const box = $('connPanel');
  const chip = $('connChip');
  box.innerHTML = '';
  if (!CONN) { chip.textContent = '—'; return; }
  chip.textContent = `${CONN.outbound.length} out · ${CONN.inbound.length} in`;
  chip.className = 'chip ' + (CONN.unreachable ? 'failed' : 'saved');
  chip.title = `${CONN.used} of ${CONN.limit} doors, `
             + `${CONN.record_bytes} bytes each`;

  box.append(el('p', 'small mono', CONN.label));
  if (CONN.unreachable) {
    box.append(el('p', 'warn small',
      'Nothing arrives here and it has no starting position, so a player '
      + 'cannot reach this map at all.'));
  }

  box.append(el('h3', '', `Out (${CONN.outbound.length})`));
  if (!CONN.outbound.length) box.append(el('p', 'muted small', 'none'));
  CONN.outbound.forEach((o) => {
    const card = el('div', 'conn' + (o.to_exists ? '' : ' broken'));
    card.append(el('div', 'nm',
      `${cellText(o.trigger)} → ${o.to_label}`));
    card.append(el('div', 'sub',
      `arrives ${cellText(o.arrival)} facing ${o.facing}`));
    if (!o.to_exists) {
      card.append(el('div', 'warn small',
        `there is no map called ${o.to} — the compiler refuses this`));
    }
    if (o.paired_with) {
      card.append(el('div', 'sub ok',
        `paired: the way back is the square they arrive on`));
    } else if (o.returns && o.returns.length) {
      card.append(el('div', 'sub',
        `${o.returns.length} way(s) back from that map, but not through this `
        + `door`));
    } else {
      card.append(el('div', 'warn small',
        'ONE-WAY — nothing comes back from that map to this one'));
    }
    if (o.note) card.append(el('div', 'sub muted', o.note));
    const acts = el('div', 'acts');
    const go = el('button', '', 'Follow');
    go.type = 'button';
    go.title = 'open the destination and centre on the arrival square';
    go.onclick = () => followLink(o.to, o.enter);
    acts.append(go);
    const show = el('button', '', 'Show the door');
    show.type = 'button';
    show.onclick = () => revealCell(o.at);
    acts.append(show);
    const rm = el('button', '', 'Remove');
    rm.type = 'button';
    rm.title = o.paired_with ? 'removes both ends, as one step'
                             : 'removes this door';
    rm.onclick = () => removeDoor(o.index, !!o.paired_with);
    acts.append(rm);
    card.append(acts);
    box.append(card);
  });

  box.append(el('h3', '', `In (${CONN.inbound.length})`));
  if (!CONN.inbound.length) box.append(el('p', 'muted small', 'none'));
  CONN.inbound.forEach((i) => {
    const card = el('div', 'conn');
    card.append(el('div', 'nm', `${i.from_label} → ${cellText(i.arrival)}`));
    card.append(el('div', 'sub',
      `their door is ${cellText(i.trigger)}, arriving facing ${i.facing}`));
    const acts = el('div', 'acts');
    const go = el('button', '', 'Follow back');
    go.type = 'button';
    go.title = 'open the map this comes from and centre on its door';
    go.onclick = () => followLink(i.from, i.at);
    acts.append(go);
    const show = el('button', '', 'Show the arrival');
    show.type = 'button';
    show.onclick = () => revealCell(i.enter);
    acts.append(show);
    card.append(acts);
    box.append(card);
  });

  /* THE MAP'S OWN START IS NOT AN ARRIVAL, and they look identical on the
   * canvas, so the distinction is stated here rather than left to be
   * inferred. */
  box.append(el('p', 'muted small',
    `Starting position: ${CONN.start.text}. That is where a NEW GAME begins — `
    + `not where a door puts the player.`));
  box.append(el('p', 'muted small',
    `${CONN.used} of ${CONN.limit} doors used on this map, `
    + `${CONN.record_bytes} bytes each.`));
}

async function followLink(mapName, cell) {
  try {
    await api('open_map', {map: mapName});
    await reloadRoutes();
    await refreshConnections();
    if (cell) revealCell(cell);
    say(`${mapName}: showing (${cell[0]},${cell[1]})`);
  } catch (e) { fail(e); }
}

/* SCROLL TO A SQUARE AND MARK IT. `centreOn` already existed and only
 * scrolls; this adds the highlight, which is what makes "Show the door"
 * useful on a map where every door looks the same. */
function revealCell(cell) {
  if (!cell) return;
  S.selected = cell.slice();
  S.highlight = {cell: cell.slice(), until: Date.now() + 6000};
  centreOn(cell[0], cell[1]);
  drawMap();
}

async function removeDoor(index, paired) {
  const what = paired ? 'both ends of this door' : 'this door';
  if (!await ask('Remove it?',
                 `This removes ${what}. Ctrl+Z takes it back — the pair is `
                 + `one step, so undo restores both.`)) return;
  try {
    const r = await api('unlink_door', {index, both: paired});
    say(r.message);
    await reloadRoutes();
    await refreshConnections();
  } catch (e) { fail(e); }
}

/* ---- the door tool ------------------------------------------------------
 * Press D, click the square the door is ON, then pick the destination and the
 * square the player arrives at. The arrival can be picked on the destination's
 * own canvas, which is the only way to see what is actually there. */

async function startDoorAt(cell) {
  const dir = await api('map_directory', {rows: false}, {noRevision: true});
  const others = dir.maps.filter((m) => !m.open);
  if (!others.length) {
    say('there is only one map in this project — a door needs somewhere to go');
    return;
  }
  DOOR = {at: cell.slice(), from: S.state.map.name};
  $('doorFrom').textContent =
    `${(CONN && CONN.label) || S.state.map.name} (${cell[0]},${cell[1]})`;
  fillSelect($('doorTo'),
             others.map((m) => [m.name,
                                `${m.display_name}`
                                + (m.period ? ` · Period ${m.period}` : '')
                                + ` — ${m.width}×${m.height}`]),
             others[0].name);
  fillSelect($('doorFacing'),
             ['down', 'up', 'left', 'right'].map((f) => [f, f]), 'down');
  $('doorEnterX').value = '';
  $('doorEnterY').value = '';
  $('doorNote').value = '';
  $('doorTwoWay').checked = true;
  $('doorWarn').hidden = true;
  $('doorPreview').textContent = 'Choose where the player arrives.';
  $('doorDialog').showModal();
}

function doorBody() {
  return {
    at: DOOR.at,
    to: $('doorTo').value,
    enter: [+$('doorEnterX').value || 0, +$('doorEnterY').value || 0],
    facing: $('doorFacing').value,
    two_way: $('doorTwoWay').checked,
  };
}

let doorSeq = 0;

async function previewDoor() {
  if (!DOOR) return;
  if ($('doorEnterX').value === '' || $('doorEnterY').value === '') {
    $('doorPreview').textContent = 'Choose where the player arrives.';
    $('doorCreate').disabled = true;
    return;
  }
  const seq = ++doorSeq;
  let p;
  try {
    p = await api('door_preview', Object.assign(doorBody(), {rows: false}),
                  {noRevision: true});
  } catch (e) {
    if (seq === doorSeq) $('doorPreview').textContent = String(e.message || e);
    return;
  }
  if (seq !== doorSeq) return;
  const lines = [];
  if (p.forward) {
    lines.push(`out:  ${cellText(p.forward.trigger)} in ${p.forward.from_label}`);
    lines.push(`      → ${cellText(p.forward.arrival)} in ${p.forward.to_label}`
               + `, facing ${p.forward.facing}`);
  }
  if (p.back) {
    lines.push(`back: ${cellText(p.back.trigger)} in ${p.back.from_label}`);
    lines.push(`      → ${cellText(p.back.arrival)} in ${p.back.to_label}`
               + `, facing ${p.back.facing}`);
  } else {
    lines.push('back: NONE — one way');
  }
  (p.blocked || []).forEach((b) => lines.push(`WILL NOT DO: ${b}`));
  (p.warnings || []).forEach((w) => lines.push(`careful: ${w}`));
  (p.notes || []).forEach((n) => lines.push(`note: ${n}`));
  $('doorPreview').textContent = lines.join('\n');
  $('doorCreate').disabled = !p.ok;
  return p;
}

async function createDoor() {
  const warn = $('doorWarn');
  warn.hidden = true;
  try {
    const body = doorBody();
    if ($('doorNote').value.trim()) body.note = $('doorNote').value.trim();
    const r = await api('link_doors', body);
    $('doorDialog').close();
    DOOR = null;
    say(r.message);
    await reloadRoutes();
    await refreshConnections();
  } catch (e) {
    warn.textContent = String(e.message || e);
    warn.hidden = false;
  }
}

/* PICK THE ARRIVAL ON THE DESTINATION'S OWN CANVAS. Typing coordinates for a
 * map you cannot see is how an arrival ends up inside a wall. */
async function pickArrivalOnMap() {
  if (!DOOR) return;
  const dest = $('doorTo').value;
  DOOR.pending = Object.assign(doorBody(), {
    note: $('doorNote').value.trim(), back_to: S.state.map.name});
  $('doorDialog').close();
  try {
    await api('open_map', {map: dest});
    await reloadRoutes();
    await refreshConnections();
  } catch (e) { return fail(e); }
  setTool('door');
  S.doorPicking = dest;
  say(`${dest}: click the square the player should ARRIVE on. `
      + 'Escape goes back to the door.');
}

async function finishArrivalPick(cell) {
  const pending = DOOR.pending;
  S.doorPicking = null;
  try {
    await api('open_map', {map: pending.back_to});
    await reloadRoutes();
    await refreshConnections();
  } catch (e) { return fail(e); }
  await startDoorAt(DOOR.at);
  $('doorTo').value = pending.to;
  $('doorEnterX').value = cell[0];
  $('doorEnterY').value = cell[1];
  $('doorFacing').value = pending.facing;
  $('doorTwoWay').checked = pending.two_way;
  if (pending.note) $('doorNote').value = pending.note;
  await previewDoor();
}

/* ---- planning markers --------------------------------------------------- */

let PLANNING = null;

async function refreshPlanning() {
  try {
    PLANNING = await api('planning', {rows: false}, {noRevision: true});
  } catch (e) { PLANNING = null; }
  renderPlanning();
  return PLANNING;
}

function renderPlanning() {
  const box = $('planPanel');
  const chip = $('planChip');
  box.innerHTML = '';
  if (!PLANNING) { chip.textContent = '—'; return; }
  const markers = PLANNING.markers || [];
  const drafts = Object.entries(PLANNING.dialogue || {});
  const n = markers.length + drafts.length;
  chip.textContent = n ? `${n} planned` : 'nothing';
  chip.className = 'chip ' + (n ? 'warn' : '');
  chip.title = 'editor-only: none of this is exported or playable';

  box.append(el('p', 'warn small',
    'NOT PLAYABLE. Kept with the project, never exported. An export says '
    + 'what it left behind.'));

  markers.forEach((mk) => {
    const card = el('div', 'conn plan');
    card.append(el('div', 'nm',
      `${mk.kind} — ${mk.label} (${mk.at[0]},${mk.at[1]})`));
    Object.entries(mk.properties || {}).forEach(([k, v]) =>
      card.append(el('div', 'sub', `${k}: ${v}`)));
    card.append(el('div', 'sub muted', mk.$unavailable || ''));
    const acts = el('div', 'acts');
    const show = el('button', '', 'Show on map');
    show.type = 'button';
    show.onclick = () => revealCell(mk.at);
    acts.append(show);
    const rm = el('button', '', 'Remove');
    rm.type = 'button';
    rm.onclick = () => api('remove_marker', {at: mk.at, kind: mk.kind})
      .then((r) => { say(r.message); return refreshPlanning(); }).catch(fail);
    acts.append(rm);
    card.append(acts);
    box.append(card);
  });

  drafts.forEach(([id, d]) => {
    const card = el('div', 'conn plan');
    card.append(el('div', 'nm',
      `dialogue draft for interaction ${id}`
      + (d.speaker ? ` — ${d.speaker}` : '')));
    card.append(el('div', 'sub mono', d.line));
    card.append(el('div', 'sub muted', d.$unavailable || ''));
    const acts = el('div', 'acts');
    const rm = el('button', '', 'Remove');
    rm.type = 'button';
    rm.onclick = () => api('clear_dialogue', {interact: +id})
      .then((r) => { say(r.message); return refreshPlanning(); }).catch(fail);
    acts.append(rm);
    card.append(acts);
    box.append(card);
  });
  if (!n) box.append(el('p', 'muted small', 'Nothing planned on this map.'));
}

async function openPlanAt(cell) {
  const pl = PLANNING || await refreshPlanning();
  PLAN_AT = cell.slice();
  $('planAt').textContent = `(${cell[0]},${cell[1]})`;
  fillSelect($('planKind'),
             Object.entries(pl.kinds).map(([k, v]) => [k, `${k} — ${v.what}`]),
             'chest');
  $('planLabel').value = '';
  $('planProps').value = '';
  $('planWarn').hidden = true;
  showPlanDependency();
  $('planDialog').showModal();
}

function showPlanDependency() {
  const pl = PLANNING || {kinds: {}};
  const k = (pl.kinds || {})[$('planKind').value] || {};
  $('planDep').textContent = k.engine_dependency
    ? `Why it is not playable: ${k.engine_dependency}`
    : '';
}

function parseProps(text) {
  const out = {};
  String(text || '').split(',').forEach((pair) => {
    const i = pair.indexOf('=');
    if (i <= 0) return;
    const k = pair.slice(0, i).trim().replace(/[^A-Za-z0-9_.-]/g, '_');
    const v = pair.slice(i + 1).trim();
    if (k) out[k] = v;
  });
  return out;
}

async function createPlan() {
  const warn = $('planWarn');
  warn.hidden = true;
  try {
    const r = await api('add_marker', {
      kind: $('planKind').value,
      at: PLAN_AT,
      label: $('planLabel').value.trim() || undefined,
      properties: parseProps($('planProps').value),
    });
    $('planDialog').close();
    say(r.message);
    await refreshPlanning();
    drawMap();
  } catch (e) {
    warn.textContent = String(e.message || e);
    warn.hidden = false;
  }
}

/* ---- dialogue drafts, attached to an interaction id ---------------------- */

async function draftDialogueFor(index) {
  const npcs = (S.state.characters || {}).npcs || [];
  const npc = npcs[index];
  if (!npc) return;
  if (!npc.interact) {
    say(`${npc.name} has no interaction id, so a line would never be reached. `
        + 'Give them one first.');
    return;
  }
  const existing = ((PLANNING || {}).dialogue || {})[String(npc.interact)];
  const line = window.prompt(
    `A line for ${npc.name} (interaction ${npc.interact}).\n\n`
    + 'THIS WILL NOT APPEAR IN THE GAME: the engine publishes the interaction '
    + 'id and has nothing that displays text for it. The draft is kept with '
    + 'the project.\n\nUse | to split lines.',
    existing ? existing.line : '');
  if (line === null) return;
  try {
    const r = await api('dialogue_draft', {
      interact: npc.interact, line, speaker: npc.name});
    say(r.message);
    await refreshPlanning();
  } catch (e) { fail(e); }
}

/* ----------------------------------- MAP-5-R1: entering the simulator ---- */

/* NEITHER SAVE NOR EXPORT IS CALLED HERE, and that is a requirement rather
 * than an omission: pressing Playtest must never be a way to accidentally
 * promote something. The simulator reads a snapshot of the live documents. */
async function startPlaytest(opts) {
  if (!window.__playtest) {
    say('the playtest simulator did not load');
    return;
  }
  const starts = await api('playtest_starts',
                           Object.assign({rows: false}, opts || {}),
                           {noRevision: true});
  const direct = (opts && opts.at) ? starts.options.find(
    (o) => o.kind === 'picked') : null;
  if (direct && direct.available) {
    return window.__playtest.launch({cell: direct.cell,
                                     startKind: 'picked'});
  }
  const spawn = starts.options.find((o) => o.kind === 'spawn');
  if (!opts && spawn && spawn.available
      && !(window.__playtestPrefs || {}).last) {
    return window.__playtest.launch({cell: spawn.cell, startKind: 'spawn'});
  }
  openStartPicker(starts);
}

function playtestFrom(cell) {
  return startPlaytest({at: cell});
}

/* EVERY OPTION, WITH ITS REASON. A designer whose map has no start should be
 * told how to walk it anyway, not told no. */
function openStartPicker(starts) {
  const box = $('ptStartOptions');
  box.innerHTML = '';
  const prefs = window.__playtestPrefs || {};
  const rows = starts.options.slice();
  if (prefs.last && prefs.last.map) {
    rows.push({
      kind: 'last', cell: prefs.last.cell,
      available: true,
      label: `where the last run left off (${prefs.last.cell[0]},`
             + `${prefs.last.cell[1]} in ${prefs.last.map})`,
      why: '',
      map: prefs.last.map,
      stale: JSON.stringify(prefs.last.revisions || {})
             !== JSON.stringify(playtestRevisionsNow()),
    });
  }
  rows.forEach((o) => {
    const card = el('div', 'conn' + (o.available ? '' : ' broken'));
    card.append(el('div', 'nm', o.label));
    if (o.why) card.append(el('div', 'sub muted', o.why));
    if (o.stale) {
      card.append(el('div', 'warn small',
        'the project has changed since that run -- Studio will take a fresh '
        + 'snapshot, it will not restore the old one'));
    }
    if (o.available) {
      const go = el('button', 'primary', 'Start here');
      go.type = 'button';
      go.onclick = () => {
        $('ptStartDialog').close();
        window.__playtest.launch({cell: o.cell, map: o.map,
                                  startKind: o.kind, startWhy: o.why});
      };
      card.append(go);
    }
    box.append(card);
  });
  const pick = el('div', 'conn');
  pick.append(el('div', 'nm', 'a square you click on the map'));
  pick.append(el('div', 'sub muted',
                 'the same as Shift+right-click, for anyone who would rather '
                 + 'press a button. Escape cancels it.'));
  const pickGo = el('button', 'primary', 'Pick on the map\u2026');
  pickGo.type = 'button';
  pickGo.id = 'ptStartPick';
  pickGo.onclick = () => {
    $('ptStartDialog').close();
    S.playtestPicking = true;
    $('canvasWrap').classList.add('picking');
    $('canvasWrap').focus({preventScroll: true});
    say('click the square the playtest should start on. '
        + 'Escape cancels -- nothing will be changed either way.');
  };
  pick.append(pickGo);
  box.append(pick);
  $('ptStartNote').textContent = starts.note;
  const maps = $('ptStartMaps');
  maps.innerHTML = '';
  (starts.connected || []).forEach((c) => {
    const row = el('div', 'row tight');
    const b = el('button', '', `${c.label} at (${c.enter})`);
    b.type = 'button';
    b.disabled = !c.exists;
    b.title = c.exists ? 'start there instead'
                       : 'that map is not in this project';
    b.onclick = () => {
      $('ptStartDialog').close();
      window.__playtest.launch({map: c.name, cell: c.enter,
                                startKind: 'connected'});
    };
    row.append(b);
    maps.append(row);
  });
  if (!(starts.connected || []).length) {
    maps.append(el('p', 'muted small', 'nothing is linked to this map yet'));
  }
  $('ptStartDialog').showModal();
}

function playtestRevisionsNow() {
  const out = {};
  ((S.state && S.state.maps) || []).forEach((m) => {
    if (m.name === S.state.map.name) out[m.name] = S.state.map.revision;
  });
  return out;
}

function wireMap4R2() {
  $('modeDesign').onclick = () => setMode('design');
  $('modePlayable').onclick = () => setMode('playable');
  $('btnExport').onclick = exportPlayable;
  $('charsHidden').onchange = (e) =>
    api('characters', {hidden: !e.target.checked, rows: false})
      .then((r) => say(r.message)).catch(fail);
  $('charsLocked').onchange = (e) =>
    api('characters', {locked: e.target.checked, rows: false})
      .then((r) => say(r.message)).catch(fail);
  $('noticeLater').onclick = hideNotice;
  $('btnStart').onclick = openStart;
  $('startClose').onclick = () => $('startDialog').close();
  // BOTH CREATION ACTIONS ARE ON THE MAIN TOOLBAR, and neither needs a
  // terminal once Studio is running.
  $('btnNewMap').onclick = openNewMap;
  $('btnNewProject').onclick = openNewProject;
  $('startNewMap').onclick = () => { $('startDialog').close(); openNewMap(); };
  $('startNewProject').onclick = () => openNewProject();
  ['newW', 'newH'].forEach((id) => { $(id).oninput = updateGuidance; });
  $('newPreset').onchange = applyPreset;
  $('newTerrain').onchange = () => {
    const tr = ((OPTS || {}).terrains || [])
      .find((x) => x.name === $('newTerrain').value) || {};
    $('newTerrainNote').textContent = tr.walkable === false
      ? 'the player cannot stand on this — you will need somewhere walkable '
        + 'before a starting position can be set'
      : '';
  };
  $('newName').oninput = () => previewIdentifier('newName', 'newIdent');
  $('newCreate').onclick = createMap;
  $('mapDlgClose').onclick = () => $('mapDialog').close();
  $('mapDlgCancel').onclick = () => $('mapDialog').close();
  $('projName').oninput = () => previewIdentifier('projName', 'projIdent');
  $('projCreate').onclick = () => createProject(false);
  $('projClose').onclick = () => $('projDialog').close();
  $('projCancel').onclick = () => $('projDialog').close();
  $('btnClearSpawn').onclick = clearSpawn;
  $('btnPlaytest').onclick = () => startPlaytest();
  $('ptStartClose').onclick = () => $('ptStartDialog').close();
  $('ptStartCancel').onclick = () => $('ptStartDialog').close();
  // ---- MAP-5 ----
  $('doorClose').onclick = () => { $('doorDialog').close(); DOOR = null; };
  $('doorCancel').onclick = () => { $('doorDialog').close(); DOOR = null; };
  $('doorCreate').onclick = createDoor;
  $('doorPickArrival').onclick = pickArrivalOnMap;
  ['doorEnterX', 'doorEnterY'].forEach((id) => {
    $(id).oninput = previewDoor;
  });
  ['doorTo', 'doorFacing', 'doorTwoWay'].forEach((id) => {
    $(id).onchange = previewDoor;
  });
  $('planClose').onclick = () => $('planDialog').close();
  $('planCancel').onclick = () => $('planDialog').close();
  $('planCreate').onclick = createPlan;
  $('planKind').onchange = showPlanDependency;

  /* ---- MAP-6: the proposals workflow -------------------------------- */
  $('propRegion').onchange = renderPropRegion;
  $('propBrief').onclick = makeBrief;
  $('propSchema').onclick = showSchema;
  $('propPaste').onclick = () => openPropImport('paste');
  $('propFile').onclick = () => openPropImport('file');
  $('propBriefClose').onclick = () => $('propBriefDialog').close();
  $('propBriefDone').onclick = () => $('propBriefDialog').close();
  $('propDownload').onclick = () => PROP_BRIEF && downloadText(
    PROP_BRIEF.filename, JSON.stringify(PROP_BRIEF.brief, null, 1));
  $('propCopyPrompt').onclick = () => {
    $('propPromptText').select();
    copyText($('propPromptText').value, 'the prompt');
  };
  $('propCopyBrief').onclick = () => {
    $('propBriefText').select();
    copyText($('propBriefText').value, 'the brief');
  };
  $('propImportClose').onclick = () => $('propImportDialog').close();
  $('propImportCancel').onclick = () => $('propImportDialog').close();
  $('propImportGo').onclick = importProposal;
  $('propSchemaClose').onclick = () => $('propSchemaDialog').close();
  $('propSchemaDone').onclick = () => $('propSchemaDialog').close();
  $('propSchemaCopy').onclick = () => {
    $('propSchemaText').select();
    copyText($('propSchemaText').value, 'the schema');
  };
  $('propSchemaSave').onclick = () => downloadText(
    'nesmap-proposal-2.schema.json', $('propSchemaText').value);
}

/* ======================================== MAP-4: terrain, buildings, stamps ==
 *
 * WHAT MAKES THESE DIFFERENT from the manual tools, and why they are separated
 * in the toolbar: a manual stroke changes the cells it touches, and a terrain
 * rule changes cells the designer did not touch. That is useful and it is also
 * the thing most likely to surprise, so EVERY ONE OF THESE SHOWS ITS WHOLE
 * EFFECT FIRST -- including the automatic part -- and the preview comes from
 * the same function that commits it.
 */

/* Re-read the artwork and redraw everything that depends on it. Shared by
 * provisioning and by the artwork dialog, because both change the tileset the
 * rasteriser draws from. */
async function refreshTileset() {
  S.ts = await (await fetch('/api/tileset')).json().then((j) => j.data);
  S.mtCache.clear();
  renderPalette();
  drawMap();
}

/* The last preview fetched, drawn over the map until the gesture ends. */
let PREVIEW = null;
let previewSeq = 0;

function clearPreview() {
  PREVIEW = null;
  previewSeq++;
  drawMap();
}

async function fetchPreview(route, body, describe) {
  const seq = ++previewSeq;
  let got;
  try {
    got = await api(route, Object.assign({rows: false}, body));
  } catch (e) {
    /* A PREVIEW THAT FAILS HAS TO SAY SO. Returning quietly left the designer
     * dragging with nothing on screen and no reason given, which is the worst
     * of both: it looks like the tool is broken and it looks like nothing is
     * wrong. */
    if (seq === previewSeq) {
      PREVIEW = null;
      drawMap();
      fail(e);
    }
    return null;
  }
  if (seq !== previewSeq) return null;     // a later gesture overtook this one
  PREVIEW = Object.assign({route}, got);
  drawMap();
  /* A PREVIEW THAT CANNOT DESCRIBE ITSELF SAYS SO. Without this the drawing
   * appeared and the status line silently kept whatever it said before, which
   * reads as "this gesture has nothing to tell you" rather than as a fault. */
  if (describe) {
    let text;
    try { text = describe(got); }
    catch (e) { text = `preview drawn, but could not be described: ${e.message}`; }
    say(text);
  }
  return got;
}

/* ------------------------------------------------------------ drawing -- */

function drawAutoPreview() {
  if (!PREVIEW) return;
  const px = cellPx();
  ctx.save();

  /* Cells the DESIGNER asked for, and cells the RULE reached, drawn
   * differently -- the distinction is the whole point of the preview. */
  (PREVIEW.changes || []).forEach((c) => {
    const [x, y] = c.cell;
    const name = c.now;
    const mt = metatileCanvas(name, S.zoom);
    ctx.globalAlpha = 0.85;
    ctx.drawImage(mt, x * px, y * px);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = c.reason === 'painted' ? '#4ec98a' : '#e0a33c';
    ctx.lineWidth = 2;
    ctx.strokeRect(x * px + 1, y * px + 1, px - 2, px - 2);
  });

  /* A building or a stamp: the laid-out cells, plus its footprint outline. */
  (PREVIEW.cells || []).forEach((c) => {
    const [x, y, name] = c;
    ctx.globalAlpha = 0.85;
    ctx.drawImage(metatileCanvas(name, S.zoom), x * px, y * px);
    ctx.globalAlpha = 1;
  });
  if (PREVIEW.footprint && PREVIEW.footprint.length) {
    const xs = PREVIEW.footprint.map((c) => c[0]);
    const ys = PREVIEW.footprint.map((c) => c[1]);
    ctx.strokeStyle = PREVIEW.ok === false ? '#ef5f5f' : '#4ea1ff';
    ctx.lineWidth = 3;
    ctx.strokeRect(Math.min(...xs) * px + 1, Math.min(...ys) * px + 1,
                   (Math.max(...xs) - Math.min(...xs) + 1) * px - 2,
                   (Math.max(...ys) - Math.min(...ys) + 1) * px - 2);
  }

  /* The door and the square a player would stand on to use it. */
  if (PREVIEW.door) {
    const [dx, dy] = PREVIEW.door.cell;
    ctx.strokeStyle = '#e0d03c';
    ctx.lineWidth = 3;
    ctx.strokeRect(dx * px + 2, dy * px + 2, px - 4, px - 4);
  }
  if (PREVIEW.approach && PREVIEW.approach.cell) {
    const [ax, ay] = PREVIEW.approach.cell;
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = PREVIEW.approach.walkable === true
      ? '#4ec98a' : '#ef5f5f';
    ctx.lineWidth = 2;
    ctx.strokeRect(ax * px + 3, ay * px + 3, px - 6, px - 6);
    ctx.restore();
  }

  /* What it would disturb, and what it refused to touch. */
  (PREVIEW.conflicts || []).forEach((c) => {
    markCell(c.cell[0], c.cell[1], '#ef5f5f', '!');
  });
  (PREVIEW.skipped || []).forEach((sk) => {
    markCell(sk[0], sk[1], '#9aa4ae', 'x');
  });
  (PREVIEW.fallbacks || []).forEach((f) => {
    markCell(f.cell[0], f.cell[1], '#e0a33c', '?');
  });
  ctx.restore();
}

/* PINS. Drawn always, not only during a gesture: a pinned cell behaves
 * differently from its neighbours for ever, so it has to look different. */
function drawPins() {
  const pins = (S.state && S.state.pins) || [];
  if (!pins.length) return;
  const px = cellPx();
  ctx.save();
  pins.forEach(([x, y]) => {
    ctx.strokeStyle = '#d36bd3';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x * px + 3, y * px + 3);
    ctx.lineTo(x * px + px - 3, y * px + px - 3);
    ctx.moveTo(x * px + px - 3, y * px + 3);
    ctx.lineTo(x * px + 3, y * px + px - 3);
    ctx.stroke();
    ctx.strokeRect(x * px + 1.5, y * px + 1.5, px - 3, px - 3);
  });
  ctx.restore();
}

/* ------------------------------------------------------- the gestures -- */

function terrainBody(cells) {
  return {family: $('terrainFamily').value,
          action: $('terrainAction').value,
          cells: cells.map((c) => [c[0], c[1]])};
}

function describeTerrain(p) {
  if (p.blocked && p.blocked.length) return 'cannot run: ' + p.blocked[0];
  const bits = [`${p.painted} cell(s) you drew`];
  if (p.shaped) bits.push(`${p.shaped} shaped by the rule`);
  if (p.skipped && p.skipped.length) {
    bits.push(`${p.skipped.length} left alone (${p.skipped[0][2]})`);
  }
  if (p.fallbacks && p.fallbacks.length) {
    bits.push(`${p.fallbacks.length} with no artwork for the shape`);
  }
  const warn = (p.warnings || []).map((w) => w.what).join('; ');
  return bits.join(', ') + (warn ? ` — careful: ${warn}` : '')
    + '. Release to apply, Escape to cancel.';
}

async function previewTerrain(cells) {
  return fetchPreview('terrain_preview', terrainBody(cells), describeTerrain);
}

async function applyTerrain(cells) {
  clearPreview();
  try {
    const out = await api('terrain_apply', terrainBody(cells));
    if (out.blocked && out.blocked.length) {
      if (out.blocked.some((b) => b.includes('has no map tile'))) {
        await offerProvision();
      } else {
        say('refused: ' + out.blocked[0]);
      }
      return;
    }
    say(out.message || describeTerrain(out));
    await reloadRoutes();
  } catch (e) { fail(e); }
}

function buildBody(at) {
  return {preset: $('buildPreset').value, at: [at[0], at[1]],
          width: S.build.w, height: S.build.h,
          door_side: $('buildDoor').value,
          door_offset: S.build.door};
}

function describeBuild(p) {
  if (!p.ok) return 'cannot place: ' + p.blocked[0];
  const bits = [`${p.label} ${p.size[0]}×${p.size[1]}`,
                `door at (${p.door.cell})`];
  if (p.approach && p.approach.walkable !== true) {
    bits.push('APPROACH BLOCKED: ' + p.approach_note);
  }
  if (p.conflicts && p.conflicts.length) {
    bits.push(`${p.conflicts.length} thing(s) under it: `
              + p.conflicts.map((c) => c.what).join('; '));
  }
  bits.push('the door is scenery until something links it');
  return bits.join(' · ') + '. Release to place, Escape to cancel.';
}

/* ------------------------------------------------------- provisioning -- */

async function offerProvision() {
  let plan;
  try {
    plan = await api('terrain_provision', {rows: false});
  } catch (e) { return fail(e); }
  if (!plan.add || !plan.add.length) {
    say('the terrain brushes already have every map tile they need');
    return false;
  }
  const c = plan.cost;
  $('provWhy').textContent =
    `The terrain brushes are built from ${plan.new_metatiles} map tiles this ` +
    `project does not have yet. Studio can add them, assembled from 8×8 ` +
    `artwork it already has — but it will not do that without being asked.`;
  $('provCost').textContent =
    `map tiles        ${c.metatiles_used} → ${c.metatiles_after} ` +
    `of ${c.metatiles_cap}\n` +
    `8×8 tiles        ${c.tiles_used} → ${c.tiles_after} of ${c.tiles_cap}` +
    `   (no change)\n` +
    `graphics memory  unchanged`;
  $('provNote').textContent = plan.why +
    (plan.fits ? '' : ' — THIS DOES NOT FIT: ' +
     'remove map tiles this project does not use first.');
  $('provYes').disabled = !plan.fits;
  const dlg = $('provisionDialog');
  return new Promise((resolve) => {
    const done = (yes) => {
      dlg.close();
      if (!yes) { say('no map tiles were added'); resolve(false); return; }
      api('apply_provision', {})
        .then(async (r) => {
          /* THE PAGE'S COPY OF THE ARTWORK IS NOW OUT OF DATE. Provisioning
           * adds map tiles server-side; without this the rasteriser falls
           * back to its missing-artwork magenta for every new shape, and the
           * preview looks broken when it is correct. */
          await refreshTileset();
          say(r.message);
          renderTerrain();
          resolve(true);
        })
        .catch((e) => { fail(e); resolve(false); });
    };
    $('provYes').onclick = () => done(true);
    $('provNo').onclick = () => done(false);
    dlg.showModal();
  });
}

/* ----------------------------------------------------------- the panel -- */

function renderTerrain() {
  const st = S.state;
  const rules = (st && st.rules) || {loaded: false};
  const box = $('terrainPanel');
  const chip = $('terrainChip');
  box.innerHTML = '';
  if (!rules.loaded) {
    chip.className = 'chip';
    chip.textContent = 'off';
    box.append(el('p', 'muted', 'No terrain rules are loaded, so the manual ' +
                                'tools are all there is. Start Studio with ' +
                                '--rules to add some.'));
    return;
  }
  const gap = Object.values(rules.missing || {})
    .reduce((n, v) => n + v.length, 0);
  chip.className = 'chip ' + (gap ? 'dirty' : 'saved');
  chip.textContent = gap ? `${gap} map tiles to add` : 'ready';

  const sel = $('terrainFamily');
  const key = Object.keys(rules.families).join();
  if (sel.dataset.key !== key) {
    sel.innerHTML = '';
    Object.entries(rules.families).forEach(([k, f]) =>
      sel.append(new Option(f.label, k)));
    sel.dataset.key = key;
  }
  const fam = rules.families[sel.value] || Object.values(rules.families)[0];
  if (!fam) return;

  box.append(el('p', '', fam.note));
  box.append(el('p', 'muted small', fam.collision_note));
  const how = el('p', 'muted small');
  how.textContent = fam.mode === 'self'
    ? 'Shapes itself from its four orthogonal neighbours — two cells touching '
      + 'only at a corner are two separate runs. Off the map counts as '
      + (fam.edge_is === 'same' ? 'more of the same.' : 'not the same.')
    : 'The painted cells stay plain; the ground around them shapes itself '
      + 'from eight-way contact, so a diagonal shows on the corner. Off the '
      + 'map counts as '
      + (fam.edge_is === 'same' ? 'more of the same.' : 'not the same.');
  box.append(how);
  if (fam.protected && fam.protected.length) {
    box.append(el('p', 'muted small',
      'Never overwrites: ' + fam.protected.join(', ') + '.'));
  }
  const miss = (rules.missing || {})[sel.value];
  if (miss && miss.length) {
    const p = el('p', 'warn small');
    p.textContent = `This brush needs ${miss.length} map tile(s) the project ` +
                    `does not have.`;
    box.append(p);
    const b = el('button', '', 'Add them…');
    b.type = 'button';
    b.onclick = offerProvision;
    box.append(b);
  }
  const pins = (st.pins || []).length;
  box.append(el('p', 'muted small',
    pins ? `${pins} cell(s) pinned by hand — brushes leave those alone. `
           + `Press P on a cell to pin or release it.`
         : 'Press P on a cell to pin it: a pinned cell is never changed by a '
           + 'terrain rule.'));
}

function renderStamps() {
  const st = S.state;
  const lib = (st && st.stamps) || {stamps: []};
  const box = $('stampPanel');
  box.innerHTML = '';
  const sel = $('stampPick');
  const key = lib.stamps.map((x) => x.name).join();
  if (sel.dataset.key !== key) {
    sel.innerHTML = '';
    if (!lib.stamps.length) sel.append(new Option('(none saved)', ''));
    lib.stamps.forEach((x) => sel.append(
      new Option(`${x.name} ${x.width}×${x.height}`, x.name)));
    sel.dataset.key = key;
  }
  if (!lib.stamps.length) {
    box.append(el('p', 'muted',
      'Select a rectangle and press Save stamp to make one. A stamp is '
      + 'ordinary cells: deleting it later cannot disturb copies you have '
      + 'already placed.'));
  } else {
    lib.stamps.forEach((x) => {
      const row = el('div', 'row tight');
      row.append(el('span', 'mono small',
        `${x.name}  ${x.width}×${x.height}  ${x.opaque} cell(s)`
        + (x.transparent ? `, ${x.transparent} clear` : '')));
      const ren = el('button', '', 'Rename');
      ren.type = 'button';
      ren.onclick = async () => {
        const to = prompt('Rename the stamp to', x.name);
        if (!to || to === x.name) return;
        try { await api('stamp_rename', {name: x.name, to}); }
        catch (e) { alert(e.message); }
      };
      const dup = el('button', '', 'Duplicate');
      dup.type = 'button';
      dup.onclick = async () => {
        const as = prompt('Duplicate as', x.name + '_copy');
        if (!as) return;
        try { await api('stamp_duplicate', {name: x.name, as}); }
        catch (e) { alert(e.message); }
      };
      const rm = el('button', '', 'Remove');
      rm.type = 'button';
      rm.onclick = async () => {
        const warned = await ask('Remove this stamp?',
          `Remove the template "${x.name}"?\n\nCopies you have already ` +
          `placed on a map are ordinary cells and are NOT affected.`);
        if (!warned) return;
        try { await api('stamp_remove', {name: x.name}); }
        catch (e) { alert(e.message); }
      };
      row.append(ren, dup, rm);
      box.append(row);
    });
  }
  const save = el('button', '', 'Save selection as a stamp…');
  save.type = 'button';
  save.onclick = saveStamp;
  box.append(save);

  const presets = (st && st.buildings) || {presets: {}};
  const bsel = $('buildPreset');
  const bkey = Object.keys(presets.presets || {}).join();
  if (bsel.dataset.key !== bkey) {
    bsel.innerHTML = '';
    Object.entries(presets.presets || {}).forEach(([k, p]) =>
      bsel.append(new Option(p.label, k)));
    bsel.dataset.key = bkey;
  }
}

async function saveStamp() {
  if (!S.state.selection) {
    say('select a rectangle on the map first, then save it as a stamp');
    return;
  }
  const name = prompt('Name this stamp');
  if (!name) return;
  const clear = await ask('Transparent cells?',
    'Leave grass out of the stamp, so whatever is underneath shows through ' +
    'where the stamp has grass?\n\nYes keeps the stamp to its solid parts. ' +
    'No records the rectangle exactly as it is.');
  try {
    const rec = await api('stamp_save',
      {name, transparent: clear ? ['grass'] : [], rows: false});
    say(`saved ${rec.name}: ${rec.width}×${rec.height}, ${rec.opaque} cell(s)`
        + (rec.transparent ? `, ${rec.transparent} transparent` : ''));
  } catch (e) {
    if (String(e.message).includes('already exists')) {
      if (await ask('Replace it?', e.message)) {
        try {
          await api('stamp_save', {name, replace: true,
                                   transparent: clear ? ['grass'] : [],
                                   rows: false});
        } catch (e2) { alert(e2.message); }
      }
      return;
    }
    alert(e.message);
  }
}

/* The footprint, clamped to what the preset allows while the drag happens
 * rather than refused when it ends. */
function footprintFrom(start, to) {
  const p = ((S.state.buildings || {}).presets || {})[$('buildPreset').value]
         || {min: [3, 3], max: [null, null]};
  const w = Math.max(p.min[0], Math.abs(to[0] - start[0]) + 1);
  const h = Math.max(p.min[1], Math.abs(to[1] - start[1]) + 1);
  return {
    x: Math.min(start[0], to[0]),
    y: Math.min(start[1], to[1]),
    w: p.max[0] ? Math.min(w, p.max[0]) : w,
    h: p.max[1] ? Math.min(h, p.max[1]) : h,
  };
}

function previewBuilding(start, to) {
  const f = footprintFrom(start, to);
  S.build.w = f.w;
  S.build.h = f.h;
  return fetchPreview('building_preview', {
    preset: $('buildPreset').value, at: [f.x, f.y],
    width: f.w, height: f.h, door_side: $('buildDoor').value,
    door_offset: S.build.door,
  }, describeBuild);
}

async function placeBuilding(start, to) {
  const f = footprintFrom(start, to);
  clearPreview();
  try {
    const p = await api('building_place', {
      preset: $('buildPreset').value, at: [f.x, f.y],
      width: f.w, height: f.h, door_side: $('buildDoor').value,
      door_offset: S.build.door,
    });
    if (!p.applied) { say('refused: ' + p.blocked[0]); return; }
    say(p.message + ' — ' + p.door_note);
    await reloadRoutes();
    // DESIGN MODE: the gesture stands, and the conflict is a quiet notice.
    showNotice(p.conflicts, 'the ' + (p.label || 'building').toLowerCase());
  } catch (e) { fail(e); }
}

function wireMap4() {
  $('terrainFamily').onchange = () => {
    /* CHANGING THE BRUSH RESETS THE ACTION. Leaving it on `erase` after a
     * switch meant the next brush quietly deleted instead of painting -- a
     * sticky mode that gives no sign of itself until the stroke has run. */
    $('terrainAction').value = 'paint';
    renderTerrain();
    clearPreview();
  };
  $('terrainAction').onchange = () => clearPreview();
  $('buildPreset').onchange = () => {
    const p = ((S.state.buildings || {}).presets || {})[$('buildPreset').value];
    if (p) { S.build.w = p.min[0]; S.build.h = p.min[1]; S.build.door = null; }
    clearPreview();
  };
  $('buildDoor').onchange = () => clearPreview();
  $('stampPick').onchange = () => clearPreview();
}

/* ================================================== the guide and warnings ==
 *
 * The guide is a PANEL, not a dialog. A dialog would make reading and painting
 * mutually exclusive, and the whole point is that a first-time designer can
 * keep the instructions open while they follow them.
 *
 * Switching panels only shows and hides DOM. Nothing is re-fetched, nothing is
 * re-rendered, and the canvas is never touched -- so scroll position, the
 * selection, the zoom, the open period, every unsaved edit and the whole undo
 * history survive it by construction rather than by being carefully restored.
 */

const SEEN_KEY = 'nesmap.studio.seen';
const REFUSAL_GUARANTEE =
  'Nothing was written. The last export on disk is exactly as it was, and ' +
  'your edits are still open — undo and redo still work.';

const STAGE_TOPIC = {
  validation: 'saving', compiler: 'saving', destructive: 'saving',
  shared: 'sharing', source_drift: 'saving', staging: 'saving',
  terrain: 'terrain', building: 'buildings', stamp: 'stamps',
};
const STAGE_HEADLINE = {
  validation: 'Save refused — the map has problems to fix first',
  compiler: "Save refused — the engine's compiler rejected the project",
  destructive: 'Save would delete authored work',
  shared: 'Save would reach artwork shared with another project',
  source_drift: 'Save refused — the files changed outside Studio',
  staging: 'Save refused — the staged copy could not be prepared',
  terrain: 'That terrain brush cannot run here',
  building: 'That building cannot be placed here',
  stamp: 'That stamp cannot be placed here',
};

function noteRefusal(r, draftPath) {
  S.refusal = {
    headline: STAGE_HEADLINE[r.stage] || `Save refused by ${r.by}`,
    by: r.by,
    errors: r.errors || [],
    topic: STAGE_TOPIC[r.stage] || 'saving',
    guarantee: REFUSAL_GUARANTEE,
    draft: draftPath || null,
  };
  renderIssues();
}

/* ----------------------------------------------------------- the panel -- */

function showPanel(which) {
  S.panel = which;
  $('panelWork').hidden = which !== 'work';
  $('panelGuide').hidden = which !== 'guide';
  $('tabWork').setAttribute('aria-selected', String(which === 'work'));
  $('tabGuide').setAttribute('aria-selected', String(which === 'guide'));
  /* The canvas is not redrawn and not resized: the panel's width has not
   * changed, so nothing on the map can move. */
}

function collapseSide(hidden) {
  $('side').hidden = hidden;
  $('sideShow').hidden = !hidden;
  $('sideCollapse').hidden = hidden;
  /* The canvas CAN move here, because the map got wider. Redraw, and keep
   * whatever was highlighted in view rather than letting it slide off. */
  drawMap();
  if (S.highlight) centreOn(S.highlight.cell[0], S.highlight.cell[1]);
  else if (S.selected) centreOn(S.selected[0], S.selected[1]);
}

/* ---------------------------------------------------------- the topics -- */

function openGuide(topicId, focus = true) {
  showPanel('guide');
  renderGuide(topicId || S.guideTopic || 'start');
  if (focus) $('guideBody').focus({preventScroll: true});
}

function renderGuide(topicId) {
  const topic = GUIDE_BY_ID[topicId] || GUIDE_BY_ID.start;
  S.guideTopic = topic.id;
  const body = $('guideBody');
  body.innerHTML = '';
  body.append(el('h2', '', topic.title));

  /* Say when this page is the one for the tool in hand -- the reader got here
   * by pressing ? mid-gesture as often as by searching. */
  if (topic.tool && topic.tool === S.tool) {
    body.append(el('p', 'contextual', 'This is the tool you have selected.'));
  }

  topic.body.forEach((b) => {
    if (b.h) body.append(el('h3', '', b.h));
    if (b.purpose) {
      const n = el('p', 'purpose');
      n.innerHTML = b.purpose;
      body.append(n);
    }
    if (b.p) {
      const n = el('p');
      n.innerHTML = b.p;
      body.append(n);
    }
    if (b.steps) {
      const ol = el('ol');
      b.steps.forEach((t) => {
        const li = el('li');
        li.innerHTML = t;
        ol.append(li);
      });
      body.append(ol);
    }
    if (b.example) {
      const n = el('p', 'example');
      n.innerHTML = b.example;
      body.append(n);
    }
    if (b.undo) {
      const n = el('p', 'undo');
      n.innerHTML = b.undo;
      body.append(n);
    }
    if (b.table) {
      const t = el('table');
      b.table.forEach(([k, v]) => {
        const tr = el('tr');
        tr.append(Object.assign(el('td'), {textContent: k}));
        const td = el('td');
        td.innerHTML = v;
        tr.append(td);
        t.append(tr);
      });
      body.append(t);
    }
  });
  markGuideResult(topic.id);
}

function renderGuideResults(query) {
  const box = $('guideResults');
  box.innerHTML = '';
  const hits = guideSearch(query);
  const q = String(query || '').trim();
  $('guideHint').textContent = q
    ? `${hits.length} topic${hits.length === 1 ? '' : 's'} match “${q}”`
    : 'Every topic. Search plain words, technical terms, or a diagnostic code.';
  if (!hits.length) {
    box.append(el('p', 'muted small',
      'Nothing matched. Try “save”, “fill”, “blocked”, or paste the code from ' +
      'an issue’s Technical details.'));
    return;
  }
  hits.forEach(({topic, why}) => {
    const b = el('button');
    b.type = 'button';
    b.dataset.topic = topic.id;
    b.append(document.createTextNode(topic.title));
    if (why) b.append(el('span', 'hit', '  ' + why));
    b.onclick = () => renderGuide(topic.id);
    box.append(b);
  });

  /* AN UNAMBIGUOUS SEARCH OPENS ITS PAGE. Pasting a diagnostic code and then
   * having to click the one result it found is a step that exists only
   * because the code was written that way. One hit, or an exact key match at
   * the top, goes straight there. */
  if (q && (hits.length === 1 || hits[0].why === 'exact match')) {
    renderGuide(hits[0].topic.id);
    return;
  }
  markGuideResult(S.guideTopic);
}

function markGuideResult(id) {
  $('guideResults').querySelectorAll('button').forEach((b) =>
    b.classList.toggle('active', b.dataset.topic === id));
}

/* ------------------------------------------------------ contextual help -- */

function toolHelpTopic() {
  return GUIDE_BY_TOOL[S.tool] || 'start';
}

/* ------------------------------------------------- the preview warning --- */
/*
 * Asked of the SERVER, because whether a square matters -- a starting
 * position, a character, somewhere another map arrives -- is a fact about the
 * project, and the project is the session's to know. Nothing is painted by
 * asking, and the warning never blocks or alters the gesture.
 */
let warnSeq = 0;

async function warnAbout(cells, {after = false} = {}) {
  if (!cells || !cells.length) { clearWarn(); return; }
  const seq = ++warnSeq;
  let r;
  try {
    r = await api('preview', {cells: cells.map((c) => [c[0], c[1]]),
                              rows: false});
  } catch (e) { return; }
  if (seq !== warnSeq) return;        // a later gesture has overtaken this one
  if (!r.warn) { clearWarn(); return; }
  const bar = $('previewWarn');
  bar.hidden = false;
  bar.textContent = r.summary +
    (after ? ' This is already painted — Ctrl+Z takes it back.'
           : ' Release to paint it anyway, or drag away.');
}

function clearWarn() {
  const bar = $('previewWarn');
  bar.hidden = true;
  bar.textContent = '';
  warnSeq++;
}

/* ------------------------------------------------------ the first card --- */

function maybeFirstRun() {
  let seen = false;
  try { seen = window.localStorage.getItem(SEEN_KEY) === '1'; } catch (e) {}
  if (seen) return;
  $('firstRun').hidden = false;
}

function dismissFirstRun() {
  $('firstRun').hidden = true;
  try { window.localStorage.setItem(SEEN_KEY, '1'); } catch (e) {}
}

function wireGuide() {
  $('tabWork').onclick = () => showPanel('work');
  $('tabGuide').onclick = () => openGuide(S.guideTopic || 'start', false);
  $('sideCollapse').onclick = () => collapseSide(true);
  $('sideShow').onclick = () => collapseSide(false);
  $('guideBack').onclick = () => showPanel('work');
  $('guideSearch').oninput = (e) => renderGuideResults(e.target.value);
  $('guideSearch').onkeydown = (e) => {
    /* Escape inside the field clears it rather than leaving the panel, which
     * is what a search box is expected to do. */
    if (e.key === 'Escape' && e.target.value) {
      e.stopPropagation();
      e.target.value = '';
      renderGuideResults('');
    }
  };
  $('firstRunOpen').onclick = () => { dismissFirstRun(); openGuide('start'); };
  $('firstRunClose').onclick = dismissFirstRun;
  renderGuideResults('');
  renderGuide('start');
}

/* ================================================================= start */

(async function start() {
  wire();
  wireGuide();
  wireMap4();
  wireMap4R2();
  setTool('pencil');
  try {
    await refresh();
  } catch (e) {
    say('could not reach the Studio service: ' + e.message);
    return;
  }
  fitMap();
  maybeFirstRun();
  /* THE CROSS-MAP PANELS NEED THEIR OWN FETCH. Connections and planning are
   * not in the snapshot: inbound links are found by scanning every other map
   * and planning markers are editor metadata, so both are asked for once at
   * startup and again after anything that could change them. */
  await Promise.all([refreshConnections(), refreshPlanning(), npcOptions()]);
  say(`${S.state.maps.length} maps loaded. Press ? for the guide, which stays ` +
      `open while you paint.`);
  window.__studioReady = true;
})();

/* Exposed for the automated browser checks: a test driving real pointer
 * events still needs to read what the page believes. Nothing here mutates. */
window.__studio = {
  S, cellAt, cellPx, api, refresh, drawMap, metatileCanvas,
  // The simulator in playtest.js needs these; it is a separate file precisely
  // so the editor's own pointer handlers cannot paint while somebody walks.
  say, fail, setTool, ask,
  openGuide, renderGuide, guideSearch, showPanel, collapseSide, warnAbout,
  setMode, saveProject, exportPlayable, selectNpc, moveNpcTo, removeNpcFlow,
  showNotice, hideNotice, renderDeferred, openStart, findNpcIndexAt,
  startPlaytest, playtestFrom, openStartPicker,
  makeBrief, importProposal, chooseProposal, applyProposal, discardProposal,
  renderProposal, showSchema, openPropImport, renderPropRegion,
  get proposal() { return PROP; },
  get proposalBrief() { return PROP_BRIEF; },
  refreshConnections, renderConnections, startDoorAt, previewDoor,
  createDoor, removeDoor, followLink, revealCell, pickArrivalOnMap,
  refreshPlanning, renderPlanning, openPlanAt, createPlan, draftDialogueFor,
  setNpcField, get connections() { return CONN; },
  get planning() { return PLANNING; },
  createMap, updateGuidance, openNewMap, openNewProject, createProject,
  openProject, setSpawnAt, clearSpawn, previewSpawnAt, renderStart,
  renderReadiness, applyPreset, previewIdentifier,
  get options() { return OPTS; },
  renderIssues, issueCard, offerProvision, previewTerrain, previewBuilding,
  footprintFrom, clearPreview,
  get preview() { return PREVIEW; },
  // The guide's own data, so a check can assert the content is complete
  // rather than only that a panel opened. `const` at script level is not a
  // window property, so it has to be handed over deliberately.
  GUIDE, GUIDE_BY_ID, GUIDE_BY_TOOL, GUIDE_INDEX,
  get guide() { return {panel: S.panel, topic: S.guideTopic}; },
  get state() { return S.state; },
  get ts() { return S.ts; },
};
