/* NES Map Toolkit Studio -- the playtest simulator.
 *
 * WHAT THIS IS, AND WHAT IT IS NOT. It is a browser simulation of the LIVE
 * project: unsaved art, a door linked a moment ago, a resident with a draft
 * line nobody has saved. It needs no engine checkout, no compiler, no ROM, no
 * emulator and no network, and it enforces no graphics, bank, sprite or
 * scanline budget -- a map that walks here can still be refused by the export,
 * and the export is the authority. Mesen remains the production qualification
 * path. The page says so, in the frame and in the payload.
 *
 * WHAT IT MAY NOT DO, which shaped every line below: it may not mutate
 * authored data, disk resources, save status, export history, undo, redo or
 * anybody's project. It reads one snapshot and plays inside it. Everything it
 * changes -- an opened chest, a visited square, a dismissed line -- lives in
 * `RUN` and dies with the run.
 *
 * WHY A SEPARATE FILE. The editor's own event handlers paint cells. A
 * simulator sharing them would paint terrain every time the player walked, so
 * playtest installs its own listeners on entry and removes every one of them
 * on exit, and the editor's are suspended rather than competed with.
 */

(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const TILE = 16;                 // authored metatile, in pixels
  const NES_W = 256, NES_H = 240;  // one NES screen
  const STEP_PX = TILE;            // one step is one metatile
  /* ONE PIXEL PER NOMINAL NTSC FRAME, as specified -- expressed as a speed in
   * pixels per second so that elapsed time drives it and a 144Hz display walks
   * at the same rate as a 60Hz one. */
  const NTSC_FPS = 60.0988;
  const WALK_PPS = 1 * NTSC_FPS;
  const RUN_MULT = 2;
  /* An eight-frame animation interval, in the same units. */
  const ANIM_MS = (8 / NTSC_FPS) * 1000;
  const FACINGS = ['down', 'up', 'left', 'right'];
  const DIR_VEC = {down: [0, 1], up: [0, -1], left: [-1, 0], right: [1, 0]};
  /* A very long frame means the tab was asleep. Clamping stops a catch-up
   * leap across a wall -- and a leap is exactly how a collision gets skipped. */
  const MAX_DT_MS = 50;

  let SNAP = null;      // the snapshot being played
  let RUN = null;       // all mutable run state
  let RAF = null;
  let LISTENERS = [];
  let EDITOR = null;    // what to restore on exit
  let ATLAS = null;
  let ATLAS_OK = false;
  let AUDIO = null;
  /* MANUAL FRAME CLOCK. While it is on, the animation loop still draws but
   * does not advance time; `advance(ms)` applies exactly one frame of a
   * chosen length. It exists so that "movement is elapsed-time driven" can be
   * MEASURED at more than one frame rate rather than asserted. */
  let MANUAL = false;

  /* ------------------------------------------------------------ helpers -- */

  function api(route, body) {
    return window.__studio.api(route, body, {noRevision: true});
  }

  function on(target, type, fn, opts) {
    target.addEventListener(type, fn, opts);
    LISTENERS.push([target, type, fn, opts]);
  }

  function offAll() {
    LISTENERS.forEach(([t, ty, fn, o]) => t.removeEventListener(ty, fn, o));
    LISTENERS = [];
  }

  function mapOf(name) { return SNAP && SNAP.maps[name]; }

  function metatileAt(m, x, y) {
    if (!m || x < 0 || y < 0 || x >= m.width || y >= m.height) return null;
    const ch = m.rows[y][x];
    const name = m.legend[ch];
    return name ? SNAP.metatiles[name] || null : null;
  }

  /* THE COLLISION RULE, and it reads the LIVE project: metatile collision for
   * terrain and the authored solid flag for characters. Editor visibility and
   * locks are deliberately not consulted -- hiding a character in the editor
   * must never remove its collision in play. */
  function blockedReason(name, x, y, opts) {
    const m = mapOf(name);
    if (!m) return {blocked: true, why: 'that map is not in this snapshot'};
    if (x < 0 || y < 0 || x >= m.width || y >= m.height) {
      return {blocked: true, why: 'the edge of the map', edge: true};
    }
    const mt = metatileAt(m, x, y);
    if (!mt) {
      return {blocked: true,
              why: `(${x},${y}) has no map tile -- its legend character is `
                   + `not defined`};
    }
    if (!(opts && opts.free) && !mt.walkable) {
      return {blocked: true, terrain: mt.terrain || mt.collision,
              metatile: mt.collision,
              why: `${nameOfMetatile(m, x, y)} is ${mt.collision}`};
    }
    /* CHARACTERS AS THEY ARE RIGHT NOW while a run is going -- pacing moves
     * them -- and as AUTHORED before one starts, because the start squares are
     * validated before `beginRun` has anything to move. */
    const npc = RUN
      ? (RUN.npcs[name] || []).find(
          (n) => n.solid && n.x === x && n.y === y)
      : (m.npcs || []).find(
          (n) => (n.flags || []).includes('solid')
                 && (n.at || [])[0] === x && (n.at || [])[1] === y);
    if (npc && !(opts && opts.free)) {
      return {blocked: true, npc: npc.name,
              why: `${npc.name || 'a character'} is standing there`};
    }
    return {blocked: false, metatile: mt.collision,
            terrain: nameOfMetatile(m, x, y)};
  }

  function nameOfMetatile(m, x, y) {
    if (!m || y < 0 || y >= m.height || x < 0 || x >= m.width) return '?';
    return m.legend[m.rows[y][x]] || '?';
  }

  /* ------------------------------------------------------- the snapshot -- */

  async function launch(opts) {
    opts = opts || {};
    try {
      SNAP = await api('playtest', {rows: true});
    } catch (e) {
      window.__studio.fail(e);
      return;
    }
    const startMap = opts.map || SNAP.open_map;
    let cell = opts.cell;
    if (!cell) {
      const starts = await api('playtest_starts', {rows: false});
      const pick = (starts.options || []).find((o) => o.available);
      if (!pick) {
        showBlockedLaunch(starts);
        return;
      }
      cell = pick.cell;
      opts.startKind = pick.kind;
      opts.startWhy = pick.why;
    }
    /* EVERY REMEMBERED OR CHOSEN SQUARE IS RE-CHECKED AGAINST THIS SNAPSHOT.
     * A position from the last run, a cell picked on a map that has since been
     * painted over, a connected map that has since been deleted -- all of them
     * are stale by the time they are used, and none of them may drop the
     * player inside a wall or into nothing. */
    const revalidated = revalidate(startMap, cell);
    if (!revalidated.ok) {
      SNAP = null;
      window.__studio.fail(new Error(revalidated.why));
      window.alert(revalidated.why + '\n\nNothing has been changed.');
      return;
    }
    beginRun(startMap, revalidated.cell, opts);
  }

  function revalidate(name, cell) {
    const m = mapOf(name);
    if (!m) {
      return {ok: false, why: `${name} is not in this project any more, so `
                              + `there is nowhere to start.`};
    }
    if (!cell || cell[0] < 0 || cell[1] < 0
        || cell[0] >= m.width || cell[1] >= m.height) {
      return {ok: false, why: `(${(cell || [])[0]},${(cell || [])[1]}) is `
                              + `outside ${m.display_name}, which is `
                              + `${m.width} by ${m.height} squares.`};
    }
    const why = blockedReason(name, cell[0], cell[1], {free: false});
    if (why.blocked) {
      return {ok: false, why: `(${cell[0]},${cell[1]}) in ${m.display_name} `
                              + `cannot be stood on any more: ${why.why}. `
                              + `Pick another square -- your authored `
                              + `starting position has not been touched.`};
    }
    return {ok: true, cell: [cell[0], cell[1]]};
  }

  function showBlockedLaunch(starts) {
    const why = (starts.options || [])
      .map((o) => o.why).filter(Boolean).join(' ');
    window.__studio.say(
      `cannot playtest ${starts.label}: ${why || 'no walkable square'}`);
    window.alert(
      `There is nowhere to start on this map.\n\n${why}\n\n`
      + 'Nothing has been changed, and your authored starting position is '
      + 'untouched.');
  }

  function beginRun(mapName, cell, opts) {
    EDITOR = captureEditor();
    RUN = {
      map: mapName,
      px: cell[0] * TILE,
      py: cell[1] * TILE,
      facing: 'down',
      moving: false,
      target: null,
      run: false,
      animMs: 0,
      animFrame: 1,          // the centre frame is rest
      keys: Object.create(null),
      keySeq: 0,              // see heldDirection: press ORDER, not a boolean
      dialogue: null,
      free: false,
      overlay: false,
      framing: (EDITOR && EDITOR.framing) || 'nes',
      startedAt: {map: mapName, cell: cell.slice()},
      opened: Object.create(null),    // chests opened, this run only
      searched: Object.create(null),
      announced: Object.create(null),
      visited: Object.create(null),
      exitsUsed: [],
      debugMoves: 0,
      npcs: Object.create(null),
      /* THE ARRIVAL SQUARE, AND ONLY IT, IS SUPPRESSED -- see arrivedOnCell.
       * `player_init` sets this at every scene load, the first one included,
       * so a run that starts on a door does not fall through it. */
      suppress: [cell[0], cell[1]],
      lastMs: 0,
      frames: 0,
      note: opts.startWhy || '',
      startKind: opts.startKind || 'picked',
      revisions: snapshotRevisions(),
    };
    seedNpcs();
    markVisited();
    openUI();
    startAudioFor(mapName);
    RUN.lastMs = performance.now();
    RAF = requestAnimationFrame(tick);
    window.__studio.say(
      `playtest: ${label(mapName)} from (${cell[0]},${cell[1]})`
      + (RUN.note ? ` -- ${RUN.note}` : '')
      + '. This is a STUDIO PREVIEW, not the engine.');
  }

  function snapshotRevisions() {
    const out = Object.create(null);
    Object.keys(SNAP.maps).forEach((k) => {
      out[k] = SNAP.maps[k].revision;
    });
    return out;
  }

  function label(name) {
    const m = mapOf(name);
    if (!m) return name;
    return m.display_name + (m.period ? ` · Period ${m.period}` : '');
  }

  /* Characters are copied INTO the run, because pacing moves them and the
   * snapshot must stay exactly as it was read. */
  function seedNpcs() {
    Object.keys(SNAP.maps).forEach((name) => {
      RUN.npcs[name] = (SNAP.maps[name].npcs || []).map((n, i) => ({
        index: i,
        name: n.name || `character ${i}`,
        x: (n.at || [0, 0])[0],
        y: (n.at || [0, 0])[1],
        homeX: (n.at || [0, 0])[0],
        homeY: (n.at || [0, 0])[1],
        facing: n.facing || 'down',
        behaviour: n.behaviour || 'still',
        solid: (n.flags || []).includes('solid'),
        interact: n.interact || 0,
        appearance: n.appearance || null,
        phase: 0,
        legOut: true,
      }));
    });
  }

  function markVisited() {
    const key = RUN.map;
    RUN.visited[key] = RUN.visited[key] || Object.create(null);
    /* ONLY LEGITIMATE VISITS ARE RECORDED. A square reached in free movement
     * is excluded here rather than filtered later, so the history cannot be
     * read as traversal evidence by anything downstream. */
    if (!RUN.free) {
      RUN.visited[key][`${Math.round(RUN.px / TILE)},`
                       + `${Math.round(RUN.py / TILE)}`] = true;
    }
  }

  /* --------------------------------------------------------- the editor -- */

  function captureEditor() {
    const S = window.__studio.S;
    return {
      map: S.state.map.name,
      zoom: S.zoom,
      tool: S.tool,
      brush: S.state.brush,
      selection: S.state.selection ? S.state.selection.slice() : null,
      panel: S.panel,
      mode: S.state.mode,
      scrollLeft: $('canvasWrap').scrollLeft,
      scrollTop: $('canvasWrap').scrollTop,
      dirty: JSON.parse(JSON.stringify(S.state.dirty || {})),
      revision: S.state.map.revision,
      framing: (window.__playtestPrefs || {}).framing || 'nes',
    };
  }

  async function restoreEditor(why) {
    stopAudio();
    if (RAF) cancelAnimationFrame(RAF);
    RAF = null;
    MANUAL = false;
    offAll();
    closeUI();
    const S = window.__studio.S;
    window.__playtestPrefs = {framing: RUN ? RUN.framing : 'nes',
                              last: RUN ? {map: RUN.map,
                                           cell: [Math.round(RUN.px / TILE),
                                                  Math.round(RUN.py / TILE)],
                                           revisions: RUN.revisions} : null};
    const back = EDITOR;
    RUN = null;
    SNAP = null;
    EDITOR = null;
    if (back) {
      /* BACK TO EXACTLY WHERE THEY WERE. A playtest that returned the
       * designer to a different map, tool or scroll position would make them
       * find their place again every time they tried a change. */
      try {
        if (S.state.map.name !== back.map) {
          await window.__studio.api('open_map', {map: back.map});
        }
        if (S.state.mode !== back.mode) {
          await window.__studio.api('mode', {mode: back.mode, rows: false});
        }
        if (back.brush && S.state.brush !== back.brush) {
          await window.__studio.api('brush', {char: back.brush, rows: false});
        }
        S.zoom = back.zoom;
        window.__studio.setTool(back.tool);
        window.__studio.showPanel(back.panel);
        window.__studio.drawMap();
        $('canvasWrap').scrollLeft = back.scrollLeft;
        $('canvasWrap').scrollTop = back.scrollTop;
      } catch (e) { /* the editor is still usable; say so below */ }
    }
    $('canvasWrap').focus({preventScroll: true});
    window.__studio.say(why || 'back in the editor, exactly where you were');
  }

  /* -------------------------------------------------------------- UI ----- */

  function openUI() {
    const box = $('playtest');
    box.hidden = false;
    document.body.classList.add('playtesting');
    applyFraming();
    renderChrome();
    const canvas = $('ptCanvas');
    canvas.setAttribute('tabindex', '0');
    canvas.focus({preventScroll: true});

    on(window, 'keydown', onKeyDown, true);
    on(window, 'keyup', onKeyUp, true);
    on(window, 'blur', releaseAll);
    on(document, 'visibilitychange', onVisibility);
    on(document, 'fullscreenchange', onFullscreenChange);
    on($('ptExit'), 'click', () => exit('left the playtest'));
    on($('ptRestart'), 'click', restart);
    on($('ptOverlay'), 'click', () => { RUN.overlay = !RUN.overlay;
                                        renderChrome(); });
    on($('ptFree'), 'click', toggleFree);
    on($('ptFraming'), 'change', () => { RUN.framing = $('ptFraming').value;
                                         applyFraming(); });
    on($('ptFull'), 'click', toggleFullscreen);
    on($('ptMute'), 'click', toggleMute);
    on($('ptVolume'), 'input', () => {
      if (AUDIO) AUDIO.volume = (+$('ptVolume').value || 0) / 100;
    });
    on($('ptAdvance'), 'click', advanceDialogue);
  }

  function closeUI() {
    const box = $('playtest');
    box.hidden = true;
    document.body.classList.remove('playtesting');
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
  }

  function applyFraming() {
    const canvas = $('ptCanvas');
    const nes = RUN.framing === 'nes';
    $('ptFraming').value = RUN.framing;
    const availW = window.innerWidth - 24;
    const availH = window.innerHeight - 150;
    if (nes) {
      canvas.width = NES_W;
      canvas.height = NES_H;
      /* CRISP INTEGER ENLARGEMENT: a whole number of screen pixels per NES
       * pixel, never 2.5 -- a fractional scale is what makes pixel art shimmer.
       */
      const scale = Math.max(1, Math.floor(Math.min(availW / NES_W,
                                                    availH / NES_H)));
      canvas.style.width = (NES_W * scale) + 'px';
      canvas.style.height = (NES_H * scale) + 'px';
      canvas.dataset.scale = String(scale);
    } else {
      canvas.width = Math.max(NES_W, Math.floor(availW / 2) * 2);
      canvas.height = Math.max(NES_H, Math.floor(availH / 2) * 2);
      canvas.style.width = canvas.width + 'px';
      canvas.style.height = canvas.height + 'px';
      canvas.dataset.scale = '1';
    }
    draw();
  }

  function toggleFullscreen() {
    const el = $('playtest');
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (el.requestFullscreen) {
      el.requestFullscreen().catch(() => {});
    }
  }

  function onFullscreenChange() {
    /* THE FRAMING SURVIVES LEAVING FULLSCREEN, which is the whole point of
     * keeping it in run state rather than reading it off the element. */
    applyFraming();
    renderChrome();
  }

  function renderChrome() {
    if (!RUN) return;
    const m = mapOf(RUN.map);
    $('ptWhere').textContent = label(RUN.map);
    $('ptOverlay').setAttribute('aria-pressed', String(!!RUN.overlay));
    $('ptOverlay').classList.toggle('active', !!RUN.overlay);
    $('ptFree').classList.toggle('active', !!RUN.free);
    $('ptFreeFlag').hidden = !RUN.free;
    renderInspector();
    renderCoverage();
    renderLegendMarkers();
    $('ptLegend').hidden = !RUN.overlay;
  }

  function renderInspector() {
    const m = mapOf(RUN.map);
    const cx = Math.round(RUN.px / TILE);
    const cy = Math.round(RUN.py / TILE);
    const ahead = DIR_VEC[RUN.facing];
    const front = blockedReason(RUN.map, cx + ahead[0], cy + ahead[1],
                                {free: false});
    const npc = nearbyNpc();
    const rows = [
      ['map', `${m.display_name}${m.period ? ` · Period ${m.period}` : ''}`],
      ['cell', `(${cx}, ${cy})`],
      ['terrain', nameOfMetatile(m, cx, cy)],
      ['facing', RUN.facing],
      ['speed', RUN.moving
        ? `${RUN.run ? 'running' : 'walking'} `
          + `${(WALK_PPS * (RUN.run ? RUN_MULT : 1)).toFixed(0)} px/s`
        : 'standing'],
      ['ahead', front.blocked
        ? `BLOCKED at (${cx + ahead[0]}, ${cy + ahead[1]}) — ${front.why}`
        : `clear — ${front.terrain}`],
      ['interactable', npc
        ? `${npc.name} (interaction ${npc.interact || 'none'})`
        : (markerAt(RUN.map, cx + ahead[0], cy + ahead[1])
            ? markerAt(RUN.map, cx + ahead[0], cy + ahead[1]).kind
            : 'none adjacent')],
    ];
    $('ptInspect').innerHTML = '';
    rows.forEach(([k, v]) => {
      const row = document.createElement('div');
      row.className = 'ptrow';
      const a = document.createElement('span');
      a.className = 'k';
      a.textContent = k;
      const b = document.createElement('span');
      b.className = 'v';
      b.textContent = v;
      row.append(a, b);
      $('ptInspect').append(row);
    });
  }

  /* TRAVERSAL HISTORY, and its assumptions are stated in the panel rather
   * than left for somebody to infer. Debug movement is excluded from coverage
   * entirely -- a square reached by walking through a wall is not evidence
   * that it can be reached. */
  function renderCoverage() {
    const m = mapOf(RUN.map);
    const seen = RUN.visited[RUN.map] || {};
    const reach = reachableFromStart();
    const total = reach.size;
    const hit = Object.keys(seen).filter((k) => reach.has(k)).length;
    const box = $('ptCoverage');
    box.innerHTML = '';
    const line = (cls, text) => {
      const p = document.createElement('p');
      p.className = cls;
      p.textContent = text;
      box.append(p);
    };
    line('small', `${hit} of ${total} reachable squares visited on `
                  + `${m.display_name}`);
    const unreachable = (m.width * m.height) - total;
    line('muted small', `${unreachable} square(s) are not reachable from `
                        + `where this run began -- unvisited and unreachable `
                        + `are different things.`);
    line('muted small', `${RUN.exitsUsed.length} exit(s) used: `
                        + (RUN.exitsUsed.join(', ') || 'none yet'));
    const blockers = describeBlockers();
    if (blockers.statics.length) {
      line('warn small', `static blockers: ${blockers.statics.join(', ')}`);
    }
    if (blockers.movers.length) {
      line('warn small',
           `uncertain, because they move: ${blockers.movers.join(', ')}`);
    }
    if (RUN.debugMoves) {
      line('warn small',
           `${RUN.debugMoves} debug move(s) this run -- EXCLUDED from the `
           + `figures above, because walking through a wall proves nothing.`);
    }
    line('muted small',
         'Assumes: four-way movement, this map only, terrain plus solid '
         + 'characters as they are right now, and the square this run '
         + 'started from.');
  }

  function reachableFromStart() {
    const m = mapOf(RUN.map);
    const out = new Set();
    if (!m || RUN.startedAt.map !== RUN.map) {
      /* A run that has walked into another map has no single start square
       * here; coverage falls back to this map's own arrival square. */
      const cx = Math.round(RUN.px / TILE);
      const cy = Math.round(RUN.py / TILE);
      flood(cx, cy, out);
      return out;
    }
    flood(RUN.startedAt.cell[0], RUN.startedAt.cell[1], out);
    return out;
  }

  function flood(sx, sy, out) {
    if (blockedReason(RUN.map, sx, sy, {free: false}).blocked) return;
    const q = [[sx, sy]];
    out.add(`${sx},${sy}`);
    while (q.length) {
      const [x, y] = q.pop();
      [[1, 0], [-1, 0], [0, 1], [0, -1]].forEach(([dx, dy]) => {
        const k = `${x + dx},${y + dy}`;
        if (out.has(k)) return;
        if (blockedReason(RUN.map, x + dx, y + dy, {free: false}).blocked) {
          return;
        }
        out.add(k);
        q.push([x + dx, y + dy]);
      });
    }
  }

  function describeBlockers() {
    const statics = [], movers = [];
    (RUN.npcs[RUN.map] || []).forEach((n) => {
      if (!n.solid) return;
      (n.behaviour === 'pace_h' || n.behaviour === 'pace_v'
        ? movers : statics).push(`${n.name} (${n.behaviour})`);
    });
    return {statics, movers};
  }

  function nearbyNpc() {
    const cx = Math.round(RUN.px / TILE);
    const cy = Math.round(RUN.py / TILE);
    const [dx, dy] = DIR_VEC[RUN.facing];
    return (RUN.npcs[RUN.map] || []).find(
      (n) => n.x === cx + dx && n.y === cy + dy);
  }

  function markerAt(name, x, y) {
    return ((mapOf(name) || {}).markers || []).find(
      (mk) => mk.at && mk.at[0] === x && mk.at[1] === y);
  }

  /* -------------------------------------------------------------- input -- */

  const MOVE_KEYS = {
    arrowup: 'up', arrowdown: 'down', arrowleft: 'left', arrowright: 'right',
    w: 'up', s: 'down', a: 'left', d: 'right',
  };

  function onKeyDown(ev) {
    if (!RUN) return;
    /* A TEXT FIELD WINS. Studio's own dialogs can be open over a playtest --
     * a prompt, the guide search -- and a simulator that swallowed those keys
     * would make them untypeable. */
    if (ev.target && ev.target.matches
        && ev.target.matches('input, select, textarea')) {
      return;
    }
    const k = (ev.key || '').toLowerCase();
    if (k === 'f5') {
      /* STUDIO HANDLES F5, so the browser must not reload and lose the
       * editing session. Relaunching from inside a run restarts it. */
      ev.preventDefault();
      restart();
      return;
    }
    if (MOVE_KEYS[k]) {
      ev.preventDefault();
      if (ev.repeat) return;          // auto-repeat is held movement already
      /* THE PRESS ORDER IS RECORDED, not just the fact of the press: holding
       * right and then pressing up means up, which is how a player changes
       * direction at a corner without letting go of the first key. */
      RUN.keys[MOVE_KEYS[k]] = ++RUN.keySeq;
      return;
    }
    if (k === 'shift') { RUN.run = true; return; }
    if (k === ' ' || k === 'enter' || k === 'spacebar') {
      ev.preventDefault();
      if (RUN.dialogue) advanceDialogue();
      else interact();
      return;
    }
    if (k === 'escape') {
      ev.preventDefault();
      /* THE ACTIVE INTERACTION FIRST, then the playtest. Escape closing both
       * at once would dump the designer back in the editor for pressing it
       * once to dismiss a line. */
      if (RUN.dialogue) { closeDialogue(); return; }
      if (document.fullscreenElement) {
        /* The browser's own fullscreen dismissal is honoured; the run keeps
         * going, which is what Escape means to a browser in fullscreen. */
        return;
      }
      exit('left the playtest');
      return;
    }
    if (k === 'r') { ev.preventDefault(); restart(); return; }
    if (k === 'c') {
      ev.preventDefault();
      RUN.overlay = !RUN.overlay;
      renderChrome();
      return;
    }
    if (k === 'f') { ev.preventDefault(); toggleFree(); return; }
  }

  function onKeyUp(ev) {
    if (!RUN) return;
    const k = (ev.key || '').toLowerCase();
    if (MOVE_KEYS[k]) { RUN.keys[MOVE_KEYS[k]] = 0; return; }
    if (k === 'shift') RUN.run = false;
  }

  /* A KEY HELD WHEN FOCUS GOES AWAY IS RELEASED. Otherwise the player walks
   * on by themselves while the designer is in another window -- and a key
   * still held on exit would paint a cell the moment the editor came back. */
  function releaseAll() {
    if (!RUN) return;
    RUN.keys = Object.create(null);
    RUN.run = false;
  }

  function onVisibility() {
    if (document.hidden) {
      releaseAll();
    } else if (RUN) {
      /* TIME DOES NOT ACCUMULATE WHILE HIDDEN. Resetting the clock on return
       * is what stops a one-minute tab switch becoming a 3,600-pixel leap
       * through every wall in between. */
      RUN.lastMs = performance.now();
    }
  }

  function toggleFree() {
    RUN.free = !RUN.free;
    renderChrome();
    renderCoverage();
    window.__studio.say(RUN.free
      ? 'FREE MOVEMENT on -- walls are ignored. Squares reached this way are '
        + 'excluded from the traversal figures, because walking through a '
        + 'wall proves nothing about whether a route works.'
      : 'free movement off -- ordinary collision again');
  }

  /* --------------------------------------------------------- the loop ---- */

  function tick(now) {
    if (!RUN) return;
    let dt = now - RUN.lastMs;
    RUN.lastMs = now;
    if (dt < 0) dt = 0;
    if (dt > MAX_DT_MS) dt = MAX_DT_MS;   // see MAX_DT_MS
    if (!document.hidden) {
      if (!MANUAL) { step(dt); stepNpcs(dt); }
      draw();
      RUN.frames++;
      if (RUN.frames % 6 === 0) renderInspector();
    }
    RAF = requestAnimationFrame(tick);
  }

  function heldDirection() {
    /* A CLEAN TURN: the MOST RECENTLY PRESSED direction wins -- `RUN.keys`
     * holds the press sequence, not a boolean -- and because a direction is
     * only read between steps, pressing a new one while moving turns on the
     * next cell boundary rather than sliding diagonally. */
    let best = null, seq = 0;
    FACINGS.forEach((d) => {
      if (RUN.keys[d] > seq) { seq = RUN.keys[d]; best = d; }
    });
    return best;
  }

  /* Start a step, or explain why not. Returns 'walk' when a target was set,
   * 'turn' when the frame was spent turning, and null when nothing is held or
   * the way is blocked. */
  function beginStep() {
    const want = heldDirection();
    if (!want) {
      RUN.moving = false;
      RUN.animFrame = 1;
      return null;
    }
    if (RUN.facing !== want) {
      /* TURNING IS NOT MOVING, and it costs the frame. One press turns;
       * holding then walks, which is how the engine's own player behaves and
       * how a designer expects to be able to face a door without entering
       * it. */
      RUN.facing = want;
      RUN.moving = false;
      RUN.animFrame = 1;
      renderInspector();
      return 'turn';
    }
    const cx = Math.round(RUN.px / TILE);
    const cy = Math.round(RUN.py / TILE);
    const [dx, dy] = DIR_VEC[want];
    const nx = cx + dx, ny = cy + dy;
    const check = blockedReason(RUN.map, nx, ny, {free: RUN.free});
    if (check.blocked) {
      RUN.moving = false;
      RUN.animFrame = 1;
      RUN.lastBlock = {cell: [nx, ny], why: check.why};
      return null;
    }
    /* A DEBUG CROSSING IS COUNTED AS ONE, so the traversal figures can
     * exclude it. Walking through a wall proves nothing about whether a
     * route works, and a coverage number that counted it would be evidence
     * for a claim it cannot support. */
    if (RUN.free && blockedReason(RUN.map, nx, ny, {free: false}).blocked) {
      RUN.debugMoves++;
      RUN.debugCells = RUN.debugCells || Object.create(null);
      RUN.debugCells[`${nx},${ny}`] = true;
      renderCoverage();
    }
    RUN.target = {x: nx, y: ny};
    RUN.moving = true;
    return 'walk';
  }

  function step(dt) {
    if (RUN.dialogue) return;        // walking is suspended while text is up
    const speed = WALK_PPS * (RUN.run ? RUN_MULT : 1);
    let remaining = speed * (dt / 1000);

    /* THE FRAME'S WHOLE DISTANCE IS SPENT, across as many steps as it takes.
     * The first version stopped at the first cell boundary and threw the rest
     * away, which cost a fraction of a frame at every square: measured at 33ms
     * frames that was a 7.8% slow walk, and the whole promise here is that
     * movement is driven by ELAPSED TIME and not by how often the browser gets
     * round to drawing. Collision is still checked once per square -- the
     * squares are walked one at a time, not skipped -- which is the thing the
     * bounded increments were there for. */
    let guard = 0;
    while (remaining > 0.0001 && guard++ < 64) {
      if (!RUN.target && beginStep() !== 'walk') break;
      const tx = RUN.target.x * TILE, ty = RUN.target.y * TILE;
      /* ONE SQUARE AT A TIME, so collision cannot be skipped -- and only the
       * distance ACTUALLY TRAVELLED comes off the frame's budget. Subtracting
       * the intended hop instead was the whole of the slow walk: the last
       * fraction before a cell boundary cost a full hop and moved a part of
       * one. */
      const hop = Math.min(remaining, TILE);
      const mx = Math.sign(tx - RUN.px) * Math.min(hop, Math.abs(tx - RUN.px));
      const my = Math.sign(ty - RUN.py) * Math.min(hop, Math.abs(ty - RUN.py));
      RUN.px += mx;
      RUN.py += my;
      remaining -= Math.abs(mx) + Math.abs(my);
      if (Math.abs(RUN.px - tx) < 0.001 && Math.abs(RUN.py - ty) < 0.001) {
        RUN.px = tx;
        RUN.py = ty;
        RUN.target = null;
        const was = RUN.map;
        arrivedOnCell();
        /* A CROSSING OR AN INTERRUPTION ENDS THE FRAME. Carrying leftover
         * distance through a door would move the player on the destination
         * before they had arrived on it, and carrying it past an opened
         * dialogue would walk while text was up. */
        if (RUN.map !== was || RUN.dialogue) break;
      }
    }
    if (RUN.moving) {
      RUN.animMs += dt;
      if (RUN.animMs >= ANIM_MS) {
        RUN.animMs -= ANIM_MS;
        /* The side poses alternate THROUGH the centre frame, as specified. */
        RUN.animFrame = RUN.animFrame === 1
          ? (RUN.legOut ? 0 : 2)
          : (RUN.legOut = !RUN.legOut, 1);
      }
    }
  }

  function arrivedOnCell() {
    markVisited();
    const cx = Math.round(RUN.px / TILE);
    const cy = Math.round(RUN.py / TILE);
    const m = mapOf(RUN.map);
    /* THE ENGINE'S OWN RULE, read from `player.s::trans_check` rather than
     * from the comment above it: the suppression is lifted FIRST and
     * unconditionally as soon as the player's metatile differs from the
     * arrival square, so a trigger reached on the step that leaves the
     * suppressed square is evaluated normally. Only the arrival square is
     * suppressed -- not triggers in general -- which is what lets a player
     * walk straight onto an exit that happens to be adjacent. */
    if (RUN.suppress
        && (RUN.suppress[0] !== cx || RUN.suppress[1] !== cy)) {
      RUN.suppress = null;
    }
    const here = (m.transitions || []).find(
      (t) => t.at && t.at[0] === cx && t.at[1] === cy);
    if (!here) {
      touchMarkers(cx, cy);
      renderInspector();
      /* THE TRAVERSAL FIGURES ARE RECOMPUTED HERE, on arrival, rather than
       * every frame: they only change when the player reaches a new square,
       * and a flood fill ten times a second for no reason is a cost with
       * nothing to show for it. */
      renderCoverage();
      return;
    }
    if (RUN.suppress) {
      /* Standing on the door we came through: it does nothing until the
       * player steps off it. */
      renderInspector();
      return;
    }
    cross(here);
  }

  function cross(tr) {
    const dest = mapOf(tr.to);
    if (!dest) {
      pause(`That door leads to ${tr.to || 'nowhere'}, and this project has `
            + `no such map. Nothing was changed; the player stayed where `
            + `they were.`);
      return;
    }
    const enter = tr.enter || [];
    const check = blockedReason(tr.to, enter[0], enter[1], {free: false});
    if (check.blocked) {
      pause(`That door arrives at (${enter[0]},${enter[1]}) in `
            + `${label(tr.to)}, and the player cannot stand there: `
            + `${check.why}. The run stopped here rather than putting them `
            + `inside it.`);
      return;
    }
    RUN.exitsUsed.push(`${label(RUN.map)} (${tr.at[0]},${tr.at[1]}) → `
                       + `${label(tr.to)}`);
    RUN.map = tr.to;
    RUN.px = enter[0] * TILE;
    RUN.py = enter[1] * TILE;
    if (FACINGS.includes(tr.facing)) RUN.facing = tr.facing;
    RUN.target = null;
    RUN.moving = false;
    /* THE ARRIVAL SQUARE IS SUPPRESSED, exactly as `player_init` does it: the
     * player is typically standing on the return door and must step off it
     * before it can fire. Any OTHER trigger still works immediately. */
    RUN.suppress = [enter[0], enter[1]];
    markVisited();
    startAudioFor(tr.to);
    renderChrome();
    window.__studio.say(`playtest: ${label(tr.to)} at (${enter[0]},`
                        + `${enter[1]}) facing ${RUN.facing}`);
  }

  function pause(message) {
    RUN.keys = Object.create(null);
    RUN.target = null;
    RUN.moving = false;
    showDialogue([message], {kind: 'problem', title: 'The door did not work'});
  }

  /* ------------------------------------------------- markers and people -- */

  function touchMarkers(x, y) {
    const mk = markerAt(RUN.map, x, y);
    if (!mk) return;
    const key = `${RUN.map}:${x},${y}`;
    const props = Object.entries(mk.properties || {})
      .map(([k, v]) => `${k}: ${v}`);
    if (mk.kind === 'trigger') {
      if (RUN.announced[key]) return;
      RUN.announced[key] = true;
      showDialogue([`TRIGGER (preview): ${mk.label}`].concat(props), {
        kind: 'marker', title: 'A planned trigger',
        unavailable: mk.$unavailable});
    } else if (mk.kind === 'encounter') {
      if (RUN.announced[key]) return;
      RUN.announced[key] = true;
      /* ANNOUNCED, NEVER STARTED. There is no map-authored encounter system
       * in this engine, so beginning a battle here would be inventing one. */
      showDialogue([
        `ENCOUNTER AREA (preview): ${mk.label}. No battle is started.`,
        'This engine has no map-authored encounter system at all -- battles '
        + 'are entered from its own input handler, so an encounter begun here '
        + 'would be one the toolkit invented.',
      ].concat(props), {kind: 'marker', title: 'A planned encounter area',
                        unavailable: mk.$unavailable});
    }
  }

  function interact() {
    const cx = Math.round(RUN.px / TILE);
    const cy = Math.round(RUN.py / TILE);
    const [dx, dy] = DIR_VEC[RUN.facing];
    const fx = cx + dx, fy = cy + dy;

    /* THE ADJACENT FACING CELL, and the map-local identity -- which is the
     * whole of what the engine resolves. */
    const npc = (RUN.npcs[RUN.map] || []).find((n) => n.x === fx && n.y === fy);
    if (npc) { talkTo(npc); return; }

    const mk = markerAt(RUN.map, fx, fy) || markerAt(RUN.map, cx, cy);
    if (mk) { useMarker(mk, mk.at[0], mk.at[1]); return; }

    window.__studio.say('nothing to interact with in front of you');
  }

  function talkTo(npc) {
    const m = mapOf(RUN.map);
    if (!npc.interact) {
      showDialogue([
        `${npc.name} has no interaction id, so pressing A beside them `
        + `resolves to nothing. The engine would publish "no reference".`,
      ], {kind: 'nothing', title: npc.name});
      return;
    }
    const draft = (m.dialogue || {})[String(npc.interact)];
    if (!draft) {
      showDialogue([
        `${npc.name} — interaction ${npc.interact}.`,
        'The engine would publish this identity and flash the screen. No '
        + 'line has been drafted for it yet.',
      ], {kind: 'identity', title: npc.name});
      return;
    }
    /* THE DRAFT, PAGINATED, AND LABELLED A DRAFT EVERY TIME. */
    showDialogue(String(draft.line).split('|').map((s) => s.trim()), {
      kind: 'draft',
      title: `${draft.speaker || npc.name} — draft`,
      unavailable: draft.$unavailable,
    });
  }

  function useMarker(mk, x, y) {
    const key = `${RUN.map}:${x},${y}`;
    const props = Object.entries(mk.properties || {})
      .map(([k, v]) => `${k}: ${v}`);
    if (mk.kind === 'chest') {
      if (RUN.opened[key]) {
        showDialogue(['It is already open. (This run only -- nothing is '
                      + 'remembered after you leave the playtest.)'],
                     {kind: 'marker', title: mk.label});
        return;
      }
      RUN.opened[key] = true;
      showDialogue([`You open ${mk.label}.`].concat(
        props.length ? props : ['Nothing is inside: no reward is invented.']),
        {kind: 'marker', title: 'A planned chest',
         unavailable: mk.$unavailable});
      draw();
      return;
    }
    if (mk.kind === 'searchable') {
      RUN.searched[key] = (RUN.searched[key] || 0) + 1;
      showDialogue([`You search ${mk.label}.`].concat(
        props.length ? props : ['It is a planning marker; nothing happens.']),
        {kind: 'marker', title: 'A planned searchable object',
         unavailable: mk.$unavailable});
      return;
    }
    showDialogue([`${mk.kind}: ${mk.label}`].concat(props),
                 {kind: 'marker', title: `A planned ${mk.kind}`,
                  unavailable: mk.$unavailable});
  }

  /* ------------------------------------------------------- the text box -- */

  function showDialogue(pages, opts) {
    RUN.dialogue = {pages: pages.filter(Boolean), page: 0,
                    opts: opts || {}};
    RUN.moving = false;
    RUN.target = null;
    renderDialogue();
  }

  function renderDialogue() {
    const d = RUN.dialogue;
    const box = $('ptDialogue');
    if (!d) { box.hidden = true; return; }
    box.hidden = false;
    $('ptSpeaker').textContent = d.opts.title || '';
    $('ptText').textContent = d.pages[d.page] || '';
    $('ptPage').textContent = d.pages.length > 1
      ? `${d.page + 1} / ${d.pages.length}` : '';
    /* EVERY DRAFT SAYS IT IS A DRAFT, every marker says it is a preview.
     * A dialogue box that looked like the game would be the single most
     * misleading thing this simulator could do. */
    const note = d.opts.kind === 'draft'
      ? 'DRAFT — Studio preview. This engine has no dialogue system, so this '
        + 'line will NOT appear in a ROM built today.'
      : (d.opts.kind === 'marker'
          ? 'PLANNING MARKER — Studio preview. Not playable in the engine; '
            + 'any effect here lasts only for this run.'
          : (d.opts.unavailable || ''));
    $('ptDraftFlag').textContent = note;
    $('ptDraftFlag').hidden = !note;
    $('ptAdvance').textContent = d.page + 1 < d.pages.length
      ? 'More (Space)' : 'Close (Space)';
  }

  function advanceDialogue() {
    if (!RUN.dialogue) return;
    if (RUN.dialogue.page + 1 < RUN.dialogue.pages.length) {
      RUN.dialogue.page++;
      renderDialogue();
    } else {
      closeDialogue();
    }
  }

  function closeDialogue() {
    RUN.dialogue = null;
    renderDialogue();
    /* A KEY STILL HELD MUST NOT IMMEDIATELY RE-TRIGGER, so the interact keys
     * are cleared with the box. */
    RUN.keys = Object.create(null);
    $('ptCanvas').focus({preventScroll: true});
  }

  /* ------------------------------------------------------------- audio -- */

  function startAudioFor(name) {
    const track = (mapOf(name) || {}).music;
    if (!track) { stopAudio(); updateAudioChrome(null); return; }
    if (AUDIO && AUDIO.dataset.track === track) return;
    stopAudio();
    const el = new Audio(`/media/${encodeURI(track)}`);
    el.loop = true;
    el.volume = (+$('ptVolume').value || 70) / 100;
    el.muted = $('ptMute').getAttribute('aria-pressed') === 'true';
    el.dataset.track = track;
    el.addEventListener('error', () => {
      updateAudioChrome(track, 'could not be played -- exploration is '
                               + 'unaffected');
    });
    AUDIO = el;
    /* STARTED BY A USER GESTURE: entering a playtest is a click or a keypress,
     * which is what browsers require. A refusal is reported, not thrown. */
    el.play().then(() => updateAudioChrome(track),
                   () => updateAudioChrome(track, 'waiting for a click'));
  }

  function stopAudio() {
    if (!AUDIO) return;
    try { AUDIO.pause(); AUDIO.src = ''; } catch (e) { /* released anyway */ }
    AUDIO = null;
  }

  function toggleMute() {
    const btn = $('ptMute');
    const now = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', String(now));
    btn.textContent = now ? 'Unmute' : 'Mute';
    if (AUDIO) AUDIO.muted = now;
  }

  function updateAudioChrome(track, problem) {
    const el = $('ptAudioNote');
    if (!track) {
      el.textContent = 'no preview track on this map';
      return;
    }
    el.textContent = problem ? `${track} — ${problem}`
                             : `${track} — Studio preview only`;
  }

  /* ----------------------------------------------------------- drawing -- */

  function draw() {
    if (!RUN) return;
    const canvas = $('ptCanvas');
    const ctx = canvas.getContext('2d');
    const m = mapOf(RUN.map);
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    const view = cameraOrigin(canvas, m);
    const x0 = Math.floor(view.x / TILE), y0 = Math.floor(view.y / TILE);
    const x1 = Math.ceil((view.x + canvas.width) / TILE);
    const y1 = Math.ceil((view.y + canvas.height) / TILE);

    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        if (x < 0 || y < 0 || x >= m.width || y >= m.height) continue;
        const name = m.legend[m.rows[y][x]];
        if (!name) continue;
        const tile = window.__studio.metatileCanvas(name, 1);
        if (tile) {
          ctx.drawImage(tile, x * TILE - view.x, y * TILE - view.y);
        }
        if (RUN.overlay) drawOverlayCell(ctx, m, x, y, view);
      }
    }
    (RUN.npcs[RUN.map] || []).forEach((n) => drawNpc(ctx, n, view));
    drawPlayer(ctx, view);
    if (RUN.overlay) drawMarkers(ctx, view);
  }

  function cameraOrigin(canvas, m) {
    const mapW = m.width * TILE, mapH = m.height * TILE;
    /* FOLLOW, CLAMP, AND CENTRE A SMALL MAP WITH MARGINS -- a 16x15 interior
     * is smaller than one NES screen, and scrolling it to a corner would be
     * worse than letting it sit in the middle. */
    let x = RUN.px + TILE / 2 - canvas.width / 2;
    let y = RUN.py + TILE / 2 - canvas.height / 2;
    x = mapW <= canvas.width ? -(canvas.width - mapW) / 2
                             : Math.max(0, Math.min(x, mapW - canvas.width));
    y = mapH <= canvas.height ? -(canvas.height - mapH) / 2
                              : Math.max(0, Math.min(y, mapH - canvas.height));
    return {x: Math.round(x), y: Math.round(y)};
  }

  const OVERLAY_COLOURS = {
    open: 'rgba(78,201,138,0.20)',
    solid: 'rgba(255,90,90,0.30)',
    water: 'rgba(78,161,255,0.30)',
  };

  function drawOverlayCell(ctx, m, x, y, view) {
    const mt = metatileAt(m, x, y);
    if (!mt) return;
    const colour = OVERLAY_COLOURS[mt.collision]
      || (mt.walkable ? OVERLAY_COLOURS.open : OVERLAY_COLOURS.solid);
    ctx.fillStyle = colour;
    ctx.fillRect(x * TILE - view.x, y * TILE - view.y, TILE, TILE);
    const tr = (m.transitions || []).find(
      (t) => t.at && t.at[0] === x && t.at[1] === y);
    if (tr) {
      ctx.strokeStyle = '#e0d03c';
      ctx.lineWidth = 2;
      ctx.strokeRect(x * TILE - view.x + 1, y * TILE - view.y + 1,
                     TILE - 2, TILE - 2);
      glyph(ctx, 'D', x, y, view, '#e0d03c');
    }
  }

  /* ONE SYMBOL AND ONE COLOUR PER KIND, so that a map with four kinds of plan
   * on it can be read at a glance rather than counted. The legend in the page
   * is generated from this same table, which is the only way the two can
   * never disagree. Every one of them is DASHED: nothing here is playable. */
  const MARKER_STYLE = {
    chest: {glyph: 'C', colour: '#ffc14d', what: 'chest'},
    searchable: {glyph: 'S', colour: '#6fd3ff', what: 'searchable square'},
    trigger: {glyph: 'T', colour: '#d08cff', what: 'trigger'},
    encounter: {glyph: 'E', colour: '#ff7b7b', what: 'encounter area'},
    note: {glyph: 'N', colour: '#a8b2c0', what: 'note'},
  };
  const MARKER_FALLBACK = {glyph: '?', colour: '#d08cff', what: 'marker'};

  function drawMarkers(ctx, view) {
    ((mapOf(RUN.map) || {}).markers || []).forEach((mk) => {
      if (!mk.at) return;
      const key = `${RUN.map}:${mk.at[0]},${mk.at[1]}`;
      const style = MARKER_STYLE[mk.kind] || MARKER_FALLBACK;
      ctx.save();
      ctx.strokeStyle = style.colour;
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 2;
      ctx.strokeRect(mk.at[0] * TILE - view.x + 1,
                     mk.at[1] * TILE - view.y + 1, TILE - 2, TILE - 2);
      ctx.restore();
      glyph(ctx, RUN.opened[key] ? 'o' : style.glyph,
            mk.at[0], mk.at[1], view, style.colour);
    });
  }

  /* The marker rows of the legend, written once from MARKER_STYLE. */
  function renderLegendMarkers() {
    const box = $('ptLegendPlans');
    if (!box || box.dataset.done) return;
    Object.keys(MARKER_STYLE).forEach((kind) => {
      const s = MARKER_STYLE[kind];
      const row = document.createElement('div');
      const sw = document.createElement('span');
      sw.className = 'sw plan';
      sw.style.borderColor = s.colour;
      const tag = document.createElement('b');
      tag.textContent = s.glyph;
      tag.style.color = s.colour;
      row.append(sw, ' ', tag, ` ${s.what}`);
      box.append(row);
    });
    box.dataset.done = '1';
  }

  function glyph(ctx, text, x, y, view, colour) {
    ctx.save();
    ctx.fillStyle = colour;
    ctx.font = '8px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, x * TILE - view.x + TILE / 2,
                 y * TILE - view.y + TILE / 2);
    ctx.restore();
  }

  function drawNpc(ctx, n, view) {
    const px = n.x * TILE - view.x, py = n.y * TILE - view.y;
    /* AN IDENTIFIABLE PREVIEW FALLBACK. The engine's own sprite art is not
     * loaded here -- a project has one compiled sprite set and the simulator
     * does not compile -- so a character is drawn as a clearly-a-preview
     * marker with its initial, rather than as something pretending to be
     * final art. */
    ctx.save();
    ctx.fillStyle = n.solid ? 'rgba(224,160,80,0.92)'
                            : 'rgba(224,160,80,0.55)';
    ctx.fillRect(px + 2, py + 2, TILE - 4, TILE - 4);
    ctx.strokeStyle = '#2a1d0c';
    ctx.lineWidth = 1;
    ctx.strokeRect(px + 2.5, py + 2.5, TILE - 5, TILE - 5);
    ctx.fillStyle = '#2a1d0c';
    ctx.font = '9px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText((n.name || '?').slice(0, 1).toUpperCase(),
                 px + TILE / 2, py + TILE / 2 + 1);
    ctx.restore();
  }

  function drawPlayer(ctx, view) {
    const px = Math.round(RUN.px - view.x);
    const py = Math.round(RUN.py - view.y);
    if (ATLAS_OK) {
      /* THE APPROVED ATLAS, UNCHANGED: three 16x16 frames across, four rows
       * in the order down, up, left, right. */
      const row = FACINGS.indexOf(RUN.facing);
      const col = RUN.moving ? RUN.animFrame : 1;
      ctx.drawImage(ATLAS, col * TILE, row * TILE, TILE, TILE,
                    px, py, TILE, TILE);
      return;
    }
    ctx.save();
    ctx.fillStyle = '#4ea1ff';
    ctx.fillRect(px + 3, py + 2, TILE - 6, TILE - 4);
    ctx.restore();
  }

  /* -------------------------------------------------------- run control -- */

  function restart() {
    if (!RUN) return;
    const at = RUN.startedAt;
    const framing = RUN.framing;
    const overlay = RUN.overlay;
    const free = RUN.free;
    stopAudio();
    RUN.map = at.map;
    RUN.px = at.cell[0] * TILE;
    RUN.py = at.cell[1] * TILE;
    RUN.facing = 'down';
    RUN.target = null;
    RUN.moving = false;
    RUN.keys = Object.create(null);
    RUN.dialogue = null;
    RUN.suppress = [at.cell[0], at.cell[1]];
    RUN.debugCells = Object.create(null);
    /* EVERY TEMPORARY EFFECT CLEARED, which is the point of R. */
    RUN.opened = Object.create(null);
    RUN.searched = Object.create(null);
    RUN.announced = Object.create(null);
    RUN.visited = Object.create(null);
    RUN.exitsUsed = [];
    RUN.debugMoves = 0;
    RUN.framing = framing;
    RUN.overlay = overlay;
    RUN.free = free;
    seedNpcs();
    markVisited();
    renderDialogue();
    renderChrome();
    startAudioFor(RUN.map);
    RUN.lastMs = performance.now();
    window.__studio.say(
      `restarted at (${at.cell[0]},${at.cell[1]}) in ${label(at.map)} -- `
      + 'chests closed, markers un-announced, coverage cleared');
  }

  function stepNpcs(dt) {
    (RUN.npcs[RUN.map] || []).forEach((n) => {
      if (n.behaviour !== 'pace_h' && n.behaviour !== 'pace_v') return;
      n.phase += dt;
      if (n.phase < 900) return;
      n.phase = 0;
      const axis = n.behaviour === 'pace_h' ? 'x' : 'y';
      const dir = n.legOut ? 1 : -1;
      const nx = axis === 'x' ? n.x + dir : n.x;
      const ny = axis === 'y' ? n.y + dir : n.y;
      const player = [Math.round(RUN.px / TILE), Math.round(RUN.py / TILE)];
      const free = !blockedReason(RUN.map, nx, ny, {free: false}).blocked
                   && !(nx === player[0] && ny === player[1]);
      if (free) {
        n.x = nx;
        n.y = ny;
        n.facing = axis === 'x' ? (dir > 0 ? 'right' : 'left')
                                : (dir > 0 ? 'down' : 'up');
      } else {
        n.legOut = !n.legOut;
      }
    });
  }

  async function exit(why) {
    await restoreEditor(why);
  }

  /* ------------------------------------------------------------- set-up -- */

  function loadAtlas() {
    ATLAS = new Image();
    ATLAS.onload = () => {
      /* CHECKED AGAINST WHAT THE HANDOFF SAYS IT IS. A different shape means
       * a different file, and drawing 16x16 frames out of it would quietly
       * produce nonsense. */
      ATLAS_OK = (ATLAS.naturalWidth === 48 && ATLAS.naturalHeight === 64);
      if (!ATLAS_OK) {
        window.__studio.say(
          `the player atlas is ${ATLAS.naturalWidth}x${ATLAS.naturalHeight}, `
          + 'not 48x64 -- drawing a plain marker instead');
      }
    };
    ATLAS.onerror = () => { ATLAS_OK = false; };
    ATLAS.src = '/art/CH001-C-R3-atlas.png';
  }

  loadAtlas();

  window.__playtest = {
    launch,
    exit,
    restart,
    get run() { return RUN; },
    get snapshot() { return SNAP; },
    get atlasOk() { return ATLAS_OK; },
    /* For the checks: the simulator's own view of a square, so a test can ask
     * the same question the player's feet ask. */
    blockedReason: (x, y, free) => RUN
      ? blockedReason(RUN.map, x, y, {free: !!free}) : null,
    press: (k) => onKeyDown({key: k, preventDefault() {}, target: document.body}),
    release: (k) => onKeyUp({key: k}),
    interact,
    advanceDialogue,
    toggleFree,
    /* ONE SIMULATED FRAME of a chosen length, through the same `step` the
     * animation loop uses. Pass a number to take the clock; pass null to hand
     * it back. The clamp is applied here too, so a caller cannot use this to
     * leap further in one frame than a real long frame could. */
    advance(ms) {
      if (!RUN) return null;
      if (ms === null || ms === undefined) {
        MANUAL = false;
        RUN.lastMs = performance.now();
        return null;
      }
      MANUAL = true;
      const dt = Math.min(Math.max(0, +ms || 0), MAX_DT_MS);
      step(dt);
      stepNpcs(dt);
      draw();
      return {dt, px: RUN.px, py: RUN.py, map: RUN.map,
              cell: [Math.round(RUN.px / TILE), Math.round(RUN.py / TILE)]};
    },
    /* Plain data, not a Set: a check in another process has to be able to
     * read it, and so does anyone typing in the console. */
    coverage() {
      if (!RUN) return null;
      const reach = reachableFromStart();
      const seen = RUN.visited[RUN.map] || {};
      return {
        map: RUN.map,
        reachable: reach.size,
        visited: Object.keys(seen).filter((k) => reach.has(k)).length,
        unreachable: (mapOf(RUN.map).width * mapOf(RUN.map).height)
                     - reach.size,
        exitsUsed: RUN.exitsUsed.slice(),
        debugMoves: RUN.debugMoves,
        blockers: describeBlockers(),
      };
    },
  };
})();
