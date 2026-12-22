"""Plain-language presentation of findings. PRESENTATION ONLY.

WHAT THIS MODULE MAY NOT DO, stated first because it is the whole constraint:

  * It does not validate. `nesmap.validate`, `nesmap.routes` and
    `nesmap.safety` remain the authority, and nothing here changes a severity,
    adds a finding, removes one, or affects whether a save is refused.
  * **It never infers a cause from a message string.** Every association it
    draws is drawn from STRUCTURED CONTEXT -- a finding's `detail`, the
    authored map, the tileset -- so a reworded message cannot silently change
    what Studio groups or claims. The one thing it reads a string for is
    displaying it verbatim under Technical details.
  * It knows nothing about any particular game's places, art or story. Names,
    periods, terrain and route endpoints are looked up from the project it is
    handed. There is no fixture in here.

WHAT IT IS FOR. A finding says `[ERROR ROUTE_START_BLOCKED] watermill_i cell
(3,12): route 0 starts at spawn (3,12), which is not walkable terrain`. That is
correct, precise, and no use to a first-time designer: it does not say what
went wrong in their terms, what it costs them, or what to do. This module adds
a headline, a consequence and a repair THE CURRENT INTERFACE SUPPORTS, and
keeps the original intact beside it.

VOCABULARY. The engine's words and the designer's words are not the same, and
both are needed -- one to act on, one to look up:

    metatile        -> map tile (16x16)
    spawn           -> starting position
    open collision  -> walkable
    background CHR  -> graphics memory
    RESMAP bank     -> map storage

The plain word leads; the technical word is kept in `terms` and in the
technical block so a search for either finds the issue.
"""

from __future__ import annotations

from . import periods, validate

#: What the designer can actually do about a problem, from this interface.
#: A repair this build does not support must not be suggested, so each entry
#: names a control that exists.
PAINT = "Paint this square with a walkable tile such as path or grass."
ARTWORK = "Open Artwork… and correct it there."
NOT_REPAIRABLE_HERE = ("This cannot be repaired from Studio in this build. "
                       "Save a Draft to keep your work and report it.")

#: Where an issue lives. Decides whether \"Show on map\" means anything.
#: A project-wide problem has no cell, and inventing one would be a lie.
CELL, MAP, SET, PROJECT = "cell", "map", "set", "project"

ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII",
         8: "VIII", 9: "IX", 10: "X"}


def display_name(authored: dict) -> str:
    """A map's name as a designer would say it.

    From the authored `place` when there is one -- `watermill_village` reads as
    `Watermill Village` -- and the map's own name otherwise. Nothing is
    hard-coded; a project with no places still gets a usable name.
    """
    place = periods.place_of(authored)
    if place:
        return " ".join(w.capitalize() for w in str(place).split("_"))
    return str(authored.get("name") or "this map")


def period_label(authored: dict) -> str:
    """`Period II`, or an empty string when the map is not part of a set."""
    n = periods.period_of(authored)
    if n is None:
        return ""
    return f"Period {ROMAN.get(n, n)}"


def where_text(authored, cell) -> str:
    """`Watermill Village · Period I · (3,12)` -- as much of it as is true."""
    bits = [display_name(authored)] if authored else []
    if authored:
        p = period_label(authored)
        if p:
            bits.append(p)
    if cell is not None:
        bits.append(f"({cell[0]},{cell[1]})")
    return " · ".join(bits)


# ------------------------------------------------------------ the project --

class Project:
    """Everything the catalog may look something up in.

    Built from the authored set and the tileset the session already holds, so
    presentation never re-reads a file and never disagrees with the session
    about what is being edited.
    """

    def __init__(self, maps, tileset):
        self.maps = {m.get("name"): m for m in (maps or [])}
        self.tileset = tileset or {}
        self.metatiles = {mt.get("name"): mt
                          for mt in (self.tileset.get("metatiles") or [])}

    def authored(self, map_name):
        return self.maps.get(map_name)

    def metatile_at(self, map_name, cell):
        """The map tile at a cell, or None when it cannot be resolved."""
        m = self.authored(map_name)
        if not m or cell is None:
            return None
        x, y = cell
        rows = m.get("rows") or []
        if not (0 <= y < len(rows)) or not (0 <= x < len(rows[y])):
            return None
        return self.metatiles.get((m.get("legend") or {}).get(rows[y][x]))

    def legend_char_at(self, map_name, cell):
        m = self.authored(map_name)
        if not m or cell is None:
            return None
        x, y = cell
        rows = m.get("rows") or []
        if not (0 <= y < len(rows)) or not (0 <= x < len(rows[y])):
            return None
        return rows[y][x]

    def walkable(self, map_name, cell):
        """Tri-state: True, False, or None when it could not be determined.

        None matters. Reporting \"not walkable\" for a cell whose metatile could
        not be resolved would be a claim this module has no basis for.
        """
        mt = self.metatile_at(map_name, cell)
        if mt is None:
            return None
        try:
            return validate.collision_of(mt) in validate.WALKABLE
        except KeyError:
            return None

    def npc_at(self, map_name, cell):
        m = self.authored(map_name)
        if not m or cell is None:
            return None
        for n in m.get("npcs") or []:
            at = n.get("at")
            if at and list(at) == list(cell):
                return n
        return None

    def landmarks_at(self, map_name, cell):
        m = self.authored(map_name)
        if not m or cell is None:
            return []
        return sorted(k for k, v in periods.landmarks(m).items()
                      if list(v) == list(cell))


