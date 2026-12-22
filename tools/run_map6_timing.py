#!/usr/bin/env python3
"""MAP-6: how long planning and re-planning a proposal take.

    python3 tools/run_map6_timing.py --engine build/engine-m2f6

WHAT IS MEASURED, and where the clock is. Planning is service work, not page
work: the browser posts a reply and reads back a plan. So the clock is in this
process, around the same `Session` calls the service makes, with no browser and
no HTTP in the figure -- the round trip is measured separately by
`tools/run_map4_responsiveness.py` and has not changed.

  * BRIEF        -- building the design brief for a region, which reads the
                    terrain in it and a ring around it.
  * PLAN         -- reading a reply and resolving every operation against the
                    project, through the real terrain and building code.
  * RECOMPUTE    -- the same plan again with one operation rejected, which is
                    what the designer does repeatedly while reviewing. It is
                    computed from the BASELINE every time, deliberately, so
                    this is the figure that says whether that is affordable.
  * APPLY        -- the single transaction.

ON WHAT. A typical village (the sample's own 28x20) and the LARGEST LEGAL MAPS
this engine can hold -- the widest and the tallest that fit the 8,192-byte
RESMAP bank, computed from the engine's own limits rather than guessed. A map
larger than that cannot exist, so there is nothing slower to measure.

THE BUDGETS, stated before the numbers. Reviewing a proposal is a sequence of
decisions, not a gesture: 250 ms is comfortable for one, 1,000 ms is the point
at which a designer notices they are waiting, and anything past 3,000 ms needs
progress reporting this build does not have.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import statistics
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import run_map4_responsiveness as sizing                       # noqa: E402
from nesmap import (capacity, compiler, project as project_mod,  # noqa: E402
                    proposal, session as session_mod)

OUT = ROOT / "evidence" / "map6"
COMFORTABLE, NOTICEABLE, DEFECT = 250.0, 1000.0, 3000.0


def summarise(samples):
    s = sorted(samples)
    return {
        "n": len(s),
        "min": round(s[0], 2),
        "p50": round(statistics.median(s), 2),
        "p95": round(s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))], 2),
        "max": round(s[-1], 2),
    }


def verdict(p95):
    if p95 <= COMFORTABLE:
        return "comfortable"
    if p95 <= NOTICEABLE:
        return "noticeable"
    if p95 <= DEFECT:
        return "slow"
    return "DEFECT"


def timed(fn, repeats):
    out = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t0) * 1000.0)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="build/engine-m2f6")
    ap.add_argument("--work", default="build/map6/timing")
    ap.add_argument("--repeats", type=int, default=7)
    a = ap.parse_args()

    def here(p):
        q = pathlib.Path(p)
        return q if q.is_absolute() else (ROOT / q)

    engine = compiler.EngineRef.discover(here(a.engine))
    limits, bank = engine.limits(), engine.bank_bytes()
    work = here(a.work)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    OUT.mkdir(parents=True, exist_ok=True)

    # THE ENGINE'S OWN LIMITS DECIDE, through the same search MAP-4 used:
    # a map bigger than this cannot exist, so there is nothing slower.
    wide = sizing.biggest_that_fits(limits, bank, by="width")
    tall = sizing.biggest_that_fits(limits, bank, by="height")
    sizes = [("a typical village", 28, 20),
             (f"the widest legal map ({wide[0]}x{wide[1]})", *wide),
             (f"the tallest legal map ({tall[0]}x{tall[1]})", *tall)]

    print("NES Map Toolkit Studio -- proposals, measured")
    print(f"  engine   {engine.root} @ {engine.describe}")
    print(f"  bank     {bank} bytes")
    for label, w, h in sizes:
        print(f"  {label}: {capacity.hypothetical(w, h)['total']} bytes")
    print(f"  budgets  {COMFORTABLE:.0f}ms comfortable, "
          f"{NOTICEABLE:.0f}ms noticeable, {DEFECT:.0f}ms a defect")

    report = {"engine": engine.as_dict(), "bank_bytes": bank,
              "budgets_ms": {"comfortable": COMFORTABLE,
                             "noticeable": NOTICEABLE, "defect": DEFECT},
              "maps": []}
    worst = 0.0
    for label, w, h in sizes:
        row = measure_one(work, engine, label, w, h, a.repeats)
        report["maps"].append(row)
        print(f"\n  {label} -- {w}x{h}, {row['operations']} operation(s), "
              f"{row['planned_cells']} square(s) planned")
        print("    what                        n   min    p50    p95    max   "
              "verdict")
        for name, f in row["figures"].items():
            print(f"    {name:<24} {f['n']:>3} {f['min']:>6} {f['p50']:>6} "
                  f"{f['p95']:>6} {f['max']:>6}   {verdict(f['p95'])}")
            worst = max(worst, f["p95"])

    (OUT / "timing.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n  written to {OUT / 'timing.json'}")
    return 0 if worst <= DEFECT else 1


def measure_one(work, engine, label, width, height, repeats) -> dict:
    """One map, built from scratch, with a proposal of realistic size."""
    repo = work / f"m{width}x{height}"
    (repo / "projects").mkdir(parents=True)
    made = project_mod.create_project(
        repo, f"Timing {width}x{height}", ROOT / "fixtures" / "watermill-art",
        engine_limits=engine.limits(),
        first_map={"name": "Ground", "width": width, "height": height,
                   "terrain": "grass", "kind": "village",
                   "bank_bytes": engine.bank_bytes()})
    root = pathlib.Path(made["root"])
    s = session_mod.Session(root, engine, draft_root=repo / "drafts")
    s.load_rules(ROOT / "rules" / "watermill-starter.json")
    s.load_presets(ROOT / "rules" / "watermill-buildings.json")
    s.apply_provision()
    s.open_map(s.doc.name)
    region = [0, 0, width - 1, height - 1]
    s.select(region[:2], region[2:])

    #: A PROPOSAL OF THE SHAPE A DESIGNER ACTUALLY GETS: a street the width of
    #: the map, a square, two cottages with their paths, and a wood. Scaled to
    #: the map so the figure is about the map's size rather than about a
    #: fixed number of squares.
    mid = height // 2
    far = max(2, width - 2)
    ops = [
        {"id": "street", "action": "route", "label": "the street",
         "brush": "road_dirt", "points": [[1, mid], [far, mid]],
         "depends_on": []},
        {"id": "square", "action": "area", "label": "the square",
         "brush": "path_stone",
         "rect": [min(4, far), max(1, mid - 3), min(6, far), max(2, mid - 1)],
         "depends_on": ["street"]},
        {"id": "west", "action": "building", "label": "west cottage",
         "preset": "cottage", "at": [1, max(0, mid - 5)], "size": [3, 3],
         "door_side": "south", "depends_on": []},
        {"id": "east", "action": "building", "label": "east cottage",
         "preset": "cottage", "at": [min(8, far - 3), max(0, mid - 5)],
         "size": [3, 3], "door_side": "south", "depends_on": []},
        {"id": "west-path", "action": "approach", "label": "west path",
         "brush": "road_dirt", "from_building": "west", "to": [2, mid],
         "depends_on": ["west", "street"]},
        {"id": "wood", "action": "area", "label": "a wood", "brush": "forest",
         "rect": [1, 1, min(8, far), min(4, height - 1)], "depends_on": []},
    ]
    reply = {
        "format": proposal.SEMANTIC_FORMAT,
        "map": s.doc.name,
        "base_revision": s.doc.revision,
        "summary": "a village",
        "operations": ops,
    }
    text = json.dumps(reply)
    keep = [o["id"] for o in ops if o["id"] != "wood"]

    def brief():
        s.proposal_brief(selection=region, ask="a village")

    def plan():
        s.proposal_discard()
        s.import_proposal(text=text, selection=region)

    s.import_proposal(text=text, selection=region)
    planned = s.proposal_plan()

    def recompute():
        s.proposal_choose(enabled=keep)
        s.proposal_choose(enabled=[o["id"] for o in ops])

    figures = {
        "brief": summarise(timed(brief, repeats)),
        "plan (read and resolve)": summarise(timed(plan, repeats)),
        "recompute a subset": summarise(timed(recompute, repeats)),
    }

    # The transaction, measured once per fresh plan: applying twice would be
    # measuring "nothing to change".
    applies = []
    for _ in range(max(2, repeats // 2)):
        s.proposal_discard()
        s.import_proposal(text=text, selection=region)
        t0 = time.perf_counter()
        s.apply_proposal_plan(revision=s.doc.revision)
        applies.append((time.perf_counter() - t0) * 1000.0)
        s.history.undo()
    figures["apply (one transaction)"] = summarise(applies)

    return {
        "label": label, "width": width, "height": height,
        "encoded_bytes": capacity.hypothetical(width, height)["total"],
        "operations": len(ops),
        "planned_cells": planned["changed"],
        "figures": figures,
    }


if __name__ == "__main__":
    raise SystemExit(main())
