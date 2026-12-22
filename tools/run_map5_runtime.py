#!/usr/bin/env python3
"""MAP-5's primary acceptance scenario, through the real session and Mesen.

    python3 tools/run_map5_runtime.py --engine build/engine-m2f6

TEN STEPS, THE ASSIGNMENT'S OWN:

  1. create a village            6. assign an interaction identity
  2. construct a house           7. export and compile
  3. create its interior         8. enter the house in Mesen
  4. pair entrance and return    9. interact with the correct resident
  5. place and configure a       10. return to the village at the intended
     resident                        location

Everything up to 7 goes through the same `Session` methods the browser calls,
so what reaches the compiler is what a designer's afternoon would produce.

THE PROJECT IS CREATED IN A THROWAWAY REPOSITORY ROOT, so nothing is written
to `projects/` -- a qualification run must not leave work where authored work
lives.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nesmap import (compiler, engineio, export, project as project_mod,  # noqa
                    routes, session as session_mod, validate)

VILLAGE_W, VILLAGE_H = 32, 24
INTERIOR_W, INTERIOR_H = 16, 15

#: The house, dragged out as a building the way a designer would.
HOUSE = ("cottage", 12, 8, 5, 5)
#: Its door square, and the square outside it the player stands on.
DOOR_AT = [14, 12]
OUTSIDE = [14, 13]
#: Inside: where the player arrives, and the return door under it.
ARRIVE_IN = [8, 12]
RETURN_AT = [8, 13]
#: The resident, and where the player stands to talk to them.
RESIDENT_AT = [8, 9]
STAND_BY = [8, 10]
INTERACT_ID = 4

#: Where the player starts in the village: clear of the house and the door.
VILLAGE_START = [4, 18]


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def route_between(ts, grid, a, b, occupied=()):
    path = routes.path_between(ts, grid, tuple(a), tuple(b))
    if not path:
        raise SystemExit(f"no walkable path from {a} to {b}")
    crossed = [c for c in path if tuple(c) in set(map(tuple, occupied))]
    if crossed:
        raise SystemExit(f"the path {a} -> {b} crosses {crossed}")
    return "".join({(1, 0): "r", (-1, 0): "l", (0, 1): "d", (0, -1): "u"}[
        (bx - ax, by - ay)] for (ax, ay), (bx, by) in zip(path, path[1:]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--work", default="build/map5/runtime")
    ap.add_argument("--evidence", default="evidence/map5")
    ap.add_argument("--skip-mesen", action="store_true")
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    engine = compiler.EngineRef.discover(here(a.engine))
    work, ev = here(a.work), here(a.evidence)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    ev.mkdir(parents=True, exist_ok=True)
    rc = 0

    # ---------------------------------------------------------------- 1 --
    heading("1. create a village")
    repo = work / "repo"
    (repo / "projects").mkdir(parents=True)
    made = project_mod.create_project(
        repo, "Thornbury", ROOT / "fixtures" / "watermill-art",
        engine_limits=engine.limits(),
        first_map={"name": "Thornbury Village", "width": VILLAGE_W,
                   "height": VILLAGE_H, "terrain": "grass", "kind": "village",
                   "bank_bytes": engine.bank_bytes()})
    root = pathlib.Path(made["root"])
    s = session_mod.Session(root, engine, draft_root=work / "drafts")
    s.load_rules(ROOT / "rules" / "watermill-starter.json")
    s.load_presets(ROOT / "rules" / "watermill-buildings.json")
    s.apply_provision()
    village = s.doc.name
    print(f"  {root.name}/{village} {s.doc.width}x{s.doc.height}, "
          f"{len(s.doc.map['npcs'])} characters, start "
          f"{s.start_status()['text']}")

    # ---------------------------------------------------------------- 2 --
    heading("2. construct a house")
    built = s.building_place(*HOUSE)
    print(f"  {built.get('message')}")
    s.set_spawn(VILLAGE_START)
    print(f"  {s.start_status()['text']}")
    # The door square the building drew: paint it walkable so it is a doorway
    # and not a wall. The preset's own door is already open terrain.
    door_mt = s.doc.metatile_at(*DOOR_AT)
    print(f"  the door square {DOOR_AT} is {door_mt['name']} "
          f"({door_mt.get('collision')})")

    # ---------------------------------------------------------------- 3 --
    heading("3. create its interior")
    out = s.create_map("Thornbury Cottage", INTERIOR_W, INTERIOR_H,
                       terrain="floor", kind="interior")
    interior = out["name"]
    print(f"  {out['message'][:120]}")
    s.open_map(interior)
    s.set_spawn(ARRIVE_IN)       # so the interior is independently playable
    print(f"  interior start {s.start_status()['text']}")

    # ---------------------------------------------------------------- 4 --
    heading("4. pair the entrance and the return")
    s.open_map(village)
    pv = s.door_preview(DOOR_AT, interior, ARRIVE_IN, "up",
                        back_at=RETURN_AT, back_enter=OUTSIDE,
                        back_facing="down")
    for b in pv["blocked"]:
        print(f"  BLOCKED: {b}")
    for w in pv["warnings"]:
        print(f"  careful: {w}")
    if not pv["ok"]:
        return 1
    link = s.link_doors(DOOR_AT, interior, ARRIVE_IN, "up",
                        back_at=RETURN_AT, back_enter=OUTSIDE,
                        back_facing="down", note="the cottage door")
    print(f"  {link['message']}")
    conn = s.connections()
    for o in conn["outbound"]:
        print(f"  out: {o['at']} -> {o['to']} arriving {o['enter']} "
              f"(paired: {bool(o['paired_with'])})")

    # ---------------------------------------------------------------- 5 --
    heading("5. place and configure a resident")
    s.open_map(interior)
    s.add_npc("tanner", RESIDENT_AT, facing="down", behaviour="still")
    idx = next(n["index"] for n in s.npcs() if n["name"] == "tanner")
    for field, value in (("solid", True), ("facing", "down"),
                         ("behaviour", "still"), ("appearance", "player")):
        s.set_npc_field(idx, field, value)
    rec = s.npcs()[idx]
    print(f"  tanner #{idx} at {rec['at']} facing {rec['facing']} "
          f"{rec['behaviour']} flags {rec['flags']}")

    # ---------------------------------------------------------------- 6 --
    heading("6. assign an interaction identity")
    print(f"  {s.set_npc_field(idx, 'interact', INTERACT_ID)['message'][:160]}")
    draft = s.set_dialogue_draft(INTERACT_ID, "Leather, if you have coin.",
                                 speaker="tanner")
    print(f"  draft kept, playable={draft['playable']}")
    s.add_marker("chest", [4, 4], label="Under the bench",
                 properties={"contents": "a brass key"})
    print(f"  and a planning marker, so the export has something to report")

    # ---------------------------------------------------------------- 7 --
    heading("7. save, reopen, export")
    s.save_project()
    again = session_mod.Session(root, engine, draft_root=work / "drafts")
    again.load_rules(ROOT / "rules" / "watermill-starter.json")
    again.load_presets(ROOT / "rules" / "watermill-buildings.json")
    again.open_map(interior)
    survived = again.planning()
    print(f"  after a restart: {len(survived['markers'])} marker(s), "
          f"{len(survived['dialogue'])} draft(s), "
          f"{len(again.npcs())} resident(s), interact "
          f"{again.npcs()[0]['interact']}")
    if again.npcs()[0]["interact"] != INTERACT_ID:
        print("  DEFECT: the interaction id did not survive the restart")
        rc = 1
    if not survived["dialogue"]:
        print("  DEFECT: the dialogue draft did not survive the restart")
        rc = 1
    done = again.export_playable()
    print(f"  {done.get('message')}")
    if not done.get("ok"):
        print("  REFUSED: " + "; ".join(done.get("errors") or []),
              file=sys.stderr)
        return 1
    print(f"  {done.get('intent_note')}")
    exported = json.loads((root / "maps" / f"{interior}.json").read_text())
    if "$editor" in exported and "plans" in exported["$editor"]:
        print("  the marker is in the PROJECT file (editor metadata) and the "
              "compiler ignores it")

    # ---------------------------------------------------------------- 8 --
    heading("8. compile and link a ROM")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map5-roundtrip",
         f"WORLD_ROOT={root}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map5-roundtrip.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1800:], file=sys.stderr)
        return 1
    sha = hashlib.sha256(rom.read_bytes()).hexdigest()
    print(f"  {sha}  {rom.name}")

    # ---------------------------------------------------------------- 9 --
    heading("9. the itinerary, from the toolkit's own grids")
    ts = engineio.load_tileset(engineio.resource_root_tileset(root))
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(root)]
    result = validate.validate_set(maps, ts, engine.limits(),
                                   engine.bank_bytes())
    if not result["ok"]:
        for f in result["errors"]:
            print(f"    {f}")
        return 1
    vrec = next(m for m in maps if m["name"] == village)
    irec = next(m for m in maps if m["name"] == interior)
    vgrid, igrid = result["grids"][village], result["grids"][interior]
    occupied_i = [n["at"] for n in (irec.get("npcs") or [])]

    to_door = route_between(ts, vgrid, vrec["spawn"], OUTSIDE)
    to_npc = route_between(ts, igrid, ARRIVE_IN, STAND_BY, occupied_i)
    to_return = route_between(ts, igrid, STAND_BY, RETURN_AT, occupied_i)
    print(f"  village {vrec['spawn']} -> {OUTSIDE}: {to_door}")
    print(f"  inside  {ARRIVE_IN} -> {STAND_BY}: {to_npc}")
    print(f"  back    {STAND_BY} -> {RETURN_AT}: {to_return}")
    print(f"  map ids: village {vrec['id']}, interior {irec['id']}")

    if a.skip_mesen:
        heading("10. SKIPPED (--skip-mesen)")
        return rc
    if not shutil.which("docker"):
        heading("10. SKIPPED -- docker is not installed")
        return rc
    heading("10. the round trip in Mesen")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(ROOT / "harness" / "qualify_map5_roundtrip.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", f"VILLAGE_ID={vrec['id']}",
         "--arg", f"INTERIOR_ID={irec['id']}",
         "--arg", f"START={vrec['spawn'][0]},{vrec['spawn'][1]}",
         "--arg", f"TO_DOOR={to_door}",
         "--arg", "INTO_DOOR=up",
         "--arg", f"ARRIVE_IN={ARRIVE_IN[0]},{ARRIVE_IN[1]}",
         "--arg", f"TO_NPC={to_npc}",
         "--arg", f"STAND_BY_NPC={STAND_BY[0]},{STAND_BY[1]}",
         "--arg", "FACE_NPC=up",
         "--arg", f"NPC_INDEX={idx}",
         "--arg", f"INTERACT_ID={INTERACT_ID}",
         "--arg", f"TO_RETURN={to_return}",
         "--arg", "INTO_RETURN=down",
         "--arg", f"ARRIVE_OUT={OUTSIDE[0]},{OUTSIDE[1]}",
         "--arg", "REPEAT_IN=up",
         "--rom", str(rom), "--map", str(build / "map5-roundtrip.map"),
         "--dbg", str(build / "map5-roundtrip.dbg"),
         "--out", str(ev / "rom"), "--name", "map5-roundtrip",
         "--timeout", "900", "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1500)
    for line in run.stdout.strip().splitlines():
        print(f"  {line}")
    if run.returncode != 0:
        print(run.stderr[-2500:], file=sys.stderr)
        rc = 1

    (ev / "runtime-summary.json").write_text(engineio.dump_json({
        "engine": engine.as_dict(),
        "rom_sha256": sha,
        "project": str(root),
        "village": {"name": village, "id": vrec["id"],
                    "spawn": vrec["spawn"]},
        "interior": {"name": interior, "id": irec["id"],
                     "spawn": irec.get("spawn")},
        "door": {"at": DOOR_AT, "arrive_in": ARRIVE_IN,
                 "return_at": RETURN_AT, "arrive_out": OUTSIDE,
                 "paired": True},
        "resident": {"name": "tanner", "index": idx, "at": RESIDENT_AT,
                     "interact": INTERACT_ID, "solid": True},
        "dialogue": {"drafted": True, "exported": False, "displayed": False,
                     "why": ("no dialogue interpreter in this engine; the "
                             "interaction id is published and nothing reads "
                             "it further")},
        "unresolved_intent": done.get("unresolved_intent", {}).get("count"),
        "routes": {"to_door": to_door, "to_npc": to_npc,
                   "to_return": to_return},
        "result": "PASS" if rc == 0 else "FAIL",
    }))
    print(f"\nMAP-5 round trip: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
