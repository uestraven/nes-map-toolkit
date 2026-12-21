#!/usr/bin/env python3
"""MAP-2 R2 evidence: failure injection, interruption and recovery, narrated.

`tests/test_map2.py` asserts all of this; this script SHOWS it, because "the
live tree was coherent after an interruption" is a claim a reader should be
able to watch rather than take on a test name.

Each case injects a real failure at a named point in the promotion, then
reports what is on disk before recovery, what recovery did, and what is on disk
after -- including whether the compiler would have seen a mixed set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import compiler, engineio, export

CASES = [
    ("prepare", "while staging the new bytes, before anything is journalled "
                "as committing"),
    ("before_replace", "after the journal says committing, before the first "
                       "file is replaced"),
    ("after_first", "immediately after the first of two files lands"),
    ("between_files", "between two interdependent files"),
]


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def edit_two(tree):
    """Edit two maps in one transaction -- the interdependent case."""
    for name in ("watermill_i", "watermill_ii"):
        path = pathlib.Path(tree) / "maps" / f"{name}.json"
        m = json.loads(path.read_text())
        rows = list(m["rows"])
        rows[20] = rows[20][:5] + "T" + rows[20][6:]
        m["rows"] = rows
        engineio.save_map(m, path)


def state(root, baseline):
    """Which tracked files differ from the baseline right now."""
    now = export.tree_hashes(root)
    return sorted(k for k in now if baseline.get(k) != now[k])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map2/r2")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(pathlib.Path(a.engine).expanduser())
    work = pathlib.Path(a.work).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    rc = 0

    print(f"engine {engine.describe} ({engine.revision[:12]})")
    print(f"fixture {a.fixture}")

    # ---- the boundary, quoted from the code ----------------------------
    heading("the recovery boundary")
    for line in export.RECOVERY_BOUNDARY:
        kind, _, rest = line.partition(": ")
        print(f"  {kind}")
        words, out = rest.split(), "   "
        for w in words:
            if len(out) + len(w) + 1 > 76:
                print(out)
                out = "     " + w
            else:
                out = f"{out} {w}"
        print(out)

    # ---- the injections -------------------------------------------------
    for point, where in CASES:
        heading(f"injected failure: {point}")
        print(f"  {where}")
        live = work / point
        shutil.copytree(a.fixture, live, symlinks=True)
        baseline = export.tree_hashes(live)

        try:
            compiler.staged_export(edit_two, live, engine, fail_at=point,
                                   label=f"r2 {point}")
            print("  DEFECT: no failure was injected")
            rc = 1
            continue
        except KeyboardInterrupt as exc:
            print(f"  raised: {exc}")

        mid = state(live, baseline)
        journal = export.Journal.load(live)
        print(f"  on disk before recovery: "
              f"{len(mid)} file(s) differ{': ' + ', '.join(mid) if mid else ''}")
        print(f"  journal: "
              f"{journal.state if journal else 'none'}"
              f"{f' ({len(journal.entries)} entries)' if journal else ''}")

        # What a consumer would see if it read the tree now -- which is the
        # whole question. `resource_root_maps` runs recovery first.
        maps = {m["name"]: m for m in engineio.resource_root_maps(live)}
        after = state(live, baseline)
        print(f"  after the ordinary read path ran recovery: "
              f"{len(after)} file(s) differ"
              f"{': ' + ', '.join(after) if after else ''}")
        painted = {n: (m["rows"][20][5] if len(m.get("rows") or []) > 20
                       else "-")
                   for n, m in sorted(maps.items())
                   if n.startswith("watermill_")}
        print(f"  cell (5,20) in each period: {painted}")
        coherent = (len(set(painted[n] for n in
                            ("watermill_i", "watermill_ii"))) == 1)
        print(f"  the two interdependent maps agree: {coherent}")
        if not coherent:
            print("  DEFECT: a MIXED version survived recovery")
            rc = 1
        ok_journal = not (live / export.JOURNAL_DIR).exists()
        print(f"  journal cleared: {ok_journal}")
        if not ok_journal:
            rc = 1

        res = compiler.compile_resources(engine, live, work / f"{point}-gen")
        print(f"  the engine compiles the recovered tree: {res['ok']}")
        if not res["ok"]:
            print(f"    {compiler.first_error_line(res['stderr'])[:200]}")
            rc = 1

    # ---- the control: a normal save and a normal restart ----------------
    heading("control: a clean save, then a reopen")
    live = work / "control"
    shutil.copytree(a.fixture, live, symlinks=True)
    baseline = export.tree_hashes(live)
    res = compiler.staged_export(edit_two, live, engine, label="r2 control")
    print(f"  export: {res.get('stage')} "
          f"{'promoted' if res.get('promoted') else 'refused'}")
    print(f"  changed: {', '.join(res.get('changed') or [])}")
    rec = export.recover(live)
    print(f"  recovery on a clean tree: {rec['action']}")
    maps = {m["name"]: m for m in engineio.resource_root_maps(live)}
    print(f"  cell (5,20) after reopening: "
          f"{ {n: maps[n]['rows'][20][5] for n in ('watermill_i', 'watermill_ii')} }")
    if rec["action"] != "none" or not res["ok"]:
        rc = 1

    # ---- shared artwork is never written through ------------------------
    heading("control: a shared link is never written through")
    engine_file = engine.root / "assets/world/tilesets/village.json"
    before = hashlib.sha256(engine_file.read_bytes()).hexdigest()
    linked = work / "linked"
    shutil.copytree("fixtures/watermill", linked, symlinks=True)

    def touch_tileset(tree):
        path = pathlib.Path(tree) / "tilesets" / "village.json"
        ts = json.loads(path.read_text())
        ts["$r2_probe"] = "must never reach the engine checkout"
        engineio.write_text_atomic(path, engineio.dump_json(ts))

    res = compiler.staged_export(touch_tileset, linked, engine)
    print(f"  default policy: refused at the {res.get('stage')} gate")
    print(f"    {res['stderr'].splitlines()[0] if res['stderr'] else ''}")
    res2 = compiler.staged_export(touch_tileset, linked, engine,
                                  shared_policy="localize")
    print(f"  localize: {'promoted' if res2.get('promoted') else 'refused'}; "
          f"the link became this tree's own file: "
          f"{not (linked / 'tilesets' / 'village.json').is_symlink()}")
    after = hashlib.sha256(engine_file.read_bytes()).hexdigest()
    print(f"  the engine's own tileset: "
          f"{'BYTE-IDENTICAL' if after == before else 'CHANGED -- DEFECT'}")
    if after != before:
        rc = 1

    print(f"\nMAP-2 R2: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
