"""Editing gestures as pure functions over a grid.

EVERY GESTURE IS A FUNCTION FROM (grid, parameters) TO A LIST OF CELLS. The Tk
layer turns mouse events into parameters and turns the returned cells into one
undoable edit; it decides nothing. That is what lets MAP-3's new tools --
rectangle, seeded fill, selection, copy and paste -- be tested on a machine with
no display, and it is why the same `flood` serves the map editor and the tile
editor.

BOUNDARIES ARE HANDLED HERE, EXPLICITLY, and that is the point of the module.
A rectangle dragged off the edge is clamped; a paste that would overhang is
clipped and SAYS how many cells it dropped; a fill seeded outside the grid
returns nothing rather than raising. Every one of those was a place the Tk
layer would otherwise have had to remember.
"""

from __future__ import annotations

import collections


def in_bounds(width: int, height: int, x: int, y: int) -> bool:
    return 0 <= x < width and 0 <= y < height


def clamp(width: int, height: int, x: int, y: int) -> tuple:
    """The nearest cell inside the grid. Used for a drag that left the canvas."""
    return (min(max(x, 0), width - 1), min(max(y, 0), height - 1))


def line(x0: int, y0: int, x1: int, y1: int) -> list:
    """Bresenham, so a fast drag does not leave gaps in a pencil stroke.

    A motion event arrives every few pixels, not every cell, so two consecutive
    events can be ten cells apart. Without this the stroke is dotted -- which
    was visible in the MAP-2 editor on a quick diagonal drag.
    """
    cells = []
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    x, y = x0, y0
    while True:
        cells.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy
    return cells


def rectangle(x0: int, y0: int, x1: int, y1: int, width: int, height: int,
              filled: bool = True) -> list:
    """The cells of a rectangle between two corners, clamped to the grid.

    Corners in either order, because a drag goes whichever way the hand went.
    """
    x0, y0 = clamp(width, height, x0, y0)
    x1, y1 = clamp(width, height, x1, y1)
    lo_x, hi_x = min(x0, x1), max(x0, x1)
    lo_y, hi_y = min(y0, y1), max(y0, y1)
    if filled:
        return [(x, y) for y in range(lo_y, hi_y + 1)
                for x in range(lo_x, hi_x + 1)]
    out = []
    for x in range(lo_x, hi_x + 1):
        out.append((x, lo_y))
        if hi_y != lo_y:
            out.append((x, hi_y))
    for y in range(lo_y + 1, hi_y):
        out.append((lo_x, y))
        if hi_x != lo_x:
            out.append((hi_x, y))
    return sorted(set(out))


def flood(rows, seed_x: int, seed_y: int, match=None, diagonal: bool = False
          ) -> list:
    """Every cell 4-connected to the SEED that holds the seed's own value.

    `rows` is any indexable sequence of indexable rows -- map rows of legend
    characters, or a tile's rows of colour characters. `match` lets a caller
    compare something other than equality of the raw value.

    **THIS IS THE D10 FIX.** MAP-2's tile fill had no seed: it flooded from
    (0, 0) unconditionally, so filling a shape away from the corner was
    impossible and the button was a trap. One seeded flood now serves the map
    editor and the tile editor, because the two problems were always the same
    problem.

    A seed outside the grid returns an empty list rather than raising: a click
    on the canvas margin is not an error.
    """
    height = len(rows)
    if height == 0:
        return []
    width = len(rows[0])
    if not in_bounds(width, height, seed_x, seed_y):
        return []
    target = rows[seed_y][seed_x]
    same = match or (lambda v: v == target)
    seen = {(seed_x, seed_y)}
    queue = collections.deque([(seed_x, seed_y)])
    steps = ((1, 0), (-1, 0), (0, 1), (0, -1))
    if diagonal:
        steps += ((1, 1), (1, -1), (-1, 1), (-1, -1))
    while queue:
        x, y = queue.popleft()
        for dx, dy in steps:
            nx, ny = x + dx, y + dy
            if (nx, ny) in seen or not in_bounds(width, height, nx, ny):
                continue
            if same(rows[ny][nx]):
                seen.add((nx, ny))
                queue.append((nx, ny))
    return sorted(seen)


class Clip:
    """A rectangular block lifted out of a grid.

    Stores the VALUES, not references, so a copy survives edits to the place it
    came from -- which an author expects and a reference would not give.
    """

    __slots__ = ("width", "height", "cells", "source")

    def __init__(self, width, height, cells, source=""):
        self.width = width
        self.height = height
        self.cells = cells            # [[value, ...], ...] row-major
        self.source = source

    def __bool__(self):
        return self.width > 0 and self.height > 0

    def __str__(self):
        return (f"{self.width}x{self.height} block"
                + (f" from {self.source}" if self.source else ""))


def copy_region(rows, x0, y0, x1, y1, width, height, source="") -> Clip:
    x0, y0 = clamp(width, height, x0, y0)
    x1, y1 = clamp(width, height, x1, y1)
    lo_x, hi_x = min(x0, x1), max(x0, x1)
    lo_y, hi_y = min(y0, y1), max(y0, y1)
    cells = [[rows[y][x] for x in range(lo_x, hi_x + 1)]
             for y in range(lo_y, hi_y + 1)]
    return Clip(hi_x - lo_x + 1, hi_y - lo_y + 1, cells, source)


def paste_cells(clip: Clip, at_x: int, at_y: int, width: int, height: int
                ) -> dict:
    """Where a paste would land, and what it would have to drop.

    `{"cells": [(x, y, value), ...], "clipped": n, "overhang": (right, bottom)}`

    CLIPPED, NOT REFUSED, AND IT SAYS SO. Refusing a paste that overhangs by
    one column makes the tool useless near an edge; pasting silently and losing
    the overhang is worse. The caller shows the count.
    """
    out, dropped = [], 0
    for dy, row in enumerate(clip.cells):
        for dx, value in enumerate(row):
            x, y = at_x + dx, at_y + dy
            if in_bounds(width, height, x, y):
                out.append((x, y, value))
            else:
                dropped += 1
    return {"cells": out, "clipped": dropped,
            "overhang": (max(0, at_x + clip.width - width),
                         max(0, at_y + clip.height - height))}


def apply_rows(rows: list, cells) -> list:
    """A new row list with `cells` -- `(x, y, value)` -- written into it."""
    out = list(rows)
    by_row = {}
    for x, y, value in cells:
        by_row.setdefault(y, []).append((x, value))
    for y, writes in by_row.items():
        if not 0 <= y < len(out):
            continue
        row = out[y]
        chars = list(row)
        for x, value in writes:
            if 0 <= x < len(chars):
                chars[x] = value
        out[y] = "".join(chars)
    return out


def cell_from_canvas(canvas_x: float, canvas_y: float, cell_px: int) -> tuple:
    """A CANVAS coordinate -> a map cell. Pure, so it can be tested headlessly.

    Canvas coordinates already include the scroll offset -- that is what
    `Canvas.canvasx` is for -- so this is the whole of the conversion and the
    only place the zoom factor appears. Keeping it out of the Tk layer is what
    lets "the coordinate readout is right when zoomed AND scrolled" be a test
    rather than a claim.

    Floor division, not rounding: a click anywhere inside a cell belongs to
    that cell, and a negative coordinate (above or left of the map) must floor
    AWAY from zero so it reads as outside rather than as cell 0.
    """
    return (int(canvas_x // cell_px), int(canvas_y // cell_px))


def canvas_from_cell(x: int, y: int, cell_px: int) -> tuple:
    """A map cell -> its top-left CANVAS coordinate. The inverse."""
    return (x * cell_px, y * cell_px)
