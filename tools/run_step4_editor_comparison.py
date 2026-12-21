#!/usr/bin/env python3
"""Assignment step 4: Tiled-plus-adapter against the minimal custom editor.

WHAT THIS SCRIPT MEASURES, AND WHAT IT CANNOT. It measures everything that is
measurable without a display: whether the adapter round-trips the fixture and
the authored game maps losslessly, whether an edit made the way Tiled makes one
reaches the engine map, which authored fields Tiled cannot hold, how many
refusals the narrow boundary needs, and how much of the required editor
remains to be built in either case.

IT DOES NOT DRIVE TILED'S USER INTERFACE. Tiled is not installed on this
machine and the machine has no display, so a hands-on painting comparison was
not performed and no wall-clock authoring time is reported for it. That is
recorded as an unrun test rather than estimated, because an estimate of how
long something takes in a GUI nobody opened is not evidence. The Tiled edit
below is applied by writing its tile-layer `data` array exactly as Tiled's own
JSON writer would, which tests the DATA boundary completely and the user
interface not at all.
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from nesmap import document, engineio, tiled

# The editor features MAP-0 established as required, from the assignment's own
# steps. Each is marked for whether Tiled provides it, so "remaining custom UI
# work" is a list rather than an impression.
REQUIRED_FEATURES = [
    ("paint a 16x16 metatile grid", "tiled", "custom",
     "both; this is the one thing Tiled does better out of the box"),
    ("render metatiles from the engine's own tile sheet and NES palettes",
     "adapter", "custom",
     "Tiled needs an image; the engine stores 8x8 ASCII art and colour "
     "indices, so something must rasterise it either way"),
    ("live RESMAP byte ledger while editing", "no", "custom",
     "no Tiled equivalent; it has no notion of a target byte budget"),
    ("engine validation: blocked spawn, unreachable exit, missing destination",
     "no", "custom",
     "needs the engine's collision semantics and the whole map set"),
    ("aggregate bank-overflow check across the map set", "no", "custom",
     "Tiled edits one map at a time and has no cross-map budget"),
    ("period comparison and landmark drift", "no", "custom",
     "needs three maps side by side and a landmark model"),
    ("AI proposal preview with per-cell before/after", "no", "custom",
     "needs a proposal format and a diff view"),
    ("stale-proposal detection against a content revision", "no", "custom",
     "needs the document revision; Tiled has no concept of one"),
    ("refuse an export the compiler would reject, keeping the previous one",
     "no", "custom",
     "needs the compiler in the save path"),
    ("undo and redo over painting", "tiled", "custom", "both"),
    ("save and reopen the authored engine JSON", "adapter", "custom",
     "Tiled saves ITS format; the adapter must convert both ways"),
]


def heading(text):
    print(f"\n=== {text} " + "=" * max(0, 66 - len(text)))


def loc(path) -> int:
    """Non-blank, non-comment-only lines. A rough size, honestly labelled."""
    n = 0
    for line in pathlib.Path(path).read_text().splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="~/workplace/jrpg-engine")
    ap.add_argument("--fixture", default="fixtures/watermill")
    ap.add_argument("--out", default="build/step4")
    a = ap.parse_args()

    toolkit = pathlib.Path(__file__).resolve().parent.parent
    fixture = pathlib.Path(a.fixture)
    game = pathlib.Path(a.engine).expanduser() / "assets" / "world"
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    ts = engineio.load_tileset(engineio.resource_root_tileset(fixture))
    rc = 0

    # ------------------------------------------------------------------
    heading("1. is Tiled available on this machine?")
    found = subprocess.run(["which", "tiled"], capture_output=True, text=True)
    print(f"  `which tiled`: "
          f"{found.stdout.strip() or 'NOT INSTALLED (exit %d)' % found.returncode}")
    print("  DISPLAY: " + (__import__("os").environ.get("DISPLAY") or "unset"))
    print("  -> the hands-on painting comparison is NOT RUN. Every result "
          "below is about the data boundary.")

    # ------------------------------------------------------------------
    heading("2. export every map to Tiled JSON and import it back")
    rows = []
    for root, label in ((fixture, "fixture"), (game, "game")):
        for m in engineio.resource_root_maps(root):
            authored = engineio.strip_private(m)
            doc, export_losses = tiled.to_tiled(authored, ts)
            path = tiled.write(doc, out / "tiled" / f"{m['name']}.tmj")
            back, _ = tiled.from_tiled(json.loads(path.read_text()), authored,
                                       ts)
            same = document.revision(authored) == document.revision(back)
            rows.append((label, m["name"], same, len(export_losses),
                         path.stat().st_size,
                         len(engineio.dump_json(authored).encode())))
            if not same:
                rc = 1
    print(f"  {'tree':<8} {'map':<14} {'round trip':<11} {'uncarried':<10} "
          f"{'tmj bytes':>10} {'json bytes':>11}")
    for label, name, same, losses, tmj, js in rows:
        print(f"  {label:<8} {name:<14} "
              f"{'IDENTICAL' if same else 'DIFFERS':<11} {losses:<10} "
              f"{tmj:>10} {js:>11}")
    print(f"  -> {sum(1 for r in rows if r[2])} of {len(rows)} maps round trip "
          f"byte-identically through the adapter")

    # ------------------------------------------------------------------
    heading("3. which authored fields Tiled cannot hold")
    named = {}
    for m in engineio.resource_root_maps(fixture):
        _doc, losses = tiled.to_tiled(engineio.strip_private(m), ts)
        for l in losses:
            named.setdefault(l.field, l.message)
    for m in engineio.resource_root_maps(game):
        _doc, losses = tiled.to_tiled(engineio.strip_private(m), ts)
        for l in losses:
            named.setdefault(l.field, l.message)
    for field in sorted(named):
        print(f"  {field}")
    print(f"  -> {len(named)} authored field(s) have no Tiled equivalent. "
          f"They survive a round trip ONLY because `from_tiled` requires the "
          f"base engine map and copies them from it. A stateless Tiled -> "
          f"engine import would lose every one.")

    # ------------------------------------------------------------------
    heading("4. the same edit, made both ways")
    base = engineio.strip_private(
        next(m for m in engineio.resource_root_maps(fixture)
             if m["name"] == "watermill_ii"))

    # (a) THE TILED WAY: rewrite the tile layer's `data` array, which is
    # literally what Tiled's JSON writer emits after a brush stroke.
    tdoc, _ = tiled.to_tiled(base, ts)
    mt_names = [mt["name"] for mt in ts["metatiles"]]
    gid = {n: mt_names.index(n) + 1 for n in ("path", "water", "water_edge")}
    w = tdoc["width"]
    for x in (14, 17):
        tdoc["layers"][0]["data"][7 * w + x] = gid["path"]
        tdoc["layers"][0]["data"][12 * w + x] = gid["water_edge"]
    for x in (15, 16):
        tdoc["layers"][0]["data"][7 * w + x] = gid["path"]
        tdoc["layers"][0]["data"][12 * w + x] = gid["water"]
    via_tiled, _ = tiled.from_tiled(tdoc, base, ts)

    # (b) THE CUSTOM WAY: the document model the editor's canvas drives.
    doc = document.MapDocument(copy.deepcopy(base), ts)
    doc.paint_many([(x, 7, "#") for x in (14, 15, 16, 17)]
                   + [(x, 12, "W" if x in (14, 17) else "~")
                      for x in (14, 15, 16, 17)])
    via_custom = engineio.strip_private(doc.map)

    same = document.revision(via_tiled) == document.revision(via_custom)
    print(f"  via Tiled's data array : revision {document.revision(via_tiled)}")
    print(f"  via the custom editor  : revision "
          f"{document.revision(via_custom)}")
    print(f"  -> the two paths produce "
          f"{'THE SAME authored map' if same else 'DIFFERENT maps'}")
    print(f"  row 7  = {via_tiled['rows'][7][12:20]!r}")
    print(f"  row 12 = {via_tiled['rows'][12][12:20]!r}")
    if not same:
        rc = 1

    # ------------------------------------------------------------------
    heading("5. what the narrow boundary has to refuse")
    refusals = [
        "non-orthogonal orientation (isometric, staggered, hexagonal)",
        "infinite maps",
        "any tile size other than 16x16",
        "more than one tile layer, and any layer group",
        "a hidden or partly transparent terrain layer",
        "an offset terrain layer",
        "flip and rotation bits on any tile GID",
        "an empty cell (gid 0)",
        "a GID outside the tileset (unresolved id)",
        "more than one tileset, or an external .tsx reference",
        "a base64 or compressed tile layer",
        "an object type the adapter does not map explicitly",
        "a rotated, point, ellipse, polygon or text object",
        "an object not on a 16-pixel metatile boundary",
        "more than one spawn object",
        "a metatile the map's legend has no character for",
        "a Tiled file imported onto the wrong base map",
    ]
    for r in refusals:
        print(f"  refuse: {r}")
    print(f"  -> {len(refusals)} refusals. Each one is a way a legal Tiled map "
          f"can describe something the engine cannot store. None can be "
          f"dropped: an accepted flip silently places the unflipped tile, and "
          f"an accepted second layer needs a compositing rule nobody has "
          f"approved.")

    # ------------------------------------------------------------------
    heading("6. remaining work, feature by feature")
    print(f"  {'feature':<62} {'Tiled':<9} {'custom':<7}")
    need_custom = 0
    for feature, in_tiled, in_custom, note in REQUIRED_FEATURES:
        print(f"  {feature:<62} {in_tiled:<9} {in_custom:<7}")
        print(f"      {note}")
        if in_tiled in ("no", "adapter"):
            need_custom += 1
    print(f"  -> {need_custom} of {len(REQUIRED_FEATURES)} required features "
          f"have to be built regardless of which painter is used. Tiled "
          f"supplies {sum(1 for f in REQUIRED_FEATURES if f[1] == 'tiled')}: "
          f"the paint grid and undo.")

    # ------------------------------------------------------------------
    heading("7. code size, as built in this assignment")
    sizes = {
        "nesmap/tiled.py (the adapter alone)": loc(toolkit / "nesmap/tiled.py"),
        "nesmap/editor.py (the Tk editor alone)":
            loc(toolkit / "nesmap/editor.py"),
        "nesmap/art.py (rasteriser, needed by BOTH)":
            loc(toolkit / "nesmap/art.py"),
        "nesmap/document.py (edits, undo, revision; needed by BOTH)":
            loc(toolkit / "nesmap/document.py"),
        "nesmap/validate.py (needed by BOTH)":
            loc(toolkit / "nesmap/validate.py"),
        "nesmap/capacity.py (needed by BOTH)":
            loc(toolkit / "nesmap/capacity.py"),
        "nesmap/periods.py (needed by BOTH)":
            loc(toolkit / "nesmap/periods.py"),
        "nesmap/proposal.py (needed by BOTH)":
            loc(toolkit / "nesmap/proposal.py"),
        "nesmap/compiler.py (needed by BOTH)":
            loc(toolkit / "nesmap/compiler.py"),
        "nesmap/engineio.py (needed by BOTH)":
            loc(toolkit / "nesmap/engineio.py"),
    }
    for k, v in sizes.items():
        print(f"  {v:>5}  {k}")
    shared = sum(v for k, v in sizes.items() if "BOTH" in k)
    print(f"  -> shared, needed either way: {shared} lines")
    print(f"  -> Tiled path adds {sizes['nesmap/tiled.py (the adapter alone)']} "
          f"lines of adapter AND still needs a custom surface for the "
          f"{need_custom - 2} features Tiled does not provide")
    print(f"  -> custom path adds "
          f"{sizes['nesmap/editor.py (the Tk editor alone)']} lines of Tk and "
          f"needs no adapter")

    summary = {
        "tiled_installed": bool(found.stdout.strip()),
        "hands_on_gui_comparison": "NOT RUN -- Tiled not installed, no display",
        "maps_round_tripped": len(rows),
        "maps_identical": sum(1 for r in rows if r[2]),
        "uncarried_fields": sorted(named),
        "same_edit_both_ways_identical": same,
        "refusals": refusals,
        "features_requiring_custom_work": need_custom,
        "features_total": len(REQUIRED_FEATURES),
        "lines": sizes,
        "result": "PASS" if rc == 0 else "FAIL",
    }
    (out / "step4-summary.json").write_text(engineio.dump_json(summary))
    print(f"\nstep 4: {summary['result']}  (summary in "
          f"{out / 'step4-summary.json'})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
