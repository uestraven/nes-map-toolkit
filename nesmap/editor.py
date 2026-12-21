"""The visual map editor: Tk, no third-party packages, no code to write.

WHY TK AND NOTHING ELSE. The Executive edits on Windows 11 and must not have to
install anything: `tkinter` ships with the python.org Windows installer, and
Tk's `PhotoImage` reads the PPM this toolkit's rasteriser already produces. A
Qt or web editor would add an install step, a build step, or a browser, and
every one of those is a thing that can be broken on the day a map is due.

THE GUI LAYER IS DELIBERATELY THIN. Every decision this editor makes --
whether an edit is legal, what a proposal would change, whether a proposal is
stale, what the byte ledger says, whether an export may be promoted -- is made
in `nesmap.document`, `nesmap.proposal`, `nesmap.validate` and
`nesmap.compiler`, which have no Tk import and are tested headlessly. What is
HERE is layout, input and drawing. That split is the reason a machine with no
display can still prove the editing workflow works.

Keys: left-click paints, right-click picks up the metatile under the cursor,
Ctrl-Z undoes, Ctrl-Y / Ctrl-Shift-Z redoes, Ctrl-S saves, Ctrl-R reopens.
"""

from __future__ import annotations

import copy
import pathlib
import sys

from . import (art, capacity, compiler, document, engineio, export, periods,
               proposal, render, shared, validate)

CELL_SCALE = 2                     # screen pixels per NES pixel; 32 px a cell
PALETTE_SCALE = 2


def _require_tk():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:                       # pragma: no cover - env
        raise SystemExit(
            f"the editor needs Python's bundled Tk support, which this "
            f"interpreter does not have ({exc}).\n"
            f"  Windows: the python.org installer includes it -- keep "
            f"\"tcl/tk and IDLE\" ticked.\n"
            f"  Debian/Ubuntu: apt install python3-tk\n"
            f"  The rest of the toolkit (validate, ledger, roundtrip, render, "
            f"preview, apply) needs no Tk and works without it.")
    return tk, ttk, filedialog, messagebox


