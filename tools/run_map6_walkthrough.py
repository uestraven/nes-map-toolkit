#!/usr/bin/env python3
"""Walk the MAP-6 acceptance scenario on the sample, in a real browser.

    python3 tools/run_map6_walkthrough.py --engine build/engine-m2f6

WHAT IT DOES, step by step, with real buttons and real keystrokes:

  1. builds the sample -- a meadow, a river with one PINNED crossing, a
     resident and a starting position;
  2. selects the land west of the crossing and makes a brief;
  3. imports the sample reply BOTH WAYS -- as a pasted string and as a file
     inside the project -- and checks the two agree exactly;
  4. rejects the grove and one cottage independently, inspects what that
     repairs, accepts the rest, and compares the preview with the applied
     result square for square;
  5. walks across the bridge to the retained front door in Playtest, and
     checks the resident, the pin and the land around them survived;
  6. exits, undoes once, redoes once, saves, restarts the session, reopens the
     project, and exports through the existing gates.

Nothing outside `build/` is touched, and the sample project is hashed before
and after everything that is supposed to change nothing.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                                # noqa: E402
import make_map6_sample as sample                             # noqa: E402
import studio_checks as C                                     # noqa: E402
from nesmap import compiler, export, session as session_mod   # noqa: E402
from nesmap.studio import server as server_mod                # noqa: E402

SHOTS = ROOT / "build" / "map6" / "shots"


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
    ap.add_argument("--out", default="build/map6/sample")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    engine_path = pathlib.Path(a.engine).expanduser()
    if not engine_path.is_absolute():
        engine_path = ROOT / engine_path
    engine = compiler.EngineRef.discover(engine_path)

    print("=== building the sample " + "=" * 40)
    rc = subprocess.run(
        [sys.executable, str(HERE / "make_map6_sample.py"),
         "--engine", str(engine_path), "--out", a.out, "--force"],
        cwd=str(ROOT), check=False).returncode
    if rc:
        return rc
    project = ROOT / a.out / "projects" / "meadowford"
    SHOTS.mkdir(parents=True, exist_ok=True)
    before = export.tree_hashes(project)

    rep = Report()
    print("\n=== walking the acceptance scenario " + "=" * 28)
    srv, studio, url = server_mod.build(
        project, engine_path, draft_root=ROOT / "build" / "map6" / "drafts")
    studio.session.load_rules(ROOT / "rules" / "watermill-starter.json")
    studio.session.load_presets(ROOT / "rules" / "watermill-buildings.json")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b = browser.Marionette(headless=not a.show, width=1680, height=1050)
    b.start()
    try:
        b.navigate(url)
        b.wait_for(C.READY, timeout=40, what="startup")
        walk(rep, b, project, before)
    finally:
        try:
            b.screenshot(SHOTS / "zz-final.png")
        except Exception:
            pass
        b.stop()
        srv.shutdown()
        srv.server_close()

    # ---- the last steps happen without a browser: restart and reopen ----
    print("\n=== restart, reopen, export " + "=" * 36)
    again = session_mod.Session(project, engine,
                                draft_root=ROOT / "build" / "map6" / "drafts2")
    again.load_rules(ROOT / "rules" / "watermill-starter.json")
    again.load_presets(ROOT / "rules" / "watermill-buildings.json")
    again.open_map("meadowford_meadow")
    kept = json.loads((SHOTS / "applied-rows.json").read_text())
    rep.eq("after a restart and a reopen the applied map is still there",
           list(again.doc.map["rows"]), kept["rows"])
    rep.eq("the pinned crossing is still pinned",
           [list(c) for c in again.pins()], kept["pins"])
    rep.eq("the resident is where they were",
           [n["at"] for n in again.npcs()], kept["npcs"])
    rep.eq("and so is the starting position",
           list(again.doc.map["spawn"]), kept["spawn"])
    done = again.export_playable()
    rep.check("and it EXPORTS through the existing gates",
              done.get("ok"), json.dumps(done.get("errors"))[:300])

    ok = not rep.failures
    (ROOT / "build" / "map6" / "walkthrough.json").write_text(json.dumps({
        "project": str(project),
        "engine": engine.as_dict(),
        "url": url,
        "rows": [{"name": n, "ok": o, "detail": d} for n, o, d in rep.rows],
        "result": "PASS" if ok else "FAIL",
    }, indent=2))
    print(f"\n{len(rep.rows) - len(rep.failures)} of {len(rep.rows)} -- "
          f"{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def walk(rep, b, project, before):
    C.open_map_in_browser(b, "meadowford_meadow")
    C.click_button(b, "btnFit")

    # ---- 1. the map the sample laid out ---------------------------------
    rep.eq("the sample's crossing is pinned",
           b.script("return window.__studio.S.state.pins;"),
           [[sample.RIVER_X, sample.CROSSING_Y]])
    rep.eq("the resident is where the sample put them",
           b.script("""
             var ns = window.__studio.S.state.characters.npcs;
             return ns.length ? ns[0].at : null;
           """), sample.RESIDENT_AT)
    rep.eq("and the player starts east of the river",
           b.script("return window.__studio.S.state.map.spawn;"),
           sample.START_AT)

    # ---- 2. the selection, and the brief --------------------------------
    b.script(f"""
      window.__studio.api('select', {{a: {json.dumps(sample.SELECTION[:2])},
                                      b: {json.dumps(sample.SELECTION[2:])}}})
        .then(function () {{}});
      return 1;
    """)
    C.settle(b)
    b.script("""
      var s = document.getElementById('propRegion');
      s.value = 'selection'; s.dispatchEvent(new Event('change'));
      return 1;
    """)
    time.sleep(0.3)
    C.set_value(b, "propAsk", sample.ASK)
    C.click_button(b, "propBrief")
    b.wait_for("document.getElementById('propBriefDialog').open", timeout=25,
               what="the brief")
    time.sleep(0.5)
    brief = json.loads(b.script(
        "document.getElementById('propBriefText').value"))
    rep.eq("the brief describes the selected land",
           brief["selection"]["rect"], sample.SELECTION)
    rep.check("and carries the designer's request",
              sample.ASK[:30] in brief["request"], brief["request"][:80])
    rep.check("the pinned crossing is named as protected",
              any(p["at"] == [sample.RIVER_X, sample.CROSSING_Y]
                  for p in brief["protected"]["pins"]),
              json.dumps(brief["protected"]["pins"]))
    b.screenshot(SHOTS / "01-brief.png")
    C.click_button(b, "propBriefDone")
    time.sleep(0.3)

    reply_path = project / "proposals" / "village-reply.json"
    reply = json.loads(reply_path.read_text())
    rep.check("the sample ships a reply of the right shape",
              reply["format"] == "nesmap-proposal/2", reply.get("format"))
    rep.check("and says plainly that it was written by hand",
              "no assistant was called" in reply.get("author", ""),
              reply.get("author"))

    # ---- 3. BOTH import paths, and they must agree ----------------------
    pasted = C.prop_import(rep, b, reply)
    rep.check("a pasted reply plans", bool(pasted), json.dumps(pasted)[:160])
    by_paste = json.dumps({k: pasted[k] for k in
                           ("cells", "rows_after", "operations")},
                          sort_keys=True)
    C.prop_api(b, "proposal_discard", {})
    time.sleep(0.3)
    got = C.prop_api(b, "proposal_import",
                     {"path": "proposals/village-reply.json"})
    rep.check("and so does the same reply read from a file in the project",
              got["ok"], json.dumps(got)[:200])
    time.sleep(0.4)
    from_file = b.async_script("""
      var done = arguments[arguments.length - 1];
      window.__studio.api('proposal_plan', {rows: false}, {noRevision: true})
        .then(function (d) { done(d.plan); }, function () { done(null); });
    """)
    rep.eq("THE TWO PATHS AGREE EXACTLY -- one validator, one planner",
           json.dumps({k: from_file[k] for k in
                       ("cells", "rows_after", "operations")},
                      sort_keys=True), by_paste)

    # Put the page's own view back, so the buttons work on it.
    C.prop_api(b, "proposal_discard", {})
    time.sleep(0.3)
    plan = C.prop_import(rep, b, reply)
    rep.check("every operation in the sample reply resolves",
              not plan["blocked"], json.dumps(plan["blocked"])[:240])
    b.screenshot(SHOTS / "02-review.png")

    # ---- 4. reject the grove and one cottage, independently -------------
    for ident in ("grove", "cottage-east"):
        b.script(f"""
          var box = document.getElementById('propOp-{ident}');
          box.checked = false;
          box.dispatchEvent(new Event('change'));
          return 1;
        """)
        b.wait_for(f"""
          return window.__studio.proposal.operations.filter(
            function (o) {{ return o.id === '{ident}'; }})[0].state
            !== 'enabled';
        """, timeout=25, what=f"rejecting {ident}")
        time.sleep(0.4)
    after = C.prop_plan(b)
    states = {o["id"]: o["state"] for o in after["operations"]}
    rep.eq("the grove is rejected", states.get("grove"), "rejected")
    rep.eq("the east cottage is rejected", states.get("cottage-east"),
           "rejected")
    rep.eq("and the path to its door is held back",
           states.get("cottage-east-path"), "orphaned")
    rep.eq("while the west cottage is untouched by that decision",
           states.get("cottage-west"), "enabled")
    rep.eq("and its own path still stands",
           states.get("cottage-west-path"), "enabled")
    rep.check("the plan shrank accordingly",
              after["changed"] < plan["changed"],
              f"{after['changed']} < {plan['changed']}")
    b.screenshot(SHOTS / "03-rejected.png")

    # ---- 5. accept the rest and apply -----------------------------------
    keep = [o["id"] for o in after["operations"]
            if o["id"] not in ("grove", "cottage-east", "cottage-east-path")]
    C.prop_api(b, "proposal_choose", {"enabled": keep})
    time.sleep(0.6)
    final = b.async_script("""
      var done = arguments[arguments.length - 1];
      window.__studio.api('proposal_plan', {rows: false}, {noRevision: true})
        .then(function (d) { done(d.plan); }, function () { done(null); });
    """)
    promised = final["rows_after"]
    rev_before = b.script("window.__studio.S.state.map.revision")
    out = C.prop_api(b, "proposal_apply", {
        "enabled": keep, "expect_revision": final["expect_revision"]})
    rep.check("the reviewed subset applies", out["ok"], json.dumps(out)[:240])
    time.sleep(0.8)
    b.script("window.__studio.api('state', undefined).then(function(){});"
             "return 1;")
    C.settle(b)
    rep.eq("AND THE APPLIED RESULT IS THE PREVIEW, square for square",
           b.script("return window.__studio.S.state.map.rows;"), promised)
    rep.check("the sample project on disk is still untouched",
              export.tree_hashes(project) == before)
    b.screenshot(SHOTS / "04-applied.png")

    # ---- 6. walk across the bridge to the door --------------------------
    door = next((o for o in final["operations"]
                 if o["id"] == "cottage-west"), None)
    approach = door.get("approach_cell") if door else None
    rep.check("the kept cottage has a square in front of its door",
              bool(approach), json.dumps(door)[:200] if door else "none")
    C.pt_launch(b, map="meadowford_meadow", cell=sample.START_AT,
                startKind="picked")
    rep.check("the result walks", C.pt(b, "!!R") is True)
    rep.check("the player can cross the pinned bridge and reach the door",
              C.go(b, *approach), json.dumps(C.pt_at(b)))
    b.screenshot(SHOTS / "05-playtest.png")
    rep.eq("the bridge is still a bridge", C.pt(b, f"""
      P.snapshot.maps['meadowford_meadow'].legend[
        P.snapshot.maps['meadowford_meadow'].rows[{sample.CROSSING_Y}]
          [{sample.RIVER_X}]]
    """), "bridge")
    rep.check("the resident is still standing where they were",
              C.pt(b, "P.snapshot.maps['meadowford_meadow'].npcs[0].at")
              == sample.RESIDENT_AT,
              json.dumps(C.pt(b,
                              "P.snapshot.maps['meadowford_meadow'].npcs")))
    C.pt_exit(b)
    rep.eq("and leaving comes back to the same map",
           b.script("window.__studio.S.state.map.name"),
           "meadowford_meadow")

    # ---- 7. undo once, redo once, save ----------------------------------
    C.click_button(b, "btnUndo")
    time.sleep(1.2)
    rep.eq("ONE undo takes the whole proposal back",
           b.script("window.__studio.S.state.map.revision"), rev_before)
    rep.eq("including the pin, untouched throughout",
           b.script("return window.__studio.S.state.pins;"),
           [[sample.RIVER_X, sample.CROSSING_Y]])
    C.click_button(b, "btnRedo")
    time.sleep(1.2)
    rep.eq("and one redo puts all of it back",
           b.script("return window.__studio.S.state.map.rows;"), promised)
    C.click_button(b, "btnSave")
    b.wait_for("return !window.__studio.S.state.dirty.map;", timeout=60,
               what="the save")
    time.sleep(0.5)
    # A PROJECT SAVE WRITES THE PROJECT STORE, NOT THE RESOURCE TREE. That
    # distinction is the whole of MAP-4-R2's split: the playable export is the
    # only thing that touches the compiled resources, and it is still a
    # separate, explicit act. So the evidence a save happened is the store and
    # the dirty flag -- and the reopen below, which finds the result.
    rep.check("saving is explicit, and it wrote the PROJECT STORE",
              (project / ".nesmap-studio" / "project" / "maps"
               / "meadowford_meadow.json").is_file())
    rep.check("the map is no longer dirty",
              not b.script("window.__studio.S.state.dirty.map"))
    rep.check("and the playable export is still untouched, as it should be",
              export.tree_hashes(project) == before)
    b.screenshot(SHOTS / "06-saved.png")
    (SHOTS / "applied-rows.json").write_text(json.dumps({
        "rows": promised,
        "pins": b.script("return window.__studio.S.state.pins;"),
        "npcs": b.script("""
          return window.__studio.S.state.characters.npcs.map(
            function (n) { return n.at; });
        """),
        "spawn": b.script("return window.__studio.S.state.map.spawn;"),
    }, indent=1))
    rep.check("no console error through the whole walk",
              b.console_errors() == [], str(b.console_errors()))


if __name__ == "__main__":
    sys.exit(main())