# ------------------------------------------------------------- the context --

def build_context(finding: dict, project: Project) -> dict:
    """Everything a catalog entry may interpolate, all of it looked up.

    Keys a caller can rely on: `map`, `map_display`, `period`, `cell`,
    `cell_text`, `terrain`, `walkable`, `legend_char`, `npc`, `landmarks`, plus
    whatever the finding's own `detail` carried. `detail` wins on a clash,
    because it is the validator's own structured answer.
    """
    name = finding.get("map")
    cell = finding.get("cell")
    authored = project.authored(name)
    mt = project.metatile_at(name, cell)
    ctx = {
        "code": finding.get("code"),
        "severity": finding.get("severity"),
        "map": name,
        "map_display": display_name(authored) if authored else (name or "the project"),
        "period": period_label(authored) if authored else "",
        "cell": list(cell) if cell else None,
        "cell_text": f"({cell[0]},{cell[1]})" if cell else "",
        "terrain": mt.get("name") if mt else None,
        "collision": mt.get("collision") if mt else None,
        "walkable": project.walkable(name, cell),
        "legend_char": project.legend_char_at(name, cell),
        "npc": (project.npc_at(name, cell) or {}).get("name"),
        "landmarks": project.landmarks_at(name, cell),
    }
    ctx.update(finding.get("detail") or {})
    return ctx


def _terrain_phrase(ctx) -> str:
    """`stone_wall, which is not walkable` -- or honest silence."""
    t = ctx.get("terrain")
    if not t:
        return "this square"
    if ctx.get("walkable") is True:
        return f"{t} (walkable)"
    if ctx.get("walkable") is False:
        return f"{t} (not walkable)"
    return str(t)


def _who(ctx) -> str:
    n = ctx.get("npc") or ctx.get("name")
    return str(n).replace("_", " ").title() if n else "This character"


def _route_text(ctx) -> str:
    """The route as endpoints, in words, from its structured identity."""
    a = ctx.get("start_label") or _endpoint(ctx.get("from"))
    b = ctx.get("goal_label") or _endpoint(ctx.get("to"))
    if a and b:
        return f"from {_endpoint(a)} to {_endpoint(b)}"
    if b:
        return f"to {_endpoint(b)}"
    return "this route"


def _endpoint(label) -> str:
    if not label:
        return ""
    s = str(label)
    if s.startswith("landmark:"):
        return s[len("landmark:"):].replace("_", " ")
    if s == "spawn":
        return "the starting position"
    return s.replace("_", " ")


def _plain(name) -> str:
    """`west_approach` as `west approach`. Names are the author's, not ours."""
    return str(name).replace("_", " ") if name else ""


def _drift_text(ctx) -> str:
    """Which periods differ, from the finding's own structured classes."""
    classes = ctx.get("classes") or {}
    if not classes:
        return "The same named square differs between periods."
    bits = []
    for cls, names in sorted(classes.items()):
        word = "walkable" if cls == "open" else cls
        bits.append(f"{word} in {', '.join(names)}")
    return "It is " + "; ".join(bits) + "."


def _amounts(ctx) -> str:
    """`624 of 2048, which is 31 over` -- actual usage, limit and excess."""
    used, cap = ctx.get("used"), ctx.get("cap", ctx.get("limit"))
    if used is None or cap is None:
        return ""
    over = used - cap
    out = f"Using {used} of {cap}"
    if over > 0:
        out += f" — {over} over the limit"
    return out + "."


# ================================================================ catalog ===
#
# One entry per code Studio can surface. `headline`, `consequence` and `repair`
# are plain strings or callables taking the context. `topic` names a guide page
# and `scope` decides what \"Show on map\" can honestly offer.

def _E(headline, consequence, repair, topic, scope=CELL, terms=()):
    return {"headline": headline, "consequence": consequence, "repair": repair,
            "topic": topic, "scope": scope, "terms": tuple(terms)}


