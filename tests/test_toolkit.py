#!/usr/bin/env python3
"""Headless tests for every part of the toolkit that is not a widget.

Run:  python3 tests/test_toolkit.py --engine ~/workplace/jrpg-engine

NO TEST FRAMEWORK, DELIBERATELY. The Executive's machine must be able to run
these with a bare python.org install, and `pytest` is one more thing to
install on the day a map is due. The runner is forty lines at the bottom.

What is NOT tested here: the Tk widget layer. Everything it decides is decided
in the modules these tests exercise, so a display-less machine still proves the
editing workflow -- but the GUI's own launch is a separate, explicitly reported
test. See docs/MAP0_DECISION_PACKAGE.md section 7.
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

from nesmap import (art, capacity, compiler, document, engineio, periods,
                    proposal, render, tiled, validate)

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    """Shared fixtures: the engine, the fixture tree and the game tree."""

    def __init__(self, engine_path, toolkit):
        self.toolkit = pathlib.Path(toolkit)
        self.engine = compiler.EngineRef.discover(engine_path)
        self.limits = self.engine.limits()
        self.bank = self.engine.bank_bytes()
        self.fixture = self.toolkit / "fixtures" / "watermill"
        self.game = self.engine.root / "assets" / "world"
        self.ts = engineio.load_tileset(
            engineio.resource_root_tileset(self.fixture))
        self.tiles = art.parse_tile_sheet(
            self.fixture / self.ts["tile_sheet"])

    def maps(self, root=None):
        return engineio.resource_root_maps(root or self.fixture)

    def doc(self, name, root=None):
        by = {m["name"]: m for m in self.maps(root)}
        return document.MapDocument(by[name], self.ts)


def eq(got, want, what=""):
    if got != want:
        raise AssertionError(f"{what}: got {got!r}, wanted {want!r}")


def ok(cond, what=""):
    if not cond:
        raise AssertionError(what or "expected a true value")


def raises(exc_type, fn, contains=None):
    try:
        fn()
    except exc_type as exc:
        if contains and contains not in str(exc):
            raise AssertionError(
                f"raised {exc_type.__name__} but the message does not mention "
                f"{contains!r}: {exc}")
        return exc
    raise AssertionError(f"expected {exc_type.__name__}, nothing was raised")


# ------------------------------------------------------------ engineio --

@test
def authored_maps_round_trip_textually(ctx):
    """Five of six authored game maps re-emit byte-identically; the sixth is
    hand-formatted and must be reported as whitespace drift, never silently."""
    results = {}
    for m in ctx.maps(ctx.game):
        text = engineio.dump_json(engineio.strip_private(m))
        engineio.check_semantic(engineio.strip_private(m), text)
        results[m["name"]] = engineio.format_fidelity(m["_source_text"], text)
    ok("content" not in results.values(),
       f"a map lost content on re-emit: {results}")
    eq(results["palette_demo"], "whitespace",
       "palette_demo is hand-formatted and must report whitespace drift")
    eq(sorted(k for k, v in results.items() if v == "identical"),
       ["expanse", "interior", "overworld", "storeroom", "village"],
       "the byte-identical set")


@test
def unknown_fields_survive(ctx):
    """An unknown authored key must come back, not be dropped."""
    m = dict(ctx.maps(ctx.game)[0])
    m["$a_field_no_tool_knows"] = {"nested": [1, 2, {"deep": True}]}
    text = engineio.dump_json(engineio.strip_private(m))
    engineio.check_semantic(engineio.strip_private(m), text)
    back = json.loads(text)
    eq(back["$a_field_no_tool_knows"], m["$a_field_no_tool_knows"],
       "unknown field")
    eq(list(back), [k for k in m if not k.startswith("_")], "key order")


@test
def a_dropped_field_is_detected(ctx):
    """check_semantic must FAIL VISIBLY rather than accept a loss."""
    m = engineio.strip_private(ctx.maps(ctx.game)[0])
    lossy = {k: v for k, v in m.items() if k != "$comment"}
    exc = raises(engineio.LossError,
                 lambda: engineio.check_semantic(m, engineio.dump_json(lossy)),
                 contains="DROPPED")
    ok("$comment" in str(exc), "the message must name the dropped key")


@test
def legend_aliases_survive_a_round_trip(ctx):
    """Two characters mapping to one metatile must both come back."""
    m = engineio.strip_private(ctx.doc("mill_interior").map)
    eq(m["legend"]["r"], "rug", "the fixture's unused alias")
    back = json.loads(engineio.dump_json(m))
    eq(back["legend"], m["legend"], "the whole legend, unused entries included")


@test
def exactly_one_tileset_is_enforced(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "tree"
        (root / "tilesets").mkdir(parents=True)
        raises(engineio.LossError,
               lambda: engineio.resource_root_tileset(root),
               contains="exactly one")


# ------------------------------------------------------------ capacity --

@test
def the_size_formula_matches_the_engine(ctx):
    """23 + 2h + wh + 6t + 7n, checked against a hand-computed case."""
    parts = capacity.hypothetical(32, 24, transitions=4, npcs=6)
    eq(parts["header"], 23)
    eq(parts["row_table"], 48)
    eq(parts["tile_data"], 768)
    eq(parts["transitions"], 24)
    eq(parts["npcs"], 42)
    eq(parts["total"], 905, "32x24 with 4 transitions and 6 NPCs")


@test
def the_briefed_synthetic_cases_reproduce(ctx):
    """The MAP-0 brief's capacity table, recomputed from the engine's formula.

    Each case is three maps with six NPCs and four transitions. The table is
    reproduced exactly, which is what makes the brief's figures citable.
    """
    cases = {(32, 24): 2721, (48, 40): 6273, (56, 48): 8625}
    for (w, h), want in cases.items():
        fit = capacity.fit_in(0, w, h, transitions=4, npcs=6)
        eq(3 * fit["bytes_each"], want, f"three {w}x{h} maps")
    one = capacity.hypothetical(96, 64, transitions=4, npcs=6)
    eq(one["total"] + capacity.MAP_TABLE_ENTRY_BYTES, 6363, "one 96x64 map")


@test
def the_bank_ledger_counts_the_map_table(ctx):
    led = capacity.bank_ledger(ctx.maps(), ctx.bank,
                               ctx.limits["max_map_encoded_bytes"])
    eq(led["map_table_bytes"], 8, "four maps x two bytes")
    eq(led["used"], sum(r["bytes"] for r in led["maps"]) + 8)
    eq(led["used"] + led["free"], ctx.bank)


# ------------------------------------------------------------ validate --

def _break(ctx, name, mutate, root=None):
    """A deliberately broken copy of one map, validated against the real set."""
    maps = [copy.deepcopy(engineio.strip_private(m))
            for m in ctx.maps(root or ctx.fixture)]
    target = next(m for m in maps if m["name"] == name)
    mutate(target)
    return validate.validate_set(maps, ctx.ts, ctx.limits, ctx.bank)


def _codes(result):
    return {f.code for f in result["findings"]}


@test
def the_fixture_is_valid(ctx):
    result = validate.validate_set(ctx.maps(), ctx.ts, ctx.limits, ctx.bank)
    ok(result["ok"], validate.format_report(result))


@test
def the_game_tree_is_valid(ctx):
    result = validate.validate_set(ctx.maps(ctx.game), ctx.ts, ctx.limits,
                                   ctx.bank)
    ok(result["ok"], validate.format_report(result))


@test
def blocked_spawn_is_caught_with_its_cell(ctx):
    def mutate(m):
        m["spawn"] = [15, 5]                 # mid-river: collision `water`
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"] if f.code == "BLOCKED_SPAWN")
    eq(f.cell, (15, 5), "the reported cell")
    eq(f.detail["metatile"], "water")
    ok("unable to move" in f.message)


@test
def an_unreachable_required_exit_is_caught(ctx):
    """Remove the bridge and the mill door becomes unreachable on foot."""
    def mutate(m):
        rows = list(m["rows"])
        rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
        m["rows"] = rows
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"] if f.code == "ROUTE_UNREACHABLE")
    eq(f.cell, (23, 11), "the destination that can no longer be reached")
    eq(f.detail["requirement"], "required")
    eq(f.detail["start"], [3, 12], "the start must be named, not just the goal")
    ok("cannot be walked" in f.message)
    ok(f.detail["reachable_cells"] > 0)


@test
def a_missing_destination_is_caught(ctx):
    def mutate(m):
        m["transitions"][0]["to"] = "a_map_that_does_not_exist"
    result = _break(ctx, "watermill_ii", mutate)
    f = next(f for f in result["findings"] if f.code == "MISSING_DESTINATION")
    eq(f.cell, (23, 11))
    eq(f.detail["destination"], "a_map_that_does_not_exist")
    ok("mill_interior" in f.message, "the known maps must be listed")


@test
def an_invalid_metatile_is_caught_with_its_cell(ctx):
    def mutate(m):
        rows = list(m["rows"])
        rows[3] = rows[3][:7] + "Q" + rows[3][8:]
        m["rows"] = rows
    result = _break(ctx, "watermill_iii", mutate)
    f = next(f for f in result["findings"] if f.code == "INVALID_METATILE")
    eq(f.cell, (7, 3))
    eq(f.detail["char"], "Q")


@test
def a_legend_naming_an_unknown_metatile_is_caught(ctx):
    def mutate(m):
        m["legend"]["Q"] = "watermill_wheel"
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"] if f.code == "INVALID_METATILE")
    eq(f.detail["metatile"], "watermill_wheel")
    ok("village" in f.message, "the tileset must be named")


@test
def an_oversized_individual_map_is_caught_with_the_excess(ctx):
    def mutate(m):
        m["width"], m["height"] = 120, 80
        m["rows"] = ["." * 120] * 80
        m["spawn"] = [1, 1]
        m["init_view"] = [0, 0]
        m["transitions"] = []
        m["npcs"] = []
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"] if f.code == "OVERSIZED_MAP")
    eq(f.detail["bytes"], 23 + 160 + 9600, "120x80 encoded size")
    eq(f.detail["excess"], f.detail["bytes"] - 8000)
    ok("per-map budget" in f.message)


@test
def aggregate_overflow_is_caught_with_the_exact_excess(ctx):
    """Every map inside the per-map budget, the SET over the bank.

    Three 56x48 maps with the brief's six NPCs and four transitions: 8,625
    bytes against 8,192, which is the brief's own 433-over case.
    """
    maps = []
    for i, name in enumerate(("a", "b", "c")):
        maps.append({
            "name": name, "id": i, "tileset": ctx.ts["name"], "palette": 0,
            "width": 56, "height": 48, "init_view": [0, 0], "spawn": [1, 1],
            "legend": {".": "grass", "#": "path"},
            "rows": ["." * 56] * 48,
            "transitions": [], "npcs": [],
        })
    # Give each the brief's four transitions and six NPCs, placed legally.
    for i, m in enumerate(maps):
        m["transitions"] = [
            {"at": [2 + k, 2], "to": maps[(i + 1) % 3]["name"],
             "enter": [1, 1], "facing": "down"} for k in range(4)]
        # Spread vertically: six NPCs on one row exceeds the engine's
        # three-per-scanline sprite budget, which is a different refusal.
        m["npcs"] = [{"name": f"n{k}", "at": [10, 2 + k * 6],
                      "facing": "down", "behaviour": "still",
                      "flags": ["solid"], "interact": k + 1}
                     for k in range(6)]
    result = validate.validate_set(maps, ctx.ts, ctx.limits, ctx.bank)
    ok(not any(f.code == "OVERSIZED_MAP" for f in result["findings"]),
       "every individual map must be inside the per-map budget")
    f = next(f for f in result["findings"] if f.code == "BANK_OVERFLOW")
    eq(f.detail["used"], 8625, "the brief's three 56x48 figure")
    eq(f.detail["excess"], 433, "the brief's 433-over figure")
    eq(f.cell, None, "an aggregate overflow has no cell and must not claim one")


@test
def a_transition_arriving_in_terrain_is_caught(ctx):
    def mutate(m):
        m["transitions"][0]["enter"] = [0, 0]      # the interior's wall
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"]
             if f.code == "TRANSITION_ENTER_BLOCKED")
    eq(f.detail["metatile"], "wall_brick")


@test
def sparse_map_ids_are_caught(ctx):
    def mutate(m):
        m["id"] = 9
    result = _break(ctx, "mill_interior", mutate)
    ok("MAP_ID_SPARSE" in _codes(result))


@test
def a_map_below_the_viewport_is_caught(ctx):
    def mutate(m):
        m["width"], m["height"] = 8, 8
        m["rows"] = ["." * 8] * 8
    result = _break(ctx, "watermill_i", mutate)
    codes = _codes(result)
    ok("BELOW_VIEWPORT" in codes, codes)


@test
def a_map_above_the_row_limit_is_caught(ctx):
    def mutate(m):
        m["height"] = 200
        m["rows"] = [m["rows"][0]] * 200
    result = _break(ctx, "watermill_i", mutate)
    f = next(f for f in result["findings"] if f.code == "ABOVE_ENGINE_LIMIT")
    ok("alias" in f.message, "the message must explain the row aliasing")


# ------------------------------------------------------------ document --

@test
def paint_undo_redo(ctx):
    doc = ctx.doc("watermill_i")
    start = doc.revision
    eq(doc.char_at(5, 5), ".")
    ok(doc.paint(5, 5, "T"))
    eq(doc.char_at(5, 5), "T")
    ok(doc.revision != start, "the revision must move with the content")
    ok(doc.dirty)
    doc.undo()
    eq(doc.char_at(5, 5), ".")
    eq(doc.revision, start, "an undone document is back at its old revision")
    ok(not doc.dirty, "a document undone to where it started is NOT dirty")
    doc.redo()
    eq(doc.char_at(5, 5), "T")
    ok(doc.dirty)


@test
def a_stroke_is_one_undo_step(ctx):
    doc = ctx.doc("watermill_i")
    n = doc.paint_many([(x, 5, "T") for x in range(1, 11)])
    eq(n, 10)
    doc.undo()
    eq(doc.map["rows"][5][1:11], "." * 10, "one undo takes back the stroke")


@test
def painting_off_the_legend_is_refused(ctx):
    doc = ctx.doc("watermill_i")
    raises(document.EditError, lambda: doc.paint(1, 1, "Q"),
           contains="not in this map's legend")
    eq(doc.revision, document.revision(engineio.strip_private(doc.map)),
       "a refused paint must not have changed anything")


@test
def painting_outside_the_map_is_refused(ctx):
    doc = ctx.doc("watermill_i")
    raises(document.EditError, lambda: doc.paint(99, 1, "T"),
           contains="outside")


@test
def a_field_edit_is_reversible(ctx):
    doc = ctx.doc("watermill_i")
    before = copy.deepcopy(doc.map["transitions"])
    doc.set_field("transitions", [])
    eq(doc.map["transitions"], [])
    doc.undo()
    eq(doc.map["transitions"], before)


@test
def the_revision_ignores_private_keys(ctx):
    doc = ctx.doc("watermill_i")
    r1 = doc.revision
    doc.map["_scratch"] = "anything"
    eq(doc.revision, r1, "a toolkit-private key is not part of the file")


# ------------------------------------------------------------- periods --

@test
def the_three_periods_share_every_landmark(ctx):
    group = periods.period_sets(ctx.maps())["watermill_village"]
    eq([m["name"] for m in group],
       ["watermill_i", "watermill_ii", "watermill_iii"], "period order")
    cmp = periods.compare_landmarks(group)
    eq(sorted(cmp["shared"]),
       ["bridge_east", "bridge_west", "mill_door", "river_head",
        "west_approach"], "the five landmarks every period carries")
    eq(cmp["moved"], [], "the authored fixture starts with them agreeing")
    # Period III alone carries the ford and the sealed loft, which exist only
    # in that period. Reported as incomplete -- correctly -- and a warning
    # rather than an error, because a period-local landmark is legitimate.
    eq(sorted(cmp["incomplete"]), ["ford_south", "loft_door"],
       "the two period-local landmarks")


@test
def a_moved_landmark_is_reported_not_synchronised(ctx):
    maps = [copy.deepcopy(engineio.strip_private(m)) for m in ctx.maps()]
    two = next(m for m in maps if m["name"] == "watermill_ii")
    two["$editor"]["landmarks"]["bridge_west"] = [14, 7]
    group = periods.period_sets(maps)["watermill_village"]
    cmp = periods.compare_landmarks(group)
    eq(cmp["moved"], ["bridge_west"])
    ok("bridge_west" not in cmp["incomplete"],
       "a moved landmark is still PRESENT, so it is not incomplete")
    one = next(m for m in maps if m["name"] == "watermill_i")
    eq(periods.landmarks(one)["bridge_west"], (14, 12),
       "nothing may be synchronised automatically")


@test
def an_incomplete_landmark_warns(ctx):
    maps = [copy.deepcopy(engineio.strip_private(m)) for m in ctx.maps()]
    two = next(m for m in maps if m["name"] == "watermill_ii")
    del two["$editor"]["landmarks"]["mill_door"]
    group = periods.period_sets(maps)["watermill_village"]
    findings = periods.check_landmarks(group, {})
    f = next(f for f in findings if f.code == "LANDMARK_INCOMPLETE"
             and f.detail["landmark"] == "mill_door")
    eq(f.severity, "warning")
    eq(f.detail["missing_in"], ["watermill_ii"])


@test
def editor_metadata_does_not_reach_the_engine(ctx):
    """`$editor` must be accepted and ignored by the compiler.

    Proved by compiling a tree with the block and a tree without it and
    comparing the generated map bytes.
    """
    with tempfile.TemporaryDirectory() as tmp:
        stripped = pathlib.Path(tmp) / "stripped"
        shutil.copytree(ctx.fixture, stripped, symlinks=True)
        for p in (stripped / "maps").glob("*.json"):
            m = json.loads(p.read_text())
            m.pop("$editor", None)
            p.write_text(engineio.dump_json(m))
        with_meta = compiler.compile_resources(ctx.engine, ctx.fixture,
                                               pathlib.Path(tmp) / "a")
        without = compiler.compile_resources(ctx.engine, stripped,
                                             pathlib.Path(tmp) / "b")
        ok(with_meta["ok"], with_meta["stderr"])
        ok(without["ok"], without["stderr"])
        a = compiler.hash_generated(pathlib.Path(tmp) / "a")
        b = compiler.hash_generated(pathlib.Path(tmp) / "b")
        eq(a["world_maps.inc"], b["world_maps.inc"],
           "the $editor block must not change one compiled byte")


# ------------------------------------------------------------ proposal --

@test
def a_current_proposal_previews_and_applies(ctx):
    doc = ctx.doc("watermill_ii")
    cells = [(14, 7, "#"), (15, 7, "#"), (16, 7, "#"), (17, 7, "#")]
    prop = proposal.make(doc, cells, "move the bridge north")
    pv = proposal.preview(prop, doc)
    eq(pv["changed"], 4)
    eq(pv["staleness"]["state"], "current")
    eq(pv["ledger_delta"], 0, "a repaint cannot change the encoded size")
    report = proposal.apply(prop, doc)
    eq(report["cells_changed"], 4)
    ok(not report["forced"])
    eq(doc.map["rows"][7][14:18], "####")
    doc.undo()
    eq(doc.map["rows"][7][14:18], "W~~W", "one undo takes back the proposal")


@test
def a_stale_proposal_is_refused(ctx):
    """THE STEP-5 CHECK. A hand edit after the proposal makes it stale."""
    doc = ctx.doc("watermill_ii")
    prop = proposal.make(doc, [(14, 7, "#")], "move the bridge north")
    doc.paint(2, 2, "T")                     # the Executive edits by hand
    st = proposal.staleness(prop, doc)
    eq(st["state"], "stale")
    ok("overwrite the newer revision" in st["message"])
    eq(st["base_revision"], prop["base_revision"])
    raises(proposal.ProposalError, lambda: proposal.apply(prop, doc),
           contains="STALE PROPOSAL")
    eq(doc.map["rows"][7][14], "W", "the refused proposal changed nothing")


@test
def a_stale_proposal_can_be_forced_and_says_so(ctx):
    doc = ctx.doc("watermill_ii")
    prop = proposal.make(doc, [(14, 7, "#")], "move the bridge north")
    doc.paint(2, 2, "T")
    report = proposal.apply(prop, doc, force=True)
    ok(report["forced"], "a forced application must record that it was forced")
    ok("forced" in doc.history_entries()[-1], doc.history_entries())


@test
def a_proposal_for_another_map_is_refused(ctx):
    doc_a = ctx.doc("watermill_i")
    doc_b = ctx.doc("watermill_ii")
    prop = proposal.make(doc_a, [(5, 5, "T")], "a tree")
    eq(proposal.staleness(prop, doc_b)["state"], "wrong_map")
    raises(proposal.ProposalError, lambda: proposal.apply(prop, doc_b),
           contains="is for map")


@test
def a_proposal_painting_off_the_legend_is_refused(ctx):
    doc = ctx.doc("watermill_i")
    prop = proposal.make(doc, [(5, 5, "Q")], "an unknown metatile")
    pv = proposal.preview(prop, doc)
    ok(not pv["applicable"])
    raises(proposal.ProposalError, lambda: proposal.apply(prop, doc),
           contains="not in the legend")


@test
def a_proposal_survives_a_file_round_trip(ctx):
    doc = ctx.doc("watermill_ii")
    prop = proposal.make(doc, [(14, 7, "#")], "move the bridge")
    with tempfile.TemporaryDirectory() as tmp:
        path = proposal.save(prop, pathlib.Path(tmp) / "p.json")
        back = proposal.load(path)
        eq(back["base_revision"], prop["base_revision"])
        eq(back["cells"], prop["cells"])


# --------------------------------------------------------------- tiled --

@test
def tiled_export_import_is_lossless_through_the_adapter(ctx):
    for m in ctx.maps():
        rt = tiled.round_trip_report(engineio.strip_private(m), ctx.ts)
        ok(rt["identical"],
           f"{m['name']} differs in {rt['differing_keys']}")


@test
def the_game_maps_also_round_trip_through_tiled(ctx):
    for m in ctx.maps(ctx.game):
        rt = tiled.round_trip_report(engineio.strip_private(m), ctx.ts)
        ok(rt["identical"],
           f"{m['name']} differs in {rt['differing_keys']}")


@test
def tiled_export_names_every_field_it_cannot_carry(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    _doc, losses = tiled.to_tiled(m, ctx.ts)
    named = {l.field for l in losses}
    ok("$period_comment" in named,
       f"an authored annotation must be NAMED as uncarried: {named}")
    ok(all("restores it from the base map" in l.message or "property" in
           l.message for l in losses))


@test
def an_infinite_tiled_map_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["infinite"] = True
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="INFINITE")


@test
def a_non_orthogonal_tiled_map_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["orientation"] = "isometric"
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="ORTHOGONAL")


@test
def a_flipped_tile_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    layer = doc["layers"][0]
    layer["data"][100] |= tiled.FLIP_H
    exc = raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
                 contains="flip")
    ok("(4,3)" in str(exc), f"the refusal must name the cell: {exc}")


@test
def a_second_tile_layer_is_refused_as_ambiguous(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["layers"].append(dict(doc["layers"][0], id=9, name="decoration"))
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="AMBIGUOUS")


@test
def an_empty_cell_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["layers"][0]["data"][0] = 0
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="EMPTY")


@test
def an_unresolved_gid_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["layers"][0]["data"][5] = 9999
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="UNRESOLVED ID")


@test
def an_unknown_object_type_is_refused_not_skipped(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["layers"][1]["objects"].append(
        {"id": 99, "name": "chest", "type": "treasure", "x": 32, "y": 32,
         "width": 16, "height": 16, "rotation": 0, "visible": True})
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="refused rather than skipped")


@test
def an_off_grid_object_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["layers"][1]["objects"][0]["x"] = 40
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="metatile boundary")


@test
def importing_onto_the_wrong_base_is_refused(ctx):
    a = engineio.strip_private(ctx.doc("watermill_i").map)
    b = engineio.strip_private(ctx.doc("watermill_ii").map)
    doc, _ = tiled.to_tiled(a, ctx.ts)
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, b, ctx.ts),
           contains="exported from map")


@test
def an_external_tileset_reference_is_refused(ctx):
    m = engineio.strip_private(ctx.doc("watermill_i").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    doc["tilesets"] = [{"firstgid": 1, "source": "village.tsx"}]
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="EXTERNAL")


@test
def a_tiled_edit_reaches_the_engine_map(ctx):
    """The useful half: a real change made in Tiled must come back."""
    m = engineio.strip_private(ctx.doc("watermill_ii").map)
    doc, _ = tiled.to_tiled(m, ctx.ts)
    mt_names = [mt["name"] for mt in ctx.ts["metatiles"]]
    gid = mt_names.index("path") + 1
    for x in range(14, 18):
        doc["layers"][0]["data"][7 * 32 + x] = gid
    back, _ = tiled.from_tiled(doc, m, ctx.ts)
    eq(back["rows"][7][14:18], "####", "the moved bridge")
    eq(back["$period_comment"], m["$period_comment"],
       "an annotation Tiled cannot hold must come back from the base map")


# ---------------------------------------------------------------- art ---

@test
def the_tile_sheet_parses_and_reformats(ctx):
    # 39 tiles listed in the tileset plus the six water-animation
    # replacements, which are drawn in the sheet and deliberately NOT listed.
    eq(len(ctx.tiles), 45, "the tile sheet's tile count")
    eq(sorted(n for n in ctx.tiles if n.endswith(("_r1", "_r2"))),
       ["water_a_r1", "water_a_r2", "water_b_r1", "water_b_r2",
        "water_edge_r1", "water_edge_r2"], "the animation replacements")
    for name, rows in ctx.tiles.items():
        eq(len(rows), 8, f"{name} rows")
        ok(all(len(r) == 8 for r in rows), f"{name} row width")
    text = art.format_tile_sheet(ctx.tiles)
    eq(art.parse_tile_sheet_text(text), ctx.tiles,
       "a reformat must round-trip through the parser")


@test
def a_metatile_rasterises_to_sixteen_by_sixteen(ctx):
    mt = next(m for m in ctx.ts["metatiles"] if m["name"] == "water")
    px = art.metatile_pixels(ctx.ts, ctx.tiles, mt)
    eq(len(px), 16)
    ok(all(len(r) == 16 for r in px))
    rgb = art.metatile_rgb_rows(ctx.ts, ctx.tiles, mt)
    pal = art.palette_rgb(ctx.ts, 1)
    ok(all(c in pal for row in rgb for c in row),
       "every pixel must come from the metatile's own palette")


@test
def a_bad_tile_sheet_row_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        p = pathlib.Path(tmp) / "bad.tiles"
        p.write_text("tile x\n1111111\n" + "11111111\n" * 7)
        raises(art.ArtError, lambda: art.parse_tile_sheet(p),
               contains="expected 8")


# -------------------------------------------------------------- render --

@test
def a_map_renders_and_a_diff_marks_the_changed_cells(ctx):
    before = engineio.strip_private(ctx.doc("watermill_ii").map)
    after = copy.deepcopy(before)
    rows = list(after["rows"])
    rows[7] = rows[7][:14] + "####" + rows[7][18:]
    rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
    after["rows"] = rows
    with tempfile.TemporaryDirectory() as tmp:
        rep = render.render_diff(before, after, ctx.ts, ctx.fixture, tmp,
                                 scale=1)
        eq(rep["changed"], 8, "four cells gained, four lost")
        for key, path in rep["paths"].items():
            data = pathlib.Path(path).read_bytes()
            ok(data.startswith(b"P6\n512 384\n255\n"), f"{key} header")


# ------------------------------------------------------------ compiler --

@test
def the_fixture_compiles_and_the_ledger_agrees(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        res = compiler.compile_resources(ctx.engine, ctx.fixture, tmp)
        ok(res["ok"], res["stderr"])
        led = capacity.bank_ledger(ctx.maps(), ctx.bank,
                                   ctx.limits["max_map_encoded_bytes"])
        cc = compiler.cross_check_ledger(res["stdout"], led)
        ok(cc["agrees"], cc["problems"])
        eq(cc["compiler_report"]["bank"]["used"], led["used"])


@test
def a_refused_export_leaves_the_previous_one_intact(ctx):
    """THE STEP-6 GUARANTEE, proved rather than asserted."""
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_i.json"
        before = target.read_bytes()

        def write_broken(tree):
            m = json.loads(target.read_text())
            m["spawn"] = [15, 5]               # mid-river
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_i.json")

        res = compiler.staged_export(write_broken, live, ctx.engine)
        ok(not res["ok"], "the compiler must refuse a spawn in the river")
        ok(not res["promoted"])
        eq(target.read_bytes(), before,
           "THE LIVE FILE MUST BE BYTE-IDENTICAL after a refused export")


@test
def an_accepted_export_is_promoted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_ii.json"

        def write_good(tree):
            m = json.loads(target.read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_ii.json")

        res = compiler.staged_export(write_good, live, ctx.engine)
        ok(res["ok"], res["stderr"])
        ok(res["promoted"])
        eq(json.loads(target.read_text())["rows"][20][5], "T")


@test
def the_validation_gate_catches_what_the_engine_does_not(ctx):
    """An unreachable required exit: the ENGINE ACCEPTS IT, the toolkit does not.

    This is the one case where the toolkit is stricter than the compiler, and
    it is the hazard period editing creates -- remove a bridge in one period
    and a door on the far bank becomes unreachable. The engine compiles it
    happily. So the export gate must refuse it, and the previous valid export
    must survive.

    MAP-2 R1: under MAP-1 the validation gate was an OPTIONAL `precheck=`
    argument and both editor call sites omitted it, so this protection did not
    reach the editor at all. The gates are now built by default and the
    engine-only comparison is made by calling the compiler directly.
    """
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_i.json"
        keep = target.read_bytes()

        def break_bridge(tree):
            m = json.loads(target.read_text())
            rows = list(m["rows"])
            rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]   # no bridge
            m["rows"] = rows
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_i.json")

        # ---- what the ENGINE alone says, with no toolkit gate at all ----
        engine_only = pathlib.Path(tmp) / "engine-only"
        shutil.copytree(ctx.fixture, engine_only, symlinks=True)
        break_bridge(engine_only)
        comp = compiler.compile_resources(ctx.engine, engine_only,
                                         pathlib.Path(tmp) / "gen")
        ok(comp["ok"],
           "the engine is expected to ACCEPT an unreachable exit; if it now "
           "refuses, this finding is stale and the MAP-1 report must be "
           "corrected: " + comp["stderr"][:300])

        # ---- what the export gate says ----------------------------------
        res = compiler.staged_export(break_bridge, live, ctx.engine)
        ok(not res["ok"], "the toolkit gate must refuse it")
        eq(res["stage"], "validation", "refused before the compiler ran")
        ok("ROUTE_UNREACHABLE" in res["stderr"], res["stderr"])
        eq(target.read_bytes(), keep, "the previous valid export must survive")


@test
def the_compiler_error_line_is_found_past_its_notes(ctx):
    """`gen_world_assets.py` prints advisory notes before it refuses."""
    stderr = ("note: 12 one-way transition(s), which is legal\n"
              "  a -> b\n"
              "error: the real refusal\n")
    eq(compiler.first_error_line(stderr), "error: the real refusal")
    eq(compiler.first_error_line(""), "(no message)")


@test
def the_engine_revision_is_recorded(ctx):
    """And it is THIS tree's revision, or none at all.

    `git -C <dir>` walks upwards to find a repository, so an engine tree that
    is not itself a checkout -- an exported tag, a copy under this repository's
    own build/ -- would be recorded with whatever repository encloses it. That
    is worse than an empty field: the whole provenance record would name a
    commit from the wrong project. So the contract is one of two states, and
    never a borrowed revision.
    """
    d = ctx.engine.as_dict()
    ok(d["describe"], "a describe string either way")
    if (ctx.engine.root / ".git").exists():
        eq(len(d["revision"]), 40, "a full git revision for a real checkout")
    else:
        eq(d["revision"], "", "no revision for a tree that is not a checkout")
        eq(d["describe"], "(not a git checkout)", "and it says so plainly")
        eq(d["dirty"], False, "and claims nothing about dirtiness")


# -------------------------------------------------------------- runner --

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--only", help="run only tests whose name contains this")
    a = ap.parse_args()
    ctx = Ctx(pathlib.Path(a.engine).expanduser(),
              pathlib.Path(__file__).resolve().parent.parent)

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
    if failed:
        print("\nfailures:")
        for name, exc in failed:
            print(f"  {name}: {type(exc).__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
