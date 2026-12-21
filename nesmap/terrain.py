"""Terrain automation: rules that shape what a brush paints. NO UI, NO ENGINE.

WHAT THIS IS FOR. A designer paints a winding river and the banks take shape
around it; draws a road and the bends, junctions and ends appear; erases a
segment and the remaining connections repair themselves. None of that is a new
capability of the engine -- every cell still holds one ordinary metatile index,
and the save path is unchanged. It is arithmetic in the editor.

THE RULES ARE DATA. A rule set is a JSON file naming metatiles in the active
tileset. There are no coordinates in it, no fixture names, and no reference to
any particular place -- `rules/watermill-starter.json` is a starter set for the
Watermill artwork and `docs/MAP4_RULES.md` says how to write another. This
module cannot paint a cell whose metatile the rule set did not name.

TWO SHAPING MODES, because terrain divides into two kinds:

  self    The painted cells shape THEMSELVES from their four orthogonal
          neighbours. A road, a fence and a forest are like this: whether a
          cell is a bend, a junction or an end depends on which of its
          neighbours are also road, fence or forest.

  fringe  The painted cells stay plain, and the SURROUNDING ground shapes
          itself from eight-way contact with them. A river is like this: the
          water is water, and what changes is the land beside it.

WHAT COUNTS AS A NEIGHBOUR, stated because it has to be:

  * `self` mode looks at the four ORTHOGONAL neighbours. Diagonals do not
    connect a road: two road cells touching only at a corner are two roads.
  * `fringe` mode looks at all EIGHT, because a corner of a cell can touch
    water diagonally and the shoreline has to show it.
  * OUTSIDE THE MAP counts as `edge_is`, declared per family -- `same` for a
    road (so a road running off the edge does not sprout an end cap) and
    `different` for a river (so the bank is drawn against the border).

PRECEDENCE AT A MIXED BOUNDARY. Where two families would both claim a cell, the
one with the higher `precedence` wins and the other treats it as foreign. Where
a cell is `protected` by any family -- a bridge, a ford, a doorway -- no family
may touch it, which is how an intentional crossing survives the river being
widened around it.

DETERMINISM. Given the same rows, the same rule set and the same pins, `plan()`
returns the same cells and the same metatiles, in the same order, every time.
Decorative variation is chosen from a hash of the map name, the cell and a
per-cell salt, so it survives a reload, an unrelated edit and undo -- and a
deliberate reroll changes the salt rather than the method.
"""

from __future__ import annotations

import hashlib
import json
import pathlib

#: Quadrants of a 16x16 metatile, in the order the engine stores them.
QUADRANTS = ("tl", "tr", "bl", "br")

#: The four orthogonal neighbours, and the eight-way set.
ORTHOGONAL = ((0, -1), (1, 0), (0, 1), (-1, 0))          # N E S W
DIAGONAL = ((-1, -1), (1, -1), (-1, 1), (1, 1))          # NW NE SW SE
EIGHT = ORTHOGONAL + DIAGONAL

#: `self` mode: bit per orthogonal neighbour, N=1 E=2 S=4 W=8.
SELF_BITS = {(0, -1): 1, (1, 0): 2, (0, 1): 4, (-1, 0): 8}

#: `fringe` mode: bit per QUADRANT, tl=1 tr=2 bl=4 br=8. A quadrant is set when
#: any of the three neighbours touching that corner is the painted terrain.
FRINGE_BITS = {"tl": 1, "tr": 2, "bl": 4, "br": 8}
FRINGE_TOUCH = {
    "tl": ((0, -1), (-1, 0), (-1, -1)),
    "tr": ((0, -1), (1, 0), (1, -1)),
    "bl": ((0, 1), (-1, 0), (-1, 1)),
    "br": ((0, 1), (1, 0), (1, 1)),
}


class RuleError(Exception):
    """A rule set that cannot be used, with a reason a designer can act on."""


# ------------------------------------------------------------- the rules --

