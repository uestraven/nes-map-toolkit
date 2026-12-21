"""The toolkit command line.

Every command takes `--engine` (the jrpg-engine checkout) and most take
`--root` (a resource tree). Nothing here writes to a resource tree except
`import-tiled`, and that one goes through `compiler.staged_export`, so a
refused import leaves the previous valid export on disk.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from . import (capacity, compiler, document, engineio, periods, proposal,
               routes, tiled, validate)

DEFAULT_ENGINE = "~/workplace/jrpg-engine"


def _engine(args) -> compiler.EngineRef:
    return compiler.EngineRef.discover(
        pathlib.Path(args.engine).expanduser(), args.config)


def _load_tree(args):
    root = pathlib.Path(args.root).expanduser()
    ts_path = engineio.resource_root_tileset(root)
    ts = engineio.load_tileset(ts_path)
    maps = engineio.resource_root_maps(root)
    return root, ts, maps


# ----------------------------------------------------------- commands ----

def cmd_inventory(args) -> int:
    eng = _engine(args)
    root, ts, maps = _load_tree(args)
    limits = eng.limits()
    print(f"engine   {eng.root}")
    print(f"  revision {eng.revision}")
    print(f"  describe {eng.describe}   branch {eng.branch}"
          f"{'   DIRTY' if eng.dirty else ''}")
    if eng.ahead_of_origin_main:
        print(f"  LOCAL DIFFERENCE: {eng.ahead_of_origin_main} commit(s) ahead "
              f"of origin/main")
    print(f"  config   {eng.config.name}, map format "
          f"{limits['map_format_version']}, bank {eng.bank_bytes()} bytes")
    print(f"resources {root}")
    print(f"  tileset {ts['name']!r} v{ts.get('version')}: "
          f"{len(ts['tiles'])} tiles, {len(ts['metatiles'])} metatiles, "
          f"{len(ts['palettes'])} palettes  [{ts_rel(ts)}]")
    print(f"  limits: {limits['viewport_metatiles_x']}x"
          f"{limits['viewport_metatiles_y']} minimum, "
          f"{limits['max_map_width_metatiles']}x"
          f"{limits['max_map_height_metatiles']} maximum, "
          f"{limits['max_map_encoded_bytes']} bytes per map, "
          f"{limits['max_tiles_per_tileset']} tiles and "
          f"{limits['max_metatiles_per_tileset']} metatiles per tileset")
    led = capacity.bank_ledger(maps, eng.bank_bytes(),
                               limits["max_map_encoded_bytes"])
    print(capacity.format_ledger(led))
    groups = periods.period_sets(maps)
    for place, group in sorted(groups.items()):
        print(periods.format_comparison(periods.compare_landmarks(group)))
    return 0


def ts_rel(ts) -> str:
    return pathlib.Path(ts.get("_source_path", "?")).name


def cmd_ledger(args) -> int:
    eng = _engine(args)
    limits = eng.limits()
    if args.shape:
        for shape in args.shape:
            try:
                w, h = (int(v) for v in shape.lower().split("x"))
            except ValueError:
                print(f"error: {shape!r} is not WIDTHxHEIGHT", file=sys.stderr)
                return 2
            parts = capacity.hypothetical(w, h, args.transitions, args.npcs)
            fit = capacity.fit_in(eng.bank_bytes(), w, h, args.transitions,
                                  args.npcs)
            print(f"{w}x{h} with {args.transitions} transitions and "
                  f"{args.npcs} NPCs: {parts['total']} bytes "
                  f"({capacity.encoded_breakdown(parts)})")
            print(f"  +2 map-table bytes = {fit['bytes_each']} per map; "
                  f"{fit['fits']} fit in an empty {eng.bank_bytes()}-byte bank")
            if parts["total"] > limits["max_map_encoded_bytes"]:
                print(f"  OVER the {limits['max_map_encoded_bytes']}-byte "
                      f"per-map budget by "
                      f"{parts['total'] - limits['max_map_encoded_bytes']}")
        return 0
    _root, _ts, maps = _load_tree(args)
    led = capacity.bank_ledger(maps, eng.bank_bytes(),
                               limits["max_map_encoded_bytes"])
    print(capacity.format_ledger(led))
    return 0


def cmd_validate(args) -> int:
    eng = _engine(args)
    root, ts, maps = _load_tree(args)
    result = validate.validate_set(maps, ts, eng.limits(), eng.bank_bytes())
    print(validate.format_report(result, show_info=args.info))
    if args.routes:
        print()
        print("-- declared routes --")
        print(routes.format_route_table(
            routes.route_table(maps, ts, result["grids"])))
    if args.compile:
        print()
        print("-- the engine's own compiler --")
        out = pathlib.Path(args.out or "build/validate")
        res = compiler.compile_resources(eng, root, out)
        print(res["stdout"].rstrip() or "(no output)")
        if res["stderr"].strip():
            print(res["stderr"].rstrip(), file=sys.stderr)
        if res["ok"]:
            cc = compiler.cross_check_ledger(res["stdout"], result["ledger"])
            if cc["agrees"]:
                print("  ledger cross-check: the toolkit's byte figures match "
                      "the compiler's")
            else:
                print("  LEDGER DISAGREEMENT (a toolkit defect):")
                for p in cc["problems"]:
                    print(f"    {p}")
                return 1
        if not res["ok"] and result["ok"]:
            print("  NOTE: the toolkit found nothing but the compiler refused. "
                  "That is a GAP IN THE TOOLKIT -- the compiler is the "
                  "authority.")
        return 0 if (result["ok"] and res["ok"]) else 1
    return 0 if result["ok"] else 1


def cmd_compile(args) -> int:
    eng = _engine(args)
    root = pathlib.Path(args.root).expanduser()
    out = pathlib.Path(args.out)
    res = compiler.compile_resources(eng, root, out)
    print(res["command"])
    print(res["stdout"].rstrip())
    if res["stderr"].strip():
        print(res["stderr"].rstrip(), file=sys.stderr)
    if res["ok"]:
        for name, digest in sorted(compiler.hash_generated(out).items()):
            print(f"  {digest}  {name}")
    return 0 if res["ok"] else 1


def cmd_roundtrip(args) -> int:
    """Step 2: load, save with no edits, recompile, compare generated bytes."""
    eng = _engine(args)
    root = pathlib.Path(args.root).expanduser()
    ts_path = engineio.resource_root_tileset(root)
    ts = engineio.load_tileset(ts_path)

    before_dir = pathlib.Path(args.out) / "before"
    after_dir = pathlib.Path(args.out) / "after"
    print("-- compiling the authored tree --")
    first = compiler.compile_resources(eng, root, before_dir)
    if not first["ok"]:
        print(first["stderr"].rstrip(), file=sys.stderr)
        return 1
    before = compiler.hash_generated(before_dir)

    print("-- loading and re-saving every map, with no edits --")
    rc = 0
    for m in engineio.resource_root_maps(root):
        doc = document.MapDocument(m, ts)
        authored = engineio.strip_private(doc.map)
        text = engineio.dump_json(authored)
        fidelity = engineio.format_fidelity(m["_source_text"], text)
        try:
            engineio.check_semantic(authored, text)
            semantic = "preserved"
        except engineio.LossError as exc:
            semantic, rc = f"LOST -- {exc}", 1
        if args.write:
            doc.save()
        note = {"identical": "byte-identical",
                "whitespace": ("WHITESPACE DRIFT: the authored file is "
                               "hand-formatted; content and key order are "
                               "preserved"),
                "content": "CONTENT DIFFERS"}[fidelity]
        print(f"  {m['name']:<14} revision {doc.revision}  semantic "
              f"{semantic}; text {note}")
        if fidelity == "content":
            rc = 1

    if args.write:
        print("-- recompiling the re-saved tree --")
        second = compiler.compile_resources(eng, root, after_dir)
        if not second["ok"]:
            print(second["stderr"].rstrip(), file=sys.stderr)
            return 1
        cmp = compiler.compare_generated(before, after_dir and
                                         compiler.hash_generated(after_dir))
        if cmp["identical"]:
            print("  GENERATED BYTES IDENTICAL across all "
                  f"{len(before)} artifacts, including "
                  f"{', '.join(compiler.ROUND_TRIP_CRITICAL)}")
        else:
            print(f"  CHANGED: {', '.join(cmp['changed'])}")
            rc = 1
    else:
        print("  (re-save not written; pass --write to compare generated "
              "bytes)")
    return rc


def cmd_export_tiled(args) -> int:
    root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    if args.map not in by_name:
        print(f"error: no map {args.map!r}; known: "
              f"{', '.join(sorted(by_name))}", file=sys.stderr)
        return 2
    doc, losses = tiled.to_tiled(by_name[args.map], ts)
    path = tiled.write(doc, args.out)
    print(f"wrote {path}")
    for l in losses:
        print(f"  {l}")
    rt = tiled.round_trip_report(by_name[args.map], ts)
    print(f"  round trip through the adapter: "
          f"{'IDENTICAL' if rt['identical'] else 'DIFFERS in ' + ', '.join(rt['differing_keys'])}")
    return 0


def cmd_import_tiled(args) -> int:
    eng = _engine(args)
    root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    doc = json.loads(pathlib.Path(args.file).read_text())
    props = {p["name"]: p["value"] for p in doc.get("properties") or []}
    base_name = args.map or props.get("nesmap_map")
    if base_name not in by_name:
        print(f"error: the Tiled file names base map {base_name!r}, which this "
              f"resource tree does not contain", file=sys.stderr)
        return 2
    base = by_name[base_name]
    try:
        merged, losses = tiled.from_tiled(doc, base, ts,
                                          allow_stale_base=args.allow_stale_base)
    except tiled.TiledError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    target = pathlib.Path(base["_source_path"])

    def write_fn(tree):
        engineio.save_map(merged, pathlib.Path(tree) / "maps" / target.name)

    res = compiler.staged_export(
        write_fn, root, eng, allow_destructive=args.allow_destructive,
        label="import-tiled")
    if not res["ok"]:
        print(f"REFUSED at the {res.get('stage')} gate; the resource tree is "
              f"UNCHANGED:", file=sys.stderr)
        print(res["stderr"].rstrip(), file=sys.stderr)
        return 1
    print(f"imported onto {base_name!r} and compiled clean")
    for l in losses:
        print(f"  {l}")
    return 0


def cmd_periods(args) -> int:
    _root, _ts, maps = _load_tree(args)
    groups = periods.period_sets(maps)
    if not groups:
        print("no map declares a $editor.place, so there are no period sets")
        return 0
    for place, group in sorted(groups.items()):
        print(periods.format_comparison(periods.compare_landmarks(group)))
    return 0


def cmd_propose(args) -> int:
    """Write a proposal file against a map's current revision."""
    _root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    if args.map not in by_name:
        print(f"error: no map {args.map!r}", file=sys.stderr)
        return 2
    doc = document.MapDocument(by_name[args.map], ts)
    cells = []
    for spec in args.cell:
        try:
            x, y, ch = spec.split(",", 2)
            cells.append((int(x), int(y), ch))
        except ValueError:
            print(f"error: {spec!r} is not X,Y,CHAR", file=sys.stderr)
            return 2
    prop = proposal.make(doc, cells, args.summary, args.author, args.rationale)
    path = proposal.save(prop, args.out)
    print(f"wrote {path}")
    print(proposal.format_preview(proposal.preview(prop, doc)))
    return 0


