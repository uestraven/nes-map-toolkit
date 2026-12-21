#!/usr/bin/env python3
"""MAP-3 tests: the linked-directory save defect (MAP2-R1), platform durability
(D4), and the new editing gestures.

    python3 tests/test_map3.py --engine ~/workplace/jrpg-engine

Separate from the MAP-0, MAP-1 and MAP-2 suites, all retained, so "new checks"
stays a number anyone can read off.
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

from nesmap import (art, compiler, document, engineio, export, gestures,
                    periods, routes, validate)
from test_toolkit import eq, ok, raises                # noqa: E402
from test_map2 import Ctx2                             # noqa: E402

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


PASS_GATE = [("stub", lambda root: (True, ""))]
FAIL_GATE = [("stub", lambda root: (False, "the stub gate refuses"))]


# ================================= MAP2-R1: the linked-directory defect ===

def _bench(tmp, shape):
    """Headquarters' bench: a fixture, a sibling shared directory, a link.

    `shape` picks which of the four link shapes the assignment names.
    """
    fixture, sharedir = tmp / "fixture", tmp / "shared"
    fixture.mkdir()
    sharedir.mkdir()
    (sharedir / "tile").write_bytes(b"old")
    (sharedir / "sibling").write_bytes(b"keep me")
    if shape == "linked_parent":
        (fixture / "tiles").symlink_to(sharedir)
    elif shape == "linked_file":
        (fixture / "tiles").mkdir()
        (fixture / "tiles" / "tile").symlink_to(sharedir / "tile")
        (fixture / "tiles" / "sibling").write_bytes(b"keep me")
    elif shape == "nested":
        mid = tmp / "mid"
        mid.mkdir()
        (mid / "inner").symlink_to(sharedir)
        (fixture / "tiles").symlink_to(mid / "inner")
    elif shape == "ordinary":
        (fixture / "tiles").mkdir()
        (fixture / "tiles" / "tile").write_bytes(b"old")
        (fixture / "tiles" / "sibling").write_bytes(b"keep me")
    else:
        raise AssertionError(shape)
    return fixture, sharedir


def _write_new(tree):
    (pathlib.Path(tree) / "tiles" / "tile").write_bytes(b"new")


@test
def r1_localize_through_a_linked_parent_leaves_the_original_alone(ctx):
    """THE REPRODUCTION, AND THE FIX.

    At 2cdb5f2 this returned success, listed `tiles/tile` as shared, left the
    directory link in place and changed `shared/tile` to `new` -- because
    replacing a leaf beneath a linked parent still writes through the parent.
    """
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        res = export.stage_and_promote(_write_new, fixture, PASS_GATE,
                                       shared_policy="localize")
        ok(res["ok"], res["stderr"][:200])
        ok(res["promoted"])
        eq(res["shared"], ["tiles/tile"], "the shared path is still reported")
        eq(res["links"], ["tiles"], "and the LINK is named, not just the leaf")
        eq((sharedir / "tile").read_bytes(), b"old",
           "THE SHARED ORIGINAL MUST BE UNCHANGED")
        ok(not (fixture / "tiles").is_symlink(),
           "the directory link must be gone")
        eq((fixture / "tiles" / "tile").read_bytes(), b"new")
        eq((fixture / "tiles" / "sibling").read_bytes(), b"keep me",
           "every sibling of the edited file comes across")
        eq(sorted(p.name for p in fixture.iterdir()), ["tiles"],
           "no staging or aside leftovers")


@test
def r1_every_link_shape_is_handled(ctx):
    for shape in ("linked_parent", "linked_file", "nested", "ordinary"):
        with tempfile.TemporaryDirectory() as tmp:
            fixture, sharedir = _bench(pathlib.Path(tmp), shape)
            res = export.stage_and_promote(_write_new, fixture, PASS_GATE,
                                           shared_policy="localize")
            ok(res["ok"], f"{shape}: {res['stderr'][:200]}")
            eq((sharedir / "tile").read_bytes(),
               b"old" if shape != "ordinary" else b"old",
               f"{shape}: the shared original is unchanged")
            eq((fixture / "tiles" / "tile").read_bytes(), b"new",
               f"{shape}: the local file holds the new bytes")
            eq((fixture / "tiles" / "sibling").read_bytes(), b"keep me",
               f"{shape}: siblings intact")
            links = [str(p.relative_to(fixture))
                     for p in fixture.rglob("*") if p.is_symlink()]
            eq(links, [], f"{shape}: no symlink is left in the tree")
            if shape == "ordinary":
                eq(res["shared"], [],
                   "an ordinary directory is not shared at all")


@test
def r1_the_default_policy_still_refuses_before_any_write(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        res = export.stage_and_promote(_write_new, fixture, PASS_GATE)
        ok(not res["ok"])
        eq(res["stage"], "shared")
        ok("tiles" in res["stderr"])
        eq((sharedir / "tile").read_bytes(), b"old")
        ok((fixture / "tiles").is_symlink(), "the link is untouched")


@test
def r1_a_refused_gate_leaves_the_link_and_the_original_alone(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        res = export.stage_and_promote(_write_new, fixture, FAIL_GATE,
                                       shared_policy="localize")
        ok(not res["ok"])
        eq(res["stage"], "stub", "attributed to the gate that refused")
        eq((sharedir / "tile").read_bytes(), b"old")
        ok((fixture / "tiles").is_symlink(),
           "localization must not happen before the gates pass")


@test
def r1_an_interrupted_localized_promotion_recovers(ctx):
    """Interrupted AFTER the link was localized, BEFORE the bytes landed."""
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        raises(KeyboardInterrupt,
               lambda: export.stage_and_promote(
                   _write_new, fixture, PASS_GATE, shared_policy="localize",
                   fail_at="before_replace"))
        eq((sharedir / "tile").read_bytes(), b"old",
           "the shared original is unchanged mid-flight")
        rec = export.recover(fixture)
        eq(rec["action"], "completed")
        eq((sharedir / "tile").read_bytes(), b"old",
           "AND unchanged after recovery")
        eq((fixture / "tiles" / "tile").read_bytes(), b"new")
        eq((fixture / "tiles" / "sibling").read_bytes(), b"keep me")


@test
def r1_an_unknown_policy_is_rejected_rather_than_defaulted(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        raises(export.ExportError,
               lambda: export.stage_and_promote(
                   _write_new, fixture, PASS_GATE,
                   shared_policy="localise"),       # a plausible misspelling
               contains="unknown shared_policy")
        eq((sharedir / "tile").read_bytes(), b"old")


@test
def r1_cross_tree_follow_is_disabled_unless_asked_for(ctx):
    """D9 stays open, so the review build must not be able to reach it."""
    with tempfile.TemporaryDirectory() as tmp:
        fixture, sharedir = _bench(pathlib.Path(tmp), "linked_parent")
        res = export.stage_and_promote(_write_new, fixture, PASS_GATE,
                                       shared_policy="follow")
        ok(not res["ok"], "follow alone must not write")
        eq(res["stage"], "shared")
        ok("not be recoverable" in res["stderr"], res["stderr"][:200])
        eq((sharedir / "tile").read_bytes(), b"old")

        res2 = export.stage_and_promote(_write_new, fixture, PASS_GATE,
                                        shared_policy="follow",
                                        allow_cross_tree_follow=True)
        ok(res2["ok"], res2["stderr"][:200])
        eq((sharedir / "tile").read_bytes(), b"new",
           "enabled deliberately, it does write through")
        ok(res2["cross_tree_writes"], "and says which files it reached")


@test
def r1_a_shared_asset_outside_the_work_tree_is_preserved(ctx):
    """The real fixture: the MAP-1 tree links the ENGINE's own tileset."""
    engine_file = ctx.engine.root / "assets/world/tilesets/village.json"
    before = hashlib.sha256(engine_file.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.fixture, live, symlinks=True)

        def edit(tree):
            path = pathlib.Path(tree) / "tilesets" / "village.json"
            ts = json.loads(path.read_text())
            ts["$map3_probe"] = "must never reach the engine checkout"
            engineio.write_text_atomic(path, engineio.dump_json(ts))

        refused = compiler.staged_export(edit, live, ctx.engine)
        eq(refused["stage"], "shared")
        localized = compiler.staged_export(edit, live, ctx.engine,
                                           shared_policy="localize")
        ok(localized["ok"], localized["stderr"][:300])
        ok(not (live / "tilesets" / "village.json").is_symlink())
        # The battle DIRECTORY is still a link, and was not touched.
        ok((live / "battle").is_symlink(),
           "an untouched link is left exactly as it was")
    eq(hashlib.sha256(engine_file.read_bytes()).hexdigest(), before,
       "THE ENGINE'S OWN TILESET MUST BE BYTE-IDENTICAL")


