"""NES artwork: the tile sheet, the palettes and a metatile as pixels.

The engine's tile sheet is plain text -- `tile <name>` then eight rows of eight
characters, each character a colour INDEX (0-3) within whichever background
palette the metatile selects. That is the format the editor paints from and
the format it writes back, so the editor never needs a PNG pipeline and the
authored art stays reviewable in a diff.

The RGB table is TOOLKIT-OWNED, not engine-owned: the engine stores NES colour
indices and the PPU decides what they look like. These values are only ever
used to draw a preview on a desktop screen, so an approximation is correct by
construction -- what must be exact is the INDEX, which is carried through
unchanged.
"""

from __future__ import annotations

import pathlib

# The 2C02's 64 colours as sRGB, the widely used "FirebrandX / Nestopia"-style
# approximation. Index = the NES colour byte ($00-$3F). Entries $0D, $0E, $0F,
# $1D-$1F, $2E, $2F, $3E, $3F are blacks/mirrors on real hardware.
#
# NOTHING IN THE ENGINE READS THIS. It exists so the editor can show the
# author what the ROM will look like; the compiled resource carries the index.
NES_RGB = [
    (0x62, 0x62, 0x62), (0x00, 0x1F, 0xB2), (0x24, 0x04, 0xC8), (0x52, 0x00, 0xB2),
    (0x73, 0x00, 0x76), (0x80, 0x00, 0x24), (0x73, 0x0B, 0x00), (0x52, 0x28, 0x00),
    (0x24, 0x44, 0x00), (0x00, 0x57, 0x00), (0x00, 0x5C, 0x00), (0x00, 0x53, 0x24),
    (0x00, 0x3C, 0x76), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00),
    (0xAB, 0xAB, 0xAB), (0x0D, 0x57, 0xFF), (0x4B, 0x30, 0xFF), (0x8A, 0x13, 0xFF),
    (0xBC, 0x08, 0xD6), (0xD2, 0x12, 0x69), (0xC7, 0x2E, 0x00), (0x9D, 0x54, 0x00),
    (0x60, 0x7B, 0x00), (0x20, 0x98, 0x00), (0x00, 0xA3, 0x00), (0x00, 0x99, 0x42),
    (0x00, 0x7D, 0xB4), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00),
    (0xFF, 0xFF, 0xFF), (0x53, 0xAE, 0xFF), (0x90, 0x85, 0xFF), (0xD3, 0x65, 0xFF),
    (0xFF, 0x57, 0xFF), (0xFF, 0x5D, 0xCF), (0xFF, 0x77, 0x57), (0xFA, 0x9E, 0x00),
    (0xBD, 0xC7, 0x00), (0x7A, 0xE7, 0x00), (0x43, 0xF6, 0x11), (0x26, 0xEF, 0x7E),
    (0x2C, 0xD5, 0xF6), (0x4E, 0x4E, 0x4E), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00),
    (0xFF, 0xFF, 0xFF), (0xB6, 0xE1, 0xFF), (0xCE, 0xD1, 0xFF), (0xE9, 0xC3, 0xFF),
    (0xFF, 0xBC, 0xFF), (0xFF, 0xBD, 0xF4), (0xFF, 0xC6, 0xC3), (0xFF, 0xD5, 0x9A),
    (0xE9, 0xE6, 0x81), (0xCE, 0xF4, 0x81), (0xB6, 0xFB, 0x9A), (0xA9, 0xFA, 0xC3),
    (0xA9, 0xF0, 0xF4), (0xB8, 0xB8, 0xB8), (0x00, 0x00, 0x00), (0x00, 0x00, 0x00),
]

TILE_PX = 8
METATILE_TILES = 2
METATILE_PX = TILE_PX * METATILE_TILES          # 16

# The tile sheet's four characters, in the order the engine documents them.
INK = {".": 0, "0": 0, "1": 1, "2": 2, "3": 3}


class ArtError(Exception):
    pass


def parse_tile_sheet(path: pathlib.Path) -> dict:
    """`{name: [8 strings of 8 chars]}`, in the sheet's own order.

    Deliberately permissive about comments and blank lines and strict about
    everything else, which is what the engine's own parser does. A tile whose
    rows are the wrong shape is a defect the author wants named now, not a
    garbled pattern in the ROM.
    """
    path = pathlib.Path(path)
    return parse_tile_sheet_text(path.read_text(), path)


