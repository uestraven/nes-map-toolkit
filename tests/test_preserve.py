#!/usr/bin/env python3
"""MAP-4-HQ-001 and HQ-002: the capacity limits, and not destroying anybody's work.

    python3 tests/test_preserve.py --engine build/engine-m2f6

TWO CORRECTIONS, ONE SUITE, because both are about the same failure of
imagination: a rule that was checked in the easy case and skipped in the hard
one.

HQ-001 -- the maximum legal map was computed from two constraints out of five.
A 61x128 map fits the 8,192-byte bank and is refused by the compiler for
exceeding the 8,000-byte PER-MAP budget, so "fits the cartridge" and "is a
legal map" are different questions and the toolkit was only asking the first.

HQ-002 -- the sample generators guarded with `if exists and stamp and not
force`, so a project with NO generator metadata skipped the comparison and was
deleted without being looked at. The protection was strongest for projects the
generator made and absent for projects it did not.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent
                       / "tools"))

import samples                                               # noqa: E402
from nesmap import (capacity, compiler, export,              # noqa: E402
                    project as project_mod, session as session_mod)
from test_toolkit import eq, ok, raises                      # noqa: E402

TESTS = []
ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "rules" / "watermill-starter.json"
PRESETS = ROOT / "rules" / "watermill-buildings.json"

#: Headquarters' own figures, reproduced here as the specification. They
#: exclude map-table entries and assume zero NPCs and transitions.
HQ_FIGURES = [
    ((255, 31), 7990, True),
    ((61, 128), 8087, False),
    ((60, 128), 7959, True),
]


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx:
    def __init__(self, engine_path):
        self.engine_path = engine_path
        self.engine = compiler.EngineRef.discover(engine_path)
        self.limits = self.engine.limits()
        self.bank = self.engine.bank_bytes()

    def session(self, tmp, name="project"):
        out = pathlib.Path(tmp) / name
        export.materialize(ROOT / "fixtures" / "watermill-art", out)
        s = session_mod.Session(out, self.engine,
                                draft_root=pathlib.Path(tmp) / "drafts")
        s.load_rules(RULES)
        s.load_presets(PRESETS)
        s.apply_provision()
        return s


# ============================================== HQ-001: the capacity limits

@test
def the_four_limits_all_come_from_the_engine(ctx):
    """NO HARD-CODED DIMENSION OR BUDGET anywhere in the answer."""
    g = project_mod.size_guidance(32, 24, ctx.limits, ctx.bank)
    eq(g["width_max"], ctx.limits["max_map_width_metatiles"],
       "the width maximum is the configured one")
    eq(g["height_max"], ctx.limits["max_map_height_metatiles"],
       "and so is the height maximum")
    eq(g["per_map_budget"], ctx.limits["max_map_encoded_bytes"],
       "and so is the per-map budget")
    # And the function must still answer when a limit is absent, rather than
    # raising -- a config without the key is a config, not a crash.
    bare = project_mod.size_guidance(32, 24, {
        "viewport_metatiles_x": 16, "viewport_metatiles_y": 15}, ctx.bank)
    ok(isinstance(bare["problems"], list), "a bare config still answers")


@test
def headquarters_figures_reproduce_exactly(ctx):
    """The three sizes HQ measured against engine 81436ee, to the byte."""
    for (w, h), want_bytes, want_ok in HQ_FIGURES:
        got = capacity.hypothetical(w, h, transitions=0, npcs=0)["total"]
        eq(got, want_bytes, f"{w}x{h} encodes to {want_bytes}")
        g = project_mod.size_guidance(w, h, ctx.limits, ctx.bank)
        eq(g["bytes"], want_bytes, f"{w}x{h} via size_guidance")
        eq(g["ok"], want_ok,
           f"{w}x{h} is {'valid' if want_ok else 'INVALID'}: "
           f"{g['problems']}")


@test
def a_map_that_fits_the_bank_but_not_the_per_map_limit_is_refused(ctx):
    """THE CASE THE OLD CODE MISSED, stated on its own because it is the bug.

    8,087 bytes is less than the 8,192-byte bank and more than the 8,000-byte
    per-map budget. Everything that answers "can I make this map?" has to say
    no, and say which limit.
    """
    w, h = 61, 128
    encoded = capacity.hypothetical(w, h)["total"]
    ok(encoded + 2 <= ctx.bank,
       f"{w}x{h} really does fit the bank ({encoded + 2} of {ctx.bank})")
    ok(encoded > ctx.limits["max_map_encoded_bytes"],
       f"and really does exceed the per-map budget ({encoded} > "
       f"{ctx.limits['max_map_encoded_bytes']})")

    g = project_mod.size_guidance(w, h, ctx.limits, ctx.bank)
    eq(g["ok"], False, "size_guidance refuses it")
    ok(any("per-map" in p or "one map may not exceed" in p
           for p in g["problems"]),
       f"and names the per-map limit: {g['problems']}")
    ok(not any("free in the bank" in p for p in g["problems"]),
       f"and does NOT blame the bank, which is not the problem: "
       f"{g['problems']}")


@test
def studio_will_not_create_a_map_the_compiler_would_refuse(ctx):
    """The product path, not just the arithmetic."""
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        names = set(s.by_name)
        raises(session_mod.SessionError,
               lambda: s.create_map("too_big", 61, 128),
               "one map may not exceed")
        eq(set(s.by_name), names, "and nothing was added")
        # The honest neighbour of that size IS allowed on its own merits --
        # it is only the bank, already holding four maps, that stops it here.
        g = project_mod.size_guidance(60, 128, ctx.limits, ctx.bank)
        eq(g["ok"], True, f"60x128 alone is legal: {g['problems']}")


@test
def the_largest_legal_width_and_height_are_what_hq_measured(ctx):
    """`biggest_that_fits`, the function that proposed 61x128."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "resp", ROOT / "tools" / "run_map4_responsiveness.py")
    resp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(resp)
    eq(resp.biggest_that_fits(ctx.limits, ctx.bank, by="width"), (255, 31),
       "the widest legal lone map")
    eq(resp.biggest_that_fits(ctx.limits, ctx.bank, by="height"), (60, 128),
       "the tallest legal lone map")
    for (w, h), _bytes, want_ok in HQ_FIGURES:
        got, _g = resp.legal(ctx.limits, ctx.bank, w, h)
        eq(got, want_ok, f"legal({w}x{h})")


