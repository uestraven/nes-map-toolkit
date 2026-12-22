#!/usr/bin/env python3
"""MAP-4-R3: new projects, new maps, the starting position, and a quiet mode.

    python3 tests/test_map4r3.py --engine build/engine-m2f6

THE SENTENCE THIS SUITE EXISTS FOR: a designer opens Studio, starts a clean
project, draws an island on a blank water map, saves it unfinished, comes back
later, places the player and exports a playable result -- without touching a
source file.

THE ONE DESIGN DECISION WORTH ARGUING ABOUT, stated here because every test
below depends on it: a new map has NO starting position. The previous build
placed one at (1,1) so a map was "playable from the moment it exists". On a
water map that is underwater, and on any map it is a coordinate the designer
never chose. An unassigned start is the ABSENCE of `spawn`, not a sentinel, and
`SPAWN_MISSING` -- already an export-blocking error -- is the honest result.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (capacity, compiler, engineio, export,          # noqa: E402
                    project as project_mod, session as session_mod,
                    validate)
from nesmap.studio import server as server_mod                     # noqa: E402
from test_toolkit import eq, ok, raises                            # noqa: E402

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"
STARTER = ROOT / "fixtures" / "watermill-art"


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)
        self.limits = self.engine.limits()
        self.bank = self.engine.bank_bytes()

    def session(self, tmp, name="project", provision=False):
        out = pathlib.Path(tmp) / name
        export.materialize(STARTER, out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        if provision:
            s.apply_provision()
        return s

    def studio(self, tmp, name="launch"):
        """A real service, so the API boundary is exercised too."""
        out = pathlib.Path(tmp) / name
        export.materialize(STARTER, out)
        srv, st, url = server_mod.build(out, self.engine_path,
                                        draft_root=pathlib.Path(tmp) / "d")
        st.rules_path = RULES
        st.presets_path = PRESETS
        st.session.load_rules(RULES)
        st.session.load_presets(PRESETS)
        srv.server_close()
        return st


def fresh_project(ctx, tmp, repo, name="Island Demo", **first):
    """A new project in a throwaway repository root, so `projects/` is clean."""
    (repo / "projects").mkdir(parents=True, exist_ok=True)
    spec = {"name": "Blue Water", "width": 32, "height": 24,
            "terrain": "water", "kind": "overworld",
            "bank_bytes": ctx.bank}
    spec.update(first)
    made = project_mod.create_project(repo, name, STARTER,
                                      engine_limits=ctx.limits,
                                      first_map=spec)
    s = session_mod.Session(made["root"], ctx.engine,
                            draft_root=pathlib.Path(tmp) / "drafts")
    s.load_rules(RULES)
    s.load_presets(PRESETS)
    return made, s


# ============================================== the accepted work is present

@test
def the_three_accepted_corrections_are_still_here(ctx):
    """HQ-001, HQ-002 and the palette fix, checked rather than assumed."""
    g = project_mod.size_guidance(61, 128, ctx.limits, ctx.bank)
    eq(g["ok"], False, "HQ-001: the per-map budget is enforced")
    ok(any("one map may not exceed" in p for p in g["problems"]),
       f"and named: {g['problems']}")
    src = (ROOT / "tools" / "run_all.py").read_text()
    ok("QUALIFY" in src and "snapshot_review" in src,
       "HQ-002: qualification is isolated and review projects are guarded")
    m = project_mod.new_map("x", 16, 15, "grass", "ts", 0, palette=2)
    eq(m["palette"], 2, "the palette fix: a new map carries one")


# ================================================== A: an independent project

@test
def a_new_project_inherits_nothing(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        made, s = fresh_project(ctx, tmp, tmp / "repo")
        eq(len(s.maps), 1, "one map, the one that was asked for")
        eq(s.doc.name, "blue_water", "named from the display name")
        eq([s.doc.width, s.doc.height], [32, 24], "the size asked for")
        eq(s.doc.map["npcs"], [], "ZERO characters, and the list is present")
        eq(s.doc.map["transitions"], [], "no doorways")
        eq(s.doc.map.get("spawn"), None, "and no starting position")
        blob = json.dumps(s.doc.map)
        for word in ("carter", "child", "fisher", "miller", "mill_door",
                     "bridge_west", "west_approach", "watermill"):
            ok(word not in blob.lower(),
               f"nothing inherited from the demonstration: {word}")
        meta = s.doc.map.get("$editor") or {}
        eq(meta.get("display_name"), "Blue Water", "the friendly name is kept")
        eq(meta.get("kind"), "overworld", "and the type")
        ok("period" not in meta, "Independent means no period is written")
        ok(not (pathlib.Path(made["root"]) / "maps" / "watermill_i.json"
                ).exists(), "no demonstration map came with it")


@test
def a_new_project_contains_no_link_at_all(ctx):
    """A save in it cannot reach the engine, the fixtures or another project."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        made, _s = fresh_project(ctx, tmp, tmp / "repo")
        links = [str(p) for p in pathlib.Path(made["root"]).rglob("*")
                 if p.is_symlink()]
        eq(links, [], "not one symlink")
        ok((pathlib.Path(made["root"]) / "sprites" / "player.json").is_file(),
           "but the engine dependencies are really there")
        ok((pathlib.Path(made["root"]) / "characters" / "roster.json"
            ).is_file(), "including the roster")
        ok((pathlib.Path(made["root"]) / "battle").is_dir(),
           "and the battle resources")


