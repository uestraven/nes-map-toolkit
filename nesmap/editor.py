"""The visual map editor.

WHAT MAP-3 ASKS OF IT, IN ONE SENTENCE: open Watermill Village, change terrain,
see the gameplay effect, undo and save -- without editing JSON. Everything here
exists to make that sentence true for someone who is not a programmer.

WHY TK AND NOTHING ELSE. The Executive edits on Windows 11 and must not have to
install anything: `tkinter` ships with the python.org Windows installer, and
`PhotoImage` reads the PPM this toolkit's rasteriser already produces. A Qt or
web editor would add an install step, a build step, or a browser, and every one
of those can be broken on the day a map is due.

THE TK LAYER DECIDES NOTHING, and that rule is why a display-less machine can
still prove the whole workflow. Gestures live in `nesmap.gestures`, the edit
model and the shared undo timeline in `nesmap.document`, legality in
`nesmap.validate`, sharing and capacity in `nesmap.shared`, and writing in
`nesmap.export`. What is HERE is layout, input and drawing.

Keys: 1-5 pick a tool · left-click paints · right-click picks up · middle-drag
or space-drag pans · Ctrl-wheel zooms at the cursor · Ctrl-Z / Ctrl-Y undo and
redo · Ctrl-C / Ctrl-V copy and paste · Escape cancels · Ctrl-S saves ·
Ctrl-R reopens · G toggles the grid · F fits the map · N native scale.
"""

from __future__ import annotations

import copy
import pathlib
import sys

from . import (art, capacity, compiler, document, engineio, export, gestures,
               periods, proposal, routes, shared, validate)

#: Screen pixels per NES pixel, by zoom step. Integer factors only: NES art
#: must not be resampled, and Tk's `zoom`/`subsample` are integer anyway.
ZOOM_STEPS = (1, 2, 3, 4, 6)
DEFAULT_ZOOM = 2
VIEWPORT_W, VIEWPORT_H = 16, 15          # one NES screen, in metatiles

TOOLS = ("pencil", "rectangle", "fill", "eyedropper", "select")

#: `(key, short label, what it means)`. SHORT LABELS because eight full words
#: of checkbox run off the right edge of a 1366 px laptop screen -- measured --
#: and the full wording lives in the help dialog instead.
OVERLAYS = (
    ("collision", "coll", "collision classes"),
    ("spawn", "spawn", "the player's start"),
    ("entrances", "entr", "cells other maps arrive at"),
    ("transitions", "exits", "transition triggers"),
    ("npcs", "NPC", "authored NPCs"),
    ("landmarks", "marks", "editor-only landmarks"),
    ("routes", "routes", "declared required routes"),
    ("screen", "screen", "the 16x15 initial view"),
)

#: Collision classes drawn as a tint when the collision overlay is on.
COLLISION_TINT = {"open": None, "solid": "#FF4040", "water": "#4080FF"}


def _require_tk():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:                       # pragma: no cover - env
        raise SystemExit(
            f"The editor needs Python's bundled Tk support, which this "
            f"interpreter does not have.\n"
            f"  reported: {exc}\n"
            f"\n"
            f"  Windows: reinstall from python.org and keep \"tcl/tk and "
            f"IDLE\" ticked. A minimal or embedded distribution omits it.\n"
            f"  Debian/Ubuntu: sudo apt install python3-tk\n"
            f"  Fedora/RHEL:   sudo dnf install python3-tkinter\n"
            f"  macOS:         the python.org installer includes it; the "
            f"system Python may not.\n"
            f"\n"
            f"  Everything else in the toolkit -- validate, ledger, roundtrip, "
            f"render, preview, apply -- needs no Tk and works without it.")
    return tk, ttk, filedialog, messagebox


