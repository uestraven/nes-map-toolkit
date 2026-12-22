"""Author-facing validation, run before the compiler is ever invoked.

WHY THIS EXISTS WHEN THE COMPILER ALREADY VALIDATES: the compiler raises on the
first error and exits. An Executive painting a map wants every problem at once,
each naming the map AND the cell, while the previous valid export stays on
disk. So these checks REPORT -- a list of findings -- and `refuse_export`
decides. The compiler remains the authority: `nesmap.compiler` re-runs it and
a finding this module missed is a defect in this module.

The six conditions assignment step 6 requires are each a check here:

  blocked spawn            -> `check_spawn`
  unreachable required exit-> `check_reachability`
  missing destination      -> `check_transitions`
  invalid metatile         -> `check_grid`
  oversized individual map -> `check_per_map_budget`
  aggregate overflow       -> `check_bank`
"""

from __future__ import annotations

import collections
import pathlib

from . import capacity

# Mirrored from gen_world_assets.py at engine 2e746a1. See capacity.MIRRORED_FROM.
TERRAIN_ALIASES = {"stone": "floor", "boundary": "structure"}
COLLISION = {"open": 0, "solid": 1, "water": 2}
TERRAIN = {"void": 0, "grass": 1, "path": 2, "forest": 3,
           "water": 4, "structure": 5, "doorway": 6, "floor": 7}
PALETTE_COUNT = 4
PALETTE_SIZE = 4
MAX_NES_COLOUR = 0x3F
FACINGS = ("down", "up", "left", "right")
BEHAVIOURS = ("still", "anim", "pace_h", "pace_v")
#: FALLBACK ONLY. The real figure is `MAX_TRANSITIONS_PER_MAP` in the engine's
#: own compiler and reaches here through `limits["max_transitions_per_map"]`;
#: this literal is what a caller that passes no limits gets, and it is checked
#: against the engine by `test_map5.py` so the two cannot drift silently.
MAX_TRANSITIONS_PER_MAP = 16

#: Collision classes a player may stand on. `water` is impassable to the
#: engine's movement code, so it is NOT walkable even though it is not `solid`.
WALKABLE = {COLLISION["open"]}


class Finding:
    """One problem, with the map and the cell that caused it.

    `cell` is None for a finding that belongs to a whole map or to the set --
    an aggregate overflow has no coordinate, and claiming one would be a lie.
    """

    __slots__ = ("code", "severity", "map_name", "cell", "message", "detail")

    def __init__(self, code, severity, map_name, cell, message, detail=None):
        self.code = code
        # "error" refuses an export. "warning" is a design question the author
        # should see -- an open gate, a drifted landmark. "info" is a reported
        # observation that is never a problem, such as an optional route's
        # verdict. Keeping the three apart is what lets a gated exit be stated
        # rather than failed.
        self.severity = severity          # "error" | "warning" | "info"
        self.map_name = map_name
        self.cell = cell                  # (x, y) in metatiles, or None
        self.message = message
        self.detail = detail or {}

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def __str__(self) -> str:
        where = self.map_name or "<map set>"
        if self.cell is not None:
            where += f" cell ({self.cell[0]},{self.cell[1]})"
        return f"[{self.severity.upper()} {self.code}] {where}: {self.message}"

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity,
                "map": self.map_name, "cell": list(self.cell) if self.cell
                else None, "message": self.message, "detail": self.detail}


# --------------------------------------------------------------- helpers --

def metatile_index(ts: dict) -> dict:
    return {mt["name"]: i for i, mt in enumerate(ts["metatiles"])}


def collision_of(mt: dict) -> int:
    name = mt.get("collision")
    name = TERRAIN_ALIASES.get(name, name)
    if name not in COLLISION:
        raise KeyError(name)
    return COLLISION[name]


