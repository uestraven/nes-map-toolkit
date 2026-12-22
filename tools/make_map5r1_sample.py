#!/usr/bin/env python3
"""Build the MAP-5-R1 playtest sample: a village you can walk in five minutes.

    python3 tools/make_map5r1_sample.py --engine build/engine-m2f6

WHAT IT BUILDS. One small village with a street, a cottage whose door is linked
to its own interior, a resident inside with a drafted line, a planning marker
to open, and a synthesised preview track on each map. Everything is made
through the same `Session` methods the browser calls, so the sample is a thing
a designer could have authored in an afternoon rather than a hand-written file.

DISPOSABLE BY CONSTRUCTION. It is written under `build/`, which `tools/run_all.py`
regenerates and nothing else reads; re-running replaces it. It is NOT written to
`review/` or `projects/`, because a sample that overwrote authored work would be
the one unforgivable thing a sample can do.

THE SOUND IS SYNTHESISED HERE, by `tools/make_test_sound.py`, from arithmetic.
There is no third-party audio in this toolkit, and no audio of any kind reaches
a ROM: a preview track is editor metadata the compiler never reads.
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

import make_test_sound                                        # noqa: E402
import samples                                                # noqa: E402
from nesmap import (compiler, export, project as project_mod,  # noqa: E402
                    session as session_mod)

#: THE SAME GUARD THE REVIEW SAMPLE USES. `--out` is a path the caller names,
#: and this tool removes it, so it goes through the one function that will not
#: remove anything it cannot prove it made. Absent or unreadable metadata means
#: PROTECTED -- see tools/samples.py.
STAMP = ".nesmap-map5r1-sample.json"

VILLAGE_W, VILLAGE_H = 24, 20
INTERIOR_W, INTERIOR_H = 16, 15

#: The cottage, dragged out as a building the way a designer would.
COTTAGE = ("cottage", 9, 6, 5, 5)
#: Its door square, and the square outside it the player stands on.
DOOR_AT = [11, 10]
OUTSIDE = [11, 11]
#: Inside: where the player arrives, and the return door under it.
ARRIVE_IN = [8, 12]
RETURN_AT = [8, 13]
#: The resident, and the square the player stands on to speak to them.
RESIDENT_AT = [8, 8]
STAND_BY = [8, 9]
INTERACT_ID = 4
#: Two pages, each inside Studio's 28-character draft line and 96-character
#: total. Studio's limits, not the engine's -- the engine declares none,
#: because it has no dialogue system to declare one for.
LINE = "Mind the step on the way|in. The flour went east|with the miller's lad."
#: Where the player starts: on the street, clear of the cottage and its door.
VILLAGE_START = [3, 14]
#: One temporary object, inside, to open once.
CHEST_AT = [4, 4]


def fingerprint(root) -> dict:
    return export.tree_hashes(root, skip=(export.JOURNAL_DIR,
                                          export.EDITOR_DIR, STAMP))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--out", default="build/map5r1/sample")
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--rules", default="rules/watermill-starter.json")
    ap.add_argument("--buildings", default="rules/watermill-buildings.json")
    ap.add_argument("--force", action="store_true",
                    help="replace a sample that has been edited (it is moved "
                         "aside, never deleted)")
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    engine_path = here(a.engine)
    try:
        engine = compiler.EngineRef.discover(engine_path)
    except compiler.CompilerError as exc:
        print(f"error: {exc}\n\n"
              f"  --engine must point at an engine tree. For a pristine one:\n"
              f"      python3 tools/extract_engine.py --tag m2f6-complete",
              file=sys.stderr)
        return 2

    repo = here(a.out)
    rc = samples.guard(repo, STAMP, fingerprint, a.force,
                       what="playtest sample")
    if rc:
        return rc
    (repo / "projects").mkdir(parents=True)

    # ---- 1. a village ---------------------------------------------------
    made = project_mod.create_project(
        repo, "Thornbury", here(a.source),
        engine_limits=engine.limits(),
        first_map={"name": "Thornbury Street", "width": VILLAGE_W,
                   "height": VILLAGE_H, "terrain": "grass", "kind": "village",
                   "bank_bytes": engine.bank_bytes()})
    root = pathlib.Path(made["root"])
    s = session_mod.Session(root, engine, draft_root=repo / "drafts")
    s.load_rules(here(a.rules))
    s.load_presets(here(a.buildings))
    s.apply_provision()
    village = s.doc.name

    # ---- 2. a street, so there is somewhere to walk ---------------------
    # A NEW PROJECT'S FIRST MAP CARRIES ONLY ITS FILL. Giving it a legend
    # character for the path is one undoable step and paints nothing, which
    # is exactly what the New Map palette does for a designer.
    s.add_legend_entry("path")
    s.stroke([[1, 14], [VILLAGE_W - 2, 14]])
    s.stroke([[11, 14], [11, 11]])
    s.set_spawn(VILLAGE_START)

    # ---- 3. a cottage, and its interior ---------------------------------
    s.building_place(*COTTAGE)
    out = s.create_map("Thornbury Cottage", INTERIOR_W, INTERIOR_H,
                       terrain="floor", kind="interior")
    interior = out["name"]
    s.open_map(interior)
    s.set_spawn(ARRIVE_IN)

    # ---- 4. the door, both ends in one act ------------------------------
    s.open_map(village)
    pv = s.door_preview(DOOR_AT, interior, ARRIVE_IN, "up",
                        back_at=RETURN_AT, back_enter=OUTSIDE,
                        back_facing="down")
    if not pv["ok"]:
        for b in pv["blocked"]:
            print(f"  BLOCKED: {b}", file=sys.stderr)
        return 1
    s.link_doors(DOOR_AT, interior, ARRIVE_IN, "up",
                 back_at=RETURN_AT, back_enter=OUTSIDE, back_facing="down",
                 note="the cottage door")

    # ---- 5. a resident, with something to say ---------------------------
    s.open_map(interior)
    s.add_npc("tanner", RESIDENT_AT, facing="down", behaviour="still")
    idx = next(n["index"] for n in s.npcs() if n["name"] == "tanner")
    for field, value in (("solid", True), ("facing", "down"),
                         ("behaviour", "still"),
                         ("interact", INTERACT_ID)):
        s.set_npc_field(idx, field, value)
    s.set_dialogue_draft(INTERACT_ID, LINE, speaker="tanner")

    # ---- 6. one temporary object ----------------------------------------
    s.add_marker("chest", CHEST_AT, label="Under the bench",
                 properties={"contents": "a brass key", "opens": "once"})

    # ---- 7. preview audio, on both maps ---------------------------------
    track = root / "audio" / "preview-loop.wav"
    make_test_sound.write_wav(track)
    s.set_music("audio/preview-loop.wav")          # the interior
    s.open_map(village)
    s.set_music("audio/preview-loop.wav")          # and the street

    # ---- 8. saved, so the sample survives a restart ---------------------
    s.save_project()

    note = root / "README-MAP5R1-SAMPLE.md"
    note.write_text(f"""# Thornbury — the MAP-5-R1 playtest sample

