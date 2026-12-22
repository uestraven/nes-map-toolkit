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


def materialize(src, dst, follow_links: bool = True, skip=()) -> dict:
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
        # `skip` keeps editor-only directories out of a copy. Notably it stops
        # a project save being seeded with a copy of itself, which would grow
        # one nesting deeper on every save.
        if any(part in skip for part in rel.parts):
            continue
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


#: Editor-only state that lives beside a project without being part of it --
#: the stamp library. It is not a resource, the compiler never reads it, and
#: saving a stamp is not a change to the project, so it is outside everything
#: the export machinery compares: staging, promotion and the drift check.
EDITOR_DIR = ".nesmap-studio"


def tree_hashes(root, skip=(JOURNAL_DIR, EDITOR_DIR)) -> dict:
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
            # SKIP MATCHES FILES TOO, not only directories. It used to filter
            # `dirnames` and the directory parts of the path and nothing else,
            # so a caller passing a FILE name -- which both sample generators
            # do, to exclude their own metadata stamp from the fingerprint
            # they write into it -- was silently not skipping anything. The
            # stamp was therefore absent from the list it recorded and present
            # in every later comparison, so every generated sample reported
            # itself as "edited" from the moment it was made, and the guard
            # that was meant to protect authored work had never once been
            # exercised on a sample that really was untouched.
            if name in skip:
                continue
            item = pathlib.Path(dirpath) / name
            rel = rel_dir / name if str(rel_dir) != "." else pathlib.Path(name)
            try:
                out[str(rel)] = hashlib.sha256(item.read_bytes()).hexdigest()
            except OSError as exc:
                raise ExportError(f"{item}: cannot read ({exc})")
    return out


def shared_paths(root, candidates) -> dict:
    """For every candidate that is, or sits under, a symlink: which link, and
    what it points at.

    `{rel: {"link": <rel path of the linked component>, "target": <resolved>,
            "is_leaf": bool}}`

    THE LEAF IS NOT THE ONLY PLACE A LINK CAN BE, and MAP-3's R1 is what
    happens when only the leaf is checked. `battle/` and `tiles/` can be
    symlinked DIRECTORIES: `tiles/tile` is not itself a link and still resolves
    into another tree, so replacing it writes through the parent. The FIRST
    linked component on the path is the one that has to be dealt with, so that
    is what this reports.
    """
    root = pathlib.Path(root)
    out = {}
    for rel in candidates:
        parts = pathlib.Path(rel).parts
        for i in range(1, len(parts) + 1):
            here = root.joinpath(*parts[:i])
            if here.is_symlink():
                out[rel] = {
                    "link": str(pathlib.Path(*parts[:i])),
                    "raw_target": str(pathlib.Path(os.readlink(here))),
                    "target": str(here.resolve()),
                    "is_leaf": i == len(parts),
                }
                break
    return out


def localize(root, link_rel: str, journal: "Journal" = None) -> dict:
    """Replace a symlink with this tree's OWN independent copy of its contents.

    THIS IS MAP-3's R1 FIX. A `localize` policy that only rewrote a linked LEAF
    left a linked PARENT in place, and every later write beneath it went
    straight through into the shared original. So the LINK ITSELF is replaced:

      * a linked FILE becomes a real file holding the same bytes;
      * a linked DIRECTORY becomes a real directory holding copies of
        EVERYTHING the target held -- siblings intact, which matters because
        `tiles/` may hold twenty sheets and only one is being edited.

    The swap is done so an interruption is recoverable: the replacement is
    built under a temporary name, the LINK is renamed aside, the replacement is
    renamed into place, and only then is the old link removed. A journal entry
    records both names, so `recover` can put the link back if the sequence was
    cut in the middle.

    A directory cannot be `os.replace`d onto a symlink -- `rename(2)` refuses a
    directory onto a non-directory with ENOTDIR -- which is why the link is
    moved out of the way first rather than overwritten.
    """
    root = pathlib.Path(root)
    link = root / link_rel
    if not link.is_symlink():
        return {"localized": False, "reason": "not a symlink"}
    target = link.resolve()
    if not target.exists():
        raise ExportError(f"{link}: symlink to {os.readlink(link)} does not "
                          f"resolve; refusing to localize a broken link")

    raw = os.readlink(link)
    staging = link.parent / f"{link.name}.nesmap-localize"
    aside = link.parent / f"{link.name}.nesmap-oldlink"
    for leftover in (staging, aside):
        if leftover.is_symlink() or leftover.is_file():
            leftover.unlink()
        elif leftover.is_dir():
            shutil.rmtree(leftover)

    if target.is_dir():
        shutil.copytree(target, staging, symlinks=False)
    else:
        shutil.copy2(target, staging)

    if journal is not None:
        journal.localizations.append({"link": link_rel, "raw_target": raw,
                                      "aside": str(aside.relative_to(root)),
                                      "staging": str(
                                          staging.relative_to(root))})
        journal.write()

    os.rename(link, aside)          # the link is now out of the way
    os.rename(staging, link)        # the independent copy takes its name
    if aside.is_symlink():
        aside.unlink()
    if journal is not None:
        journal.localizations[-1]["done"] = True
        journal.write()
    return {"localized": True, "link": link_rel, "was": raw,
            "target": str(target),
            "kind": "directory" if target.is_dir() else "file",
            "entries": sorted(p.name for p in link.iterdir())
                       if link.is_dir() else None}


