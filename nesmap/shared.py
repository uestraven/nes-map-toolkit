"""Shared artwork: who uses each asset, what capacity is left, and how to vary
one period without touching the others.

THE PROBLEM THIS SOLVES. One 8x8 tile is referenced by many metatiles; one
metatile by many map cells across many periods of a place. Editing the tile
changes every one of them, and in a period-based game that is usually WRONG --
Period III wants a weathered riverbank, not all three periods weathered. The
assignment's words are "Never silently renumber, deduplicate or overwrite
shared art", so this module makes the sharing visible and the choice explicit:

  * `tile_usage` / `metatile_usage` -- who shares this asset, cell by cell and
    period by period.
  * `plan_variant` -- the exact set of new tiles, new metatiles and legend
    repoints a LOCAL COPY needs, duplicating ONLY the references that have to
    change. Returned as a plan to be shown before anything is applied.
  * `capacity` -- what is left of the tile, metatile and background-graphics
    budgets, SEPARATELY from RESMAP. They are different resources in different
    banks and a report that merges them tells an author nothing.

NOTHING HERE WRITES. `plan_variant` describes; `nesmap.editor` applies it as
one undoable operation.
"""

from __future__ import annotations

from . import periods

#: 8x8 pixels, two bitplanes.
TILE_BYTES = 16
#: CHR units 0-3 are the background pattern table: 4 KiB, 256 tiles.
BACKGROUND_UNITS = 4
CHR_UNIT_BYTES = 1024
#: THE EFFECTIVE TILE CAP IS 128, NOT 256, AND THE CONFIG DOES NOT SAY SO.
#: `world.max_tiles_per_tileset` is 256 because the background pattern table
#: holds 256 tiles -- but `build_chr` writes the production font at tile 128
#: and refuses a tileset that would reach it. An editor that showed "217 tiles
#: free" would be lying by 89.
FONT_TILE_BASE = 128


class SharingError(Exception):
    pass


# ------------------------------------------------------------- usage ----

def _legend_users(maps: list) -> dict:
    """`{metatile: {map: {"chars": [...], "cells": n}}}`."""
    out = {}
    for m in maps:
        legend = m.get("legend") or {}
        rows = m.get("rows") or []
        for ch, mtname in legend.items():
            cells = sum(row.count(ch) for row in rows)
            rec = out.setdefault(mtname, {}).setdefault(
                m.get("name"), {"chars": [], "cells": 0})
            rec["chars"].append(ch)
            rec["cells"] += cells
    return out


def metatile_usage(ts: dict, maps: list) -> dict:
    """Who uses each metatile: maps, cells, legend characters and periods.

    A metatile present in a map's LEGEND but used by no cell is still a
    reference -- removing the metatile would make that legend entry dangling --
    so `maps` and `cells` are reported separately rather than conflated.
    """
    users = _legend_users(maps)
    by_name = {m.get("name"): m for m in maps}
    out = {}
    for mt in ts.get("metatiles") or []:
        name = mt.get("name")
        rec = users.get(name, {})
        places = {}
        for mapname, info in rec.items():
            m = by_name.get(mapname) or {}
            place = periods.place_of(m)
            if place:
                places.setdefault(place, []).append(periods.period_of(m))
        out[name] = {
            "maps": sorted(rec),
            "cells": {k: v["cells"] for k, v in sorted(rec.items())},
            "legend_chars": {k: sorted(v["chars"])
                             for k, v in sorted(rec.items())},
            "total_cells": sum(v["cells"] for v in rec.values()),
            "periods": {p: sorted(x for x in v if x is not None)
                        for p, v in sorted(places.items())},
            "tiles": list(mt.get("tiles") or []),
        }
    return out


def tile_usage(ts: dict, maps: list) -> dict:
    """Who uses each 8x8 tile: metatiles, and through them cells and periods."""
    mt_use = metatile_usage(ts, maps)
    out = {}
    for name in ts.get("tiles") or []:
        out[name] = {"metatiles": [], "quadrants": {}, "cells": {},
                     "total_cells": 0, "periods": {}, "maps": []}
    for mt in ts.get("metatiles") or []:
        mtname = mt.get("name")
        info = mt_use.get(mtname, {})
        for q, tname in enumerate(mt.get("tiles") or []):
            rec = out.setdefault(tname, {
                "metatiles": [], "quadrants": {}, "cells": {},
                "total_cells": 0, "periods": {}, "maps": []})
            if mtname not in rec["metatiles"]:
                rec["metatiles"].append(mtname)
                rec["total_cells"] += info.get("total_cells", 0)
                for mapname, n in (info.get("cells") or {}).items():
                    rec["cells"][mapname] = rec["cells"].get(mapname, 0) + n
                for mapname in info.get("maps") or []:
                    if mapname not in rec["maps"]:
                        rec["maps"].append(mapname)
                for place, ps in (info.get("periods") or {}).items():
                    rec["periods"].setdefault(place, [])
                    for pnum in ps:
                        if pnum not in rec["periods"][place]:
                            rec["periods"][place].append(pnum)
            rec["quadrants"].setdefault(mtname, []).append(
                ("tl", "tr", "bl", "br")[q] if q < 4 else str(q))
    for rec in out.values():
        rec["metatiles"].sort()
        rec["maps"].sort()
        for place in rec["periods"]:
            rec["periods"][place].sort()
    return out


