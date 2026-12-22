#!/usr/bin/env python3
"""Walk the MAP-5-R1 sample's five-minute route, in a real browser.

    python3 tools/run_map5r1_walkthrough.py --engine build/engine-m2f6

WHY THIS EXISTS. The sample ships with a numbered walkthrough, and a
walkthrough is a promise: press these keys, see these things. This tool keeps
that promise honest by pressing the keys. Every coordinate the README states is
asserted here, so the two cannot drift apart without something going red.

It builds the sample from scratch, launches Studio on it, drives the simulator
with REAL keystrokes, and writes the screenshots the review package cites.
Nothing outside `build/` is touched, and the sample project is hashed before
and after to prove the walk changed nothing.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                                # noqa: E402
import make_map5r1_sample as sample                           # noqa: E402
import studio_checks as C                                     # noqa: E402
from nesmap import compiler, export                           # noqa: E402
from nesmap.studio import server as server_mod                # noqa: E402

SHOTS = ROOT / "build" / "map5r1" / "shots"


class Report:
    def __init__(self):
        self.rows = []

    def check(self, name, ok, detail=""):
        self.rows.append((name, bool(ok), detail))
        print(f"  {'ok  ' if ok else 'FAIL'}  {name}"
              + (f" -- {detail}" if not ok and detail else ""))
        return ok

    def eq(self, name, got, want):
        return self.check(name, got == want, f"got {got!r}, want {want!r}")

    @property
    def failures(self):
        return [r for r in self.rows if not r[1]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--out", default="build/map5r1/sample")
    ap.add_argument("--show", action="store_true", help="not headless")
    a = ap.parse_args()

    engine_path = pathlib.Path(a.engine).expanduser()
    if not engine_path.is_absolute():
        engine_path = ROOT / engine_path
    engine = compiler.EngineRef.discover(engine_path)

    print("=== building the sample " + "=" * 40)
    rc = subprocess.run(
        [sys.executable, str(HERE / "make_map5r1_sample.py"),
         "--engine", str(engine_path), "--out", a.out],
        cwd=str(ROOT), check=False).returncode
    if rc:
        return rc
    project = (ROOT / a.out / "projects" / "thornbury")
    SHOTS.mkdir(parents=True, exist_ok=True)
    before = export.tree_hashes(project)

    rep = Report()
    print("\n=== walking it " + "=" * 48)
    srv, studio, url = server_mod.build(
        project, engine_path, draft_root=ROOT / "build" / "map5r1" / "drafts-walk")
    studio.session.load_rules(ROOT / "rules" / "watermill-starter.json")
    studio.session.load_presets(ROOT / "rules" / "watermill-buildings.json")
    import threading
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    b = browser.Marionette(headless=not a.show, width=1680, height=1050)
    b.start()
    try:
        b.navigate(url)
        b.wait_for(C.READY, timeout=40, what="startup")
        walk(rep, b, project)
    finally:
        try:
            b.screenshot(SHOTS / "zz-final.png")
        except Exception:
            pass
        b.stop()
        srv.shutdown()
        srv.server_close()

    rep.check("THE WALK CHANGED NOTHING IN THE SAMPLE PROJECT",
              export.tree_hashes(project) == before)
    ok = not rep.failures
    (ROOT / "build" / "map5r1" / "walkthrough.json").write_text(json.dumps({
        "project": str(project),
        "engine": engine.as_dict(),
        "url": url,
        "rows": [{"name": n, "ok": o, "detail": d} for n, o, d in rep.rows],
        "result": "PASS" if ok else "FAIL",
    }, indent=2))
    print(f"\n{len(rep.rows) - len(rep.failures)} of {len(rep.rows)} -- "
          f"{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def walk(rep, b, project):
    # ---- 1. press Playtest ----------------------------------------------
    C.open_map_in_browser(b, "thornbury_street")
    C.click_button(b, "btnFit")
    C.click_button(b, "btnPlaytest")
    b.wait_for("return !!window.__playtest.run;", timeout=30,
               what="the playtest")
    time.sleep(0.5)
    rep.eq("1. the run starts on the street's authored square",
           list(C.pt_cell(b)), sample.VILLAGE_START)
    rep.check("   and says it is a Studio preview",
              "STUDIO PREVIEW" in b.script(
                  "document.getElementById('ptBrand').textContent"))
    rep.check("   with the approved character atlas",
              C.pt(b, "P.atlasOk") is True)
    b.screenshot(SHOTS / "01-street.png")

    # ---- 2 and 3. east, north, and in through the door -------------------
    rep.check("2. the player can walk to the cottage door",
              C.go(b, *sample.OUTSIDE), json.dumps(C.pt_at(b)))
    b.screenshot(SHOTS / "02-at-the-door.png")
    inside = C.pt_hold(b, "up", cells=1, timeout=6)
    rep.eq("3. stepping onto the door arrives in the cottage",
           inside["map"], "thornbury_cottage")
    rep.eq("   on the authored arrival square",
           [inside["x"], inside["y"]], sample.ARRIVE_IN)
    rep.eq("   facing the way the door says", inside["facing"], "up")
    rep.eq("   with the arrival square suppressed, so it cannot bounce",
           inside["suppress"],
           f"{sample.ARRIVE_IN[0]},{sample.ARRIVE_IN[1]}")
    b.screenshot(SHOTS / "03-inside.png")

    # ---- 4. the resident, and the exact draft ---------------------------
    rep.check("4. the player can stand beside the resident",
              C.go(b, *sample.STAND_BY), json.dumps(C.pt_at(b)))
    C.pt_hold(b, "up", cells=1, timeout=3)      # face them; they are solid
    rep.eq("   facing them", C.pt_at(b)["facing"], "up")
    C.pt_tap(b, "space")
    b.wait_for("return !!window.__playtest.run.dialogue;", timeout=10,
               what="the resident's line")
    page1 = b.script("document.getElementById('ptDialogue').textContent")
    rep.check("   the draft's first page is exactly as authored",
              sample.LINE.split("|")[0].strip() in page1, page1[:200])
    rep.check("   labelled a DRAFT", "DRAFT" in page1.upper(), page1[:160])
    b.screenshot(SHOTS / "04-the-draft.png")
    C.pt_tap(b, "space")
    time.sleep(0.4)
    page2 = b.script("document.getElementById('ptDialogue').textContent")
    rep.check("   and Space turns to the next page",
              sample.LINE.split("|")[1].strip() in page2, page2[:200])
    while C.pt(b, "!!(P.run && P.run.dialogue)"):
        C.pt_tap(b, "space")

    # ---- 5. the chest, once ----------------------------------------------
    rep.check("5. the player can reach the chest", C.go(b, *sample.CHEST_AT),
              json.dumps(C.pt_at(b)))
    first = C.open_marker(b)
    rep.check("   it opens, and says what was planned for it",
              "brass key" in (first or ""), (first or "")[:200])
    rep.check("   named a PLANNING MARKER, not a reward",
              "PLANNING MARKER" in (first or ""), (first or "")[:200])
    b.screenshot(SHOTS / "05-the-chest.png")
    again = C.open_marker(b)
    rep.check("   and a second try in the same run does nothing",
              "already open" in (again or "").lower(), (again or "")[:200])

    # ---- 6. back out -----------------------------------------------------
    # Walk to the square ABOVE the return door and step onto it, rather than
    # walking onto it: a door fires the moment a step completes on it, so
    # "walk to the door" and "step through the door" are the same act.
    rep.check("6. the player can reach the square above the return door",
              C.go(b, *sample.ARRIVE_IN), json.dumps(C.pt_at(b)))
    out = C.pt_hold(b, "down", cells=1, timeout=6)
    rep.eq("   and comes out in the street", out["map"], "thornbury_street")
    rep.eq("   on the authored square", [out["x"], out["y"]], sample.OUTSIDE)
    time.sleep(1.0)
    rep.eq("   where standing still does not bounce back in",
           C.pt(b, "P.run.map"), "thornbury_street")
    b.screenshot(SHOTS / "06-back-outside.png")

    # ---- 7. out, edit, and straight back in ------------------------------
    editor = C.editor_state(b)
    C.pt_tap(b, "escape")
    b.wait_for("return !window.__playtest.run;", timeout=20, what="the exit")
    time.sleep(0.5)
    rep.eq("7. Escape returns to the same map",
           C.editor_state(b)["map"], editor["map"])
    rep.eq("   the same tool", C.editor_state(b)["tool"], editor["tool"])
    rep.eq("   and the same zoom", C.editor_state(b)["zoom"], editor["zoom"])
    rep.check("   with nothing saved and nothing exported",
              b.script("return !(window.__studio.S.state.project.last_export "
                       "&& window.__studio.S.state.project.last_export.at);")
              is not False)

    wall = C.solid_metatile(b)
    C.pick_brush_named(b, wall)
    C.click_cell(b, sample.VILLAGE_START[0] + 1, sample.VILLAGE_START[1])
    C.settle(b)
    rep.check("   an edit made after the run marks the map dirty",
              b.script("!!window.__studio.S.state.dirty.map"))
    C.pt_launch(b, map="thornbury_street", cell=sample.VILLAGE_START,
                startKind="picked")
    rep.check("   AND THE NEXT RUN WALKS INTO IT, with nothing saved",
              C.pt(b, f"P.blockedReason({sample.VILLAGE_START[0] + 1}, "
                      f"{sample.VILLAGE_START[1]}).blocked") is True,
              json.dumps(C.pt(b, f"P.blockedReason("
                                 f"{sample.VILLAGE_START[0] + 1}, "
                                 f"{sample.VILLAGE_START[1]})")))
    blocked = C.pt_hold(b, "right", cells=1, timeout=3)
    rep.eq("   and the player is stopped by it",
           [blocked["x"], blocked["y"]], sample.VILLAGE_START)
    b.screenshot(SHOTS / "07-the-new-wall.png")
    C.pt_exit(b)
    rep.check("no console error through the whole walk",
              b.console_errors() == [], str(b.console_errors()))


if __name__ == "__main__":
    sys.exit(main())
