"""`python3 -m nesmap.studio` -- start Studio and open it in a browser.

ONE DOCUMENTED COMMAND. The Executive runs `./studio` (or this module) from the
repository root and gets a URL; everything else -- which port is free, where the
engine is, whether a browser can be opened at all -- is worked out here and
reported, not asked.

WHAT THIS DELIBERATELY DOES NOT DO: it does not install anything, reach a
network, or require a display. If no browser can be launched it prints the URL
and says so, because a headless host is a supported way to run this.
"""

from __future__ import annotations

import argparse
import pathlib
import socket
import sys
import threading
import webbrowser

from .. import compiler
from . import server as server_mod

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_PROJECT = ROOT / "review" / "watermill-review"
DEFAULT_DRAFTS = ROOT / "build" / "studio-drafts"


def _engine_default() -> pathlib.Path:
    for guess in (ROOT.parent / "jrpg-engine", ROOT.parent / "nes-jrpg-engine"):
        if (guess / "tools").is_dir():
            return guess
    return ROOT.parent / "jrpg-engine"


def _diagnose(project: pathlib.Path, engine, engine_arg, out=print) -> list:
    """Say what is wrong BEFORE binding a port, in words that name the fix.

    A setup problem that surfaces as a stack trace after the browser opens is a
    setup problem the Executive cannot act on.
    """
    problems = []
    if not project.is_dir():
        problems.append(
            f"no project at {project}\n"
            f"    fix: python3 tools/make_review_copy.py "
            f"--engine {engine_arg}")
    else:
        for need in ("maps", "tilesets", "tiles"):
            if not (project / need).exists():
                problems.append(
                    f"{project} has no {need}/ -- it is not a resource tree\n"
                    f"    fix: python3 tools/make_review_copy.py "
                    f"--engine {engine_arg} --force")
                break
    if not engine.has_compiler():
        out(f"  note: {engine.root} has no asset compiler. Editing, validation "
            f"and drafts work; SAVING TO THE LIVE PROJECT WILL BE REFUSED, "
            f"because an export that cannot be compiled cannot be shown to be "
            f"playable.")
    return problems


def _open_browser(url: str, out=print) -> None:
    """Open a browser if there is one. A headless host is not an error."""
    try:
        if webbrowser.get() is None:                 # pragma: no cover
            raise webbrowser.Error("no browser")
    except webbrowser.Error:
        out("  no browser could be launched from here (no DISPLAY, or none "
            "registered). Open the URL above yourself.")
        return
    threading.Timer(0.4, lambda: webbrowser.open_new_tab(url)).start()
    out("  opening your browser…")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="python3 -m nesmap.studio",
        description="NES Map Toolkit Studio -- a local browser map editor.")
    ap.add_argument("--project", type=pathlib.Path, default=DEFAULT_PROJECT,
                    help="resource tree to edit (default: the review copy)")
    ap.add_argument("--engine", type=pathlib.Path, default=_engine_default(),
                    help="jrpg-engine checkout")
    ap.add_argument("--config", default="config/engine-demo.json")
    ap.add_argument("--rules", type=pathlib.Path,
                    default=ROOT / "rules" / "watermill-starter.json",
                    help="terrain rules (metatile names, no coordinates)")
    ap.add_argument("--buildings", type=pathlib.Path,
                    default=ROOT / "rules" / "watermill-buildings.json",
                    help="building presets")
    ap.add_argument("--no-rules", action="store_true",
                    help="start with no terrain automation at all")
    ap.add_argument("--drafts", type=pathlib.Path, default=DEFAULT_DRAFTS,
                    help="where Draft writes (never inside the project)")
    ap.add_argument("--port", type=int, default=0,
                    help="0 (default) lets the OS pick a free port")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)

    project = args.project.expanduser().resolve()
    print("NES Map Toolkit Studio")
    print(f"  project {project}")
    print(f"  engine  {args.engine}")
    print(f"  drafts  {args.drafts}")

    try:
        engine = compiler.EngineRef.discover(args.engine.expanduser(),
                                             args.config)
    except Exception as exc:
        print(f"\ncannot read the engine at {args.engine}: {exc}", file=sys.stderr)
        return 2

    problems = _diagnose(project, engine, args.engine)
    if problems:
        print("\ncannot start:", file=sys.stderr)
        for p in problems:
            print(f"  * {p}", file=sys.stderr)
        return 2

    args.drafts.mkdir(parents=True, exist_ok=True)
    try:
        srv, studio, url = server_mod.build(
            project, args.engine.expanduser(), args.config,
            draft_root=args.drafts, port=args.port, verbose=args.verbose)
    except OSError as exc:
        print(f"\ncannot bind {args.port or 'a free port'}: {exc}",
              file=sys.stderr)
        return 2

    # THE RULE SET IS CHOSEN AT LAUNCH, NOT BY THE PAGE. A client that could
    # name a rule file could name any file; the API takes brush names only.
    if not args.no_rules:
        for what, path, load in (
                ("terrain rules", args.rules, studio.session.load_rules),
                ("building presets", args.buildings,
                 studio.session.load_presets)):
            if not path.is_file():
                print(f"  note: no {what} at {path}; that part of the editor "
                      f"will be unavailable")
                continue
            try:
                load(path)
            except Exception as exc:
                print(f"  note: {what} at {path} could not be loaded: {exc}")
        # REMEMBERED FOR THE NEXT PROJECT, because a project created or opened
        # from the browser must get the same automation the launcher chose --
        # and must still never be able to name a rule file itself.
        studio.rules_path = args.rules if args.rules.is_file() else None
        studio.presets_path = (args.buildings if args.buildings.is_file()
                               else None)

    rules = studio.session.rules_summary()
    if rules.get("loaded"):
        gap = sum(len(v) for v in rules["missing"].values())
        print(f"  rules   {rules['name']}: "
              f"{len(rules['families'])} brush(es)"
              + (f", {gap} map tile(s) still to add" if gap else ", ready"))
    presets = studio.session.presets_summary()
    if presets.get("loaded"):
        print(f"  build   {len(presets['presets'])} preset(s): "
              f"{', '.join(sorted(presets['presets']))}")
    stamps = studio.session.stamps()["stamps"]
    if stamps:
        print(f"  stamps  {len(stamps)}: "
              f"{', '.join(st['name'] for st in stamps)}")

    maps = [m["name"] for m in studio.session.maps]
    print(f"  opened  {len(maps)} map(s): {', '.join(maps)}")
    print(f"\n  >>> {url}")
    print("\n  Loopback only: this port is not reachable from another machine.")
    print("  Press Ctrl+C here to stop Studio. Unsaved edits live in this "
          "process, so save or Draft first.")
    if not args.no_browser:
        _open_browser(url)
    print()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopping…")
    finally:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