def cmd_preview(args) -> int:
    _root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    prop = proposal.load(args.file)
    if prop["map"] not in by_name:
        print(f"error: the proposal targets map {prop['map']!r}, which this "
              f"resource tree does not contain", file=sys.stderr)
        return 2
    doc = document.MapDocument(by_name[prop["map"]], ts)
    pv = proposal.preview(prop, doc)
    print(proposal.format_preview(pv))
    return 0 if not pv["staleness"]["stale"] else 1


def cmd_apply(args) -> int:
    eng = _engine(args)
    root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    prop = proposal.load(args.file)
    if prop["map"] not in by_name:
        print(f"error: the proposal targets map {prop['map']!r}", file=sys.stderr)
        return 2
    doc = document.MapDocument(by_name[prop["map"]], ts)
    print(proposal.format_preview(proposal.preview(prop, doc)))
    try:
        report = proposal.apply(prop, doc, force=args.force)
    except proposal.ProposalError as exc:
        print(f"\nREFUSED: {exc}", file=sys.stderr)
        return 1
    target = pathlib.Path(doc.path)

    def write_fn(tree):
        engineio.save_map(doc.map, pathlib.Path(tree) / "maps" / target.name)

    res = compiler.staged_export(
        write_fn, root, eng, allow_destructive=args.allow_destructive,
        label="apply-proposal")
    if not res["ok"]:
        print(f"\nREFUSED at the {res.get('stage')} gate; the resource tree is "
              f"UNCHANGED:", file=sys.stderr)
        print(res["stderr"].rstrip(), file=sys.stderr)
        return 1
    print(f"\napplied: {report['cells_changed']} cell(s) changed, "
          f"{report['revision_before']} -> {report['revision_after']}"
          f"{'  (FORCED over a stale proposal)' if report['forced'] else ''}")
    return 0