def decode_grid(m: dict, ts: dict):
    """`(grid, findings)` -- the metatile index grid, with every bad cell named.

    Returns a PARTIAL grid when cells are bad, using index 0 for the ones it
    could not decode, so later checks still run and the author sees everything
    in one pass. The compiler would have stopped at the first.
    """
    findings, mt_index = [], metatile_index(ts)
    name = m.get("name", m.get("_name"))
    legend = m.get("legend") or {}
    w, h = m.get("width"), m.get("height")
    rows = m.get("rows") or []

    for ch, mtname in sorted(legend.items()):
        if len(ch) != 1:
            findings.append(Finding(
                "LEGEND_KEY", "error", name, None,
                f"legend key {ch!r} is not one character"))
        if mtname not in mt_index:
            findings.append(Finding(
                "INVALID_METATILE", "error", name, None,
                f"legend maps {ch!r} to metatile {mtname!r}, which tileset "
                f"{ts.get('name')!r} does not define",
                {"legend_char": ch, "metatile": mtname,
                 "known": sorted(mt_index)}))

    if len(rows) != h:
        findings.append(Finding(
            "ROW_COUNT", "error", name, None,
            f"{len(rows)} rows declared but height is {h}"))

    grid = []
    for y, row in enumerate(rows):
        if len(row) != w:
            findings.append(Finding(
                "ROW_WIDTH", "error", name, (0, y),
                f"row {y} is {len(row)} characters but width is {w}"))
        out = []
        for x, ch in enumerate(row):
            mtname = legend.get(ch)
            if mtname is None:
                findings.append(Finding(
                    "INVALID_METATILE", "error", name, (x, y),
                    f"character {ch!r} is not in the legend",
                    {"char": ch, "legend": sorted(legend)}))
                out.append(0)
            elif mtname not in mt_index:
                out.append(0)            # already reported against the legend
            else:
                out.append(mt_index[mtname])
        grid.append(out)
    return grid, findings


def walkable_at(ts: dict, grid, x: int, y: int) -> bool:
    """Can the player stand here? An UNREADABLE collision class is not walkable.

    `check_tileset` reports a metatile whose collision the engine does not know
    as METATILE_COLLISION, which is the right place for it. This function is
    called from inside the route flood, where raising would abort the whole
    validation pass and replace a precise finding with a traceback -- so it
    answers the question conservatively and lets the checker do the reporting.
    """
    if not (0 <= y < len(grid)) or not (0 <= x < len(grid[y])):
        return False
    try:
        return collision_of(ts["metatiles"][grid[y][x]]) in WALKABLE
    except (KeyError, IndexError):
        return False


# ---------------------------------------------------------------- checks --

def check_dimensions(m: dict, limits: dict) -> list:
    name, out = m.get("name", m.get("_name")), []
    vw = limits["viewport_metatiles_x"]
    vh = limits["viewport_metatiles_y"]
    for label, value, floor, cap in (
            ("width", m.get("width"), vw, limits["max_map_width_metatiles"]),
            ("height", m.get("height"), vh, limits["max_map_height_metatiles"])):
        if not isinstance(value, int) or value < 1:
            out.append(Finding("DIMENSION", "error", name, None,
                               f"{label} is {value!r}, expected a positive "
                               f"integer"))
            continue
        if value < floor:
            out.append(Finding(
                "BELOW_VIEWPORT", "error", name, None,
                f"{label} is {value} metatiles, below the viewport's {floor}. "
                f"The minimum supported map is {vw}x{vh} -- exactly one "
                f"screen; the engine does not pad or centre a smaller one",
                {label: value, "minimum": floor}))
        if value > cap:
            extra = (" Every map-row lookup indexes the row-pointer table with "
                     "`asl a` on the 8-bit accumulator, so only 128 entries are "
                     "reachable: row 128 would alias row 0."
                     if label == "height" else "")
            out.append(Finding(
                "ABOVE_ENGINE_LIMIT", "error", name, None,
                f"{label} is {value}, the engine supports at most {cap}.{extra}",
                {label: value, "maximum": cap}))
    return out


def check_grid(m: dict, ts: dict) -> tuple:
    """The invalid-metatile check. Returns `(grid, findings)`."""
    return decode_grid(m, ts)


