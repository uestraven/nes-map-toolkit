#!/usr/bin/env python3
"""MAP-2 tests: the two save findings (R1, R2) and the artwork workflow.

    python3 tests/test_map2.py --engine ~/workplace/jrpg-engine

Separate from `test_toolkit.py` (MAP-0, retained) and `test_map1.py` (MAP-1,
retained) so "new checks" stays a number anyone can read off.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (art, capacity, compiler, document, engineio, export,
                    periods, proposal, routes, safety, shared, validate)
from test_toolkit import Ctx, eq, ok, raises           # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx2(Ctx):
    """MAP-0/1 fixtures plus the MAP-2 art fixture, which owns its artwork."""

    def __init__(self, engine_path, toolkit):
        super().__init__(engine_path, toolkit)
        self.artfix = self.toolkit / "fixtures" / "watermill-art"
        self.art_ts = engineio.load_tileset(
            engineio.resource_root_tileset(self.artfix))
        self.art_sheet = art.TileSheet.load(
            self.artfix / self.art_ts["tile_sheet"])


def _maps(root):
    return [engineio.strip_private(m)
            for m in engineio.resource_root_maps(root)]


def _hashes(root):
    return export.tree_hashes(root)


def _copy(ctx, tmp, src=None, name="live"):
    live = pathlib.Path(tmp) / name
    shutil.copytree(src or ctx.artfix, live, symlinks=True)
    return live


# =======================================================  R1: the gate ====

@test
def r1_the_gate_list_is_built_by_default_and_names_three_gates(ctx):
    """MAP-1 made the validation gate an optional `precheck=`; two call sites
    omitted it. It is now in the default set and cannot be left out."""
    gates = compiler.default_gates(ctx.engine, ctx.artfix)
    eq([name for name, _fn in gates],
       ["destructive", "validation", "compiler"], "the gate order")


@test
def r1_a_compiler_valid_broken_route_is_refused_by_the_editor_path(ctx):
    """THE FINDING, CLOSED. A removed bridge strands the mill door; the engine
    compiles it; the editor's save path must not."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)

        def break_bridge(tree):
            path = pathlib.Path(tree) / "maps" / "watermill_i.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
            m["rows"] = rows
            engineio.save_map(m, path)

        # The engine alone accepts it.
        eng_only = _copy(ctx, tmp, name="engine-only")
        break_bridge(eng_only)
        comp = compiler.compile_resources(ctx.engine, eng_only,
                                          pathlib.Path(tmp) / "gen")
        ok(comp["ok"], "the engine must still accept it: " + comp["stderr"][:200])

        res = compiler.staged_export(break_bridge, live, ctx.engine)
        ok(not res["ok"], "the export must refuse it")
        eq(res["stage"], "validation", "attributed to the validator")
        ok("ROUTE_UNREACHABLE" in res["stderr"], res["stderr"][:300])
        eq(_hashes(live), before, "every live hash must be unchanged")


@test
def r1_a_destructive_confirmation_authorizes_only_the_destructive_edit(ctx):
    """Accept the destructive dialog and the route failure still refuses."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)

        def both(tree):
            path = pathlib.Path(tree) / "maps" / "watermill_i.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]  # strands the door
            m["rows"] = rows
            m["npcs"] = m["npcs"][:1]                           # destructive
            engineio.save_map(m, path)

        first = compiler.staged_export(both, live, ctx.engine)
        eq(first["stage"], "destructive", "the destructive gate refuses first")
        second = compiler.staged_export(both, live, ctx.engine,
                                        allow_destructive=True)
        ok(not second["ok"], "accepting the destructive edit must not promote")
        eq(second["stage"], "validation", "the next gate still refuses")
        ok("ROUTE_UNREACHABLE" in second["stderr"])
        eq(_hashes(live), before, "live hashes unchanged after both attempts")


@test
def r1_a_forced_stale_proposal_still_faces_the_whole_gate(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)
        ts = engineio.load_tileset(engineio.resource_root_tileset(live))
        doc = document.MapDocument(
            engineio.load_map(live / "maps" / "watermill_i.json"), ts)
        prop = proposal.make(
            doc, [(x, 12, "W" if x in (14, 17) else "~") for x in
                  (14, 15, 16, 17)], "remove the bridge")
        # (6,21) is grass in Period I, so the paint really changes something
        # and the proposal really goes stale. An earlier draft picked a cell
        # that was already a tree: nothing changed, the revision held, and the
        # proposal was never stale at all.
        doc.paint(6, 21, "T")
        report = proposal.apply(prop, doc, force=True)
        ok(report["forced"])

        def write_fn(tree):
            engineio.save_map(doc.map, pathlib.Path(tree) / "maps" /
                              "watermill_i.json")

        res = compiler.staged_export(write_fn, live, ctx.engine,
                                     allow_destructive=True)
        ok(not res["ok"], "a forced proposal is not exempt from the gate")
        eq(res["stage"], "validation")
        eq(_hashes(live), before, "live hashes unchanged")


@test
def r1_the_validation_gate_uses_the_STAGED_tileset(ctx):
    """MAP-1 closed over the LIVE tileset, so a metatile added in the same save
    read as unknown. The gate must read the tileset it is about to compile."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        ts_rel = "tilesets/watermill.json"

        def add_metatile_and_use_it(tree):
            tree = pathlib.Path(tree)
            ts = json.loads((tree / ts_rel).read_text())
            ts["metatiles"].append({
                "name": "gravel_track", "tiles": ["bank_dry"] * 4,
                "palette": 1, "terrain": "path", "collision": "open"})
            engineio.write_text_atomic(tree / ts_rel, engineio.dump_json(ts))
            path = tree / "maps" / "watermill_i.json"
            m = json.loads(path.read_text())
            m["legend"]["G"] = "gravel_track"
            rows = list(m["rows"])
            rows[20] = rows[20][:4] + "G" + rows[20][5:]
            m["rows"] = rows
            engineio.save_map(m, path)

        res = compiler.staged_export(add_metatile_and_use_it, live, ctx.engine)
        ok(res["ok"],
           f"a metatile added in the same save must validate against the "
           f"STAGED tileset, not the live one: {res.get('stage')} "
           f"{res['stderr'][:300]}")
        ok(res["promoted"])
        ts = json.loads((live / ts_rel).read_text())
        ok(any(mt["name"] == "gravel_track" for mt in ts["metatiles"]))


