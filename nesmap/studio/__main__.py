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
