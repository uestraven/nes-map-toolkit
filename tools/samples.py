"""One guard, shared by every tool that generates a sample project.

THE RULE, IN ONE SENTENCE: a directory that already exists is the Executive's
until it proves otherwise, and the proof is intact generator metadata that
matches the tree exactly.

WHAT WAS WRONG AND WHY IT WAS DANGEROUS. Both generators guarded with

    if out.exists() and stamp.is_file() and not force:
        ...compare the fingerprint, refuse if it differs...
    shutil.rmtree(out)

Read the condition the other way round: if the stamp file was **missing**, the
whole comparison was skipped and the delete ran unconditionally. A project with
no generator metadata -- one made by hand, one restored from a backup, one
whose dotfile a copy did not carry, one from an older build that stamped a
different name -- was therefore the one case that got destroyed WITHOUT BEING
LOOKED AT. The protection was strongest for projects the generator made and
absent for projects it did not, which is exactly backwards.

So: absent metadata, unreadable metadata and incomplete metadata all mean
PROTECTED, and only a stamp that parses and matches every file means "this is
mine and nothing has been added to it".

AND `--force` DOES NOT DELETE AUTHORED WORK EITHER. When the tree is unedited
and stamped, there is nothing to lose and it is removed. In every other case
-- edited, unstamped, unreadable -- `--force` MOVES IT ASIDE to a timestamped
neighbour and says where it went. An explicit reset is a deliberate act; it is
not a licence to make somebody's afternoon unrecoverable.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nesmap import export                                     # noqa: E402

#: A directory under one of these is a REVIEW project: user-facing, and never
#: touched by an automated run. Qualification writes to `build/` instead.
PROTECTED_PARENTS = ("review",)


def is_review_path(path) -> bool:
    """Is this path inside a user-facing review area of the repository?"""
    p = pathlib.Path(path).resolve()
    try:
        rel = p.relative_to(ROOT)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0] in PROTECTED_PARENTS


def read_stamp(out, stamp_name):
    """The generator metadata, or None if it is absent or unusable.

    `None` means PROTECTED. A stamp that will not parse, or that carries no
    file list, is treated exactly like one that is not there -- a tool that
    guessed at a half-written dotfile would be guessing about somebody's work.
    """
    path = pathlib.Path(out) / stamp_name
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (ValueError, OSError):
        return None
    files = data.get("files")
    if not isinstance(files, dict) or not files:
        return None
    return data


def inspect(out, stamp_name, fingerprint_fn) -> dict:
    """What this directory is, before anything is done to it."""
    out = pathlib.Path(out)
    if not out.exists():
        return {"exists": False, "stamped": False, "edited": False,
                "protected": False, "why": "it does not exist yet"}
    stamp = read_stamp(out, stamp_name)
    if stamp is None:
        return {"exists": True, "stamped": False, "edited": True,
                "protected": True,
                "why": (f"{out} exists but carries no usable generator "
                        f"metadata ({stamp_name}). An automated run treats "
                        f"that as somebody's own project, not as a stale "
                        f"sample")}
    now = fingerprint_fn(out)
    was = stamp["files"]
    changed = sorted(set(now) ^ set(was)) + \
        sorted(k for k in now if k in was and now[k] != was[k])
    if changed:
        return {"exists": True, "stamped": True, "edited": True,
                "protected": True, "changed": changed,
                "why": f"{out} has been edited since it was made"}
    return {"exists": True, "stamped": True, "edited": False,
            "protected": False, "why": "it is the generator's own, unedited"}


def guard(out, stamp_name, fingerprint_fn, force, *, what="sample") -> int:
    """Clear the way, or refuse. Returns 0 to proceed, non-zero to stop.

    On success the directory is either gone or moved aside, and the caller may
    create it. NOTHING AUTHORED IS EVER DELETED by this function.
    """
    out = pathlib.Path(out)
    state = inspect(out, stamp_name, fingerprint_fn)

    if not state["exists"]:
        return 0

    if state["protected"] and not force:
        print(f"error: {state['why']}.\n", file=sys.stderr)
        for k in (state.get("changed") or [])[:10]:
            print(f"    {k}", file=sys.stderr)
        print(f"\n  NOTHING WAS CHANGED. That is the point of a {what}: it is "
              f"not thrown\n  away by accident. Either move it aside "
              f"yourself, or reset it on\n  purpose with --force, which keeps "
              f"a copy of whatever is there now.",
              file=sys.stderr)
        return 3

    if state["protected"]:
        # --force, with something worth keeping in the way.
        aside = out.parent / f"{out.name}.replaced-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.move(str(out), str(aside))
        print(f"  --force: {state['why']}, so it was MOVED ASIDE, not "
              f"deleted:\n    {aside}")
        return 0

    # Unedited and stamped: the generator's own output, nothing to lose.
    shutil.rmtree(out)
    return 0