class Family:
    """One brush: what it paints, how it shapes, and which metatiles it uses."""

    def __init__(self, key, spec):
        self.key = key
        self.label = spec.get("label") or key
        self.mode = spec.get("mode")
        if self.mode not in ("self", "fringe"):
            raise RuleError(f"family {key!r}: mode must be 'self' or 'fringe', "
                            f"not {self.mode!r}")
        self.paints = spec.get("paints")
        self.ground = spec.get("ground")
        self.edge_is = spec.get("edge_is", "different")
        if self.edge_is not in ("same", "different"):
            raise RuleError(f"family {key!r}: edge_is must be 'same' or "
                            f"'different'")
        self.precedence = int(spec.get("precedence", 0))
        self.protected = tuple(spec.get("protected") or ())
        self.members = tuple(spec.get("members") or ())
        #: mask -> metatile name. Keys arrive as strings from JSON.
        self.masks = {int(k): v for k, v in (spec.get("masks") or {}).items()}
        self.variants = tuple(spec.get("variants") or ())
        self.note = spec.get("note") or ""
        self.collision_note = spec.get("collision_note") or ""
        if self.mode == "self" and not self.paints:
            raise RuleError(f"family {key!r}: 'paints' is required")
        if self.mode == "fringe" and not (self.paints and self.ground):
            raise RuleError(f"family {key!r}: 'paints' and 'ground' are both "
                            f"required for fringe mode")

    # ---- what a cell is, to this family ---------------------------------
    def is_terrain(self, name) -> bool:
        """Is this metatile the thing this brush paints?

        THE MASKS MEAN DIFFERENT THINGS IN THE TWO MODES, and conflating them
        breaks idempotence. In `self` mode the masks ARE the terrain's own
        shapes -- a bent road is still road. In `fringe` mode they are shapes
        of the GROUND beside the terrain -- a riverbank is not water. Reading a
        bank as water made every repaint grow another ring of bank.
        """
        if name == self.paints or name in self.members:
            return True
        return self.mode == "self" and name in self.masks.values()

    def is_ground(self, name) -> bool:
        """Is this metatile ground this family may shape? Fringe mode only."""
        return self.mode == "fringe" and (
            name == self.ground or name in self.masks.values())

    def needed_metatiles(self) -> list:
        """Every metatile name the family refers to, in a stable order."""
        out = []
        for n in ([self.paints, self.ground] + sorted(set(self.masks.values()))
                  + list(self.members) + list(self.variants)):
            if n and n not in out:
                out.append(n)
        return out

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "mode": self.mode,
                "paints": self.paints, "ground": self.ground,
                "edge_is": self.edge_is, "precedence": self.precedence,
                "protected": list(self.protected),
                "variants": list(self.variants),
                "masks": {str(k): v for k, v in sorted(self.masks.items())},
                "note": self.note, "collision_note": self.collision_note}


