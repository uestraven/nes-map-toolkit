"""AI-proposed map changes: preview first, apply second, never blind.

THE APPROVED WORKFLOW IS "AI PROPOSES, THE EXECUTIVE DISPOSES", and a proposal
format that could be applied without being seen would quietly invert it. So a
proposal is a FILE, not a function call, and applying one is three steps the
toolkit keeps separate:

  1. `load` and `preview`  -- what would change, cell by cell, before/after.
  2. `staleness`           -- whether the map is still the one the proposal
                              was computed against.
  3. `apply`               -- a single undoable edit on the document.

STALENESS IS THE WHOLE POINT OF STEP 5. A proposal carries `base_revision`,
the content hash of the map it was computed from. If the Executive has edited
a cell by hand since, the hash no longer matches and the proposal is STALE.
`apply` REFUSES it. There is no silent-overwrite path in this module -- the
caller must pass `force=True`, which is recorded in the applied edit's label,
so an override is a decision with a name on it rather than a default.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import re

from . import document, engineio

FORMAT = "nesmap-proposal/1"


class ProposalError(Exception):
    pass


def make(doc: document.MapDocument, cells, summary: str,
         author: str = "ai", rationale: str = "") -> dict:
    """Build a proposal against a document's CURRENT revision.

    `cells` is `[(x, y, char), ...]`. Cells that already hold the proposed
    character are kept, not filtered: a proposal is a statement about the
    intended end state, and dropping the no-ops would make an identical
    re-proposal look like a different one.
    """
    return {
        "format": FORMAT,
        "map": doc.name,
        "base_revision": doc.revision,
        "created": datetime.datetime.now(datetime.timezone.utc)
                           .replace(microsecond=0).isoformat(),
        "author": author,
        "summary": summary,
        "rationale": rationale,
        "cells": [[int(x), int(y), ch] for x, y, ch in cells],
    }


def save(prop: dict, path) -> pathlib.Path:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(engineio.dump_json(prop))
    return path


def load(path) -> dict:
    prop = json.loads(pathlib.Path(path).read_text())
    if prop.get("format") != FORMAT:
        raise ProposalError(
            f"{path}: format is {prop.get('format')!r}, expected {FORMAT!r}")
    for key in ("map", "base_revision", "cells"):
        if key not in prop:
            raise ProposalError(f"{path}: proposal has no {key!r}")
    prop["_path"] = str(path)
    return prop


def staleness(prop: dict, doc: document.MapDocument) -> dict:
    """Is this proposal still about the map in front of us?

    Three outcomes and they are different:

      * `wrong_map`  -- it is a proposal for another map entirely.
      * `stale`      -- same map, but it has changed since the proposal was
                        computed. The newer revision is the Executive's and
                        must not be overwritten silently.
      * `current`    -- safe to apply.
    """
    if prop["map"] != doc.name:
        return {"state": "wrong_map", "stale": True,
                "message": (f"the proposal is for map {prop['map']!r}, the "
                            f"open document is {doc.name!r}")}
    if prop["base_revision"] != doc.revision:
        return {
            "state": "stale", "stale": True,
            "base_revision": prop["base_revision"],
            "current_revision": doc.revision,
            "saved_revision": doc.saved_revision,
            "message": (
                f"STALE PROPOSAL. It was computed against revision "
                f"{prop['base_revision']} of {doc.name!r}; the document is now "
                f"at {doc.revision}. The map has been edited since the "
                f"proposal was made, so applying it would overwrite the newer "
                f"revision. Regenerate the proposal, or apply it deliberately "
                f"with force"),
        }
    return {"state": "current", "stale": False,
            "message": f"current against revision {doc.revision}"}


def preview(prop: dict, doc: document.MapDocument) -> dict:
    """Cell-by-cell before/after, plus what it does to the byte ledger.

    Rows are produced for every proposed cell including the no-ops, flagged, so
    a reviewer can see a proposal that mostly agrees with the map as mostly
    agreeing rather than as a hundred silent changes.
    """
    from . import capacity
    rows, changed = [], 0
    legend = doc.map.get("legend") or {}
    for x, y, ch in prop["cells"]:
        if not (0 <= x < doc.width and 0 <= y < doc.height):
            rows.append({"cell": [x, y], "before": None, "after": ch,
                         "status": "outside the map"})
            continue
        before = doc.char_at(x, y)
        if ch not in legend:
            rows.append({"cell": [x, y], "before": before, "after": ch,
                         "status": f"character {ch!r} is not in the legend"})
            continue
        status = "unchanged" if before == ch else "change"
        changed += status == "change"
        rows.append({
            "cell": [x, y], "before": before, "after": ch, "status": status,
            "before_metatile": legend.get(before),
            "after_metatile": legend.get(ch),
        })
    bad = [r for r in rows if r["status"] not in ("change", "unchanged")]
    return {
        "map": doc.name,
        "summary": prop.get("summary", ""),
        "rationale": prop.get("rationale", ""),
        "rows": rows,
        "changed": changed,
        "unchanged": sum(1 for r in rows if r["status"] == "unchanged"),
        "rejected": bad,
        "applicable": not bad,
        # The ledger is UNCHANGED by a paint: tile data is width x height
        # whether or not a cell was repainted. Stated rather than omitted,
        # because an author who has read the capacity table will ask.
        "ledger_delta": 0,
        "ledger": capacity.map_encoded_bytes(doc.map),
        "staleness": staleness(prop, doc),
    }


def format_preview(pv: dict, limit: int = 40) -> str:
    out = [f"proposal for {pv['map']!r}: {pv['summary']}"]
    if pv["rationale"]:
        out.append(f"  rationale: {pv['rationale']}")
    st = pv["staleness"]
    out.append(f"  {st['state'].upper()}: {st['message']}")
    out.append(f"  {pv['changed']} cell(s) would change, "
               f"{pv['unchanged']} already match, "
               f"{len(pv['rejected'])} rejected")
    out.append(f"  encoded size is unchanged at {pv['ledger']['total']} bytes "
               f"(tile data is width x height regardless of what is painted)")
    shown = [r for r in pv["rows"] if r["status"] != "unchanged"][:limit]
    for r in shown:
        if r["status"] == "change":
            out.append(f"    ({r['cell'][0]:>3},{r['cell'][1]:>3})  "
                       f"{r['before']!r} {r['before_metatile']} -> "
                       f"{r['after']!r} {r['after_metatile']}")
        else:
            out.append(f"    ({r['cell'][0]:>3},{r['cell'][1]:>3})  REJECTED: "
                       f"{r['status']}")
    extra = len([r for r in pv["rows"] if r["status"] != "unchanged"]) - len(shown)
    if extra > 0:
        out.append(f"    ... and {extra} more")
    return "\n".join(out)


def apply(prop: dict, doc: document.MapDocument, force: bool = False) -> dict:
    """Apply as ONE undoable edit, refusing a stale proposal unless forced.

    Returns a report. Raises `ProposalError` on a refusal, so a caller that
    ignores return values still cannot overwrite a newer revision by accident.
    """
    st = staleness(prop, doc)
    if st["stale"] and not force:
        raise ProposalError(st["message"])
    pv = preview(prop, doc)
    if not pv["applicable"]:
        raise ProposalError(
            f"the proposal cannot be applied to {doc.name!r}: "
            + "; ".join(f"({r['cell'][0]},{r['cell'][1]}) {r['status']}"
                        for r in pv["rejected"]))
    before_revision = doc.revision
    count = doc.paint_many([(x, y, ch) for x, y, ch in prop["cells"]],
                           source="proposal" + ("-forced" if st["stale"] else ""))
    return {
        "applied": True,
        "forced": bool(st["stale"] and force),
        "cells_changed": count,
        "revision_before": before_revision,
        "revision_after": doc.revision,
        "staleness": st,
    }


# ===================================================================== v2 ===
#
# SEMANTIC PROPOSALS. Version 1 above is a list of cells: an assistant that
# wrote one had to know this project's legend characters, and a proposal made
# for the Watermill tileset could not be applied to anything else. It stays,
# unchanged, because files of that shape exist and the regression suite for
# them is part of what MAP-1 bought.
#
# Version 2 says what to BUILD instead of which characters to write: a road
# along these points, a grove in this rectangle, a cottage here with its door
# facing south, a path from that door to the street. Studio resolves every one
# of those against the ACTIVE project's own terrain rules and building presets,
# so the same proposal applies to a project with a different legend, and an
# operation naming something this project does not have is refused by name
# rather than written as a broken cell.
#
# WHAT AN ASSISTANT MAY AND MAY NOT DECIDE. It chooses geometry and intent. It
# does not compute hashes, invent identifiers, choose legend characters, name
# metatiles, or decide whether something is legal: every identifier it uses is
# one Studio issued in the brief and must be echoed back verbatim, and every
# refusal below is made here, against this project, after the file arrives.
#
# EVERYTHING ARRIVING FROM OUTSIDE IS DATA. Not a program, not a path, not a
# template. It is bounded before it is iterated, its labels are plain text, and
# nothing in it is ever executed, fetched or opened.

BRIEF_FORMAT = "nesmap-brief/1"
SEMANTIC_FORMAT = "nesmap-proposal/2"
SCHEMA_ID = "https://nes-map-toolkit.local/schema/nesmap-proposal-2.json"

#: The five things a proposal may ask for. Each one is expressed with the
#: project's own brushes and presets, and each one goes through the SAME
#: terrain and building code a designer's own gesture goes through.
ACTIONS = ("route", "area", "clear", "building", "approach")

ACTION_NOTES = {
    "route": "a connected line -- a road, a river, a path, a fence -- through "
             "two or more points, joined in order",
    "area": "a filled rectangle of one brush: a wood, a clearing's paving, a "
            "public square",
    "clear": "erase one brush's terrain from a rectangle, repairing what it "
             "leaves behind",
    "building": "one building from a preset, placed whole or not at all",
    "approach": "a walkable way from a building's door to somewhere a player "
                "can already reach",
}

#: BOUNDS, CHECKED BEFORE ANYTHING IS ALLOCATED OR ITERATED. A proposal is a
#: file from outside: it may be enormous, deeply nested, or ask for a thousand
#: operations each covering the whole map. Every one of these is measured
#: first, in the order written here, and the refusal names the limit.
LIMITS = {
    "max_bytes": 256 * 1024,
    "max_depth": 12,
    "max_operations": 64,
    "max_points": 64,
    "max_rect_cells": 4096,
    "max_planned_cells": 20000,
    "max_string": 2000,
    "max_label": 120,
    "max_id": 64,
}

_ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")


class Context:
    """Everything a proposal is resolved against, gathered once.

    Built by the session, because the session is the only thing that knows all
    of it; passed as data so that this module stays testable on its own and
    cannot reach back into the editor.
    """

    def __init__(self, *, authored, tileset, rules, presets, pins=(),
                 selection=None, protections=None, brief_id=None,
                 map_names=(), limits=None, bank_bytes=None):
        self.authored = authored
        self.tileset = tileset
        self.rules = rules
        self.presets = presets
        self.pins = [tuple(p) for p in pins]
        self.selection = tuple(selection) if selection else None
        self.protections = protections or {}
        self.brief_id = brief_id
        self.map_names = tuple(map_names)
        self.limits = limits or {}
        self.bank_bytes = bank_bytes

    @property
    def name(self):
        return self.authored.get("name")

    @property
    def width(self):
        return int(self.authored.get("width") or 0)

    @property
    def height(self):
        return int(self.authored.get("height") or 0)

    @property
    def revision(self):
        return document.revision(self.authored)

    def region(self) -> tuple:
        """The authorized rectangle, as (x0, y0, x1, y1) inclusive.

        A whole-map proposal is the whole map, said explicitly rather than left
        as None, because "no selection" and "the whole map" must plan the same
        way and the boundary check has to have an edge to compare against.
        """
        if self.selection:
            x0, y0, x1, y1 = self.selection
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        return (0, 0, max(0, self.width - 1), max(0, self.height - 1))


# ------------------------------------------------------------- the brief ---

def brief(ctx: Context, ask: str = "") -> dict:
    """What an assistant needs to answer usefully, and nothing else.

    WHAT GOES IN. The map and period, its size, the coordinate convention, the
    region the designer selected, the terrain inside it and a ring of context
    just outside, the squares that must not be touched, the brushes and
    building presets THIS project actually has, and the contract for a reply.

    WHAT STAYS OUT, by construction rather than by filtering afterwards: file
    paths, the project's location, credentials, other maps' contents, the
    narrative, the character roster, and anything else nobody needs to draw a
    street. The designer can read the whole thing before it leaves Studio --
    and sharing it remains something they do by hand.
    """
    x0, y0, x1, y1 = ctx.region()
    legend = dict(ctx.authored.get("legend") or {})
    rows = ctx.authored.get("rows") or []
    collide = {mt.get("name"): mt
               for mt in (ctx.tileset.get("metatiles") or [])}

    def terrain_at(x, y):
        if not (0 <= y < len(rows) and 0 <= x < len(rows[y])):
            return None
        return legend.get(rows[y][x])

    #: The selection as metatile NAMES, one row per line. Names, not legend
    #: characters: an assistant that was shown '#' would have to guess, and a
    #: proposal written in characters is the version-1 mistake again.
    inside = [[terrain_at(x, y) for x in range(x0, x1 + 1)]
              for y in range(y0, y1 + 1)]
    #: One ring outside, so a road can be asked to meet what is already there.
    ring = []
    for y in range(y0 - 1, y1 + 2):
        for x in range(x0 - 1, x1 + 2):
            if x0 <= x <= x1 and y0 <= y <= y1:
                continue
            name = terrain_at(x, y)
            if name is not None:
                ring.append({"at": [x, y], "terrain": name,
                             "walkable": _walkable(collide.get(name))})

    brushes = []
    if ctx.rules is not None:
        missing = ctx.rules.missing(ctx.tileset)
        for key, fam in sorted(ctx.rules.families.items()):
            brushes.append({
                "brush": key,
                "label": fam.label,
                "connects": fam.mode == "self",
                "paints": fam.paints,
                "walkable": _walkable(collide.get(fam.paints)),
                "ready": key not in missing,
                "unavailable_because": missing.get(key) or [],
                "note": fam.note or "",
            })
    presets = []
    if ctx.presets is not None:
        gaps = ctx.presets.missing(ctx.tileset)
        for key, p in sorted(ctx.presets.presets.items()):
            presets.append({
                "preset": key, "label": p.label,
                "min_size": [p.min_w, p.min_h],
                "max_size": [p.max_w, p.max_h],
                "resizable": p.resizable,
                "door_sides": list(p.door_sides),
                "ready": key not in gaps,
                "unavailable_because": gaps.get(key) or [],
            })

    out = {
        "format": BRIEF_FORMAT,
        "generated_by": "NES Map Toolkit Studio",
        "note": ("A DESIGN BRIEF, not an instruction to run anything. Give it "
                 "to an assistant with the prompt beside it and bring the "
                 "reply back to Studio, which checks every word of it against "
                 "this project before anything changes."),
        # ---- what must come back verbatim -----------------------------
        "echo_these_verbatim": {
            "map": ctx.name,
            "base_revision": ctx.revision,
            "brief_id": ctx.brief_id,
        },
        "echo_note": ("Copy these three values into the reply exactly as they "
                      "appear. Studio computes every hash itself and will "
                      "refuse a reply whose values it did not issue."),
        # ---- the map -----------------------------------------------------
        "map": {
            "name": ctx.name,
            "display_name": ctx.authored.get("$editor", {}).get(
                "display_name") or ctx.name,
            "period": ctx.authored.get("$editor", {}).get("period"),
            "kind": ctx.authored.get("$editor", {}).get("kind"),
            "width": ctx.width,
            "height": ctx.height,
        },
        "coordinates": ("[x, y], zero-based, x to the RIGHT and y DOWNWARD. "
                        "(0,0) is the top-left square. One square is one "
                        "16x16 metatile. Rectangles are [x0, y0, x1, y1] and "
                        "include both corners."),
        "selection": {
            "whole_map": ctx.selection is None,
            "rect": [x0, y0, x1, y1],
            "width": x1 - x0 + 1,
            "height": y1 - y0 + 1,
            "rule": ("EVERY square a proposal writes must be inside this "
                     "rectangle, including squares the automatic shaping "
                     "touches. Studio will not widen it for you; it will show "
                     "you where the work wanted to go and ask."),
        },
        "terrain_in_selection": {
            "origin": [x0, y0],
            "rows": inside,
            "note": "metatile names, row by row, from the origin above",
        },
        "context_outside_selection": ring,
        "protected": _brief_protections(ctx),
        "brushes": brushes,
        "buildings": presets,
        "actions": [{"action": a, "what": ACTION_NOTES[a]} for a in ACTIONS],
        "limits": {k: LIMITS[k] for k in
                   ("max_operations", "max_points", "max_rect_cells",
                    "max_planned_cells")},
        "reply_contract": reply_contract(),
        "example": example_proposal(ctx),
        "request": str(ask or ""),
    }
    return out


def _walkable(metatile):
    """Can a player stand on this metatile? `None` when the project has none.

    THE PROJECT'S OWN COLLISION FUNCTION, not a comparison against the
    collision string: `validate.WALKABLE` is a set of the engine's numeric
    classes, and comparing the authored word against it quietly answered "no"
    for every metatile in the toolkit.
    """
    from . import validate
    if not metatile:
        return None
    try:
        return validate.collision_of(metatile) in validate.WALKABLE
    except (KeyError, ValueError):
        return None


def _brief_protections(ctx: Context) -> dict:
    """The squares a proposal must leave alone, each with its reason.

    Said as DATA with reasons rather than as a bare list, because an assistant
    told only "do not touch (14,12)" will route around it badly; one told "a
    bridge is there and the player needs it" will route to it.
    """
    p = ctx.protections or {}
    out = {
        "pins": [{"at": list(c), "why": "the designer pinned this square"}
                 for c in ctx.pins],
        "note": ("Studio refuses any operation that writes one of these, and "
                 "refuses it by name. Build up to them, not over them."),
    }
    for key, label in (("spawn", "the player starts here"),
                       ("npcs", "a character is standing here"),
                       ("doors", "a door leads out of this square"),
                       ("arrivals", "players arrive on this square"),
                       ("landmarks", "a landmark is here"),
                       ("markers", "a planning marker is here"),
                       ("protected_terrain",
                        "this terrain is protected by the rule set")):
        rows = p.get(key) or []
        out[key] = [{"at": list(r["at"]),
                     "what": r.get("what") or label,
                     "why": label} for r in rows]
    return out


def reply_contract() -> dict:
    """The exact shape of a reply, compact enough to paste into a prompt."""
    return {
        "format": SEMANTIC_FORMAT,
        "required": ["format", "map", "base_revision", "operations"],
        "operation_fields": {
            "id": "your own short identifier, unique in this reply",
            "action": list(ACTIONS),
            "label": "a few plain words a designer will read",
            "brush": "for route, area and clear: one 'brush' from the list",
            "preset": "for building: one 'preset' from the list",
            "points": "for route and approach: [[x, y], ...], two or more",
            "rect": "for area and clear: [x0, y0, x1, y1]",
            "at": "for building: [x, y], its top-left square",
            "size": "for building: [width, height]",
            "door_side": "for building: one of its door_sides",
            "from_building": "for approach: the id of a building in this "
                             "reply",
            "to": "for approach: [x, y] a player can already reach",
            "depends_on": "ids in this reply this one needs; [] if none",
        },
        "rules": [
            "Echo map, base_revision and brief_id exactly as the brief gives "
            "them.",
            "Use only the brush and preset identifiers the brief lists as "
            "ready.",
            "Keep every square inside the selection rectangle.",
            "Do not name metatiles, legend characters, colours or files.",
            "Do not include narrative, dialogue or anything to be executed.",
            "Plain JSON only -- no comments, no trailing commas, no code.",
        ],
    }


def example_proposal(ctx: Context) -> dict:
    """A VALID example, built from this project's own brushes.

    Generated rather than written down, so the example can never name a brush
    the reader's project does not have -- which is the one thing an example is
    for.
    """
    x0, y0, x1, y1 = ctx.region()
    road = _first_ready(ctx, connects=True, walkable=True)
    wood = _first_ready(ctx, walkable=False, exclude=(road,) if road else ())
    house = None
    if ctx.presets is not None:
        gaps = ctx.presets.missing(ctx.tileset)
        house = next((k for k in sorted(ctx.presets.presets) if k not in gaps),
                     None)
    mid_y = min(y1, y0 + max(1, (y1 - y0) // 2))
    ops = []
    if road:
        ops.append({"id": "street", "action": "route", "label": "the street",
                    "brush": road,
                    "points": [[x0, mid_y], [x1, mid_y]],
                    "depends_on": []})
    if house:
        ops.append({"id": "cottage-west", "action": "building",
                    "label": "the west cottage", "preset": house,
                    "at": [x0 + 1, max(y0, mid_y - 4)], "size": [3, 3],
                    "door_side": "south", "depends_on": []})
        if road:
            ops.append({"id": "cottage-west-path", "action": "approach",
                        "label": "its front path", "brush": road,
                        "from_building": "cottage-west",
                        "to": [x0 + 2, mid_y],
                        "depends_on": ["cottage-west", "street"]})
    if wood and wood != road:
        ops.append({"id": "grove", "action": "area", "label": "a small grove",
                    "brush": wood,
                    "rect": [x0, y0, min(x1, x0 + 3), min(y1, y0 + 2)],
                    "depends_on": []})
    return {
        "format": SEMANTIC_FORMAT,
        "map": ctx.name,
        "base_revision": ctx.revision,
        "brief_id": ctx.brief_id,
        "summary": "a street with a cottage and a grove",
        "operations": ops,
    }


def _first_ready(ctx: Context, connects=None, walkable=None,
                 exclude=()):
    if ctx.rules is None:
        return None
    missing = ctx.rules.missing(ctx.tileset)
    collide = {mt.get("name"): mt
               for mt in (ctx.tileset.get("metatiles") or [])}
    for key, fam in sorted(ctx.rules.families.items()):
        if key in missing or key in (exclude or ()):
            continue
        if connects is not None and (fam.mode == "self") != connects:
            continue
        if walkable is not None:
            if _walkable(collide.get(fam.paints)) is not walkable:
                continue
        return key
    return None


def brief_id(ctx_name, revision, region, salt="") -> str:
    """STUDIO ISSUES THE IDENTIFIER, and it is a hash of what it describes.

    An assistant cannot invent one that Studio will accept, and a reply that
    echoes one is a reply to a brief that really existed, for this map, at this
    revision, over this region.
    """
    text = f"{ctx_name}|{revision}|{list(region)}|{salt}"
    return "brief-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def prompt(the_brief: dict, ask: str = "") -> str:
    """The copyable prompt: what to paste, with the designer's own words in it.

    One text block, no formatting an assistant has to interpret, and the brief
    referred to rather than inlined -- a designer who pastes a 4,000-line brief
    into a chat window has a bad time, and every assistant worth using takes an
    attached file.
    """
    sel = the_brief["selection"]
    m = the_brief["map"]
    where = ("the whole map" if sel["whole_map"] else
             f"the rectangle {sel['rect']} ({sel['width']}x{sel['height']} "
             f"squares)")
    brushes = ", ".join(b["brush"] for b in the_brief["brushes"]
                        if b["ready"]) or "(none)"
    presets = ", ".join(p["preset"] for p in the_brief["buildings"]
                        if p["ready"]) or "(none)"
    want = str(ask or the_brief.get("request") or "").strip()
    return "\n".join([
        "You are helping lay out a map for an NES role-playing game.",
        "",
        "Attached is a JSON design brief from the map editor. Read it first:",
        "it tells you the map, its size, the coordinate convention, the exact",
        "region I have selected, the terrain already there, the squares you",
        "must not touch, and the only brushes and buildings this project has.",
        "",
        f"The map is {m['name']} ({m['width']}x{m['height']} squares).",
        f"I have selected {where}.",
        f"Brushes available: {brushes}.",
        f"Buildings available: {presets}.",
        "",
        "WHAT I WANT",
        want or "(describe what you want built here)",
        "",
        "HOW TO ANSWER",
        f'Reply with one JSON object of format "{SEMANTIC_FORMAT}" and',
        "nothing else -- no explanation around it, no code, no comments.",
        "Follow `reply_contract` in the brief, and copy `map`,",
        "`base_revision` and `brief_id` from `echo_these_verbatim` exactly.",
        "Use only the brush and preset names the brief lists as ready, keep",
        "every square inside my selection, and do not name metatiles, legend",
        "characters, files or colours. The brief contains a valid `example`",
        "built from this project's own brushes -- follow its shape.",
        "",
        "The editor will check your reply against the project and show me",
        "every change before anything happens, so an operation it cannot do",
        "is a refusal I will read, not a broken map.",
    ])


# ------------------------------------------------------------- the schema -

def schema() -> dict:
    """A machine-readable schema for version 2.

    PUBLISHED, because an assistant that can be handed a schema produces a
    usable reply far more often than one handed prose. It is JSON Schema
    draft 2020-12 and it is DESCRIPTIVE: nothing in this toolkit validates
    against it, because `parse` below is the validator and a second one that
    could disagree with it would be worse than none.
    """
    coord = {"type": "array", "items": {"type": "integer"},
             "minItems": 2, "maxItems": 2}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "NES Map Toolkit semantic map proposal",
        "description": ACTION_NOTES["route"] and (
            "A proposal says what to BUILD, in this project's own brushes and "
            "building presets. Studio resolves every operation against the "
            "live project and shows the designer every change before any of "
            "it happens."),
        "type": "object",
        "required": ["format", "map", "base_revision", "operations"],
        "additionalProperties": False,
        "properties": {
            "format": {"const": SEMANTIC_FORMAT},
            "map": {"type": "string", "maxLength": LIMITS["max_id"],
                    "description": "echoed from the brief, verbatim"},
            "base_revision": {"type": "string", "pattern": "^[0-9a-f]{16}$",
                              "description": "echoed from the brief, verbatim"},
            "brief_id": {"type": "string",
                         "description": "echoed from the brief, verbatim"},
            "summary": {"type": "string", "maxLength": LIMITS["max_label"]},
            "rationale": {"type": "string", "maxLength": LIMITS["max_string"]},
            "author": {"type": "string", "maxLength": LIMITS["max_label"]},
            "operations": {
                "type": "array",
                "minItems": 0,
                "maxItems": LIMITS["max_operations"],
                "items": {
                    "type": "object",
                    "required": ["id", "action"],
                    "additionalProperties": False,
                    "properties": {
                        "id": {"type": "string",
                               "pattern": _ID_OK.pattern},
                        "action": {"enum": list(ACTIONS)},
                        "label": {"type": "string",
                                  "maxLength": LIMITS["max_label"]},
                        "brush": {"type": "string",
                                  "maxLength": LIMITS["max_id"]},
                        "preset": {"type": "string",
                                   "maxLength": LIMITS["max_id"]},
                        "points": {"type": "array", "items": coord,
                                   "minItems": 2,
                                   "maxItems": LIMITS["max_points"]},
                        "rect": {"type": "array",
                                 "items": {"type": "integer"},
                                 "minItems": 4, "maxItems": 4},
                        "at": coord,
                        "size": coord,
                        "door_side": {"type": "string",
                                      "maxLength": LIMITS["max_id"]},
                        "from_building": {"type": "string",
                                          "maxLength": LIMITS["max_id"]},
                        "to": coord,
                        "depends_on": {
                            "type": "array",
                            "items": {"type": "string",
                                      "maxLength": LIMITS["max_id"]},
                            "maxItems": LIMITS["max_operations"]},
                        "note": {"type": "string",
                                 "maxLength": LIMITS["max_string"]},
                    },
                },
            },
        },
    }


# ------------------------------------------------------------ the parser --

#: Which fields each action needs, and which it may also carry. Anything else
#: is a refusal -- an unknown field is either a misunderstanding or somebody
#: hoping Studio will do something it does not do, and silently dropping it
#: would hide both.
_SHAPE = {
    "route": {"need": ("points",), "may": ("brush",)},
    "area": {"need": ("rect", "brush"), "may": ()},
    "clear": {"need": ("rect", "brush"), "may": ()},
    "building": {"need": ("preset", "at"), "may": ("size", "door_side")},
    "approach": {"need": (), "may": ("brush", "points", "from_building", "to")},
}
_COMMON = ("id", "action", "label", "depends_on", "note")


def _depth(value, limit, path="proposal") -> int:
    """How deeply nested this is, refusing before recursion gets expensive."""
    if limit < 0:
        raise ProposalError(
            f"{path}: nested more than {LIMITS['max_depth']} deep. A proposal "
            f"is a flat list of operations; something this deep is not one")
    if isinstance(value, dict):
        for k, v in value.items():
            _depth(v, limit - 1, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _depth(v, limit - 1, f"{path}[{i}]")
    return 0


def _text(value, field, limit) -> str:
    """A string, as PLAIN TEXT, bounded. Never markup, never a path."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ProposalError(f"{field} must be text, not "
                            f"{type(value).__name__}")
    if len(value) > limit:
        raise ProposalError(f"{field} is {len(value)} characters; the limit "
                            f"is {limit}")
    # Control characters are stripped rather than refused: a reply pasted out
    # of a chat window picks up stray ones, and a designer should not have to
    # care. What is NOT done is any interpretation -- the result is shown as
    # text and nothing renders it as markup.
    return "".join(ch for ch in value if ch == "\n" or ch >= " ")


