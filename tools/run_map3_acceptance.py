#!/usr/bin/env python3
"""MAP-3 acceptance, headless half: the edited ROM and its emulator run.

`tools/gui_map3.py` does the walkthrough through the real widgets. This takes
the tree that walkthrough produces -- Period II's bridge moved to row 7, its
landmarks moved with it, and a pixel change in the bridge plank -- compiles and
links a ROM, and verifies on hardware:

  * the EDITED GRAPHICS are what the editor drew, read out of the running PPU;
  * TRAVERSAL: the moved bridge carries the player across;
  * WATER COLLISION: stepping off it is refused;
  * TRANSITIONS: the mill door still arrives in the interior and comes back.

Period I and III are checked byte-for-byte on the way through, because a
compiled ROM that looks right says nothing about the two maps nobody edited.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (art, compiler, document, engineio, export, periods, render,
                    routes, validate)

BRIDGE_OLD_ROW, BRIDGE_NEW_ROW = 12, 7
BRIDGE_COLS = (14, 15, 16, 17)
CHECKED_TILES = ("plank_l", "rail_l", "bank_dry", "grass_a")


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--source", default="review/watermill-review")
    ap.add_argument("--work", default="build/map3/acceptance")
    ap.add_argument("--evidence", default="evidence/map3")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(pathlib.Path(a.engine).expanduser())
    limits, bank = engine.limits(), engine.bank_bytes()
    work = pathlib.Path(a.work).resolve()
    ev = pathlib.Path(a.evidence).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    ev.mkdir(parents=True, exist_ok=True)
    live = work / "tree"
    shutil.copytree(a.source, live, symlinks=True)
    here = pathlib.Path(__file__).resolve().parent.parent
    rc = 0

    baseline = export.tree_hashes(live)

    # ---------------------------------------------------------------- 1 --
    heading("1. move the bridge and its landmarks, through the export gates")
    ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    sheet = art.TileSheet.load(live / ts["tile_sheet"])
    doc = document.MapDocument(
        engineio.load_map(live / "maps" / "watermill_ii.json"), ts)

    doc.paint_many([(x, BRIDGE_NEW_ROW, "H") for x in BRIDGE_COLS])
    doc.paint_many([(x, BRIDGE_OLD_ROW, "W" if x in (14, 17) else "~")
                    for x in BRIDGE_COLS])
    doc.set_landmark("bridge_west", (14, BRIDGE_NEW_ROW))
    doc.set_landmark("bridge_east", (17, BRIDGE_NEW_ROW))
    print(f"  row {BRIDGE_NEW_ROW}: "
          f"{doc.map['rows'][BRIDGE_NEW_ROW][12:20]!r}")
    print(f"  row {BRIDGE_OLD_ROW}: "
          f"{doc.map['rows'][BRIDGE_OLD_ROW][12:20]!r}")

    # A PIXEL CHANGE THROUGH THE SAME SAVE PATH: darken the plank's grain.
    plank_before = list(sheet.tile("plank_l"))
    sheet.set_tile("plank_l", ["33333333", "31111113", "33333333", "31111113",
                               "33333333", "31111113", "33333333", "31111113"])
    print(f"  plank_l repainted: {plank_before[0]!r} -> "
          f"{sheet.tile('plank_l')[0]!r}")

    sheet_rel = ts["tile_sheet"]

    def write_fn(tree):
        tree = pathlib.Path(tree)
        engineio.save_map(engineio.strip_private(doc.map),
                          tree / "maps" / "watermill_ii.json")
        engineio.write_text_atomic(tree / sheet_rel, sheet.dumps())

    res = compiler.staged_export(write_fn, live, engine,
                                 label="MAP-3 acceptance")
    print(f"  export: {res.get('stage')} "
          f"{'promoted' if res.get('promoted') else 'REFUSED'}")
    if not res["ok"]:
        print(res["stderr"][:900], file=sys.stderr)
        return 1
    print(f"  added    {res['added'] or 'none'}")
    print(f"  modified {res['modified']}")
    print(f"  durability: {res['durability']}")
    if sorted(res["modified"]) != sorted(["maps/watermill_ii.json",
                                          sheet_rel]):
        print("  DEFECT: the promotion touched something else")
        rc = 1

    # ---------------------------------------------------------------- 2 --
    heading("2. Periods I and III, and the interior, are untouched")
    now = export.tree_hashes(live)
    for name in ("watermill_i", "watermill_iii", "mill_interior"):
        rel = f"maps/{name}.json"
        same = baseline[rel] == now[rel]
        print(f"  {name:<14} {'BYTE-IDENTICAL' if same else 'CHANGED'}")
        if not same:
            rc = 1

    # ---------------------------------------------------------------- 3 --
    heading("3. the route, re-inspected after the move")
    final_ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    final_sheet = art.TileSheet.load(live / final_ts["tile_sheet"])
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(live)]
    result = validate.validate_set(maps, final_ts, limits, bank,
                                   tiles=final_sheet.rows)
    print(f"  {validate.format_report(result).splitlines()[0]}")
    if not result["ok"]:
        for f in result["errors"]:
            print(f"    {f}")
        return 1
    table = routes.route_table(maps, final_ts, result["grids"])
    for r in table:
        if r["map"] != "watermill_ii":
            continue
        print(f"  {r['requirement']:<9} {r['from']:<30} {r['to']:<24} "
              f"{r['steps'] if r['steps'] is not None else '-':>4}  "
              f"{'walks' if r['reachable'] else 'DOES NOT WALK'}")
        if r["requirement"] == "required" and not r["reachable"]:
            rc = 1

    # ---------------------------------------------------------------- 4 --
    heading("4. compile and link a ROM")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map3-accept",
         f"WORLD_ROOT={live}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map3-accept.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    print(f"  {hashlib.sha256(rom.read_bytes()).hexdigest()}  {rom.name}")

    # THE ROUTE THE TOOLKIT COMPUTED, HANDED TO THE EMULATOR TO WALK.
    # A greedy walker in Lua cannot route around the mill -- it tried, and
    # stopped at the roof. Passing the analysed path turns the emulator run
    # into a CHECK ON THE ANALYSIS: if the toolkit's path cannot actually be
    # walked on hardware, the run fails and says at which step.
    grid = result["grids"]["watermill_ii"]
    spawn = tuple(next(m for m in maps
                       if m["name"] == "watermill_ii")["spawn"])
    door = (23, 11)
    path = routes.path_between(final_ts, grid, spawn, door)
    if not path:
        print("  DEFECT: the toolkit found no path from the spawn to the door")
        return 1
    steps = []
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        steps.append({(1, 0): "r", (-1, 0): "l", (0, 1): "d",
                      (0, -1): "u"}[(bx - ax, by - ay)])
    route = "".join(steps)
    print(f"  analysed route, {len(route)} steps from {spawn} to {door}:")
    print(f"    {route}")

    expected = []
    for name in CHECKED_TILES:
        index = final_ts["tiles"].index(name)
        data = art.encode_tile(final_sheet.tile(name))
        expected.append(f"{name}:{index}:{data.hex()}")
        print(f"  tile {name:<12} index {index:>3}  {data.hex()}")

    # ---------------------------------------------------------------- 5 --
    heading("5. graphics, traversal, water collision and transitions in Mesen")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(here / "harness" / "qualify_map3_accept.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", "TILES=" + ",".join(expected),
         "--arg", f"BRIDGE_ROW={BRIDGE_NEW_ROW}",
         "--arg", f"ROUTE={route}",
         "--arg", f"SPAWN={spawn[0]},{spawn[1]}",
         "--arg", f"DOOR={door[0]},{door[1]}",
         "--rom", str(rom), "--map", str(build / "map3-accept.map"),
         "--dbg", str(build / "map3-accept.dbg"),
         "--out", str(ev / "rom"), "--name", "map3-accept",
         "--timeout", "300", "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=700)
    for line in run.stdout.strip().splitlines():
        print(f"  {line}")
    if run.returncode != 0:
        print(run.stderr[-1500:], file=sys.stderr)
        rc = 1

    # ---------------------------------------------------------------- 6 --
    heading("6. native-scale and enlarged views")
    for m in maps:
        if m["width"] > 20:
            for scale, sub in ((1, "views-native"), (3, "views")):
                render.render_map_file(m, final_ts, live,
                                       ev / sub / f"{m['name']}-accept.png",
                                       scale)
    print(f"  written under {ev}")

    (ev / "acceptance-summary.json").write_text(engineio.dump_json({
        "engine": engine.as_dict(),
        "rom_sha256": hashlib.sha256(rom.read_bytes()).hexdigest(),
        "modified": res["modified"], "added": res["added"],
        "durability": res["durability"],
        "untouched": {n: baseline[f"maps/{n}.json"] == now[f"maps/{n}.json"]
                      for n in ("watermill_i", "watermill_iii",
                                "mill_interior")},
        "ppu_tiles": expected,
        "analysed_route": route,
        "analysed_route_steps": len(route),
        "result": "PASS" if rc == 0 else "FAIL",
    }))
    print(f"\nMAP-3 acceptance: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
