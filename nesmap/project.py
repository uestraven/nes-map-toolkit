"""The editable project: unfinished work, saved as a first-class thing.

THE DISTINCTION THIS MODULE EXISTS TO MAKE. Until now a Studio "save" was an
export: it validated, compiled, and promoted. That is the right contract for a
playable result and the wrong one for a working afternoon. A designer who
builds a cottage over a character has made a map that is unfinished, not a map
that is wrong -- and there was nowhere to put it except a draft labelled
`DRAFT -- NOT A PROJECT`.

So there are now two separate things, with two separate guarantees:

  THE PROJECT SAVE    `<project>/.nesmap-studio/project/`
      The editable state, written atomically, WITH its unresolved gameplay
      conflicts, with no validation and no compiler. It works offline and on a
      host with no engine at all. A map that fails gameplay validation is still
      a perfectly valid editable project.

  THE LAST VALIDATED EXPORT    `<project>/maps`, `tilesets`, `tiles`, ...
      The resource tree itself. Only ever replaced by a gated promotion, so the
      last playable export stays intact until the designer deliberately
      replaces it with another validated one. A refused export changes nothing
      here and loses nothing there.

OPENING AN EXISTING RESOURCE TREE PRESERVES IT. A project save never writes the
resource tree, so pointing Studio at somebody's assets and editing them cannot
damage them: the edits land in `.nesmap-studio/project/` and the tree is
replaced only when an export passes every gate.

WHY IT REUSES THE EXPORT MACHINERY. `export.stage_and_promote` with no gates
gives staging, a journal, per-file atomic replacement and recovery -- the same
protections the export path has, which is the point: an interrupted project
save must not be able to leave a half-written map behind either.
"""

from __future__ import annotations

import copy
import json
import pathlib
import time

from . import engineio, export

#: Inside `.nesmap-studio/`, beside the stamp library.
PROJECT_DIR = "project"
RECORD = "project.json"

#: The editable project's own format. Bumped when the layout changes in a way
#: an older build could misread; a newer record is refused rather than guessed.
VERSION = 1


class ProjectError(Exception):
    """A project that cannot be read or written, with an actionable reason."""


def store_root(root) -> pathlib.Path:
    return pathlib.Path(root) / export.EDITOR_DIR / PROJECT_DIR


def record_path(root) -> pathlib.Path:
    return pathlib.Path(root) / export.EDITOR_DIR / RECORD


# ------------------------------------------------------------- the record --