def format_usage(name: str, rec: dict, kind: str = "tile") -> str:
    """One asset's sharing, in the words an author needs before editing it."""
    lines = [f"{kind} {name!r}"]
    if kind == "tile":
        if not rec["metatiles"]:
            lines.append("  used by NO metatile -- editing it changes nothing "
                         "on screen")
        else:
            lines.append(f"  {len(rec['metatiles'])} metatile(s): "
                         + ", ".join(
                             f"{mt} ({'/'.join(rec['quadrants'].get(mt, []))})"
                             for mt in rec["metatiles"]))
    if rec.get("cells"):
        lines.append(f"  {rec['total_cells']} map cell(s): "
                     + ", ".join(f"{m} x{n}"
                                 for m, n in sorted(rec["cells"].items())))
    else:
        lines.append("  no map cell uses it")
    for place, ps in sorted((rec.get("periods") or {}).items()):
        lines.append(f"  place {place!r}: period(s) "
                     + ", ".join(str(p) for p in ps))
    return "\n".join(lines)


# ---------------------------------------------------------- capacity ----

def capacity(ts: dict, tiles: dict, limits: dict) -> dict:
    """Tile, metatile and background-graphics budgets. NOT the RESMAP ledger.

    THREE SEPARATE RESOURCES IN THREE PLACES, which is why they are reported
    apart: tiles and the CHR image live in the CHR ROM's background pattern
    table, metatile tables live in the RESTILE bank, and maps live in RESMAP.
    An author who has run out of tiles has not run out of map bytes, and a
    single "capacity" figure would hide which.
    """
    listed = list(ts.get("tiles") or [])
    metas = list(ts.get("metatiles") or [])
    declared_cap = limits.get("max_tiles_per_tileset", 256)
    # The font is written at tile 128 and the compiler refuses a tileset that
    # reaches it, so that -- not the pattern table -- is the effective cap.
    effective_cap = min(declared_cap, FONT_TILE_BASE)
    anim = (ts.get("animation") or {})
    frames = anim.get("frames") or []
    replacements = set()
    for frame in frames:
        if isinstance(frame, dict):
            replacements.update(v for k, v in frame.items()
                                if not k.startswith("$"))
    drawn_unlisted = sorted(n for n in (tiles or {})
                            if n not in listed and n not in replacements)
    return {
        "tiles": {
            "used": len(listed),
            "declared_cap": declared_cap,
            "cap": effective_cap,
            "free": effective_cap - len(listed),
            "why": (f"the background pattern table holds {declared_cap} tiles, "
                    f"but the production font is written at tile "
                    f"{FONT_TILE_BASE} and the compiler refuses a tileset that "
                    f"reaches it"),
        },
        "metatiles": {
            "used": len(metas),
            "cap": limits.get("max_metatiles_per_tileset", 256),
            "free": limits.get("max_metatiles_per_tileset", 256) - len(metas),
            "why": "a map cell stores a one-byte metatile index",
        },
        "background_chr": {
            "used": len(listed) * TILE_BYTES,
            "cap": FONT_TILE_BASE * TILE_BYTES,
            "free": FONT_TILE_BASE * TILE_BYTES - len(listed) * TILE_BYTES,
            "table": BACKGROUND_UNITS * CHR_UNIT_BYTES,
            "why": (f"{TILE_BYTES} bytes per tile, in CHR units "
                    f"0-{BACKGROUND_UNITS - 1}; the first "
                    f"{FONT_TILE_BASE * TILE_BYTES} bytes are the tileset's"),
        },
        "animation": {
            "frames": len(frames),
            "replacement_tiles": sorted(replacements),
            "why": ("each frame is a separate 2 KiB CHR bank, so animated "
                    "replacements cost CHR banks and NOT tile indices"),
        },
        "drawn_but_unlisted": drawn_unlisted,
    }


def format_capacity(cap: dict) -> str:
    t, m, c = cap["tiles"], cap["metatiles"], cap["background_chr"]
    out = [
        f"  tiles           {t['used']:>4} of {t['cap']:<4} "
        f"{t['free']:>4} free   ({t['why']})",
        f"  metatiles       {m['used']:>4} of {m['cap']:<4} "
        f"{m['free']:>4} free   ({m['why']})",
        f"  background CHR  {c['used']:>4} of {c['cap']:<4} "
        f"{c['free']:>4} free bytes",
    ]
    if cap["animation"]["frames"]:
        out.append(f"  water animation {cap['animation']['frames']} frame(s), "
                   f"{len(cap['animation']['replacement_tiles'])} replacement "
                   f"tile(s), costing no tile index")
    if cap["drawn_but_unlisted"]:
        out.append(f"  drawn but unlisted: "
                   f"{', '.join(cap['drawn_but_unlisted'])} -- not in the ROM")
    out.append("  (RESMAP map bytes are a SEPARATE budget in another bank)")
    return "\n".join(out)


