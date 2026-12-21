#!/usr/bin/env python3
"""Assignment step 6: the six required rejections, with their actual messages.

For each condition the script breaks a COPY of the fixture one way, shows what
the toolkit reports, shows what the engine's own compiler says about the same
tree, and proves the live resource tree still holds the previous valid export.

The toolkit reports every problem at once and names the map and the cell; the
compiler stops at the first and is the authority. Both are shown because a
toolkit message nobody can act on is no better than a linker error.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import capacity, compiler, engineio, periods, validate


def _rows_with(m, y, x0, text):
    rows = list(m["rows"])
    rows[y] = rows[y][:x0] + text + rows[y][x0 + len(text):]
    m["rows"] = rows


# Each case: a name, the map to break, how to break it, and the finding code
# the toolkit must produce.
CASES = [
    ("blocked spawn", "watermill_i", "BLOCKED_SPAWN",
     lambda m: m.update(spawn=[15, 5])),
    ("unreachable required exit", "watermill_i", "ROUTE_UNREACHABLE",
     lambda m: _rows_with(m, 12, 14, "W~~W")),
    ("missing destination", "watermill_ii", "MISSING_DESTINATION",
     lambda m: m["transitions"][0].update(to="mill_cellar")),
    ("invalid metatile", "watermill_iii", "INVALID_METATILE",
     lambda m: _rows_with(m, 3, 7, "Q")),
    # GROWN, not rebuilt: the transitions and NPC records are kept so the
    # DESTRUCTIVE gate has nothing to say and the refusal is attributable to
    # the budget alone. An earlier version dropped them and was refused one
    # gate earlier, which is correct behaviour and useless as evidence.
    ("oversized individual map", "watermill_i", "OVERSIZED_MAP",
     lambda m: m.update(width=120, height=80, rows=["." * 120] * 80,
                        spawn=[1, 1], init_view=[0, 0])),
]


def aggregate_case(ts):
    """The aggregate case needs a whole SET, not one broken map.

    Three 56x48 maps, each with the brief's four transitions and six NPCs:
    8,625 bytes against an 8,192-byte bank, which is the brief's own
    433-over row.
    """
    maps = []
    for i, name in enumerate(("mill_a", "mill_b", "mill_c")):
        maps.append({
            "name": name, "id": i, "tileset": ts["name"], "palette": 0,
            "width": 56, "height": 48, "init_view": [0, 0], "spawn": [1, 1],
            "legend": {".": "grass", "#": "path"},
            "transitions": [{"at": [2 + k, 2], "to": ("mill_a", "mill_b",
                                                      "mill_c")[(i + 1) % 3],
                             "enter": [1, 1], "facing": "down"}
                            for k in range(4)],
            # SPREAD VERTICALLY ON PURPOSE. A 16x16 metasprite covers
            # sixteen scanlines and the engine allows three NPCs on one
            # scanline once the player is counted, so six NPCs on one ROW is
            # refused for a reason that has nothing to do with the byte budget
            # this case is about.
            "npcs": [{"name": f"n{k}", "at": [10, 2 + k * 6],
                      "facing": "down", "behaviour": "still",
                      "flags": ["solid"], "interact": k + 1}
                     for k in range(6)],
            "rows": ["." * 56] * 48,
        })
    return maps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(pathlib.Path(a.engine).expanduser())
    limits, bank = engine.limits(), engine.bank_bytes()
    fixture = pathlib.Path(a.fixture)
    ts = engineio.load_tileset(engineio.resource_root_tileset(fixture))
    rc, results = 0, []

    for label, target, code, mutate in CASES:
        print(f"\n=== {label} " + "=" * max(0, 64 - len(label)))
        maps = [copy.deepcopy(engineio.strip_private(m))
                for m in engineio.resource_root_maps(fixture)]
        broken = next(m for m in maps if m["name"] == target)
        mutate(broken)

        result = validate.validate_set(maps, ts, limits, bank)
        hit = [f for f in result["findings"] if f.code == code]
        print(f"  toolkit: {len(result['errors'])} error(s); "
              f"{len(hit)} of code {code}")
        for f in result["findings"]:
            print(f"    {f}")
        if not hit:
            print(f"    DEFECT: the toolkit did not report {code}")
            rc = 1

        with tempfile.TemporaryDirectory() as tmp:
            live = pathlib.Path(tmp) / "live"
            shutil.copytree(fixture, live, symlinks=True)
            path = live / "maps" / f"{target}.json"
            keep = path.read_bytes()

            def write_fn(tree, broken=broken, target=target):
                engineio.save_map(broken,
                                  pathlib.Path(tree) / "maps" /
                                  f"{target}.json")

            # WHAT THE ENGINE ALONE WOULD DO, recorded separately. A case the
            # compiler accepts and the toolkit refuses is a gap in the ENGINE's
            # validation, and the decision package needs to know which cases
            # those are rather than having them hidden behind a passing gate.
            # THE ENGINE ALONE, by calling its compiler directly. Under MAP-1
            # this used `staged_export` without a precheck; MAP-2 R1 made the
            # gates mandatory, so an engine-only reading has to bypass the
            # export path entirely rather than ask it to be lenient.
            engine_only = pathlib.Path(tmp) / "engine-only"
            shutil.copytree(fixture, engine_only, symlinks=True)
            write_fn(engine_only)
            engine_res = compiler.compile_resources(
                engine, engine_only, pathlib.Path(tmp) / "engine-gen")
            print(f"  engine compiler alone: "
                  f"{'REFUSED' if not engine_res['ok'] else 'ACCEPTED'}")
            print(f"    "
                  f"{compiler.first_error_line(engine_res['stderr'])[:240]}")

            res = compiler.staged_export(write_fn, live, engine)
            print(f"  toolkit-gated export: "
                  f"REFUSED at the {res.get('stage')} gate"
                  if not res["ok"] else "  toolkit-gated export: ACCEPTED")
            intact = path.read_bytes() == keep
            print(f"  previous valid export: "
                  f"{'INTACT' if intact else 'DESTROYED'}")
            if not intact:
                rc = 1
            if not engine_res["ok"] and res["ok"]:
                print("    DEFECT: the engine refused it and the gate let it "
                      "through")
                rc = 1
            results.append({"case": label, "code": code,
                            "toolkit_reported": bool(hit),
                            "engine_alone_refused": not engine_res["ok"],
                            "export_refused_at": res.get("stage"),
                            "previous_export_intact": intact,
                            "engine_message":
                                compiler.first_error_line(
                                    engine_res["stderr"])})

    # ------------------------------------------------------------------
    print("\n=== aggregate overflow " + "=" * 45)
    maps = aggregate_case(ts)
    result = validate.validate_set(maps, ts, limits, bank)
    over = [f for f in result["findings"] if f.code == "BANK_OVERFLOW"]
    sized = [f for f in result["findings"] if f.code == "OVERSIZED_MAP"]
    print(f"  every individual map inside the {limits['max_map_encoded_bytes']}"
          f"-byte per-map budget: {not sized}")
    for f in result["findings"]:
        print(f"    {f}")
    if not over:
        print("    DEFECT: no BANK_OVERFLOW reported")
        rc = 1
    else:
        d = over[0].detail
        print(f"  exact budget excess: {d['excess']} bytes "
              f"({d['used']} needed, {d['bank_bytes']} available)")
        print(f"  largest map named: {d['largest']}")
        results.append({"case": "aggregate overflow", "code": "BANK_OVERFLOW",
                        "toolkit_reported": True, "excess": d["excess"],
                        "used": d["used"], "bank_bytes": d["bank_bytes"]})

    # The compiler's own aggregate refusal, on a real tree.
    with tempfile.TemporaryDirectory() as tmp:
        live = pathlib.Path(tmp) / "live"
        shutil.copytree(fixture, live, symlinks=True)
        keep = {p.name: p.read_bytes() for p in (live / "maps").glob("*.json")}

        def write_big(tree):
            mdir = pathlib.Path(tree) / "maps"
            for p in mdir.glob("*.json"):
                p.unlink()
            for m in aggregate_case(ts):
                engineio.save_map(m, mdir / f"{m['name']}.json")

        # Replacing the WHOLE map set is deliberately destructive, so the
        # first gate is authorised here and the refusal must come from the
        # second -- which is the thing this case is about.
        res = compiler.staged_export(write_big, live, engine,
                                     allow_destructive=True)
        print(f"  export gate: {res.get('stage')} "
              f"{'REFUSED' if not res['ok'] else 'ACCEPTED'}")
        print(f"    {compiler.first_error_line(res['stderr'])[:300]}")
        intact = all(p.read_bytes() == keep[p.name]
                     for p in (live / "maps").glob("*.json")) \
            and set(keep) == {p.name for p in (live / "maps").glob("*.json")}
        print(f"  previous valid export: "
              f"{'INTACT' if intact else 'DESTROYED'}")
        if not intact or res["ok"]:
            rc = 1

    print(f"\nstep 6: {'PASS' if rc == 0 else 'FAIL'}")
    pathlib.Path("build/step6").mkdir(parents=True, exist_ok=True)
    pathlib.Path("build/step6/step6-summary.json").write_text(
        engineio.dump_json({"cases": results,
                            "result": "PASS" if rc == 0 else "FAIL"}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
