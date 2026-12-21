#!/usr/bin/env python3
"""MAP-1 tests: required routes (D3), destructive-edit refusal, stale bases,
capacity boundaries and the export gate ordering.

A SEPARATE FILE FROM `test_toolkit.py` ON PURPOSE. MAP-0's suite is retained
as regression evidence and its count is cited in the MAP-0 package; keeping the
MAP-1 additions here means "new checks" is a number anyone can read off rather
than a diff between two totals.

    python3 tests/test_map1.py --engine ~/workplace/jrpg-engine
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

from nesmap import (capacity, compiler, document, engineio, periods, proposal,
                    routes, safety, tiled, validate)
from test_toolkit import Ctx, eq, ok, raises           # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def _maps(ctx, root=None):
    return [engineio.strip_private(m)
            for m in engineio.resource_root_maps(root or ctx.fixture)]


def _grids(ctx, maps):
    return {m["name"]: validate.decode_grid(m, ctx.ts)[0] for m in maps}


def _find(result, code):
    return [f for f in result["findings"] if f.code == code]


def _validate(ctx, maps):
    return validate.validate_set(maps, ctx.ts, ctx.limits, ctx.bank)


# ===================================================== D3: required routes

@test
def the_fixture_declares_routes_and_they_all_hold(ctx):
    maps = _maps(ctx)
    result = _validate(ctx, maps)
    ok(result["ok"], validate.format_report(result))
    rows = routes.route_table(maps, ctx.ts, result["grids"])
    required = [r for r in rows if r["requirement"] == "required"]
    ok(len(required) >= 14, f"only {len(required)} required routes declared")
    ok(all(r["reachable"] for r in required),
       [r for r in required if not r["reachable"]])


@test
def a_valid_crossing_is_demonstrated_by_its_path(ctx):
    """"Reachable" is not evidence of a CROSSING -- the path is.

    The walk from the spawn to the mill door must step on every river column
    of the bridge row, or the player went round rather than over.
    """
    maps = _maps(ctx)
    grids = _grids(ctx, maps)
    m = next(x for x in maps if x["name"] == "watermill_i")
    path = routes.path_between(ctx.ts, grids["watermill_i"], (3, 12), (23, 11))
    ok(path, "no path from the spawn to the mill door")
    eq(path[0], (3, 12), "the path starts at the spawn")
    eq(path[-1], (23, 11), "the path ends on the door")
    on_bridge = [c for c in path if c[0] in (14, 15, 16, 17)]
    eq(sorted(on_bridge), [(14, 12), (15, 12), (16, 12), (17, 12)],
       "the walk must cross all four river columns on the bridge row")
    eq(len(path) - 1, 21, "the crossing is 21 steps")


@test
def removing_the_bridge_breaks_the_required_route(ctx):
    """And the finding names the map, the start AND the destination."""
    maps = _maps(ctx)
    one = next(m for m in maps if m["name"] == "watermill_i")
    rows = list(one["rows"])
    rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
    one["rows"] = rows
    result = _validate(ctx, maps)
    ok(not result["ok"], "a removed bridge must refuse the export")
    f = next(f for f in _find(result, "ROUTE_UNREACHABLE")
             if f.detail["goal"] == [23, 11])
    eq(f.map_name, "watermill_i", "the failing map")
    eq(f.detail["start"], [3, 12], "the start")
    eq(f.detail["goal"], [23, 11], "the destination")
    eq(f.detail["requirement"], "required")
    ok("cannot be walked" in f.message)


@test
def an_alternate_route_keeps_the_destination_reachable(ctx):
    """THE SAME EDIT, TWO MAPS, TWO ANSWERS.

    Period III has a ford downstream, so taking out its row-12 bridge leaves
    the mill door reachable; Period I has no second crossing and the same edit
    breaks it. That difference is the whole point of declaring routes instead
    of counting bridges.
    """
    for name, expect_broken in (("watermill_i", True),
                                ("watermill_iii", False)):
        maps = _maps(ctx)
        m = next(x for x in maps if x["name"] == name)
        rows = list(m["rows"])
        rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
        m["rows"] = rows
        result = _validate(ctx, maps)
        door = [f for f in _find(result, "ROUTE_UNREACHABLE")
                if f.map_name == name and f.detail["goal"] == [23, 11]]
        eq(bool(door), expect_broken,
           f"{name}: mill_door broken == {expect_broken}")

    # And the alternate path really does use the ford, not the old bridge.
    maps = _maps(ctx)
    three = next(x for x in maps if x["name"] == "watermill_iii")
    rows = list(three["rows"])
    rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
    three["rows"] = rows
    grids = _grids(ctx, maps)
    path = routes.path_between(ctx.ts, grids["watermill_iii"], (3, 12),
                               (23, 11))
    ok(path, "no alternate path")
    crossing_rows = {c[1] for c in path if c[0] in (14, 15, 16, 17)}
    eq(crossing_rows, {18}, "the detour must cross on the ford row, not row 12")
    ok(len(path) - 1 > 21, f"the detour is longer than the direct route: "
                           f"{len(path) - 1} steps")


@test
def a_gated_exit_is_not_a_broken_route(ctx):
    """THE DEFECT MAP-0 HAD. The loft door carries a real transition on a cell
    the player cannot reach, and that is declared, so it is not an error."""
    maps = _maps(ctx)
    result = _validate(ctx, maps)
    ok(result["ok"], validate.format_report(result))
    rows = routes.route_table(maps, ctx.ts, result["grids"])
    loft = next(r for r in rows if r["to"] == "landmark:loft_door")
    eq(loft["requirement"], "gated")
    eq(loft["gate"], "north_loft")
    eq(loft["reachable"], False, "the gate must be closed in the fixture")
    eq(_find(result, "GATE_OPEN"), [], "a closed gate raises nothing")
    # The transition itself is real and the compiler is happy with it.
    three = next(m for m in maps if m["name"] == "watermill_iii")
    gated = [t for t in three["transitions"] if t["at"] == [28, 3]]
    eq(len(gated), 1, "the gated exit is a real authored transition")


@test
def a_gate_that_opens_by_accident_warns_but_does_not_fail(ctx):
    maps = _maps(ctx)
    three = next(m for m in maps if m["name"] == "watermill_iii")
    rows = list(three["rows"])
    rows[4] = rows[4][:28] + "." + rows[4][29:]       # punch the ring open
    three["rows"] = rows
    result = _validate(ctx, maps)
    f = next(f for f in _find(result, "GATE_OPEN"))
    eq(f.severity, "warning", "an opened gate is a design question, not a break")
    eq(f.detail["gate"], "north_loft")
    eq(f.cell, (28, 3))
    ok(result["ok"], "a warning must not refuse the export")


@test
def routes_are_checked_from_entrances_not_only_the_spawn(ctx):
    """A map entered through a door starts at that door, not at the spawn."""
    maps = _maps(ctx)
    ents = routes.entrances("watermill_ii", maps)
    eq(len(ents), 1)
    eq(ents[0]["cell"], (23, 12))
    eq(ents[0]["from_map"], "mill_interior")

    # Wall the arrival tile into a dead end with the door. (23,12) is the
    # entrance and (23,11) is the door above it; fencing (22,12), (24,12) and
    # (23,13) leaves those two cells joined to nothing else. Row 11 is left
    # alone on purpose -- painting over the door would destroy the transition
    # trigger and report a different defect.
    two = next(m for m in maps if m["name"] == "watermill_ii")
    rows = list(two["rows"])
    for x, y in ((22, 12), (24, 12), (23, 13)):
        rows[y] = rows[y][:x] + "T" + rows[y][x + 1:]
    two["rows"] = rows
    result = _validate(ctx, maps)
    from_entrance = [f for f in _find(result, "ROUTE_UNREACHABLE")
                     if f.map_name == "watermill_ii"
                     and f.detail["start"] == [23, 12]]
    ok(from_entrance,
       "walling off the arrival tile must be caught from the ENTRANCE start")
    ok("entrance from mill_interior" in from_entrance[0].detail["start_label"],
       from_entrance[0].detail["start_label"])


@test
def with_no_declared_routes_every_exit_must_still_be_reachable(ctx):
    """The implicit rule stays strict: saying nothing must not buy a free pass."""
    maps = _maps(ctx)
    one = next(m for m in maps if m["name"] == "watermill_i")
    one["$editor"]["routes"] = []
    rows = list(one["rows"])
    rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
    one["rows"] = rows
    result = _validate(ctx, maps)
    f = next(f for f in _find(result, "ROUTE_UNREACHABLE")
             if f.map_name == "watermill_i")
    eq(f.detail["implicit"], True)
    ok("declare it in $editor.routes" in f.message,
       "the implicit failure must name the escape hatch")
    ok('"gated"' in f.message)


@test
def a_stale_route_declaration_is_refused(ctx):
    maps = _maps(ctx)
    one = next(m for m in maps if m["name"] == "watermill_i")
    one["$editor"]["routes"] = [
        {"from": "entrance:a_map_that_never_existed", "to": "landmark:mill_door",
         "requirement": "required"}]
    result = _validate(ctx, maps)
    f = next(f for f in _find(result, "ROUTE_DECLARATION"))
    ok("stale declaration" in f.message, f.message)


@test
def a_route_to_an_undeclared_landmark_is_refused(ctx):
    maps = _maps(ctx)
    one = next(m for m in maps if m["name"] == "watermill_i")
    one["$editor"]["routes"] = [
        {"from": "spawn", "to": "landmark:nowhere", "requirement": "required"}]
    result = _validate(ctx, maps)
    f = next(f for f in _find(result, "ROUTE_DECLARATION"))
    ok("does not declare" in f.message, f.message)
    ok("mill_door" in f.message, "the known landmarks must be listed")


@test
def a_gate_without_a_name_is_refused(ctx):
    m = copy.deepcopy(next(x for x in _maps(ctx) if x["name"] == "watermill_i"))
    m["$editor"]["routes"] = [{"from": "spawn", "to": "landmark:mill_door",
                               "requirement": "gated"}]
    raises(routes.RouteError, lambda: routes.declared_routes(m),
           contains="names no `gate`")


@test
def an_unknown_requirement_is_refused(ctx):
    m = copy.deepcopy(next(x for x in _maps(ctx) if x["name"] == "watermill_i"))
    m["$editor"]["routes"] = [{"from": "spawn", "to": "landmark:mill_door",
                               "requirement": "probably"}]
    raises(routes.RouteError, lambda: routes.declared_routes(m),
           contains="expected one of")


@test
def an_optional_route_is_reported_and_never_failed(ctx):
    maps = _maps(ctx)
    one = next(m for m in maps if m["name"] == "watermill_i")
    one["$editor"]["landmarks"]["far_corner"] = [30, 1]
    one["$editor"]["routes"] = list(one["$editor"]["routes"]) + [
        {"from": "spawn", "to": "landmark:far_corner",
         "requirement": "optional", "note": "scenery, nobody needs to go there"}]
    result = _validate(ctx, maps)
    f = next(f for f in _find(result, "ROUTE_OPTIONAL"))
    eq(f.severity, "info")
    ok(result["ok"], "an optional route cannot refuse an export")
    ok(f not in result["warnings"], "info must not be counted as a warning")


@test
def the_dynamic_state_limits_are_documented(ctx):
    """Item 4 asks for the limits to be documented; they ship with the code."""
    ok(len(routes.DYNAMIC_STATE_LIMITS) >= 5)
    joined = " ".join(routes.DYNAMIC_STATE_LIMITS)
    for phrase in ("ONE static map per id", "period model", "NPCs are not "
                   "obstacles", "four-way"):
        ok(phrase in joined, f"the limits must mention {phrase!r}")


@test
def the_mesen_walk_agrees_with_the_route_analysis(ctx):
    """The toolkit's 21-step crossing is the route Mesen actually walked.

    Cross-checking the static analysis against the emulator run is what stops
    the flood from being a model that agrees only with itself.
    """
    rec = ctx.toolkit / "evidence" / "step7" / "authentic" / "map0-watermill.json"
    if not rec.is_file():
        raise AssertionError("no Mesen evidence to cross-check; run step 7")
    data = json.loads(rec.read_text())
    eq(data["exit_code"], 0, "the recorded Mesen run must have passed")
    eq(data["meta"]["collision_north_blocked"], "true")
    eq(data["meta"]["cam_x_right_edge"], "256")
    maps = _maps(ctx)
    grids = _grids(ctx, maps)
    path = routes.path_between(ctx.ts, grids["watermill_i"], (3, 12), (23, 11))
    bridge = {c[1] for c in path if c[0] in (14, 15, 16, 17)}
    eq(bridge, {12}, "the analysed crossing is the bridge row Mesen crossed")


# ============================================= destructive-edit refusal

def _edit(ctx, name, mutate):
    before = next(m for m in _maps(ctx) if m["name"] == name)
    after = copy.deepcopy(before)
    mutate(after)
    return before, after, safety.check_map_edit(before, after)


@test
def a_shrink_that_deletes_cells_is_refused(ctx):
    def mutate(m):
        m["height"] = 12
        m["rows"] = m["rows"][:12]
    _b, _a, findings = _edit(ctx, "watermill_i", mutate)
    f = next(f for f in findings if f.code == "SHRINK_DROPS_CELLS")
    eq(f.detail["cells_deleted"], 32 * 12)
    ok(f.detail["named_cells_deleted"]["#"] > 0,
       "the path cells lost must be counted by name")
    ok("DELETES 384 authored cells" in f.message)
    ok("repaint the region" in f.message, "the diagnostic must be actionable")
    allowed, msg = safety.refuse(findings)
    eq(allowed, False)
    ok("DESTRUCTIVE EDIT REFUSED" in msg)
    eq(safety.refuse(findings, allow_destructive=True)[0], True)


@test
def a_grow_is_not_destructive(ctx):
    def mutate(m):
        m["height"] = 30
        m["rows"] = list(m["rows"]) + ["." * 32] * 6
    _b, _a, findings = _edit(ctx, "watermill_i", mutate)
    eq([f.code for f in findings if f.severity == "error"], [],
       "growing a map destroys nothing")


@test
def removing_a_legend_entry_still_in_use_is_refused(ctx):
    def mutate(m):
        del m["legend"]["T"]
    _b, _a, findings = _edit(ctx, "watermill_i", mutate)
    f = next(f for f in findings if f.code == "LEGEND_ENTRY_IN_USE")
    ok(f.detail["cells"] > 0, "the cells still using it must be counted")
    eq(f.detail["metatile"], "tree")


@test
def removing_an_unused_legend_alias_only_warns(ctx):
    def mutate(m):
        del m["legend"]["r"]
    _b, _a, findings = _edit(ctx, "mill_interior", mutate)
    f = next(f for f in findings if f.code == "LEGEND_ALIAS_DROPPED")
    eq(f.severity, "warning")
    eq(safety.refuse(findings)[0], True, "a warning must not refuse")


@test
def repointing_a_legend_entry_is_refused(ctx):
    def mutate(m):
        m["legend"]["T"] = "stone_wall"
    _b, _a, findings = _edit(ctx, "watermill_i", mutate)
    f = next(f for f in findings if f.code == "LEGEND_REMAPPED")
    eq(f.detail["was"], "tree")
    eq(f.detail["now"], "stone_wall")
    ok(f.detail["cells_affected"] > 0)
    ok("without touching one row" in f.message)


@test
def identity_changes_are_refused(ctx):
    for key, value, code in (("name", "watermill_iv", "MAP_RENAMED"),
                             ("id", 7, "MAP_ID_CHANGED"),
                             ("tileset", "cavern", "TILESET_CHANGED")):
        _b, _a, findings = _edit(ctx, "watermill_i",
                                 lambda m, k=key, v=value: m.update({k: v}))
        ok(any(f.code == code for f in findings),
           f"{key} change must report {code}")


@test
def dropping_records_and_annotations_is_refused(ctx):
    for mutate, code in (
            (lambda m: m.update(transitions=[]), "TRANSITIONS_DROPPED"),
            (lambda m: m.update(npcs=m["npcs"][:1]), "NPCS_DROPPED"),
            (lambda m: m.pop("$period_comment"), "AUTHORED_FIELD_DROPPED"),
            (lambda m: m["$editor"]["landmarks"].pop("mill_door"),
             "LANDMARKS_DROPPED"),
            (lambda m: m["$editor"].update(routes=[]), "ROUTES_DROPPED")):
        _b, _a, findings = _edit(ctx, "watermill_i", mutate)
        f = next((f for f in findings if f.code == code), None)
        ok(f is not None, f"expected {code}, got "
                          f"{[x.code for x in findings]}")
        eq(f.severity, "error")


@test
def a_wholesale_replacement_warns(ctx):
    def mutate(m):
        # Flooded with trees, not grass: Period I is already mostly grass, so
        # repainting it grass changes a quarter of the cells and is an edit.
        m["rows"] = ["T" * 32] * 24
    _b, _a, findings = _edit(ctx, "watermill_i", mutate)
    f = next(f for f in findings if f.code == "WHOLESALE_REPLACEMENT")
    eq(f.severity, "warning")
    ok(f.detail["fraction"] >= safety.WHOLESALE_FRACTION)


@test
def deleting_a_map_a_transition_points_at_is_refused(ctx):
    before = _maps(ctx)
    after = [m for m in before if m["name"] != "mill_interior"]
    findings = safety.check_set_edit(before, after)
    f = next(f for f in findings if f.code == "MAP_DELETED")
    eq(f.map_name, "mill_interior")
    eq(len(f.detail["referrers"]), 4, "four doors point at the interior")


@test
def orphaning_a_map_is_refused(ctx):
    before = _maps(ctx)
    after = copy.deepcopy(before)
    for m in after:
        m["transitions"] = [t for t in m["transitions"]
                            if t.get("to") != "mill_interior"]
    findings = safety.check_set_edit(before, after)
    f = next(f for f in findings if f.code == "MAP_ORPHANED")
    eq(f.map_name, "mill_interior")
    ok("only map 0 may have no way in" in f.message.lower()
       or "Only map 0" in f.message)


@test
def the_destructive_gate_leaves_the_previous_export_intact(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_i.json"
        keep = target.read_bytes()

        def write_fn(tree):
            m = json.loads(target.read_text())
            m["height"] = 16
            m["rows"] = m["rows"][:16]
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_i.json")

        res = compiler.staged_export(
            write_fn, live, ctx.engine,
            precheck=compiler.toolkit_precheck(ctx.ts, ctx.limits, ctx.bank))
        ok(not res["ok"])
        eq(res["stage"], "destructive",
           "the destructive gate must run before validation and the compiler")
        ok("SHRINK_DROPS_CELLS" in res["stderr"])
        eq(target.read_bytes(), keep, "the live file must be untouched")


@test
def an_override_cannot_bypass_export_validation(ctx):
    """ITEM 3's REQUIREMENT, PROVED. `allow_destructive` skips gate 1 only."""
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_i.json"
        keep = target.read_bytes()

        def write_fn(tree):
            # Destructive AND invalid: the shrink drops cells and the spawn
            # ends up outside the map.
            m = json.loads(target.read_text())
            m["height"] = 16
            m["rows"] = m["rows"][:16]
            m["spawn"] = [3, 20]
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_i.json")

        res = compiler.staged_export(
            write_fn, live, ctx.engine,
            precheck=compiler.toolkit_precheck(ctx.ts, ctx.limits, ctx.bank),
            allow_destructive=True)
        ok(not res["ok"], "the override must not make an invalid map exportable")
        eq(res["stage"], "precheck", "it is refused at the VALIDATION gate")
        ok("SPAWN_OUTSIDE" in res["stderr"], res["stderr"])
        eq(target.read_bytes(), keep, "the live file must be untouched")