class RuleSet:
    """A loaded rule file: families, and the protection they all respect."""

    def __init__(self, data, source=None):
        self.source = str(source) if source else "(inline)"
        self.version = int(data.get("version", 0))
        if self.version != 1:
            raise RuleError(f"{self.source}: rule format version "
                            f"{self.version!r}; this build reads version 1")
        self.name = data.get("name") or "(unnamed)"
        self.tileset = data.get("tileset")
        self.families = {}
        for key, spec in (data.get("families") or {}).items():
            self.families[key] = Family(key, spec)
        if not self.families:
            raise RuleError(f"{self.source}: no families")
        #: Metatiles no family may ever change, from every family's list. A
        #: bridge declared protected by the river is protected from the road
        #: too -- protection is a property of the cell, not of the brush.
        self.protected = set()
        for f in self.families.values():
            self.protected.update(f.protected)
        self.provision = data.get("provision") or {}

    @classmethod
    def load(cls, path) -> "RuleSet":
        p = pathlib.Path(path)
        try:
            data = json.loads(p.read_text())
        except OSError as exc:
            raise RuleError(f"{p}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RuleError(f"{p}: not valid JSON -- {exc}") from exc
        return cls(data, source=p)

    def family(self, key) -> Family:
        f = self.families.get(key)
        if f is None:
            raise RuleError(f"no terrain brush named {key!r}; this rule set "
                            f"has {', '.join(sorted(self.families))}")
        return f

    def missing(self, tileset) -> dict:
        """`{family: [metatile, ...]}` the active tileset does not define.

        Checked BEFORE a brush runs, so a missing variant is reported as
        locations and a fallback rather than discovered as a broken cell.
        """
        have = {mt.get("name") for mt in (tileset.get("metatiles") or [])}
        out = {}
        for key, f in sorted(self.families.items()):
            gap = [n for n in f.needed_metatiles() if n not in have]
            if gap:
                out[key] = gap
        return out

    def as_dict(self) -> dict:
        return {"name": self.name, "source": self.source,
                "version": self.version,
                "protected": sorted(self.protected),
                "families": {k: f.as_dict()
                             for k, f in sorted(self.families.items())}}


# ---------------------------------------------------------------- the grid --

class Grid:
    """The map as metatile NAMES, with the legend resolved once.

    Everything below works in names rather than legend characters, because a
    rule set names metatiles and a map may spell the same metatile with
    different characters -- or, after a local copy, spell it with the same
    character and mean something else.
    """

    #: Characters a legend entry may be spelled with, in the order they are
    #: handed out. Deliberately conservative: no quote, backslash, space or
    #: brace, because a map file is JSON and a legend key is read by eye.
    POOL = ("abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789"
            "+-*/=<>()[]{}!?@$%&^_|~:;,.#")

    def __init__(self, rows, legend, name="", allow_new=False):
        self.rows = [list(r) for r in rows]
        self.legend = dict(legend or {})
        self.name = name
        #: A MAP GAINS A LEGEND ENTRY ONLY WHEN A CELL NEEDS ONE. The starter
        #: rules name 92 map tiles; a map that uses eight of them should carry
        #: eight legend entries, not ninety-two. Entries are allocated here
        #: while a plan runs and reported back so the caller can apply them as
        #: part of the same undoable edit.
        self.allow_new = allow_new
        self.added_legend = {}
        self.height = len(self.rows)
        self.width = len(self.rows[0]) if self.rows else 0
        #: metatile name -> the legend character that spells it. First wins,
        #: so a map with two characters for one metatile is stable.
        self.char_for = {}
        for ch, mt in sorted(self.legend.items()):
            self.char_for.setdefault(mt, ch)

    def inside(self, x, y) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def at(self, x, y):
        """The metatile name at a cell, or None outside the map."""
        if not self.inside(x, y):
            return None
        return self.legend.get(self.rows[y][x])

    def spell(self, metatile):
        """The legend character for a metatile, allocating one if allowed."""
        ch = self.char_for.get(metatile)
        if ch is not None:
            return ch
        if not self.allow_new:
            return None
        used = set(self.legend)
        for candidate in self.POOL:
            if candidate not in used:
                self.legend[candidate] = metatile
                self.char_for[metatile] = candidate
                self.added_legend[candidate] = metatile
                return candidate
        raise RuleError(
            f"{self.name or 'this map'} has no spare legend character left: "
            f"all {len(self.POOL)} are in use. Remove map tiles this map does "
            f"not use before adding more.")

    def can_spell(self, metatile) -> bool:
        return metatile in self.char_for or (
            self.allow_new and len(self.legend) < len(self.POOL))

    def set(self, x, y, metatile) -> bool:
        ch = self.spell(metatile)
        if ch is None:
            raise RuleError(f"{self.name or 'this map'} has no legend entry "
                            f"for metatile {metatile!r}")
        if self.rows[y][x] == ch:
            return False
        self.rows[y][x] = ch
        return True

    def as_rows(self) -> list:
        return ["".join(r) for r in self.rows]


# ------------------------------------------------------------ the masking --

def _outranking_family(ruleset, fam, name):
    """The family that owns this metatile and outranks `fam`, if any."""
    if name is None or fam.is_terrain(name) or fam.is_ground(name):
        return None
    for other in ruleset.families.values():
        if other is fam or other.precedence <= fam.precedence:
            continue
        if other.is_terrain(name):
            return other
    return None


def _is(grid, fam, x, y, ruleset) -> bool:
    """Does the cell at (x, y) read as this family's terrain?

    Outside the map is decided by `edge_is`. A cell claimed by a
    higher-precedence family reads as foreign, which is what keeps a road
    crossing a river from being eaten by the river's own shaping.
    """
    if not grid.inside(x, y):
        return fam.edge_is == "same"
    name = grid.at(x, y)
    if name is None:
        return False
    if name in ruleset.protected:
        # A protected cell is neither terrain nor ground: it is a deliberate
        # exception, and it connects to nothing automatically.
        return False
    if fam.is_terrain(name):
        return True
    for other in ruleset.families.values():
        if other is fam or other.precedence <= fam.precedence:
            continue
        if other.is_terrain(name):
            return False
    return False


def self_mask(grid, fam, x, y, ruleset) -> int:
    """Which orthogonal neighbours are the same terrain. N=1 E=2 S=4 W=8."""
    m = 0
    for (dx, dy), bit in SELF_BITS.items():
        if _is(grid, fam, x + dx, y + dy, ruleset):
            m |= bit
    return m


def fringe_mask(grid, fam, x, y, ruleset) -> int:
    """Which QUADRANTS of this ground cell touch the painted terrain.

    A quadrant touches it when any of the three neighbours meeting at that
    corner is the terrain -- the two orthogonals and the diagonal. That is why
    fringe mode is eight-way: a river passing diagonally has to show on the
    corner of the cell it passes.
    """
    m = 0
    for quad, touches in FRINGE_TOUCH.items():
        for dx, dy in touches:
            if _is(grid, fam, x + dx, y + dy, ruleset):
                m |= FRINGE_BITS[quad]
                break
    return m


# ------------------------------------------------------------- variation ---

def variant_index(map_name, x, y, salt, count) -> int:
    """A stable decorative choice. THE SAME CELL ALWAYS GETS THE SAME ONE.

    Hashed from the map, the cell and a per-cell salt rather than drawn from a
    random source, so it survives a reload, an unrelated edit and an undo
    without being stored for every cell. A deliberate reroll increments the
    salt, which is stored -- and only for the cells that were rerolled.
    """
    if count <= 0:
        return 0
    key = f"{map_name}:{x}:{y}:{salt}".encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:4], "big") % count