def check_tileset_and_palette(m: dict, ts: dict, limits: dict) -> list:
    name, out = m.get("name", m.get("_name")), []
    if m.get("tileset") != ts.get("name"):
        out.append(Finding(
            "TILESET_MISMATCH", "error", name, None,
            f"declares tileset {m.get('tileset')!r} but is being compiled "
            f"against {ts.get('name')!r}"))
    pal = m.get("palette")
    if not isinstance(pal, int) or not 0 <= pal < len(ts.get("palettes", [])):
        out.append(Finding(
            "PALETTE", "error", name, None,
            f"palette is {pal!r}, expected 0-{len(ts.get('palettes', [])) - 1}"))
    return out


def check_spawn(m: dict, ts: dict, grid) -> list:
    """BLOCKED SPAWN: the player would start inside something."""
    name, out = m.get("name", m.get("_name")), []
    spawn = m.get("spawn")
    if spawn is None:
        return [Finding("SPAWN_MISSING", "error", name, None,
                        "no spawn. A map must declare \"spawn\": [x, y]")]
    if len(spawn) != 2 or not all(isinstance(v, int) for v in spawn):
        return [Finding("SPAWN_SHAPE", "error", name, None,
                        f"spawn is {spawn!r}, expected [x, y]")]
    sx, sy = spawn
    if not (0 <= sx < m.get("width", 0) and 0 <= sy < m.get("height", 0)):
        return [Finding("SPAWN_OUTSIDE", "error", name, (sx, sy),
                        f"spawn {spawn} is outside the "
                        f"{m.get('width')}x{m.get('height')} map")]
    if sy >= len(grid) or sx >= len(grid[sy]):
        return out
    mt = ts["metatiles"][grid[sy][sx]]
    if collision_of(mt) not in WALKABLE:
        out.append(Finding(
            "BLOCKED_SPAWN", "error", name, (sx, sy),
            f"spawn is metatile {mt['name']!r}, collision class "
            f"{mt['collision']!r}. The player would start inside it and be "
            f"unable to move",
            {"metatile": mt["name"], "collision": mt["collision"]}))
    return out


def check_init_view(m: dict, limits: dict) -> list:
    name, out = m.get("name", m.get("_name")), []
    view = m.get("init_view") or [0, 0]
    if len(view) != 2 or not all(isinstance(v, int) for v in view):
        return [Finding("INIT_VIEW", "error", name, None,
                        f"init_view is {view!r}, expected [x, y]")]
    vx, vy = view
    w, h = m.get("width", 0), m.get("height", 0)
    mx = max(0, w - limits["viewport_metatiles_x"])
    my = max(0, h - limits["viewport_metatiles_y"])
    if not (0 <= vx <= mx and 0 <= vy <= my):
        out.append(Finding(
            "INIT_VIEW_OUTSIDE", "error", name, (vx, vy),
            f"init_view {view} would show metatiles outside the map; allowed "
            f"x 0-{mx}, y 0-{my}"))
    if vx % 2 or vy % 2:
        out.append(Finding(
            "INIT_VIEW_ODD", "error", name, (vx, vy),
            f"init_view {view} must be on an even metatile boundary: the "
            f"attribute grid is anchored to the nametable"))
    return out