def parse_tile_sheet_text(text: str, where="<text>") -> dict:
    """The same parser over text, so a reformat can be round-tripped in a test
    without touching the filesystem."""
    tiles, name, rows = {}, None, []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("tile "):
            if name is not None:
                _finish(tiles, name, rows, where)
            name, rows = line[5:].strip(), []
            if not name:
                raise ArtError(f"{where}:{lineno}: `tile` with no name")
            if name in tiles:
                raise ArtError(f"{where}:{lineno}: tile {name!r} defined twice")
            continue
        if name is None:
            raise ArtError(f"{where}:{lineno}: pixel row before any `tile` line")
        if len(line) != TILE_PX:
            raise ArtError(f"{where}:{lineno}: row is {len(line)} characters, "
                           f"expected {TILE_PX}")
        bad = [c for c in line if c not in INK]
        if bad:
            raise ArtError(f"{where}:{lineno}: character(s) "
                           f"{sorted(set(bad))!r} are not colour indices; "
                           f"use . 1 2 3")
        rows.append(line)
    if name is not None:
        _finish(tiles, name, rows, where)
    if not tiles:
        raise ArtError(f"{where}: no tiles")
    return tiles


def _finish(tiles: dict, name: str, rows: list, path) -> None:
    if len(rows) != TILE_PX:
        raise ArtError(f"{path}: tile {name!r} has {len(rows)} rows, expected "
                       f"{TILE_PX}")
    tiles[name] = rows


def format_tile_sheet(tiles: dict, header: str = "") -> str:
    """Back to the authored text form, so painted art stays diff-reviewable."""
    out = []
    if header:
        out.extend("# " + l if l else "#" for l in header.splitlines())
        out.append("")
    for name, rows in tiles.items():
        out.append(f"tile {name}")
        out.extend(rows)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def palette_rgb(ts: dict, index: int) -> list:
    """One background palette as four sRGB triples."""
    pal = ts["palettes"][index]
    return [NES_RGB[int(c, 16) & 0x3F] for c in pal["colours"]]


def metatile_pixels(ts: dict, tiles: dict, mt: dict) -> list:
    """A metatile as 16 rows of 16 colour indices (0-3), top-left first.

    The four tiles are listed top-left, top-right, bottom-left, bottom-right,
    which is the engine's own order and is why the quadrant arithmetic here is
    `(q >> 1, q & 1)` rather than anything cleverer.
    """
    out = [[0] * METATILE_PX for _ in range(METATILE_PX)]
    for q, tname in enumerate(mt["tiles"]):
        if tname not in tiles:
            raise ArtError(f"metatile {mt.get('name')!r} names tile {tname!r}, "
                           f"which the tile sheet does not define")
        ty, tx = (q >> 1) * TILE_PX, (q & 1) * TILE_PX
        for r, row in enumerate(tiles[tname]):
            for c, ch in enumerate(row):
                out[ty + r][tx + c] = INK[ch]
    return out


def metatile_rgb_rows(ts: dict, tiles: dict, mt: dict) -> list:
    """A metatile as 16 rows of 16 sRGB triples, ready for a canvas."""
    rgb = palette_rgb(ts, mt.get("palette", 0))
    return [[rgb[i] for i in row]
            for row in metatile_pixels(ts, tiles, mt)]


def to_ppm(rows: list) -> bytes:
    """Rows of sRGB triples as a binary PPM.

    PPM because Tk reads it natively with no third-party imaging library, and
    the Executive's machine must not need a package install to open the editor.
    """
    h, w = len(rows), len(rows[0])
    body = bytearray()
    for row in rows:
        for r, g, b in row:
            body += bytes((r, g, b))
    return b"P6\n%d %d\n255\n" % (w, h) + bytes(body)


def to_png(rows: list) -> bytes:
    """Rows of sRGB triples as a PNG, with no imaging library.

    Tk reads PPM and a report reads PNG, so both are produced from the same
    rasteriser. A PNG is zlib plus four chunks and `zlib` is in the standard
    library; adding Pillow to view a 512x384 picture of a map would be a
    dependency the Executive's machine has to install.
    """
    import struct
    import zlib
    h, w = len(rows), len(rows[0])
    raw = bytearray()
    for row in rows:
        raw.append(0)                     # filter type 0: none
        for r, g, b in row:
            raw += bytes((r, g, b))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def scale(rows: list, factor: int) -> list:
    """Nearest-neighbour, because NES art must not be smoothed."""
    return [[px for px in row for _ in range(factor)]
            for row in rows for _ in range(factor)]
