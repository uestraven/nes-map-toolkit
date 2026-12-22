#!/usr/bin/env python3
"""MAP-4 check F: a rule-shaped map, on hardware.

    python3 tools/run_map4_runtime.py --engine build/engine-m2f6

THE ONE THING NO HEADLESS CHECK CAN DO. `test_map4.py` compiles a rule-shaped
map and reconciles its ledger with the compiler and `ld65`; that proves the
toolkit agrees with itself. Terrain automation DECIDES COLLISION -- the river
rule paints water, the bank rule paints the land beside it, a building rule
paints walls -- so the question that matters is whether the engine walks what
the rules shaped the way the toolkit says it will.

So: draw a road, a river and a cottage through the real `Session` (the same
methods the browser calls), export through the three gates, compile and link a
ROM from the promoted resources, and hand Mesen an ITINERARY computed from the
toolkit's own reachability grid:

  * walk the length of the new road        -- automated terrain carries
  * step into the new water                -- refused
  * step into the cottage wall             -- refused
  * walk across the bridge                 -- the hand-authored crossing still
                                              crosses after automation ran

Every leg starts where the last one ended; there is no teleport, because there
is no teleport in the game. If a path the toolkit calls walkable cannot be
walked on hardware, this fails and says at which step.
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nesmap import (compiler, engineio, export, render, routes,     # noqa: E402
                    session as session_mod, validate)

MAP_NAME = "watermill_i"

#: A road along row 20, west to east, in the open grass south of the street.
ROAD = [[x, 20] for x in range(4, 13)]
#: A river in the south-east, well clear of every required route. Drawn as a
#: column so the bank rule has land on both sides to shape.
RIVER = [[24, y] for y in range(15, 22)]
#: And a cottage, so a wall built by a rule can be walked into.
COTTAGE = ("cottage", 6, 15, 5, 4)

#: The existing hand-authored crossing, which must still cross afterwards.
BRIDGE_ROW = 12
BRIDGE_FROM, BRIDGE_TO = (13, 12), (18, 12)


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def route_from(ts, grid, a, b, occupied):
    path = routes.path_between(ts, grid, tuple(a), tuple(b))
    if not path:
        raise SystemExit(f"no walkable path from {a} to {b}")
    crossed = [c for c in path if tuple(c) in occupied]
    if crossed:
        raise SystemExit(f"the path {a} -> {b} crosses a character at "
                         f"{crossed}")
    return "".join({(1, 0): "r", (-1, 0): "l", (0, 1): "d", (0, -1): "u"}[
        (bx - ax, by - ay)] for (ax, ay), (bx, by) in zip(path, path[1:]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--source", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map4/runtime")
    ap.add_argument("--evidence", default="evidence/map4-runtime")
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
    prov = s.apply_provision()
    s.open_map(MAP_NAME)
    print(f"  provisioned {prov.get('added', prov.get('metatiles', '?'))} "
          f"map tile(s) for the brushes")

    # ---------------------------------------------------------------- 1 --
    heading("1. draw it: a road, a river and a cottage")
    for family, cells in (("road_dirt", ROAD), ("river", RIVER)):
        out = s.terrain_apply(family, cells)
        print(f"  {family:<10} drew {out.get('painted', 0)} cell(s), "
              f"the rule reached {out.get('shaped', 0)} more")
        if not out.get("applied", True):
            print(f"  REFUSED: {out.get('blocked')}")
            return 1
    built = s.building_place(*COTTAGE)
    print(f"  cottage    {built.get('message')}")

    # ---------------------------------------------------------------- 2 --
    heading("2. what the toolkit says about the squares it just made")
    ts = s.tileset
    result = s.validate(force=True)
    if result["errors"]:
        for f in result["errors"]:
            print(f"    {f}")
        print("  the drawing left the map invalid; nothing to export")
        return 1
    grid = result["grids"][MAP_NAME]
    doc = s.doc

    def terrain_at(x, y):
        return (doc.map.get("legend") or {}).get(doc.char_at(x, y))

    probes = {}
    for label, (x, y) in (("road", (ROAD[0][0], ROAD[0][1])),
                          ("water", (RIVER[0][0], RIVER[3][1])),
                          ("wall", (COTTAGE[1], COTTAGE[2] + 1))):
        probes[label] = {"cell": (x, y), "terrain": terrain_at(x, y),
                         "walkable": validate.walkable_at(ts, grid, x, y)}
        print(f"  {label:<6} ({x:>2},{y:>2})  {probes[label]['terrain']:<12} "
              f"walkable={probes[label]['walkable']}")
    if probes["road"]["walkable"] is not True:
        print("  DEFECT: the road the rule drew is not walkable")
        rc = 1
    for label in ("water", "wall"):
        if probes[label]["walkable"] is not False:
            print(f"  DEFECT: the {label} the rule drew is walkable")
            rc = 1

    # ---------------------------------------------------------------- 3 --
    heading("3. export through the three gates")
    done = s.export_playable()
    print(f"  {done.get('message')}")
    if not done.get("ok"):
        print("  REFUSED: " + "; ".join(done.get("errors") or []),
              file=sys.stderr)
        return 1

    # ---------------------------------------------------------------- 4 --
    heading("4. compile and link a ROM from the promoted resources")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map4-terrain",
         f"WORLD_ROOT={live}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map4-terrain.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    sha = hashlib.sha256(rom.read_bytes()).hexdigest()
    print(f"  {sha}  {rom.name}")

    # ---------------------------------------------------------------- 5 --
    heading("5. the itinerary, computed from the toolkit's own grid")
    final_ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(live)]
    final = validate.validate_set(maps, final_ts, engine.limits(),
                                  engine.bank_bytes())
    if not final["ok"]:
        for f in final["errors"]:
            print(f"    {f}")
        return 1
    fgrid = final["grids"][MAP_NAME]
    record = next(m for m in maps if m["name"] == MAP_NAME)
    occupied = {tuple(n["at"]) for n in (record.get("npcs") or [])}
    spawn = tuple(record["spawn"])
    map_id = int(record["id"])

    road_w = (ROAD[0][0], ROAD[0][1])
    road_e = (ROAD[-1][0], ROAD[-1][1])
    water = probes["water"]["cell"]
    # The bank square immediately WEST of the water probe. The bank rule
    # shaped it, so this also checks that a bank is standable.
    bank = (water[0] - 1, water[1])
    wall = probes["wall"]["cell"]
    # Below the cottage's west wall, outside the footprint.
    below_wall = (wall[0], COTTAGE[2] + COTTAGE[4])

    for label, cell in (("bank", bank), ("below the wall", below_wall)):
        if not validate.walkable_at(final_ts, fgrid, *cell):
            print(f"  DEFECT: {label} {cell} is not standable, so the probe "
                  f"beside it cannot be made")
            return 1

    legs = []
    where = spawn
    for label, target in (("to the road's west end", road_w),
                          ("ALONG THE ROAD the rule drew", road_e),
                          ("to the bank beside the new water", bank),
                          (None, None),
                          ("to the square below the cottage wall", below_wall),
                          (None, None),
                          ("to the bridge's west end", BRIDGE_FROM),
                          ("ACROSS THE BRIDGE", BRIDGE_TO)):
        if label is None:
            continue
        legs.append((label, where, target,
                     route_from(final_ts, fgrid, where, target, occupied)))
        where = target

    program = []
    for i, (label, a0, b0, route) in enumerate(legs):
        program.append(f"walk:{route}:terrain: walked {label}:{b0[0]},{b0[1]}")
        if b0 == bank:
            program.append("bump:right:terrain: stepping into the water the "
                           "river rule painted is REFUSED")
        if b0 == below_wall:
            program.append("bump:up:terrain: stepping into the cottage wall "
                           "is REFUSED")
        print(f"  {label:<40} {a0} -> {b0}  {len(route):>3} steps  {route}")
    program = "|".join(program)

    render.render_map_file(record, final_ts, live,
                           ev / f"{MAP_NAME}-shaped.png", 3)

    # ---------------------------------------------------------------- 6 --
    if a.skip_mesen:
        heading("6. SKIPPED (--skip-mesen)")
        return rc
    if not shutil.which("docker"):
        heading("6. SKIPPED -- docker is not installed")
        return rc
    heading("6. walking it in Mesen")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(ROOT / "harness" / "qualify_map4_terrain.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", f"MAP_ID={map_id}",
         "--arg", f"PROGRAM={program}",
         "--rom", str(rom), "--map", str(build / "map4-terrain.map"),
         "--dbg", str(build / "map4-terrain.dbg"),
         "--out", str(ev / "rom"), "--name", "map4-terrain",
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
        "road": [list(road_w), list(road_e)],
        "water_probe": list(water),
        "bank": list(bank),
        "wall_probe": list(wall),
        "stood_below_wall": list(below_wall),
        "bridge": [list(BRIDGE_FROM), list(BRIDGE_TO)],
        "probes": {k: {"cell": list(v["cell"]), "terrain": v["terrain"],
                       "walkable": v["walkable"]} for k, v in probes.items()},
        "legs": [{"label": l, "from": list(f), "to": list(t), "route": r}
                 for l, f, t, r in legs],
        "result": "PASS" if rc == 0 else "FAIL",
    }))
    print(f"\nMAP-4 runtime: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
