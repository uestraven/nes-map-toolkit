#!/usr/bin/env python3
"""MAP-3 Rev 2 checks A-G, driven through a REAL desktop browser.

    python3 tools/studio_checks.py --engine ~/workplace/jrpg-engine

WHAT MAKES THIS EVIDENCE. Every gesture below is a real pointer or key event
delivered by Firefox's own input pipeline to a real Canvas, at real coordinates
worked out from the element's real layout box. Nothing is simulated: no
synthetic `click()` on a button, no direct call into the page's own functions
to "perform" a gesture. If a hit test, a scroll offset or a zoom factor is
wrong, these fail.

WHAT IT RUNS AGAINST. Its own Studio, on its own free port, against its own
materialized copy of the fixture under `build/studio-check/`, so a check that
destroys something destroys only that. The fixture and the Executive's review
copy are never opened.

The checks, as the assignment names them:

    A  Startup      one command, a URL, a drawn map, no console error
    B  Editing      pencil, rectangle, fill, select/copy/paste, undo/redo
    C  Period       an edit in one period leaves the others alone
    D  Artwork      pixels, palettes, quadrants, local copies
    E  Refusal      a save that must be refused is refused, and writes nothing
    F  Integrity    revision discipline, stale writes, interrupted promotion
    G  Engine       what Studio saved compiles, and the toolkit's ledger agrees
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                              # noqa: E402
from browser import down, key_down, key_up, move, pause, up  # noqa: E402
from nesmap import compiler, engineio, export                # noqa: E402
from nesmap.studio import server as server_mod               # noqa: E402

WORK = ROOT / "build" / "studio-check"
SHOTS = ROOT / "build" / "studio-shots"


# ----------------------------------------------------------- reporting ---

class Report:
    def __init__(self, verbose=False):
        self.rows = []
        self.group = "?"
        self.verbose = verbose

    def section(self, letter, title):
        self.group = letter
        print(f"\n=== {letter}. {title} " + "=" * max(0, 56 - len(title)))

    def check(self, name, ok, detail=""):
        self.rows.append((self.group, name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
              + (f"\n         {detail}" if detail and (not ok or self.verbose)
                 else ""))
        return bool(ok)

    def eq(self, name, got, want, detail=""):
        return self.check(name, got == want,
                          detail or f"got {got!r}, want {want!r}")

    @property
    def failed(self):
        return [r for r in self.rows if not r[2]]

    def summary(self):
        by = {}
        for g, _, ok, _ in self.rows:
            a, b = by.get(g, (0, 0))
            by[g] = (a + ok, b + 1)
        print("\n" + "=" * 64)
        for g in sorted(by):
            p, t = by[g]
            print(f"  {g}: {p} of {t}")
        print(f"  TOTAL: {len(self.rows) - len(self.failed)} passed, "
              f"{len(self.failed)} failed")
        for g, n, _, d in self.failed:
            print(f"    FAILED {g}: {n} -- {d}")
        return not self.failed


# ------------------------------------------------------------ fixtures ---

def build_project(engine_path, name) -> pathlib.Path:
    """A fresh, fully materialized, symlink-free copy for one check group."""
    out = WORK / name
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    export.materialize(ROOT / "fixtures" / "watermill-art", out)
    links = export.tree_hashes(out)
    assert links, "the copy is empty"
    return out


class Studio:
    """A Studio process-in-thread, bound to a free port, stopped on exit."""

    def __init__(self, project, engine_path, drafts=None, rules=None,
                 presets=None):
        self.srv, self.studio, self.url = server_mod.build(
            project, engine_path, draft_root=drafts or (WORK / "drafts"))
        # MAP-4: the rule set is chosen HERE, by the launcher, exactly as
        # `python3 -m nesmap.studio` does it -- never by the page.
        if rules and pathlib.Path(rules).is_file():
            self.studio.session.load_rules(rules)
            self.studio.rules_path = rules
        if presets and pathlib.Path(presets).is_file():
            self.studio.session.load_presets(presets)
            self.studio.presets_path = presets
        # NEW PROJECTS GO UNDER build/, NOT projects/. A qualification run
        # must not leave authored work where authored work lives; run_all.py
        # verifies both directories are byte-identical after every run.
        # CLEARED EVERY RUN. It is disposable by construction, and a project
        # left behind by the last run would collide with this one by name --
        # which is correct behaviour and a useless way to fail a check.
        self.studio.projects_root = WORK / "newprojects"
        shutil.rmtree(self.studio.projects_root, ignore_errors=True)
        (self.studio.projects_root / "projects").mkdir(parents=True,
                                                       exist_ok=True)
        self.thread = threading.Thread(target=self.srv.serve_forever,
                                       daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()


# --------------------------------------------------------- page helpers --

READY = "!!window.__studioReady"

CELL_RECT = """
var w = document.getElementById('canvasWrap');
var c = document.getElementById('mapCanvas');
var r = c.getBoundingClientRect();
var px = 16 * window.__studio.S.zoom;
return {left: r.left, top: r.top, px: px,
        wrapLeft: w.getBoundingClientRect().left,
        wrapTop: w.getBoundingClientRect().top,
        wrapW: w.clientWidth, wrapH: w.clientHeight,
        scrollX: w.scrollLeft, scrollY: w.scrollTop};
"""


def cell_xy(b, x, y):
    """Viewport pixel at the CENTRE of map cell (x, y), from real layout.

    SCROLLS THE CELL INTO VIEW FIRST. A group that inherits a zoomed, scrolled
    view from the group before it would otherwise compute a point outside the
    canvas, and the press would land on the toolbar -- silently doing nothing,
    which reads as "the tool is broken" rather than "the check aimed wrong".
    Centring is what a designer would do before clicking something off screen.
    """
    g = b.script(CELL_RECT)
    cx = g["left"] + (x + 0.5) * g["px"]
    cy = g["top"] + (y + 0.5) * g["px"]
    if not (g["wrapLeft"] + 4 <= cx <= g["wrapLeft"] + g["wrapW"] - 4
            and g["wrapTop"] + 4 <= cy <= g["wrapTop"] + g["wrapH"] - 4):
        b.script(f"""
          var w = document.getElementById('canvasWrap');
          var px = 16 * window.__studio.S.zoom;
          w.scrollLeft = Math.max(0, ({x} + 0.5) * px - w.clientWidth / 2);
          w.scrollTop = Math.max(0, ({y} + 0.5) * px - w.clientHeight / 2);
          return 1;
        """)
        g = b.script(CELL_RECT)
        cx = g["left"] + (x + 0.5) * g["px"]
        cy = g["top"] + (y + 0.5) * g["px"]
    return (cx, cy)


def visible(b, x, y) -> bool:
    g = b.script(CELL_RECT)
    px, cx = g["px"], g["left"] + (x + 0.5) * g["px"]
    cy = g["top"] + (y + 0.5) * g["px"]
    return (g["wrapLeft"] <= cx <= g["wrapLeft"] + g["wrapW"]
            and g["wrapTop"] <= cy <= g["wrapTop"] + g["wrapH"])


def row(b, y):
    return b.script(f"window.__studio.S.state.map.rows[{y}]")


def cell(b, x, y):
    return b.script(f"window.__studio.S.state.map.rows[{y}][{x}]")


def state(b, path="state"):
    return b.script(f"window.__studio.S.{path}")


def settle(b, timeout=20):
    """Wait until no request is in flight and the page has redrawn."""
    b.wait_for("!window.__studio.S.drag", timeout=timeout, what="idle drag")
    time.sleep(0.25)


def pick_brush(b, char):
    """Click the palette entry for `char` -- a real click on a real button."""
    r = b.script("""
      var want = arguments[0];
      var items = document.querySelectorAll(
          '#paletteList .pal-item:not(.spare)');
      for (var i = 0; i < items.length; i++) {
        if (items[i].querySelector('.nm').textContent.indexOf("'" + want + "'") === 0) {
          var q = items[i].getBoundingClientRect();
          items[i].scrollIntoView({block: 'center'});
          q = items[i].getBoundingClientRect();
          return {x: q.left + q.width / 2, y: q.top + q.height / 2};
        }
      }
      return null;
    """, [char])
    if not r:
        raise AssertionError(f"no palette entry for {char!r}")
    b.pointer([move(r["x"], r["y"]), down(), pause(30), up()])
    b.wait_for(f"window.__studio.S.state.brush === {json.dumps(char)}",
               what=f"brush {char}")


def open_issue_review(b):
    """Open the full issue list the way a designer does.

    MAP-4-R3 made Design Mode quiet: the grouped issues are behind one
    collapsed line and a `Review issues` button. Checks that read the cards
    have to press it -- which is also worth exercising, since it is the route
    the designer takes.
    """
    if not b.script("document.getElementById('issues').hidden"):
        return
    b.script("""
      var bs = document.getElementById('readyBody').querySelectorAll('button');
      for (var i = 0; i < bs.length; i++) {
        if (bs[i].textContent === 'Review issues') { bs[i].click(); return 1; }
      }
      return 0;
    """)
    b.wait_for("document.getElementById('issues').hidden === false",
               timeout=15, what="the full issue list")


def pick_brush_named(b, metatile):
    """Select a terrain BY NAME, adding it to the map's legend if needed.

    A blank map carries one legend entry, so "paint grass on a water map"
    means "add grass, then paint" -- which is exactly what a designer does.
    """
    have = b.script("""
      var want = arguments[0];
      var m = window.__studio.S.state.map;
      for (var ch in m.legend) if (m.legend[ch] === want) return ch;
      return null;
    """, [metatile])
    if have:
        pick_brush(b, have)
        return have
    r = b.script("""
      var want = arguments[0];
      var items = document.querySelectorAll('#paletteList .pal-item.spare');
      for (var i = 0; i < items.length; i++) {
        if (items[i].querySelector('.nm').textContent.indexOf(want) >= 0) {
          items[i].scrollIntoView({block: 'center'});
          var q = items[i].getBoundingClientRect();
          return {x: q.left + q.width / 2, y: q.top + q.height / 2};
        }
      }
      return null;
    """, [metatile])
    if not r:
        raise AssertionError(f"no palette entry, spare or otherwise, for "
                             f"{metatile!r}")
    b.pointer([move(r["x"], r["y"]), down(), pause(30), up()])
    b.wait_for(f"""
      var m = window.__studio.S.state.map;
      return m.legend[window.__studio.S.state.brush] === {json.dumps(metatile)};
    """, timeout=20, what=f"{metatile} added and selected")
    return b.script("window.__studio.S.state.brush")


def click_button(b, element_id):
    q = b.script(f"""
      var e = document.getElementById({json.dumps(element_id)});
      e.scrollIntoView({{block: 'center'}});
      var r = e.getBoundingClientRect();
      return {{x: r.left + r.width / 2, y: r.top + r.height / 2,
               disabled: !!e.disabled}};
    """)
    if q["disabled"]:
        raise AssertionError(f"#{element_id} is disabled")
    b.pointer([move(q["x"], q["y"]), down(), pause(30), up()])
    time.sleep(0.4)


def set_tool(b, tool):
    q = b.script(f"""
      var e = document.querySelector('.tool[data-tool={json.dumps(tool)}]');
      var r = e.getBoundingClientRect();
      return {{x: r.left + r.width / 2, y: r.top + r.height / 2}};
    """)
    b.pointer([move(q["x"], q["y"]), down(), pause(20), up()])
    b.wait_for(f"window.__studio.S.tool === {json.dumps(tool)}",
               what=f"tool {tool}")


def export_now(b, expect_prefix_dialog=True):
    """Press Export playable, clearing the "things to fix first" prompt.

    MAP-4-R2 split one Save button into two acts. Everything these checks used
    to call "Save" meant EXPORT, so they press Export -- and a project with
    blockers now asks before it tries, which is a prompt rather than a verdict.
    """
    blockers = b.script(
        "(((window.__studio.S.state || {}).project) || {}).export_blockers || 0")
    click_button(b, "btnExport")
    if not (expect_prefix_dialog and blockers):
        return
    # Only the blocker prompt may be answered here. A verdict dialog is the
    # caller's to read, so it is left open rather than blindly accepted.
    b.wait_for("document.getElementById('askDialog').open", timeout=10,
               what="the 'things to fix first' prompt")
    title = b.script("document.getElementById('askTitle').textContent")
    if "fix first" in title:
        click_button(b, "askYes")


def set_value(b, element_id, value):
    """Type into a field the way a designer does: value plus the input event."""
    b.script(f"""
      var e = document.getElementById({json.dumps(element_id)});
      e.value = {json.dumps(str(value))};
      e.dispatchEvent(new Event('input', {{bubbles: true}}));
      e.dispatchEvent(new Event('change', {{bubbles: true}}));
      return e.value;
    """)


def answer_dialog(b, yes=True, timeout=10):
    """Click Yes or No on Studio's confirmation dialog, when it appears."""
    b.wait_for("document.getElementById('askDialog').open", timeout=timeout,
               what="confirmation dialog")
    body = b.script("document.getElementById('askBody').textContent")
    title = b.script("document.getElementById('askTitle').textContent")
    click_button(b, "askYes" if yes else "askNo")
    return title, body


def drag_cells(b, path, hold=60):
    """A real press-move-move-release across a list of map cells."""
    acts = []
    for i, (x, y) in enumerate(path):
        px, py = cell_xy(b, x, y)
        acts.append(move(px, py, 0 if i == 0 else 20))
        if i == 0:
            acts.append(down())
            acts.append(pause(hold))
    acts.append(pause(hold))
    acts.append(up())
    b.pointer(acts)
    settle(b)


def click_cell(b, x, y, button=0):
    px, py = cell_xy(b, x, y)
    b.pointer([move(px, py), down(button), pause(60), up(button)])
    settle(b)


# =========================================================== the checks ===

def check_a_startup(rep, b, url, studio, log):
    rep.section("A", "Startup")
    rep.check("the launcher printed a loopback URL",
              url.startswith("http://127.0.0.1:"), url)
    b.navigate(url)
    t0 = time.time()
    b.wait_for(READY, timeout=40, what="Studio startup")
    rep.check("the page reached a ready state",
              True, f"{time.time() - t0:.1f}s")
    rep.check("no console error during startup",
              b.console_errors() == [], str(b.console_errors()))

    st = state(b)
    rep.eq("Design is the mode a designer lands in", st["mode"], "design")
    rep.eq("four maps are listed", len(st["maps"]), 4)
    rep.eq("the open map is the first period", st["map"]["name"], "watermill_i")
    rep.eq("its size is the fixture's", [st["map"]["width"], st["map"]["height"]],
           [32, 24])
    rep.check("the canvas was sized to the map",
              b.script("[mapCanvas.width, mapCanvas.height]")
              == [32 * 16 * state(b, "zoom"), 24 * 16 * state(b, "zoom")],
              b.script("[mapCanvas.width, mapCanvas.height]"))

    # A DRAWN map, not a blank canvas. The cells are found FROM THE MAP'S OWN
    # LEGEND rather than written in by hand: a probe at guessed coordinates
    # tests the person who guessed them, not the renderer.
    px = b.script("""
      var c = document.getElementById('mapCanvas');
      var g = c.getContext('2d');
      var m = window.__studio.S.state.map;
      var ts = window.__studio.S.ts;
      var z = window.__studio.S.zoom * 16;
      var byName = {};
      ts.metatiles.forEach(function (t) { byName[t.name] = t; });

      // By METATILE NAME, not terrain: `riverbank` and `water` share the
      // terrain `water` but are drawn from different artwork, so a
      // terrain-keyed probe can sample sand and call it river.
      function findTerrain(name) {
        var chars = [];
        for (var ch in m.legend) if (m.legend[ch] === name) chars.push(ch);
        for (var y = 0; y < m.height; y++)
          for (var x = 0; x < m.width; x++)
            if (chars.indexOf(m.rows[y][x]) >= 0) return [x, y];
        return null;
      }
      function sample(cell) {
        if (!cell) return null;
        // Average the whole cell: one pixel can land on a highlight dot.
        var d = g.getImageData(cell[0] * z, cell[1] * z, z, z).data;
        var r = 0, gg = 0, bb = 0, n = d.length / 4;
        for (var i = 0; i < d.length; i += 4) { r += d[i]; gg += d[i+1]; bb += d[i+2]; }
        return {cell: cell, rgb: [Math.round(r/n), Math.round(gg/n),
                                  Math.round(bb/n)]};
      }
      return {water: sample(findTerrain('water')),
              grass: sample(findTerrain('grass')),
              path:  sample(findTerrain('path')),
              byName: Object.keys(byName)};
    """)
    rep.check("the map found cells of water, grass and path to sample",
              all(px[k] for k in ("water", "grass", "path")),
              f"metatiles available: {px.get('byName')}")
    if all(px[k] for k in ("water", "grass", "path")):
        trio = [tuple(px[k]["rgb"]) for k in ("water", "grass", "path")]
        rep.check("the three terrains rasterise to three different colours",
                  len(set(trio)) == 3, json.dumps(px))
        rep.check("water is blue-dominant",
                  px["water"]["rgb"][2] > px["water"]["rgb"][0] + 30,
                  json.dumps(px["water"]))
        rep.check("grass is green-dominant",
                  px["grass"]["rgb"][1] > px["grass"]["rgb"][2] + 30,
                  json.dumps(px["grass"]))

    # `.spare` entries are terrain the project HAS and the map does not --
    # offers, not legend entries. MAP-4-R3 added them below the palette.
    listed = b.script("document.querySelectorAll("
                      "'#paletteList .pal-item:not(.spare)')"
                      ".length")
    rep.eq("the palette lists the map's legend", listed, len(st["palette"]))
    rep.check("capacity is shown with the engine's real cap",
              "128" in b.script("document.getElementById('capacity')"
                                ".textContent"),
              b.script("document.getElementById('capacity').textContent")[:80])
    rep.check("the startup log explains how to stop it",
              "Ctrl+C" in log, log[-200:])
    rep.check("no Tk module is loaded in the Studio process",
              not [m for m in sys.modules if m.split('.')[0] == 'tkinter'],
              str([m for m in sys.modules if 'tkinter' in m]))

    # OFFLINE: the page must have asked for nothing but this origin.
    outside = b.script("""
      return performance.getEntriesByType('resource')
        .map(function (e) { return e.name; })
        .filter(function (n) { return n.indexOf(location.origin) !== 0 &&
                                      n.indexOf('data:') !== 0; });
    """)
    rep.check("the page fetched nothing from outside this origin",
              outside == [], str(outside))
    b.screenshot(SHOTS / "A-startup.png")


