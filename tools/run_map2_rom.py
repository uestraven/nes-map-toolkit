#!/usr/bin/env python3
"""MAP-2 item 4: build a ROM from the EDITED art fixture and verify it on hardware.

  1. apply the Period III weathered variant through the real export gates;
  2. compile and LINK a ROM;
  3. run it under Mesen and compare the BACKGROUND PATTERN TABLE, read out of
     the running PPU, against the patterns the editor drew -- then walk the
     wooden bridge and test water collision;
  4. capture native-scale and enlarged views of the result.

The expected patterns are taken from the tile sheet here and passed to the Lua
item as an argument, so the emulator is compared with the SOURCE rather than
with another copy of the toolkit's own arithmetic.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import art, compiler, engineio, render, shared, validate

TILE = "bank_dry"
SUFFIX = "_weathered"
PERIOD_III = "watermill_iii"
WEATHERED = ["3.3..3.3", ".33.33..", "3..33..3", ".3..3.33",
             "3.33..3.", "..3.33.3", "3.3..33.", ".33.3..3"]

#: Which tiles the emulator run checks in the PPU. Chosen to cover the four
#: things that could go wrong: the shared original still present, the variant
#: present at its own index, an untouched tile unaffected, and the bridge.
CHECKED = ("bank_dry", "bank_dry_weathered", "grass_a", "plank_l")


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map2/rom")
    ap.add_argument("--evidence", default="evidence/map2")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(pathlib.Path(a.engine).expanduser())
    limits, bank = engine.limits(), engine.bank_bytes()
    work = pathlib.Path(a.work).resolve()
    ev = pathlib.Path(a.evidence).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    live = work / "tree"
    shutil.copytree(a.fixture, live, symlinks=True)
    here = pathlib.Path(__file__).resolve().parent.parent
    rc = 0

    # ---------------------------------------------------------------- 1 --
    heading("1. apply the Period III variant through the export gates")
    ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    sheet = art.TileSheet.load(live / ts["tile_sheet"])
    maps = [engineio.strip_private(m)
            for m in engineio.resource_root_maps(live)]
    plan = shared.plan_variant(ts, maps, TILE, [PERIOD_III], SUFFIX)
    print(shared.format_plan(plan))

    new_ts = copy.deepcopy(ts)
    new_ts["tiles"] = list(new_ts["tiles"]) + [plan["new_tile"]]
    for mt in plan["new_metatiles"]:
        new_ts["metatiles"].append(copy.deepcopy(mt))
    sheet.add_tile(plan["new_tile"], WEATHERED)
    repointed = {}
    for r in plan["repoints"]:
        m = next(x for x in maps if x["name"] == r["map"])
        m["legend"][r["char"]] = r["to"]
        repointed[r["map"]] = m

    ts_rel = str(pathlib.Path(engineio.resource_root_tileset(live))
                 .relative_to(live))
    sheet_rel = ts["tile_sheet"]

    def write_variant(tree):
        tree = pathlib.Path(tree)
        engineio.write_text_atomic(tree / sheet_rel, sheet.dumps())
        engineio.write_text_atomic(
            tree / ts_rel,
            engineio.dump_json(engineio.strip_private(new_ts)))
        for name, m in repointed.items():
            engineio.save_map(m, tree / "maps" / f"{name}.json")

    res = compiler.staged_export(write_variant, live, engine,
                                 label="MAP-2 ROM variant")
    print(f"  export: {res.get('stage')} "
          f"{'promoted' if res.get('promoted') else 'REFUSED'}")
    if not res["ok"]:
        print(res["stderr"][:900], file=sys.stderr)
        return 1
    print(f"  changed: {', '.join(res['changed'])}")

    final_ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    final_sheet = art.TileSheet.load(live / final_ts["tile_sheet"])
    final_maps = [engineio.strip_private(m)
                  for m in engineio.resource_root_maps(live)]
    result = validate.validate_set(final_maps, final_ts, limits, bank,
                                   tiles=final_sheet.rows)
    print(f"  {validate.format_report(result).splitlines()[0]}")
    print(shared.format_capacity(shared.capacity(final_ts, final_sheet.rows,
                                                 limits)))

    # ---------------------------------------------------------------- 2 --
    heading("2. compile and link a ROM")
    build = work / "build"
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", "WORLD_NAME=map2-art",
         f"WORLD_ROOT={live}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=1800)
    rom = build / "map2-art.nes"
    if proc.returncode != 0 or not rom.is_file():
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    print(f"  {hashlib.sha256(rom.read_bytes()).hexdigest()}  {rom.name}")

    # The patterns the editor drew, at the indices the tileset's order gives
    # them. This is what the emulator is compared against.
    expected = []
    for name in CHECKED:
        if name not in final_ts["tiles"]:
            print(f"  DEFECT: {name!r} is not in the tileset")
            rc = 1
            continue
        index = final_ts["tiles"].index(name)
        data = art.encode_tile(final_sheet.tile(name))
        expected.append(f"{name}:{index}:{data.hex()}")
        print(f"  tile {name:<22} index {index:>3}  {data.hex()}")

    # ---------------------------------------------------------------- 3 --
    heading("3. verify the PPU pattern table and walk the bridge in Mesen")
    run = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(here / "harness" / "qualify_map2_art.lua"),
         "--mode", "authentic", "--symbols", "world",
         "--arg", "TILES=" + ",".join(expected),
         "--rom", str(rom), "--map", str(build / "map2-art.map"),
         "--dbg", str(build / "map2-art.dbg"),
         "--out", str(ev / "rom"), "--name", "map2-art",
         "--timeout", "300", "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=700)
    for line in run.stdout.strip().splitlines():
        print(f"  {line}")
    if run.returncode != 0:
        print(run.stderr[-1500:], file=sys.stderr)
        rc = 1

    # ---------------------------------------------------------------- 4 --
    heading("4. native-scale and enlarged views")
    for m in final_maps:
        if m["width"] > 20:
            for scale, sub in ((1, "views-native"), (3, "views")):
                p = render.render_map_file(
                    m, final_ts, live, ev / sub / f"{m['name']}-rom.png",
                    scale)
                print(f"  {p}")

    print(f"\nMAP-2 ROM: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