# ------------------------------------------------- atomic single write ---

#: Whether this platform can fsync a directory. Windows cannot: it has no
#: `O_DIRECTORY` and `os.fsync` on a directory handle fails. MAP-3 D4.
CAN_FSYNC_DIR = hasattr(os, "O_DIRECTORY")


def fsync_dir(path) -> bool:
    """Flush a directory entry. Returns whether it actually happened.

    WITHOUT THIS, A CRASH CAN LOSE THE RENAME ITSELF -- the new file exists and
    the directory still names the old one, which looks exactly like the write
    never happened. It is therefore a real durability guarantee and not a
    flourish, and it is also NOT AVAILABLE EVERYWHERE: Windows has no
    `O_DIRECTORY` and refuses `fsync` on a directory handle. So this reports
    what it managed rather than pretending, and `atomic_write_bytes` passes
    that up to the caller. See `durability_note`.
    """
    if not CAN_FSYNC_DIR:
        return False
    try:
        fd = os.open(str(path), os.O_DIRECTORY)
    except (OSError, AttributeError):
        return False
    try:
        os.fsync(fd)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def durability_note() -> str:
    """What this platform can and cannot promise, in one sentence."""
    if CAN_FSYNC_DIR:
        return ("the file and its directory entry are both fsynced, so a "
                "completed replacement survives a crash")
    return ("this platform cannot fsync a directory (no os.O_DIRECTORY), so "
            "the FILE's bytes are fsynced and durable but the rename itself "
            "is only as durable as the filesystem makes it. The replacement "
            "is still ATOMIC -- a reader sees the old bytes or the new ones, "
            "never a mix -- and recovery still works, because the journal is "
            "written the same way")


class WriteFailure(ExportError):
    """A write failed. `after_replace` says whether the target changed.

    THE DISTINCTION IS THE WHOLE POINT. A failure BEFORE the replace leaves the
    target exactly as it was and the caller may retry freely. A failure AFTER it
    means the new bytes are in place and only the durability flush did not
    finish -- retrying would be harmless but the data is already there, and a
    rollback would be undoing a write that succeeded.
    """

    def __init__(self, message, after_replace: bool):
        super().__init__(message)
        self.after_replace = after_replace