@test
def a_255x128_map_cannot_exist_and_the_reason_is_recorded(ctx):
    encoded = capacity.hypothetical(255, 128)["total"]
    eq(encoded, 32919, "255x128 encodes to 32,919 bytes")
    ok(encoded > ctx.bank, "which is more than the whole bank")
    ok(encoded > ctx.limits["max_map_encoded_bytes"],
       "and more than the per-map budget")
    g = project_mod.size_guidance(255, 128, ctx.limits, ctx.bank)
    eq(g["ok"], False, "so it is refused")
    eq(len(g["problems"]), 2,
       f"for both reasons, not just the first: {g['problems']}")


@test
def a_map_studio_creates_actually_exports(ctx):
    """THE WHOLE POINT OF "CONFIRM THE FIXTURES PASS ACTUAL COMPILER
    VALIDATION": a new map used to save and then be unexportable.

    `project.new_map` omitted `palette`, which the validator requires. A
    project save has no gates, so nothing said so until Export was pressed --
    and the only test of a new map had checked that it SAVED. Found by putting
    the responsiveness fixtures through the real compiler, which is exactly
    what Headquarters asked for.
    """
    with tempfile.TemporaryDirectory() as tmp:
        s = ctx.session(tmp)
        out = s.create_map("north_field", 24, 20, terrain="grass")
        eq(out["ok"], True, json.dumps(out))
        record = s.doc.map
        ok(isinstance(record.get("palette"), int),
           f"the new map has a palette: {record.get('palette')!r}")
        fill = next(mt for mt in s.tileset["metatiles"]
                    if mt["name"] == "grass")
        eq(record["palette"], int(fill.get("palette", 0)),
           "and it is the fill terrain's own palette, not a guess")
        # A NEW MAP HAS NO START (MAP-4-R3), so the only thing standing
        # between it and an export is the one decision Studio refuses to make
        # for the designer.
        before = [str(f) for f in s.validate(force=True)["errors"]]
        eq(before, ["[ERROR SPAWN_MISSING] north_field: no spawn. A map must "
                    "declare \"spawn\": [x, y]"],
           f"the only complaint is the missing start: {before}")
        s.set_spawn([2, 2])
        eq([str(f) for f in s.validate(force=True)["errors"]], [],
           "and once a start is placed, nothing is left")
        done = s.export_playable()
        eq(done.get("ok"), True,
           f"and it EXPORTS: {'; '.join(done.get('errors') or [])}")