# ----------------------------------------------------------- variants ---

def plan_variant(ts: dict, maps: list, tile_name: str, scope_maps: list,
                 suffix: str = "_var") -> dict:
    """A LOCAL COPY of one tile for a subset of maps, duplicating only what
    must be duplicated.

    What it works out, and why each part is necessary:

      * the new TILE -- a copy of the pixels under a new name, because the
        point is to diverge from the shared original;
      * the new METATILES -- only those that actually reference the tile. A
        metatile that does not use it keeps pointing at the shared art, which
        is what "only the necessary references" means;
      * the LEGEND REPOINTS -- only in `scope_maps`. Every other map keeps its
        legend entry pointing at the original metatile, which is what makes
        "Period I and II unchanged" true at the byte level rather than by
        inspection.

    It returns a PLAN and changes nothing. The capacity cost is included,
    because a variant that does not fit must be refused before it is applied,
    not after.
    """
    listed = list(ts.get("tiles") or [])
    if tile_name not in listed:
        raise SharingError(
            f"tile {tile_name!r} is not listed in tileset "
            f"{ts.get('name')!r}; known: {', '.join(listed[:12])}...")
    use = tile_usage(ts, maps)[tile_name]
    scope = set(scope_maps)
    by_name = {m.get("name"): m for m in maps}
    unknown = sorted(scope - set(by_name))
    if unknown:
        raise SharingError(f"no such map(s): {', '.join(unknown)}")

    new_tile = tile_name + suffix
    if new_tile in listed:
        raise SharingError(f"tile {new_tile!r} already exists")

    mt_by_name = {mt.get("name"): mt for mt in ts.get("metatiles") or []}
    new_metatiles, repoints = [], []
    for mtname in use["metatiles"]:
        mt = mt_by_name[mtname]
        # Which maps IN SCOPE reference this metatile at all? If none, the
        # metatile does not need duplicating for this variant.
        chars = {mapname: sorted(set((by_name[mapname].get("legend") or {}).get(ch)
                                     and ch for ch in
                                     (by_name[mapname].get("legend") or {})
                                     if (by_name[mapname].get("legend")
                                         or {})[ch] == mtname))
                 for mapname in scope}
        chars = {k: [c for c in v if c] for k, v in chars.items()}
        if not any(chars.values()):
            continue
        new_name = mtname + suffix
        if new_name in mt_by_name:
            raise SharingError(f"metatile {new_name!r} already exists")
        variant = dict(mt)
        variant["name"] = new_name
        variant["tiles"] = [new_tile if t == tile_name else t
                            for t in mt.get("tiles") or []]
        new_metatiles.append(variant)
        for mapname, cs in chars.items():
            for ch in cs:
                repoints.append({"map": mapname, "char": ch,
                                 "from": mtname, "to": new_name})

    untouched = sorted(set(use["maps"]) - scope)
    return {
        "tile": tile_name,
        "new_tile": new_tile,
        "scope": sorted(scope),
        "new_metatiles": new_metatiles,
        "repoints": repoints,
        "untouched_maps": untouched,
        "cost": {"tiles": 1, "metatiles": len(new_metatiles)},
        "shared_metatiles_left_alone": sorted(
            set(use["metatiles"]) - {mt["name"][:-len(suffix)]
                                     for mt in new_metatiles}),
    }


def format_plan(plan: dict) -> str:
    out = [f"LOCAL COPY of tile {plan['tile']!r} -> {plan['new_tile']!r}",
           f"  scope: {', '.join(plan['scope']) or 'nothing'}",
           f"  new metatiles ({len(plan['new_metatiles'])}): "
           + ", ".join(mt["name"] for mt in plan["new_metatiles"])]
    for r in plan["repoints"]:
        out.append(f"  repoint {r['map']} legend {r['char']!r}: "
                   f"{r['from']} -> {r['to']}")
    out.append(f"  untouched, still on the shared art: "
               + (", ".join(plan["untouched_maps"]) or "none"))
    out.append(f"  cost: +{plan['cost']['tiles']} tile, "
               f"+{plan['cost']['metatiles']} metatile(s)")
    return "\n".join(out)


def check_plan_capacity(plan: dict, cap: dict) -> list:
    """Findings if applying the plan would not fit. Refuse before, not after."""
    from .validate import Finding
    out = []
    if plan["cost"]["tiles"] > cap["tiles"]["free"]:
        out.append(Finding(
            "TILE_CAPACITY", "error", None, None,
            f"the variant needs {plan['cost']['tiles']} more tile(s) and only "
            f"{cap['tiles']['free']} are free of {cap['tiles']['cap']}. "
            f"{cap['tiles']['why']}"))
    if plan["cost"]["metatiles"] > cap["metatiles"]["free"]:
        out.append(Finding(
            "METATILE_CAPACITY", "error", None, None,
            f"the variant needs {plan['cost']['metatiles']} more metatile(s) "
            f"and only {cap['metatiles']['free']} are free of "
            f"{cap['metatiles']['cap']}"))
    return out
