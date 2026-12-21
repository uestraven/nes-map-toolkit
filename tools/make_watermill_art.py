#!/usr/bin/env python3
"""Generate the MAP-2 Watermill art fixture: an ISOLATED tree with its own art.

WHY A SECOND FIXTURE TREE. `fixtures/watermill` symlinks the engine's own
`village` tileset and tile sheet, which is right for MAP-0 and MAP-1 -- they
edit maps, not pixels -- and wrong for MAP-2, which edits the artwork. Editing
through those links would change the production engine checkout. So MAP-2 gets
`fixtures/watermill-art`: the same map geometry, its own `watermill` tileset,
and ORIGINAL PROVISIONAL ART drawn here.

THE ART IS ORIGINAL AND PROVISIONAL. Nothing here is copied or derived from any
commercial game. It is drawn to exercise the editor -- grass, a dirt path, a
riverbank, water, a wooden bridge and a mill wall, which is exactly the list
MAP-2 item 3 names -- and it implies NO production art decision and NO story
decision. The geometry is inherited from the MAP-1 fixture so the route,
period and capacity evidence carries across unchanged.

    python3 -I tools/make_watermill_art.py --out fixtures/watermill-art \\
        --from fixtures/watermill
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# ---------------------------------------------------------------- palettes
# Four background palettes. ENTRY 0 IS THE UNIVERSAL BACKDROP and the hardware
# has exactly one of it, so all four must agree -- the compiler refuses them
# otherwise and `validate.check_tileset` reports it as UNIVERSAL_COLOUR.
#
# Palette 1 carries a TAN as well as two blues, which is not the obvious
# choice: it is what lets the riverbank show earth meeting water inside one
# attribute cell. A water-only palette would make the bank read as pale water.
PALETTES = [
    {"name": "field", "colours": ["0F", "0A", "19", "27"],
     "note": "backdrop, dark green, green, tan -- grass, dirt, trees, fence "
             "share this so a path can cross a field without an attribute seam"},
    {"name": "river", "colours": ["0F", "12", "31", "27"],
     "note": "backdrop, blue, pale blue, tan -- the tan is the riverbank's "
             "earth, so bank and water fit in one attribute cell"},
    {"name": "timber", "colours": ["0F", "07", "17", "37"],
     "note": "backdrop, dark brown, brown, light tan -- the mill and the bridge"},
    {"name": "stone", "colours": ["0F", "00", "10", "30"],
     "note": "backdrop, dark grey, grey, white -- the mill floor and stonework"},
]

# ------------------------------------------------------------------- tiles
# Each entry is eight rows of eight characters: `.` is the backdrop and 1-3 are
# the palette's colour indices. Written as literals rather than generated from
# noise, because artwork has to be reviewable in a diff and reproducible by eye.
TILES = {
    "blank": ["........"] * 8,

    # ---- grass: two variants so a field is not visibly tiled -------------
    "grass_a": [
        "11111111", "11121111", "11111111", "12111112",
        "11111111", "11111211", "11111111", "21111121",
    ],
    "grass_b": [
        "11111111", "11111121", "11211111", "11111111",
        "12111112", "11111111", "11121111", "11111111",
    ],
    "grass_tuft": [
        "11111111", "11121111", "11232111", "11121111",
        "11111111", "12111112", "11111111", "11111111",
    ],

    # ---- dirt path -------------------------------------------------------
    "dirt_a": [
        "33333333", "31333333", "33333133", "33333333",
        "33133333", "33333331", "33333333", "31333333",
    ],
    "dirt_b": [
        "33333333", "33331333", "33133333", "33333333",
        "33333133", "31333333", "33333333", "33313333",
    ],
    "dirt_top": [
        "11111111", "12121212", "31313131", "33333333",
        "33133333", "33333333", "33331333", "33333333",
    ],
    "dirt_bot": [
        "33333333", "33331333", "33333333", "33133333",
        "33333333", "31313131", "12121212", "11111111",
    ],

    # ---- water: two variants, flowing ------------------------------------
    "water_a": [
        "11111111", "11211111", "12121111", "11111121",
        "11111212", "11111111", "11211111", "11121111",
    ],
    "water_b": [
        "11111111", "11111211", "11112121", "12111111",
        "21211111", "11111111", "11112111", "11111211",
    ],

    # ---- riverbank: THE SHARED ASSET MAP-2 ITEM 3 EDITS -------------------
    # GRAVEL, NOT AN EDGE, and that is a drawing decision the geometry forces.
    # The river runs north-south and the same `riverbank` metatile sits on BOTH
    # banks, so a tile with earth on one side would read correctly on the west
    # bank and backwards on the east. A pebbled shallow reads the same either
    # way. Colour 3 is the tan gravel, 1 and 2 the two blues.
    "bank_dry": [
        "33133313", "31333133", "33133331", "13331333",
        "33133133", "31331333", "33133313", "13313133",
    ],
    "bank_wet": [
        "13313131", "31131313", "13313131", "31133131",
        "13131331", "31313113", "13131311", "11313131",
    ],

    # ---- the wooden bridge -----------------------------------------------
    "plank_l": [
        "22222222", "21111112", "22222222", "21111112",
        "22222222", "21111112", "22222222", "21111112",
    ],
    "plank_r": [
        "22222222", "21111112", "22222222", "21111112",
        "22222222", "21111112", "22222222", "21111112",
    ],
    "rail_l": [
        "33333333", "31111113", "11111111", "22222222",
        "21111112", "22222222", "21111112", "22222222",
    ],
    "rail_r": [
        "33333333", "31111113", "11111111", "22222222",
        "21111112", "22222222", "21111112", "22222222",
    ],

    # ---- the mill: timber wall, stone course, roof, door, window ----------
    "timber_a": [
        "22222222", "23333332", "22222222", "23333332",
        "22222222", "23333332", "22222222", "23333332",
    ],
    "timber_b": [
        "23333332", "22222222", "23333332", "22222222",
        "23333332", "22222222", "23333332", "22222222",
    ],
    "stonework": [
        "22222222", "21112111", "22222222", "11211121",
        "22222222", "21112111", "22222222", "11211121",
    ],
    "roof_l": [
        "....3333", "...33333", "..333333", ".3333333",
        "33333333", "33322333", "33333333", "33222333",
    ],
    "roof_r": [
        "3333....", "33333...", "333333..", "3333333.",
        "33333333", "33322333", "33333333", "33322333",
    ],
    "door_top": [
        "22222222", "23333332", "23111132", "23111132",
        "23111132", "23111132", "23111132", "23111132",
    ],
    "door_bottom": [
        "23111132", "23111132", "23112132", "23111132",
        "23111132", "23111132", "23333332", "22222222",
    ],
    "window_top": [
        "22222222", "23333332", "23111132", "23111132",
        "23133132", "23111132", "23111132", "23333332",
    ],
    "window_bottom": [
        "22222222", "22222222", "22222222", "22222222",
        "22222222", "22222222", "22222222", "22222222",
    ],

    # ---- trees and fence --------------------------------------------------
    "tree_tl": [
        "....1111", "..112222", ".1122222", "11222222",
        "11222222", "11222222", ".1122222", "..112222",
    ],
    "tree_tr": [
        "1111....", "222211..", "2222211.", "22222211",
        "22222211", "22222211", "2222211.", "222211..",
    ],
    "tree_bl": [
        "..112222", "....1122", "......33", "......33",
        "1111..33", "11111133", "11111111", "11111111",
    ],
    "tree_br": [
        "222211..", "2211....", "33......", "33......",
        "33..1111", "33111111", "11111111", "11111111",
    ],
    "fence_post": [
        "11311111", "11311111", "33333333", "11311111",
        "33333333", "11311111", "11311111", "11111111",
    ],
    "fence_rail": [
        "11111111", "11111111", "33333333", "11111111",
        "33333333", "11111111", "11111111", "11111111",
    ],

    # ---- interior ---------------------------------------------------------
    "floor_a": [
        "22222222", "21111112", "21111112", "21111112",
        "21111112", "21111112", "21111112", "22222222",
    ],
    "floor_b": [
        "21111112", "22222222", "21111112", "21111112",
        "21111112", "21111112", "22222222", "21111112",
    ],
    "rug_tl": [
        "33333333", "32222222", "32333333", "32322222",
        "32323333", "32323222", "32323233", "32323232",
    ],
    "rug_tr": [
        "33333333", "22222223", "33333323", "22222323",
        "33332323", "22232323", "33232323", "23232323",
    ],
    "rug_bl": [
        "32323232", "32323233", "32323222", "32323333",
        "32322222", "32333333", "32222222", "33333333",
    ],
    "rug_br": [
        "23232323", "33232323", "22232323", "33332323",
        "22222323", "33333323", "22222223", "33333333",
    ],
    "stone_a": [
        "22222222", "23333332", "23222232", "23233232",
        "23232332", "23222232", "23333332", "22222222",
    ],
    "stone_b": [
        "23333332", "22222222", "23333332", "23222232",
        "23222232", "23333332", "22222222", "23333332",
    ],
}

SHEET_HEADER = """ORIGINAL PROVISIONAL ARTWORK for the NES Map Toolkit's MAP-2
Watermill art fixture.