def check_transitions(m: dict, ts: dict, by_name: dict, grids: dict,
                      limits: dict = None) -> list:
    """MISSING DESTINATION, plus every other cross-map transition defect."""
    name, out = m.get("name", m.get("_name")), []
    trans = m.get("transitions") or []
    cap = int((limits or {}).get("max_transitions_per_map",
                                 MAX_TRANSITIONS_PER_MAP))
    if len(trans) > cap:
        out.append(Finding(
            "TRANSITION_COUNT", "error", name, None,
            f"{len(trans)} transitions, the engine allows at most "
            f"{cap} per map"))
    seen = {}
    grid = grids.get(name) or []
    for i, t in enumerate(trans):
        at = t.get("at")
        if not at or len(at) != 2 or not all(isinstance(v, int) for v in at):
            out.append(Finding("TRANSITION_AT", "error", name, None,
                               f"transition {i} has `at` {at!r}, expected "
                               f"[x, y]"))
            continue
        ax, ay = at
        if not (0 <= ax < m.get("width", 0) and 0 <= ay < m.get("height", 0)):
            out.append(Finding(
                "TRANSITION_AT_OUTSIDE", "error", name, (ax, ay),
                f"transition {i} triggers outside the map"))
            continue
        if (ax, ay) in seen:
            out.append(Finding(
                "TRANSITION_DUPLICATE", "error", name, (ax, ay),
                f"transition {i} shares its trigger with transition "
                f"{seen[(ax, ay)]}; two transitions may not share a trigger"))
        seen[(ax, ay)] = i

        if grid and ay < len(grid) and ax < len(grid[ay]):
            mt = ts["metatiles"][grid[ay][ax]]
            if collision_of(mt) not in WALKABLE:
                out.append(Finding(
                    "TRANSITION_UNREACHABLE_TRIGGER", "error", name, (ax, ay),
                    f"transition {i} triggers on metatile {mt['name']!r}, "
                    f"collision class {mt['collision']!r} -- the player can "
                    f"never stand on it, so the exit can never be taken",
                    {"metatile": mt["name"]}))

        dest = t.get("to")
        if dest not in by_name:
            out.append(Finding(
                "MISSING_DESTINATION", "error", name, (ax, ay),
                f"transition {i} goes to map {dest!r}, which the map set does "
                f"not contain. Known maps: "
                f"{', '.join(sorted(by_name)) or 'none'}",
                {"destination": dest, "known": sorted(by_name)}))
            continue

        d = by_name[dest]
        enter = t.get("enter")
        if not enter or len(enter) != 2 or not all(isinstance(v, int)
                                                   for v in enter):
            out.append(Finding("TRANSITION_ENTER", "error", name, (ax, ay),
                               f"transition {i} has `enter` {enter!r}, "
                               f"expected [x, y]"))
            continue
        ex, ey = enter
        if not (0 <= ex < d.get("width", 0) and 0 <= ey < d.get("height", 0)):
            out.append(Finding(
                "TRANSITION_ENTER_OUTSIDE", "error", name, (ax, ay),
                f"transition {i} arrives at ({ex},{ey}) in {dest!r}, which is "
                f"outside that map's {d.get('width')}x{d.get('height')}",
                {"destination": dest, "enter": [ex, ey]}))
            continue
        dgrid = grids.get(dest) or []
        if dgrid and not walkable_at(ts, dgrid, ex, ey):
            dmt = ts["metatiles"][dgrid[ey][ex]]
            out.append(Finding(
                "TRANSITION_ENTER_BLOCKED", "error", name, (ax, ay),
                f"transition {i} arrives on metatile {dmt['name']!r} at "
                f"({ex},{ey}) in {dest!r}, collision class "
                f"{dmt['collision']!r}. The player would arrive inside it",
                {"destination": dest, "enter": [ex, ey],
                 "metatile": dmt["name"]}))
        if t.get("facing") not in FACINGS:
            out.append(Finding(
                "TRANSITION_FACING", "error", name, (ax, ay),
                f"transition {i} faces {t.get('facing')!r}; expected one of "
                f"{', '.join(FACINGS)}"))
    return out


#: MAP-0's `check_reachability` LIVED HERE AND IS DELETED, NOT DEPRECATED.
#: It flooded from the spawn alone and required every transition trigger to be
#: in the flood, which condemned a deliberately sealed exit as a broken route
#: -- the defect MAP-1 D3 exists to fix. `nesmap.routes` subsumes it: with no
#: declared routes it applies the same rule, widened to every entrance, and
#: with declared routes the author says which exits are required and which are
#: gated. Keeping both would have left two reachability authorities that could
#: disagree, and the project has paid for a second definition six times.


