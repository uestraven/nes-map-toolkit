"""The tile and metatile authoring window.

A SEPARATE TOP-LEVEL, NOT A TAB, and the reason is the comparison MAP-2 asks
for: "Show the assembled result beside its appearance on the map." A tab would
hide the map while the metatile is being built, which is exactly when the
author needs to see both.

THE TK LAYER DECIDES NOTHING, same rule as the map editor. Pixels live in
`nesmap.art.TileSheet`, which preserves the authored file's own comments;
sharing and capacity live in `nesmap.shared`; legality lives in
`nesmap.validate.check_tileset`; writing lives in `nesmap.export`. What is here
is layout, input and drawing, so a display-less machine can still prove the
whole artwork workflow.

Keys: left-click draws with the selected colour index, right-click picks the
index under the cursor, `f` fills the enclosed region, `c` clears the tile,
Ctrl-Z / Ctrl-Y undo and redo, `g` toggles the grid.
"""

from __future__ import annotations

import copy
import pathlib

from . import art, gestures, shared, validate

PIXEL_SCALE = 24                 # screen pixels per NES pixel in the canvas
PREVIEW_SCALE = 1                # native scale, for the honest view
METATILE_PREVIEW_SCALE = 4
QUADRANTS = ("tl", "tr", "bl", "br")


class ArtEdit:
    """One reversible artwork change. A compound edit is ONE of these.

    `apply` and `revert` are closures over captured state rather than diffs,
    because a variant creation touches the sheet, the tileset's tile list, its
    metatile list and several map legends at once -- and assignment item 2
    requires that to be one undoable operation, not five.
    """

    __slots__ = ("label", "apply_fn", "revert_fn", "kind", "scope")

    def __init__(self, label, apply_fn, revert_fn, kind="art", scope=None):
        self.label = label
        self.apply_fn = apply_fn
        self.revert_fn = revert_fn
        self.kind = kind
        # Artwork belongs to no particular map, so the editor does not switch
        # maps to undo it. A compound variant names the map whose legend it
        # repointed, because THAT part does belong to one.
        self.scope = scope

    def __str__(self):
        return self.label