CATALOG = {

    # ---------------------------------------------------- the player ----
    "BLOCKED_SPAWN": _E(
        "The starting position is blocked",
        lambda c: (f"The player appears here when the map opens and cannot "
                   f"move: this square is {_terrain_phrase(c)}."),
        "Paint this square with a walkable tile such as path or grass, or "
        "press S for Set Starting Position and move the start somewhere the "
        "player can stand.",
        "spawn", CELL, ("spawn", "collision", "metatile", "start")),
    "SPAWN_MISSING": _E(
        "This map has no starting position yet",
        "The engine would not know where to put the player, so this cannot "
        "be exported as playable. It saves as a project perfectly well.",
        "Press S for Set Starting Position and click a walkable square. "
        "Nothing is chosen for you -- an unassigned start stays unassigned "
        "until you place it.",
        "spawn", MAP, ("spawn", "start", "starting position")),
    "SPAWN_OUTSIDE": _E(
        "The starting position is off the map",
        lambda c: f"{c['cell_text']} is outside this map's edges.",
        "Press S for Set Starting Position and click a square inside the map.",
        "spawn", CELL, ("spawn", "start", "starting position")),
    "ROUTE_START_UNASSIGNED": _E(
        "A required path starts where the player would, and there is no "
        "starting position yet",
        "This path cannot be checked until the player has somewhere to start "
        "from. The path itself is fine.",
        "Press S for Set Starting Position and click a walkable square; the "
        "path is re-checked as soon as you do.",
        "spawn", MAP, ("spawn", "start", "route", "starting position")),
    "SPAWN_SHAPE": _E(
        "The starting position is not a pair of coordinates",
        "The engine cannot read it.", NOT_REPAIRABLE_HERE,
        "collision", MAP, ("spawn",)),

    # ------------------------------------------------------- the routes ----
    "ROUTE_START_BLOCKED": _E(
        "A required path cannot start",
        lambda c: (f"The path {_route_text(c)} begins on a square the player "
                   f"cannot stand on."),
        PAINT, "routes", CELL,
        ("route", "reachability", "collision")),
    "ROUTE_UNREACHABLE": _E(
        lambda c: ("A required path cannot be walked"
                   if c.get("requirement") == "required"
                   else "A path cannot be walked"),
        lambda c: (f"The path {_route_text(c)} cannot be walked. "
                   + (f"{c['reachable_cells']} squares can be reached from "
                      f"that start; the destination is not one of them."
                      if c.get("reachable_cells") is not None else
                      "The destination cannot be reached from that start.")),
        lambda c: ("The destination square itself is not walkable — paint it "
                   "with path or grass." if c.get("goal_blocked")
                   else "Something between the two ends blocks the way. Turn "
                        "on the collision overlay to see what, and paint a "
                        "walkable route through."),
        "routes", CELL, ("route", "reachability")),
    "ROUTE_OPTIONAL": _E(
        "An optional path cannot be walked",
        lambda c: (f"The path {_route_text(c)} cannot be walked. It was "
                   f"declared optional, so this does not stop a save."),
        "Nothing has to be done. Paint a walkable route if it was meant to "
        "work.", "routes", CELL, ("route", "optional")),
    "GATE_OPEN": _E(
        "A path that should be closed is open",
        lambda c: (f"The path {_route_text(c)} is walkable, but it was "
                   f"declared as gated — shut until something in the story "
                   f"opens it. This does not stop a save."),
        "Paint the gate square with something not walkable if it was meant to "
        "be shut.", "routes", CELL, ("gate", "route")),
    "ROUTE_DECLARATION": _E(
        "A declared path does not make sense",
        lambda c: "Studio could not read one of this map's declared paths.",
        "The route declaration has to be corrected in the map file; Studio "
        "cannot edit declarations in this build.",
        "routes", MAP, ("route", "declaration")),

    # ------------------------------------------------------ the characters --
    "NPC_IN_TERRAIN": _E(
        lambda c: f"{_who(c)} cannot stand here",
        lambda c: (f"{_who(c)} is standing on {_terrain_phrase(c)}, so the "
                   f"character would be stuck inside it."),
        lambda c: (f"Either paint the highlighted square with grass, path or "
                   f"another walkable tile, or press 0 and move "
                   f"{_who(c).split()[0]} somewhere walkable."),
        "characters", CELL, ("NPC", "collision")),
    "NPC_OUTSIDE": _E(
        lambda c: f"{_who(c)} is off the map",
        lambda c: f"{c['cell_text']} is outside this map's edges.",
        "Press 0, pick the character from the Characters panel -- an "
        "off-the-map one is reachable from the list -- and click a square "
        "inside the map.", "characters", CELL, ("NPC",)),
    "NPC_STACKED": _E(
        "Two characters are on the same square",
        "Only one of them would be visible.",
        "Press 0, pick the character from the Characters panel -- an "
        "off-the-map one is reachable from the list -- and click a square "
        "inside the map.", "characters", CELL, ("NPC",)),
    "NPC_ON_PROTECTED": _E(
        lambda c: f"{_who(c)} is standing on a square that must stay clear",
        "A character here would block something the player needs.",
        "Press 0 and move them, or paint the surrounding terrain so the way "
        "round is open.", "characters", CELL, ("NPC",)),
    "NPC_AT": _E("A character has no position", "The engine cannot place it.",
                 "Press 0, find it in the Characters panel, and click a square "
                 "to give it one.", "characters", MAP, ("NPC",)),
    "NPC_FACING": _E("A character faces an unknown direction",
                     "The engine only knows up, down, left and right.",
                     "Press 0, select it, and choose a facing in the "
                     "Characters panel.", "characters", CELL, ("NPC",)),
    "NPC_BEHAVIOUR": _E("A character has an unknown behaviour",
                        "The engine does not know what it should do.",
                        "Press 0, select it, and choose a behaviour in the "
                        "Characters panel.", "characters", CELL, ("NPC",)),

    # ------------------------------------------------------ the doorways ---
    "MISSING_DESTINATION": _E(
        "A doorway leads nowhere",
        lambda c: ("This square sends the player to a map that is not in the "
                   "project."),
        "The destination has to be corrected in the map file; Studio cannot "
        "edit doorways in this build.", "doorways", CELL,
        ("transition", "destination")),
    "TRANSITION_ENTER_BLOCKED": _E(
        "A doorway arrives on a blocked square",
        lambda c: ("A player coming through would land on a square they "
                   "cannot stand on."),
        PAINT, "doorways", CELL, ("transition", "entrance", "collision")),
    "TRANSITION_UNREACHABLE_TRIGGER": _E(
        "A doorway cannot be walked to",
        "The player cannot reach the square that triggers it.",
        "Turn on the collision overlay and paint a walkable route to it.",
        "doorways", CELL, ("transition", "reachability")),
    "TRANSITION_AT_OUTSIDE": _E(
        "A doorway is off the map", "Its trigger square is outside the edges.",
        NOT_REPAIRABLE_HERE, "doorways", CELL, ("transition",)),
    "TRANSITION_ENTER_OUTSIDE": _E(
        "A doorway arrives off the map",
        "A player coming through would land outside the edges.",
        NOT_REPAIRABLE_HERE, "doorways", CELL, ("transition", "entrance")),
    "TRANSITION_DUPLICATE": _E(
        "Two doorways share a square", "Only one of them would ever fire.",
        NOT_REPAIRABLE_HERE, "doorways", CELL, ("transition",)),
    "TRANSITION_AT": _E("A doorway has no trigger square",
                        "The engine cannot place it.", NOT_REPAIRABLE_HERE,
                        "doorways", MAP, ("transition",)),
    "TRANSITION_ENTER": _E("A doorway has no arrival square",
                           "The engine cannot place the player.",
                           NOT_REPAIRABLE_HERE, "doorways", MAP,
                           ("transition",)),
    "TRANSITION_FACING": _E("A doorway faces an unknown direction",
                            "The engine only knows four facings.",
                            NOT_REPAIRABLE_HERE, "doorways", CELL,
                            ("transition",)),
    "TRANSITION_COUNT": _E(
        "This map has too many doorways",
        lambda c: _amounts(c) or "More than the engine allows.",
        "Remove a doorway in the map file; Studio cannot in this build.",
        "doorways", MAP, ("transition",)),

    # -------------------------------------------------------- the screen ---
    "INIT_VIEW_ODD": _E(
        "The NES screen starts on an odd square",
        "The colour grid is anchored to whole pairs of squares, so an odd "
        "start shifts every colour by half a square.",
        "Shift-drag the dashed NES screen outline; Studio snaps it to an even "
        "square for you.", "screen", CELL, ("init_view", "attribute")),
    "INIT_VIEW_OUTSIDE": _E(
        "The NES screen falls off the map",
        "Part of the first screen the player sees is outside the map.",
        "Shift-drag the dashed NES screen outline back inside.",
        "screen", CELL, ("init_view",)),
    "INIT_VIEW": _E("The NES screen position cannot be read",
                    "The engine cannot work out the first screen.",
                    NOT_REPAIRABLE_HERE, "screen", MAP, ("init_view",)),
    "BELOW_VIEWPORT": _E(
        "This map is smaller than one screen",
        lambda c: _amounts(c) or "The engine draws a whole screen at once.",
        "A map this small cannot be made larger from Studio in this build.",
        "screen", MAP, ("viewport", "dimension")),

    # ------------------------------------------------------- the map file --
    "INVALID_METATILE": _E(
        "This map uses a map tile the artwork does not have",
        lambda c: (f"The letter {c.get('legend_char')!r} points at "
                   f"{c.get('metatile')!r}, which this project's artwork does "
                   "not define."
                   if c.get("legend_char") else
                   "A square points at artwork this project does not define."),
        "Open Artwork… and add that map tile, or repaint the squares that use "
        "it.", "artwork", CELL, ("metatile", "legend")),
    "LEGEND_KEY": _E("A legend entry is not a single letter",
                     "The engine reads one letter per square.",
                     NOT_REPAIRABLE_HERE, "artwork", MAP, ("legend",)),
    "ROW_WIDTH": _E("A row is the wrong length",
                    "Every row has to be as wide as the map.",
                    NOT_REPAIRABLE_HERE, "mapfile", CELL, ("rows",)),
    "ROW_COUNT": _E("This map has the wrong number of rows",
                    "The row count has to match the map's height.",
                    NOT_REPAIRABLE_HERE, "mapfile", MAP, ("rows",)),
    "DIMENSION": _E("This map's size cannot be read", "The engine needs both "
                    "a width and a height.", NOT_REPAIRABLE_HERE,
                    "mapfile", MAP, ("dimension",)),
    "OVERSIZED_MAP": _E(
        "This map is larger than the engine allows",
        lambda c: _amounts(c) or "It exceeds the engine's maximum size.",
        "A map cannot be resized from Studio in this build.",
        "capacity", MAP, ("dimension",)),
    "ABOVE_ENGINE_LIMIT": _E(
        "This map is over an engine limit",
        lambda c: _amounts(c) or "It exceeds what the engine allows.",
        NOT_REPAIRABLE_HERE, "capacity", MAP, ()),
    "MAP_ID": _E("This map's id cannot be read",
                 "The engine indexes maps by a number.", NOT_REPAIRABLE_HERE,
                 "mapfile", MAP, ("id",)),
    "MAP_ID_DUPLICATE": _E("Two maps share an id",
                           "The engine would only reach one of them.",
                           NOT_REPAIRABLE_HERE, "mapfile", SET, ("id",)),
    "MAP_ID_SPARSE": _E("The map ids have a gap",
                        "The engine's map table has to be dense from zero.",
                        NOT_REPAIRABLE_HERE, "mapfile", SET, ("id",)),

    # -------------------------------------------------------- the artwork --
    "METATILE_QUADRANTS": _E(
        "A map tile is not built from four pieces",
        "Each 16×16 map tile is four 8×8 tiles.",
        "Open Artwork… and set all four quadrants.", "artwork", PROJECT,
        ("metatile", "quadrant")),
    "METATILE_DANGLING_TILE": _E(
        "A map tile points at artwork that does not exist",
        "One of its four pieces names a tile the sheet does not draw.",
        ARTWORK, "artwork", PROJECT, ("metatile", "tile")),
    "METATILE_PALETTE": _E(
        "A map tile has an invalid colour set",
        "The NES has four background colour sets, numbered 0 to 3.",
        "Open Artwork… and choose a palette between 0 and 3.", "artwork",
        PROJECT, ("metatile", "palette")),
    "METATILE_COLLISION": _E(
        "A map tile has an unknown walkability",
        "The engine knows walkable, solid and water.",
        "Open Artwork… and choose a collision class.", "artwork", PROJECT,
        ("metatile", "collision")),
    "METATILE_TERRAIN": _E(
        "A map tile has an unknown terrain",
        "The engine's terrain list does not include it.",
        "Open Artwork… and choose a terrain.", "artwork", PROJECT,
        ("metatile", "terrain")),
    "METATILE_DUPLICATE": _E("Two map tiles have the same name",
                             "The engine would only find one of them.",
                             "Open Artwork… and rename one.", "artwork",
                             PROJECT, ("metatile",)),
    "METATILE_NAME": _E("A map tile has no usable name",
                        "Studio and the engine both refer to it by name.",
                        ARTWORK, "artwork", PROJECT, ("metatile",)),
    "NO_METATILES": _E("This project has no map tiles",
                       "There is nothing to paint with.",
                       "Open Artwork… and add one.", "artwork", PROJECT,
                       ("metatile",)),
    "NO_TILES": _E("This project has no artwork",
                   "There is nothing to draw with.",
                   "Open Artwork… and add a tile.", "artwork", PROJECT,
                   ("tile",)),
    "TILE_NOT_DRAWN": _E(
        "A tile is listed but never drawn",
        "The artwork sheet has no pixels for it, so the engine would draw "
        "nothing.",
        "Open Artwork…, select that tile and paint it.", "artwork", PROJECT,
        ("tile", "sheet")),
    "TILE_DRAWN_NOT_LISTED": _E(
        "A tile is drawn but not used",
        "It has pixels but nothing refers to it. This does not stop a save; "
        "it simply takes no space in the cartridge.",
        "Nothing has to be done.", "artwork", PROJECT, ("tile", "sheet")),
    "TILE_DUPLICATE": _E("Two tiles have the same name",
                         "The engine would only find one of them.",
                         "Open Artwork… and rename one.", "artwork", PROJECT,
                         ("tile",)),
    "PALETTE": _E("A colour set cannot be read",
                  "The engine needs four colours per set.", ARTWORK,
                  "artwork", PROJECT, ("palette",)),
    "PALETTE_COUNT": _E(
        "The wrong number of colour sets",
        "The NES background has exactly four.", ARTWORK, "artwork", PROJECT,
        ("palette",)),
    "PALETTE_SIZE": _E("A colour set is the wrong size",
                       "Each set holds exactly four colours.", ARTWORK,
                       "artwork", PROJECT, ("palette",)),
    "PALETTE_COLOUR": _E(
        "A colour is not an NES colour",
        "The NES has 64 colours, $00 to $3F.",
        "Open Artwork… and enter a value between 00 and 3F.", "artwork",
        PROJECT, ("palette", "colour")),
    "UNIVERSAL_COLOUR": _E(
        "The four colour sets disagree about the backdrop",
        "The NES shares the first colour across all four background sets, so "
        "they have to hold the same one.",
        "Open Artwork… and set the first colour; Studio applies it to all "
        "four at once.", "artwork", PROJECT, ("palette", "backdrop")),
    "TILESET_MISMATCH": _E(
        "This map was drawn with different artwork",
        "The map names a tileset the project does not have.",
        NOT_REPAIRABLE_HERE, "artwork", MAP, ("tileset",)),
    "TILESET_VERSION": _E("The artwork format is not one this build reads",
                          "Studio cannot be sure it would read it correctly.",
                          NOT_REPAIRABLE_HERE, "artwork", PROJECT,
                          ("tileset", "version")),

    # ------------------------------------------------------- the capacity --
    "TILE_CAPACITY": _E(
        "Too many tiles for graphics memory",
        lambda c: ((_amounts(c) + " ") if _amounts(c) else "")
                  + "The background pattern table holds 256, but the game's "
                    "font occupies everything from tile 128 up.",
        "Open Artwork… and remove tiles, or share artwork between map tiles "
        "instead of duplicating it.", "capacity", PROJECT,
        ("tile", "CHR", "pattern table", "graphics memory")),
    "METATILE_CAPACITY": _E(
        "Too many map tiles",
        lambda c: ((_amounts(c) + " ") if _amounts(c) else "")
                  + "A square stores its map tile as one byte.",
        "Open Artwork… and remove map tiles you are not using.", "capacity",
        PROJECT, ("metatile", "graphics memory")),
    "BANK_OVERFLOW": _E(
        "The maps do not fit in map storage",
        lambda c: ((_amounts(c) + " ") if _amounts(c) else "")
                  + "Every map in the project shares one 8,192-byte bank.",
        "Make a map smaller, or remove doorways or characters. The Capacity "
        "panel shows what each map costs.", "capacity", SET,
        ("RESMAP", "bank", "map storage")),

    # ------------------------------------------------------- the periods ---
    "LANDMARK_TERRAIN_DRIFT": _E(
        lambda c: (f"The landmark '{_plain(c.get('landmark'))}' is walkable in "
                   f"some periods and not in others"
                   if c.get("landmark") else
                   "A landmark sits on different terrain in different periods"),
        lambda c: (_drift_text(c) + " That may be deliberate: a square can "
                   "change between periods. It does not stop a save."),
        "Nothing has to be done. Paint the square if the periods were meant "
        "to match.", "periods", CELL, ("landmark", "period", "collision")),
    "LANDMARK_INCOMPLETE": _E(
        lambda c: (f"The landmark '{_plain(c.get('landmark'))}' is missing "
                   f"from some periods"
                   if c.get("landmark") else
                   "A landmark is missing from some periods"),
        lambda c: ((f"It is not declared in "
                    f"{', '.join(c['missing_in'])}. "
                    if c.get("missing_in") else "")
                   + "The periods cannot be compared square for square at that "
                     "landmark. It does not stop a save, and a landmark may "
                     "legitimately belong to one period only."),
        "Nothing has to be done.", "periods", SET, ("landmark", "period")),
    "LANDMARK_OUTSIDE": _E(
        "A landmark is off the map", "Its square is outside the edges.",
        NOT_REPAIRABLE_HERE, "periods", CELL, ("landmark",)),
}