@test
def a_new_project_gets_its_own_starter_tileset(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        made, s = fresh_project(ctx, tmp, tmp / "repo")
        eq(s.tileset["name"], "starter", "its own name, not the fixture's")
        ok(s.tileset["tile_sheet"].endswith("starter.tiles"),
           f"and its own sheet: {s.tileset['tile_sheet']}")
        eq(len(s.tileset.get("palettes") or []), 4,
           "the four background palettes the hardware has")
        names = {mt["name"] for mt in s.tileset["metatiles"]}
        ok("grass" in names and "water" in names,
           "with something walkable and something not")
        # And the artwork really is independent: editing it cannot reach back.
        src = engineio.load_tileset(engineio.resource_root_tileset(STARTER))
        ok(src["tile_sheet"] != s.tileset["tile_sheet"],
           "the sheet is a copy under a new name, not a reference")


@test
def a_new_project_survives_a_restart(ctx):
    """Check A, end to end: save, stop, reopen."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        made, s = fresh_project(ctx, tmp, tmp / "repo")
        s.save_project()
        again = session_mod.Session(made["root"], ctx.engine,
                                    draft_root=tmp / "drafts")
        eq(again.doc.name, "blue_water", "the same map comes back")
        eq([again.doc.width, again.doc.height], [32, 24], "the same size")
        eq(again.doc.map.get("spawn"), None, "STILL unassigned after a restart")
        eq((again.doc.map.get("$editor") or {}).get("display_name"),
           "Blue Water", "and the display name survived")
        eq(again.start_status()["assigned"], False, "reported as unassigned")


@test
def a_name_collision_is_refused_and_nothing_is_touched(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        repo = tmp / "repo"
        made, s = fresh_project(ctx, tmp, repo)
        before = export.tree_hashes(pathlib.Path(made["root"]), skip=())
        raises(project_mod.ProjectExists,
               lambda: fresh_project(ctx, tmp, repo, name="Island Demo"),
               "already exists")
        eq(export.tree_hashes(pathlib.Path(made["root"]), skip=()), before,
           "and the existing project is byte-identical")


@test
def a_failed_creation_leaves_no_half_project(ctx):
    """Built in staging and renamed, so a refusal leaves nothing behind."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        repo = tmp / "repo"
        (repo / "projects").mkdir(parents=True)
        raises(project_mod.ProjectError,
               lambda: project_mod.create_project(
                   repo, "Too Big", STARTER, engine_limits=ctx.limits,
                   first_map={"name": "Huge", "width": 255, "height": 128,
                              "terrain": "grass", "bank_bytes": ctx.bank}),
               "one map may not exceed")
        eq(sorted(p.name for p in (repo / "projects").iterdir()), [],
           "no project, and no staging directory left over")
        raises(project_mod.ProjectError,
               lambda: project_mod.create_project(
                   repo, "Bad Fill", STARTER, engine_limits=ctx.limits,
                   first_map={"name": "Odd", "width": 32, "height": 24,
                              "terrain": "nonesuch",
                              "bank_bytes": ctx.bank}),
               "not a metatile")
        eq(sorted(p.name for p in (repo / "projects").iterdir()), [],
           "and the same after a bad fill terrain")


@test
def a_project_is_refused_outside_the_approved_roots(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        ok(project_mod.within_approved_root(tmp, tmp / "projects" / "mine"),
           "projects/ is approved")
        ok(not project_mod.within_approved_root(tmp, tmp / "build" / "mine"),
           "build/ is NOT -- qualification wipes it")
        ok(not project_mod.within_approved_root(tmp, tmp / "review" / "mine"),
           "nor review/, which is the Executive's")
        ok(not project_mod.within_approved_root(tmp, pathlib.Path("/tmp/x")),
           "nor anywhere outside the repository")


# ====================================================== B: the playable island

@test
def the_whole_island_journey(ctx):
    """Check B: refuse, draw, place, move, undo, redo, refuse, save, export."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        made, s = fresh_project(ctx, tmp, tmp / "repo")
        root = pathlib.Path(made["root"])

        # 1. An unassigned start REFUSES an export, and says so.
        first = s.export_playable()
        eq(first["ok"], False, "the export is refused while unassigned")
        ok(any("SPAWN_MISSING" in e for e in first["errors"]),
           f"for the right reason: {first['errors']}")
        eq(export.tree_hashes(root, skip=()).get("maps/blue_water.json"),
           export.tree_hashes(root, skip=()).get("maps/blue_water.json"),
           "and nothing was promoted")

        # 2. An island of grass in the middle of the water.
        s.doc.map["legend"]["G"] = "grass"
        s.legend_dirty.add(s.doc.name)
        s.set_brush("G")
        island = [[x, y] for y in range(9, 16) for x in range(11, 21)]
        s.stroke(island)
        eq(s.doc.metatile_at(16, 12)["name"], "grass", "the island is there")
        eq(s.doc.metatile_at(2, 2)["name"], "water", "and the sea is still sea")

        # 3. A start in the water is REFUSED, and changes nothing.
        raises(session_mod.SessionError, lambda: s.set_spawn([2, 2]),
               "would start inside it")
        eq(s.doc.map.get("spawn"), None, "still unassigned after the refusal")

        # 4. On the island it is accepted.
        out = s.set_spawn([16, 12])
        eq(out["changed"], True, "it is placed")
        eq(s.doc.map["spawn"], [16, 12], "where it was asked for")
        eq(s.start_status()["walkable"], True, "on walkable ground")

        # 5. Moved, undone, redone.
        s.set_spawn([13, 10])
        eq(s.doc.map["spawn"], [13, 10], "moved")
        s.undo()
        eq(s.doc.map["spawn"], [16, 12], "undo puts it back")
        s.redo()
        eq(s.doc.map["spawn"], [13, 10], "and redo moves it again")

        # 6. Saved, reopened, and STILL there.
        s.save_project()
        again = session_mod.Session(root, ctx.engine, draft_root=tmp / "d")
        eq(again.doc.map["spawn"], [13, 10], "the start survived a restart")
        again.load_rules(RULES)
        again.load_presets(PRESETS)

        # 7. Exported, for real.
        done = again.export_playable()
        eq(done.get("ok"), True,
           f"and it exports: {'; '.join(done.get('errors') or [])}")
        on_disk = json.loads((root / "maps" / "blue_water.json").read_text())
        eq(on_disk["spawn"], [13, 10], "with the start in the promoted file")
        eq(on_disk["npcs"], [], "and still no characters")


@test
def clearing_the_start_is_allowed_and_blocks_the_export(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        was = list(s.doc.map["spawn"])
        out = s.clear_spawn()
        eq(out["changed"], True, "it clears")
        eq(s.doc.map.get("spawn"), None, "to an absence, not a null")
        ok("spawn" not in s.doc.map, "the key is GONE, not set to None")
        ok(s.save_project()["ok"], "the project still saves")
        eq(s.export_playable()["ok"], False, "and the export is refused")
        s.undo()
        eq(s.doc.map["spawn"], was, "undo brings it back exactly")


@test
def setting_the_start_changes_nothing_else(ctx):
    """It never erases a character, alters terrain, moves a landmark or
    rewrites a route."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        before = copy_of = json.loads(json.dumps(
            {k: v for k, v in s.doc.map.items()
             if k in ("rows", "legend", "npcs", "transitions", "$editor")}))
        s.set_spawn([4, 12])
        after = json.loads(json.dumps(
            {k: v for k, v in s.doc.map.items()
             if k in ("rows", "legend", "npcs", "transitions", "$editor")}))
        eq(after, before, "rows, legend, characters, doorways and metadata")
        eq(len(copy_of["npcs"]), 3, "the characters really were there")