class EditorApp:
    """One resource tree, one open map, one undo history."""

    def __init__(self, root_tk, resource_root, engine, open_map=None,
                 draft_root=None):
        self.tk, self.ttk, self.filedialog, self.messagebox = _require_tk()
        self.win = root_tk
        self.resource_root = pathlib.Path(resource_root)
        self.engine = engine
        self.limits = engine.limits()
        self.bank_bytes = engine.bank_bytes()
        # WHERE A REFUSED SAVE MAY GO, and it is NOT inside the resource tree:
        # a draft dropped beside the maps would be compiled by the next build.
        self.draft_root = pathlib.Path(
            draft_root or self.resource_root.parent /
            f"{self.resource_root.name}-drafts")

        self.tileset_path = engineio.resource_root_tileset(self.resource_root)
        self.tileset = engineio.load_tileset(self.tileset_path)
        self.tileset_rel = str(pathlib.Path(self.tileset_path)
                               .relative_to(self.resource_root))
        # A STRUCTURE-PRESERVING SHEET, not a {name: rows} dict. The authored
        # sheet carries a licence header and section comments between the
        # tiles, and a dict cannot put them back. See `art.TileSheet`.
        self.sheet = art.TileSheet.load(
            self.resource_root / self.tileset["tile_sheet"])
        self.maps = engineio.resource_root_maps(self.resource_root)
        self.by_name = {m["name"]: m for m in self.maps}

        self.doc = None
        self.brush = None                 # a legend character
        self.show_landmarks = True
        self.pending_proposal = None
        self._cell_images = {}            # metatile name -> PhotoImage
        self._painting = False
        # ARTWORK DIRTINESS IS TRACKED SEPARATELY FROM THE MAP. A save must
        # rewrite only what was edited: an untouched tile sheet has to come out
        # byte-identical, and the promotion set is derived from what changed.
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty = set()         # maps whose legend the art panel
                                          # repointed, so one save carries them
        self.art = None                   # the ArtPanel, built on demand

        self._build_ui()
        self.open_map(open_map or self.maps[0]["name"])

    @property
    def tiles(self) -> dict:
        """`{name: rows}`, derived. One source of pixels, never two."""
        return self.sheet.rows

    # ------------------------------------------------------------- UI ----
    def _build_ui(self):
        tk, ttk = self.tk, self.ttk
        self.win.title("NES Map Toolkit")
        self.win.geometry("1180x820")

        bar = ttk.Frame(self.win, padding=(6, 4))
        bar.pack(side="top", fill="x")
        ttk.Label(bar, text="map").pack(side="left")
        self.map_choice = tk.StringVar()
        self.map_box = ttk.Combobox(bar, textvariable=self.map_choice,
                                    values=[m["name"] for m in self.maps],
                                    state="readonly", width=18)
        self.map_box.pack(side="left", padx=(4, 12))
        self.map_box.bind("<<ComboboxSelected>>",
                          lambda _e: self.open_map(self.map_choice.get()))

        for label, cmd in (("Save", self.on_save), ("Reopen", self.on_reopen),
                           ("Undo", self.on_undo), ("Redo", self.on_redo),
                           ("Validate", self.on_validate),
                           ("Load proposal", self.on_load_proposal),
                           ("Apply proposal", self.on_apply_proposal),
                           ("Tiles & metatiles", self.on_open_art),
                           ("Export PPM", self.on_export_ppm)):
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=2)

        self.landmark_var = tk.IntVar(value=1)
        ttk.Checkbutton(bar, text="landmarks", variable=self.landmark_var,
                        command=self.redraw).pack(side="left", padx=(12, 0))

        body = ttk.Frame(self.win)
        body.pack(side="top", fill="both", expand=True)

        left = ttk.Frame(body, padding=(6, 4))
        left.pack(side="left", fill="y")
        ttk.Label(left, text="brush").pack(anchor="w")
        self.palette_frame = ttk.Frame(left)
        self.palette_frame.pack(anchor="w", pady=(2, 8))
        self.brush_label = ttk.Label(left, text="(none)")
        self.brush_label.pack(anchor="w")

        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=6)
        ttk.Label(left, text="periods of this place").pack(anchor="w")
        # A comparison row is one line per landmark with one column per
        # period, so it is wider than any sensible panel. `wrap="none"` plus a
        # horizontal scrollbar keeps the columns aligned; wrapping would put
        # Period III's cell on the next line under Period I's and make the
        # table unreadable, which is the one thing this panel exists to be.
        period_box = ttk.Frame(left)
        period_box.pack(anchor="w", fill="x")
        self.period_text = tk.Text(period_box, width=40, height=9,
                                   wrap="none", font=("TkFixedFont", 8))
        period_xs = ttk.Scrollbar(period_box, orient="horizontal",
                                  command=self.period_text.xview)
        self.period_text.configure(xscrollcommand=period_xs.set)
        self.period_text.pack(side="top", fill="x")
        period_xs.pack(side="bottom", fill="x")

        centre = ttk.Frame(body)
        centre.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(centre, background="#101010",
                                highlightthickness=0)
        xs = ttk.Scrollbar(centre, orient="horizontal",
                           command=self.canvas.xview)
        ys = ttk.Scrollbar(centre, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.canvas.bind("<Button-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_pick)
        self.canvas.bind("<Motion>", self.on_hover)

        self.win.bind("<Control-z>", lambda _e: self.on_undo())
        self.win.bind("<Control-y>", lambda _e: self.on_redo())
        self.win.bind("<Control-Shift-Z>", lambda _e: self.on_redo())
        self.win.bind("<Control-s>", lambda _e: self.on_save())
        self.win.bind("<Control-r>", lambda _e: self.on_reopen())

        right = ttk.Frame(body, padding=(6, 4))
        right.pack(side="right", fill="y")
        ttk.Label(right, text="ledger and findings").pack(anchor="w")
        self.report = tk.Text(right, width=46, height=40, wrap="word",
                              font=("TkFixedFont", 8))
        self.report.pack(fill="both", expand=True)
        self.report.bind("<Double-Button-1>", self.on_report_click)

        self.status = ttk.Label(self.win, anchor="w", padding=(6, 3),
                                relief="sunken")
        self.status.pack(side="bottom", fill="x")

    # ------------------------------------------------------- documents ---
    def open_map(self, name):
        if self.doc is not None and self.doc.dirty \
                and not self._confirm_discard():
            self.map_choice.set(self.doc.name)
            return
        path = self.by_name[name]["_source_path"]
        self.doc = document.MapDocument(engineio.load_map(path), self.tileset)
        self.map_choice.set(name)
        self.pending_proposal = None
        self._build_palette()
        self.redraw()
        self.refresh_report()

    def _confirm_discard(self) -> bool:
        return self.messagebox.askyesno(
            "Unsaved edits",
            f"{self.doc.name} has unsaved edits. Discard them?")

    def _build_palette(self):
        for child in self.palette_frame.winfo_children():
            child.destroy()
        legend = self.doc.map.get("legend") or {}
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}
        for i, (ch, mtname) in enumerate(sorted(legend.items(),
                                                key=lambda kv: kv[1])):
            mt = by_name.get(mtname)
            if mt is None:
                continue
            img = self._metatile_image(mt, PALETTE_SCALE)
            btn = self.tk.Button(self.palette_frame, image=img,
                                 relief="raised", bd=2,
                                 command=lambda c=ch: self.set_brush(c))
            btn.image = img
            btn.grid(row=i // 4, column=i % 4, padx=1, pady=1)
            self._bind_tip(btn, f"{ch!r}  {mtname}  ({mt['collision']})")
        if legend and self.brush is None:
            self.set_brush(sorted(legend)[0])

    def _bind_tip(self, widget, text):
        widget.bind("<Enter>", lambda _e: self.status.config(text=text))

    def _metatile_image(self, mt, scale):
        key = (mt["name"], scale)
        if key not in self._cell_images:
            rows = art.metatile_rgb_rows(self.tileset, self.tiles, mt)
            self._cell_images[key] = self.tk.PhotoImage(
                data=art.to_ppm(art.scale(rows, scale)))
        return self._cell_images[key]

    def set_brush(self, ch):
        self.brush = ch
        name = (self.doc.map.get("legend") or {}).get(ch)
        self.brush_label.config(text=f"{ch!r} -> {name}")

    # ---------------------------------------------------------- drawing --
    def redraw(self):
        """Redraw the whole map.

        One PhotoImage per METATILE, placed once per cell, rather than one
        image for the whole map: a 255x128 map is 4,080x2,048 pixels and
        rebuilding that on every brush stroke is the difference between an
        editor that paints and one that stutters.
        """
        self.canvas.delete("all")
        px = art.METATILE_PX * CELL_SCALE
        legend = self.doc.map.get("legend") or {}
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}
        for y, row in enumerate(self.doc.map["rows"]):
            for x, ch in enumerate(row):
                mt = by_name.get(legend.get(ch))
                if mt is None:
                    continue
                img = self._metatile_image(mt, CELL_SCALE)
                self.canvas.create_image(x * px, y * px, image=img,
                                         anchor="nw")
        w, h = self.doc.width * px, self.doc.height * px
        self.canvas.configure(scrollregion=(0, 0, w, h))

        spawn = self.doc.map.get("spawn")
        if spawn:
            self._mark(spawn[0], spawn[1], "#00FF00", "spawn")
        for t in self.doc.map.get("transitions") or []:
            self._mark(t["at"][0], t["at"][1], "#FFFF00",
                       f"-> {t.get('to')}")
        for n in self.doc.map.get("npcs") or []:
            self._mark(n["at"][0], n["at"][1], "#FF00FF", n.get("name", "npc"))
        if self.landmark_var.get():
            for lid, (lx, ly) in periods.landmarks(self.doc.map).items():
                self._mark(lx, ly, "#00FFFF", lid)
        if self.pending_proposal:
            pv = proposal.preview(self.pending_proposal, self.doc)
            for r in pv["rows"]:
                if r["status"] == "change":
                    self._mark(r["cell"][0], r["cell"][1], "#FF4040",
                               "proposed", width=3)

    def _mark(self, x, y, colour, label, width=2):
        px = art.METATILE_PX * CELL_SCALE
        self.canvas.create_rectangle(x * px + 1, y * px + 1,
                                     (x + 1) * px - 1, (y + 1) * px - 1,
                                     outline=colour, width=width)
        self.canvas.create_text(x * px + 2, y * px + 2, text=label[:1],
                                anchor="nw", fill=colour,
                                font=("TkFixedFont", 7))

    # ------------------------------------------------------------ input --
    def _cell_at(self, event):
        px = art.METATILE_PX * CELL_SCALE
        x = int(self.canvas.canvasx(event.x)) // px
        y = int(self.canvas.canvasy(event.y)) // px
        if 0 <= x < self.doc.width and 0 <= y < self.doc.height:
            return x, y
        return None

    def on_press(self, event):
        self._painting = True
        self._stroke = []
        self.on_drag(event)

    def on_drag(self, event):
        if not self._painting or self.brush is None:
            return
        cell = self._cell_at(event)
        if cell is None:
            return
        x, y = cell
        if (x, y, self.brush) in self._stroke:
            return
        self._stroke.append((x, y, self.brush))
        # Draw the provisional cell immediately; the undoable edit is
        # committed as ONE step on release, which is what makes undo useful.
        mt = {mt["name"]: mt for mt in self.tileset["metatiles"]}.get(
            (self.doc.map.get("legend") or {}).get(self.brush))
        if mt is not None:
            px = art.METATILE_PX * CELL_SCALE
            img = self._metatile_image(mt, CELL_SCALE)
            self.canvas.create_image(x * px, y * px, image=img, anchor="nw")

    def on_release(self, _event):
        if not self._painting:
            return
        self._painting = False
        if not self._stroke:
            return
        try:
            n = self.doc.paint_many(self._stroke)
        except document.EditError as exc:
            self.messagebox.showerror("Cannot paint", str(exc))
            n = 0
        self._stroke = []
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"painted {n} cell(s); revision "
                                f"{self.doc.revision}")

    def on_pick(self, event):
        cell = self._cell_at(event)
        if cell:
            self.set_brush(self.doc.char_at(*cell))

    def on_hover(self, event):
        cell = self._cell_at(event)
        if not cell:
            return
        x, y = cell
        ch = self.doc.char_at(x, y)
        mt = self.doc.metatile_at(x, y)
        marks = [lid for lid, at in periods.landmarks(self.doc.map).items()
                 if at == (x, y)]
        self.status.config(
            text=f"({x},{y})  {ch!r} {mt['name'] if mt else '?'}"
                 f"  {mt['collision'] if mt else ''}"
                 + (f"   landmark {', '.join(marks)}" if marks else ""))

    # --------------------------------------------------------- commands --
    def on_undo(self):
        edit = self.doc.undo()
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"undo: {edit}" if edit else "nothing to undo")

    def on_redo(self):
        edit = self.doc.redo()
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"redo: {edit}" if edit else "nothing to redo")

    def _write_fn(self):
        """What a save writes into the staged tree.

        Maps AND the tileset AND the tile sheet, because MAP-2 lets all three
        be edited and a compound edit is one save. `art_dirty` and `ts_dirty`
        keep a save from rewriting artwork nobody touched -- an untouched
        resource must come out byte-identical, which is also what keeps the
        promotion set small.
        """
        target = pathlib.Path(self.doc.path).name
        doc_map = self.doc.map
        tileset = copy.deepcopy(self.tileset) if self.ts_dirty else None
        sheet_text = self.sheet.dumps() if self.art_dirty else None
        ts_rel = self.tileset_rel
        sheet_rel = self.tileset["tile_sheet"]
        # Maps whose LEGEND the art panel repointed. A local copy repoints one
        # period's legend, and that map has to be in the same save or the tree
        # is briefly inconsistent -- a legend entry naming a metatile the
        # tileset does not have yet.
        others = {name: copy.deepcopy(
                      engineio.strip_private(self.by_name[name]))
                  for name in sorted(self.legend_dirty)
                  if name != self.doc.name}

        def write_fn(tree):
            tree = pathlib.Path(tree)
            engineio.save_map(doc_map, tree / "maps" / target)
            for name, m in others.items():
                engineio.save_map(
                    m, tree / "maps" /
                    pathlib.Path(self.by_name[name]["_source_path"]).name)
            if tileset is not None:
                engineio.write_text_atomic(
                    tree / ts_rel,
                    engineio.dump_json(engineio.strip_private(tileset)))
            if sheet_text is not None:
                engineio.write_text_atomic(tree / sheet_rel, sheet_text)
        return write_fn

    def on_save(self):
        """Stage, gate, promote. THERE IS NO SAVE-ANYWAY PATH TO LIVE FILES.

        MAP-1's version offered "Save anyway?" on a validation failure and then
        called `staged_export` with no validation gate, so a map the engine
        accepts but the toolkit refuses -- terrain that strands a required
        exit -- reached live resources. MAP-2 R1 closes that:

          * the gates are built by `compiler.default_gates` and cannot be
            omitted by a call site;
          * a DESTRUCTIVE confirmation authorises `allow_destructive` and
            NOTHING ELSE, so the retry still faces validation and the compiler;
          * a SHARED-ARTWORK confirmation chooses a local copy or a global
            edit, and nothing else;
          * a validation or compiler refusal has no override at all. The
            author is offered a DRAFT outside live resources instead, which is
            where an invalid draft belongs.
        """
        result = self._validate_with(self.doc.map)
        if result["errors"]:
            self._refused("validation", "\n".join(str(f) for f in
                                                   result["errors"]), result)
            return

        res = compiler.staged_export(self._write_fn(), self.resource_root,
                                     self.engine, label="editor save")

        # ---- the destructive confirmation, which authorises ONE thing -----
        if not res["ok"] and res.get("stage") == "destructive":
            if not self.messagebox.askyesno(
                    "This save deletes authored content",
                    res["stderr"][:1500] + "\n\nSave anyway?"):
                self.status.config(text="destructive save refused; the "
                                        "previous export is intact")
                self.refresh_report(result)
                return
            res = compiler.staged_export(
                self._write_fn(), self.resource_root, self.engine,
                allow_destructive=True, label="editor save (destructive)")

        # ---- the shared-artwork confirmation: local copy or global edit ---
        if not res["ok"] and res.get("stage") == "shared":
            policy = self._ask_sharing(res)
            if policy is None:
                self.status.config(text="shared-artwork save cancelled; "
                                        "nothing was written")
                self.refresh_report(result)
                return
            res = compiler.staged_export(
                self._write_fn(), self.resource_root, self.engine,
                allow_destructive=False, shared_policy=policy,
                label=f"editor save ({policy})")

        if not res["ok"]:
            self._refused(res.get("stage"), res["stderr"], result)
            return

        self.doc._saved_revision = self.doc.revision
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        self._reload_tree()
        self.refresh_report()
        extra = ""
        if res.get("global_edits"):
            extra = f"; GLOBAL EDIT of {', '.join(res['global_edits'])}"
        elif res.get("shared"):
            extra = f"; localized {', '.join(res['shared'])}"
        self.status.config(
            text=f"saved {len(res.get('promoted_files') or [])} file(s); "
                 f"gates passed; revision {self.doc.revision}{extra}")

    def _refused(self, stage, message, result):
        """Report a refusal, attribute it, and offer a DRAFT -- not an override."""
        label = {"validation": "the toolkit's validator",
                 "compiler": "the engine's asset compiler",
                 "destructive": "the destructive-edit check",
                 "shared": "the shared-artwork check",
                 "source_drift": "the source-change check",
                 "staging": "staging"}.get(stage, str(stage))
        first = compiler.first_error_line(message) if message else ""
        if self.messagebox.askyesno(
                f"Refused by {label} -- nothing was written",
                f"{first[:1200]}\n\n"
                f"The live resources are unchanged and your edits are still "
                f"open.\n\nSave a DRAFT copy outside the live resources?"):
            self.on_save_draft()
        else:
            self.status.config(text=f"refused by {label}; live resources "
                                    f"unchanged, edits retained")
        self.refresh_report(result)

    def _ask_sharing(self, res):
        """`'localize'`, `'follow'` or None. Two questions, not one checkbox.

        A global edit changes artwork other resource trees read, so it is never
        reachable by accepting a single dialog -- the author has to decline the
        local copy and then confirm the global edit by name.
        """
        shared = ", ".join(res.get("shared") or [])
        if self.messagebox.askyesno(
                "Shared artwork",
                f"{res['stderr'][:1200]}\n\nMake a LOCAL COPY in this "
                f"resource tree? ({shared})\n\nThe shared original is left "
                f"untouched."):
            return "localize"
        if self.messagebox.askyesno(
                "GLOBAL EDIT of shared artwork",
                f"Write through to the shared original instead?\n\n{shared}"
                f"\n\nThis changes the artwork for EVERY resource tree that "
                f"links it, including the production game. There is no undo "
                f"outside version control."):
            return "follow"
        return None

    def on_save_draft(self):
        """Write the whole edited tree to a clearly labelled draft directory.

        THE ONLY PLACE AN INVALID TREE MAY BE WRITTEN. Assignment R1: an
        invalid draft is allowed outside live resources and must be clearly
        labelled. The draft carries a README saying what it is and why it did
        not pass, so a draft found later is not mistaken for a resource tree.
        """
        out = pathlib.Path(self.draft_root) / (
            f"{self.doc.name}-{self.doc.revision}")
        try:
            export.materialize(self.resource_root, out)
            self._write_fn()(out)
            result = self._validate_with(self.doc.map)
            (out / "DRAFT-NOT-A-RESOURCE-TREE.md").write_text(
                f"# DRAFT -- NOT A RESOURCE TREE\n\n"
                f"Written by the NES Map Toolkit editor because a save was "
                f"REFUSED.\n\n"
                f"* map: `{self.doc.name}`\n"
                f"* revision: `{self.doc.revision}`\n"
                f"* source tree: `{self.resource_root}`\n\n"
                f"## Why it was refused\n\n"
                + "".join(f"* {f}\n" for f in result["errors"])
                + "\n**Do not compile or ship this tree.** It exists so the "
                  "edits are not lost while they are corrected. Fix the errors "
                  "in the editor and save to the live tree; then delete this "
                  "directory.\n")
        except Exception as exc:
            self.messagebox.showerror("Could not write the draft", str(exc))
            return
        self.messagebox.showinfo(
            "Draft written",
            f"{out}\n\nLabelled DRAFT-NOT-A-RESOURCE-TREE.md. The live "
            f"resources are unchanged.")
        self.status.config(text=f"draft written to {out}")

    def _reload_tree(self):
        self.maps = engineio.resource_root_maps(self.resource_root)
        self.by_name = {m["name"]: m for m in self.maps}
        self.tileset_path = engineio.resource_root_tileset(self.resource_root)
        self.tileset = engineio.load_tileset(self.tileset_path)
        self.tileset_rel = str(pathlib.Path(self.tileset_path)
                               .relative_to(self.resource_root))
        self.sheet = art.TileSheet.load(
            self.resource_root / self.tileset["tile_sheet"])
        self._cell_images.clear()
        if self.art is not None and self.art.win.winfo_exists():
            self.art.sheet = self.sheet      # ONE sheet object, shared
            self.art.refresh()

    def on_reopen(self):
        if self.doc.dirty and not self._confirm_discard():
            return
        self.doc.reload()
        self.pending_proposal = None
        self._build_palette()
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"reopened {self.doc.name}; revision "
                                f"{self.doc.revision}")

    def on_validate(self):
        self.refresh_report(self._validate_with(self.doc.map))

    def on_open_art(self):
        """Open the pixel and metatile editor beside the map, not over it."""
        from . import artpanel
        if self.art is not None and self.art.win.winfo_exists():
            self.art.win.lift()
            return self.art
        self.art = artpanel.ArtPanel(self)
        return self.art

    def on_export_ppm(self):
        out = self.filedialog.asksaveasfilename(
            defaultextension=".ppm", initialfile=f"{self.doc.name}.ppm")
        if not out:
            return
        render.render_map_file(self.doc.map, self.tileset, self.resource_root,
                               out, CELL_SCALE)
        self.status.config(text=f"wrote {out}")

    def on_load_proposal(self):
        path = self.filedialog.askopenfilename(
            title="AI proposal", filetypes=[("proposal", "*.json")])
        if not path:
            return
        try:
            prop = proposal.load(path)
        except proposal.ProposalError as exc:
            self.messagebox.showerror("Not a proposal", str(exc))
            return
        if prop["map"] != self.doc.name:
            self.messagebox.showerror(
                "Wrong map",
                f"that proposal is for {prop['map']!r}; {self.doc.name!r} is "
                f"open")
            return
        self.pending_proposal = prop
        self.redraw()
        self.refresh_report()

    def on_apply_proposal(self):
        if not self.pending_proposal:
            self.messagebox.showinfo("No proposal", "Load a proposal first.")
            return
        st = proposal.staleness(self.pending_proposal, self.doc)
        force = False
        if st["stale"]:
            force = self.messagebox.askyesno(
                "STALE PROPOSAL",
                st["message"] + "\n\nApply it anyway, overwriting the newer "
                                "revision?")
            if not force:
                self.status.config(text="refused a stale proposal; the newer "
                                        "revision is intact")
                return
        try:
            report = proposal.apply(self.pending_proposal, self.doc,
                                    force=force)
        except proposal.ProposalError as exc:
            self.messagebox.showerror("Cannot apply", str(exc))
            return
        self.pending_proposal = None
        self.redraw()
        self.refresh_report()
        self.status.config(
            text=f"applied {report['cells_changed']} cell(s)"
                 f"{' (FORCED)' if report['forced'] else ''}; undo is one step")

    def on_report_click(self, _event):
        """Double-click a finding to scroll to its cell."""
        line = self.report.get("insert linestart", "insert lineend")
        import re
        m = re.search(r"cell \((\d+),(\d+)\)", line)
        if not m:
            return
        px = art.METATILE_PX * CELL_SCALE
        x, y = int(m.group(1)), int(m.group(2))
        self.canvas.xview_moveto(max(0, x * px - 200) / (self.doc.width * px))
        self.canvas.yview_moveto(max(0, y * px - 150) / (self.doc.height * px))
        self._mark(x, y, "#FFFFFF", "!", width=3)

    # ---------------------------------------------------------- reports --
    def _validate_with(self, edited: dict) -> dict:
        """Validate the whole SET with the open map's edits substituted in.

        The set, not the map: an aggregate bank overflow and a transition to a
        missing destination are both properties of the set, and an editor that
        validated one map at a time would never report either.
        """
        others = [m for m in self.maps if m["name"] != edited["name"]]
        merged = others + [edited]
        merged.sort(key=lambda m: m.get("id", 0))
        return validate.validate_set(merged, self.tileset, self.limits,
                                     self.bank_bytes, tiles=self.tiles)

    def refresh_report(self, result=None):
        result = result or self._validate_with(self.doc.map)
        led = result["ledger"]
        lines = [
            f"{self.doc.name}   revision {self.doc.revision}"
            f"{'   UNSAVED' if self.doc.dirty else ''}",
            f"{self.doc.width} x {self.doc.height} metatiles",
            "",
            capacity.format_ledger(led),
            "",
        ]
        if self.pending_proposal:
            lines.append(proposal.format_preview(
                proposal.preview(self.pending_proposal, self.doc)))
            lines.append("")
        lines.append(f"{len(result['errors'])} error(s), "
                     f"{len(result['warnings'])} warning(s)"
                     f"   (double-click one to jump to its cell)")
        lines += [f"  {f}" for f in result["findings"]]
        lines.append("")
        lines.append("history, newest last:")
        lines += [f"  {h}" for h in self.doc.history()[-12:]]
        self.report.delete("1.0", "end")
        self.report.insert("1.0", "\n".join(lines))

        self.period_text.delete("1.0", "end")
        group = periods.period_sets(self.maps).get(
            periods.place_of(self.doc.map))
        if group:
            self.period_text.insert(
                "1.0", periods.format_comparison(
                    periods.compare_landmarks(group)))
        else:
            self.period_text.insert("1.0", "this map declares no "
                                           "$editor.place")


def main(args) -> int:
    tk, _ttk, _fd, _mb = _require_tk()
    eng = compiler.EngineRef.discover(
        pathlib.Path(args.engine).expanduser(), args.config)
    win = tk.Tk()
    EditorApp(win, pathlib.Path(args.root).expanduser(), eng,
              getattr(args, "map", None))
    win.mainloop()
    return 0


if __name__ == "__main__":                            # pragma: no cover
    from . import cli
    sys.exit(cli.main(["edit"] + sys.argv[1:]))