#: Destructive-edit refusals. These arrive from `nesmap.safety` through the
#: save path rather than from the validator, and every one of them means the
#: same thing to a designer: saving would throw authored work away.
DESTRUCTIVE = {
    "SHRINK_DROPS_CELLS": "Making the map smaller would delete painted squares",
    "LEGEND_ENTRY_IN_USE": "A legend letter still in use would be removed",
    "LEGEND_ALIAS_DROPPED": "A spare legend letter would be removed",
    "LEGEND_REMAPPED": "A legend letter would start meaning something else",
    "LEGEND_REVARIANTED": "A legend letter would point at different artwork",
    "MAP_RENAMED": "A map would be renamed",
    "MAP_DELETED": "A map would be deleted",
    "MAP_ID_CHANGED": "A map's id would change",
    "MAP_ORPHANED": "A map would no longer be reachable",
    "TILE_DELISTED": "A tile would stop being used",
    "TILE_ART_DELETED": "A tile's pixels would be deleted",
    "TILE_ORDER_CHANGED": "The tile order would change",
    "TILE_SHEET_REPOINTED": "The artwork sheet would be swapped",
    "METATILE_DELETED": "A map tile would be deleted",
    "METATILE_ORDER_CHANGED": "The map tile order would change",
    "METATILE_COLLISION_CHANGED": "A map tile's walkability would change",
    "METATILE_FIELD_DROPPED": "Part of a map tile's definition would be lost",
    "TILESET_CHANGED": "The artwork would be replaced",
    "TILESET_RENAMED": "The artwork would be renamed",
    "TILESET_FIELD_DROPPED": "Part of the artwork definition would be lost",
    "PALETTES_DROPPED": "Colour sets would be removed",
    "NPCS_DROPPED": "Characters would be removed",
    "TRANSITIONS_DROPPED": "Doorways would be removed",
    "ROUTES_DROPPED": "Declared paths would be removed",
    "LANDMARKS_DROPPED": "Landmarks would be removed",
    "AUTHORED_FIELD_DROPPED": "Something authored would be lost",
    "WHOLESALE_REPLACEMENT": "Almost everything would be replaced at once",
}