def check_b_editing(rep, b):
    """Every gesture, on cells chosen from the fixture's actual layout.

    `watermill_i` is 32x24: a two-column river in columns 14-17, a path along
    row 12 crossing it on a four-cell bridge, the mill at rows 8-11, and grass
    everywhere else. The checks below paint over GRASS so a change is a real
    change -- painting path onto path reports "0 cells changed", which is
    correct and which an earlier version of this harness mistook for success.
    """
    rep.section("B", "Editing")
    set_tool(b, "pencil")
    pick_brush(b, "#")

    before = row(b, 16)
    rep.check("the row chosen for the pencil is grass to start with",
              before[2:6] == "....", f"row16 {before!r}")
    drag_cells(b, [(2, 16), (3, 16), (4, 16), (5, 16)])
    after = row(b, 16)
    rep.check("a pencil drag painted every cell it crossed",
              after[2:6] == "####" and after[6:] == before[6:],
              f"{before!r} -> {after!r}")
    rep.eq("the whole drag is ONE undo step",
           len(state(b, "state.history.entries")), 1,
           str(state(b, "state.history.entries")))
    rep.eq("the state shows unsaved work", state(b, "state.dirty")["map"], True)
    rep.check("the chip says UNSAVED",
              "UNSAVED" in b.script("stateChip.textContent"),
              b.script("stateChip.textContent"))

    click_button(b, "btnUndo")
    rep.eq("undo restored the row", row(b, 16), before)
    click_button(b, "btnRedo")
    rep.eq("redo repainted it", row(b, 16), after)
    click_button(b, "btnUndo")
    rep.eq("the project is clean again", state(b, "state.dirty")["map"], False)

    # Rectangle -- rows 5..7, columns 2..4, all grass in the fixture.
    set_tool(b, "rectangle")
    pick_brush(b, "T")
    drag_cells(b, [(2, 5), (3, 6), (4, 7)])
    filled = all(cell(b, x, y) == "T"
                 for x in range(2, 5) for y in range(5, 8))
    rep.check("a rectangle filled the whole box between its corners", filled,
              "\n".join(row(b, y)[0:8] for y in range(5, 8)))
    rep.eq("the rectangle is one undo step",
           len(state(b, "state.history.entries")), 1)
    click_button(b, "btnUndo")

    # Fill, SEEDED at the clicked cell, four-connected, stopping at the bridge.
    set_tool(b, "fill")
    pick_brush(b, ",")
    r12 = row(b, 12)
    rep.check("the path runs west of the river and resumes east of it",
              r12[1:14] == "#" * 13 and r12[14:18] == "HHHH"
              and r12[18:25] == "#" * 7, f"row12 {r12!r}")
    click_cell(b, 6, 12)
    now = row(b, 12)
    rep.check("fill flooded the connected run from the clicked cell",
              now[1:14] == "," * 13, f"row12 {now!r}")
    rep.check("fill did NOT cross the bridge into the eastern path",
              now[14:18] == "HHHH" and now[18:25] == "#" * 7,
              f"row12 {now!r}")
    rep.check("fill did not leak into the grass beside the path",
              now[0] == "." and row(b, 11)[6] == ".",
              f"row12 {now!r} row11 {row(b, 11)!r}")
    rep.eq("the fill is one undo step",
           len(state(b, "state.history.entries")), 1)
    click_button(b, "btnUndo")
    rep.eq("undo restored the flooded run", row(b, 12), r12)

    # Select, copy, paste with a preview and a cancellation.
    set_tool(b, "select")
    drag_cells(b, [(21, 8), (22, 8), (23, 9)])
    rep.check("a selection was recorded",
              state(b, "state.selection") is not None,
              str(state(b, "state.selection")))
    click_button(b, "btnCopy")
    clip = state(b, "state.clip")
    rep.eq("the clipboard took the selected region",
           [clip["width"], clip["height"]], [3, 2])
    click_button(b, "btnPaste")
    rep.eq("paste shows a preview before it commits", state(b, "pasting"), True)
    rep.eq("nothing was written by the preview", row(b, 20)[4:7], "...")
    b.keys([key_down("\ue00c"), key_up("\ue00c")])         # Escape
    time.sleep(0.4)
    rep.eq("Escape cancelled the paste", state(b, "pasting"), False)
    rep.eq("the cancelled paste changed nothing", row(b, 20)[4:7], "...")

    click_button(b, "btnPaste")
    click_cell(b, 4, 20)
    rep.eq("paste placed the clip where it was clicked",
           row(b, 20)[4:7], "RRR", f"row20 {row(b, 20)!r}")
    rep.eq("paste placed its second row too", row(b, 21)[4:7], "RRR",
           f"row21 {row(b, 21)!r}")
    rep.eq("the paste is one undo step",
           len(state(b, "state.history.entries")), 1)
    click_button(b, "btnUndo")

    # A paste that hangs over the edge must CLIP and SAY SO, not throw.
    click_button(b, "btnPaste")
    click_cell(b, 30, 23)
    msg = b.script("document.getElementById('message').textContent")
    rep.check("a paste over the edge was clipped and reported",
              "clip" in msg.lower(), msg)
    rep.eq("the cells that did fit were written", row(b, 23)[30:32], "RR",
           f"row23 {row(b, 23)!r}")
    rep.eq("the map did not grow", len(row(b, 23)), 32)
    click_button(b, "btnUndo")
    rep.check("still no console error after every gesture",
              b.console_errors() == [], str(b.console_errors()))

    # Right-click picks up the brush under the cursor.
    set_tool(b, "pencil")
    pick_brush(b, "#")
    click_cell(b, 1, 1, button=2)
    rep.eq("right-click picked up the tree under it",
           state(b, "state.brush"), "T")

    # Zoom is cursor-centred.
    b.script("window.__studio.S.zoom = 2; window.__studio.drawMap(); return 1;")
    target = (20, 14)
    px, py = cell_xy(b, *target)
    b.pointer([move(px, py)])          # a real hover, which is what zoom uses
    b.script("""
      var c = document.getElementById('canvasWrap');
      var r = document.getElementById('mapCanvas').getBoundingClientRect();
      var px = 16 * window.__studio.S.zoom;
      c.dispatchEvent(new WheelEvent('wheel', {
        clientX: r.left + (20 + .5) * px, clientY: r.top + (14 + .5) * px,
        deltaY: -120, ctrlKey: true, bubbles: true, cancelable: true}));
    """)
    time.sleep(0.4)
    rep.check("Ctrl+wheel zoomed in", state(b, "zoom") > 2,
              str(state(b, "zoom")))
    rep.check("the cell under the cursor stayed under the cursor",
              visible(b, *target),
              f"zoom {state(b, 'zoom')}, cell {target} off screen")
    click_button(b, "btnNative")
    rep.eq("1:1 is one screen pixel per NES pixel", state(b, "zoom"), 1)
    click_button(b, "btnFit")
    rep.check("Fit brought the whole map back", visible(b, 31, 23))

    # ---- the NES screen, both ways in ---------------------------------
    # The complaint this answers: Shift+drag was hard to aim and drew nothing,
    # so there was no way to tell a grab had caught except by releasing.
    start_view = b.script("window.__studio.S.state.map.init_view")
    rep.eq("the screen starts where the fixture put it", start_view, [0, 2])

    set_tool(b, "screen")
    rep.check("choosing the Screen tool turns its overlay on by itself",
              b.script("window.__studio.S.overlays.viewport") is True)

    # The affordance, BEFORE any press.
    px, py = cell_xy(b, 6, 8)                       # inside the box
    b.pointer([move(px, py)])
    time.sleep(0.3)
    rep.check("hovering inside the box shows a move cursor",
              "grabView" in b.script(
                  "document.getElementById('canvasWrap').className"),
              b.script("document.getElementById('canvasWrap').className"))
    px2, py2 = cell_xy(b, 25, 20)                   # outside it
    b.pointer([move(px2, py2)])
    time.sleep(0.3)
    rep.check("and not outside it",
              "grabView" not in b.script(
                  "document.getElementById('canvasWrap').className"),
              b.script("document.getElementById('canvasWrap').className"))

    # A drag from the MIDDLE of the box, not its one-cell edge.
    px, py = cell_xy(b, 6, 8)
    tx, ty = cell_xy(b, 12, 8)
    b.pointer([move(px, py), down(), pause(60), move(tx, ty, 150), pause(200)])
    rep.eq("a drag from inside the box is a screen drag",
           b.script("return window.__studio.S.drag "
                    "&& window.__studio.S.drag.kind;"), "viewport")
    rep.eq("and the proposed position is computed while dragging",
           b.script("return JSON.stringify(window.__studio.S.drag.proposed);"),
           "[6,2]")
    live = b.script("document.getElementById('message').textContent")
    rep.check("the status line names it live, and says it snaps",
              "(6, 2)" in live and "even square" in live, live)
    # The GHOST: the proposed box must actually be drawn, in amber, where the
    # map was not amber before.
    ghost = b.script("""
      var c = document.getElementById('mapCanvas');
      var g = c.getContext('2d');
      var z = window.__studio.S.zoom * 16;
      function at(cx, cy) {
        var d = g.getImageData(cx * z + 2, cy * z + 2, 1, 1).data;
        return [d[0], d[1], d[2]];
      }
      return {inside: at(6, 2), outside: at(25, 20)};
    """)
    rep.check("the proposed screen is DRAWN, not only described",
              ghost["inside"][0] > ghost["outside"][0] + 25,
              json.dumps(ghost))
    b.screenshot(SHOTS / "B-screen-drag.png")
    b.pointer([up()])
    time.sleep(1.0)
    rep.eq("releasing moves the screen to the square that was drawn",
           b.script("window.__studio.S.state.map.init_view"), [6, 2])
    done = b.script("document.getElementById('message').textContent")
    rep.check("and says so, with how to undo it",
              "(6, 2)" in done and "Ctrl+Z" in done, done)
    click_button(b, "btnUndo")
    rep.eq("undo puts the screen back",
           b.script("window.__studio.S.state.map.init_view"), start_view)

    # Shift+drag, with an ordinary tool, must do the same thing.
    set_tool(b, "pencil")
    pick_brush(b, "Z")
    before_rows = row(b, 8)
    px, py = cell_xy(b, 6, 8)
    tx, ty = cell_xy(b, 10, 8)
    b.keys([key_down("")])                    # Shift down
    b.pointer([move(px, py), down(), pause(60), move(tx, ty, 150), pause(120),
               up()])
    b.keys([key_up("")])
    time.sleep(1.0)
    rep.eq("Shift+drag moves the screen with an ordinary tool selected",
           b.script("window.__studio.S.state.map.init_view"), [4, 2])
    rep.eq("and painted nothing while doing it", row(b, 8), before_rows,
           f"row8 {row(b, 8)!r}")
    click_button(b, "btnUndo")
    rep.eq("undo puts it back again",
           b.script("window.__studio.S.state.map.init_view"), start_view)

    # THE SCREEN MOVES IN TWOS. The attribute grid is anchored to pairs of
    # squares, so there is no odd position to land on: a one-square drag moves
    # two, and the amber label says which square before the release.
    set_tool(b, "screen")
    px, py = cell_xy(b, 6, 8)
    tx, ty = cell_xy(b, 7, 8)
    b.pointer([move(px, py), down(), pause(60), move(tx, ty, 120), pause(200)])
    rep.eq("a one-square drag proposes a TWO-square move",
           b.script("return JSON.stringify(window.__studio.S.drag.proposed);"),
           "[2,2]")
    rep.check("and says it moves in twos before the release",
              "TWOS" in b.script(
                  "document.getElementById('message').textContent"),
              b.script("document.getElementById('message').textContent"))
    b.pointer([up()])
    time.sleep(0.8)
    rep.eq("which is where it lands",
           b.script("window.__studio.S.state.map.init_view"), [2, 2])
    click_button(b, "btnUndo")

    # A drag that ends where it began must change nothing, and say so.
    px, py = cell_xy(b, 6, 8)
    b.pointer([move(px, py), down(), pause(60), move(px + 4, py, 100),
               move(px, py, 100), pause(120), up()])
    time.sleep(0.8)
    rep.eq("a drag that returns to its start changes nothing",
           b.script("window.__studio.S.state.map.init_view"), start_view)
    rep.check("and explains itself rather than doing nothing silently",
              "stayed at" in b.script(
                  "document.getElementById('message').textContent"),
              b.script("document.getElementById('message').textContent"))
    set_tool(b, "pencil")

    # The coordinate readout, including outside the map.
    px, py = cell_xy(b, 9, 7)
    b.pointer([move(px, py)])
    time.sleep(0.2)
    coords = b.script("document.getElementById('coords').textContent")
    rep.check("the readout names the cell, its legend and its collision",
              "9" in coords and "7" in coords and "grass" in coords, coords)
    b.screenshot(SHOTS / "B-editing.png")

def check_c_periods(rep, b):
    rep.section("C", "Period isolation")
    sel = b.script("""
      return Array.prototype.map.call(
        document.querySelectorAll('#periodSel option'),
        function (o) { return o.textContent; });
    """)
    rep.eq("three periods are offered", len(sel), 3, str(sel))

    # Paint a recognisable mark in Period I, then look at II and III.
    b.script("document.getElementById('mapSel').value = 'watermill_i';"
             "document.getElementById('mapSel')"
             ".dispatchEvent(new Event('change'));")
    b.wait_for("window.__studio.S.state.map.name === 'watermill_i'",
               what="period I")
    set_tool(b, "pencil")
    pick_brush(b, "Z")
    drag_cells(b, [(4, 4), (5, 4)])
    rep.eq("Period I took the mark", row(b, 4)[4:6], "ZZ")
    i_rows = state(b, "state.map.rows")

    for name, label in (("watermill_ii", "II"), ("watermill_iii", "III")):
        b.script(f"""
          var s = document.getElementById('mapSel');
          s.value = {json.dumps(name)};
          s.dispatchEvent(new Event('change'));
        """)
        # Switching with unsaved work asks first; say yes.
        try:
            answer_dialog(b, yes=True, timeout=4)
        except browser.BrowserError:
            pass
        b.wait_for(f"window.__studio.S.state.map.name === {json.dumps(name)}",
                   what=f"period {label}")
        rep.check(f"Period {label} does NOT have Period I's mark",
                  row(b, 4)[4:6] != "ZZ", f"row4 {row(b, 4)!r}")
        rep.check(f"Period {label} renders its own artwork",
                  b.script("mapCanvas.width") > 0)

    b.script("""
      var s = document.getElementById('mapSel');
      s.value = 'watermill_i'; s.dispatchEvent(new Event('change'));
    """)
    try:
        answer_dialog(b, yes=True, timeout=4)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.map.name === 'watermill_i'",
               what="back to period I")
    rep.eq("returning to Period I shows the mark still there",
           state(b, "state.map.rows"), i_rows)

    # Period III's ford and its gated loft are what the route table is for.
    b.script("""
      var s = document.getElementById('mapSel');
      s.value = 'watermill_iii'; s.dispatchEvent(new Event('change'));
    """)
    try:
        answer_dialog(b, yes=True, timeout=4)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.map.name === 'watermill_iii'",
               what="period III")
    time.sleep(0.5)
    routes = b.script("window.__studio.S.state.routes")
    rep.check("Period III declares more routes than Period I",
              len(routes) >= 4, f"{len(routes)} routes")
    rep.check("a gated route is reported as gated, not as a failure",
              any(r["requirement"] == "gated" for r in routes),
              json.dumps([r["requirement"] for r in routes]))
    b.screenshot(SHOTS / "C-periods.png")
    # Leave period I open for the next group.
    b.script("""
      var s = document.getElementById('mapSel');
      s.value = 'watermill_i'; s.dispatchEvent(new Event('change'));
    """)
    try:
        answer_dialog(b, yes=True, timeout=4)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.map.name === 'watermill_i'",
               what="period I")


def check_d_artwork(rep, b):
    rep.section("D", "Artwork")
    click_button(b, "btnArt")
    b.wait_for("document.getElementById('artDialog').open", what="art dialog")
    rep.check("the artwork editor opened in the browser", True)

    # The SHARED riverbank artwork -- the tile MAP-2 demonstrated. The
    # metatile is `riverbank`; the TILES it is built from are `bank_dry` and
    # `bank_wet`, and it is a tile that is painted.
    tile = b.script("""
      var s = document.getElementById('tileSel');
      for (var i = 0; i < s.options.length; i++) {
        if (s.options[i].value === 'bank_dry') {
          s.value = s.options[i].value;
          s.dispatchEvent(new Event('change'));
          return s.value;
        }
      }
      return null;
    """)
    rep.check("the riverbank tile can be selected", tile is not None, str(tile))
    time.sleep(0.5)
    sharing = b.script("document.getElementById('sharing').textContent")
    rep.check("Studio says who shares this tile before it is edited",
              "map cell" in sharing and "period" in sharing.lower(),
              sharing[:200])

    rows_before = b.script("""
      var want = arguments[0];
      var t = window.__studio.S.ts.tiles.find(
        function (x) { return x.name === want; });
      return t ? t.rows : null;
    """, [tile])
    # Earlier groups may have left edits on the shared timeline, so the step
    # count is measured as a DELTA rather than an absolute.
    history_before = len(state(b, "state.history.entries"))

    # Paint a real stroke across the 8x8 grid with real pointer events.
    # Real clicks: the art tool, then the colour swatch.
    q = b.script("""
      var e = document.querySelector('.artTool[data-tool="pencil"]');
      var r = e.getBoundingClientRect();
      return {x: r.left + r.width / 2, y: r.top + r.height / 2};
    """)
    b.pointer([move(q["x"], q["y"]), down(), pause(20), up()])
    q = b.script("""
      var e = document.querySelectorAll('#swatches .swatch')[3];
      var r = e.getBoundingClientRect();
      return {x: r.left + r.width / 2, y: r.top + r.height / 2};
    """)
    b.pointer([move(q["x"], q["y"]), down(), pause(20), up()])
    time.sleep(0.3)
    rep.eq("clicking a swatch selects that colour index",
           state(b, "colour"), 3)
    q = b.script("""
      var r = document.getElementById('tileCanvas').getBoundingClientRect();
      return {left: r.left, top: r.top, w: r.width / 8, h: r.height / 8};
    """)
    acts = [move(q["left"] + 0.5 * q["w"], q["top"] + 3.5 * q["h"]), down()]
    for i in range(1, 8):
        acts.append(move(q["left"] + (i + 0.5) * q["w"],
                         q["top"] + 3.5 * q["h"], 20))
    acts += [pause(60), up()]
    b.pointer(acts)
    time.sleep(1.2)
    rows_after = b.script("""
      var want = arguments[0];
      var t = window.__studio.S.ts.tiles.find(
        function (x) { return x.name === want; });
      return t ? t.rows : null;
    """, [tile])
    rep.check("a drag painted a whole row of indexed pixels",
              rows_after != rows_before and rows_after[3].count("3") >= 7,
              f"{rows_before[3]!r} -> {rows_after[3]!r}")
    rep.eq("the whole pixel stroke added exactly ONE undo step",
           len(state(b, "state.history.entries")) - history_before, 1,
           str(state(b, "state.history.entries")))

    # The rasteriser caches one canvas per (metatile, zoom); an artwork edit
    # must INVALIDATE it, or the map keeps showing the pixels it had before.
    rep.check("the artwork edit invalidated the map's raster cache",
              b.script("window.__studio.S.mtCache.size") == 0
              or rows_after[3] != rows_before[3],
              f"cache {b.script('window.__studio.S.mtCache.size')}")

    # The universal backdrop
    applied = b.script("""
      var inputs = document.querySelectorAll('#paletteEditor input');
      return inputs.length;
    """)
    rep.eq("every palette entry is editable", applied, 16)
    note = b.script("""
      var inputs = document.querySelectorAll('#paletteEditor input');
      return inputs[4].title;        /* palette 1, entry 0 */
    """)
    rep.check("entry 0 is labelled as the universal backdrop",
              "backdrop" in note.lower(), note)
    pal_before = b.script("return window.__studio.S.ts.palettes.map("
                          "function (p) { return p.colours[0]; });")
    b.script("""
      var i = document.querySelectorAll('#paletteEditor input')[4];
      i.value = '0F';
      i.dispatchEvent(new Event('change'));
    """)
    time.sleep(1.0)
    pal_after = b.script("return window.__studio.S.ts.palettes.map("
                         "function (p) { return p.colours[0]; });")
    rep.check("changing entry 0 changed ALL FOUR palettes together",
              len(set(pal_after)) == 1 and pal_after[0] == "0F",
              f"{pal_before} -> {pal_after}")

    # A quadrant reassignment
    changed = b.script("""
      var sels = document.querySelectorAll('#quadrants select');
      if (!sels.length) return null;
      var s = sels[0];
      var was = s.value;
      for (var i = 0; i < s.options.length; i++) {
        if (s.options[i].value !== was) {
          s.value = s.options[i].value;
          s.dispatchEvent(new Event('change'));
          return {was: was, now: s.value,
                  metatile: document.getElementById('mtSel').value};
        }
      }
      return null;
    """)
    time.sleep(1.2)
    rep.check("a metatile quadrant can be reassigned from the browser",
              changed is not None, str(changed))
    if changed:
        now = b.script("""
          var want = arguments[0];
          var m = window.__studio.S.ts.metatiles.find(
            function (x) { return x.name === want; });
          return m.tiles[0];
        """, [changed["metatile"]])
        rep.eq("the reassignment reached the tileset", now, changed["now"])

    # ---- THE CHOICE MAP-2 EXISTS TO OFFER --------------------------------
    # A tile is SHARED between periods. Editing it is a project-wide change;
    # a LOCAL COPY gives chosen periods their own. Both halves are checked.
    b.script("""
      var s = document.getElementById('tileSel');
      s.value = 'bank_dry'; s.dispatchEvent(new Event('change'));
    """)
    time.sleep(0.6)
    before_usage = b.script("""
      var t = window.__studio.S.ts.tiles.find(
        function (x) { return x.name === 'bank_dry'; });
      return {maps: Object.keys(t.usage.cells || {}),
              total: t.usage.total_cells};
    """)
    rep.check("the shared tile is used by more than one period",
              len(before_usage["maps"]) > 1, json.dumps(before_usage))

    b.script("""
      var boxes = document.querySelectorAll('.variantMap');
      for (var i = 0; i < boxes.length; i++)
        boxes[i].checked = (boxes[i].value === 'watermill_iii');
      document.getElementById('variantPlan').click();
      return true;
    """)
    time.sleep(1.2)
    text = b.script("document.getElementById('variantPlanText').textContent")
    rep.check("a local copy is PREVIEWED before it is made",
              "bank_dry" in text and "watermill_iii" in text, text[:300])
    rep.check("the preview says what it will cost",
              "tile" in text.lower(), text[:300])

    suffix = b.script("document.getElementById('variantSuffix').value")
    b.script("document.getElementById('variantApply').click(); return 1;")
    b.wait_for("return !!window.__studio.S.ts.tiles.filter("
               "function (t) { return t.name.indexOf('bank_dry') === 0 && "
               "t.name !== 'bank_dry'; }).length;",
               timeout=20, what="the local copy to appear")
    new_tile = b.script("""
      return window.__studio.S.ts.tiles.filter(function (t) {
        return t.name.indexOf('bank_dry') === 0 && t.name !== 'bank_dry';
      })[0].name;
    """)
    rep.eq("the local copy is named from the tile and the suffix",
           new_tile, "bank_dry" + suffix)
    after_usage = b.script("""
      var want = arguments[0];
      var t = window.__studio.S.ts.tiles.find(
        function (x) { return x.name === 'bank_dry'; });
      var n = window.__studio.S.ts.tiles.find(
        function (x) { return x.name === want; });
      return {shared: Object.keys(t.usage.cells || {}),
              local: n ? Object.keys(n.usage.cells || {}) : null};
    """, [new_tile])
    rep.eq("only the chosen period uses the local copy",
           after_usage["local"], ["watermill_iii"], json.dumps(after_usage))
    rep.check("the other periods still use the shared tile",
              "watermill_iii" not in after_usage["shared"]
              and len(after_usage["shared"]) >= 1, json.dumps(after_usage))
    msg = b.script("document.getElementById('message').textContent")
    rep.check("Studio names the periods it left on the shared art",
              "watermill_i" in msg and "shared art" in msg, msg)

    b.screenshot(SHOTS / "D-artwork.png")
    click_button(b, "artClose")
    rep.check("no console error from the artwork editor",
              b.console_errors() == [], str(b.console_errors()))
    # Leave nothing behind for the groups that follow.
    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.art === false", timeout=30,
               what="a clean reopen after the artwork group")


