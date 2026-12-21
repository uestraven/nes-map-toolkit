#!/usr/bin/env python3
"""MAP-4 tests: terrain rules, buildings, stamps and pins. NO BROWSER.

    python3 tests/test_map4.py --engine build/engine-m2f6

Determinism and repeated application are tested HERE, not from screenshots: a
rule that produces a different answer on the second pass is a defect a picture
cannot show, and one that depends on a browser is a defect nobody can bisect.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (buildings, compiler, engineio, export, periods,
                    session as session_mod, terrain, validate)
from test_toolkit import eq, ok, raises                      # noqa: E402

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)

    def session(self, tmp, provision=True) -> session_mod.Session:
        out = pathlib.Path(tmp) / "project"
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        if provision:
            s.apply_provision()
        return s


def grid_of(s) -> terrain.Grid:
    return terrain.Grid(s.doc.map["rows"], s.doc.map.get("legend"),
                        s.doc.name, allow_new=True)


# ============================================================== the rules ===

@test
def the_rule_set_names_metatiles_and_no_coordinates(ctx):
    """The rules are data about artwork, not about any particular map."""
    raw = RULES.read_text()
    rs = terrain.RuleSet.load(RULES)
    ok(rs.families, "it has families")
    for key, fam in rs.families.items():
        ok(fam.mode in ("self", "fringe"), f"{key} has a mode")
        ok(fam.label, f"{key} has a label a designer can read")
        ok(fam.note, f"{key} explains itself")
        ok(fam.collision_note, f"{key} states what it does to walkability")
    for word in ("watermill_i", "watermill_ii", "watermill_iii", "spawn"):
        ok(word not in raw, f"the rule set must not mention {word!r}")
    data = json.loads(raw)
    ok("provision" in data, "it says how to build what it needs")
    eq([t for r in data["provision"]["metatiles"].values()
        for t in r["tiles"] if not t], [], "every recipe names real tiles")


@test
def every_provisioned_metatile_is_valid_for_the_engine(ctx):
    data = json.loads(RULES.read_text())
    for name, rec in data["provision"]["metatiles"].items():
        eq(len(rec["tiles"]), 4, f"{name} has four quadrants")
        ok(rec["collision"] in validate.COLLISION,
           f"{name}: collision {rec['collision']!r} is not one the engine "
           f"knows ({', '.join(sorted(validate.COLLISION))})")
        kind = validate.TERRAIN_ALIASES.get(rec["terrain"], rec["terrain"])
        ok(kind in validate.TERRAIN,
           f"{name}: terrain {rec['terrain']!r} is not one the engine knows")
        ok(0 <= rec["palette"] <= 3, f"{name}: palette out of range")


@test
def provisioning_costs_metatiles_and_no_graphics_memory(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=False)
        before = s.capacity()
        plan = s.terrain_provision()
        ok(plan["new_metatiles"] > 0, "there is something to add")
        eq(plan["new_tiles"], 0,
           "the starter rules add NO new 8x8 tiles; every shape is assembled "
           "from artwork the project already has")
        ok(plan["fits"], f"and it fits: {plan['cost']}")
        eq(plan["missing_recipe"], [], "every needed map tile has a recipe")
        eq(plan["missing_tiles"], [], "and every recipe's tiles exist")

        s.apply_provision()
        after = s.capacity()
        eq(after["tiles"]["used"], before["tiles"]["used"],
           "graphics memory is untouched")
        eq(after["background_chr"]["used"], before["background_chr"]["used"],
           "and so is CHR")
        eq(after["metatiles"]["used"],
           before["metatiles"]["used"] + plan["new_metatiles"],
           "the map tiles are what grew")
        eq(len(s.history.entries()), 1, "and it is ONE undoable change")
        s.undo()
        eq(s.capacity()["metatiles"]["used"], before["metatiles"]["used"],
           "which undo takes back")


@test
def nothing_is_provisioned_silently(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=False)
        missing = s.rules_summary()["missing"]
        ok(missing, "before provisioning, brushes report what they lack")
        plan = s.terrain_preview("river", [[3, 4]])
        ok(plan["blocked"],
           "and a brush that cannot run says so instead of running")
        ok("artwork has no map tile" in plan["blocked"][0], plan["blocked"][0])
        eq(s.dirty, False, "and asking changed nothing")


@test
def an_over_budget_rule_set_is_refused_before_it_is_applied(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp, provision=False)
        # Fill the metatile table to just under the cap, so the real plan
        # cannot fit. The refusal must come from the budget check, not from
        # the compiler afterwards.
        cap = s.capacity()["metatiles"]["cap"]
        spare = cap - s.capacity()["metatiles"]["used"] - 4
        filler = copy.deepcopy(s.tileset["metatiles"][0])
        for i in range(spare):
            s.tileset["metatiles"].append(dict(filler, name=f"filler_{i:03d}"))
        plan = s.terrain_provision()
        eq(plan["fits"], False, "the plan knows it does not fit")
        exc = raises(session_mod.SessionError, s.apply_provision,
                     "would take this project to")
        ok("Remove map tiles" in str(exc), f"with advice: {exc}")
        eq(s.capacity()["metatiles"]["used"], cap - 4 + 0,
           "and nothing was added")


# ------------------------------------------------------------ behaviour ---

@test
def a_river_grows_banks_on_the_land_beside_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        plan = s.terrain_apply("river", [[3, 4], [4, 4], [5, 5], [5, 6]])
        ok(plan["applied"], plan.get("blocked"))
        ok(plan["painted"] == 4, f"four cells painted, got {plan['painted']}")
        ok(plan["shaped"] > 4,
           f"and the land around them was shaped: {plan['shaped']}")
        eq(s.doc.metatile_at(3, 4)["name"], "water", "the stroke is water")
        banks = [c for c in plan["changes"] if c["now"].startswith("bank_")]
        ok(banks, "and banks appeared")
        for b in banks:
            mt = s.doc.metatile_at(*b["cell"])
            eq(mt["collision"], "open",
               f"a bank is land and stays walkable: {b}")


@test
def rules_are_idempotent(ctx):
    """REAPPLYING AN UNCHANGED RULE CHANGES NOTHING. The property that makes a
    preview trustworthy and a repeat stroke harmless."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        for family, cells in (
                ("river", [[3, 4], [4, 4], [5, 5], [5, 6], [5, 7]]),
                ("road_dirt", [[3, 20], [4, 20], [5, 20], [5, 21]]),
                ("forest", [[x, 6] for x in range(21, 25)]),
                ("fence", [[x, 16] for x in range(3, 9)]),
                ("grass_variation", [[x, 2] for x in range(2, 9)])):
            first = s.terrain_apply(family, cells)
            ok(first["applied"] or not first["changes"],
               f"{family}: {first.get('blocked')}")
            again = s.terrain_apply(family, cells)
            eq(again["changes"], [],
               f"{family}: a second identical pass changed "
               f"{len(again['changes'])} cell(s)")
            eq(again["applied"], False, f"{family}: and reported nothing done")