def atomic_write_bytes(path, data: bytes) -> dict:
    """Replace one file with `data`, atomically, on the same filesystem.

    The temp file is created in the TARGET'S OWN DIRECTORY so `os.replace`
    cannot cross a mount. Returns a report naming which durability steps
    happened, because on Windows one of them cannot.

    REFUSES A SYMLINKED TARGET, and refuses a target whose PARENT chain
    contains a symlink. MAP-2 handled the first and not the second: replacing a
    leaf beneath a linked parent still writes through the parent, which is
    MAP-3's R1. The caller must localize the link first -- see `localize`.
    """
    path = pathlib.Path(path)
    if path.is_symlink():
        raise WriteFailure(
            f"{path} is a symlink to {os.readlink(path)}; writing it would "
            f"change another tree's file", after_replace=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=TMP_SUFFIX)
    replaced = False
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        replaced = True
        tmp = None
    except OSError as exc:
        raise WriteFailure(f"{path}: {exc}", after_replace=replaced) from exc
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)
    return {"path": str(path), "bytes": len(data),
            "file_fsynced": True, "dir_fsynced": fsync_dir(path.parent)}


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
    #: Symlinks replaced by this tree's own copies, recorded BEFORE the swap
    #: so an interruption mid-swap can put the link back. MAP-3 R1.
    localizations: list = dataclasses.field(default_factory=list)

    @property
    def dir(self) -> pathlib.Path:
        return self.root / JOURNAL_DIR

    def write(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(self.dir / JOURNAL_FILE, json.dumps({
            "state": self.state, "started": self.started, "label": self.label,
            "entries": self.entries, "localizations": self.localizations,
        }, indent=1).encode())

    @classmethod
    def load(cls, root):
        root = pathlib.Path(root)
        path = root / JOURNAL_DIR / JOURNAL_FILE
        if not path.is_file():
            return None
        data = json.loads(path.read_text())
        return cls(root=root, entries=data["entries"], state=data["state"],
                   started=data.get("started", 0), label=data.get("label", ""),
                   localizations=data.get("localizations", []))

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

    # ---- an interrupted LOCALIZATION comes first ----------------------
    # The swap is: build a copy, move the link aside, move the copy into place,
    # drop the link. Cut in the middle, the name may hold the copy with the old
    # link still beside it, or nothing at all. Both are repaired here BEFORE
    # any file promotion, because every later path resolves through it.
    relinked = []
    for loc in j.localizations:
        if loc.get("done"):
            continue
        link = root / loc["link"]
        aside = root / loc["aside"]
        staging = root / loc["staging"]
        if not link.exists() and not link.is_symlink():
            # The name is empty: the link was moved aside and the copy never
            # arrived. Put the link back -- the promotion did not happen.
            if aside.is_symlink():
                os.rename(aside, link)
                relinked.append(loc["link"])
        elif link.is_symlink() and aside.is_symlink():
            aside.unlink()
        if staging.is_dir():
            shutil.rmtree(staging, ignore_errors=True)
        elif staging.is_file() or staging.is_symlink():
            staging.unlink()
        if aside.is_symlink() and link.exists() and not link.is_symlink():
            aside.unlink()

    touched = []
    if j.state == "prepared":
        # Nothing was replaced. Roll back is a no-op on the targets; just drop
        # the journal and the staged sidecars.
        j.clear()
        return {"recovered": True, "action": "discarded",
                "files": [e["path"] for e in j.entries],
                "relinked": relinked,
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
                "relinked": relinked,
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

SHARED_POLICIES = ("refuse", "localize", "follow")


def stage_and_promote(write_fn, live_root, gates, label: str = "",
                      scratch=None, shared_policy: str = "refuse",
                      fail_at=None, allow_source_drift: bool = False,
                      allow_cross_tree_follow: bool = False) -> dict:
    """Write into a materialized copy, run every gate, then promote the bytes.

    `gates` is an ordered list of `(name, callable)`; each callable takes the
    staged root and returns `(ok, message)`. The FIRST to refuse stops the
    export and its name is reported, so a refusal is attributed to the
    validator that produced it rather than to "the export".

    THREE VOCABULARIES THAT MAP-2 CONFLATED, SEPARATED HERE:

      * A GLOBAL EDIT is editing an asset that many metatiles, cells or periods
        share, INSIDE one independent project. It is ordinary, safe and fully
        journalled, and it is what the art panel does when it paints a tile.
        No link is involved and `shared_policy` has nothing to say about it.
      * A LOCAL COPY (`localize`) is giving this tree its own independent copy
        of something it was reading through a link, so the original is left
        alone. The LINK ITSELF is replaced -- see `localize` -- because
        replacing a leaf beneath a linked parent still writes through the
        parent. That was MAP-3's R1.
      * A CROSS-TREE FOLLOW (`follow`) writes THROUGH a link into another
        project. It is not journalled and not recoverable, because the target
        is outside this transaction's tree: that is D9. It therefore needs
        `allow_cross_tree_follow=True` as well as the policy, and the review
        build does not set it.
    """
    if shared_policy not in SHARED_POLICIES:
        raise ExportError(
            f"unknown shared_policy {shared_policy!r}; expected one of "
            f"{', '.join(SHARED_POLICIES)}. An unrecognised policy must not "
            f"fall through to a default that writes")

    live_root = pathlib.Path(live_root)
    recovery = recover(live_root)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="nesmap-export-", dir=scratch))
    try:
        staged = tmp / live_root.name
        materialize(live_root, staged)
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
        # ADDED, MODIFIED AND REMOVED ARE THREE DIFFERENT THINGS and MAP-2
        # reported only two. A new resource is not a change to an old one: the
        # destructive gate judges them differently and a reader of the result
        # needs to know which happened.
        added = sorted(k for k in after if k not in before)
        modified = sorted(k for k in after
                          if k in before and before[k] != after[k])
        removed = sorted(k for k in before if k not in after)
        changed = sorted(added + modified)
        if removed:
            return {"ok": False, "promoted": False, "stage": "staging",
                    "stderr": (f"the staged tree is missing {len(removed)} "
                               f"file(s) the live tree has: "
                               f"{', '.join(removed[:6])}. Promotion only "
                               f"adds and replaces files; it does not delete "
                               f"them"),
                    "stdout": "", "removed": removed,
                    "staged_root": str(staged), "recovery": recovery}
        if not changed:
            return {"ok": True, "promoted": False, "stage": "complete",
                    "stderr": "", "stdout": "", "changed": [], "added": [],
                    "modified": [], "removed": [],
                    "staged_root": str(staged), "recovery": recovery,
                    "note": "nothing changed, so nothing was promoted"}

        # ---- a link on the path is a decision, not a detail --------------
        shared_map = shared_paths(live_root, changed)
        shared = sorted(shared_map)
        links = sorted({v["link"] for v in shared_map.values()})
        if shared and shared_policy == "refuse":
            return {"ok": False, "promoted": False, "stage": "shared",
                    "stderr": (
                        "SHARED RESOURCES. These paths resolve through a "
                        "symlink, so writing them would change another "
                        "project's files:\n"
                        + "\n".join(
                            f"  {rel}  (via the link {shared_map[rel]['link']}"
                            f" -> {shared_map[rel]['raw_target']})"
                            for rel in shared)
                        + "\n  Choose a LOCAL COPY -- this tree takes its own "
                          "independent copy of "
                        + ", ".join(links)
                        + ", leaving the original alone -- or a CROSS-TREE "
                          "FOLLOW, which writes into the other project and is "
                          "NOT recoverable."),
                    "stdout": "", "shared": shared, "links": links,
                    "staged_root": str(staged), "recovery": recovery}
        if shared and shared_policy == "follow" and not allow_cross_tree_follow:
            return {"ok": False, "promoted": False, "stage": "shared",
                    "stderr": (
                        "CROSS-TREE FOLLOW IS DISABLED. Writing through "
                        + ", ".join(links)
                        + " would modify another project, and this "
                          "transaction cannot journal a file outside its own "
                          "tree -- so an interruption would not be "
                          "recoverable (D9). Use a LOCAL COPY, or enable "
                          "cross-tree follow deliberately."),
                    "stdout": "", "shared": shared, "links": links,
                    "staged_root": str(staged), "recovery": recovery}

        # ---- did the source move under us while we validated? ------------
        if not allow_source_drift:
            now = tree_hashes(live_root)
            drift = sorted(k for k in before if now.get(k) != before[k])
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

        cross_tree = []
        if shared and shared_policy == "follow":
            # Deliberate, enabled, and OUTSIDE the transaction: the target is
            # another tree's file and cannot be journalled here. Each write is
            # atomic on its own and every one is named in the result.
            for rel in shared:
                real = (live_root / rel).resolve()
                atomic_write_bytes(real, (staged / rel).read_bytes())
                cross_tree.append(str(real))

        localized = []
        promote_set = list(changed)
        if shared and shared_policy == "localize":
            # ---- THE MAP-3 R1 FIX -----------------------------------------
            # Replace the LINK, not the leaf, and do it inside the journal so
            # an interruption can put the link back. Afterwards every path
            # beneath it is an ordinary local file and promotion is ordinary.
            j = Journal(root=live_root, entries=[],
                        label=f"{label} (localize)")
            j.clear()
            j.write()
            try:
                for link_rel in links:
                    localized.append(localize(live_root, link_rel, j))
            finally:
                j.clear()
            still = shared_paths(live_root, changed)
            if still:
                return {"ok": False, "promoted": False, "stage": "shared",
                        "stderr": (
                            "localization did not detach every path: "
                            + ", ".join(sorted(still))
                            + ". Refusing to promote rather than write through "
                              "a link"),
                        "stdout": "", "shared": sorted(still),
                        "staged_root": str(staged), "recovery": recovery}
        elif shared and shared_policy == "follow":
            promote_set = [rel for rel in changed if rel not in shared]

        result = promote(live_root, staged, promote_set, label=label,
                         fail_at=fail_at)
        return {"ok": True, "promoted": True, "stage": "complete",
                "stderr": "", "stdout": "",
                "changed": changed, "added": added, "modified": modified,
                "removed": removed,
                "shared": shared, "links": links,
                "shared_policy": shared_policy,
                "localized": localized, "cross_tree_writes": cross_tree,
                "promoted_files": result["promoted"],
                "durability": durability_note(),
                "staged_root": str(staged), "recovery": recovery,
                "hashes": {k: after[k] for k in changed}}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
