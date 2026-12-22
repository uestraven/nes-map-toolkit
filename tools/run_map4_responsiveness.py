#!/usr/bin/env python3
"""MAP-4 check G: Studio's responsiveness, measured rather than felt.

    python3 tools/run_map4_responsiveness.py --engine build/engine-m2f6

WHY A SEPARATE TOOL. `studio_checks.py` asserts that things are TRUE; this
measures how long they take, and the two want opposite things from a run --
assertions want a fixed scenario, timings want repetition and percentiles. A
check that was also a stopwatch would be a poor version of both.

WHAT IS MEASURED, and where the clock is. Every figure below is taken INSIDE
THE PAGE with `performance.now()`, around the same calls a gesture makes, so
no part of the harness's own round trip is counted as the editor's. Three
kinds of thing are timed:

  * a REDRAW -- `drawMap()`, synchronous, which is what dominates on a big map;
  * a ROUND TRIP -- press to answer, which is what a stroke waits for;
  * a WHOLE GESTURE -- press, every intermediate preview, and the commit.

THE BUDGETS, stated before the numbers so they cannot be fitted to them. They
are the ordinary direct-manipulation thresholds, not something invented here:

  * p95 <= 100 ms  -- feels instant; no feedback needed beyond the preview
  * p95 <= 250 ms  -- acceptable for a gesture that shows a preview while it
                      works, which every automated brush does
  * p95 >  1000 ms -- a defect: a gesture that long needs progress reporting
                      and this build has none

ON THE 255x128 MAP. The MAP-4 report said it had not been tried. It CANNOT BE
TRIED: 255x128 encodes to 23 + 2*128 + 255*128 = 32,919 bytes and the whole
RESMAP bank is 8,192, so a map that shape cannot exist in this engine at all.
What can exist is measured instead -- the WIDEST and the TALLEST single maps
that fit the bank, computed from the engine's own limits rather than guessed.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import statistics
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                              # noqa: E402
from browser import down, move, pause, up                   # noqa: E402
from nesmap import (capacity, compiler, engineio, export,    # noqa: E402
                    project as project_mod)
from nesmap.studio import server as server_mod              # noqa: E402

OUT = ROOT / "evidence" / "map4-responsiveness"
READY = "!!window.__studioReady"

#: How many times each measurement is repeated. Enough for a p95 that means
#: something without making the run take all afternoon.
REPEATS = 20

INSTANT, ACCEPTABLE, DEFECT = 100.0, 250.0, 1000.0


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def legal(limits, bank, w, h):
    """Is a LONE map of this size legal? EVERY applicable constraint.

    There are five and the first version of this tool checked two, which is
    how it proposed 61x128. They are, all of them from the engine's own
    configuration and none of them written in here:

      * `max_map_width_metatiles`
      * `max_map_height_metatiles`           -- was the literal 128
      * `max_map_encoded_bytes`, PER MAP     -- was not checked at all
      * the aggregate bank, map-table entries included
      * and at least one screen, or the engine cannot show it

    `project.size_guidance` is the function that answers this for a real
    project with other maps already in it; this one is the same question for a
    map that would be alone, and it calls that function so the two cannot
    drift. `existing_bytes=0` is what "alone" means.
    """
    g = project_mod.size_guidance(w, h, limits, bank, existing_bytes=0)
    return g["ok"], g


def biggest_that_fits(limits, bank, *, by):
    """The widest, or tallest, LEGAL lone map -- and the biggest such.

    `by="width"` takes the greatest legal width, then the greatest legal height
    at that width; `by="height"` the other way round. Searched downward from
    the configured maximum rather than computed in closed form, because the
    constraint set is the engine's and may grow another term.
    """
    w_max = int(limits.get("max_map_width_metatiles", 255))
    h_max = int(limits.get("max_map_height_metatiles", 128))
    first_max, second_max = (w_max, h_max) if by == "width" else (h_max, w_max)
    for first in range(first_max, 0, -1):
        for second in range(second_max, 0, -1):
            w, h = (first, second) if by == "width" else (second, first)
            ok, _ = legal(limits, bank, w, h)
            if ok:
                return (w, h)
    return None


def lone_map_project(source, out, name, width, height, terrain="grass"):
    """A project holding ONE map of the given size, and nothing else.

    The fixture's four maps already occupy 2,930 of the 8,192-byte bank, so a
    map near the bank limit cannot be ADDED to it -- the biggest map that fits
    is only meaningful on its own. The tileset, the artwork and the borrowed
    resources are the fixture's; only the map list is replaced.
    """
    if out.exists():
        shutil.rmtree(out)
    export.materialize(source, out)
    for existing in (out / "maps").glob("*.json"):
        existing.unlink()
    ts = engineio.load_tileset(engineio.resource_root_tileset(out))
    # THE SAME FUNCTION STUDIO USES. A hand-rolled record here was missing the
    # `palette` field, which the validator requires -- and because it was
    # hand-rolled it hid the same omission in `project.new_map`, so every map
    # Studio created was unexportable and this tool could not have noticed.
    fill = next(mt for mt in ts["metatiles"] if mt["name"] == terrain)
    # A START IS PLACED HERE, and only here. A map Studio creates has none by
    # design -- see `project.new_map` -- but this fixture exists to be put
    # through the real compiler, and a map with no start is correctly refused.
    # The tool chooses the coordinate because the tool is the author.
    record = project_mod.new_map(
        name, width, height, terrain, tileset_name=ts.get("name"), map_id=0,
        palette=int(fill.get("palette", 0)), spawn=[1, 1])
    engineio.save_map(record, out / "maps" / f"{name}.json")
    return out


def measure(b, body, repeats=REPEATS, args=None, raw=False):
    """Run a timed body `repeats` times in the page, returning milliseconds.

    The body is JS that calls `done(ms)`. Timing happens in the page, so the
    harness's own WebDriver round trip is not in the figure.
    """
    out = []
    for _ in range(repeats):
        ms = b.async_script(body, args or [], timeout=120000)
        if ms is None:
            raise AssertionError("a measurement returned nothing")
        out.append(ms if raw else float(ms))
    return out


def summarise(samples):
    s = sorted(samples)
    return {
        "n": len(s),
        "min": round(s[0], 2),
        "p50": round(statistics.median(s), 2),
        "p95": round(s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))], 2),
        "max": round(s[-1], 2),
    }


def verdict(p95):
    if p95 <= INSTANT:
        return "instant"
    if p95 <= ACCEPTABLE:
        return "acceptable"
    if p95 <= DEFECT:
        return "slow"
    return "DEFECT"


# --------------------------------------------------------- the measurements

REDRAW = """
  var done = arguments[arguments.length - 1];
  var t = performance.now();
  window.__studio.drawMap();
  done(performance.now() - t);
