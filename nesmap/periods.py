"""Period maps: independent engine maps that share editor-only landmarks.

THE ENGINE HAS NO CONCEPT OF A PERIOD AND THIS MODULE DOES NOT GIVE IT ONE.
Three periods of one place are three ORDINARY MAPS with three ordinary ids.
What ties them together lives in `$editor`, a key the compiler never reads --
the same `$`-prefixed convention the engine's own authored files use for
`$comment` and `$spawn_comment`.

That choice is the whole reason period editing is safe: editing Period II
cannot touch Periods I and III, because they are different files the compiler
compiles separately. Step 5's byte-identity requirement is then a PROPERTY OF
THE DATA MODEL rather than something the editor has to remember to honour.

A LANDMARK IS A NAME FOR A CELL, not a copy of its contents. `bridge_north`
means "whatever each period has at its own bridge_north cell". Periods may put
it in different places; they may also agree. Nothing is synchronised
automatically -- the editor SHOWS a landmark drift and lets the author decide,
because in a game where a village changes over centuries, a moved landmark is
usually the point.
"""

from __future__ import annotations

EDITOR_KEY = "$editor"


class PeriodError(Exception):
    pass


def editor_meta(m: dict) -> dict:
    """The map's editor-only block, or an empty one."""
    return m.get(EDITOR_KEY) or {}


def period_of(m: dict):
    return editor_meta(m).get("period")


def place_of(m: dict):
    """The place a map is a period OF -- the key that groups a period set."""
    return editor_meta(m).get("place")


def landmarks(m: dict) -> dict:
    """`{landmark_id: (x, y)}` for one map."""
    out = {}
    for lid, at in (editor_meta(m).get("landmarks") or {}).items():
        if not (isinstance(at, list) and len(at) == 2
                and all(isinstance(v, int) for v in at)):
            raise PeriodError(f"map {m.get('name')!r}: landmark {lid!r} is "
                              f"{at!r}, expected [x, y]")
        out[lid] = tuple(at)
    return out


def set_landmark(m: dict, lid: str, at) -> None:
    meta = m.setdefault(EDITOR_KEY, {})
    meta.setdefault("landmarks", {})[lid] = [int(at[0]), int(at[1])]


def period_sets(maps: list) -> dict:
    """`{place: [maps in period order]}`, for every map that declares a place."""
    groups = {}
    for m in maps:
        place = place_of(m)
        if place:
            groups.setdefault(place, []).append(m)
    for place, group in groups.items():
        group.sort(key=lambda m: (period_of(m) is None, period_of(m)))
    return groups


def compare_landmarks(group: list) -> dict:
    """Which landmarks every period of a place agrees on, and which drift.

    This is the period comparison the architecture decision turns on: an
    adapter-based workflow would have to carry it outside the map files, and a
    custom editor can read it straight out of `$editor`.
    """
    by_map = {m.get("name"): landmarks(m) for m in group}
    all_ids = sorted({lid for lm in by_map.values() for lid in lm})
    rows = []
    for lid in all_ids:
        places = {name: lm.get(lid) for name, lm in by_map.items()}
        present = [p for p in places.values() if p is not None]
        rows.append({
            "landmark": lid,
            "cells": places,
            "missing_in": sorted(n for n, p in places.items() if p is None),
            "moved": len(set(present)) > 1,
        })
    return {
        "place": place_of(group[0]) if group else None,
        "maps": [m.get("name") for m in group],
        "landmarks": rows,
        "shared": [r["landmark"] for r in rows if not r["missing_in"]],
        "incomplete": [r["landmark"] for r in rows if r["missing_in"]],
        "moved": [r["landmark"] for r in rows if r["moved"]],
    }


def format_comparison(cmp: dict) -> str:
    out = [f"place {cmp['place']!r}: {', '.join(cmp['maps'])}"]
    width = max((len(r["landmark"]) for r in cmp["landmarks"]), default=8)
    for r in cmp["landmarks"]:
        cells = "  ".join(
            f"{name}={'-' if r['cells'][name] is None else '%d,%d' % r['cells'][name]}"
            for name in cmp["maps"])
        flag = ""
        if r["missing_in"]:
            flag = f"   MISSING in {', '.join(r['missing_in'])}"
        elif r["moved"]:
            flag = "   MOVED between periods"
        out.append(f"  {r['landmark']:<{width}}  {cells}{flag}")
    return "\n".join(out)


def check_landmarks(group: list, grids: dict, tileset: dict = None) -> list:
    """Landmark findings, in `nesmap.validate.Finding` form.

    Imported lazily so `nesmap.periods` stays usable without the validator.

    `TERRAIN_DRIFT` IS THE ONE THAT EARNS ITS KEEP. Painting a bridge to a new
    row does NOT move the landmark that names it -- correctly, because nothing
    is synchronised automatically -- so after such an edit one period's
    `bridge_west` sits on water while the others sit on path. That is either a
    forgotten landmark update or a deliberate statement that the crossing moved,
    and only the author can say which. Reporting it is the whole point of
    keeping landmarks: without the comparison the drift is invisible until
    somebody plays the map.
    """
    from .validate import Finding, collision_of
    out = []
    cmp = compare_landmarks(group)
    for m in group:
        name = m.get("name")
        w, h = m.get("width", 0), m.get("height", 0)
        for lid, (x, y) in landmarks(m).items():
            if not (0 <= x < w and 0 <= y < h):
                out.append(Finding(
                    "LANDMARK_OUTSIDE", "error", name, (x, y),
                    f"landmark {lid!r} is outside the {w}x{h} map"))

    if tileset is not None and grids:
        for row in cmp["landmarks"]:
            if row["missing_in"]:
                continue
            classes = {}
            for name, cell in row["cells"].items():
                grid = grids.get(name)
                if not grid or not (0 <= cell[1] < len(grid)
                                    and 0 <= cell[0] < len(grid[cell[1]])):
                    continue
                mt = tileset["metatiles"][grid[cell[1]][cell[0]]]
                classes.setdefault((mt["collision"],), []).append(
                    (name, mt["name"]))
            if len(classes) > 1:
                detail = "; ".join(
                    f"{coll[0]} in " + ", ".join(f"{n} ({mt})"
                                                 for n, mt in members)
                    for coll, members in sorted(classes.items()))
                out.append(Finding(
                    "LANDMARK_TERRAIN_DRIFT", "warning", None,
                    row["cells"][cmp["maps"][0]],
                    f"landmark {row['landmark']!r} sits on different collision "
                    f"classes across the periods of {cmp['place']!r}: {detail}. "
                    f"Either a period changed what is there -- which may be "
                    f"exactly the intent -- or a landmark was not moved with "
                    f"the terrain it names",
                    {"landmark": row["landmark"],
                     "classes": {c[0]: [n for n, _ in ms]
                                 for c, ms in classes.items()}}))

    for lid in cmp["incomplete"]:
        row = next(r for r in cmp["landmarks"] if r["landmark"] == lid)
        out.append(Finding(
            "LANDMARK_INCOMPLETE", "warning", None, None,
            f"landmark {lid!r} is declared in "
            f"{len(cmp['maps']) - len(row['missing_in'])} of "
            f"{len(cmp['maps'])} periods of {cmp['place']!r}, missing in "
            f"{', '.join(row['missing_in'])}. It cannot be used to compare the "
            f"periods. This is a WARNING and not an error because a landmark "
            f"may legitimately be local to one period -- something that only "
            f"exists then -- but a landmark present in most periods and absent "
            f"from one is usually an omission",
            {"landmark": lid, "missing_in": row["missing_in"]}))
    return out
