#!/usr/bin/env python3
"""MAP-1 item 6: push an EDITED resource tree through the compiler, the linker
and the emulator.

MAP-0 proved the edit was correct in the DATA -- Periods I and III byte-
identical, Period II's compiled block changed. It never ran the edited map on
hardware. This does:

  1. copy the fixture, and move the Period II bridge from row 12 to row 7
     through the real proposal workflow and the real three-gate staged export;
  2. compile and LINK a ROM from the edited tree;
  3. walk it in Mesen: Period I still crosses at row 12, Period II refuses the
     old row and carries on the new one, Period III carries on both of its
     crossings;
  4. re-run the MAP-0 scenario against the UNEDITED ROM, so the regression and
     the new coverage are both on the record from one command.
"""

from __future__ import annotations

import argparse
import copy
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (capacity, compiler, document, engineio, proposal, routes,
                    validate)

BRIDGE_OLD_ROW, BRIDGE_NEW_ROW = 12, 7
BRIDGE_COLS = (14, 15, 16, 17)


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 62 - len(text)))


def build_rom(engine, root, build, name, timeout=1800) -> dict:
    proc = subprocess.run(
        ["make", "world", f"BUILD={build}", f"WORLD_NAME={name}",
         f"WORLD_ROOT={root}"],
        cwd=str(engine.root), capture_output=True, text=True, timeout=timeout)
    rom = pathlib.Path(build) / f"{name}.nes"
    return {"ok": proc.returncode == 0 and rom.is_file(), "rom": rom,
            "stderr": proc.stderr[-1500:]}


def mesen(engine, script, rom, build, name, out, timeout=400) -> dict:
    base = pathlib.Path(build)
    proc = subprocess.run(
        ["python3", "-I", "tools/container/run.py",
         "--script", str(script), "--mode", "authentic", "--symbols", "world",
         "--rom", str(rom), "--map", str(base / f"{name}.map"),
         "--dbg", str(base / f"{name}.dbg"),
         "--out", str(out), "--name", name,
         "--timeout", str(timeout), "--keep-log"],
        cwd=str(engine.root), capture_output=True, text=True,
        timeout=timeout + 300)
    return {"ok": proc.returncode == 0, "stdout": proc.stdout,
            "stderr": proc.stderr}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill")
    ap.add_argument("--work", default="build/map1/integration")
    ap.add_argument("--evidence", default="evidence/map1")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(pathlib.Path(a.engine).expanduser())
    limits, bank = engine.limits(), engine.bank_bytes()
    fixture = pathlib.Path(a.fixture).resolve()
    work = pathlib.Path(a.work).resolve()
    evidence = pathlib.Path(a.evidence).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    evidence.mkdir(parents=True, exist_ok=True)
    rc = 0

    print(f"engine {engine.describe} ({engine.revision[:12]})")

    # ---------------------------------------------------------------- 1 --
    heading("1. edit Period II through the real export gates")
    live = work / "edited"
    shutil.copytree(fixture, live, symlinks=True)
    ts = engineio.load_tileset(engineio.resource_root_tileset(live))
    doc = document.MapDocument(
        engineio.load_map(live / "maps" / "watermill_ii.json"), ts)
    before_rev = doc.revision

    cells = [(x, BRIDGE_NEW_ROW, "#") for x in BRIDGE_COLS]
    cells += [(x, BRIDGE_OLD_ROW, "W" if x in (14, 17) else "~")
              for x in BRIDGE_COLS]
    prop = proposal.make(doc, cells, "move the bridge from row 12 to row 7")
    report = proposal.apply(prop, doc)
    print(f"  proposal applied: {report['cells_changed']} cells, "
          f"{before_rev} -> {doc.revision}")

    # The landmarks move with the terrain they name, deliberately and by hand.
    doc.set_landmark("bridge_west", (14, BRIDGE_NEW_ROW))
    doc.set_landmark("bridge_east", (17, BRIDGE_NEW_ROW))

    def write_fn(tree):
        engineio.save_map(doc.map,
                          pathlib.Path(tree) / "maps" / "watermill_ii.json")

    res = compiler.staged_export(
        write_fn, live, engine,
        precheck=compiler.toolkit_precheck(ts, limits, bank))
    if not res["ok"]:
        print(f"  REFUSED at the {res.get('stage')} gate:")
        print(res["stderr"][:1200], file=sys.stderr)
        return 1
    print(f"  staged export: passed the destructive, validation and compiler "
          f"gates; promoted={res['promoted']}")

    edited = [engineio.strip_private(m)
              for m in engineio.resource_root_maps(live)]
    result = validate.validate_set(edited, ts, limits, bank)
    print(f"  {validate.format_report(result)}")
    print(routes.format_route_table(
        routes.route_table(edited, ts, result["grids"])))
    led = capacity.bank_ledger(edited, bank, limits["max_map_encoded_bytes"])
    print(f"  edited tree: {led['used']} of {bank} bytes, {led['free']} free")

    # ---------------------------------------------------------------- 2 --
    heading("2. build a ROM from the edited tree")
    edited_build = work / "rom-edited"
    rom_e = build_rom(engine, live, edited_build, "map1-edited")
    if not rom_e["ok"]:
        print(rom_e["stderr"], file=sys.stderr)
        return 1
    import hashlib
    print(f"  {hashlib.sha256(rom_e['rom'].read_bytes()).hexdigest()}  "
          f"{rom_e['rom'].name}")

    heading("2b. build a ROM from the UNEDITED fixture, for regression")
    base_build = work / "rom-baseline"
    rom_b = build_rom(engine, fixture, base_build, "map1-unedited")
    if not rom_b["ok"]:
        print(rom_b["stderr"], file=sys.stderr)
        return 1
    print(f"  {hashlib.sha256(rom_b['rom'].read_bytes()).hexdigest()}  "
          f"{rom_b['rom'].name}")
    print(f"  the two ROMs differ: "
          f"{rom_e['rom'].read_bytes() != rom_b['rom'].read_bytes()}")

    # ---------------------------------------------------------------- 3 --
    heading("3. walk the EDITED ROM in Mesen")
    here = pathlib.Path(__file__).resolve().parent.parent
    run = mesen(engine, here / "harness" / "qualify_map1_edited.lua",
                rom_e["rom"], edited_build, "map1-edited",
                evidence / "edited")
    for line in run["stdout"].strip().splitlines():
        print(f"  {line}")
    if not run["ok"]:
        print(run["stderr"][-1200:], file=sys.stderr)
        rc = 1

    # ---------------------------------------------------------------- 4 --
    heading("4. re-run the MAP-0 scenario against the UNEDITED ROM")
    regress = mesen(engine, here / "harness" / "qualify_map0_watermill.lua",
                    rom_b["rom"], base_build, "map1-unedited",
                    evidence / "regression")
    for line in regress["stdout"].strip().splitlines():
        print(f"  {line}")
    if not regress["ok"]:
        print(regress["stderr"][-1200:], file=sys.stderr)
        rc = 1

    print(f"\nMAP-1 integration: {'PASS' if rc == 0 else 'FAIL'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