def _coord(value, field) -> tuple:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ProposalError(f"{field} must be [x, y]")
    out = []
    for i, v in enumerate(value):
        if isinstance(v, bool) or not isinstance(v, int):
            raise ProposalError(
                f"{field}[{i}] must be a whole number, not {v!r}. Half a "
                f"square is not a square")
        out.append(int(v))
    return tuple(out)


def parse(data, *, limits=None) -> dict:
    """Validate a version-2 proposal as DATA. Raises `ProposalError`.

    Nothing here resolves anything against a project: this is the shape check,
    and it runs before a single cell is computed. `plan` does the rest, and it
    is the one that knows what this project can do.
    """
    lim = dict(LIMITS)
    lim.update(limits or {})

    if isinstance(data, (bytes, bytearray)):
        if len(data) > lim["max_bytes"]:
            raise ProposalError(
                f"that file is {len(data)} bytes; the limit is "
                f"{lim['max_bytes']}. A proposal is a page of geometry, not a "
                f"data set")
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProposalError(f"that file is not UTF-8 text: {exc}") from None
    if isinstance(data, str):
        if len(data) > lim["max_bytes"]:
            raise ProposalError(
                f"that text is {len(data)} characters; the limit is "
                f"{lim['max_bytes']}")
        try:
            data = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ProposalError(
                f"that is not valid JSON: {exc.msg} at line {exc.lineno} "
                f"column {exc.colno}. If an assistant wrapped it in prose or "
                f"a code fence, paste only the object itself") from None
    if not isinstance(data, dict):
        raise ProposalError("a proposal is a JSON object, not a "
                            f"{type(data).__name__}")

    _depth(data, lim["max_depth"])

    fmt = data.get("format")
    if fmt != SEMANTIC_FORMAT:
        if fmt == FORMAT:
            raise ProposalError(
                f"that is a {FORMAT!r} file -- a list of legend characters. "
                f"Studio still reads those, through Load proposal, but the "
                f"Proposals workflow needs {SEMANTIC_FORMAT!r}")
        raise ProposalError(
            f"format is {fmt!r}; this reads {SEMANTIC_FORMAT!r}")

    unknown = sorted(set(data) - set(schema()["properties"]))
    if unknown:
        raise ProposalError(
            f"the proposal has field(s) this build does not know: "
            f"{', '.join(unknown)}. Nothing was read from it")

    out = {
        "format": SEMANTIC_FORMAT,
        "map": _text(data.get("map"), "map", lim["max_id"]),
        "base_revision": _text(data.get("base_revision"), "base_revision", 64),
        "brief_id": _text(data.get("brief_id"), "brief_id", 128),
        "summary": _text(data.get("summary"), "summary", lim["max_label"]),
        "rationale": _text(data.get("rationale"), "rationale",
                           lim["max_string"]),
        "author": _text(data.get("author"), "author", lim["max_label"]),
        "operations": [],
    }
    if not out["map"]:
        raise ProposalError("the proposal does not say which map it is for")
    if not re.match(r"^[0-9a-f]{16}$", out["base_revision"]):
        raise ProposalError(
            f"base_revision is {out['base_revision']!r}, which is not a "
            f"revision this build issues. Copy it from the brief's "
            f"echo_these_verbatim exactly")

    ops = data.get("operations")
    if not isinstance(ops, list):
        raise ProposalError("operations must be a list")
    if len(ops) > lim["max_operations"]:
        raise ProposalError(
            f"{len(ops)} operations; the limit is {lim['max_operations']}")

    seen, order = {}, []
    for i, raw in enumerate(ops):
        op = _parse_op(raw, i, lim)
        if op["id"] in seen:
            raise ProposalError(
                f"two operations share the id {op['id']!r} (numbers "
                f"{seen[op['id']] + 1} and {i + 1}). Every operation needs its "
                f"own, because the designer accepts and rejects them by id")
        seen[op["id"]] = i
        order.append(op["id"])
        out["operations"].append(op)

    # ---- dependencies: known, earlier, and not circular -----------------
    for i, op in enumerate(out["operations"]):
        for dep in op["depends_on"]:
            if dep not in seen:
                raise ProposalError(
                    f"operation {op['id']!r} depends on {dep!r}, which is not "
                    f"in this proposal")
            if dep == op["id"]:
                raise ProposalError(
                    f"operation {op['id']!r} depends on itself")
            if seen[dep] > i:
                raise ProposalError(
                    f"operation {op['id']!r} depends on {dep!r}, which comes "
                    f"after it. Operations are applied in the order they are "
                    f"written, so a dependency must come first")
        if op["action"] == "approach" and op.get("from_building"):
            src = op["from_building"]
            if src not in seen:
                raise ProposalError(
                    f"the approach {op['id']!r} starts from building {src!r}, "
                    f"which is not in this proposal")
            if out["operations"][seen[src]]["action"] != "building":
                raise ProposalError(
                    f"the approach {op['id']!r} starts from {src!r}, which is "
                    f"a {out['operations'][seen[src]]['action']} and not a "
                    f"building")

    # ---- the expanded work, bounded BEFORE anything is planned ----------
    total = sum(_rough_cells(op) for op in out["operations"])
    if total > lim["max_planned_cells"]:
        raise ProposalError(
            f"these operations cover about {total} squares before any "
            f"automatic shaping; the limit is {lim['max_planned_cells']}. "
            f"Ask for less at a time")
    out["estimated_cells"] = total
    return out


