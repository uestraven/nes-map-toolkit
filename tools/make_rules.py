#!/usr/bin/env python3
"""Write the starter terrain rule set for a tileset.

    python3 tools/make_rules.py --tileset fixtures/watermill-art/tilesets/watermill.json \
        --out rules/watermill-starter.json

WHY GENERATE IT. A rule set is 79 mask-to-metatile mappings and 79 recipes for
assembling those metatiles out of 8x8 tiles. Typed by hand that is 158 chances
to put a quadrant in the wrong corner, and the mistake shows up as one wrong
shoreline cell three weeks later. The shapes follow from the mask arithmetic,
so they are computed from it.

THE OUTPUT IS ORDINARY DATA. `rules/*.json` is hand-editable afterwards and
nothing reads this script at runtime -- change a quadrant, rename a metatile,
drop a family, and Studio will use what the file says. See docs/MAP4_RULES.md.

NO NEW 8x8 TILES. Every shape is assembled from tiles the artwork already has,
which is why terrain automation costs metatile slots and no graphics memory.
That is a property of this starter set, not of the rule format.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nesmap import terrain                                  # noqa: E402

#: `self` mode bits, as the engine's quadrants see them.
N, E, S, W = 1, 2, 4, 8

#: Which orthogonal connections touch each quadrant of a 16x16 metatile.
QUAD_TOUCHES = {"tl": (N, W), "tr": (N, E), "bl": (S, W), "br": (S, E)}
QUAD_ORDER = ("tl", "tr", "bl", "br")


def self_quadrants(mask, on, off, both=None):
    """Quadrant tiles for a self-shaping cell.

    A quadrant is MATERIAL when either orthogonal touching it connects. So an
    isolated stub keeps only the half pointing at its neighbour, an L bend
    keeps three quadrants, and a straight or a junction fills the cell -- which
    is simply true of a road one metatile wide: at this scale a straight road
    and a crossroads are the same picture, and the shape shows at the ends and
    the corners, where it matters.
    """
    out = []
    for i, q in enumerate(QUAD_ORDER):
        a, b = QUAD_TOUCHES[q]
        hit_a, hit_b = bool(mask & a), bool(mask & b)
        if both is not None and hit_a and hit_b:
            out.append(both[i % len(both)])
        elif hit_a or hit_b:
            out.append(on[i % len(on)])
        else:
            out.append(off[i % len(off)])
    return out


def fringe_quadrants(mask, on, off):
    """Quadrant tiles for a ground cell touching the terrain.

    One bit per quadrant, so the sandy fringe appears exactly on the corners
    of the cell that the water reaches -- including diagonally.
    """
    out = []
    for i, q in enumerate(QUAD_ORDER):
        bit = terrain.FRINGE_BITS[q]
        out.append((on if mask & bit else off)[i % 2])
    return out


def fence_quadrants(mask, post, rail, empty):
    """A fence: a post where a vertical run touches, rails where a horizontal
    one does, and nothing where neither. The post doubles as the junction."""
    out = []
    for i, q in enumerate(QUAD_ORDER):
        a, b = QUAD_TOUCHES[q]
        vertical = bool(mask & (a if a in (N, S) else b if b in (N, S) else 0))
        horizontal = bool(mask & (a if a in (E, W) else b if b in (E, W) else 0))
        if vertical:
            out.append(post)
        elif horizontal:
            out.append(rail)
        else:
            out.append(empty[i % 2])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tileset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default="Watermill starter rules")
    a = ap.parse_args()

    ts = json.loads(pathlib.Path(a.tileset).read_text())
    have_tiles = set(ts.get("tiles") or [])
    have_mt = {mt["name"]: mt for mt in ts.get("metatiles") or []}

    def need(*tiles):
        gaps = [t for t in tiles if t not in have_tiles]
        if gaps:
            raise SystemExit(f"this tileset has no tile(s) {gaps}; the starter "
                             f"rules are written for the Watermill artwork. "
                             f"See docs/MAP4_RULES.md to write your own.")

    need("grass_a", "grass_b", "bank_dry", "dirt_a", "dirt_b",
         "stone_a", "stone_b", "stonework", "tree_tl", "tree_tr",
         "tree_bl", "tree_br", "fence_post", "fence_rail")

    families, recipes = {}, {}

    def emit(name, tiles, palette, collision, terrain_kind, note):
        """Record a metatile recipe, unless the tileset already has one."""
        if name in have_mt:
            return name
        recipes[name] = {"tiles": tiles, "palette": palette,
                         "collision": collision, "terrain": terrain_kind,
                         "note": note}
        return name

    # ---------------------------------------------------------- river ----
    # FRINGE. The water stays water; the LAND beside it grows a sandy fringe
    # on exactly the corners the water reaches. `bank_dry` is a 3/1 dither, so
    # in the field palette it reads as sand speckled with grass -- a shoreline
    # seen from the bank. Collision stays OPEN: these are land cells, and the
    # player is meant to be able to walk up to the water.
    river_masks = {}
    for mask in range(1, 16):
        name = f"bank_{mask:02d}"
        river_masks[str(mask)] = emit(
            name,
            fringe_quadrants(mask, ("bank_dry", "bank_dry"),
                             ("grass_a", "grass_b")),
            0, "open", "grass",
            f"riverbank: water touches quadrant(s) "
            f"{'+'.join(q for q in QUAD_ORDER if mask & terrain.FRINGE_BITS[q])}")
    families["river"] = {
        "label": "River",
        "mode": "fringe",
        "paints": "water",
        "ground": "grass",
        "edge_is": "different",
        "precedence": 30,
        "protected": ["bridge", "door"],
        "masks": river_masks,
        "note": "Paints water. The land beside it grows a sandy bank on the "
                "corners the water reaches. Bridges and doors are never "
                "overwritten, so a crossing survives the river being widened "
                "around it.",
        "collision_note": "Water is impassable and the bank is walkable. "
                          "Nothing here changes a collision class to fit the "
                          "art: the bank cells are land and are declared open.",
    }

    # ----------------------------------------------------- dirt road -----
    road_masks = {}
    for mask in range(16):
        quads = self_quadrants(mask, ("dirt_a", "dirt_b"),
                               ("grass_a", "grass_b"))
        if quads == ["dirt_a", "dirt_b", "dirt_b", "dirt_a"] and "path" in have_mt:
            road_masks[str(mask)] = "path"           # the artwork already has it
            continue
        name = f"road_{mask:02d}"
        road_masks[str(mask)] = emit(
            name, quads, 0, "open", "path",
            "dirt road: connects " + (
                "+".join(d for d, b in (("N", N), ("E", E), ("S", S), ("W", W))
                         if mask & b) or "nothing"))
    families["road_dirt"] = {
        "label": "Dirt road",
        "mode": "self",
        "paints": road_masks["15"],
        "ground": "grass",
        "edge_is": "same",
        "precedence": 40,
        "protected": ["bridge", "door"],
        "members": sorted(set(road_masks.values())),
        "masks": road_masks,
        "note": "Connects to neighbouring dirt. Ends keep a half cell, bends "
                "keep three quarters, and straights and junctions fill the "
                "cell -- at one metatile wide they are the same picture. "
                "Erasing a segment repairs the ends either side.",
        "collision_note": "Walkable throughout.",
    }

    # ---------------------------------------------------- stone path ----
    # A DISTINCT MATERIAL. Stone tiles use colour indices 2 and 3 and grass
    # uses 1 and 2, so a metatile cannot hold both and keep its colours: a
    # stone path shaped against grass would render the grass in greys. It is
    # shaped against `stonework` instead -- mortar at the edges, flags in the
    # middle -- which keeps the whole cell in the stone palette.
    stone_masks = {}
    for mask in range(16):
        quads = self_quadrants(mask, ("stone_a", "stone_b"),
                               ("stonework", "stonework"))
        if quads == ["stone_a", "stone_b", "stone_b", "stone_a"] \
                and "stone" in have_mt:
            stone_masks[str(mask)] = "stone"
            continue
        name = f"flag_{mask:02d}"
        stone_masks[str(mask)] = emit(
            name, quads, 3, "open", "stone",
            "stone path: connects " + (
                "+".join(d for d, b in (("N", N), ("E", E), ("S", S), ("W", W))
                         if mask & b) or "nothing"))
    families["path_stone"] = {
        "label": "Stone path",
        "mode": "self",
        "paints": stone_masks["15"],
        "ground": "grass",
        "edge_is": "same",
        "precedence": 45,
        "protected": ["bridge", "door"],
        "members": sorted(set(stone_masks.values())),
        "masks": stone_masks,
        "note": "A separate material from the dirt road: stone flags with "
                "mortar at the open edges. Where the two meet, the stone path "
                "wins, because it has the higher precedence.",
        "collision_note": "Walkable throughout.",
    }

    # -------------------------------------------------------- forest ----
    forest_masks = {}
    for mask in range(16):
        quads = self_quadrants(
            mask, ("tree_tl", "tree_tr", "tree_bl", "tree_br"),
            ("grass_a", "grass_b"))
        quads = [("tree_tl", "tree_tr", "tree_bl", "tree_br")[i]
                 if quads[i].startswith("tree") else quads[i]
                 for i in range(4)]
        if all(q.startswith("tree") for q in quads) and "tree" in have_mt:
            forest_masks[str(mask)] = "tree"
            continue
        name = f"wood_{mask:02d}"
        forest_masks[str(mask)] = emit(
            name, quads, 0, "solid", "forest",
            "forest: canopy toward " + (
                "+".join(d for d, b in (("N", N), ("E", E), ("S", S), ("W", W))
                         if mask & b) or "nothing"))
    families["forest"] = {
        "label": "Forest",
        "mode": "self",
        "paints": forest_masks["15"],
        "ground": "grass",
        "edge_is": "same",
        "precedence": 20,
        "protected": ["bridge", "door"],
        "members": sorted(set(forest_masks.values())),
        "masks": forest_masks,
        "note": "A continuous canopy inside, a broken edge at the boundary. "
                "Cut a clearing and the trees around it re-form their edge. "
                "A road or a stone path keeps its way through, because both "
                "outrank the forest.",
        "collision_note": "Solid throughout -- trees block the player. The "
                          "boundary cells are solid too, even where part of "
                          "the picture is grass, because any canopy in a cell "
                          "blocks it.",
    }

    # --------------------------------------------------------- fence ----
    fence_masks = {}
    for mask in range(16):
        quads = fence_quadrants(mask, "fence_post", "fence_rail",
                                ("grass_a", "grass_b"))
        if quads == list(have_mt.get("fence", {}).get("tiles") or []):
            fence_masks[str(mask)] = "fence"
            continue
        name = f"rail_{mask:02d}"
        fence_masks[str(mask)] = emit(
            # `boundary` is a TERRAIN in the engine's vocabulary, not a
            # collision class; the collision classes are open, solid and
            # water. The existing `fence` metatile spells it the same way.
            name, quads, 0, "solid", "boundary",
            "fence: joins " + (
                "+".join(d for d, b in (("N", N), ("E", E), ("S", S), ("W", W))
                         if mask & b) or "nothing (a lone post)"))
    families["fence"] = {
        "label": "Fence",
        "mode": "self",
        "paints": fence_masks["15"],
        "ground": "grass",
        "edge_is": "same",
        "precedence": 50,
        "protected": ["bridge", "door"],
        "members": sorted(set(fence_masks.values())),
        "masks": fence_masks,
        "note": "Joins into runs, corners, tees and crossings, with a post at "
                "every junction and an end cap at every end. Leave a cell out "
                "and the gap stays a gap -- the two ends cap themselves "
                "rather than reaching across it.",
        "collision_note": "A boundary, which the engine treats as solid.",
    }

    # ----------------------------------------------------- variation ----
    families["grass_variation"] = {
        "label": "Grass variation",
        "mode": "fringe",
        "paints": "grass_tuft",
        "ground": "grass",
        "edge_is": "same",
        "precedence": 10,
        "protected": ["bridge", "door"],
        "masks": {},
        "variants": ["grass_tuft"],
        "note": "Decorative only. Scatters tufts through grass, chosen from "
                "the map name and the cell so the same cell always gets the "
                "same one -- it survives a reload, an unrelated edit and an "
                "undo. Reroll a selection to ask for different ones.",
        "collision_note": "Both are walkable grass, and the variation cannot "
                          "change that: every alternative is declared with the "
                          "same collision class and terrain as what it "
                          "replaces, and a rule set whose alternatives differ "
                          "is refused.",
    }

    out = {
        "version": 1,
        "name": a.name,
        "tileset": ts.get("name"),
        "generated_by": "tools/make_rules.py",
        "note": ("Terrain rules for Studio. Metatiles are named, never "
                 "numbered, and no coordinate of any particular map appears "
                 "here. Edit freely -- nothing regenerates this at runtime. "
                 "See docs/MAP4_RULES.md."),
        "families": families,
        "provision": {
            "note": ("How to assemble each map tile this rule set needs out of "
                     "8x8 tiles the artwork already has. Studio shows the cost "
                     "and asks before adding any of them; it never adds one "
                     "silently, and it adds NO new 8x8 tiles at all."),
            "metatiles": recipes,
        },
    }

    path = pathlib.Path(a.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=True) + "\n")

    rs = terrain.RuleSet(out, source=path)
    print(f"wrote {path}")
    print(f"  families:   {', '.join(sorted(rs.families))}")
    print(f"  recipes:    {len(recipes)} new map tiles, 0 new 8x8 tiles")
    reused = sorted({v for f in rs.families.values()
                     for v in f.masks.values()} & set(have_mt))
    print(f"  reused:     {reused}")
    gaps = rs.missing(ts)
    print(f"  missing from the tileset as it stands: "
          f"{sum(len(v) for v in gaps.values())} map tile(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