# ----------------------------------------------------------------- plans ---

class Change:
    """One cell this operation would change, and why."""

    __slots__ = ("x", "y", "was", "now", "reason", "family")

    def __init__(self, x, y, was, now, reason, family):
        self.x, self.y = x, y
        self.was, self.now = was, now
        self.reason = reason            # "painted" | "shaped" | "variant"
        self.family = family

    def as_dict(self) -> dict:
        return {"cell": [self.x, self.y], "was": self.was, "now": self.now,
                "reason": self.reason, "family": self.family}


class Plan:
    """What a terrain gesture would do, before it does any of it.

    `changes` is every cell that would change, INCLUDING the ones outside the
    stroke -- the whole point of a preview is that the automatic changes are in
    it. `blocked` and `skipped` say what was refused and why.
    """

    def __init__(self, family, changes, blocked=None, skipped=None,
                 fallbacks=None, added_legend=None):
        self.family = family
        self.changes = changes
        self.blocked = blocked or []
        self.skipped = skipped or []
        self.fallbacks = fallbacks or []
        #: Legend entries this plan had to allocate, so the caller can apply
        #: them in the same undoable edit and report them.
        self.added_legend = dict(added_legend or {})

    @property
    def ok(self) -> bool:
        return not self.blocked

    def cells(self) -> list:
        return [[c.x, c.y] for c in self.changes]

    def as_dict(self) -> dict:
        return {
            "family": self.family,
            "ok": self.ok,
            "changes": [c.as_dict() for c in self.changes],
            "painted": sum(1 for c in self.changes if c.reason == "painted"),
            "shaped": sum(1 for c in self.changes if c.reason == "shaped"),
            "blocked": list(self.blocked),
            "skipped": [list(s) for s in self.skipped],
            "fallbacks": list(self.fallbacks),
            "added_legend": dict(self.added_legend),
        }