def _parse_op(raw, index, lim) -> dict:
    where = f"operation {index + 1}"
    if not isinstance(raw, dict):
        raise ProposalError(f"{where} is a {type(raw).__name__}, not an object")
    action = raw.get("action")
    if action not in ACTIONS:
        raise ProposalError(
            f"{where}: {action!r} is not something Studio can do. It knows: "
            f"{', '.join(ACTIONS)}")
    ident = _text(raw.get("id"), f"{where} id", lim["max_id"])
    if not _ID_OK.match(ident or ""):
        raise ProposalError(
            f"{where}: the id {ident!r} must be letters, digits, '-', '_', "
            f"'.' or ':', starting with a letter or digit")
    where = f"operation {ident!r}"

    shape = _SHAPE[action]
    allowed = set(_COMMON) | set(shape["need"]) | set(shape["may"])
    extra = sorted(set(raw) - allowed)
    if extra:
        raise ProposalError(
            f"{where} is a {action} and carries {', '.join(extra)}, which a "
            f"{action} does not use. A {action} uses: "
            f"{', '.join(sorted(allowed))}")
    missing = [f for f in shape["need"] if f not in raw]
    if missing:
        raise ProposalError(
            f"{where} is a {action} and needs {', '.join(missing)}")

    op = {
        "id": ident,
        "action": action,
        "label": _text(raw.get("label"), f"{where} label", lim["max_label"])
                 or ident,
        "note": _text(raw.get("note"), f"{where} note", lim["max_string"]),
        "depends_on": [],
    }
    deps = raw.get("depends_on") or []
    if not isinstance(deps, list):
        raise ProposalError(f"{where}: depends_on must be a list of ids")
    if len(deps) > lim["max_operations"]:
        raise ProposalError(f"{where}: too many dependencies")
    for d in deps:
        op["depends_on"].append(_text(d, f"{where} depends_on", lim["max_id"]))

    if "brush" in raw:
        op["brush"] = _text(raw["brush"], f"{where} brush", lim["max_id"])
    if "preset" in raw:
        op["preset"] = _text(raw["preset"], f"{where} preset", lim["max_id"])
    if "door_side" in raw:
        op["door_side"] = _text(raw["door_side"], f"{where} door_side",
                                lim["max_id"])
    if "from_building" in raw:
        op["from_building"] = _text(raw["from_building"],
                                    f"{where} from_building", lim["max_id"])
    if "points" in raw:
        pts = raw["points"]
        if not isinstance(pts, list) or len(pts) < 2:
            raise ProposalError(
                f"{where}: points must be a list of two or more [x, y] pairs")
        if len(pts) > lim["max_points"]:
            raise ProposalError(
                f"{where}: {len(pts)} points; the limit is "
                f"{lim['max_points']}")
        op["points"] = [list(_coord(p, f"{where} points[{i}]"))
                        for i, p in enumerate(pts)]
    if "rect" in raw:
        r = raw["rect"]
        if not isinstance(r, (list, tuple)) or len(r) != 4:
            raise ProposalError(f"{where}: rect must be [x0, y0, x1, y1]")
        a = _coord(r[:2], f"{where} rect start")
        b = _coord(r[2:], f"{where} rect end")
        x0, y0 = min(a[0], b[0]), min(a[1], b[1])
        x1, y1 = max(a[0], b[0]), max(a[1], b[1])
        area = (x1 - x0 + 1) * (y1 - y0 + 1)
        if area > lim["max_rect_cells"]:
            raise ProposalError(
                f"{where}: that rectangle is {area} squares; the limit for one "
                f"operation is {lim['max_rect_cells']}")
        op["rect"] = [x0, y0, x1, y1]
    if "at" in raw:
        op["at"] = list(_coord(raw["at"], f"{where} at"))
    if "size" in raw:
        op["size"] = list(_coord(raw["size"], f"{where} size"))
        if op["size"][0] < 1 or op["size"][1] < 1:
            raise ProposalError(f"{where}: a size of {op['size']} is not a "
                                f"building")
    if "to" in raw:
        op["to"] = list(_coord(raw["to"], f"{where} to"))

    if action == "approach" and not (op.get("from_building")
                                     or op.get("points")):
        raise ProposalError(
            f"{where} is an approach and says neither from_building nor "
            f"points, so there is nothing to connect")
    if action == "approach" and op.get("from_building") and not op.get("to"):
        raise ProposalError(
            f"{where} starts at a building door and does not say where it goes")
    return op


