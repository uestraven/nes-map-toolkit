#!/usr/bin/env python3
"""Build the MAP-6 proposals sample: a meadow, a crossing, and a reply to try.

    python3 tools/make_map6_sample.py --engine build/engine-m2f6

WHAT IT BUILDS, and it is the assignment's own acceptance scenario: a new
project with a blank village map, a river across it with one crossing, that
crossing PINNED, a resident beside it, a starting position, and a selection
saved around the crossing. Beside the project it writes the three files the
workflow passes around:

  * `proposals/village-brief.json`  -- the brief Studio generates
  * `proposals/village-prompt.txt`  -- the prompt that goes with it
  * `proposals/village-reply.json`  -- a proposal of the shape an assistant
                                       returns

THE REPLY IS HAND-AUTHORED, AND THIS SAYS SO EVERYWHERE. No provider was
called to produce it: it is written here, in this file, from the geometry the
sample has just laid out, so that the workflow can be exercised offline by
anyone, forever, with no account and no key. What it demonstrates is Studio's
side of the exchange -- reading a reply, resolving it against this project,
previewing it, and applying the part the designer keeps. Whether a particular
assistant writes good JSON is not something this toolkit can qualify.

DISPOSABLE. It is written under `build/`, through the same guard the review
sample uses: absent or unreadable generator metadata means PROTECTED, and
`--force` moves work aside rather than deleting it.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import samples                                                # noqa: E402
from nesmap import (compiler, export, project as project_mod,  # noqa: E402
                    proposal, session as session_mod)

STAMP = ".nesmap-map6-sample.json"

VILLAGE_W, VILLAGE_H = 28, 20
#: The river runs down one column, with ONE crossing the designer pins.
RIVER_X = 14
CROSSING_Y = 12
#: Where the player starts, and where the resident stands: both east of the
#: river, both deliberately inside the land the proposal will be asked about.
START_AT = [20, 12]
RESIDENT_AT = [18, 10]
#: The selection: the land west of the crossing, where a village should go.
SELECTION = [2, 4, 12, 17]
ASK = ("Lay out a village street leading to the existing bridge. Add two "
       "cottages facing a small public square and a grove to the north. Keep "
       "the bridge, resident and starting square intact. Leave a walkable "
       "route to both front doors.")


def fingerprint(root) -> dict:
    return export.tree_hashes(root, skip=(export.JOURNAL_DIR,
                                          export.EDITOR_DIR, STAMP))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--out", default="build/map6/sample")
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
                       what="proposals sample")
    if rc:
        return rc
    (repo / "projects").mkdir(parents=True)

    # ---- 1. a blank village --------------------------------------------
    made = project_mod.create_project(
        repo, "Meadowford", here(a.source),
        engine_limits=engine.limits(),
        first_map={"name": "Meadowford Meadow", "width": VILLAGE_W,
                   "height": VILLAGE_H, "terrain": "grass", "kind": "village",
                   "bank_bytes": engine.bank_bytes()})
    root = pathlib.Path(made["root"])
    s = session_mod.Session(root, engine, draft_root=repo / "drafts")
    s.load_rules(here(a.rules))
    s.load_presets(here(a.buildings))
    s.apply_provision()
    village = s.doc.name

    # ---- 2. a river, and ONE crossing ----------------------------------
    s.terrain_apply("river", [[RIVER_X, y] for y in range(0, VILLAGE_H)
                              if y != CROSSING_Y])
    s.add_legend_entry("bridge")
    ch = next(c for c, n in s.doc.map["legend"].items() if n == "bridge")
    s.set_brush(ch)
    s.stroke([[RIVER_X, CROSSING_Y], [RIVER_X, CROSSING_Y]])
    # A PIN, so the crossing is a thing no rule and no proposal may touch.
    s.set_pin([RIVER_X, CROSSING_Y], True)

    # The land each side has to be walkable up to the crossing, or there is
    # nothing to lay a village out from.
    s.add_legend_entry("path")
    ch = next(c for c, n in s.doc.map["legend"].items() if n == "path")
    s.set_brush(ch)
    s.stroke([[RIVER_X - 1, CROSSING_Y], [RIVER_X - 1, CROSSING_Y]])
    s.stroke([[RIVER_X + 1, CROSSING_Y], [START_AT[0], CROSSING_Y]])

    # ---- 3. a resident, and where the player starts ---------------------
    s.add_npc("warden", RESIDENT_AT, facing="down", behaviour="still")
    idx = next(n["index"] for n in s.npcs() if n["name"] == "warden")
    s.set_npc_field(idx, "solid", True)
    s.set_spawn(START_AT)
    s.select(SELECTION[:2], SELECTION[2:])
    s.save_project()

    # ---- 4. the brief, the prompt, and a reply of the right shape -------
    out_dir = root / "proposals"
    out_dir.mkdir(parents=True, exist_ok=True)
    handed = s.proposal_brief(selection=SELECTION, ask=ASK)
    (out_dir / "village-brief.json").write_text(
        json.dumps(handed["brief"], indent=1) + "\n")
    (out_dir / "village-prompt.txt").write_text(handed["prompt"] + "\n")
    (out_dir / "nesmap-proposal-2.schema.json").write_text(
        json.dumps(proposal.schema(), indent=1) + "\n")

    reply = hand_authored_reply(s, handed)
    (out_dir / "village-reply.json").write_text(
        json.dumps(reply, indent=1) + "\n")

    # ---- 5. prove the reply actually plans, before anyone opens it ------
    check = s.import_proposal(text=json.dumps(reply), selection=SELECTION)
    s.proposal_discard()
    bad = [op for op in check["operations"] if op["state"] == "blocked"]

    (repo / STAMP).write_text(json.dumps({
        "source": str(a.source),
        "engine": engine.as_dict(),
        "project": str(root),
        "selection": SELECTION,
        "files": fingerprint(repo),
    }, indent=1) + "\n")

    note = root / "README-MAP6-SAMPLE.md"
    note.write_text(f"""# Meadowford — the MAP-6 proposals sample