for _code, _head in DESTRUCTIVE.items():
    CATALOG.setdefault(_code, _E(
        _head,
        "Saving would throw away work that is in the project now. Studio "
        "refuses this by default.",
        "Undo back to before the change, or confirm it deliberately when "
        "Studio asks.", "saving",
        CELL if _code == "SHRINK_DROPS_CELLS" else PROJECT,
        ("destructive", "safety")))


#: Refusals that come from the editor's own tools rather than from a save --
#: a terrain rule that cannot run, a building that will not fit, a stamp whose
#: artwork is missing. They are refusals in the same sense and are read in the
#: same place, so they are catalogued in the same place.
TOOL_STAGES = {
    "terrain": {
        "headline": "That terrain brush cannot run here",
        "by": "the terrain rules",
        "topic": "terrain"},
    "building": {
        "headline": "That building cannot be placed here",
        "by": "the building placement check",
        "topic": "buildings"},
    "stamp": {
        "headline": "That stamp cannot be placed here",
        "by": "the stamp placement check",
        "topic": "stamps"},
}

#: The save stages, for the refusal panel. Each says what happened to the live
#: export and to the edits, because that is the first thing a designer needs to
#: know and the last thing a stack trace tells them.
SAVE_STAGES = {
    **TOOL_STAGES,
    "validation": {
        "headline": "Save refused — the map has problems to fix first",
        "by": "Studio's own checks",
        "topic": "saving"},
    "compiler": {
        "headline": "Save refused — the engine's compiler rejected the project",
        "by": "the engine's asset compiler",
        "topic": "saving"},
    "destructive": {
        "headline": "Save would delete authored work",
        "by": "the destructive-change check",
        "topic": "saving"},
    "shared": {
        "headline": "Save would reach artwork shared with another project",
        "by": "the shared-resource check",
        "topic": "sharing"},
    "source_drift": {
        "headline": "Save refused — the files changed outside Studio",
        "by": "the external-change check",
        "topic": "saving"},
    "staging": {
        "headline": "Save refused — the staged copy could not be prepared",
        "by": "staging",
        "topic": "saving"},
}