def _rough_cells(op) -> int:
    """An UPPER BOUND on the squares an operation covers, before planning.

    Rough on purpose: it is here to refuse a proposal that would be expensive
    to expand, so it must be cheap and must never under-count.
    """
    if op["action"] in ("area", "clear"):
        x0, y0, x1, y1 = op["rect"]
        return (x1 - x0 + 1) * (y1 - y0 + 1)
    if op["action"] == "building":
        w, h = op.get("size") or [1, 1]
        return max(1, w) * max(1, h)
    pts = op.get("points") or []
    if op["action"] == "approach" and not pts:
        return LIMITS["max_points"]          # an L from a door to a point
    total = 0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        total += max(abs(bx - ax), abs(by - ay)) + 1
    return total


# ------------------------------------------------------------ the planner -

def plan(ctx: Context, prop: dict, enabled=None, excluded=None) -> dict:
    """What this proposal would do to THIS project, operation by operation.

    PURE, and DETERMINISTIC. Nothing is written: the operations run against a
    copy of the rows, through the same `terrain` and `buildings` code a
    designer's own gesture goes through, in the order they were written. The
    same proposal with the same selection produces the same plan every time,
    which is what lets the preview and the applied result be compared.

    REPLANNED FROM THE BASELINE EVERY TIME. `enabled` and `excluded` are not
    applied as a filter over a finished plan -- they change the input, and the
    whole thing is computed again from the map as it is now. Rejecting a
    cottage really does remove the shaping its walls caused, and the path that
    led to it becomes a path to nothing, which is reported rather than hidden.
    """
    from . import gestures, terrain as terrain_mod

    enabled = None if enabled is None else {str(i) for i in enabled}
    excluded = {(int(x), int(y)) for x, y in (excluded or ())}
    region = ctx.region()
    rows_before = list(ctx.authored.get("rows") or [])
    legend_before = dict(ctx.authored.get("legend") or {})
    grid = terrain_mod.Grid(list(rows_before), dict(legend_before),
                            ctx.name, allow_new=True)
    have = {mt.get("name") for mt in (ctx.tileset.get("metatiles") or [])}
    guard = _Guard(ctx)

    #: The authored map as the operations see it: rows are swapped in as each
    #: one lands, because a building placed on a road has to see the road.
    working = dict(ctx.authored)
    working["rows"] = grid.as_rows()
    working["legend"] = grid.legend

    results, by_cell, order = [], {}, []
    errors = []
    doors = {}
    for op in prop["operations"]:
        state = "enabled"
        if enabled is not None and op["id"] not in enabled:
            state = "rejected"
        blocked_dep = [d for d in op["depends_on"]
                       if d in {r["id"] for r in results}
                       and next(r for r in results if r["id"] == d)["state"]
                       != "enabled"]
        missing_dep = [d for d in op["depends_on"]
                       if d not in {r["id"] for r in results}]
        orphaned = bool(blocked_dep or missing_dep)
        if orphaned and state == "enabled":
            #: NEVER SILENTLY RE-ENABLED, and never silently applied either:
            #: an operation whose reason for existing was rejected is held
            #: back and SAID, so the designer chooses.
            state = "orphaned"

        out = {
            "id": op["id"], "action": op["action"], "label": op["label"],
            "note": op["note"], "depends_on": list(op["depends_on"]),
            "state": state,
            "divisible": op["action"] in ("route", "area", "clear",
                                          "approach"),
            "unit_note": ("" if op["action"] != "building" else
                          "a building is placed whole or not at all -- the "
                          "smallest thing you can reject here is this "
                          "building"),
            "cells": [], "changed": 0, "painted": 0, "shaped": 0,
            "blocked": [], "warnings": [], "outside": [], "conflicts": [],
            "orphan_because": ([f"{d} was rejected" for d in blocked_dep]
                               + [f"{d} is not in this proposal"
                                  for d in missing_dep]),
        }
        for key in ("brush", "preset", "points", "rect", "at", "size",
                    "door_side", "from_building", "to"):
            if key in op:
                out[key] = op[key]

        if state != "enabled":
            results.append(out)
            order.append(op["id"])
            continue

        before_rows = grid.as_rows()
        try:
            _run_op(ctx, op, grid, working, have, guard, out, doors,
                    gestures, terrain_mod, excluded)
        except ProposalError as exc:
            out["blocked"].append(str(exc))
        except Exception as exc:                            # noqa: BLE001
            # A refusal is information; a traceback is not. Any failure to
            # plan one operation leaves the rest of the plan intact.
            out["blocked"].append(
                f"{op['action']} {op['id']!r} could not be planned: {exc}")
        if out["blocked"]:
            # NOTHING OF A BLOCKED OPERATION LANDS. The grid is put back, so a
            # half-planned operation cannot leak into the next one.
            grid = terrain_mod.Grid(before_rows, dict(grid.legend), ctx.name,
                                    allow_new=True)
            working["rows"] = grid.as_rows()
            working["legend"] = grid.legend
            out["state"] = "blocked"
            results.append(out)
            order.append(op["id"])
            continue

        # ---- the boundary, and the protections ------------------------
        for cell in out["cells"]:
            x, y = cell["cell"]
            if not _inside(region, x, y):
                out["outside"].append([x, y])
        if out["outside"]:
            out["warnings"].append(
                f"{len(out['outside'])} square(s) of this operation fall "
                f"outside the selection. Studio will not widen the selection "
                f"for you: expand it and plan again, or move the operation")
            out["state"] = "outside"
            grid = terrain_mod.Grid(before_rows, dict(grid.legend), ctx.name,
                                    allow_new=True)
            working["rows"] = grid.as_rows()
            working["legend"] = grid.legend
            results.append(out)
            order.append(op["id"])
            continue
        looked = set()
        for x, y in ([c["cell"] for c in out["cells"]]
                     + out.get("requested", [])):
            if (x, y) in looked:
                continue
            looked.add((x, y))
            hit = guard.check(x, y)
            if hit:
                out["conflicts"].append({"cell": [x, y], **hit})
        out["conflicts"].sort(key=lambda c: (c["cell"][1], c["cell"][0]))
        if out["conflicts"]:
            out["blocked"].append(
                "; ".join(f"({c['cell'][0]},{c['cell'][1]}) {c['what']}"
                          for c in out["conflicts"][:4])
                + ". Ask for this work to go round it, or move the thing in "
                  "the way yourself first -- Studio will not write over it")
            out["state"] = "blocked"
            grid = terrain_mod.Grid(before_rows, dict(grid.legend), ctx.name,
                                    allow_new=True)
            working["rows"] = grid.as_rows()
            working["legend"] = grid.legend
            results.append(out)
            order.append(op["id"])
            continue

        for cell in out["cells"]:
            key = tuple(cell["cell"])
            if key in by_cell and by_cell[key]["after"] != cell["after"]:
                cell["overwrites"] = by_cell[key]["by"]
            by_cell[key] = {"after": cell["after"], "by": op["id"]}
        out["changed"] = len(out["cells"])
        results.append(out)
        order.append(op["id"])

    rows_after = grid.as_rows()
    legend_after = dict(grid.legend)
    diff = _diff_rows(rows_before, rows_after, legend_before, legend_after,
                      by_cell)
    overlaps = [c for c in diff if c.get("overwrites")]
    plan_out = {
        "format": SEMANTIC_FORMAT,
        "map": ctx.name,
        "base_revision": prop.get("base_revision"),
        "brief_id": prop.get("brief_id"),
        "summary": prop.get("summary", ""),
        "rationale": prop.get("rationale", ""),
        "selection": list(region),
        "whole_map": ctx.selection is None,
        "operations": results,
        "order": order,
        "cells": diff,
        "changed": len(diff),
        "rows_after": rows_after,
        "legend_after": legend_after,
        "legend_added": {k: v for k, v in legend_after.items()
                         if k not in legend_before},
        "overlaps": overlaps,
        "outside_selection": [c for op in results for c in op["outside"]],
        "blocked": [{"id": op["id"], "label": op["label"],
                     "why": op["blocked"]}
                    for op in results if op["state"] == "blocked"],
        "orphaned": [{"id": op["id"], "label": op["label"],
                      "why": op["orphan_because"]}
                     for op in results if op["state"] == "orphaned"],
        "errors": errors,
        "enabled": sorted(op["id"] for op in results
                          if op["state"] == "enabled"),
        "applicable": bool(diff) and not any(
            op["state"] == "blocked" for op in results),
        "note": ("Recomputed from the map as it is now, every time. Rejecting "
                 "an operation re-runs the whole plan, so the automatic "
                 "shaping an operation caused goes with it."),
    }
    return plan_out


