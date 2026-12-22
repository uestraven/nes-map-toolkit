#!/usr/bin/env python3
"""Reproduce the whole MAP-0 qualification, in order, from a clean checkout.

    python3 tools/run_all.py --engine ~/workplace/jrpg-engine

Every step prints the command it ran so the package's claims can be re-checked
one at a time. Steps that need something this host may not have -- cc65 for the
ROM, Docker for Mesen, a display for the editor -- are SKIPPED with the reason
stated, never silently passed.
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from nesmap import engineio, export                            # noqa: E402

#: WHERE QUALIFICATION PUTS ITS SAMPLES. Disposable, isolated, and not a path
#: anybody opens by hand. `review/` belongs to the Executive.
QUALIFY = ROOT / "build" / "qualify"

#: The user-facing directories this suite must leave alone. Snapshotted before
#: the first step and verified byte-identical after the last one, pass or fail.
#: `review/` holds the Executive's samples; `projects/` is where work created
#: in Studio lives, and an automated run has no business in either.
REVIEW = ROOT / "review"
AUTHORED = (ROOT / "review", ROOT / "projects")


def review_projects():
    """Every project directory under the authored roots, stamped or not."""
    out = []
    for base in AUTHORED:
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.is_dir() and (p / "maps").is_dir():
                out.append(p)
    return out


def snapshot_review():
    """What the Executive's projects are, before anything runs.

    EVERY FILE, INCLUDING THE EDITOR'S OWN. `tree_hashes` skips the journal and
    `.nesmap-studio` by default, which is right for comparing two exports and
    wrong here: an unfinished project save and a stamp are exactly the things a
    qualification run must not disturb.
    """
    out = {}
    for p in review_projects():
        out[f"{p.parent.name}/{p.name}"] = export.tree_hashes(p, skip=())
    return out


def verify_review(before):
    """Byte-identity, reported as a step so a change FAILS the run."""
    print(f"\n{'=' * 74}\nauthored projects: unchanged?")
    after = {}
    for p in review_projects():
        after[f"{p.parent.name}/{p.name}"] = export.tree_hashes(p, skip=())
    problems = []
    for name in sorted(set(before) | set(after)):
        if name not in after:
            problems.append(f"{name} was REMOVED")
            continue
        if name not in before:
            problems.append(f"{name} was CREATED by the suite")
            continue
        b, aft = before[name], after[name]
        changed = sorted(set(b) ^ set(aft)) + \
            sorted(k for k in b if k in aft and b[k] != aft[k])
        if changed:
            problems.append(f"{name}: {len(changed)} file(s) differ, "
                            f"first {changed[:5]}")
        else:
            print(f"  ok    {name}: {len(b)} file(s) byte-identical")
    for line in problems:
        print(f"  FAIL  {line}")
    return {"label": "authored projects left byte-identical",
            "returncode": 1 if problems else 0, "seconds": 0.0,
            "command": "(internal check)",
            "problems": problems,
            "projects": {k: len(v) for k, v in after.items()}}


def run(label, cmd, cwd=None, env=None, optional_reason=None):
    print(f"\n{'=' * 74}\n{label}\n  $ {' '.join(str(c) for c in cmd)}")
    start = time.time()
    proc = subprocess.run([str(c) for c in cmd], cwd=str(cwd or ROOT),
                          capture_output=True, text=True, env=env)
    secs = time.time() - start
    tail = (proc.stdout or "").rstrip().splitlines()
    for line in tail[-14:]:
        print(f"  {line}")
    if proc.returncode != 0:
        for line in (proc.stderr or "").rstrip().splitlines()[-10:]:
            print(f"  ! {line}")
    print(f"  -> exit {proc.returncode} in {secs:.1f}s")
    return {"label": label, "returncode": proc.returncode,
            "seconds": round(secs, 1),
            "command": " ".join(str(c) for c in cmd)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--skip-rom", action="store_true")
    ap.add_argument("--skip-mesen", action="store_true")
    ap.add_argument("--skip-gui", action="store_true",
                    help="the retained Tkinter prototype's checks")
    ap.add_argument("--skip-browser", action="store_true",
                    help="Studio's checks in a real desktop browser")
    a = ap.parse_args()
    engine = pathlib.Path(a.engine).expanduser().resolve()
    py = sys.executable
    steps = []
    QUALIFY.mkdir(parents=True, exist_ok=True)

    # BEFORE ANYTHING RUNS. The suite's job is to test the toolkit, not to
    # rearrange the Executive's desk; this records what is on it so the last
    # step can prove nothing moved.
    before_review = snapshot_review()
    print(f"safeguarding {len(before_review)} authored project(s): "
          f"{', '.join(sorted(before_review)) or '(none)'}")

    # EVEN IF A STEP RAISES. The safeguard below must run on the way out of
    # a crash as well as a clean finish -- a bogus --engine used to abort the
    # suite inside its own setup, before the verification, so the one run
    # that most needed the evidence produced none.
    try:

        steps.append(run("link the fixture against this engine checkout",
                         [py, "tools/link_fixture.py", "--engine", engine]))
        steps.append(run("regenerate the disposable fixture",
                         [py, "-I", "tools/make_watermill_fixture.py",
                          "--out", "fixtures/watermill"]))
        steps.append(run("step 1: inventory the engine, the limits and the ledger",
                         [py, "-m", "nesmap.cli", "--engine", engine, "inventory",
                          "--root", engine / "assets" / "world"]))
        steps.append(run("step 1: the fixture's own inventory",
                         [py, "-m", "nesmap.cli", "--engine", engine, "inventory",
                          "--root", "fixtures/watermill"]))

        # Step 2 writes, so it runs against a COPY of the authored game tree.
        import_test = ROOT / "build" / "import-test"
        shutil.rmtree(import_test, ignore_errors=True)
        import_test.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(engine / "assets" / "world", import_test, symlinks=True)
        steps.append(run("step 2: import, re-save and compare generated bytes",
                         [py, "-m", "nesmap.cli", "--engine", engine, "roundtrip",
                          "--root", import_test, "--out", "build/roundtrip",
                          "--write"]))

        steps.append(run("MAP-0 regression: the headless test suite",
                         [py, "tests/test_toolkit.py", "--engine", engine]))
        steps.append(run("MAP-1: routes, destructive edits, stale bases, capacity",
                         [py, "tests/test_map1.py", "--engine", engine]))
        steps.append(run("regenerate the MAP-2 art fixture",
                         [py, "-I", "tools/make_watermill_art.py",
                          "--out", "fixtures/watermill-art",
                          "--from", "fixtures/watermill"]))
        steps.append(run("link the art fixture's borrowed resources",
                         [py, "tools/link_fixture.py", "--engine", engine,
                          "--fixture", "fixtures/watermill-art",
                          "--only-shared"]))
        steps.append(run("MAP-2: R1, R2 and the artwork workflow",
                         [py, "tests/test_map2.py", "--engine", engine]))
        # QUALIFICATION WRITES TO build/, NEVER TO review/. Both generators used
        # to be invoked here with --force on their default paths, which are the
        # Executive's own review projects -- so every qualification run replaced
        # them. The samples the suite needs are disposable copies with the same
        # content, made under build/qualify/; review/ is snapshotted before any of
        # this starts and verified byte-identical at the end.
        steps.append(run("make the disposable review copy (build/, not review/)",
                         [py, "tools/make_review_copy.py", "--engine", engine,
                          "--out", str(QUALIFY / "watermill-review"), "--force"]))
        steps.append(run("MAP-3: linked directories, durability, gestures",
                         [py, "tests/test_map3.py", "--engine", engine]))
        steps.append(run("MAP-3 Rev 2: the Studio session and its HTTP boundary",
                         [py, "tests/test_studio.py", "--engine", engine]))
        steps.append(run("MAP-3-R1: the message catalog, grouping and warnings",
                         [py, "tests/test_diagnostics.py", "--engine", engine]))
        steps.append(run("MAP-4: terrain rules, buildings, stamps and pins",
                         [py, "tests/test_map4.py", "--engine", engine]))
        steps.append(run("MAP-4-R2: the project save, modes and characters",
                         [py, "tests/test_map4r2.py", "--engine", engine]))
        steps.append(run("MAP-4-HQ: the capacity limits and project preservation",
                         [py, "tests/test_preserve.py", "--engine", engine]))
        steps.append(run("MAP-4-R3: new projects, new maps and the start",
                         [py, "tests/test_map4r3.py", "--engine", engine]))
        steps.append(run("MAP-5: connections, doors, characters and plans",
                         [py, "tests/test_map5.py", "--engine", engine]))
        steps.append(run("MAP-5-R1: the playtest snapshot, starts and audio",
                         [py, "tests/test_map5r1.py", "--engine", engine]))
        steps.append(run("MAP-6: briefs, proposals, subsets and the "
                         "transaction",
                         [py, "tests/test_map6.py", "--engine", engine]))
        steps.append(run("MAP-6: planning and re-planning, measured",
                         [py, "tools/run_map6_timing.py",
                          "--engine", engine, "--repeats", "7"]))
        steps.append(run("MAP-4: regenerate the starter terrain rules",
                         [py, "tools/make_rules.py",
                          "--tileset",
                          "fixtures/watermill-art/tilesets/watermill.json",
                          "--out", "rules/watermill-starter.json"]))
        steps.append(run("MAP-4: build the disposable sample (build/, not review/)",
                         [py, "tools/make_map4_sample.py", "--engine", engine,
                          "--out", str(QUALIFY / "watermill-map4"), "--force"]))
        steps.append(run("MAP-2 R2: failure injection and recovery",
                         [py, "tools/run_map2_r2.py", "--engine", engine]))
        steps.append(run("MAP-2 item 3: the shared riverbank demonstration",
                         [py, "tools/run_map2_watermill.py", "--engine", engine]))
        steps.append(run("MAP-1 item 4: the declared-route table",
                         [py, "-m", "nesmap.cli", "--engine", engine, "validate",
                          "--root", "fixtures/watermill", "--routes", "--info"]))
        steps.append(run("step 4: Tiled against the custom editor",
                         [py, "tools/run_step4_editor_comparison.py",
                          "--engine", engine]))
        steps.append(run("step 5: move the bridge in Period II only",
                         [py, "tools/run_step5_period_edit.py",
                          "--engine", engine]))
        steps.append(run("step 6: the six required rejections",
                         [py, "tools/run_step6_rejections.py",
                          "--engine", engine]))
        steps.append(run("MAP-1 item 5: capacity boundaries against ld65",
                         [py, "tools/run_map1_capacity.py", "--engine", engine]
                         + ([] if (pathlib.Path.home()
                                   / ".local/cc65-2.19/bin/ca65").is_file()
                            else ["--no-link"])))
        steps.append(run("render every fixture map",
                         [py, "-m", "nesmap.cli", "--engine", engine, "render",
                          "--root", "fixtures/watermill", "--out",
                          "evidence/views", "--scale", "2"]))

        if a.skip_rom:
            print("\nSKIPPED: the ROM build (--skip-rom)")
        elif not (pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the ROM build -- cc65 2.19 was not found at "
                  "~/.local/cc65-2.19")
        else:
            steps.append(run(
                "step 7: build a ROM from the fixture",
                ["make", "world",
                 f"BUILD={ROOT}/build/rom", "WORLD_NAME=map0-watermill",
                 f"WORLD_ROOT={ROOT}/fixtures/watermill"],
                cwd=engine))

        if a.skip_mesen:
            print("\nSKIPPED: the Mesen qualification (--skip-mesen)")
        elif not shutil.which("docker"):
            print("\nSKIPPED: the Mesen qualification -- docker is not installed")
        elif not (ROOT / "build/rom/map0-watermill.nes").is_file():
            print("\nSKIPPED: the Mesen qualification -- no fixture ROM was built")
        else:
            steps.append(run(
                "step 7: walk the fixture under Mesen 2.1.1",
                [py, "-I", "tools/container/run.py",
                 "--script", ROOT / "harness" / "qualify_map0_watermill.lua",
                 "--mode", "authentic", "--symbols", "world",
                 "--rom", ROOT / "build/rom/map0-watermill.nes",
                 "--map", ROOT / "build/rom/map0-watermill.map",
                 "--dbg", ROOT / "build/rom/map0-watermill.dbg",
                 "--out", ROOT / "evidence/step7", "--name", "map0-watermill",
                 "--timeout", "300", "--keep-log"],
                cwd=engine))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-3 acceptance ROM (--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-3 acceptance ROM -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-3 acceptance: the edited ROM, graphics, traversal, "
                "collision and transitions",
                [py, "tools/run_map3_acceptance.py", "--engine", engine,
                 "--source", str(QUALIFY / "watermill-review")]))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-2 art ROM (--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-2 art ROM -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-2 item 4: the edited art ROM, verified from PPU data",
                [py, "tools/run_map2_rom.py", "--engine", engine]))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-4 runtime check (--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-4 runtime check -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-4 check F: a rule-shaped map walked in Mesen",
                [py, "tools/run_map4_runtime.py", "--engine", engine]))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-4-R2 runtime check (--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-4-R2 runtime check -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-4-R2 check F: the moved character, in Mesen",
                [py, "tools/run_map4r2_runtime.py", "--engine", engine]))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-4-R3 runtime check "
                  "(--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-4-R3 runtime check -- needs cc65 and "
                  "docker")
        else:
            steps.append(run(
                "MAP-4-R3 check B: the island and its chosen start, in Mesen",
                [py, "tools/run_map4r3_runtime.py", "--engine", engine]))

        if a.skip_mesen or a.skip_rom:
            print("\nSKIPPED: the MAP-5 round trip (--skip-mesen/--skip-rom)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-5 round trip -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-5: the village/house/interior round trip, in Mesen",
                [py, "tools/run_map5_runtime.py", "--engine", engine]))

        if a.skip_mesen:
            print("\nSKIPPED: the MAP-1 integration run (--skip-mesen)")
        elif not shutil.which("docker") or not (
                pathlib.Path.home() / ".local/cc65-2.19/bin/ca65").is_file():
            print("\nSKIPPED: the MAP-1 integration run -- needs cc65 and docker")
        else:
            steps.append(run(
                "MAP-1 item 6: an EDITED tree through the compiler, linker and "
                "Mesen",
                [py, "tools/run_map1_integration.py", "--engine", engine]))

        if a.skip_gui:
            print("\nSKIPPED: the editor smoke test (--skip-gui)")
        else:
            try:
                import tkinter                                      # noqa: F401
                has_tk = True
            except Exception:
                has_tk = False
            import os
            if not has_tk:
                print("\nSKIPPED: the editor smoke test -- this interpreter has no "
                      "Tk. See docs/MAP0_DECISION_PACKAGE.md section 7 for how it "
                      "was run under a container instead.")
            elif not os.environ.get("DISPLAY"):
                print("\nSKIPPED: the editor smoke test -- no DISPLAY. See "
                      "docs/MAP0_DECISION_PACKAGE.md section 7.")
            else:
                steps.append(run("step 7: drive the editor and capture it",
                                 [py, "tools/gui_smoke.py", "--engine", engine,
                                  "--root", "fixtures/watermill",
                                  "--out", "evidence/gui"]))
                steps.append(run("MAP-2: drive the editor for R1 and the art panel",
                                 [py, "tools/gui_map2.py", "--engine", engine,
                                  "--root", "fixtures/watermill-art",
                                  "--out", "evidence/map2/gui"]))
                steps.append(run("MAP-3: the acceptance walkthrough and gestures",
                                 [py, "tools/gui_map3.py", "--engine", engine,
                                  "--root", str(QUALIFY / "watermill-review"),
                                  "--out", "evidence/map3/gui"]))

        # MAP-3 Rev 2: a REAL desktop browser. Independent of the Tk steps above --
        # Studio needs neither Tk nor a display, so this runs headless wherever
        # Firefox is installed, including the hosts the Tk steps skip.
        firefox = shutil.which("firefox")
        if a.skip_browser:
            print("\nSKIPPED: the Studio browser checks (--skip-browser)")
        elif not firefox:
            print("\nSKIPPED: the Studio browser checks -- no firefox on PATH. "
                  "The session and HTTP tests above still cover the logic; what "
                  "is skipped is the front end being wired to it.")
        else:
            steps.append(run("MAP-3/R1/MAP-4/R2/R3/MAP-5/R1/MAP-6: checks A-X in "
                             "a real browser",
                             [py, "tools/studio_checks.py", "--engine", engine]))
            # THE SAMPLE'S OWN WALKTHROUGH, pressed key by key. A numbered
            # walkthrough is a promise about what a designer will see, and the
            # only way to keep it is to press the keys it names.
            steps.append(run("MAP-5-R1: the sample village's five-minute walk",
                             [py, "tools/run_map5r1_walkthrough.py",
                              "--engine", engine]))
            steps.append(run("MAP-5-R1: launch, transition and movement, "
                             "measured",
                             [py, "tools/run_map5r1_timing.py",
                              "--engine", engine, "--repeats", "12"]))
            # MAP-6's acceptance scenario, button by button, on its own
            # disposable sample.
            steps.append(run("MAP-6: the proposals walkthrough, on the sample",
                             [py, "tools/run_map6_walkthrough.py",
                              "--engine", engine]))
            # MEASURED, NOT FELT. Separate from the checks above because a check
            # wants a fixed scenario and a timing wants repetition, and one run
            # cannot serve both well.
            steps.append(run("MAP-4 check G: responsiveness, measured in the "
                             "browser",
                             [py, "tools/run_map4_responsiveness.py",
                              "--engine", engine, "--repeats", "12"]))

        # AFTER EVERYTHING, PASS OR FAIL. A suite that protected review projects
        # only on a successful run would protect them exactly when it did not
        # matter, so this is outside every conditional above.
    except BaseException as exc:                       # noqa: BLE001
        print(f"\n{'=' * 74}\nthe suite ABORTED: "
              f"{type(exc).__name__}: {exc}")
        steps.append({"label": f"the suite aborted: "
                               f"{type(exc).__name__}: {exc}",
                      "returncode": 1, "seconds": 0.0,
                      "command": "(aborted)"})

    integrity = verify_review(before_review)
    steps.append(integrity)

    print(f"\n{'=' * 74}\nsummary")
    failed = [s for s in steps if s["returncode"] != 0]
    # THE ARTIFACT RECORDS WHETHER THE RUN ITSELF PASSED, because the property
    # being evidenced is "review projects survive a qualification run" and a
    # FAILED run is the half of that nobody checks. Written here, after the
    # verdict is known, and on both paths.
    other = [s for s in failed if s is not integrity]
    (ROOT / "evidence").mkdir(parents=True, exist_ok=True)
    (ROOT / "evidence" / "review-integrity.json").write_text(
        engineio.dump_json({
            "qualification_result": "PASS" if not other else "FAIL",
            "failed_steps": [s["label"] for s in other],
            "before": {k: len(v) for k, v in before_review.items()},
            "after": integrity["projects"],
            "problems": integrity["problems"],
            "result": "IDENTICAL" if not integrity["problems"] else "CHANGED",
            "qualify_root": str(QUALIFY.relative_to(ROOT)),
            "note": ("Every file under review/, the editor's own project save "
                     "and stamps included, hashed before the first "
                     "qualification step and after the last one -- on a "
                     "failing run as well as a passing one."),
        }))
    for s in steps:
        print(f"  {'ok  ' if s['returncode'] == 0 else 'FAIL'}  "
              f"{s['seconds']:>6.1f}s  {s['label']}")
    print(f"\n{len(steps) - len(failed)} of {len(steps)} steps passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
