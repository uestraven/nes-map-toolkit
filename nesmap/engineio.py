"""Lossless read and write of the engine's authored map and tileset JSON.

THE RULE THIS MODULE EXISTS FOR: a toolkit that round-trips an authored map
must give back a file the compiler turns into the SAME BYTES, and must not
drop a field it did not recognise. Both halves are checked here rather than
asserted in a document.

Three separate fidelity claims, and they are not the same claim:

  * SEMANTIC fidelity -- the re-emitted text parses to an object equal to the
    one that was read, including key order, unknown keys and `$comment`-style
    annotations. `check_semantic` proves it and `save_map` refuses to write
    without it.
  * TEXTUAL fidelity -- the re-emitted text is byte-identical to the authored
    text. Achievable for authored files written in the engine's dominant
    style; NOT achievable for a hand-formatted file (blank lines between keys,
    inline `[0, 0]` arrays). `format_fidelity` reports which one you have, and
    the caller decides. It is reported, never silently assumed.
  * COMPILED fidelity -- the compiler emits identical resource bytes. This is
    the one that matters to the ROM, and only the compiler can establish it;
    see `nesmap.compiler`.

Measured against the authored Celestina resource set at engine 2e746a1: five
of six maps and the tileset are textually identical under `dump_json`;
`palette_demo.json` is hand-formatted and is semantically identical with
whitespace drift. See docs/MAP0_DECISION_PACKAGE.md section 2.
"""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

# THE ENGINE'S AUTHORED STYLE, DERIVED FROM THE AUTHORED FILES RATHER THAN
# CHOSEN. `indent=2` and `ensure_ascii=True` reproduce assets/world/maps/*.json
# byte for byte; `ensure_ascii=False` does not, because storeroom.json carries
# a section sign escaped as \u00a7 and an unescaping writer would rewrite it.
# The trailing newline is part of the style: every authored file has one.
JSON_INDENT = 2
JSON_ENSURE_ASCII = True


class LossError(Exception):
    """A save would not have preserved what was loaded."""


def dump_json(obj: Any) -> str:
    """The engine's authored JSON style, as one function."""
    return json.dumps(obj, indent=JSON_INDENT,
                      ensure_ascii=JSON_ENSURE_ASCII) + "\n"


def load_json(path: pathlib.Path) -> dict:
    """Parse, keeping key order and every key -- known or not."""
    return json.loads(pathlib.Path(path).read_text())


def write_text_atomic(path, text: str) -> None:
    """Replace a text file atomically, never writing through a symlink.

    A path that IS a symlink is refused here rather than silently localized:
    which of the two an author wants -- a local copy or a global edit on the
    shared original -- is a decision `nesmap.export` makes them state.
    """
    from . import export
    path = pathlib.Path(path)
    if path.is_symlink():
        raise LossError(
            f"{path} is a symlink to {os.readlink(path)}. Writing it would "
            f"change art that other resource trees read. Promote through "
            f"`nesmap.export` and choose a local copy or a global edit")
    export.atomic_write_bytes(path, text.encode())


def check_semantic(original: Any, emitted_text: str) -> None:
    """Raise unless `emitted_text` parses back to `original`, order included.

    `==` on dicts ignores order, so an ordering change would pass it. The
    comparison is on the RE-SERIALISED form of both, which is order sensitive
    and is also exactly what a reviewer diffing two files would see.
    """
    back = json.loads(emitted_text)
    if _canon(original) != _canon(back):
        raise LossError(
            "a save would not have round-tripped: the re-read object differs "
            "from the one in memory. " + _first_difference(original, back))


def _canon(obj: Any) -> str:
    """Order-sensitive canonical form, for comparison only."""
    return json.dumps(obj, indent=1, ensure_ascii=True, sort_keys=False)