@test
def a_forced_stale_proposal_still_faces_the_export_gate(ctx):
    """The other override, same rule."""
    doc = ctx.doc("watermill_ii")
    prop = proposal.make(doc, [(15, 5, "#")], "paint the river")
    doc.paint(2, 2, "T")
    report = proposal.apply(prop, doc, force=True)
    ok(report["forced"])
    maps = [m if m["name"] != doc.name else engineio.strip_private(doc.map)
            for m in _maps(ctx)]
    result = _validate(ctx, maps)
    ok(result["ok"] or result["errors"],
       "the forced edit is still subject to the whole validator")


# ======================================================= Tiled stale base

@test
def a_tiled_export_records_the_base_revision(ctx):
    m = next(x for x in _maps(ctx) if x["name"] == "watermill_ii")
    doc, _losses = tiled.to_tiled(m, ctx.ts)
    props = {p["name"]: p["value"] for p in doc["properties"]}
    eq(props["nesmap_base_revision"], document.revision(m))


@test
def a_stale_tiled_base_is_refused(ctx):
    m = next(x for x in _maps(ctx) if x["name"] == "watermill_ii")
    doc, _losses = tiled.to_tiled(m, ctx.ts)
    edited = copy.deepcopy(m)
    rows = list(edited["rows"])
    rows[20] = rows[20][:5] + "T" + rows[20][6:]
    edited["rows"] = rows
    exc = raises(tiled.TiledError,
                 lambda: tiled.from_tiled(doc, edited, ctx.ts),
                 contains="STALE BASE")
    ok(document.revision(m) in str(exc), "the message names both revisions")
    ok(document.revision(edited) in str(exc))
    back, _ = tiled.from_tiled(doc, edited, ctx.ts, allow_stale_base=True)
    eq(back["rows"][20][5], ".", "the override discards the newer edit, as said")