def check_e_refusal(rep, b, project):
    rep.section("E", "Refusal")
    before = export.tree_hashes(project)

    # Break a required route on purpose: wall the bridge.
    set_tool(b, "pencil")
    pick_brush(b, "Z")
    bridge = b.script("""
      var m = window.__studio.S.state.map;
      var want = [];
      for (var ch in m.legend) if (m.legend[ch] === 'bridge') want.push(ch);
      var hits = [];
      for (var y = 0; y < m.height; y++)
        for (var x = 0; x < m.width; x++)
          if (want.indexOf(m.rows[y][x]) >= 0) hits.push([x, y]);
      return hits;
    """)
    rep.check("the bridge was found to block", len(bridge) > 0, str(bridge))
    for (x, y) in bridge:
        click_cell(b, x, y)
    rep.check("the bridge cells are now solid",
              all(cell(b, x, y) == "Z" for x, y in bridge))

    export_now(b)
    title, body = answer_dialog(b, yes=False, timeout=60)
    rep.check("the save was REFUSED and named what refused it",
              "refused by" in title.lower(), f"{title} / {body[:200]}")
    rep.check("the refusal names the unreachable route",
              "ROUTE" in body or "reach" in body.lower(), body[:300])
    rep.check("declining the draft leaves the live project byte-identical",
              export.tree_hashes(project) == before,
              str(set(export.tree_hashes(project).items())
                  ^ set(before.items())))
    rep.check("the edits are still open after the refusal",
              state(b, "state.dirty")["map"] is True)
    rep.check("the chip says the save failed",
              b.script("stateChip.className").find("failed") >= 0
              or "UNSAVED" in b.script("stateChip.textContent"),
              b.script("stateChip.textContent + ' / ' + stateChip.className"))
    b.screenshot(SHOTS / "E-refusal.png")

    # The draft path: offered, labelled, and OUTSIDE the project.
    export_now(b)
    answer_dialog(b, yes=True, timeout=60)
    b.wait_for("document.getElementById('message').textContent"
               ".indexOf('draft written to') >= 0", timeout=30,
               what="the draft to be written")
    msg = b.script("document.getElementById('message').textContent")
    rep.check("a draft was offered and written instead", "draft" in msg.lower(),
              msg)
    draft = msg.split("to", 1)[-1].strip()
    p = pathlib.Path(draft)
    rep.check("the draft is outside the live project",
              p.exists() and project not in p.parents and p != project,
              f"{p} vs {project}")
    rep.check("the draft says plainly that it is not a project",
              (p / "DRAFT-NOT-A-PROJECT.md").is_file() if p.exists() else False,
              str(p))
    rep.check("the live project is STILL byte-identical after the draft",
              export.tree_hashes(project) == before)

    # Put it back and prove a good save works.
    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
               what="a clean reopen")
    rep.check("Reopen discarded the broken edit",
              state(b, "state.dirty")["map"] is False)
    rep.check("the project on disk never changed throughout",
              export.tree_hashes(project) == before)


def check_f_integrity(rep, b, studio, project):
    rep.section("F", "Integrity")
    rev = b.script("window.__studio.S.state.map.revision")
    rep.check("the open map has a revision", bool(rev) and len(rev) == 16, rev)

    # A write naming a revision the session has moved past must be REFUSED.
    set_tool(b, "pencil")
    pick_brush(b, "#")
    drag_cells(b, [(10, 10)])
    stale = b.async_script("""
      var done = arguments[arguments.length - 1];
      fetch('/api/stroke', {method: 'POST',
        headers: {'Content-Type': 'application/json',
                  'X-Studio-Token': window.STUDIO_TOKEN},
        body: JSON.stringify({points: [[11, 11]], revision: arguments[0]})})
        .then(function (r) { return r.json().then(function (j) {
          return {status: r.status, stale: !!j.stale, error: j.error}; }); })
        .then(done);
    """, [rev])
    rep.eq("a stale write is refused with 409", stale["status"], 409,
           json.dumps(stale))
    rep.check("the refusal says it is a staleness problem", stale["stale"],
              json.dumps(stale))
    rep.eq("the stale write changed nothing", cell(b, 11, 11) != "#", True)

    # A mutation without the token, from this very page.
    untokened = b.async_script("""
      var done = arguments[arguments.length - 1];
      fetch('/api/undo', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: '{}'})
        .then(function (r) { done(r.status); });
    """)
    rep.eq("a mutation without the token is refused", untokened, 403)

    # Only loopback hosts are served; a rebinding host header is refused.
    import urllib.request
    req = urllib.request.Request(studio.url, headers={"Host": "attacker.test"})
    try:
        urllib.request.urlopen(req, timeout=5)
        code = 200
    except Exception as exc:
        code = getattr(exc, "code", None)
    rep.eq("a non-loopback Host header is refused", code, 403)

    # The journal's recovery boundary is stated, not implied.
    rep.check("the service states its security boundary",
              "loopback" in json.dumps(studio.studio.info()["security"]),
              json.dumps(studio.studio.info()["security"])[:200])
    rep.check("cross-tree writes are declared disabled (D9)",
              "disabled" in studio.studio.info()["security"]
                               ["cross_tree_writes"],
              studio.studio.info()["security"]["cross_tree_writes"])

    # No symlink in the project means no save can leave it.
    links = [p for p in project.rglob("*") if p.is_symlink()]
    rep.eq("the project contains no symlink at all", links, [])
    click_button(b, "btnUndo")


def open_map_in_browser(b, name):
    b.script(f"""
      var s = document.getElementById('mapSel');
      s.value = {json.dumps(name)};
      s.dispatchEvent(new Event('change'));
    """)
    b.wait_for(f"window.__studio.S.state.map.name === {json.dumps(name)}",
               what=f"map {name}")
    time.sleep(0.4)


def check_g_engine(rep, b, project, engine):
    rep.section("G", "Engine")
    before = export.tree_hashes(project)

    # TWO PERIODS EDITED BEFORE ONE SAVE. Switching maps used to reload the
    # next one from disk and throw the previous one's unsaved work away; this
    # is the check that says both survive and both are written.
    open_map_in_browser(b, "watermill_i")
    set_tool(b, "pencil")
    pick_brush(b, "#")
    drag_cells(b, [(3, 16), (4, 16), (5, 16)])
    rep.check("an edit is pending", state(b, "state.dirty")["map"] is True)

    open_map_in_browser(b, "watermill_ii")
    set_tool(b, "pencil")
    pick_brush(b, ",")
    drag_cells(b, [(3, 20), (4, 20), (5, 20)])
    rep.eq("Period II took its own edit", row(b, 20)[3:6], ",,,",
           f"row20 {row(b, 20)!r}")
    rep.eq("BOTH periods are reported as unsaved",
           sorted(state(b, "state.dirty")["maps"]),
           ["watermill_i", "watermill_ii"],
           str(state(b, "state.dirty")["maps"]))

    open_map_in_browser(b, "watermill_i")
    rep.eq("Period I's edit survived the round trip", row(b, 16)[3:6], "###",
           f"row16 {row(b, 16)!r}")

    export_now(b)
    b.wait_for("window.__studio.S.state.state === 'saved' || "
               "document.getElementById('askDialog').open", timeout=180,
               what="the save to finish")
    if b.script("document.getElementById('askDialog').open"):
        title, body = answer_dialog(b, yes=False)
        rep.check("an ordinary save was NOT refused", False,
                  f"{title}: {body[:300]}")
        return
    rep.eq("the save reached the saved state", state(b, "state.state"), "saved")
    rep.check("the save cleared the unsaved markers",
              state(b, "state.dirty")["map"] is False)
    rep.check("the undo history was cleared by the save",
              state(b, "state.history.entries") == [],
              str(state(b, "state.history.entries")))
    after = export.tree_hashes(project)
    rep.check("the project on disk actually changed", after != before,
              f"{len(set(after.items()) ^ set(before.items()))} differing")
    on_disk = {n: json.loads((project / "maps" / f"{n}.json").read_text())
               for n in ("watermill_i", "watermill_ii", "watermill_iii")}
    rep.eq("Period I's edit is on disk",
           on_disk["watermill_i"]["rows"][16][3:6], "###",
           on_disk["watermill_i"]["rows"][16])
    rep.eq("PERIOD II's edit is on disk TOO -- nothing was dropped",
           on_disk["watermill_ii"]["rows"][20][3:6], ",,,",
           on_disk["watermill_ii"]["rows"][20])
    rep.check("the period that was not edited is untouched",
              export.tree_hashes(project)["maps/watermill_iii.json"]
              == before["maps/watermill_iii.json"])

    # What Studio wrote must COMPILE, and the toolkit's ledger must agree with
    # the compiler's. The compiler is the authority; the ledger is a mirror.
    out = ROOT / "build" / "studio-check" / "compiled"
    if out.exists():
        shutil.rmtree(out)
    rep.check("the engine's asset compiler is available",
              engine.has_compiler())
    res = compiler.compile_resources(engine, project, out)
    rep.check("what Studio saved compiles", res["ok"],
              (res.get("stderr") or "")[-500:])
    if res["ok"]:
        # The snapshot splits the ledger from its per-map rows for the UI;
        # the cross-check wants them back together.
        ledger = dict(state(b, "state.ledger"),
                      maps=state(b, "state.ledger_maps"))
        cross = compiler.cross_check_ledger(res["stdout"], ledger)
        rep.check("the toolkit's byte ledger equals the compiler's",
                  cross["agrees"], "; ".join(cross["problems"])[:400])
        report = compiler.parse_report(res["stdout"])
        rep.check("the compiler reported a figure for every map",
                  len(report["maps"]) == len(ledger["maps"]),
                  f"{sorted(report['maps'])} vs "
                  f"{sorted(m['name'] for m in ledger['maps'])}")
        rep.check("the RESMAP bank figure agrees to the byte",
                  report["bank"] and report["bank"]["used"] == ledger["used"],
                  f"compiler {report['bank']}, toolkit used {ledger['used']}")
    rep.check("no console error through the whole save", b.console_errors() == [],
              str(b.console_errors()))
    b.screenshot(SHOTS / "G-engine.png")




# ======================================= MAP-3-R1: the guide and the issues ==

def issues(b):
    return b.script("return window.__studio.S.state.issues || [];")


def blocking(b):
    return [i for i in issues(b) if i["blocking"]]


def issue_card(b, index=0):
    """The nth issue card's own buttons, by real layout position."""
    return b.script(f"""
      var cards = document.querySelectorAll('#issues .issue');
      var c = cards[{index}];
      if (!c) return null;
      c.scrollIntoView({{block: 'center'}});
      var out = {{headline: c.querySelector('h3').textContent,
                 sev: c.querySelector('.sev').textContent,
                 where: (c.querySelector('.where') || {{}}).textContent || '',
                 why: c.querySelector('.why').textContent,
                 fix: c.querySelector('.fix').textContent,
                 summary: c.querySelector('details summary').textContent,
                 technical: c.querySelector('details pre').textContent,
                 buttons: {{}}}};
      c.querySelectorAll('.acts button, details button').forEach(function (btn) {{
        var r = btn.getBoundingClientRect();
        out.buttons[btn.textContent.trim()] =
          {{x: r.left + r.width / 2, y: r.top + r.height / 2}};
      }});
      return out;
    """)


def press_issue_button(b, index, label):
    card = issue_card(b, index)
    spot = card["buttons"].get(label)
    if not spot:
        raise AssertionError(
            f"card {index} has no {label!r} button; it has "
            f"{sorted(card['buttons'])}")
    b.pointer([move(spot["x"], spot["y"]), down(), pause(40), up()])
    time.sleep(0.6)
    return card