def _inside(region, x, y) -> bool:
    x0, y0, x1, y1 = region
    return x0 <= x <= x1 and y0 <= y <= y1


def _diff_rows(before, after, legend_before, legend_after, by_cell) -> list:
    out = []
    for y in range(min(len(before), len(after))):
        rb, ra = before[y], after[y]
        for x in range(min(len(rb), len(ra))):
            if rb[x] == ra[x]:
                continue
            who = by_cell.get((x, y)) or {}
            row = {
                "cell": [x, y],
                "before": rb[x], "after": ra[x],
                "before_metatile": legend_before.get(rb[x]),
                "after_metatile": legend_after.get(ra[x]),
                "by": who.get("by"),
            }
            out.append(row)
    return out


class _Guard:
    """The squares no proposal may write, and the reason for each.

    Gathered once from the live project. A proposal that writes one of these
    is REFUSED -- not warned about, not applied with a note: pins, characters,
    the starting square, a door and the square players arrive on are the things
    a designer would have to put back by hand.
    """

    def __init__(self, ctx: Context):
        self.cells = {}
        for cell in ctx.pins:
            self._add(cell, "pin", "the designer pinned this square")
        p = ctx.protections or {}
        for key, what in (("spawn", "the player's starting position is here"),
                          ("npcs", "a character is standing here"),
                          ("doors", "a door leads out of this square"),
                          ("arrivals", "players arrive on this square"),
                          ("landmarks", "a landmark is here"),
                          ("markers", "a planning marker is here")):
            for row in p.get(key) or []:
                self._add(row["at"], key, row.get("what") or what)
        self.protected_terrain = set(p.get("protected_names") or ())
        self.legend = dict(ctx.authored.get("legend") or {})
        self.rows = list(ctx.authored.get("rows") or [])

    def _add(self, cell, kind, what):
        key = (int(cell[0]), int(cell[1]))
        self.cells.setdefault(key, {"kind": kind, "what": what})

    def check(self, x, y):
        hit = self.cells.get((x, y))
        if hit:
            return dict(hit)
        if 0 <= y < len(self.rows) and 0 <= x < len(self.rows[y]):
            name = self.legend.get(self.rows[y][x])
            if name in self.protected_terrain:
                return {"kind": "protected",
                        "what": f"{name} here is protected by the rule set"}
        return None


