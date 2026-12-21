"""Buildings and reusable stamps. NO UI, NO ENGINE, NO AUTOMATIC CONSEQUENCES.

A building is a rectangle of ordinary metatiles. Placing one changes cells and
nothing else: it does not create a destination, an NPC or an event, and it does
not connect a door to anything. A painted door is SCENERY until somebody links
it to a real transition, and this module labels it as such rather than quietly
making it work -- a door that looks connected and is not is worse than a door
that says it is not.

WHAT IT REFUSES, AS A UNIT:

  * A footprint that does not fit on the map. Never cropped -- a cropped
    building is a building with one wall missing, and the designer asked for a
    building.
  * A size below the preset's minimum, because a cottage two cells wide has
    nowhere to put a door.
  * A door on a side that has no wall to put it in.

WHAT IT REPORTS BUT DOES NOT REFUSE, because they are the designer's call:
conflicts with a starting position, a character, an arrival square, an exit, a
landmark or a required path's end; and an approach square that is not walkable.

PRESETS ARE DATA, in the same spirit as the terrain rules: a preset names
metatiles and says how to lay them out. `rules/` carries the starter presets.
"""

from __future__ import annotations

import json
import pathlib

from . import export as _export


class BuildError(Exception):
    """A placement that cannot be made, with a reason a designer can act on."""


SIDES = ("north", "south", "east", "west")


# ------------------------------------------------------------- presets ---

class Preset:
    """One building: its minimum size, its parts, and where a door may go."""

    def __init__(self, key, spec):
        self.key = key
        self.label = spec.get("label") or key
        self.min_w = int(spec.get("min_width", 3))
        self.min_h = int(spec.get("min_height", 3))
        self.max_w = int(spec.get("max_width", 0)) or None
        self.max_h = int(spec.get("max_height", 0)) or None
        self.resizable = bool(spec.get("resizable", False))
        self.roof_rows = int(spec.get("roof_rows", 1))
        self.parts = dict(spec.get("parts") or {})
        self.door_sides = tuple(spec.get("door_sides") or ("south",))
        self.windows = bool(spec.get("windows", True))
        self.note = spec.get("note") or ""
        for need in ("roof", "wall", "door"):
            if need not in self.parts:
                raise BuildError(f"preset {key!r} has no {need!r} part")

    def sizes(self) -> dict:
        return {"min": [self.min_w, self.min_h],
                "max": [self.max_w, self.max_h],
                "resizable": self.resizable}

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "parts": self.parts,
                "door_sides": list(self.door_sides), "windows": self.windows,
                "roof_rows": self.roof_rows, "note": self.note,
                **self.sizes()}