NOTHING HERE IS COPIED OR DERIVED FROM ANY COMMERCIAL GAME. It is drawn to
exercise the toolkit's tile and metatile editor against the engine's real
compiler, and it implies NO production art decision and NO story decision.

Generated by tools/make_watermill_art.py. Hand edits made through the editor
are spliced into this file in place, so this header and the section comments
below survive them.

Format. Each tile is a `tile <name>` line followed by exactly 8 rows of
exactly 8 characters. Characters are colour indices within the metatile's
background palette:

  .  colour 0  the universal backdrop, shared by all four palettes
  1  colour 1
  2  colour 2
  3  colour 3"""

SECTIONS = [
    ("blank", "the empty tile -- index 0, so an uninitialised nametable byte "
              "renders as backdrop rather than as noise"),
    ("grass_a", "grass and its tuft variant"),
    ("dirt_a", "the dirt path, with its top and bottom edges"),
    ("water_a", "the river"),
    ("bank_dry", "THE RIVERBANK -- the shared asset MAP-2 item 3 edits. "
                 "Pebbled gravel, drier above and wetter below, so the same "
                 "tile reads correctly on both banks of a north-south river"),
    ("plank_l", "the wooden bridge: planks and the rail course"),
    ("timber_a", "the mill: timber wall, stone course, roof, door, window"),
    ("tree_tl", "trees and the fence"),
    ("floor_a", "the mill interior"),
]

# --------------------------------------------------------------- metatiles
# Order IS the index stored in every map cell, so this list is append-only
# once maps reference it.
METATILES = [
    ("void", ["blank"] * 4, 0, "void", "solid"),
    ("grass", ["grass_a", "grass_b", "grass_b", "grass_a"], 0, "grass", "open"),
    ("grass_tuft", ["grass_a", "grass_tuft", "grass_b", "grass_a"], 0,
     "grass", "open"),
    ("path", ["dirt_a", "dirt_b", "dirt_b", "dirt_a"], 0, "path", "open"),
    ("path_top", ["dirt_top", "dirt_top", "dirt_a", "dirt_b"], 0, "path",
     "open"),
    ("path_bot", ["dirt_b", "dirt_a", "dirt_bot", "dirt_bot"], 0, "path",
     "open"),
    ("tree", ["tree_tl", "tree_tr", "tree_bl", "tree_br"], 0, "forest",
     "solid"),
    ("fence", ["fence_post", "fence_rail", "grass_a", "grass_b"], 0,
     "boundary", "solid"),
    ("water", ["water_a", "water_b", "water_b", "water_a"], 1, "water",
     "water"),
    ("riverbank", ["bank_dry", "bank_dry", "bank_wet", "bank_wet"], 1,
     "water", "water"),
    ("bridge", ["rail_l", "rail_r", "plank_l", "plank_r"], 2, "path", "open"),
    ("wall", ["timber_a", "timber_b", "timber_b", "timber_a"], 2, "structure",
     "solid"),
    ("wall_brick", ["stonework", "stonework", "stonework", "stonework"], 2,
     "structure", "solid"),
    ("roof", ["roof_l", "roof_r", "timber_a", "timber_b"], 2, "structure",
     "solid"),
    ("door", ["door_top", "door_top", "door_bottom", "door_bottom"], 2,
     "doorway", "open"),
    ("window", ["window_top", "window_top", "window_bottom",
                "window_bottom"], 2, "structure", "solid"),
    ("floor", ["floor_a", "floor_b", "floor_b", "floor_a"], 3, "floor",
     "open"),
    ("rug", ["rug_tl", "rug_tr", "rug_bl", "rug_br"], 3, "floor", "open"),
    ("stone", ["stone_a", "stone_b", "stone_b", "stone_a"], 3, "stone",
     "open"),
    ("stone_wall", ["stone_b", "stone_a", "stone_a", "stone_b"], 3,
     "structure", "solid"),
]

#: Legend changes from the MAP-1 fixture: `W` becomes the new `riverbank`
#: metatile, and `H` is the new wooden bridge.
LEGEND_REMAP = {"water_edge": "riverbank"}
BRIDGE_CHAR = "H"
BRIDGE_ROW = 12
BRIDGE_COLS = (14, 15, 16, 17)


def build_sheet() -> str:
    """The tile sheet, with its header and section comments in place."""
    starts = dict(SECTIONS)
    out = ["# " + l if l else "#" for l in SHEET_HEADER.splitlines()]
    out.append("")
    for name, rows in TILES.items():
        if name in starts:
            out.append("# " + "-" * 60)
            text = starts[name]
            words, line = text.split(), "#"
            for w in words:
                if len(line) + len(w) + 1 > 72:
                    out.append(line)
                    line = "#  " + w
                else:
                    line = f"{line} {w}"
            out.append(line)
        out.append(f"tile {name}")
        out.extend(rows)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def build_tileset() -> dict:
    return {
        "$comment": (
            "MAP-2 WATERMILL ART FIXTURE. ORIGINAL PROVISIONAL ARTWORK, not "
            "copied or derived from any commercial game, implying no "
            "production art decision and no story decision. Generated by "
            "tools/make_watermill_art.py in the NES Map Toolkit. It exists so "
            "the tile and metatile editor can be qualified against the "
            "engine's real compiler WITHOUT writing to the engine checkout: "
            "`fixtures/watermill` symlinks the engine's own tileset, and this "
            "tree does not."),
        "name": "watermill",
        "version": 1,
        "tile_sheet": "tiles/watermill.tiles",
        "$palette_comment": (
            "Four background palettes. ENTRY 0 IS THE UNIVERSAL BACKDROP: real "
            "hardware has one backdrop colour for the whole background, so all "
            "four must be identical and the compiler refuses them otherwise."),
        "palettes": PALETTES,
        "$tile_comment": (
            "Order defines the CHR tile index, so this list is append-only "
            "once the ROM ships. Index 0 is `blank` so an uninitialised "
            "nametable byte renders as backdrop."),
        "tiles": list(TILES),
        "$metatile_comment": (
            "Order defines the metatile index stored in map data, so THIS list "
            "is append-only too: inserting one silently repaints every map "
            "above it. Tiles are listed top-left, top-right, bottom-left, "
            "bottom-right."),
        "metatiles": [
            {"name": name, "tiles": list(quad), "palette": pal,
             "terrain": terrain, "collision": collision}
            for name, quad, pal, terrain, collision in METATILES
        ],
    }


def convert_map(m: dict) -> dict:
    """The MAP-1 map geometry on the new tileset.

    Only four things change: the declared tileset, the legend entry that named
    `water_edge`, a new legend character for the wooden bridge, and the bridge
    row's cells. Everything else -- ids, spawn, transitions, NPCs, `$editor`
    routes and landmarks, every annotation -- is carried through untouched, so
    the MAP-1 route and period evidence still applies to this tree.
    """
    out = dict(m)
    out["tileset"] = "watermill"
    legend = dict(out.get("legend") or {})
    for ch, name in list(legend.items()):
        if name in LEGEND_REMAP:
            legend[ch] = LEGEND_REMAP[name]
    if out.get("width", 0) > 20:            # the period maps, not the interior
        legend[BRIDGE_CHAR] = "bridge"
        rows = list(out["rows"])
        row = rows[BRIDGE_ROW]
        for x in BRIDGE_COLS:
            if row[x] == "#":
                row = row[:x] + BRIDGE_CHAR + row[x + 1:]
        rows[BRIDGE_ROW] = row
        out["rows"] = rows
    out["legend"] = legend
    out["$comment"] = (
        "MAP-2 WATERMILL ART FIXTURE. The MAP-1 geometry on an ORIGINAL "
        "PROVISIONAL tileset of its own, so the artwork can be edited without "
        "touching the engine checkout. No production art or story decision is "
        "implied. Generated by tools/make_watermill_art.py.")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="src", default="fixtures/watermill")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    src = pathlib.Path(a.src)

    for sub in ("maps", "tiles", "tilesets", "sprites", "characters"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    (out / "tiles" / "watermill.tiles").write_text(build_sheet())
    (out / "tilesets" / "watermill.json").write_text(
        json.dumps(build_tileset(), indent=2, ensure_ascii=True) + "\n")
    print(f"wrote {out}/tiles/watermill.tiles  ({len(TILES)} tiles)")
    print(f"wrote {out}/tilesets/watermill.json  "
          f"({len(METATILES)} metatiles, {len(PALETTES)} palettes)")

    for path in sorted((src / "maps").glob("*.json")):
        m = convert_map(json.loads(path.read_text()))
        (out / "maps" / path.name).write_text(
            json.dumps(m, indent=2, ensure_ascii=True) + "\n")
        print(f"wrote {out}/maps/{path.name}")
    print("\nlink the borrowed sprite, roster and battle resources with:")
    print(f"  python3 tools/link_fixture.py --engine <engine> "
          f"--fixture {out} --only-shared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
