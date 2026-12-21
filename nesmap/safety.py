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

def check_map_edit(before: dict, after: dict) -> list:
    """Everything destructive about replacing `before` with `after`."""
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

    # ---- 3. a legend entry repointed, silently changing every user -----
    for ch in sorted(set(lb) & set(la)):
        if lb[ch] != la[ch]:
            affected = sum(row.count(ch) for row in after.get("rows") or [])
            out.append(Finding(
                "LEGEND_REMAPPED", "error", name, None,
                f"legend entry {ch!r} was repointed from {lb[ch]!r} to "
                f"{la[ch]!r}, which changes what {affected} already-painted "
                f"cell(s) depict without touching one row. If you meant to "
                f"change those cells, repaint them; if you meant to add a "
                f"metatile, add a new legend character",
                {"char": ch, "was": lb[ch], "now": la[ch],
                 "cells_affected": affected}))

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