"""

ROUND_TRIP = """
  var done = arguments[arguments.length - 1];
  var route = arguments[0], body = arguments[1];
  var t = performance.now();
  window.__studio.api(route, body).then(function () {
    done(performance.now() - t);
  }, function () { done(-1); });
"""

#: A whole terrain gesture: the press, every intermediate preview as the drag
#: grows, and nothing committed. This is the one a designer feels.
TERRAIN_DRAG = """
  var done = arguments[arguments.length - 1];
  var family = arguments[0], cells = arguments[1];
  var S = window.__studio.S;
  var t = performance.now();
  var chain = Promise.resolve();
  for (var i = 1; i <= cells.length; i++) {
    (function (n) {
      chain = chain.then(function () {
        return window.__studio.previewTerrain(cells.slice(0, n));
      });
    })(i);
  }
  chain.then(function () { done(performance.now() - t); },
             function () { done(-1); });
"""

#: And the per-move latency inside such a drag, which is what decides whether
#: the ghost keeps up with the pointer.
TERRAIN_MOVE = """
  var done = arguments[arguments.length - 1];
  var cells = arguments[0];
  var t = performance.now();
  window.__studio.previewTerrain(cells).then(function () {
    done(performance.now() - t);
  }, function () { done(-1); });
"""

SNAPSHOT = """
  var done = arguments[arguments.length - 1];
  var rows = arguments[0];
  var t = performance.now();
  fetch('/api/state', {method: 'POST',
    headers: {'Content-Type': 'application/json',
              'X-Studio-Token': window.STUDIO_TOKEN},
    body: JSON.stringify({rows: rows})})
    .then(function (r) { return r.text(); })
    .then(function (text) {
      done([performance.now() - t, text.length]);
    }, function () { done([-1, 0]); });