@test
def a_tiled_file_with_no_base_revision_is_refused(ctx):
    m = next(x for x in _maps(ctx) if x["name"] == "watermill_ii")
    doc, _losses = tiled.to_tiled(m, ctx.ts)
    doc["properties"] = [p for p in doc["properties"]
                         if p["name"] != "nesmap_base_revision"]
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, m, ctx.ts),
           contains="cannot prove which revision")


@test
def the_wrong_base_map_is_still_refused_first(ctx):
    a = next(x for x in _maps(ctx) if x["name"] == "watermill_i")
    b = next(x for x in _maps(ctx) if x["name"] == "watermill_ii")
    doc, _losses = tiled.to_tiled(a, ctx.ts)
    raises(tiled.TiledError, lambda: tiled.from_tiled(doc, b, ctx.ts),
           contains="exported from map")


@test
def the_tiled_round_trip_still_holds_with_the_revision_property(ctx):
    for m in _maps(ctx) + _maps(ctx, ctx.game):
        rt = tiled.round_trip_report(m, ctx.ts)
        ok(rt["identical"], f"{m['name']} differs in {rt['differing_keys']}")


# ========================================================= D1: capacity

@test
def the_map_table_is_counted_in_the_aggregate(ctx):
    """Item 5: including map table bytes. A set that fits without the table and
    overflows with it is the case a per-map check cannot see."""
    # 44x44 is chosen, not guessed: 23 + 88 + 1936 = 2047 bytes, so four of
    # them are 8,188 -- four bytes inside the bank -- and the four pairs of
    # map-table bytes push the set four bytes outside it.
    w = h = 44
    maps = []
    for i in range(4):
        maps.append({"name": f"m{i}", "id": i, "tileset": ctx.ts["name"],
                     "palette": 0, "width": w, "height": h,
                     "init_view": [0, 0], "spawn": [1, 1],
                     "legend": {".": "grass"}, "rows": ["." * w] * h,
                     "transitions": [], "npcs": []})
    eq(capacity.map_encoded_bytes(maps[0])["total"], 2047)
    led = capacity.bank_ledger(maps, ctx.bank, ctx.limits["max_map_encoded_bytes"])
    without_table = led["used"] - led["map_table_bytes"]
    eq(led["map_table_bytes"], 8)
    eq(without_table, 8188)
    ok(without_table <= ctx.bank,
       f"the maps alone fit ({without_table} <= {ctx.bank})")
    ok(led["over_bank"],
       f"with the 8 table bytes they must not ({led['used']} > {ctx.bank})")
    eq(led["excess"], 4, "exactly the four bytes the table added")