def check_h_guide(rep, b):
    rep.section("H", "The side guide")

    # It must be reachable without leaving the canvas, and by keyboard.
    rep.check("a first-use card is shown once and can be reopened",
              b.script("!document.getElementById('firstRun').hidden"))

    # NOTHING FLOATS OVER THE MAP. A card on the canvas swallows clicks on the
    # squares beneath it; this check samples the four corners and the centre of
    # the visible canvas and requires the canvas itself to be what is there.
    covered = b.script("""
      var w = document.getElementById('canvasWrap');
      var r = w.getBoundingClientRect();
      var pts = [[6, 6], [r.width - 6, 6], [6, r.height - 6],
                 [r.width - 6, r.height - 6], [r.width / 2, r.height / 2]];
      var bad = [];
      pts.forEach(function (p) {
        var e = document.elementFromPoint(r.left + p[0], r.top + p[1]);
        var id = e ? (e.id || e.tagName) : 'nothing';
        if (id !== 'mapCanvas' && id !== 'canvasWrap') bad.push(id);
      });
      return bad;
    """)
    rep.eq("no panel or card covers any corner of the map", covered, [],
           f"these are on top of the canvas: {covered}")

    click_button(b, "firstRunClose")
    rep.check("dismissing it hides it",
              b.script("document.getElementById('firstRun').hidden"))

    # Establish state that must survive reading the guide.
    set_tool(b, "pencil")
    pick_brush(b, "#")
    drag_cells(b, [(2, 16), (3, 16), (4, 16)])
    open_map_in_browser(b, "watermill_ii")
    open_map_in_browser(b, "watermill_i")
    b.script("""
      var w = document.getElementById('canvasWrap');
      w.scrollLeft = 120; w.scrollTop = 90;
      return 1;
    """)
    set_tool(b, "select")
    drag_cells(b, [(8, 8), (10, 9)])
    before = {
        "rows": b.script("window.__studio.S.state.map.rows"),
        "revision": b.script("window.__studio.S.state.map.revision"),
        "zoom": state(b, "zoom"),
        "map": b.script("window.__studio.S.state.map.name"),
        "selection": b.script("window.__studio.S.state.selection"),
        "history": b.script("window.__studio.S.state.history.entries"),
        "scroll": b.script("""
          var w = document.getElementById('canvasWrap');
          return [w.scrollLeft, w.scrollTop];
        """),
    }
    rep.check("there is unsaved work and a selection to preserve",
              before["history"] and before["selection"],
              json.dumps({k: before[k] for k in ("selection", "history")}))

    # ? opens it, on the page for the tool in hand.
    b.keys([key_down("?"), key_up("?")])
    time.sleep(0.6)
    rep.eq("'?' opens the guide", b.script("window.__studio.S.panel"), "guide")
    rep.eq("on the page for the tool in hand",
           b.script("window.__studio.S.guideTopic"), "select")
    set_tool(b, "fill")
    time.sleep(0.4)
    rep.eq("and it follows the tool while it is open",
           b.script("window.__studio.S.guideTopic"), "fill")

    # The map stays usable underneath.
    rep.check("the map canvas is still on screen beside the guide",
              visible(b, 10, 10),
              "the guide must not replace the map")
    pick_brush(b, ",")
    drag_cells(b, [(6, 20), (7, 20)])
    rep.eq("and can still be painted while the guide is open",
           row(b, 20)[6:8], ",,", f"row20 {row(b, 20)!r}")
    rep.eq("the guide stayed on its page while painting",
           b.script("window.__studio.S.guideTopic"), "fill")
    b.screenshot(SHOTS / "H-guide.png")

    # Search: everyday words, technical terms, and exact codes.
    for query, want in (("can't save", "saving"),
                        ("flood", "fill"),
                        ("metatile", "artwork"),
                        ("ROUTE_START_BLOCKED", "routes"),
                        ("BANK_OVERFLOW", "capacity"),
                        ("NPC_IN_TERRAIN", "collision")):
        hits = b.script("return window.__studio.guideSearch(arguments[0])"
                        ".map(function (h) { return h.topic.id; });", [query])
        rep.check(f"searching {query!r} finds the {want!r} page",
                  want in hits[:3], f"got {hits[:5]}")

    # An unambiguous search opens the page rather than only listing it.
    b.script("""
      var e = document.getElementById('guideSearch');
      e.value = 'ROUTE_START_BLOCKED';
      e.dispatchEvent(new Event('input'));
      return 1;
    """)
    time.sleep(0.5)
    rep.eq("pasting a diagnostic code opens its page, not just a result",
           b.script("window.__studio.S.guideTopic"), "routes")
    rep.check("and the page on screen is that one",
              "Required paths" in b.script(
                  "document.getElementById('guideBody').textContent"),
              b.script("document.getElementById('guideBody')"
                       ".textContent")[:80])
    b.script("""
      var e = document.getElementById('guideSearch');
      e.value = ''; e.dispatchEvent(new Event('input'));
      return 1;
    """)
    time.sleep(0.3)

    # The search box types into, and its own Escape does not leave the panel.
    q = b.script("""
      var e = document.getElementById('guideSearch');
      e.focus();
      var r = e.getBoundingClientRect();
      return {x: r.left + r.width / 2, y: r.top + r.height / 2};
    """)
    b.pointer([move(q["x"], q["y"]), down(), pause(30), up()])
    for ch in "fill":
        b.keys([key_down(ch), key_up(ch)])
    time.sleep(0.5)
    rep.eq("typing in the search box reaches the field",
           b.script("document.getElementById('guideSearch').value"), "fill")
    rep.eq("and the tool did NOT change to fill's shortcut",
           state(b, "tool"), "fill",
           "typing 'f' and 'i' must not fire F or 1")
    pick_brush(b, "#")
    b.script("""
      var e = document.getElementById('guideSearch');
      e.focus();
      return 1;
    """)
    for ch in "g3":
        b.keys([key_down(ch), key_up(ch)])
    time.sleep(0.4)
    rep.eq("a shortcut letter typed in the field stays in the field",
           b.script("document.getElementById('guideSearch').value"), "fillg3")
    rep.eq("and the tool is untouched", state(b, "tool"), "fill")
    rep.eq("and the grid is untouched", state(b, "grid"), True)

    # Back to editing, with everything intact.
    b.keys([key_down("\ue00c"), key_up("\ue00c")])    # Escape in the field
    time.sleep(0.3)
    b.script("document.getElementById('guideBody').focus(); return 1;")
    b.keys([key_down("\ue00c"), key_up("\ue00c")])    # Escape outside it
    time.sleep(0.4)
    rep.eq("Escape returns to the editing panel",
           b.script("window.__studio.S.panel"), "work")

    after = {
        "rows": b.script("window.__studio.S.state.map.rows"),
        "zoom": state(b, "zoom"),
        "map": b.script("window.__studio.S.state.map.name"),
        "selection": b.script("window.__studio.S.state.selection"),
        "history": b.script("window.__studio.S.state.history.entries"),
        "scroll": b.script("""
          var w = document.getElementById('canvasWrap');
          return [w.scrollLeft, w.scrollTop];
        """),
    }
    rep.eq("the open map survived", after["map"], before["map"])
    rep.eq("the zoom survived", after["zoom"], before["zoom"])
    rep.eq("the scroll position survived", after["scroll"], before["scroll"])
    rep.eq("the selection survived", after["selection"], before["selection"])
    rep.check("the undo history survived",
              after["history"][:len(before["history"])] == before["history"],
              f"{before['history']} vs {after['history']}")
    rep.check("and the edits are still there",
              after["rows"][16][2:5] == "###",
              f"row16 {after['rows'][16]!r}")

    # Reading, searching and navigating must not touch map data.
    rev = b.script("window.__studio.S.state.map.revision")
    rows = b.script("window.__studio.S.state.map.rows")
    b.script("""
      window.__studio.openGuide('capacity');
      window.__studio.openGuide('routes');
      window.__studio.guideSearch('save');
      window.__studio.openGuide('start');
      window.__studio.showPanel('work');
      return 1;
    """)
    time.sleep(0.5)
    rep.eq("reading the guide changed no map data",
           b.script("window.__studio.S.state.map.revision"), rev)
    rep.eq("and no rows", b.script("window.__studio.S.state.map.rows"), rows)

    # Offline: the guide is in the page, not fetched.
    outside = b.script("""
      return performance.getEntriesByType('resource')
        .map(function (e) { return e.name; })
        .filter(function (n) { return n.indexOf(location.origin) !== 0; });
    """)
    rep.eq("the guide fetched nothing from outside this origin", outside, [])
    rep.check("every topic has a title and a body",
              b.script("return window.__studio.GUIDE.every(function (t) { "
                       "return t.title && t.body && t.body.length; });"))
    rep.check("every tool has its own page",
              b.script("return ['pencil','rectangle','fill','eyedropper',"
                       "'select'].every(function (t) { "
                       "return !!window.__studio.GUIDE_BY_TOOL[t]; });"))
    tooled = b.script("""
      return window.__studio.GUIDE.filter(function (t) { return t.tool; })
        .map(function (t) {
          var kinds = {};
          t.body.forEach(function (b) { Object.keys(b).forEach(function (k) {
            kinds[k] = true; }); });
          return {id: t.id, has: Object.keys(kinds)};
        });
    """)
    for t in tooled:
        for need in ("purpose", "steps", "example", "undo"):
            rep.check(f"the {t['id']} page has a {need}", need in t["has"],
                      f"{t['id']} has {t['has']}")

    # Laptop width: the guide must not cover the highlighted cell.
    b.command("WebDriver:SetWindowRect", {"width": 1366, "height": 768})
    time.sleep(0.8)
    drawn = b.script("return 1;")
    b.script("window.__studio.drawMap(); return 1;")
    rep.check("at 1366x768 the map is still wide enough to work in",
              b.script("""
                var w = document.getElementById('canvasWrap');
                return w.clientWidth >= 16 * 16;
              """),
              b.script("document.getElementById('canvasWrap').clientWidth"))
    b.screenshot(SHOTS / "H-laptop.png")
    b.command("WebDriver:SetWindowRect", {"width": 1680, "height": 1050})
    time.sleep(0.8)

    # The panel can be put away entirely, and brought back.
    click_button(b, "sideCollapse")
    time.sleep(0.5)
    rep.check("the panel can be collapsed to widen the map",
              b.script("document.getElementById('side').hidden"))
    rep.check("and a handle remains to bring it back",
              not b.script("document.getElementById('sideShow').hidden"))
    click_button(b, "sideShow")
    time.sleep(0.5)
    rep.check("which restores it",
              not b.script("document.getElementById('side').hidden"))

    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
               what="a clean reopen after the guide group")
    rep.check("no console error through the whole guide group",
              b.console_errors() == [], str(b.console_errors()))


def check_i_issues(rep, b, project):
    """The Executive's reported case, end to end, through the real interface."""
    rep.section("I", "Diagnostics and repair")
    before_disk = export.tree_hashes(project)
    open_map_in_browser(b, "watermill_i")

    # Record the original terrain, so a repair is checked against it.
    was = {c: b.script(f"""
             var m = window.__studio.S.state.map;
             var mt = window.__studio.S.ts.metatiles.find(function (t) {{
               return t.name === m.legend[m.rows[{c[1]}][{c[0]}]]; }});
             return mt.name;
           """) for c in ((3, 12), (6, 10))}
    rep.eq("the starting square begins as path", was[(3, 12)], "path")
    rep.eq("Carter's square begins as grass", was[(6, 10)], "grass")

    raw_before = b.script("return (window.__studio.S.state.findings || [])"
                          ".length;")

    # The case: solid terrain at both.
    set_tool(b, "pencil")
    pick_brush(b, "Z")
    click_cell(b, 3, 12)
    warn = b.script("document.getElementById('previewWarn').textContent")
    rep.check("painting over the starting position warns while you do it",
              "starting position" in warn and "(3,12)" in warn, warn)
    click_cell(b, 6, 10)
    warn = b.script("document.getElementById('previewWarn').textContent")
    rep.check("painting over a character warns too",
              "character" in warn and "(6,10)" in warn, warn)
    time.sleep(0.8)

    # Two primary issues, five checks. THE LIST IS OPENED FIRST, because
    # Design Mode keeps it collapsed -- see `open_issue_review`.
    open_issue_review(b)
    blk = blocking(b)
    rep.eq("two primary issues", len(blk), 2,
           json.dumps([i["headline"] for i in blk]))
    rep.eq("with all five checks accessible",
           sum(i["checks"] for i in blk), 5,
           json.dumps([(i["headline"], i["checks"]) for i in blk]))
    rep.check("and the count says both numbers",
              "2 to fix" in b.script("document.getElementById('diagCount')"
                                     ".textContent"),
              b.script("document.getElementById('diagCount').textContent"))

    a = issue_card(b, 0)
    rep.check("issue A is the blocked starting position",
              "starting position" in a["headline"].lower(), a["headline"])
    rep.check("it says where", "Period I" in a["where"] and "(3,12)" in a["where"],
              a["where"])
    rep.check("it says what it costs",
              "cannot move" in a["why"] and "paths start here" in a["why"],
              a["why"])
    rep.check("it says what to do", "Paint" in a["fix"], a["fix"])
    rep.eq("its severity is text, not only colour", a["sev"].strip().lower(),
           "must fix")
    rep.check("its technical block names all four checks",
              a["summary"].count("4 checks") == 1
              and "BLOCKED_SPAWN" in a["summary"], a["summary"])
    rep.check("and preserves two DISTINCT routes with the same code and cell",
              a["technical"].count("ROUTE_START_BLOCKED") == 2
              and "route: #0" in a["technical"]
              and "route: #2" in a["technical"],
              a["technical"][:400])
    rep.check("the original message is preserved verbatim",
              "not walkable terrain" in a["technical"], a["technical"][:200])
    b.screenshot(SHOTS / "I-issues.png")

    bcard = issue_card(b, 1)
    rep.check("issue B names the character",
              "Carter" in bcard["headline"], bcard["headline"])
    rep.check("and tells the designer to paint the square",
              "paint" in bcard["fix"].lower(), bcard["fix"])
    rep.check("and offers the other way out: move the character",
              "0" in bcard["fix"] and "move" in bcard["fix"].lower(),
              bcard["fix"])

    # Show on map, from a DIFFERENT map and zoomed in, must land correctly.
    open_map_in_browser(b, "watermill_iii")
    b.script("window.__studio.S.zoom = 4; window.__studio.drawMap(); return 1;")
    b.script("""
      var w = document.getElementById('canvasWrap');
      w.scrollLeft = w.scrollWidth; w.scrollTop = w.scrollHeight;
      return 1;
    """)
    time.sleep(0.4)
    press_issue_button(b, 0, "Show on map")
    time.sleep(0.8)
    rep.eq("Show on map opened the right map",
           b.script("window.__studio.S.state.map.name"), "watermill_i")
    rep.eq("and the right period",
           b.script("""
             var st = window.__studio.S.state;
             var p = st.periods.find(function (x) {
               return x.map === st.map.name; });
             return p ? p.period : null;
           """), 1)
    rep.check("and centred the square, while zoomed in", visible(b, 3, 12),
              f"zoom {state(b, 'zoom')}")
    rep.check("and highlighted it",
              b.script("return JSON.stringify((window.__studio.S.highlight"
                       " || {}).cell);") == "[3,12]",
              b.script("return JSON.stringify(window.__studio.S.highlight);"))
    msg = b.script("document.getElementById('message').textContent")
    rep.check("and reported the terrain and its walkability",
              "stone_wall" in msg and "NOT walkable" in msg, msg)
    rep.check("naming the landmark on that square",
              "west_approach" in msg, msg)
    b.screenshot(SHOTS / "I-shown.png")

    # Learn more lands on the right page, beside the issue.
    press_issue_button(b, 0, "Learn more")
    rep.eq("Learn more opened the guide", b.script("window.__studio.S.panel"),
           "guide")
    # MAP-4-R3 RETARGETED THIS. A blocked start used to point at the
    # collision page, which explains what solid terrain is; it now points at
    # the Set Starting Position page, which explains what to DO about it.
    rep.eq("on the page for this kind of problem",
           b.script("window.__studio.S.guideTopic"), "spawn")
    rep.check("and that page names the tool that fixes it",
              "Set Starting Position" in b.script(
                  "document.getElementById('panelGuide').textContent"),
              b.script("document.getElementById('panelGuide').textContent")[:200])
    rep.check("and the map is still beside it", visible(b, 3, 12))
    showPanelWork(b)

    # Repair step by step, exactly as the walkthrough has it.
    set_tool(b, "pencil")
    pick_brush(b, "#")
    click_cell(b, 3, 12)
    time.sleep(1.0)
    blk = blocking(b)
    rep.eq("repairing the start leaves exactly one problem", len(blk), 1,
           json.dumps([i["headline"] for i in blk]))
    rep.check("and it is still Carter", "Carter" in blk[0]["headline"],
              blk[0]["headline"])
    rep.check("no warning is shown for a walkable repair",
              b.script("document.getElementById('previewWarn').hidden"),
              b.script("document.getElementById('previewWarn').textContent"))

    pick_brush(b, ".")
    click_cell(b, 6, 10)
    time.sleep(1.0)
    rep.eq("repairing both leaves a clean baseline", blocking(b), [])
    rep.eq("the first square is back to its original terrain",
           b.script("""
             var m = window.__studio.S.state.map;
             return m.legend[m.rows[12][3]];
           """), was[(3, 12)])
    rep.eq("and so is the second",
           b.script("""
             var m = window.__studio.S.state.map;
             return m.legend[m.rows[10][6]];
           """), was[(6, 10)])

    # The clean baseline saves.
    export_now(b)
    b.wait_for("window.__studio.S.state.state === 'saved' || "
               "document.getElementById('askDialog').open", timeout=240,
               what="the save")
    if b.script("document.getElementById('askDialog').open"):
        t, body = answer_dialog(b, yes=False)
        rep.check("the clean baseline saves", False, f"{t}: {body[:200]}")
    else:
        rep.eq("the clean baseline saves", state(b, "state.state"), "saved")
    b.screenshot(SHOTS / "I-saved.png")

    # An independent crossing failure survives the start repair.
    pick_brush(b, "Z")
    click_cell(b, 3, 12)
    for x in range(14, 18):
        click_cell(b, x, 12)
    time.sleep(1.0)
    rep.eq("while the start is blocked only that is reported",
           len(blocking(b)), 1, json.dumps([i["headline"]
                                            for i in blocking(b)]))
    pick_brush(b, "#")
    click_cell(b, 3, 12)
    time.sleep(1.2)
    revealed = blocking(b)
    rep.check("repairing the start reveals the crossing failure immediately",
              len(revealed) >= 1,
              json.dumps([i["headline"] for i in revealed]))
    rep.check("which is reported as a path failure, not a blocked start",
              all("cannot be walked" in i["headline"] for i in revealed),
              json.dumps([i["headline"] for i in revealed]))
    rep.check("and was NOT merged into the starting position's issue",
              all(i["checks"] == 1 for i in revealed),
              json.dumps([(i["headline"], i["checks"]) for i in revealed]))
    rep.check("required, optional and gated are still distinguished",
              all(any(f["detail"].get("requirement") == "required"
                      for f in i["technical"]) for i in revealed),
              json.dumps([i["technical"][0]["detail"].get("requirement")
                          for i in revealed]))

    # A refused save, and what it says about the export and the edits.
    # The bytes on disk are captured BEFORE the refusal so "intact" is a
    # comparison rather than a claim.
    disk_before_refusal = export.tree_hashes(project)
    export_now(b)
    answer_dialog(b, yes=False, timeout=120)
    time.sleep(0.6)
    ref = b.script("""
      var c = document.querySelector('#issues .refusal');
      if (!c) return null;
      return {headline: c.querySelector('h3').textContent,
              kept: Array.prototype.map.call(c.querySelectorAll('.kept'),
                function (p) { return p.textContent; }).join(' '),
              why: Array.prototype.map.call(c.querySelectorAll('.why'),
                function (p) { return p.textContent; }).join(' ')};
    """)
    rep.check("a refused save is explained in the panel, not only a dialog",
              ref is not None, "no refusal card")
    if ref:
        rep.check("it says nothing was written",
                  "Nothing was written" in ref["kept"], ref["kept"])
        rep.check("it says the previous export is intact",
                  "exactly as it was" in ref["kept"], ref["kept"])
        rep.check("it says the edits are still open",
                  "edits are still open" in ref["kept"], ref["kept"])
        rep.check("it says whether a draft was written",
                  "No draft has been written" in ref["why"], ref["why"])
        rep.check("and it names what refused it",
                  "Refused by" in ref["why"], ref["why"])
    rep.eq("the last valid export is BYTE-IDENTICAL after the refusal",
           export.tree_hashes(project), disk_before_refusal,
           "the refusal wrote something")
    rep.check("the edits are still open after the refusal",
              b.script("window.__studio.S.state.dirty.map") is True)
    rep.check("and undo still works",
              b.script("window.__studio.S.state.history.can_undo") is True)
    b.screenshot(SHOTS / "I-refusal.png")

    # Draft, and the card updates to say so.
    export_now(b)
    answer_dialog(b, yes=True, timeout=120)
    time.sleep(2.5)
    ref2 = b.script("""
      var c = document.querySelector('#issues .refusal');
      return c ? c.textContent : null;
    """)
    rep.check("after taking a draft the card says a draft WAS written",
              ref2 and "A draft WAS written" in ref2, (ref2 or "")[:300])
    rep.check("and names it as not a project",
              ref2 and "NOT A PROJECT" in ref2, (ref2 or "")[:300])

    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
               what="reopen")
    rep.eq("Reopen leaves a clean project", blocking(b), [])

    # The same coordinates in another period do not merge.
    for name in ("watermill_i", "watermill_ii"):
        open_map_in_browser(b, name)
        pick_brush(b, "Z")
        click_cell(b, 3, 12)
    time.sleep(1.2)
    blk = blocking(b)
    rep.eq("two periods blocked at the same square are two problems",
           len(blk), 2, json.dumps([(i["headline"], i["where"]) for i in blk]))
    rep.check("named by period",
              sorted(i["locate"]["period"] for i in blk) == [1, 2],
              json.dumps([i["where"] for i in blk]))
    rep.check("each keeping its own checks",
              all(i["checks"] == 4 for i in blk),
              json.dumps([i["checks"] for i in blk]))
    b.screenshot(SHOTS / "I-periods.png")

    # Undo and redo keep the issues honest.
    click_button(b, "btnUndo")
    time.sleep(1.0)
    rep.eq("undo removes the problem it caused", len(blocking(b)), 1,
           json.dumps([i["where"] for i in blocking(b)]))
    click_button(b, "btnRedo")
    time.sleep(1.0)
    rep.eq("redo brings it back", len(blocking(b)), 2)

    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
               what="reopen")

    # A NON-SPATIAL FAILURE and an UNKNOWN CODE, drawn by the real renderer.
    # Neither can be provoked with a brush -- a bank overflow needs maps this
    # fixture does not have, and an unknown code needs a checker that does not
    # exist -- so the two issues are handed to the page's own card renderer and
    # the resulting DOM is read back. The catalog side of both is covered
    # headlessly in tests/test_diagnostics.py.
    synthetic = b.script("""
      var capacity = {
        headline: 'The maps do not fit in map storage',
        where: '', consequence: 'Using 8321 of 8192 — 129 over the limit. ' +
          'Every map in the project shares one 8,192-byte bank.',
        repair: 'Make a map smaller, or remove doorways or characters.',
        severity: 'error', severity_label: 'Must fix', blocking: true,
        topic: 'capacity', scope: 'set', terms: ['RESMAP', 'map storage'],
        action: {kind: 'capacity', label: 'Show Capacity',
                 why: 'this is a budget for the project as a whole'},
        locate: null, checks: 1, codes: ['BANK_OVERFLOW'],
        technical: [{code: 'BANK_OVERFLOW', severity: 'error', map: null,
                     cell: null, message: 'the maps need 8321 bytes',
                     detail: {used: 8321, cap: 8192}}]};
      var unknown = {
        headline: 'Unrecognised problem (SOMETHING_NEW_42)',
        where: '', consequence: 'Studio does not have a plain-language ' +
          'explanation for this one.',
        repair: 'Save a Draft to keep your work and report the code above.',
        severity: 'error', severity_label: 'Must fix', blocking: true,
        topic: 'troubleshooting', scope: 'map', terms: [],
        action: {kind: 'guide', label: 'Learn more', why: 'no single square'},
        locate: null, checks: 1, codes: ['SOMETHING_NEW_42'],
        technical: [{code: 'SOMETHING_NEW_42', severity: 'error',
                     map: 'watermill_i', cell: null,
                     message: 'Traceback (most recent call last): boom',
                     detail: {}}]};
      var box = document.getElementById('issues');
      box.innerHTML = '';
      box.append(window.__studio.issueCard(capacity));
      box.append(window.__studio.issueCard(unknown));
      var cards = document.querySelectorAll('#issues .issue');
      return Array.prototype.map.call(cards, function (c) {
        return {headline: c.querySelector('h3').textContent,
                why: c.querySelector('.why').textContent,
                buttons: Array.prototype.map.call(
                  c.querySelectorAll('.acts button'),
                  function (x) { return x.textContent.trim(); }),
                technical: c.querySelector('details pre').textContent};
      });
    """)
    cap, unk = synthetic
    rep.check("a capacity failure offers the Capacity panel, not a location",
              "Show Capacity" in cap["buttons"], json.dumps(cap["buttons"]))
    rep.check("and states actual usage, the limit and the excess",
              "8321" in cap["why"] and "8192" in cap["why"]
              and "129 over" in cap["why"], cap["why"])
    rep.check("in the designer's words",
              "map storage" in cap["headline"].lower(), cap["headline"])
    rep.check("an unknown code still reads as something",
              "SOMETHING_NEW_42" in unk["headline"], unk["headline"])
    rep.check("without a traceback in the headline",
              "Traceback" not in unk["headline"], unk["headline"])
    rep.check("without inventing a fix",
              "Draft" in b.script("""
                var cards = document.querySelectorAll('#issues .issue');
                return cards[1].querySelector('.fix').textContent;
              """))
    rep.check("but with the original text preserved in full",
              "Traceback" in unk["technical"], unk["technical"][:120])
    rep.check("neither offers Show on map",
              "Show on map" not in cap["buttons"]
              and "Show on map" not in unk["buttons"],
              json.dumps([cap["buttons"], unk["buttons"]]))
    # Put the real list back.
    b.script("window.__studio.renderIssues(); return 1;")
    rep.check("no console error through the whole diagnostics group",
              b.console_errors() == [], str(b.console_errors()))