def _diff(grid, watch, stroke, family_key) -> list:
    """The cells that really differ, in a stable order, each reported once.

    `reason` says whether the designer asked for the cell directly or the rule
    reached it -- the distinction the guide calls "manual painting" versus
    "automatic neighbour changes", and the one a preview has to make.
    """
    out = []
    for (x, y) in sorted(watch):
        was = watch[(x, y)]
        now = grid.at(x, y)
        if now == was:
            continue
        out.append(Change(x, y, was, now,
                          "painted" if (x, y) in stroke else "shaped",
                          family_key))
    return out


def _shaping_targets(fam, cells) -> set:
    """The cells whose shape could have changed, and no more than those.

    ONLY THE AFFECTED CELLS AND THEIR NECESSARY NEIGHBOURS. A rule that
    recomputed the whole map would be correct and useless: on a 255x128 map it
    is 32,640 cells per stroke. Self-shaping reaches one ring; fringe shaping
    reaches one ring too, because a quadrant looks at most one cell away.
    """
    out = set()
    for x, y in cells:
        out.add((x, y))
        for dx, dy in EIGHT:
            out.add((x + dx, y + dy))
    return out


def plan_paint(grid, ruleset, family_key, cells, pins=(), variants=None,
               map_name=None, have_metatiles=None) -> Plan:
    """Paint `cells` with a family and shape everything that follows.

    Pins are cells the designer has fixed by hand: they are never changed by
    automatic shaping, and painting one directly is refused rather than
    silently ignored, because a designer who clicks a pinned cell meant
    something and deserves to be told which.
    """
    fam = ruleset.family(family_key)
    pinned = {(int(x), int(y)) for x, y in pins}
    variants = dict(variants or {})
    name = map_name or grid.name
    changes, blocked, skipped, fallbacks = [], [], [], []

    # TWO SEPARATE PRECONDITIONS, and conflating them let a brush run with
    # artwork that did not exist. A legend entry can always be ALLOCATED, so
    # `can_spell` says nothing about whether the tileset actually defines the
    # metatile -- and painting a cell with a legend entry pointing at nothing
    # produces INVALID_METATILE at the validation gate instead of a refusal
    # here, which is far too late to be useful.
    for needed in fam.needed_metatiles():
        if have_metatiles is not None and needed not in have_metatiles:
            blocked.append(
                f"this project's artwork has no map tile {needed!r}, which "
                f"the {fam.label} brush needs")
        elif not grid.can_spell(needed):
            blocked.append(
                f"{grid.name or 'this map'} has no spare legend character for "
                f"the map tile {needed!r}")
    if blocked:
        return Plan(family_key, [], blocked, skipped, fallbacks)

    # WHAT CHANGED IS A DIFF, NOT A LOG. The work below touches a cell more
    # than once -- a new road cell is set to the fully-connected shape and then
    # corrected to its real one -- and reporting each touch would make the
    # preview disagree with the result and make a second, identical pass look
    # like ten changes. So the before state is recorded, the work is done, and
    # the changes are the difference.
    watch = {}
    stroke = set()

    def remember(cx, cy):
        if grid.inside(cx, cy) and (cx, cy) not in watch:
            watch[(cx, cy)] = grid.at(cx, cy)

    # ---- 1. the stroke itself -------------------------------------------
    painted = []
    for raw in cells:
        x, y = int(raw[0]), int(raw[1])
        if not grid.inside(x, y):
            continue
        was = grid.at(x, y)
        if was in ruleset.protected:
            skipped.append((x, y, f"{was} is protected: a deliberate crossing "
                                  f"is never overwritten"))
            continue
        if (x, y) in pinned:
            skipped.append((x, y, "pinned by hand; release the pin to paint "
                                  "over it"))
            continue
        # PRECEDENCE PROTECTS A PATH THROUGH THE TREES. A brush does not paint
        # over terrain that outranks it, even inside its own stroke: dragging
        # a forest across a road leaves the road, which is what "support
        # clearings and preserve paths through trees" has to mean if it means
        # anything. Erase the road first to put forest there deliberately.
        outranks = _outranking_family(ruleset, fam, was)
        if outranks is not None:
            skipped.append((x, y, f"{was} belongs to {outranks.label}, which "
                                  f"outranks {fam.label}; erase it first to "
                                  f"put {fam.label.lower()} here"))
            continue
        painted.append((x, y))
        stroke.add((x, y))

    for x, y in _shaping_targets(fam, painted):
        remember(x, y)

    for x, y in painted:
        # A cell already belonging to this family is left for the shaping step
        # to settle. Forcing it to the fully-connected shape first and then
        # correcting it is the same answer by a longer route, and it is what
        # made a repeat pass report changes it had not really made.
        if fam.is_terrain(grid.at(x, y)):
            continue
        if grid.can_spell(fam.paints):
            grid.set(x, y, fam.paints)

    # ---- 2. everything whose shape now follows ---------------------------
    for x, y in sorted(_shaping_targets(fam, painted)):
        if not grid.inside(x, y) or (x, y) in pinned:
            continue
        was = grid.at(x, y)
        if was in ruleset.protected:
            continue
        want = _shape_for(grid, ruleset, fam, x, y, was, name, variants)
        if want is None or want == was:
            continue
        if not grid.can_spell(want):
            # THE AFFECTED LOCATION AND A VALID FALLBACK, not a broken cell.
            fallbacks.append({"cell": [x, y], "wanted": want, "used": was,
                              "why": "this project's artwork has no such map "
                                     "tile, so the cell was left as it was"})
            continue
        grid.set(x, y, want)

    changes = _diff(grid, watch, stroke, family_key)

    return Plan(family_key, changes, blocked, skipped, fallbacks,
                grid.added_legend)


