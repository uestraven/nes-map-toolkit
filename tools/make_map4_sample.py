#!/usr/bin/env python3
"""Build the MAP-4 review sample: a Watermill project with the brushes ready.

    python3 tools/make_map4_sample.py --engine build/engine-m2f6

WHAT IT IS. An independent, fully materialized copy of the art fixture with the
terrain brushes' map tiles already added, so the Executive can press 7 and draw
a river in the first ten seconds rather than reading a dialog about metatile
budgets. Nothing else is pre-drawn: the map is the fixture's, untouched.

RESETTABLE. Re-run it and the sample goes back to exactly this state. It
refuses to throw away a sample that has been edited unless `--force` is given,
which is the same contract as the MAP-3 review copy.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import samples                                                # noqa: E402
from nesmap import compiler, export, session as session_mod   # noqa: E402

STAMP = ".nesmap-map4-sample.json"


def fingerprint(root) -> dict:
    return export.tree_hashes(root, skip=(export.JOURNAL_DIR,
                                          export.EDITOR_DIR, STAMP))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--out", default="review/watermill-map4")
    ap.add_argument("--rules", default="rules/watermill-starter.json")
    ap.add_argument("--buildings", default="rules/watermill-buildings.json")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    engine_path = here(a.engine)
    out = here(a.out)
    try:
        engine = compiler.EngineRef.discover(engine_path)
    except compiler.CompilerError as exc:
        print(f"error: {exc}\n\n"
              f"  --engine must point at an engine tree. For a pristine one:\n"
              f"      python3 tools/extract_engine.py --tag m2f6-complete",
              file=sys.stderr)
        return 2

    # ONE GUARD, SHARED. Absent, unreadable or incomplete metadata all mean
    # PROTECTED -- see tools/samples.py for the hole this closed.
    rc = samples.guard(out, STAMP, fingerprint, a.force, what="review sample")
    if rc:
        return rc

    export.materialize(here(a.source), out)
    links = [p for p in out.rglob("*") if p.is_symlink()]
    if links:
        print(f"error: the copy still contains symlinks: {links[:3]}",
              file=sys.stderr)
        return 4

    s = session_mod.Session(out, engine, draft_root=ROOT / "build" / "drafts")
    s.load_rules(here(a.rules))
    s.load_presets(here(a.buildings))
    plan = s.terrain_provision()
    before = s.capacity()
    added = s.apply_provision()
    after = s.capacity()

    # The provisioning is written through the real save path -- the same three
    # gates as any other save -- so the sample cannot ship something that
    # would not validate or compile.
    res = s.save()
    if not res["ok"]:
        print(f"error: the sample would not save: {res}", file=sys.stderr)
        return 5

    (out / "README-MAP4-SAMPLE.md").write_text(
        f"# Watermill — MAP-4 review sample\n\n"
        f"An independent, writable copy with the terrain brushes ready to "
        f"use.\nNothing is pre-drawn: the maps are the fixture's own.\n\n"
        f"    ./studio --project review/watermill-map4 \\\n"
        f"             --engine {a.engine}\n\n"
        f"* made from: `{a.source}`\n"
        f"* rules: `{a.rules}` — {len(s.rules.families)} brushes\n"
        f"* presets: `{a.buildings}` — "
        f"{', '.join(sorted(s.presets.presets))}\n"
        f"* map tiles added for the brushes: {added['added']} "
        f"({before['metatiles']['used']} -> {after['metatiles']['used']} of "
        f"{after['metatiles']['cap']})\n"
        f"* 8x8 tiles added: 0 "
        f"({after['tiles']['used']} of {after['tiles']['cap']}, unchanged)\n"
        f"* graphics memory: {after['background_chr']['used']} of "
        f"{after['background_chr']['cap']}, unchanged\n\n"
        f"## Resetting it\n\n"
        f"`python3 tools/make_map4_sample.py --force` puts it back exactly as "
        f"it is now.\nIt refuses without `--force` once you have edited it.\n\n"
        f"## What is safe\n\n"
        f"There is no symlink anywhere in this copy, so no save it performs "
        f"can reach\nthe engine checkout, the source fixtures or any other "
        f"project.\n")

    # THE STAMP IS WRITTEN LAST, after every file it describes. It used to be
    # written before the README, so the README was never in its file list and
    # every later run reported the sample as "edited" -- which is why the only
    # way anyone ever regenerated it was --force, and why the guard that was
    # supposed to protect it had never once been exercised in anger.
    (out / STAMP).write_text(json.dumps({
        "source": str(a.source),
        "engine": engine.as_dict(),
        "rules": str(a.rules),
        "buildings": str(a.buildings),
        "provisioned": added["names"],
        "files": fingerprint(out),
    }, indent=1) + "\n")

    print(f"\nready: {out}")
    print(f"  map tiles  {before['metatiles']['used']} -> "
          f"{after['metatiles']['used']} of {after['metatiles']['cap']} "
          f"({added['added']} added for the brushes)")
    print(f"  8x8 tiles  {after['tiles']['used']} of {after['tiles']['cap']} "
          f"(unchanged -- every shape reuses existing artwork)")
    print(f"  map bytes  {s.ledger()['used']} of {s.ledger()['bank_bytes']}")
    print(f"\n  open it with:  ./studio --project {a.out} "
          f"--engine {a.engine}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
