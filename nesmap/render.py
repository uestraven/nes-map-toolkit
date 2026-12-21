"""Headless map rendering: an authored map as pixels, with no editor running.

This is what produces the before/after views in a decision package, and it is
the SAME metatile rasteriser the editor paints with (`nesmap.art`) -- so a view
in a report and a view on screen cannot disagree. PPM out, because it needs no
imaging library on either side.
"""

from __future__ import annotations

import pathlib

from . import art


def render_map(m: dict, ts: dict, tiles: dict, scale: int = 1,
               highlight=()) -> list:
    """The whole map as rows of sRGB triples.

    `highlight` is a set of cells to outline -- the changed cells of a
    proposal, or the landmarks of a period. Drawn as a one-pixel border in the
    palette's brightest entry so it reads over any terrain without hiding it.
    """
    legend = m.get("legend") or {}
    mt_by_name = {mt["name"]: mt for mt in ts["metatiles"]}
    cache = {}
    px = art.METATILE_PX
    w, h = m["width"], m["height"]
    out = [[(0, 0, 0)] * (w * px) for _ in range(h * px)]

    for y, row in enumerate(m["rows"]):
        for x, ch in enumerate(row):
            name = legend.get(ch)
            if name is None or name not in mt_by_name:
                continue                 # validate reports it; render skips it
            if name not in cache:
                cache[name] = art.metatile_rgb_rows(ts, tiles,
                                                    mt_by_name[name])
            block = cache[name]
            for r in range(px):
                out[y * px + r][x * px:(x + 1) * px] = block[r]

    for (hx, hy) in highlight:
        if not (0 <= hx < w and 0 <= hy < h):
            continue
        _outline(out, hx * px, hy * px, px, (0xFF, 0xFF, 0xFF))
        _outline(out, hx * px + 1, hy * px + 1, px - 2, (0xFF, 0x00, 0x00))

    return art.scale(out, scale) if scale > 1 else out


def _outline(rows, x0, y0, size, colour):
    for i in range(size):
        for (x, y) in ((x0 + i, y0), (x0 + i, y0 + size - 1),
                       (x0, y0 + i), (x0 + size - 1, y0 + i)):
            if 0 <= y < len(rows) and 0 <= x < len(rows[0]):
                rows[y][x] = colour


def tiles_for(ts: dict, root) -> dict:
    return art.parse_tile_sheet(pathlib.Path(root) / ts["tile_sheet"])


def render_map_file(m: dict, ts: dict, root, out_path, scale: int = 1,
                    highlight=()) -> pathlib.Path:
    tiles = tiles_for(ts, root)
    rows = render_map(m, ts, tiles, scale, highlight)
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # The extension decides the format: Tk reads PPM, a report reads PNG, and
    # both come from the same rasteriser so they cannot disagree.
    encode = art.to_png if out_path.suffix.lower() == ".png" else art.to_ppm
    out_path.write_bytes(encode(rows))
    return out_path


def render_diff(before: dict, after: dict, ts: dict, root, out_dir,
                scale: int = 2, suffix: str = ".ppm") -> dict:
    """Before, after, and the after with every changed cell outlined.

    The third image is the one a reviewer actually needs: two map pictures side
    by side do not show which cells moved, and on a 32x24 map a moved bridge is
    four cells out of 768.
    """
    changed = [(x, y)
               for y, (rb, ra) in enumerate(zip(before["rows"], after["rows"]))
               for x, (cb, ca) in enumerate(zip(rb, ra)) if cb != ca]
    out_dir = pathlib.Path(out_dir)
    paths = {
        "before": render_map_file(
            before, ts, root, out_dir / f"{before['name']}-before{suffix}",
            scale),
        "after": render_map_file(
            after, ts, root, out_dir / f"{after['name']}-after{suffix}", scale),
        "changed": render_map_file(
            after, ts, root, out_dir / f"{after['name']}-changed{suffix}",
            scale, changed),
    }
    return {"paths": {k: str(v) for k, v in paths.items()},
            "changed_cells": changed, "changed": len(changed)}