@test
def r1_additions_are_detected_as_well_as_changes_and_removals(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.artfix, live, symlinks=True)

        def add_and_change(tree):
            tree = pathlib.Path(tree)
            m = json.loads((tree / "maps" / "watermill_ii.json").read_text())
            rows = list(m["rows"])
            rows[20] = rows[20][:5] + "T" + rows[20][6:]
            m["rows"] = rows
            engineio.save_map(m, tree / "maps" / "watermill_ii.json")
            (tree / "notes.txt").write_text("an added file\n")

        res = compiler.staged_export(add_and_change, live, ctx.engine)
        ok(res["ok"], res["stderr"][:300])
        eq(res["added"], ["notes.txt"], "the addition is reported as added")
        eq(res["modified"], ["maps/watermill_ii.json"],
           "and the edit as modified")
        eq(res["removed"], [])
        ok((live / "notes.txt").is_file(), "the addition was promoted")

        def remove_one(tree):
            (pathlib.Path(tree) / "notes.txt").unlink()

        res2 = compiler.staged_export(remove_one, live, ctx.engine)
        ok(not res2["ok"], "a removal is refused rather than performed")
        eq(res2["stage"], "staging")
        eq(res2["removed"], ["notes.txt"])
        ok((live / "notes.txt").is_file(), "and the file is still there")