A disposable sample, rebuilt by `tools/make_map5r1_sample.py`. Nothing here is
authored work: delete it, edit it, break it.

**Launch it:**

```
python3 -m nesmap.studio --project {root} \\
    --engine {engine.root} \\
    --rules rules/watermill-starter.json \\
    --presets rules/watermill-buildings.json
```

**Then, in five minutes:**

1. Press **▶ Playtest**. You start on the street at
   ({VILLAGE_START[0]},{VILLAGE_START[1]}).
2. Walk east along the street, then north up the lane to the cottage door at
   ({DOOR_AT[0]},{DOOR_AT[1]}).
3. Step onto it. You are inside, at ({ARRIVE_IN[0]},{ARRIVE_IN[1]}), facing up.
4. Walk to ({STAND_BY[0]},{STAND_BY[1]}), face the resident and press
   **Space**. That is a **draft**, and the preview says so: this engine has no
   dialogue system.
5. Walk to ({CHEST_AT[0]},{CHEST_AT[1]}) and press **Space**. The chest opens
   **once**, for this run only.
6. Walk back to ({ARRIVE_IN[0]},{ARRIVE_IN[1]}) — the square you came in on —
   and step **down** onto the return door at
   ({RETURN_AT[0]},{RETURN_AT[1]}). You are outside again at
   ({OUTSIDE[0]},{OUTSIDE[1]}), and standing there does **not** send you back
   in: the engine suppresses the square you arrive on, and so does this.
7. Press **Escape**. You are back in the editor, exactly where you were. Paint
   a square of the street solid and press **▶ Playtest** again — the next run
   walks into the change, with nothing saved.

The preview track on both maps is synthesised by `tools/make_test_sound.py`.
It is editor metadata: the compiler never reads it, and **no audio ships in a
ROM**.
""")

    # THE STAMP IS WRITTEN LAST, after every file it describes -- including
    # the README and the preview track -- so the next run can tell its own
    # output from somebody's work.
    (repo / STAMP).write_text(json.dumps({
        "source": str(a.source),
        "engine": engine.as_dict(),
        "project": str(root),
        "files": fingerprint(repo),
    }, indent=1) + "\n")

    print(f"sample: {root}")
    print(f"  {village} {VILLAGE_W}x{VILLAGE_H}, start {VILLAGE_START}, "
          f"door {DOOR_AT}")
    print(f"  {interior} {INTERIOR_W}x{INTERIOR_H}, resident at "
          f"{RESIDENT_AT} (interaction {INTERACT_ID}), chest at {CHEST_AT}")
    print(f"  preview track {track.relative_to(root)} "
          f"({track.stat().st_size} bytes, synthesised)")
    print(f"  walkthrough: {note.relative_to(root)}")
    print("\nlaunch it with:")
    print(f"  python3 -m nesmap.studio --project {root} "
          f"--engine {engine.root} \\\n"
          f"      --rules rules/watermill-starter.json "
          f"--presets rules/watermill-buildings.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
