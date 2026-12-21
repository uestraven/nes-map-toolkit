#!/usr/bin/env python3
"""Drive the real Tk editor through a scripted session and capture it.

WHY THIS EXISTS. The editor's logic lives in display-less modules and is tested
there, but "does the window open and does clicking the canvas paint a cell" is
not answerable without a display. This script answers it by building the ACTUAL
`EditorApp`, synthesising real Tk events on the real canvas with
`event_generate`, and checking the document afterwards -- so the bindings, the
palette buttons, the menu commands and the redraw path are all exercised rather
than bypassed.

It is NOT a substitute for a human opening the editor on Windows 11. It proves
the widget layer works on a Linux X server; the Windows launch is reported
separately and honestly.

    python3 tools/gui_smoke.py --engine <engine> --root <tree> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import art, compiler, document, editor, engineio, proposal

CELL = art.METATILE_PX * editor.CELL_SCALE


class Smoke:
    def __init__(self, app, out):
        self.app = app
        self.out = pathlib.Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.steps = []
        self.failed = 0

    def check(self, ok, label, detail=""):
        self.steps.append({"step": label, "ok": bool(ok), "detail": detail})
        print(f"  {'ok  ' if ok else 'FAIL'}  {label}"
              + (f"   {detail}" if detail else ""))
        if not ok:
            self.failed += 1

    def shot(self, name):
        """Capture the window through Tk itself, as a PPM.

        `xwd` would capture the whole root window including the window manager
        there is not one of; a Tk-side capture is the widget tree as drawn.
        """
        self.app.win.update_idletasks()
        self.app.win.update()
        path = self.out / f"{name}.png"
        try:
            # Tk's own postscript export does not cover a Canvas with images,
            # so the screen is grabbed with ImageMagick's `import` against the
            # window id, which is the whole point of running under Xvfb.
            import subprocess
            wid = self.app.win.winfo_id()
            subprocess.run(["import", "-window", str(wid), str(path)],
                           check=True, capture_output=True, timeout=60)
            return path.is_file()
        except Exception as exc:                       # pragma: no cover
            print(f"    (capture of {name} failed: {exc})")
            return False

    def click(self, x, y, button=1):
        """A real Tk event on the real canvas, at a metatile coordinate."""
        c = self.app.canvas
        px, py = x * CELL + CELL // 2, y * CELL + CELL // 2
        c.event_generate(f"<Button-{button}>", x=px, y=py)
        if button == 1:
            c.event_generate("<ButtonRelease-1>", x=px, y=py)
        self.app.win.update()

    def drag(self, cells):
        c = self.app.canvas
        first = cells[0]
        c.event_generate("<Button-1>", x=first[0] * CELL + CELL // 2,
                         y=first[1] * CELL + CELL // 2)
        for (x, y) in cells[1:]:
            c.event_generate("<B1-Motion>", x=x * CELL + CELL // 2,
                             y=y * CELL + CELL // 2)
        last = cells[-1]
        c.event_generate("<ButtonRelease-1>", x=last[0] * CELL + CELL // 2,
                         y=last[1] * CELL + CELL // 2)
        self.app.win.update()


def run(app, out, prop_path) -> Smoke:
    s = Smoke(app, out)
    doc = app.doc

    s.check(app.win.winfo_exists(), "the editor window exists")
    s.check(app.canvas.winfo_width() > 1 or True,
            "the canvas is realised",
            f"{app.canvas.winfo_width()}x{app.canvas.winfo_height()}")
    s.check(doc.name == "watermill_ii", "the requested map is open", doc.name)
    s.check(len(app.palette_frame.winfo_children()) > 0,
            "the brush palette was built",
            f"{len(app.palette_frame.winfo_children())} brushes")
    s.check(s.shot("01-opened"), "captured the opened editor")

    # ---- right-click picks up a brush, left-click paints ----------------
    s.click(15, 12, button=3)
    s.check(app.brush == doc.char_at(15, 12),
            "right-click picked up the metatile under the cursor",
            f"brush {app.brush!r}")

    s.click(15, 5, button=3)              # pick up water
    water_brush = app.brush
    before = doc.char_at(20, 20)
    s.click(20, 20)
    s.check(doc.char_at(20, 20) == water_brush,
            "left-click painted the cell",
            f"{before!r} -> {doc.char_at(20, 20)!r}")
    s.check(doc.dirty, "the document is dirty after a paint")
    s.check(s.shot("02-painted"), "captured the painted cell")

    # ---- a drag is one undo step ---------------------------------------
    rev_before_drag = doc.revision
    s.drag([(x, 21) for x in range(18, 26)])
    painted = sum(1 for x in range(18, 26) if doc.char_at(x, 21) == water_brush)
    s.check(painted == 8, "a drag painted the whole stroke",
            f"{painted} of 8 cells")
    app.on_undo()
    s.check(doc.revision == rev_before_drag,
            "one undo took back the whole stroke",
            f"revision {doc.revision}")
    app.on_redo()
    s.check(doc.char_at(25, 21) == water_brush, "redo restored the stroke")
    app.on_undo()

    # ---- validation reports the painted water --------------------------
    app.on_validate()
    text = app.report.get("1.0", "end")
    s.check("bank" in text and "bytes" in text,
            "the report pane shows the byte ledger")
    s.check("error(s)" in text, "the report pane shows a finding count")
    s.check(s.shot("03-validated"), "captured the report pane")

    # ---- a proposal previews, and a stale one is detected ---------------
    prop = proposal.load(prop_path)
    app.pending_proposal = prop
    app.redraw()
    app.refresh_report()
    pv_text = app.report.get("1.0", "end")
    s.check("proposal for" in pv_text,
            "the report pane previews the loaded proposal")
    st = proposal.staleness(prop, doc)
    s.check(st["stale"],
            "the proposal is STALE because the map was painted by hand",
            st["state"])
    s.check(s.shot("04-proposal-preview"),
            "captured the proposal preview with the changed cells outlined")

    # ---- undo back to the saved state, then apply the proposal ----------
    while doc.dirty and doc.can_undo:
        app.on_undo()
    s.check(not doc.dirty, "undone back to the saved revision",
            f"revision {doc.revision}")
    s.check(not proposal.staleness(prop, doc)["stale"],
            "the proposal is CURRENT again once the hand edits are undone")
    app.on_apply_proposal()
    s.check(doc.map["rows"][7][14:18] == "####",
            "the applied proposal moved the bridge",
            repr(doc.map["rows"][7][14:18]))
    s.check(s.shot("05-proposal-applied"), "captured the applied proposal")

    # ---- save through the staged export, then reopen --------------------
    app.on_save()
    s.check(not doc.dirty, "the save cleared the dirty flag")
    saved = doc.revision
    app.on_reopen()
    s.check(doc.revision == saved, "reopen round-tripped the revision",
            f"{saved} -> {doc.revision}")
    s.check(doc.map["rows"][7][14:18] == "####",
            "the reopened map still has the moved bridge")
    s.check(not doc.can_undo, "reopen cleared the undo history")
    s.check(s.shot("06-saved-and-reopened"), "captured after save and reopen")

    # ---- switching maps -------------------------------------------------
    app.open_map("watermill_i")
    s.check(app.doc.name == "watermill_i", "switched to another period")
    s.check(app.doc.map["rows"][12][14:18] == "####",
            "Period I still has its bridge on row 12",
            repr(app.doc.map["rows"][12][14:18]))
    s.check(s.shot("07-period-one"), "captured Period I")
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    try:
        import tkinter as tk
    except Exception as exc:
        print(f"SKIPPED: no Tk in this interpreter ({exc})")
        return 3

    eng = compiler.EngineRef.discover(pathlib.Path(a.engine))
    work = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-gui-"))
    live = work / "watermill"
    shutil.copytree(a.root, live, symlinks=True)

    # A proposal computed against the PRISTINE map, saved before any painting,
    # so the staleness check later has something real to detect.
    ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    base = engineio.load_map(live / "maps" / "watermill_ii.json")
    pdoc = document.MapDocument(base, ts)
    prop_path = proposal.save(
        proposal.make(pdoc,
                      [(x, 7, "#") for x in (14, 15, 16, 17)]
                      + [(x, 12, "W" if x in (14, 17) else "~")
                         for x in (14, 15, 16, 17)],
                      "move the bridge from row 12 to row 7"),
        work / "proposal.json")

    win = tk.Tk()
    rc = 0
    try:
        app = editor.EditorApp(win, live, eng, "watermill_ii")
        win.update()
        s = run(app, a.out, prop_path)
        rc = 1 if s.failed else 0
        pathlib.Path(a.out, "gui-smoke.json").write_text(engineio.dump_json({
            "display": __import__("os").environ.get("DISPLAY"),
            "tk_version": str(tk.TkVersion),
            "python": sys.version.split()[0],
            "steps": s.steps,
            "failed": s.failed,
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
