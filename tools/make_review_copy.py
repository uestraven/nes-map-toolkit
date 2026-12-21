#!/usr/bin/env python3
"""Make an INDEPENDENT, WRITABLE review copy of the Watermill art fixture.

WHY A COPY AND NOT THE FIXTURE ITSELF. `fixtures/watermill-art` is regression
evidence: the tests compile it and compare bytes against it, and an Executive
exploring the editor must not be able to invalidate that by saving. So the
review copy is a separate tree, and -- this is the part MAP-3's R1 is about --
it is MATERIALIZED, with no symlink anywhere in it. Every resource it needs is
its own file, so no save it ever performs can reach the engine checkout or any
other project, whatever gets clicked.

    python3 tools/make_review_copy.py --engine <engine> \\
        --out review/watermill-review

Run it again to refresh: it refuses to overwrite a copy that has edits in it
unless `--force` is given, because the whole point is that the copy is the
Executive's.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import art, compiler, engineio, export, shared, validate

STAMP = ".nesmap-review-copy.json"


def fingerprint(root) -> dict:
    return export.tree_hashes(root, skip=(export.JOURNAL_DIR, STAMP))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--out", default="review/watermill-review")
    ap.add_argument("--force", action="store_true",
                    help="replace a copy that has been edited")
    a = ap.parse_args()

    here = pathlib.Path(__file__).resolve().parent.parent
    source = (here / a.source) if not pathlib.Path(a.source).is_absolute() \
        else pathlib.Path(a.source)
    out = (here / a.out) if not pathlib.Path(a.out).is_absolute() \
        else pathlib.Path(a.out)

    try:
        engine = compiler.EngineRef.discover(
            pathlib.Path(a.engine).expanduser())
    except compiler.CompilerError as exc:
        print(f"error: {exc}\n\n"
              f"  --engine must point at the jrpg-engine checkout: the folder "
              f"holding tools/gen_world_assets.py and config/.", file=sys.stderr)
        return 2
    if not (source / "maps").is_dir():
        print(f"error: {source} is not a resource tree. Run "
              f"tools/make_watermill_art.py first.", file=sys.stderr)
        return 2

    # ---- do not clobber the Executive's own work ------------------------
    stamp_path = out / STAMP
    if out.exists() and stamp_path.is_file() and not a.force:
        stamp = json.loads(stamp_path.read_text())
        now = fingerprint(out)
        edited = sorted(k for k in now if stamp["files"].get(k) != now[k])
        if edited:
            print(f"{out} already exists and has been EDITED:")
            for k in edited[:10]:
                print(f"  {k}")
            print("\nNothing was changed. Pass --force to replace it, or move "
                  "it aside first.")
            return 1
        print(f"{out} already exists and is unedited; refreshing it.")

    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    # ---- MATERIALIZE: no symlink survives into the review copy -----------
    report = export.materialize(source, out)
    leftover = [str(p.relative_to(out)) for p in out.rglob("*")
                if p.is_symlink()]
    if leftover:
        print(f"error: {len(leftover)} symlink(s) survived materialization: "
              f"{', '.join(leftover[:5])}", file=sys.stderr)
        return 1
    print(f"materialized {source.name} -> {out}")
    for rel, target in sorted(report["links"].items()):
        print(f"  took an independent copy of {rel}  (was a link to {target})")

    # ---- prove it before handing it over --------------------------------
    ts = engineio.load_tileset(engineio.resource_root_tileset(out))
    sheet = art.TileSheet.load(out / ts["tile_sheet"])
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(out)]
    result = validate.validate_set(maps, ts, engine.limits(),
                                   engine.bank_bytes(), tiles=sheet.rows)
    print(f"  {validate.format_report(result).splitlines()[0]}")
    if not result["ok"]:
        for f in result["errors"]:
            print(f"    {f}", file=sys.stderr)
        return 1
    comp = compiler.compile_resources(engine, out,
                                      out.parent / ".review-compile-check")
    shutil.rmtree(out.parent / ".review-compile-check", ignore_errors=True)
    if not comp["ok"]:
        print(f"error: the review copy does not compile:\n"
              f"  {compiler.first_error_line(comp['stderr'])}",
              file=sys.stderr)
        return 1
    print("  compiles clean with the engine's own asset compiler")
    print(shared.format_capacity(shared.capacity(ts, sheet.rows,
                                                 engine.limits())))

    (out / "README-REVIEW-COPY.md").write_text(
        f"# Watermill Village -- review copy\n\n"
        f"**This folder is yours.** Edit it freely: it is an independent copy "
        f"with no link to anything else, so nothing you do here can change the "
        f"engine checkout, the production game, or the toolkit's own test "
        f"fixtures.\n\n"
        f"* made from: `{a.source}`\n"
        f"* engine used to check it: `{engine.describe}` "
        f"(`{engine.revision[:12]}`)\n"
        f"* four maps: Watermill Village in three periods, plus the mill "
        f"interior\n\n"
        f"## Opening it\n\n"
        f"Run `./studio` in the repository root. It serves a local browser\n"
        f"editor on loopback and prints the URL; Ctrl+C stops it. See\n"
        f"`review/START-HERE.md`.\n\n"
        f"`review/edit-watermill.sh` opens the RETAINED Tkinter prototype\n"
        f"against the same copy, kept for comparison.\n\n"
        f"## If a save is refused\n\n"
        f"Nothing is written and your edits stay open. The editor offers to "
        f"put a DRAFT outside this project; a draft is labelled "
        f"`DRAFT-NOT-A-RESOURCE-TREE.md` and must not be compiled or shipped.\n\n"
        f"## Re-making it\n\n"
        f"`python3 tools/make_review_copy.py --engine <engine>` refuses to "
        f"overwrite this folder once you have edited it. Pass `--force` if you "
        f"really mean to throw your edits away.\n")

    stamp_path.write_text(json.dumps(
        {"source": str(source), "engine": engine.as_dict(),
         "files": fingerprint(out)}, indent=1) + "\n")
    print(f"\nready: {out}")
    print(f"  open it with:  ./studio        (the browser build)")
    print(f"  see:           review/START-HERE.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