def check_npcs(m: dict, ts: dict, grid, limits: dict) -> list:
    """NPC placement, to the extent the toolkit can check it standalone.

    DELIBERATELY NOT THE WHOLE COMPILER CHECK. `validate_npcs` also enforces
    per-scanline sprite capacity, pacing envelopes against protected tiles and
    cut-vertex reachability, and re-implementing those here would create a
    second authority that could disagree with the first. The compiler runs on
    every export; these are the ones an author can act on while painting.
    """
    name, out = m.get("name", m.get("_name")), []
    protected = {tuple(m["spawn"])} if m.get("spawn") else set()
    for t in m.get("transitions") or []:
        if t.get("at") and len(t["at"]) == 2:
            protected.add(tuple(t["at"]))
    occupied = {}
    for i, npc in enumerate(m.get("npcs") or []):
        at = npc.get("at")
        label = npc.get("name", f"npc {i}")
        if not at or len(at) != 2 or not all(isinstance(v, int) for v in at):
            out.append(Finding("NPC_AT", "error", name, None,
                               f"NPC {label!r} has `at` {at!r}, expected "
                               f"[x, y]"))
            continue
        x, y = at
        if not (0 <= x < m.get("width", 0) and 0 <= y < m.get("height", 0)):
            out.append(Finding("NPC_OUTSIDE", "error", name, (x, y),
                               f"NPC {label!r} is outside the map"))
            continue
        if grid and not walkable_at(ts, grid, x, y):
            mt = ts["metatiles"][grid[y][x]]
            out.append(Finding(
                "NPC_IN_TERRAIN", "error", name, (x, y),
                f"NPC {label!r} stands on metatile {mt['name']!r}, collision "
                f"class {mt['collision']!r}", {"metatile": mt["name"]}))
        if (x, y) in protected:
            out.append(Finding(
                "NPC_ON_PROTECTED", "error", name, (x, y),
                f"NPC {label!r} stands on the spawn or a transition trigger"))
        if (x, y) in occupied:
            out.append(Finding(
                "NPC_STACKED", "error", name, (x, y),
                f"NPC {label!r} shares its tile with {occupied[(x, y)]!r}"))
        occupied[(x, y)] = label
        if npc.get("facing") not in FACINGS:
            out.append(Finding("NPC_FACING", "error", name, (x, y),
                               f"NPC {label!r} faces {npc.get('facing')!r}; "
                               f"expected one of {', '.join(FACINGS)}"))
        if npc.get("behaviour") not in BEHAVIOURS:
            out.append(Finding("NPC_BEHAVIOUR", "error", name, (x, y),
                               f"NPC {label!r} has behaviour "
                               f"{npc.get('behaviour')!r}; expected one of "
                               f"{', '.join(BEHAVIOURS)}"))
    return out


def check_per_map_budget(m: dict, limits: dict) -> list:
    """OVERSIZED INDIVIDUAL MAP, with the exact excess."""
    name = m.get("name", m.get("_name"))
    budget = limits["max_map_encoded_bytes"]
    parts = capacity.map_encoded_bytes(m)
    if parts["total"] <= budget:
        return []
    return [Finding(
        "OVERSIZED_MAP", "error", name, None,
        f"encodes to {parts['total']} bytes "
        f"({capacity.encoded_breakdown(parts)}), "
        f"{parts['total'] - budget} OVER the {budget}-byte per-map budget. "
        f"This is the per-map limit, not the bank's",
        {"bytes": parts["total"], "budget": budget,
         "excess": parts["total"] - budget, "parts": parts})]


def check_bank(maps: list, limits: dict, bank_bytes: int) -> list:
    """AGGREGATE OVERFLOW, with the exact budget excess and the worst map."""
    led = capacity.bank_ledger(maps, bank_bytes,
                               limits["max_map_encoded_bytes"])
    if not led["over_bank"]:
        return []
    worst = max(led["maps"], key=lambda r: r["bytes"])
    detail = ", ".join(f"{r['name']} {r['bytes']}"
                       for r in sorted(led["maps"], key=lambda r: -r["bytes"]))
    return [Finding(
        "BANK_OVERFLOW", "error", None, None,
        f"the compiled map set needs {led['used']} bytes and one PRG bank "
        f"holds {bank_bytes}: {led['excess']} BYTES OVER. Map table "
        f"{led['map_table_bytes']} ({capacity.MAP_TABLE_ENTRY_BYTES} bytes x "
        f"{len(maps)} maps); per map, largest first: {detail}. The largest is "
        f"{worst['name']} at {worst['bytes']} bytes. Remove a map, shrink one, "
        f"or add a second resource bank (a runtime change: world_map_table "
        f"carries no bank number)",
        {"used": led["used"], "bank_bytes": bank_bytes,
         "excess": led["excess"], "largest": worst["name"],
         "ledger": led})]