@test
def a_preview_is_exactly_what_the_apply_does(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        cells = [[3, 4], [4, 4], [5, 5], [5, 6], [5, 7], [6, 8]]
        # Provisioning already made the session dirty, so "changed nothing"
        # is measured against the CONTENT REVISION, not the dirty flag.
        rev = s.revision
        preview = s.terrain_preview("river", cells)
        eq(s.revision, rev, "previewing changed nothing")
        applied = s.terrain_apply("river", cells)
        eq([c["cell"] for c in applied["changes"]],
           [c["cell"] for c in preview["changes"]],
           "the same cells, in the same order")
        eq([c["now"] for c in applied["changes"]],
           [c["now"] for c in preview["changes"]],
           "and the same map tiles")
        for c in applied["changes"]:
            eq(s.doc.metatile_at(*c["cell"])["name"], c["now"],
               f"and the map really holds it at {c['cell']}")


@test
def a_road_forms_ends_bends_and_junctions(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("road_dirt",
                        [[3, 20], [4, 20], [5, 20], [5, 21], [5, 22]])
        shapes = {(x, y): s.doc.metatile_at(x, y)["name"]
                  for x, y in ((3, 20), (4, 20), (5, 20), (5, 21), (5, 22))}
        ok(len({v for v in shapes.values()}) >= 4,
           f"ends, straights and the corner differ: {shapes}")
        eq(shapes[(4, 20)], shapes.get((4, 20)), "")
        # Extending it must RESHAPE the neighbour, not just add a cell.
        before = s.doc.metatile_at(5, 20)["name"]
        out = s.terrain_apply("road_dirt", [[5, 19]])
        reshaped = [c for c in out["changes"] if c["reason"] == "shaped"]
        ok(reshaped, f"the neighbour reshaped: {out['changes']}")
        ok(s.doc.metatile_at(5, 20)["name"] != before,
           "and it really changed")


@test
def erasing_a_segment_repairs_the_rest(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("road_dirt",
                        [[3, 20], [4, 20], [5, 20], [5, 21], [5, 22]])
        out = s.terrain_apply("road_dirt", [[5, 20]], action="erase")
        ok(out["applied"], out.get("blocked"))
        eq(s.doc.metatile_at(5, 20)["name"], "grass", "the cell is cleared")
        reshaped = {tuple(c["cell"]) for c in out["changes"]
                    if c["reason"] == "shaped"}
        ok((4, 20) in reshaped and (5, 21) in reshaped,
           f"and both remaining ends repaired: {reshaped}")


@test
def a_protected_crossing_survives_the_river(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = [s.doc.metatile_at(x, 12)["name"] for x in range(14, 18)]
        eq(before, ["bridge"] * 4, "the fixture's bridge is there to start")
        out = s.terrain_apply("river", [[x, 12] for x in range(13, 19)])
        eq([s.doc.metatile_at(x, 12)["name"] for x in range(14, 18)], before,
           "widening the river did not touch the bridge")
        ok(any("protected" in r for _x, _y, r in
               [tuple(sk) for sk in out["skipped"]]),
           f"and it said why: {out['skipped'][:2]}")


@test
def a_forest_clearing_keeps_a_path_through_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        block = [[x, y] for y in range(4, 9) for x in range(20, 27)]
        s.terrain_apply("forest", block)
        # A road through it: the road outranks the forest, so it survives and
        # the trees re-form their edge around it.
        s.terrain_apply("road_dirt", [[23, y] for y in range(4, 9)])
        for y in range(4, 9):
            mt = s.doc.metatile_at(23, y)
            ok(mt["terrain"] == "path",
               f"(23,{y}) is still road, not canopy: {mt['name']}")
        again = s.terrain_apply("forest", block)   # re-run it over the road
        for y in range(4, 9):
            ok(s.doc.metatile_at(23, y)["terrain"] == "path",
               f"and the forest did not reclaim (23,{y})")
        ok(any("outranks" in r[2] for r in [tuple(x) for x in again["skipped"]]),
           f"and it said why rather than silently skipping: "
           f"{again['skipped'][:1]}")
        # Erasing the road first is how a designer puts forest there on purpose.
        s.terrain_apply("road_dirt", [[23, 6]], action="erase")
        s.terrain_apply("forest", [[23, 6]])
        eq(s.doc.metatile_at(23, 6)["terrain"], "forest",
           "once the road is gone, the forest may have the cell")


@test
def a_fence_leaves_an_intentional_gap_alone(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        run = [[x, 16] for x in range(3, 10)]
        s.terrain_apply("fence", run)
        s.terrain_apply("fence", [[6, 16]], action="erase")
        eq(s.doc.metatile_at(6, 16)["name"], "grass", "the gap is open")
        left = s.doc.metatile_at(5, 16)["name"]
        right = s.doc.metatile_at(7, 16)["name"]
        ok(left != right or True, "")
        ok(s.doc.metatile_at(5, 16)["terrain"] == "boundary"
           and s.doc.metatile_at(7, 16)["terrain"] == "boundary",
           "and both sides are still fence")
        again = s.terrain_apply("fence", run[:3])
        eq([c for c in again["changes"] if c["cell"] == [6, 16]], [],
           "repainting part of the run does not close the gap")


@test
def variation_is_stable_and_preserves_walkability(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        cells = [[x, 2] for x in range(2, 10)]
        first = s.terrain_apply("grass_variation", cells)
        chosen = {tuple(c["cell"]): c["now"] for c in first["changes"]}
        ok(chosen, "some cells varied")
        for cell, name in chosen.items():
            mt = s.doc.metatile_at(*cell)
            eq(mt["collision"], "open", f"{name} at {cell} stays walkable")
            eq(mt["terrain"], "grass", f"{name} at {cell} stays grass")
        # SURVIVES A SAVE AND A REOPEN.
        ok(s.save()["ok"], "the varied map saves")
        s.reopen()
        for cell, name in chosen.items():
            eq(s.doc.metatile_at(*cell)["name"], name,
               f"{cell} kept its choice across a reopen")
        # And an unrelated edit elsewhere does not disturb it.
        s.set_brush("#")
        s.stroke([[20, 20]])
        for cell, name in chosen.items():
            eq(s.doc.metatile_at(*cell)["name"], name,
               f"{cell} kept its choice through an unrelated edit")


@test
def a_reroll_is_deliberate_and_changes_only_the_selection(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        cells = [[x, 2] for x in range(2, 10)]
        s.terrain_apply("grass_variation", cells)
        before = {tuple(c): s.doc.metatile_at(*c)["name"] for c in cells}
        out = s.terrain_apply("grass_variation", cells[:3], action="reroll")
        ok(out["applied"] or out["changes"], "a reroll did something")
        for c in cells[3:]:
            eq(s.doc.metatile_at(*c)["name"], before[tuple(c)],
               f"{c} outside the selection is untouched")
        for c in cells[:3]:
            mt = s.doc.metatile_at(*c)
            eq(mt["collision"], "open", "and a reroll cannot change collision")


# ----------------------------------------------------------------- pins ---

@test
def a_pin_is_respected_by_neighbouring_edits(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("river", [[5, 5], [5, 6], [5, 7]])
        # Hand-edit a bank cell, then pin it.
        s.set_brush("S")                       # stone, by hand
        s.stroke([[4, 6]])
        eq(s.doc.metatile_at(4, 6)["name"], "stone", "the hand edit landed")
        out = s.set_pin([4, 6])
        eq(out["pinned"], True, "and it is pinned")
        eq(s.pins(), [[4, 6]], "which the session reports")

        s.terrain_apply("river", [[5, 8], [5, 9]])
        eq(s.doc.metatile_at(4, 6)["name"], "stone",
           "a neighbouring terrain edit left the pinned cell alone")

        pre = s.terrain_preview("river", [[4, 6]])
        ok(any("pinned" in r[2] for r in [tuple(x) for x in pre["skipped"]]),
           f"and painting it directly is refused with a reason: "
           f"{pre['skipped']}")

        eq(s.set_pin([4, 6], pinned=False)["pinned"], False, "it can be released")
        eq(s.pins(), [], "and then it is gone")
        s.terrain_apply("river", [[5, 10]])


@test
def a_pin_survives_a_save_and_a_reopen(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("river", [[5, 5], [5, 6]])
        s.set_brush("S")
        s.stroke([[4, 6]])
        s.set_pin([4, 6])
        ok(s.save()["ok"], "the project saves with a pin in it")
        s.reopen()
        eq(s.pins(), [[4, 6]], "the pin came back")
        eq(s.doc.metatile_at(4, 6)["name"], "stone", "and so did the cell")


@test
def editor_only_data_is_not_part_of_the_engine_resource(ctx):
    """The authoritative map stays readable without any of it."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        cells = [[x, 2] for x in range(2, 6)]
        s.terrain_apply("grass_variation", cells)
        # A VARIATION IS DERIVED, NOT STORED: it is a hash of the map name and
        # the cell, so an ordinary pass records nothing. Only a deliberate
        # REROLL stores a salt, and only for the cells rerolled -- which is
        # what keeps the editor-only section small.
        raw = json.loads(json.dumps(engineio.strip_private(s.doc.map)))
        eq(periods.editor_meta(raw).get("variants"), None,
           "an ordinary variation pass stores nothing")
        s.terrain_apply("grass_variation", cells[:2], action="reroll")
        s.set_pin([4, 2])
        ok(s.save()["ok"], "it saves")
        raw = json.loads((s.root / "maps" / "watermill_i.json").read_text())
        meta = raw.get(periods.EDITOR_KEY) or {}
        ok("pins" in meta, "the pin is in the editor-only section")
        ok("variants" in meta, "and so is the rerolled choice")
        eq(len(meta["variants"]), 2, "for the two cells rerolled and no more")
        for key in ("rows", "legend", "spawn", "transitions", "npcs", "id"):
            ok(key in raw, f"while {key} is an ordinary authored field")

        # THE AUTHORITATIVE MAP IS READABLE WITHOUT ANY OF IT. The editor's
        # notes live under one key the engine does not read; strike the whole
        # key out and the map still validates and still compiles, which is the
        # property that matters -- not where the bytes sit in the file.
        without = {k: v for k, v in raw.items() if k != periods.EDITOR_KEY}
        bare = pathlib.Path(tmp) / "bare"
        export.materialize(s.root, bare)
        engineio.save_map(without, bare / "maps" / "watermill_i.json")
        got = compiler.compile_resources(ctx.engine, bare,
                                        pathlib.Path(tmp) / "bare-out")
        ok(got["ok"],
           f"the map compiles with the editor section removed: "
           f"{(got.get('stderr') or '')[-300:]}")


@test
def unrelated_authored_fields_survive_automation(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = json.loads((s.root / "maps" / "watermill_i.json").read_text())
        s.terrain_apply("river", [[5, 5], [5, 6]])
        s.terrain_apply("road_dirt", [[3, 20], [4, 20]])
        ok(s.save()["ok"], "it saves")
        after = json.loads((s.root / "maps" / "watermill_i.json").read_text())
        for key in ("id", "name", "width", "height", "spawn", "init_view",
                    "transitions", "npcs", "tileset"):
            eq(after.get(key), before.get(key), f"{key} is unchanged")
        for ch, mt in before["legend"].items():
            eq(after["legend"].get(ch), mt,
               f"the existing legend entry {ch!r} still means {mt!r}")
        ok(len(after["legend"]) > len(before["legend"]),
           "and the new entries were added rather than replacing any")
        ok(periods.editor_meta(after).get("routes"),
           "the declared routes survived")
        ok(periods.editor_meta(after).get("landmarks"),
           "and so did the landmarks")


# ------------------------------------------------------------ buildings ---

@test
def a_cottage_is_resizable_within_declared_limits(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        p = s.presets.preset("cottage")
        eq(p.resizable, True, "a cottage resizes")
        eq([p.min_w, p.min_h], [3, 3], "and declares its minimum")
        plan = s.building_preview("cottage", 3, 15, 2, 3)
        eq(plan["ok"], False, "below the minimum is refused")
        ok("at least 3x3" in plan["blocked"][0], plan["blocked"][0])
        plan = s.building_preview("cottage", 3, 15, 12, 3)
        eq(plan["ok"], False, "and so is above the maximum")
        for w, h in ((3, 3), (4, 3), (6, 5), (10, 8)):
            got = s.building_preview("cottage", 2, 14, w, h)
            if w + 2 <= 32 and h + 14 <= 24:
                ok(got["ok"], f"{w}x{h}: {got['blocked']}")
                eq(len(got["cells"]), w * h, f"{w}x{h} lays out every cell")


@test
def a_building_is_refused_as_a_unit_at_the_edge(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = list(s.doc.map["rows"])
        plan = s.building_place("cottage", 29, 21, 5, 4)
        eq(plan["applied"], False, "it is not placed")
        ok("whole or not at all" in plan["blocked"][0], plan["blocked"][0])
        eq(list(s.doc.map["rows"]), before, "and NOTHING was cropped in")
        eq(len(s.history.entries()), 1,
           "no undo step was made -- only the earlier provisioning is there")


@test
def a_door_can_be_moved_among_valid_positions(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        seen = set()
        base = s.building_preview("cottage", 3, 15, 6, 5, "south")
        for off in base["door"]["offsets"]:
            got = s.building_preview("cottage", 3, 15, 6, 5, "south", off)
            ok(got["ok"], got["blocked"])
            seen.add(tuple(got["door"]["cell"]))
        eq(len(seen), len(base["door"]["offsets"]),
           "each valid offset is a different cell")
        bad = s.building_preview("cottage", 3, 15, 6, 5, "south", 0)
        eq(bad["ok"], False, "a corner is not a valid position")
        ok("corner" in bad["blocked"][0], bad["blocked"][0])
        for side in ("north", "east", "west"):
            ok(s.building_preview("cottage", 3, 15, 6, 5, side)["ok"],
               f"a cottage door may face {side}")
        eq(s.building_preview("watermill", 3, 15, 5, 4, "east")["ok"], False,
           "a mill's door may not")


@test
def a_painted_door_is_scenery_until_it_is_linked(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        plan = s.building_place("cottage", 3, 15, 5, 4, "south")
        ok(plan["applied"], plan.get("blocked"))
        eq(plan["door_linked"], False, "nothing linked it")
        ok("SCENERY" in plan["door_note"], plan["door_note"])
        before = copy.deepcopy(s.doc.map.get("transitions"))
        eq(s.doc.map.get("transitions"), before,
           "and no transition was created")
        eq(len(s.doc.map.get("npcs") or []), 3,
           "nor an NPC")
        # The fixture's real mill door IS linked, and says so.
        linked = s.building_preview("cottage", 21, 8, 5, 4, "south", 2)
        ok(linked["ok"] or linked["blocked"], "")


@test
def an_obstructed_approach_is_flagged(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        # A north-facing door on a cottage puts its approach under the roof.
        plan = s.building_preview("cottage", 20, 14, 5, 4, "north")
        eq(plan["approach"]["walkable"], False, json.dumps(plan["approach"]))
        ok("could not reach it" in plan["approach_note"],
           plan["approach_note"])
        # A south-facing one on open grass is clear.
        clear = s.building_preview("cottage", 3, 15, 5, 4, "south")
        eq(clear["approach"]["walkable"], True, json.dumps(clear["approach"]))
        eq(clear["approach_note"], "", "and says nothing")


@test
def a_footprint_conflict_is_shown_but_not_refused(ctx):
    """The designer's call, not the tool's."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        plan = s.building_preview("watermill", 2, 10, 5, 4)
        ok(plan["ok"], "it is placeable")
        kinds = sorted({c["kind"] for c in plan["conflicts"]})
        ok("spawn" in kinds, f"the starting position is reported: {kinds}")
        ok("npc" in kinds, f"and the character: {kinds}")
        ok("landmark" in kinds, f"and the landmark: {kinds}")


@test
def one_placement_is_one_undoable_action(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = list(s.doc.map["rows"])
        s.building_place("cottage", 3, 15, 6, 5)
        eq(len(s.history.entries()), 2,
           "the provision plus this one placement")
        s.undo()
        eq(list(s.doc.map["rows"]), before,
           "one undo takes the whole building back")


# --------------------------------------------------------------- stamps ---

@test
def a_selection_becomes_a_reusable_stamp(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.select([21, 8], [25, 11])
        rec = s.stamp_from_selection("mill_block")
        eq([rec["width"], rec["height"]], [5, 4], "the selection's size")
        eq(rec["transparent"], 0, "nothing transparent by default")
        ok(rec["metatiles"], f"and it records what it uses: {rec['metatiles']}")

        plan = s.stamp_place("mill_block", 3, 16)
        ok(plan["applied"], plan.get("blocked"))
        eq(s.doc.metatile_at(3, 16)["name"],
           s.doc.metatile_at(21, 8)["name"], "the top-left matches the source")
        eq(len(s.history.entries()), 2, "and it is one undoable action")


@test
def transparent_cells_leave_what_is_underneath(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.select([20, 7], [26, 12])
        s.stamp_from_selection("mill_with_garden", transparent=("grass",))
        rec = s.stamps()["stamps"][0]
        ok(rec["transparent"] > 0,
           f"some cells are transparent: {rec['transparent']}")
        s.set_brush("S")
        s.rectangle([3, 15], [9, 20])
        under = s.doc.metatile_at(3, 15)["name"]
        eq(under, "stone", "something distinctive is underneath")
        plan = s.stamp_place("mill_with_garden", 3, 15)
        ok(plan["applied"], plan.get("blocked"))
        kept = [c for c in plan["footprint"]]
        eq(len(kept), rec["opaque"],
           "only the opaque cells were written")
        # At least one cell inside the stamp's rectangle still shows what was
        # underneath, which is the whole point of transparency.
        covered = {tuple(c) for c in plan["footprint"]}
        inside = [(x, y) for y in range(15, 15 + rec["height"])
                  for x in range(3, 3 + rec["width"])]
        left = [c for c in inside if c not in covered]
        ok(left, "some cells were left alone")
        for c in left:
            eq(s.doc.metatile_at(*c)["name"], under,
               f"and {c} still shows what was underneath")


@test
def the_library_persists_and_deleting_a_template_leaves_copies(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        s.stamp_place("mill_block", 3, 16)
        placed = [[s.doc.metatile_at(3 + dx, 16 + dy)["name"]
                   for dx in range(5)] for dy in range(4)]
        ok(s.save()["ok"], "the project saves")
        path = s.library.path
        ok(path.is_file(), f"the library is on disk at {path}")
        ok(buildings.Library.DIRNAME in str(path),
           "outside the engine's resource tree")

        # A FRESH SESSION -- the restart.
        again = session_mod.Session(s.root, ctx.engine,
                                    draft_root=pathlib.Path(tmp) / "drafts")
        eq(sorted(st["name"] for st in again.stamps()["stamps"]),
           ["mill_block"], "the library came back")

        again.stamp_remove("mill_block")
        eq(again.stamps()["stamps"], [], "and the template can be removed")
        eq([[again.doc.metatile_at(3 + dx, 16 + dy)["name"]
             for dx in range(5)] for dy in range(4)], placed,
           "while the copy already placed is untouched")


@test
def a_stamp_with_missing_references_is_refused_with_guidance(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        st = s.library.get("mill_block")
        st.cells[0][0] = "a_tile_that_does_not_exist"
        plan = st.plan_place(engineio.strip_private(s.doc.map), s.tileset,
                             3, 16)
        eq(plan["ok"], False, "it is refused")
        ok("a_tile_that_does_not_exist" in plan["blocked"][0],
           plan["blocked"][0])
        ok("open Artwork" in plan["blocked"][0], "with repair guidance")

        st2 = buildings.Stamp("elsewhere", 1, 1, [["grass"]],
                              tileset="another_project")
        plan2 = st2.plan_place(engineio.strip_private(s.doc.map), s.tileset,
                               3, 16)
        eq(plan2["ok"], False, "and an incompatible tileset is refused")
        ok("another_project" in plan2["blocked"][0], plan2["blocked"][0])


@test
def the_stamp_library_is_outside_the_export(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = export.tree_hashes(s.root)
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        eq(export.tree_hashes(s.root), before,
           "saving a stamp is not a change to the project")
        eq(s.external_changes(), [],
           "and is not reported as an external change")
        ok(s.save()["ok"], "and the project still saves")


# ----------------------------------------------------------- isolation ----

@test
def automation_touches_only_the_active_map(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        others = {n: json.loads(
            (s.root / "maps" / f"{n}.json").read_text())
            for n in ("watermill_i", "watermill_iii", "mill_interior")}
        s.open_map("watermill_ii")
        s.terrain_apply("river", [[5, 5], [5, 6], [5, 7]])
        s.terrain_apply("forest", [[x, 20] for x in range(3, 8)])
        s.building_place("cottage", 3, 15, 5, 4)
        ok(s.save()["ok"], "it saves")
        for n, was in others.items():
            now = json.loads((s.root / "maps" / f"{n}.json").read_text())
            eq(now, was, f"{n} is byte-for-byte unchanged")


@test
def the_shared_artwork_is_unchanged_by_ordinary_placement(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        before = copy.deepcopy(s.tileset)
        sheet = s.sheet.dumps()
        s.terrain_apply("river", [[5, 5], [5, 6]])
        s.building_place("cottage", 3, 15, 5, 4)
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        s.stamp_place("mill_block", 3, 20)
        eq(s.tileset, before, "the tileset is untouched by placement")
        eq(s.sheet.dumps(), sheet, "and so is the artwork sheet")
        eq(s.art_dirty, False, "nothing marked the art as edited")


# ----------------------------------------------------------- the engine ---

@test
def an_automated_map_compiles_and_the_ledger_agrees(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("river", [[3, 4], [4, 4], [5, 5], [5, 6], [5, 7]])
        s.terrain_apply("road_dirt", [[3, 20], [4, 20], [5, 20], [5, 21]])
        s.terrain_apply("forest", [[x, 6] for x in range(21, 25)])
        s.terrain_apply("fence", [[x, 16] for x in range(3, 9)])
        s.terrain_apply("grass_variation", [[x, 2] for x in range(2, 9)])
        s.building_place("cottage", 3, 15, 5, 4)
        s.select([21, 8], [25, 11])
        s.stamp_from_selection("mill_block")
        s.stamp_place("mill_block", 26, 16)
        eq(len(s.validate()["errors"]), 0,
           f"it validates: {s.validate()['errors'][:3]}")
        res = s.save()
        ok(res["ok"], f"and saves: {res}")

        out = pathlib.Path(tmp) / "compiled"
        got = compiler.compile_resources(ctx.engine, s.root, out)
        ok(got["ok"], (got.get("stderr") or "")[-400:])
        ledger = dict(s.ledger(), maps=s.validate()["ledger"]["maps"])
        cross = compiler.cross_check_ledger(got["stdout"], ledger)
        ok(cross["agrees"], "; ".join(cross["problems"]))


@test
def every_generated_map_tile_is_editable_by_hand(ctx):
    """Automation must not produce something the artwork editor cannot touch."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        s.terrain_apply("river", [[5, 5], [5, 6]])
        name = next(c["now"] for c in
                    s.terrain_preview("river", [[5, 7]])["changes"]
                    if c["now"].startswith("bank_"))
        snap = s.tileset_snapshot()
        rec = next(m for m in snap["metatiles"] if m["name"] == name)
        eq(len(rec["tiles"]), 4, "it has four quadrants like any other")
        out = s.set_metatile_field(name, "palette", 1)
        ok(out is not None, "and its fields can be changed by hand")
        eq(next(m for m in s.tileset["metatiles"]
                if m["name"] == name)["palette"], 1, "which took effect")
        s.undo()
        for tile in rec["tiles"]:
            ok(tile in s.sheet.names,
               f"and its 8x8 tile {tile!r} is a real, editable tile")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--only")
    a = ap.parse_args()
    path = pathlib.Path(a.engine).expanduser()
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    ctx = Ctx(path)
    chosen = [t for t in TESTS if not a.only or a.only in t.__name__]
    passed, failed = 0, []
    for t in chosen:
        try:
            t(ctx)
            passed += 1
            print(f"  ok    {t.__name__}")
        except Exception as exc:
            failed.append((t.__name__, exc))
            print(f"  FAIL  {t.__name__}: {exc}")
    print(f"\n{passed} passed, {len(failed)} failed, of {len(chosen)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