#: What is true of EVERY refusal, and what Studio therefore always says.
REFUSAL_GUARANTEE = (
    "Nothing was written. The last export on disk is exactly as it was, and "
    "your edits are still open — undo and redo still work.")


# ================================================================ present ===

def _call(value, ctx):
    return value(ctx) if callable(value) else value


class Issue:
    """One thing to fix, as a designer would read it.

    `findings` is every underlying finding, verbatim and in full. Nothing is
    summarised away: the validator's own list is recoverable from here, which
    is what makes the presentation safe to change.
    """

    def __init__(self, entry, ctx, findings, project):
        self.entry = entry
        self.ctx = ctx
        self.findings = list(findings)
        self.project = project

    @property
    def code(self):
        return self.ctx.get("code")

    @property
    def severity(self):
        """The most serious severity among the findings in this issue."""
        order = {"error": 3, "warning": 2, "info": 1}
        return max((f.get("severity", "info") for f in self.findings),
                   key=lambda s: order.get(s, 0))

    def as_dict(self) -> dict:
        ctx = self.ctx
        name = ctx.get("map")
        cell = ctx.get("cell")
        authored = self.project.authored(name)
        scope = self.entry["scope"]
        locate = None
        if scope == CELL and cell and authored is None:
            # A set-level finding with a cell -- a drifted landmark -- names
            # the periods that differ in its own structured detail. Showing the
            # minority one is an association the FINDING made, not a guess.
            odd = _odd_period(ctx)
            if odd:
                authored = self.project.authored(odd)
                name = odd
                mt = self.project.metatile_at(odd, cell) or {}
                ctx = dict(ctx, map=odd, terrain=mt.get("name"),
                           collision=mt.get("collision"),
                           walkable=self.project.walkable(odd, cell))
        if scope == CELL and cell and authored:
            locate = {
                "map": name,
                "period": periods.period_of(authored),
                "cell": list(cell),
                "terrain": ctx.get("terrain"),
                "collision": ctx.get("collision"),
                "walkable": ctx.get("walkable"),
                "landmarks": ctx.get("landmarks") or [],
            }
        consequence = _call(self.entry["consequence"], ctx)
        extra = self._absorbed_text()
        if extra:
            consequence = f"{consequence} {extra}"
        return {
            "headline": _call(self.entry["headline"], ctx),
            "where": where_text(authored, cell if scope == CELL else None),
            "consequence": consequence,
            "repair": _call(self.entry["repair"], ctx),
            "severity": self.severity,
            "severity_label": SEVERITY_LABEL[self.severity],
            "blocking": self.severity == "error",
            "topic": self.entry["topic"],
            "scope": scope,
            "terms": list(self.entry["terms"]),
            "action": self._action(scope, locate),
            "locate": locate,
            "checks": len(self.findings),
            "codes": sorted({f.get("code") for f in self.findings}),
            "technical": [dict(f) for f in self.findings],
        }

    #: What to offer INSTEAD of a location, chosen by TOPIC rather than by
    #: scope alone -- "Show Capacity" is a sensible offer for a bank overflow
    #: and a meaningless one for a landmark that is simply not declared.
    ACTIONS = {
        "artwork": ("artwork", "Open Artwork…",
                    "this affects the project's artwork, not one square"),
        "capacity": ("capacity", "Show Capacity",
                     "this is a budget for the project as a whole, so there "
                     "is no single square to show"),
        "periods": ("periods", "Compare periods",
                    "this is about the period set, not one square"),
        "saving": ("guide", "Read about saving",
                   "this is about the save itself, not a square on the map"),
        "sharing": ("guide", "Read about shared artwork",
                    "this is about artwork shared with another project"),
    }

    def _absorbed_text(self) -> str:
        """What the grouped-in findings add, in words.

        Only from their STRUCTURED identity -- a route whose start is this cell
        starts here, a route whose goal is this cell ends here. Counted rather
        than listed, because four route numbers mean nothing to a designer and
        "two paths start here" means exactly the right thing.
        """
        cell = self.ctx.get("cell")
        if not cell:
            return ""
        starts, ends = [], []
        for f in self.findings:
            if f.get("code") not in ("ROUTE_START_BLOCKED", "ROUTE_UNREACHABLE"):
                continue
            d = f.get("detail") or {}
            if d.get("start") and list(d["start"]) == list(cell):
                starts.append(d)
            elif d.get("goal") and list(d["goal"]) == list(cell):
                ends.append(d)
        bits = []
        if starts:
            bits.append(f"{_count(len(starts))} required path"
                        f"{'' if len(starts) == 1 else 's'} start"
                        f"{'s' if len(starts) == 1 else ''} here")
        if ends:
            bits.append(f"{_count(len(ends))} path"
                        f"{'' if len(ends) == 1 else 's'} end"
                        f"{'s' if len(ends) == 1 else ''} here")
        if not bits:
            return ""
        return _sentence_case(" and ".join(bits)) + "."

    def _action(self, scope, locate):
        if locate is not None:
            return None
        kind, label, why = self.ACTIONS.get(
            self.entry["topic"],
            ("guide", "Learn more",
             "there is no single square to show for this one"))
        return {"kind": kind, "label": label, "why": why}