def check_tileset(ts: dict, tiles: dict, limits: dict) -> list:
    """The tileset and its tile sheet, author-facing.

    MIRRORS `gen_world_assets.validate_tileset`, which remains the authority.
    MAP-2 needs these as findings rather than as a compiler traceback, because
    the pixel editor has to refuse an over-capacity or dangling change while
    the author is still holding the brush.

    `tiles` is the parsed tile sheet: `{name: [8 rows of 8 chars]}`.
    """
    where = ts.get("name", "<tileset>")
    out = []

    if ts.get("version") != limits.get("tileset_format_version", 1):
        out.append(Finding(
            "TILESET_VERSION", "error", where, None,
            f"tileset version is {ts.get('version')!r}; this engine revision "
            f"implements version {limits.get('tileset_format_version', 1)}"))

    # ---- palettes ------------------------------------------------------
    palettes = ts.get("palettes") or []
    if len(palettes) != PALETTE_COUNT:
        out.append(Finding("PALETTE_COUNT", "error", where, None,
                           f"{len(palettes)} palettes, the hardware has "
                           f"exactly {PALETTE_COUNT} background palettes"))
    backdrop = None
    for i, pal in enumerate(palettes):
        colours = pal.get("colours") or []
        if len(colours) != PALETTE_SIZE:
            out.append(Finding(
                "PALETTE_SIZE", "error", where, None,
                f"palette {i} ({pal.get('name')!r}) has {len(colours)} "
                f"colours, expected {PALETTE_SIZE}"))
            continue
        for j, c in enumerate(colours):
            try:
                value = int(str(c), 16)
            except ValueError:
                out.append(Finding(
                    "PALETTE_COLOUR", "error", where, None,
                    f"palette {i} colour {j} is {c!r}, expected a hex NES "
                    f"colour index"))
                continue
            if not 0 <= value <= MAX_NES_COLOUR:
                out.append(Finding(
                    "PALETTE_COLOUR", "error", where, None,
                    f"palette {i} colour {j} is ${value:02X}; the NES "
                    f"background palette only has "
                    f"$00-${MAX_NES_COLOUR:02X}"))
        # ---- THE UNIVERSAL COLOUR ----
        # Real hardware has ONE backdrop shared by every background palette.
        # Four different entry-0 values render as four copies of whichever was
        # written last, so the pipeline refuses them.
        if backdrop is None:
            backdrop = str(colours[0]).upper()
        elif str(colours[0]).upper() != backdrop:
            out.append(Finding(
                "UNIVERSAL_COLOUR", "error", where, None,
                f"palette {i} entry 0 is {colours[0]!r} but palette 0 entry 0 "
                f"is {backdrop!r}. Entry 0 is the UNIVERSAL BACKDROP and the "
                f"hardware has only one of it: all four palettes must agree",
                {"palette": i, "got": colours[0], "expected": backdrop}))

    # ---- tiles ---------------------------------------------------------
    tile_names = ts.get("tiles") or []
    cap = limits.get("max_tiles_per_tileset", 256)
    if not tile_names:
        out.append(Finding("NO_TILES", "error", where, None, "no tiles listed"))
    if len(tile_names) > cap:
        out.append(Finding(
            "TILE_CAPACITY", "error", where, None,
            f"{len(tile_names)} tiles listed, the pattern table holds at most "
            f"{cap}. Remove {len(tile_names) - cap}",
            {"count": len(tile_names), "cap": cap}))
    dupes = sorted({n for n in tile_names if tile_names.count(n) > 1})
    if dupes:
        out.append(Finding("TILE_DUPLICATE", "error", where, None,
                           f"tile listed more than once: {', '.join(dupes)}",
                           {"tiles": dupes}))
    missing = [n for n in tile_names if n not in tiles]
    if missing:
        out.append(Finding(
            "TILE_NOT_DRAWN", "error", where, None,
            f"tile(s) listed but not defined in "
            f"{ts.get('tile_sheet')!r}: {', '.join(missing)}",
            {"tiles": missing}))

    # Animation replacements are deliberately unlisted: listing one would
    # consume an index and shift every tile above it.
    anim = set()
    for frame in ((ts.get("animation") or {}).get("frames") or []):
        if isinstance(frame, dict):
            anim.update(v for k, v in frame.items() if not k.startswith("$"))
    unlisted = sorted(n for n in tiles
                      if n not in tile_names and n not in anim)
    if unlisted:
        out.append(Finding(
            "TILE_DRAWN_NOT_LISTED", "warning", where, None,
            f"{len(unlisted)} tile(s) drawn but not listed, so not in the ROM "
            f"and invisible on screen: {', '.join(unlisted)}",
            {"tiles": unlisted}))

    # ---- metatiles -----------------------------------------------------
    metatiles = ts.get("metatiles") or []
    mcap = limits.get("max_metatiles_per_tileset", 256)
    if not metatiles:
        out.append(Finding("NO_METATILES", "error", where, None,
                           "no metatiles defined"))
    if len(metatiles) > mcap:
        out.append(Finding(
            "METATILE_CAPACITY", "error", where, None,
            f"{len(metatiles)} metatiles, the map format indexes at most "
            f"{mcap}. Remove {len(metatiles) - mcap}",
            {"count": len(metatiles), "cap": mcap}))
    seen = set()
    listed = set(tile_names)
    for i, mt in enumerate(metatiles):
        name = mt.get("name")
        if not name:
            out.append(Finding("METATILE_NAME", "error", where, None,
                               f"metatile {i} has no name"))
            continue
        if name in seen:
            out.append(Finding("METATILE_DUPLICATE", "error", where, None,
                               f"duplicate metatile {name!r}"))
        seen.add(name)
        quad = mt.get("tiles") or []
        if len(quad) != 4:
            out.append(Finding(
                "METATILE_QUADRANTS", "error", where, None,
                f"metatile {name!r} lists {len(quad)} tiles, expected 4 "
                f"(top-left, top-right, bottom-left, bottom-right)"))
        for q, t in enumerate(quad):
            if t not in listed:
                out.append(Finding(
                    "METATILE_DANGLING_TILE", "error", where, None,
                    f"metatile {name!r} quadrant "
                    f"{('tl', 'tr', 'bl', 'br')[q] if q < 4 else q} references "
                    f"tile {t!r}, which the tileset does not list",
                    {"metatile": name, "tile": t, "quadrant": q}))
        pal = mt.get("palette")
        if not isinstance(pal, int) or not 0 <= pal < PALETTE_COUNT:
            out.append(Finding(
                "METATILE_PALETTE", "error", where, None,
                f"metatile {name!r} palette is {pal!r}, expected "
                f"0-{PALETTE_COUNT - 1}"))
        terrain = TERRAIN_ALIASES.get(mt.get("terrain"), mt.get("terrain"))
        if terrain not in TERRAIN:
            out.append(Finding(
                "METATILE_TERRAIN", "error", where, None,
                f"metatile {name!r} terrain is {mt.get('terrain')!r}; "
                f"supported: "
                f"{', '.join(sorted(set(TERRAIN) | set(TERRAIN_ALIASES)))}",
                {"metatile": name, "terrain": mt.get("terrain")}))
        if mt.get("collision") not in COLLISION:
            out.append(Finding(
                "METATILE_COLLISION", "error", where, None,
                f"metatile {name!r} collision is {mt.get('collision')!r}; "
                f"supported: {', '.join(sorted(COLLISION))}",
                {"metatile": name, "collision": mt.get("collision")}))
    return out


