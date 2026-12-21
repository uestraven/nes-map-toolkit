"""Destructive-edit refusal: changes that silently throw authored work away.

WHAT THIS IS NOT. It is not a second validator. `nesmap.validate` answers "is
the result legal?" from the result alone. This module answers a different
question that needs TWO states to answer at all: "does getting from the old map
to the new one destroy something nobody asked to destroy?" A map can be
perfectly legal after a resize that dropped two hundred painted cells.

THE SHAPE OF EVERY CHECK HERE. Each one compares the authored map on disk with
the authored map about to replace it, and reports what would be LOST, with the
count and the place. `shrink` is the clearest case: reducing a 32x24 map to
32x12 is legal, compiles, and deletes twelve rows of work. The compiler has
nothing to say about it and should not -- it never saw the old map.

REFUSED BY DEFAULT, OVERRIDDEN EXPLICITLY. `findings` are errors. A caller that
genuinely means it passes `allow_destructive=True`, and that decision is
recorded by the caller rather than assumed here. Assignment item 2 asks for
refusal with actionable diagnostics, so every message names the count, the
place and what to do instead.
"""

from __future__ import annotations

import pathlib

from .validate import Finding

#: How much of a map's cells may change in one save before it is treated as a
#: wholesale replacement rather than an edit. A brush stroke is a handful of
#: cells; an import that clobbered the wrong map changes nearly all of them.
#: Not a law -- a tripwire, reported with the actual percentage so the author
#: can see whether it was theirs.
WHOLESALE_FRACTION = 0.60


def _cells_in_region(m: dict, x0: int, y0: int, x1: int, y1: int,
                     background: str) -> dict:
    """`{char: count}` for the non-background cells of a region."""
    out = {}
    for y in range(y0, min(y1, len(m.get("rows") or []))):
        row = m["rows"][y]
        for x in range(x0, min(x1, len(row))):
            ch = row[x]
            if ch != background:
                out[ch] = out.get(ch, 0) + 1
    return out


def _background(m: dict) -> str:
    """The commonest character, treated as 'not painted' for a loss count.

    A deliberate approximation, and the reason it is safe: it is used only to
    make the LOSS COUNT readable. The refusal does not depend on it -- a shrink
    that drops only background is still reported, with a count of zero named
    cells and the row range it removes.
    """
    counts = {}
    for row in m.get("rows") or []:
        for ch in row:
            counts[ch] = counts.get(ch, 0) + 1
    return max(counts, key=counts.get) if counts else "."


# ----------------------------------------------------------- one map ----