class ArtPanel:
    """The pixel editor, the metatile assembler and the sharing report."""

    def __init__(self, parent_app):
        self.app = parent_app
        self.tk = parent_app.tk
        self.ttk = parent_app.ttk
        self.messagebox = parent_app.messagebox
        self.win = self.tk.Toplevel(parent_app.win)
        self.win.title("NES Map Toolkit -- tiles and metatiles")
        self.win.geometry("1180x880")

        # THE APP'S SHEET, NOT A SECOND COPY. A first draft loaded its own,
        # so a tile added here was listed in the tileset the app would save and
        # ABSENT from the sheet the app would save -- the export refused with
        # "tile listed but not defined", which is the compiler catching an
        # editor bug. One sheet object, shared.
        self.sheet = self.app.sheet
        self.tile_name = self.sheet.names[0]
        self.metatile_name = (self.app.tileset["metatiles"] or [{}])[0].get(
            "name")
        self.colour = 1
        # "pencil" or "fill". The fill tool is what gives `on_fill` a seed --
        # the D10 fix needs a click, and a click needs a tool to be in.
        self.tool = "pencil"
        self.show_grid = True
        # THE APP'S SHARED TIMELINE, not a second stack. MAP-2 gave the map
        # document and this panel one each, so undo after "paint a tile, then
        # paint a cell" took back whichever the focused window owned -- and the
        # author cannot tell which that is. MAP-3 requires undo consistency
        # across art and map edits.
        self.history = parent_app.history
        self._images = {}
        self._drawing = False
        self._stroke_before = None

        self._build()
        self.select_tile(self.tile_name)
        self.refresh()

    # ----------------------------------------------------------- state --
    @property
    def tileset(self):
        return self.app.tileset

    def _commit(self, edit: ArtEdit) -> None:
        self.history.push(edit)
        self.app.art_dirty = True
        self.refresh()

    def undo(self):
        """Undo walks the SHARED timeline, so it takes back whatever happened
        last -- a pixel, a cell, or a compound variant -- and the map window is
        redrawn with it."""
        e = self.history.undo()
        self._after(e)
        return e

    def redo(self):
        e = self.history.redo()
        self._after(e)
        return e

    def _after(self, _edit):
        self.refresh()
        self.app._cell_images.clear()
        self.app.redraw()
        self.app.refresh_report()

    def history_entries(self) -> list:
        """The shared timeline. NOT called `history`: that name is the History
        object itself, and an instance attribute shadows a method."""
        return self.history.entries()

    # ------------------------------------------------------------- UI ---
    def _build(self):
        tk, ttk = self.tk, self.ttk
        bar = ttk.Frame(self.win, padding=(6, 4))
        bar.pack(side="top", fill="x")

        ttk.Label(bar, text="tile").pack(side="left")
        self.tile_choice = tk.StringVar()
        self.tile_box = ttk.Combobox(bar, textvariable=self.tile_choice,
                                     values=self.sheet.names,
                                     state="readonly", width=18)
        self.tile_box.pack(side="left", padx=(4, 10))
        self.tile_box.bind("<<ComboboxSelected>>",
                           lambda _e: self.select_tile(self.tile_choice.get()))

        self.tool_var = tk.StringVar(value="pencil")
        for value, text in (("pencil", "pencil"), ("fill", "fill")):
            ttk.Radiobutton(bar, text=text, value=value,
                            variable=self.tool_var,
                            command=self._set_tool).pack(side="left")
        for label, cmd in (("Undo", self.undo), ("Redo", self.redo),
                           ("Clear", self.on_clear),
                           ("New tile", self.on_new_tile),
                           ("Duplicate", self.on_duplicate_tile),
                           ("Rename", self.on_rename_tile),
                           ("Remove", self.on_remove_tile),
                           ("Local copy...", self.on_local_copy),
                           ("Close", self.win.destroy)):
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=2)

        self.grid_var = tk.IntVar(value=1)
        ttk.Checkbutton(bar, text="grid", variable=self.grid_var,
                        command=self.refresh).pack(side="left", padx=(10, 0))

        body = ttk.Frame(self.win)
        body.pack(side="top", fill="both", expand=True)

        # ---- left: the 8x8 canvas and the palette ------------------------
        left = ttk.Frame(body, padding=(6, 4))
        left.pack(side="left", fill="y")
        ttk.Label(left, text="8 x 8 pixels, indexed").pack(anchor="w")
        self.pixels = tk.Canvas(left, width=art.TILE_PX * PIXEL_SCALE,
                                height=art.TILE_PX * PIXEL_SCALE,
                                background="#202020", highlightthickness=1)
        self.pixels.pack(anchor="w", pady=(2, 6))
        self.pixels.bind("<Button-1>", self.on_press)
        self.pixels.bind("<B1-Motion>", self.on_drag)
        self.pixels.bind("<ButtonRelease-1>", self.on_release)
        self.pixels.bind("<Button-3>", self.on_pick)

        ttk.Label(left, text="colour index").pack(anchor="w")
        self.swatches = ttk.Frame(left)
        self.swatches.pack(anchor="w", pady=(2, 6))
        self.colour_label = ttk.Label(left, text="")
        self.colour_label.pack(anchor="w")

        ttk.Label(left, text="native scale").pack(anchor="w", pady=(8, 0))
        self.native = tk.Canvas(left, width=art.METATILE_PX * 3,
                                height=art.METATILE_PX * 3,
                                background="#000000", highlightthickness=1)
        self.native.pack(anchor="w")

        # ---- middle: the metatile assembler -----------------------------
        mid = ttk.Frame(body, padding=(6, 4))
        mid.pack(side="left", fill="y")
        ttk.Label(mid, text="metatile").pack(anchor="w")
        self.mt_choice = tk.StringVar()
        self.mt_box = ttk.Combobox(
            mid, textvariable=self.mt_choice,
            values=[mt.get("name") for mt in self.tileset["metatiles"]],
            state="readonly", width=18)
        self.mt_box.pack(anchor="w", pady=(2, 6))
        self.mt_box.bind("<<ComboboxSelected>>",
                         lambda _e: self.select_metatile(self.mt_choice.get()))

        self.mt_canvas = tk.Canvas(
            mid, width=art.METATILE_PX * METATILE_PREVIEW_SCALE,
            height=art.METATILE_PX * METATILE_PREVIEW_SCALE,
            background="#000000", highlightthickness=1)
        self.mt_canvas.pack(anchor="w")
        ttk.Label(mid, text="quadrants (tl, tr, bl, br)").pack(anchor="w",
                                                               pady=(6, 0))
        self.quad_vars = []
        for q in QUADRANTS:
            row = ttk.Frame(mid)
            row.pack(anchor="w")
            ttk.Label(row, text=f"{q} ", width=4).pack(side="left")
            var = self.tk.StringVar()
            box = ttk.Combobox(row, textvariable=var, values=self.sheet.names,
                               state="readonly", width=15)
            box.pack(side="left")
            box.bind("<<ComboboxSelected>>",
                     lambda _e, qq=q: self.on_set_quadrant(qq))
            self.quad_vars.append(var)

        for label, attr, values in (
                ("palette", "pal_var", ["0", "1", "2", "3"]),
                ("collision", "coll_var", sorted(validate.COLLISION)),
                ("terrain", "terr_var",
                 sorted(set(validate.TERRAIN) | set(validate.TERRAIN_ALIASES)))):
            row = ttk.Frame(mid)
            row.pack(anchor="w", pady=(4, 0))
            ttk.Label(row, text=label, width=9).pack(side="left")
            var = self.tk.StringVar()
            setattr(self, attr, var)
            box = ttk.Combobox(row, textvariable=var, values=values,
                               state="readonly", width=14)
            box.pack(side="left")
            box.bind("<<ComboboxSelected>>",
                     lambda _e, a=label: self.on_set_property(a))

        ttk.Label(mid, text="as it appears on the map").pack(anchor="w",
                                                             pady=(10, 0))
        self.map_canvas = tk.Canvas(mid, width=5 * art.METATILE_PX * 2,
                                    height=3 * art.METATILE_PX * 2,
                                    background="#000000", highlightthickness=1)
        self.map_canvas.pack(anchor="w")

        for label, cmd in (("New metatile", self.on_new_metatile),
                           ("Duplicate", self.on_duplicate_metatile),
                           ("Remove", self.on_remove_metatile)):
            ttk.Button(mid, text=label, command=cmd).pack(anchor="w", pady=1)

        # ---- right: sharing, capacity and findings ----------------------
        right = ttk.Frame(body, padding=(6, 4))
        right.pack(side="right", fill="both", expand=True)
        ttk.Label(right, text="sharing, capacity and findings").pack(anchor="w")
        self.report = self.tk.Text(right, width=58, wrap="word",
                                   font=("TkFixedFont", 8))
        self.report.pack(fill="both", expand=True)

        self.status = self.ttk.Label(self.win, anchor="w", padding=(6, 3),
                                     relief="sunken")
        self.status.pack(side="bottom", fill="x")

        self.win.bind("<Control-z>", lambda _e: self.undo())
        self.win.bind("<Control-y>", lambda _e: self.redo())
        self.win.bind("<Control-Shift-Z>", lambda _e: self.redo())
        self.win.bind("f", lambda _e: self.on_fill())
        self.win.bind("c", lambda _e: self.on_clear())
        self.win.bind("g", lambda _e: self._toggle_grid())

    def _set_tool(self):
        self.tool = self.tool_var.get()
        self.status.config(
            text=f"tool: {self.tool}"
                 + ("  -- click a pixel to flood from THERE"
                    if self.tool == "fill" else ""))

    def _toggle_grid(self):
        self.grid_var.set(0 if self.grid_var.get() else 1)
        self.refresh()

    # -------------------------------------------------------- selection --
    def select_tile(self, name):
        if not self.sheet.has(name):
            return
        self.tile_name = name
        self.tile_choice.set(name)
        self.refresh()

    def select_metatile(self, name):
        self.metatile_name = name
        self.mt_choice.set(name or "")
        self.refresh()

    def _metatile(self):
        for mt in self.tileset["metatiles"]:
            if mt.get("name") == self.metatile_name:
                return mt
        return None

    def _palette_for_tile(self) -> int:
        """Which palette to PREVIEW an 8x8 tile in.

        A tile has no palette of its own -- the METATILE selects one, and the
        same tile may appear under several. The preview follows the selected
        metatile when it uses this tile, and otherwise the first metatile that
        does, so the author is never shown colours no metatile would give it.
        """
        mt = self._metatile()
        if mt and self.tile_name in (mt.get("tiles") or []):
            return mt.get("palette", 0)
        for other in self.tileset["metatiles"]:
            if self.tile_name in (other.get("tiles") or []):
                return other.get("palette", 0)
        return 0

    # ---------------------------------------------------------- drawing --
    def refresh(self):
        self._draw_pixels()
        self._draw_swatches()
        self._draw_native()
        self._draw_metatile()
        self._draw_map_context()
        self._refresh_report()

    def _rgb(self, index, palette=None):
        pal = art.palette_rgb(self.tileset,
                              self._palette_for_tile() if palette is None
                              else palette)
        r, g, b = pal[index]
        return f"#{r:02X}{g:02X}{b:02X}"

    def _draw_pixels(self):
        c = self.pixels
        c.delete("all")
        rows = self.sheet.tile(self.tile_name)
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                idx = art.INK[ch]
                c.create_rectangle(
                    x * PIXEL_SCALE, y * PIXEL_SCALE,
                    (x + 1) * PIXEL_SCALE, (y + 1) * PIXEL_SCALE,
                    fill=self._rgb(idx),
                    outline="#404040" if self.grid_var.get() else "")

    def _draw_swatches(self):
        for child in self.swatches.winfo_children():
            child.destroy()
        pal_index = self._palette_for_tile()
        pal = self.tileset["palettes"][pal_index]
        for i in range(4):
            btn = self.tk.Button(
                self.swatches, width=3, height=1,
                background=self._rgb(i), activebackground=self._rgb(i),
                relief="sunken" if i == self.colour else "raised", bd=3,
                command=lambda n=i: self.set_colour(n))
            btn.grid(row=0, column=i, padx=1)
        note = ("entry 0 is the UNIVERSAL BACKDROP, shared by all four "
                "palettes" if self.colour == 0 else "")
        self.colour_label.config(
            text=f"index {self.colour}  palette {pal_index} "
                 f"({pal.get('name')}) = ${pal['colours'][self.colour]}"
                 + (f"\n{note}" if note else ""))

    def set_colour(self, n):
        self.colour = n
        self._draw_swatches()

    def _draw_native(self):
        """The tile at NATIVE SCALE, three times across.

        An 8x8 tile at 24x magnification always looks deliberate. Repeating it
        at 1:1 is the only honest preview of what a field of it looks like on a
        television, and it is the view that catches a texture that shimmers.
        """
        c = self.native
        c.delete("all")
        rows = self.sheet.tile(self.tile_name)
        for ty in range(3):
            for tx in range(3):
                for y, row in enumerate(rows):
                    for x, ch in enumerate(row):
                        px = tx * art.TILE_PX + x
                        py = ty * art.TILE_PX + y
                        c.create_rectangle(px * 2, py * 2, px * 2 + 2,
                                           py * 2 + 2,
                                           fill=self._rgb(art.INK[ch]),
                                           outline="")

    def _draw_metatile(self):
        c = self.mt_canvas
        c.delete("all")
        mt = self._metatile()
        if mt is None:
            return
        for i, var in enumerate(self.quad_vars):
            var.set((mt.get("tiles") or ["", "", "", ""])[i]
                    if i < len(mt.get("tiles") or []) else "")
        self.pal_var.set(str(mt.get("palette", 0)))
        self.coll_var.set(mt.get("collision", ""))
        self.terr_var.set(mt.get("terrain", ""))
        try:
            rows = art.metatile_rgb_rows(self.tileset, self.sheet.rows, mt)
        except art.ArtError:
            return
        s = METATILE_PREVIEW_SCALE
        for y, row in enumerate(rows):
            for x, (r, g, b) in enumerate(row):
                c.create_rectangle(x * s, y * s, x * s + s, y * s + s,
                                   fill=f"#{r:02X}{g:02X}{b:02X}", outline="")
        if self.grid_var.get():
            half = art.TILE_PX * s
            c.create_line(half, 0, half, art.METATILE_PX * s, fill="#808080")
            c.create_line(0, half, art.METATILE_PX * s, half, fill="#808080")

    def _draw_map_context(self):
        """The metatile in its NEIGHBOURHOOD on the open map.

        "Show the assembled result beside its appearance on the map" -- a
        metatile in isolation cannot show a seam, and a seam against its
        neighbours is most of what tile art is.
        """
        c = self.map_canvas
        c.delete("all")
        doc = self.app.doc
        if doc is None or self.metatile_name is None:
            return
        legend = doc.map.get("legend") or {}
        chars = [ch for ch, n in legend.items() if n == self.metatile_name]
        if not chars:
            c.create_text(8, 8, anchor="nw", fill="#A0A0A0",
                          font=("TkFixedFont", 8),
                          text=f"{self.metatile_name} is not in\n"
                               f"{doc.name}'s legend")
            return
        found = None
        for y, row in enumerate(doc.map["rows"]):
            for x, ch in enumerate(row):
                if ch in chars:
                    found = (x, y)
                    break
            if found:
                break
        if not found:
            c.create_text(8, 8, anchor="nw", fill="#A0A0A0",
                          font=("TkFixedFont", 8),
                          text=f"no cell in {doc.name}\nuses it yet")
            return
        fx, fy = found
        mt_by_name = {mt.get("name"): mt for mt in self.tileset["metatiles"]}
        px = art.METATILE_PX * 2
        for dy in range(3):
            for dx in range(5):
                x, y = fx - 2 + dx, fy - 1 + dy
                if not (0 <= x < doc.width and 0 <= y < doc.height):
                    continue
                mt = mt_by_name.get(legend.get(doc.char_at(x, y)))
                if mt is None:
                    continue
                try:
                    rows = art.metatile_rgb_rows(self.tileset,
                                                 self.sheet.rows, mt)
                except art.ArtError:
                    continue
                for ry, row in enumerate(rows):
                    for rx, (r, g, b) in enumerate(row):
                        c.create_rectangle(dx * px + rx * 2, dy * px + ry * 2,
                                           dx * px + rx * 2 + 2,
                                           dy * px + ry * 2 + 2,
                                           fill=f"#{r:02X}{g:02X}{b:02X}",
                                           outline="")
                if (x, y) == found:
                    c.create_rectangle(dx * px, dy * px, dx * px + px,
                                       dy * px + px, outline="#FFFF00",
                                       width=2)

    # ----------------------------------------------------------- input --
    def _cell(self, event):
        x, y = event.x // PIXEL_SCALE, event.y // PIXEL_SCALE
        if 0 <= x < art.TILE_PX and 0 <= y < art.TILE_PX:
            return x, y
        return None

    def on_press(self, event):
        cell = self._cell(event)
        if self.tool == "fill":
            if cell:
                self.on_fill(cell)
            return
        self._drawing = True
        self._stroke_before = list(self.sheet.tile(self.tile_name))
        self.on_drag(event)

    def on_drag(self, event):
        if not self._drawing:
            return
        cell = self._cell(event)
        if cell is None:
            return
        x, y = cell
        rows = list(self.sheet.tile(self.tile_name))
        ch = " .123"[self.colour + 1] if self.colour else "."
        if rows[y][x] == ch:
            return
        rows[y] = rows[y][:x] + ch + rows[y][x + 1:]
        self.sheet.set_tile(self.tile_name, rows)
        self._draw_pixels()
        self._draw_native()
        self._draw_metatile()

    def on_release(self, _event):
        """A whole stroke is one undo step, like a map brush stroke."""
        if not self._drawing:
            return
        self._drawing = False
        before = self._stroke_before
        after = list(self.sheet.tile(self.tile_name))
        self._stroke_before = None
        if before == after:
            return
        name = self.tile_name
        self._commit(ArtEdit(
            f"paint {name}",
            lambda: self.sheet.set_tile(name, after),
            lambda: self.sheet.set_tile(name, before)))

    def on_pick(self, event):
        cell = self._cell(event)
        if cell:
            x, y = cell
            self.set_colour(art.INK[self.sheet.tile(self.tile_name)[y][x]])

    def on_fill(self, seed=None):
        """Flood from the CLICKED pixel. **THIS IS THE D10 FIX.**

        MAP-2's fill had no seed -- it flooded from (0, 0) unconditionally, so
        filling a shape anywhere else was impossible and the button was a trap.
        It now takes the seed from the click when the fill tool is armed, and
        shares `gestures.flood` with the map editor, because the two were
        always the same problem.

        With no seed and no armed click it falls back to (0, 0) and says so, so
        a keyboard `f` still does something predictable.
        """
        sx, sy = seed if seed else (0, 0)
        rows = list(self.sheet.tile(self.tile_name))
        if not gestures.in_bounds(art.TILE_PX, art.TILE_PX, sx, sy):
            self.status.config(text=f"fill: ({sx},{sy}) is outside the tile")
            return
        if art.INK[rows[sy][sx]] == self.colour:
            self.status.config(
                text=f"fill: ({sx},{sy}) already has index {self.colour}")
            return
        cells = gestures.flood(rows, sx, sy)
        ch = " .123"[self.colour + 1] if self.colour else "."
        after = gestures.apply_rows(rows, [(x, y, ch) for x, y in cells])
        before = list(rows)
        name = self.tile_name
        self._commit(ArtEdit(
            f"fill {name} from ({sx},{sy}) with index {self.colour} "
            f"({len(cells)} px)",
            lambda: self.sheet.set_tile(name, after),
            lambda: self.sheet.set_tile(name, before)))

    def on_clear(self):
        name = self.tile_name
        before = list(self.sheet.tile(name))
        after = ["." * art.TILE_PX] * art.TILE_PX
        if before == after:
            return
        self._commit(ArtEdit(
            f"clear {name}",
            lambda: self.sheet.set_tile(name, after),
            lambda: self.sheet.set_tile(name, before)))

    def on_set_quadrant(self, quadrant):
        mt = self._metatile()
        if mt is None:
            return
        i = QUADRANTS.index(quadrant)
        new = self.quad_vars[i].get()
        before = list(mt.get("tiles") or [])
        if i >= len(before) or before[i] == new:
            return
        after = list(before)
        after[i] = new
        name = mt["name"]
        self._commit(ArtEdit(
            f"{name} {quadrant} = {new}",
            lambda: self._set_mt_field(name, "tiles", after),
            lambda: self._set_mt_field(name, "tiles", before),
            kind="tileset"))

    def on_set_property(self, which):
        mt = self._metatile()
        if mt is None:
            return
        key = {"palette": "palette", "collision": "collision",
               "terrain": "terrain"}[which]
        var = {"palette": self.pal_var, "collision": self.coll_var,
               "terrain": self.terr_var}[which]
        value = int(var.get()) if key == "palette" else var.get()
        before = mt.get(key)
        if before == value:
            return
        name = mt["name"]
        note = ""
        if key == "collision":
            # A COLLISION CHANGE REVALIDATES EVERY MAP THAT USES IT. Item 2
            # asks for it explicitly, and it is the one metatile property that
            # can strand a required exit without a single cell being repainted.
            use = shared.metatile_usage(self.tileset, [
                m for m in self.app.maps]).get(name, {})
            note = (f"; revalidating {len(use.get('maps') or [])} map(s) that "
                    f"use it")
        if key == "palette":
            note = ("; the INDEXED PIXELS are unchanged -- a palette selects "
                    "colours, it does not rewrite art")
        self._commit(ArtEdit(
            f"{name} {key} = {value}{note}",
            lambda: self._set_mt_field(name, key, value),
            lambda: self._set_mt_field(name, key, before),
            kind="tileset"))

    def _set_mt_field(self, name, key, value):
        for mt in self.tileset["metatiles"]:
            if mt.get("name") == name:
                mt[key] = copy.deepcopy(value)
                self.app.ts_dirty = True
                return
        raise KeyError(name)

    # ------------------------------------------------------------ CRUD --
    def _ask(self, title, prompt, initial=""):
        from tkinter import simpledialog
        return simpledialog.askstring(title, prompt, initialvalue=initial,
                                      parent=self.win)

    def _capacity(self):
        return shared.capacity(self.tileset, self.sheet.rows, self.app.limits)

    def on_new_tile(self):
        name = self._ask("New tile", "name")
        if not name:
            return
        cap = self._capacity()
        if cap["tiles"]["free"] < 1:
            self.messagebox.showerror(
                "No tile capacity",
                f"{cap['tiles']['used']} of {cap['tiles']['cap']} tiles are "
                f"used. {cap['tiles']['why']}")
            return
        self._add_tile(name, ["." * art.TILE_PX] * art.TILE_PX)

    def on_duplicate_tile(self):
        src = self.tile_name
        name = self._ask("Duplicate tile", "new name", src + "_copy")
        if not name:
            return
        cap = self._capacity()
        if cap["tiles"]["free"] < 1:
            self.messagebox.showerror("No tile capacity",
                                      cap["tiles"]["why"])
            return
        self._add_tile(name, list(self.sheet.tile(src)))

    def _add_tile(self, name, rows):
        if self.sheet.has(name):
            self.messagebox.showerror("Already exists",
                                      f"tile {name!r} already exists")
            return
        listed = list(self.tileset["tiles"])

        def do():
            self.sheet.add_tile(name, rows)
            self.tileset["tiles"] = listed + [name]
            self.app.ts_dirty = True
            self.app.art_dirty = True

        def undo():
            self.sheet.remove_tile(name)
            self.tileset["tiles"] = list(listed)

        self._commit(ArtEdit(f"add tile {name}", do, undo, kind="tileset"))
        self.tile_box.config(values=self.sheet.names)
        self.select_tile(name)

    def on_rename_tile(self):
        old = self.tile_name
        new = self._ask("Rename tile", "new name", old)
        if not new or new == old:
            return
        if self.sheet.has(new):
            self.messagebox.showerror("Already exists",
                                      f"tile {new!r} already exists")
            return
        before_list = list(self.tileset["tiles"])
        before_mts = copy.deepcopy(self.tileset["metatiles"])

        def do():
            # A RENAME REWRITES EVERY REFERENCE. Leaving them behind is the
            # dangling reference item 2 requires be rejected, so the rename
            # carries them rather than refusing afterwards.
            self.sheet.rename_tile(old, new)
            self.tileset["tiles"] = [new if n == old else n
                                     for n in before_list]
            for mt in self.tileset["metatiles"]:
                mt["tiles"] = [new if t == old else t
                               for t in mt.get("tiles") or []]
            self.app.ts_dirty = True
            self.app.art_dirty = True

        def undo():
            self.sheet.rename_tile(new, old)
            self.tileset["tiles"] = list(before_list)
            self.tileset["metatiles"][:] = copy.deepcopy(before_mts)

        self._commit(ArtEdit(f"rename tile {old} -> {new}", do, undo,
                             kind="tileset"))
        self.tile_box.config(values=self.sheet.names)
        self.select_tile(new)

    def on_remove_tile(self):
        name = self.tile_name
        use = shared.tile_usage(self.tileset, [m for m in self.app.maps])
        users = use.get(name, {}).get("metatiles") or []
        if users:
            self.messagebox.showerror(
                "Still referenced",
                f"tile {name!r} is used by {len(users)} metatile(s): "
                f"{', '.join(users)}.\n\nRemoving it would leave dangling "
                f"references. Repoint those quadrants first.")
            return
        if not self.messagebox.askyesno(
                "Remove tile",
                f"Remove tile {name!r}? Its pixels are not recoverable from "
                f"the tileset, which only names it."):
            return
        rows = list(self.sheet.tile(name))
        listed = list(self.tileset["tiles"])
        at = listed.index(name) if name in listed else None

        def do():
            self.sheet.remove_tile(name)
            self.tileset["tiles"] = [n for n in listed if n != name]
            self.app.ts_dirty = True
            self.app.art_dirty = True

        def undo():
            self.sheet.add_tile(name, rows)
            self.tileset["tiles"] = list(listed)

        self._commit(ArtEdit(f"remove tile {name}", do, undo, kind="tileset"))
        self.tile_box.config(values=self.sheet.names)
        if self.sheet.names:
            self.select_tile(self.sheet.names[0])

    def on_new_metatile(self):
        name = self._ask("New metatile", "name")
        if not name:
            return
        self._add_metatile(name, {
            "name": name,
            "tiles": [self.tile_name] * 4,
            "palette": self._palette_for_tile(),
            "terrain": "grass",
            "collision": "open",
        })

    def on_duplicate_metatile(self):
        mt = self._metatile()
        if mt is None:
            return
        name = self._ask("Duplicate metatile", "new name",
                         mt["name"] + "_copy")
        if not name:
            return
        variant = copy.deepcopy(mt)
        variant["name"] = name
        self._add_metatile(name, variant)

    def _add_metatile(self, name, record):
        if any(mt.get("name") == name for mt in self.tileset["metatiles"]):
            self.messagebox.showerror("Already exists",
                                      f"metatile {name!r} already exists")
            return
        cap = self._capacity()
        if cap["metatiles"]["free"] < 1:
            self.messagebox.showerror("No metatile capacity",
                                      cap["metatiles"]["why"])
            return
        before = copy.deepcopy(self.tileset["metatiles"])

        def do():
            # APPENDED, NEVER INSERTED. Metatile order IS the index stored in
            # every map cell, so inserting one repaints every map above it.
            self.tileset["metatiles"].append(copy.deepcopy(record))
            self.app.ts_dirty = True

        def undo():
            self.tileset["metatiles"][:] = copy.deepcopy(before)

        self._commit(ArtEdit(f"add metatile {name}", do, undo,
                             kind="tileset"))
        self.mt_box.config(values=[mt.get("name")
                                   for mt in self.tileset["metatiles"]])
        self.select_metatile(name)

    def on_remove_metatile(self):
        mt = self._metatile()
        if mt is None:
            return
        name = mt["name"]
        use = shared.metatile_usage(self.tileset,
                                    [m for m in self.app.maps]).get(name, {})
        if use.get("maps"):
            self.messagebox.showerror(
                "Still referenced",
                f"metatile {name!r} is in the legend of "
                f"{', '.join(use['maps'])} and {use['total_cells']} cell(s) "
                f"use it.\n\nRemoving it would leave dangling legend entries, "
                f"and every metatile above it would shift index -- silently "
                f"repainting every map.")
            return
        if not self.messagebox.askyesno("Remove metatile",
                                        f"Remove metatile {name!r}?"):
            return
        before = copy.deepcopy(self.tileset["metatiles"])

        def do():
            self.tileset["metatiles"][:] = [
                x for x in before if x.get("name") != name]
            self.app.ts_dirty = True

        def undo():
            self.tileset["metatiles"][:] = copy.deepcopy(before)

        self._commit(ArtEdit(f"remove metatile {name}", do, undo,
                             kind="tileset"))
        self.mt_box.config(values=[x.get("name")
                                   for x in self.tileset["metatiles"]])
        self.select_metatile(self.tileset["metatiles"][0].get("name")
                             if self.tileset["metatiles"] else None)

    # ------------------------------------------------- the local copy ----
    def on_local_copy(self, scope=None, suffix="_var", confirm=True):
        """Duplicate the selected tile for a subset of maps. ONE undo step.

        The alternative -- a global edit -- is what painting the shared tile
        already does, so this is the other half of the choice item 2 requires.
        """
        maps = [self.app.by_name[n] for n in sorted(self.app.by_name)]
        authored = [{k: v for k, v in m.items() if not k.startswith("_")}
                    for m in maps]
        if scope is None:
            scope_str = self._ask(
                "Local copy",
                f"Which maps get the variant of {self.tile_name!r}?\n"
                f"Comma-separated: {', '.join(sorted(self.app.by_name))}")
            if not scope_str:
                return None
            scope = [s.strip() for s in scope_str.split(",") if s.strip()]
        try:
            plan = shared.plan_variant(self.tileset, authored, self.tile_name,
                                       scope, suffix)
        except shared.SharingError as exc:
            self.messagebox.showerror("Cannot make a local copy", str(exc))
            return None
        problems = shared.check_plan_capacity(plan, self._capacity())
        if problems:
            self.messagebox.showerror(
                "The variant does not fit",
                "\n".join(str(f) for f in problems))
            return None
        if confirm and not self.messagebox.askyesno(
                "Local copy", shared.format_plan(plan) + "\n\nApply?"):
            return None
        self._apply_plan(plan)
        return plan

    def _apply_plan(self, plan):
        """A compound edit: a tile, metatiles and legend repoints, as ONE step."""
        rows = list(self.sheet.tile(plan["tile"]))
        listed = list(self.tileset["tiles"])
        before_mts = copy.deepcopy(self.tileset["metatiles"])
        docs = {}
        for r in plan["repoints"]:
            docs.setdefault(r["map"], None)

        before_legends = {}
        for mapname in docs:
            m = self.app.by_name[mapname]
            before_legends[mapname] = dict(m.get("legend") or {})

        def do():
            self.sheet.add_tile(plan["new_tile"], rows)
            self.tileset["tiles"] = listed + [plan["new_tile"]]
            for mt in plan["new_metatiles"]:
                self.tileset["metatiles"].append(copy.deepcopy(mt))
            for r in plan["repoints"]:
                self._repoint(r["map"], r["char"], r["to"])
            self.app.ts_dirty = True
            self.app.art_dirty = True

        def undo():
            self.sheet.remove_tile(plan["new_tile"])
            self.tileset["tiles"] = list(listed)
            self.tileset["metatiles"][:] = copy.deepcopy(before_mts)
            for mapname, legend in before_legends.items():
                self._set_legend(mapname, legend)

        self._commit(ArtEdit(
            f"local copy {plan['tile']} -> {plan['new_tile']} for "
            f"{', '.join(plan['scope'])}", do, undo, kind="compound"))
        self.tile_box.config(values=self.sheet.names)
        self.mt_box.config(values=[mt.get("name")
                                   for mt in self.tileset["metatiles"]])

    def _repoint(self, mapname, char, metatile):
        m = self.app.by_name[mapname]
        legend = dict(m.get("legend") or {})
        legend[char] = metatile
        self._set_legend(mapname, legend)

    def _set_legend(self, mapname, legend):
        self.app.by_name[mapname]["legend"] = dict(legend)
        if self.app.doc is not None and self.app.doc.name == mapname:
            self.app.doc.map["legend"] = dict(legend)
        # A legend repoint belongs to the MAP, and the map editor owns writing
        # maps. Marking it dirty there is what gets it into the same save.
        self.app.legend_dirty.add(mapname)

    # ---------------------------------------------------------- report --
    def _refresh_report(self):
        authored = [{k: v for k, v in m.items() if not k.startswith("_")}
                    for m in self.app.by_name.values()]
        lines = []
        cap = self._capacity()
        lines.append("CAPACITY (separate from the RESMAP map budget)")
        lines.append(shared.format_capacity(cap))
        lines.append("")

        tu = shared.tile_usage(self.tileset, authored)
        if self.tile_name in tu:
            lines.append("SHARING")
            lines.append(shared.format_usage(self.tile_name,
                                             tu[self.tile_name], "tile"))
        mu = shared.metatile_usage(self.tileset, authored)
        if self.metatile_name in mu:
            lines.append("")
            lines.append(shared.format_usage(self.metatile_name,
                                             mu[self.metatile_name],
                                             "metatile"))
        lines.append("")
        findings = validate.check_tileset(self.tileset, self.sheet.rows,
                                          self.app.limits)
        errors = [f for f in findings if f.severity == "error"]
        lines.append(f"TILESET: {len(errors)} error(s), "
                     f"{len(findings) - len(errors)} warning(s)")
        lines += [f"  {f}" for f in findings]
        lines.append("")
        lines.append("history, newest last:")
        lines += [f"  {h}" for h in self.history_entries()[-10:]]
        self.report.delete("1.0", "end")
        self.report.insert("1.0", "\n".join(lines))
        self.status.config(
            text=f"tile {self.tile_name!r}  metatile "
                 f"{self.metatile_name!r}  "
                 f"{'UNSAVED artwork' if self.app.art_dirty or self.app.ts_dirty else 'saved'}")
