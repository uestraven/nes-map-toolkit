#!/usr/bin/env python3
"""Generate the disposable MAP-0 Watermill Village fixture.

THIS FIXTURE IS TEST DATA AND NOTHING ELSE. Assignment step 3 asks for a
disposable 32x24 test area with a river, a bridge, a mill footprint and a path
to a door, in three independent period maps sharing landmark IDs. It
establishes no story canon, no geography and no final art: every metatile comes
from the engine's existing `village` tileset, which that tileset's own header
classifies as temporary engineering artwork.

The three periods are GENERATED FROM ONE LAYOUT FUNCTION so they agree on the
river, the bridge row and the mill footprint -- which is what makes the step-5
test meaningful. If they differed by accident, "Period I and III are
byte-identical after editing Period II" would prove nothing.

Run:  python3 -I tools/make_watermill_fixture.py --out fixtures/watermill
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

W, H = 32, 24

# The legend. Every character resolves to a metatile the `village` tileset
# already defines; the toolkit refuses to paint one that does not.
LEGEND = {
    ".": "grass",
    ",": "grass_tuft",
    "#": "path",
    "~": "water",
    "W": "water_edge",
    "T": "tree",
    "F": "fence",
    "B": "wall",
    "K": "wall_brick",
    "R": "roof",
    "D": "door",
    "N": "window",
    "S": "stone",
    "Z": "stone_wall",
}

# ---- the shared geometry, named once -------------------------------------
RIVER_BANKS = (14, 17)          # water_edge columns
RIVER_WATER = (15, 16)          # open water columns
BRIDGE_ROW = 12                 # the row the bridge crosses on, in EVERY period
PATH_ROW = 12
MILL_X0, MILL_X1 = 21, 25       # inclusive
MILL_Y0 = 8                     # roof starts here; the structure is 4 rows
MILL_DOOR = (23, 11)
SPAWN = (3, 12)

#: The landmark IDs every period shares. EDITOR-ONLY: they live in `$editor`,
#: which the engine's compiler never reads.
LANDMARKS = {
    "bridge_west": (14, BRIDGE_ROW),
    "bridge_east": (17, BRIDGE_ROW),
    "mill_door": MILL_DOOR,
    "west_approach": SPAWN,
    "river_head": (15, 0),
}

# ---- MAP-1 D3 fixture geometry -------------------------------------------
# Period III alone carries a SECOND CROSSING and a GATED POCKET, so one fixture
# can demonstrate all four cases item 4 asks for without disturbing the Period
# II scenario MAP-0 step 5 already qualifies against.
FORD_ROW = 18                   # Period III's alternate crossing
FENCE_GAP_III = (21, 15)        # the way south past Period III's fence
LOFT_DOOR = (28, 3)             # Period III's gated exit, ringed by trees
LOFT_RING = ((27, 3), (29, 3), (28, 2), (28, 4))


def blank() -> list:
    return [["." for _ in range(W)] for _ in range(H)]


def put(g, x, y, ch):
    g[y][x] = ch


def hline(g, y, x0, x1, ch):
    for x in range(x0, x1 + 1):
        put(g, x, y, ch)


def rect(g, x0, y0, x1, y1, ch):
    for y in range(y0, y1 + 1):
        hline(g, y, x0, x1, ch)


def base_layout(g) -> None:
    """The river, the bridge, the path and the mill footprint.

    Shared by all three periods so the landmarks mean the same cells.
    """
    for y in range(H):
        for x in RIVER_BANKS:
            put(g, x, y, "W")
        for x in RIVER_WATER:
            put(g, x, y, "~")
    # THE BRIDGE: the path simply continues across the four river columns.
    # A dedicated bridge metatile would be nicer and the tileset has none, so
    # step 3's "use available art or placeholders" applies -- the geometry is
    # what this fixture tests, not the picture.
    hline(g, BRIDGE_ROW, RIVER_BANKS[0], RIVER_BANKS[1], "#")
    hline(g, PATH_ROW, 1, RIVER_BANKS[0] - 1, "#")
    hline(g, PATH_ROW, RIVER_BANKS[1] + 1, MILL_DOOR[0] + 1, "#")


def mill(g, wall: str, roof_rows: int = 2, ruined: bool = False) -> None:
    """The mill footprint: roof, a wall course with windows, then the door wall.

    `wall` is the structural metatile, which is how the three periods show the
    same building in three conditions without moving it.
    """
    y = MILL_Y0
    for _ in range(roof_rows):
        hline(g, y, MILL_X0, MILL_X1, "R")
        y += 1
    hline(g, y, MILL_X0, MILL_X1, wall)
    for x in range(MILL_X0 + 1, MILL_X1):
        put(g, x, y, "N")
    y += 1
    hline(g, y, MILL_X0, MILL_X1, wall)
    put(g, MILL_DOOR[0], MILL_DOOR[1], "D")
    if ruined:
        # A gap in the north wall and a fallen corner, so the footprint reads
        # as the same building in a later state rather than as a new one.
        put(g, MILL_X0, MILL_Y0, ".")
        put(g, MILL_X1, MILL_Y0, ".")
        put(g, MILL_X1, MILL_Y0 + 2, "Z")


def rows_of(g) -> list:
    return ["".join(r) for r in g]


# ---------------------------------------------------------- the periods --

def period_one() -> list:
    """Earliest: a timber mill, an unmade track, young trees."""
    g = blank()
    base_layout(g)
    mill(g, "B")
    for x, y in ((1, 1), (5, 3), (9, 2), (2, 20), (7, 21), (26, 2), (30, 5),
                 (28, 20), (20, 21), (11, 19)):
        put(g, x, y, "T")
    for x, y in ((4, 8), (8, 16), (12, 6), (19, 17), (27, 15), (23, 19)):
        put(g, x, y, ",")
    return rows_of(g)


def period_two() -> list:
    """Middle: the mill is brick and larger, the track is fenced and widened."""
    g = blank()
    base_layout(g)
    mill(g, "K")
    hline(g, 15, 1, 13, "F")
    put(g, 7, 15, ".")                        # the gate gap in the fence
    hline(g, 15, 18, 30, "F")
    put(g, 24, 15, ".")
    hline(g, 11, 1, 13, "#")                  # a second, northern track
    put(g, 13, 11, "#")
    rect(g, 26, 9, 28, 10, "S")               # a stone yard beside the mill
    for x, y in ((1, 1), (5, 2), (30, 3), (2, 21), (29, 21), (19, 20)):
        put(g, x, y, "T")
    return rows_of(g)


def period_three() -> list:
    """Latest: part-ruined mill, a second crossing downstream, a sealed loft.

    THE TWO EXTRA FEATURES ARE FOR MAP-1 D3 AND NOTHING ELSE:

      * a FORD on row 18, so the mill door stays reachable when the row-12
        bridge is taken out -- that is the "alternate route" case, and without
        a second crossing the removed-bridge case and the alternate-route case
        would be the same test;
      * a LOFT DOOR at (28,3) ringed by trees, carrying a real transition that
        the player cannot reach. Declared `gated`, so the toolkit reports it as
        closed-as-designed rather than as a broken route. That is the case the
        MAP-0 check got wrong.
    """
    g = blank()
    base_layout(g)
    mill(g, "Z", roof_rows=1, ruined=True)
    rect(g, 26, 9, 29, 12, "S")
    hline(g, 15, 18, 25, "F")
    put(g, *FENCE_GAP_III, ".")
    hline(g, FORD_ROW, RIVER_BANKS[0], RIVER_BANKS[1], "#")
    for x, y in ((1, 1), (2, 3), (4, 1), (6, 4), (9, 2), (11, 5), (3, 19),
                 (6, 21), (10, 20), (26, 2), (27, 21), (30, 19),
                 (19, 3), (20, 20), (12, 17), (8, 8), (4, 6)):
        put(g, x, y, "T")
    # The ring goes down LAST so no scattered tree or tuft can punch a hole in
    # it. A gate that leaks because of decoration would be the quietest
    # possible defect in this fixture.
    for x, y in LOFT_RING:
        put(g, x, y, "T")
    put(g, *LOFT_DOOR, ".")
    for x, y in ((7, 7), (10, 9), (13, 18), (19, 16), (23, 20), (28, 17)):
        put(g, x, y, ",")
    return rows_of(g)


# ------------------------------------------------------------- records ---

def period_map(name: str, map_id: int, period: int, title: str, rows: list,
               enter_cell: list, npcs: list, routes: list = None,
               extra_landmarks: dict = None,
               extra_transitions: list = None) -> dict:
    """One period as an ORDINARY engine map. Key order matches the engine's own
    authored maps, so a diff against assets/world/maps/village.json reads the
    same way."""
    return {
        "$comment": (
            "DISPOSABLE MAP-0 TEST FIXTURE. Generated by "
            "tools/make_watermill_fixture.py in the NES Map Toolkit. It exists "
            "to qualify the toolkit's import, editing, validation, period "
            "comparison and required-route analysis against the engine's own "
            "compiler, and it establishes NO story canon, NO geography and NO "
            "final art. Every metatile comes from the engine's existing "
            "`village` tileset, which that tileset's own header classifies as "
            "temporary engineering artwork. Retained through MAP-1 as "
            "regression evidence; delete this tree when it stops being "
            "cited."),
        "name": name,
        "id": map_id,
        "tileset": "village",
        "palette": 0,
        "init_view": [0, 2],
        "spawn": list(SPAWN),
        "width": W,
        "height": H,
        "$period_comment": (
            f"Period {period} of the Watermill Village fixture: {title}. The "
            f"three periods are INDEPENDENT ENGINE MAPS with independent ids. "
            f"The engine has no concept of a period; what ties them together "
            f"is the `$editor` block below, which the compiler never reads. "
            f"That is why editing one period cannot change the compiled bytes "
            f"of another."),
        "$editor": {
            "place": "watermill_village",
            "period": period,
            "period_title": title,
            "landmarks": dict({k: list(v) for k, v in LANDMARKS.items()},
                              **{k: list(v) for k, v
                                 in (extra_landmarks or {}).items()}),
            "routes": routes or [],
            "$note": (
                "EDITOR-ONLY METADATA. `place` groups the period set, `period` "
                "orders it, `landmarks` names cells so three maps can be "
                "compared cell for cell, and `routes` states which of those "
                "cells MUST be walkable from which start. A landmark is a NAME "
                "FOR A CELL, not a copy of its contents: periods may move one, "
                "and the toolkit reports the drift rather than synchronising "
                "it. NPC records carry no editor metadata because the engine's "
                "NPC validator rejects unknown fields."),
        },
        "legend": dict(LEGEND),
        "transitions": [
            {
                "at": list(MILL_DOOR),
                "to": "mill_interior",
                "enter": list(enter_cell),
                "facing": "up",
                "note": "the mill door",
            },
        ] + list(extra_transitions or []),
        "npcs": npcs,
        "rows": rows,
    }


def npc(name, at, facing="down", behaviour="still", interact=1):
    return {"name": name, "at": list(at), "facing": facing,
            "behaviour": behaviour, "flags": ["solid"], "interact": interact}


def interior() -> dict:
    """The shared mill interior: one room, three doors, one per period.

    A SINGLE INTERIOR WITH THREE RETURN DOORS, and that is a fixture
    compromise worth stating. The engine stores one destination map id per
    transition and has no period concept, so an interior cannot "return to
    whichever period you came from". Three doors is the honest way to give
    every period a valid return destination without a runtime change. A
    production period system would need either one interior per period or an
    engine change; see the decision package, unresolved dependency D2.
    """
    iw, ih = 16, 15
    g = [["K"] * iw for _ in range(ih)]
    for y in range(1, ih - 1):
        for x in range(1, iw - 1):
            g[y][x] = "S" if (x + y) % 7 == 0 else "f"
    for x in (4, 8, 12):
        g[ih - 1][x] = "D"
    return {
        "$comment": ("DISPOSABLE MAP-0 TEST FIXTURE. Generated by "
                     "tools/make_watermill_fixture.py. Establishes no story "
                     "canon or final art."),
        "name": "mill_interior",
        "id": 3,
        "tileset": "village",
        "palette": 3,
        "init_view": [0, 0],
        "spawn": [8, 12],
        "width": iw,
        "height": ih,
        "$return_comment": (
            "THREE RETURN DOORS, ONE PER PERIOD. A transition carries exactly "
            "one destination map id, so a shared interior cannot return to "
            "whichever period the player entered from. Each door is "
            "individually valid, which is what step 3 asks for; the general "
            "case is unresolved dependency D2."),
        "$editor": {
            "routes": INTERIOR_ROUTES,
            "$note": ("The interior is not a period of anything, so it "
                      "declares no `place` and no landmarks -- only the routes "
                      "that must stay walkable. Route checks and period "
                      "comparison are independent features and a map may use "
                      "either without the other."),
        },
        "legend": {"K": "wall_brick", "f": "floor", "S": "stone", "D": "door",
                   "r": "rug"},
        "transitions": [
            {"at": [4, 14], "to": "watermill_i", "enter": [23, 12],
             "facing": "down", "note": "back out to Period I"},
            {"at": [8, 14], "to": "watermill_ii", "enter": [23, 12],
             "facing": "down", "note": "back out to Period II"},
            {"at": [12, 14], "to": "watermill_iii", "enter": [23, 12],
             "facing": "down", "note": "back out to Period III"},
        ],
        "npcs": [npc("miller", [2, 2], "down", "still", 1)],
        "rows": ["".join(r) for r in g],
    }


# ---- MAP-1 D3: the declared routes ---------------------------------------
# WHY EVERY PERIOD DECLARES THE SAME TWO REQUIRED ROUTES. The player reaches a
# period either by starting in it or by coming back out of the mill, so both
# starts have to be checked -- and they are different cells. A spawn-only check
# would pass a map in which the door's own arrival tile is walled off from the
# rest of the village.
CORE_ROUTES = [
    {"from": "spawn", "to": "landmark:mill_door", "requirement": "required",
     "note": "the path west to east, across the river, to the mill door"},
    {"from": "entrance", "to": "landmark:west_approach",
     "requirement": "required",
     "note": "a player who comes back out of the mill can return west"},
    {"from": "spawn", "to": "landmark:bridge_west", "requirement": "required",
     "note": "the crossing itself"},
]

THIRD_PERIOD_ROUTES = CORE_ROUTES + [
    {"from": "spawn", "to": "landmark:ford_south", "requirement": "required",
     "note": "the second crossing downstream, which is what keeps the mill "
             "door reachable when the bridge is taken out"},
    {"from": "spawn", "to": "landmark:loft_door", "requirement": "gated",
     "gate": "north_loft",
     "note": "SEALED BY DESIGN. The loft door is ringed by trees and carries a "
             "real transition the player cannot reach. It is here so the "
             "toolkit has a deliberate story gate to distinguish from a broken "
             "route; opening it is a MAP-5 question, not a MAP-1 defect."},
]

INTERIOR_ROUTES = [
    {"from": "spawn", "to": "exit:watermill_i", "requirement": "required"},
    {"from": "spawn", "to": "exit:watermill_ii", "requirement": "required"},
    {"from": "spawn", "to": "exit:watermill_iii", "requirement": "required"},
    {"from": "entrance", "to": "exit:watermill_i", "requirement": "required",
     "note": "whichever door you came in by, you can reach a way out"},
]


def build() -> list:
    maps = [
        period_map("watermill_i", 0, 1, "the timber mill", period_one(),
                   [4, 13],
                   [npc("carter", [6, 10], "right", "still", 1),
                    npc("child", [20, 17], "left", "anim", 2),
                    npc("fisher", [19, 6], "left", "still", 3)],
                   routes=CORE_ROUTES),
        period_map("watermill_ii", 1, 2, "the brick mill and the fenced track",
                   period_two(), [8, 13],
                   [npc("warden", [10, 13], "up", "still", 1),
                    npc("carter", [20, 17], "left", "still", 2),
                    npc("mason", [27, 13], "up", "anim", 3)],
                   routes=CORE_ROUTES),
        period_map("watermill_iii", 2, 3,
                   "the part-ruined mill, a second crossing and a sealed loft",
                   period_three(), [12, 13],
                   [npc("surveyor", [7, 13], "right", "still", 1),
                    npc("child", [20, 17], "left", "anim", 2),
                    npc("walker", [24, 6], "down", "still", 3)],
                   routes=THIRD_PERIOD_ROUTES,
                   extra_landmarks={"ford_south": (14, FORD_ROW),
                                    "loft_door": LOFT_DOOR},
                   extra_transitions=[
                       {"at": list(LOFT_DOOR), "to": "mill_interior",
                        "enter": [12, 13], "facing": "up",
                        "note": "THE GATED EXIT. A real transition on a cell "
                                "the player cannot reach; see $editor.routes."},
                   ]),
    ]
    maps.append(interior())
    return maps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True,
                    help="the resource tree to write maps/ into")
    a = ap.parse_args()
    out = pathlib.Path(a.out) / "maps"
    out.mkdir(parents=True, exist_ok=True)
    for m in build():
        path = out / f"{m['name']}.json"
        path.write_text(json.dumps(m, indent=2, ensure_ascii=True) + "\n")
        print(f"wrote {path}  ({m['width']}x{m['height']}, id {m['id']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
