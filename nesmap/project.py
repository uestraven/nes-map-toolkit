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
import re
import shutil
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

#: The map kinds Studio offers. The ENGINE HAS NO FIELD FOR ANY OF THEM, so
#: they live in editor metadata and change nothing the compiler sees. They are
#: a way for a designer to say what a map is for, and for Studio to pick
#: sensible defaults; they are not a runtime concept and must never become one.
MAP_KINDS = ("interior", "village", "wilderness", "dungeon", "overworld",
             "custom")

#: Periods a map may belong to. INDEPENDENT IS THE DEFAULT and means exactly
#: that: no sibling maps are created, no time-travel link is inferred, and
#: nothing is written into `$editor.period` at all.
PERIOD_INDEPENDENT = "independent"
PERIODS = (PERIOD_INDEPENDENT, 1, 2, 3)

#: Size presets, in 16x16 map tiles. The NUMBERS ARE THE OFFER, NOT A LICENCE:
#: every one of them still goes through `size_guidance`, which may refuse a
#: preset that does not fit the project it would be added to.
SIZE_PRESETS = (
    ("small_interior", "Small interior", 16, 15),
    ("large_interior", "Large interior", 24, 20),
    ("small_village", "Small village", 32, 24),
    ("large_village", "Large village", 48, 40),
    ("wilderness", "Wilderness", 64, 48),
)


def safe_identifier(display, taken=()) -> str:
    """A friendly name turned into an identifier the engine can carry.

    `"Watermill Village"` becomes `watermill_village`. The result is what the
    map is CALLED in every file; the display name is kept beside it in editor
    metadata and is what the designer sees. A collision gets a numeric suffix
    rather than silently overwriting -- `taken` is every identifier already in
    use, filenames included.
    """
    base = re.sub(r"[^a-z0-9]+", "_", str(display or "").lower()).strip("_")
    if not base:
        raise ProjectError(
            f"{display!r} has no letters or digits in it, so there is no "
            f"identifier to give it")
    if base[0].isdigit():
        base = f"m_{base}"
    taken = set(taken)
    if base not in taken:
        return base
    for n in range(2, 1000):
        candidate = f"{base}_{n}"
        if candidate not in taken:
            return candidate
    raise ProjectError(f"too many maps already called something like {base!r}")


def new_map(name, width, height, terrain, tileset_name, map_id, period=None,
            place=None, palette=0, display_name=None, kind=None,
            spawn=None) -> dict:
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

    `spawn` DEFAULTS TO UNASSIGNED, and that is a deliberate reversal. It used
    to be placed at (1,1) so a new map was "playable from the moment it
    exists", which sounds generous and is a lie: (1,1) is wherever the fill
    terrain happens to be, the designer never chose it, and on a water map it
    is underwater. An unassigned start is represented by the ABSENCE of the
    key -- not by a sentinel coordinate -- so nothing downstream can mistake
    an invented position for an authored one. `SPAWN_MISSING` is already an
    export-blocking error, which is exactly the right consequence.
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
        "init_view": [0, 0],
        "transitions": [],
        "npcs": [],
    }
    if spawn is not None:
        m["spawn"] = [int(spawn[0]), int(spawn[1])]
    meta = {}
    if display_name and str(display_name).strip() != m["name"]:
        meta["display_name"] = str(display_name).strip()
    if kind:
        if kind not in MAP_KINDS:
            raise ProjectError(
                f"{kind!r} is not a map kind. Studio offers: "
                f"{', '.join(MAP_KINDS)}")
        meta["kind"] = kind
    if place:
        meta["place"] = str(place)
    if period is not None and period != PERIOD_INDEPENDENT:
        meta["period"] = int(period)
    if meta:
        meta["$note"] = ("EDITOR-ONLY METADATA. Added by Studio. The engine "
                         "has no field for a display name, a map kind or a "
                         "period, and nothing here reaches the compiler.")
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


