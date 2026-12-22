#!/usr/bin/env python3
"""MAP-4-R2 acceptance check F: the moved character, on hardware.

    python3 tools/run_map4r2_runtime.py --engine build/engine-m2f6

THE WHOLE CARTER JOURNEY, END TO END, THROUGH THE REAL SESSION. Not a
hand-edited map file: every step below goes through the same `Session` methods
the browser calls, so what reaches the compiler is what a designer's afternoon
would have produced.

  1. build a cottage straight over Carter, in Design Mode
  2. SAVE THE PROJECT -- it must succeed with the conflict still in it
  3. try to EXPORT -- it must be refused, and change nothing
  4. move Carter out, the way the Characters panel does
  5. EXPORT -- it must pass every gate
  6. compile and link a ROM from the promoted resources
  7. run it in Mesen and ask the machine where he is

Step 7 is the only part no amount of headless checking can substitute for:
everything before it is the toolkit checking its own arithmetic.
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

#: Where Carter starts in the Period I fixture, and where he is moved to.
CARTER_FROM = (6, 10)
CARTER_TO = (6, 14)
#: The square the player walks to in order to bump into him. ABOVE him, and
#: below the cottage (which ends at row 12), so the analysed path reaches it
#: without passing THROUGH him -- a terrain-only path does not know he is
#: there, and the first version routed straight over his square and was
#: correctly refused by the engine.
STAND_AT = (6, 13)
COTTAGE = ("cottage", 4, 8, 5, 5)
MAP_NAME = "watermill_i"


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def carter_index(s):
    for n in s.npcs():
        if n["name"] == "carter":
            return n["index"]
    raise SystemExit("the fixture has no character called carter")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map4r2/runtime")
    ap.add_argument("--evidence", default="evidence/map4r2")
    ap.add_argument("--skip-mesen", action="store_true")
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    engine = compiler.EngineRef.discover(here(a.engine))
    work = here(a.work)
    ev = here(a.evidence)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    ev.mkdir(parents=True, exist_ok=True)
    live = work / "tree"
    export.materialize(here(a.source), live)
    rc = 0

    s = session_mod.Session(live, engine, draft_root=work / "drafts")
    s.load_rules(ROOT / "rules" / "watermill-starter.json")
    s.load_presets(ROOT / "rules" / "watermill-buildings.json")
    s.apply_provision()
    s.open_map(MAP_NAME)
    before = export.tree_hashes(live)

    # ---------------------------------------------------------------- 1 --
    heading("1. a cottage over Carter, in Design Mode")
    was = {n["name"]: dict(n) for n in s.npcs()}
    plan = s.building_place(*COTTAGE)
    print(f"  placed: {plan.get('message')}")
    now = next(n for n in s.npcs() if n["name"] == "carter")
    print(f"  carter: {tuple(now['at'])}, walkable={now['walkable']}")
    if tuple(now["at"]) != CARTER_FROM:
        print("  DEFECT: the gesture MOVED him")
        rc = 1
    if now["walkable"] is not False:
        print("  DEFECT: he is not reported as standing in solid terrain")
        rc = 1
    for field in ("facing", "behaviour", "interact", "flags"):
        if now[field] != was["carter"][field]:
            print(f"  DEFECT: his {field} changed")
            rc = 1

    # ---------------------------------------------------------------- 2 --
    heading("2. the project saves with the conflict still in it")
    saved = s.save_project()
    print(f"  {saved['message']}")
    if not saved["ok"] or saved["export_blockers"] < 1:
        print("  DEFECT: the project did not save, or reported no blocker")
        rc = 1
    if export.tree_hashes(live) != before:
        print("  DEFECT: saving the project touched the playable export")
        rc = 1

    # ---------------------------------------------------------------- 3 --
    heading("3. the export is refused, and changes nothing")
    store = project_mod.saved_files(live)
    refused = s.export_playable()
    print(f"  refused by {refused.get('by')}: "
          f"{'; '.join(refused.get('errors') or [])[:160]}")
    if refused.get("ok"):
        print("  DEFECT: a character inside a wall was exported")
        return 1
    if export.tree_hashes(live) != before:
        print("  DEFECT: a refused export wrote to the playable resources")
        rc = 1
    if project_mod.saved_files(live) != store:
        print("  DEFECT: a refused export wrote to the editable project")
        rc = 1

    # ---------------------------------------------------------------- 4 --
    heading("4. move him, the way the Characters panel does")
    out = s.move_npc(carter_index(s), list(CARTER_TO))
    print(f"  {out['message']}")
    moved = next(n for n in s.npcs() if n["name"] == "carter")
    print(f"  carter: {tuple(moved['at'])}, walkable={moved['walkable']}")
    if tuple(moved["at"]) != CARTER_TO or moved["walkable"] is not True:
        print("  DEFECT: he is not standing on walkable ground at the target")
        rc = 1
    for field in ("facing", "behaviour", "interact", "flags"):
        if moved[field] != was["carter"][field]:
            print(f"  DEFECT: his {field} did not survive the move")
            rc = 1
    others = {n["name"]: tuple(n["at"]) for n in s.npcs()
              if n["name"] != "carter"}
    print(f"  everybody else: {others}")
    if others != {k: tuple(v["at"]) for k, v in was.items() if k != "carter"}:
        print("  DEFECT: somebody else moved")
        rc = 1

    # ---------------------------------------------------------------- 5 --
    heading("5. export: every gate")
    done = s.export_playable()
    print(f"  {done.get('message')}")
    if not done.get("ok"):
        print("  REFUSED: " + "; ".join(done.get("errors") or []),
              file=sys.stderr)
        return 1
    print(f"  {done.get('rom_note')}")

    on_disk = json.loads((live / "maps" / f"{MAP_NAME}.json").read_text())
    records = on_disk["npcs"]
    print(f"  on disk: {[(n['name'], tuple(n['at'])) for n in records]}")
    if [tuple(n["at"]) for n in records if n["name"] == "carter"] \
            != [list(CARTER_TO)] and \
            [tuple(n["at"]) for n in records if n["name"] == "carter"] \
            != [CARTER_TO]:
        print("  DEFECT: the promoted map does not have him at the new square")
        rc = 1
    if len(records) != len(was):
        print(f"  DEFECT: {len(was)} characters went in, {len(records)} came "
              f"out")
        rc = 1

    # ---------------------------------------------------------------- 6 --
    heading("6. compile and link a ROM from the promoted resources")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map4r2-npc",
         f"WORLD_ROOT={live}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map4r2-npc.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    sha = hashlib.sha256(rom.read_bytes()).hexdigest()
    print(f"  {sha}  {rom.name}")

    # THE ROUTE THE TOOLKIT COMPUTED, HANDED TO THE EMULATOR TO WALK. A greedy
    # walker in Lua cannot route around a cottage; passing the analysed path
    # makes the emulator run a check on the analysis as well.
    ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(live)]
    result = validate.validate_set(maps, ts, engine.limits(),
                                  engine.bank_bytes())
    if not result["ok"]:
        for f in result["errors"]:
            print(f"    {f}")
        return 1
    grid = result["grids"][MAP_NAME]
    spawn = tuple(next(m for m in maps if m["name"] == MAP_NAME)["spawn"])
    path = routes.path_between(ts, grid, spawn, STAND_AT)
    if not path:
        print(f"  DEFECT: no walkable path from {spawn} to {STAND_AT}")
        return 1
    # THE PATH MUST NOT GO THROUGH ANYBODY. Reachability here is terrain-only;
    # the engine also refuses a square a solid character stands on, so a path
    # that crosses one is refused on hardware and reads as a toolkit defect.
    occupied = {tuple(n["at"]) for n in records}
    crossed = [c for c in path if tuple(c) in occupied]
    if crossed:
        print(f"  DEFECT: the analysed path crosses a character at {crossed}")
        return 1
    route = "".join({(1, 0): "r", (-1, 0): "l", (0, 1): "d", (0, -1): "u"}[
        (bx - ax, by - ay)] for (ax, ay), (bx, by) in zip(path, path[1:]))
    print(f"  analysed route, {len(route)} steps from {spawn} to {STAND_AT}:")
    print(f"    {route}")

    index = next(i for i, n in enumerate(records) if n["name"] == "carter")
    map_id = int(next(m for m in maps if m["name"] == MAP_NAME)["id"])
    print(f"  carter is record #{index} on map id {map_id}, "
          f"interact {records[index].get('interact')}")

    # ---------------------------------------------------------------- 7 --
    if a.skip_mesen:
        heading("7. SKIPPED (--skip-mesen)")
        return rc
    if not shutil.which("docker"):
        heading("7. SKIPPED -- docker is not installed")
        return rc
    heading("7. where the machine puts him")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(ROOT / "harness" / "qualify_map4r2_npc.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", f"MAP_ID={map_id}",
         "--arg", f"NEW={CARTER_TO[0]},{CARTER_TO[1]}",
         "--arg", f"OLD={CARTER_FROM[0]},{CARTER_FROM[1]}",
         "--arg", f"STAND={STAND_AT[0]},{STAND_AT[1]}",
         "--arg", f"NPC_INDEX={index}",
         "--arg", f"NPC_COUNT={len(records)}",
         "--arg", f"ROUTE={route}",
         "--rom", str(rom), "--map", str(build / "map4r2-npc.map"),
         "--dbg", str(build / "map4r2-npc.dbg"),
         "--out", str(ev / "rom"), "--name", "map4r2-npc",
         "--timeout", "300", "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=700)
    for line in run.stdout.strip().splitlines():
        print(f"  {line}")
    if run.returncode != 0:
        print(run.stderr[-2000:], file=sys.stderr)
        rc = 1

    (ev / "runtime-summary.json").write_text(engineio.dump_json({
        "engine": engine.as_dict(),
        "rom_sha256": sha,
        "carter_from": list(CARTER_FROM),
        "carter_to": list(CARTER_TO),
        "stand_at": list(STAND_AT),
        "npc_index": index,
        "npc_count": len(records),
        "analysed_route": route,
        "analysed_route_steps": len(route),
        "project_saved_while_blocked": True,
        "export_refused_while_blocked": True,
        "result": "PASS" if rc == 0 else "FAIL",
    }))
    print(f"\nMAP-4-R2 runtime: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