@test
def every_lone_map_fixture_the_measurement_uses_is_exportable(ctx):
    """The widest and tallest legal maps, through the actual three gates.

    Not the arithmetic -- the compiler. A responsiveness figure measured on a
    map the engine would refuse is a figure about nothing.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "resp", ROOT / "tools" / "run_map4_responsiveness.py")
    resp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(resp)
    wide = resp.biggest_that_fits(ctx.limits, ctx.bank, by="width")
    tall = resp.biggest_that_fits(ctx.limits, ctx.bank, by="height")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        for tag, (w, h) in (("wide", wide), ("tall", tall)):
            out = resp.lone_map_project(
                ROOT / "fixtures" / "watermill-art", tmp / tag,
                f"{tag}_plain", w, h)
            s = session_mod.Session(out, ctx.engine, draft_root=tmp / "d")
            s.load_rules(RULES)
            s.load_presets(PRESETS)
            s.apply_provision()
            s.open_map(f"{tag}_plain")
            eq([str(f) for f in s.validate(force=True)["errors"]], [],
               f"the {w}x{h} fixture validates")
            ok(s.doc.map.get("spawn"),
               "the measurement fixture carries a start, because it is put "
               "through the real compiler")
            done = s.export_playable()
            eq(done.get("ok"), True,
               f"the {w}x{h} fixture EXPORTS: "
               f"{'; '.join(done.get('errors') or [])}")


# ================================== HQ-002: not destroying the Executive's work

def _stamped_sample(root, stamp_name, extra_file=None):
    """A directory that looks exactly like a generator's own output."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "maps").mkdir(exist_ok=True)
    (root / "maps" / "one.json").write_text('{"name": "one"}\n')
    if extra_file:
        (root / extra_file).write_text("extra\n")

    def fp(r):
        return export.tree_hashes(r, skip=(export.JOURNAL_DIR, stamp_name))

    (root / stamp_name).write_text(json.dumps({"files": fp(root)}) + "\n")
    return fp


