#!/usr/bin/env python3
"""Extract a pristine engine tree at a tag, without touching the checkout.

    python3 tools/extract_engine.py --tag m2f6-complete

WHY. The engine checkout moves and carries uncommitted work: compiling against
it makes every byte figure unreproducible, and switching its branch would
disturb somebody else's work. `git archive` reads the tag and writes nowhere,
so the checkout is left exactly as it was.

The result has no `.git`, which is deliberate: `EngineRef` reports
`(not a git checkout)` rather than borrowing the enclosing repository's commit,
and the revision is recorded in PROVENANCE-NOT-A-CHECKOUT.md beside it.
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--tag", default="m2f6-complete")
    ap.add_argument("--out", default="build/engine-m2f6")
    a = ap.parse_args()
    src = pathlib.Path(a.engine).expanduser()
    out = (ROOT / a.out) if not pathlib.Path(a.out).is_absolute() \
        else pathlib.Path(a.out)

    def git(*args):
        r = subprocess.run(("git", "-C", str(src)) + args,
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
        return r.stdout.strip()

    # `^{commit}` because `rev-parse` on an ANNOTATED tag returns the tag
    # object, not the commit it points at -- and the tag object is not the
    # revision anybody can look up in the log.
    rev = git("rev-parse", f"{a.tag}^{{commit}}")
    subject = git("log", "-1", "--format=%s", a.tag)
    when = git("log", "-1", "--format=%ci", a.tag)

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.NamedTemporaryFile(suffix=".tar") as tf:
        r = subprocess.run(("git", "-C", str(src), "archive", "--format=tar",
                            a.tag), stdout=tf, stderr=subprocess.PIPE)
        if r.returncode:
            raise SystemExit(f"git archive: {r.stderr.decode().strip()}")
        tf.flush()
        with tarfile.open(tf.name) as tar:
            tar.extractall(out, filter="data")

    (out / "PROVENANCE-NOT-A-CHECKOUT.md").write_text(
        f"# Pristine export, not a checkout\n\n"
        f"`git archive {a.tag}` from {src}, extracted by "
        f"tools/extract_engine.py.\n\n"
        f"* tag:      {a.tag}\n"
        f"* revision: {rev}\n"
        f"* subject:  {subject}\n"
        f"* date:     {when}\n\n"
        f"Why an export and not the checkout: the checkout moves and carries\n"
        f"uncommitted work, so compiling against it makes byte figures\n"
        f"unreproducible, and switching its branch would disturb somebody\n"
        f"else's work. Nothing here is ever written to.\n\n"
        f"It has no `.git`, so `EngineRef.describe` reads\n"
        f"`(not a git checkout)` and the revision above is the record.\n")
    print(f"extracted {a.tag} ({rev[:12]}) to {out}")
    print(f"  {subject}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
