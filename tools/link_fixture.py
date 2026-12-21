#!/usr/bin/env python3
"""(Re)create the MAP-0 fixture's links into an engine checkout.

WHY THE FIXTURE NEEDS THIS. A resource tree must hold a COMPLETE resource set --
one tileset, one tile sheet, one sprite set, the character roster and the whole
battle directory -- because the engine's compiler validates all of them before
it will emit a single map. The MAP-0 fixture supplies only its own `maps/` and
borrows the rest, which is the pattern the engine's own `tests/fixtures/*`
trees use.

Borrowing means symlinks, and a symlink has to point SOMEWHERE. Relative links
work only when the two repositories sit side by side; absolute links break the
moment the tree is mounted at a different path, which is exactly what happened
the first time the fixture was opened inside a container. So the links are not
committed as a fixed target: this script writes them, and the README tells you
to run it after a fresh clone.

    python3 tools/link_fixture.py --engine ~/workplace/jrpg-engine
    python3 tools/link_fixture.py --engine ../jrpg-engine --relative
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

# (link path under the fixture, path under the engine's resource root)
BORROWED = [
    ("tilesets/village.json", "tilesets/village.json"),
    ("tiles/village.tiles", "tiles/village.tiles"),
    ("sprites/player.json", "sprites/player.json"),
    ("sprites/player.sprites", "sprites/player.sprites"),
    ("characters/roster.json", "characters/roster.json"),
    ("battle", "battle"),
]

#: The resources a tree borrows even when it owns its ARTWORK. The MAP-2 art
#: fixture has its own tileset and tile sheet -- that is the whole point of it
#: -- and still needs a sprite set, a roster and the battle directory, because
#: the compiler validates the complete set before emitting one map byte.
SHARED_ONLY = [
    ("sprites/player.json", "sprites/player.json"),
    ("sprites/player.sprites", "sprites/player.sprites"),
    ("characters/roster.json", "characters/roster.json"),
    ("battle", "battle"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True,
                    help="the jrpg-engine checkout")
    ap.add_argument("--fixture", default="fixtures/watermill")
    ap.add_argument("--resource-root", default="assets/world",
                    help="the engine's authored resource tree")
    ap.add_argument("--relative", action="store_true",
                    help="write relative links, for a side-by-side checkout")
    ap.add_argument("--only-shared", action="store_true",
                    help="link only the sprite set, roster and battle "
                         "resources, for a tree that owns its own artwork")
    a = ap.parse_args()

    engine = pathlib.Path(a.engine).expanduser().resolve()
    source = engine / a.resource_root
    fixture = pathlib.Path(a.fixture).resolve()
    if not source.is_dir():
        print(f"error: {source} is not a directory", file=sys.stderr)
        return 2
    if not (fixture / "maps").is_dir():
        print(f"error: {fixture}/maps is missing -- run "
              f"tools/make_watermill_fixture.py first", file=sys.stderr)
        return 2

    for link_rel, src_rel in (SHARED_ONLY if a.only_shared else BORROWED):
        link = fixture / link_rel
        target = source / src_rel
        if not target.exists():
            print(f"error: {target} does not exist", file=sys.stderr)
            return 1
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            if link.is_symlink() or link.is_file():
                link.unlink()
            else:
                print(f"error: {link} exists and is a real directory; refusing "
                      f"to replace it", file=sys.stderr)
                return 1
        dest = (pathlib.Path(os.path.relpath(target, link.parent))
                if a.relative else target)
        link.symlink_to(dest)
        print(f"  {link_rel} -> {dest}")

    print(f"linked {fixture} against {engine}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
