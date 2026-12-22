#!/usr/bin/env python3
"""MAP-5-R1: how long a playtest takes to start, cross and move.

    python3 tools/run_map5r1_timing.py --engine build/engine-m2f6

WHY A SEPARATE TOOL, again. `studio_checks.py` groups V and W assert that the
simulator is CORRECT; this measures how fast it is, and a check that was also a
stopwatch would be a poor version of both.

WHAT IS MEASURED, and where the clock is.

  * LAUNCH -- `performance.now()` from the call to `launch()` until the run
    exists and its first frame has been drawn. It includes the snapshot fetch
    of every live map, which is the part that grows with a project.
  * TRANSITION -- from the frame a step completes on a door until the player
    is standing on the destination's arrival square. The simulator does this
    without a fetch, which is the whole reason the snapshot is taken at once.
  * EXIT -- from `exit()` until the editor is back on its own map, tool and
    scroll position.
  * MOVEMENT -- the rate itself, taken with the simulator's manual frame clock
    so the figure is the SIMULATED rate and not a measurement of this host's
    frame scheduling. The engine moves the player one pixel per NTSC frame;
    60.0988 px/s is the number to match, and 120.2 px/s running.

THE BUDGETS, stated before the numbers. A playtest is a gesture with a visible
result, so it gets the ordinary direct-manipulation thresholds: 100 ms feels
instant, 250 ms is fine for something that shows a result, over 1,000 ms needs
progress reporting this build does not have.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                              # noqa: E402
import studio_checks as C                                   # noqa: E402
from nesmap import compiler, export                         # noqa: E402
from nesmap.studio import server as server_mod              # noqa: E402

OUT = ROOT / "evidence" / "map5r1"
NTSC_FPS = 60.0988
WALK_PPS = NTSC_FPS
RUN_PPS = NTSC_FPS * 2
INSTANT, ACCEPTABLE, DEFECT = 100.0, 250.0, 1000.0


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--repeats", type=int, default=12)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    engine_path = pathlib.Path(a.engine).expanduser()
    if not engine_path.is_absolute():
        engine_path = ROOT / engine_path
    engine = compiler.EngineRef.discover(engine_path)
    OUT.mkdir(parents=True, exist_ok=True)

    project = C.build_project(engine_path, "timing")
    srv, studio, url = server_mod.build(
        project, engine_path, draft_root=C.WORK / "timing-drafts")
    studio.session.load_rules(ROOT / "rules" / "watermill-starter.json")
    studio.session.load_presets(ROOT / "rules" / "watermill-buildings.json")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    b = browser.Marionette(headless=not a.show, width=1680, height=1050)
    b.start()
    figures = {}
    try:
        print(f"  url     {url}")
        print(f"  browser {b.script('navigator.userAgent')}")
        b.navigate(url)
        b.wait_for(C.READY, timeout=40, what="startup")
        C.open_map_in_browser(b, "watermill_i")
        figures = measure_all(b, a.repeats)
    finally:
        b.stop()
        srv.shutdown()
        srv.server_close()

    report = {
        "engine": engine.as_dict(),
        "project": str(project),
        "maps_in_snapshot": figures.pop("maps", None),
        "budgets_ms": {"instant": INSTANT, "acceptable": ACCEPTABLE,
                       "defect": DEFECT},
        "expected_px_per_second": {"walk": round(WALK_PPS, 4),
                                   "run": round(RUN_PPS, 4)},
        "figures": figures,
    }
    (OUT / "timing.json").write_text(json.dumps(report, indent=2) + "\n")

    print("\n  what                         n   min    p50    p95    max   "
          "verdict")
    for name, f in figures.items():
        if "p95" not in f:
            continue
        print(f"  {name:<26} {f['n']:>3} {f['min']:>6} {f['p50']:>6} "
              f"{f['p95']:>6} {f['max']:>6}   {verdict(f['p95'])}")
    for name, f in figures.items():
        if "p95" in f:
            continue
        print(f"\n  {name}: {json.dumps(f)}")
    print(f"\n  written to {OUT / 'timing.json'}")
    worst = max((f["p95"] for f in figures.values() if "p95" in f),
                default=0.0)
    return 0 if worst <= DEFECT else 1


def measure_all(b, repeats):
    out = {}

    # ---- launch: the call, the snapshot of every map, and the first frame --
    samples = []
    for _ in range(repeats):
        ms = b.async_script("""
          var done = arguments[arguments.length - 1];
          var t0 = performance.now();
          window.__playtest.launch({map: 'watermill_i', cell: [3, 12],
                                    startKind: 'picked'}).then(function () {
            requestAnimationFrame(function () { done(performance.now() - t0); });
          }, function (e) { done(null); });
        """, timeout=60000)
        if ms is None:
            raise AssertionError("a launch failed while being timed")
        samples.append(float(ms))
        out["maps"] = C.pt(b, "Object.keys(P.snapshot.maps).length")
        C.pt_exit(b)
    out["launch (snapshot + first frame)"] = summarise(samples)

    # ---- exit: back to the editor's own map, tool and scroll --------------
    samples = []
    for _ in range(repeats):
        C.pt_launch(b, map="watermill_i", cell=[3, 12], startKind="picked")
        ms = b.async_script("""
          var done = arguments[arguments.length - 1];
          var t0 = performance.now();
          Promise.resolve(window.__playtest.exit('timing')).then(function () {
            done(performance.now() - t0);
          }, function () { done(null); });
        """, timeout=60000)
        if ms is None:
            raise AssertionError("an exit failed while being timed")
        samples.append(float(ms))
    out["exit (editor restored)"] = summarise(samples)

    # ---- a transition, measured in the page -------------------------------
    # The step onto the door is driven by the manual frame clock, so the
    # figure is the simulator's own work and not this host's frame interval.
    samples = []
    for _ in range(repeats):
        C.pt_launch(b, map="watermill_i", cell=[23, 12], startKind="picked")
        ms = b.script("""
          var P = window.__playtest, R = P.run;
          P.press('ArrowUp');
          P.advance(1);                       /* the turn */
          var t0 = performance.now(), guard = 0;
          while (P.run.map === 'watermill_i' && guard++ < 4000) P.advance(4);
          var ms = performance.now() - t0;
          P.release('ArrowUp');
          P.advance(null);
          return (P.run.map === 'mill_interior') ? ms : null;
        """)
        if ms is None:
            raise AssertionError("a transition failed while being timed")
        samples.append(float(ms))
        C.pt_exit(b)
    out["transition (one step onto a door)"] = summarise(samples)

    # ---- the movement rate itself -----------------------------------------
    # ON A STRETCH THE SIMULATOR ITSELF SAYS IS CLEAR. A wall partway through
    # would be measured as a slow walk, which is the kind of figure that
    # survives a report and should not.
    C.pt_launch(b, map="watermill_i", cell=[3, 12], startKind="picked")
    stretch = C.clear_stretch(b, 10)
    if not stretch:
        raise AssertionError("no clear stretch to measure movement on")
    C.pt_exit(b)
    key = {"up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft",
           "right": "ArrowRight"}[stretch["dir"]]
    print(f"  stretch {stretch['cell']} heading {stretch['dir']}")

    rates = {}
    for label, mult in (("walk", 1), ("run", 2)):
        C.pt_launch(b, map="watermill_i", cell=stretch["cell"],
                    startKind="picked")
        got = b.script(f"""
          var P = window.__playtest;
          P.advance(0);
          if ({mult} === 2) P.press('Shift');
          P.press({json.dumps(key)});
          P.advance(8);                         /* the turn */
          var x0 = P.run.px, y0 = P.run.py, ms = 0;
          for (var i = 0; i < 125; i++) {{ P.advance(8); ms += 8; }}
          var moved = Math.abs(P.run.px - x0) + Math.abs(P.run.py - y0);
          P.release({json.dumps(key)});
          if ({mult} === 2) P.release('Shift');
          P.advance(null);
          return {{px: moved, ms: ms}};
        """)
        pps = got["px"] / (got["ms"] / 1000.0)
        want = WALK_PPS * mult
        rates[label] = {
            "pixels": round(got["px"], 3),
            "simulated_ms": got["ms"],
            "px_per_second": round(pps, 3),
            "expected_px_per_second": round(want, 3),
            "error_percent": round(abs(pps - want) / want * 100.0, 3),
        }
        C.pt_exit(b)
    out["movement rate (simulated clock)"] = rates

    # ---- and the same distance at three different frame lengths ------------
    per_frame = {}
    for dt in (4, 16, 33):
        C.pt_launch(b, map="watermill_i", cell=stretch["cell"],
                    startKind="picked")
        got = b.script(f"""
          var P = window.__playtest;
          P.advance(0);
          P.press({json.dumps(key)});
          P.advance({dt});
          var x0 = P.run.px, y0 = P.run.py, n = Math.round(400 / {dt});
          for (var i = 0; i < n; i++) P.advance({dt});
          var moved = Math.abs(P.run.px - x0) + Math.abs(P.run.py - y0);
          P.release({json.dumps(key)});
          P.advance(null);
          return {{px: moved, ms: n * {dt}}};
        """)
        per_frame[f"{dt}ms frames"] = {
            "pixels": round(got["px"], 3),
            "simulated_ms": got["ms"],
            "px_per_second": round(got["px"] / (got["ms"] / 1000.0), 3),
        }
        C.pt_exit(b)
    out["same walk at three frame rates"] = per_frame
    return out


if __name__ == "__main__":
    raise SystemExit(main())