"""


def measure_project(b, url, label, width, height, terrain_family="river"):
    """Every figure for one project, with the browser already started."""
    rows = []

    def add(name, samples, note="", moves=1):
        """`moves` > 1 means the figure is a SUM of that many pointer moves.

        Judging a twelve-move drag against a one-interaction budget would call
        every long gesture slow for being long. What has to be instant is each
        move, so the verdict is taken on the amortised figure and the row says
        so.
        """
        bad = [s for s in samples if s < 0]
        if bad:
            raise AssertionError(f"{name}: {len(bad)} call(s) failed")
        s = summarise(samples)
        s["name"] = name
        s["moves"] = moves
        s["per_move_p95"] = round(s["p95"] / moves, 2)
        s["verdict"] = verdict(s["p95"] / moves)
        if moves > 1:
            note = (note + "; " if note else "") + \
                   f"{moves} moves, {s['per_move_p95']} ms each at p95"
        s["note"] = note
        rows.append(s)
        print(f"  {name:<44} p50 {s['p50']:>8.1f}  p95 {s['p95']:>8.1f}  "
              f"max {s['max']:>8.1f}  {s['verdict']}")
        return s

    # ---- startup, which is measured once by definition ----------------
    t0 = time.time()
    b.navigate(url)
    b.wait_for(READY, timeout=120, what=f"{label} startup")
    startup = (time.time() - t0) * 1000.0
    print(f"  {'startup (navigate to ready, wall clock)':<44} "
          f"{startup:>8.1f} ms")
    rows.append({"name": "startup (navigate to ready)", "n": 1,
                 "min": round(startup, 2), "p50": round(startup, 2),
                 "p95": round(startup, 2), "max": round(startup, 2),
                 "verdict": "n/a -- once per session", "moves": 1,
                 "per_move_p95": round(startup, 2), "note": "wall clock"})

    size = b.script("return [window.__studio.S.state.map.width, "
                    "window.__studio.S.state.map.height];")
    assert size == [width, height], f"{label}: opened {size}, wanted " \
                                    f"{[width, height]}"

    # ---- redraws ------------------------------------------------------
    b.script("window.__studio.S.zoom = 1; return 1;")
    add("redraw at 1x (drawMap)", measure(b, REDRAW))
    b.script("window.__studio.S.zoom = 2; return 1;")
    add("redraw at 2x (drawMap)", measure(b, REDRAW))

    # ---- the manual tools ---------------------------------------------
    add("pencil: one cell, press to answer",
        measure(b, ROUND_TRIP, args=["stroke", {"points": [[2, 2]],
                                                "rows": False}]))
    line = [[x, 3] for x in range(2, 18)]
    add("pencil: a 16-cell drag, press to answer",
        measure(b, ROUND_TRIP, args=["stroke", {"points": line,
                                                "rows": False}]))
    add("fill: a 12x8 region, press to answer",
        measure(b, ROUND_TRIP, args=["rectangle", {
            "a": [4, 6], "b": [15, 13], "filled": True, "rows": False}]),
        "the biggest manual gesture there is")

    # ---- the automated brushes ----------------------------------------
    bend = [[6 + i, 6 + (i % 3)] for i in range(12)]
    add("terrain preview: ONE pointer move",
        measure(b, TERRAIN_MOVE, args=[bend]),
        "the ghost keeping up with the pointer")
    add("terrain gesture: a 12-cell drag, every preview",
        measure(b, TERRAIN_DRAG, repeats=max(5, REPEATS // 4),
                args=[terrain_family, bend]),
        "press, 12 previews, nothing committed", moves=len(bend))
    add("terrain apply: the same 12 cells",
        measure(b, ROUND_TRIP, repeats=max(5, REPEATS // 4),
                args=["terrain_apply", {"family": terrain_family,
                                        "cells": bend, "rows": False}]))
    add("building preview: a 5x4 cottage",
        measure(b, ROUND_TRIP, args=["building_preview", {
            "preset": "cottage", "at": [3, 3], "width": 5, "height": 4,
            "door_side": "south", "rows": False}]))

    # ---- the payload, which is what a big map costs on the wire --------
    with_rows = measure(b, SNAPSHOT, repeats=max(5, REPEATS // 4),
                        args=[True], raw=True)
    without = measure(b, SNAPSHOT, repeats=max(5, REPEATS // 4), args=[False],
                      raw=True)
    add("snapshot WITH rows", [s[0] for s in with_rows],
        f"{with_rows[0][1]:,} bytes")
    add("snapshot without rows", [s[0] for s in without],
        f"{without[0][1]:,} bytes")

    # ---- and the two that are not interactive, for the record ----------
    add("project save (Ctrl+S)",
        measure(b, ROUND_TRIP, repeats=max(3, REPEATS // 6),
                args=["save_project", {"rows": False}]),
        "not interactive: a deliberate act with a chip")

    return rows


def main() -> int:
    global REPEATS
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map4/responsiveness")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--repeats", type=int, default=REPEATS)
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    REPEATS = a.repeats
    engine_path = here(a.engine)
    engine = compiler.EngineRef.discover(engine_path)
    limits, bank = engine.limits(), engine.bank_bytes()
    work = here(a.work)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    OUT.mkdir(parents=True, exist_ok=True)

    wide = biggest_that_fits(limits, bank, by="width")
    tall = biggest_that_fits(limits, bank, by="height")
    #: Sizes retained from the earlier, uncorrected run as stress evidence.
    #: 61x128 is what the two-constraint version of `biggest_that_fits`
    #: proposed; it exceeds the per-map budget and is not a legal map.
    stress = [(61, 128)]
    want = capacity.hypothetical(255, 128)["total"]
    print("NES Map Toolkit Studio -- responsiveness, measured")
    print(f"  engine   {engine.root} @ {engine.describe}")
    print(f"  bank     {bank} bytes")
    print(f"  255x128  would encode to {want} bytes -- "
          f"{want - bank} OVER the whole bank, so it cannot exist")
    print(f"  widest   {wide[0]}x{wide[1]} = "
          f"{capacity.hypothetical(*wide)['total']} bytes")
    print(f"  tallest  {tall[0]}x{tall[1]} = "
          f"{capacity.hypothetical(*tall)['total']} bytes")
    print(f"  per-map  {limits.get('max_map_encoded_bytes')} bytes, SEPARATE "
          f"from the bank -- a map can fit the cartridge and still be refused")
    for sw, sh in stress:
        print(f"  stress   {sw}x{sh} = {capacity.hypothetical(sw, sh)['total']}"
              f" bytes, NOT a legal map; measured as evidence only")
    print(f"  budgets  instant <= {INSTANT:.0f} ms, "
          f"acceptable <= {ACCEPTABLE:.0f} ms, defect > {DEFECT:.0f} ms")
    print(f"  repeats  {REPEATS} per measurement")

    projects = [
        ("the fixture, 32x24", here(a.source), 32, 24, "watermill_i", True),
        (f"the widest LEGAL map, {wide[0]}x{wide[1]}",
         lone_map_project(here(a.source), work / "wide", "wide_plain", *wide),
         wide[0], wide[1], "wide_plain", True),
        (f"the tallest LEGAL map, {tall[0]}x{tall[1]}",
         lone_map_project(here(a.source), work / "tall", "tall_plain", *tall),
         tall[0], tall[1], "tall_plain", True),
    ]
    # RETAINED AS STRESS EVIDENCE, clearly labelled. These sizes are NOT legal
    # maps -- the first exceeds the per-map budget and is what the uncorrected
    # tool wrongly proposed as the tallest that fits. Measuring them is still
    # worth doing: it says how much headroom there is past the legal maximum.
    # They are excluded from the pass/fail verdict and from compiler
    # validation, because the compiler would -- correctly -- refuse them.
    for sw, sh in stress:
        projects.append((
            f"STRESS, not a legal map: {sw}x{sh}",
            lone_map_project(here(a.source), work / f"stress-{sw}x{sh}",
                             "stress_plain", sw, sh),
            sw, sh, "stress_plain", False))

    report = {"engine": engine.as_dict(), "bank_bytes": bank,
              "budgets_ms": {"instant": INSTANT, "acceptable": ACCEPTABLE,
                             "defect": DEFECT},
              "repeats": REPEATS,
              "limits": dict(limits),
              "per_map_budget": limits.get("max_map_encoded_bytes"),
              "widest_legal": list(wide), "tallest_legal": list(tall),
              "stress_sizes": [list(s) for s in stress],
              "map_255x128_encoded_bytes": want,
              "map_255x128_possible": bool(
                  project_mod.size_guidance(255, 128, limits, bank)["ok"]),
              "projects": []}
    rc = 0

    b = browser.Marionette(headless=not a.show, width=1680, height=1050)
    b.start()
    try:
        print(f"  browser  {b.script('navigator.userAgent')}")
        for label, source, w, h, first, is_legal in projects:
            heading(label)
            project = work / f"p-{w}x{h}"
            if source != here(a.source) and source.exists():
                shutil.copytree(source, project, symlinks=True)
            else:
                export.materialize(source, project)
            srv, studio, url = server_mod.build(
                project, engine_path, draft_root=work / "drafts")
            studio.session.load_rules(ROOT / "rules" /
                                      "watermill-starter.json")
            studio.session.load_presets(ROOT / "rules" /
                                        "watermill-buildings.json")
            # THE BRUSHES NEED THEIR MAP TILES before a terrain figure means
            # anything; provisioning is a one-off setup act, not a gesture.
            studio.session.apply_provision()
            studio.session.open_map(first)

            # EVERY FIXTURE IS PUT THROUGH THE ACTUAL COMPILER FIRST. A
            # responsiveness figure measured on a map the engine would refuse
            # is a figure about nothing -- and the previous version of this
            # tool measured a 61x128 map, which the compiler rejects for
            # exceeding the per-map budget. An export has to pass before a
            # single stopwatch starts.
            encoded = capacity.hypothetical(w, h)["total"]
            if is_legal:
                gate = studio.session.export_playable()
                if not gate.get("ok"):
                    print(f"  FIXTURE REFUSED by {gate.get('by')}: "
                          f"{'; '.join(gate.get('errors') or [])[:300]}",
                          file=sys.stderr)
                    rc = 1
                    srv.shutdown()
                    srv.server_close()
                    continue
                print(f"  compiler validation: every gate passed "
                      f"({w}x{h}, {encoded} bytes)")
            else:
                _ok, g = legal(limits, bank, w, h)
                print(f"  NOT A LEGAL MAP ({encoded} bytes): "
                      f"{'; '.join(g['problems'])}")
                print("  measured anyway, as stress evidence; excluded from "
                      "the verdict")
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                rows = measure_project(b, url, label, w, h)
            finally:
                srv.shutdown()
                srv.server_close()
            report["projects"].append({"label": label, "width": w,
                                       "height": h, "legal": is_legal,
                                       "encoded_bytes": encoded,
                                       "rows": rows})
            if is_legal:
                for r in rows:
                    if r["verdict"] == "DEFECT":
                        rc = 1
    finally:
        b.stop()

    (OUT / "responsiveness.json").write_text(engineio.dump_json(report))

    lines = ["# Studio responsiveness, measured", "",
             f"Engine `{engine.describe}`, bank {bank} bytes, "
             f"{REPEATS} repeats per figure, every clock inside the page.", "",
             f"**Five constraints decide whether a map is legal**, all from "
             f"the engine's configuration: the one-screen minimum, "
             f"`max_map_width_metatiles` ({limits.get('max_map_width_metatiles')}), "
             f"`max_map_height_metatiles` ({limits.get('max_map_height_metatiles')}), "
             f"the **per-map** budget `max_map_encoded_bytes` "
             f"({limits.get('max_map_encoded_bytes')}), and the aggregate "
             f"bank ({bank}) including map-table entries. The per-map budget "
             f"is separate from the bank, so a map can fit the cartridge and "
             f"still be refused on its own.", "",
             f"A 255x128 map encodes to **{want} bytes** and cannot exist. "
             f"The widest and tallest LEGAL maps are "
             f"**{wide[0]}x{wide[1]}** ({capacity.hypothetical(*wide)['total']}"
             f" bytes) and **{tall[0]}x{tall[1]}** "
             f"({capacity.hypothetical(*tall)['total']} bytes); each was put "
             f"through the actual compiler before a stopwatch started.", "",
             "Budgets: instant <= 100 ms, acceptable <= 250 ms, "
             "defect > 1000 ms.", ""]
    for p in report["projects"]:
        lines += [f"## {p['label']}", "",
                  (f"{p['encoded_bytes']} encoded bytes. "
                   + ("Compiler validation passed before measuring."
                      if p.get("legal") else
                      "**NOT A LEGAL MAP** — retained as stress evidence "
                      "only, excluded from the verdict and from compiler "
                      "validation.")), "",
                  "| | p50 ms | p95 ms | max ms | verdict | |",
                  "|---|---:|---:|---:|---|---|"]
        for r in p["rows"]:
            lines.append(f"| {r['name']} | {r['p50']} | {r['p95']} | "
                         f"{r['max']} | {r['verdict']} | {r.get('note','')} |")
        lines.append("")
        lines.append("")
    (OUT / "RESPONSIVENESS.md").write_text("\n".join(lines))

    print(f"\nwritten to {OUT}")
    print(f"responsiveness: {'PASS' if rc == 0 else 'OVER BUDGET'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
