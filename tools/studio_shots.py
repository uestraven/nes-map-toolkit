#!/usr/bin/env python3
"""Capture the Studio screenshots the review package refers to.

    python3 tools/studio_shots.py --engine ~/workplace/jrpg-engine

Separate from `studio_checks.py` on purpose: the checks assert, these
illustrate, and a screenshot that is also an assertion tends to be neither. The
shots are taken from the SAME front end against a throwaway copy of the fixture.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import browser                                            # noqa: E402
import studio_checks as C                                 # noqa: E402
from browser import down, key_down, key_up, move, pause, up   # noqa: E402
from nesmap import compiler, export                       # noqa: E402
from nesmap.studio import server as server_mod            # noqa: E402

OUT = ROOT / "evidence" / "studio"


def scroll_to(b, element_id):
    """Put a side panel where the picture can show it."""
    b.script(f"""
      var e = document.getElementById({json.dumps(element_id)});
      if (e) e.scrollIntoView({{block: 'center'}});
      return 1;
    """)
    time.sleep(0.4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    engine_path = pathlib.Path(a.engine).expanduser()
    OUT.mkdir(parents=True, exist_ok=True)

    work = ROOT / "build" / "studio-shots-project"
    if work.exists():
        shutil.rmtree(work)
    export.materialize(ROOT / "fixtures" / "watermill-art", work)

    srv, studio, url = server_mod.build(
        work, engine_path, draft_root=ROOT / "build" / "studio-shots-drafts")
    # THE RULES ARE LOADED BY THE LAUNCHER, exactly as `python3 -m
    # nesmap.studio` does it. Without this the terrain and building menus are
    # empty and the MAP-4 shots photograph an editor with its automation
    # switched off -- which is what the first run of this script did.
    studio.session.load_rules(ROOT / "rules" / "watermill-starter.json")
    studio.session.load_presets(ROOT / "rules" / "watermill-buildings.json")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    shots = []

    b = browser.Marionette(headless=not a.show, width=1680, height=1050)
    b.start()
    try:
        print(f"  browser {b.script('navigator.userAgent')}")
        b.navigate(url)
        b.wait_for(C.READY, timeout=40, what="startup")
        time.sleep(1)
        shots.append(("01-startup", "Watermill Village, Period I, as Studio "
                                    "opens it"))
        b.screenshot(OUT / "01-startup.png")

        # Overlays on, so one picture shows what the editor knows.
        # EVERY box, not a list of names. Matching on label text silently
        # matched nothing for 'NPCs' (the list said 'npcs'), so the one shot
        # that claims to show every overlay was taken without the characters.
        b.script("""
          var boxes = document.querySelectorAll('#overlays input');
          for (var i = 0; i < boxes.length; i++) {
            if (!boxes[i].checked) boxes[i].click();
          }
          return boxes.length;
        """)
        time.sleep(1.5)
        shots.append(("02-overlays", "every overlay on: collision, spawn, "
                                     "entrances, exits, NPCs, landmarks, the "
                                     "declared routes and the NES screen"))
        b.screenshot(OUT / "02-overlays.png")

        # A gesture mid-flight: the rectangle preview.
        C.set_tool(b, "rectangle")
        C.pick_brush(b, "T")
        g = b.script(C.CELL_RECT)
        x0, y0 = g["left"] + 2.5 * g["px"], g["top"] + 5.5 * g["px"]
        b.pointer([move(x0, y0), down(), pause(60),
                   move(x0 + 4 * g["px"], y0 + 3 * g["px"], 120), pause(200)])
        shots.append(("03-rectangle", "a rectangle previewed before release -- "
                                      "nothing is committed yet"))
        b.screenshot(OUT / "03-rectangle.png")
        b.pointer([up()])
        time.sleep(0.6)
        C.click_button(b, "btnUndo")

        # The artwork editor on the shared riverbank.
        C.pick_brush(b, "W")
        C.click_button(b, "btnArt")
        b.wait_for("document.getElementById('artDialog').open",
                   what="art dialog")
        time.sleep(1.2)
        shots.append(("04-artwork", "the artwork editor on the shared "
                                    "riverbank: indexed pixels, the four "
                                    "colours, native scale, who shares it, and "
                                    "the local-copy alternative"))
        b.screenshot(OUT / "04-artwork.png")
        C.click_button(b, "artClose")

        # A refusal: wall the bridge, press EXPORT, read what it says. Since
        # MAP-4-R2 this is an export and not a save -- the same work saves as
        # a project perfectly well, which is the next shot.
        C.set_tool(b, "pencil")
        C.pick_brush(b, "Z")
        for x in range(14, 18):
            C.click_cell(b, x, 12)
        C.export_now(b)
        b.wait_for("document.getElementById('askDialog').open", timeout=120,
                   what="the refusal")
        time.sleep(0.5)
        shots.append(("05-refusal", "the EXPORT refused: the far bank can no "
                                    "longer be reached, nothing was written, "
                                    "and a draft is offered instead"))
        b.screenshot(OUT / "05-refusal.png")
        C.click_button(b, "askNo")
        C.click_button(b, "modeDesign")
        C.click_button(b, "btnReopen")
        try:
            C.answer_dialog(b, yes=True, timeout=5)
        except browser.BrowserError:
            pass
        b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
                   what="a clean reopen")

        # A successful export, so the SAVED state is on the record too.
        C.pick_brush(b, "#")
        C.drag_cells(b, [(2, 16), (3, 16), (4, 16), (5, 16)])
        C.export_now(b)
        b.wait_for("window.__studio.S.state.state === 'saved'", timeout=240,
                   what="the export")
        time.sleep(0.8)
        shots.append(("06-saved", "the same project exported: validated, "
                                  "compiled, promoted, history cleared"))
        b.screenshot(OUT / "06-saved.png")

        C.click_button(b, "btnKeys")
        time.sleep(0.5)
        shots.append(("07-keys", "the key list, reachable from the toolbar"))
        b.screenshot(OUT / "07-keys.png")
        b.script("document.getElementById('helpClose').click(); return 1;")
        time.sleep(0.3)

        # Moving the NES screen, mid-drag, with the ghost on screen.
        C.set_tool(b, "screen")
        gx, gy = C.cell_xy(b, 6, 8)
        tx, ty = C.cell_xy(b, 12, 8)
        b.pointer([move(gx, gy), down(), pause(60), move(tx, ty, 150),
                   pause(250)])
        shots.append(("07b-screen-drag",
                      "moving the NES screen: the proposed position drawn "
                      "solid and labelled while the drag is in progress, the "
                      "current one still dashed underneath"))
        b.screenshot(OUT / "07b-screen-drag.png")
        b.pointer([up()])
        time.sleep(0.8)
        C.click_button(b, "btnUndo")
        C.set_tool(b, "pencil")

        # ---- MAP-3-R1 -------------------------------------------------
        b.script("window.__studio.openGuide('start'); return 1;")
        time.sleep(0.8)
        shots.append(("08-guide", "the side guide: searchable, open beside a "
                                  "live map, on the walkthrough page"))
        b.screenshot(OUT / "08-guide.png")

        b.script("""
          document.getElementById('guideSearch').value = 'ROUTE_START_BLOCKED';
          document.getElementById('guideSearch')
            .dispatchEvent(new Event('input'));
          return 1;
        """)
        time.sleep(0.6)
        shots.append(("09-guide-search", "searching by an exact diagnostic "
                                         "code lands on the right page"))
        b.screenshot(OUT / "09-guide-search.png")
        b.script("window.__studio.showPanel('work'); return 1;")

        # The Executive's reported case, as Studio presents it.
        C.set_tool(b, "pencil")
        C.pick_brush(b, "Z")
        C.click_cell(b, 3, 12)
        C.click_cell(b, 6, 10)
        time.sleep(1.2)
        shots.append(("10-issues", "the Executive's five findings as two "
                                   "primary issues, with the preview warning "
                                   "on the status line"))
        # DESIGN MODE KEEPS THE LIST COLLAPSED (MAP-4-R3), so the shots that
        # photograph the issue cards open it the way a designer does.
        C.open_issue_review(b)
        time.sleep(0.8)
        b.screenshot(OUT / "10-issues.png")

        b.script("""
          var d = document.querySelector('#issues .issue details');
          if (d) d.open = true;
          return 1;
        """)
        time.sleep(0.4)
        shots.append(("11-technical", "Technical details: every underlying "
                                      "finding, both routes kept distinct, "
                                      "copyable"))
        b.screenshot(OUT / "11-technical.png")

        C.press_issue_button(b, 0, "Show on map")
        time.sleep(0.8)
        shots.append(("12-show-on-map", "Show on map centred and highlighted "
                                        "the square, and named its terrain "
                                        "and walkability"))
        b.screenshot(OUT / "12-show-on-map.png")

        C.press_issue_button(b, 0, "Learn more")
        time.sleep(0.8)
        shots.append(("13-learn-more", "Learn more opened the matching guide "
                                       "page beside the issue, map still live"))
        b.screenshot(OUT / "13-learn-more.png")
        # ---- MAP-4 -------------------------------------------------------
        C.provision_if_needed(b)
        C.open_map_in_browser(b, "watermill_i")
        C.click_button(b, "btnFit")

        assert b.script("""
          return Array.prototype.map.call(
            document.querySelectorAll('#terrainFamily option'),
            function (o) { return o.value; });
        """), "the terrain menu is empty -- the rules did not load"
        pre = C.terrain_drag(b, [(3, 4), (4, 4), (5, 5), (5, 6), (5, 7)],
                             family="river")
        assert pre and pre["painted"], f"the river brush did nothing: {pre}"
        shots.append(("14-terrain-preview",
                      "a river bend, previewed mid-drag: green is what the "
                      "designer drew, amber what the rule reached on its own, and "
                      "the status line counts both"))
        b.screenshot(OUT / "14-terrain-preview.png")
        C.terrain_release(b)
        shots.append(("15-terrain-applied",
                      "the same stroke applied: the banks took shape around the "
                      "water, and the bridge downstream is untouched"))
        b.screenshot(OUT / "15-terrain-applied.png")

        C.terrain_drag(b, [(x, y) for y in range(4, 8) for x in range(21, 27)],
                       family="forest")
        C.terrain_release(b)
        C.terrain_drag(b, [(23, y) for y in range(4, 8)], family="road_dirt")
        C.terrain_release(b)
        shots.append(("16-forest-road",
                      "a road kept through a forest: the road outranks the trees, "
                      "so re-running the forest leaves its way open"))
        b.screenshot(OUT / "16-forest-road.png")

        C.set_tool(b, "building")
        gx, gy = C.cell_xy(b, 3, 15)
        tx, ty = C.cell_xy(b, 8, 19)
        b.pointer([move(gx, gy), down(), pause(90), move(tx, ty, 220),
                   pause(500)])
        time.sleep(0.9)
        shots.append(("17-building-preview",
                      "a cottage footprint dragged out: roof, walls, windows, the "
                      "door, and a dashed square for where a player must stand to "
                      "use it -- which Studio says is scenery until it is linked"))
        b.screenshot(OUT / "17-building-preview.png")
        b.pointer([up()])
        time.sleep(1.5)
        shots.append(("18-building-placed", "the same cottage, placed"))
        b.screenshot(OUT / "18-building-placed.png")

        # Native scale, so the artwork can be judged at the size it ships at.
        C.click_button(b, "btnNative")
        time.sleep(0.6)
        shots.append(("19-native-scale",
                      "the automated terrain at NATIVE scale -- one screen pixel "
                      "per NES pixel, which is the only honest way to judge it"))
        b.screenshot(OUT / "19-native-scale.png")
        C.click_button(b, "btnFit")

        # ---- MAP-4-R2: the Carter journey, in order ----------------------
        # The Executive's case, photographed at each step it was asked for:
        # build over him, save it blocked, come back, move him, export.
        C.click_button(b, "modeDesign")
        # BACK TO THE EDITING PANEL. The guide is open from the MAP-3-R1 shots,
        # and the next six pictures are about what the PROJECT PANEL says.
        b.script("window.__studio.showPanel('work'); return 1;")
        C.click_button(b, "btnReopen")
        try:
            C.answer_dialog(b, yes=True, timeout=5)
        except browser.BrowserError:
            pass
        b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
                   what="a clean reopen before the Carter sequence")
        C.open_map_in_browser(b, "watermill_i")
        C.click_button(b, "btnFit")

        C.set_tool(b, "building")
        b.script("""
          var s = document.getElementById('buildPreset');
          s.value = 'cottage'; s.dispatchEvent(new Event('change'));
          return 1;
        """)
        gx, gy = C.cell_xy(b, 4, 8)
        tx, ty = C.cell_xy(b, 8, 12)
        b.pointer([move(gx, gy), down(), pause(90), move(tx, ty, 220),
                   pause(400), up()])
        b.wait_for("document.getElementById('conflictNotice').hidden === false",
                   timeout=30, what="the quiet notice")
        time.sleep(0.8)
        shots.append((
            "20-notice",
            "a cottage built straight over Carter in Design Mode: the whole "
            "footprint went down, no dialog interrupted the gesture, and a "
            "QUIET NOTICE says one character needs repositioning"))
        b.screenshot(OUT / "20-notice.png")
        C.click_button(b, "noticeLater")

        C.click_button(b, "btnSave")
        b.wait_for("window.__studio.S.state.project.project_saved === true",
                   timeout=120, what="the project save")
        time.sleep(0.9)
        shots.append((
            "21-saved-blocked",
            "THE SAVED-BUT-BLOCKED PROJECT: the unfinished village is saved, "
            "offline and ungated, while the panel states plainly that one "
            "thing still has to be fixed before it can be exported -- and "
            "that the last playable export is untouched"))
        scroll_to(b, "projectPanel")
        b.screenshot(OUT / "21-saved-blocked.png")

        C.export_now(b)
        b.wait_for("document.getElementById('askDialog').open", timeout=180,
                   what="the export refusal")
        time.sleep(0.5)
        shots.append((
            "22-export-refused",
            "pressing Export on the same project: refused, by name, with the "
            "editable project and the last export both left exactly as they "
            "were"))
        b.screenshot(OUT / "22-export-refused.png")
        C.click_button(b, "askNo")
        C.click_button(b, "modeDesign")

        C.set_tool(b, "npc")
        time.sleep(0.6)
        shots.append((
            "23-characters",
            "the Characters layer: every character on the map with its index, "
            "Carter marked as standing in solid terrain, and show and lock as "
            "separate controls"))
        scroll_to(b, "charsPanel")
        b.screenshot(OUT / "23-characters.png")

        idx = b.script("""
          var ns = window.__studio.S.state.characters.npcs;
          for (var i = 0; i < ns.length; i++)
            if (ns[i].name === 'carter') return ns[i].index;
          return null;
        """)
        b.script(f"window.__studio.selectNpc({idx}); return 1;")
        mx, my = C.cell_xy(b, 6, 14)
        b.pointer([move(mx, my), pause(250)])
        time.sleep(0.6)
        shots.append((
            "24-move-preview",
            "hovering a new square for Carter: the terrain under it is named, "
            "and whether he could stand there"))
        b.screenshot(OUT / "24-move-preview.png")
        b.script("window.__studio.moveNpcTo([6, 14]); return 1;")
        # `return` written out: a body whose callback contains `return` is
        # used as written, not wrapped in one. See Marionette.script.
        b.wait_for("return (window.__studio.S.state.characters.npcs.filter("
                   "function (n) { return n.name === 'carter'; })[0] || {})"
                   ".walkable === true;", timeout=60, what="Carter to move")
        time.sleep(0.8)

        C.export_now(b)
        b.wait_for("window.__studio.S.state.project.last_export "
                   "&& window.__studio.S.state.project.last_export.at",
                   timeout=300, what="the corrected export")
        time.sleep(0.9)
        shots.append((
            "25-exported",
            "THE CORRECTED EXPORT: Carter moved out of the cottage, every "
            "gate passed, the playable resources promoted -- and the status "
            "line says plainly that this is not a ROM"))
        scroll_to(b, "projectPanel")
        b.screenshot(OUT / "25-exported.png")

        # ---- MAP-4-R3: the two creation flows, and the two modes ---------
        C.click_button(b, "btnNewMap")
        b.wait_for("document.getElementById('mapDialog').open", timeout=20,
                   what="the New Map dialog")
        C.set_value(b, "newName", "Thorn Hollow")
        b.script("""
          var s = document.getElementById('newPreset');
          s.value = 'large_interior'; s.dispatchEvent(new Event('change'));
          var k = document.getElementById('newKind');
          k.value = 'dungeon'; k.dispatchEvent(new Event('change'));
          var pp = document.getElementById('newPeriod');
          pp.value = '2'; pp.dispatchEvent(new Event('change'));
          return 1;
        """)
        time.sleep(1.4)
        shots.append((
            "26-new-map",
            "+ NEW MAP: a friendly name with the identifier it will be stored "
            "under, the six types, the size presets and the NES screen "
            "footprint, the illustrated terrain choices, the project's one "
            "active tileset -- and the storage arithmetic reconciled before "
            "anything is created"))
        b.screenshot(OUT / "26-new-map.png")
        b.script("""
          var s = document.getElementById('newPreset');
          s.value = 'custom'; s.dispatchEvent(new Event('change'));
          return 1;
        """)
        C.set_value(b, "newW", "61")
        time.sleep(0.5)
        C.set_value(b, "newH", "128")
        b.wait_for("document.getElementById('newGuidance').textContent"
                   ".indexOf('WILL NOT DO') >= 0", timeout=20,
                   what="the per-map refusal")
        time.sleep(0.4)
        shots.append((
            "27-capacity-refusal",
            "the same dialog refusing 61x128 BEFORE the map exists: it fits "
            "the 8,192-byte bank and exceeds the 8,000-byte PER-MAP budget, "
            "and the guidance says which constraint failed and by how much"))
        b.screenshot(OUT / "27-capacity-refusal.png")
        C.click_button(b, "mapDlgCancel")
        time.sleep(0.4)

        C.click_button(b, "btnNewProject")
        b.wait_for("document.getElementById('projDialog').open", timeout=20,
                   what="the New Project dialog")
        C.set_value(b, "projName", "Thornbury Marsh")
        C.set_value(b, "projMapName", "Blue Water")
        b.script("""
          var t = document.getElementById('projMapTerrain');
          t.value = 'water'; t.dispatchEvent(new Event('change'));
          return 1;
        """)
        time.sleep(1.2)
        shots.append((
            "28-new-project",
            "NEW PROJECT: its own workspace, its own starter artwork, and its "
            "first map created in the same act -- with nothing inherited, no "
            "characters, and no starting position"))
        b.screenshot(OUT / "28-new-project.png")
        C.click_button(b, "projCancel")
        time.sleep(0.4)

        # The two diagnostic modes, on the Executive's own case.
        C.set_tool(b, "pencil")
        C.pick_brush(b, "~")
        for cell in ((3, 12), (6, 10), (20, 17), (19, 6)):
            C.click_cell(b, *cell)
        time.sleep(1.5)
        # COLLAPSED AGAIN. Shot 10 opened the list on purpose; this shot is
        # about what Design Mode looks like when nobody has asked, so it has
        # to be put back -- which is also the Hide again button working.
        b.script("""
          var bs = document.getElementById('readyBody')
            .querySelectorAll('button');
          for (var i = 0; i < bs.length; i++) {
            if (bs[i].textContent === 'Hide again') { bs[i].click(); break; }
          }
          return 1;
        """)
        time.sleep(0.8)
        scroll_to(b, "readiness")
        shots.append((
            "29-design-quiet",
            "DESIGN MODE: four squares of water over the start and three "
            "characters, and the whole report is one collapsed line -- "
            "\"gameplay issues to review · Project can be saved\". No alert, "
            "no expanded list, no misleading failed-save chip"))
        b.screenshot(OUT / "29-design-quiet.png")
        C.click_button(b, "modePlayable")
        time.sleep(1.5)
        scroll_to(b, "issues")
        shots.append((
            "30-playable-readiness",
            "PLAYABLE MODE: the same project, every finding in full, with "
            "severity, what it costs, what to do, Show on map, Learn more and "
            "the technical checks underneath"))
        b.screenshot(OUT / "30-playable-readiness.png")
        C.click_button(b, "modeDesign")
        C.click_button(b, "btnReopen")
        try:
            C.answer_dialog(b, yes=True, timeout=6)
        except browser.BrowserError:
            pass
        b.wait_for("window.__studio.S.state.dirty.map === false", timeout=30,
                   what="a clean reopen after the mode shots")

        C.set_tool(b, "spawn")
        gx, gy = C.cell_xy(b, 8, 16)
        b.pointer([move(gx, gy), pause(350)])
        time.sleep(0.6)
        scroll_to(b, "startPanel")
        shots.append((
            "31-player-start",
            "SET STARTING POSITION: the square under the pointer is named and "
            "judged before the click, the marker is a green ring, and the "
            "panel says plainly what happens when there is none"))
        b.screenshot(OUT / "31-player-start.png")
        C.set_tool(b, "pencil")

        # ---- MAP-5: connections, a door, and plans -----------------------
        C.open_map_in_browser(b, "watermill_i")
        b.script("window.__studio.refreshConnections(); return 1;")
        time.sleep(1.0)
        scroll_to(b, "connPanel")
        shots.append((
            "32-connections",
            "CONNECTIONS: what leaves this map and what arrives at it -- "
            "inbound found by scanning every other map, because a transition "
            "lives on the map it leaves. Each end names its square and its "
            "terrain, and the map's own starting position is kept distinct "
            "from a door's arrival"))
        b.screenshot(OUT / "32-connections.png")

        C.set_tool(b, "door")
        C.click_cell(b, 10, 16)
        b.wait_for("document.getElementById('doorDialog').open", timeout=20,
                   what="the door dialog")
        b.script("""
          var s = document.getElementById('doorTo');
          s.value = 'mill_interior'; s.dispatchEvent(new Event('change'));
          return 1;
        """)
        C.set_value(b, "doorEnterX", "6")
        C.set_value(b, "doorEnterY", "13")
        C.set_value(b, "doorNote", "the cottage door")
        b.wait_for("document.getElementById('doorPreview').textContent"
                   ".indexOf('back:') >= 0", timeout=20, what="the preview")
        time.sleep(0.5)
        shots.append((
            "33-door-link",
            "LINKING A DOOR: both ends previewed before anything is made -- "
            "the way out, the way back, the terrain at each end, and a note "
            "that the engine's arrival suppression already handles arriving on "
            "the return door. Studio makes both ends as ONE transaction, so "
            "one undo takes the pair"))
        b.screenshot(OUT / "33-door-link.png")
        C.click_button(b, "doorCancel")
        time.sleep(0.4)

        C.set_tool(b, "plan")
        C.click_cell(b, 5, 16)
        b.wait_for("document.getElementById('planDialog').open", timeout=20,
                   what="the plan dialog")
        C.set_value(b, "planLabel", "Under the floorboards")
        C.set_value(b, "planProps", "contents=a brass key")
        time.sleep(0.6)
        shots.append((
            "34-planning",
            "PLANNING WHAT THE ENGINE CANNOT RUN: a chest, with the exact "
            "engine dependency in the way -- a record type AND a persistence "
            "surface, because without one a chest is a sprite that does "
            "nothing twice. Kept with the project, never exported, and "
            "counted at export rather than dropped"))
        b.screenshot(OUT / "34-planning.png")
        C.click_button(b, "planCreate")
        b.wait_for("document.getElementById('planPanel').textContent"
                   ".indexOf('Under the floorboards') >= 0", timeout=25,
                   what="the marker")

        idx = b.script("""
          var ns = window.__studio.S.state.characters.npcs;
          for (var i = 0; i < ns.length; i++)
            if (ns[i].name === 'carter') return ns[i].index;
          return 0;
        """)
        b.script(f"window.__studio.selectNpc({idx}); return 1;")
        b.wait_for("document.querySelectorAll('.npc-fields').length > 0",
                   timeout=20, what="the character's fields")
        scroll_to(b, "charsPanel")
        time.sleep(0.5)
        shots.append((
            "35-character-fields",
            "THE FIELDS THE RUNTIME ACTUALLY READS: facing, behaviour, "
            "appearance, solidity and an interaction id, each with what the "
            "engine does with it -- including that appearance has one legal "
            "value because the engine compiles one sprite set, and that "
            "pressing A publishes the id and displays NO TEXT, because this "
            "engine has no dialogue interpreter"))
        b.screenshot(OUT / "35-character-fields.png")

        # ---- MAP-5-R1: the simulator ---------------------------------
        # A draft and a plan first, so the preview has something to show that
        # the engine cannot run -- which is half of what it is for.
        # A DRAFT BELONGS TO THE MAP ITS CHARACTER IS ON. The miller lives in
        # the interior, so the draft for interaction 1 is written there.
        C.open_map_in_browser(b, "mill_interior")
        C.pt_api(b, "dialogue_draft",
                 {"interact": 1, "line": "Mind the wheel, it bites.",
                  "speaker": "miller"})
        C.open_map_in_browser(b, "watermill_i")
        for kind, cell in (("chest", [3, 11]), ("encounter", [2, 11]),
                           ("searchable", [2, 12]), ("trigger", [3, 13])):
            C.pt_api(b, "add_marker",
                     {"kind": kind, "at": cell, "label": f"a planned {kind}"})
        C.pt_launch(b, map="watermill_i", cell=[3, 12], startKind="picked")
        time.sleep(0.8)
        shots.append((
            "36-playtest",
            "WALKING THE LIVE PROJECT, with no engine, no ROM and no "
            "emulator: the frame says STUDIO PREVIEW the whole time, the "
            "panel says which budgets are NOT enforced here and that the "
            "export remains the authority, and the traversal figures state "
            "their own assumptions. Nothing was saved or exported to get "
            "here"))
        b.screenshot(OUT / "36-playtest.png")

        C.pt_tap(b, "c")
        time.sleep(0.6)
        shots.append((
            "37-playtest-overlay",
            "WHY THE PLAYER CANNOT GET THROUGH: collision drawn over the "
            "live map with a legend -- walkable, solid, water, doors, "
            "characters, and one symbol and colour for each kind of planning "
            "marker. The inspector names the square ahead and the reason it "
            "is blocked; the legend cannot intercept a key or a click"))
        b.screenshot(OUT / "37-playtest-overlay.png")
        C.pt_tap(b, "c")

        C.walk_to(b, 23, 12)
        C.pt_hold(b, "up", cells=1, timeout=6)
        C.walk_to(b, 2, 3)
        C.pt_hold(b, "up", cells=1, timeout=3)
        C.pt_tap(b, "space")
        time.sleep(0.8)
        shots.append((
            "38-playtest-draft",
            "THE DRAFT, SHOWN AS A DRAFT: the player walked through an "
            "UNSAVED door into an interior and spoke to the resident the "
            "interaction id resolves to. The line is exactly what was typed, "
            "paginated, and labelled DRAFT every time -- because this engine "
            "has no dialogue system and a preview that looked like gameplay "
            "would be a lie"))
        b.screenshot(OUT / "38-playtest-draft.png")
        C.pt_tap(b, "escape")
        C.pt_exit(b)

        # ---- MAP-6: the proposals workflow ---------------------------
        # THE TERRAIN BRUSHES HAVE TO BE READY. An earlier shot undoes the
        # provisioning it demonstrates, and a brush whose map tiles are
        # missing is correctly refused -- which is a true screenshot of the
        # wrong thing.
        C.open_map_in_browser(b, "watermill_i")
        C.provision_if_needed(b)
        b.script("""
          window.__studio.api('select', {a: [2, 2], b: [12, 18]})
            .then(function () {});
          return 1;
        """)
        C.settle(b)
        b.script("""
          var s = document.getElementById('propRegion');
          s.value = 'selection'; s.dispatchEvent(new Event('change'));
          return 1;
        """)
        C.set_value(b, "propAsk",
                    "a village street with two cottages and a grove")
        C.click_button(b, "propBrief")
        b.wait_for("document.getElementById('propBriefDialog').open",
                   timeout=25, what="the brief dialog")
        time.sleep(0.6)
        shots.append((
            "39-proposal-brief",
            "WHAT WILL LEAVE STUDIO, BEFORE IT LEAVES: the prompt and the "
            "whole brief, on screen to read first. It carries the map, its "
            "size, the coordinate convention, the selected region, the "
            "terrain in it, the squares that must not be touched -- and no "
            "file path, no folder, no account and no other map. Studio sends "
            "nothing: copying or downloading it is something the designer "
            "does by hand"))
        b.screenshot(OUT / "39-proposal-brief.png")
        brief = json.loads(b.script(
            "document.getElementById('propBriefText').value"))
        C.click_button(b, "propBriefDone")
        time.sleep(0.3)

        echo = brief["echo_these_verbatim"]
        reply = {
            "format": "nesmap-proposal/2",
            "map": echo["map"], "base_revision": echo["base_revision"],
            "brief_id": echo["brief_id"],
            "summary": "a street, two cottages, a square and a grove",
            "operations": [
                {"id": "street", "action": "route", "label": "the street",
                 "brush": "road_dirt", "points": [[3, 15], [11, 15]]},
                {"id": "square", "action": "area",
                 "label": "the public square", "brush": "path_stone",
                 "rect": [6, 11, 8, 13], "depends_on": ["street"]},
                {"id": "cottage-west", "action": "building",
                 "label": "the west cottage", "preset": "cottage",
                 "at": [3, 8], "size": [3, 3], "door_side": "south"},
                {"id": "cottage-east", "action": "building",
                 "label": "the east cottage", "preset": "cottage",
                 "at": [9, 8], "size": [3, 3], "door_side": "south"},
                {"id": "cottage-west-path", "action": "approach",
                 "label": "the west path", "brush": "road_dirt",
                 "from_building": "cottage-west", "to": [4, 15],
                 "depends_on": ["cottage-west", "street"]},
                {"id": "grove", "action": "area", "label": "a grove",
                 "brush": "forest", "rect": [3, 3, 6, 5]},
            ],
        }
        C.click_button(b, "propPaste")
        b.wait_for("document.getElementById('propImportDialog').open",
                   timeout=20, what="the import dialog")
        C.set_value(b, "propImportText", json.dumps(reply))
        C.click_button(b, "propImportGo")
        b.wait_for("return !!window.__studio.proposal;", timeout=30,
                   what="the plan")
        time.sleep(0.8)
        shots.append((
            "40-proposal-review",
            "THE PROPOSAL, DRAWN IN PLACE: the map as it would be, at the "
            "same zoom and scroll position, with every changed square "
            "outlined and the authorized region dashed. One card per "
            "operation, each with a tick -- and the project's own validation "
            "run over the proposed map, telling NEW problems apart from the "
            "ones that were already there. Nothing has been written"))
        b.screenshot(OUT / "40-proposal-review.png")

        b.script("""
          var box = document.getElementById('propOp-cottage-west');
          box.checked = false;
          box.dispatchEvent(new Event('change'));
          return 1;
        """)
        b.wait_for("return window.__studio.proposal.operations.filter("
                   "function (o) { return o.id === 'cottage-west'; })[0]"
                   ".state === 'rejected';", timeout=25,
                   what="the rejection")
        time.sleep(0.8)
        shots.append((
            "41-proposal-rejected",
            "REJECTING ONE THING RE-PLANS THE WHOLE PROPOSAL from the map as "
            "it is now, so the automatic shaping that cottage caused goes "
            "with it. The path that led to its door is HELD BACK as orphaned "
            "rather than applied or silently dropped -- its reason for "
            "existing is gone, and the designer decides. A building is one "
            "unit: the smallest thing that can be rejected is the whole "
            "cottage, and the panel says so"))
        b.screenshot(OUT / "41-proposal-rejected.png")
        C.prop_api(b, "proposal_discard", {})
        time.sleep(0.4)
    finally:
        b.stop()
        srv.shutdown()
        srv.server_close()

    (OUT / "README.md").write_text(
        "# Studio screenshots\n\n"
        "Captured by `tools/studio_shots.py` from the front end in\n"
        "`nesmap/studio/static/`, in a real Firefox, against a throwaway copy\n"
        "of `fixtures/watermill-art`.\n\n"
        + "".join(f"* `{n}.png` — {d}\n" for n, d in shots))
    for n, d in shots:
        print(f"  {n}.png  {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