def check_map_ids(maps: list) -> list:
    """Dense from zero, which the engine requires so the table can be indexed."""
    out, seen = [], {}
    for m in maps:
        mid, name = m.get("id"), m.get("name", m.get("_name"))
        if not isinstance(mid, int) or mid < 0:
            out.append(Finding("MAP_ID", "error", name, None,
                               f"id is {mid!r}, expected a non-negative "
                               f"integer"))
            continue
        if mid in seen:
            out.append(Finding("MAP_ID_DUPLICATE", "error", name, None,
                               f"id {mid} is also used by {seen[mid]!r}"))
        seen[mid] = name
    ids = sorted(k for k in seen)
    for expected, mid in enumerate(ids):
        if mid != expected:
            out.append(Finding(
                "MAP_ID_SPARSE", "error", seen[mid], None,
                f"map ids must be dense from 0 so the map table can be "
                f"indexed by id; expected {expected}, found {mid}",
                {"expected": expected, "found": mid}))
            break
    return out


# ----------------------------------------------------------- the whole set -

def validate_set(maps: list, ts: dict, limits: dict,
                 bank_bytes: int = 8192, full: bool = True,
                 tiles: dict = None) -> dict:
    """Every check over a whole resource tree. Reports; never raises.

    `full=True` also runs the MAP-1 additions -- declared-route analysis and
    period landmark comparison -- so one call is the whole gate and callers
    cannot forget half of it. Four call sites had to remember to append the
    landmark check by hand under MAP-0, and one of them did not.

    `tiles` is the parsed tile sheet. When it is supplied the TILESET itself is
    validated too -- palettes, the universal backdrop, tile and metatile
    capacity, dangling quadrant references. MAP-2 supplies it from every write
    path; it is optional only so a caller holding maps and no artwork can still
    check the maps.
    """
    findings, grids = [], {}
    by_name = {m.get("name", m.get("_name")): m for m in maps}

    if tiles is not None:
        findings += check_tileset(ts, tiles, limits)
    findings += check_map_ids(maps)
    for m in maps:
        name = m.get("name", m.get("_name"))
        findings += check_dimensions(m, limits)
        grid, gf = check_grid(m, ts)
        grids[name] = grid
        findings += gf
        findings += check_tileset_and_palette(m, ts, limits)
        findings += check_spawn(m, ts, grid)
        findings += check_init_view(m, limits)
        findings += check_npcs(m, ts, grid, limits)
        findings += check_per_map_budget(m, limits)
    for m in maps:
        findings += check_transitions(m, ts, by_name, grids, limits)
    findings += check_bank(maps, limits, bank_bytes)

    if full:
        # ROUTES REPLACE MAP-0's `check_reachability` RATHER THAN JOINING IT.
        # Running both would report a deliberately gated exit twice, once as
        # the design statement it is and once as the broken route D3 says it
        # is not. `nesmap.routes` subsumes the old check: with no declared
        # routes it applies the same rule, widened to entrances.
        from . import periods, routes as routemod
        findings += routemod.check_set(maps, ts, grids)
        for _place, group in sorted(periods.period_sets(maps).items()):
            findings += periods.check_landmarks(group, grids, ts)

    errors = [f for f in findings if f.severity == "error"]
    return {
        "findings": findings,
        "errors": errors,
        "warnings": [f for f in findings if f.severity == "warning"],
        "infos": [f for f in findings if f.severity == "info"],
        "ok": not errors,
        "grids": grids,
        "ledger": capacity.bank_ledger(maps, bank_bytes,
                                       limits["max_map_encoded_bytes"]),
    }


def format_report(result: dict, show_info: bool = False) -> str:
    led = result["ledger"]
    if result["ok"]:
        head = (f"VALID: {len(led['maps'])} maps, {led['used']} of "
                f"{led['bank_bytes']} bank bytes, {led['free']} free")
        extra = [f"  {f}" for f in result["warnings"]]
        if show_info:
            extra += [f"  {f}" for f in result["infos"]]
        return "\n".join([head] + extra)
    lines = [f"REFUSED: {len(result['errors'])} error(s), "
             f"{len(result['warnings'])} warning(s)"]
    lines += [f"  {f}" for f in result["findings"]
              if show_info or f.severity != "info"]
    return "\n".join(lines)