@test
def r1_an_unreachable_route_still_leaves_every_live_resource_intact(ctx):
    """The MAP-2 guarantee, re-asserted on the MAP-3 export path."""
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.artfix, live, symlinks=True)
        before = export.tree_hashes(live)

        def strand(tree):
            path = pathlib.Path(tree) / "maps" / "watermill_i.json"
            m = json.loads(path.read_text())
            rows = list(m["rows"])
            rows[12] = rows[12][:14] + "W~~W" + rows[12][18:]
            m["rows"] = rows
            engineio.save_map(m, path)

        res = compiler.staged_export(strand, live, ctx.engine)
        ok(not res["ok"])
        eq(res["stage"], "validation")
        ok("ROUTE_UNREACHABLE" in res["stderr"])
        eq(export.tree_hashes(live), before, "every live hash unchanged")


# ============================================= D4: platform durability ====

@test
def d4_directory_fsync_is_optional_and_reported(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        target = pathlib.Path(tmp) / "x.bin"
        target.write_bytes(b"old")
        report = export.atomic_write_bytes(target, b"new")
        eq(target.read_bytes(), b"new")
        eq(report["file_fsynced"], True, "the file is always fsynced")
        eq(report["dir_fsynced"], export.CAN_FSYNC_DIR,
           "the directory is fsynced only where the platform allows it")
        ok("GUARANTEED" in " ".join(export.RECOVERY_BOUNDARY))


@test
def d4_a_platform_without_o_directory_still_writes_atomically(ctx):
    """Windows has no `os.O_DIRECTORY`. Simulated by removing it.

    MAP-2 called `os.open(..., os.O_DIRECTORY)` unconditionally, so on Windows
    every single write would have raised AttributeError AFTER the replace had
    already happened -- the data would have landed and the editor would have
    reported a failure.
    """
    saved = getattr(os, "O_DIRECTORY", None)
    had = hasattr(os, "O_DIRECTORY")
    try:
        if had:
            del os.O_DIRECTORY
        import importlib
        importlib.reload(export)
        eq(export.CAN_FSYNC_DIR, False, "the flag is gone")
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "x.bin"
            target.write_bytes(b"old")
            report = export.atomic_write_bytes(target, b"new")
            eq(target.read_bytes(), b"new",
               "the write still lands, atomically")
            eq(report["dir_fsynced"], False)
            eq(report["file_fsynced"], True)
            ok("cannot fsync a directory" in export.durability_note())
            ok("still ATOMIC" in export.durability_note(),
               "and the note says what IS still guaranteed")
            # A whole promotion still works without it.
            fixture = pathlib.Path(tmp) / "fixture"
            fixture.mkdir()
            (fixture / "maps").mkdir()
            (fixture / "maps" / "a.json").write_text("{}\n")
            res = export.stage_and_promote(
                lambda t: (pathlib.Path(t) / "maps" / "a.json")
                .write_text('{"x": 1}\n'), fixture, PASS_GATE)
            ok(res["ok"], res["stderr"][:200])
            eq(json.loads((fixture / "maps" / "a.json").read_text()),
               {"x": 1})
    finally:
        if had:
            os.O_DIRECTORY = saved
        import importlib
        importlib.reload(export)
        eq(export.CAN_FSYNC_DIR, had, "the module is restored for later tests")


@test
def d4_a_failure_before_the_replace_is_distinguished_from_one_after(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        target = pathlib.Path(tmp) / "sub" / "x.bin"
        target.parent.mkdir()
        target.write_bytes(b"old")
        # A directory in the way of the temp file's rename target: the replace
        # itself fails, AFTER the bytes were written to the temp file.
        blocker = pathlib.Path(tmp) / "sub" / "blocked"
        blocker.mkdir()
        exc = raises(export.WriteFailure,
                     lambda: export.atomic_write_bytes(blocker, b"new"))
        eq(exc.after_replace, False,
           "a replace that never happened is a PRE-replacement failure")
        eq(sorted(p.name for p in blocker.iterdir()), [],
           "and nothing was left inside")
        eq(target.read_bytes(), b"old", "the real target is untouched")

        link = pathlib.Path(tmp) / "sub" / "link.bin"
        link.symlink_to(target)
        exc2 = raises(export.WriteFailure,
                      lambda: export.atomic_write_bytes(link, b"new"),
                      contains="symlink")
        eq(exc2.after_replace, False)
        eq(target.read_bytes(), b"old")


@test
def d4_an_injected_interruption_during_a_promotion_still_recovers(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(ctx.artfix, live, symlinks=True)
        before = export.tree_hashes(live)

        def edit_two(tree):
            for name in ("watermill_i", "watermill_ii"):
                path = pathlib.Path(tree) / "maps" / f"{name}.json"
                m = json.loads(path.read_text())
                rows = list(m["rows"])
                rows[20] = rows[20][:5] + "T" + rows[20][6:]
                m["rows"] = rows
                engineio.save_map(m, path)

        raises(KeyboardInterrupt,
               lambda: compiler.staged_export(edit_two, live, ctx.engine,
                                              fail_at="between_files"))
        maps = {m["name"]: m for m in engineio.resource_root_maps(live)}
        eq(maps["watermill_i"]["rows"][20][5], "T")
        eq(maps["watermill_ii"]["rows"][20][5], "T",
           "recovery completed the whole set")
        after = export.tree_hashes(live)
        eq(sorted(k for k in after if before.get(k) != after[k]),
           ["maps/watermill_i.json", "maps/watermill_ii.json"])


# ====================================================== editing gestures ==

@test
def the_tile_fill_is_seeded_at_the_clicked_pixel(ctx):
    """D10. MAP-2's fill flooded from (0,0) unconditionally."""
    rows = ["...11...", "..1111..", ".111111.", "11111111",
            "11111111", ".111111.", "..1111..", "...11..."]
    corner = gestures.flood(rows, 0, 0)
    middle = gestures.flood(rows, 4, 4)
    eq(len(corner), 6, "the top-left corner is its own little region")
    eq(len(middle), 40, "the diamond is forty pixels")
    ok((0, 0) not in middle, "and the two do not overlap")
    eq(gestures.flood(rows, 99, 99), [],
       "a seed outside the grid returns nothing rather than raising")


@test
def a_pencil_stroke_has_no_gaps(ctx):
    cells = gestures.line(0, 0, 9, 4)
    eq(cells[0], (0, 0))
    eq(cells[-1], (9, 4))
    for (ax, ay), (bx, by) in zip(cells, cells[1:]):
        ok(abs(ax - bx) <= 1 and abs(ay - by) <= 1,
           f"a gap between {(ax, ay)} and {(bx, by)}")


@test
def a_rectangle_is_clamped_and_works_in_any_drag_direction(ctx):
    a = gestures.rectangle(2, 2, 5, 4, 10, 10)
    b = gestures.rectangle(5, 4, 2, 2, 10, 10)
    eq(sorted(a), sorted(b), "either drag direction gives the same rectangle")
    eq(len(a), 4 * 3)
    clamped = gestures.rectangle(8, 8, 50, 50, 10, 10)
    ok(all(gestures.in_bounds(10, 10, x, y) for x, y in clamped),
       "a drag off the edge is clamped, not refused")
    eq(len(clamped), 4)
    outline = gestures.rectangle(0, 0, 3, 3, 10, 10, filled=False)
    eq(len(outline), 12, "a 4x4 outline is twelve cells, not sixteen")


@test
def copy_and_paste_clip_at_the_boundary_and_say_so(ctx):
    rows = ["abcd", "efgh", "ijkl", "mnop"]
    clip = gestures.copy_region(rows, 1, 1, 2, 2, 4, 4, "probe")
    eq(clip.width, 2)
    eq(clip.height, 2)
    eq(clip.cells, [["f", "g"], ["j", "k"]])
    inside = gestures.paste_cells(clip, 0, 0, 4, 4)
    eq(inside["clipped"], 0)
    eq(len(inside["cells"]), 4)
    over = gestures.paste_cells(clip, 3, 3, 4, 4)
    eq(over["clipped"], 3, "three of the four cells fall outside")
    eq(over["overhang"], (1, 1))
    eq(over["cells"], [(3, 3, "f")])
    eq(gestures.apply_rows(rows, over["cells"])[3], "mnof")


@test
def coordinates_are_right_when_zoomed_and_scrolled(ctx):
    """The pair of mistakes a screen-pixel calculation makes."""
    # Canvas coordinates already include the scroll offset: that is what
    # `Canvas.canvasx` returns, so a scrolled view needs no extra arithmetic.
    for zoom, cell_px in ((1, 16), (2, 32), (4, 64)):
        eq(gestures.cell_from_canvas(0, 0, cell_px), (0, 0), f"{zoom}x origin")
        eq(gestures.cell_from_canvas(cell_px * 3 + 1, cell_px * 2 + 1,
                                     cell_px), (3, 2), f"{zoom}x interior")
        eq(gestures.cell_from_canvas(cell_px * 3 - 1, cell_px * 2 - 1,
                                     cell_px), (2, 1), f"{zoom}x boundary")
        eq(gestures.canvas_from_cell(3, 2, cell_px),
           (cell_px * 3, cell_px * 2), f"{zoom}x inverse")
    # Scrolled 100 cells right at 2x: the canvas coordinate is large, and the
    # cell is still derived from it alone.
    eq(gestures.cell_from_canvas(100 * 32 + 5, 7, 32), (100, 0))
    eq(gestures.cell_from_canvas(-1, -1, 32), (-1, -1),
       "above or left of the map reads as outside, not as cell 0")


@test
def one_gesture_is_one_undo_step_on_the_shared_timeline(ctx):
    maps = {m["name"]: m for m in engineio.resource_root_maps(ctx.artfix)}
    history = document.History()
    doc = document.MapDocument(copy.deepcopy(maps["watermill_ii"]),
                               ctx.art_ts, history=history)
    start = doc.revision
    cells = gestures.rectangle(2, 18, 6, 21, doc.width, doc.height)
    eq(len(cells), 20, "a 5x4 rectangle is twenty cells")
    # `paint_many` returns how many CHANGED, which is not the same as how many
    # were painted: Period II already has a tree at (2,21) inside this box.
    already = sum(1 for x, y in cells if doc.char_at(x, y) == "T")
    eq(doc.paint_many([(x, y, "T") for x, y in cells]), 20 - already)
    eq(len(history.entries()), 1, "and it is ONE history entry regardless")
    history.undo()
    eq(doc.revision, start, "and one undo takes all twenty back")
    history.redo()
    ok(doc.revision != start)


@test
def art_and_map_edits_share_one_timeline(ctx):
    """MAP-3: undo consistency across art and map edits."""
    from nesmap.artpanel import ArtEdit
    maps = {m["name"]: m for m in engineio.resource_root_maps(ctx.artfix)}
    history = document.History()
    doc = document.MapDocument(copy.deepcopy(maps["watermill_ii"]),
                               ctx.art_ts, history=history)
    sheet = art.TileSheet.load(ctx.artfix / ctx.art_ts["tile_sheet"])

    doc.paint(5, 20, "T")                                   # a MAP edit
    before = list(sheet.tile("grass_a"))
    after = ["2" * 8] + before[1:]
    history.push(ArtEdit("paint grass_a",                   # an ART edit
                         lambda: sheet.set_tile("grass_a", after),
                         lambda: sheet.set_tile("grass_a", before)))
    eq(len(history.entries()), 2)
    eq(sheet.tile("grass_a")[0], "2" * 8)

    history.undo()
    eq(sheet.tile("grass_a"), before, "undo takes back the ART edit first")
    eq(doc.char_at(5, 20), "T", "and leaves the map edit alone")
    history.undo()
    ok(doc.char_at(5, 20) != "T", "the next undo takes back the MAP edit")
    history.redo()
    history.redo()
    eq(doc.char_at(5, 20), "T")
    eq(sheet.tile("grass_a")[0], "2" * 8,
       "redo replays them in the same order")


@test
def the_history_notifies_listeners(ctx):
    history = document.History()
    seen = []
    history.listen(lambda: seen.append(len(history.entries())))
    history.push(document.Edit("probe", "probe", lambda: None, lambda: None))
    history.undo()
    history.redo()
    history.clear()
    eq(seen, [1, 0, 1, 0], "every transition notifies exactly once")


# ====================================================== the review copy ===

@test
def the_review_copy_contains_no_symlink_at_all(ctx):
    review = ctx.toolkit / "review" / "watermill-review"
    if not (review / "maps").is_dir():
        raise AssertionError("no review copy; run tools/make_review_copy.py")
    links = [str(p.relative_to(review)) for p in review.rglob("*")
             if p.is_symlink()]
    eq(links, [], "an independent copy has nothing pointing out of it")
    ok((review / "README-REVIEW-COPY.md").is_file(), "and it is labelled")
    ok((review / "battle").is_dir() and not (review / "battle").is_symlink(),
       "the battle resources are its own directory, not a link")


@test
def the_review_copy_is_valid_and_compiles(ctx):
    review = ctx.toolkit / "review" / "watermill-review"
    ts = engineio.load_tileset(engineio.resource_root_tileset(review))
    sheet = art.TileSheet.load(review / ts["tile_sheet"])
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(review)]
    result = validate.validate_set(maps, ts, ctx.limits, ctx.bank,
                                   tiles=sheet.rows)
    ok(result["ok"], validate.format_report(result))
    with tempfile.TemporaryDirectory() as tmp:
        res = compiler.compile_resources(ctx.engine, review, tmp)
        ok(res["ok"], res["stderr"][:300])


@test
def a_save_in_the_review_copy_cannot_reach_the_engine(ctx):
    """The point of materializing it: no accepted dialog can get out."""
    engine_files = export.tree_hashes(ctx.engine.root / "assets" / "world")
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "review"
        shutil.copytree(ctx.toolkit / "review" / "watermill-review", live,
                        symlinks=True)

        def edit_everything(tree):
            tree = pathlib.Path(tree)
            ts_path = engineio.resource_root_tileset(tree)
            ts = json.loads(pathlib.Path(ts_path).read_text())
            ts["$probe"] = "map3"
            engineio.write_text_atomic(ts_path, engineio.dump_json(ts))
            sheet = art.TileSheet.load(tree / ts["tile_sheet"])
            rows = list(sheet.tile("grass_a"))
            rows[0] = "2" * 8
            sheet.set_tile("grass_a", rows)
            engineio.write_text_atomic(tree / ts["tile_sheet"], sheet.dumps())

        res = compiler.staged_export(edit_everything, live, ctx.engine,
                                     shared_policy="localize")
        ok(res["ok"], res["stderr"][:300])
        eq(res["shared"], [], "nothing in the review copy is shared at all")
    eq(export.tree_hashes(ctx.engine.root / "assets" / "world"), engine_files,
       "the engine's authored resources are byte-identical")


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