class EditorApp:
    """One resource tree, one open map, one shared undo timeline."""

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

        self.history = document.History()
        self.tileset_path = engineio.resource_root_tileset(self.resource_root)
        self.tileset = engineio.load_tileset(self.tileset_path)
        self.tileset_rel = str(pathlib.Path(self.tileset_path)
                               .relative_to(self.resource_root))
        self.sheet = art.TileSheet.load(
            self.resource_root / self.tileset["tile_sheet"])
        self.maps = engineio.resource_root_maps(self.resource_root)
        self.by_name = {m["name"]: m for m in self.maps}

        self.doc = None
        self.brush = None
        self.tool = "pencil"
        self.zoom = DEFAULT_ZOOM
        self.clip = None
        self.selection = None            # (x0, y0, x1, y1), committed
        self._drag = None                # the gesture in progress
        self._pan = None
        self._hover_cell = None
        self._space_held = False
        self._cell_images = {}
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty = set()
        self.art = None
        self.pending_proposal = None
        self._result = None
        self._findings = []

        self._build_ui()
        self.history.listen(self._on_history)
        self.open_map(open_map or self.maps[0]["name"])

    # ------------------------------------------------------------ state --
    @property
    def tiles(self) -> dict:
        """`{name: rows}`, derived. One source of pixels, never two."""
        return self.sheet.rows

    @property
    def cell_px(self) -> int:
        return art.METATILE_PX * self.zoom

    @property
    def dirty(self) -> bool:
        return bool(self.doc and self.doc.dirty) or self.ts_dirty \
            or self.art_dirty or bool(self.legend_dirty)

    # --------------------------------------------------------------- UI --
    def _build_ui(self):
        tk, ttk = self.tk, self.ttk
        self.win.title("NES Map Toolkit")
        # A LAPTOP-SAFE MINIMUM. 1024x620 is about the smallest client area a
        # 1366x768 laptop leaves at 125% Windows scaling, and every control has
        # to be reachable there -- so the toolbar wraps onto two short rows and
        # the side panels sit in a paned window the author can drag narrower.
        self.win.geometry("1280x800")
        self.win.minsize(1024, 620)

        top = ttk.Frame(self.win, padding=(4, 2))
        top.pack(side="top", fill="x")
        # THREE SHORT ROWS, NOT ONE LONG ONE. At 1280 px with Windows at 125%
        # a single row of these controls runs off the right edge -- measured,
        # the "Move landmark" button was half cut off -- and a control you
        # cannot see is a control you do not have. Labels are abbreviated for
        # the same reason, with the full wording in the tooltip-style status
        # line when the button is used.
        row1 = ttk.Frame(top)
        row1.pack(side="top", fill="x")
        row2 = ttk.Frame(top)
        row2.pack(side="top", fill="x", pady=(2, 0))
        row3 = ttk.Frame(top)
        row3.pack(side="top", fill="x", pady=(2, 0))

        # ---- row 1: what is open, and its state --------------------------
        ttk.Label(row1, text="map").pack(side="left")
        self.map_choice = tk.StringVar()
        self.map_box = ttk.Combobox(row1, textvariable=self.map_choice,
                                    values=[m["name"] for m in self.maps],
                                    state="readonly", width=16)
        self.map_box.pack(side="left", padx=(3, 8))
        self.map_box.bind("<<ComboboxSelected>>",
                          lambda _e: self.open_map(self.map_choice.get()))

        ttk.Label(row1, text="period").pack(side="left")
        self.period_choice = tk.StringVar()
        self.period_box = ttk.Combobox(row1, textvariable=self.period_choice,
                                       state="readonly", width=22)
        self.period_box.pack(side="left", padx=(3, 8))
        self.period_box.bind("<<ComboboxSelected>>", self._on_period_pick)

        self.state_label = ttk.Label(row1, text="", width=26)
        self.state_label.pack(side="left", padx=(4, 8))

        # ---- row 2: the things that write, and the things that check -----
        for label, cmd in (("Save", self.on_save),
                           ("Draft", self.on_save_draft),
                           ("Reopen", self.on_reopen),
                           ("Undo", self.on_undo), ("Redo", self.on_redo),
                           ("Validate", self.on_validate)):
            ttk.Button(row2, text=label, command=cmd,
                       width=len(label) + 2).pack(side="left", padx=1)
        ttk.Separator(row2, orient="vertical").pack(side="left", fill="y",
                                                    padx=6)
        for label, cmd in (("Landmark...", self.on_move_landmark),
                           ("Proposal...", self.on_load_proposal),
                           ("Apply", self.on_apply_proposal),
                           ("Tiles...", self.on_open_art)):
            ttk.Button(row2, text=label, command=cmd,
                       width=len(label) + 2).pack(side="left", padx=1)

        # ---- row 3: tools and the view -----------------------------------
        row2 = row3
        ttk.Label(row2, text="tool").pack(side="left")
        self.tool_var = tk.StringVar(value="pencil")
        for i, name in enumerate(TOOLS, start=1):
            ttk.Radiobutton(row2, text=f"{name[:4]}{i}", value=name,
                            variable=self.tool_var,
                            command=self._on_tool).pack(side="left")
        ttk.Separator(row2, orient="vertical").pack(side="left", fill="y",
                                                    padx=6)
        for label, cmd in (("Copy", self.on_copy), ("Paste", self.on_paste),
                           ("Cancel", self.on_cancel)):
            ttk.Button(row2, text=label, command=cmd,
                       width=len(label) + 2).pack(side="left", padx=1)
        ttk.Separator(row2, orient="vertical").pack(side="left", fill="y",
                                                    padx=6)
        ttk.Label(row2, text="zoom").pack(side="left")
        for label, cmd in (("-", lambda: self.set_zoom_step(-1)),
                           ("+", lambda: self.set_zoom_step(1)),
                           ("fit", self.on_fit), ("1:1", self.on_native)):
            ttk.Button(row2, text=label, command=cmd, width=4).pack(
                side="left", padx=1)
        self.zoom_label = ttk.Label(row2, text="", width=11)
        self.zoom_label.pack(side="left", padx=(4, 6))

        self.grid_var = tk.IntVar(value=1)
        ttk.Checkbutton(row2, text="grid", variable=self.grid_var,
                        command=self.redraw).pack(side="left")
        self.overlay_vars = {}
        for key, text, _meaning in OVERLAYS:
            var = tk.IntVar(value=1 if key in ("spawn", "transitions",
                                               "landmarks") else 0)
            self.overlay_vars[key] = var
            ttk.Checkbutton(row2, text=text, variable=var,
                            command=self.redraw).pack(side="left")
        ttk.Button(row2, text="help", width=6,
                   command=self._show_help).pack(side="right", padx=2)

        # ---- the body ----------------------------------------------------
        panes = ttk.PanedWindow(self.win, orient="horizontal")
        panes.pack(side="top", fill="both", expand=True)

        left = ttk.Frame(panes, padding=(4, 2))
        panes.add(left, weight=0)
        centre = ttk.Frame(panes)
        panes.add(centre, weight=4)
        right = ttk.Frame(panes, padding=(4, 2))
        panes.add(right, weight=1)

        # ---- left: the illustrated metatile browser ----------------------
        ttk.Label(left, text="brush").pack(anchor="w")
        self.brush_preview = tk.Canvas(left, width=64, height=64,
                                       background="#101010",
                                       highlightthickness=1)
        self.brush_preview.pack(anchor="w", pady=(2, 2))
        self.brush_label = ttk.Label(left, text="(none)", width=28,
                                     justify="left")
        self.brush_label.pack(anchor="w")

        ttk.Label(left, text="metatiles in this map's legend").pack(
            anchor="w", pady=(6, 0))
        browser = ttk.Frame(left)
        browser.pack(anchor="w", fill="both", expand=True)
        self.browser_canvas = tk.Canvas(browser, width=240, height=320,
                                        background="#1a1a1a",
                                        highlightthickness=0)
        bscroll = ttk.Scrollbar(browser, orient="vertical",
                                command=self.browser_canvas.yview)
        self.browser_canvas.configure(yscrollcommand=bscroll.set)
        bscroll.pack(side="right", fill="y")
        self.browser_canvas.pack(side="left", fill="both", expand=True)
        self.browser_inner = tk.Frame(self.browser_canvas,
                                      background="#1a1a1a")
        self.browser_canvas.create_window((0, 0), window=self.browser_inner,
                                          anchor="nw")
        self.browser_inner.bind(
            "<Configure>",
            lambda _e: self.browser_canvas.configure(
                scrollregion=self.browser_canvas.bbox("all")))

        # ---- centre: the map ---------------------------------------------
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
        self.canvas.bind("<B1-Motion>", self.on_motion)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_pick)
        self.canvas.bind("<Motion>", self.on_hover)
        self.canvas.bind("<Button-2>", self.on_pan_start)
        self.canvas.bind("<B2-Motion>", self.on_pan_move)
        self.canvas.bind("<ButtonRelease-2>", self.on_pan_end)
        # Wheel: Windows and macOS send <MouseWheel>, X11 sends Button-4/5.
        self.canvas.bind("<MouseWheel>", self.on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.on_wheel(e, 1))
        self.canvas.bind("<Button-5>", lambda e: self.on_wheel(e, -1))

        # ---- right: capacity, diagnostics, history -----------------------
        ttk.Label(right, text="capacity").pack(anchor="w")
        self.capacity_text = tk.Text(right, height=10, wrap="none",
                                     font=("TkFixedFont", 8))
        cap_xs = ttk.Scrollbar(right, orient="horizontal",
                               command=self.capacity_text.xview)
        self.capacity_text.configure(xscrollcommand=cap_xs.set)
        self.capacity_text.pack(fill="x")
        cap_xs.pack(fill="x")

        ttk.Label(right, text="proposal").pack(anchor="w", pady=(6, 0))
        self.proposal_text = tk.Text(right, height=7, wrap="word",
                                     font=("TkFixedFont", 8))
        self.proposal_text.pack(fill="x")

        ttk.Label(right, text="diagnostics -- click one to go to its cell"
                  ).pack(anchor="w", pady=(6, 0))
        diag = ttk.Frame(right)
        diag.pack(fill="both", expand=True)
        self.diag_list = tk.Listbox(diag, font=("TkFixedFont", 8),
                                    activestyle="dotbox", exportselection=False)
        dscroll = ttk.Scrollbar(diag, orient="vertical",
                                command=self.diag_list.yview)
        self.diag_list.configure(yscrollcommand=dscroll.set)
        dscroll.pack(side="right", fill="y")
        self.diag_list.pack(side="left", fill="both", expand=True)
        self.diag_list.bind("<<ListboxSelect>>", self.on_diagnostic)

        ttk.Label(right, text="history").pack(anchor="w", pady=(6, 0))
        self.history_list = tk.Listbox(right, height=7,
                                       font=("TkFixedFont", 8),
                                       exportselection=False)
        self.history_list.pack(fill="x")

        # ---- the status bar ----------------------------------------------
        bottom = ttk.Frame(self.win)
        bottom.pack(side="bottom", fill="x")
        self.coords = ttk.Label(bottom, text="", width=50, relief="sunken",
                                anchor="w", padding=(6, 3))
        self.coords.pack(side="left")
        self.status = ttk.Label(bottom, text="", relief="sunken", anchor="w",
                                padding=(6, 3))
        self.status.pack(side="left", fill="x", expand=True)

        for seq, fn in (
                ("<Control-z>", self.on_undo), ("<Control-y>", self.on_redo),
                ("<Control-Shift-Z>", self.on_redo),
                ("<Control-s>", self.on_save), ("<Control-r>", self.on_reopen),
                ("<Control-c>", self.on_copy), ("<Control-v>", self.on_paste),
                ("<Escape>", self.on_cancel),
                ("<g>", lambda: self._toggle("grid")),
                ("<f>", self.on_fit), ("<n>", self.on_native)):
            self.win.bind(seq, lambda _e, f=fn: f())
        for i, name in enumerate(TOOLS, start=1):
            self.win.bind(str(i), lambda _e, n=name: self._pick_tool(n))
        self.win.bind("<space>", lambda _e: self._space(True))
        self.win.bind("<KeyRelease-space>", lambda _e: self._space(False))

    # ----------------------------------------------------------- helpers --
    def _show_help(self):
        self.messagebox.showinfo(
            "Keys, tools and overlays",
            __doc__.split("Keys: ")[-1].replace(" \u00b7 ", "\n")
            + "\n\nOverlays:\n"
            + "\n".join(f"  {text:<7} {meaning}"
                         for _k, text, meaning in OVERLAYS))

    def _toggle(self, which):
        var = self.grid_var if which == "grid" else self.overlay_vars[which]
        var.set(0 if var.get() else 1)
        self.redraw()

    def _space(self, down):
        self._space_held = down

    def _pick_tool(self, name):
        self.tool_var.set(name)
        self._on_tool()

    def _on_tool(self):
        self.tool = self.tool_var.get()
        hint = {"fill": " -- click a cell to flood from THERE",
                "select": " -- drag a box, then Ctrl-C",
                "eyedropper": " -- click to pick up the brush under it",
                "rectangle": " -- drag two corners"}.get(self.tool, "")
        self.status.config(text=f"tool: {self.tool}{hint}")

    def _on_history(self):
        self.history_list.delete(0, "end")
        for entry in self.history.entries()[-40:]:
            self.history_list.insert("end", entry)
        self.history_list.see("end")
        self._refresh_state()

    def _refresh_state(self):
        marks = []
        if self.doc and self.doc.dirty:
            marks.append("map")
        if self.ts_dirty:
            marks.append("tileset")
        if self.art_dirty:
            marks.append("art")
        if self.legend_dirty:
            marks.append(f"{len(self.legend_dirty)} legend")
        text = ("UNSAVED: " + ", ".join(marks)) if marks else "saved"
        self.state_label.config(text=text)
        name = self.doc.name if self.doc else ""
        self.win.title(f"NES Map Toolkit -- {name}"
                       + ("  *UNSAVED*" if marks else ""))

    # -------------------------------------------------------- documents --
    def open_map(self, name):
        if self.doc is not None and self.dirty and not self._confirm_discard():
            self.map_choice.set(self.doc.name)
            return
        path = self.by_name[name]["_source_path"]
        self.doc = document.MapDocument(engineio.load_map(path), self.tileset,
                                        history=self.history)
        self.map_choice.set(name)
        self.selection = None
        self._drag = None
        self.pending_proposal = None
        self._build_browser()
        self._refresh_periods()
        self.on_fit()
        self.refresh_report()

    def _confirm_discard(self) -> bool:
        return self.messagebox.askyesno(
            "Unsaved edits",
            f"There are unsaved edits ({self.state_label.cget('text')}).\n\n"
            f"Discard them?")

    def _refresh_periods(self):
        """The period selector lists the periods of the open map's PLACE.

        A map that is not a period of anything says so rather than offering an
        empty list, because an empty dropdown reads as a bug.
        """
        place = periods.place_of(self.doc.map)
        if not place:
            self.period_box.config(values=["(not a period)"], state="disabled")
            self.period_choice.set("(not a period)")
            self._period_labels = {}
            return
        group = periods.period_sets(
            [engineio.strip_private(m) for m in self.maps]).get(place, [])
        labels = [f"{periods.period_of(m)}: {m['name']}" for m in group]
        self.period_box.config(values=labels, state="readonly")
        self._period_labels = {l: l.split(": ", 1)[1] for l in labels}
        here = [l for l in labels if l.endswith(": " + self.doc.name)]
        self.period_choice.set(here[0] if here else "")

    def _on_period_pick(self, _event):
        target = getattr(self, "_period_labels", {}).get(
            self.period_choice.get())
        if target and target != self.doc.name:
            self.open_map(target)

    # ---------------------------------------------- the metatile browser --
    def _build_browser(self):
        for child in self.browser_inner.winfo_children():
            child.destroy()
        legend = self.doc.map.get("legend") or {}
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}
        self._browser_buttons = {}
        for i, (ch, mtname) in enumerate(sorted(legend.items(),
                                                key=lambda kv: kv[1])):
            mt = by_name.get(mtname)
            if mt is None:
                continue
            img = self._metatile_image(mt, 2)
            row = self.tk.Frame(self.browser_inner, background="#1a1a1a")
            row.grid(row=i, column=0, sticky="w", pady=1)
            btn = self.tk.Button(row, image=img, relief="raised", bd=2,
                                 command=lambda c=ch: self.set_brush(c))
            btn.image = img
            btn.pack(side="left")
            self.tk.Label(
                row, background="#1a1a1a", foreground="#E0E0E0",
                font=("TkFixedFont", 8), justify="left", anchor="w",
                text=f" {ch!r}  {mtname}\n      {mt.get('collision')} / "
                     f"{mt.get('terrain')}  pal {mt.get('palette')}"
            ).pack(side="left")
            self._browser_buttons[ch] = btn
        if legend and self.brush not in legend:
            self.set_brush(sorted(legend)[0])
        else:
            self.set_brush(self.brush)

    def set_brush(self, ch):
        if ch is None:
            return
        self.brush = ch
        name = (self.doc.map.get("legend") or {}).get(ch)
        mt = next((m for m in self.tileset["metatiles"]
                   if m.get("name") == name), None)
        self.brush_label.config(
            text=f"{ch!r} -> {name}\n{mt.get('collision') if mt else '?'} / "
                 f"{mt.get('terrain') if mt else '?'}")
        for c, btn in getattr(self, "_browser_buttons", {}).items():
            btn.config(relief="sunken" if c == ch else "raised")
        self.brush_preview.delete("all")
        if mt is not None:
            img = self._metatile_image(mt, 4)
            self.brush_preview.create_image(0, 0, image=img, anchor="nw")
            self.brush_preview.image = img

    def _metatile_image(self, mt, scale):
        key = (mt["name"], scale, mt.get("palette"), tuple(mt.get("tiles") or ()))
        if key not in self._cell_images:
            rows = art.metatile_rgb_rows(self.tileset, self.tiles, mt)
            self._cell_images[key] = self.tk.PhotoImage(
                data=art.to_ppm(art.scale(rows, scale)))
        return self._cell_images[key]

    # ------------------------------------------------------------- view --
    def set_zoom(self, zoom, anchor=None):
        """Change the zoom, keeping `anchor` -- a cell -- under the cursor.

        CURSOR-CENTRED, because zooming about the top-left corner slides the
        thing being looked at off screen and the author then has to hunt for it
        with the scrollbars. The anchor's offset from the viewport's left edge
        is measured before the change and restored after it.
        """
        zoom = max(ZOOM_STEPS[0], min(zoom, ZOOM_STEPS[-1]))
        if zoom == self.zoom:
            return
        self.canvas.update_idletasks()
        px_before = self.cell_px
        off = None
        if anchor is not None:
            ax, ay = anchor
            off = (ax, ay,
                   ax * px_before - self.canvas.canvasx(0),
                   ay * px_before - self.canvas.canvasy(0))
        self.zoom = zoom
        self.redraw()
        if off is not None:
            ax, ay, dx, dy = off
            total_w = max(1, self.doc.width * self.cell_px)
            total_h = max(1, self.doc.height * self.cell_px)
            self.canvas.xview_moveto(
                max(0.0, ax * self.cell_px - dx) / total_w)
            self.canvas.yview_moveto(
                max(0.0, ay * self.cell_px - dy) / total_h)
        self._update_zoom_label()

    def set_zoom_step(self, delta):
        try:
            i = ZOOM_STEPS.index(self.zoom)
        except ValueError:
            i = 0
        self.set_zoom(ZOOM_STEPS[max(0, min(i + delta, len(ZOOM_STEPS) - 1))],
                      anchor=self._hover_cell)

    def on_wheel(self, event, direction=None):
        if direction is None:
            direction = 1 if getattr(event, "delta", 0) > 0 else -1
        if getattr(event, "state", 0) & 0x0004:      # Control held: zoom
            self.set_zoom_step(direction)
        else:
            self.canvas.yview_scroll(-direction, "units")

    def on_fit(self):
        """The largest zoom at which the whole map is visible."""
        self.canvas.update_idletasks()
        cw = max(1, self.canvas.winfo_width())
        chh = max(1, self.canvas.winfo_height())
        best = ZOOM_STEPS[0]
        for z in ZOOM_STEPS:
            if (self.doc.width * art.METATILE_PX * z <= cw
                    and self.doc.height * art.METATILE_PX * z <= chh):
                best = z
        self.zoom = best
        self.redraw()
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self._update_zoom_label()
        self.status.config(text=f"fit map at {best}x")

    def on_native(self):
        self.zoom = 1
        self.redraw()
        self._update_zoom_label()
        self.status.config(
            text="native scale: one screen pixel per NES pixel, the only "
                 "honest preview of how it looks on a television")

    def _update_zoom_label(self):
        self.zoom_label.config(
            text=f"{self.zoom}x" + ("  native" if self.zoom == 1 else ""))

    def on_pan_start(self, event):
        self.canvas.scan_mark(event.x, event.y)
        self._pan = True

    def on_pan_move(self, event):
        if self._pan:
            self.canvas.scan_dragto(event.x, event.y, gain=1)

    def on_pan_end(self, _event=None):
        self._pan = None

    def centre_on(self, x, y):
        """Scroll so cell (x, y) sits in the middle of the viewport."""
        self.canvas.update_idletasks()
        total_w = max(1, self.doc.width * self.cell_px)
        total_h = max(1, self.doc.height * self.cell_px)
        cw = self.canvas.winfo_width() or 1
        chh = self.canvas.winfo_height() or 1
        self.canvas.xview_moveto(
            max(0.0, (x + 0.5) * self.cell_px - cw / 2) / total_w)
        self.canvas.yview_moveto(
            max(0.0, (y + 0.5) * self.cell_px - chh / 2) / total_h)

    # ---------------------------------------------------------- drawing --
    def redraw(self):
        """Redraw the map and every enabled overlay.

        ONE PhotoImage PER METATILE, placed once per cell, rather than one
        image for the whole map: a 255x128 map at 4x is 16,320 x 8,192 pixels
        and rebuilding that on every brush stroke is the difference between an
        editor that paints and one that stutters.
        """
        self.canvas.delete("all")
        px = self.cell_px
        legend = self.doc.map.get("legend") or {}
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}
        for y, row in enumerate(self.doc.map["rows"]):
            for x, ch in enumerate(row):
                mt = by_name.get(legend.get(ch))
                if mt is None:
                    # A cell the legend cannot resolve. Drawn, not skipped, so
                    # it is visible rather than silently absent.
                    self.canvas.create_rectangle(
                        x * px, y * px, (x + 1) * px, (y + 1) * px,
                        fill="#800080", outline="")
                    continue
                self.canvas.create_image(
                    x * px, y * px, image=self._metatile_image(mt, self.zoom),
                    anchor="nw")
        w, h = self.doc.width * px, self.doc.height * px
        self.canvas.configure(scrollregion=(0, 0, w, h))

        if self.grid_var.get() and px >= 24:
            for x in range(self.doc.width + 1):
                self.canvas.create_line(x * px, 0, x * px, h, fill="#303030")
            for y in range(self.doc.height + 1):
                self.canvas.create_line(0, y * px, w, y * px, fill="#303030")
        self._draw_overlays()
        self._draw_pending()

    def _draw_overlays(self):
        px = self.cell_px
        m = self.doc.map
        legend = m.get("legend") or {}
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}

        if self.overlay_vars["collision"].get():
            for y, row in enumerate(m["rows"]):
                for x, ch in enumerate(row):
                    mt = by_name.get(legend.get(ch))
                    if mt is None:
                        continue
                    name = validate.TERRAIN_ALIASES.get(mt.get("collision"),
                                                        mt.get("collision"))
                    tint = COLLISION_TINT.get(name)
                    if tint:
                        self.canvas.create_rectangle(
                            x * px + px // 4, y * px + px // 4,
                            x * px + 3 * px // 4, y * px + 3 * px // 4,
                            outline=tint, width=max(1, px // 12))

        if self.overlay_vars["spawn"].get() and m.get("spawn"):
            self._mark(m["spawn"][0], m["spawn"][1], "#00FF00", "S")
        if self.overlay_vars["transitions"].get():
            for t in m.get("transitions") or []:
                at = t.get("at") or [0, 0]
                self._mark(at[0], at[1], "#FFFF00",
                           (t.get("to") or "?")[:1].upper())
        if self.overlay_vars["entrances"].get():
            authored = [engineio.strip_private(x) for x in self.maps]
            for e in routes.entrances(self.doc.name, authored):
                self._mark(e["cell"][0], e["cell"][1], "#00C0FF", "E")
        if self.overlay_vars["npcs"].get():
            for n in m.get("npcs") or []:
                at = n.get("at") or [0, 0]
                self._mark(at[0], at[1], "#FF00FF", (n.get("name") or "n")[:1])
        if self.overlay_vars["landmarks"].get():
            for lid, (lx, ly) in periods.landmarks(m).items():
                self._mark(lx, ly, "#00FFFF", lid[:1].upper())
        if self.overlay_vars["routes"].get():
            self._draw_routes()
        if self.overlay_vars["screen"].get():
            vx, vy = (m.get("init_view") or [0, 0])
            self.canvas.create_rectangle(
                vx * px, vy * px, (vx + VIEWPORT_W) * px,
                (vy + VIEWPORT_H) * px, outline="#FFFFFF", width=2,
                dash=(6, 4))
            self.canvas.create_text(
                vx * px + 4, vy * px + 4, anchor="nw", fill="#FFFFFF",
                font=("TkFixedFont", 8),
                text=f"init_view {vx},{vy} -- one {VIEWPORT_W}x{VIEWPORT_H} "
                     f"screen")

    def _draw_routes(self):
        """Declared routes, drawn as their shortest terrain-only walk.

        LABELLED TERRAIN-ONLY ON PURPOSE. The flood walks metatile collision
        and nothing else: a solid NPC standing in a one-tile gap can block a
        route in play and this overlay will not show it. Saying "reachable"
        without that qualification would be the dishonest version.
        """
        px = self.cell_px
        authored = engineio.strip_private(self.doc.map)
        grid = validate.decode_grid(authored, self.tileset)[0]
        table = routes.route_table([authored], self.tileset,
                                   {self.doc.name: grid})
        for r in table:
            colour = {"required": "#40FF40", "optional": "#A0A0A0",
                      "gated": "#FF8000"}[r["requirement"]]
            if r["requirement"] == "required" and not r["reachable"]:
                colour = "#FF0000"
            path = routes.path_between(self.tileset, grid,
                                       tuple(r["from_cell"]),
                                       tuple(r["to_cell"]))
            if len(path) > 1:
                pts = []
                for (cx, cy) in path:
                    pts += [cx * px + px / 2, cy * px + px / 2]
                self.canvas.create_line(*pts, fill=colour, width=2,
                                        dash=(4, 3))
            self._mark(r["to_cell"][0], r["to_cell"][1], colour, "*")
        # THE CAPTION GOES IN THE STATUS BAR, not on the canvas: drawn at the
        # canvas origin it covered the map's own top-left corner, which is
        # where the author is often working.
        bad = [r for r in table
               if r["requirement"] == "required" and not r["reachable"]]
        self.status.config(
            text=f"routes: {len(table) - len(bad)} of {len(table)} walk. "
                 f"TERRAIN-ONLY reachability -- a solid NPC in a one-tile gap "
                 f"can still block one in play.")

    def _mark(self, x, y, colour, label, width=2):
        px = self.cell_px
        self.canvas.create_rectangle(x * px + 1, y * px + 1,
                                     (x + 1) * px - 1, (y + 1) * px - 1,
                                     outline=colour, width=width)
        if px >= 16:
            self.canvas.create_text(x * px + 2, y * px + 2, text=label[:1],
                                    anchor="nw", fill=colour,
                                    font=("TkFixedFont", 7))

    def _draw_pending(self):
        """The in-progress gesture and the committed selection.

        A PREVIEW IS NOT A COMMIT. A rectangle or a paste is drawn as an
        outline until the mouse is released or the paste is placed, so Escape
        can cancel it with nothing to undo.
        """
        px = self.cell_px
        if self.selection:
            x0, y0, x1, y1 = self.selection
            self.canvas.create_rectangle(
                min(x0, x1) * px, min(y0, y1) * px,
                (max(x0, x1) + 1) * px, (max(y0, y1) + 1) * px,
                outline="#FFFFFF", width=2, dash=(3, 3))
        if self._drag and self._drag.get("preview"):
            for (x, y) in self._drag["preview"]:
                self.canvas.create_rectangle(
                    x * px + 2, y * px + 2, (x + 1) * px - 2,
                    (y + 1) * px - 2, outline="#FFC000", width=2)
        if self.pending_proposal:
            pv = proposal.preview(self.pending_proposal, self.doc)
            for r in pv["rows"]:
                if r["status"] == "change":
                    self._mark(r["cell"][0], r["cell"][1], "#FF4040",
                               "p", width=3)
        if self._drag and self._drag.get("kind") == "paste" and self.clip:
            at = self._drag["at"]
            self.canvas.create_rectangle(
                at[0] * px, at[1] * px, (at[0] + self.clip.width) * px,
                (at[1] + self.clip.height) * px, outline="#FFC000", width=2)

    # ----------------------------------------------------------- input ---
    def cell_at(self, event):
        """The cell under a canvas event, in MAP coordinates.

        Goes through `canvasx`/`canvasy`, so it is correct when the view is
        scrolled and when it is zoomed -- which is the pair of mistakes a
        screen-pixel calculation makes.
        """
        return gestures.cell_from_canvas(self.canvas.canvasx(event.x),
                                         self.canvas.canvasy(event.y),
                                         self.cell_px)

    def on_hover(self, event):
        x, y = self.cell_at(event)
        self._hover_cell = (x, y)
        if not gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            self.coords.config(text=f"({x},{y})  outside the "
                                    f"{self.doc.width}x{self.doc.height} map")
            return
        ch = self.doc.char_at(x, y)
        mt = self.doc.metatile_at(x, y)
        marks = [lid for lid, at in periods.landmarks(self.doc.map).items()
                 if at == (x, y)]
        self.coords.config(
            text=f"({x:>3},{y:>3})  {ch!r} {mt['name'] if mt else '?'}  "
                 f"{mt['collision'] if mt else ''}"
                 + (f"  [{', '.join(marks)}]" if marks else ""))
        if self._drag and self._drag.get("kind") == "paste":
            self._drag["at"] = (x, y)
            self.redraw()

    def on_press(self, event):
        if self._space_held:
            return self.on_pan_start(event)
        x, y = self.cell_at(event)
        if self._drag and self._drag.get("kind") == "paste":
            return self._commit_paste((x, y))
        if not gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            self.status.config(text=f"({x},{y}) is outside the map")
            return
        if self.tool == "eyedropper":
            self.set_brush(self.doc.char_at(x, y))
            return
        if self.tool == "fill":
            return self._do_fill(x, y)
        self._drag = {"kind": self.tool, "start": (x, y), "last": (x, y),
                      "cells": [(x, y)] if self.tool == "pencil" else [],
                      "preview": [(x, y)] if self.tool != "pencil" else []}
        if self.tool == "pencil":
            self._paint_preview([(x, y)])
        else:
            self.redraw()

    def on_motion(self, event):
        if self._pan:
            return self.on_pan_move(event)
        if not self._drag:
            return
        x, y = gestures.clamp(self.doc.width, self.doc.height,
                              *self.cell_at(event))
        if (x, y) == self._drag["last"]:
            return
        kind = self._drag["kind"]
        if kind == "pencil":
            lx, ly = self._drag["last"]
            new = [c for c in gestures.line(lx, ly, x, y)
                   if gestures.in_bounds(self.doc.width, self.doc.height, *c)]
            self._drag["cells"] += new
            self._paint_preview(new)
        elif kind in ("rectangle", "select"):
            sx, sy = self._drag["start"]
            self._drag["preview"] = gestures.rectangle(
                sx, sy, x, y, self.doc.width, self.doc.height,
                filled=(kind == "rectangle"))
            self.redraw()
        self._drag["last"] = (x, y)
        self.on_hover(event)

    def _paint_preview(self, cells):
        """Draw the provisional cells; the edit commits as ONE step on release."""
        px = self.cell_px
        legend = self.doc.map.get("legend") or {}
        mt = next((m for m in self.tileset["metatiles"]
                   if m.get("name") == legend.get(self.brush)), None)
        if mt is None:
            return
        img = self._metatile_image(mt, self.zoom)
        for (x, y) in cells:
            self.canvas.create_image(x * px, y * px, image=img, anchor="nw")

    def on_release(self, event):
        if self._pan:
            return self.on_pan_end(event)
        if not self._drag:
            return
        drag, self._drag = self._drag, None
        kind = drag["kind"]
        if kind == "select":
            sx, sy = drag["start"]
            ex, ey = drag["last"]
            self.selection = (sx, sy, ex, ey)
            w, h = abs(ex - sx) + 1, abs(ey - sy) + 1
            self.status.config(
                text=f"selected {w}x{h} ({w * h} cells) at "
                     f"({min(sx, ex)},{min(sy, ey)}) -- Ctrl-C to copy, "
                     f"Escape to cancel")
            self.redraw()
            return
        self._commit_cells(drag["cells"] if kind == "pencil"
                           else drag["preview"], kind)

    def _commit_cells(self, cells, label):
        if not cells or self.brush is None:
            self.redraw()
            return
        try:
            n = self.doc.paint_many([(x, y, self.brush) for x, y in cells])
        except document.EditError as exc:
            self.messagebox.showerror("Cannot paint", str(exc))
            n = 0
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"{label}: {n} cell(s) changed")

    def _do_fill(self, x, y):
        """Contiguous fill FROM THE CLICKED CELL."""
        if self.doc.char_at(x, y) == self.brush:
            self.status.config(
                text=f"fill: ({x},{y}) already holds {self.brush!r}")
            return
        cells = gestures.flood(self.doc.map["rows"], x, y)
        self._commit_cells(cells, f"fill from ({x},{y})")

    def on_pick(self, event):
        x, y = self.cell_at(event)
        if gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            self.set_brush(self.doc.char_at(x, y))

    # ------------------------------------------------- copy and paste ----
    def on_copy(self):
        if not self.selection:
            self.status.config(text="nothing selected -- drag with the select "
                                    "tool first")
            return
        x0, y0, x1, y1 = self.selection
        self.clip = gestures.copy_region(
            self.doc.map["rows"], x0, y0, x1, y1,
            self.doc.width, self.doc.height, source=self.doc.name)
        self.status.config(text=f"copied {self.clip} -- Ctrl-V, then click to "
                                f"place, Escape to cancel")

    def on_paste(self):
        if not self.clip:
            self.status.config(text="the clipboard is empty")
            return
        self._drag = {"kind": "paste", "at": self._hover_cell or (0, 0),
                      "preview": []}
        self.redraw()
        self.status.config(
            text=f"placing {self.clip} -- click to commit, Escape to cancel")

    def _commit_paste(self, at):
        self._drag = None
        plan = gestures.paste_cells(self.clip, at[0], at[1],
                                    self.doc.width, self.doc.height)
        legend = self.doc.map.get("legend") or {}
        unknown = sorted({v for _x, _y, v in plan["cells"] if v not in legend})
        if unknown:
            self.messagebox.showerror(
                "Cannot paste",
                f"the copied block uses legend character(s) "
                f"{', '.join(repr(u) for u in unknown)}, which "
                f"{self.doc.name!r} does not define.\n\nAdd them to the "
                f"legend first, or paste into a map that has them.")
            self.redraw()
            return
        try:
            n = self.doc.paint_many(plan["cells"])
        except document.EditError as exc:
            self.messagebox.showerror("Cannot paste", str(exc))
            self.redraw()
            return
        self.redraw()
        self.refresh_report()
        note = (f"; {plan['clipped']} cell(s) fell outside the map and were "
                f"CLIPPED" if plan["clipped"] else "")
        self.status.config(
            text=f"pasted {n} cell(s) at ({at[0]},{at[1]}){note}")

    def on_cancel(self):
        had = bool(self._drag) or bool(self.selection)
        self._drag = None
        self.selection = None
        self.redraw()
        self.status.config(text="cancelled" if had else "nothing to cancel")

    # --------------------------------------------------------- commands --
    def _follow_scope(self, edit):
        """Open the map an edit belongs to before applying or reverting it.

        AN EDIT'S CLOSURES MUTATE THE DOCUMENT OBJECT THEY WERE MADE FROM. Undo
        a map edit while a different map is open and it rewrites a document
        nobody is looking at -- the change vanishes and the open map is
        untouched. So the scope is followed first, which is also what the
        author means: undo should take back the last thing they did, wherever
        they did it.
        """
        scope = getattr(edit, "scope", None)
        if scope and scope != self.doc.name and scope in self.by_name:
            path = self.by_name[scope]["_source_path"]
            self.doc = document.MapDocument(engineio.load_map(path),
                                            self.tileset,
                                            history=self.history)
            self.map_choice.set(scope)
            self._build_browser()
            self._refresh_periods()
            return True
        return False

    def on_undo(self):
        peek = self.history._undo[-1] if self.history.can_undo else None
        switched = self._follow_scope(peek) if peek else False
        edit = self.history.undo()
        self._after_history(edit, "undo",
                            note=" (switched map)" if switched else "")

    def on_redo(self):
        peek = self.history._redo[-1] if self.history.can_redo else None
        switched = self._follow_scope(peek) if peek else False
        edit = self.history.redo()
        self._after_history(edit, "redo",
                            note=" (switched map)" if switched else "")

    def _after_history(self, edit, what, note=""):
        self._cell_images.clear()
        if self.art is not None and self.art.win.winfo_exists():
            self.art.refresh()
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"{what}: {edit}{note}" if edit
                           else f"nothing to {what}")

    def on_validate(self):
        self.refresh_report(self._validate_with(self.doc.map))

    # -------------------------------------------------- AI proposals ----
    def on_load_proposal(self):
        """Load a proposal file and PREVIEW it. Loading never applies it.

        The approved workflow is that the AI proposes and the Executive
        disposes, so a proposal is a file that must be seen before it can
        land. MAP-1's staleness check is preserved: a proposal computed
        against a revision the map has since moved past is refused unless it is
        forced, and a forced application is recorded in the history.
        """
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
            if prop["map"] in self.by_name:
                self.open_map(prop["map"])
            else:
                self.messagebox.showerror(
                    "Wrong map",
                    f"that proposal is for {prop['map']!r}, which this "
                    f"resource tree does not contain")
                return
        self.pending_proposal = prop
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"previewing a proposal for {prop['map']!r} "
                                f"-- nothing has been applied")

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
                 f"{' (FORCED over a stale proposal)' if report['forced'] else ''}"
                 f"; one undo takes it back")

    def on_open_art(self):
        from . import artpanel
        if self.art is not None and self.art.win.winfo_exists():
            self.art.win.lift()
            return self.art
        self.art = artpanel.ArtPanel(self)
        return self.art

    def on_diagnostic(self, _event=None):
        """Selecting a diagnostic centres its cell, at the current zoom."""
        sel = self.diag_list.curselection()
        if not sel or sel[0] >= len(self._findings):
            return
        f = self._findings[sel[0]]
        if f.map_name and f.map_name != self.doc.name \
                and f.map_name in self.by_name:
            self.open_map(f.map_name)
        if f.cell is not None:
            self.centre_on(*f.cell)
            self._mark(f.cell[0], f.cell[1], "#FFFFFF", "!", width=3)
            self.status.config(text=f"{f.code} at ({f.cell[0]},{f.cell[1]}): "
                                    f"{f.message[:100]}")
        else:
            self.status.config(text=f"{f.code}: {f.message[:140]}")

    # ------------------------------------------------- landmark editing --
    def on_move_landmark(self, lid=None, to=None, confirm=True):
        """Move a landmark to the hovered cell, deliberately.

        A LANDMARK NEVER MOVES BY ITSELF. Painting a bridge somewhere else does
        not drag the landmark that names it -- the period comparison reports the
        drift and the author decides. This is how they decide, and the
        confirmation names the TERRAIN it would land on, because a landmark on
        water is usually the mistake.
        """
        marks = periods.landmarks(self.doc.map)
        if not marks:
            self.messagebox.showinfo("No landmarks",
                                     f"{self.doc.name} declares none.")
            return None
        if lid is None:
            from tkinter import simpledialog
            lid = simpledialog.askstring(
                "Move landmark",
                "Which landmark?\n" + ", ".join(sorted(marks))
                + "\n\nIt moves to the cell the cursor was last over.",
                parent=self.win)
        if not lid or lid not in marks:
            return None
        cell = tuple(to) if to else self._hover_cell
        if cell is None or not gestures.in_bounds(self.doc.width,
                                                 self.doc.height, *cell):
            self.messagebox.showinfo(
                "Where?", "Hover the cell you want it moved to first.")
            return None
        mt = self.doc.metatile_at(*cell)
        if confirm and not self.messagebox.askyesno(
                "Move landmark",
                f"Move {lid!r} from {marks[lid]} to {tuple(cell)}?\n\n"
                f"The terrain there is {mt['name'] if mt else '?'} "
                f"({mt['collision'] if mt else '?'}).\n\n"
                f"Nothing else moves: the other periods keep their own "
                f"{lid!r} where it is."):
            return None
        self.doc.set_landmark(lid, cell)
        self.redraw()
        self.refresh_report()
        self.status.config(
            text=f"moved {lid!r} to ({cell[0]},{cell[1]}) on "
                 f"{mt['name'] if mt else '?'}")
        return cell

    # ---------------------------------------------------------- reports --
    def _validate_with(self, edited: dict) -> dict:
        """Validate the whole SET with the open map's edits substituted in.

        The set, not the map: an aggregate bank overflow and a transition to a
        missing destination are both properties of the set, and an editor that
        validated one map at a time would never report either.
        """
        others = [engineio.strip_private(m) for m in self.maps
                  if m["name"] != edited.get("name")]
        merged = others + [engineio.strip_private(edited)]
        merged.sort(key=lambda m: m.get("id", 0))
        return validate.validate_set(merged, self.tileset, self.limits,
                                     self.bank_bytes, tiles=self.tiles)

    def report_text(self) -> str:
        """Every reporting pane as one string.

        MAP-3 split the single report pane into capacity, proposal,
        diagnostics and history. This keeps "what does the editor currently
        say?" answerable in one call, which is what the driven-UI tests ask.
        """
        return "\n".join([
            self.capacity_text.get("1.0", "end"),
            self.proposal_text.get("1.0", "end"),
            "\n".join(self.diag_list.get(0, "end")),
            "\n".join(self.history_list.get(0, "end")),
        ])

    def refresh_report(self, result=None):
        result = result or self._validate_with(self.doc.map)
        self._result = result
        led = result["ledger"]
        cap = shared.capacity(self.tileset, self.tiles, self.limits)

        self.capacity_text.delete("1.0", "end")
        self.capacity_text.insert("1.0", "\n".join([
            shared.format_capacity(cap), "", capacity.format_ledger(led)]))

        self.proposal_text.delete("1.0", "end")
        if self.pending_proposal:
            self.proposal_text.insert(
                "1.0", proposal.format_preview(
                    proposal.preview(self.pending_proposal, self.doc)))
        else:
            self.proposal_text.insert("1.0", "no proposal loaded")

        self.diag_list.delete(0, "end")
        self._findings = list(result["findings"])
        for f in self._findings:
            where = f.map_name or "<set>"
            if f.cell is not None:
                where += f" ({f.cell[0]},{f.cell[1]})"
            self.diag_list.insert(
                "end", f"{f.severity[:4].upper()} {f.code} {where}")
            self.diag_list.itemconfig(
                "end", foreground={"error": "#B00000", "warning": "#A06000",
                                   "info": "#404040"}.get(f.severity, "black"))
        if not self._findings:
            self.diag_list.insert("end", "no findings")
        self._refresh_state()

    # ------------------------------------------------------------- save --
    def _write_fn(self):
        """What a save writes into the staged tree.

        Maps AND the tileset AND the tile sheet, because all three are
        editable and a compound edit is one save. The dirty flags keep a save
        from rewriting artwork nobody touched: an untouched resource must come
        out byte-identical, which is also what keeps the promotion set small.
        """
        target = pathlib.Path(self.doc.path).name
        doc_map = copy.deepcopy(engineio.strip_private(self.doc.map))
        tileset = copy.deepcopy(engineio.strip_private(self.tileset)) \
            if self.ts_dirty else None
        sheet_text = self.sheet.dumps() if self.art_dirty else None
        ts_rel = self.tileset_rel
        sheet_rel = self.tileset["tile_sheet"]
        # Maps whose LEGEND the art panel repointed. A local copy repoints one
        # period's legend, and that map has to be in the same save or the tree
        # is briefly inconsistent -- a legend naming a metatile that does not
        # exist yet.
        others = {pathlib.Path(self.by_name[name]["_source_path"]).name:
                  copy.deepcopy(engineio.strip_private(self.by_name[name]))
                  for name in sorted(self.legend_dirty)
                  if name != self.doc.name}

        def write_fn(tree):
            tree = pathlib.Path(tree)
            engineio.save_map(doc_map, tree / "maps" / target)
            for filename, m in others.items():
                engineio.save_map(m, tree / "maps" / filename)
            if tileset is not None:
                engineio.write_text_atomic(tree / ts_rel,
                                           engineio.dump_json(tileset))
            if sheet_text is not None:
                engineio.write_text_atomic(tree / sheet_rel, sheet_text)
        return write_fn

    def on_save(self):
        """Stage, gate, promote. THERE IS NO SAVE-ANYWAY PATH TO LIVE FILES.

        The gates are built by `compiler.default_gates` and cannot be omitted.
        A DESTRUCTIVE confirmation authorises `allow_destructive` and nothing
        else; a SHARED confirmation authorises a LOCAL COPY and nothing else; a
        validation or compiler refusal has no override at all -- the author is
        offered a DRAFT outside the live resources instead.
        """
        result = self._validate_with(self.doc.map)
        if result["errors"]:
            self._refused("validation",
                          "\n".join(str(f) for f in result["errors"]), result)
            return

        res = compiler.staged_export(self._write_fn(), self.resource_root,
                                     self.engine, label="editor save")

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

        if not res["ok"] and res.get("stage") == "shared":
            if not self._ask_local_copy(res):
                self.status.config(text="shared-resource save cancelled; "
                                        "nothing was written")
                self.refresh_report(result)
                return
            res = compiler.staged_export(
                self._write_fn(), self.resource_root, self.engine,
                shared_policy="localize", label="editor save (local copy)")

        if not res["ok"]:
            self._refused(res.get("stage"), res["stderr"], result)
            return

        self.doc._saved_revision = self.doc.revision
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        # THE SAVED STATE IS THE NEW BASELINE, so the timeline is cleared. Every
        # recorded "before" refers to content that is no longer on disk, and
        # `_reload_tree` replaces the document objects those closures mutate --
        # so keeping them would make undo write stale bytes into a document
        # that has been reloaded underneath it.
        self.history.clear()
        self._reload_tree()
        self.refresh_report()
        extra = ""
        if res.get("localized"):
            extra = ("; took a LOCAL COPY of "
                     + ", ".join(l["link"] for l in res["localized"]
                                 if l.get("localized")))
        self.status.config(
            text=f"saved {len(res.get('promoted_files') or [])} file(s); all "
                 f"gates passed; revision {self.doc.revision}{extra}")

    def _ask_local_copy(self, res) -> bool:
        """A local copy, or nothing. CROSS-TREE FOLLOW IS NOT OFFERED HERE.

        Writing through a link into another project cannot be journalled by
        this transaction, so an interruption would not be recoverable -- that
        is D9. The review build therefore does not expose it at all; the
        toolkit's API can still do it, deliberately and behind its own flag.
        """
        links = ", ".join(res.get("links") or [])
        return self.messagebox.askyesno(
            "Shared resources",
            f"{res['stderr'][:1200]}\n\n"
            f"Take a LOCAL COPY of {links} into this project?\n\n"
            f"This project gets its own independent copy, with everything that "
            f"was in there; the original is left exactly as it is. Writing "
            f"into the other project is not offered here, because an "
            f"interruption part-way through it could not be recovered.")

    def _refused(self, stage, message, result):
        """Report a refusal, attribute it, and offer a DRAFT -- not an override."""
        label = {"validation": "the toolkit's validator",
                 "compiler": "the engine's asset compiler",
                 "destructive": "the destructive-edit check",
                 "shared": "the shared-resource check",
                 "source_drift": "the source-change check",
                 "staging": "staging"}.get(stage, str(stage))
        first = compiler.first_error_line(message) if message else ""
        self.refresh_report(result)
        if self.messagebox.askyesno(
                f"Refused by {label} -- nothing was written",
                f"{first[:1200]}\n\n"
                f"The live resources are unchanged and your edits are still "
                f"open.\n\nSave a DRAFT copy outside the live resources?"):
            self.on_save_draft()
        else:
            self.status.config(text=f"refused by {label}; live resources "
                                    f"unchanged, edits retained")

    def on_save_draft(self):
        """Write the whole edited tree to a clearly labelled draft directory.

        THE ONLY PLACE AN INVALID TREE MAY BE WRITTEN. An invalid draft is
        allowed outside live resources and must be clearly labelled, so the
        draft carries a README saying what it is and why it did not pass -- a
        draft found later must not be mistaken for a resource tree.
        """
        out = pathlib.Path(self.draft_root) / (
            f"{self.doc.name}-{self.doc.revision}")
        try:
            export.materialize(self.resource_root, out)
            self._write_fn()(out)
            result = self._validate_with(self.doc.map)
            (out / "DRAFT-NOT-A-RESOURCE-TREE.md").write_text(
                f"# DRAFT -- NOT A RESOURCE TREE\n\n"
                f"Written by the NES Map Toolkit editor.\n\n"
                f"* map: `{self.doc.name}`\n"
                f"* revision: `{self.doc.revision}`\n"
                f"* source tree: `{self.resource_root}`\n"
                f"* errors at the time of writing: {len(result['errors'])}\n\n"
                f"## Why it was refused\n\n"
                + ("".join(f"* {f}\n" for f in result["errors"])
                   or "* nothing -- this draft was taken deliberately\n")
                + "\n**Do not compile or ship this tree.** It exists so the "
                  "edits are not lost while they are corrected. Fix the "
                  "errors in the editor and save to the live tree; then "
                  "delete this directory.\n")
        except Exception as exc:
            self.messagebox.showerror("Could not write the draft", str(exc))
            return
        self.messagebox.showinfo(
            "Draft written",
            f"{out}\n\nLabelled DRAFT-NOT-A-RESOURCE-TREE.md. The live "
            f"resources are unchanged and your edits are still open.")
        self.status.config(text=f"draft written to {out}")

    def on_reopen(self):
        if self.dirty and not self._confirm_discard():
            return
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        self.history.clear()
        self._reload_tree()
        self.doc.reload()
        self._build_browser()
        self._refresh_periods()
        self.redraw()
        self.refresh_report()
        self.status.config(text=f"reopened {self.doc.name}; revision "
                                f"{self.doc.revision}")

    def _reload_tree(self):
        self.maps = engineio.resource_root_maps(self.resource_root)
        self.by_name = {m["name"]: m for m in self.maps}
        self.map_box.config(values=[m["name"] for m in self.maps])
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
        self._build_browser()
        self.redraw()


def main(args) -> int:
    tk, _ttk, _fd, _mb = _require_tk()
    root = pathlib.Path(args.root).expanduser()
    try:
        eng = compiler.EngineRef.discover(
            pathlib.Path(args.engine).expanduser(), args.config)
    except compiler.CompilerError as exc:
        print(f"error: {exc}\n\n"
              f"  --engine must point at a jrpg-engine checkout: the "
              f"directory that holds tools/gen_world_assets.py and config/.\n"
              f"  For example:\n"
              f"      --engine C:\\Users\\you\\jrpg-engine\n",
              file=sys.stderr)
        return 2
    if not (root / "maps").is_dir():
        print(f"error: {root} is not a resource tree -- it has no maps/ "
              f"directory.", file=sys.stderr)
        return 2
    win = tk.Tk()
    EditorApp(win, root, eng, getattr(args, "map", None),
              draft_root=getattr(args, "drafts", None))
    win.mainloop()
    return 0


if __name__ == "__main__":                            # pragma: no cover
    from . import cli
    sys.exit(cli.main(["edit"] + sys.argv[1:]))