def check_map_edit(before: dict, after: dict, before_ts: dict = None,
                   after_ts: dict = None) -> list:
    """Everything destructive about replacing `before` with `after`.

    `before_ts` / `after_ts` are the tilesets on each side. They are optional,
    and supplying them is what lets a LEGEND REPOINT be judged properly: see
    `LEGEND_REMAPPED` below.
    """
    name = before.get("name") or after.get("name")
    out = []

    # ---- 1. a shrink deletes cells ------------------------------------
    bw, bh = before.get("width", 0), before.get("height", 0)
    aw, ah = after.get("width", 0), after.get("height", 0)
    if aw < bw or ah < bh:
        bg = _background(before)
        lost = {}
        if aw < bw:
            for ch, n in _cells_in_region(before, aw, 0, bw, bh, bg).items():
                lost[ch] = lost.get(ch, 0) + n
        if ah < bh:
            for ch, n in _cells_in_region(before, 0, ah, min(aw, bw), bh,
                                          bg).items():
                lost[ch] = lost.get(ch, 0) + n
        total = (bw * bh) - (min(aw, bw) * min(ah, bh))
        named = ", ".join(f"{n}x {ch!r} ({(before.get('legend') or {}).get(ch)})"
                          for ch, n in sorted(lost.items(), key=lambda kv: -kv[1]))
        out.append(Finding(
            "SHRINK_DROPS_CELLS", "error", name, (min(aw, bw), min(ah, bh)),
            f"resizing {bw}x{bh} to {aw}x{ah} DELETES {total} authored cells, "
            f"including {named or 'no named terrain'}. The engine will compile "
            f"the smaller map happily -- it never saw the larger one. If the "
            f"shrink is intended, repaint the region you want to keep inside "
            f"the new bounds first, or save with the destructive override",
            {"before": [bw, bh], "after": [aw, ah], "cells_deleted": total,
             "named_cells_deleted": lost}))

    # ---- 2. a legend entry removed while cells still use it ------------
    lb = before.get("legend") or {}
    la = after.get("legend") or {}
    used_after = set()
    for row in after.get("rows") or []:
        used_after.update(row)
    for ch in sorted(set(lb) - set(la)):
        still = sum(row.count(ch) for row in after.get("rows") or [])
        if still:
            out.append(Finding(
                "LEGEND_ENTRY_IN_USE", "error", name, None,
                f"legend entry {ch!r} -> {lb[ch]!r} was removed, but {still} "
                f"cell(s) still use it. The compiler will refuse the map at "
                f"the first such cell. Repaint those cells, or keep the legend "
                f"entry",
                {"char": ch, "metatile": lb[ch], "cells": still}))
        else:
            # An unused alias is the author's own vocabulary and removing it is
            # a real loss of intent, but it breaks nothing -- so it warns.
            out.append(Finding(
                "LEGEND_ALIAS_DROPPED", "warning", name, None,
                f"unused legend entry {ch!r} -> {lb[ch]!r} was removed. Nothing "
                f"breaks, but the alias was part of the authored vocabulary",
                {"char": ch, "metatile": lb[ch]}))

    # ---- 3. a legend entry repointed ------------------------------------
    # AN APPEARANCE VARIANT IS NOT A SILENT REINTERPRETATION, and treating them
    # alike made MAP-2's own local-copy workflow unusable: repointing Period
    # III's `W` from `riverbank` to `riverbank_weathered` was refused as data
    # loss, when the two metatiles differ only in which tile one quadrant names.
    #
    # The line drawn here is BEHAVIOUR. If the new metatile has the same
    # collision class and the same terrain, the cells still behave exactly as
    # they did and only their picture changed -- that is a variant, and it
    # warns. If either changed, the cells now obstruct or carry the player
    # differently without one row being touched, which is the hazard, and it
    # is an error. With no tilesets supplied there is no way to tell, so the
    # strict reading stands.
    for ch in sorted(set(lb) & set(la)):
        if lb[ch] == la[ch]:
            continue
        affected = sum(row.count(ch) for row in after.get("rows") or [])
        was_mt = _metatile(before_ts, lb[ch])
        now_mt = _metatile(after_ts, la[ch])
        same_behaviour = (
            was_mt is not None and now_mt is not None
            and was_mt.get("collision") == now_mt.get("collision")
            and was_mt.get("terrain") == now_mt.get("terrain"))
        if same_behaviour:
            out.append(Finding(
                "LEGEND_REVARIANTED", "warning", name, None,
                f"legend entry {ch!r} was repointed from {lb[ch]!r} to "
                f"{la[ch]!r}, changing how {affected} cell(s) LOOK. Collision "
                f"({now_mt.get('collision')}) and terrain "
                f"({now_mt.get('terrain')}) are unchanged, so nothing behaves "
                f"differently -- this is an appearance variant",
                {"char": ch, "was": lb[ch], "now": la[ch],
                 "cells_affected": affected,
                 "collision": now_mt.get("collision"),
                 "terrain": now_mt.get("terrain")}))
        else:
            detail = {"char": ch, "was": lb[ch], "now": la[ch],
                      "cells_affected": affected}
            if was_mt is not None and now_mt is not None:
                detail["collision"] = [was_mt.get("collision"),
                                       now_mt.get("collision")]
                detail["terrain"] = [was_mt.get("terrain"),
                                     now_mt.get("terrain")]
                why = (f" Collision goes {was_mt.get('collision')} -> "
                       f"{now_mt.get('collision')} and terrain "
                       f"{was_mt.get('terrain')} -> {now_mt.get('terrain')}, "
                       f"so those cells now BEHAVE differently.")
            else:
                why = (" The tilesets were not supplied, so whether the "
                       "behaviour changed cannot be established.")
            out.append(Finding(
                "LEGEND_REMAPPED", "error", name, None,
                f"legend entry {ch!r} was repointed from {lb[ch]!r} to "
                f"{la[ch]!r}, which changes what {affected} already-painted "
                f"cell(s) mean without touching one row.{why} If you meant to "
                f"change those cells, repaint them; if you meant a variant, "
                f"keep the collision and terrain the same",
                detail))

    # ---- 4. identity changes -------------------------------------------
    if before.get("name") != after.get("name"):
        out.append(Finding(
            "MAP_RENAMED", "error", name, None,
            f"the map is renamed from {before.get('name')!r} to "
            f"{after.get('name')!r}. Every transition in the set that names the "
            f"old map would break, and the file on disk is named after the old "
            f"one. Rename the file and update the transitions together",
            {"was": before.get("name"), "now": after.get("name")}))
    if before.get("id") != after.get("id"):
        out.append(Finding(
            "MAP_ID_CHANGED", "error", name, None,
            f"the map id changes from {before.get('id')} to {after.get('id')}. "
            f"Ids must stay dense from zero and the engine indexes the map "
            f"table by id, so changing one renumbers the set",
            {"was": before.get("id"), "now": after.get("id")}))
    if before.get("tileset") != after.get("tileset"):
        out.append(Finding(
            "TILESET_CHANGED", "error", name, None,
            f"the tileset changes from {before.get('tileset')!r} to "
            f"{after.get('tileset')!r}. Every metatile index in the map means "
            f"something different under another tileset, and a resource tree "
            f"compiles exactly one",
            {"was": before.get("tileset"), "now": after.get("tileset")}))

    # ---- 5. records dropped wholesale ----------------------------------
    for key, code, label in (("transitions", "TRANSITIONS_DROPPED",
                              "transition"),
                             ("npcs", "NPCS_DROPPED", "NPC")):
        nb = len(before.get(key) or [])
        na = len(after.get(key) or [])
        if na < nb:
            out.append(Finding(
                code, "error", name, None,
                f"{nb - na} {label} record(s) would be removed ({nb} -> {na}). "
                f"Each one is authored content with a destination or a "
                f"placement; the engine cannot tell a deletion from a map that "
                f"never had them",
                {"key": key, "was": nb, "now": na}))

    # ---- 6. authored annotations and editor metadata ------------------
    carried_before = {k for k in before if not k.startswith("_")}
    carried_after = {k for k in after if not k.startswith("_")}
    for key in sorted(carried_before - carried_after):
        out.append(Finding(
            "AUTHORED_FIELD_DROPPED", "error", name, None,
            f"authored field {key!r} would be removed. An annotation, a period "
            f"link or a field no tool recognises is still authored content, "
            f"and a save that drops one cannot be undone from the file",
            {"field": key}))

    from . import periods
    mb = (before.get(periods.EDITOR_KEY) or {})
    ma = (after.get(periods.EDITOR_KEY) or {})
    lost_marks = sorted(set((mb.get("landmarks") or {}))
                        - set((ma.get("landmarks") or {})))
    if lost_marks:
        out.append(Finding(
            "LANDMARKS_DROPPED", "error", name, None,
            f"landmark(s) {', '.join(repr(k) for k in lost_marks)} would be "
            f"removed from $editor. Landmarks are what make the periods of a "
            f"place comparable; dropping one makes that comparison silently "
            f"stop covering it",
            {"landmarks": lost_marks}))
    nb_routes, na_routes = len(mb.get("routes") or []), len(ma.get("routes") or [])
    if na_routes < nb_routes:
        out.append(Finding(
            "ROUTES_DROPPED", "error", name, None,
            f"{nb_routes - na_routes} declared route(s) would be removed "
            f"({nb_routes} -> {na_routes}). A removed route is a reachability "
            f"guarantee that stops being checked, which is the quietest way to "
            f"lose one",
            {"was": nb_routes, "now": na_routes}))

    # ---- 7. wholesale replacement tripwire -----------------------------
    if aw == bw and ah == bh and before.get("rows") and after.get("rows"):
        changed = sum(1 for rb, ra in zip(before["rows"], after["rows"])
                      for cb, ca in zip(rb, ra) if cb != ca)
        total = bw * bh
        if total and changed / total >= WHOLESALE_FRACTION:
            out.append(Finding(
                "WHOLESALE_REPLACEMENT", "warning", name, None,
                f"{changed} of {total} cells change in one save "
                f"({100.0 * changed / total:.0f} %). That is a replacement "
                f"rather than an edit. If an import landed on the wrong map "
                f"this is what it looks like",
                {"changed": changed, "total": total,
                 "fraction": changed / total}))
    return out


