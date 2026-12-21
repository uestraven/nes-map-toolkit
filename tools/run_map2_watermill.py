#!/usr/bin/env python3
"""MAP-2 item 3: the Watermill shared-riverbank demonstration, with byte evidence.

The sequence the assignment asks for, run against a working copy:

  1. show the riverbank tile shared across all three periods;
  2. EDIT IT GLOBALLY -- every period changes, which is the correct and usually
     unwanted outcome;
  3. UNDO, and prove the undo is exact;
  4. make a WEATHERED PERIOD III VARIANT -- a local copy;
  5. prove Periods I and II are unchanged in VISUALS and in BEHAVIOUR.

THE HARD PART IS STEP 5, AND IT IS WHY THIS SCRIPT DECODES THE CHR. A local
copy adds a tile, so the shared CHR binary NECESSARILY changes -- a byte
comparison of `world_chr.bin` says "different" and tells you nothing about
whether Period I looks the same. So the comparison is made where the answer
lives:

  * the REFERENCES -- which metatile each period's legend names, and which
    tiles each of those metatiles names;
  * the DECODED GRAPHICS -- the actual 8x8 patterns pulled back out of the
    built CHR image at the indices those references resolve to.

Period I is unchanged if and only if every pattern it can display decodes
identically, whatever happened to the rest of the binary.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (art, compiler, engineio, export, render, routes, shared,
                    validate)

TILE = "bank_dry"
VARIANT_SUFFIX = "_weathered"
PERIOD_III = "watermill_iii"


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def decoded_tiles(gen_dir, ts) -> dict:
    """`{tile name: 8 rows}` read back OUT of the built CHR image."""
    chr_bin = (pathlib.Path(gen_dir) / "world_chr.bin").read_bytes()
    out = {}
    for index, name in enumerate(ts["tiles"]):
        at = index * art.TILE_BYTES
        out[name] = art.decode_tile(chr_bin[at:at + art.TILE_BYTES])
    return out


def visible_patterns(m: dict, ts: dict, decoded: dict) -> dict:
    """Every 8x8 pattern one map can actually display, by metatile quadrant.

    This is the unit Period I's "unchanged visuals" claim is made in: not the
    whole CHR binary, and not the tileset, but the patterns this map's own
    legend can resolve to.
    """
    mt_by_name = {mt["name"]: mt for mt in ts["metatiles"]}
    used = set()
    for ch, mtname in (m.get("legend") or {}).items():
        if any(ch in row for row in m.get("rows") or []):
            used.add(mtname)
    out = {}
    for mtname in sorted(used):
        mt = mt_by_name.get(mtname)
        if mt is None:
            continue
        for q, tname in enumerate(mt.get("tiles") or []):
            out[f"{mtname}.{('tl', 'tr', 'bl', 'br')[q]}"] = decoded.get(tname)
    return out


def compile_to(engine, root, out):
    res = compiler.compile_resources(engine, root, out)
    if not res["ok"]:
        print(res["stderr"][-1200:], file=sys.stderr)
        raise SystemExit(1)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill-art")
    ap.add_argument("--work", default="build/map2/watermill")
    ap.add_argument("--evidence", default="evidence/map2")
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
    shutil.copytree(a.fixture, live, symlinks=True)
    rc = 0

    ts_rel = "tilesets/watermill.json"
    sheet_rel = "tiles/watermill.tiles"

    def load():
        ts = engineio.load_tileset(engineio.resource_root_tileset(live))
        sheet = art.TileSheet.load(live / ts["tile_sheet"])
        maps = [engineio.strip_private(m)
                for m in engineio.resource_root_maps(live)]
        return ts, sheet, maps

    # ---------------------------------------------------------------- 1 --
    heading("1. the riverbank is shared across all three periods")
    ts, sheet, maps = load()
    usage = shared.tile_usage(ts, maps)[TILE]
    print(shared.format_usage(TILE, usage, "tile"))
    print()
    print(shared.format_capacity(shared.capacity(ts, sheet.rows, limits)))

    base_gen = work / "gen-base"
    compile_to(engine, live, base_gen)
    base_hashes = compiler.hash_generated(base_gen)
    base_decoded = decoded_tiles(base_gen, ts)
    base_visible = {m["name"]: visible_patterns(m, ts, base_decoded)
                    for m in maps}
    # SNAPSHOT THE LEGENDS NOW. Step 4 repoints one of them IN PLACE, so
    # comparing the live objects later would report "unchanged" for the very
    # map that changed -- which is how the first run read.
    base_legends = {m["name"]: dict(m.get("legend") or {}) for m in maps}
    print(f"\n  world_chr.bin {base_hashes['world_chr.bin']}")
    print(f"  {len(ts['tiles'])} tiles decoded back out of the built image")

    for m in maps:
        if m["width"] > 20:
            render.render_map_file(m, ts, live,
                                   ev / "views" / f"{m['name']}-before.png", 2)
            render.render_map_file(m, ts, live,
                                   ev / "views-native" /
                                   f"{m['name']}-before.png", 1)
    print(f"  rendered before-views at native scale and 2x into {ev}")

    # ---------------------------------------------------------------- 2 --
    heading("2. a GLOBAL edit: paint the shared tile")
    before_pixels = list(sheet.tile(TILE))
    weathered = ["3.3..3.3", ".33.33..", "3..33..3", ".3..3.33",
                 "3.33..3.", "..3.33.3", "3.3..33.", ".33.3..3"]
    sheet.set_tile(TILE, weathered)

    def write_sheet(tree):
        engineio.write_text_atomic(pathlib.Path(tree) / sheet_rel,
                                   sheet.dumps())

    res = compiler.staged_export(write_sheet, live, engine,
                                 label="global riverbank edit")
    print(f"  export: {res.get('stage')} "
          f"{'promoted' if res.get('promoted') else 'refused'}")
    if not res["ok"]:
        print(res["stderr"][:600], file=sys.stderr)
        return 1
    print(f"  changed files: {', '.join(res['changed'])}")

    g_gen = work / "gen-global"
    compile_to(engine, live, g_gen)
    g_decoded = decoded_tiles(g_gen, ts)
    g_visible = {m["name"]: visible_patterns(m, ts, g_decoded) for m in maps}
    print(f"  world_chr.bin "
          f"{compiler.hash_generated(g_gen)['world_chr.bin']}")
    print("  decoded graphics each period can display:")
    for name in sorted(base_visible):
        changed = [k for k in base_visible[name]
                   if base_visible[name][k] != g_visible[name].get(k)]
        print(f"    {name:<14} {len(changed)} pattern(s) changed"
              + (f": {', '.join(changed)}" if changed else ""))
    affected = [n for n in base_visible
                if base_visible[n] != g_visible[n]]
    print(f"  -> a global edit changes {len(affected)} of {len(base_visible)} "
          f"maps: {', '.join(affected)}. That is correct, and in a "
          f"period-based game it is usually not what was wanted.")

    # ---------------------------------------------------------------- 3 --
    heading("3. undo the global edit")
    sheet.set_tile(TILE, before_pixels)
    res = compiler.staged_export(write_sheet, live, engine, label="undo")
    if not res["ok"]:
        print(res["stderr"][:600], file=sys.stderr)
        return 1
    u_gen = work / "gen-undone"
    compile_to(engine, live, u_gen)
    u_hashes = compiler.hash_generated(u_gen)
    cmp = compiler.compare_generated(base_hashes, u_hashes)
    print(f"  generated artifacts after the undo: "
          f"{'ALL TEN IDENTICAL to the baseline' if cmp['identical'] else 'CHANGED: ' + ', '.join(cmp['changed'])}")
    print(f"  tile sheet byte-identical to the authored file: "
          f"{(live / sheet_rel).read_bytes() == pathlib.Path(a.fixture, sheet_rel).read_bytes()}")
    if not cmp["identical"]:
        rc = 1

    # ---------------------------------------------------------------- 4 --
    heading("4. a LOCAL copy: a weathered Period III variant")
    ts, sheet, maps = load()
    plan = shared.plan_variant(ts, maps, TILE, [PERIOD_III], VARIANT_SUFFIX)
    print(shared.format_plan(plan))
    problems = shared.check_plan_capacity(
        plan, shared.capacity(ts, sheet.rows, limits))
    if problems:
        for f in problems:
            print(f"  {f}")
        return 1

    new_ts = copy.deepcopy(ts)
    new_ts["tiles"] = list(new_ts["tiles"]) + [plan["new_tile"]]
    for mt in plan["new_metatiles"]:
        new_ts["metatiles"].append(copy.deepcopy(mt))
    sheet.add_tile(plan["new_tile"], weathered)
    repointed = {}
    for r in plan["repoints"]:
        m = next(x for x in maps if x["name"] == r["map"])
        m["legend"][r["char"]] = r["to"]
        repointed[r["map"]] = m

    def write_variant(tree):
        tree = pathlib.Path(tree)
        engineio.write_text_atomic(tree / sheet_rel, sheet.dumps())
        engineio.write_text_atomic(
            tree / ts_rel,
            engineio.dump_json(engineio.strip_private(new_ts)))
        for name, m in repointed.items():
            engineio.save_map(m, tree / "maps" / f"{name}.json")

    res = compiler.staged_export(write_variant, live, engine,
                                 label="period III variant")
    print(f"  export: {res.get('stage')} "
          f"{'promoted' if res.get('promoted') else 'REFUSED'}")
    if not res["ok"]:
        print(res["stderr"][:800], file=sys.stderr)
        return 1
    print(f"  changed files: {', '.join(res['changed'])}")
    if sorted(res["changed"]) != sorted(
            [sheet_rel, ts_rel, f"maps/{PERIOD_III}.json"]):
        print("  DEFECT: the promotion touched something it should not have")
        rc = 1

    v_gen = work / "gen-variant"
    compile_to(engine, live, v_gen)
    v_hashes = compiler.hash_generated(v_gen)
    ts2, sheet2, maps2 = load()
    v_decoded = decoded_tiles(v_gen, ts2)
    v_visible = {m["name"]: visible_patterns(m, ts2, v_decoded) for m in maps2}

    # ---------------------------------------------------------------- 5 --
    heading("5. Periods I and II: unchanged visuals and unchanged behaviour")
    print(f"  world_chr.bin changed: "
          f"{base_hashes['world_chr.bin'] != v_hashes['world_chr.bin']}  "
          f"-- NECESSARILY, a tile was added to a shared binary")
    print(f"  world_tileset.inc changed: "
          f"{base_hashes['world_tileset.inc'] != v_hashes['world_tileset.inc']}"
          f"  -- a metatile was added")
    print("  so the comparison is made on REFERENCES and DECODED GRAPHICS:")
    print()
    for name in sorted(base_visible):
        same = base_visible[name] == v_visible.get(name)
        diff = [k for k in base_visible[name]
                if base_visible[name][k] != v_visible.get(name, {}).get(k)]
        verdict = "IDENTICAL" if same else f"differs in {', '.join(diff)}"
        print(f"    {name:<14} decoded patterns: {verdict}")
        if name != PERIOD_III and not same:
            rc = 1
        if name == PERIOD_III and same:
            print("      WARNING: Period III should have changed")
            rc = 1
    print()
    for name in sorted(base_visible):
        a_legend = base_legends[name]
        b_legend = next(m["legend"] for m in maps2 if m["name"] == name)
        changed = {k: (a_legend.get(k), b_legend.get(k))
                   for k in set(a_legend) | set(b_legend)
                   if a_legend.get(k) != b_legend.get(k)}
        print(f"    {name:<14} legend references: "
              + ("unchanged" if not changed
                 else ", ".join(f"{k!r} {x} -> {y}"
                                for k, (x, y) in sorted(changed.items()))))

    # ---- behaviour: the compiled map bytes and the route analysis -------
    base_blocks = _map_blocks(base_gen / "world_maps.inc")
    v_blocks = _map_blocks(v_gen / "world_maps.inc")
    print()
    for name in sorted(base_blocks):
        same = base_blocks[name] == v_blocks.get(name)
        print(f"    {name:<14} compiled map block: "
              f"{'BYTE-IDENTICAL' if same else 'differs'}")
        if name != PERIOD_III and not same:
            rc = 1

    result = validate.validate_set(maps2, ts2, limits, bank,
                                   tiles=sheet2.rows)
    print(f"\n  {validate.format_report(result)}")
    table = routes.route_table(maps2, ts2, result["grids"])
    required = [r for r in table if r["requirement"] == "required"]
    bad = [r for r in required if not r["reachable"]]
    print(f"  required routes still walkable: {len(required) - len(bad)} of "
          f"{len(required)}")
    if bad:
        rc = 1
    for m in maps2:
        if m["width"] > 20:
            render.render_map_file(m, ts2, live,
                                   ev / "views" / f"{m['name']}-after.png", 2)
            render.render_map_file(m, ts2, live,
                                   ev / "views-native" /
                                   f"{m['name']}-after.png", 1)
    print(f"  rendered after-views into {ev}")

    summary = {
        "engine": engine.as_dict(),
        "tile": TILE,
        "shared_across": usage["periods"],
        "global_edit_affected_maps": affected,
        "undo_restored_all_ten_artifacts": cmp["identical"],
        "variant_plan": {"new_tile": plan["new_tile"],
                         "new_metatiles": [mt["name"]
                                           for mt in plan["new_metatiles"]],
                         "repoints": plan["repoints"],
                         "untouched": plan["untouched_maps"],
                         "cost": plan["cost"]},
        "variant_changed_files": res["changed"],
        "chr_binary_changed": base_hashes["world_chr.bin"]
                              != v_hashes["world_chr.bin"],
        "legends_changed": {
            name: {k: [base_legends[name].get(k),
                       next(m["legend"] for m in maps2
                            if m["name"] == name).get(k)]
                   for k in set(base_legends[name])
                   | set(next(m["legend"] for m in maps2
                              if m["name"] == name))
                   if base_legends[name].get(k)
                   != next(m["legend"] for m in maps2
                           if m["name"] == name).get(k)}
            for name in sorted(base_legends)},
        "decoded_patterns_identical": {
            name: base_visible[name] == v_visible.get(name)
            for name in sorted(base_visible)},
        "compiled_blocks_identical": {
            name: base_blocks[name] == v_blocks.get(name)
            for name in sorted(base_blocks)},
        "result": "PASS" if rc == 0 else "FAIL",
    }
    (ev / "watermill-shared-art.json").write_text(engineio.dump_json(summary))
    print(f"\nMAP-2 item 3: {summary['result']}  "
          f"(summary in {ev / 'watermill-shared-art.json'})")
    return rc


def _map_blocks(path) -> dict:
    import re
    banner = re.compile(r"^; ---- (\S+): \d+x\d+ metatiles")
    blocks, current, name = {}, [], None
    for line in pathlib.Path(path).read_text().splitlines():
        m = banner.match(line)
        if m:
            if name:
                blocks[name] = "\n".join(current)
            name, current = m.group(1), []
            continue
        if name:
            current.append(line)
    if name:
        blocks[name] = "\n".join(current)
    return blocks


if __name__ == "__main__":
    sys.exit(main())