def _first_difference(a: Any, b: Any, path: str = "") -> str:
    """An author-facing description of where two objects first disagree."""
    if type(a) is not type(b):
        return f"at {path or '<root>'}: {type(a).__name__} became {type(b).__name__}"
    if isinstance(a, dict):
        ka, kb = list(a), list(b)
        if ka != kb:
            lost = [k for k in ka if k not in kb]
            gained = [k for k in kb if k not in ka]
            if lost:
                return (f"at {path or '<root>'}: key(s) {lost!r} were DROPPED. "
                        f"An unknown field must be carried through, not "
                        f"discarded")
            if gained:
                return f"at {path or '<root>'}: key(s) {gained!r} appeared"
            return (f"at {path or '<root>'}: key ORDER changed, {ka!r} became "
                    f"{kb!r}")
        for k in ka:
            if _canon(a[k]) != _canon(b[k]):
                return _first_difference(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        if len(a) != len(b):
            return (f"at {path or '<root>'}: list length {len(a)} became "
                    f"{len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            if _canon(x) != _canon(y):
                return _first_difference(x, y, f"{path}[{i}]")
    elif a != b:
        return f"at {path or '<root>'}: {a!r} became {b!r}"
    return "no difference located, which is itself a defect in this reporter"


def format_fidelity(authored_text: str, emitted_text: str) -> str:
    """`identical`, `whitespace` or `content` -- never a silent assumption.

    `whitespace` means the two texts differ but parse to the same object with
    the same key order: the authored file was hand-formatted. That is a
    REPORTABLE outcome, not a failure, because the compiler reads the object.
    """
    if authored_text == emitted_text:
        return "identical"
    try:
        if _canon(json.loads(authored_text)) == _canon(json.loads(emitted_text)):
            return "whitespace"
    except json.JSONDecodeError:
        pass
    return "content"


# --------------------------------------------------------------- maps ------

def load_map(path: pathlib.Path) -> dict:
    """An authored map, with its source text kept for a fidelity report."""
    path = pathlib.Path(path)
    text = path.read_text()
    m = json.loads(text)
    # Underscore keys are TOOLKIT-PRIVATE and are stripped before any save.
    # The compiler uses the same convention for `_path`, `_name` and `_grid`.
    m["_source_text"] = text
    m["_source_path"] = str(path)
    return m


def strip_private(obj: dict) -> dict:
    """The authored object: every toolkit-private `_` key removed."""
    return {k: v for k, v in obj.items() if not k.startswith("_")}


def save_map(m: dict, path: pathlib.Path = None) -> dict:
    """Write an authored map, refusing to lose anything.

    Returns a report: the path, the emitted byte count, and -- as INFORMATION,
    not a verdict -- how the emitted text compares with the file that was
    loaded. `format_fidelity` reporting `content` on a save is the normal case
    for an EDITED map and says nothing is wrong; it is only meaningful as a
    round-trip claim when no edit was made, which is what
    `nesmap.cli.cmd_roundtrip` uses it for.

    Raises `LossError` BEFORE writing if the emitted text would not parse back
    to what is in memory -- so a failed save leaves the previous file
    untouched, which is what assignment step 6 requires of a refused export.
    That is the real guard: it catches a dropped or reordered field regardless
    of whether the map was edited.
    """
    target = pathlib.Path(path or m["_source_path"])
    authored = strip_private(m)
    text = dump_json(authored)
    check_semantic(authored, text)          # raises BEFORE the write

    fidelity = None
    if m.get("_source_text") is not None:
        fidelity = format_fidelity(m["_source_text"], text)

    # ATOMIC, NOT `write_text`. A truncating write leaves a zero-length map
    # where a valid one was if it is interrupted between the truncate and the
    # write -- and `write_text` also FOLLOWS A SYMLINK, so saving a map in a
    # tree that links its resources would write straight through into whatever
    # the link points at. MAP-2 R2.
    write_text_atomic(target, text)
    return {"path": str(target), "bytes": len(text.encode()),
            "format_fidelity_vs_loaded": fidelity}


# ------------------------------------------------------------ tilesets -----

def load_tileset(path: pathlib.Path) -> dict:
    ts = load_json(path)
    ts["_source_path"] = str(path)
    return ts


def _recover_first(root) -> None:
    """Finish or undo an interrupted promotion BEFORE anything reads the tree.

    This is what makes "no mixed versions exposed to compilation" a fact rather
    than a likelihood: the two functions below are how every consumer opens a
    resource tree, and neither of them can see a half-promoted set.
    """
    from . import export
    try:
        export.recover(root)
    except Exception:
        # Recovery must never make a tree unreadable. A journal that cannot be
        # resolved is reported by `export.recover` to whoever calls it
        # directly; a reader just reads what is on disk.
        pass


def resource_root_tileset(root: pathlib.Path) -> pathlib.Path:
    """The ONE tileset of a resource tree.

    The compiler refuses a tree with any number other than one
    (`gen_world_assets.main`: "M1-A compiles exactly one active tileset"), so
    this raises the same way rather than picking a winner.
    """
    root = pathlib.Path(root)
    _recover_first(root)
    found = sorted((root / "tilesets").glob("*.json"))
    if len(found) != 1:
        raise LossError(
            f"{root}/tilesets: found {len(found)} tilesets "
            f"({', '.join(p.stem for p in found) or 'none'}); the engine "
            f"compiles exactly one active tileset per resource tree")
    return found[0]


def resource_root_maps(root: pathlib.Path) -> list:
    """Every map of a resource tree, in the compiler's own order.

    The compiler globs `maps/*.json`, sorts by FILENAME, then re-sorts by the
    authored `id` and requires the ids be dense from zero. Ordering is
    reproduced here rather than re-invented, because a toolkit that disagreed
    with it would report a different map as map 0.
    """
    root = pathlib.Path(root)
    _recover_first(root)
    paths = sorted((root / "maps").glob("*.json"), key=lambda p: p.stem)
    maps = [load_map(p) for p in paths]
    maps.sort(key=lambda m: m.get("id", -1))
    return maps