def _run_op(ctx, op, grid, working, have, guard, out, doors, gestures,
            terrain_mod, excluded=()):
    """Resolve ONE operation against this project, and let it change `grid`.

    Every branch goes through the code a designer's own gesture goes through:
    `terrain.plan_paint`, `terrain.plan_erase`, `buildings.plan_place`. None of
    it is reimplemented here, because a second implementation would be a second
    opinion about collision, shaping and protection, and the designer's gesture
    is the one that has to be right.
    """
    action = op["action"]
    width, height = ctx.width, ctx.height

    def need_inside(cell, what):
        x, y = cell
        if not (0 <= x < width and 0 <= y < height):
            raise ProposalError(
                f"{what} is at ({x},{y}), which is outside this "
                f"{width}x{height} map")

    if action == "building":
        if ctx.presets is None:
            raise ProposalError(
                "this project has no building presets loaded, so a building "
                "cannot be placed. Launch Studio with --buildings, or ask for "
                "terrain instead")
        key = op.get("preset")
        if key not in ctx.presets.presets:
            raise ProposalError(
                f"{key!r} is not a building this project has. It has: "
                f"{', '.join(sorted(ctx.presets.presets)) or '(none)'}")
        gaps = ctx.presets.missing(ctx.tileset)
        if key in gaps:
            raise ProposalError(
                f"this project's artwork has no map tile(s) "
                f"{', '.join(gaps[key])}, which a {key} is built from")
        p = ctx.presets.preset(key)
        w, h = (op.get("size") or [p.min_w, p.min_h])
        side = op.get("door_side") or "south"
        if side not in p.door_sides:
            raise ProposalError(
                f"a {key} cannot have its door on the {side} side; it offers "
                f"{', '.join(p.door_sides)}")
        need_inside(op["at"], f"the {key}")
        from . import buildings
        got = buildings.plan_place(
            engineio.strip_private(working), ctx.tileset, p,
            op["at"][0], op["at"][1], int(w), int(h), side, None,
            protected=sorted(guard.protected_terrain),
            landmarks=None, transitions=None)
        if not got["ok"]:
            raise ProposalError("; ".join(got["blocked"]))
        out.setdefault("requested", []).extend(
            list(c) for c in got["footprint"])
        for cx, cy, name, _ch in got["cells"]:
            if not grid.can_spell(name):
                raise ProposalError(
                    f"this map has no spare legend character for {name!r}")
        changes = []
        for cx, cy, name, _ch in got["cells"]:
            was = grid.at(cx, cy)
            if grid.set(cx, cy, name) and was != grid.at(cx, cy):
                changes.append((cx, cy, was, grid.at(cx, cy), "building"))
        out["door"] = got["door"]
        out["approach_cell"] = got["approach"]["cell"]
        out["approach_note"] = got.get("approach_note") or ""
        out["door_note"] = got.get("door_note") or ""
        doors[op["id"]] = got
        for c in got.get("conflicts") or []:
            out["conflicts"].append(c)
        _record(out, changes, grid)
        return

    if action == "approach":
        brush = _family(ctx, op.get("brush"), out)
        if op.get("from_building"):
            src = doors.get(op["from_building"])
            if src is None:
                raise ProposalError(
                    f"the building {op['from_building']!r} was not placed, so "
                    f"there is no door to start from")
            start = tuple(src["approach"]["cell"])
        else:
            start = tuple(op["points"][0])
        target = tuple(op.get("to") or op["points"][-1])
        need_inside(start, "the square in front of the door")
        need_inside(target, "the end of the approach")
        #: AN L, HORIZONTAL FIRST. Stated rather than chosen cleverly: a
        #: deterministic route is one the designer can predict and the preview
        #: can reproduce, and a clever one is neither.
        cells = gestures.line(start[0], start[1], target[0], start[1])
        cells += gestures.line(target[0], start[1], target[0], target[1])
        _paint(ctx, grid, brush, _keep(_dedupe(cells), excluded, out),
               have, out, terrain_mod)
        return

    if action == "route":
        brush = _family(ctx, op.get("brush"), out)
        cells = []
        for (ax, ay), (bx, by) in zip(op["points"], op["points"][1:]):
            need_inside((ax, ay), "a point of this route")
            need_inside((bx, by), "a point of this route")
            cells += gestures.line(ax, ay, bx, by)
        _paint(ctx, grid, brush, _keep(_dedupe(cells), excluded, out),
               have, out, terrain_mod)
        return

    if action in ("area", "clear"):
        brush = _family(ctx, op.get("brush"), out)
        x0, y0, x1, y1 = op["rect"]
        need_inside((x0, y0), "the corner of this rectangle")
        need_inside((x1, y1), "the far corner of this rectangle")
        cells = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        _paint(ctx, grid, brush, _keep(cells, excluded, out), have, out,
               terrain_mod, erase=(action == "clear"))
        return

    raise ProposalError(f"{action!r} is not something Studio can do")