def _odd_period(ctx):
    """The map in the smallest collision class -- the one that differs."""
    classes = ctx.get("classes") or {}
    if len(classes) < 2:
        return None
    smallest = min(classes.items(), key=lambda kv: (len(kv[1]), kv[0]))
    return smallest[1][0] if smallest[1] else None


WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _count(n) -> str:
    return WORDS.get(n, str(n))


def _sentence_case(text) -> str:
    return text[:1].upper() + text[1:] if text else text


#: Text as well as colour, because colour alone is not a label.
SEVERITY_LABEL = {"error": "Must fix", "warning": "Check this",
                  "info": "For information"}


def unknown_entry(code) -> dict:
    """The fallback. An unrecognised code must still read as something.

    It states exactly what is known and claims nothing else -- no invented
    repair, and the original message stays in the technical block rather than
    being promoted into a headline it was not written to be.
    """
    return _E(
        f"Unrecognised problem ({code})",
        "Studio does not have a plain-language explanation for this one. The "
        "exact text from the checker is under Technical details.",
        "If a save is refused by it, save a Draft to keep your work and "
        "report the code above.",
        "troubleshooting", MAP, (str(code),))


def present(findings, maps=None, tileset=None, project=None) -> list:
    """`[Issue]`, one per finding, before grouping. Order is preserved."""
    project = project or Project(maps, tileset)
    out = []
    for f in findings:
        f = dict(f)
        code = f.get("code")
        entry = CATALOG.get(code) or unknown_entry(code)
        out.append(Issue(entry, build_context(f, project), [f], project))
    return out


