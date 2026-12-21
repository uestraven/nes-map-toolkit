#!/usr/bin/env python3
"""Drive the REAL editor for MAP-2: the R1 save gate and the artwork workflow.

R1 ASKS FOR THE EDITOR ITSELF TO BE DRIVEN, not for the export machinery to be
unit-tested -- because the finding was that the editor's own save path omitted
the validation gate while the machinery had it available. So this builds the
actual `EditorApp` and `ArtPanel`, synthesises real Tk events, and ACCEPTS
EVERY OFFERED CONFIRMATION, which is the adversarial case: a save that can be
pushed through by clicking Yes is the defect.

    python3 tools/gui_map2.py --engine <engine> --root fixtures/watermill-art \\
        --out evidence/map2/gui
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import pathlib
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (art, artpanel, compiler, document, editor, engineio,
                    export, proposal, routes, shared)
from gui_smoke import FakeBox, Smoke, canvas_at    # noqa: E402


def hashes(root):
    return export.tree_hashes(root)


def run(app, out, live, a_root) -> Smoke:
    s = Smoke(app, out)
    box = FakeBox()
    app.messagebox = box
    box.answer = True            # ACCEPT EVERYTHING, for the whole R1 section

    # =================================================== R1: the save gate
    s.check(app.doc.name == "watermill_i", "Period I is open", app.doc.name)
    s.check(s.shot("01-art-fixture-opened"), "captured the art fixture")

    before = hashes(live)
    # Paint water over the bridge row: the mill door is stranded and the ENGINE
    # compiles it happily, which is exactly the MAP-1 finding.
    app.set_brush("~")
    for x in (15, 16):
        app.doc.paint(x, 12, "~")
    app.set_brush("W")
    for x in (14, 17):
        app.doc.paint(x, 12, "W")
    s.check(app.doc.dirty, "the map is dirty after breaking the bridge")
    result = app._validate_with(app.doc.map)
    s.check(not result["ok"], "the editor's own report already refuses it",
            f"{len(result['errors'])} error(s)")
    s.check(any(f.code == "ROUTE_UNREACHABLE" for f in result["errors"]),
            "and names the stranded route")
    app.refresh_report(result)
    s.check(s.shot("02-broken-route-reported"), "captured the refusal")

    box.asked.clear()
    box.errors.clear()
    app.on_save()
    s.check(hashes(live) == before,
            "EVERY LIVE HASH UNCHANGED after a save that accepted every dialog")
    s.check(app.doc.dirty, "the unsaved edits are RETAINED, not discarded")
    s.check(app.doc.char_at(15, 12) == "~",
            "the painted cells are still there")
    titles = [t for t, _ in box.asked]
    s.check(any("Refused by the toolkit's validator" in t for t in titles),
            "the refusal is attributed to the VALIDATOR", f"{titles}")
    msgs = [m for t, m in box.asked if "Refused by" in t]
    s.check(msgs and "ROUTE_UNREACHABLE" in msgs[0],
            "with the accurate diagnostic", (msgs[0][:120] if msgs else ""))

    # Accepting the offer writes a DRAFT -- outside the live tree, labelled.
    drafts = sorted(pathlib.Path(app.draft_root).glob("*"))
    s.check(bool(drafts), "a labelled draft was offered and written",
            f"{[p.name for p in drafts]}")
    if drafts:
        s.check((drafts[0] / "DRAFT-NOT-A-RESOURCE-TREE.md").is_file(),
                "and it is clearly labelled")
        s.check("ROUTE_UNREACHABLE" in
                (drafts[0] / "DRAFT-NOT-A-RESOURCE-TREE.md").read_text(),
                "the label says why it was refused")
        s.check(not str(drafts[0]).startswith(str(live)),
                "and it is OUTSIDE the live resources", str(drafts[0]))

    # ---- destructive AND invalid: the VALIDATOR refuses first ------------
    # The editor validates before it stages, which is the R1 fix, so a save
    # that is both destructive and invalid never reaches the destructive
    # dialog at all. Asserting that ordering is the point: there is no sequence
    # of accepted confirmations that reaches a live write.
    box.asked.clear()
    app.doc.set_field("npcs", app.doc.map["npcs"][:1])      # destructive too
    app.on_save()
    titles = [t for t, _ in box.asked]
    s.check(not any("deletes authored content" in t for t in titles),
            "the destructive dialog does NOT appear: validation refuses first",
            f"{titles}")
    s.check(any("Refused by the toolkit's validator" in t for t in titles),
            "and the refusal is attributed to the validator")
    s.check(hashes(live) == before, "live hashes still unchanged")

    while app.doc.can_undo:
        app.on_undo()
    s.check(not app.doc.dirty, "undone back to the saved state")

    # ---- destructive and VALID: the dialog appears and is honoured -------
    box.asked.clear()
    app.doc.set_field("npcs", app.doc.map["npcs"][:2])
    app.on_save()
    titles = [t for t, _ in box.asked]
    s.check(any("deletes authored content" in t for t in titles),
            "a purely destructive save DOES ask", f"{titles}")
    s.check(not app.doc.dirty, "and accepting it promotes, as asked")
    s.check(len(app.doc.map["npcs"]) == 2, "the NPC removal landed")
    # Put it back, so the rest of the run starts from the authored fixture.
    app.on_reopen()
    s.check(len(app.doc.map["npcs"]) == 2,
            "the promoted state is what reopens")
    restored = json.loads(
        (pathlib.Path(a_root) / "maps" / "watermill_i.json").read_text())
    app.doc.set_field("npcs", restored["npcs"])
    app.on_save()
    s.check(not app.doc.dirty and hashes(live) == before,
            "and restoring it returns every live hash to the baseline")

    # ---- a forced stale proposal, still refused -------------------------
    prop = proposal.make(
        app.doc,
        [(x, 12, "W" if x in (14, 17) else "~") for x in (14, 15, 16, 17)],
        "remove the bridge")
    path = proposal.save(prop, pathlib.Path(out) / "break-bridge.json")
    app.doc.paint(6, 21, "T")                   # a hand edit makes it stale
    app.pending_proposal = proposal.load(path)
    box.asked.clear()
    app.on_apply_proposal()
    s.check(any("STALE" in t for t in [t for t, _ in box.asked]),
            "the stale proposal was flagged",
            f"{[t for t, _ in box.asked]}")
    s.check(app.doc.map["rows"][12][14:18] == "W~~W",
            "accepting the override applied it, as asked")
    box.asked.clear()
    app.on_save()
    s.check(any("Refused by the toolkit's validator" in t
                for t in [t for t, _ in box.asked]),
            "and the forced result still faced the whole gate")
    s.check(hashes(live) == before, "live hashes still unchanged")
    while app.doc.can_undo:
        app.on_undo()

    # ---- the gated route is still a gate, not a failure -----------------
    app.open_map("watermill_iii")
    gated = app._validate_with(app.doc.map)
    s.check(gated["ok"], "Period III with its sealed loft still validates",
            f"{[str(f) for f in gated['errors'][:2]]}")
    table = routes.route_table(
        [engineio.strip_private(m) for m in app.maps],
        app.tileset, gated["grids"])
    closed = [r for r in table
              if r["requirement"] == "gated" and not r["reachable"]]
    s.check(len(closed) == 1, "the loft gate reports closed as declared")
    s.check(s.shot("03-period-three-gate"), "captured Period III")

    # ---- the successful control -----------------------------------------
    app.open_map("watermill_ii")
    app.set_brush("T")
    app.doc.paint(5, 20, "T")
    box.asked.clear()
    box.errors.clear()
    app.on_save()
    s.check(box.asked == [], "a clean save asks nothing",
            f"{[t for t, _ in box.asked]}")
    s.check(not app.doc.dirty, "the control save promoted")
    after = hashes(live)
    changed = sorted(k for k in after if before.get(k) != after[k])
    s.check(changed == ["maps/watermill_ii.json"],
            "and promoted ONLY the edited map", f"{changed}")
    s.check(s.shot("04-control-saved"), "captured the successful control")

    # ============================================= the artwork workflow ==
    panel = app.on_open_art()
    app.win.update()
    s.check(panel.win.winfo_exists(), "the art panel opened")
    panel.messagebox = box
    panel.select_tile("bank_dry")
    panel.select_metatile("riverbank")
    app.win.update()
    s.check(panel.tile_name == "bank_dry", "the riverbank tile is selected")
    text = panel.report.get("1.0", "end")
    s.check("period(s) 1, 2, 3" in text,
            "the panel shows the tile shared across all three periods")
    s.check("tiles             39 of 128" in text or "of 128" in text,
            "and the EFFECTIVE tile capacity, not the declared 256")
    s.check("SEPARATE budget" in text,
            "with the RESMAP budget named as separate")
    s.check(s.shot("05-art-panel-sharing", panel.win), "captured the sharing report")

    # ---- a GLOBAL edit: paint the shared tile ---------------------------
    before_pixels = list(panel.sheet.tile("bank_dry"))
    # ONE press, then motion, then ONE release -- a stroke. Pressing eight
    # times reset the undo snapshot on every pixel, so the undo only took back
    # the last one.
    panel.set_colour(2)
    panel.pixels.event_generate("<Button-1>", x=artpanel.PIXEL_SCALE // 2,
                                y=artpanel.PIXEL_SCALE // 2)
    for x in range(1, art.TILE_PX):
        panel.pixels.event_generate(
            "<B1-Motion>", x=x * artpanel.PIXEL_SCALE + artpanel.PIXEL_SCALE
            // 2, y=artpanel.PIXEL_SCALE // 2)
    panel.pixels.event_generate(
        "<ButtonRelease-1>",
        x=(art.TILE_PX - 1) * artpanel.PIXEL_SCALE + artpanel.PIXEL_SCALE // 2,
        y=artpanel.PIXEL_SCALE // 2)
    app.win.update()
    s.check(panel.sheet.tile("bank_dry")[0] != before_pixels[0],
            "the shared tile was painted",
            repr(panel.sheet.tile("bank_dry")[0]))
    s.check(app.art_dirty, "the artwork is marked dirty")
    s.check(s.shot("06-global-edit", panel.win), "captured the global edit")

    # ---- undo it --------------------------------------------------------
    panel.undo()
    app.win.update()
    s.check(panel.sheet.tile("bank_dry") == before_pixels,
            "undo restored the shared tile exactly")
    s.check(s.shot("07-global-edit-undone", panel.win), "captured the undo")

    # ---- a LOCAL copy for Period III only -------------------------------
    legends_before = {name: dict(app.by_name[name].get("legend") or {})
                      for name in sorted(app.by_name)}
    plan = panel.on_local_copy(scope=["watermill_iii"], suffix="_weathered",
                               confirm=False)
    app.win.update()
    s.check(plan is not None, "the local copy was planned and applied")
    s.check(panel.sheet.has("bank_dry_weathered"),
            "the variant tile exists")
    s.check(any(mt["name"] == "riverbank_weathered"
                for mt in app.tileset["metatiles"]),
            "the variant metatile exists")
    s.check(app.by_name["watermill_iii"]["legend"]["W"]
            == "riverbank_weathered",
            "Period III's legend points at the variant")
    for name in ("watermill_i", "watermill_ii"):
        s.check(app.by_name[name]["legend"] == legends_before[name],
                f"{name}'s legend is UNCHANGED")

    # ---- weather it, then save the compound edit ------------------------
    panel.select_tile("bank_dry_weathered")
    weathered = ["3.3..3.3", ".33.33..", "3..33..3", ".3..3.33",
                 "3.33..3.", "..3.33.3", "3.3..33.", ".33.3..3"]
    panel.sheet.set_tile("bank_dry_weathered", weathered)
    app.art_dirty = True
    panel.refresh()
    app.win.update()
    s.check(s.shot("08-period-three-variant", panel.win), "captured the variant")

    # CAPTURED BEFORE THE SAVE. A successful save clears the timeline -- every
    # recorded "before" refers to bytes that are no longer on disk -- so the
    # compound entry has to be read while it is still there.
    history_before_save = list(panel.history_entries())
    box.asked.clear()
    box.errors.clear()
    app.on_save()
    s.check(not any("Refused by" in t for t, _ in box.asked)
            and box.errors == [],
            "the compound save was not refused",
            f"asked={[t for t, _ in box.asked]} "
            f"errors={[t for t, _ in box.errors]} "
            f"first={(box.asked[0][1][:200] if box.asked else '')}")
    s.check(not app.art_dirty and not app.ts_dirty,
            "the artwork is saved")
    final = hashes(live)
    changed = sorted(k for k in final if after.get(k) != final[k])
    s.check("tiles/watermill.tiles" in changed, f"the sheet was written: {changed}")
    s.check("tilesets/watermill.json" in changed, "and the tileset")
    s.check("maps/watermill_iii.json" in changed,
            "and Period III, whose legend was repointed")
    s.check("maps/watermill_i.json" not in changed
            and "maps/watermill_ii.json" not in changed,
            "and NOT Periods I and II", f"{changed}")
    s.check(s.shot("09-variant-saved", panel.win), "captured the saved variant")

    # ---- one undo takes the whole compound edit back --------------------
    s.check(any("local copy" in h for h in history_before_save),
            "the compound edit was ONE history entry",
            f"{history_before_save[-2:]}")
    s.check(not app.history.can_undo,
            "and the save cleared the timeline, as MAP-3 requires")
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--root", default="fixtures/watermill-art")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        import tkinter as tk
    except Exception as exc:
        print(f"SKIPPED: no Tk ({exc})")
        return 3

    eng = compiler.EngineRef.discover(pathlib.Path(a.engine))
    work = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-map2-gui-"))
    live = work / "watermill-art"
    shutil.copytree(a.root, live, symlinks=True)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    win = tk.Tk()
    rc = 0
    try:
        app = editor.EditorApp(win, live, eng, "watermill_i",
                               draft_root=work / "drafts")
        win.update()
        s = run(app, out, live, a.root)
        rc = 1 if s.failed else 0
        (out / "gui-map2.json").write_text(engineio.dump_json({
            "display": __import__("os").environ.get("DISPLAY"),
            "tk_version": str(tk.TkVersion),
            "python": sys.version.split()[0],
            "steps": s.steps, "failed": s.failed,
            "result": "PASS" if rc == 0 else "FAIL",
        }))
        print(f"\n{len(s.steps) - s.failed} passed, {s.failed} failed, of "
              f"{len(s.steps)}")
    except Exception:
        traceback.print_exc()
        rc = 1
    finally:
        try:
            win.destroy()
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