def _family(ctx, key, out):
    if ctx.rules is None:
        raise ProposalError(
            "this project has no terrain rules loaded, so there are no "
            "brushes to use")
    if not key:
        raise ProposalError("this operation does not say which brush to use")
    if key not in ctx.rules.families:
        raise ProposalError(
            f"{key!r} is not a brush this project has. It has: "
            f"{', '.join(sorted(ctx.rules.families))}")
    missing = ctx.rules.missing(ctx.tileset)
    if key in missing:
        raise ProposalError(
            f"the {key} brush needs map tile(s) {', '.join(missing[key])}, "
            f"which this project's artwork does not have. Add the artwork, or "
            f"use another brush")
    return key


def _keep(cells, excluded, out):
    """Drop the squares the designer excluded FROM THE INPUT, not the result.

    THIS IS WHY A SUBSET IS REPLANNED RATHER THAN FILTERED. Removing a square
    from a finished plan would leave the shaping that square caused behind --
    a road with a bend to nowhere. Removing it from what the brush is asked to
    draw makes the rule shape what is actually left, which is what the designer
    will get.
    """
    if not excluded:
        return list(cells)
    kept = [c for c in cells if (int(c[0]), int(c[1])) not in excluded]
    gone = len(cells) - len(kept)
    if gone:
        out["excluded"] = gone
        out["warnings"].append(
            f"{gone} square(s) you excluded were left out, and the rest was "
            f"shaped again around the gap")
    return kept