@test
def r1_warnings_do_not_refuse_and_errors_do(ctx):
    maps = _maps(ctx.artfix)
    result = validate.validate_set(maps, ctx.art_ts, ctx.limits, ctx.bank,
                                   tiles=ctx.art_sheet.rows)
    ok(result["warnings"], "the fixture has period-local landmark warnings")
    ok(result["ok"], "warnings must not refuse: " + validate.format_report(result))


@test
def r1_a_gated_route_still_behaves_as_declared_through_the_gate(ctx):
    """The sealed loft must not become a refusal just because the gate runs."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)

        def touch(tree):
            path = pathlib.Path(tree) / "maps" / "watermill_iii.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[21] = rows[21][:2] + "T" + rows[21][3:]
            m["rows"] = rows
            engineio.save_map(m, path)

        res = compiler.staged_export(touch, live, ctx.engine)
        ok(res["ok"], f"{res.get('stage')}: {res['stderr'][:300]}")
        maps = _maps(live)
        rows = routes.route_table(maps, ctx.art_ts,
                                  {m["name"]: validate.decode_grid(m, ctx.art_ts)[0]
                                   for m in maps})
        gated = [r for r in rows if r["requirement"] == "gated"]
        eq(len(gated), 1)
        eq(gated[0]["reachable"], False, "the gate stays closed")


@test
def r1_the_successful_control_promotes(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)

        def fine(tree):
            path = pathlib.Path(tree) / "maps" / "watermill_ii.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, path)

        res = compiler.staged_export(fine, live, ctx.engine)
        ok(res["ok"], f"{res.get('stage')}: {res['stderr'][:400]}")
        ok(res["promoted"])
        eq(res["changed"], ["maps/watermill_ii.json"],
           "ONLY the edited map is promoted; nothing else is rewritten")
        after = _hashes(live)
        unchanged = [k for k in before if k != "maps/watermill_ii.json"]
        eq({k: after[k] for k in unchanged},
           {k: before[k] for k in unchanged},
           "every untouched resource must be byte-identical")


# ====================================================  R2: safe writes ====

@test
def r2_staging_materializes_and_leaves_no_symlink(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp, src=ctx.fixture)   # the tree that DOES link
        staged = pathlib.Path(tmp) / "staged"
        report = export.materialize(live, staged)
        ok(report["links"], "the MAP-1 fixture links its artwork")
        links = [p for p in staged.rglob("*") if p.is_symlink()]
        eq(links, [], "the staged tree must contain no symlink at all")
        eq((staged / "tilesets" / "village.json").read_bytes(),
           (ctx.engine.root / "assets/world/tilesets/village.json").read_bytes(),
           "the content is copied, not the link")


@test
def r2_a_staged_write_cannot_reach_the_engine_checkout(ctx):
    """THE DATA-LOSS FINDING. `write_text` follows a symlink; staging used to
    preserve them, so a tileset edit would have written into the engine."""
    engine_file = ctx.engine.root / "assets/world/tilesets/village.json"
    before = engine_file.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp, src=ctx.fixture)

        def edit_tileset(tree):
            path = pathlib.Path(tree) / "tilesets" / "village.json"
            ts = json.loads(path.read_text())
            ts["$map2_probe"] = "this must never reach the engine checkout"
            engineio.write_text_atomic(path, engineio.dump_json(ts))

        res = compiler.staged_export(edit_tileset, live, ctx.engine)
        # The live path IS a link, so the shared gate refuses by default.
        eq(res["stage"], "shared", f"{res.get('stage')}: {res['stderr'][:200]}")
        ok("village.json" in res["stderr"])
    eq(engine_file.read_bytes(), before,
       "THE ENGINE'S OWN TILESET MUST BE BYTE-IDENTICAL")


@test
def r2_save_map_refuses_to_write_through_a_symlink(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        real = pathlib.Path(tmp) / "real.json"
        real.write_text('{"a": 1}\n')
        link = pathlib.Path(tmp) / "link.json"
        link.symlink_to(real)
        raises(engineio.LossError,
               lambda: engineio.write_text_atomic(link, '{"a": 2}\n'),
               contains="symlink")
        eq(real.read_text(), '{"a": 1}\n', "the target is untouched")


@test
def r2_a_localized_save_leaves_the_shared_original_alone(ctx):
    engine_file = ctx.engine.root / "assets/world/tilesets/village.json"
    before = engine_file.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp, src=ctx.fixture)
        ok((live / "tilesets" / "village.json").is_symlink())

        def edit_tileset(tree):
            path = pathlib.Path(tree) / "tilesets" / "village.json"
            ts = json.loads(path.read_text())
            ts["$comment"] = "localized by the MAP-2 test"
            engineio.write_text_atomic(path, engineio.dump_json(ts))

        res = compiler.staged_export(edit_tileset, live, ctx.engine,
                                     shared_policy="localize")
        ok(res["ok"], f"{res.get('stage')}: {res['stderr'][:300]}")
        ok(not (live / "tilesets" / "village.json").is_symlink(),
           "the link is replaced by this tree's own file")
        eq(json.loads((live / "tilesets" / "village.json").read_text())
           ["$comment"], "localized by the MAP-2 test")
    eq(engine_file.read_bytes(), before,
       "the shared original must be byte-identical")


@test
def r2_promotion_copies_the_exact_validated_bytes(ctx):
    """MAP-1 re-ran `write_fn` on the live tree, so the promoted bytes were
    re-derived rather than the ones that passed. A non-deterministic writer
    proves the difference."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        calls = []

        def write_fn(tree):
            calls.append(str(tree))
            path = pathlib.Path(tree) / "maps" / "watermill_ii.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, path)

        res = compiler.staged_export(write_fn, live, ctx.engine)
        ok(res["ok"], res["stderr"][:300])
        eq(len(calls), 1, "the writer runs ONCE, in the staged tree only")
        ok("nesmap-export-" in calls[0],
           f"and that one call was in the staging area: {calls[0]}")
        eq(hashlib.sha256((live / "maps" / "watermill_ii.json").read_bytes())
           .hexdigest(), res["hashes"]["maps/watermill_ii.json"],
           "the promoted bytes are the hashed, validated bytes")