class PresetSet:
    def __init__(self, data, source=None):
        self.source = str(source) if source else "(inline)"
        if int(data.get("version", 0)) != 1:
            raise BuildError(f"{self.source}: preset format version "
                             f"{data.get('version')!r}; this build reads 1")
        self.presets = {k: Preset(k, v)
                        for k, v in (data.get("presets") or {}).items()}
        if not self.presets:
            raise BuildError(f"{self.source}: no presets")

    @classmethod
    def load(cls, path) -> "PresetSet":
        p = pathlib.Path(path)
        try:
            return cls(json.loads(p.read_text()), source=p)
        except OSError as exc:
            raise BuildError(f"{p}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise BuildError(f"{p}: not valid JSON -- {exc}") from exc

    def preset(self, key) -> Preset:
        p = self.presets.get(key)
        if p is None:
            raise BuildError(f"no building preset named {key!r}; this set has "
                             f"{', '.join(sorted(self.presets))}")
        return p

    def missing(self, tileset) -> dict:
        have = {mt.get("name") for mt in (tileset.get("metatiles") or [])}
        out = {}
        for key, p in sorted(self.presets.items()):
            gap = sorted({n for n in p.parts.values() if n not in have})
            if gap:
                out[key] = gap
        return out

    def as_dict(self) -> dict:
        return {"source": self.source,
                "presets": {k: p.as_dict()
                            for k, p in sorted(self.presets.items())}}


# ------------------------------------------------------------ the layout --

def layout(preset: Preset, x, y, w, h, door_side="south", door_offset=None):
    """`[(x, y, metatile), ...]` -- the building, laid out but not placed.

    The shape: `roof_rows` of roof across the top, walls below it, windows in
    the wall row above the door when the preset has them, and the door in the
    bottom row of the chosen side. Corners are walls, because a corner is where
    two walls meet and the engine has one metatile per cell.
    """
    if w < preset.min_w or h < preset.min_h:
        raise BuildError(
            f"a {preset.label.lower()} is at least {preset.min_w}x"
            f"{preset.min_h}; {w}x{h} has nowhere to put a door")
    if preset.max_w and w > preset.max_w or preset.max_h and h > preset.max_h:
        raise BuildError(
            f"a {preset.label.lower()} is at most "
            f"{preset.max_w or '-'}x{preset.max_h or '-'}")
    if door_side not in preset.door_sides:
        raise BuildError(
            f"a {preset.label.lower()} can have its door on the "
            f"{' or '.join(preset.door_sides)} side, not the {door_side}")

    roof = preset.parts["roof"]
    wall = preset.parts["wall"]
    door = preset.parts["door"]
    window = preset.parts.get("window")

    cells = []
    for row in range(h):
        for col in range(w):
            cells.append([x + col, y + row,
                          roof if row < preset.roof_rows else wall])

    def put(cx, cy, name):
        for c in cells:
            if c[0] == cx and c[1] == cy:
                c[2] = name
                return True
        return False

    # Windows sit in the wall row above the door row, away from the corners.
    if window and preset.windows and h - preset.roof_rows >= 2:
        wy = y + h - 2
        for col in range(1, w - 1):
            put(x + col, wy, window)

    dx, dy, span = _door_cell(preset, x, y, w, h, door_side, door_offset)
    put(dx, dy, door)
    return cells, {"cell": [dx, dy], "side": door_side,
                   "offsets": span, "offset": _offset_of(
                       preset, x, y, w, h, door_side, dx, dy)}


def _door_span(preset: Preset, w, h, side) -> list:
    """Which offsets along a side a door may occupy. Corners are excluded."""
    if side in ("north", "south"):
        n = w
    else:
        n = h - preset.roof_rows
    return list(range(1, max(2, n) - 1)) or [0]


def _door_cell(preset, x, y, w, h, side, offset):
    span = _door_span(preset, w, h, side)
    off = span[len(span) // 2] if offset is None else int(offset)
    if off not in span:
        raise BuildError(
            f"the door cannot go at offset {off} on the {side} side; the "
            f"valid offsets are {span[0]}-{span[-1]} (a corner is where two "
            f"walls meet and cannot hold a door)")
    if side == "south":
        return x + off, y + h - 1, span
    if side == "north":
        return x + off, y + preset.roof_rows, span
    if side == "west":
        return x, y + preset.roof_rows + off, span
    return x + w - 1, y + preset.roof_rows + off, span


def _offset_of(preset, x, y, w, h, side, dx, dy):
    if side in ("north", "south"):
        return dx - x
    return dy - y - preset.roof_rows


def approach_cell(door_cell, side):
    """The square a player stands on to use the door."""
    x, y = door_cell
    return {"south": (x, y + 1), "north": (x, y - 1),
            "west": (x - 1, y), "east": (x + 1, y)}[side]


# -------------------------------------------------------------- the plan --

def plan_place(authored, tileset, preset: Preset, x, y, w, h,
               door_side="south", door_offset=None, protected=(),
               landmarks=None, transitions=None) -> dict:
    """Everything about placing this building, before any of it happens."""
    rows = authored.get("rows") or []
    height = len(rows)
    width = len(rows[0]) if rows else 0
    legend = authored.get("legend") or {}
    have = {mt.get("name") for mt in (tileset.get("metatiles") or [])}

    blocked = []
    if x < 0 or y < 0 or x + w > width or y + h > height:
        # AS A UNIT. A building cropped at the map edge is a building with a
        # wall missing, and nobody asked for that.
        blocked.append(
            f"a {w}x{h} {preset.label.lower()} at ({x},{y}) does not fit on "
            f"this {width}x{height} map. Move it inside the edges, or make it "
            f"smaller -- it is placed whole or not at all")

    try:
        cells, door = layout(preset, x, y, w, h, door_side, door_offset)
    except BuildError as exc:
        return {"ok": False, "blocked": blocked + [str(exc)], "cells": [],
                "conflicts": [], "door": None, "approach": None}

    gaps = sorted({name for _cx, _cy, name in cells if name not in have})
    if gaps:
        blocked.append(
            f"this project's artwork has no map tile(s) "
            f"{', '.join(gaps)}, which a {preset.label.lower()} is built from")

    char_for = {}
    for ch, mt in sorted(legend.items()):
        char_for.setdefault(mt, ch)

    # ---- what the footprint would disturb --------------------------------
    footprint = {(cx, cy) for cx, cy, _n in cells}
    conflicts = []
    spawn = authored.get("spawn")
    if spawn and tuple(spawn) in footprint:
        conflicts.append({"kind": "spawn", "cell": list(spawn),
                          "what": "the player's starting position is inside "
                                  "the footprint"})
    for n in authored.get("npcs") or []:
        at = tuple(n.get("at") or ())
        if at in footprint:
            conflicts.append({"kind": "npc", "cell": list(at),
                              "what": f"{n.get('name')} is inside the "
                                      f"footprint"})
    for i, t in enumerate(authored.get("transitions") or []):
        at = tuple(t.get("at") or ())
        if at in footprint:
            conflicts.append({"kind": "exit", "cell": list(at),
                              "what": f"an exit to {t.get('to')!r} is inside "
                                      f"the footprint"})
    for cell, from_map in (transitions or {}).items():
        if tuple(cell) in footprint:
            conflicts.append({"kind": "entrance", "cell": list(cell),
                              "what": f"players arrive here from {from_map}"})
    for lid, at in sorted((landmarks or {}).items()):
        if tuple(at) in footprint:
            conflicts.append({"kind": "landmark", "cell": list(at),
                              "what": f"the landmark {lid!r} is inside the "
                                      f"footprint"})
    for cx, cy in sorted(footprint):
        if 0 <= cy < height and 0 <= cx < len(rows[cy]):
            was = legend.get(rows[cy][cx])
            if was in protected:
                conflicts.append({"kind": "protected", "cell": [cx, cy],
                                  "what": f"{was} here is protected"})

    # ---- the entrance approach -------------------------------------------
    ax, ay = approach_cell(door["cell"], door["side"])
    approach = {"cell": [ax, ay], "inside_map": 0 <= ax < width
                and 0 <= ay < height, "walkable": None, "terrain": None}
    if approach["inside_map"] and (ax, ay) not in footprint:
        name = legend.get(rows[ay][ax])
        approach["terrain"] = name
        mt = next((m for m in tileset.get("metatiles") or []
                   if m.get("name") == name), None)
        if mt is not None:
            from . import validate
            try:
                approach["walkable"] = \
                    validate.collision_of(mt) in validate.WALKABLE
            except KeyError:
                approach["walkable"] = None
    elif (ax, ay) in footprint:
        approach["walkable"] = False
        approach["terrain"] = "the building itself"

    # ---- the door is scenery until it is linked ---------------------------
    linked = any(tuple(t.get("at") or ()) == tuple(door["cell"])
                 for t in authored.get("transitions") or [])

    return {
        "ok": not blocked,
        "blocked": blocked,
        "cells": [[cx, cy, n, char_for.get(n)] for cx, cy, n in cells],
        "footprint": [list(c) for c in sorted(footprint)],
        "size": [w, h],
        "preset": preset.key,
        "label": preset.label,
        "door": door,
        "door_linked": linked,
        "door_note": (
            "this door is connected to a real transition"
            if linked else
            "this door is SCENERY: it is a picture of a door and leads "
            "nowhere. Linking it to a transition is not something Studio "
            "does in this build, and nothing was created for it"),
        "approach": approach,
        "approach_note": (
            "" if approach["walkable"] is True else
            "the square in front of the door is not walkable, so a player "
            "could not reach it" if approach["walkable"] is False else
            "the square in front of the door is off the map"
            if not approach["inside_map"] else
            "the square in front of the door could not be read"),
        "conflicts": conflicts,
    }


# -------------------------------------------------------------- stamps ----

class Stamp:
    """A named rectangle of cells, reusable anywhere the artwork allows.

    TRANSPARENT CELLS. A cell recorded as `null` is not part of the stamp and
    whatever is underneath it survives placement -- which is how a cottage with
    a ragged garden can be stamped onto grass without a square of grass being
    stamped with it.
    """

    def __init__(self, name, width, height, cells, note="", tileset=None):
        self.name = name
        self.width = int(width)
        self.height = int(height)
        #: row-major, `None` for transparent.
        self.cells = [list(r) for r in cells]
        self.note = note
        self.tileset = tileset

    @classmethod
    def from_region(cls, authored, x0, y0, x1, y1, name, transparent=(),
                    tileset=None) -> "Stamp":
        rows = authored.get("rows") or []
        legend = authored.get("legend") or {}
        x0, x1 = sorted((int(x0), int(x1)))
        y0, y1 = sorted((int(y0), int(y1)))
        skip = set(transparent)
        cells = []
        for y in range(y0, y1 + 1):
            line = []
            for x in range(x0, x1 + 1):
                name_at = legend.get(rows[y][x]) if 0 <= y < len(rows) \
                    and 0 <= x < len(rows[y]) else None
                line.append(None if name_at in skip else name_at)
            cells.append(line)
        return cls(name, x1 - x0 + 1, y1 - y0 + 1, cells,
                   tileset=tileset or authored.get("tileset"))

    def metatiles(self) -> list:
        return sorted({n for row in self.cells for n in row if n})

    def as_dict(self) -> dict:
        return {"name": self.name, "width": self.width, "height": self.height,
                "cells": [list(r) for r in self.cells], "note": self.note,
                "tileset": self.tileset,
                "metatiles": self.metatiles(),
                "opaque": sum(1 for r in self.cells for n in r if n),
                "transparent": sum(1 for r in self.cells for n in r if not n)}

    def plan_place(self, authored, tileset, x, y, protected=(),
                   landmarks=None, transitions=None) -> dict:
        """The same contract as a building: whole, or not at all."""
        rows = authored.get("rows") or []
        height = len(rows)
        width = len(rows[0]) if rows else 0
        legend = authored.get("legend") or {}
        have = {mt.get("name") for mt in (tileset.get("metatiles") or [])}
        blocked = []
        if x < 0 or y < 0 or x + self.width > width \
                or y + self.height > height:
            blocked.append(
                f"the stamp {self.name!r} is {self.width}x{self.height} and "
                f"does not fit at ({x},{y}) on this {width}x{height} map. It "
                f"is placed whole or not at all")
        gaps = [n for n in self.metatiles() if n not in have]
        if gaps:
            # REPAIR GUIDANCE, not just a refusal.
            blocked.append(
                f"this project's artwork has no map tile(s) "
                f"{', '.join(sorted(gaps))}, which {self.name!r} uses. Either "
                f"open Artwork... and add them, or re-make the stamp from a "
                f"region of this project")
        if self.tileset and tileset.get("name") \
                and self.tileset != tileset.get("name"):
            blocked.append(
                f"{self.name!r} was made from the tileset "
                f"{self.tileset!r} and this project uses "
                f"{tileset.get('name')!r}. The same name can mean different "
                f"artwork in two projects, so it is refused rather than "
                f"placed on a guess")

        char_for = {}
        for ch, mt in sorted(legend.items()):
            char_for.setdefault(mt, ch)
        cells, footprint = [], set()
        for ry, row in enumerate(self.cells):
            for rx, name in enumerate(row):
                if not name:
                    continue
                cells.append([x + rx, y + ry, name, char_for.get(name)])
                footprint.add((x + rx, y + ry))

        conflicts = []
        spawn = authored.get("spawn")
        if spawn and tuple(spawn) in footprint:
            conflicts.append({"kind": "spawn", "cell": list(spawn),
                              "what": "the starting position is under it"})
        for n in authored.get("npcs") or []:
            at = tuple(n.get("at") or ())
            if at in footprint:
                conflicts.append({"kind": "npc", "cell": list(at),
                                  "what": f"{n.get('name')} is under it"})
        for t in authored.get("transitions") or []:
            at = tuple(t.get("at") or ())
            if at in footprint:
                conflicts.append({"kind": "exit", "cell": list(at),
                                  "what": f"an exit to {t.get('to')!r} is "
                                          f"under it"})
        for cell, from_map in (transitions or {}).items():
            if tuple(cell) in footprint:
                conflicts.append({"kind": "entrance", "cell": list(cell),
                                  "what": f"players arrive here from "
                                          f"{from_map}"})
        for lid, at in sorted((landmarks or {}).items()):
            if tuple(at) in footprint:
                conflicts.append({"kind": "landmark", "cell": list(at),
                                  "what": f"the landmark {lid!r} is under it"})
        for cx, cy in sorted(footprint):
            if 0 <= cy < height and 0 <= cx < len(rows[cy]):
                if legend.get(rows[cy][cx]) in protected:
                    conflicts.append({"kind": "protected", "cell": [cx, cy],
                                      "what": "protected terrain is under it"})

        return {"ok": not blocked, "blocked": blocked, "cells": cells,
                "footprint": [list(c) for c in sorted(footprint)],
                "stamp": self.name, "size": [self.width, self.height],
                "conflicts": conflicts}


class Library:
    """The project's stamps, on disk, outside the engine's resource tree.

    WHERE AND WHY. `<project>/.nesmap-studio/stamps.json`. It is editor-only
    data: the compiler never reads it, `strip_private` never has to strip it,
    and the authoritative map stays readable without it. A placed copy is
    ordinary cells, so DELETING A TEMPLATE CANNOT DISTURB WHAT WAS PLACED --
    there is no link back from the map to the library, by design.
    """

    #: Shared with `export.EDITOR_DIR`, which is what keeps the stamp library
    #: outside staging, promotion and the external-change check.
    DIRNAME = _export.EDITOR_DIR
    FILENAME = "stamps.json"

    def __init__(self, root):
        self.root = pathlib.Path(root)
        self.path = self.root / self.DIRNAME / self.FILENAME
        self.stamps = {}
        self.load()

    def load(self) -> dict:
        self.stamps = {}
        if not self.path.is_file():
            return self.stamps
        try:
            data = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise BuildError(f"{self.path}: the stamp library could not be "
                             f"read -- {exc}") from exc
        for rec in data.get("stamps") or []:
            try:
                self.stamps[rec["name"]] = Stamp(
                    rec["name"], rec["width"], rec["height"], rec["cells"],
                    rec.get("note") or "", rec.get("tileset"))
            except (KeyError, TypeError) as exc:
                raise BuildError(f"{self.path}: a stamp record is malformed "
                                 f"-- {exc}") from exc
        return self.stamps

    def save(self) -> None:
        from . import engineio
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "note": ("Studio stamp library. EDITOR-ONLY: the engine's "
                     "compiler never reads this, and deleting a stamp does "
                     "not disturb copies already placed on a map."),
            "stamps": [s.as_dict() for s in
                       sorted(self.stamps.values(), key=lambda s: s.name)],
        }
        engineio.write_text_atomic(self.path,
                                   json.dumps(payload, indent=1) + "\n")

    def add(self, stamp: Stamp, replace=False) -> Stamp:
        if stamp.name in self.stamps and not replace:
            raise BuildError(f"a stamp named {stamp.name!r} already exists; "
                             f"rename it, or confirm replacing it")
        self.stamps[stamp.name] = stamp
        self.save()
        return stamp

    def rename(self, old, new) -> Stamp:
        s = self.get(old)
        if new in self.stamps:
            raise BuildError(f"a stamp named {new!r} already exists")
        del self.stamps[old]
        s.name = new
        self.stamps[new] = s
        self.save()
        return s

    def duplicate(self, name, as_name) -> Stamp:
        s = self.get(name)
        copy_of = Stamp(as_name, s.width, s.height,
                        [list(r) for r in s.cells], s.note, s.tileset)
        return self.add(copy_of)

    def remove(self, name) -> str:
        self.get(name)
        del self.stamps[name]
        self.save()
        return name

    def get(self, name) -> Stamp:
        s = self.stamps.get(name)
        if s is None:
            raise BuildError(f"no stamp named {name!r}; this project has "
                             f"{', '.join(sorted(self.stamps)) or 'none'}")
        return s

    def as_dict(self) -> dict:
        return {"path": str(self.path),
                "stamps": [s.as_dict() for s in
                           sorted(self.stamps.values(), key=lambda s: s.name)]}