# ------------------------------------------------------- the whole set --

def check_set_edit(before_maps: list, after_maps: list) -> list:
    """Destructive changes that only the whole set can show."""
    out = []
    bn = {m.get("name"): m for m in before_maps}
    an = {m.get("name"): m for m in after_maps}

    for name in sorted(set(bn) - set(an)):
        referrers = [f"{m.get('name')}[{i}]"
                     for m in after_maps
                     for i, t in enumerate(m.get("transitions") or [])
                     if t.get("to") == name]
        out.append(Finding(
            "MAP_DELETED", "error", name, None,
            f"map {name!r} would be removed from the set"
            + (f", and {len(referrers)} transition(s) still point at it: "
               f"{', '.join(referrers)}" if referrers
               else ". Nothing points at it, but the map ids must still be "
                    "dense from zero afterwards"),
            {"referrers": referrers}))

    # A map nothing can enter is a map the player never sees. Map 0 is the
    # start, so it needs no incoming transition; any other does.
    for name, m in sorted(an.items()):
        if m.get("id") == 0:
            continue
        incoming = sum(1 for other in after_maps
                       for t in (other.get("transitions") or [])
                       if t.get("to") == name)
        was = sum(1 for other in before_maps
                  for t in (other.get("transitions") or [])
                  if t.get("to") == name) if name in bn else 0
        if incoming == 0 and was > 0:
            out.append(Finding(
                "MAP_ORPHANED", "error", name, None,
                f"map {name!r} had {was} incoming transition(s) and would now "
                f"have none. It is still compiled and still costs bank bytes, "
                f"and the player can never reach it. Only map 0 may have no "
                f"way in",
                {"was": was}))
    return out