A disposable sample, rebuilt by `tools/make_map6_sample.py`. Nothing here is
authored work: delete it, edit it, break it.

**Launch it:**

```
./studio --project {root} --engine {engine.root}
```

The map is **{village}**, {VILLAGE_W}x{VILLAGE_H}. A river runs down column
{RIVER_X} with one crossing at ({RIVER_X},{CROSSING_Y}), and that crossing is
**pinned**. The warden stands at ({RESIDENT_AT[0]},{RESIDENT_AT[1]}) and the
player starts at ({START_AT[0]},{START_AT[1]}).

**Then, in five minutes:**

1. Press **5** for Select and drag a box over the land west of the crossing —
   or just type the rectangle from `proposals/village-brief.json`:
   **{SELECTION}**.
2. In the **Proposals** panel choose *my selection*, type what you want, and
   press **Make a brief…**. Read it. Nothing leaves Studio until you copy or
   download it yourself.
3. Press **Paste a reply…** and paste `proposals/village-reply.json`, or press
   **Import a file…** and type `proposals/village-reply.json`.
4. Review. Toggle **Showing: after** / **before**. Untick the grove and one
   cottage — the path to the rejected cottage is held back as **orphaned**,
   because its reason for existing is gone.
5. **Accept all**, then **Apply**. One undo step. Nothing is saved or
   exported.
6. Press **▶ Playtest** and walk across the bridge to the cottage door.
7. **Escape**, **Ctrl+Z** once: all of it goes back.

**The reply was written by hand**, here in the sample builder, from the
geometry above. No assistant was called and no account is needed: what this
sample demonstrates is *Studio's* side of the exchange — reading a reply,
resolving it against this project's own brushes and presets, previewing every
square, and applying only the part you keep.

**Files**