def _dedupe(cells):
    seen, out = set(), []
    for c in cells:
        key = (int(c[0]), int(c[1]))
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def _paint(ctx, grid, brush, cells, have, out, terrain_mod, erase=False):
    #: WHAT WAS ASKED FOR, kept separately from what changed. A pinned or
    #: protected square is SKIPPED by the terrain rules rather than refused by
    #: them -- which is right for a designer's own brush, because they can see
    #: the pin they placed. A proposal is written by something that cannot see
    #: it, so asking for one has to be refused and named.
    out.setdefault("requested", []).extend(
        [int(c[0]), int(c[1])] for c in cells)
    fn = terrain_mod.plan_erase if erase else terrain_mod.plan_paint
    got = fn(grid, ctx.rules, brush, cells, pins=ctx.pins,
             variants=None, map_name=ctx.name, have_metatiles=have)
    if not got.ok:
        raise ProposalError("; ".join(got.blocked))
    out["painted"] += sum(1 for c in got.changes if c.reason == "painted")
    out["shaped"] += sum(1 for c in got.changes if c.reason == "shaped")
    if got.skipped:
        out["warnings"].append(
            f"{len(got.skipped)} square(s) were left alone: "
            + "; ".join(f"({x},{y}) {why}" for x, y, why in got.skipped[:3]))
    if got.fallbacks:
        out["warnings"].extend(got.fallbacks[:3])
    out["cells"].extend({
        "cell": [c.x, c.y], "before": c.was, "after": c.now,
        "reason": c.reason,
    } for c in got.changes)
    if got.added_legend:
        out.setdefault("legend_added", {}).update(got.added_legend)


def _record(out, changes, grid):
    for cx, cy, was, now, reason in changes:
        out["cells"].append({"cell": [cx, cy], "before": was, "after": now,
                             "reason": reason})
        out["painted"] += 1