def _shape_for(grid, ruleset, fam, x, y, was, map_name, variants):
    """The metatile this cell should hold, or None to leave it alone."""
    if fam.mode == "self":
        if not fam.is_terrain(was):
            return None
        return fam.masks.get(self_mask(grid, fam, x, y, ruleset))
    # fringe: only ground cells are shaped, and only by this family.
    if not fam.is_ground(was):
        return None
    mask = fringe_mask(grid, fam, x, y, ruleset)
    if mask == 0:
        # No contact left -- fall back to plain ground, which is how erasing a
        # river segment repairs the bank it used to need.
        if was != fam.ground and was in fam.masks.values():
            return _varied(fam, grid, x, y, map_name, variants, fam.ground)
        return None
    return fam.masks.get(mask)


def _varied(fam, grid, x, y, map_name, variants, base):
    """`base`, or one of its declared decorative alternatives."""
    if not fam.variants:
        return base
    options = [base] + [v for v in fam.variants if v != base]
    salt = variants.get(f"{x},{y}", 0)
    return options[variant_index(map_name, x, y, salt, len(options))]


def plan_erase(grid, ruleset, family_key, cells, pins=(), variants=None,
               map_name=None, have_metatiles=None) -> Plan:
    """Remove a family from `cells` and repair what is left.

    Erasing is painting the family's ground, then shaping -- which is why the
    remaining connections repair themselves rather than being left as dangling
    ends.
    """
    fam = ruleset.family(family_key)
    ground = fam.ground or (fam.masks.get(0) if fam.mode == "self" else None)
    if not ground:
        raise RuleError(f"the {fam.label} brush has no ground to erase to; "
                        f"the rule set must name one")
    pinned = {(int(x), int(y)) for x, y in pins}
    name = map_name or grid.name
    changes, skipped, fallbacks = [], [], []
    if (have_metatiles is not None and ground not in have_metatiles) \
            or not grid.can_spell(ground):
        return Plan(family_key, [],
                    [f"this project's artwork has no map tile {ground!r} to "
                     f"erase to"], skipped, fallbacks)

    watch, stroke = {}, set()

    def remember(cx, cy):
        if grid.inside(cx, cy) and (cx, cy) not in watch:
            watch[(cx, cy)] = grid.at(cx, cy)

    cleared = []
    for raw in cells:
        x, y = int(raw[0]), int(raw[1])
        if not grid.inside(x, y):
            continue
        was = grid.at(x, y)
        if was in ruleset.protected:
            skipped.append((x, y, f"{was} is protected"))
            continue
        if (x, y) in pinned:
            skipped.append((x, y, "pinned by hand"))
            continue
        if not (fam.is_terrain(was) or fam.is_ground(was)):
            continue
        cleared.append((x, y))
        stroke.add((x, y))

    for x, y in _shaping_targets(fam, cleared):
        remember(x, y)

    for x, y in cleared:
        want = _varied(fam, grid, x, y, name, dict(variants or {}), ground)
        if not grid.can_spell(want):
            want = ground
        grid.set(x, y, want)

    for x, y in sorted(_shaping_targets(fam, cleared)):
        if not grid.inside(x, y) or (x, y) in pinned:
            continue
        was = grid.at(x, y)
        if was in ruleset.protected:
            continue
        want = _shape_for(grid, ruleset, fam, x, y, was, name,
                          dict(variants or {}))
        if want is None or want == was or not grid.can_spell(want):
            continue
        grid.set(x, y, want)

    changes = _diff(grid, watch, stroke, family_key)

    return Plan(family_key, changes, [], skipped, fallbacks,
                grid.added_legend)


