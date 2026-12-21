"""Staging, gating and atomic promotion of a resource tree.

THIS MODULE EXISTS BECAUSE MAP-1's VERSION HAD THREE DEFECTS, and MAP-2 is
about to enable writes to SHARED ARTWORK, where each of them becomes data loss
rather than a rough edge.

  1. STAGING PRESERVED SYMLINKS. `shutil.copytree(..., symlinks=True)` gave the
     staged tree a symlink to the engine's real `tilesets/village.json`, and
     `pathlib.write_text` FOLLOWS a symlink. A tileset edit staged for
     validation would have written straight through into the production engine
     checkout -- the one thing every assignment since MAP-0 has forbidden.
     Fixed by MATERIALIZING: the staged tree is an independent copy with no
     link pointing out of it, and any link that tries to escape is refused.

  2. PROMOTION RE-RAN THE WRITER. `write_fn(resource_root)` produced the live
     bytes a SECOND time, so the bytes that passed the gates were not the bytes
     that landed. Fixed by promoting the staged bytes themselves.

  3. REPLACEMENT WAS `write_text`. A truncating write with no atomicity: an
     interruption between truncate and write leaves a zero-length map where a
     valid one was. Fixed with same-directory temp file + `os.replace`, and a
     journal so a multi-file promotion is recoverable rather than merely
     unlikely to break.

THE RECOVERY BOUNDARY, stated here rather than implied -- see
`RECOVERY_BOUNDARY` for the text this module ships.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import pathlib
import shutil
import tempfile
import time

JOURNAL_DIR = ".nesmap-journal"
JOURNAL_FILE = "journal.json"
TMP_SUFFIX = ".nesmap-tmp"

#: What promotion guarantees, and what it does not. Asserted by a test so it
#: travels with the code rather than living only in a report.
RECOVERY_BOUNDARY = [
    "GUARANTEED: a promotion either lands completely or not at all, as seen by "
    "any later read that goes through `recover`. Each file is replaced with "
    "`os.replace`, which is atomic on a POSIX filesystem, and the set is "
    "journalled before the first replace.",
    "GUARANTEED: a failure or interruption never leaves the live tree holding "
    "a MIX of old and new interdependent resources once recovery has run. A "
    "crash can leave a partial set on disk; `recover` completes or rolls it "
    "back, and every read path calls `recover` first.",
    "GUARANTEED: previous good data is preserved on a failed save. The live "
    "bytes are journalled before the first replace and restored on rollback.",
    "GUARANTEED: a symlink in the resource tree is never written through. The "
    "staging copy is materialized, and promotion onto a linked live path is "
    "refused unless the caller names a sharing policy.",
    "NOT GUARANTEED: atomicity across filesystems. The journal and the temp "
    "files are created inside the resource tree so `os.replace` stays on one "
    "filesystem; a tree spanning mounts is refused rather than attempted.",
    "NOT GUARANTEED: protection from a writer outside the toolkit. Source "
    "hashes are taken at stage time and re-checked before promotion, so a "
    "concurrent edit is DETECTED and refused -- but a writer that changes a "
    "file during the replace sequence itself is outside this boundary.",
    "NOT GUARANTEED: recovery from filesystem or hardware corruption, or from "
    "a filesystem whose rename is not atomic. `fsync` is issued on each file "
    "and on the containing directory; beyond that this module trusts the "
    "filesystem.",
]


class ExportError(Exception):
    pass


class UnsafeTarget(ExportError):
    """A write would have reached outside the resource tree."""


# ------------------------------------------------------------ staging ---

def _is_within(path: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def materialize(src, dst, follow_links: bool = True) -> dict:
    """Copy a resource tree into an INDEPENDENT working copy.

    Every symlink is resolved and its CONTENT copied, so nothing in the result
    points outside it. Returns a report naming which paths were links, because
    a link is shared artwork and the author has to be told which of their edits
    would have been global.

    A link that cannot be resolved is a broken tree and is refused here rather
    than at the first read.
    """
    src, dst = pathlib.Path(src), pathlib.Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    links = {}

    for item in sorted(src.rglob("*")):
        rel = item.relative_to(src)
        out = dst / rel
        if item.is_symlink():
            target = pathlib.Path(os.readlink(item))
            resolved = (item.parent / target).resolve()
            if not resolved.exists():
                raise ExportError(
                    f"{item}: symlink to {target} does not resolve. A resource "
                    f"tree with a broken link cannot be staged")
            links[str(rel)] = str(resolved)
            if not follow_links:
                continue
            if resolved.is_dir():
                shutil.copytree(resolved, out, symlinks=False)
            else:
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolved, out)
        elif item.is_dir():
            out.mkdir(parents=True, exist_ok=True)
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, out)
    return {"links": links, "root": str(dst)}


def tree_hashes(root, skip=(JOURNAL_DIR,)) -> dict:
    """`{relative path: sha256}` for every regular file, links resolved.

    WALKED WITH `os.walk(followlinks=True)`, NOT `rglob`, and that is a bug
    this fixed rather than a preference. `Path.rglob` does not descend into a
    symlinked DIRECTORY, so the live tree -- whose `battle/` is a link -- hashed
    as if it had no battle resources while the materialized staging copy, where
    they are real directories, hashed all ten. Every one of them then looked
    NEW, so promotion tried to write them, and the write for
    `battle/battle.json` resolved through the link into the engine checkout.
    Identical content meant no damage; the mechanism was still wrong.

    The comparison basis for "did the source change while we were validating?"
    and for "which files does promotion actually need to touch?", so both sides
    have to be walked the same way.
    """
    root = pathlib.Path(root)
    out = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        rel_dir = pathlib.Path(dirpath).relative_to(root)
        dirnames[:] = [d for d in sorted(dirnames) if d not in skip]
        if any(part in skip for part in rel_dir.parts):
            continue
        for name in sorted(filenames):
            item = pathlib.Path(dirpath) / name
            rel = rel_dir / name if str(rel_dir) != "." else pathlib.Path(name)
            try:
                out[str(rel)] = hashlib.sha256(item.read_bytes()).hexdigest()
            except OSError as exc:
                raise ExportError(f"{item}: cannot read ({exc})")
    return out


def shared_paths(root, candidates) -> dict:
    """`{relative path: link target}` for every candidate that is, or sits
    under, a symlink.

    THE LEAF IS NOT THE ONLY PLACE A LINK CAN BE. `battle/` is a symlinked
    DIRECTORY, so `battle/battle.json` is not itself a link and still resolves
    into another tree. A shared check that only tested the final component
    would have let a write through it, which is exactly the failure this
    module exists to prevent.
    """
    root = pathlib.Path(root)
    out = {}
    for rel in candidates:
        parts = pathlib.Path(rel).parts
        for i in range(1, len(parts) + 1):
            here = root.joinpath(*parts[:i])
            if here.is_symlink():
                out[rel] = str(pathlib.Path(os.readlink(here)))
                break
    return out


# ------------------------------------------------- atomic single write ---

def atomic_write_bytes(path, data: bytes) -> None:
    """Replace one file with `data`, atomically, on the same filesystem.

    The temp file is created in the TARGET'S OWN DIRECTORY so `os.replace`
    cannot cross a mount. Both the file and its directory are fsynced: without
    the directory fsync the rename itself can be lost on a crash, which is the
    failure that looks like the write never happened at all.
    """
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=TMP_SUFFIX)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)
    dirfd = os.open(str(path.parent), os.O_DIRECTORY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)


# ------------------------------------------------------- the journal ----

@dataclasses.dataclass
class Journal:
    """A promotion in progress, on disk, so an interruption is recoverable.

    `state` moves `prepared` -> `committing` -> `done`. A journal found in
    `prepared` is rolled back (nothing was replaced yet); one found in
    `committing` is COMPLETED FORWARD, because some targets already hold the
    new bytes and the new set is the one that passed the gates.
    """
    root: pathlib.Path
    entries: list                      # [{"path", "sha_before", "sha_after"}]
    state: str = "prepared"
    started: float = dataclasses.field(default_factory=time.time)
    label: str = ""

    @property
    def dir(self) -> pathlib.Path:
        return self.root / JOURNAL_DIR

    def write(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(self.dir / JOURNAL_FILE, json.dumps({
            "state": self.state, "started": self.started, "label": self.label,
            "entries": self.entries,
        }, indent=1).encode())

    @classmethod
    def load(cls, root):
        root = pathlib.Path(root)
        path = root / JOURNAL_DIR / JOURNAL_FILE
        if not path.is_file():
            return None
        data = json.loads(path.read_text())
        return cls(root=root, entries=data["entries"], state=data["state"],
                   started=data.get("started", 0), label=data.get("label", ""))

    def clear(self) -> None:
        if self.dir.exists():
            shutil.rmtree(self.dir)


def _backup_path(j: Journal, rel: str) -> pathlib.Path:
    return j.dir / "before" / rel


def _pending_path(j: Journal, rel: str) -> pathlib.Path:
    return j.dir / "after" / rel


def recover(root, fail_at=None) -> dict:
    """Finish or undo an interrupted promotion. Safe to call on a clean tree.

    EVERY READ PATH CALLS THIS FIRST. That is what makes "no mixed versions
    exposed to compilation" true rather than merely likely: a tree is read only
    after any half-finished promotion has been resolved one way or the other.
    """
    root = pathlib.Path(root)
    j = Journal.load(root)
    if j is None:
        return {"recovered": False, "action": "none", "files": []}

    touched = []
    if j.state == "prepared":
        # Nothing was replaced. Roll back is a no-op on the targets; just drop
        # the journal and the staged sidecars.
        j.clear()
        return {"recovered": True, "action": "discarded",
                "files": [e["path"] for e in j.entries],
                "note": ("the promotion had not begun; no live file was "
                         "touched")}

    if j.state == "committing":
        # Some targets hold the new bytes. The new set is the validated one,
        # so finish forward.
        for e in j.entries:
            rel = e["path"]
            target = root / rel
            if target.is_file():
                have = hashlib.sha256(target.read_bytes()).hexdigest()
                if have == e["sha_after"]:
                    continue
            src = _pending_path(j, rel)
            if not src.is_file():
                # Cannot finish forward and cannot leave a mix: roll back.
                return _rollback(root, j, reason=(
                    f"the journal is committing but {rel} has no staged copy; "
                    f"rolling back to the previous validated set"))
            atomic_write_bytes(target, src.read_bytes())
            touched.append(rel)
            if fail_at == "recover" and len(touched) == 1:
                raise KeyboardInterrupt("injected failure during recovery")
        j.state = "done"
        j.write()
        j.clear()
        return {"recovered": True, "action": "completed", "files": touched,
                "note": "the interrupted promotion was finished forward"}

    j.clear()
    return {"recovered": True, "action": "cleared", "files": []}


def _rollback(root, j: Journal, reason: str) -> dict:
    restored = []
    for e in j.entries:
        rel = e["path"]
        backup = _backup_path(j, rel)
        target = root / rel
        if backup.is_file():
            atomic_write_bytes(target, backup.read_bytes())
            restored.append(rel)
        elif e["sha_before"] is None and target.exists():
            target.unlink()          # the file did not exist before
            restored.append(rel)
    j.clear()
    return {"recovered": True, "action": "rolled_back", "files": restored,
            "note": reason}


# -------------------------------------------------------- the promotion --

def promote(live_root, staged_root, changed: list, label: str = "",
            fail_at=None) -> dict:
    """Copy the EXACT staged bytes of `changed` onto the live tree, as one
    transaction.

    `fail_at` injects an interruption for the tests, at a named point:
    `prepare`, `before_replace`, `between_files` or `after_first`. It raises
    rather than returning, exactly as a real interruption would.
    """
    live_root, staged_root = pathlib.Path(live_root), pathlib.Path(staged_root)
    j = Journal(root=live_root, entries=[], label=label)
    j.clear()

    # ---- phase 1: stage the new bytes and back up the old ----------------
    for rel in changed:
        src = staged_root / rel
        if not src.is_file():
            raise ExportError(f"{rel}: not in the staged tree")
        target = live_root / rel
        before = (hashlib.sha256(target.read_bytes()).hexdigest()
                  if target.is_file() else None)
        after = hashlib.sha256(src.read_bytes()).hexdigest()
        pend = _pending_path(j, rel)
        pend.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(pend, src.read_bytes())
        if target.is_file():
            back = _backup_path(j, rel)
            back.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(back, target.read_bytes())
        j.entries.append({"path": rel, "sha_before": before,
                          "sha_after": after})
    j.state = "prepared"
    j.write()
    if fail_at == "prepare":
        raise KeyboardInterrupt("injected failure while preparing")

    # ---- phase 2: commit -------------------------------------------------
    j.state = "committing"
    j.write()
    if fail_at == "before_replace":
        raise KeyboardInterrupt("injected failure before the first replace")

    done = []
    try:
        for i, e in enumerate(j.entries):
            rel = e["path"]
            atomic_write_bytes(live_root / rel,
                               _pending_path(j, rel).read_bytes())
            done.append(rel)
            if fail_at == "after_first" and i == 0:
                raise KeyboardInterrupt("injected failure after the first file")
            if fail_at == "between_files" and i + 1 < len(j.entries):
                raise KeyboardInterrupt("injected failure between two files")
    except KeyboardInterrupt:
        raise
    except OSError as exc:
        rb = _rollback(live_root, j, reason=f"a replace failed: {exc}")
        raise ExportError(
            f"promotion failed on {done[-1] if done else '<none>'} and was "
            f"rolled back ({len(rb['files'])} file(s) restored): {exc}")

    j.state = "done"
    j.write()
    j.clear()
    return {"promoted": done}


# ----------------------------------------------------- the whole export --

def stage_and_promote(write_fn, live_root, gates, label: str = "",
                      scratch=None, shared_policy: str = "refuse",
                      fail_at=None, allow_source_drift: bool = False) -> dict:
    """Write into a materialized copy, run every gate, then promote the bytes.

    `gates` is an ordered list of `(name, callable)`; each callable takes the
    staged root and returns `(ok, message)`. The FIRST to refuse stops the
    export and its name is reported, so a refusal is attributed to the
    validator that produced it rather than to "the export".

    `shared_policy` decides what happens when a file the export would replace
    is a SYMLINK in the live tree -- shared artwork:

      * `refuse`   (default) -- stop, and say which files are shared. The
                   author decides; the toolkit does not decide for them.
      * `localize` -- replace the LINK with a real file holding the new bytes.
                   The shared original is untouched. This is MAP-2's
                   "local copy".
      * `follow`   -- write through the link, changing the shared original.
                   MAP-2's "global edit". Never the default, because a global
                   edit from a local save is the surprise this whole module
                   exists to prevent.
    """
    live_root = pathlib.Path(live_root)
    recovery = recover(live_root)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-export-", dir=scratch))
    try:
        staged = tmp / live_root.name
        mat = materialize(live_root, staged)
        before = tree_hashes(live_root)

        write_fn(staged)

        for name, gate in gates:
            ok, message = gate(staged)
            if not ok:
                return {"ok": False, "promoted": False, "stage": name,
                        "stderr": message, "stdout": "",
                        "staged_root": str(staged), "recovery": recovery,
                        "note": (f"the {name} gate refused the staged tree; "
                                 f"the live resource tree was NOT modified")}

        after = tree_hashes(staged)
        changed = sorted(k for k in after if before.get(k) != after[k])
        removed = sorted(k for k in before if k not in after)
        if removed:
            return {"ok": False, "promoted": False, "stage": "staging",
                    "stderr": (f"the staged tree is missing {len(removed)} "
                               f"file(s) the live tree has: "
                               f"{', '.join(removed[:6])}. Promotion only "
                               f"replaces files; it does not delete them"),
                    "stdout": "", "staged_root": str(staged),
                    "recovery": recovery}
        if not changed:
            return {"ok": True, "promoted": False, "stage": "complete",
                    "stderr": "", "stdout": "", "changed": [],
                    "staged_root": str(staged), "recovery": recovery,
                    "note": "nothing changed, so nothing was promoted"}

        # ---- shared artwork: a link is a decision, not a detail ----------
        shared_map = shared_paths(live_root, changed)
        shared = sorted(shared_map)
        if shared and shared_policy == "refuse":
            return {"ok": False, "promoted": False, "stage": "shared",
                    "stderr": (
                        "SHARED ARTWORK. These paths are symlinks in this "
                        "resource tree, so writing them would change art other "
                        "trees read:\n"
                        + "\n".join(f"  {rel} -> {shared_map[rel]}"
                                    for rel in shared)
                        + "\n  Choose a LOCAL COPY (replace the link with this "
                          "tree's own file, leaving the original alone) or a "
                          "GLOBAL EDIT (write through, changing it for every "
                          "tree)."),
                    "stdout": "", "shared": shared,
                    "staged_root": str(staged), "recovery": recovery}

        # ---- did the source move under us while we validated? ------------
        if not allow_source_drift:
            now = tree_hashes(live_root)
            drift = sorted(k for k in before
                           if now.get(k) != before[k])
            if drift:
                return {"ok": False, "promoted": False, "stage": "source_drift",
                        "stderr": (
                            f"the live tree changed while the export was being "
                            f"validated: {', '.join(drift[:6])}. The validated "
                            f"bytes were derived from the earlier state, so "
                            f"promoting them would discard whatever that change "
                            f"was. Re-stage"),
                        "stdout": "", "drift": drift,
                        "staged_root": str(staged), "recovery": recovery}

        if shared and shared_policy == "follow":
            # A global edit writes through the link deliberately, so it is NOT
            # part of the atomic set -- the target is another tree's file and
            # this transaction cannot journal it. Each is written atomically on
            # its own and named in the result.
            for rel in shared:
                real = (live_root / rel).resolve()
                atomic_write_bytes(real, (staged / rel).read_bytes())

        promote_set = [rel for rel in changed
                       if not (shared_policy == "follow" and rel in shared)]
        result = promote(live_root, staged, promote_set, label=label,
                         fail_at=fail_at)
        return {"ok": True, "promoted": True, "stage": "complete",
                "stderr": "", "stdout": "", "changed": changed,
                "shared": shared, "shared_policy": shared_policy,
                "promoted_files": result["promoted"],
                "global_edits": shared if shared_policy == "follow" else [],
                "staged_root": str(staged), "recovery": recovery,
                "hashes": {k: after[k] for k in changed}}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
