#!/usr/bin/env python3
"""MAP-4-R3 check B: the island, on hardware.

    python3 tools/run_map4r3_runtime.py --engine build/engine-m2f6

THE WHOLE JOURNEY, THROUGH THE REAL SESSION, and then through the real engine:

  1. CREATE an independent project with a blank 32x24 water map
  2. try to EXPORT it -- refused, because nothing chose a starting position
  3. draw an island of grass
  4. try an INVALID start, in the water -- refused, nothing changed
  5. place the start on the island; move it, undo, redo
  6. SAVE, reopen as a fresh session, and EXPORT
  7. compile and link a ROM, and ask Mesen where the player actually is

Step 7 is the part no headless check can substitute for. Everything before it
is the toolkit checking its own arithmetic; only the emulator can say whether
the engine puts the player on the square the designer clicked.

The project is created in a THROWAWAY repository root, so nothing is written to
`projects/` -- a qualification run must not leave work in the place authored
work lives.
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

MAP_W, MAP_H = 32, 24
#: The island: grass in the middle of the sea.
ISLAND = [[x, y] for y in range(9, 16) for x in range(11, 21)]
#: Where the designer puts the player, and where they move it to.
FIRST_START = [16, 12]
MOVED_START = [13, 10]
#: A start that must be refused: open water, far from the island.
BAD_START = [2, 2]


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--work", default="build/map4r3/runtime")
    ap.add_argument("--evidence", default="evidence/map4r3")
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
    rc = 0

    # ---------------------------------------------------------------- 1 --
    heading("1. create an independent project with a blank water map")
    repo = work / "repo"
    (repo / "projects").mkdir(parents=True)
    made = project_mod.create_project(
        repo, "Island Demo", ROOT / "fixtures" / "watermill-art",
        engine_limits=engine.limits(),
        first_map={"name": "Blue Water", "width": MAP_W, "height": MAP_H,
                   "terrain": "water", "kind": "overworld",
                   "bank_bytes": engine.bank_bytes()})
    root = pathlib.Path(made["root"])
    print(f"  {root}")
    s = session_mod.Session(root, engine, draft_root=work / "drafts")
    s.load_rules(ROOT / "rules" / "watermill-starter.json")
    s.load_presets(ROOT / "rules" / "watermill-buildings.json")
    print(f"  map {s.doc.name} {s.doc.width}x{s.doc.height}, "
          f"{len(s.doc.map['npcs'])} character(s), "
          f"start {s.start_status()['text']}")
    if s.doc.map.get("spawn") is not None:
        print("  DEFECT: a starting position was invented")
        rc = 1
    if s.doc.map["npcs"]:
        print("  DEFECT: characters were inherited")
        rc = 1

    # ---------------------------------------------------------------- 2 --
    heading("2. export while the start is unassigned")
    first = s.export_playable()
    print(f"  refused by {first.get('by')}: "
          f"{'; '.join(first.get('errors') or [])[:150]}")
    if first.get("ok"):
        print("  DEFECT: a map with no starting position was exported")
        return 1

    # ---------------------------------------------------------------- 3 --
    heading("3. draw an island")
    s.doc.map["legend"]["G"] = "grass"
    s.legend_dirty.add(s.doc.name)
    s.set_brush("G")
    s.stroke(ISLAND)
    print(f"  {len(ISLAND)} squares of grass; "
          f"({ISLAND[0][0]},{ISLAND[0][1]}) is now "
          f"{s.doc.metatile_at(*ISLAND[0])['name']}, and (2,2) is still "
          f"{s.doc.metatile_at(2, 2)['name']}")

    # ---------------------------------------------------------------- 4 --
    heading("4. an invalid start")
    try:
        s.set_spawn(BAD_START)
        print("  DEFECT: a start in open water was accepted")
        rc = 1
    except session_mod.SessionError as exc:
        print(f"  refused: {exc}")
    if s.doc.map.get("spawn") is not None:
        print("  DEFECT: the refusal left a starting position behind")
        rc = 1

    # ---------------------------------------------------------------- 5 --
    heading("5. place it, move it, undo, redo")
    print(f"  {s.set_spawn(FIRST_START)['message']}")
    print(f"  {s.set_spawn(MOVED_START)['message']}")
    s.undo()
    print(f"  undo -> {s.doc.map.get('spawn')}")
    if s.doc.map.get("spawn") != FIRST_START:
        print("  DEFECT: undo did not restore the previous start")
        rc = 1
    s.redo()
    print(f"  redo -> {s.doc.map.get('spawn')}")
    if s.doc.map.get("spawn") != MOVED_START:
        print("  DEFECT: redo did not re-apply the move")
        rc = 1

    # ---------------------------------------------------------------- 6 --
    heading("6. save, reopen, export")
    s.save_project()
    again = session_mod.Session(root, engine, draft_root=work / "drafts")
    again.load_rules(ROOT / "rules" / "watermill-starter.json")
    again.load_presets(ROOT / "rules" / "watermill-buildings.json")
    print(f"  reopened: start {again.start_status()['text']}")
    if again.doc.map.get("spawn") != MOVED_START:
        print("  DEFECT: the start did not survive the restart")
        return 1
    done = again.export_playable()
    print(f"  {done.get('message')}")
    if not done.get("ok"):
        print("  REFUSED: " + "; ".join(done.get("errors") or []),
              file=sys.stderr)
        return 1

    # ---------------------------------------------------------------- 7 --
    heading("7. compile and link a ROM from the promoted resources")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map4r3-island",
         f"WORLD_ROOT={root}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map4r3-island.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    sha = hashlib.sha256(rom.read_bytes()).hexdigest()
    print(f"  {sha}  {rom.name}")

    ts = engineio.load_tileset(engineio.resource_root_tileset(root))
    maps = [engineio.strip_private(m) for m in
            engineio.resource_root_maps(root)]
    result = validate.validate_set(maps, ts, engine.limits(),
                                   engine.bank_bytes())
    if not result["ok"]:
        for f in result["errors"]:
            print(f"    {f}")
        return 1
    record = maps[0]
    grid = result["grids"][record["name"]]
    map_id = int(record["id"])
    start = tuple(record["spawn"])

    # Walk east along the island to its last land square, then try the sea.
    land_end = (max(c[0] for c in ISLAND), start[1])
    path = routes.path_between(ts, grid, start, land_end)
    if not path:
        print(f"  DEFECT: no walkable path from {start} to {land_end}")
        return 1
    land = "".join({(1, 0): "r", (-1, 0): "l", (0, 1): "d", (0, -1): "u"}[
        (bx - ax, by - ay)] for (ax, ay), (bx, by) in zip(path, path[1:]))
    beyond = (land_end[0] + 1, land_end[1])
    if validate.walkable_at(ts, grid, *beyond):
        print(f"  DEFECT: {beyond} was supposed to be sea and is walkable")
        return 1
    print(f"  start {start}, land walk {len(land)} steps: {land}")
    print(f"  then {beyond} -- {record['legend'][record['rows'][beyond[1]][beyond[0]]]}"
          f", which must refuse")

    if a.skip_mesen:
        heading("8. SKIPPED (--skip-mesen)")
        return rc
    if not shutil.which("docker"):
        heading("8. SKIPPED -- docker is not installed")
        return rc
    heading("8. where the machine puts the player")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(ROOT / "harness" / "qualify_map4r3_island.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", f"MAP_ID={map_id}",
         "--arg", f"START={start[0]},{start[1]}",
         "--arg", f"LAND={land}",
         "--arg", f"LAND_END={land_end[0]},{land_end[1]}",
         "--arg", "INTO_WATER=right",
         "--rom", str(rom), "--map", str(build / "map4r3-island.map"),
         "--dbg", str(build / "map4r3-island.dbg"),
         "--out", str(ev / "rom"), "--name", "map4r3-island",
         "--timeout", "600", "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1200)
    for line in run.stdout.strip().splitlines():
        print(f"  {line}")
    if run.returncode != 0:
        print(run.stderr[-2000:], file=sys.stderr)
        rc = 1

    (ev / "runtime-summary.json").write_text(engineio.dump_json({
        "engine": engine.as_dict(),
        "rom_sha256": sha,
        "project": str(root),
        "created_by": "project.create_project, in a throwaway repository root",
        "map": {"name": record["name"], "width": MAP_W, "height": MAP_H,
                "terrain": "water", "characters": len(record["npcs"])},
        "island_cells": len(ISLAND),
        "start_refused": list(BAD_START),
        "start_first": list(FIRST_START),
        "start_final": list(start),
        "land_walk": land,
        "water_probe": list(beyond),
        "result": "PASS" if rc == 0 else "FAIL",
    }))
    print(f"\nMAP-4-R3 runtime: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