def plan_reroll(grid, ruleset, family_key, cells, variants, pins=(),
                map_name=None) -> tuple:
    """`(Plan, variants)` -- a deliberate new decorative choice for a selection.

    The salt is what changes, and it is stored per cell. Nothing else about the
    rule changes, so a reroll cannot alter walkability or shape.
    """
    fam = ruleset.family(family_key)
    if not fam.variants:
        raise RuleError(f"the {fam.label} brush has no decorative "
                        f"alternatives to reroll")
    pinned = {(int(x), int(y)) for x, y in pins}
    name = map_name or grid.name
    out = dict(variants or {})
    changes = []
    options_base = fam.ground or fam.paints
    for raw in sorted({(int(c[0]), int(c[1])) for c in cells}):
        x, y = raw
        if not grid.inside(x, y) or (x, y) in pinned:
            continue
        was = grid.at(x, y)
        if was in ruleset.protected:
            continue
        if was != options_base and was not in fam.variants:
            continue
        key = f"{x},{y}"
        out[key] = int(out.get(key, 0)) + 1
        want = _varied(fam, grid, x, y, name, out, options_base)
        if grid.can_spell(want) and want != was and grid.set(x, y, want):
            changes.append(Change(x, y, was, want, "variant", family_key))
    return Plan(family_key, changes, added_legend=grid.added_legend), out


# -------------------------------------------------------------- provision --

def provision_plan(ruleset, tileset, family_keys=None) -> dict:
    """The metatiles a rule set needs that the tileset does not have.

    NOTHING IS GENERATED SILENTLY. This returns a plan -- what would be added,
    built from which existing 8x8 tiles, and what it costs -- for a caller to
    show and a designer to accept. `new_tiles` is always empty by design: the
    starter rules assemble every shape from tiles the artwork already has, so
    automation costs metatile slots and NO graphics memory at all.
    """
    have = {mt.get("name") for mt in (tileset.get("metatiles") or [])}
    have_tiles = set(tileset.get("tiles") or [])
    recipes = ruleset.provision.get("metatiles") or {}
    keys = family_keys or sorted(ruleset.families)
    want, missing_recipe, missing_tiles = [], [], []
    for key in keys:
        fam = ruleset.family(key)
        for name in fam.needed_metatiles():
            if name in have or any(w["name"] == name for w in want):
                continue
            recipe = recipes.get(name)
            if not recipe:
                missing_recipe.append(name)
                continue
            gaps = [t for t in recipe.get("tiles", []) if t not in have_tiles]
            if gaps:
                missing_tiles.append({"metatile": name, "tiles": sorted(set(gaps))})
                continue
            want.append({"name": name, **recipe, "for": key})
    return {
        "add": want,
        "new_metatiles": len(want),
        "new_tiles": 0,
        "missing_recipe": missing_recipe,
        "missing_tiles": missing_tiles,
        "why": ("every shape is assembled from 8x8 tiles the artwork already "
                "has, so this costs map-tile slots and no graphics memory"),
    }