@test
def missing_generator_metadata_means_protected(ctx):
    """THE HOLE, stated as a test. No stamp used to mean "delete it"."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "someones-project"
        fp = _stamped_sample(root, ".stamp.json")
        (root / ".stamp.json").unlink()                 # metadata gone
        state = samples.inspect(root, ".stamp.json", fp)
        eq(state["protected"], True, "no metadata means protected")
        eq(samples.guard(root, ".stamp.json", fp, force=False), 3,
           "and the generator refuses")
        ok((root / "maps" / "one.json").is_file(),
           "with the work still on disk")


@test
def unreadable_or_incomplete_metadata_means_protected(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        for content, why in (("{ not json", "unreadable"),
                             ('{"files": {}}', "an empty file list"),
                             ('{"written_at": "x"}', "no file list at all")):
            root = pathlib.Path(tmp) / f"p-{abs(hash(content))}"
            fp = _stamped_sample(root, ".stamp.json")
            (root / ".stamp.json").write_text(content)
            eq(samples.inspect(root, ".stamp.json", fp)["protected"], True,
               f"{why} means protected")
            eq(samples.guard(root, ".stamp.json", fp, force=False), 3,
               f"and {why} is refused")
            ok((root / "maps" / "one.json").is_file(),
               f"with the work intact after {why}")


@test
def an_edited_sample_is_protected_and_an_untouched_one_is_not(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "sample"
        fp = _stamped_sample(root, ".stamp.json")
        eq(samples.inspect(root, ".stamp.json", fp)["protected"], False,
           "the generator's own unedited output is not protected")

        (root / "maps" / "one.json").write_text('{"name": "one", "edit": 1}\n')
        eq(samples.inspect(root, ".stamp.json", fp)["protected"], True,
           "an edited one is")
        eq(samples.guard(root, ".stamp.json", fp, force=False), 3, "refused")

        # A file ADDED to an unedited sample counts too -- a stamp a designer
        # dropped a note beside is not an untouched sample.
        root2 = pathlib.Path(tmp) / "sample2"
        fp2 = _stamped_sample(root2, ".stamp.json")
        (root2 / "NOTES.md").write_text("mine\n")
        eq(samples.inspect(root2, ".stamp.json", fp2)["protected"], True,
           "an added file counts as an edit")


@test
def force_moves_authored_work_aside_rather_than_deleting_it(ctx):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "sample"
        fp = _stamped_sample(root, ".stamp.json")
        (root / "maps" / "one.json").write_text('{"name": "one", "edit": 1}\n')
        eq(samples.guard(root, ".stamp.json", fp, force=True), 0,
           "--force clears the way")
        ok(not root.exists(), "the path is free for the generator")
        aside = sorted(pathlib.Path(tmp).glob("sample.replaced-*"))
        eq(len(aside), 1, "and the old tree was MOVED, not deleted")
        eq(json.loads((aside[0] / "maps" / "one.json").read_text())["edit"], 1,
           "with the edit still in it")

        # Nothing to lose: an unedited sample is simply removed.
        root2 = pathlib.Path(tmp) / "clean"
        fp2 = _stamped_sample(root2, ".stamp.json")
        eq(samples.guard(root2, ".stamp.json", fp2, force=True), 0, "cleared")
        eq(sorted(pathlib.Path(tmp).glob("clean.replaced-*")), [],
           "and no copy kept, because there was nothing authored to keep")


@test
def the_qualification_suite_names_no_review_path(ctx):
    """A STATIC AUDIT, so this cannot regress by somebody editing run_all.

    The suite must build its samples under build/. Any `review/...` string in
    a command it assembles is the defect HQ found, whatever guard sits
    downstream of it.
    """
    src = (ROOT / "tools" / "run_all.py").read_text()
    offenders = []
    for line in src.splitlines():
        if line.strip().startswith("#"):
            continue
        for m in re.finditer(r"[\"']((?:\./)?review/[^\"']*)[\"']", line):
            offenders.append(f"{m.group(1)} in: {line.strip()[:90]}")
    eq(offenders, [], "run_all.py names a review path")
    ok("QUALIFY" in src, "and it has a disposable sample root")
    ok("snapshot_review" in src and "verify_review" in src,
       "and it safeguards review projects around the whole run")


@test
def every_tool_that_clears_a_target_goes_through_the_guard(ctx):
    """The audit HQ asked for, enforced rather than asserted in prose.

    A tool whose destination is a path the user names, and which removes that
    destination, must route through `samples.guard`. Tools that only ever
    write under `build/` are exempt by construction and listed as such.
    """
    exempt = {
        # These compute their own work directory under build/ and never touch
        # a path the user can point at a project.
        "extract_engine.py", "run_map1_capacity.py", "run_map2_rom.py",
        "run_map2_r2.py", "run_map2_watermill.py", "run_map1_integration.py",
        "run_map3_acceptance.py", "run_map4r2_runtime.py",
        "run_map4_runtime.py", "run_map4_responsiveness.py",
        "run_map4r3_runtime.py", "run_map5_runtime.py",
        "run_map6_timing.py",
        "studio_shots.py", "studio_checks.py", "run_step5_period_edit.py",
        "gui_smoke.py", "gui_map2.py", "gui_map3.py", "browser.py",
        # The suite itself clears only its own build/ scratch directory, and
        # the test above proves it names no review path at all.
        "run_all.py",
    }
    unguarded = []
    for path in sorted((ROOT / "tools").glob("*.py")):
        src = path.read_text()
        if "rmtree" not in src and "shutil.move" not in src:
            continue
        if path.name in exempt or path.name == "samples.py":
            continue
        if "samples.guard" not in src:
            unguarded.append(path.name)
    eq(unguarded, [], "these clear a user-named target without the guard")


@test
def a_populated_review_project_survives_the_generators(ctx):
    """THE PROPERTY HQ ASKED TO SEE: byte-identical, with real edits in it.

    A review project is populated the way a designer would leave one -- an
    authored map change, a moved character, provisioned artwork, a stamp, an
    unfinished project save and a promoted playable export -- and then both
    generators are run exactly as `run_all.py` runs them. Nothing may differ.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        review = tmp / "review" / "watermill-review"
        s = ctx.session(tmp, name=str(review.relative_to(tmp)))
        s.open_map("watermill_i")

        # Representative user edits, through the real session.
        s.set_brush("#")
        s.stroke([[3, 16], [4, 16], [5, 16]])
        s.building_place("cottage", 4, 8, 5, 5)
        idx = next(n["index"] for n in s.npcs() if n["name"] == "carter")
        s.move_npc(idx, [6, 14])
        s.terrain_apply("river", [[22, 16], [22, 17], [22, 18]])
        s.save_project()
        exported = s.export_playable()
        ok(exported["ok"], f"the review project exports: {exported}")
        s.set_brush("#")
        s.stroke([[3, 17]])
        s.save_project()                       # unfinished work on top of it

        before = export.tree_hashes(review, skip=())
        ok(len(before) > 10, f"a populated project, {len(before)} files")
        ok(any(".nesmap-studio" in k for k in before),
           "including the editor's own project save")

        # Exactly what run_all does, including --force, but pointed at build/.
        qualify = tmp / "build" / "qualify"
        for tool, out in (("make_review_copy.py", "watermill-review"),
                          ("make_map4_sample.py", "watermill-map4")):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "tools" / tool),
                 "--engine", str(ctx.engine_path),
                 "--out", str(qualify / out), "--force"],
                capture_output=True, text=True, cwd=str(ROOT), timeout=900)
            ok(proc.returncode == 0,
               f"{tool} succeeded: {proc.stderr[-400:]}")
            ok((qualify / out / "maps").is_dir(),
               f"{tool} wrote to build/, where it was told to")

        after = export.tree_hashes(review, skip=())
        changed = sorted(set(before) ^ set(after)) + \
            sorted(k for k in before if k in after and before[k] != after[k])
        eq(changed, [], "the populated review project is BYTE-IDENTICAL")


