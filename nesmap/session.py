"""The editing session: everything an editor does, with no user interface.

ONE AUTHORITATIVE ORCHESTRATION. MAP-3 Rev 2 moves the interface to a browser
while keeping the Tkinter editor as a retained prototype, and the way to have
two front ends without two sets of rules is for both to be thin over this.
Studio's HTTP API is a transport for these methods and nothing more; the engine
rules themselves stay where they already were -- `validate`, `routes`,
`shared`, `capacity`, `export`, `compiler` -- and this module only sequences
them.

IT IMPORTS NO GUI TOOLKIT, which is a requirement rather than a preference:
Studio has to start on a host with no Tk and no display.

The state machine the assignment asks for is explicit here, because "saved" and
"validated but not written" and "written but refused" are different things an
author must be able to tell apart:

    clean -> dirty -> validating -> {saved | failed | draft}

`revision` is the content hash of the open map. A write that names a revision
the session has moved past is REFUSED rather than merged, which is how a second
browser tab is stopped from silently overwriting the first.
"""

from __future__ import annotations

import copy
import hashlib
import pathlib
import re
import time

from . import (art, buildings, capacity, compiler, diagnostics, document,
               plans as plans_mod,
               engineio, export, gestures, periods, project as project_mod,
               proposal, routes, shared, terrain, validate)

#: The session states, in the order they are reached.
STATES = ("clean", "dirty", "validating", "saved", "failed", "draft")

#: THE TWO MODES, and the whole point of MAP-4-R2.
#:
#:   design    The default for creative work. Everything is permitted across
#:             occupied cells: a cottage may go over a character, a road may
#:             run through an unfinished junction, and the project SAVES with
#:             its unresolved conflicts intact. Problems are collected quietly
#:             rather than blocking the gesture.
#:   playable  The readiness review. Nothing is edited by switching, and
#:             nothing is exported: it is a different way of LOOKING at the
#:             same project.
MODES = ("design", "playable")


class SessionError(Exception):
    """Something the caller asked for cannot be done, with a reason."""


class StaleWrite(SessionError):
    """A write named a revision this session has moved past."""


