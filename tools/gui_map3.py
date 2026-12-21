#!/usr/bin/env python3
"""Drive the real editor for MAP-3: the acceptance walkthrough and the gestures.

The assignment's acceptance run, performed through the actual widgets:

    Use Watermill Period II. Move the bridge and its landmark together, inspect
    the route, undo, redo, save, close and reopen. Check Periods I and III
    remain unchanged. Remove the only crossing and demonstrate refusal. Restore
    a legal crossing.

plus the new gestures AT A ZOOMED AND SCROLLED VIEW, which is where a
coordinate mistake hides, and a pixel art change through the same save path.

    python3 tools/gui_map3.py --engine <engine> --root <tree> --out <dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (art, compiler, document, editor, engineio, export,
                    gestures, periods, routes)
from gui_smoke import FakeBox, Smoke                   # noqa: E402

BRIDGE_OLD_ROW, BRIDGE_NEW_ROW = 12, 7
BRIDGE_COLS = (14, 15, 16, 17)


def hashes(root):
    return export.tree_hashes(root)


def click(app, x, y, button=1, motion_to=None):
    """A real Tk event at a MAP cell, converted the way the editor converts it.

    The screen position is derived from the canvas position minus the current
    scroll offset, so this is correct at any zoom and any scroll -- which is the
    whole point of driving it this way rather than poking the document.
    """
    cx, cy = gestures.canvas_from_cell(x, y, app.cell_px)
    sx = cx - app.canvas.canvasx(0) + app.cell_px // 2
    sy = cy - app.canvas.canvasy(0) + app.cell_px // 2
    app.canvas.event_generate(f"<Button-{button}>", x=int(sx), y=int(sy))
    if motion_to is not None:
        for (mx, my) in motion_to:
            mcx, mcy = gestures.canvas_from_cell(mx, my, app.cell_px)
            app.canvas.event_generate(
                "<B1-Motion>",
                x=int(mcx - app.canvas.canvasx(0) + app.cell_px // 2),
                y=int(mcy - app.canvas.canvasy(0) + app.cell_px // 2))
    if button == 1:
        last = motion_to[-1] if motion_to else (x, y)
        lcx, lcy = gestures.canvas_from_cell(last[0], last[1], app.cell_px)
        app.canvas.event_generate(
            "<ButtonRelease-1>",
            x=int(lcx - app.canvas.canvasx(0) + app.cell_px // 2),
            y=int(lcy - app.canvas.canvasy(0) + app.cell_px // 2))
    app.win.update()


def hover(app, x, y):
    cx, cy = gestures.canvas_from_cell(x, y, app.cell_px)
    app.canvas.event_generate(
        "<Motion>", x=int(cx - app.canvas.canvasx(0) + app.cell_px // 2),
        y=int(cy - app.canvas.canvasy(0) + app.cell_px // 2))
    app.win.update()


def run(app, out, live, source_root) -> Smoke:
    s = Smoke(app, out)
    box = FakeBox()
    app.messagebox = box
    box.answer = True

    # =================================== the view: zoom, fit, native, pan
    s.check(app.doc.name == "watermill_ii", "Period II is open", app.doc.name)
    s.check("2: watermill_ii" in app.period_choice.get(),
            "the period selector shows which period this is",
            app.period_choice.get())
    s.check(len(app.period_box.cget("values")) == 3,
            "and offers all three periods of the place")
    s.check(len(app._browser_buttons) >= 14,
            "the illustrated metatile browser is populated",
            f"{len(app._browser_buttons)} brushes")
    s.check(s.shot("01-opened"), "captured the editor on Period II")

    app.on_native()
    s.check(app.zoom == 1, "native scale")
    app.on_fit()
    fitted = app.zoom
    s.check(fitted >= 1, f"fit map chose {fitted}x")
    app.set_zoom(3)
    s.check(app.zoom == 3, "zoom to 3x")
    for key in ("collision", "entrances", "npcs", "routes", "screen"):
        app.overlay_vars[key].set(1)
    app.redraw()
    app.win.update()
    s.check(s.shot("02-overlays-at-3x"), "captured every overlay at 3x")

    # ======================================== gestures, zoomed AND scrolled
    app.canvas.xview_moveto(0.25)
    app.canvas.yview_moveto(0.30)
    app.win.update()
    scrolled_x = app.canvas.canvasx(0)
    s.check(scrolled_x > 0, "the view is scrolled", f"canvasx(0)={scrolled_x}")

    hover(app, 20, 19)
    s.check("( 20, 19)" in app.coords.cget("text"),
            "the coordinate readout is right when zoomed AND scrolled",
            app.coords.cget("text"))

    app._pick_tool("eyedropper")
    click(app, 14, 12)
    s.check(app.brush == app.doc.char_at(14, 12),
            "eyedropper picked up the cell under the cursor at 3x",
            f"brush {app.brush!r}")

    app._pick_tool("pencil")
    app.set_brush("T")
    before_rev = app.doc.revision
    click(app, 3, 19, motion_to=[(4, 19), (5, 19), (6, 19), (7, 19)])
    painted = [x for x in range(3, 8) if app.doc.char_at(x, 19) == "T"]
    s.check(len(painted) == 5, "a pencil DRAG painted the whole stroke",
            f"{painted}")
    s.check(len(app.history.entries()) == 1,
            "and it is ONE history entry", f"{app.history.entries()}")
    app.on_undo()
    s.check(app.doc.revision == before_rev, "one undo took the stroke back")

    app._pick_tool("rectangle")
    click(app, 2, 17, motion_to=[(5, 20), (6, 21)])
    rect_cells = [(x, y) for y in range(17, 22) for x in range(2, 7)
                  if app.doc.char_at(x, y) == "T"]
    s.check(len(rect_cells) >= 20, "a rectangle filled its box",
            f"{len(rect_cells)} cells")
    s.check(len(app.history.entries()) == 1, "as ONE entry")
    app.on_undo()

    app._pick_tool("fill")
    app.set_brush(",")
    click(app, 25, 21)
    filled = len([1 for row in app.doc.map["rows"] for c in row if c == ","])
    s.check(filled > 50, "contiguous fill from the CLICKED cell spread",
            f"{filled} cells now hold ','")
    s.check(app.doc.char_at(25, 21) == ",", "including the seed")
    s.check(app.doc.char_at(14, 12) != ",",
            "and it did not cross the river or the path")
    app.on_undo()
    s.check(app.doc.char_at(25, 21) != ",", "undone")

    # COPY SOMETHING DISTINCTIVE. A first pass copied grass onto grass: the
    # paste changed nothing, `paint_many` reported zero and no history entry
    # was pushed -- which is correct behaviour and a useless test. Rows 14-15
    # at the fence carry the fence and its gap.
    app._pick_tool("select")
    click(app, 18, 14, motion_to=[(20, 15)])
    s.check(app.selection is not None, "a selection was made", app.selection)
    app.on_copy()
    s.check(app.clip is not None and app.clip.width == 3,
            "copied a 3x2 block", str(app.clip))
    s.check(any(c != app.clip.cells[0][0] for row in app.clip.cells
                for c in row)
            or app.clip.cells[0][0] != app.doc.char_at(6, 18),
            "and the block differs from where it is going")
    hover(app, 6, 18)
    app.on_paste()
    s.check(app._drag and app._drag["kind"] == "paste",
            "paste is previewing, not committed")
    s.check(s.shot("03-paste-preview"), "captured the paste preview")
    app.on_cancel()
    s.check(app._drag is None and app.selection is None,
            "Escape cancelled the paste and the selection")
    s.check(not app.doc.dirty, "and nothing was written to the document")

    hover(app, 6, 18)
    app.on_paste()
    click(app, 6, 18)
    s.check(app.doc.dirty, "a committed paste did change the map",
            f"clip={app.clip.cells} target="
            f"{[app.doc.char_at(x, 18) for x in (6, 7, 8)]}")
    s.check(len(app.history.entries()) == 1, "as ONE entry")
    app.on_undo()

    app._pick_tool("pencil")
    s.check(not app.doc.dirty, "back to the saved state before acceptance",
            app.state_label.cget("text"))

    # ====================================== acceptance: move the bridge
    before = hashes(live)
    app.set_brush("H")
    click(app, 14, BRIDGE_NEW_ROW,
          motion_to=[(x, BRIDGE_NEW_ROW) for x in (15, 16, 17)])
    app.set_brush("W")
    click(app, 14, BRIDGE_OLD_ROW)
    click(app, 17, BRIDGE_OLD_ROW)
    app.set_brush("~")
    click(app, 15, BRIDGE_OLD_ROW)
    click(app, 16, BRIDGE_OLD_ROW)
    s.check(app.doc.map["rows"][BRIDGE_NEW_ROW][14:18] == "HHHH",
            "the bridge is painted on row 7",
            repr(app.doc.map["rows"][BRIDGE_NEW_ROW][14:18]))
    s.check(app.doc.map["rows"][BRIDGE_OLD_ROW][14:18] == "W~~W",
            "and row 12 is water again",
            repr(app.doc.map["rows"][BRIDGE_OLD_ROW][14:18]))

    result = app._validate_with(app.doc.map)
    s.check(not result["ok"],
            "the route to the un-moved landmark now fails",
            f"{[f.code for f in result['errors']]}")
    app.refresh_report(result)
    s.check(s.shot("04-landmark-left-behind"),
            "captured the editor refusing the un-moved landmark")

    moved = app.on_move_landmark("bridge_west", to=(14, BRIDGE_NEW_ROW),
                                 confirm=False)
    s.check(moved == (14, BRIDGE_NEW_ROW), "moved bridge_west deliberately")
    app.on_move_landmark("bridge_east", to=(17, BRIDGE_NEW_ROW),
                         confirm=False)
    after = app._validate_with(app.doc.map)
    s.check(after["ok"], "moving the landmarks with the terrain clears it",
            f"{[str(f) for f in after['errors'][:2]]}")

    # ---- inspect the route ---------------------------------------------
    authored = engineio.strip_private(app.doc.map)
    grid = app._result["grids"][app.doc.name]
    table = routes.route_table([authored], app.tileset, {app.doc.name: grid})
    required = [r for r in table if r["requirement"] == "required"]
    s.check(all(r["reachable"] for r in required),
            f"all {len(required)} required routes walk",
            f"{[(r['to'], r['steps']) for r in required]}")
    crossing = next(r for r in required if r["to"] == "landmark:mill_door")
    s.check(crossing["steps"] and crossing["steps"] > 21,
            "and the walk to the mill door is longer via row 7",
            f"{crossing['steps']} steps")
    app.overlay_vars["routes"].set(1)
    app.redraw()
    s.check(s.shot("05-route-inspected"), "captured the route overlay")

    # ---- undo, redo ------------------------------------------------------
    depth = len(app.history.entries())
    for _ in range(depth):
        app.on_undo()
    s.check(not app.doc.dirty, "undone all the way back to the saved state")
    s.check(app.doc.map["rows"][BRIDGE_OLD_ROW][14:18] == "HHHH",
            "the bridge is on row 12 again",
            repr(app.doc.map["rows"][BRIDGE_OLD_ROW][14:18]))
    for _ in range(depth):
        app.on_redo()
    s.check(app.doc.map["rows"][BRIDGE_NEW_ROW][14:18] == "HHHH",
            "redo put it back on row 7")
    s.check(periods.landmarks(app.doc.map)["bridge_west"]
            == (14, BRIDGE_NEW_ROW), "landmark included")

    # ---- save, close, reopen --------------------------------------------
    box.asked.clear()
    app.on_save()
    s.check(not any("Refused by" in t for t, _ in box.asked),
            "the save passed every gate",
            f"{[t for t, _ in box.asked]}")
    s.check(not app.doc.dirty, "and cleared the unsaved state")
    saved_rev = app.doc.revision
    changed = sorted(k for k in hashes(live) if before.get(k) != hashes(live)[k])
    s.check(changed == ["maps/watermill_ii.json"],
            "ONLY Period II was written", f"{changed}")

    app.open_map("watermill_i")
    app.open_map("watermill_ii")
    s.check(app.doc.revision == saved_rev,
            "closing and reopening the map shows the saved change",
            f"{saved_rev} -> {app.doc.revision}")
    s.check(app.doc.map["rows"][BRIDGE_NEW_ROW][14:18] == "HHHH",
            "the moved bridge is still there after reopening")
    s.check(not app.history.can_undo,
            "the timeline was cleared by the save: every recorded 'before' "
            "referred to bytes that are no longer on disk")
    s.check(s.shot("06-saved-and-reopened"), "captured after save and reopen")

    # ---- Periods I and III unchanged -------------------------------------
    for name in ("watermill_i", "watermill_iii", "mill_interior"):
        live_bytes = (live / "maps" / f"{name}.json").read_bytes()
        src_bytes = (pathlib.Path(source_root) / "maps"
                     / f"{name}.json").read_bytes()
        s.check(live_bytes == src_bytes, f"{name} is byte-identical")

    # =============================== remove the only crossing -> refusal
    app.open_map("watermill_i")
    s.check(app.doc.name == "watermill_i", "Period I open")
    i_before = hashes(live)
    app.set_brush("W")
    click(app, 14, BRIDGE_OLD_ROW)
    click(app, 17, BRIDGE_OLD_ROW)
    app.set_brush("~")
    click(app, 15, BRIDGE_OLD_ROW)
    click(app, 16, BRIDGE_OLD_ROW)
    s.check(app.doc.map["rows"][BRIDGE_OLD_ROW][14:18] == "W~~W",
            "Period I's only crossing is gone")
    box.asked.clear()
    app.on_save()
    titles = [t for t, _ in box.asked]
    s.check(any("Refused by the toolkit's validator" in t for t in titles),
            "the save is REFUSED, attributed to the validator", f"{titles}")
    msgs = [m for t, m in box.asked if "Refused by" in t]
    s.check(msgs and "ROUTE_UNREACHABLE" in msgs[0],
            "with the accurate diagnostic",
            (msgs[0][:100] if msgs else ""))
    s.check(hashes(live) == i_before, "EVERY live hash unchanged")
    s.check(app.doc.dirty, "and the edits are retained")
    drafts = sorted(pathlib.Path(app.draft_root).glob("*"))
    s.check(bool(drafts), "a labelled draft was written outside the tree",
            f"{[p.name for p in drafts]}")
    s.check(drafts and (drafts[0] / "DRAFT-NOT-A-RESOURCE-TREE.md").is_file(),
            "and it is clearly labelled")
    s.check(s.shot("07-refused-no-crossing"), "captured the refusal")

    # ---- a diagnostic centres its cell ----------------------------------
    codes = [f.code for f in app._findings]
    idx = codes.index("ROUTE_UNREACHABLE") if "ROUTE_UNREACHABLE" in codes \
        else 0
    app.diag_list.selection_clear(0, "end")
    app.diag_list.selection_set(idx)
    app.on_diagnostic()
    s.check("ROUTE_UNREACHABLE" in app.status.cget("text"),
            "selecting the diagnostic reported its cell",
            app.status.cget("text"))

    # ---- restore a legal crossing ---------------------------------------
    while app.history.can_undo:
        app.on_undo()
    s.check(not app.doc.dirty, "undone back to the legal crossing")
    box.asked.clear()
    app.on_save()
    s.check(hashes(live)["maps/watermill_i.json"]
            == i_before["maps/watermill_i.json"],
            "Period I is back to its authored bytes")

    # ================================ a pixel change through the same path
    panel = app.on_open_art()
    panel.messagebox = box
    app.win.update()
    panel.select_tile("plank_l")
    panel.set_colour(3)
    panel.tool_var.set("fill")
    panel._set_tool()
    from nesmap import artpanel as _ap
    seed = _ap.PIXEL_SCALE + _ap.PIXEL_SCALE // 2
    panel.pixels.event_generate("<Button-1>", x=seed, y=seed)
    app.win.update()
    s.check(app.art_dirty, "the pixel fill marked the artwork dirty")
    s.check(len(app.history.entries()) >= 1,
            "and went on the SHARED timeline",
            f"{app.history.entries()[-1:]}")
    s.check("from (1,1)" in (app.history.entries()[-1] or ""),
            "seeded at the clicked pixel, not (0,0) -- D10",
            f"{app.history.entries()[-1:]}")
    s.check(s.shot("08-pixel-fill", panel.win), "captured the pixel fill")

    box.asked.clear()
    app.on_save()
    s.check(not any("Refused by" in t for t, _ in box.asked),
            "the artwork save passed the same gates",
            f"{[t for t, _ in box.asked]}")
    final = sorted(k for k in hashes(live)
                   if i_before.get(k) != hashes(live)[k])
    s.check("tiles/watermill.tiles" in final,
            "the tile sheet was written through the same save path",
            f"{final}")
    s.check(not app.art_dirty, "and the artwork is saved")
    s.check(s.shot("09-art-saved"), "captured after the art save")
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--root", default="review/watermill-review")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        import tkinter as tk
    except Exception as exc:
        print(f"SKIPPED: no Tk ({exc})")
        return 3

    eng = compiler.EngineRef.discover(pathlib.Path(a.engine))
    work = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-map3-gui-"))
    live = work / "tree"
    shutil.copytree(a.root, live, symlinks=True)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    win = tk.Tk()
    rc = 0
    try:
        app = editor.EditorApp(win, live, eng, "watermill_ii",
                               draft_root=work / "drafts")
        win.update()
        s = run(app, out, live, a.root)
        rc = 1 if s.failed else 0
        (out / "gui-map3.json").write_text(engineio.dump_json({
            "display": __import__("os").environ.get("DISPLAY"),
            "tk_version": str(tk.TkVersion),
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "can_fsync_dir": export.CAN_FSYNC_DIR,
            "durability": export.durability_note(),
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