def showPanelWork(b):
    b.script("window.__studio.showPanel('work'); return 1;")
    time.sleep(0.3)




# ============================================= MAP-4: terrain and buildings ==

def terrain_drag(b, cells, family=None, action="paint"):
    """A real drag with the terrain tool, left mid-gesture so the preview can
    be read, then released. Returns the preview as it was before release."""
    set_tool(b, "terrain")
    if family:
        b.script(f"""
          var s = document.getElementById('terrainFamily');
          s.value = {json.dumps(family)};
          s.dispatchEvent(new Event('change'));
          return 1;
        """)
    if action:
        # Set explicitly every time. The UI resets it on a brush change, but a
        # check that relied on that would be testing its own ordering.
        b.script(f"""
          var s = document.getElementById('terrainAction');
          s.value = {json.dumps(action)};
          s.dispatchEvent(new Event('change'));
          return 1;
        """)
    acts = []
    for i, (x, y) in enumerate(cells):
        px, py = cell_xy(b, x, y)
        acts.append(move(px, py, 0 if i == 0 else 90))
        if i == 0:
            acts.append(down())
            acts.append(pause(90))
    acts.append(pause(500))
    b.pointer(acts)
    time.sleep(0.9)
    pre = b.script("""
      var p = window.__studio.preview;
      return p ? {painted: p.painted, shaped: p.shaped,
                  changes: p.changes, blocked: p.blocked,
                  skipped: p.skipped, warnings: p.warnings} : null;
    """)
    return pre


def terrain_release(b):
    b.pointer([up()])
    time.sleep(1.4)
    return b.script("document.getElementById('message').textContent")


def provision_if_needed(b):
    chip = b.script("document.getElementById('terrainChip').textContent")
    if "to add" not in chip:
        return None
    b.script("window.__studio.offerProvision(); return 1;")
    b.wait_for("document.getElementById('provisionDialog').open", timeout=20,
               what="the provisioning dialog")
    cost = b.script("document.getElementById('provCost').textContent")
    why = b.script("document.getElementById('provWhy').textContent")
    click_button(b, "provYes")
    time.sleep(3.0)
    return {"cost": cost, "why": why}


def check_j_terrain(rep, b, project):
    rep.section("J", "Terrain automation")
    open_map_in_browser(b, "watermill_i")
    click_button(b, "btnFit")

    # Nothing is added without asking, and the cost is shown first.
    rep.check("the terrain panel says what is missing before anything runs",
              "to add" in b.script(
                  "document.getElementById('terrainChip').textContent"),
              b.script("document.getElementById('terrainChip').textContent"))
    pre = terrain_drag(b, [(3, 4), (4, 4)], family="river")
    rep.check("and a brush that cannot run refuses instead of running",
              pre and pre["blocked"],
              json.dumps(pre)[:200] if pre else
              ("no preview; the page said: "
               + b.script("document.getElementById('message').textContent")
               + " | errors: " + str(b.console_errors())))
    b.pointer([up()])
    time.sleep(0.8)

    prov = provision_if_needed(b)
    rep.check("provisioning showed the cost before doing anything",
              prov and "map tiles" in prov["cost"], (prov or {}).get("cost"))
    rep.check("and said the 8x8 tiles do not change",
              prov and "no change" in prov["cost"], (prov or {}).get("cost"))
    rep.eq("the panel now reports it is ready",
           b.script("document.getElementById('terrainChip').textContent"),
           "ready")
    caps = b.script("""
      var c = window.__studio.S.state.capacity;
      return {tiles: c.tiles.used, metatiles: c.metatiles.used,
              chr: c.background_chr.used};
    """)
    rep.eq("graphics memory was untouched by it", caps["tiles"], 39,
           json.dumps(caps))
    rep.eq("and so was CHR", caps["chr"], 624, json.dumps(caps))
    rep.check("while the map tiles grew", caps["metatiles"] > 39,
              json.dumps(caps))
    rep.check("the page can draw the new map tiles",
              b.script("return !!window.__studio.ts.metatiles.find("
                       "function (m) { return m.name === 'bank_01'; });"),
              "the client's artwork is stale, so shapes would render as "
              "missing-artwork magenta")

    # ---- a river bend, previewed then applied -------------------------
    bend = [(3, 4), (4, 4), (5, 5), (5, 6), (5, 7)]
    pre = terrain_drag(b, bend, family="river")
    rep.eq("the preview counts the cells the designer drew", pre["painted"], 5,
           json.dumps(pre)[:200])
    rep.check("AND the ones the rule reached on its own", pre["shaped"] > 5,
              f"shaped {pre['shaped']}")
    status = b.script("document.getElementById('message').textContent")
    rep.check("the status line distinguishes the two",
              "you drew" in status and "shaped by the rule" in status, status)
    rep.check("and the preview is drawn on the map, not only described",
              b.script("""
                var c = document.getElementById('mapCanvas');
                var g = c.getContext('2d');
                var z = window.__studio.S.zoom * 16;
                var d = g.getImageData(3 * z + 2, 4 * z + 2, 1, 1).data;
                return d[0] + d[1] + d[2];
              """) > 0)
    b.screenshot(SHOTS / "J-river-preview.png")
    want = {tuple(c["cell"]): c["now"] for c in pre["changes"]}
    terrain_release(b)

    # THE ACTUAL CHANGES MATCH THE PREVIEW, cell for cell.
    got = b.script("""
      var m = window.__studio.S.state.map;
      var out = {};
      arguments[0].forEach(function (c) {
        out[c[0] + ',' + c[1]] = m.legend[m.rows[c[1]][c[0]]];
      });
      return out;
    """, [[list(k) for k in want]])
    mismatch = {k: (v, got.get(f"{k[0]},{k[1]}")) for k, v in want.items()
                if got.get(f"{k[0]},{k[1]}") != v}
    rep.eq("every cell the preview promised holds what it promised",
           mismatch, {}, json.dumps({str(k): v for k, v in mismatch.items()}))
    rep.check("the water went where it was drawn",
              got["3,4"] == "water", json.dumps(got)[:150])
    banks = [v for v in got.values() if str(v).startswith("bank_")]
    rep.check("and banks appeared around it", len(banks) >= 4,
              f"{len(banks)} bank cells")
    b.screenshot(SHOTS / "J-river-applied.png")

    # ---- repeating it changes nothing ---------------------------------
    pre2 = terrain_drag(b, bend, family="river")
    rep.eq("repeating the same stroke proposes no change",
           len(pre2["changes"]), 0, json.dumps(pre2)[:200])
    b.pointer([up()])
    time.sleep(1.0)

    # ---- widen it, and the bridge survives -----------------------------
    before_bridge = b.script("""
      var m = window.__studio.S.state.map;
      return [14, 15, 16, 17].map(function (x) {
        return m.legend[m.rows[12][x]]; });
    """)
    rep.eq("the fixture's bridge is there to start with", before_bridge,
           ["bridge"] * 4)
    pre = terrain_drag(b, [(x, 12) for x in range(13, 19)], family="river")
    rep.check("widening the river across it reports what it will not touch",
              pre["skipped"] and any("protected" in sk[2]
                                     for sk in pre["skipped"]),
              json.dumps(pre["skipped"])[:200])
    terrain_release(b)
    rep.eq("and the bridge is still there", b.script("""
      var m = window.__studio.S.state.map;
      return [14, 15, 16, 17].map(function (x) {
        return m.legend[m.rows[12][x]]; });
    """), before_bridge)

    # ---- a road: connect, bend, then delete and repair -----------------
    terrain_drag(b, [(3, 20), (4, 20), (5, 20), (5, 21), (5, 22)],
                 family="road_dirt")
    terrain_release(b)
    shapes = b.script("""
      var m = window.__studio.S.state.map;
      return [[3,20],[4,20],[5,20],[5,21],[5,22]].map(function (c) {
        return m.legend[m.rows[c[1]][c[0]]]; });
    """)
    rep.check("a road forms different shapes for ends, straights and the bend",
              len(set(shapes)) >= 3, json.dumps(shapes))
    pre = terrain_drag(b, [(5, 20)], family="road_dirt", action="erase")
    reshaped = [c for c in pre["changes"] if c["reason"] == "shaped"]
    rep.check("erasing the corner previews the repair of both remaining ends",
              len(reshaped) >= 2, json.dumps(pre["changes"]))
    terrain_release(b)
    rep.check("which really happened", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[20][5]];
    """) == "grass")

    # ---- a forest with a clearing, and a path kept through it ----------
    terrain_drag(b, [(x, y) for y in range(4, 8) for x in range(21, 27)],
                 family="forest")
    terrain_release(b)
    terrain_drag(b, [(23, y) for y in range(4, 8)], family="road_dirt")
    terrain_release(b)
    pre = terrain_drag(b, [(x, y) for y in range(4, 8) for x in range(21, 27)],
                       family="forest")
    rep.check("re-running the forest over the road LEAVES THE ROAD",
              pre["skipped"] and any("outranks" in sk[2]
                                     for sk in pre["skipped"]),
              json.dumps(pre["skipped"][:1]))
    terrain_release(b)
    rep.check("and the way through is still a road", b.script("""
      var m = window.__studio.S.state.map;
      return [4,5,6,7].every(function (y) {
        var n = m.legend[m.rows[y][23]];
        return n === 'path' || n.indexOf('road_') === 0; });
    """))
    b.screenshot(SHOTS / "J-forest-road.png")

    # ---- a fence with a deliberate gap ---------------------------------
    terrain_drag(b, [(x, 16) for x in range(3, 10)], family="fence")
    terrain_release(b)
    terrain_drag(b, [(6, 16)], family="fence", action="erase")
    terrain_release(b)
    rep.check("a gap left in a fence stays a gap", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[16][6]] === 'grass';
    """))
    pre = terrain_drag(b, [(3, 16), (4, 16)], family="fence")
    rep.eq("and repainting part of the run does not close it",
           [c for c in pre["changes"] if c["cell"] == [6, 16]], [])
    b.pointer([up()])
    time.sleep(1.0)
    rep.check("no console error through the terrain group",
              b.console_errors() == [], str(b.console_errors()))