class Session:
    """One resource tree, one open map, one shared undo timeline."""

    def __init__(self, resource_root, engine, draft_root=None):
        self.root = pathlib.Path(resource_root).resolve()
        self.engine = engine
        # THE CONFIGURATION'S LIMITS AND THE COMPILER'S RECORD CONSTANTS, in
        # one dictionary. A transition's six bytes, its sixteen-per-map cap and
        # the NPC record's seven are declared in the engine's own compiler, not
        # in its configuration file -- so they are read from there rather than
        # copied into this toolkit, which is how `validate.MAX_TRANSITIONS_PER_MAP`
        # and three NPC caps came to be duplicated literals.
        self.limits = engine.all_limits()
        self.bank_bytes = engine.bank_bytes()
        self.draft_root = pathlib.Path(
            draft_root or self.root.parent / f"{self.root.name}-drafts")
        self.history = document.History()
        self.state = "clean"
        self.last_message = ""
        self.last_refusal = None
        self.clip = None
        self.selection = None
        self.brush = None
        self.pending_proposal = None
        #: MAP-6: the imported semantic proposal and the designer's choices
        #: about it. In memory only -- importing and previewing write nothing.
        self.pending_semantic = None
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty = set()
        self._result = None
        self._result_for = None
        self._opened_at = time.time()
        #: The terrain rule set, if one has been loaded. Studio loads the
        #: project's own `rules/` default at startup when there is one; a
        #: session with no rules simply has no terrain brushes.
        self.rules = None
        self.rules_path = None
        self.presets = None
        self.presets_path = None
        #: Design is the default, because creative work is the default.
        self.mode = "design"
        #: The Characters layer. `hidden` is presentation only -- a hidden
        #: character is still in the project and still in export validation.
        #: `locked` is enforced here, not in the page: it stops NPC edits while
        #: leaving the scenery beneath them editable.
        self.characters_hidden = False
        self.characters_locked = False
        #: Conflicts the designer chose to deal with later.
        self.deferred = []
        self._load_tree()
        self.open_map(self.maps[0]["name"])

    # ------------------------------------------------------------ load --
    def _load_tree(self):
        """Read the project. THE EDITABLE SAVE WINS OVER THE EXPORT.

        `project.load_root` returns `.nesmap-studio/project/` when a project
        save exists and the resource tree otherwise, so reopening a project
        brings back the unfinished work rather than the last thing that
        happened to validate.
        """
        #: The documents this session has opened, by map name. Reading the tree
        #: discards them, which is right in the two places it happens: at
        #: startup there are none, and after a successful save the files on disk
        #: ARE the edits.
        self.docs = {}
        self.doc = None
        read_from = project_mod.load_root(self.root)
        self.read_from = read_from
        self.from_project_save = read_from != pathlib.Path(self.root)
        self.tileset_path = engineio.resource_root_tileset(read_from)
        self.tileset = engineio.load_tileset(self.tileset_path)
        self.tileset_rel = str(pathlib.Path(self.tileset_path)
                               .relative_to(read_from))
        self.sheet_rel = self.tileset["tile_sheet"]
        self.sheet = art.TileSheet.load(read_from / self.sheet_rel)
        self.maps = engineio.resource_root_maps(read_from)
        self.by_name = {m["name"]: m for m in self.maps}
        #: What was on disk when the tree was last read. An EXTERNAL change --
        #: another process, another checkout, a text editor -- is detected
        #: against this rather than assumed away.
        #: Editor-only state that lives beside the project but is not part of
        #: it: the stamp library. Excluded from the drift comparison below,
        #: because saving a stamp is not an external change to the project.
        self.library = buildings.Library(self.root)
        self.disk_hashes = export.tree_hashes(self.root)

    @property
    def tiles(self) -> dict:
        return self.sheet.rows

    # --------------------------------------------------------- the map --
    def open_map(self, name):
        """Open a map, KEEPING the edits already made to the others.

        A place has three periods and the whole point of the Watermill workflow
        is to edit one and look at the next. Reloading the document from disk on
        every switch silently threw the unsaved work away -- the rows went back
        to what was on disk, while the undo timeline still held edits whose
        closures pointed at the discarded object. Edited documents are held
        here instead, and every dirty one is validated and written.
        """
        if name not in self.by_name:
            raise SessionError(f"no map named {name!r}; this project has "
                               f"{', '.join(sorted(self.by_name))}")
        self.doc = self.document_for(name)
        self.selection = None
        self.pending_proposal = None
        # A PROPOSAL IS ABOUT ONE MAP. Switching maps drops it rather than
        # carrying a plan computed for somewhere else.
        self.pending_semantic = None
        if self.brush not in (self.doc.map.get("legend") or {}):
            legend = sorted(self.doc.map.get("legend") or {})
            self.brush = legend[0] if legend else None
        self._result = None
        self._touch()
        return self.doc.name

    def document_for(self, name) -> "document.MapDocument":
        """The live document for `name`, loaded once and then kept."""
        doc = self.docs.get(name)
        if doc is None:
            doc = document.MapDocument(
                engineio.load_map(self.by_name[name]["_source_path"]),
                self.tileset, history=self.history)
            self.docs[name] = doc
        return doc

    def edited_documents(self) -> list:
        """Every open document with unsaved cell edits, the open one included."""
        return [d for d in self.docs.values() if d.dirty]

    @property
    def revision(self) -> str:
        return self.doc.revision

    @property
    def dirty(self) -> bool:
        return (bool(self.edited_documents()) or self.ts_dirty
                or self.art_dirty or bool(self.legend_dirty))

    def _touch(self):
        self.state = "dirty" if self.dirty else "clean"

    def require_revision(self, revision):
        """Refuse a write from a stale tab or an outdated proposal.

        REFUSED, NOT MERGED. Two browser tabs on one project is the ordinary
        case -- an author opens a second one to look at another period -- and a
        last-write-wins API silently throws one of them away. The caller is told
        which revision it had and which the session is at, so it can reload and
        reapply rather than guess.
        """
        if revision is None:
            return
        if revision != self.revision:
            raise StaleWrite(
                f"this edit was made against revision {revision} of "
                f"{self.doc.name!r}; the project is now at {self.revision}. "
                f"Another tab, or a proposal computed earlier, has changed it. "
                f"Reload to see the current state -- your edit is not lost "
                f"until you discard it.")

    # ------------------------------------------------------- the brushes -
    def set_brush(self, ch):
        if ch not in (self.doc.map.get("legend") or {}):
            raise SessionError(
                f"{ch!r} is not in {self.doc.name!r}'s legend. A row character "
                f"the legend does not define is a build failure, not a blank "
                f"cell")
        self.brush = ch
        return ch

    def available_terrain(self) -> list:
        """Every metatile in the tileset that this map does NOT yet carry.

        A BLANK WATER MAP HAS ONE LEGEND ENTRY, and until this existed there
        was no way to paint anything else on it: the palette lists the map's
        legend, the legend had only water, and an island of grass could not be
        drawn at all. Terrain rules already allocate a legend character on
        first use; this is the same thing for the manual brush, offered as a
        choice rather than happening invisibly.
        """
        have = set((self.doc.map.get("legend") or {}).values())
        out = []
        for mt in self.tileset.get("metatiles") or []:
            if mt["name"] in have:
                continue
            out.append({"metatile": mt["name"],
                        "collision": mt.get("collision"),
                        "palette": mt.get("palette", 0),
                        "walkable": (validate.collision_of(mt)
                                     in validate.WALKABLE)})
        return out

    def add_legend_entry(self, metatile, revision=None) -> dict:
        """Give this map a legend character for `metatile`, reversibly.

        ONE UNDOABLE STEP, and it paints nothing: the map gains the ability to
        use a terrain, and the designer then paints with it. A map with no
        spare legend character is refused by name rather than silently
        overwriting one.
        """
        self.require_revision(revision)
        names = {mt["name"] for mt in self.tileset.get("metatiles") or []}
        if metatile not in names:
            raise SessionError(
                f"{metatile!r} is not a metatile in "
                f"{self.tileset.get('name')!r}")
        legend = dict(self.doc.map.get("legend") or {})
        for ch, name in legend.items():
            if name == metatile:
                self.brush = ch
                self.last_message = (f"{metatile} is already on this map, "
                                     f"as {ch!r}")
                return {"ok": True, "changed": False, "char": ch,
                        "metatile": metatile, "message": self.last_message}
        used = set(legend)
        char = next((c for c in terrain.Grid.POOL if c not in used), None)
        if char is None:
            raise SessionError(
                f"this map has no spare legend character left: all "
                f"{len(terrain.Grid.POOL)} are in use. Remove a terrain this "
                f"map does not use before adding another.")
        legend[char] = metatile
        self.doc.set_field("legend", legend, source="hand",
                           label=f"add {metatile} to the legend as {char!r}")
        self.legend_dirty.add(self.doc.name)
        self.brush = char
        self._result = None
        self._touch()
        self.last_message = (
            f"{metatile} added to this map as {char!r} and selected. "
            f"Nothing was painted -- drag to use it.")
        return {"ok": True, "changed": True, "char": char,
                "metatile": metatile, "message": self.last_message}

    def legend_entries(self) -> list:
        """The illustrated palette: every metatile this map can paint."""
        by_name = {mt["name"]: mt for mt in self.tileset["metatiles"]}
        out = []
        for ch, name in sorted((self.doc.map.get("legend") or {}).items(),
                               key=lambda kv: kv[1]):
            mt = by_name.get(name)
            if mt is None:
                continue
            out.append({"char": ch, "metatile": name,
                        "collision": mt.get("collision"),
                        "terrain": mt.get("terrain"),
                        "palette": mt.get("palette"),
                        "tiles": list(mt.get("tiles") or [])})
        return out

    # --------------------------------------------------------- gestures --
    def _paint(self, cells, label, revision=None):
        self.require_revision(revision)
        if self.brush is None:
            raise SessionError("no brush selected")
        changed = self.doc.paint_many([(x, y, self.brush) for x, y in cells])
        self._result = None
        self._touch()
        self.last_message = f"{label}: {changed} cell(s) changed"
        # The cells the gesture COVERED, which is not the same as the number
        # that changed: a front end warning about blocked terrain needs to know
        # which squares, and a flood's extent is not knowable until it has run.
        return {"changed": changed, "label": label,
                "cells": [[int(x), int(y)] for x, y in cells]}

    def stroke(self, points, revision=None):
        """A pencil stroke: the cells between consecutive points, joined.

        Joined with Bresenham because a pointer event arrives every few pixels,
        not every cell, so two consecutive events can be ten cells apart and an
        unjoined stroke is dotted.
        """
        cells, seen = [], set()
        pts = [tuple(p) for p in points]
        for (ax, ay), (bx, by) in zip(pts, pts[1:] or pts):
            for c in gestures.line(ax, ay, bx, by):
                if c not in seen and gestures.in_bounds(
                        self.doc.width, self.doc.height, *c):
                    seen.add(c)
                    cells.append(c)
        if len(pts) == 1 and gestures.in_bounds(self.doc.width,
                                                self.doc.height, *pts[0]):
            cells = [pts[0]]
        return self._paint(cells, "pencil", revision)

    def rectangle(self, a, b, filled=True, revision=None):
        cells = gestures.rectangle(a[0], a[1], b[0], b[1], self.doc.width,
                                  self.doc.height, filled=filled)
        return self._paint(cells, "rectangle", revision)

    def fill(self, at, revision=None):
        """Four-connected fill FROM THE CLICKED CELL."""
        x, y = at
        if not gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            raise SessionError(f"({x},{y}) is outside the "
                               f"{self.doc.width}x{self.doc.height} map")
        if self.doc.char_at(x, y) == self.brush:
            return {"changed": 0,
                    "label": f"fill: ({x},{y}) already holds "
                             f"{self.brush!r}"}
        cells = gestures.flood(self.doc.map["rows"], x, y)
        return self._paint(cells, f"fill from ({x},{y})", revision)

    def select(self, a, b):
        self.selection = (a[0], a[1], b[0], b[1])
        x0, y0, x1, y1 = self.selection
        return {"selection": list(self.selection),
                "width": abs(x1 - x0) + 1, "height": abs(y1 - y0) + 1}

    def copy(self):
        if not self.selection:
            raise SessionError("nothing selected")
        x0, y0, x1, y1 = self.selection
        self.clip = gestures.copy_region(
            self.doc.map["rows"], x0, y0, x1, y1, self.doc.width,
            self.doc.height, source=self.doc.name)
        return {"width": self.clip.width, "height": self.clip.height,
                "source": self.clip.source}

    def paste_preview(self, at):
        if not self.clip:
            raise SessionError("the clipboard is empty")
        return gestures.paste_cells(self.clip, at[0], at[1], self.doc.width,
                                    self.doc.height)

    def paste(self, at, revision=None):
        self.require_revision(revision)
        if not self.clip:
            raise SessionError("the clipboard is empty")
        plan = self.paste_preview(at)
        legend = self.doc.map.get("legend") or {}
        unknown = sorted({v for _x, _y, v in plan["cells"] if v not in legend})
        if unknown:
            raise SessionError(
                f"the copied block uses legend character(s) "
                f"{', '.join(repr(u) for u in unknown)}, which "
                f"{self.doc.name!r} does not define. Add them to the legend "
                f"first, or paste into a map that has them")
        changed = self.doc.paint_many(plan["cells"])
        self._result = None
        self._touch()
        note = (f"; {plan['clipped']} cell(s) fell outside and were CLIPPED"
                if plan["clipped"] else "")
        self.last_message = f"pasted {changed} cell(s){note}"
        return {"changed": changed, "clipped": plan["clipped"],
                "overhang": list(plan["overhang"]),
                "cells": [[int(x), int(y)] for x, y, _v in plan["cells"]]}

    def cancel(self):
        had = bool(self.selection) or bool(self.pending_semantic)
        self.selection = None
        self.pending_proposal = None
        self.pending_semantic = None
        return {"cancelled": had}

    def eyedropper(self, at):
        x, y = at
        if not gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            raise SessionError(f"({x},{y}) is outside the map")
        return {"brush": self.set_brush(self.doc.char_at(x, y))}

    # --------------------------------------------------------- undo/redo -
    def undo(self):
        edit = self.history.undo()
        self._follow_scope(edit)
        self._result = None
        self._touch()
        self.last_message = f"undo: {edit}" if edit else "nothing to undo"
        return {"edit": str(edit) if edit else None}

    def redo(self):
        edit = self.history.redo()
        self._follow_scope(edit)
        self._result = None
        self._touch()
        self.last_message = f"redo: {edit}" if edit else "nothing to redo"
        return {"edit": str(edit) if edit else None}

    def _follow_scope(self, edit):
        """Bring into view the document an undo or redo just changed.

        An edit's closures mutate THE DOCUMENT OBJECT THEY WERE MADE FROM, so
        undoing a map edit while another map is open changes a document nobody
        is looking at. Following the scope to the KEPT document is what makes
        the undo visible; loading a fresh copy from disk, as this once did,
        showed the file's rows instead of the undone ones.
        """
        scope = getattr(edit, "scope", None)
        if scope and scope != self.doc.name and scope in self.by_name:
            self.doc = self.document_for(scope)

    # -------------------------------------------------------- landmarks --
    def move_landmark(self, lid, to, revision=None):
        self.require_revision(revision)
        marks = periods.landmarks(self.doc.map)
        if lid not in marks:
            raise SessionError(
                f"{self.doc.name!r} declares no landmark {lid!r}; it has "
                f"{', '.join(sorted(marks)) or 'none'}")
        if not gestures.in_bounds(self.doc.width, self.doc.height, *to):
            raise SessionError(f"({to[0]},{to[1]}) is outside the map")
        mt = self.doc.metatile_at(*to)
        was = marks[lid]
        self.doc.set_landmark(lid, to)
        self._result = None
        self._touch()
        self.last_message = (f"moved {lid!r} from ({was[0]},{was[1]}) to "
                             f"({to[0]},{to[1]}) on "
                             f"{mt['name'] if mt else '?'}")
        return {"landmark": lid, "was": list(was), "now": list(to),
                "terrain": mt["name"] if mt else None,
                "collision": mt["collision"] if mt else None}

    # --------------------------------------------------- initial view ----
    def move_viewport(self, to, revision=None):
        """Move `init_view`, the top-left of the screen the player sees first.

        Two hardware facts are enforced here rather than left to a refusal:
        the origin must be even, because the attribute grid is anchored to the
        nametable and an odd origin shifts every colour cell by half a tile;
        and the whole 16x15 screen must lie inside the map, because the engine
        does not clamp the camera on the first frame.
        """
        self.require_revision(revision)
        x, y = int(to[0]), int(to[1])
        vw = self.limits["viewport_metatiles_x"]
        vh = self.limits["viewport_metatiles_y"]
        if x % 2 or y % 2:
            raise SessionError(
                f"({x},{y}) is not on an even boundary; the attribute grid is "
                f"anchored to the nametable, so an odd origin shifts every "
                f"colour cell by half a tile")
        if x < 0 or y < 0 or x + vw > self.doc.width \
                or y + vh > self.doc.height:
            raise SessionError(
                f"a {vw}x{vh} screen at ({x},{y}) falls outside the "
                f"{self.doc.width}x{self.doc.height} map")
        was = list(self.doc.map.get("init_view") or [0, 0])
        if was == [x, y]:
            return {"init_view": was, "changed": False}
        self.doc.set_field("init_view", [x, y])
        self._result = None
        self._touch()
        self.last_message = (f"initial view moved from ({was[0]},{was[1]}) to "
                             f"({x},{y})")
        return {"init_view": [x, y], "was": was, "changed": True}

    # -------------------------------------------------------- proposals --
    def load_proposal(self, path):
        prop = proposal.load(path)
        if prop["map"] != self.doc.name:
            if prop["map"] in self.by_name:
                self.open_map(prop["map"])
            else:
                raise SessionError(
                    f"that proposal is for {prop['map']!r}, which this project "
                    f"does not contain")
        self.pending_proposal = prop
        return self.proposal_preview()

    def proposal_preview(self):
        if not self.pending_proposal:
            return None
        pv = proposal.preview(self.pending_proposal, self.doc)
        return {"summary": pv["summary"], "rationale": pv["rationale"],
                "changed": pv["changed"], "unchanged": pv["unchanged"],
                "rejected": pv["rejected"], "applicable": pv["applicable"],
                "staleness": pv["staleness"],
                "cells": [{"cell": r["cell"], "before": r["before"],
                           "after": r["after"], "status": r["status"]}
                          for r in pv["rows"]]}

    def apply_proposal(self, force=False, revision=None):
        self.require_revision(revision)
        if not self.pending_proposal:
            raise SessionError("no proposal loaded")
        try:
            report = proposal.apply(self.pending_proposal, self.doc,
                                    force=force)
        except proposal.ProposalError as exc:
            raise SessionError(str(exc)) from None
        self.pending_proposal = None
        self._result = None
        self._touch()
        return report

    # ---------------------------------------------------------- artwork --
    def tile_names(self) -> list:
        return self.sheet.names

    def tile(self, name) -> list:
        if not self.sheet.has(name):
            raise SessionError(f"no tile named {name!r}")
        return self.sheet.tile(name)

    def set_tile(self, name, rows):
        before = list(self.tile(name))
        after = list(rows)
        if before == after:
            return {"changed": 0}
        sheet = self.sheet

        def do(): sheet.set_tile(name, after)

        def undo(): sheet.set_tile(name, before)

        self.history.push(document.Edit("tile", f"paint {name}", do, undo))
        self.art_dirty = True
        self._result = None
        self._touch()
        return {"changed": sum(1 for a, b in zip(before, after) if a != b)}

    def fill_tile(self, name, at, colour):
        """Seeded flood in an 8x8 tile. D10: MAP-2 flooded from (0,0)."""
        rows = list(self.tile(name))
        sx, sy = at
        if not gestures.in_bounds(art.TILE_PX, art.TILE_PX, sx, sy):
            raise SessionError(f"({sx},{sy}) is outside the 8x8 tile")
        if art.INK[rows[sy][sx]] == colour:
            return {"changed": 0, "note": f"({sx},{sy}) already holds "
                                          f"index {colour}"}
        cells = gestures.flood(rows, sx, sy)
        ch = " .123"[colour + 1] if colour else "."
        after = gestures.apply_rows(rows, [(x, y, ch) for x, y in cells])
        before = list(rows)
        sheet = self.sheet

        def do(): sheet.set_tile(name, after)

        def undo(): sheet.set_tile(name, before)

        self.history.push(document.Edit(
            "tile", f"fill {name} from ({sx},{sy}) with index {colour} "
                    f"({len(cells)} px)", do, undo))
        self.art_dirty = True
        self._result = None
        self._touch()
        return {"changed": len(cells)}

    def add_tile(self, name, rows=None, after=None):
        if self.sheet.has(name):
            raise SessionError(f"tile {name!r} already exists")
        cap = self.capacity()
        if cap["tiles"]["free"] < 1:
            raise SessionError(f"no tile capacity: {cap['tiles']['used']} of "
                               f"{cap['tiles']['cap']} used. "
                               f"{cap['tiles']['why']}")
        rows = list(rows or ["." * art.TILE_PX] * art.TILE_PX)
        sheet, ts = self.sheet, self.tileset
        listed = list(ts["tiles"])

        def do():
            sheet.add_tile(name, rows, after)
            ts["tiles"] = listed + [name]

        def undo():
            sheet.remove_tile(name)
            ts["tiles"] = list(listed)

        self.history.push(document.Edit("tile", f"add tile {name}", do, undo))
        self.art_dirty = True
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"tile": name}

    def rename_tile(self, old, new):
        if not self.sheet.has(old):
            raise SessionError(f"no tile named {old!r}")
        if self.sheet.has(new):
            raise SessionError(f"tile {new!r} already exists")
        sheet, ts = self.sheet, self.tileset
        listed = list(ts["tiles"])
        metas = copy.deepcopy(ts["metatiles"])

        def do():
            # A RENAME REWRITES EVERY REFERENCE. Leaving them behind is the
            # dangling reference, so the rename carries them.
            sheet.rename_tile(old, new)
            ts["tiles"] = [new if n == old else n for n in listed]
            for mt in ts["metatiles"]:
                mt["tiles"] = [new if t == old else t
                               for t in mt.get("tiles") or []]

        def undo():
            sheet.rename_tile(new, old)
            ts["tiles"] = list(listed)
            ts["metatiles"][:] = copy.deepcopy(metas)

        self.history.push(document.Edit(
            "tile", f"rename tile {old} -> {new}", do, undo))
        self.art_dirty = True
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"was": old, "now": new}

    def remove_tile(self, name):
        users = self.tile_usage().get(name, {}).get("metatiles") or []
        if users:
            raise SessionError(
                f"tile {name!r} is used by {len(users)} metatile(s): "
                f"{', '.join(users)}. Removing it would leave dangling "
                f"references -- repoint those quadrants first")
        rows = list(self.tile(name))
        sheet, ts = self.sheet, self.tileset
        listed = list(ts["tiles"])

        def do():
            sheet.remove_tile(name)
            ts["tiles"] = [n for n in listed if n != name]

        def undo():
            sheet.add_tile(name, rows)
            ts["tiles"] = list(listed)

        self.history.push(document.Edit("tile", f"remove tile {name}", do,
                                        undo))
        self.art_dirty = True
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"removed": name}

    # ------------------------------------------------------- metatiles ---
    def metatile(self, name):
        for mt in self.tileset["metatiles"]:
            if mt.get("name") == name:
                return mt
        raise SessionError(f"no metatile named {name!r}")

    def set_metatile_field(self, name, key, value):
        if key not in ("tiles", "palette", "collision", "terrain"):
            raise SessionError(f"{key!r} is not an editable metatile field")
        mt = self.metatile(name)
        before = copy.deepcopy(mt.get(key))
        after = copy.deepcopy(value)
        if before == after:
            return {"changed": False}
        ts = self.tileset
        note = ""
        if key == "collision":
            use = self.metatile_usage().get(name, {})
            note = (f"; revalidating {len(use.get('maps') or [])} map(s) that "
                    f"use it")
        elif key == "palette":
            note = ("; the INDEXED PIXELS are unchanged -- a palette selects "
                    "colours, it does not rewrite art")

        def do():
            for m in ts["metatiles"]:
                if m.get("name") == name:
                    m[key] = copy.deepcopy(after)

        def undo():
            for m in ts["metatiles"]:
                if m.get("name") == name:
                    m[key] = copy.deepcopy(before)

        self.history.push(document.Edit(
            "metatile", f"{name} {key} = {value}{note}", do, undo))
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"changed": True, "note": note}

    def add_metatile(self, name, record=None):
        if any(m.get("name") == name for m in self.tileset["metatiles"]):
            raise SessionError(f"metatile {name!r} already exists")
        cap = self.capacity()
        if cap["metatiles"]["free"] < 1:
            raise SessionError(f"no metatile capacity: "
                               f"{cap['metatiles']['why']}")
        record = record or {
            "name": name, "tiles": [self.sheet.names[0]] * 4, "palette": 0,
            "terrain": "grass", "collision": "open"}
        record["name"] = name
        ts = self.tileset
        before = copy.deepcopy(ts["metatiles"])

        def do():
            # APPENDED, NEVER INSERTED. Metatile order IS the index stored in
            # every map cell, so inserting one repaints every map above it.
            ts["metatiles"].append(copy.deepcopy(record))

        def undo():
            ts["metatiles"][:] = copy.deepcopy(before)

        self.history.push(document.Edit("metatile", f"add metatile {name}",
                                        do, undo))
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"metatile": name}

    def remove_metatile(self, name):
        use = self.metatile_usage().get(name, {})
        if use.get("maps"):
            raise SessionError(
                f"metatile {name!r} is in the legend of "
                f"{', '.join(use['maps'])} and {use['total_cells']} cell(s) "
                f"use it. Removing it would leave dangling legend entries, and "
                f"every metatile above it would shift index -- silently "
                f"repainting every map")
        ts = self.tileset
        before = copy.deepcopy(ts["metatiles"])

        def do():
            ts["metatiles"][:] = [m for m in before if m.get("name") != name]

        def undo():
            ts["metatiles"][:] = copy.deepcopy(before)

        self.history.push(document.Edit("metatile", f"remove metatile {name}",
                                        do, undo))
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"removed": name}

    def set_palette_colour(self, index, entry, value):
        """Edit a background palette. Entry 0 is the SHARED BACKDROP.

        Real hardware has one backdrop colour for the whole background, so
        changing entry 0 changes it in all four palettes -- and doing it in one
        and not the others is refused by the compiler. The session applies it
        to all four as ONE edit, which is the only coherent thing to do.
        """
        if not 0 <= index < len(self.tileset["palettes"]):
            raise SessionError(f"no palette {index}")
        if not 0 <= entry < 4:
            raise SessionError(f"a palette has four entries, not {entry}")
        try:
            number = int(str(value), 16)
        except ValueError:
            raise SessionError(f"{value!r} is not a hex NES colour") from None
        if not 0 <= number <= 0x3F:
            raise SessionError(
                f"${number:02X} is outside the NES background range "
                f"$00-$3F")
        text = f"{number:02X}"
        ts = self.tileset
        before = [list(p["colours"]) for p in ts["palettes"]]
        targets = range(len(ts["palettes"])) if entry == 0 else (index,)
        label = (f"palette {index} entry {entry} = ${text}"
                 + ("  (the UNIVERSAL BACKDROP: all four palettes)"
                    if entry == 0 else ""))

        def do():
            for i in targets:
                ts["palettes"][i]["colours"][entry] = text

        def undo():
            for i, cols in enumerate(before):
                ts["palettes"][i]["colours"] = list(cols)

        self.history.push(document.Edit("palette", label, do, undo))
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"palette": index, "entry": entry, "value": text,
                "applied_to": list(targets)}

    # ----------------------------------------------- sharing and variants -
    def merged_maps(self) -> list:
        """The authored set with EVERY open document substituted in.

        One list, used by validation, the ledger, the route table and every
        sharing report, so none of them can disagree about what is being
        edited. Ordered by map id, which is the order the compiler reads.
        """
        merged = []
        for name, m in self.by_name.items():
            doc = self.docs.get(name)
            merged.append(engineio.strip_private(doc.map if doc else m))
        merged.sort(key=lambda m: m.get("id", 0))
        return merged

    def _authored_maps(self) -> list:
        return self.merged_maps()

    def tile_usage(self) -> dict:
        return shared.tile_usage(self.tileset, self._authored_maps())

    def metatile_usage(self) -> dict:
        return shared.metatile_usage(self.tileset, self._authored_maps())

    def plan_variant(self, tile_name, scope, suffix="_var"):
        plan = shared.plan_variant(self.tileset, self._authored_maps(),
                                   tile_name, scope, suffix)
        problems = shared.check_plan_capacity(plan, self.capacity())
        return {"plan": {"tile": plan["tile"], "new_tile": plan["new_tile"],
                         "scope": plan["scope"],
                         "new_metatiles": [m["name"]
                                           for m in plan["new_metatiles"]],
                         "repoints": plan["repoints"],
                         "untouched_maps": plan["untouched_maps"],
                         "cost": plan["cost"]},
                "problems": [str(f) for f in problems],
                "text": shared.format_plan(plan)}

    def apply_variant(self, tile_name, scope, suffix="_var"):
        """A local copy for a subset of maps, as ONE undoable operation.

        The alternative -- a project-wide edit -- is what painting the shared
        tile already does, so this is the other half of the choice.
        """
        plan = shared.plan_variant(self.tileset, self._authored_maps(),
                                   tile_name, scope, suffix)
        problems = shared.check_plan_capacity(plan, self.capacity())
        if problems:
            raise SessionError("; ".join(str(f) for f in problems))
        rows = list(self.sheet.tile(tile_name))
        sheet, ts = self.sheet, self.tileset
        listed = list(ts["tiles"])
        before_mts = copy.deepcopy(ts["metatiles"])
        before_legends = {r["map"]: dict(self.by_name[r["map"]]["legend"])
                          for r in plan["repoints"]}

        def do():
            sheet.add_tile(plan["new_tile"], rows)
            ts["tiles"] = listed + [plan["new_tile"]]
            for mt in plan["new_metatiles"]:
                ts["metatiles"].append(copy.deepcopy(mt))
            for r in plan["repoints"]:
                self._repoint(r["map"], r["char"], r["to"])

        def undo():
            sheet.remove_tile(plan["new_tile"])
            ts["tiles"] = list(listed)
            ts["metatiles"][:] = copy.deepcopy(before_mts)
            for name, legend in before_legends.items():
                self._set_legend(name, legend)

        self.history.push(document.Edit(
            "compound",
            f"local copy {tile_name} -> {plan['new_tile']} for "
            f"{', '.join(plan['scope'])}", do, undo))
        self.art_dirty = True
        self.ts_dirty = True
        self._result = None
        self._touch()
        return {"new_tile": plan["new_tile"],
                "new_metatiles": [m["name"] for m in plan["new_metatiles"]],
                "repoints": plan["repoints"],
                "untouched_maps": plan["untouched_maps"]}

    def _repoint(self, mapname, char, metatile):
        legend = dict(self.by_name[mapname].get("legend") or {})
        legend[char] = metatile
        self._set_legend(mapname, legend)

    def _set_legend(self, mapname, legend):
        self.by_name[mapname]["legend"] = dict(legend)
        # Any OPEN document for that map holds its own copy of the legend, so
        # it is repointed too -- otherwise the map being looked at would keep
        # painting the tile the local copy was supposed to replace.
        doc = self.docs.get(mapname)
        if doc is not None:
            doc.map["legend"] = dict(legend)
        self.legend_dirty.add(mapname)

    # ------------------------------------------- validation and capacity -
    def validate(self, force=False) -> dict:
        """The whole set, with the open map's edits substituted in.

        CACHED ON THE REVISION, because the browser asks after every stroke and
        a four-map set is cheap but not free. The cache key is the content
        revision plus the artwork dirtiness, so nothing stale is ever served.
        """
        key = (tuple(sorted((n, d.revision) for n, d in self.docs.items())),
               self.ts_dirty, self.art_dirty,
               tuple(sorted(self.legend_dirty)))
        if self._result is not None and self._result_for == key and not force:
            return self._result
        merged = self.merged_maps()
        result = validate.validate_set(merged, self.tileset, self.limits,
                                       self.bank_bytes, tiles=self.tiles)
        self._result = result
        self._result_for = key
        return result

    def findings(self) -> list:
        return [f.as_dict() for f in self.validate()["findings"]]

    # ====================================== buildings and reusable stamps ==

    def load_presets(self, path=None) -> dict:
        target = pathlib.Path(path) if path else self.presets_path
        if target is None:
            raise SessionError("no building presets have been loaded")
        ps = buildings.PresetSet.load(target)
        self.presets = ps
        self.presets_path = pathlib.Path(target)
        self.last_message = f"loaded building presets from {target.name}"
        return self.presets_summary()

    def presets_summary(self) -> dict:
        if self.presets is None:
            return {"loaded": False, "presets": {}, "missing": {}}
        missing = self.presets.missing(self.tileset)
        d = self.presets.as_dict()
        d.update({"loaded": True, "path": str(self.presets_path),
                  "missing": missing,
                  "ready": sorted(k for k in self.presets.presets
                                  if k not in missing)})
        return d

    def _placement_context(self) -> dict:
        """What a placement must check itself against, gathered once."""
        return {
            "protected": sorted(self.rules.protected) if self.rules else (),
            "landmarks": {k: list(v) for k, v in
                          periods.landmarks(self.doc.map).items()},
            "transitions": {tuple(e["cell"]): e["from_map"] for e in
                            routes.entrances(self.doc.name,
                                             self._authored_maps())},
        }

    def building_preview(self, preset, x, y, w=None, h=None,
                         door_side="south", door_offset=None) -> dict:
        """The whole building, previewed. PURE -- nothing is placed."""
        if self.presets is None:
            raise SessionError("no building presets have been loaded")
        p = self.presets.preset(preset)
        w = int(w or p.min_w)
        h = int(h or p.min_h)
        return buildings.plan_place(
            engineio.strip_private(self.doc.map), self.tileset, p,
            int(x), int(y), w, h, door_side, door_offset,
            **self._placement_context())

    def building_place(self, preset, x, y, w=None, h=None, door_side="south",
                       door_offset=None, revision=None) -> dict:
        """Place a building as ONE undoable action, or refuse as a unit."""
        self.require_revision(revision)
        plan = self.building_preview(preset, x, y, w, h, door_side,
                                     door_offset)
        if not plan["ok"]:
            self.last_refusal = {"stage": "building",
                                 "by": "the building placement check",
                                 "errors": list(plan["blocked"])}
            self.last_message = plan["blocked"][0]
            plan["applied"] = False
            return plan
        plan["applied"] = self._write_cells(
            plan["cells"], f"place a {plan['label'].lower()} "
                           f"{plan['size'][0]}x{plan['size'][1]} at ({x},{y})")
        plan["message"] = self.last_message
        return plan

    def _write_cells(self, cells, label) -> bool:
        """Apply `[[x, y, metatile, char], ...]` as one edit, spelling as it
        goes. Shared by buildings and stamps because both are rectangles of
        ordinary metatiles and neither may half-apply."""
        grid = self._grid()
        for cx, cy, name, _ch in cells:
            if not grid.can_spell(name):
                raise SessionError(
                    f"this project's artwork has no map tile {name!r}")
            grid.set(cx, cy, name)
        changed = self.doc.apply_result(rows=grid.as_rows(),
                                        legend=grid.legend, label=label,
                                        source="hand")
        if grid.added_legend:
            self.legend_dirty.add(self.doc.name)
        self._result = None
        self._touch()
        note = (f"; this map gained {len(grid.added_legend)} legend entries"
                if grid.added_legend else "")
        self.last_message = (f"{label}{note}" if changed
                             else f"{label}: nothing changed")
        return changed

    # ------------------------------------------------------------ stamps --
    def stamps(self) -> dict:
        return self.library.as_dict()

    def stamp_from_selection(self, name, transparent=(), replace=False) -> dict:
        """Turn the current selection into a named reusable stamp."""
        if not self.selection:
            raise SessionError("select a rectangle first, then save it as a "
                               "stamp")
        if not name or not str(name).strip():
            raise SessionError("a stamp needs a name")
        x0, y0, x1, y1 = self.selection
        st = buildings.Stamp.from_region(
            engineio.strip_private(self.doc.map), x0, y0, x1, y1,
            str(name).strip(), transparent=transparent,
            tileset=self.tileset.get("name"))
        self.library.add(st, replace=replace)
        self.last_message = (
            f"saved the stamp {st.name!r}: {st.width}x{st.height}, "
            f"{st.as_dict()['opaque']} cell(s) and "
            f"{st.as_dict()['transparent']} transparent")
        return st.as_dict()

    def stamp_preview(self, name, x, y) -> dict:
        return self.library.get(name).plan_place(
            engineio.strip_private(self.doc.map), self.tileset,
            int(x), int(y), **self._placement_context())

    def stamp_place(self, name, x, y, revision=None) -> dict:
        self.require_revision(revision)
        plan = self.stamp_preview(name, x, y)
        if not plan["ok"]:
            self.last_refusal = {"stage": "stamp",
                                 "by": "the stamp placement check",
                                 "errors": list(plan["blocked"])}
            self.last_message = plan["blocked"][0]
            plan["applied"] = False
            return plan
        plan["applied"] = self._write_cells(
            plan["cells"], f"place the stamp {name!r} at ({x},{y})")
        plan["message"] = self.last_message
        return plan

    def stamp_rename(self, old, new) -> dict:
        s = self.library.rename(old, new)
        self.last_message = f"renamed the stamp {old!r} to {new!r}"
        return s.as_dict()

    def stamp_duplicate(self, name, as_name) -> dict:
        s = self.library.duplicate(name, as_name)
        self.last_message = f"duplicated {name!r} as {as_name!r}"
        return s.as_dict()

    def stamp_remove(self, name) -> dict:
        self.library.remove(name)
        self.last_message = (f"removed the stamp {name!r}; copies already "
                             f"placed on a map are untouched")
        return {"removed": name, "message": self.last_message}

    # ================================================ terrain automation ==
    #
    # ALL OF IT RUNS IN THE EDITOR. Every cell still holds one ordinary
    # metatile index and the save path is untouched -- a rule decides WHICH
    # index, and nothing else about the pipeline knows a rule was involved.

    def load_rules(self, path=None) -> dict:
        """Load a rule set. `None` reloads the one already in use."""
        target = pathlib.Path(path) if path else self.rules_path
        if target is None:
            raise SessionError("no rule set has been loaded")
        rs = terrain.RuleSet.load(target)
        self.rules = rs
        self.rules_path = pathlib.Path(target)
        self.last_message = f"loaded terrain rules: {rs.name}"
        return self.rules_summary()

    def rules_summary(self) -> dict:
        if self.rules is None:
            return {"loaded": False, "families": {}, "missing": {},
                    "protected": []}
        missing = self.rules.missing(self.tileset)
        d = self.rules.as_dict()
        d.update({
            "loaded": True,
            "path": str(self.rules_path),
            # WHICH BRUSHES CAN ACTUALLY RUN, checked before one is offered
            # rather than discovered when it fails.
            "missing": missing,
            "ready": sorted(k for k in self.rules.families
                            if k not in missing),
        })
        return d

    # ------------------------------------------------------- provision ---
    def terrain_provision(self, families=None) -> dict:
        """What this rule set needs that the artwork does not have, and its
        cost. A PLAN, not an action."""
        if self.rules is None:
            raise SessionError("no rule set has been loaded")
        plan = terrain.provision_plan(self.rules, self.tileset, families)
        cap = self.capacity()
        plan["cost"] = {
            "metatiles_used": cap["metatiles"]["used"],
            "metatiles_cap": cap["metatiles"]["cap"],
            "metatiles_after": cap["metatiles"]["used"] + plan["new_metatiles"],
            "tiles_used": cap["tiles"]["used"],
            "tiles_cap": cap["tiles"]["cap"],
            "tiles_after": cap["tiles"]["used"] + plan["new_tiles"],
        }
        plan["fits"] = (plan["cost"]["metatiles_after"]
                        <= plan["cost"]["metatiles_cap"]
                        and plan["cost"]["tiles_after"]
                        <= plan["cost"]["tiles_cap"])
        return plan

    def apply_provision(self, families=None, revision=None) -> dict:
        """Add the map tiles a rule set needs, as ONE undoable change.

        NOTHING IS ADDED SILENTLY: the caller has the plan and its cost first,
        and an over-budget plan is refused here rather than discovered at the
        capacity gate after the artwork has grown.
        """
        self.require_revision(revision)
        plan = self.terrain_provision(families)
        if plan["missing_recipe"]:
            raise SessionError(
                f"the rule set names map tile(s) "
                f"{', '.join(plan['missing_recipe'][:6])} but says nothing "
                f"about how to build them; add a `provision.metatiles` entry "
                f"for each, or change the rule to use artwork that exists")
        if plan["missing_tiles"]:
            first = plan["missing_tiles"][0]
            raise SessionError(
                f"building {first['metatile']!r} needs 8x8 tile(s) "
                f"{', '.join(first['tiles'])}, which this artwork does not "
                f"have. Draw them in Artwork... first, or change the rule")
        if not plan["fits"]:
            c = plan["cost"]
            raise SessionError(
                f"adding {plan['new_metatiles']} map tiles would take this "
                f"project to {c['metatiles_after']} of {c['metatiles_cap']}. "
                f"Remove map tiles this project does not use, or use a rule "
                f"set with fewer shapes")
        if not plan["add"]:
            return {"added": 0, "message": "nothing to add"}

        ts = self.tileset
        before = copy.deepcopy(ts["metatiles"])
        records = [{"name": a["name"], "tiles": list(a["tiles"]),
                    "palette": a["palette"], "collision": a["collision"],
                    "terrain": a["terrain"]} for a in plan["add"]]

        def do():
            ts["metatiles"].extend(copy.deepcopy(records))

        def undo():
            ts["metatiles"][:] = copy.deepcopy(before)

        self.history.push(document.Edit(
            "provision",
            f"add {len(records)} map tile(s) for terrain brushes",
            do, undo))
        self.ts_dirty = True
        self._result = None
        self._touch()
        self.last_message = (
            f"added {len(records)} map tile(s) assembled from artwork this "
            f"project already has; no new 8x8 tiles, so no graphics memory "
            f"was used")
        return {"added": len(records),
                "names": [r["name"] for r in records],
                "message": self.last_message}

    # ------------------------------------------------------------ pins ---
    def pins(self) -> list:
        meta = periods.editor_meta(self.doc.map)
        return [list(c) for c in (meta.get("pins") or [])]

    def set_pin(self, cell, pinned=True, revision=None) -> dict:
        """Fix a cell by hand, or release it.

        A PIN IS THE DESIGNER OVERRULING THE RULE. It is honoured by every
        automatic change, it is stored with the map's other editor-only notes
        so it survives a save and a reopen, and it never changes a cell: it
        only stops something else from changing one.
        """
        self.require_revision(revision)
        x, y = int(cell[0]), int(cell[1])
        if not gestures.in_bounds(self.doc.width, self.doc.height, x, y):
            raise SessionError(f"({x},{y}) is outside the map")
        meta = copy.deepcopy(periods.editor_meta(self.doc.map))
        have = [list(c) for c in (meta.get("pins") or [])]
        now = [c for c in have if c != [x, y]]
        if pinned:
            now.append([x, y])
            now.sort()
        if now == have:
            return {"pins": have, "changed": False}
        meta["pins"] = now
        self.doc.apply_result(editor=meta,
                              label=("pin" if pinned else "release") +
                                    f" ({x},{y})", source="hand")
        self._result = None
        self._touch()
        mt = self.doc.metatile_at(x, y)
        self.last_message = (
            f"({x},{y}) is pinned: terrain brushes will leave it alone"
            if pinned else f"({x},{y}) released; brushes may shape it again")
        return {"pins": now, "changed": True, "pinned": pinned,
                "terrain": mt["name"] if mt else None}

    # -------------------------------------------------------- the brush --
    def _grid(self, allow_new=True) -> "terrain.Grid":
        return terrain.Grid(self.doc.map["rows"], self.doc.map.get("legend"),
                            self.doc.name, allow_new=allow_new)

    def _variants(self) -> dict:
        return dict(periods.editor_meta(self.doc.map).get("variants") or {})

    def _terrain_plan(self, family, cells, action="paint", variants=None):
        if self.rules is None:
            raise SessionError("no terrain rule set has been loaded")
        grid = self._grid()
        pins = self.pins()
        use = self._variants() if variants is None else variants
        have = {mt.get("name") for mt in (self.tileset.get("metatiles") or [])}
        if action == "paint":
            plan = terrain.plan_paint(grid, self.rules, family, cells,
                                      pins=pins, variants=use,
                                      map_name=self.doc.name,
                                      have_metatiles=have)
            return plan, grid, use
        if action == "erase":
            plan = terrain.plan_erase(grid, self.rules, family, cells,
                                      pins=pins, variants=use,
                                      map_name=self.doc.name,
                                      have_metatiles=have)
            return plan, grid, use
        if action == "reroll":
            plan, use = terrain.plan_reroll(grid, self.rules, family, cells,
                                            use, pins=pins,
                                            map_name=self.doc.name)
            return plan, grid, use
        raise SessionError(f"unknown terrain action {action!r}")

    def terrain_preview(self, family, cells, action="paint") -> dict:
        """EVERY cell the gesture would change, including the automatic ones.

        PURE. The plan runs against a copy of the rows; nothing is painted,
        no undo step is made, and the cells it reports are exactly the cells
        `terrain_apply` would change, because both run the same function.
        """
        plan, _grid, _v = self._terrain_plan(family, cells, action)
        out = plan.as_dict()
        out["action"] = action
        out["warnings"] = self._terrain_warnings(plan)
        return out

    def terrain_apply(self, family, cells, action="paint",
                      revision=None) -> dict:
        """Run a terrain gesture. ONE undoable action for the whole thing."""
        self.require_revision(revision)
        plan, grid, variants = self._terrain_plan(family, cells, action)
        out = plan.as_dict()
        out["action"] = action
        out["warnings"] = self._terrain_warnings(plan)
        if not plan.ok:
            self.last_refusal = {
                "stage": "terrain", "by": "the terrain rules",
                "errors": list(plan.blocked)}
            self.last_message = "; ".join(plan.blocked)
            out["applied"] = False
            return out
        if not plan.changes and variants == self._variants():
            self.last_message = f"{family}: nothing to change"
            out["applied"] = False
            return out

        meta = copy.deepcopy(periods.editor_meta(self.doc.map))
        if variants != self._variants():
            meta["variants"] = variants
        label = (f"{self.rules.family(family).label.lower()} "
                 f"{action}: {len(plan.changes)} cell(s)")
        self.doc.apply_result(rows=grid.as_rows(), legend=grid.legend,
                              editor=meta, label=label, source="rule")
        if grid.added_legend:
            self.legend_dirty.add(self.doc.name)
        self._result = None
        self._touch()
        note = ""
        if plan.added_legend:
            note = (f"; this map gained {len(plan.added_legend)} legend "
                    f"entr{'y' if len(plan.added_legend) == 1 else 'ies'}")
        self.last_message = (
            f"{label}"
            f" ({out['painted']} painted, {out['shaped']} shaped by the rule)"
            f"{note}")
        out["applied"] = True
        out["message"] = self.last_message
        return out

    def _terrain_warnings(self, plan) -> list:
        """What the gesture would disturb that the map depends on.

        The same three things the manual brush warns about -- the starting
        position, a character, a square another map arrives at -- plus a
        required path's end, checked against the cells the RULE would change
        and not only the ones the designer drew.
        """
        m = self.doc.map
        blocked_names = set()
        for mt in self.tileset["metatiles"]:
            try:
                if validate.collision_of(mt) not in validate.WALKABLE:
                    blocked_names.add(mt["name"])
            except KeyError:
                continue
        touched = [c for c in plan.changes if c.now in blocked_names
                   and c.was not in blocked_names]
        if not touched:
            return []
        cells = {(c.x, c.y): c for c in touched}
        out = []
        spawn = m.get("spawn")
        if spawn and tuple(spawn) in cells:
            out.append({"kind": "spawn", "cell": list(spawn),
                        "what": "the player's starting position"})
        for n in m.get("npcs") or []:
            at = tuple(n.get("at") or ())
            if at in cells:
                out.append({"kind": "npc", "cell": list(at),
                            "what": f"{n.get('name')} stands here"})
        for e in routes.entrances(self.doc.name, self._authored_maps()):
            if tuple(e["cell"]) in cells:
                out.append({"kind": "entrance", "cell": list(e["cell"]),
                            "what": f"players arrive here from "
                                    f"{e['from_map']}"})
        marks = periods.landmarks(m)
        for r in routes.declared_routes(m):
            if r.get("requirement") != "required":
                continue
            for end in ("from", "to"):
                lab = str(r.get(end) or "")
                if not lab.startswith("landmark:"):
                    continue
                at = marks.get(lab[len("landmark:"):])
                if at and tuple(at) in cells:
                    out.append({"kind": "route", "cell": list(at),
                                "what": f"a required path ends at "
                                        f"{lab[len('landmark:'):]}"})
        return out

    # --------------------------------------------- presented diagnostics -
    def issues(self) -> list:
        """The findings as a designer reads them: grouped, in plain language.

        PRESENTATION ONLY. `findings()` above is unchanged and remains what the
        save decision uses; this is the same list, explained. Every underlying
        finding is still reachable inside an issue's `technical` list, so
        nothing is hidden by being grouped.
        """
        project = diagnostics.Project(self.merged_maps(), self.tileset)
        presented = diagnostics.present(self.findings(), project=project)
        return [i.as_dict() for i in diagnostics.group(presented, project)]

    #: WHAT DESIGN MODE MAY LEAVE FOR LATER, decided BY TOPIC rather than by a
    #: list of codes. The assignment names the categories -- blocked or missing
    #: starting positions, character placement conflicts, inaccessible
    #: landmarks, required routes, arrival problems -- and a topic is exactly
    #: that category. A code list was tried first and was wrong the moment the
    #: validator grew one: `LANDMARK_TERRAIN_DRIFT` is a cross-period
    #: observation, plainly gameplay, and it arrived in the "urgent" pile
    #: purely because nobody had added it to a list.
    #:
    #: WHAT IS DELIBERATELY ABSENT IS THE POINT. `saving` (a refused save, a
    #: dropped field, a wholesale replacement), `artwork`, `capacity`,
    #: `mapfile` and `screen` are NOT gameplay readiness -- they are the
    #: project's own integrity, and they are reported immediately and in full.
    DEFERRABLE_TOPICS = ("spawn", "characters", "routes", "periods",
                         "collision", "doorways")

    #: The same thing said in codes, for the tests and for anybody reading the
    #: catalogue. Derived, never consulted -- `readiness` partitions on topic.
    @property
    def DEFERRABLE(self) -> tuple:
        return tuple(sorted(
            code for code, entry in diagnostics.CATALOG.items()
            if entry["topic"] in self.DEFERRABLE_TOPICS))

    def readiness(self) -> dict:
        """Design Mode's one quiet line, and what it stands for.

        COUNTS GROUPED ISSUES, NOT RAW CHECKS. "4 gameplay issues to review" is
        four things a designer would recognise; the twelve findings underneath
        them are still there and still reachable. Anything NOT deferrable --
        a save failure, a corrupt project, an unsafe write -- is reported
        separately and immediately, because those are not readiness, they are
        the project being in trouble.
        """
        issues = self.issues()
        deferred, urgent = [], []
        for iss in issues:
            topic = iss.get("topic")
            (deferred if topic in self.DEFERRABLE_TOPICS
             else urgent).append(iss)
        errors = [i for i in deferred if i.get("severity") == "error"]
        warnings = [i for i in deferred if i.get("severity") != "error"]
        n = len(deferred)
        saveable = True            # a project save has no gates, ever
        if n:
            summary = (f"{n} gameplay issue{'s' if n != 1 else ''} to review"
                       f" · Project can be saved")
        else:
            summary = "No gameplay issues · Project can be saved"
        return {
            "summary": summary,
            "count": n,
            "errors": len(errors),
            "warnings": len(warnings),
            "blocking_export": bool(errors),
            "saveable": saveable,
            "urgent": urgent,
            "urgent_count": len(urgent),
            "codes": sorted({c for i in deferred
                             for c in (i.get("codes") or [])}),
            "note": ("Grouped issues, not raw checks. Every finding is still "
                     "in `findings` and `issues`; nothing is dropped by being "
                     "summarised."),
        }

    def start_status(self) -> dict:
        """The player's starting position, said plainly and without inventing
        a coordinate when there is none."""
        spawn = self.doc.map.get("spawn")
        if not spawn:
            return {"assigned": False, "cell": None, "walkable": None,
                    "terrain": None,
                    "text": "Unassigned — no starting position yet",
                    "blocks_export": True}
        mt = (self.doc.metatile_at(*spawn)
              if gestures.in_bounds(self.doc.width, self.doc.height, *spawn)
              else None)
        walkable = (validate.collision_of(mt) in validate.WALKABLE
                    if mt else False)
        return {"assigned": True, "cell": list(spawn),
                "terrain": mt["name"] if mt else None,
                "collision": mt.get("collision") if mt else None,
                "walkable": walkable,
                "text": (f"({spawn[0]}, {spawn[1]})"
                         + (f" on {mt['name']}" if mt else "")
                         + ("" if walkable else " — NOT walkable")),
                "blocks_export": not walkable}

    def preview_warnings(self, cells, char=None) -> dict:
        """Would painting `char` over `cells` block something that matters?

        PURE. Nothing is painted, nothing is recorded, no undo step is made --
        this answers a question about a gesture that has not happened yet, and
        is also used to warn after one that has.

        It warns about exactly three things, because they are the three the
        engine cannot recover from: the player's starting position, a character
        standing somewhere, and a square another map arrives at. It says
        nothing when the replacement is walkable, because that is not a
        problem, and it NEVER repairs or moves anything.
        """
        ch = self.brush if char is None else char
        name = (self.doc.map.get("legend") or {}).get(ch)
        mt = next((m for m in self.tileset["metatiles"]
                   if m.get("name") == name), None)
        if mt is None:
            return {"warn": False, "reason": "no brush", "hits": []}
        try:
            walkable = validate.collision_of(mt) in validate.WALKABLE
        except KeyError:
            walkable = False
        if walkable:
            return {"warn": False, "terrain": name, "walkable": True,
                    "hits": []}

        m = self.doc.map
        spawn = m.get("spawn")
        npcs = {tuple(n["at"]): n.get("name") for n in (m.get("npcs") or [])
                if n.get("at")}
        arrivals = {tuple(e["cell"]): e["from_map"]
                    for e in routes.entrances(self.doc.name,
                                              self._authored_maps())}
        marks = {tuple(v): k for k, v in periods.landmarks(m).items()}
        required = set()
        for r in routes.declared_routes(m):
            if r.get("requirement") != "required":
                continue
            for end in ("from", "to"):
                lab = str(r.get(end) or "")
                if lab.startswith("landmark:"):
                    at = periods.landmarks(m).get(lab[len("landmark:"):])
                    if at:
                        required.add(tuple(at))

        hits = []
        for c in cells:
            cell = (int(c[0]), int(c[1]))
            if not gestures.in_bounds(self.doc.width, self.doc.height, *cell):
                continue
            if spawn and tuple(spawn) == cell:
                hits.append({"cell": list(cell), "kind": "spawn",
                             "what": "the player's starting position"})
            if cell in npcs:
                hits.append({"cell": list(cell), "kind": "npc",
                             "what": f"{npcs[cell]} stands here"})
            if cell in arrivals:
                hits.append({"cell": list(cell), "kind": "entrance",
                             "what": f"players arrive here from "
                                     f"{arrivals[cell]}"})
            if cell in required and cell not in npcs and (
                    not spawn or tuple(spawn) != cell):
                hits.append({"cell": list(cell), "kind": "route",
                             "what": f"a required path ends at "
                                     f"{marks.get(cell, 'this square')}"})
        return {"warn": bool(hits), "terrain": name, "walkable": False,
                "cells": len(cells), "hits": hits,
                "summary": self._warn_summary(hits, name, len(cells))}

    @staticmethod
    def _warn_summary(hits, terrain, total) -> str:
        """One sentence, however large the gesture.

        A hundred-cell fill must not become a hundred dialogs, so the places
        are counted and the first few named.
        """
        if not hits:
            return ""
        kinds = {}
        for h in hits:
            kinds.setdefault(h["kind"], []).append(h)
        parts = []
        for kind, label in (("spawn", "the starting position"),
                            ("npc", "a character"),
                            ("entrance", "an arrival square"),
                            ("route", "a required path's end")):
            got = kinds.get(kind)
            if not got:
                continue
            where = ", ".join(f"({h['cell'][0]},{h['cell'][1]})"
                              for h in got[:3])
            if len(got) > 3:
                where += f" and {len(got) - 3} more"
            parts.append(f"{label} at {where}")
        cells = f"{total} square" + ("s" if total != 1 else "")
        return (f"{terrain} is not walkable. Painting {cells} would block "
                + "; ".join(parts) + ".")

    def capacity(self) -> dict:
        return shared.capacity(self.tileset, self.tiles, self.limits)

    def ledger(self) -> dict:
        return self.validate()["ledger"]

    def route_table(self) -> list:
        """The open map's declared routes.

        THE WHOLE SET IS PASSED, not just the open map: an `entrance` route
        resolves against the transitions of OTHER maps, so analysing one map in
        isolation silently drops those routes. Measured -- Period I reported
        two of its three until this was fixed.
        """
        result = self.validate()
        if not result["grids"].get(self.doc.name):
            return []
        rows = routes.route_table(self.merged_maps(), self.tileset,
                                  result["grids"])
        return [r for r in rows if r["map"] == self.doc.name]

    def route_paths(self) -> list:
        """Each declared route with the cells of its shortest terrain-only walk.

        TERRAIN-ONLY, and the caller is expected to say so: the flood walks
        metatile collision and nothing else, so a solid NPC in a one-tile gap
        can block a route in play and this will not show it.
        """
        result = self.validate()
        grid = result["grids"].get(self.doc.name) or []
        out = []
        for r in self.route_table():
            # A ROUTE WITH NO START HAS NO PATH, and that is a row with an
            # empty path rather than an exception. The table deliberately
            # keeps such a route so the readiness review can say why it cannot
            # be judged; a reader that assumed both ends existed turned that
            # into a TypeError the moment anybody cleared a start.
            path = []
            if grid and r.get("from_cell") and r.get("to_cell"):
                path = routes.path_between(self.tileset, grid,
                                           tuple(r["from_cell"]),
                                           tuple(r["to_cell"]))
            out.append(dict(r, path=[list(c) for c in path]))
        return out

    def external_changes(self) -> list:
        """Files that changed on disk since the tree was read.

        A text editor, another checkout or a second Studio writing the same
        project are all ordinary, and all of them make this session's idea of
        the tree wrong. Detected rather than assumed away.
        """
        try:
            now = export.tree_hashes(self.root)
        except Exception:
            return []
        return sorted(set(
            [k for k in now if self.disk_hashes.get(k) != now[k]]
            + [k for k in self.disk_hashes if k not in now]))

    # -------------------------------------------------------------- save -
    def _write_fn(self):
        """A closure that writes EVERY MAP THIS SESSION KNOWS ABOUT.

        Not just the changed ones, and not just the open one, and the history
        of this function is the argument for that.

        It began by writing only the open document, which quietly dropped the
        other two periods' work at the moment of saving. It then wrote every
        CHANGED document, which was right while the staging copy always came
        from the same tree the session had read -- and wrong the moment it did
        not. After a reopen the session reads the PROJECT STORE, which holds
        every map including ones created since; an export stages from the
        RESOURCE TREE, which holds whatever was last promoted. A writer that
        emitted only the changed maps therefore staged NEW work over an OLD
        village, and the export was refused for a missing starting position
        that the designer had set and saved an hour earlier. Found by walking
        the MAP-5 acceptance scenario, not by any test.
        
        So: emit all of them. It costs a few small files in a staging copy, and
        promotion compares bytes -- an identical file is not promoted. The same
        argument MAP-4-R2 made for the tileset, which was the same bug.

        The names are taken from the AUTHORED source paths, so nothing the
        client sends decides a filename.
        """
        pending = {}
        for name in sorted(self.by_name):
            doc = self.docs.get(name)
            record = doc.map if doc is not None else self.by_name[name]
            pending[pathlib.Path(self.by_name[name]["_source_path"]).name] = \
                copy.deepcopy(engineio.strip_private(record))
        # The open map is written even when nothing in it changed, so a save
        # always re-emits the document the author is looking at.
        open_name = pathlib.Path(self.doc.path).name
        pending.setdefault(
            open_name, copy.deepcopy(engineio.strip_private(self.doc.map)))

        # THE WRITER EMITS THE COMPLETE CURRENT STATE, not only what this
        # session has dirtied. It used to write the tileset and the sheet only
        # when they were dirty, which was fine while the staging copy always
        # came from the same tree the session had read -- and wrong the moment
        # it did not. After a reopen the session reads the PROJECT STORE (which
        # holds the artwork a terrain brush provisioned) while an export stages
        # from the RESOURCE TREE (which does not), so the staged maps referred
        # to map tiles the staged tileset had never heard of: INVALID_METATILE,
        # from an export of a project that was perfectly valid.
        #
        # Writing them unconditionally costs nothing: promotion compares bytes
        # and an identical file is not promoted.
        tileset = copy.deepcopy(engineio.strip_private(self.tileset))
        sheet_text = self.sheet.dumps()
        ts_rel, sheet_rel = self.tileset_rel, self.sheet_rel

        def write_fn(tree):
            tree = pathlib.Path(tree)
            for filename, m in pending.items():
                engineio.save_map(m, tree / "maps" / filename)
            if tileset is not None:
                engineio.write_text_atomic(tree / ts_rel,
                                           engineio.dump_json(tileset))
            if sheet_text is not None:
                engineio.write_text_atomic(tree / sheet_rel, sheet_text)
        return write_fn

    def save(self, allow_destructive=False, localize=False,
             revision=None, on_promoted=None, write_fn=None) -> dict:
        """Stage, gate, promote. THERE IS NO SAVE-ANYWAY PATH TO LIVE FILES.

        A destructive confirmation authorises `allow_destructive` and nothing
        else; a shared confirmation authorises a LOCAL COPY and nothing else. A
        route or compiler error has no override at all -- a draft outside the
        live resources is what is offered instead.

        CROSS-TREE WRITES ARE NOT REACHABLE FROM HERE. `shared_policy` is only
        ever `refuse` or `localize`; writing through a link into another
        project is D9 and stays disabled until it is recoverable.
        """
        self.require_revision(revision)
        self.state = "validating"
        result = self.validate(force=True)
        if result["errors"]:
            self.state = "failed"
            self.last_refusal = {
                "stage": "validation", "by": "the project's validator",
                "errors": [str(f) for f in result["errors"]],
                "findings": [f.as_dict() for f in result["errors"]]}
            self.last_message = (f"refused by the validator: "
                                 f"{len(result['errors'])} error(s)")
            return {"ok": False, **self.last_refusal,
                    "state": self.state, "message": self.last_message}

        if not self.engine.has_compiler():
            self.state = "failed"
            self.last_refusal = {
                "stage": "compiler", "by": "the engine's asset compiler",
                "errors": ["the engine's asset compiler is not available, so "
                           "this project cannot be exported as playable. "
                           "Point Studio at a jrpg-engine checkout, or keep "
                           "working and save a DRAFT."]}
            self.last_message = "no compiler: cannot export"
            return {"ok": False, **self.last_refusal,
                    "state": self.state, "message": self.last_message}

        res = compiler.staged_export(
            write_fn or self._write_fn(), self.root, self.engine,
            allow_destructive=allow_destructive,
            shared_policy="localize" if localize else "refuse",
            label="studio save")

        if not res["ok"]:
            self.state = "failed"
            by = {"destructive": "the destructive-change check",
                  "validation": "the project's validator",
                  "compiler": "the engine's asset compiler",
                  "shared": "the shared-resource check",
                  "source_drift": "the external-change check",
                  "staging": "staging"}.get(res.get("stage"), res.get("stage"))
            self.last_refusal = {
                "stage": res.get("stage"), "by": by,
                "errors": [l for l in res["stderr"].splitlines() if l.strip()],
                "shared": res.get("shared") or [],
                "links": res.get("links") or [],
                "drift": res.get("drift") or [],
                "removed": res.get("removed") or []}
            self.last_message = f"refused by {by}"
            return {"ok": False, **self.last_refusal,
                    "state": self.state, "message": self.last_message}

        for d in self.docs.values():
            d._saved_revision = d.revision
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        # The saved state is the new baseline: every recorded "before" refers
        # to bytes that are no longer on disk, and reloading replaces the
        # document objects those closures mutate.
        self.history.clear()
        name = self.doc.name
        # BETWEEN PROMOTION AND RELOAD. The reload below reads the project
        # store when one exists, so anything that has to agree with what was
        # just promoted must be brought up to date here -- not before, because
        # a refused export must leave the editable project untouched too.
        if on_promoted is not None:
            on_promoted()
        self._load_tree()
        self.open_map(name)
        self.state = "saved"
        self.last_refusal = None
        self.last_message = (
            f"saved {len(res.get('promoted_files') or [])} file(s); every "
            f"gate passed")
        return {"ok": True, "state": self.state, "message": self.last_message,
                "changed": res.get("changed") or [],
                "added": res.get("added") or [],
                "modified": res.get("modified") or [],
                "localized": [l.get("link") for l in res.get("localized") or []
                              if l.get("localized")],
                "durability": res.get("durability"),
                "revision": self.revision}

    def save_draft(self) -> dict:
        """Write the whole edited project to a clearly labelled draft.

        THE ONLY PLACE AN INVALID PROJECT MAY BE WRITTEN, and it is outside the
        live resources with a file saying what it is -- a draft found later
        must not be mistaken for a project.
        """
        out = self.draft_root / f"{self.doc.name}-{self.revision}"
        export.materialize(self.root, out)
        self._write_fn()(out)
        result = self.validate()
        (out / "DRAFT-NOT-A-PROJECT.md").write_text(
            f"# DRAFT -- NOT A PROJECT\n\n"
            f"Written by NES Map Toolkit Studio.\n\n"
            f"* map: `{self.doc.name}`\n"
            f"* revision: `{self.revision}`\n"
            f"* source project: `{self.root}`\n"
            f"* errors at the time of writing: {len(result['errors'])}\n\n"
            f"## Why it was not a live export\n\n"
            + ("".join(f"* {f}\n" for f in result["errors"])
               or "* nothing -- this draft was taken deliberately\n")
            + "\n**Do not compile or ship this.** It exists so the edits are "
              "not lost while they are corrected. Fix the errors in Studio and "
              "save to the live project; then delete this directory.\n")
        self.state = "draft"
        self.last_message = f"draft written to {out}"
        return {"ok": True, "path": str(out), "state": self.state,
                "errors": len(result["errors"]), "message": self.last_message}

    def reopen(self) -> dict:
        name = self.doc.name
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        self.history.clear()
        self._load_tree()
        self.open_map(name)
        self.state = "clean"
        self.last_refusal = None
        self.last_message = f"reopened {name} from disk"
        return self.snapshot()

    # ================================================ the editable project ==

    def set_mode(self, mode) -> dict:
        """Switch between design and playable. CHANGES NO DATA AND EXPORTS
        NOTHING -- it is a different way of looking at the same project."""
        if mode not in MODES:
            raise SessionError(f"mode must be one of {', '.join(MODES)}")
        before = self.mode
        self.mode = mode
        self.last_message = (
            "Design Mode: build freely. Unfinished work saves as a project."
            if mode == "design" else
            "Playable Mode: what still has to be true before this can be "
            "exported. Nothing was changed by switching.")
        return {"mode": mode, "was": before,
                "changed_data": False, "exported": False}

    def save_project(self, revision=None) -> dict:
        """Persist the whole editable project, conflicts and all.

        NO VALIDATION, NO COMPILER, NO GATES. This is the save a designer
        reaches for at the end of an afternoon, and it has to work on a map
        that is not finished, offline, on a host with no engine. The last
        validated export is not touched.
        """
        self.require_revision(revision)
        res = project_mod.save(self.root, self._write_fn(),
                               label=f"project save: {self.doc.name}")
        for d in self.docs.values():
            d._saved_revision = d.revision
        self.ts_dirty = False
        self.art_dirty = False
        self.legend_dirty.clear()
        self.project_saved_at = project_mod.write_record(
            self.root,
            saved_at=project_mod._now(),
            open_map=self.doc.name,
            mode=self.mode,
            maps=[m["name"] for m in self.maps],
            unresolved=len(self.validate()["errors"]),
        )["saved_at"]
        self.state = "saved"
        self.last_refusal = None
        blockers = len(self.validate()["errors"])
        self.last_message = (
            f"project saved to {res['store']}"
            + (f"; {blockers} thing(s) still to fix before it can be exported"
               if blockers else "; it is also ready to export"))
        return {"ok": True, "store": res["store"], "seeded": res["seeded"],
                "export_blockers": blockers, "message": self.last_message,
                "state": self.state}

    def project_status(self) -> dict:
        """The four states the assignment asks to be told apart.

        Unsaved edits, a saved project, outstanding export blockers, and the
        last successful export -- which are four different things and were
        previously one word.
        """
        rec = project_mod.read_record(self.root)
        last = rec.get("last_export") or {}
        attempt = rec.get("last_export_attempt") or {}
        errors = self.validate()["errors"]
        return {
            "mode": self.mode,
            "unsaved": bool(self.dirty),
            "unsaved_maps": sorted(d.name for d in self.edited_documents()),
            "project_saved": bool(project_mod.has_save(self.root)),
            "project_saved_at": rec.get("saved_at"),
            "export_blockers": len(errors),
            "export_blocker_codes": sorted({f.code for f in errors}),
            "last_export": last,
            "last_export_attempt": attempt if attempt is not last else None,
            "exportable": not errors and self.engine.has_compiler(),
            "compiler_available": self.engine.has_compiler(),
            # SAID PLAINLY, because it is what everyone assumes otherwise.
            "unresolved_intent": self.unresolved_intent(),
            "npc_obstruction": self.npc_obstruction(),
            "rom_note": ("exporting writes validated engine resources. It does "
                         "NOT build a ROM -- that is a separate step in the "
                         "engine's own Makefile."),
        }

    def export_playable(self, allow_destructive=False, localize=False,
                        revision=None) -> dict:
        """Validate an immutable snapshot and promote it. The former `save`.

        Named for what it does. A refused export leaves BOTH the editable work
        and the last good export exactly as they were, and never falls back to
        promoting an older snapshot.
        """
        before = project_mod.last_export(self.root)
        self.require_revision(revision)
        # THE PROJECT STORE IS BROUGHT UP TO DATE ONLY IF THE EXPORT IS
        # PROMOTED, and from the SAME writer, so the two cannot disagree.
        #
        # Two wrong orders were tried first and both are recorded here because
        # each looks right. Saving the store AFTERWARDS reverted the edit that
        # had just been exported: `save` reloads the tree on success and
        # `_load_tree` reads the store, so the stale store won. Saving it
        # BEFOREHAND fixed that and broke the promise this whole revision is
        # built on -- a refused export then left the broken state persisted in
        # the editable project, and Reopen, which is supposed to discard
        # edits, brought the broken edit straight back.
        #
        # The store is written between promotion and reload instead. A refused
        # export writes NOTHING: not the resources, not the project.
        fn = self._write_fn()
        out = self.save(
            allow_destructive=allow_destructive, localize=localize,
            revision=None, write_fn=fn,
            on_promoted=lambda: project_mod.save(
                self.root, fn, label="project save (export promoted)"))
        project_mod.note_export(
            self.root,
            maps=[m["name"] for m in self.maps],
            revision=self.revision,
            ledger=self.ledger(),
            engine=self.engine.as_dict(),
            ok=bool(out.get("ok")),
            refused_by=out.get("by"),
            errors=out.get("errors") or ())
        out["last_export_before"] = before
        out["rom_note"] = self.project_status()["rom_note"]
        # WHAT WENT OUT WITHOUT, named rather than dropped. A planning marker
        # emits nothing and blocks nothing; an export that said nothing about
        # it would be an export that quietly discarded somebody's design.
        intent = self.unresolved_intent()
        out["unresolved_intent"] = intent
        if intent["count"]:
            out["intent_note"] = (
                f"{intent['count']} planned thing(s) were NOT exported, "
                f"because this engine has no way to run them: "
                f"{', '.join(f'{n} {k}' for k, n in sorted(intent['by_kind'].items()) if k != 'note')}"
                + (f", {len(intent['dialogue_drafts'])} dialogue draft(s)"
                   if intent["dialogue_drafts"] else "")
                + ". They are still in the project.")
        if out.get("ok"):
            project_mod.write_record(self.root, saved_at=project_mod._now(),
                                     mode=self.mode)
        return out

    # ------------------------------------------------------- a new map --

    def map_guidance(self, width, height) -> dict:
        """What a map of this size would cost, BEFORE it is created.

        THE SAME CALCULATION THE CAPACITY PANEL USES, against this project's
        actual usage -- so the answer says not just whether the size is legal
        but whether it is legal HERE, and by how much.
        """
        led = self.ledger()
        return project_mod.size_guidance(
            width, height, self.limits,
            led.get("bank_bytes", 8192),
            existing_bytes=led.get("used", 0),
            existing_maps=len(self.maps))

    def creation_options(self) -> dict:
        """Everything the New Map dialog needs, from the project and engine.

        NOTHING HERE IS WRITTEN INTO THE FRONT END. The kinds, the periods,
        the presets, the terrain list and the tileset are the project's and the
        engine's; a copy of any of them in the page would be a second place to
        be wrong.
        """
        mts = self.tileset.get("metatiles") or []
        return {
            "kinds": list(project_mod.MAP_KINDS),
            "periods": [project_mod.PERIOD_INDEPENDENT, 1, 2, 3],
            "presets": [{"key": k, "label": lbl, "width": w, "height": h}
                        for k, lbl, w, h in project_mod.SIZE_PRESETS],
            "viewport": [self.limits["viewport_metatiles_x"],
                         self.limits["viewport_metatiles_y"]],
            "terrains": [{"name": mt["name"],
                          "collision": mt.get("collision"),
                          "palette": mt.get("palette", 0),
                          "walkable": validate.collision_of(mt)
                          in validate.WALKABLE}
                         for mt in mts],
            # ONE ACTIVE TILESET PER RESOURCE TREE is the engine's contract,
            # not a Studio limitation, so the dialog shows the active one and
            # explains rather than offering a swap that cannot work.
            "tileset": {
                "name": self.tileset.get("name"),
                "metatiles": len(mts),
                "active": True,
                "note": ("The engine compiles exactly one active tileset per "
                         "resource tree, so every map in a project shares "
                         "this one. A map that needs different artwork needs "
                         "its own project -- Studio will not substitute or "
                         "replace shared artwork."),
            },
            "taken_names": sorted(self.by_name),
            "taken_identifiers": sorted(
                {pathlib.Path(m["_source_path"]).stem for m in self.maps}
                | set(self.by_name)),
            "ledger": self.ledger(),
        }

    def preview_identifier(self, display_name) -> dict:
        """The identifier a display name would get, shown BEFORE creation."""
        taken = ({pathlib.Path(m["_source_path"]).stem for m in self.maps}
                 | set(self.by_name))
        try:
            ident = project_mod.safe_identifier(display_name, taken)
        except project_mod.ProjectError as exc:
            return {"ok": False, "identifier": None, "reason": str(exc)}
        return {"ok": True, "identifier": ident,
                "display_name": str(display_name).strip(),
                "renamed": ident != re.sub(r"[^a-z0-9]+", "_",
                                           str(display_name or "").lower()
                                           ).strip("_"),
                "collision": ident not in taken and False or ident in taken}

    def create_map(self, name, width, height, terrain=None,
                   place=None, period=None, revision=None, kind=None,
                   spawn=None) -> dict:
        """Add a blank map to this project and open it.

        NOTHING IS COPIED FROM THE DEMONSTRATION -- no characters, no
        transitions, no story, no landmarks, no routes, no pins. The map is
        created UNSAVED, so the next project save writes it; it is never
        promoted to the playable export by this call, which writes no engine
        resources at all.

        `name` IS THE FRIENDLY NAME. The identifier the engine carries is
        derived from it and reported back, and the friendly name is kept in
        editor metadata so a reopen shows what the designer typed.

        A FAILED CREATION LEAVES THE PROJECT COHERENT: everything that can be
        refused is checked before a single structure is touched.
        """
        self.require_revision(revision)
        display = str(name or "").strip()
        if not display:
            raise SessionError("a map needs a name")
        if display in self.by_name:
            raise SessionError(
                f"this project already has a map called {display!r}. Pick "
                f"another name -- Studio will not overwrite an existing map.")
        taken = ({pathlib.Path(m["_source_path"]).stem for m in self.maps}
                 | set(self.by_name))
        try:
            ident = project_mod.safe_identifier(display, taken)
        except project_mod.ProjectError as exc:
            raise SessionError(str(exc)) from exc

        if period is not None and period != project_mod.PERIOD_INDEPENDENT:
            if int(period) not in (1, 2, 3):
                raise SessionError(
                    f"period must be Independent, 1, 2 or 3, not {period!r}")
        if kind is not None and kind not in project_mod.MAP_KINDS:
            raise SessionError(
                f"{kind!r} is not a map kind. Studio offers: "
                f"{', '.join(project_mod.MAP_KINDS)}")

        guide = self.map_guidance(width, height)
        if guide["problems"]:
            extra = ""
            if guide["fits_empty"] and "bank" in guide["failed"]:
                extra = (f" This size WOULD fit an empty project; it is this "
                         f"project's {guide['existing_maps']} existing map(s), "
                         f"using {guide['existing_bytes']} bytes, that leave "
                         f"too little room. Make it smaller, remove a map, or "
                         f"start a separate project.")
            raise SessionError("; ".join(guide["problems"]) + extra)

        # The fill terrain must already be in the tileset, or the map would be
        # created referring to a metatile that does not exist.
        names = [mt["name"] for mt in (self.tileset.get("metatiles") or [])]
        if not names:
            raise SessionError("this project's tileset has no metatiles, so "
                               "there is nothing to fill a new map with")
        if terrain is None:
            terrain = "grass" if "grass" in names else names[0]
        if terrain not in names:
            raise SessionError(
                f"{terrain!r} is not a metatile in {self.tileset['name']!r}. "
                f"This project has: {', '.join(sorted(names))}")

        # THE MAP'S PALETTE COMES FROM ITS FILL TERRAIN, not from a default.
        # It is a required field and omitting it made every new map
        # unexportable -- saveable, because a project save has no gates, and
        # then refused by the validator the first time anyone pressed Export.
        fill = next(mt for mt in self.tileset["metatiles"]
                    if mt["name"] == terrain)
        walkable = (validate.collision_of(fill) in validate.WALKABLE)
        record = project_mod.new_map(
            ident, width, height, terrain,
            tileset_name=self.tileset.get("name"),
            map_id=project_mod.next_map_id(self.maps),
            period=period, place=place,
            palette=int(fill.get("palette", 0)),
            display_name=display, kind=kind, spawn=spawn)
        path = pathlib.Path(self.read_from) / "maps" / f"{ident}.json"
        record["_source_path"] = str(path)
        self.maps.append(record)
        self.by_name[ident] = record
        self.docs[ident] = document.MapDocument(
            record, self.tileset, path=str(path), history=self.history,
            unsaved=True)
        self.open_map(ident)
        self.state = "unsaved"
        self.last_message = (
            f"created {display} as {ident}: {width}x{height}, filled with "
            f"{terrain}"
            + ("" if walkable else " (which cannot be walked on)")
            + ", NO characters, and NO starting position yet. It is NOT saved "
              "-- press Ctrl+S to keep it. "
            + f"{guide['remaining']} bytes of map storage would be left.")
        return {"ok": True, "name": ident, "display_name": display,
                "id": record["id"], "kind": kind,
                "period": (project_mod.PERIOD_INDEPENDENT
                           if period in (None, project_mod.PERIOD_INDEPENDENT)
                           else int(period)),
                "path": str(path), "terrain": terrain,
                "terrain_walkable": walkable,
                "spawn": record.get("spawn"), "guidance": guide,
                "saved": False, "message": self.last_message}

    # ================================================== MAP-5: connections ==
    #
    # WHAT THE ENGINE ACTUALLY DOES, because every refusal below is derived
    # from it rather than from a guess. A transition is six bytes -- trigger
    # x, trigger y, destination map id, entry x, entry y, entry facing -- and
    # `player.s::trans_check` scans this map's own list on the frame a step
    # COMPLETES. The whole of the engine's loop protection is ONE square:
    # `player_init` records the arrival metatile in `trans_sup_*`, a trigger on
    # that square does nothing, and the suppression lifts the moment the player
    # stands anywhere else. Every OTHER trigger fires normally -- including one
    # reached by the step that leaves the suppressed square. (The comment block
    # above `trans_check` describes a `trans_armed` flag instead; it is stale,
    # and MAP-5-R1 corrected this toolkit to the code and the Mesen
    # measurement.) See docs/MAP5_CAPABILITY_TRACE.md.

    def live(self, name) -> dict:
        """The map AS EDITED, not as it sits on disk.

        `by_name` holds what was read from the file; `document_for` loads a
        SEPARATE dict and edits that. Reading `by_name` after an edit therefore
        reports the old state -- which is how the first version of the
        connections panel showed a door that had just been removed and missed
        one that had just been made. `merged_maps` already substitutes every
        open document for validation; this is the same substitution for one map.
        """
        doc = self.docs.get(name)
        if doc is not None:
            return doc.map
        return self.by_name.get(name)

    def map_directory(self) -> list:
        """Every map by friendly name, identifier and period.

        THREE NAMES FOR ONE MAP, and a designer needs all of them: the display
        name they typed, the identifier the engine carries, and which period it
        belongs to -- because a destination is one map id and never "whichever
        period you came from".
        """
        out = []
        for listed in self.maps:
            m = self.live(listed["name"]) or listed
            meta = periods.editor_meta(m)
            out.append({
                "name": listed["name"],
                "display_name": meta.get("display_name") or m["name"],
                "id": m.get("id"),
                "period": periods.period_of(m),
                "place": periods.place_of(m),
                "kind": meta.get("kind"),
                "width": m["width"], "height": m["height"],
                "transitions": len(m.get("transitions") or []),
                "open": m["name"] == self.doc.name,
            })
        return out

    def _label_for(self, name) -> str:
        m = self.live(name)
        if m is None:
            return f"{name} (MISSING)"
        meta = periods.editor_meta(m)
        label = meta.get("display_name") or name
        per = periods.period_of(m)
        return f"{label}{f' · Period {diagnostics.ROMAN.get(per, per)}' if per else ''}"

    def connections(self, name=None) -> dict:
        """Every link into and out of one map, with both ends described.

        INBOUND IS NOT DERIVABLE FROM THIS MAP ALONE: a transition lives on the
        map it leaves, so what arrives here is found by scanning everybody
        else. A designer who can only see outbound links cannot tell whether
        anybody can get back.
        """
        name = name or self.doc.name
        here = self.live(name)
        if here is None:
            raise SessionError(f"no map named {name!r}")
        ts = self.tileset
        result = self.validate()
        grid = result["grids"].get(name) or []

        def square(mapname, cell):
            g = result["grids"].get(mapname) or []
            if not cell or not g:
                return {"cell": list(cell) if cell else None}
            x, y = cell
            m = self.live(mapname) or {}
            if not (0 <= y < len(g) and 0 <= x < len(g[y])):
                return {"cell": [x, y], "outside": True}
            mt = ts["metatiles"][g[y][x]]
            return {"cell": [x, y], "terrain": mt["name"],
                    "collision": mt.get("collision"),
                    "walkable": validate.collision_of(mt) in validate.WALKABLE}

        outbound = []
        for i, tr in enumerate(here.get("transitions") or []):
            dest = tr.get("to")
            outbound.append({
                "index": i,
                "at": list(tr.get("at") or []),
                "trigger": square(name, tr.get("at")),
                "to": dest,
                "to_label": self._label_for(dest),
                "to_exists": dest in self.by_name,
                "enter": list(tr.get("enter") or []),
                "arrival": square(dest, tr.get("enter")),
                "facing": tr.get("facing"),
                "note": tr.get("note"),
                # The return leg, if there is one: a transition on the
                # destination whose trigger is this one's arrival square.
                # THE RETURN DOOR AT THIS DOOR'S ARRIVAL SQUARE, if there is
                # one -- and separately, whether that map has any way back at
                # all. A designer needs both: the first is this door's return,
                # the second is whether the player is stranded.
                "paired_with": self._paired_index(name, tr),
                "returns": self._return_legs(name, tr),
            })

        inbound = []
        for listed in self.maps:
            if listed["name"] == name:
                continue
            other = self.live(listed["name"]) or listed
            for i, tr in enumerate(other.get("transitions") or []):
                if tr.get("to") != name:
                    continue
                inbound.append({
                    "index": i,
                    "from": listed["name"],
                    "from_label": self._label_for(listed["name"]),
                    "at": list(tr.get("at") or []),
                    "trigger": square(other["name"], tr.get("at")),
                    "enter": list(tr.get("enter") or []),
                    "arrival": square(name, tr.get("enter")),
                    "facing": tr.get("facing"),
                    "note": tr.get("note"),
                })
        # A map's own start is NOT an arrival. Kept separate because they look
        # identical on the canvas and mean completely different things: one is
        # where a new game begins, the other is where a door puts you.
        start = self.start_status()
        return {
            "map": name, "label": self._label_for(name),
            "outbound": outbound, "inbound": inbound,
            "start": start,
            "limit": int(self.limits["max_transitions_per_map"]),
            "record_bytes": int(self.limits["transition_bytes"]),
            "used": len(here.get("transitions") or []),
            "unreachable": not inbound and not start["assigned"],
            "note": ("A transition lives on the map it leaves. Inbound links "
                     "are found by scanning every other map, which is why "
                     "they are listed separately."),
        }

    def _paired_index(self, name, tr):
        """The return leg on the destination, if there is one.

        `{"index": j, "exact": bool}` or None. EXACT means the return trigger
        IS the arrival square, which is the tidiest shape and the one the
        engine's arrival suppression was written for. A return leg a step away
        is still a return leg -- the fixture's own mill door is exactly that:
        you arrive at (4,13) and the way back is (4,14) -- so calling only the
        exact case "paired" would report a working round trip as one-way.
        """
        dest = self.live(tr.get("to"))
        if dest is None:
            return None
        want = list(tr.get("enter") or [])
        for j, back in enumerate(dest.get("transitions") or []):
            if back.get("to") == name and want \
                    and list(back.get("at") or []) == want:
                return {"index": j, "exact": True,
                        "at": list(back.get("at") or [])}
        return None

    def _return_legs(self, name, tr) -> list:
        """Every transition from the destination back to this map.

        SEPARATE FROM PAIRING, and the distinction is the difference between
        "this door has a return" and "that map has SOME way back". The
        fixture's mill door is the second: you arrive at (4,13) and the way out
        is (4,14), one step away. Reporting that as a pair would make a
        genuinely one-way door look two-way as soon as any other door came
        back, which is precisely what the first version did.
        """
        dest = self.live(tr.get("to"))
        if dest is None:
            return []
        return [{"index": j, "at": list(back.get("at") or [])}
                for j, back in enumerate(dest.get("transitions") or [])
                if back.get("to") == name]

    def door_preview(self, at, to, enter, facing="down", back_at=None,
                     back_enter=None, back_facing="down",
                     two_way=True) -> dict:
        """Everything that would be wrong with this link, before it exists.

        PURE. Each refusal names the engine rule behind it; each warning names
        a consequence a designer may legitimately accept.
        """
        out = {"blocked": [], "warnings": [], "notes": [],
               "forward": None, "back": None, "two_way": bool(two_way)}
        dest = self.live(to)
        if dest is None:
            out["blocked"].append(
                f"there is no map called {to!r} in this project. The engine "
                f"refuses an unknown destination at runtime and the compiler "
                f"refuses it at build time.")
            return out

        result = self.validate()
        here_name = self.doc.name
        legs = [("forward", here_name, at, to, enter, facing)]
        if two_way:
            legs.append(("back", to, back_at if back_at else enter,
                         here_name,
                         back_enter if back_enter else at, back_facing))

        for which, src, trigger, dst, arrive, face in legs:
            leg = self._check_leg(result, src, trigger, dst, arrive, face,
                                  out)
            out[which] = leg

        # ---- the whole-pair rules -------------------------------------
        if two_way and out["forward"] and out["back"]:
            f, b = out["forward"], out["back"]
            # THE ENGINE ALREADY PREVENTS THE OBVIOUS LOOP. Arriving on the
            # return trigger is the normal shape of a paired door, and the
            # arrival square is suppressed, so it does not fire again until
            # the player steps off it. Said as a note, because a
            # designer who is told this is "a loop" will try to fix something
            # that is correct.
            if f["arrival"]["cell"] == b["trigger"]["cell"]:
                out["notes"].append(
                    "The player arrives standing on the return door. That is "
                    "the normal shape of a paired door and the engine handles "
                    "it: the arrival square is suppressed, so it cannot fire "
                    "again until the player steps off it.")
            elif b["trigger"]["cell"] is not None:
                out["warnings"].append(
                    "The return door is not where the player arrives, so they "
                    "have to walk to it. That is fine, as long as they can -- "
                    "but only the arrival square is suppressed, so a return "
                    "door NEXT TO it sends the player straight back on their "
                    "first step.")
        if not two_way:
            out["warnings"].append(
                "ONE-WAY. Nothing comes back from "
                f"{self._label_for(to)} to {self._label_for(here_name)} "
                f"through this door. Studio will not invent a return link -- "
                f"if the player is meant to be stuck, this is how you say so.")

        out["ok"] = not out["blocked"]
        return out

    def _check_leg(self, result, src, trigger, dst, arrive, face, out) -> dict:
        """One direction of a link, checked against the engine's own rules."""
        sm, dm = self.live(src), self.live(dst)
        ts = self.tileset
        leg = {"from": src, "from_label": self._label_for(src),
               "to": dst, "to_label": self._label_for(dst),
               "facing": face,
               "trigger": {"cell": list(trigger) if trigger else None},
               "arrival": {"cell": list(arrive) if arrive else None}}
        if face not in validate.FACINGS:
            out["blocked"].append(
                f"{face!r} is not a facing the engine knows. It has: "
                f"{', '.join(sorted(validate.FACINGS))}.")

        def describe(mapname, cell, what, blocked_is_error):
            m = self.live(mapname) or {}
            g = result["grids"].get(mapname) or []
            if not cell or len(cell) != 2:
                out["blocked"].append(f"the {what} needs an [x, y] square")
                return {"cell": None}
            x, y = int(cell[0]), int(cell[1])
            if not (0 <= x < m.get("width", 0) and 0 <= y < m.get("height", 0)):
                out["blocked"].append(
                    f"the {what} ({x},{y}) is outside "
                    f"{self._label_for(mapname)}, which is "
                    f"{m.get('width')}x{m.get('height')}")
                return {"cell": [x, y], "outside": True}
            info = {"cell": [x, y]}
            if g and y < len(g) and x < len(g[y]):
                mt = ts["metatiles"][g[y][x]]
                info.update({"terrain": mt["name"],
                             "collision": mt.get("collision"),
                             "walkable": (validate.collision_of(mt)
                                          in validate.WALKABLE)})
                if not info["walkable"]:
                    msg = (f"the {what} ({x},{y}) is {mt['name']}, which is "
                           f"{mt.get('collision')} -- the player cannot stand "
                           f"there")
                    (out["blocked"] if blocked_is_error
                     else out["warnings"]).append(msg)
            for n in (m.get("npcs") or []):
                if list(n.get("at") or []) == [x, y]:
                    out["blocked"].append(
                        f"{n.get('name', 'a character')} is standing on the "
                        f"{what} ({x},{y}). A character on a trigger or an "
                        f"arrival square is refused by the compiler.")
            if list(m.get("spawn") or []) == [x, y]:
                out["warnings"].append(
                    f"the {what} ({x},{y}) is also this map's starting "
                    f"position. The player would begin the game standing on "
                    f"a door.")
            return info

        leg["trigger"] = describe(src, trigger, "trigger square", True)
        leg["arrival"] = describe(dst, arrive, "arrival square", True)

        # A DUPLICATE TRIGGER IS A BUILD FAILURE. Two transitions on one square
        # mean the engine takes whichever it scans first, which is a coin toss
        # written as data.
        if leg["trigger"]["cell"]:
            for i, tr in enumerate((sm or {}).get("transitions") or []):
                if list(tr.get("at") or []) == leg["trigger"]["cell"]:
                    out["blocked"].append(
                        f"{self._label_for(src)} already has a door on "
                        f"({leg['trigger']['cell'][0]},"
                        f"{leg['trigger']['cell'][1]}) going to "
                        f"{tr.get('to')!r}. Two triggers on one square is a "
                        f"build failure -- remove or move that one first.")

        # THE BUDGET, from the engine's own configuration.
        limit = int(self.limits["max_transitions_per_map"])
        if len((sm or {}).get("transitions") or []) >= limit:
            out["blocked"].append(
                f"{self._label_for(src)} already has {limit} doors, which is "
                f"the engine's maximum per map.")
        return leg

    def link_doors(self, at, to, enter, facing="down", back_at=None,
                   back_enter=None, back_facing="down", two_way=True,
                   note=None, revision=None) -> dict:
        """Create a door, and its return leg, as ONE undoable transaction.

        ACROSS BOTH MAPS, IN ONE STEP. A pair created as two edits can be half
        undone, which leaves a door into a room with no way out and an undo
        history that looks like it worked. The closures below mutate both
        documents and the single history entry reverts both.
        """
        self.require_revision(revision)
        plan = self.door_preview(at, to, enter, facing, back_at, back_enter,
                                 back_facing, two_way)
        if plan["blocked"]:
            raise SessionError("; ".join(plan["blocked"]))

        here = self.doc.name
        forward = {"at": [int(at[0]), int(at[1])], "to": to,
                   "enter": [int(enter[0]), int(enter[1])], "facing": facing}
        if note:
            forward["note"] = str(note)
        legs = [(here, forward)]
        if two_way:
            b_at = list(back_at) if back_at else list(forward["enter"])
            b_enter = list(back_enter) if back_enter else list(forward["at"])
            back = {"at": [int(b_at[0]), int(b_at[1])], "to": here,
                    "enter": [int(b_enter[0]), int(b_enter[1])],
                    "facing": back_facing}
            if note:
                back["note"] = f"{note} (return)"
            legs.append((to, back))

        docs = [(self.document_for(mapname), copy.deepcopy(record))
                for mapname, record in legs]
        before = [(d, copy.deepcopy(d.map.get("transitions") or []))
                  for d, _ in docs]

        def apply():
            for d, record in docs:
                d.map.setdefault("transitions", []).append(
                    copy.deepcopy(record))

        def revert():
            for d, was in before:
                d.map["transitions"] = copy.deepcopy(was)

        label = (f"link {self._label_for(here)} to {self._label_for(to)}"
                 + ("" if two_way else " (one way)"))
        self.history.push(document.Edit("link", label, apply, revert, (),
                                       "hand", scope=here))
        self._result = None
        self._touch()
        self.last_message = (
            f"{'paired door' if two_way else 'ONE-WAY door'}: "
            f"({forward['at'][0]},{forward['at'][1]}) in "
            f"{self._label_for(here)} arrives at "
            f"({forward['enter'][0]},{forward['enter'][1]}) in "
            f"{self._label_for(to)}"
            + (f", and back" if two_way else ", with no way back")
            + ". Undo takes the whole pair.")
        return {"ok": True, "two_way": bool(two_way), "legs": len(legs),
                "forward": forward,
                "back": legs[1][1] if two_way else None,
                "warnings": plan["warnings"], "notes": plan["notes"],
                "message": self.last_message}

    def unlink_door(self, index, both=True, revision=None) -> dict:
        """Remove a door, and its return leg when it has one, as ONE step."""
        self.require_revision(revision)
        here = self.doc.name
        trans = list(self.doc.map.get("transitions") or [])
        if not (0 <= int(index) < len(trans)):
            raise SessionError(
                f"{here} has {len(trans)} door(s); there is no #{index}")
        tr = trans[int(index)]
        pair = self._paired_index(here, tr) if both else None
        targets = [(self.doc, int(index))]
        if pair is not None:
            targets.append((self.document_for(tr["to"]), pair["index"]))

        before = [(d, copy.deepcopy(d.map.get("transitions") or []))
                  for d, _ in targets]

        def apply():
            # HIGHEST INDEX FIRST within each document, so removing one does
            # not shift the other. Here there is at most one per document, but
            # the rule is cheap and the bug it prevents is not.
            for d, i in sorted(targets, key=lambda p: -p[1]):
                d.map["transitions"] = [
                    x for j, x in enumerate(d.map.get("transitions") or [])
                    if j != i]

        def revert():
            for d, was in before:
                d.map["transitions"] = copy.deepcopy(was)

        label = (f"remove the door between {self._label_for(here)} and "
                 f"{self._label_for(tr.get('to'))}")
        self.history.push(document.Edit("link", label, apply, revert, (),
                                       "hand", scope=here))
        self._result = None
        self._touch()
        self.last_message = (
            f"removed {len(targets)} door(s): "
            + ("the pair, both ends" if len(targets) == 2
               else "this end only -- the other direction, if any, is "
                    "untouched"))
        return {"ok": True, "removed": len(targets),
                "message": self.last_message}

    def npc_obstruction(self) -> list:
        """Required routes that the TERRAIN allows and a CHARACTER blocks.

        THE ROUTE CHECK IS TERRAIN-ONLY, and says so everywhere -- but that
        left a real hole: a solid character standing in a one-tile gap on a
        required path makes it unwalkable in play, and nothing reported it.
        Found by putting a character on the fixture's bridge, which is the
        single-cell crossing the whole Watermill route set depends on, and
        watching every check pass.

        So: flood twice. Once over terrain, once with solid characters treated
        as walls. A route that is reachable in the first and not the second is
        blocked BY A CHARACTER, and the difference names which.

        STATIC AND UNCERTAIN ARE DISTINGUISHED, because they are different
        problems. A `still` or `anim` character is where it is and always will
        be. A `pace_h` or `pace_v` character MOVES -- it may be blocking now
        and clear a moment later, and this analysis cannot say which, so it
        says that rather than guessing.
        """
        result = self.validate()
        out = []
        for name in sorted(self.by_name):
            m = self.live(name)
            grid = result["grids"].get(name) or []
            if not grid:
                continue
            solids, movers = {}, set()
            for i, n in enumerate(m.get("npcs") or []):
                if "solid" not in (n.get("flags") or []):
                    continue
                cell = tuple(n.get("at") or ())
                if len(cell) != 2:
                    continue
                solids[cell] = {"name": n.get("name", f"character {i}"),
                                "index": i,
                                "behaviour": n.get("behaviour", "still")}
                if n.get("behaviour") in ("pace_h", "pace_v"):
                    movers.add(cell)
            if not solids:
                continue
            try:
                declared = routes.declared_routes(m)
                marks = periods.landmarks(m)
            except Exception:
                continue
            for r in declared:
                if r.get("requirement") != "required":
                    continue
                try:
                    starts = routes.resolve_from(r["from"], m,
                                                 self.merged_maps())
                    goals = routes.resolve_to(r["to"], m, marks)
                except Exception:
                    continue
                for slabel, start in starts:
                    free = routes.reachable_from(self.tileset, grid, start)
                    held = routes.reachable_from(self.tileset, grid, start,
                                                 blocked=set(solids))
                    for glabel, goal in goals:
                        if goal not in free or goal in held:
                            continue
                        # Which characters are on the terrain-only path? Those
                        # are the ones worth naming; a character elsewhere on
                        # the map is not what broke it.
                        path = routes.path_between(self.tileset, grid, start,
                                                   goal)
                        on_path = [solids[c] for c in map(tuple, path)
                                   if c in solids]
                        culprits = on_path or list(solids.values())
                        uncertain = any(c["behaviour"] in ("pace_h", "pace_v")
                                        for c in culprits)
                        out.append({
                            "map": name,
                            "route": r["_index"],
                            "from": slabel, "to": glabel,
                            "from_cell": list(start), "to_cell": list(goal),
                            "blocked_by": culprits,
                            "certainty": "uncertain" if uncertain else "static",
                            "terrain_only": True,
                            "what": (
                                f"{', '.join(c['name'] for c in culprits)} "
                                f"stand{'s' if len(culprits) == 1 else ''} in "
                                f"the way of a required path from {slabel} to "
                                f"{glabel}. The TERRAIN is walkable -- it is "
                                f"the character that blocks it."),
                            "note": (
                                "At least one of them PACES, so whether it is "
                                "blocking depends on when the player arrives. "
                                "Studio cannot say; it says so."
                                if uncertain else
                                "They do not move, so this is blocked every "
                                "time."),
                        })
        return out

    # ======================================== MAP-5-R1: the live simulator ==
    #
    # A STUDIO PREVIEW, AND NOT AN ENGINE. Everything below is read from the
    # LIVE documents -- unsaved art, new interiors, doors made a moment ago,
    # draft dialogue, planning markers -- so a designer can walk what they have
    # just drawn without saving, exporting, compiling or owning an engine
    # checkout. Mesen remains the production qualification path and the export
    # gates are untouched; this answers a different question ("does it play?")
    # from the one the export answers ("will the engine accept it?").
    #
    # NOTHING HERE MUTATES ANYTHING. These are readers.

    #: Where a per-map music assignment lives, as editor metadata.
    MUSIC_KEY = "music"

    def playtest_snapshot(self) -> dict:
        """Every live map, in one consistent object, for the simulator.

        ONE SNAPSHOT, TAKEN AT ONCE. A simulator that fetched each map as the
        player reached it would walk from a map as it is now into a map as it
        was ten edits ago. The revision of every document is included so the
        page can tell that its snapshot has gone stale.
        """
        maps = {}
        for listed in self.maps:
            name = listed["name"]
            m = self.live(name) or listed
            meta = periods.editor_meta(m)
            doc = self.docs.get(name)
            maps[name] = {
                "name": name,
                "display_name": meta.get("display_name") or name,
                "id": m.get("id"),
                "period": periods.period_of(m),
                "kind": meta.get("kind"),
                "width": m["width"], "height": m["height"],
                "palette": m.get("palette", 0),
                "rows": list(m["rows"]),
                "legend": dict(m.get("legend") or {}),
                "spawn": list(m["spawn"]) if m.get("spawn") else None,
                "init_view": list(m.get("init_view") or [0, 0]),
                "transitions": [dict(tr) for tr in m.get("transitions") or []],
                # EVERY AUTHORED FIELD, because the simulator reproduces
                # behaviour and solidity from them.
                "npcs": [dict(n) for n in m.get("npcs") or []],
                "landmarks": {k: list(v)
                              for k, v in periods.landmarks(m).items()},
                "markers": plans_mod.plans_of(m),
                "dialogue": plans_mod.dialogue_of(m),
                "music": meta.get(self.MUSIC_KEY),
                "revision": doc.revision if doc else document.revision(m),
                "unsaved": bool(doc.dirty) if doc else False,
            }
        mts = {}
        for i, mt in enumerate(self.tileset.get("metatiles") or []):
            mts[mt["name"]] = {
                "index": i,
                "collision": mt.get("collision"),
                "terrain": mt.get("terrain"),
                "palette": mt.get("palette", 0),
                "tiles": list(mt.get("tiles") or []),
                "walkable": validate.collision_of(mt) in validate.WALKABLE,
            }
        return {
            "project": pathlib.Path(self.root).name,
            "open_map": self.doc.name,
            "maps": maps,
            "metatiles": mts,
            "tileset": self.tileset.get("name"),
            "sprite_sets": [s["name"] for s in self.sprite_sets()],
            "pins": {n: [list(c) for c in periods.editor_meta(
                         self.live(n) or {}).get("pins", [])]
                     for n in self.by_name},
            # WHAT THE SIMULATOR IS, said in the payload so the page cannot
            # forget to say it.
            "preview": True,
            "preview_note": (
                "STUDIO PREVIEW. This is a browser simulation of the live "
                "project, not the NES engine: it needs no engine checkout, "
                "compiler, ROM or emulator, and it enforces no graphics, "
                "bank, sprite or scanline budget. The export gates are "
                "unchanged and Mesen remains the production qualification "
                "path."),
            "differences": self.SIMULATION_DIFFERENCES,
        }

    #: WHERE THE SIMULATION IS KNOWN TO DIFFER FROM THE ENGINE. Written down
    #: rather than discovered, because a preview that quietly behaves better
    #: than the machine is worse than no preview.
    SIMULATION_DIFFERENCES = [
        "Movement is free pixel motion on a 16-pixel grid driven by elapsed "
        "time. The engine moves one pixel per NTSC frame; the simulator "
        "matches that rate but not the engine's exact frame boundaries.",
        "No sprite, scanline, bank or CHR budget is enforced here. A map that "
        "walks perfectly in this preview can still be refused by the export, "
        "and the export is the authority.",
        "NPC pacing is simulated from the authored behaviour. The engine's "
        "own timing, activation window and tier-2 deactivation are not "
        "reproduced, so a pacing character may be somewhere slightly "
        "different at any instant.",
        "Dialogue is a Studio preview of a DRAFT. The engine has no dialogue "
        "interpreter at all, so nothing shown in a dialogue box here will "
        "appear in a ROM built today.",
        "Chests, searchable objects, triggers and encounter areas are "
        "previews of planning markers. The engine has no runtime for any of "
        "them; their effects here are temporary and exist only in this run.",
        "Music is a local preview only. No audio is compiled into a ROM by "
        "anything in this toolkit.",
        "The camera clamps and centres like the engine's, but the engine "
        "renders in aligned regions and streams columns; the simulator draws "
        "the whole visible area each frame.",
        "THE FIRST D-PAD PRESS AFTER A SCENE LOAD IS ABSORBED BY THE ENGINE "
        "-- measured in Mesen, and the reason the ROM harness presses twice. "
        "The simulator does not absorb it, so the first step after entering a "
        "map happens here and would not happen there.",
        "Every character on a map is drawn and paced here. The engine keeps "
        "only NPC_MAX_ACTIVE of them active at once and will not place more "
        "than NPC_SCANLINE_NPCS on a scanline, so a crowded map looks busier "
        "in this preview than on the machine.",
    ]

    def playtest_starts(self, at=None) -> dict:
        """Where a run may begin, and why each option is or is not available.

        THE AUTHORED START IS NEVER CHANGED BY ANY OF THIS. A map with no
        start, or one standing in a wall, is a perfectly ordinary thing to
        want to walk around -- so the simulator offers a walkable cell
        instead, and says that is what it is doing.
        """
        name = self.doc.name
        m = self.live(name)
        result = self.validate()
        grid = result["grids"].get(name) or []
        ts = self.tileset

        def walkable(x, y):
            if not grid or not (0 <= y < len(grid) and 0 <= x < len(grid[y])):
                return False
            return validate.collision_of(ts["metatiles"][grid[y][x]]) \
                in validate.WALKABLE

        blockers = {tuple(n["at"]) for n in (m.get("npcs") or [])
                    if "solid" in (n.get("flags") or []) and n.get("at")}
        options = []
        spawn = m.get("spawn")
        if spawn:
            ok = walkable(*spawn) and tuple(spawn) not in blockers
            options.append({
                "kind": "spawn", "cell": list(spawn), "available": ok,
                "label": f"the authored start ({spawn[0]},{spawn[1]})",
                "why": ("" if ok else
                        "that square is not somewhere the player can stand, "
                        "so a run from it would begin stuck. The authored "
                        "start is NOT changed by picking another square."),
            })
        else:
            options.append({
                "kind": "spawn", "cell": None, "available": False,
                "label": "the authored start",
                "why": ("this map has none yet. Pick a square to walk from "
                        "instead -- that does not assign one."),
            })
        if at:
            cell = [int(at[0]), int(at[1])]
            ok = walkable(*cell) and tuple(cell) not in blockers
            options.append({
                "kind": "picked", "cell": cell, "available": ok,
                "label": f"the square you picked ({cell[0]},{cell[1]})",
                "why": "" if ok else "the player cannot stand there",
            })
        # ANY walkable square, so "no start" never means "no playtest".
        first = next(((x, y) for y in range(m["height"])
                      for x in range(m["width"])
                      if walkable(x, y) and (x, y) not in blockers), None)
        options.append({
            "kind": "any", "cell": list(first) if first else None,
            "available": first is not None,
            "label": (f"the first walkable square "
                      f"({first[0]},{first[1]})" if first else
                      "a walkable square"),
            "why": ("" if first else
                    "there is no square on this map the player could stand "
                    "on at all -- every one of them is solid or water. Paint "
                    "somewhere walkable first."),
        })
        return {
            "map": name,
            "label": self._label_for(name),
            "options": options,
            "connected": [{"name": o["to"], "label": o["to_label"],
                           "enter": o["enter"], "exists": o["to_exists"]}
                          for o in self.connections(name)["outbound"]],
            "any_available": any(o["available"] for o in options),
            "note": ("Starting somewhere else never assigns a starting "
                     "position. The authored start is only changed by the "
                     "Set Starting Position tool."),
        }

    def set_music(self, path, map_name=None, revision=None) -> dict:
        """Assign a local music file to a map, AS EDITOR METADATA.

        THE FILE IS NOT TOUCHED, not copied, not converted and not compiled.
        Nothing in this toolkit puts audio in a ROM; this is a preview
        assignment and the project file says so.
        """
        self.require_revision(revision)
        target = map_name or self.doc.name
        if target != self.doc.name:
            raise SessionError(
                f"music is assigned to the open map; {target!r} is not open")
        value = str(path or "").strip() or None
        if value and not value.lower().endswith((".wav", ".mp3", ".ogg")):
            raise SessionError(
                "a preview track must be a .wav, .mp3 or .ogg file. This is "
                "Studio preview audio only -- no audio is compiled into a ROM "
                "by anything in this toolkit.")

        def mutate(meta):
            if value:
                meta[self.MUSIC_KEY] = value
                meta["$music_note"] = (
                    "EDITOR-ONLY. A local file Studio plays while you "
                    "playtest. It is never read by the compiler and no audio "
                    "ships in a ROM.")
            else:
                meta.pop(self.MUSIC_KEY, None)
                meta.pop("$music_note", None)
        self._write_editor(mutate,
                           f"set the preview music for {target}"
                           if value else
                           f"clear the preview music for {target}")
        self.last_message = (
            f"preview music for {target}: {value}" if value else
            f"preview music cleared for {target}")
        self.last_message += (" -- Studio plays it while you playtest; it is "
                              "not compiled into anything.")
        return {"ok": True, "map": target, "music": value,
                "playable_in_rom": False, "message": self.last_message}

    # ====================================== MAP-5: intent the engine cannot run ==
    #
    # Dialogue, chests, searchables, triggers and encounter areas have NO
    # RUNTIME CONSUMER at 81436ee -- traced field by field in
    # docs/MAP5_CAPABILITY_TRACE.md. They are recorded as editor metadata,
    # labelled, never emitted, and counted at export so nothing is dropped
    # quietly. See nesmap/plans.py for why that is the chosen answer.

    def planning(self) -> dict:
        """Planning markers and dialogue drafts on the open map."""
        m = self.doc.map
        return {
            "map": self.doc.name,
            "markers": plans_mod.plans_of(m),
            "dialogue": plans_mod.dialogue_of(m),
            "kinds": {k: {"what": what, "engine_dependency": dep}
                      for k, (what, dep) in plans_mod.MARKER_KINDS.items()},
            "dialogue_limits": {
                "max_chars": plans_mod.DIALOGUE_MAX_CHARS,
                "max_per_line": plans_mod.DIALOGUE_MAX_LINE,
                "whose": ("Studio's, not the engine's. The engine declares no "
                          "dialogue limits because it has no dialogue "
                          "system."),
            },
            "playable": False,
            "note": ("None of this is exported or runnable. It is kept so the "
                     "intent survives, and reported at export so it is never "
                     "dropped silently."),
        }

    # ================================================ MAP-6: proposals ======
    #
    # THE WORKFLOW, AND WHY IT IS SHAPED LIKE THIS. A designer selects part of
    # a map, Studio writes a BRIEF describing it, the designer gives that to
    # whatever assistant they like, and the reply comes back as a file or a
    # paste. Nothing in Studio talks to a provider: there is no account, no
    # key, no upload and no network call anywhere in this path, and sharing the
    # brief is something the designer does by hand.
    #
    # WHAT ARRIVES IS DATA, AND IT IS RESOLVED HERE. The reply names this
    # project's own brushes and building presets -- never a metatile, never a
    # legend character -- and `proposal.plan` runs each operation through the
    # same terrain and building code a designer's own gesture goes through.
    # Everything the plan says is computed against the live document, including
    # unsaved work, and it is recomputed from that baseline every time the
    # designer changes their mind about one operation.
    #
    # NOTHING IS WRITTEN UNTIL APPLY, and apply re-checks everything the
    # preview was computed from -- inside the mutation, under the same lock --
    # because a plan the designer approved five minutes ago is a plan about a
    # map that may have moved.

    PROPOSAL_KEY = "proposal"

    def proposal_context(self, selection=None, brief_salt=""):
        """Everything a proposal is resolved against, for the OPEN map."""
        authored = copy.deepcopy(self.doc.map)
        sel = selection if selection is not None else self.selection
        if sel is not None:
            sel = tuple(int(v) for v in sel)
            x0, y0, x1, y1 = sel
            for v, hi, what in ((min(x0, x1), self.doc.width, "x"),
                                (min(y0, y1), self.doc.height, "y")):
                if v < 0:
                    raise SessionError(
                        f"a selection cannot start at {v} on {what}")
            if max(x0, x1) >= self.doc.width or max(y0, y1) >= self.doc.height:
                raise SessionError(
                    f"that selection runs past the edge of a "
                    f"{self.doc.width}x{self.doc.height} map")
        region = (0, 0, max(0, self.doc.width - 1), max(0, self.doc.height - 1))
        if sel:
            region = (min(sel[0], sel[2]), min(sel[1], sel[3]),
                      max(sel[0], sel[2]), max(sel[1], sel[3]))
        ctx = proposal.Context(
            authored=authored,
            tileset=self.tileset,
            rules=self.rules,
            presets=self.presets,
            pins=self.pins(),
            selection=sel,
            protections=self._proposal_protections(),
            brief_id=proposal.brief_id(self.doc.name, self.doc.revision,
                                       region, brief_salt),
            map_names=tuple(self.by_name),
            limits=self.limits,
            bank_bytes=self.bank_bytes,
        )
        return ctx

    def _proposal_protections(self) -> dict:
        """Every square a proposal must leave alone, with its reason.

        Gathered from the live project rather than from a list kept here, so a
        character moved a moment ago is protected where they are now.
        """
        m = self.doc.map
        out = {"spawn": [], "npcs": [], "doors": [], "arrivals": [],
               "landmarks": [], "markers": [],
               "protected_names": sorted(self.rules.protected)
                                  if self.rules else []}
        if m.get("spawn"):
            out["spawn"].append({"at": list(m["spawn"]),
                                 "what": "the player's starting position"})
        for n in m.get("npcs") or []:
            if n.get("at"):
                out["npcs"].append({
                    "at": list(n["at"]),
                    "what": f"{n.get('name') or 'a character'} stands here"})
        for tr in m.get("transitions") or []:
            if tr.get("at"):
                out["doors"].append({
                    "at": list(tr["at"]),
                    "what": f"a door to {tr.get('to')!r} is on this square"})
        for e in routes.entrances(self.doc.name, self._authored_maps()):
            out["arrivals"].append({
                "at": list(e["cell"]),
                "what": f"players arrive here from {e['from_map']}"})
        for lid, at in sorted(periods.landmarks(m).items()):
            out["landmarks"].append({"at": list(at),
                                     "what": f"the landmark {lid!r}"})
        for mk in plans_mod.plans_of(m):
            if mk.get("at"):
                out["markers"].append({
                    "at": list(mk["at"]),
                    "what": f"a planned {mk.get('kind')} is here"})
        return out

    def proposal_brief(self, selection=None, ask="") -> dict:
        """The brief, the prompt and the schema -- everything to hand over.

        READ BEFORE IT LEAVES. The designer sees exactly this, and nothing
        sends it anywhere: the browser offers it as a download and as text to
        copy, and that is the whole of the sharing mechanism.
        """
        ctx = self.proposal_context(selection)
        the_brief = proposal.brief(ctx, ask=ask)
        return {
            "brief": the_brief,
            "prompt": proposal.prompt(the_brief, ask),
            "schema": proposal.schema(),
            "filename": f"{self.doc.name}-brief.json",
            "brief_id": ctx.brief_id,
            "base_revision": ctx.revision,
            "selection": list(ctx.region()),
            "whole_map": ctx.selection is None,
            "privacy_note": (
                "Nothing here names a file, a folder, an account or another "
                "map. Studio does not send it anywhere -- you do, by hand, to "
                "whichever assistant you like."),
        }

    def import_proposal(self, text=None, path=None, selection=None) -> dict:
        """Read a version-2 proposal from pasted text or a local file.

        ONE VALIDATION PATH for both, because two would eventually disagree and
        the file one is the one an attacker would reach for.
        """
        if (text is None) == (path is None):
            raise SessionError("give either pasted text or a file, not both")
        if path is not None:
            p = pathlib.Path(path)
            if not p.is_file():
                raise SessionError(f"there is no file at {p}")
            size = p.stat().st_size
            if size > proposal.LIMITS["max_bytes"]:
                raise SessionError(
                    f"that file is {size} bytes; the limit is "
                    f"{proposal.LIMITS['max_bytes']}")
            raw = p.read_bytes()
        else:
            raw = text
        try:
            prop = proposal.parse(raw)
        except proposal.ProposalError as exc:
            raise SessionError(str(exc)) from None
        if prop["map"] != self.doc.name:
            raise SessionError(
                f"that proposal is for the map {prop['map']!r}; the open map "
                f"is {self.doc.name!r}. Open that map and import it there")
        ctx = self.proposal_context(selection)
        if prop["brief_id"] and prop["brief_id"] != ctx.brief_id:
            # NOT FATAL, and said rather than ignored: the brief was issued for
            # a particular revision and region, and the map has moved since.
            prop["_brief_mismatch"] = (
                f"this reply echoes brief {prop['brief_id']}, and the current "
                f"selection and revision would issue {ctx.brief_id}. The map "
                f"or the selection has changed since the brief was made")
        self.pending_semantic = {
            "proposal": prop,
            "selection": list(ctx.selection) if ctx.selection else None,
            "enabled": [op["id"] for op in prop["operations"]],
            "excluded": [],
            "source": "file" if path is not None else "paste",
            "imported_against": ctx.revision,
        }
        return self.proposal_plan()

    def proposal_choose(self, enabled=None, excluded=None) -> dict:
        """Change which operations and squares are in, and replan.

        The whole plan is recomputed from the baseline -- see `proposal.plan`.
        """
        if not self.pending_semantic:
            raise SessionError("no proposal has been imported")
        if enabled is not None:
            known = {op["id"] for op in
                     self.pending_semantic["proposal"]["operations"]}
            unknown = sorted(set(map(str, enabled)) - known)
            if unknown:
                raise SessionError(
                    f"this proposal has no operation(s) {', '.join(unknown)}")
            self.pending_semantic["enabled"] = sorted(set(map(str, enabled)))
        if excluded is not None:
            self.pending_semantic["excluded"] = [
                [int(x), int(y)] for x, y in excluded]
        return self.proposal_plan()

    def proposal_discard(self) -> dict:
        had = bool(self.pending_semantic)
        self.pending_semantic = None
        return {"discarded": had,
                "note": ("Nothing was written at any point: importing and "
                         "previewing a proposal does not touch the document, "
                         "its history or any file.")}

    def proposal_plan(self) -> dict:
        """The current plan, with findings before and after.

        PURE. It is called after every change of mind, and it may not leave a
        trace in the document, the history or the saved files.
        """
        if not self.pending_semantic:
            return None
        state = self.pending_semantic
        ctx = self.proposal_context(state["selection"])
        out = proposal.plan(ctx, state["proposal"],
                            enabled=state["enabled"],
                            excluded=state["excluded"])
        out["source"] = state["source"]
        #: THE REVISION THIS PREVIEW IS ABOUT. The page sends it back with
        #: Apply, so "the map moved between the preview and Apply" is a thing
        #: the service can check rather than a thing the page has to remember.
        out["expect_revision"] = self.doc.revision
        out["brief_mismatch"] = state["proposal"].get("_brief_mismatch", "")
        out["staleness"] = self._proposal_staleness(state)
        out["findings"] = self._proposal_findings(out)
        out["capacity"] = self._proposal_capacity(out)
        out["selection_note"] = (
            "every square below is inside the selection"
            if not out["outside_selection"] else
            "some squares fall OUTSIDE the selection and were held back")
        return out

    def _proposal_staleness(self, state) -> dict:
        """Is this plan still about the map in front of us?"""
        prop = state["proposal"]
        if prop["map"] != self.doc.name:
            return {"state": "wrong_map", "stale": True,
                    "message": (f"the proposal is for {prop['map']!r}; the "
                                f"open map is {self.doc.name!r}")}
        if prop["base_revision"] != self.doc.revision:
            return {
                "state": "stale", "stale": True,
                "base_revision": prop["base_revision"],
                "current_revision": self.doc.revision,
                "message": (
                    f"STALE. This proposal was written against revision "
                    f"{prop['base_revision']} of {self.doc.name!r}, and the "
                    f"map is now at {self.doc.revision}. Something has been "
                    f"edited since -- possibly in another tab. Studio will "
                    f"not apply it: take a fresh brief, or re-import the "
                    f"reply against the map as it is now and look at the "
                    f"differences"),
            }
        return {"state": "current", "stale": False,
                "message": f"current against revision {self.doc.revision}"}

    def _proposal_findings(self, plan_out) -> dict:
        """What the project's own checks say before and after, told apart.

        THE SAME VALIDATOR, over the same map set, with the proposed rows
        substituted in. An existing problem must not be reported as something
        the proposal caused, and a problem the proposal causes must not hide
        among the existing ones.
        """
        before = {f["code"]: f for f in self.findings()}
        merged = []
        for m in self.merged_maps():
            if m.get("name") == self.doc.name:
                m = dict(m)
                m["rows"] = list(plan_out["rows_after"])
                m["legend"] = dict(plan_out["legend_after"])
            merged.append(m)
        after_result = validate.validate_set(
            merged, self.tileset, self.limits, self.bank_bytes,
            tiles=self.tiles)
        after = [f.as_dict() for f in after_result["findings"]]
        key = lambda f: (f["code"], f.get("map"), str(f.get("cell")))   # noqa
        before_keys = {key(f) for f in self.findings()}
        after_keys = {key(f) for f in after}
        return {
            "before_count": len(before_keys),
            "after_count": len(after_keys),
            "new": [f for f in after if key(f) not in before_keys],
            "fixed": [f for f in self.findings() if key(f) not in after_keys],
            "unchanged_count": len(before_keys & after_keys),
            "note": ("The same validator, over the same set, with the proposed "
                     "squares substituted in. Problems that were already there "
                     "are listed as unchanged, not as something this proposal "
                     "did."),
        }

    def _proposal_capacity(self, plan_out) -> dict:
        """What it costs. A repaint costs nothing; a new legend entry does."""
        after = dict(self.doc.map)
        after["rows"] = list(plan_out["rows_after"])
        after["legend"] = dict(plan_out["legend_after"])
        return {
            "before": capacity.map_encoded_bytes(self.doc.map),
            "after": capacity.map_encoded_bytes(after),
            "legend_added": plan_out.get("legend_added") or {},
            "note": ("Tile data is width x height whatever is painted, so a "
                     "repaint costs nothing. A map tile this project had not "
                     "used before costs artwork, which the capacity panel "
                     "accounts for separately."),
        }

    def apply_proposal_plan(self, enabled=None, excluded=None,
                            expect_revision=None, revision=None) -> dict:
        """Apply exactly the reviewed subset, as ONE undoable transaction.

        EVERYTHING IS RE-CHECKED HERE, inside the mutation. The preview the
        designer approved was computed against a map, a rule set, a tileset and
        a selection; if any of those has moved, this refuses and offers a fresh
        preview rather than forcing a plan nobody reviewed through.
        """
        self.require_revision(revision)
        if not self.pending_semantic:
            raise SessionError("no proposal has been imported")
        state = self.pending_semantic
        if enabled is not None or excluded is not None:
            self.proposal_choose(enabled, excluded)
            state = self.pending_semantic
        if expect_revision and expect_revision != self.doc.revision:
            raise SessionError(
                f"the map moved between the preview and Apply: you reviewed "
                f"revision {expect_revision} and it is now "
                f"{self.doc.revision}. Nothing was changed -- look at the "
                f"fresh preview before applying")
        st = self._proposal_staleness(state)
        if st["stale"]:
            raise SessionError(st["message"])

        plan_out = self.proposal_plan()
        if not plan_out["applicable"]:
            if plan_out["blocked"]:
                raise SessionError(
                    "this proposal cannot be applied: "
                    + "; ".join(f"{b['id']}: {'; '.join(b['why'])}"
                                for b in plan_out["blocked"][:3]))
            raise SessionError(
                "nothing in this proposal would change anything on this map")
        if not plan_out["changed"]:
            return {"applied": False, "changed": 0,
                    "message": "nothing to change"}

        before_revision = self.doc.revision
        label = (f"proposal: {len(plan_out['enabled'])} operation(s), "
                 f"{plan_out['changed']} cell(s)")
        applied = self.doc.apply_result(
            rows=list(plan_out["rows_after"]),
            legend=dict(plan_out["legend_after"]),
            label=label, source="proposal")
        if not applied:
            # EMPTY CHANGES CREATE NO HISTORY, which is `apply_result`'s own
            # contract: it returns False when the result equals the original.
            return {"applied": False, "changed": 0,
                    "message": "nothing to change"}
        if plan_out.get("legend_added"):
            self.legend_dirty.add(self.doc.name)
        self.pending_semantic = None
        self._result = None
        self._touch()
        self.last_message = (
            f"{label}; one undo takes all of it back. Nothing was saved or "
            f"exported.")
        return {
            "applied": True,
            "changed": plan_out["changed"],
            "operations": plan_out["enabled"],
            "revision_before": before_revision,
            "revision_after": self.doc.revision,
            "message": self.last_message,
            "cells": plan_out["cells"],
            "note": ("Applied as one transaction. Save Project and Export "
                     "playable are still explicit, and the export gates are "
                     "unchanged."),
        }

    def _write_editor(self, mutate, label):
        """Edit the map's `$editor` block reversibly."""
        meta = copy.deepcopy(periods.editor_meta(self.doc.map))
        mutate(meta)
        self.doc.set_field(periods.EDITOR_KEY, meta, source="hand",
                           label=label)
        self._result = None
        self._touch()
        return meta

    def add_marker(self, kind, at, label=None, properties=None,
                   revision=None) -> dict:
        """Pin a planning marker to a square. EDITOR METADATA, always."""
        self.require_revision(revision)
        if kind not in plans_mod.MARKER_KINDS:
            raise SessionError(
                f"{kind!r} is not a marker kind. Studio has: "
                f"{', '.join(sorted(plans_mod.MARKER_KINDS))}")
        cell = [int(at[0]), int(at[1])]
        if not gestures.in_bounds(self.doc.width, self.doc.height, *cell):
            raise SessionError(
                f"({cell[0]},{cell[1]}) is outside this "
                f"{self.doc.width}x{self.doc.height} map")
        existing = plans_mod.plans_of(self.doc.map)
        if any(list(pl.get("at") or []) == cell and pl.get("kind") == kind
               for pl in existing):
            raise SessionError(
                f"there is already a {kind} marker on "
                f"({cell[0]},{cell[1]})")
        record = {"kind": kind, "at": cell,
                  "label": str(label or kind),
                  "properties": dict(properties or {}),
                  "$unavailable": plans_mod.MARKER_KINDS[kind][1]}

        def mutate(meta):
            meta.setdefault(plans_mod.PLANS_KEY, []).append(record)
            meta["$note"] = ("EDITOR-ONLY METADATA. Nothing here reaches the "
                             "compiler or the engine.")
        self._write_editor(mutate, f"plan a {kind} at "
                                   f"({cell[0]},{cell[1]})")
        what, dep = plans_mod.MARKER_KINDS[kind]
        self.last_message = (
            f"{kind} planned at ({cell[0]},{cell[1]}). NOT PLAYABLE: {dep}")
        return {"ok": True, "marker": record, "playable": False,
                "engine_dependency": dep, "message": self.last_message}

    def remove_marker(self, at, kind=None, revision=None) -> dict:
        self.require_revision(revision)
        cell = [int(at[0]), int(at[1])]
        existing = plans_mod.plans_of(self.doc.map)
        keep = [pl for pl in existing
                if not (list(pl.get("at") or []) == cell
                        and (kind is None or pl.get("kind") == kind))]
        if len(keep) == len(existing):
            raise SessionError(f"no marker at ({cell[0]},{cell[1]})")
        removed = len(existing) - len(keep)

        def mutate(meta):
            meta[plans_mod.PLANS_KEY] = keep
        self._write_editor(mutate, f"remove a marker at "
                                   f"({cell[0]},{cell[1]})")
        self.last_message = f"removed {removed} marker(s)"
        return {"ok": True, "removed": removed, "message": self.last_message}

    def set_dialogue_draft(self, interact, line, speaker=None,
                           revision=None) -> dict:
        """Keep a line of dialogue AS A DRAFT. It is not exported and not
        displayed, because this engine has no dialogue interpreter."""
        self.require_revision(revision)
        key = str(int(interact))
        if int(interact) == 0:
            raise SessionError(
                "interaction id 0 means 'no reference', so a line attached to "
                "it would never be reached even if dialogue existed. Give the "
                "character an id first.")
        problems = plans_mod.check_dialogue(line)
        if problems:
            raise SessionError("; ".join(problems))
        who = [n.get("name") for n in (self.doc.map.get("npcs") or [])
               if n.get("interact") == int(interact)]
        record = {"line": str(line), "speaker": speaker or (who[0] if who
                                                            else None),
                  "$unavailable": ("There is no dialogue interpreter in this "
                                   "engine. The interaction id IS published "
                                   "when the player presses A, and nothing "
                                   "reads it further -- so this line is a "
                                   "draft, not something a player will see.")}

        def mutate(meta):
            meta.setdefault(plans_mod.DIALOGUE_KEY, {})[key] = record
            meta["$note"] = ("EDITOR-ONLY METADATA. Nothing here reaches the "
                             "compiler or the engine.")
        self._write_editor(mutate, f"draft dialogue for interaction {key}")
        self.last_message = (
            f"draft saved for interaction {key}"
            + (f" ({record['speaker']})" if record["speaker"] else "")
            + ". IT WILL NOT APPEAR IN THE GAME: this engine publishes the "
              "interaction id and has nothing that displays text for it.")
        return {"ok": True, "interact": int(interact), "draft": record,
                "playable": False, "message": self.last_message}

    def clear_dialogue_draft(self, interact, revision=None) -> dict:
        self.require_revision(revision)
        key = str(int(interact))
        if key not in plans_mod.dialogue_of(self.doc.map):
            raise SessionError(f"there is no draft for interaction {key}")

        def mutate(meta):
            meta.get(plans_mod.DIALOGUE_KEY, {}).pop(key, None)
        self._write_editor(mutate, f"remove the draft for interaction {key}")
        self.last_message = f"removed the draft for interaction {key}"
        return {"ok": True, "message": self.last_message}

    def unresolved_intent(self) -> dict:
        """Everything the project intends that the engine cannot run."""
        return plans_mod.unresolved(self.merged_maps())

    # ============================================== the starting position ==

    def spawn_preview(self, at=None) -> dict:
        """What setting the start to `at` would mean. PURE.

        The square is named and judged BEFORE the click commits, for the same
        reason a character move is: this is the one gesture whose target can be
        refused outright, and an author is entitled to know that first.
        """
        current = self.doc.map.get("spawn")
        out = {"current": list(current) if current else None,
               "assigned": bool(current), "cell": None, "blocked": [],
               "warnings": []}
        if at is None:
            return out
        cell = [int(at[0]), int(at[1])]
        out["cell"] = cell
        if not gestures.in_bounds(self.doc.width, self.doc.height, *cell):
            out["blocked"].append(
                f"({cell[0]},{cell[1]}) is outside this "
                f"{self.doc.width}x{self.doc.height} map")
            return out
        mt = self.doc.metatile_at(*cell)
        if mt is None:
            out["blocked"].append(
                f"({cell[0]},{cell[1]}) does not resolve to a map tile, so "
                f"there is nothing to stand on")
            return out
        out["terrain"] = mt["name"]
        out["collision"] = mt.get("collision")
        out["walkable"] = validate.collision_of(mt) in validate.WALKABLE
        if not out["walkable"]:
            out["blocked"].append(
                f"{mt['name']} is {mt.get('collision')}, so the player would "
                f"start inside it and be unable to move. Paint this square "
                f"with something walkable first, or pick another.")
        for i, n in enumerate(self.doc.map.get("npcs") or []):
            if list(n.get("at") or []) == cell:
                out["warnings"].append(
                    f"{n.get('name', f'character {i}')} is standing here; the "
                    f"player would start on top of them")
        out["ok"] = not out["blocked"]
        return out

    def set_spawn(self, at, revision=None) -> dict:
        """Place or move the player's starting position. ONE undoable action.

        A REFUSAL CHANGES NOTHING -- the previous start, assigned or not, is
        exactly as it was.
        """
        self.require_revision(revision)
        plan = self.spawn_preview(at)
        if plan["blocked"]:
            raise SessionError("; ".join(plan["blocked"]))
        cell = plan["cell"]
        before = self.doc.map.get("spawn")
        if before and list(before) == cell:
            self.last_message = (f"the starting position is already at "
                                 f"({cell[0]},{cell[1]})")
            return {"ok": True, "changed": False, "spawn": list(cell),
                    "message": self.last_message}
        self.doc.set_field(
            "spawn", list(cell), source="hand",
            label=(f"set the starting position to ({cell[0]},{cell[1]})"
                   if not before else
                   f"move the starting position to ({cell[0]},{cell[1]})"))
        self._result = None
        self._touch()
        self.last_message = (
            f"the player starts at ({cell[0]},{cell[1]}) on "
            f"{plan.get('terrain')}"
            + (f" -- was ({before[0]},{before[1]})" if before else
               " -- it had none before"))
        return {"ok": True, "changed": True, "spawn": list(cell),
                "was": list(before) if before else None,
                "warnings": plan["warnings"], "message": self.last_message}

    def clear_spawn(self, revision=None) -> dict:
        """Unassign the starting position. NOT a coordinate -- an absence.

        Clearing it is a legitimate thing to do in Design Mode: a map being
        built may not have decided where the player arrives. It makes the
        project unexportable, which is reported rather than prevented.
        """
        self.require_revision(revision)
        before = self.doc.map.get("spawn")
        if not before:
            self.last_message = "there is no starting position to clear"
            return {"ok": True, "changed": False, "spawn": None,
                    "message": self.last_message}
        self.doc.clear_field("spawn", source="hand",
                             label="clear the starting position")
        self._result = None
        self._touch()
        self.last_message = (
            f"the starting position is unassigned -- it was "
            f"({before[0]},{before[1]}). This project cannot be exported until "
            f"one is set.")
        return {"ok": True, "changed": True, "spawn": None,
                "was": list(before), "message": self.last_message}

    # ===================================================== the characters ==

    def npcs(self) -> list:
        """Every character on the open map, with its index and its own fields.

        The INDEX is the identity the engine uses -- `interact` ids and any
        index-based reference depend on the order -- so it is reported and
        never inferred from the display name.
        """
        out = []
        for i, n in enumerate(self.doc.map.get("npcs") or []):
            at = n.get("at") or [None, None]
            mt = (self.doc.metatile_at(*at)
                  if at[0] is not None and gestures.in_bounds(
                      self.doc.width, self.doc.height, *at) else None)
            walkable = None
            if mt is not None:
                try:
                    walkable = validate.collision_of(mt) in validate.WALKABLE
                except KeyError:
                    walkable = None
            out.append({
                "index": i,
                "name": n.get("name"),
                "at": list(at) if at[0] is not None else None,
                "facing": n.get("facing"),
                "behaviour": n.get("behaviour"),
                "interact": n.get("interact"),
                "flags": list(n.get("flags") or []),
                "terrain": mt.get("name") if mt else None,
                "walkable": walkable,
                "inside_map": at[0] is not None and gestures.in_bounds(
                    self.doc.width, self.doc.height, *at),
                # Every field the record carries, including ones this build
                # does not understand. Shown so nothing looks lost, and
                # PRESERVED on every edit.
                "other": {k: v for k, v in n.items()
                          if k not in ("name", "at", "facing", "behaviour",
                                       "interact", "flags")},
            })
        return out

    def _npc_limits(self) -> dict:
        """The engine's own character budget, read from its config."""
        lim = self.limits
        return {
            "per_map_active": int(lim["max_npcs_active"]),
            "per_map_format": int(lim["max_npcs_per_map"]),
            "per_scanline": int(lim["max_npcs_per_scanline"]),
            "record_bytes": int(lim["npc_bytes"]),
        }

    def _require_unlocked(self):
        if self.characters_locked:
            raise SessionError(
                "the Characters layer is locked, so characters cannot be "
                "edited. Unlock it to move or remove one -- the scenery "
                "beneath them stays editable either way.")

    def npc_preview(self, index=None, at=None, name=None) -> dict:
        """What placing or moving a character to `at` would mean. PURE."""
        cell = [int(at[0]), int(at[1])] if at else None
        m = self.doc.map
        records = list(m.get("npcs") or [])
        limits = self._npc_limits()
        out = {"cell": cell, "limits": limits, "blocked": [], "warnings": []}
        if cell is None:
            return out
        inside = gestures.in_bounds(self.doc.width, self.doc.height, *cell)
        out["inside_map"] = inside
        if not inside:
            out["blocked"].append(
                f"({cell[0]},{cell[1]}) is outside this "
                f"{self.doc.width}x{self.doc.height} map")
            return out
        mt = self.doc.metatile_at(*cell)
        out["terrain"] = mt.get("name") if mt else None
        try:
            out["walkable"] = (validate.collision_of(mt) in validate.WALKABLE
                               if mt else None)
        except KeyError:
            out["walkable"] = None
        if out["walkable"] is False:
            out["warnings"].append({
                "kind": "terrain",
                "what": f"{out['terrain']} is not walkable, so this character "
                        f"would be stuck. The export will refuse it until the "
                        f"square is walkable or the character moves"})

        # OCCUPIED CELLS -- never silently evict another character.
        for i, other in enumerate(records):
            if i == index:
                continue
            if list(other.get("at") or []) == cell:
                out["blocked"].append(
                    f"{other.get('name')} is already standing here. Two "
                    f"characters on one square means only one is visible, so "
                    f"this is refused rather than evicting them")

        # PROTECTED ARRIVAL POINTS.
        for e in routes.entrances(self.doc.name, self._authored_maps()):
            if list(e["cell"]) == cell:
                out["warnings"].append({
                    "kind": "entrance",
                    "what": f"players arrive here from {e['from_map']}; a "
                            f"solid character on an arrival square can trap "
                            f"them"})
        if m.get("spawn") and list(m["spawn"]) == cell:
            out["warnings"].append({
                "kind": "spawn",
                "what": "this is the player's starting position"})

        # THE HARDWARE BUDGETS, against this engine's own profile.
        rows = {}
        for i, other in enumerate(records):
            if i == index:
                continue
            got = other.get("at")
            if got:
                rows.setdefault(got[1], []).append(other.get("name"))
        same_row = rows.get(cell[1], [])
        if len(same_row) + 1 > limits["per_scanline"]:
            out["blocked"].append(
                f"{len(same_row) + 1} characters would share row {cell[1]} and "
                f"this engine draws at most {limits['per_scanline']} per "
                f"scanline: {', '.join(same_row)} are already there")
        count = len(records) + (1 if index is None else 0)
        if count > limits["per_map_active"]:
            out["blocked"].append(
                f"{count} characters is more than the {limits['per_map_active']}"
                f" this engine keeps active on one map")
        out["ok"] = not out["blocked"]
        return out

    def add_npc(self, name, at, facing="down", behaviour="still",
                interact=None, flags=("solid",), revision=None) -> dict:
        """Add a character. ONE undo step, and nothing else is disturbed."""
        self.require_revision(revision)
        self._require_unlocked()
        if not name or not str(name).strip():
            raise SessionError("a character needs a name")
        name = str(name).strip()
        records = list(self.doc.map.get("npcs") or [])
        if any(n.get("name") == name for n in records):
            raise SessionError(
                f"this map already has a character called {name!r}. Names are "
                f"how a designer refers to them, so two the same would be "
                f"ambiguous -- rename one first")
        pre = self.npc_preview(None, at)
        if pre["blocked"]:
            raise SessionError("; ".join(pre["blocked"]))
        if facing not in validate.FACINGS:
            raise SessionError(f"facing must be one of "
                               f"{', '.join(validate.FACINGS)}")
        if behaviour not in validate.BEHAVIOURS:
            raise SessionError(f"behaviour must be one of "
                               f"{', '.join(validate.BEHAVIOURS)}")
        used = {n.get("interact") for n in records}
        if interact is None:
            interact = next(i for i in range(1, 256) if i not in used)
        rec = {"name": name, "at": [int(at[0]), int(at[1])], "facing": facing,
               "behaviour": behaviour, "flags": list(flags),
               "interact": int(interact)}
        after = records + [rec]
        self.doc.set_field("npcs", after, source="hand")
        self._result = None
        self._touch()
        self.last_message = (
            f"added {name} at ({rec['at'][0]},{rec['at'][1]})"
            + ("" if pre.get("walkable") is not False else
               f" -- standing on {pre.get('terrain')}, which is not walkable"))
        return {"npc": rec, "index": len(after) - 1, "preview": pre,
                "message": self.last_message}

    def move_npc(self, index, at, revision=None) -> dict:
        """Move one character. EVERY OTHER FIELD IS PRESERVED EXACTLY."""
        self.require_revision(revision)
        self._require_unlocked()
        records = list(self.doc.map.get("npcs") or [])
        if not (0 <= int(index) < len(records)):
            raise SessionError(
                f"this map has {len(records)} character(s); there is no "
                f"index {index}")
        index = int(index)
        pre = self.npc_preview(index, at)
        if pre["blocked"]:
            raise SessionError("; ".join(pre["blocked"]))
        was = list(records[index].get("at") or [])
        if was == [int(at[0]), int(at[1])]:
            return {"changed": False, "npc": records[index], "preview": pre}
        # A COPY WITH ONE FIELD CHANGED. Identity, order, interaction, flags
        # and any field this build does not understand all survive.
        after = copy.deepcopy(records)
        after[index]["at"] = [int(at[0]), int(at[1])]
        self.doc.set_field("npcs", after, source="hand")
        self._result = None
        self._touch()
        name = after[index].get("name")
        self.last_message = (
            f"moved {name} from ({was[0]},{was[1]}) to "
            f"({at[0]},{at[1]}) on {pre.get('terrain')}"
            + ("" if pre.get("walkable") is not False
               else ", which is NOT walkable"))
        return {"changed": True, "npc": after[index], "index": index,
                "was": was, "preview": pre, "message": self.last_message}

    def sprite_sets(self) -> list:
        """The appearances this project's compiled sprite sets offer.

        EXACTLY ONE, and that is the engine's rule, not a Studio limitation:
        `M1-B compiles exactly one sprite set`, so `appearance` reaches the
        runtime as byte 3 of the NPC record and is read -- and has one legal
        value. Read from the project's own `sprites/` rather than named here.
        """
        root = pathlib.Path(self.read_from) / "sprites"
        names = sorted(p.stem for p in root.glob("*.json")) \
            if root.is_dir() else []
        return [{"name": n, "index": i} for i, n in enumerate(names)]

    #: EVERY FIELD THE RUNTIME ACTUALLY READS, and nothing else. Traced in
    #: docs/MAP5_CAPABILITY_TRACE.md: facing is byte 2, appearance byte 3,
    #: behaviour byte 4, the solid flag byte 5 and the interaction id byte 6.
    #: `name` and `note` are identity and prose and never leave the editor.
    NPC_EDITABLE = ("facing", "appearance", "behaviour", "solid", "interact")

    def npc_field_options(self) -> dict:
        """What each editable field may be, and what the engine does with it."""
        sets = self.sprite_sets()
        return {
            "facing": {
                "values": list(validate.FACINGS),
                "means": "which way the character is drawn facing when the "
                         "map opens. Byte 2 of the record; the runtime puts "
                         "it straight into the entity's direction.",
            },
            "appearance": {
                "values": [s["name"] for s in sets],
                "means": ("which compiled sprite set draws this character. "
                          "The engine compiles exactly ONE set per project, so "
                          "there is one value to choose from -- the byte is "
                          "read, it just cannot express a difference yet."),
                "single_valued": len(sets) <= 1,
            },
            "behaviour": {
                "values": list(validate.BEHAVIOURS),
                "means": ("still and anim stand where they are put; pace_h "
                          "walks left and right, pace_v up and down. A pacing "
                          "character MOVES, so where it blocks a path is not "
                          "fixed -- Studio marks that uncertainty rather than "
                          "guessing."),
                "moves": ["pace_h", "pace_v"],
            },
            "solid": {
                "values": [True, False],
                "means": ("whether the player is stopped by this character. "
                          "The only flag a map may author -- ACTIVE, VISIBLE "
                          "and DRAWN are runtime bits the engine owns per "
                          "frame and the compiler refuses to let a map set."),
            },
            "interact": {
                "values": "0-255",
                "means": ("the interaction id. Pressing A beside this "
                          "character publishes it, and the engine flashes the "
                          "screen -- 0 means 'no reference'. NOTHING READS IT "
                          "FURTHER: there is no dialogue, script or event "
                          "interpreter in this engine, so an id is an "
                          "identity and not a conversation."),
                "zero_means": "no reference",
            },
            "$note": ("Dialogue lines, object effects and events are NOT "
                      "fields here, because the runtime has nowhere to put "
                      "them. See the planning notes instead."),
        }

    def set_npc_field(self, index, field, value, revision=None) -> dict:
        """Change one field the runtime actually reads."""
        self.require_revision(revision)
        self._require_unlocked()
        if field not in self.NPC_EDITABLE:
            raise SessionError(
                f"{field!r} is not a character field this engine reads. It "
                f"reads: {', '.join(self.NPC_EDITABLE)}. Dialogue text, "
                f"object effects and events have no runtime consumer at all "
                f"-- see the planning notes.")
        records = list(self.doc.map.get("npcs") or [])
        if not (0 <= int(index) < len(records)):
            raise SessionError(f"there is no character at index {index}")

        enums = {"facing": validate.FACINGS, "behaviour": validate.BEHAVIOURS}
        if field in enums and value not in enums[field]:
            raise SessionError(f"{field} must be one of "
                               f"{', '.join(enums[field])}")
        if field == "appearance":
            names = [s["name"] for s in self.sprite_sets()]
            if value not in names:
                raise SessionError(
                    f"{value!r} is not a compiled sprite set in this project. "
                    f"It has: {', '.join(names) or 'none'}. The engine "
                    f"compiles exactly one.")
        if field == "interact":
            value = int(value)
            if not 0 <= value <= 255:
                raise SessionError(
                    "an interaction id is a single byte: 0 to 255, where 0 "
                    "means no reference")
            clash = [n.get("name") for i, n in enumerate(records)
                     if i != int(index) and value
                     and n.get("interact") == value]
            if clash:
                raise SessionError(
                    f"interaction id {value} is already used by "
                    f"{', '.join(clash)}; two characters sharing one would "
                    f"make the reference ambiguous")

        after = copy.deepcopy(records)
        rec = after[int(index)]
        if field == "solid":
            # THE AUTHORED SHAPE IS A LIST OF FLAG NAMES, because that is what
            # the compiler reads. A boolean here would be a second spelling of
            # the same fact.
            flags = [f for f in (rec.get("flags") or []) if f != "solid"]
            if value in (True, "true", 1, "1"):
                flags.append("solid")
            rec["flags"] = sorted(flags)
            shown = "solid" if "solid" in flags else "not solid"
        else:
            rec[field] = value
            shown = value
        self.doc.set_field("npcs", after, source="hand",
                           label=f"{rec.get('name')}: {field} = {shown}")
        self._result = None
        self._touch()
        self.last_message = f"{rec.get('name')}: {field} = {shown}"
        if field == "interact":
            self.last_message += (
                " -- an identity the engine publishes when the player presses "
                "A. It displays no text: this engine has no dialogue "
                "interpreter."
                if value else
                " (no reference: pressing A beside them resolves to nothing)")
        if field == "behaviour" and value in ("pace_h", "pace_v"):
            self.last_message += (
                " -- this character MOVES, so where it blocks a path is not "
                "fixed. Route checks mark it as uncertain rather than static.")
        return {"npc": rec, "index": int(index),
                "message": self.last_message}

    def npc_references(self, index) -> dict:
        """What depends on this character, including by INDEX.

        Removing one shifts every later index, so anything that refers to a
        character by position is affected by the removal of an earlier one.
        That is the class of damage a name-based check would miss entirely.
        """
        records = list(self.doc.map.get("npcs") or [])
        index = int(index)
        if not (0 <= index < len(records)):
            raise SessionError(f"there is no character at index {index}")
        rec = records[index]
        shifted = [{"index": i, "name": n.get("name"),
                    "becomes": i - 1, "interact": n.get("interact")}
                   for i, n in enumerate(records) if i > index]
        unknown = sorted(k for k in rec
                         if k not in ("name", "at", "facing", "behaviour",
                                      "interact", "flags"))
        return {
            "index": index,
            "name": rec.get("name"),
            "interact": rec.get("interact"),
            "shifts": shifted,
            "unknown_fields": unknown,
            # INTEGRITY CANNOT BE ESTABLISHED for a field this build does not
            # understand: it may be a reference, and guessing is worse than
            # refusing.
            "safe": not unknown,
            "why": ("every later character's index shifts down by one, and "
                    "anything that refers to a character by position -- an "
                    "event, a script, another map -- would then refer to the "
                    "wrong one. Studio cannot see outside this project, so it "
                    "reports the shift rather than claiming there is none."
                    if shifted else
                    "nothing after it, so no index shifts."),
        }

    def remove_npc(self, index, confirm=False, revision=None) -> dict:
        """Remove a character, refusing when integrity cannot be established."""
        self.require_revision(revision)
        self._require_unlocked()
        refs = self.npc_references(index)
        if not refs["safe"]:
            raise SessionError(
                f"{refs['name']} carries field(s) this build does not "
                f"understand ({', '.join(refs['unknown_fields'])}), which may "
                f"be references. Integrity cannot be established, so the "
                f"removal is refused rather than risked")
        if refs["shifts"] and not confirm:
            raise SessionError(
                f"removing {refs['name']} shifts {len(refs['shifts'])} later "
                f"character(s) down one index. {refs['why']} Confirm the "
                f"removal if that is intended")
        records = copy.deepcopy(list(self.doc.map.get("npcs") or []))
        gone = records.pop(int(index))
        self.doc.set_field("npcs", records, source="hand")
        self._result = None
        self._touch()
        self.last_message = (
            f"removed {gone.get('name')}"
            + (f"; {len(refs['shifts'])} later character(s) moved down one "
               f"index" if refs["shifts"] else ""))
        return {"removed": gone, "index": int(index),
                "shifts": refs["shifts"], "message": self.last_message}

    def set_characters(self, hidden=None, locked=None) -> dict:
        """The Characters layer's visibility and its editing lock.

        HIDDEN IS NOT ABSENT. A hidden character is still in the project, still
        in the saved file and still in export validation -- hiding is about the
        picture, not the data, and conflating the two is how a designer ends up
        exporting something they thought they had removed.
        """
        if hidden is not None:
            self.characters_hidden = bool(hidden)
        if locked is not None:
            self.characters_locked = bool(locked)
        self.last_message = (
            f"characters: {'hidden' if self.characters_hidden else 'shown'}"
            f", {'locked' if self.characters_locked else 'editable'}"
            + (" -- hidden characters are still in the project and still "
               "checked when you export" if self.characters_hidden else ""))
        return {"hidden": self.characters_hidden,
                "locked": self.characters_locked,
                "message": self.last_message}

    # ---------------------------------------------------------- snapshot -
    def snapshot(self, include_rows=True) -> dict:
        """Everything a front end needs to draw itself, in one object."""
        result = self.validate()
        m = self.doc.map
        place = periods.place_of(m)
        group = periods.period_sets(self._authored_maps()).get(place, []) \
            if place else []
        return {
            # TWO KEYS, NOT ONE AND THEN ONE AGAIN. `project` used to be the
            # root path here and the project STATUS further down, in the same
            # literal -- so the path was silently discarded and the page had no
            # way to know which project it was showing after a switch.
            "project_root": str(self.root),
            "project_name": pathlib.Path(self.root).name,
            "engine": self.engine.as_dict(),
            "maps": [{"name": x["name"], "id": x.get("id"),
                      "width": x["width"], "height": x["height"]}
                     for x in self.maps],
            "periods": [{"period": periods.period_of(x), "map": x["name"],
                         "title": (periods.editor_meta(x)
                                   .get("period_title"))}
                        for x in group],
            "place": place,
            "map": {
                "name": self.doc.name, "id": m.get("id"),
                "width": self.doc.width, "height": self.doc.height,
                "revision": self.revision,
                "rows": list(m["rows"]) if include_rows else None,
                "legend": dict(m.get("legend") or {}),
                "spawn": m.get("spawn"),
                "init_view": m.get("init_view") or [0, 0],
                "transitions": [{"at": t.get("at"), "to": t.get("to"),
                                 "enter": t.get("enter"),
                                 "facing": t.get("facing")}
                                for t in m.get("transitions") or []],
                "npcs": [{"at": n.get("at"), "name": n.get("name"),
                          "facing": n.get("facing"),
                          "behaviour": n.get("behaviour")}
                         for n in m.get("npcs") or []],
                "landmarks": {k: list(v)
                              for k, v in periods.landmarks(m).items()},
                "entrances": [{"cell": list(e["cell"]),
                               "from_map": e["from_map"], "index": e["index"]}
                              for e in routes.entrances(
                                  self.doc.name, self._authored_maps())],
            },
            # The NES screen, in metatiles, from the ENGINE's mirrored limits
            # rather than a constant in the front end -- a front end that
            # guesses it would draw the wrong outline if the engine changed.
            "viewport": [self.limits["viewport_metatiles_x"],
                         self.limits["viewport_metatiles_y"]],
            "palette": self.legend_entries(),
            # EVERYTHING ELSE THE TILESET HAS, so a blank map can gain a
            # terrain it does not carry yet. See `available_terrain`.
            "available_terrain": self.available_terrain(),
            # Terrain automation, and the cells the designer has fixed by
            # hand against it.
            # MAP-4-R2: which mode, what the characters layer is doing, and
            # the four states that used to be one word.
            "mode": self.mode,
            "characters": {"hidden": self.characters_hidden,
                           "locked": self.characters_locked,
                           "npcs": self.npcs(),
                           "limits": self._npc_limits()},
            "project": self.project_status(),
            "rules": self.rules_summary(),
            "buildings": self.presets_summary(),
            "stamps": self.stamps(),
            "pins": self.pins(),
            "brush": self.brush,
            "selection": list(self.selection) if self.selection else None,
            "clip": ({"width": self.clip.width, "height": self.clip.height}
                     if self.clip else None),
            "state": self.state,
            "dirty": {"map": self.doc.dirty, "tileset": self.ts_dirty,
                      "art": self.art_dirty,
                      "legend": sorted(self.legend_dirty),
                      # EVERY map with unsaved edits, not just the open one, so
                      # the front end can mark the others in its selector
                      # instead of letting them look saved.
                      "maps": sorted(d.name
                                     for d in self.edited_documents())},
            "history": {"entries": self.history.entries()[-40:],
                        "can_undo": self.history.can_undo,
                        "can_redo": self.history.can_redo},
            "findings": [f.as_dict() for f in result["findings"]],
            # The SAME findings, explained and grouped. Presentation never
            # replaces the list above -- a reader, a log and the save decision
            # all still see every finding exactly as the validator wrote it.
            "issues": self.issues(),
            # MAP-4-R3: Design Mode's single collapsed line, and the start.
            "readiness": self.readiness(),
            # MAP-5: characters standing in the way of a required path. The
            # route table is terrain-only; this is the part it cannot see.
            "npc_obstruction": self.npc_obstruction(),
            "start": self.start_status(),
            "ok": result["ok"],
            "capacity": self.capacity(),
            "ledger": {k: v for k, v in result["ledger"].items()
                       if k != "maps"},
            "ledger_maps": [{"name": r["name"], "id": r["id"],
                             "bytes": r["bytes"], "width": r["width"],
                             "height": r["height"]}
                            for r in result["ledger"]["maps"]],
            "routes": self.route_table(),
            "proposal": self.proposal_preview(),
            "external_changes": self.external_changes(),
            "message": self.last_message,
            "refusal": self.last_refusal,
            "compiler_available": self.engine.has_compiler(),
        }

    def tileset_snapshot(self) -> dict:
        """The artwork model: palettes, tiles as pixels, metatiles, sharing."""
        tu = self.tile_usage()
        mu = self.metatile_usage()
        return {
            "name": self.tileset.get("name"),
            "palettes": [{"name": p.get("name"),
                          "colours": list(p["colours"]),
                          "rgb": [list(c) for c in
                                  art.palette_rgb(self.tileset, i)]}
                         for i, p in enumerate(self.tileset["palettes"])],
            "nes_rgb": [list(c) for c in art.NES_RGB],
            "tiles": [{"name": n, "rows": self.sheet.tile(n),
                       "index": (self.tileset["tiles"].index(n)
                                 if n in self.tileset["tiles"] else None),
                       "usage": {
                           "metatiles": tu.get(n, {}).get("metatiles", []),
                           "cells": tu.get(n, {}).get("cells", {}),
                           "total_cells": tu.get(n, {}).get("total_cells", 0),
                           "periods": tu.get(n, {}).get("periods", {})}}
                      for n in self.sheet.names],
            "metatiles": [{"name": mt.get("name"),
                           "tiles": list(mt.get("tiles") or []),
                           "palette": mt.get("palette"),
                           "collision": mt.get("collision"),
                           "terrain": mt.get("terrain"),
                           "usage": {
                               "maps": mu.get(mt.get("name"), {})
                                         .get("maps", []),
                               "cells": mu.get(mt.get("name"), {})
                                          .get("cells", {}),
                               "total_cells": mu.get(mt.get("name"), {})
                                                .get("total_cells", 0),
                               "periods": mu.get(mt.get("name"), {})
                                            .get("periods", {})}}
                          for mt in self.tileset["metatiles"]],
            "terrains": sorted(set(validate.TERRAIN)
                               | set(validate.TERRAIN_ALIASES)),
            "collisions": sorted(validate.COLLISION),
            "capacity": self.capacity(),
            "findings": [f.as_dict() for f in
                         validate.check_tileset(self.tileset, self.tiles,
                                                self.limits)],
        }