# ================================================================ grouping ==

def _blocked_cells(issues, project) -> dict:
    """Cells PROVEN not walkable, keyed by `(map, period, x, y)`.

    Proven means a finding said so with structure -- a blocked start, a blocked
    spawn, a blocked arrival -- or the project's own terrain says so. A guess
    is not a proof, and an unproven cell groups nothing.
    """
    blocked = {}
    for iss in issues:
        ctx = iss.ctx
        name, cell = ctx.get("map"), ctx.get("cell")
        if not name or not cell:
            continue
        if ctx.get("code") in ("BLOCKED_SPAWN", "ROUTE_START_BLOCKED",
                              "TRANSITION_ENTER_BLOCKED", "NPC_IN_TERRAIN"):
            if project.walkable(name, cell) is False:
                blocked[_key(project, name, cell)] = True
    return blocked


def _key(project, name, cell):
    authored = project.authored(name)
    return (name, periods.period_of(authored) if authored else None,
            int(cell[0]), int(cell[1]))


def group(issues, project=None) -> list:
    """Merge issues that share a DEMONSTRATED cause. Returns `[Issue]`.

    The only association drawn: a cell proven not walkable in a given map and
    period absorbs the path failures that provably hinge on that same cell --
    a path whose start IS that cell, and a path whose destination IS that cell
    and which the route analysis reports as blocked at the destination.

    What it deliberately does NOT do:

      * It does not group across maps or periods. Two periods may have a
        problem at the same coordinates and they are two problems.
      * It does not group a path failure that merely passes nearby, or one
        whose obstruction was not demonstrated to be this cell. An unrelated
        crossing failure stays its own issue even when its coordinates are
        adjacent.
      * It does not group anything whose structured context is missing. An
        ambiguous finding stays separate, which is the safe direction to err.
      * It never removes a finding. Every one is still inside some issue's
        `technical` list, still in the validator's output, still in the save
        decision.
    """
    project = project or (issues[0].project if issues else Project([], {}))
    blocked = _blocked_cells(issues, project)

    #: The issue that will own each blocked cell: the clearest statement of
    #: the cause available. A blocked starting position beats a path failure.
    PRIMARY = ("BLOCKED_SPAWN", "NPC_IN_TERRAIN", "TRANSITION_ENTER_BLOCKED")
    owners, rest = {}, []
    for iss in issues:
        ctx = iss.ctx
        if ctx.get("code") in PRIMARY and ctx.get("map") and ctx.get("cell"):
            k = _key(project, ctx["map"], ctx["cell"])
            if k in blocked and k not in owners:
                owners[k] = iss
                continue
        rest.append(iss)

    out, absorbed = [], set()
    for iss in issues:
        ctx = iss.ctx
        k = (_key(project, ctx["map"], ctx["cell"])
             if ctx.get("map") and ctx.get("cell") else None)

        if k is not None and owners.get(k) is iss:
            out.append(iss)
            continue
        if iss in absorbed:
            continue

        owner = owners.get(k) if k is not None else None
        if owner is not None and _hinges_on(ctx, k, project):
            owner.findings.extend(iss.findings)
            absorbed.add(iss)
            continue
        out.append(iss)

    # Two issues that both own the same cell cannot happen -- `owners` keeps
    # the first -- but a primary with nothing absorbed is still one issue.
    return out


def _hinges_on(ctx, key, project) -> bool:
    """Does this finding PROVABLY depend on that one blocked cell?"""
    code = ctx.get("code")
    cell = ctx.get("cell")
    if not cell:
        return False
    if code == "ROUTE_START_BLOCKED":
        # Its own structured start is the cell. Unambiguous.
        start = ctx.get("start")
        return bool(start) and list(start) == list(cell)
    if code == "ROUTE_UNREACHABLE":
        # Only when the DESTINATION is this cell and the analysis says the
        # destination itself is blocked. A path that fails somewhere in the
        # middle is a different problem that happens to end here.
        goal = ctx.get("goal")
        if not goal or list(goal) != list(cell):
            return False
        if ctx.get("goal_blocked") is True:
            return True
        # No explicit verdict: fall back to the project's own terrain, which
        # is structure, not a string.
        return project.walkable(ctx.get("map"), goal) is False
    return False
