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
    """A tile sheet from names and pixels alone -- NO SURROUNDING TEXT.

    USE `TileSheet` INSTEAD FOR ANYTHING THAT EDITS AN AUTHORED FILE. The
    engine's own sheet carries a 25-line licence-and-format header AND section
    comments INTERLEAVED BETWEEN TILES (`# ---- terrain ---`), and this
    function cannot reproduce them: it sees only `{name: rows}`. Re-emitting
    `village.tiles` through it loses every interleaved comment, which is
    authored content MAP-2 is required to preserve.

    Kept because it is the right tool for a sheet being created from nothing,
    which is what the Watermill art fixture does.
    """
    out = []
    if header:
        out.extend("# " + l if l else "#" for l in header.splitlines())
        out.append("")
    for name, rows in tiles.items():
        out.append(f"tile {name}")
        out.extend(rows)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def sheet_header(path) -> str:
    """The leading comment block of a sheet, without its `# ` prefixes."""
    out = []
    for raw in pathlib.Path(path).read_text().splitlines():
        line = raw.strip()
        if line.startswith("tile "):
            break
        if line.startswith("#"):
            out.append(line[1:].lstrip() if len(line) > 1 else "")
        elif not line:
            out.append("")
    return "\n".join(out).strip("\n")


class TileSheet:
    """An authored tile sheet that survives being edited.

    THE WHOLE POINT IS THE TEXT AROUND THE TILES. The authored sheet is a
    reviewable document: a header explaining the format and the provenance, and
    section comments grouping the tiles. `{name: rows}` throws all of it away,
    so this class keeps the FILE'S OWN LINES and splices edits into them. An
    untouched sheet re-emits byte-identically -- asserted by a test against the
    engine's own `village.tiles` -- and an edited one produces the smallest
    diff that expresses the edit.

    `rows` is the editable view: `{name: [8 strings of 8 chars]}`. Mutating it
    does nothing; call `set_tile`.
    """

    __slots__ = ("lines", "_index", "path", "_source")

    def __init__(self, lines, index, path=None, source=None):
        self.lines = lines
        self._index = index        # {name: (header_line, first_row_line)}
        self.path = path
        self._source = source

    # ------------------------------------------------------------ load --
    @classmethod
    def load(cls, path):
        path = pathlib.Path(path)
        text = path.read_text()
        return cls.loads(text, path)

    @classmethod
    def loads(cls, text: str, path=None) -> "TileSheet":
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]      # the trailing newline, restored on dump
        index, name, rows_at, count = {}, None, None, 0
        for i, raw in enumerate(lines):
            line = raw.strip()
            if line.startswith("tile "):
                if name is not None and count != TILE_PX:
                    raise ArtError(f"{path or '<text>'}: tile {name!r} has "
                                   f"{count} rows, expected {TILE_PX}")
                name = line[5:].strip()
                if not name:
                    raise ArtError(f"{path or '<text>'}:{i + 1}: `tile` with "
                                   f"no name")
                if name in index:
                    raise ArtError(f"{path or '<text>'}:{i + 1}: tile "
                                   f"{name!r} defined twice")
                index[name] = (i, i + 1)
                rows_at, count = i + 1, 0
                continue
            if not line or line.startswith("#"):
                continue
            if name is None:
                raise ArtError(f"{path or '<text>'}:{i + 1}: pixel row before "
                               f"any `tile` line")
            if count >= TILE_PX:
                raise ArtError(f"{path or '<text>'}:{i + 1}: tile {name!r} has "
                               f"more than {TILE_PX} rows")
            if len(line) != TILE_PX:
                raise ArtError(f"{path or '<text>'}:{i + 1}: row is "
                               f"{len(line)} characters, expected {TILE_PX}")
            bad = [c for c in line if c not in INK]
            if bad:
                raise ArtError(f"{path or '<text>'}:{i + 1}: character(s) "
                               f"{sorted(set(bad))!r} are not colour indices; "
                               f"use . 1 2 3")
            count += 1
        if name is not None and count != TILE_PX:
            raise ArtError(f"{path or '<text>'}: tile {name!r} has {count} "
                           f"rows, expected {TILE_PX}")
        if not index:
            raise ArtError(f"{path or '<text>'}: no tiles")
        return cls(lines, index, path, text)

    # ------------------------------------------------------------ read --
    @property
    def names(self) -> list:
        """Sheet order, which is NOT the tileset's CHR order."""
        return list(self._index)

    @property
    def rows(self) -> dict:
        return {n: self.tile(n) for n in self._index}

    def tile(self, name: str) -> list:
        head, first = self._index[name]
        out = []
        i = first
        while len(out) < TILE_PX:
            line = self.lines[i].strip()
            if line and not line.startswith("#"):
                out.append(line)
            i += 1
        return out

    def has(self, name: str) -> bool:
        return name in self._index

    # ----------------------------------------------------------- write --
    def set_tile(self, name: str, rows: list) -> None:
        """Replace one tile's pixels in place, leaving every comment alone."""
        if len(rows) != TILE_PX or any(len(r) != TILE_PX for r in rows):
            raise ArtError(f"tile {name!r}: expected {TILE_PX} rows of "
                           f"{TILE_PX} characters")
        for r in rows:
            bad = [c for c in r if c not in INK]
            if bad:
                raise ArtError(f"tile {name!r}: character(s) "
                               f"{sorted(set(bad))!r} are not colour indices")
        if name not in self._index:
            return self.add_tile(name, rows)
        _head, first = self._index[name]
        i, written = first, 0
        while written < TILE_PX:
            line = self.lines[i].strip()
            if line and not line.startswith("#"):
                self.lines[i] = rows[written]
                written += 1
            i += 1

    def add_tile(self, name: str, rows: list, after: str = None) -> None:
        """Append a tile, or insert it after another. Comments are untouched."""
        if name in self._index:
            raise ArtError(f"tile {name!r} already exists")
        block = [f"tile {name}"] + list(rows) + [""]
        if after is None:
            at = len(self.lines)
            while at > 0 and not self.lines[at - 1].strip():
                at -= 1           # before the trailing blank lines
            self.lines[at:at] = [""] + block[:-1]
        else:
            if after not in self._index:
                raise ArtError(f"tile {after!r} does not exist")
            _h, first = self._index[after]
            at = first
            seen = 0
            while seen < TILE_PX:
                if self.lines[at].strip() and not self.lines[at].strip() \
                        .startswith("#"):
                    seen += 1
                at += 1
            self.lines[at:at] = block
        self._reindex()

    def rename_tile(self, old: str, new: str) -> None:
        if old not in self._index:
            raise ArtError(f"tile {old!r} does not exist")
        if new in self._index:
            raise ArtError(f"tile {new!r} already exists")
        head, _first = self._index[old]
        self.lines[head] = f"tile {new}"
        self._reindex()

    def remove_tile(self, name: str) -> None:
        """Delete a tile block, and the blank line that separated it.

        The SECTION COMMENT above it is deliberately kept: it describes a group
        the author wrote, and removing one member of a group does not make the
        heading wrong.
        """
        if name not in self._index:
            raise ArtError(f"tile {name!r} does not exist")
        head, first = self._index[name]
        end, seen = first, 0
        while seen < TILE_PX:
            if self.lines[end].strip() and not self.lines[end].strip() \
                    .startswith("#"):
                seen += 1
            end += 1
        while end < len(self.lines) and not self.lines[end].strip():
            end += 1
        del self.lines[head:end]
        self._reindex()

    def _reindex(self) -> None:
        fresh = self.loads(self.dumps(), self.path)
        self._index = fresh._index
        self.lines = fresh.lines

    # ------------------------------------------------------------ dump --
    def dumps(self) -> str:
        return "\n".join(self.lines) + "\n"

    def unchanged(self) -> bool:
        return self._source is not None and self.dumps() == self._source