@test
def a_review_project_with_no_metadata_at_all_is_left_alone(ctx):
    """Protected even when its generator metadata is missing entirely.

    This is the hand-made project, the one restored from a backup, the one
    whose dotfile a copy did not carry. Under the old guard it was the single
    case that got deleted without being examined.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        out = tmp / "review" / "watermill-map4"
        s = ctx.session(tmp, name=str(out.relative_to(tmp)))
        s.set_brush("#")
        s.stroke([[3, 16]])
        s.save_project()
        for stray in out.glob(".nesmap-*sample*.json"):
            stray.unlink()
        ok(not list(out.glob(".nesmap-map4-sample.json")),
           "no generator metadata")
        before = export.tree_hashes(out, skip=())

        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "make_map4_sample.py"),
             "--engine", str(ctx.engine_path), "--out", str(out)],
            capture_output=True, text=True, cwd=str(ROOT), timeout=900)
        ok(proc.returncode != 0, "the generator REFUSED")
        ok("no usable generator metadata" in (proc.stderr or ""),
           f"and said why: {proc.stderr[-300:]}")
        eq(export.tree_hashes(out, skip=()), before,
           "and the project is byte-identical")


@test
def the_review_safeguard_reports_a_change_when_there_is_one(ctx):
    """The suite's own guard must FAIL when something really does move.

    A check that can only pass is not a check. `verify_review` is exercised
    directly against a snapshot taken before a deliberate edit.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "runall", ROOT / "tools" / "run_all.py")
    runall = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runall)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        review = tmp / "review"
        (review / "p1" / "maps").mkdir(parents=True)
        (review / "p1" / "maps" / "a.json").write_text('{"a": 1}\n')
        # BOTH authored roots are guarded since MAP-4-R3: `review/` holds the
        # Executive's samples and `projects/` holds work made in Studio.
        runall.AUTHORED = (review,)
        before = runall.snapshot_review()
        eq(sorted(before), ["review/p1"], "it finds the project")
        eq(runall.verify_review(before)["returncode"], 0, "unchanged passes")

        (review / "p1" / "maps" / "a.json").write_text('{"a": 2}\n')
        bad = runall.verify_review(before)
        eq(bad["returncode"], 1, "a changed file FAILS")
        ok(any("differ" in p for p in bad["problems"]), str(bad["problems"]))

        shutil.rmtree(review / "p1")
        gone = runall.verify_review(before)
        eq(gone["returncode"], 1, "a removed project FAILS")
        ok(any("REMOVED" in p for p in gone["problems"]),
           str(gone["problems"]))
        ok(any("p1" in p for p in gone["problems"]),
           "and names which project: " + str(gone["problems"]))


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