# ----------------------------------------------------------- the gate ---

def refuse(findings: list, allow_destructive: bool = False) -> tuple:
    """`(ok, message)` for an export gate.

    Warnings never refuse: a dropped unused alias and a wholesale replacement
    are things an author should SEE, not things a tool should block.
    """
    errors = [f for f in findings if f.severity == "error"]
    if not errors or allow_destructive:
        return True, ""
    return False, "\n".join(
        ["DESTRUCTIVE EDIT REFUSED -- nothing was written:"]
        + [f"  {f}" for f in errors]
        + ["  Save with the destructive override if every one of these is "
           "intended."])


def format_findings(findings: list) -> str:
    if not findings:
        return "  no destructive change"
    return "\n".join(f"  {f}" for f in findings)


# --------------------------------------------------- tileset and artwork --

def _load_pair(root):
    """`(tileset, tiles)` for a tree, or `None` if it cannot be read."""
    from . import art, engineio
    try:
        ts = engineio.load_tileset(engineio.resource_root_tileset(root))
        tiles = art.parse_tile_sheet(pathlib.Path(root) / ts["tile_sheet"])
        return ts, tiles
    except Exception:
        return None


def check_tileset_edit(live_root, staged_root) -> list:
    """Destructive changes to the tileset and the tile sheet.

    THE ARTWORK IS THE MOST SHARED THING IN THE TREE, which is why MAP-2's
    assignment gates writes to it behind R1 and R2. One tile is referenced by
    many metatiles; one metatile by many map cells across many periods. A
    rename is a dangling reference, a deletion is every user of it broken, and
    a REORDER changes the CHR index of every tile above it -- which breaks
    nothing by itself, because metatiles name tiles, and still rewrites the
    whole CHR binary.
    """
    live, staged = _load_pair(live_root), _load_pair(staged_root)
    if live is None or staged is None:
        return []
    (ts_b, tiles_b), (ts_a, tiles_a) = live, staged
    where = ts_b.get("name", "<tileset>")
    out = []

    if ts_b.get("name") != ts_a.get("name"):
        out.append(Finding(
            "TILESET_RENAMED", "error", where, None,
            f"the tileset is renamed from {ts_b.get('name')!r} to "
            f"{ts_a.get('name')!r}. Every map declares its tileset by name and "
            f"the compiler refuses a map whose declaration disagrees",
            {"was": ts_b.get("name"), "now": ts_a.get("name")}))
    if ts_b.get("tile_sheet") != ts_a.get("tile_sheet"):
        out.append(Finding(
            "TILE_SHEET_REPOINTED", "error", where, None,
            f"the tile sheet moves from {ts_b.get('tile_sheet')!r} to "
            f"{ts_a.get('tile_sheet')!r}. The old sheet is left on disk and "
            f"nothing reads it",
            {"was": ts_b.get("tile_sheet"), "now": ts_a.get("tile_sheet")}))

    # ---- tiles ---------------------------------------------------------
    names_b = list(ts_b.get("tiles") or [])
    names_a = list(ts_a.get("tiles") or [])
    users = _tile_users(ts_a)
    for name in [n for n in names_b if n not in names_a]:
        by = users.get(name, [])
        out.append(Finding(
            "TILE_DELISTED", "error", where, None,
            f"tile {name!r} is no longer listed"
            + (f", and {len(by)} metatile(s) still use it: "
               f"{', '.join(by)}" if by
               else ". Nothing references it, but its CHR index is gone and "
                    "every tile above it shifts down"),
            {"tile": name, "used_by": by}))
    for name in sorted(set(tiles_b) - set(tiles_a)):
        out.append(Finding(
            "TILE_ART_DELETED", "error", where, None,
            f"the pixels of tile {name!r} are gone from the sheet. Artwork is "
            f"not recoverable from the tileset, which only names it",
            {"tile": name}))
    kept = [n for n in names_b if n in names_a]
    if [names_a.index(n) for n in kept] != sorted(names_a.index(n)
                                                  for n in kept):
        out.append(Finding(
            "TILE_ORDER_CHANGED", "warning", where, None,
            "the order of existing tiles changed. Metatiles name tiles rather "
            "than index them, so nothing breaks -- but tile order IS the CHR "
            "index, so the whole CHR binary and every tile index in the ROM "
            "move",
            {"before": names_b, "after": names_a}))

    # ---- metatiles -----------------------------------------------------
    mb = {mt.get("name"): mt for mt in (ts_b.get("metatiles") or [])}
    ma = {mt.get("name"): mt for mt in (ts_a.get("metatiles") or [])}
    cell_users = _metatile_users(live_root)
    for name in sorted(set(mb) - set(ma)):
        where_used = cell_users.get(name, {})
        total = sum(where_used.values())
        out.append(Finding(
            "METATILE_DELETED", "error", where, None,
            f"metatile {name!r} is gone"
            + (f", and {total} map cell(s) still use it across "
               f"{len(where_used)} map(s): "
               + ", ".join(f"{m} x{n}" for m, n in sorted(where_used.items()))
               if where_used
               else ". No map cell uses it, but every metatile above it "
                    "shifts index"),
            {"metatile": name, "cells": where_used}))
    order_b = [n for n in mb if n in ma]
    if [list(ma).index(n) for n in order_b] != sorted(list(ma).index(n)
                                                      for n in order_b):
        out.append(Finding(
            "METATILE_ORDER_CHANGED", "error", where, None,
            "the order of existing metatiles changed. Metatile order IS the "
            "index stored in every map cell, so reordering silently repaints "
            "every map that uses them",
            {"before": list(mb), "after": list(ma)}))
    for name in sorted(set(mb) & set(ma)):
        b, a = mb[name], ma[name]
        if b.get("collision") != a.get("collision"):
            where_used = cell_users.get(name, {})
            out.append(Finding(
                "METATILE_COLLISION_CHANGED", "warning", where, None,
                f"metatile {name!r} collision changes from "
                f"{b.get('collision')!r} to {a.get('collision')!r}, which "
                f"changes where the player can walk in "
                f"{len(where_used)} map(s). Every affected map is revalidated",
                {"metatile": name, "was": b.get("collision"),
                 "now": a.get("collision"), "maps": sorted(where_used)}))
        lost = [k for k in b if k not in a]
        if lost:
            out.append(Finding(
                "METATILE_FIELD_DROPPED", "error", where, None,
                f"metatile {name!r} would lose field(s) "
                f"{', '.join(repr(k) for k in lost)}. A field no tool "
                f"recognises is still authored content",
                {"metatile": name, "fields": lost}))

    # ---- palettes and annotations --------------------------------------
    pb, pa = ts_b.get("palettes") or [], ts_a.get("palettes") or []
    if len(pa) < len(pb):
        out.append(Finding(
            "PALETTES_DROPPED", "error", where, None,
            f"{len(pb) - len(pa)} palette(s) would be removed. The hardware "
            f"has exactly four background palettes and metatiles index them"))
    for key in sorted(k for k in ts_b if k not in ts_a):
        out.append(Finding(
            "TILESET_FIELD_DROPPED", "error", where, None,
            f"tileset field {key!r} would be removed",
            {"field": key}))
    return out


def _metatile(ts: dict, name: str):
    if not ts:
        return None
    for mt in ts.get("metatiles") or []:
        if mt.get("name") == name:
            return mt
    return None


def _tile_users(ts: dict) -> dict:
    """`{tile name: [metatiles using it]}`."""
    out = {}
    for mt in ts.get("metatiles") or []:
        for t in mt.get("tiles") or []:
            out.setdefault(t, [])
            if mt.get("name") not in out[t]:
                out[t].append(mt.get("name"))
    return out


def _metatile_users(root) -> dict:
    """`{metatile name: {map name: cell count}}` across a whole tree."""
    from . import engineio
    out = {}
    try:
        maps = engineio.resource_root_maps(root)
    except Exception:
        return out
    for m in maps:
        legend = m.get("legend") or {}
        for ch, mtname in legend.items():
            n = sum(row.count(ch) for row in m.get("rows") or [])
            if n:
                out.setdefault(mtname, {})
                out[mtname][m.get("name")] = \
                    out[mtname].get(m.get("name"), 0) + n
    return out