def cmd_render(args) -> int:
    from . import render
    root, ts, maps = _load_tree(args)
    by_name = {m["name"]: m for m in maps}
    names = args.map or sorted(by_name)
    for name in names:
        if name not in by_name:
            print(f"error: no map {name!r}", file=sys.stderr)
            return 2
        out = pathlib.Path(args.out) / f"{name}{args.suffix}"
        render.render_map_file(by_name[name], ts, root, out, args.scale)
        print(f"wrote {out}")
    return 0


def cmd_edit(args) -> int:
    from . import editor
    return editor.main(args)


# -------------------------------------------------------------- parser ---

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="nesmap",
                                description=__doc__.strip().splitlines()[0])
    ap.add_argument("--engine", default=DEFAULT_ENGINE,
                    help="the jrpg-engine checkout (default: %(default)s)")
    ap.add_argument("--config", default="config/engine-demo.json",
                    help="ROM config, relative to the engine checkout")
    sub = ap.add_subparsers(dest="command", required=True)

    def with_root(p):
        p.add_argument("--root", required=True, help="a resource tree")
        return p

    with_root(sub.add_parser("inventory",
                             help="engine revision, limits and byte ledger")
              ).set_defaults(fn=cmd_inventory)

    p = sub.add_parser("ledger", help="the byte ledger, real or hypothetical")
    p.add_argument("--root", help="a resource tree")
    p.add_argument("--shape", nargs="*", help="WIDTHxHEIGHT, e.g. 32x24")
    p.add_argument("--transitions", type=int, default=0)
    p.add_argument("--npcs", type=int, default=0)
    p.set_defaults(fn=cmd_ledger)

    p = with_root(sub.add_parser("validate", help="every check, all at once"))
    p.add_argument("--compile", action="store_true",
                   help="also run the engine's compiler and cross-check")
    p.add_argument("--out", help="where to put generated artifacts")
    p.add_argument("--routes", action="store_true",
                   help="also print the declared-route table")
    p.add_argument("--info", action="store_true",
                   help="also print informational findings")
    p.set_defaults(fn=cmd_validate)

    p = with_root(sub.add_parser("compile", help="run the engine's compiler"))
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_compile)

    p = with_root(sub.add_parser(
        "roundtrip", help="load, re-save and compare generated bytes"))
    p.add_argument("--out", default="build/roundtrip")
    p.add_argument("--write", action="store_true",
                   help="actually re-save the maps (modifies the tree)")
    p.set_defaults(fn=cmd_roundtrip)

    p = with_root(sub.add_parser("export-tiled", help="one map as Tiled JSON"))
    p.add_argument("--map", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_export_tiled)

    p = with_root(sub.add_parser("import-tiled",
                                 help="Tiled JSON back onto its base map"))
    p.add_argument("--file", required=True)
    p.add_argument("--map", help="override the base map name")
    p.add_argument("--allow-stale-base", action="store_true",
                   help="import even though the authored map has changed since "
                        "the export, discarding those edits")
    p.add_argument("--allow-destructive", action="store_true",
                   help="allow an edit that deletes authored content")
    p.set_defaults(fn=cmd_import_tiled)

    with_root(sub.add_parser("periods", help="compare periods of a place")
              ).set_defaults(fn=cmd_periods)

    p = with_root(sub.add_parser("propose", help="write a proposal file"))
    p.add_argument("--map", required=True)
    p.add_argument("--cell", nargs="+", required=True, metavar="X,Y,CHAR")
    p.add_argument("--summary", required=True)
    p.add_argument("--rationale", default="")
    p.add_argument("--author", default="ai")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_propose)

    p = with_root(sub.add_parser("preview", help="preview a proposal"))
    p.add_argument("--file", required=True)
    p.set_defaults(fn=cmd_preview)

    p = with_root(sub.add_parser("apply", help="apply a proposal"))
    p.add_argument("--file", required=True)
    p.add_argument("--force", action="store_true",
                   help="apply a STALE proposal over a newer revision")
    p.add_argument("--allow-destructive", action="store_true",
                   help="allow an edit that deletes authored content")
    p.set_defaults(fn=cmd_apply)

    p = with_root(sub.add_parser("render", help="maps as PPM images"))
    p.add_argument("--map", nargs="*")
    p.add_argument("--out", default="build/render")
    p.add_argument("--scale", type=int, default=2)
    p.add_argument("--suffix", default=".png", choices=[".png", ".ppm"],
                   help="PNG for a report, PPM for Tk")
    p.set_defaults(fn=cmd_render)

    p = with_root(sub.add_parser("edit", help="the visual editor"))
    p.add_argument("--map", help="open this map")
    p.add_argument("--drafts", help="where a refused save may write a draft "
                                    "(default: <root>-drafts beside the tree)")
    p.set_defaults(fn=cmd_edit)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (engineio.LossError, compiler.CompilerError, tiled.TiledError,
            proposal.ProposalError, periods.PeriodError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