| file | what it is |
|---|---|
| `proposals/village-brief.json` | the brief Studio generates for {SELECTION} |
| `proposals/village-prompt.txt` | the prompt that goes with it |
| `proposals/village-reply.json` | a hand-authored reply of the right shape |
| `proposals/nesmap-proposal-2.schema.json` | the reply format, for an assistant that takes a schema |
""")

    print(f"sample: {root}")
    print(f"  {village} {VILLAGE_W}x{VILLAGE_H}, river at x={RIVER_X}, "
          f"pinned crossing ({RIVER_X},{CROSSING_Y})")
    print(f"  warden {RESIDENT_AT}, start {START_AT}, selection {SELECTION}")
    print(f"  brief  {len(json.dumps(handed['brief']))} bytes, prompt "
          f"{len(handed['prompt'])} characters")
    print(f"  reply  {len(reply['operations'])} operation(s): "
          f"{', '.join(op['id'] for op in reply['operations'])}")
    print(f"  it plans to {check['changed']} square(s), "
          f"{len(bad)} blocked operation(s)")
    if bad:
        for op in bad:
            print(f"    BLOCKED {op['id']}: {op['blocked'][:1]}",
                  file=sys.stderr)
        return 1
    print(f"  walkthrough: {note.relative_to(root)}")
    print("\nlaunch it with:")
    print(f"  ./studio --project {root} --engine {engine.root}")
    return 0


def hand_authored_reply(s, handed) -> dict:
    """A reply of exactly the shape an assistant returns, written by hand.

    Built from the brief Studio just issued -- the echoed values come from
    `echo_these_verbatim`, and the brush and preset names from the lists the
    brief advertises -- so it stays valid if the rule set or the tileset
    changes, which a reply pasted from a transcript would not.
    """
    b = handed["brief"]
    echo = b["echo_these_verbatim"]
    x0, y0, x1, y1 = b["selection"]["rect"]
    road = next((x["brush"] for x in b["brushes"]
                 if x["ready"] and x["connects"] and x["walkable"]), None)
    paving = next((x["brush"] for x in b["brushes"]
                   if x["ready"] and x["walkable"] and x["brush"] != road),
                  road)
    grove = next((x["brush"] for x in b["brushes"]
                  if x["ready"] and x["walkable"] is False), None)
    cottage = next((x["preset"] for x in b["buildings"] if x["ready"]), None)
    if not (road and cottage):
        raise SystemExit("this project has no walkable connecting brush or no "
                         "building preset, so the sample reply cannot be "
                         "written")

    street_y = CROSSING_Y
    square = [x0 + 4, street_y - 3, x0 + 6, street_y - 1]
    west_at = [x0 + 1, street_y - 4]
    east_at = [x0 + 8, street_y - 4]
    ops = [
        {"id": "street", "action": "route",
         "label": "the street to the bridge", "brush": road,
         "points": [[x0, street_y], [x1, street_y]], "depends_on": []},
        {"id": "square", "action": "area", "label": "a small public square",
         "brush": paving, "rect": square, "depends_on": ["street"]},
        {"id": "cottage-west", "action": "building",
         "label": "the west cottage", "preset": cottage,
         "at": west_at, "size": [3, 3], "door_side": "south",
         "depends_on": []},
        {"id": "cottage-east", "action": "building",
         "label": "the east cottage", "preset": cottage,
         "at": east_at, "size": [3, 3], "door_side": "south",
         "depends_on": []},
        {"id": "cottage-west-path", "action": "approach",
         "label": "the west cottage's front path", "brush": road,
         "from_building": "cottage-west", "to": [west_at[0] + 1, street_y],
         "depends_on": ["cottage-west", "street"]},
        {"id": "cottage-east-path", "action": "approach",
         "label": "the east cottage's front path", "brush": road,
         "from_building": "cottage-east", "to": [east_at[0] + 1, street_y],
         "depends_on": ["cottage-east", "street"]},
    ]
    if grove:
        ops.append({"id": "grove", "action": "area", "label": "a grove",
                    "brush": grove,
                    "rect": [x0, y0, min(x1, x0 + 4), min(y1, y0 + 2)],
                    "depends_on": []})
    return {
        "format": proposal.SEMANTIC_FORMAT,
        "map": echo["map"],
        "base_revision": echo["base_revision"],
        "brief_id": echo["brief_id"],
        "author": "hand-authored sample (no assistant was called)",
        "summary": "a street to the bridge, two cottages and a square",
        "rationale": ("The street runs east to the existing crossing so the "
                      "bridge is reached without touching it. Both cottages "
                      "face the square and each has its own path to the "
                      "street, so a player can walk to either front door."),
        "operations": ops,
    }


if __name__ == "__main__":
    sys.exit(main())