def read_record(root) -> dict:
    """The project's own notes: when it was saved, and what was last exported."""
    path = record_path(root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(
            f"{path}: the project record could not be read -- {exc}. The "
            f"editable maps under {store_root(root)} are untouched; move this "
            f"file aside to open the project without its history.") from exc
    got = int(data.get("version", 0))
    if got > VERSION:
        raise ProjectError(
            f"{path}: this project was saved by a newer build (format {got}, "
            f"this build reads {VERSION}). Opening it could misread the work; "
            f"use the newer build, or move the file aside to start fresh.")
    return data


def write_record(root, **fields) -> dict:
    """Merge fields into the record and write it atomically."""
    data = read_record(root)
    data.update(fields)
    data["version"] = VERSION
    path = record_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    engineio.write_text_atomic(path, json.dumps(data, indent=1) + "\n")
    return data


# -------------------------------------------------------------- the save --

def saved_files(root) -> dict:
    """`{relative path: sha256}` of the editable project save, if any."""
    store = store_root(root)
    if not store.is_dir():
        return {}
    return export.tree_hashes(store)


def save(root, write_fn, label="project save", fail_at=None) -> dict:
    """Write the editable project. NO GATES, NO COMPILER, NO VALIDATION.

    `write_fn(tree)` is the session's own writer -- the same one the export
    path uses -- so the two cannot disagree about what the edits are.

    The store is seeded from the resource tree the first time, so a project
    save is a complete, openable tree rather than a sparse overlay: a designer
    who copies `.nesmap-studio/project/` somewhere has a whole project.
    """
    root = pathlib.Path(root)
    store = store_root(root)
    first = not store.is_dir()
    if first:
        store.parent.mkdir(parents=True, exist_ok=True)
        # MATERIALIZED, so the store contains no link into the resource tree or
        # anywhere else: editing the project can never write back through one.
        export.materialize(root, store, skip=(export.EDITOR_DIR,))

    res = export.stage_and_promote(write_fn, store, gates=[], label=label,
                                   fail_at=fail_at)
    if not res["ok"]:
        raise ProjectError(
            f"the project save was refused at the {res.get('stage')} stage: "
            f"{res.get('stderr', '').strip() or 'no reason given'}. Nothing "
            f"was written; your edits are still open.")
    return {"ok": True, "store": str(store), "seeded": first,
            "changed": res.get("modified", []) + res.get("added", []),
            "files": saved_files(root)}


def has_save(root) -> bool:
    return store_root(root).is_dir()


def load_root(root) -> pathlib.Path:
    """Where to read the project from: the save if there is one, else the tree.

    The RESOURCE TREE IS THE FALLBACK, not the other way round. A project that
    has never been saved opens from its last validated export, which is what a
    designer means by "open my project" the first time.
    """
    store = store_root(root)
    return store if store.is_dir() else pathlib.Path(root)


def discard(root) -> dict:
    """Throw the editable save away and fall back to the validated export.

    Deliberately NOT called by anything automatic. Reverting to the last
    playable export is a decision, and the project save is the only copy of
    whatever is not in it.
    """
    store = store_root(root)
    if not store.is_dir():
        return {"discarded": False, "why": "there is no project save"}
    stamp = store.with_name(f"{PROJECT_DIR}-discarded-{int(time.time())}")
    store.rename(stamp)
    write_record(root, discarded_to=str(stamp), discarded_at=_now())
    return {"discarded": True, "moved_to": str(stamp),
            "why": "kept rather than deleted: it is the only copy of anything "
                   "not in the last export"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------- the export record --

def note_export(root, *, maps, revision, ledger, engine, ok=True,
                refused_by=None, errors=()) -> dict:
    """Record what was exported, or what refused to be.

    IDENTIFY EXACTLY WHAT WAS EXPORTED, which is not the same as "a save
    happened": the maps, the content revision they were at, the byte ledger and
    the engine that compiled them.
    """
    entry = {
        "at": _now(),
        "ok": bool(ok),
        "maps": sorted(maps or []),
        "revision": revision,
        "ledger": {k: v for k, v in (ledger or {}).items() if k != "maps"},
        "engine": engine,
        "refused_by": refused_by,
        "errors": [str(e) for e in (errors or [])][:40],
        # STATED, BECAUSE IT IS THE THING PEOPLE ASSUME. Promoting validated
        # resources is not building a cartridge.
        "note": ("validated engine resources were written. This is NOT a ROM: "
                 "building one is a separate step in the engine's own "
                 "Makefile."),
    }
    data = read_record(root)
    history = list(data.get("exports") or [])
    history.append(entry)
    write_record(root, exports=history[-20:],
                 last_export=entry if ok else data.get("last_export"),
                 last_export_attempt=entry)
    return entry


def last_export(root) -> dict:
    return read_record(root).get("last_export") or {}


# ------------------------------------------------------------- the recents --

def remember(recents_path, root, name=None, kind="project") -> list:
    """A short list of recently opened projects, newest first.

    Stored beside the drafts rather than inside any one project, because it is
    about the designer and not about a project.
    """
    path = pathlib.Path(recents_path)
    try:
        data = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    entries = [e for e in (data.get("recents") or [])
               if e.get("path") != str(root)]
    entries.insert(0, {"path": str(root),
                       "name": name or pathlib.Path(root).name,
                       "kind": kind, "at": _now()})
    data["recents"] = entries[:10]
    path.parent.mkdir(parents=True, exist_ok=True)
    engineio.write_text_atomic(path, json.dumps(data, indent=1) + "\n")
    return data["recents"]


def recents(recents_path) -> list:
    path = pathlib.Path(recents_path)
    try:
        data = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return []
    out = []
    for e in data.get("recents") or []:
        p = pathlib.Path(e.get("path", ""))
        out.append(dict(e, exists=p.is_dir(),
                        has_project_save=has_save(p) if p.is_dir() else False))
    return out


# ----------------------------------------------------------- new projects --

def new_map(name, width, height, terrain, tileset_name, map_id, period=None,
            place=None, palette=0) -> dict:
    """A blank authored map. NOTHING IS COPIED FROM A DEMONSTRATION.

    No characters, no transitions, no story. `npcs` is initialised to an empty
    list rather than omitted, because the field is required and a map without
    it is one the compiler rejects for a reason that reads like a bug.

    `palette` IS REQUIRED TOO, and leaving it out was exactly that kind of bug:
    a map created in Studio saved as a project perfectly well and then could
    not be exported at all, because the validator refuses `palette is None,
    expected 0-3`. A project save has no gates, so nothing said so until an
    export was attempted -- which is how it survived a whole revision. The
    caller passes the fill terrain's own palette, so a grass map gets grass's.
    """
    if not name or not str(name).strip():
        raise ProjectError("a map needs a name")
    rows = ["".join("." for _ in range(width)) for _ in range(height)]
    m = {
        "id": int(map_id),
        "name": str(name).strip(),
        "tileset": tileset_name,
        "palette": int(palette),
        "width": int(width),
        "height": int(height),
        "legend": {".": terrain},
        "rows": rows,
        # A START IS A PLAYABLE PREREQUISITE, not a nicety. One is placed at a
        # sensible cell so a new map is playable from the moment it exists,
        # and the designer can move it.
        "spawn": [min(1, width - 1), min(1, height - 1)],
        "init_view": [0, 0],
        "transitions": [],
        "npcs": [],
    }
    meta = {}
    if place:
        meta["place"] = str(place)
    if period is not None:
        meta["period"] = int(period)
    if meta:
        meta["$note"] = ("EDITOR-ONLY METADATA. Added by Studio when this map "
                         "was created as part of a period set.")
        m["$editor"] = meta
    return m


def next_map_id(maps) -> int:
    """The next dense id. The engine's map table has to be dense from zero."""
    used = sorted({int(m.get("id", 0)) for m in maps})
    nxt = 0
    for i in used:
        if i == nxt:
            nxt += 1
        elif i > nxt:
            break
    return nxt


def size_guidance(width, height, limits, bank_bytes, existing_bytes=0) -> dict:
    """What a map of this size will cost, before it is created.

    FOUR CONSTRAINTS, ALL OF THEM, AND ALL FROM THE ENGINE'S OWN CONFIGURATION.
    A map has to clear every one of these or the compiler refuses it after the
    designer has drawn it:

      1. at least one screen, or the engine cannot show it;
      2. no wider than `max_map_width_metatiles`;
      3. no taller than `max_map_height_metatiles`;
      4. no bigger than `max_map_encoded_bytes` ON ITS OWN -- a PER-MAP limit,
         separate from the bank;
      5. and small enough to fit what is left of the bank, map table included.

    NUMBERS 3 AND 4 WERE MISSING AND IT MATTERED. The height maximum was the
    literal 128 rather than the configured one, and the per-map budget was not
    checked at all -- so a 61x128 map (8,087 bytes) passed this function,
    because it fits the 8,192-byte bank, and was then REFUSED BY THE COMPILER
    for exceeding the 8,000-byte per-map budget. The largest legal map of full
    height is 60x128, at 7,959.
    """
    w, h = int(width), int(height)
    from . import capacity
    encoded = capacity.hypothetical(w, h, transitions=0, npcs=0)["total"]
    vw = limits["viewport_metatiles_x"]
    vh = limits["viewport_metatiles_y"]
    w_max = int(limits.get("max_map_width_metatiles", 255))
    h_max = int(limits.get("max_map_height_metatiles", 128))
    per_map = int(limits.get("max_map_encoded_bytes", bank_bytes))
    problems = []
    if w < vw or h < vh:
        problems.append(
            f"{w}x{h} is smaller than one screen ({vw}x{vh}); the engine draws "
            f"a whole screen at once, so a map this small cannot be shown")
    if w > w_max:
        problems.append(f"{w} is wider than the engine's maximum of {w_max}")
    if h > h_max:
        problems.append(f"{h} is taller than the engine's maximum of {h_max}")
    if encoded > per_map:
        problems.append(
            f"one map may not exceed {per_map} bytes and this one encodes to "
            f"{encoded}; the engine's per-map limit is separate from the "
            f"{bank_bytes}-byte bank, so a map can fit the cartridge and still "
            f"be refused on its own")
    free = bank_bytes - existing_bytes
    if encoded + 2 > free:
        problems.append(
            f"it needs {encoded + 2} bytes of map storage and only {free} are "
            f"free in the bank")
    return {"bytes": encoded, "plus_table": 2, "free_before": free,
            "free_after": free - encoded - 2,
            "per_map_budget": per_map, "width_max": w_max, "height_max": h_max,
            "problems": problems, "ok": not problems}