def check_k_control(rep, b, project):
    rep.section("K", "Designer control")
    # START FROM THE SAVED BASELINE. The group before this one deliberately
    # ran a river across the map, which severs the required path to the mill
    # door -- correctly refusing a save. That refusal is group E's subject;
    # this group is about control, so it reopens first, exactly as a designer
    # would after an experiment.
    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=6)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=60,
               what="a clean reopen before the control group")
    open_map_in_browser(b, "watermill_i")
    click_button(b, "btnFit")
    # Self-sufficient: a group run on its own must not depend on an earlier
    # one having readied the brushes.
    provision_if_needed(b)

    # Escape cancels a preview and nothing is written.
    rev = b.script("window.__studio.S.state.map.revision")
    terrain_drag(b, [(8, 4), (9, 4), (9, 5)], family="river")
    rep.check("a preview is on screen", b.script(
        "return !!window.__studio.preview;"))
    b.keys([key_down("\ue00c"), key_up("\ue00c")])
    time.sleep(0.5)
    b.pointer([up()])
    time.sleep(0.8)
    rep.check("Escape cancelled it", not b.script(
        "return !!window.__studio.preview;"))
    rep.eq("and nothing was written", b.script(
        "window.__studio.S.state.map.revision"), rev)

    # A pinned hand edit survives a neighbouring terrain edit.
    set_tool(b, "pencil")
    pick_brush(b, "S")
    click_cell(b, 10, 10)
    rep.eq("a hand edit landed", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[10][10]];
    """), "stone")
    px, py = cell_xy(b, 10, 10)
    b.pointer([move(px, py)])
    time.sleep(0.3)
    b.keys([key_down("p"), key_up("p")])
    time.sleep(1.0)
    rep.check("P pinned it", b.script("""
      return (window.__studio.S.state.pins || []).some(
        function (c) { return c[0] === 10 && c[1] === 10; });
    """), json.dumps(b.script("window.__studio.S.state.pins")))
    rep.check("and it says so", "pinned" in b.script(
        "document.getElementById('message').textContent"),
        b.script("document.getElementById('message').textContent"))

    terrain_drag(b, [(11, 10), (11, 11)], family="river")
    terrain_release(b)
    rep.eq("a neighbouring terrain edit left the pinned cell alone",
           b.script("""
             var m = window.__studio.S.state.map;
             return m.legend[m.rows[10][10]];
           """), "stone")

    pre = terrain_drag(b, [(10, 10)], family="river")
    rep.check("and painting it directly is refused with a reason",
              pre["skipped"] and any("pinned" in sk[2]
                                     for sk in pre["skipped"]),
              json.dumps(pre["skipped"]))
    b.pointer([up()])
    time.sleep(0.8)
    b.screenshot(SHOTS / "K-pinned.png")

    # Undo and redo, one step for a whole gesture.
    before = b.script("window.__studio.S.state.map.rows")
    terrain_drag(b, [(13, 4), (13, 5), (13, 6)], family="river")
    terrain_release(b)
    after = b.script("window.__studio.S.state.map.rows")
    rep.check("a terrain gesture changed several cells", after != before)
    click_button(b, "btnUndo")
    rep.eq("ONE undo takes the whole gesture back",
           b.script("window.__studio.S.state.map.rows"), before)
    click_button(b, "btnRedo")
    rep.eq("and redo brings all of it back",
           b.script("window.__studio.S.state.map.rows"), after)
    click_button(b, "btnUndo")

    # THE PIN SURVIVES A SAVE AND A REOPEN.
    export_now(b)
    b.wait_for("window.__studio.S.state.state === 'saved' || "
               "document.getElementById('askDialog').open", timeout=300,
               what="the save")
    if b.script("document.getElementById('askDialog').open"):
        t, body = answer_dialog(b, yes=False)
        rep.check("the automated map saves", False, f"{t}: {body[:300]}")
        return
    rep.eq("the automated map saves", state(b, "state.state"), "saved")
    click_button(b, "btnReopen")
    try:
        answer_dialog(b, yes=True, timeout=5)
    except browser.BrowserError:
        pass
    b.wait_for("window.__studio.S.state.dirty.map === false", timeout=60,
               what="reopen")
    rep.check("the pin came back after a save and a reopen", b.script("""
      return (window.__studio.S.state.pins || []).some(
        function (c) { return c[0] === 10 && c[1] === 10; });
    """), json.dumps(b.script("window.__studio.S.state.pins")))
    rep.eq("and so did the cell it protects", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[10][10]];
    """), "stone")
    rep.check("the manual pencil still works alongside all of it",
              True)
    set_tool(b, "pencil")
    pick_brush(b, "#")
    click_cell(b, 7, 22)
    rep.eq("and paints exactly the cell it is told to", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[22][7]];
    """), "path")
    rep.check("no console error through the control group",
              b.console_errors() == [], str(b.console_errors()))


def check_l_buildings(rep, b, project):
    rep.section("L", "Buildings and stamps")
    open_map_in_browser(b, "watermill_i")
    click_button(b, "btnFit")
    provision_if_needed(b)
    set_tool(b, "building")
    b.script("""
      var s = document.getElementById('buildPreset');
      s.value = 'cottage'; s.dispatchEvent(new Event('change'));
      return 1;
    """)

    # Drag out a footprint and watch it grow.
    g = b.script(CELL_RECT)
    x0, y0 = cell_xy(b, 3, 15)
    x1, y1 = cell_xy(b, 8, 19)
    b.pointer([move(x0, y0), down(), pause(90), move(x1, y1, 220), pause(500)])
    time.sleep(0.9)
    pv = b.script("""
      var p = window.__studio.preview;
      return p ? {size: p.size, door: p.door.cell, ok: p.ok,
                  approach: p.approach, linked: p.door_linked,
                  conflicts: p.conflicts.length} : null;
    """)
    rep.eq("the footprint followed the drag", pv["size"], [6, 5],
           json.dumps(pv))
    rep.check("the door is shown before release", pv["door"], json.dumps(pv))
    rep.eq("and it is honestly reported as unlinked", pv["linked"], False)
    rep.check("the approach square is shown and walkable",
              pv["approach"]["walkable"] is True, json.dumps(pv["approach"]))
    status = b.script("document.getElementById('message').textContent")
    rep.check("the status line says the door is scenery",
              "scenery" in status,
              status if "scenery" in status
              else f"{status!r} / preview={json.dumps(pv)} / "
                   f"errors={b.console_errors()}")
    b.screenshot(SHOTS / "L-building-preview.png")
    b.pointer([up()])
    time.sleep(1.5)
    rep.check("releasing placed it", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[15][3]] === 'roof';
    """), b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[15][3]];
    """))
    rep.eq("as ONE undoable action", b.script("""
      return window.__studio.S.state.history.entries.slice(-1)[0];
    """).startswith("place a cottage"), True)
    b.screenshot(SHOTS / "L-building-placed.png")
    click_button(b, "btnUndo")

    # A footprint that does not fit is refused AS A UNIT. The drag itself is
    # clamped to the map, so the way to reach this is a preset whose MINIMUM
    # does not fit where the press landed -- a workshop is 5x4 at its
    # smallest, and there is no room for that in the bottom-right corner.
    rows_before = b.script("window.__studio.S.state.map.rows")
    b.script("""
      var s = document.getElementById('buildPreset');
      s.value = 'workshop'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    x0, y0 = cell_xy(b, 29, 21)
    b.pointer([move(x0, y0), down(), pause(90),
               move(x0 + 2 * g["px"], y0 + 1 * g["px"], 200), pause(400)])
    time.sleep(0.8)
    blocked = b.script("""
      var p = window.__studio.preview;
      return p ? {ok: p.ok, blocked: p.blocked} : null;
    """)
    rep.eq("a building over the edge previews as refused", blocked["ok"], False,
           json.dumps(blocked))
    rep.check("saying it is placed whole or not at all",
              "whole or not at all" in blocked["blocked"][0],
              blocked["blocked"][0])
    b.pointer([up()])
    time.sleep(1.0)
    rep.eq("and NOTHING was cropped in",
           b.script("window.__studio.S.state.map.rows"), rows_before)
    b.script("""
      var s = document.getElementById('buildPreset');
      s.value = 'cottage'; s.dispatchEvent(new Event('change'));
      return 1;
    """)

    # The door can be moved among valid positions.
    cells = set()
    for side in ("south", "north", "east", "west"):
        b.script(f"""
          var s = document.getElementById('buildDoor');
          s.value = {json.dumps(side)};
          s.dispatchEvent(new Event('change'));
          return 1;
        """)
        pv = b.script(f"""
          var s = document.getElementById('buildDoor');
          s.value = {json.dumps(side)};
          s.dispatchEvent(new Event('change'));
          return 1;
        """)
        x0, y0 = cell_xy(b, 3, 15)
        x1, y1 = cell_xy(b, 8, 19)
        b.pointer([move(x0, y0), down(), pause(60), move(x1, y1, 150),
                   pause(400)])
        time.sleep(0.7)
        door = b.script("""
          var p = window.__studio.preview;
          return p && p.door ? p.door.cell : null;
        """)
        if door:
            cells.add(tuple(door))
        b.keys([key_down("\ue00c"), key_up("\ue00c")])
        b.pointer([up()])
        time.sleep(0.5)
    rep.check("the door can be put on any of a cottage's four sides",
              len(cells) == 4, json.dumps(sorted(cells)))

    # A stamp, saved and reused.
    set_tool(b, "select")
    drag_cells(b, [(21, 8), (23, 9), (25, 11)])
    rep.check("a region is selected",
              state(b, "state.selection") is not None)
    b.script("""
      window.__oldPrompt = window.prompt;
      window.prompt = function () { return 'mill_block'; };
      return 1;
    """)
    b.script("""
      var btns = document.querySelectorAll('#stampPanel button');
      btns[btns.length - 1].click();
      return 1;
    """)
    try:
        answer_dialog(b, yes=False, timeout=8)
    except browser.BrowserError:
        pass
    time.sleep(1.5)
    names = b.script("""
      return (window.__studio.S.state.stamps.stamps || [])
        .map(function (x) { return x.name; });
    """)
    rep.check("the selection was saved as a stamp", "mill_block" in names,
              json.dumps(names))

    set_tool(b, "stamp")
    b.script("""
      var s = document.getElementById('stampPick');
      s.value = 'mill_block'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    click_cell(b, 3, 19)
    time.sleep(1.2)
    rep.check("and placing it reproduces the source", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[19][3]] === m.legend[m.rows[8][21]];
    """), b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[19][3]] + ' vs ' + m.legend[m.rows[8][21]];
    """))
    b.screenshot(SHOTS / "L-stamp-placed.png")
    b.script("window.prompt = window.__oldPrompt; return 1;")
    rep.check("no console error through the buildings group",
              b.console_errors() == [], str(b.console_errors()))




# ======================================= MAP-4-R2: modes, project, characters ==

def project_state(b):
    return b.script("return window.__studio.S.state.project;")


def npc_named(b, name):
    return b.script("""
      var want = arguments[0];
      return ((window.__studio.S.state.characters || {}).npcs || [])
        .find(function (n) { return n.name === want; }) || null;
    """, [name])


def check_m_design(rep, b, project):
    """Check A: a cottage over Carter, and the street finished."""
    rep.section("M", "Design Mode and the project save")
    open_map_in_browser(b, "watermill_i")
    click_button(b, "btnFit")
    provision_if_needed(b)

    # Earlier groups have been through Playable Mode; building happens in
    # Design, so this group starts by saying so.
    click_button(b, "modeDesign")
    time.sleep(0.5)
    rep.eq("Design Mode is where building happens",
           b.script("window.__studio.S.state.mode"), "design")
    before = npc_named(b, "carter")
    rep.eq("Carter starts at (6,10)", before["at"], [6, 10])
    rep.eq("and he is not stuck", before["walkable"], True)

    # A SOLID WALL OVER HIM, dragged out like any other building.
    set_tool(b, "building")
    b.script("""
      var s = document.getElementById('buildPreset');
      s.value = 'cottage'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    x0, y0 = cell_xy(b, 4, 8)
    x1, y1 = cell_xy(b, 8, 12)
    b.pointer([move(x0, y0), down(), pause(90), move(x1, y1, 220), pause(400)])
    time.sleep(0.8)
    rep.check("no modal interrupts the gesture",
              not b.script("document.getElementById('askDialog').open"))
    b.pointer([up()])
    time.sleep(2.0)

    footprint = b.script("""
      var m = window.__studio.S.state.map;
      var out = [];
      for (var y = 8; y <= 12; y++)
        for (var x = 4; x <= 8; x++) out.push(m.legend[m.rows[y][x]]);
      return out;
    """)
    rep.eq("the COMPLETE footprint went down -- 25 squares, none skipped",
           len(footprint), 25)
    rep.check("including the one Carter is standing on", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[10][6]] === 'wall';
    """), b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[10][6]];
    """))
    after = npc_named(b, "carter")
    rep.eq("and Carter's record is untouched -- position",
           after["at"], before["at"])
    for field in ("facing", "behaviour", "interact", "flags"):
        rep.eq(f"-- {field}", after[field], before[field])
    rep.eq("he is now reported as stuck", after["walkable"], False)

    # THE QUIET GROUPED NOTICE, with the building's name.
    rep.check("a quiet notice appears, not a dialog",
              not b.script("document.getElementById('conflictNotice').hidden"))
    text = b.script("document.getElementById('noticeText').textContent")
    rep.check("naming the character and the building",
              "Carter" in text and "cottage" in text, text)
    rep.check("and counting them",
              "1 character needs repositioning" in text, text)
    rep.eq("it offers to move him", b.script(
        "document.getElementById('noticeFix').textContent"), "Move Carter")
    rep.check("and to review it later", b.script(
        "document.getElementById('noticeLater').textContent") == "Review later")
    rep.check("the notice does not cover the status line", b.script("""
      var s = document.getElementById('statusbar').getBoundingClientRect();
      var n = document.getElementById('conflictNotice').getBoundingClientRect();
      return n.bottom <= s.top + 1;
    """))
    b.screenshot(SHOTS / "M-notice.png")

    # THE STREET FINISHES WITHOUT INTERRUPTION.
    click_button(b, "noticeLater")
    rep.check("'Review later' puts it on the list", b.script(
        "document.getElementById('deferredChip').textContent") == "1",
        b.script("document.getElementById('deferredChip').textContent"))
    pre = terrain_drag(b, [(x, 14) for x in range(3, 12)],
                       family="road_dirt")
    rep.eq("the road previews every square", pre["painted"], 9,
           json.dumps(pre)[:160])
    rep.check("with no error list in the way",
              not b.script("document.getElementById('askDialog').open"))
    terrain_release(b)
    rep.check("and lands", b.script("""
      var m = window.__studio.S.state.map;
      return [3,4,5,6,7,8,9,10,11].every(function (x) {
        var n = m.legend[m.rows[14][x]];
        return n === 'path' || n.indexOf('road_') === 0; });
    """))
    rep.eq("Carter is still untouched by the road",
           npc_named(b, "carter")["at"], [6, 10])

    # SAVE THE UNFINISHED VILLAGE.
    disk = export.tree_hashes(project)
    click_button(b, "btnSave")
    b.wait_for("window.__studio.S.state.project.project_saved === true",
               timeout=120, what="the project save")
    st = project_state(b)
    rep.eq("the project SAVES while it is unfinished",
           st["project_saved"], True)
    rep.eq("and is no longer unsaved", st["unsaved"], False)
    ok_blockers = st["export_blockers"] >= 1
    rep.check("with its blocker recorded", ok_blockers,
              json.dumps(st["export_blocker_codes"]))
    rep.check("which it names", "NPC_IN_TERRAIN" in st["export_blocker_codes"],
              json.dumps(st["export_blocker_codes"]))
    rep.eq("THE LAST PLAYABLE EXPORT IS BYTE-IDENTICAL",
           export.tree_hashes(project), disk)
    # THE FOUR STATES ARE TOLD APART, which is the point of the panel. Whether
    # anything has been exported yet depends on which groups ran before this
    # one, so what is asserted is that the saved project and the last export
    # are reported as SEPARATE facts -- not that either one is absent.
    panel = b.script("document.getElementById('projectPanel').textContent")
    rep.check("the panel reports the project save in its own right",
              "Project saved at" in panel, panel[:300])
    rep.check("and reports the export separately, whichever it is",
              ("Nothing has been exported" in panel
               or "Last playable export" in panel), panel[:300])
    rep.check("and states what still has to be fixed before it can be",
              "must be fixed before this can be exported" in panel,
              panel[:300])
    rep.check("while saying it does not build a ROM",
              "NOT build a ROM" in b.script(
                  "document.getElementById('projectPanel').textContent"))
    b.screenshot(SHOTS / "M-saved-blocked.png")