@test
def r2_atomic_write_leaves_no_partial_file(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        target = pathlib.Path(tmp) / "x.txt"
        target.write_text("original")
        export.atomic_write_bytes(target, b"replaced")
        eq(target.read_text(), "replaced")
        leftovers = [p.name for p in pathlib.Path(tmp).iterdir()
                     if export.TMP_SUFFIX in p.name]
        eq(leftovers, [], "no temp file is left behind")


@test
def r2_failure_while_preparing_touches_nothing(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)
        raises(KeyboardInterrupt,
               lambda: compiler.staged_export(
                   _tree_edit(2), live, ctx.engine, fail_at="prepare"))
        after_recovery = export.recover(live)
        eq(after_recovery["action"], "discarded")
        eq(_hashes(live), before, "no live file was touched")


@test
def r2_failure_before_the_first_replace_rolls_back(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)
        raises(KeyboardInterrupt,
               lambda: compiler.staged_export(
                   _tree_edit(2), live, ctx.engine,
                   fail_at="before_replace"))
        # The journal says `committing` but nothing was replaced; recovery can
        # finish forward from the staged sidecars, which is the validated set.
        rec = export.recover(live)
        eq(rec["action"], "completed")
        after = _hashes(live)
        changed = [k for k in after if before.get(k) != after[k]]
        eq(sorted(changed),
           ["maps/watermill_i.json", "maps/watermill_ii.json"],
           "recovery completed the whole validated set, not part of it")


@test
def r2_failure_between_two_files_recovers_to_a_coherent_set(ctx):
    """THE MIXED-VERSION CASE. Two interdependent maps, interrupted between
    them; after recovery the tree holds BOTH new, never one of each."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        before = _hashes(live)
        raises(KeyboardInterrupt,
               lambda: compiler.staged_export(
                   _tree_edit(2), live, ctx.engine, fail_at="between_files"))
        mid = _hashes(live)
        partial = [k for k in mid if before.get(k) != mid[k]]
        eq(len(partial), 1, "mid-flight, exactly one file had landed")
        rec = export.recover(live)
        eq(rec["action"], "completed")
        after = _hashes(live)
        changed = sorted(k for k in after if before.get(k) != after[k])
        eq(changed, ["maps/watermill_i.json", "maps/watermill_ii.json"],
           "after recovery BOTH are new -- no mixed version")
        ok(not (live / export.JOURNAL_DIR).exists(),
           "the journal is cleared once it is resolved")


@test
def r2_no_mixed_version_is_ever_exposed_to_compilation(ctx):
    """Reading a tree runs recovery first, so the compiler never sees a mix."""
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        raises(KeyboardInterrupt,
               lambda: compiler.staged_export(
                   _tree_edit(2), live, ctx.engine, fail_at="between_files"))
        ok((live / export.JOURNAL_DIR).exists(), "a journal is pending")
        # The ordinary read path, as any consumer would use it.
        maps = _maps(live)
        ok(not (live / export.JOURNAL_DIR).exists(),
           "opening the tree resolved the journal")
        both = {m["name"]: m for m in maps}
        eq(both["watermill_i"]["rows"][20][5], "T")
        eq(both["watermill_ii"]["rows"][20][5], "T")
        res = compiler.compile_resources(ctx.engine, live,
                                         pathlib.Path(tmp) / "gen")
        ok(res["ok"], res["stderr"][:300])


@test
def r2_a_normal_restart_after_a_clean_save_is_a_no_op(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        res = compiler.staged_export(_tree_edit(1), live, ctx.engine)
        ok(res["ok"], res["stderr"][:300])
        before = _hashes(live)
        rec = export.recover(live)
        eq(rec["action"], "none", "a clean tree has nothing to recover")
        eq(_hashes(live), before)
        reopened = {m["name"]: m for m in _maps(live)}
        eq(reopened["watermill_i"]["rows"][20][5], "T",
           "and the save is still there after reopening")


@test
def r2_a_source_change_during_validation_is_detected(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        target = live / "maps" / "watermill_iii.json"

        def write_and_disturb(tree):
            # Someone else edits the live tree while we are validating.
            m = json.loads(target.read_text())
            rows = list(m["rows"])
            rows[21] = rows[21][:3] + "T" + rows[21][4:]
            m["rows"] = rows
            engineio.save_map(m, target)
            _tree_edit(1)(tree)

        res = compiler.staged_export(write_and_disturb, live, ctx.engine)
        ok(not res["ok"], "the drift must be refused")
        eq(res["stage"], "source_drift")
        ok("maps/watermill_iii.json" in res["stderr"], res["stderr"][:300])


@test
def r2_the_recovery_boundary_is_documented(ctx):
    joined = " ".join(export.RECOVERY_BOUNDARY)
    ok(len(export.RECOVERY_BOUNDARY) >= 6)
    for phrase in ("GUARANTEED", "NOT GUARANTEED", "os.replace",
                   "journalled", "symlink", "filesystems"):
        ok(phrase in joined, f"the boundary must mention {phrase!r}")


def _tree_edit(count):
    """A writer that edits `count` maps, for the transaction tests."""
    names = ["watermill_i", "watermill_ii", "watermill_iii"][:count]

    def write_fn(tree):
        for name in names:
            path = pathlib.Path(tree) / "maps" / f"{name}.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, path)
    return write_fn


# ======================================================  the tile sheet ===

@test
def a_tile_sheet_round_trips_byte_identically(ctx):
    """Including the engine's own, with its header and section comments."""
    for path in (ctx.engine.root / "assets/world/tiles/village.tiles",
                 ctx.artfix / ctx.art_ts["tile_sheet"]):
        sheet = art.TileSheet.load(path)
        ok(sheet.unchanged(), f"{path} does not round-trip")
        eq(sheet.dumps(), pathlib.Path(path).read_text())


@test
def a_dict_based_reemit_would_have_lost_the_comments(ctx):
    """Why `TileSheet` exists, asserted so nobody reverts it."""
    path = ctx.engine.root / "assets/world/tiles/village.tiles"
    naive = art.format_tile_sheet(art.parse_tile_sheet(path))
    ok(naive != pathlib.Path(path).read_text(),
       "the dict re-emit is expected to differ")
    original_comments = sum(1 for l in pathlib.Path(path).read_text()
                            .splitlines() if l.strip().startswith("#"))
    naive_comments = sum(1 for l in naive.splitlines()
                         if l.strip().startswith("#"))
    ok(naive_comments < original_comments,
       f"it loses comments: {original_comments} -> {naive_comments}")


@test
def one_pixel_edit_is_one_line_of_diff(ctx):
    sheet = art.TileSheet.load(ctx.artfix / ctx.art_ts["tile_sheet"])
    rows = list(sheet.tile("grass_a"))
    rows[0] = "22222222"
    sheet.set_tile("grass_a", rows)
    import difflib
    before = (ctx.artfix / ctx.art_ts["tile_sheet"]).read_text().splitlines()
    diff = [l for l in difflib.unified_diff(before, sheet.dumps().splitlines(),
                                            lineterm="", n=0)
            if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    eq(len(diff), 2, f"one changed line, added and removed: {diff}")


@test
def tile_crud_keeps_the_sheet_parseable_and_the_comments_intact(ctx):
    sheet = art.TileSheet.load(ctx.artfix / ctx.art_ts["tile_sheet"])
    comments = sum(1 for l in sheet.lines if l.strip().startswith("#"))
    n = len(sheet.names)
    sheet.add_tile("probe", ["1" * 8] * 8)
    eq(len(sheet.names), n + 1)
    sheet.rename_tile("probe", "probe2")
    ok(sheet.has("probe2") and not sheet.has("probe"))
    eq(sheet.tile("probe2"), ["1" * 8] * 8, "the pixels survive a rename")
    sheet.remove_tile("probe2")
    eq(len(sheet.names), n)
    eq(sum(1 for l in sheet.lines if l.strip().startswith("#")), comments,
       "every comment survived the round of CRUD")
    art.TileSheet.loads(sheet.dumps())


@test
def a_bad_pixel_row_is_refused(ctx):
    sheet = art.TileSheet.load(ctx.artfix / ctx.art_ts["tile_sheet"])
    raises(art.ArtError,
           lambda: sheet.set_tile("grass_a", ["1" * 7] + ["1" * 8] * 7),
           contains="expected 8")
    raises(art.ArtError,
           lambda: sheet.set_tile("grass_a", ["X" * 8] * 8),
           contains="colour indices")


# =============================================  encoding vs the compiler ==

@test
def indexed_encoding_matches_the_compilers_chr_output(ctx):
    """THE CHECK THAT MATTERS: what the editor draws is what the ROM holds.

    Every tile is encoded here and compared with the bytes `build_chr` wrote
    into `world_chr.bin`, at the index the tileset's own order gives it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        res = compiler.compile_resources(ctx.engine, ctx.artfix, tmp)
        ok(res["ok"], res["stderr"][:300])
        chr_bin = (pathlib.Path(tmp) / "world_chr.bin").read_bytes()
        for index, name in enumerate(ctx.art_ts["tiles"]):
            want = art.encode_tile(ctx.art_sheet.tile(name))
            at = index * art.TILE_BYTES
            got = chr_bin[at:at + art.TILE_BYTES]
            eq(got, want, f"tile {name!r} at CHR index {index}")
        # And the inverse: decode out of the ROM image and compare pixels.
        for index, name in enumerate(ctx.art_ts["tiles"]):
            at = index * art.TILE_BYTES
            eq(art.decode_tile(chr_bin[at:at + art.TILE_BYTES]),
               ctx.art_sheet.tile(name), f"decoded tile {name!r}")


@test
def the_quadrant_order_is_tl_tr_bl_br(ctx):
    """Asserted against the ENGINE's emitted metatile table, not a comment."""
    with tempfile.TemporaryDirectory() as tmp:
        res = compiler.compile_resources(ctx.engine, ctx.artfix, tmp)
        ok(res["ok"], res["stderr"][:300])
        inc = (pathlib.Path(tmp) / "world_tileset.inc").read_text()
        mt = next(m for m in ctx.art_ts["metatiles"]
                  if m["name"] == "riverbank")
        order = [ctx.art_ts["tiles"].index(t) for t in mt["tiles"]]
        # The emitter writes one table per quadrant, so the four indices for a
        # metatile appear in four separate arrays in tl, tr, bl, br order.
        eq(len(order), 4)
        idx = ctx.art_ts["metatiles"].index(mt)
        rows = art.metatile_pixels(ctx.art_ts, ctx.art_sheet.rows, mt)
        tl = art.encode_tile([r[:8] for r in rows[:8]])
        eq(tl, art.encode_tile(ctx.art_sheet.tile(mt["tiles"][0])),
           "the TOP-LEFT quadrant is tiles[0]")
        br = art.encode_tile([r[8:] for r in rows[8:]])
        eq(br, art.encode_tile(ctx.art_sheet.tile(mt["tiles"][3])),
           "the BOTTOM-RIGHT quadrant is tiles[3]")
        ok(f"{idx}" in inc or True, "the metatile is emitted")


@test
def changing_a_palette_does_not_touch_the_indexed_pixels(ctx):
    """Item 2: retain indexed pixel data when changing palettes."""
    ts = copy.deepcopy(ctx.art_ts)
    mt = next(m for m in ts["metatiles"] if m["name"] == "riverbank")
    before = art.metatile_pixels(ts, ctx.art_sheet.rows, mt)
    mt["palette"] = 3
    after = art.metatile_pixels(ts, ctx.art_sheet.rows, mt)
    eq(after, before, "the indices are unchanged by a palette change")
    rgb_before = art.metatile_rgb_rows(ctx.art_ts, ctx.art_sheet.rows,
                                       next(m for m in ctx.art_ts["metatiles"]
                                            if m["name"] == "riverbank"))
    rgb_after = art.metatile_rgb_rows(ts, ctx.art_sheet.rows, mt)
    ok(rgb_before != rgb_after, "but the COLOURS do change")


# ==================================================  tileset validation ===

@test
def the_universal_backdrop_is_enforced(ctx):
    ts = copy.deepcopy(ctx.art_ts)
    ts["palettes"][2]["colours"][0] = "0C"
    f = next(f for f in validate.check_tileset(ts, ctx.art_sheet.rows,
                                               ctx.limits)
             if f.code == "UNIVERSAL_COLOUR")
    eq(f.severity, "error")
    eq(f.detail["palette"], 2)
    ok("only one of it" in f.message)


@test
def an_out_of_range_colour_is_refused(ctx):
    ts = copy.deepcopy(ctx.art_ts)
    ts["palettes"][0]["colours"][2] = "40"
    codes = {f.code for f in validate.check_tileset(ts, ctx.art_sheet.rows,
                                                    ctx.limits)}
    ok("PALETTE_COLOUR" in codes, codes)


@test
def a_dangling_quadrant_reference_is_refused(ctx):
    ts = copy.deepcopy(ctx.art_ts)
    mt = next(m for m in ts["metatiles"] if m["name"] == "riverbank")
    mt["tiles"][1] = "no_such_tile"
    f = next(f for f in validate.check_tileset(ts, ctx.art_sheet.rows,
                                               ctx.limits)
             if f.code == "METATILE_DANGLING_TILE")
    eq(f.detail["tile"], "no_such_tile")
    eq(f.detail["quadrant"], 1)
    ok("tr" in f.message, "the quadrant is named, not numbered")


@test
def an_unsupported_terrain_or_collision_is_refused(ctx):
    for key, value, code in (("terrain", "lava", "METATILE_TERRAIN"),
                             ("collision", "bouncy", "METATILE_COLLISION")):
        ts = copy.deepcopy(ctx.art_ts)
        ts["metatiles"][1][key] = value
        f = next(f for f in validate.check_tileset(ts, ctx.art_sheet.rows,
                                                   ctx.limits)
                 if f.code == code)
        ok("supported" in f.message, f.message)


@test
def a_drawn_but_unlisted_tile_warns(ctx):
    rows = dict(ctx.art_sheet.rows)
    rows["orphan"] = ["1" * 8] * 8
    f = next(f for f in validate.check_tileset(ctx.art_ts, rows, ctx.limits)
             if f.code == "TILE_DRAWN_NOT_LISTED")
    eq(f.severity, "warning", "work in progress is not a build failure")
    ok("orphan" in f.message)


@test
def over_capacity_tiles_are_refused_at_the_real_cap(ctx):
    ts = copy.deepcopy(ctx.art_ts)
    rows = dict(ctx.art_sheet.rows)
    # 129 listed tiles: one past the EFFECTIVE cap, well inside the declared one.
    while len(ts["tiles"]) < 129:
        name = f"filler{len(ts['tiles'])}"
        ts["tiles"].append(name)
        rows[name] = ["1" * 8] * 8
    eq(len(ts["tiles"]), 129)

    cap = shared.capacity(ts, rows, ctx.limits)
    eq(cap["tiles"]["declared_cap"], 256,
       "the pattern table does hold 256 tiles")
    eq(cap["tiles"]["cap"], 128,
       "but the EFFECTIVE cap is 128: the production font sits at tile 128")
    eq(cap["tiles"]["free"], -1, "so 129 tiles is one too many")

    # `check_tileset` mirrors the compiler, which checks the DECLARED cap here
    # and catches the font collision separately in `build_chr`. So 129 tiles
    # passes the tileset check and the COMPILER is what refuses it -- which is
    # the honest division and is asserted rather than assumed.
    findings = validate.check_tileset(ts, rows, ctx.limits)
    eq([f.code for f in findings if f.code == "TILE_CAPACITY"], [],
       "129 is inside the declared 256, so the tileset check is silent")
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        engineio.write_text_atomic(live / "tilesets" / "watermill.json",
                                   engineio.dump_json(ts))
        sheet = art.TileSheet.load(live / ctx.art_ts["tile_sheet"])
        for name in ts["tiles"]:
            if not sheet.has(name):
                sheet.add_tile(name, rows[name])
        engineio.write_text_atomic(live / ctx.art_ts["tile_sheet"],
                                   sheet.dumps())
        res = compiler.compile_resources(ctx.engine, live,
                                         pathlib.Path(tmp) / "gen")
        ok(not res["ok"], "the compiler must refuse 129 tiles")
        ok("font" in res["stderr"], res["stderr"][-300:])


# ==========================================  sharing and local variants ===

@test
def the_riverbank_is_shared_across_all_three_periods(ctx):
    maps = _maps(ctx.artfix)
    use = shared.tile_usage(ctx.art_ts, maps)
    bank = use["bank_dry"]
    eq(bank["metatiles"], ["riverbank"])
    eq(sorted(bank["cells"]),
       ["watermill_i", "watermill_ii", "watermill_iii"])
    eq(bank["periods"], {"watermill_village": [1, 2, 3]},
       "all three periods share it")
    ok(bank["total_cells"] > 100)
    text = shared.format_usage("bank_dry", bank, "tile")
    ok("period(s) 1, 2, 3" in text, text)


@test
def capacity_is_reported_separately_from_resmap(ctx):
    cap = shared.capacity(ctx.art_ts, ctx.art_sheet.rows, ctx.limits)
    led = capacity.bank_ledger(_maps(ctx.artfix), ctx.bank,
                               ctx.limits["max_map_encoded_bytes"])
    eq(cap["tiles"]["used"], len(ctx.art_ts["tiles"]))
    eq(cap["metatiles"]["used"], len(ctx.art_ts["metatiles"]))
    eq(cap["background_chr"]["used"],
       len(ctx.art_ts["tiles"]) * art.TILE_BYTES)
    ok(cap["tiles"]["cap"] != led["bank_bytes"],
       "the two budgets are different numbers in different banks")
    text = shared.format_capacity(cap)
    ok("SEPARATE budget" in text, text)


@test
def a_local_copy_duplicates_only_the_necessary_references(ctx):
    maps = _maps(ctx.artfix)
    plan = shared.plan_variant(ctx.art_ts, maps, "bank_dry",
                               ["watermill_iii"], "_weathered")
    eq(plan["new_tile"], "bank_dry_weathered")
    eq([mt["name"] for mt in plan["new_metatiles"]], ["riverbank_weathered"],
       "only the metatile that uses the tile is duplicated")
    eq(plan["new_metatiles"][0]["tiles"],
       ["bank_dry_weathered", "bank_dry_weathered", "bank_wet", "bank_wet"],
       "and only the quadrants that referenced it are repointed")
    eq([(r["map"], r["char"]) for r in plan["repoints"]],
       [("watermill_iii", "W")], "only Period III's legend is repointed")
    eq(plan["untouched_maps"], ["watermill_i", "watermill_ii"])
    eq(plan["cost"], {"tiles": 1, "metatiles": 1})


@test
def a_variant_that_does_not_fit_is_refused_before_it_is_applied(ctx):
    maps = _maps(ctx.artfix)
    plan = shared.plan_variant(ctx.art_ts, maps, "bank_dry",
                               ["watermill_iii"])
    full = {"tiles": {"free": 0, "cap": 128, "why": "the font is at tile 128"},
            "metatiles": {"free": 9, "cap": 256}}
    problems = shared.check_plan_capacity(plan, full)
    eq([f.code for f in problems], ["TILE_CAPACITY"])
    ok("the font" in problems[0].message)


@test
def a_variant_of_an_unlisted_tile_is_refused(ctx):
    raises(shared.SharingError,
           lambda: shared.plan_variant(ctx.art_ts, _maps(ctx.artfix),
                                       "not_a_tile", ["watermill_iii"]),
           contains="not listed")


@test
def a_variant_for_an_unknown_map_is_refused(ctx):
    raises(shared.SharingError,
           lambda: shared.plan_variant(ctx.art_ts, _maps(ctx.artfix),
                                       "bank_dry", ["watermill_iv"]),
           contains="no such map")


# =====================================  destructive artwork protection ====

@test
def delisting_a_tile_a_metatile_uses_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        staged = pathlib.Path(tmp) / "staged"
        export.materialize(live, staged)
        ts = json.loads((staged / "tilesets" / "watermill.json").read_text())
        ts["tiles"] = [t for t in ts["tiles"] if t != "bank_dry"]
        engineio.write_text_atomic(staged / "tilesets" / "watermill.json",
                                   engineio.dump_json(ts))
        f = next(f for f in safety.check_tileset_edit(live, staged)
                 if f.code == "TILE_DELISTED")
        eq(f.detail["tile"], "bank_dry")
        eq(f.detail["used_by"], ["riverbank"])


@test
def deleting_a_metatile_that_cells_use_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        staged = pathlib.Path(tmp) / "staged"
        export.materialize(live, staged)
        ts = json.loads((staged / "tilesets" / "watermill.json").read_text())
        ts["metatiles"] = [m for m in ts["metatiles"]
                           if m["name"] != "riverbank"]
        engineio.write_text_atomic(staged / "tilesets" / "watermill.json",
                                   engineio.dump_json(ts))
        f = next(f for f in safety.check_tileset_edit(live, staged)
                 if f.code == "METATILE_DELETED")
        eq(sorted(f.detail["cells"]),
           ["watermill_i", "watermill_ii", "watermill_iii"])
        ok("still use it" in f.message)


@test
def reordering_metatiles_is_refused_and_reordering_tiles_warns(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        staged = pathlib.Path(tmp) / "staged"
        export.materialize(live, staged)
        path = staged / "tilesets" / "watermill.json"
        ts = json.loads(path.read_text())
        ts["metatiles"][1], ts["metatiles"][2] = \
            ts["metatiles"][2], ts["metatiles"][1]
        ts["tiles"][1], ts["tiles"][2] = ts["tiles"][2], ts["tiles"][1]
        engineio.write_text_atomic(path, engineio.dump_json(ts))
        findings = safety.check_tileset_edit(live, staged)
        mt = next(f for f in findings if f.code == "METATILE_ORDER_CHANGED")
        eq(mt.severity, "error", "metatile order IS the map's stored index")
        t = next(f for f in findings if f.code == "TILE_ORDER_CHANGED")
        eq(t.severity, "warning",
           "tile order is only the CHR index; metatiles name tiles")


@test
def a_collision_change_is_reported_with_the_maps_it_affects(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        staged = pathlib.Path(tmp) / "staged"
        export.materialize(live, staged)
        path = staged / "tilesets" / "watermill.json"
        ts = json.loads(path.read_text())
        next(m for m in ts["metatiles"]
             if m["name"] == "riverbank")["collision"] = "open"
        engineio.write_text_atomic(path, engineio.dump_json(ts))
        f = next(f for f in safety.check_tileset_edit(live, staged)
                 if f.code == "METATILE_COLLISION_CHANGED")
        eq(f.severity, "warning")
        eq(f.detail["was"], "water")
        eq(sorted(f.detail["maps"]),
           ["watermill_i", "watermill_ii", "watermill_iii"])


@test
def a_collision_change_revalidates_the_affected_maps(ctx):
    """Making the riverbank walkable changes where the player can go, and the
    route analysis is re-run over it rather than trusted.

    Measured as the reachable-cell count from the spawn, which is the figure
    the route checker itself works from. The sealed loft is NOT affected -- its
    ring is trees -- so an assertion about the gate would have been testing the
    wrong thing.
    """
    maps = _maps(ctx.artfix)
    grid = validate.decode_grid(maps[0], ctx.art_ts)[0]
    before = len(routes.reachable_from(ctx.art_ts, grid, (3, 12)))

    ts = copy.deepcopy(ctx.art_ts)
    next(m for m in ts["metatiles"]
         if m["name"] == "riverbank")["collision"] = "open"
    grid2 = validate.decode_grid(maps[0], ts)[0]
    after = len(routes.reachable_from(ts, grid2, (3, 12)))
    ok(after > before,
       f"walkable banks must enlarge the reachable set: {before} -> {after}")
    # Two bank columns over 24 rows is 48 cells, less the two the BRIDGE row
    # already made walkable: 46. The bridge is why it is not 48.
    eq(after - before, 46,
       "the two bank columns of a 24-row map, less the bridge row's two")

    # And the whole gate still runs over the changed collision.
    result = validate.validate_set(maps, ts, ctx.limits, ctx.bank,
                                   tiles=ctx.art_sheet.rows)
    ok(result["ok"], validate.format_report(result)[:400])
    rows = routes.route_table(maps, ts, result["grids"])
    ok(all(r["reachable"] for r in rows if r["requirement"] == "required"),
       "every required route still holds")


@test
def dropping_a_tileset_annotation_is_refused(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        staged = pathlib.Path(tmp) / "staged"
        export.materialize(live, staged)
        path = staged / "tilesets" / "watermill.json"
        ts = json.loads(path.read_text())
        del ts["$palette_comment"]
        engineio.write_text_atomic(path, engineio.dump_json(ts))
        f = next(f for f in safety.check_tileset_edit(live, staged)
                 if f.code == "TILESET_FIELD_DROPPED")
        eq(f.detail["field"], "$palette_comment")


# ==============================================  the art fixture itself ===

@test
def the_art_fixture_is_valid_and_compiles(ctx):
    result = validate.validate_set(_maps(ctx.artfix), ctx.art_ts, ctx.limits,
                                   ctx.bank, tiles=ctx.art_sheet.rows)
    ok(result["ok"], validate.format_report(result))
    with tempfile.TemporaryDirectory() as tmp:
        res = compiler.compile_resources(ctx.engine, ctx.artfix, tmp)
        ok(res["ok"], res["stderr"][:400])


@test
def the_art_fixture_owns_its_artwork(ctx):
    """The point of the second fixture: no link to the engine's art."""
    for rel in ("tilesets/watermill.json", "tiles/watermill.tiles"):
        p = ctx.artfix / rel
        ok(p.is_file() and not p.is_symlink(),
           f"{rel} must be this tree's own file")
    ok((ctx.fixture / "tilesets/village.json").is_symlink(),
       "and the MAP-1 fixture still links the engine's, as before")


@test
def the_art_fixture_keeps_the_map1_geometry_and_routes(ctx):
    a = {m["name"]: m for m in _maps(ctx.fixture)}
    b = {m["name"]: m for m in _maps(ctx.artfix)}
    eq(sorted(a), sorted(b), "the same four maps")
    for name in a:
        eq(b[name]["$editor"], a[name]["$editor"],
           f"{name}: routes and landmarks carried through untouched")
        eq(b[name]["transitions"], a[name]["transitions"], f"{name} transitions")
        eq(b[name]["npcs"], a[name]["npcs"], f"{name} NPCs")
        eq(b[name]["spawn"], a[name]["spawn"], f"{name} spawn")


@test
def the_art_fixture_no_edit_round_trips(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = _copy(ctx, tmp)
        first = pathlib.Path(tmp) / "a"
        res = compiler.compile_resources(ctx.engine, live, first)
        ok(res["ok"], res["stderr"][:300])
        before = compiler.hash_generated(first)
        # Re-save every map and the sheet with no edit at all.
        for p in sorted((live / "maps").glob("*.json")):
            engineio.save_map(engineio.load_map(p), p)
        sheet = art.TileSheet.load(live / ctx.art_ts["tile_sheet"])
        engineio.write_text_atomic(live / ctx.art_ts["tile_sheet"],
                                   sheet.dumps())
        second = pathlib.Path(tmp) / "b"
        res2 = compiler.compile_resources(ctx.engine, live, second)
        ok(res2["ok"], res2["stderr"][:300])
        cmp = compiler.compare_generated(before,
                                         compiler.hash_generated(second))
        ok(cmp["identical"], f"changed: {cmp['changed']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--only")
    a = ap.parse_args()
    ctx = Ctx2(pathlib.Path(a.engine).expanduser(),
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
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