def size_guidance(width, height, limits, bank_bytes, existing_bytes=0,
                  existing_maps=0) -> dict:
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

    THE ARITHMETIC IS RECONCILED, not summarised. A designer who is told "it
    will not fit" and nothing else cannot tell whether to shrink the map,
    delete another one, or start a second project -- so the answer carries the
    new map's own cost, the map-table entry it adds, what the project already
    uses, the projected total, and either the bytes left over or the exact
    excess. `fits_empty` says whether the size would have been legal in an
    empty project, which is the difference between "too big" and "too big
    HERE".
    """
    w, h = int(width), int(height)
    from . import capacity
    encoded = capacity.hypothetical(w, h, transitions=0, npcs=0)["total"]
    vw = limits["viewport_metatiles_x"]
    vh = limits["viewport_metatiles_y"]
    w_max = int(limits.get("max_map_width_metatiles", 255))
    h_max = int(limits.get("max_map_height_metatiles", 128))
    per_map = int(limits.get("max_map_encoded_bytes", bank_bytes))
    # THE MAP TABLE'S OWN COST, from the same constant the ledger uses.
    table = capacity.MAP_TABLE_ENTRY_BYTES
    problems, failed = [], []
    if w < vw or h < vh:
        failed.append("screen")
        problems.append(
            f"{w}x{h} is smaller than one screen ({vw}x{vh}); the engine draws "
            f"a whole screen at once, so a map this small cannot be shown")
    if w > w_max:
        failed.append("width")
        problems.append(f"{w} is wider than the engine's maximum of {w_max}")
    if h > h_max:
        failed.append("height")
        problems.append(f"{h} is taller than the engine's maximum of {h_max}")
    if encoded > per_map:
        failed.append("per_map")
        problems.append(
            f"one map may not exceed {per_map} bytes and this one encodes to "
            f"{encoded}; the engine's per-map limit is separate from the "
            f"{bank_bytes}-byte bank, so a map can fit the cartridge and still "
            f"be refused on its own")
    free = bank_bytes - existing_bytes
    cost = encoded + table
    projected = existing_bytes + cost
    if cost > free:
        failed.append("bank")
        problems.append(
            f"it needs {cost} bytes of map storage ({encoded} for the map and "
            f"{table} for its map-table entry) and only {free} are free in the "
            f"bank")
    # Would it have been legal on its own? The difference between a size that
    # is wrong and a size that is merely too big for THIS project.
    fits_empty = not [f for f in failed if f != "bank"] and cost <= bank_bytes
    return {
        "width": w, "height": h,
        "bytes": encoded, "plus_table": table, "total_cost": cost,
        "existing_bytes": existing_bytes, "existing_maps": existing_maps,
        "projected_total": projected,
        "bank_bytes": bank_bytes,
        "free_before": free,
        "free_after": free - cost,
        "remaining": max(0, free - cost),
        "excess": max(0, cost - free),
        "per_map_budget": per_map, "width_max": w_max, "height_max": h_max,
        "viewport": [vw, vh],
        "screen_footprint": [vw, vh],
        "screens": [round(w / vw, 2), round(h / vh, 2)],
        "failed": failed,
        "fits_empty": fits_empty,
        "fits_here": not problems,
        "problems": problems, "ok": not problems,
    }


# ==================================================== a project of one's own

#: WHERE A NEW PROJECT MAY BE CREATED, relative to the repository. Not `build/`
#: -- qualification wipes that and the assignment says to keep new projects out
#: of disposable and test directories -- and not `review/`, which holds the
#: Executive's samples and is protected by the qualification integrity check.
#: `projects/` exists for authored work and nothing automated writes there.
PROJECT_ROOTS = ("projects",)

#: The engine dependencies a resource tree must carry to compile at all. These
#: are COPIED into a new project (never linked), so no save it performs can
#: reach the engine checkout or any other project.
COMPAT_DIRS = ("sprites", "characters", "battle")

#: The file that says a directory is a Studio project and who it belongs to.
IDENTITY = "project-identity.json"


class ProjectExists(ProjectError):
    """The name is taken. Refused loudly rather than merged into."""


def project_roots(repo_root) -> list:
    return [pathlib.Path(repo_root) / r for r in PROJECT_ROOTS]


def within_approved_root(repo_root, path) -> bool:
    """Is `path` inside an approved local root? SYMLINKS RESOLVED FIRST.

    A path that merely looks like `projects/mine` but is a link to somewhere
    else is not inside the approved root, and resolving before comparing is the
    whole point: this function is the boundary, not a name check.
    """
    path = pathlib.Path(path)
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    resolved = probe.resolve() / path.relative_to(probe) if probe != path \
        else probe.resolve()
    for root in project_roots(repo_root):
        try:
            resolved.relative_to(root.resolve() if root.exists() else root)
            return True
        except ValueError:
            continue
    return False


def create_project(repo_root, name, starter, engine_limits=None,
                   tileset_name="starter", first_map=None) -> dict:
    """An INDEPENDENT writable workspace, with nothing inherited but artwork.

    WHAT IT GETS: the engine dependencies a resource tree needs to compile at
    all (sprites, the character roster, battle data), a starter tileset with
    its tile sheet, an empty `maps/`, and an identity file.

    WHAT IT DOES NOT GET, stated as a list because each one was a thing the
    first design copied by accident: no maps, no characters, no transitions,
    no landmarks, no declared routes, no pins, no stamps, no history, no
    project save, no export, and no `$editor` metadata of anybody else's.
    A new project is new.

    NOTHING IS LINKED. Every file is copied with its content, so a save in this
    project cannot reach the engine checkout, the source fixtures, or another
    project -- the same rule the review copies follow, for the same reason.

    ITS FIRST MAP IS CREATED IN THE SAME ACT, and that is a decision worth
    stating. A resource tree with no maps is not something the rest of the
    toolkit can open -- every reader assumes a map to look at -- and the
    alternative, making the open document nullable everywhere, trades one
    honest constraint for a nullable in several hundred places. So the New
    Project dialog collects the first map too, and the whole thing is built in
    a STAGING DIRECTORY and renamed into place only when it is complete: a
    failed creation leaves no project at all, rather than an incoherent one.
    """
    from . import engineio, export
    repo_root = pathlib.Path(repo_root)
    display = str(name or "").strip()
    if not display:
        raise ProjectError("a project needs a name")
    ident = safe_identifier(display)
    out = project_roots(repo_root)[0] / ident

    if not within_approved_root(repo_root, out):
        raise ProjectError(
            f"{out} is outside the approved project roots "
            f"({', '.join(PROJECT_ROOTS)})")
    if out.exists():
        raise ProjectExists(
            f"{out} already exists. Pick another name -- Studio will not "
            f"write into, merge with or replace an existing project.")
    # A LINK WHERE THE PROJECT WOULD GO is refused rather than followed: the
    # directory would be created somewhere else entirely.
    if out.is_symlink() or out.parent.is_symlink():
        raise ProjectError(
            f"{out}: a symlink sits on that path. Studio will not create a "
            f"project through a link, because the files would land somewhere "
            f"else.")

    starter = pathlib.Path(starter)
    src_ts = engineio.resource_root_tileset(starter)
    ts = engineio.load_tileset(src_ts)
    sheet_rel = ts["tile_sheet"]
    if not (starter / sheet_rel).exists():
        raise ProjectError(f"{starter}: the starter tileset's tile sheet "
                           f"{sheet_rel!r} is missing")

    staging = out.parent / f".{ident}.creating"
    if staging.exists():
        shutil.rmtree(staging)
    try:
        staging.mkdir(parents=True)
        (staging / "maps").mkdir()
        for sub in COMPAT_DIRS:
            if (starter / sub).exists():
                export.materialize(starter / sub, staging / sub)

        new_sheet = f"tiles/{tileset_name}.tiles"
        (staging / "tiles").mkdir(exist_ok=True)
        shutil.copyfile(starter / sheet_rel, staging / new_sheet)
        (staging / "tilesets").mkdir(exist_ok=True)
        fresh = {k: v for k, v in ts.items() if not k.startswith("_")}
        fresh["name"] = tileset_name
        fresh["tile_sheet"] = new_sheet
        fresh["$comment"] = (
            f"STARTER TILESET for the Studio project {display!r}. The artwork "
            f"is a COPY of the toolkit's own provisional tileset "
            f"({ts.get('name')!r} from {starter.name}); it carries no map, "
            f"character, landmark, route or pin from anywhere. Edit it freely "
            f"-- nothing outside this project shares it.")
        engineio.write_text_atomic(staging / "tilesets" / f"{tileset_name}.json",
                                   engineio.dump_json(fresh))

        (staging / IDENTITY).write_text(engineio.dump_json({
            "display_name": display,
            "identifier": ident,
            "created_at": _now(),
            "created_by": "NES Map Toolkit Studio",
            "starter_tileset": tileset_name,
            "starter_source": str(starter),
            "inherited": [],
            "$note": ("This directory is an independent Studio project. No "
                      "file in it is a symlink, so no save it performs can "
                      "reach the engine, the source fixtures or another "
                      "project."),
        }))

        made = []
        if first_map:
            spec = dict(first_map)
            mdisplay = str(spec.pop("name", "")).strip()
            mident = safe_identifier(mdisplay or "map_1")
            terrain = spec.pop("terrain", None)
            names = [mt["name"] for mt in (fresh.get("metatiles") or [])]
            if not names:
                raise ProjectError(
                    "the starter tileset has no metatiles, so there is "
                    "nothing to fill a first map with")
            if terrain is None:
                terrain = "grass" if "grass" in names else names[0]
            if terrain not in names:
                raise ProjectError(
                    f"{terrain!r} is not a metatile in the starter tileset. "
                    f"It has: {', '.join(sorted(names))}")
            fill = next(mt for mt in fresh["metatiles"]
                        if mt["name"] == terrain)
            if engine_limits is not None:
                guide = size_guidance(
                    spec.get("width", 32), spec.get("height", 24),
                    engine_limits, spec.pop("bank_bytes", 8192),
                    existing_bytes=0, existing_maps=0)
                if guide["problems"]:
                    raise ProjectError("; ".join(guide["problems"]))
            record = new_map(
                mident, spec.get("width", 32), spec.get("height", 24),
                terrain, tileset_name=tileset_name, map_id=0,
                palette=int(fill.get("palette", 0)),
                display_name=mdisplay or mident,
                kind=spec.get("kind"), period=spec.get("period"),
                spawn=None)
            engineio.save_map(record, staging / "maps" / f"{mident}.json")
            made.append({"name": mident, "display_name": mdisplay or mident,
                         "terrain": terrain,
                         "width": record["width"], "height": record["height"]})

        leftover = [str(p.relative_to(staging)) for p in staging.rglob("*")
                    if p.is_symlink()]
        if leftover:
            raise ProjectError(
                f"the new project would contain symlinks, which is exactly "
                f"what it must not: {leftover[:3]}")
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return {"ok": True, "root": str(out), "identifier": ident,
            "display_name": display, "tileset": tileset_name,
            "maps": made, "copied": list(COMPAT_DIRS) + ["tilesets", "tiles"]}


def list_projects(repo_root) -> list:
    """Every project in the approved roots, newest first."""
    out = []
    for root in project_roots(repo_root):
        if not root.is_dir():
            continue
        for p in sorted(root.iterdir()):
            if not p.is_dir() or not (p / "maps").is_dir():
                continue
            meta = {}
            if (p / IDENTITY).is_file():
                try:
                    meta = json.loads((p / IDENTITY).read_text())
                except ValueError:
                    meta = {}
            out.append({
                "root": str(p),
                "name": meta.get("display_name") or p.name,
                "identifier": p.name,
                "created_at": meta.get("created_at"),
                "maps": len(sorted((p / "maps").glob("*.json"))),
                "has_project_save": has_save(p),
            })
    out.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return out