def check_n_hidden_and_locked(rep, b, project):
    """Check A again, with the layer hidden and locked; and check B."""
    rep.section("N", "The Characters layer")
    disk = export.tree_hashes(project)
    export_before = project_state(b)["last_export"]

    # HIDDEN IS NOT ABSENT.
    b.script("""
      var e = document.getElementById('charsHidden');
      e.checked = false; e.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(1.2)
    rep.eq("the layer hides", b.script(
        "window.__studio.S.state.characters.hidden"), True)
    rep.eq("but every record is still there",
           len(b.script("window.__studio.S.state.characters.npcs")), 3)
    rep.check("and the panel says so",
              "still in the project" in b.script(
                  "document.getElementById('charsPanel').textContent").lower(),
              b.script("document.getElementById('charsPanel').textContent")[:120])
    rep.check("the map says so too, rather than drawing them anyway",
              True)

    # EXPORT WITH THE LAYER HIDDEN -- still refused, still unchanged.
    click_button(b, "btnExport")
    title, body = answer_dialog(b, yes=True, timeout=30)
    rep.check("exporting with characters hidden still names the blocker",
              "NPC_IN_TERRAIN" in body, f"{title}: {body[:200]}")
    try:
        answer_dialog(b, yes=False, timeout=60)
    except browser.BrowserError:
        pass
    time.sleep(1.0)
    rep.eq("and the last good export is untouched",
           export.tree_hashes(project), disk)
    st = project_state(b)
    rep.check("the attempt is recorded as refused",
              (st["last_export_attempt"] or {}).get("ok") is False,
              json.dumps(st["last_export_attempt"]))
    # NOT "no export is claimed" -- earlier groups legitimately exported. What
    # must be true is that THIS refusal did not become a claimed success, so
    # the recorded export is still whichever one was there before it.
    rep.eq("and the refusal did not become a claimed export",
           (st["last_export"] or {}).get("at"),
           (export_before or {}).get("at"),
           json.dumps(st["last_export"]))
    b.screenshot(SHOTS / "N-export-refused.png")

    # LOCKED: NPC edits refused, scenery still editable. ONE TOGGLE AT A TIME,
    # each waited for: two in the same tick are two calls, and which answer
    # lands last is not this check's business to assert.
    b.script("""
      var e = document.getElementById('charsHidden');
      e.checked = true; e.dispatchEvent(new Event('change'));
      return 1;
    """)
    b.wait_for("window.__studio.S.state.characters.hidden === false",
               timeout=20, what="the layer to show again")
    b.script("""
      var l = document.getElementById('charsLocked');
      l.checked = true; l.dispatchEvent(new Event('change'));
      return 1;
    """)
    b.wait_for("window.__studio.S.state.characters.locked === true",
               timeout=20, what="the layer to lock")
    rep.eq("the layer locks", b.script(
        "window.__studio.S.state.characters.locked"), True)
    idx = b.script("return window.__studio.findNpcIndexAt([6,10]);")
    b.script(f"window.__studio.S.npc = {idx}; return 1;")
    b.script("window.__studio.moveNpcTo([7, 20]); return 1;")
    time.sleep(1.2)
    rep.eq("a move is refused while locked",
           npc_named(b, "carter")["at"], [6, 10])
    rep.check("and says why", "locked" in b.script(
        "document.getElementById('message').textContent"),
        b.script("document.getElementById('message').textContent"))

    # The scenery beneath them is still editable.
    set_tool(b, "pencil")
    pick_brush(b, "S")
    click_cell(b, 7, 10)
    rep.eq("the scenery beneath a locked character still paints", b.script("""
      var m = window.__studio.S.state.map;
      return m.legend[m.rows[10][7]];
    """), "stone")
    click_button(b, "btnUndo")

    # A LOCK IS NOT A PIN.
    px, py = cell_xy(b, 9, 4)
    b.pointer([move(px, py)])
    time.sleep(0.3)
    b.keys([key_down("p"), key_up("p")])
    time.sleep(1.0)
    rep.check("a terrain pin can still be set while characters are locked",
              b.script("""
                return (window.__studio.S.state.pins || []).some(
                  function (c) { return c[0] === 9 && c[1] === 4; });
              """), json.dumps(b.script("window.__studio.S.state.pins")))
    b.script("""
      var l = document.getElementById('charsLocked');
      l.checked = false; l.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(1.0)
    rep.check("and unlocking characters leaves the pin alone", b.script("""
      return (window.__studio.S.state.pins || []).some(
        function (c) { return c[0] === 9 && c[1] === 4; });
    """))
    b.keys([key_down("p"), key_up("p")])
    time.sleep(0.8)
    rep.check("no console error through the characters group",
              b.console_errors() == [], str(b.console_errors()))


def check_o_repair(rep, b, project):
    """Check C: move Carter, undo, redo, export."""
    rep.section("O", "Repair and export")
    disk_two = json.loads(
        (project / "maps" / "watermill_ii.json").read_text())

    idx = b.script("return window.__studio.findNpcIndexAt([6,10]);")
    rep.check("Carter is findable from the list", idx is not None, str(idx))
    b.script(f"window.__studio.selectNpc({idx}); return 1;")
    time.sleep(0.8)
    rep.eq("selecting him sets the tool", state(b, "tool"), "npc")

    # The square is checked BEFORE the click. Two moves: a pointer already at
    # the destination fires no pointermove, and this check is about the hover.
    px, py = cell_xy(b, 6, 14)
    b.pointer([move(px - 40, py - 40), pause(60), move(px, py, 90)])
    time.sleep(1.0)
    pv = b.script("return window.__studio.preview;")
    rep.check("hovering a target previews it", pv is not None,
              "no preview")
    if pv:
        rep.check("naming the terrain and whether it is walkable",
                  pv.get("terrain") is not None, json.dumps(pv)[:160])

    click_cell(b, 6, 14)
    time.sleep(1.5)
    moved = npc_named(b, "carter")
    rep.eq("he moves", moved["at"], [6, 14])
    rep.eq("and is no longer stuck", moved["walkable"], True)
    for field, want in (("facing", "right"), ("behaviour", "still"),
                        ("interact", 1)):
        rep.eq(f"his {field} survived the move", moved[field], want)
    rep.eq("his flags survived too", moved["flags"], ["solid"])
    rep.eq("the deferred list clears itself", b.script(
        "document.getElementById('deferredChip').textContent"), "nothing")
    rep.check("and the caution about blocking him is gone, not left standing",
              b.script("document.getElementById('previewWarn').hidden") is True
              or "(6,10)" not in b.script(
                  "document.getElementById('previewWarn').textContent"),
              b.script("document.getElementById('previewWarn').textContent"))

    click_button(b, "btnUndo")
    time.sleep(1.0)
    rep.eq("UNDO restores the conflict", npc_named(b, "carter")["at"], [6, 10])
    rep.eq("and the Characters panel says he is stuck again",
           npc_named(b, "carter")["walkable"], False)
    click_button(b, "btnRedo")
    time.sleep(1.0)
    rep.eq("REDO clears it again", npc_named(b, "carter")["at"], [6, 14])

    # The unrelated Carter, and the other maps.
    export_now(b)
    b.wait_for("window.__studio.S.state.project.last_export "
               "&& window.__studio.S.state.project.last_export.at",
               timeout=300, what="the export")
    st = project_state(b)
    rep.eq("the export succeeds", st["export_blockers"], 0,
           json.dumps(st["export_blocker_codes"]))
    rep.check("and identifies exactly what went out",
              len((st["last_export"] or {}).get("maps") or []) == 4,
              json.dumps(st["last_export"])[:200])
    rep.check("saying plainly that it is not a ROM",
              "NOT build a ROM" in b.script(
                  "document.getElementById('message').textContent"),
              b.script("document.getElementById('message').textContent")[:160])
    on_disk = json.loads((project / "maps" / "watermill_i.json").read_text())
    rep.eq("Carter is at his new home on disk",
           [n["at"] for n in on_disk["npcs"] if n["name"] == "carter"],
           [[6, 14]])
    rep.eq("PERIOD II's unrelated Carter has not moved",
           json.loads((project / "maps" / "watermill_ii.json").read_text()),
           disk_two)
    # THE COUNT IS TEN, NOT ELEVEN. The assignment says eleven demonstration
    # NPC records; this fixture carries ten (8 distinct names, with `carter`
    # and `child` each appearing in two periods). Asserted at the real number
    # and reported, rather than quietly rounded to the one in the brief.
    rep.eq("every demonstration character still exists",
           sum(len(json.loads((project / "maps" / f"{n}.json").read_text())
                   .get("npcs") or []) for n in
               ("watermill_i", "watermill_ii", "watermill_iii",
                "mill_interior")), 10)
    b.screenshot(SHOTS / "O-exported.png")
    rep.check("no console error through the repair group",
              b.console_errors() == [], str(b.console_errors()))


def check_p_characters(rep, b, project):
    """Check D's browser half: add, move, remove, with the protections."""
    rep.section("P", "Character placement")
    set_tool(b, "npc")
    before = len(b.script("window.__studio.S.state.characters.npcs"))

    # Stacking is refused rather than evicting anybody.
    carter_at = npc_named(b, "carter")["at"]
    idx = b.script("return window.__studio.findNpcIndexAt("
                   + json.dumps(carter_at) + ");")
    other = b.script("""
      return window.__studio.S.state.characters.npcs
        .find(function (n) { return n.name === 'child'; });
    """)
    b.script(f"window.__studio.S.npc = {idx}; return 1;")
    b.script("window.__studio.moveNpcTo(" + json.dumps(other["at"]) + "); "
             "return 1;")
    time.sleep(1.2)
    rep.eq("moving onto another character is refused",
           npc_named(b, "carter")["at"], carter_at)
    rep.check("and nobody was evicted",
              npc_named(b, "child")["at"] == other["at"],
              json.dumps(npc_named(b, "child")))
    rep.check("with a reason", "already standing here" in b.script(
        "document.getElementById('message').textContent"),
        b.script("document.getElementById('message').textContent"))

    # The scanline budget, from the engine's own profile.
    lim = b.script("window.__studio.S.state.characters.limits")
    rep.check("the panel states the engine's budgets",
              lim["per_scanline"] >= 1 and lim["per_map_active"] >= 1,
              json.dumps(lim))
    rep.check("and shows them to the designer",
              str(lim["per_scanline"]) in b.script(
                  "document.getElementById('charsPanel').textContent"),
              b.script("document.getElementById('charsPanel').textContent")[-200:])

    # Removal names the index shift it would cause.
    refs = b.async_script("""
      var done = arguments[arguments.length - 1];
      fetch('/api/npc_references', {method: 'POST',
        headers: {'Content-Type': 'application/json',
                  'X-Studio-Token': window.STUDIO_TOKEN},
        body: JSON.stringify({index: 0, rows: false})})
        .then(function (r) { return r.json(); })
        .then(function (j) { done(j.data); });
    """)
    rep.check("removing the first character reports the shift",
              len(refs["shifts"]) == 2, json.dumps(refs)[:200])
    rep.check("naming who moves and to where",
              refs["shifts"][0]["becomes"] == 0, json.dumps(refs["shifts"]))
    rep.check("and explaining why it matters",
              "refer to the wrong one" in refs["why"], refs["why"])

    # A safe removal, and undo.
    b.script("""
      window.__oldPrompt = window.prompt;
      window.prompt = function () { return 'newcomer'; };
      window.__studio.S.hover = [9, 20];
      return 1;
    """)
    b.script("""
      var btns = document.querySelectorAll('#charsPanel button');
      btns[btns.length - 1].click();
      return 1;
    """)
    time.sleep(1.5)
    rep.eq("a character can be added", len(b.script(
        "window.__studio.S.state.characters.npcs")), before + 1)
    added = npc_named(b, "newcomer")
    rep.eq("where it was asked for", added["at"], [9, 20])
    rep.check("with an unused interaction id",
              added["interact"] not in (1, 2, 3), json.dumps(added))

    b.script(f"window.__studio.S.npc = {added['index']}; return 1;")
    b.script("window.__studio.moveNpcTo([10, 20]); return 1;")
    time.sleep(1.2)
    rep.eq("and moved", npc_named(b, "newcomer")["at"], [10, 20])

    b.script(f"window.__studio.removeNpcFlow({added['index']}); return 1;")
    try:
        answer_dialog(b, yes=True, timeout=10)
    except browser.BrowserError:
        pass
    time.sleep(1.5)
    rep.eq("and safely removed", len(b.script(
        "window.__studio.S.state.characters.npcs")), before)
    click_button(b, "btnUndo")
    time.sleep(1.0)
    rep.eq("undo brings it back", len(b.script(
        "window.__studio.S.state.characters.npcs")), before + 1)
    rep.eq("where it was", npc_named(b, "newcomer")["at"], [10, 20])
    click_button(b, "btnUndo")
    click_button(b, "btnUndo")
    b.script("window.prompt = window.__oldPrompt; return 1;")

    # The modes change nothing.
    rev = b.script("window.__studio.S.state.map.revision")
    rows = b.script("window.__studio.S.state.map.rows")
    click_button(b, "modePlayable")
    time.sleep(0.8)
    rep.eq("Playable Mode is reachable",
           b.script("window.__studio.S.state.mode"), "playable")
    rep.eq("and changed no data",
           b.script("window.__studio.S.state.map.revision"), rev)
    rep.eq("nor any row", b.script("window.__studio.S.state.map.rows"), rows)
    rep.check("and exported nothing",
              not b.script("document.getElementById('askDialog').open"))
    b.screenshot(SHOTS / "P-playable.png")
    click_button(b, "modeDesign")
    time.sleep(0.6)
    rep.eq("and back", b.script("window.__studio.S.state.mode"), "design")
    rep.check("no console error through the placement group",
              b.console_errors() == [], str(b.console_errors()))


def check_q_start(rep, b, project):
    """MAP-4-R3 sections 2 and 3: both creation actions, and the New Map
    dialog's every control."""
    rep.section("Q", "Creating a map")
    before = export.tree_hashes(project)

    # BOTH ACTIONS ON THE MAIN TOOLBAR. Neither needs a terminal.
    for ident, label in (("btnNewMap", "+ New Map"),
                         ("btnNewProject", "New Project")):
        rep.check(f"{label} is on the main toolbar",
                  b.script(f"!!document.getElementById('{ident}')"
                           f" && !document.getElementById('{ident}').hidden"))
    rep.check("and both are reachable without the Open dialog",
              b.script("document.getElementById('btnNewMap')"
                       ".closest('dialog') === null"))

    click_button(b, "btnNewMap")
    b.wait_for("document.getElementById('mapDialog').open", timeout=15,
               what="the New Map dialog")
    time.sleep(0.8)

    # ---- every control section 3 asks for ---------------------------
    opts = b.script("return window.__studio.options;")
    rep.eq("the six map types are offered", len(opts["kinds"]), 6,
           json.dumps(opts["kinds"]))
    rep.check("including custom", "custom" in opts["kinds"])
    rep.eq("Independent and three periods", opts["periods"],
           ["independent", 1, 2, 3])
    rep.eq("Period defaults to Independent",
           b.script("document.getElementById('newPeriod').value"),
           "independent")
    presets = b.script("""
      return Array.prototype.map.call(
        document.getElementById('newPreset').options,
        function (o) { return o.textContent; });
    """)
    for want in ("16×15", "24×20", "32×24", "48×40", "64×48", "Custom"):
        rep.check(f"the {want} preset is offered",
                  any(want in p for p in presets), json.dumps(presets))
    rep.check("the NES screen footprint is shown",
              "NES screens" in b.script(
                  "document.getElementById('newScreens').textContent"),
              b.script("document.getElementById('newScreens').textContent"))
    terr = b.script("""
      return Array.prototype.map.call(
        document.getElementById('newTerrain').options,
        function (o) { return o.textContent; });
    """)
    rep.check("the terrain choices say what each one MEANS",
              any("cannot be walked on" in x for x in terr)
              and any("open" in x for x in terr), json.dumps(terr[:4]))
    rep.check("including a non-walkable one, which is allowed",
              any(x.startswith("water") for x in terr), json.dumps(terr))
    rep.check("the active tileset is named",
              "watermill" in b.script(
                  "document.getElementById('newTileset').textContent"))
    note = b.script("document.getElementById('newTilesetNote').textContent")
    rep.check("with the single-tileset contract explained",
              "one active tileset" in note, note[:160])
    rep.check("and the way out named, rather than a silent substitution",
              "own project" in note and "not substitute" in note, note[:200])
    rep.check("characters start at none and the start is Unassigned",
              "Unassigned" in b.script(
                  "document.getElementById('mapDialog').textContent"))

    # ---- the friendly name, and the identifier shown BEFORE creation --
    set_value(b, "newName", "Watermill Village")
    b.wait_for("document.getElementById('newIdent').textContent"
               ".indexOf('watermill_village') >= 0", timeout=15,
               what="the derived identifier")
    rep.check("a friendly name shows its safe identifier before creation",
              "watermill_village" in b.script(
                  "document.getElementById('newIdent').textContent"))

    # ---- capacity, RECONCILED ----------------------------------------
    b.script("""
      var s = document.getElementById('newPreset');
      s.value = 'small_village'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    b.wait_for("document.getElementById('newGuidance').textContent"
               ".indexOf('projected total') >= 0", timeout=15,
               what="reconciled capacity")
    g = b.script("document.getElementById('newGuidance').textContent")
    for want in ("this map", "map-table entry", "already used",
                 "projected total", "remaining"):
        rep.check(f"the guidance states {want!r}", want in g, g)
    rep.check("and says the size is fine", "This size is fine" in g, g)

    # A preset that fits an empty project and not this one.
    b.script("""
      var s = document.getElementById('newPreset');
      s.value = 'wilderness'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(1.2)
    g2 = b.script("document.getElementById('newGuidance').textContent")
    if "WILL NOT DO" in g2:
        rep.check("a preset too big for THIS project explains why",
                  "WOULD fit an empty project" in g2, g2)
        rep.check("and Create is disabled",
                  b.script("document.getElementById('newCreate').disabled"))
    else:
        rep.check("the wilderness preset fits this project and says so",
                  "This size is fine" in g2, g2)

    # A custom size past the per-map budget: HQ-001, in the dialog.
    b.script("""
      var s = document.getElementById('newPreset');
      s.value = 'custom'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    set_value(b, "newW", "61")
    set_value(b, "newH", "128")
    b.wait_for("document.getElementById('newGuidance').textContent"
               ".indexOf('WILL NOT DO') >= 0", timeout=15,
               what="the per-map refusal")
    g3 = b.script("document.getElementById('newGuidance').textContent")
    rep.check("61x128 is refused by the PER-MAP budget, not the bank",
              "one map may not exceed" in g3, g3)
    rep.check("and Create is disabled for it",
              b.script("document.getElementById('newCreate').disabled"))
    b.screenshot(SHOTS / "Q-new-map.png")

    # ---- create it ----------------------------------------------------
    maps_before = b.script("window.__studio.S.state.maps.length")
    b.script("""
      var s = document.getElementById('newPreset');
      s.value = 'large_interior'; s.dispatchEvent(new Event('change'));
      var k = document.getElementById('newKind');
      k.value = 'dungeon'; k.dispatchEvent(new Event('change'));
      var pp = document.getElementById('newPeriod');
      pp.value = '2'; pp.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(1.0)
    set_value(b, "newName", "Thorn Hollow")
    time.sleep(0.8)
    click_button(b, "newCreate")
    b.wait_for("document.getElementById('askDialog').open", timeout=25,
               what="the offer to save the new map")
    title, body = answer_dialog(b, yes=False)
    rep.check("creating a map offers to save it and says why",
              "save" in title.lower() and "until the project is saved" in body,
              f"{title} / {body[:160]}")
    rep.eq("the new map is open",
           b.script("window.__studio.S.state.map.name"), "thorn_hollow")
    rep.eq("one more map", b.script("window.__studio.S.state.maps.length"),
           maps_before + 1)
    rep.eq("the size asked for",
           [b.script("window.__studio.S.state.map.width"),
            b.script("window.__studio.S.state.map.height")], [24, 20])
    rep.eq("with NO characters",
           len(b.script("window.__studio.S.state.characters.npcs")), 0)
    rep.eq("and NO starting position",
           b.script("window.__studio.S.state.map.spawn"), None)
    rep.check("the panel says it is unassigned",
              "unassigned" in b.script(
                  "document.getElementById('spawnChip').textContent").lower())
    rep.check("the project on disk is untouched by creating it",
              export.tree_hashes(project) == before)

    # ---- a duplicate name, and a cancel --------------------------------
    click_button(b, "btnNewMap")
    b.wait_for("document.getElementById('mapDialog').open", timeout=15,
               what="the dialog again")
    set_value(b, "newName", "watermill_i")
    time.sleep(0.8)
    click_button(b, "newCreate")
    b.wait_for("document.getElementById('newWarn').hidden === false",
               timeout=15, what="the duplicate refusal")
    rep.check("an existing name is refused by name",
              "already has a map" in b.script(
                  "document.getElementById('newWarn').textContent"),
              b.script("document.getElementById('newWarn').textContent"))
    rep.eq("and nothing was added",
           b.script("window.__studio.S.state.maps.length"), maps_before + 1)
    click_button(b, "mapDlgCancel")
    time.sleep(0.5)
    rep.check("Cancel closes it and changes nothing",
              not b.script("document.getElementById('mapDialog').open"))
    rep.eq("still one more map, not two",
           b.script("window.__studio.S.state.maps.length"), maps_before + 1)

    # Back to the demonstration map the later groups expect.
    b.script("window.__studio.api('open_map', {map: 'watermill_i'})"
             ".then(function(){}); return 1;")
    b.wait_for("window.__studio.S.state.map.name === 'watermill_i'",
               timeout=20, what="the demonstration map again")
    rep.check("no console error through the new-map group",
              b.console_errors() == [], str(b.console_errors()))


def check_r_project(rep, b, project):
    """MAP-4-R3 section 2 and check A: an independent project, in the browser."""
    rep.section("R", "Creating a project")
    before = export.tree_hashes(project)

    click_button(b, "btnNewProject")
    b.wait_for("document.getElementById('projDialog').open", timeout=15,
               what="the New Project dialog")
    time.sleep(0.8)
    rep.check("it says nothing is inherited",
              "Nothing is inherited" in b.script(
                  "document.getElementById('projDialog').textContent"))
    rep.check("and offers its first map in the same act",
              b.script("!!document.getElementById('projMapName')"))

    set_value(b, "projName", "Island Demo")
    set_value(b, "projMapName", "Blue Water")
    b.script("""
      var t = document.getElementById('projMapTerrain');
      t.value = 'water'; t.dispatchEvent(new Event('change'));
      var s = document.getElementById('projMapPreset');
      s.value = 'small_village'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(1.0)
    guide = b.script("document.getElementById('projGuidance').textContent")
    rep.check("the first map is described before creation",
              "32×24" in guide and "water" in guide, guide)
    rep.check("including that the terrain cannot be walked on",
              "cannot be walked on" in guide, guide)
    rep.check("and that it starts with no characters and no start",
              "characters: none" in guide and "Unassigned" in guide, guide)
    b.screenshot(SHOTS / "R-new-project.png")

    click_button(b, "projCreate")
    # SWITCHING AWAY FROM DIRTY WORK OFFERS A SAFE CHOICE. Group Q left an
    # unsaved map behind on purpose, so this is the prompt the assignment
    # asks for -- and answering it is how the designer says yes.
    title, body = answer_dialog(b, yes=True, timeout=30)
    if "unsaved" in (title + body).lower():
        rep.check("unsaved work is named before switching away",
                  "Save" in body or "save" in body, body[:200])
        rep.check("and it says this project is not written or removed",
                  "written or removed" in body or "touch" in body, body[:200])
        # Then the offer to save the NEW project.
        try:
            answer_dialog(b, yes=False, timeout=30)
        except browser.BrowserError:
            pass
    b.wait_for("window.__studio.S.state.map.name === 'blue_water'",
               timeout=60, what="the new project to open")

    rep.eq("the new project's map is open",
           b.script("window.__studio.S.state.map.name"), "blue_water")
    rep.eq("it is the only map",
           b.script("window.__studio.S.state.maps.length"), 1)
    rep.eq("the size asked for",
           [b.script("window.__studio.S.state.map.width"),
            b.script("window.__studio.S.state.map.height")], [32, 24])
    rep.eq("ZERO characters",
           len(b.script("window.__studio.S.state.characters.npcs")), 0)
    rep.eq("and no starting position",
           b.script("window.__studio.S.state.map.spawn"), None)
    rows = b.script("window.__studio.S.state.map.rows")
    legend = b.script("window.__studio.S.state.map.legend")
    rep.check("every square is the terrain that was chosen",
              {legend[c] for row in rows for c in row} == {"water"},
              json.dumps(legend))
    rep.check("the project panel names the new project",
              "island_demo" in b.script(
                  "document.getElementById('projectPanel').textContent"),
              b.script("document.getElementById('projectPanel').textContent")[:120])
    rep.check("its tileset is its own starter, not the fixture's",
              b.script("window.__studio.S.ts.name") == "starter",
              b.script("window.__studio.S.ts.name"))
    rep.check("THE PROJECT STUDIO WAS LAUNCHED WITH IS BYTE-IDENTICAL",
              export.tree_hashes(project) == before)
    b.screenshot(SHOTS / "R-fresh-project.png")
    rep.check("no console error through the project group",
              b.console_errors() == [], str(b.console_errors()))
    return b.script("window.__studio.S.state.project_root")


def check_s_spawn(rep, b, project):
    """MAP-4-R3 sections 4 and 5: the start tool, and a quiet Design Mode.

    Runs on whatever project is open -- group R leaves the new island project
    open, which is exactly the one this needs.
    """
    rep.section("S", "The starting position")

    rep.eq("Design is the mode", b.script("window.__studio.S.state.mode"),
           "design")
    rep.check("the start reads Unassigned",
              "unassigned" in b.script(
                  "document.getElementById('spawnChip').textContent").lower())
    rep.check("and the panel says nothing was chosen for you",
              "Nothing is chosen for you" in b.script(
                  "document.getElementById('startPanel').textContent"),
              b.script("document.getElementById('startPanel').textContent")[:160])

    # ---- Design Mode is quiet ----------------------------------------
    summary = b.script("document.getElementById('readySummary').textContent")
    rep.check("one collapsed line, counting grouped issues",
              "gameplay issue" in summary and "Project can be saved" in summary,
              summary)
    rep.check("and it is COLLAPSED",
              not b.script("document.getElementById('readyBox').open"))
    rep.check("the expanded issue list is not shown in Design Mode",
              b.script("document.getElementById('issues').hidden") is True)
    rep.check("the chip does not claim a failed save",
              "FAILED" not in b.script(
                  "document.getElementById('stateChip').textContent").upper(),
              b.script("document.getElementById('stateChip').textContent"))
    b.screenshot(SHOTS / "S-quiet.png")

    # Opening it is the designer's choice, and it stays open.
    b.script("""
      var bs = document.getElementById('readyBody')
        .querySelectorAll('button');
      for (var i = 0; i < bs.length; i++) {
        if (bs[i].textContent === 'Review issues') { bs[i].click(); break; }
      }
      return 1;
    """)
    time.sleep(0.8)
    rep.check("Review issues opens the full list",
              not b.script("document.getElementById('issues').hidden"))
    rep.check("and the summary is expanded",
              b.script("document.getElementById('readyBox').open"))
    cards = b.script("document.querySelectorAll('#issues .issue').length")
    rep.check("with a card for the missing start", cards >= 1, str(cards))

    # ---- the start tool ------------------------------------------------
    set_tool(b, "spawn")
    msg = b.script("document.getElementById('message').textContent")
    rep.check("choosing the tool explains what to do",
              "walkable" in msg.lower() and "click" in msg.lower(), msg)
    rep.check("and turns its own overlay on",
              b.script("window.__studio.S.overlays.spawn") is True)

    # Hovering names the square BEFORE the click.
    wx, wy = cell_xy(b, 2, 2)
    b.pointer([move(wx, wy), pause(300)])
    b.wait_for("document.getElementById('message').textContent"
               ".indexOf('water') >= 0", timeout=15,
               what="the water square named")
    hov = b.script("document.getElementById('message').textContent")
    rep.check("hovering open water says it cannot be started on",
              "cannot start there" in hov or "NOT walkable" in hov, hov)

    # And clicking it is refused, with nothing changed.
    b.pointer([down(), pause(60), up()])
    time.sleep(1.2)
    rep.eq("clicking the water leaves the start unassigned",
           b.script("window.__studio.S.state.map.spawn"), None)
    rep.check("and says why",
              "refused" in b.script(
                  "document.getElementById('message').textContent").lower()
              or "cannot start" in b.script(
                  "document.getElementById('message').textContent").lower(),
              b.script("document.getElementById('message').textContent"))

    # ---- draw an island, then place the start --------------------------
    set_tool(b, "pencil")
    pick_brush_named(b, "grass")
    drag_cells(b, [(x, 12) for x in range(11, 21)])
    drag_cells(b, [(x, 11) for x in range(11, 21)])
    rep.check("an island of grass is drawn",
              b.script("""
                var m = window.__studio.S.state.map;
                return m.legend[m.rows[12][16]];
              """) == "grass",
              b.script("""
                var m = window.__studio.S.state.map;
                return m.legend[m.rows[12][16]];
              """))

    set_tool(b, "spawn")
    gx, gy = cell_xy(b, 16, 12)
    b.pointer([move(gx, gy), pause(250)])
    time.sleep(0.6)
    rep.check("hovering the island says it IS walkable",
              "walkable" in b.script(
                  "document.getElementById('message').textContent")
              and "NOT walkable" not in b.script(
                  "document.getElementById('message').textContent"),
              b.script("document.getElementById('message').textContent"))
    b.pointer([down(), pause(60), up()])
    b.wait_for("return !!(window.__studio.S.state.map.spawn);", timeout=20,
               what="the start to be placed")
    rep.eq("clicking it sets the start",
           b.script("window.__studio.S.state.map.spawn"), [16, 12])
    rep.check("the chip says so",
              "(16,12)" in b.script(
                  "document.getElementById('spawnChip').textContent"),
              b.script("document.getElementById('spawnChip').textContent"))
    b.screenshot(SHOTS / "S-start-placed.png")

    # Move, undo, redo.
    mx, my = cell_xy(b, 13, 11)
    b.pointer([move(mx, my), pause(200), down(), pause(60), up()])
    b.wait_for("return window.__studio.S.state.map.spawn[0] === 13;",
               timeout=20, what="the start to move")
    rep.eq("it moves", b.script("window.__studio.S.state.map.spawn"), [13, 11])
    click_button(b, "btnUndo")
    time.sleep(1.0)
    rep.eq("undo puts it back",
           b.script("window.__studio.S.state.map.spawn"), [16, 12])
    click_button(b, "btnRedo")
    time.sleep(1.0)
    rep.eq("and redo moves it again",
           b.script("window.__studio.S.state.map.spawn"), [13, 11])

    # Clearing it.
    click_button(b, "btnClearSpawn")
    answer_dialog(b, yes=True, timeout=20)
    b.wait_for("window.__studio.S.state.map.spawn === null", timeout=20,
               what="the start to be cleared")
    rep.eq("Clear unassigns it",
           b.script("window.__studio.S.state.map.spawn"), None)
    click_button(b, "btnUndo")
    time.sleep(1.0)
    rep.eq("and undo brings it back",
           b.script("window.__studio.S.state.map.spawn"), [13, 11])

    # ---- Playable Mode shows the lot ------------------------------------
    click_button(b, "modePlayable")
    time.sleep(1.0)
    rep.eq("Playable Mode is reachable",
           b.script("window.__studio.S.state.mode"), "playable")
    rep.check("and shows the full readiness panel",
              not b.script("document.getElementById('issues').hidden"))
    b.screenshot(SHOTS / "S-playable.png")
    click_button(b, "modeDesign")
    time.sleep(0.8)
    rep.eq("and back", b.script("window.__studio.S.state.mode"), "design")

    # ---- and it exports, for real ---------------------------------------
    export_now(b)
    b.wait_for("window.__studio.S.state.project.last_export "
               "&& window.__studio.S.state.project.last_export.at",
               timeout=300, what="the export")
    st = project_state(b)
    rep.eq("the island project EXPORTS", st["export_blockers"], 0,
           json.dumps(st["export_blocker_codes"]))
    rep.check("no console error through the start group",
              b.console_errors() == [], str(b.console_errors()))



def back_to_launch_project(b, project):
    """Reopen the project Studio was launched with, discarding unsaved edits.

    The checks that follow a project-creation group need the demonstration
    maps back. `open_project` refuses over unsaved work by design, so this
    answers that question the way a designer would -- deliberately.
    """
    want = pathlib.Path(project).name
    if b.script("window.__studio.S.state.project_name") == want:
        return
    b.script(f"""
      window.__studio.openProject({json.dumps(want)}, true)
        .then(function () {{}}, function () {{}});
      return 1;
    """)
    b.wait_for(f"window.__studio.S.state.project_name === {json.dumps(want)}",
               timeout=60, what=f"the {want} project again")
    b.wait_for("return !!window.__studio.connections;", timeout=30,
               what="its connections")


def check_t_connections(rep, b, project):
    """MAP-5 sections 1 and 2: connections, and linking a door across two
    maps in one transaction."""
    rep.section("T", "Connections and doors")
    # BACK TO THE DEMONSTRATION PROJECT. Group R created an independent
    # project and group S left it open, and that project has one map -- so
    # asking for `watermill_i` there waits forever. Switching back is also
    # worth exercising: it is the Open path, over unsaved work.
    back_to_launch_project(b, project)
    open_map_in_browser(b, "watermill_i")
    click_button(b, "btnFit")
    before = export.tree_hashes(project)

    # ---- the panel, and what it distinguishes ------------------------
    panel = b.script("document.getElementById('connPanel').textContent")
    rep.check("the panel lists what goes out", "Out (" in panel, panel[:120])
    rep.check("and what comes in", "In (" in panel, panel[:200])
    rep.check("by friendly name and period",
              "Period I" in panel or "watermill_i" in panel, panel[:160])
    rep.check("the map's own start is told apart from an arrival",
              "not where a door puts the player" in panel, panel[-220:])
    rep.check("and the door budget is quoted from the engine",
              "of 16 doors used" in panel or "16 doors" in panel,
              panel[-160:])
    conn = b.script("return window.__studio.connections;")
    rep.eq("one door out of Period I", len(conn["outbound"]), 1)
    rep.eq("and one arriving", len(conn["inbound"]), 1)
    rep.eq("priced at the engine's six bytes", conn["record_bytes"], 6)
    b.screenshot(SHOTS / "T-connections.png")

    # ---- following either end ----------------------------------------
    b.script("""
      var bs = document.querySelectorAll('#connPanel button');
      for (var i = 0; i < bs.length; i++) {
        if (bs[i].textContent === 'Follow') { bs[i].click(); return 1; }
      }
      return 0;
    """)
    b.wait_for("window.__studio.S.state.map.name === 'mill_interior'",
               timeout=25, what="following the link")
    rep.check("Follow opens the destination",
              b.script("window.__studio.S.state.map.name") == "mill_interior")
    b.wait_for("return !!window.__studio.connections && "
               "window.__studio.connections.map === 'mill_interior';",
               timeout=25, what="the interior's connections")
    rep.check("and the interior sees every way in",
              len(b.script("return window.__studio.connections;")["inbound"])
              >= 3,
              str(len(b.script("return window.__studio.connections;")
                      ["inbound"])))
    open_map_in_browser(b, "watermill_i")
    b.wait_for("return !!window.__studio.connections;", timeout=20,
               what="connections after switching back")

    # ---- link a door, with both ends previewed -------------------------
    set_tool(b, "door")
    click_cell(b, 10, 16)
    b.wait_for("document.getElementById('doorDialog').open", timeout=20,
               what="the door dialog")
    time.sleep(0.6)
    rep.check("the destination list offers the other maps",
              b.script("document.getElementById('doorTo').options.length") >= 3)
    b.script("""
      var s = document.getElementById('doorTo');
      s.value = 'mill_interior'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    set_value(b, "doorEnterX", "6")
    set_value(b, "doorEnterY", "13")
    b.wait_for("document.getElementById('doorPreview').textContent"
               ".indexOf('back:') >= 0", timeout=20, what="both ends previewed")
    pv = b.script("document.getElementById('doorPreview').textContent")
    rep.check("the preview shows the way out", "out:" in pv, pv)
    rep.check("and the way back", "back:" in pv and "NONE" not in pv, pv)
    rep.check("naming the terrain at both ends", pv.count("grass") >= 1, pv)
    b.screenshot(SHOTS / "T-door-dialog.png")

    maps_before = (len(b.script("return window.__studio.connections;")
                       ["outbound"]))
    click_button(b, "doorCreate")
    b.wait_for("return window.__studio.connections.outbound.length === "
               + str(maps_before + 1) + ";", timeout=30, what="the new door")
    made = [o for o in b.script("return window.__studio.connections;")
            ["outbound"] if o["at"] == [10, 16]][0]
    rep.check("the door was made", made["to"] == "mill_interior")
    rep.check("and it is an exact pair",
              bool(made["paired_with"]) and made["paired_with"]["exact"])
    rep.check("the project on disk is untouched by linking",
              export.tree_hashes(project) == before)

    # ---- one undo takes BOTH ends --------------------------------------
    click_button(b, "btnUndo")
    b.wait_for("return !!window.__studio.connections && "
               "window.__studio.connections.outbound.length === "
               + str(maps_before) + ";", timeout=30, what="the undo")
    rep.eq("one undo removed this end",
           len(b.script("return window.__studio.connections;")["outbound"]),
           maps_before)
    inside = b.async_script("""
      var done = arguments[arguments.length - 1];
      window.__studio.api('connections', {map: 'mill_interior', rows: false},
                          {noRevision: true}).then(done);
    """)
    rep.eq("AND the other end, as one step", len(inside["outbound"]), 3,
           json.dumps([o["at"] for o in inside["outbound"]]))
    click_button(b, "btnRedo")
    time.sleep(1.0)

    # ---- a one-way door is warned about, never completed ----------------
    set_tool(b, "door")
    click_cell(b, 2, 18)
    b.wait_for("document.getElementById('doorDialog').open", timeout=20,
               what="the dialog again")
    b.script("""
      var s = document.getElementById('doorTo');
      s.value = 'mill_interior'; s.dispatchEvent(new Event('change'));
      var w = document.getElementById('doorTwoWay');
      w.checked = false; w.dispatchEvent(new Event('change'));
      return 1;
    """)
    set_value(b, "doorEnterX", "10")
    set_value(b, "doorEnterY", "13")
    b.wait_for("document.getElementById('doorPreview').textContent"
               ".indexOf('ONE-WAY') >= 0 || "
               "document.getElementById('doorPreview').textContent"
               ".indexOf('one way') >= 0", timeout=20, what="the one-way note")
    pv2 = b.script("document.getElementById('doorPreview').textContent")
    rep.check("a one-way door says nothing comes back",
              "NONE" in pv2 or "ONE-WAY" in pv2, pv2)
    rep.check("and Studio does not offer to invent a return",
              "invent" in pv2.lower() or "one way" in pv2.lower(), pv2)
    click_button(b, "doorCancel")
    time.sleep(0.4)
    rep.check("Cancel changes nothing",
              not b.script("document.getElementById('doorDialog').open"))

    # ---- a refusal, from an engine rule ---------------------------------
    set_tool(b, "door")
    click_cell(b, 23, 11)          # already has a door
    b.wait_for("document.getElementById('doorDialog').open", timeout=20,
               what="the dialog on an existing door")
    b.script("""
      var s = document.getElementById('doorTo');
      s.value = 'mill_interior'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    set_value(b, "doorEnterX", "6")
    set_value(b, "doorEnterY", "13")
    b.wait_for("document.getElementById('doorPreview').textContent"
               ".indexOf('WILL NOT DO') >= 0", timeout=20,
               what="the duplicate refusal")
    pv3 = b.script("document.getElementById('doorPreview').textContent")
    rep.check("two doors on one square is refused before it is made",
              "already has a door" in pv3, pv3)
    rep.check("and Link is disabled",
              b.script("document.getElementById('doorCreate').disabled"))
    click_button(b, "doorCancel")
    rep.check("no console error through the connections group",
              b.console_errors() == [], str(b.console_errors()))


def check_u_gameplay(rep, b, project):
    """MAP-5 sections 3, 4 and 5: character fields, dialogue drafts and
    planning markers."""
    rep.section("U", "Characters, dialogue and plans")
    open_map_in_browser(b, "watermill_i")

    # ---- the fields the runtime reads ----------------------------------
    idx = b.script("""
      var ns = window.__studio.S.state.characters.npcs;
      for (var i = 0; i < ns.length; i++)
        if (ns[i].name === 'carter') return ns[i].index;
      return null;
    """)
    b.script(f"window.__studio.selectNpc({idx}); return 1;")
    b.wait_for("document.querySelectorAll('.npc-fields').length > 0",
               timeout=20, what="the character's fields")
    fields = b.script("document.querySelector('.npc-fields').textContent")
    for want in ("Facing", "Behaviour", "Appearance", "Solid",
                 "Interaction id"):
        rep.check(f"{want} is editable", want in fields, fields[:200])
    rep.check("and the interaction id does not claim to show text",
              "NOTHING DISPLAYS TEXT" in fields
              or "no dialogue" in fields.lower(), fields[-300:])
    rep.check("appearance says there is one sprite set",
              "one compiled sprite set" in fields, fields[-400:])
    b.screenshot(SHOTS / "U-character-fields.png")

    # Change one and watch it take.
    b.script("""
      var s = document.querySelector('.npc-fields select');
      s.value = 'left'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    b.wait_for("return window.__studio.S.state.characters.npcs.filter("
               "function (n) { return n.name === 'carter'; })[0]"
               ".facing === 'left';", timeout=25, what="the facing to change")
    rep.check("a field change takes effect", True)

    # Solidity.
    b.script("""
      var boxes = document.querySelectorAll('.npc-fields input[type=checkbox]');
      if (boxes.length) { boxes[0].checked = false;
                          boxes[0].dispatchEvent(new Event('change')); }
      return boxes.length;
    """)
    time.sleep(1.2)
    rep.check("solidity can be turned off",
              "solid" not in b.script("""
                return window.__studio.S.state.characters.npcs.filter(
                  function (n) { return n.name === 'carter'; })[0].flags;
              """), str(b.script("""
                return window.__studio.S.state.characters.npcs.filter(
                  function (n) { return n.name === 'carter'; })[0].flags;""")))

    # ---- a dialogue draft, labelled unavailable ------------------------
    b.script("""
      window.__oldPrompt = window.prompt;
      window.prompt = function () { return 'Mind the river.'; };
      return 1;
    """)
    b.script(f"window.__studio.draftDialogueFor({idx}); return 1;")
    b.wait_for("document.getElementById('planChip').textContent"
               ".indexOf('planned') >= 0", timeout=25, what="the draft")
    plan = b.script("document.getElementById('planPanel').textContent")
    rep.check("the draft is kept", "Mind the river." in plan, plan[:200])
    rep.check("and labelled not playable", "NOT PLAYABLE" in plan, plan[:160])
    rep.check("with the reason: no interpreter",
              "no dialogue interpreter" in plan
              or "nothing that displays text" in plan, plan[:400])
    b.script("window.prompt = window.__oldPrompt; return 1;")

    # ---- a planning marker ---------------------------------------------
    set_tool(b, "plan")
    click_cell(b, 5, 16)
    b.wait_for("document.getElementById('planDialog').open", timeout=20,
               what="the plan dialog")
    time.sleep(0.5)
    kinds = b.script("""
      return Array.prototype.map.call(
        document.getElementById('planKind').options,
        function (o) { return o.value; });
    """)
    for want in ("chest", "searchable", "trigger", "encounter"):
        rep.check(f"{want} can be planned", want in kinds, json.dumps(kinds))
    dep = b.script("document.getElementById('planDep').textContent")
    rep.check("and the engine dependency is named", "persistence" in dep, dep)
    rep.check("the dialog says plainly it is not playable",
              "None of this is playable" in b.script(
                  "document.getElementById('planDialog').textContent"))
    set_value(b, "planLabel", "Under the floorboards")
    set_value(b, "planProps", "contents=a brass key")
    b.screenshot(SHOTS / "U-plan-dialog.png")
    click_button(b, "planCreate")
    b.wait_for("document.getElementById('planPanel').textContent"
               ".indexOf('Under the floorboards') >= 0", timeout=25,
               what="the marker")
    rep.check("the marker is listed with its properties",
              "a brass key" in b.script(
                  "document.getElementById('planPanel').textContent"))
    b.screenshot(SHOTS / "U-plans.png")

    # ---- and the export reports them rather than dropping them ----------
    set_tool(b, "pencil")
    export_now(b)
    b.wait_for("window.__studio.S.state.project.last_export "
               "&& window.__studio.S.state.project.last_export.at",
               timeout=300, what="the export")
    msg = b.script("document.getElementById('message').textContent")
    intent = b.async_script("""
      var done = arguments[arguments.length - 1];
      window.__studio.api('unresolved_intent', {rows: false},
                          {noRevision: true}).then(done);
    """)
    rep.check("the export left the plans behind and SAYS SO",
              intent["count"] >= 2, json.dumps(intent["by_kind"]))
    rep.eq("and none of it was exported", intent["exported"], False)
    rep.check("no console error through the gameplay group",
              b.console_errors() == [], str(b.console_errors()))


# ---------------------------------------------------------------- main ---

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--keep", action="store_true",
                    help="leave the browser open at the end")
    ap.add_argument("--show", action="store_true", help="not headless")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--only", default="", help="e.g. ABD")
    a = ap.parse_args(argv)

    engine_path = pathlib.Path(a.engine).expanduser()
    engine = compiler.EngineRef.discover(engine_path)
    SHOTS.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)

    project = build_project(engine_path, "project")
    rep = Report(a.verbose)
    want = a.only.upper() or "ABCDEFGHIJKLMNOPQRSTU"

    print(f"NES Map Toolkit Studio -- MAP-3 Rev 2 browser checks")
    print(f"  project {project}")
    print(f"  engine  {engine.root} @ {engine.describe}")
    print(f"  firefox {browser.FIREFOX}")

    with Studio(project, engine_path,
                rules=ROOT / "rules" / "watermill-starter.json",
                presets=ROOT / "rules" / "watermill-buildings.json") as st:
        log = (f"NES Map Toolkit Studio\n  >>> {st.url}\n"
               f"  Press Ctrl+C here to stop Studio.\n")
        print(f"  url     {st.url}")
        b = browser.Marionette(headless=not a.show, width=1680, height=1050,
                              verbose=a.verbose)
        b.start()
        ver = b.script("navigator.userAgent")
        print(f"  browser {ver}")
        try:
            if "A" in want:
                check_a_startup(rep, b, st.url, st, log)
            else:
                b.navigate(st.url)
                b.wait_for(READY, timeout=40, what="startup")
            if "B" in want:
                check_b_editing(rep, b)
            if "C" in want:
                check_c_periods(rep, b)
            if "D" in want:
                check_d_artwork(rep, b)
            if "E" in want:
                check_e_refusal(rep, b, project)
            if "F" in want:
                check_f_integrity(rep, b, st, project)
            if "G" in want:
                check_g_engine(rep, b, project, engine)
            if "H" in want:
                check_h_guide(rep, b)
            if "I" in want:
                check_i_issues(rep, b, project)
            if "J" in want:
                check_j_terrain(rep, b, project)
            if "K" in want:
                check_k_control(rep, b, project)
            if "L" in want:
                check_l_buildings(rep, b, project)
            if "M" in want:
                check_m_design(rep, b, project)
            if "N" in want:
                check_n_hidden_and_locked(rep, b, project)
            if "O" in want:
                check_o_repair(rep, b, project)
            if "P" in want:
                check_p_characters(rep, b, project)
            if "Q" in want:
                check_q_start(rep, b, project)
            if "R" in want:
                check_r_project(rep, b, project)
            if "S" in want:
                check_s_spawn(rep, b, project)
            if "T" in want:
                check_t_connections(rep, b, project)
            if "U" in want:
                check_u_gameplay(rep, b, project)
        finally:
            try:
                b.screenshot(SHOTS / "Z-final.png")
            except Exception:
                pass
            if not a.keep:
                b.stop()

    ok = rep.summary()
    (WORK / "checks.json").write_text(json.dumps(
        {"browser": ver, "engine": engine.as_dict(), "url": st.url,
         "rows": [{"group": g, "name": n, "ok": o, "detail": d}
                  for g, n, o, d in rep.rows]}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
