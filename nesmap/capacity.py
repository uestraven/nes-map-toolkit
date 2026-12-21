"""The byte ledger: what a map and a map set occupy in the RESMAP bank.

EVERY CONSTANT HERE IS A MIRROR, NOT A DEFINITION. The engine's
`tools/gen_world_assets.py` is the one authority on the encoded size of a map,
and this module exists so the editor can show a budget before the compiler is
run -- not so it can disagree with it. `nesmap.compiler.cross_check_ledger`
re-runs the real compiler and fails if these figures ever drift from its
report, which is what keeps the mirror honest.

Mirrored from engine 2e746a1, gen_world_assets.py:

    MAP_HEADER_BYTES      = 23     (map format 4)
    TRANSITION_BYTES      = 6
    NPC_BYTES             = 7
    MAP_TABLE_ENTRY_BYTES = 2
    total = header + 2*height + width*height + 6*transitions + 7*npcs

The bank is ONE PRG bank, `prg_bank_size` from the ROM config (8,192), and the
map table lives in it with the maps.
"""

from __future__ import annotations

MAP_HEADER_BYTES = 23
TRANSITION_BYTES = 6
NPC_BYTES = 7
MAP_TABLE_ENTRY_BYTES = 2

#: Which engine revision these constants were read from. A ledger that cannot
#: name its source is a ledger nobody can re-verify.
MIRRORED_FROM = {
    "repo": "github.com/uestraven/jrpg-engine",
    "revision": "2e746a18a67477fde58863e6c1812efd7851c316",
    "file": "tools/gen_world_assets.py",
    "map_format_version": 4,
}


def map_encoded_bytes(m: dict) -> dict:
    """Part by part, the same five parts and the same arithmetic as the engine."""
    w, h = m["width"], m["height"]
    parts = {
        "header": MAP_HEADER_BYTES,
        "row_table": 2 * h,
        "tile_data": w * h,
        "transitions": len(m.get("transitions") or []) * TRANSITION_BYTES,
        "npcs": len(m.get("npcs") or []) * NPC_BYTES,
    }
    parts["total"] = sum(parts.values())
    return parts


def encoded_breakdown(parts: dict) -> str:
    return (f"header {parts['header']} + row table {parts['row_table']} + "
            f"tile data {parts['tile_data']} + transitions "
            f"{parts['transitions']} + NPC records {parts['npcs']}")


def hypothetical(width: int, height: int, transitions: int = 0,
                 npcs: int = 0) -> dict:
    """The ledger for a map that does not exist yet.

    This is how the editor answers "will a 48x40 fit" before a cell is painted,
    and how a capacity assessment is written without authoring six maps first.
    """
    return map_encoded_bytes({"width": width, "height": height,
                              "transitions": [None] * transitions,
                              "npcs": [None] * npcs})


def bank_ledger(maps: list, bank_bytes: int = 8192,
                per_map_budget: int = 8000) -> dict:
    """The whole set against the bank, with every per-map figure beside it.

    Reports rather than raises: a ledger is what the editor shows while the
    author is still deciding. `nesmap.validate` is what refuses an export.
    """
    rows = []
    for m in maps:
        parts = map_encoded_bytes(m)
        rows.append({
            "name": m.get("name", m.get("_name", "?")),
            "id": m.get("id"),
            "width": m["width"],
            "height": m["height"],
            "transitions": len(m.get("transitions") or []),
            "npcs": len(m.get("npcs") or []),
            "parts": parts,
            "bytes": parts["total"],
            "over_per_map": parts["total"] > per_map_budget,
        })
    table = len(maps) * MAP_TABLE_ENTRY_BYTES
    used = table + sum(r["bytes"] for r in rows)
    return {
        "maps": rows,
        "map_table_bytes": table,
        "bank_bytes": bank_bytes,
        "used": used,
        "free": bank_bytes - used,
        "over_bank": used > bank_bytes,
        "excess": max(0, used - bank_bytes),
        "per_map_budget": per_map_budget,
        "utilisation": used / bank_bytes,
    }


def format_ledger(led: dict) -> str:
    """The ledger as the compiler would print it, plus the author's verdict."""
    out = []
    for r in sorted(led["maps"], key=lambda r: (r["id"] is None, r["id"])):
        flag = "  ** OVER THE PER-MAP BUDGET **" if r["over_per_map"] else ""
        out.append(f"  map {r['id']} {r['name']}: {r['width']}x{r['height']} "
                   f"metatiles, {r['bytes']} bytes{flag}")
        out.append(f"      {encoded_breakdown(r['parts'])}")
    pct = 100.0 * led["utilisation"]
    out.append(f"  map bank: {led['used']} of {led['bank_bytes']} bytes "
               f"({pct:.1f}%), {led['free']} free -- {len(led['maps'])} maps "
               f"plus a {led['map_table_bytes']}-byte map table")
    if led["over_bank"]:
        worst = max(led["maps"], key=lambda r: r["bytes"])
        out.append(f"  AGGREGATE OVERFLOW: {led['excess']} bytes over one PRG "
                   f"bank. The largest map is {worst['name']} at "
                   f"{worst['bytes']} bytes.")
    return "\n".join(out)


def fit_in(free_bytes: int, width: int, height: int, transitions: int = 0,
           npcs: int = 0) -> dict:
    """How many maps of one shape fit in a given number of free bytes.

    Each map costs its encoded size PLUS its two map-table bytes, which is the
    figure authors get wrong: a set that fits by the encoded sizes alone can
    still overflow on the table.
    """
    each = hypothetical(width, height, transitions, npcs)["total"] \
        + MAP_TABLE_ENTRY_BYTES
    return {"bytes_each": each, "fits": free_bytes // each,
            "free_bytes": free_bytes,
            "remainder": free_bytes - (free_bytes // each) * each}