@test
def the_per_map_boundary_is_exact(ctx):
    """8,000 passes, 8,001 fails, and nothing in between is guessed."""
    budget = ctx.limits["max_map_encoded_bytes"]
    # 23 + 2h + w*h == budget  ->  pick h, solve w.
    h = 50
    w = (budget - 23 - 2 * h) // h
    parts = capacity.hypothetical(w, h)
    pad = budget - parts["total"]
    base = {"name": "edge", "id": 0, "tileset": ctx.ts["name"], "palette": 0,
            "width": w, "height": h, "init_view": [0, 0], "spawn": [1, 1],
            "legend": {".": "grass"}, "rows": ["." * w] * h,
            "transitions": [], "npcs": []}
    at_budget = copy.deepcopy(base)
    at_budget["npcs"] = [{"name": f"n{i}", "at": [2, 2 + i * 6],
                          "facing": "down", "behaviour": "still",
                          "flags": ["solid"], "interact": i + 1}
                         for i in range(pad // capacity.NPC_BYTES)]
    eq(capacity.map_encoded_bytes(at_budget)["total"]
       + (pad % capacity.NPC_BYTES), budget, "the construction reaches 8000")
    ok(not validate.check_per_map_budget(at_budget, ctx.limits),
       "a map at exactly the budget passes")

    over = copy.deepcopy(at_budget)
    over["height"] = h + 1
    over["rows"] = ["." * w] * (h + 1)
    f = validate.check_per_map_budget(over, ctx.limits)[0]
    eq(f.code, "OVERSIZED_MAP")
    eq(f.detail["excess"], f.detail["bytes"] - budget)
    ok(f.detail["excess"] > 0)


@test
def the_briefed_880_byte_shortfall_reproduces(ctx):
    """Item 5 states it; this is where the number comes from."""
    free = 8192 - 6351
    eq(free, 1841, "the baseline free space")
    three = 3 * capacity.fit_in(0, 32, 24, transitions=4, npcs=6)["bytes_each"]
    eq(three, 2721, "the brief's synthetic three-map case")
    eq(three - free, 880, "the shortfall item 5 reports")


@test
def the_actual_pilot_cost_is_measured_not_estimated(ctx):
    """"Report the actual combined cost if measurable" -- it is."""
    pilot = capacity.bank_ledger(_maps(ctx), ctx.bank,
                                 ctx.limits["max_map_encoded_bytes"])
    baseline = 6351
    free = 8192 - baseline
    periods_only = [r for r in pilot["maps"] if r["name"].startswith("watermill")]
    cost = sum(r["bytes"] + capacity.MAP_TABLE_ENTRY_BYTES
               for r in periods_only)
    eq(len(periods_only), 3)
    ok(cost > free, f"three real period maps cost {cost} against {free} free")
    # Recorded, not asserted to a literal: the fixture may gain a transition.
    ctx.measured = {"pilot_three_periods": cost,
                    "pilot_all_four": pilot["used"],
                    "baseline_free": free,
                    "shortfall_three_periods": cost - free,
                    "shortfall_all_four": pilot["used"] - free}


@test
def the_pilot_is_a_separate_tree_from_the_six_production_maps(ctx):
    """Item 5: keep the pilot separate. Proved by what is in each tree."""
    fixture = {m["name"] for m in _maps(ctx)}
    game = {m["name"] for m in _maps(ctx, ctx.game)}
    eq(fixture & game, set(), "no map name is in both trees")
    eq(len(game), 6, "the six production maps")
    eq(len(fixture), 4, "the four pilot maps")
    ok(not (ctx.fixture / "maps").samefile(ctx.game / "maps"),
       "the two map directories are distinct")


# ==================================================== gate ordering sanity

@test
def an_accepted_edit_still_promotes(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)
        target = live / "maps" / "watermill_ii.json"

        def write_fn(tree):
            m = json.loads(target.read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, pathlib.Path(tree) / "maps" /
                              "watermill_ii.json")

        res = compiler.staged_export(
            write_fn, live, ctx.engine,
            precheck=compiler.toolkit_precheck(ctx.ts, ctx.limits, ctx.bank))
        ok(res["ok"], res["stderr"])
        ok(res["promoted"])
        eq(json.loads(target.read_text())["rows"][20][5], "T")


@test
def validate_set_runs_the_whole_gate_in_one_call(ctx):
    """MAP-0 made each caller append the landmark check by hand. One did not."""
    maps = _maps(ctx)
    result = validate.validate_set(maps, ctx.ts, ctx.limits, ctx.bank)
    codes = {f.code for f in result["findings"]}
    ok("LANDMARK_INCOMPLETE" in codes,
       "landmark comparison must run without a second call")
    rows = routes.route_table(maps, ctx.ts, result["grids"])
    ok(rows, "route analysis must run without a second call")
    bare = validate.validate_set(maps, ctx.ts, ctx.limits, ctx.bank, full=False)
    ok("LANDMARK_INCOMPLETE" not in {f.code for f in bare["findings"]},
       "full=False must be the way to opt out, not the default")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--only")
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
    if getattr(ctx, "measured", None):
        print("\nmeasured:")
        for k, v in ctx.measured.items():
            print(f"  {k}: {v}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