def encode_tile(rows: list) -> bytes:
    """8x8 colour indices -> 16 bytes of NES 2-bitplane pattern data.

    MIRRORS `gen_world_assets.encode_tile`. Plane 0 holds bit 0 of each pixel
    for all eight rows, then plane 1 holds bit 1 -- the hardware layout, not a
    project convention: https://www.nesdev.org/wiki/PPU_pattern_tables
    (read 2026-12-06).

    The toolkit needs it to CHECK ITS OWN ART against the compiler's CHR
    output. A test encodes every tile here and compares the result with the
    bytes `build_chr` actually wrote, so a drawing the editor shows and a
    pattern the ROM holds cannot disagree.

    `rows` may be either the sheet's characters or integer indices.
    """
    plane0, plane1 = bytearray(TILE_PX), bytearray(TILE_PX)
    for y, row in enumerate(rows):
        b0 = b1 = 0
        for x, value in enumerate(row):
            v = INK[value] if isinstance(value, str) else value
            bit = 7 - x
            b0 |= (v & 1) << bit
            b1 |= ((v >> 1) & 1) << bit
        plane0[y], plane1[y] = b0, b1
    return bytes(plane0 + plane1)


def decode_tile(data: bytes) -> list:
    """16 bytes of pattern data -> eight rows of sheet characters.

    The inverse of `encode_tile`, so a tile can be read back OUT of a built CHR
    binary and compared with what the editor drew. That is how MAP-2 verifies
    displayed art from PPU data rather than from its own rasteriser agreeing
    with itself.
    """
    if len(data) != TILE_BYTES:
        raise ArtError(f"a pattern is {TILE_BYTES} bytes, got {len(data)}")
    out = []
    for y in range(TILE_PX):
        b0, b1 = data[y], data[y + TILE_PX]
        row = ""
        for x in range(TILE_PX):
            bit = 7 - x
            v = ((b0 >> bit) & 1) | (((b1 >> bit) & 1) << 1)
            row += "." if v == 0 else str(v)
        out.append(row)
    return out


TILE_BYTES = 16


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
