#!/usr/bin/env python3
"""Assignment step 5, run end to end and recorded: move the bridge in Period II.

The sequence, in order, against a WORKING COPY of the fixture:

  1. compile the fixture and record every generated hash
  2. an AI proposes moving the bridge from row 12 to row 7 in Period II
  3. PREVIEW the proposal -- before/after per cell, and a rendered image
  4. apply it, then edit one cell BY HAND, undo, redo
  5. save (staged: compile first, promote only on success) and REOPEN
  6. recompile and prove Periods I and III are byte-identical
  7. make the proposal STALE with a hand edit and prove it is refused

Every step prints what it did and what it observed. Nothing here touches the
production tree: the working copy is made first and the engine's own assets are
read-only inputs.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import (capacity, compiler, document, engineio, periods, proposal,
                    render, validate)

BRIDGE_OLD_ROW = 12
BRIDGE_NEW_ROW = 7
BRIDGE_COLS = (14, 15, 16, 17)


def heading(n, text):
    print(f"\n=== {n}. {text} " + "=" * max(0, 62 - len(text)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill")
    ap.add_argument("--work", default="build/step5")
    a = ap.parse_args()

    engine = compiler.EngineRef.discover(
        pathlib.Path(a.engine).expanduser())
    limits, bank = engine.limits(), engine.bank_bytes()
    work = pathlib.Path(a.work)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    live = work / "watermill"
    shutil.copytree(a.fixture, live, symlinks=True)
    print(f"engine {engine.describe} ({engine.revision[:12]}), branch "
          f"{engine.branch}")
    print(f"working copy {live}")

    ts = engineio.load_tileset(engineio.resource_root_tileset(live))

    # ---------------------------------------------------------------- 1 --
    heading(1, "compile the fixture and record the baseline")
    first = compiler.compile_resources(engine, live, work / "gen-before")
    if not first["ok"]:
        print(first["stderr"], file=sys.stderr)
        return 1
    before_hashes = compiler.hash_generated(work / "gen-before")
    for name in compiler.ROUND_TRIP_CRITICAL:
        print(f"  {before_hashes[name]}  {name}")
    maps_before = {m["name"]: engineio.strip_private(m)
                   for m in engineio.resource_root_maps(live)}
    rev_before = {n: document.revision(m) for n, m in maps_before.items()}
    for n, r in sorted(rev_before.items()):
        print(f"  revision {r}  {n}")

    # ---------------------------------------------------------------- 2 --
    heading(2, "an AI proposes moving the bridge in Period II only")
    doc = document.MapDocument(
        engineio.load_map(live / "maps" / "watermill_ii.json"), ts)
    cells = [(x, BRIDGE_NEW_ROW, "#") for x in BRIDGE_COLS]
    # Restoring the old crossing to water is part of MOVING a bridge; leaving
    # both would be ADDING one, and the step says move.
    old_row = doc.map["rows"][BRIDGE_OLD_ROW]
    cells += [(x, BRIDGE_OLD_ROW, "W" if x in (14, 17) else "~")
              for x in BRIDGE_COLS]
    prop = proposal.make(
        doc, cells,
        "move the bridge from row 12 to row 7",
        rationale=("Period II widened the track and fenced it; the crossing "
                   "moves upstream to meet the northern track. FIXTURE "
                   "CONTENT ONLY -- this establishes no story canon."))
    path = proposal.save(prop, work / "proposal-bridge-north.json")
    print(f"  wrote {path}")
    print(f"  base revision {prop['base_revision']} (the document is at "
          f"{doc.revision})")

    # ---------------------------------------------------------------- 3 --
    heading(3, "preview the proposal")
    pv = proposal.preview(prop, doc)
    print(proposal.format_preview(pv))
    after_preview = copy.deepcopy(engineio.strip_private(doc.map))
    rows = list(after_preview["rows"])
    for x, y, ch in cells:
        rows[y] = rows[y][:x] + ch + rows[y][x + 1:]
    after_preview["rows"] = rows
    diff = render.render_diff(engineio.strip_private(doc.map), after_preview,
                             ts, live, work / "views", scale=2,
                             suffix=".png")
    print(f"  before/after/changed views: "
          f"{', '.join(pathlib.Path(p).name for p in diff['paths'].values())}")
    print(f"  {diff['changed']} cells differ: {diff['changed_cells']}")

    # ---------------------------------------------------------------- 4 --
    heading(4, "apply, hand-edit one cell, undo, redo")
    report = proposal.apply(prop, doc)
    print(f"  applied: {report['cells_changed']} cell(s), "
          f"{report['revision_before']} -> {report['revision_after']}")
    print(f"  row {BRIDGE_NEW_ROW} is now "
          f"{doc.map['rows'][BRIDGE_NEW_ROW][12:20]!r}")
    print(f"  row {BRIDGE_OLD_ROW} is now "
          f"{doc.map['rows'][BRIDGE_OLD_ROW][12:20]!r}")

    hand = (20, 19)
    before_char = doc.char_at(*hand)
    doc.paint(hand[0], hand[1], "T")
    print(f"  hand edit at {hand}: {before_char!r} -> "
          f"{doc.char_at(*hand)!r}; revision {doc.revision}")
    doc.undo()
    print(f"  undo  -> {doc.char_at(*hand)!r}; revision {doc.revision}")
    assert doc.char_at(*hand) == before_char
    doc.redo()
    print(f"  redo  -> {doc.char_at(*hand)!r}; revision {doc.revision}")
    assert doc.char_at(*hand) == "T"
    doc.undo()
    print(f"  undo the hand edit again so the saved map is the proposal alone; "
          f"revision {doc.revision}")
    print(f"  history: {doc.history_entries()}")

    def validate_with_doc():
        merged = [m if m["name"] != doc.name else engineio.strip_private(doc.map)
                  for m in (engineio.strip_private(x)
                            for x in engineio.resource_root_maps(live))]
        res = validate.validate_set(merged, ts, limits, bank)
        for _place, grp in sorted(periods.period_sets(merged).items()):
            res["findings"] += periods.check_landmarks(grp, res["grids"], ts)
        res["errors"] = [f for f in res["findings"] if f.is_error]
        res["warnings"] = [f for f in res["findings"] if not f.is_error]
        res["ok"] = not res["errors"]
        return res

    result = validate_with_doc()
    print(f"  validation: {validate.format_report(result)}")
    for f in result["warnings"]:
        print(f"  {f}")

    # The paint moved the bridge; it did NOT move the landmark that names it,
    # because nothing is synchronised automatically. The period comparison is
    # what makes that visible, and moving the landmark is the author's call.
    drift = [f for f in result["warnings"]
             if f.code == "LANDMARK_TERRAIN_DRIFT"]
    if drift:
        print(f"  -> the comparison caught {len(drift)} landmark(s) left "
              f"behind by the paint; moving them deliberately")
        doc.set_landmark("bridge_west", (14, BRIDGE_NEW_ROW))
        doc.set_landmark("bridge_east", (17, BRIDGE_NEW_ROW))
        after = validate_with_doc()
        still = [f for f in after["warnings"]
                 if f.code == "LANDMARK_TERRAIN_DRIFT"]
        print(f"  -> after moving them: {len(still)} drift warning(s) remain "
              f"(river_head is water in every period by design)")
        for f in after["warnings"]:
            print(f"     {f}")
        result = after
    else:
        print("  -> NOTE: no landmark drift was reported, which is unexpected "
              "after moving a bridge away from its landmark")

    # ---------------------------------------------------------------- 5 --
    heading(5, "save (staged) and reopen")

    def write_fn(tree):
        engineio.save_map(doc.map,
                          pathlib.Path(tree) / "maps" / "watermill_ii.json")

    res = compiler.staged_export(write_fn, live, engine)
    if not res["ok"]:
        print("  REFUSED; the tree is unchanged:")
        print(res["stderr"], file=sys.stderr)
        return 1
    print(f"  staged, compiled clean, promoted: {res['promoted']}")
    saved_revision = doc.revision
    doc.reload()
    print(f"  reopened: revision {doc.revision}"
          f"{'  MATCHES' if doc.revision == saved_revision else '  MISMATCH'}")
    print(f"  row {BRIDGE_NEW_ROW} after reopen: "
          f"{doc.map['rows'][BRIDGE_NEW_ROW][12:20]!r}")
    assert doc.revision == saved_revision

    # ---------------------------------------------------------------- 6 --
    heading(6, "recompile and check Periods I and III")
    second = compiler.compile_resources(engine, live, work / "gen-after")
    if not second["ok"]:
        print(second["stderr"], file=sys.stderr)
        return 1
    after_hashes = compiler.hash_generated(work / "gen-after")
    cmp = compiler.compare_generated(before_hashes, after_hashes)
    print(f"  generated artifacts changed: "
          f"{', '.join(cmp['changed']) or 'none'}")

    maps_after = {m["name"]: engineio.strip_private(m)
                  for m in engineio.resource_root_maps(live)}
    rc = 0
    for name in ("watermill_i", "watermill_iii", "mill_interior"):
        same = maps_after[name] == maps_before[name]
        src_same = (pathlib.Path(a.fixture) / "maps" / f"{name}.json"
                    ).read_bytes() == (live / "maps" / f"{name}.json"
                                       ).read_bytes()
        print(f"  {name:<14} authored object {'IDENTICAL' if same else 'CHANGED'}"
              f", file bytes {'IDENTICAL' if src_same else 'CHANGED'}"
              f", revision {document.revision(maps_after[name])}")
        if not (same and src_same):
            rc = 1
    print(f"  watermill_ii   revision {rev_before['watermill_ii']} -> "
          f"{document.revision(maps_after['watermill_ii'])}  (the one that "
          f"changed)")

    # The compiled map bytes, per map, out of world_maps.inc: the engine emits
    # one labelled block per map, so a per-map comparison is possible without
    # linking.
    blocks_before = _map_blocks(work / "gen-before" / "world_maps.inc")
    blocks_after = _map_blocks(work / "gen-after" / "world_maps.inc")
    for name in sorted(blocks_before):
        same = blocks_before[name] == blocks_after[name]
        print(f"  compiled block {name:<14} "
              f"{'BYTE-IDENTICAL' if same else 'DIFFERS'}")
        if name != "watermill_ii" and not same:
            rc = 1
        if name == "watermill_ii" and same:
            print("    WARNING: the edited map's compiled block did not change")

    led = capacity.bank_ledger(list(maps_after.values()), bank,
                               limits["max_map_encoded_bytes"])
    print(capacity.format_ledger(led))

    group = periods.period_sets(list(maps_after.values()))["watermill_village"]
    print(periods.format_comparison(periods.compare_landmarks(group)))

    # ---------------------------------------------------------------- 7 --
    heading(7, "detect a stale proposal after a manual edit")
    doc.paint(21, 20, "T")
    print(f"  hand edit at (21,20); the document is now at {doc.revision}")
    st = proposal.staleness(prop, doc)
    print(f"  staleness: {st['state']}")
    print(f"  {st['message']}")
    try:
        proposal.apply(prop, doc)
        print("  DEFECT: a stale proposal was applied")
        rc = 1
    except proposal.ProposalError as exc:
        print(f"  REFUSED as required: {str(exc)[:80]}...")
    print(f"  the newer revision is intact: (21,20) is still "
          f"{doc.char_at(21, 20)!r}")

    summary = {
        "engine": engine.as_dict(),
        "generated_changed": cmp["changed"],
        "revisions_before": rev_before,
        "revisions_after": {n: document.revision(m)
                            for n, m in maps_after.items()},
        "compiled_blocks_identical": {
            n: blocks_before[n] == blocks_after[n] for n in blocks_before},
        "ledger": {"used": led["used"], "free": led["free"]},
        "views": diff["paths"],
        "result": "PASS" if rc == 0 else "FAIL",
    }
    (work / "step5-summary.json").write_text(engineio.dump_json(summary))
    print(f"\nstep 5: {summary['result']}  (summary in "
          f"{work / 'step5-summary.json'})")
    return rc


def _map_blocks(path) -> dict:
    """The generated map data, split per map by the emitter's own banner.

    `emit_maps_inc` writes `; ---- <name>: WxH metatiles, ... ----` before each
    map and nothing else uses that banner, so splitting on it gives the exact
    bytes of one map. A per-map comparison is what step 5 asks for: "Periods I
    and III remain byte-identical" is a claim about two maps, and comparing the
    whole file would only say that SOMETHING changed.
    """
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
    if not blocks:
        raise RuntimeError(
            f"{path}: no per-map banner found. The emitter's comment format "
            f"may have changed; this comparison must not silently pass")
    return blocks


if __name__ == "__main__":
    sys.exit(main())