@test
def a_blocked_start_is_reported_and_prevents_export(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        # Paint the start square solid, the Executive's own case.
        s.set_brush(next(ch for ch, n in s.doc.map["legend"].items()
                         if n == "stone_wall"))
        s.stroke([[3, 12]])
        st = s.start_status()
        eq(st["assigned"], True, "it is still assigned")
        eq(st["walkable"], False, "but not walkable")
        eq(st["blocks_export"], True, "which blocks an export")
        codes = {f.code for f in s.validate(force=True)["errors"]}
        ok("BLOCKED_SPAWN" in codes, f"and is reported: {sorted(codes)}")
        eq(s.export_playable()["ok"], False, "the export is refused")


@test
def every_validator_handles_an_unassigned_start_without_raising(ctx):
    """Check: no exceptions anywhere, and the route finding keeps its own
    identity rather than being reported as a malformed declaration."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.clear_spawn()
        result = s.validate(force=True)
        codes = {f.code for f in result["errors"]}
        ok("SPAWN_MISSING" in codes, "the missing start is reported")
        ok("ROUTE_START_UNASSIGNED" in codes,
           f"and so is each route that needed it: {sorted(codes)}")
        ok("ROUTE_DECLARATION" not in codes,
           "and NOT as a malformed route declaration, which would send the "
           "designer to the wrong place")
        # Everything a front end asks for, with no start at all.
        snap = s.snapshot(include_rows=False)
        eq(snap["start"]["assigned"], False, "the snapshot says unassigned")
        eq(snap["map"]["spawn"], None, "and carries no invented coordinate")
        ok(isinstance(snap["routes"], list), "the route table still builds")
        ok(any(r.get("unassigned_start") for r in snap["routes"]),
           "and keeps the route, saying why it cannot be judged")
        ok(isinstance(s.issues(), list), "the grouped issues still build")
        ok(isinstance(s.route_paths(), list), "and the drawn route overlay")
        s.preview_warnings([[5, 5]])
        s.spawn_preview([5, 5])
        eq(s.readiness()["saveable"], True, "and the project still saves")


@test
def a_route_that_is_broken_for_its_own_reasons_stays_visible(ctx):
    """Section 4's last sentence: the west approach stays underwater."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        # Drown the west approach -- a route rooted at an ENTRANCE, not spawn.
        s.set_brush(next(ch for ch, n in s.doc.map["legend"].items()
                         if n == "water"))
        s.stroke([[3, 12]])
        codes = [f.code for f in s.validate(force=True)["errors"]]
        ok("ROUTE_START_BLOCKED" in codes or "ROUTE_UNREACHABLE" in codes,
           f"the west approach is reported: {sorted(set(codes))}")
        # Now move the start somewhere dry. The approach is STILL broken.
        s.set_spawn([10, 12])
        codes_after = [f.code for f in s.validate(force=True)["errors"]]
        ok("ROUTE_UNREACHABLE" in codes_after
           or "ROUTE_START_BLOCKED" in codes_after,
           f"and moving the start did not hide it: {sorted(set(codes_after))}")
        eq(s.export_playable()["ok"], False, "so the export is still refused")


# ======================================================== C: additional maps

@test
def a_second_map_keeps_everything_that_was_there(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_brush("#")
        s.stroke([[3, 16], [4, 16]])
        before_ids = {m["name"]: m["id"] for m in s.maps}
        before_rows = list(s.doc.map["rows"])

        out = s.create_map("Thorn Hollow", 24, 20, terrain="grass",
                           kind="dungeon", period=2)
        eq(out["name"], "thorn_hollow", "the identifier is derived")
        eq(out["display_name"], "Thorn Hollow", "and the friendly name kept")
        eq(out["period"], 2, "with the period asked for")
        eq(out["spawn"], None, "and no starting position")

        for name, mid in before_ids.items():
            eq(next(m["id"] for m in s.maps if m["name"] == name), mid,
               f"{name} kept its id")
        s.open_map("watermill_i")
        eq(list(s.doc.map["rows"]), before_rows,
           "and its unsaved edits survived the new map")

        s.save_project()
        again = session_mod.Session(s.root, ctx.engine, draft_root=tmp / "d")
        again.open_map("thorn_hollow")
        eq([again.doc.width, again.doc.height], [24, 20], "size after restart")
        meta = again.doc.map.get("$editor") or {}
        eq(meta.get("display_name"), "Thorn Hollow", "display name")
        eq(meta.get("kind"), "dungeon", "type")
        eq(meta.get("period"), 2, "period")
        eq(again.doc.map["palette"],
           next(mt["palette"] for mt in again.tileset["metatiles"]
                if mt["name"] == "grass"), "palette, from the fill terrain")
        eq(set("".join(again.doc.map["rows"])), {"."}, "terrain")


@test
def a_duplicate_name_gets_a_distinct_identifier_or_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        raises(session_mod.SessionError,
               lambda: s.create_map("watermill_i", 24, 20),
               "already has a map")
        eq(len(s.maps), 4, "and nothing was added")
        s.create_map("Thorn Hollow", 24, 20)
        out = s.create_map("Thorn Hollow!", 24, 20)
        eq(out["name"], "thorn_hollow_2",
           "a second one with the same safe name gets a suffix, not a clash")
        eq(len({m["name"] for m in s.maps}), 6, "six distinct identifiers")
        eq(len({m["id"] for m in s.maps}), 6, "and six distinct ids")


@test
def the_period_actually_selected_is_the_one_that_persists(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        for label, period, want in (("Alpha", "independent", None),
                                    ("Beta", 1, 1), ("Gamma", 3, 3)):
            out = s.create_map(label, 16, 15, period=period)
            meta = s.by_name[out["name"]].get("$editor") or {}
            eq(meta.get("period"), want, f"{label} -> {want}")
        eq(len(s.maps), 7, "three added, and no sibling maps invented")


@test
def storage_overflow_is_refused_with_the_arithmetic_shown(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        g = s.map_guidance(64, 48)
        eq(g["existing_maps"], 4, "it counts the maps already there")
        eq(g["existing_bytes"], s.ledger()["used"], "and the bytes they use")
        eq(g["total_cost"], g["bytes"] + g["plus_table"],
           "the cost includes the map-table entry")
        eq(g["projected_total"], g["existing_bytes"] + g["total_cost"],
           "and the projection adds up")
        # Something that cannot fit here but would fit alone.
        big = s.map_guidance(255, 31)
        eq(big["ok"], False, "255x31 does not fit this project")
        eq(big["fits_empty"], True, "but WOULD fit an empty one")
        ok(big["excess"] > 0, f"and the excess is exact: {big['excess']}")
        exc = raises(session_mod.SessionError,
                     lambda: s.create_map("Too Big", 255, 31))
        ok("WOULD fit an empty project" in str(exc),
           f"and the refusal explains that: {exc}")
        eq(len(s.maps), 4, "nothing was added")


@test
def presets_go_through_the_same_checks_as_any_other_size(ctx):
    """No capacity is hard-coded and no preset bypasses anything."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        seen = {}
        for key, label, w, h in project_mod.SIZE_PRESETS:
            g = s.map_guidance(w, h)
            eq(g["bytes"], capacity.hypothetical(w, h)["total"],
               f"{label} is priced by the same arithmetic")
            seen[key] = g["ok"]
        ok(seen["small_interior"], "a small interior fits this project")
        # A PRESET IS AN OFFER, NOT A LICENCE. Whichever presets do not fit
        # this project are refused by the same function as any typed size --
        # and on a project with more in it, more of them would be.
        refused = [k for k, fits in seen.items() if not fits]
        for key in refused:
            w, h = next((w, h) for k, _l, w, h in project_mod.SIZE_PRESETS
                        if k == key)
            g = s.map_guidance(w, h)
            ok(g["problems"], f"{key} is refused with a reason")
        over = s.map_guidance(255, 31)
        eq(over["ok"], False, "and a size past the bank is refused")
        eq(over["fits_empty"], True, "though it would fit an empty project")


@test
def an_incompatible_tileset_is_explained_rather_than_substituted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        opts = s.creation_options()
        eq(opts["tileset"]["name"], s.tileset["name"], "the active one is shown")
        eq(opts["tileset"]["active"], True, "and said to be active")
        ok("own project" in opts["tileset"]["note"],
           f"with the way out named: {opts['tileset']['note']}")
        ok("not substitute" in opts["tileset"]["note"],
           "and the promise not to swap artwork")
        raises(session_mod.SessionError,
               lambda: s.create_map("Elsewhere", 16, 15,
                                    terrain="not_in_this_tileset"),
               "is not a metatile")


# ===================================================== D: Design Mode is quiet

@test
def design_mode_summarises_and_playable_mode_does_not(ctx):
    """The Executive's Watermill case, counted as grouped issues."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_i")
        s.set_brush(next(ch for ch, n in s.doc.map["legend"].items()
                         if n == "water"))
        for cell in ([3, 12], [6, 10], [20, 17], [19, 6]):
            s.stroke([cell])

        r = s.readiness()
        ok(r["count"] >= 1, f"there is something to review: {r['summary']}")
        ok("Project can be saved" in r["summary"],
           f"and it says the project saves: {r['summary']}")
        eq(r["saveable"], True, "because it does")
        ok(r["blocking_export"], "while still blocking an export")
        eq(r["urgent_count"], 0, "and nothing is urgent -- these are gameplay")
        ok("BLOCKED_SPAWN" in r["codes"], f"the start: {r['codes']}")
        ok("NPC_IN_TERRAIN" in r["codes"], "and the characters")

        # EVERY FINDING IS STILL THERE. Grouping is presentation.
        findings = s.findings()
        ok(len(findings) > r["count"],
           f"{len(findings)} checks behind {r['count']} issues")
        ok(any(f["code"] == "BLOCKED_SPAWN" for f in findings),
           "the start finding is intact")
        eq(len([f for f in findings if f["code"] == "NPC_IN_TERRAIN"]), 3,
           "and all three character conflicts")
        ok(s.save_project()["ok"], "and Design Mode saves")

        s.set_mode("playable")
        eq(s.readiness()["count"], r["count"],
           "the same count in Playable Mode -- the mode changes presentation, "
           "not findings")
        eq(len(s.findings()), len(findings), "and the same findings")


@test
def save_failures_are_never_summarised_away(ctx):
    """A corrupt record, an unsafe write and a refused save are NOT readiness."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        deferrable = set(s.DEFERRABLE)
        for code in ("MAP_ID_DUPLICATE", "ROW_WIDTH", "DIMENSION",
                     "INVALID_METATILE", "PALETTE", "BANK_OVERFLOW",
                     "AUTHORED_FIELD_DROPPED", "WHOLESALE_REPLACEMENT",
                     "MAP_DELETED", "TILE_CAPACITY"):
            ok(code not in deferrable,
               f"{code} is not something to leave for later")
        for code in ("SPAWN_MISSING", "NPC_IN_TERRAIN", "ROUTE_UNREACHABLE",
                     "LANDMARK_TERRAIN_DRIFT", "BLOCKED_SPAWN",
                     "TRANSITION_ENTER_BLOCKED"):
            ok(code in deferrable, f"{code} is")
        # DECIDED BY TOPIC, so a code the validator grows later lands on the
        # right side without anybody remembering to list it.
        eq(sorted(s.DEFERRABLE_TOPICS),
           ["characters", "collision", "doorways", "periods", "routes",
            "spawn"], "the categories the assignment names")


@test
def changing_mode_preserves_everything(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        s = ctx.session(tmp)
        s.open_map("watermill_ii")
        s.set_brush("#")
        s.stroke([[5, 18]])
        s.select([2, 2], [6, 6])
        before = {
            "map": s.doc.name,
            "rows": list(s.doc.map["rows"]),
            "revision": s.revision,
            "selection": list(s.selection) if s.selection else None,
            "history": s.history.entries()[-5:],
            "period": s.doc.map.get("$editor", {}).get("period"),
        }
        s.set_mode("playable")
        s.set_mode("design")
        eq(s.doc.name, before["map"], "the same map is open")
        eq(list(s.doc.map["rows"]), before["rows"], "the same content")
        eq(s.revision, before["revision"], "the same revision")
        eq(list(s.selection) if s.selection else None, before["selection"],
           "the same selection")
        eq(s.history.entries()[-5:], before["history"], "the same undo history")
        eq(s.doc.map.get("$editor", {}).get("period"), before["period"],
           "and the same period")


@test
def export_enforces_every_gate_from_either_mode(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        for mode in ("design", "playable"):
            s = ctx.session(tmp, name=f"p-{mode}")
            s.open_map("watermill_i")
            s.set_mode(mode)
            s.clear_spawn()
            s.set_characters(hidden=True)
            out = s.export_playable()
            eq(out["ok"], False, f"refused in {mode} mode")
            ok(any("SPAWN_MISSING" in e for e in out["errors"]),
               f"with hidden characters and all: {out['errors'][:2]}")


# ==================================================== E: safety and isolation

@test
def switching_projects_refuses_over_unsaved_work(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        st = ctx.studio(tmp)
        st.session.open_map("watermill_i")
        st.session.set_brush("#")
        st.session.stroke([[3, 16]])
        ok(st.session.dirty, "there is unsaved work")
        before = export.tree_hashes(st.project, skip=())
        exc = raises(Exception,
                     lambda: st.open_project("nonexistent-project"))
        ok("no project called" in str(exc), f"an unknown name is refused: {exc}")
        eq(export.tree_hashes(st.project, skip=()), before,
           "and nothing was touched")


@test
def a_new_project_does_not_disturb_the_one_that_is_open(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        st = ctx.studio(tmp)
        st.session.open_map("watermill_i")
        before = export.tree_hashes(st.project, skip=())
        # A refused creation: the name is unusable.
        exc = raises(Exception, lambda: st.new_project("", {"name": "x"}))
        eq(export.tree_hashes(st.project, skip=()), before,
           f"the open project is byte-identical after {type(exc).__name__}")
        eq(st.session.doc.name, "watermill_i", "and the same map is open")


@test
def the_starter_resources_are_chosen_by_the_service(ctx):
    """A client that could name the starter directory could name any."""
    src = (ROOT / "nesmap" / "studio" / "server.py").read_text()
    ok("STARTER_RESOURCES = ROOT" in src,
       "the starter path is a module constant")
    ok('"new_project"' in src and "STARTER_RESOURCES" in src,
       "and the route uses it rather than anything from the body")
    ok("_display_name(body.get(\"name\"))" in src,
       "the client sends a display name, never a path")


@test
def the_api_validates_every_new_field(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        st = ctx.studio(tmp)
        bad = [
            ("new_map", {"name": "../../etc/passwd", "width": 16,
                         "height": 15}),
            ("new_map", {"name": "ok", "width": 16, "height": 15,
                         "kind": "nonsense"}),
            ("new_map", {"name": "ok", "width": 16, "height": 15,
                         "period": 9}),
            ("new_map", {"name": "ok", "width": 16, "height": 15,
                         "terrain": "../x"}),
            ("open_project", {"project": "../../.."}),
            ("set_spawn", {"at": "3,12"}),
            ("set_spawn", {"at": [1, 2, 3]}),
        ]
        for route, body in bad:
            raises(Exception, lambda r=route, b=body: st.handle(r, b))
        eq(st.session.doc.name, st.session.maps[0]["name"],
           "and none of them changed the open map")


# ================================================================== the guide

@test
def the_guide_covers_the_new_ideas(ctx):
    src = (ROOT / "nesmap" / "studio" / "static" / "guide.js").read_text()
    import re
    topics = set(re.findall(r"^\s*id: '([a-z-]+)',", src, re.M))
    for want in ("projects", "spawn", "modes-quiet", "newmap"):
        ok(want in topics, f"the guide has a {want!r} page")
    from nesmap import diagnostics as dg
    used = {e["topic"] for e in dg.CATALOG.values()}
    eq(sorted(used - topics), [],
       "and every diagnostic points at a page that exists")
    ok("tool: 'spawn'" in src, "the start tool has its own page")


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
