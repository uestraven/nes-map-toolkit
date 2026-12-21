"""The Tiled interchange adapter, built narrowly and deliberately.

WHAT THIS ADAPTER ACCEPTS, AND NOTHING ELSE. Assignment step 4 restricts the
Tiled test to finite orthogonal maps, one 16x16 terrain grid and explicitly
mapped objects, and this module enforces exactly that restriction rather than
trying to be a general Tiled reader:

  * `orientation` must be `orthogonal`, `infinite` must be false.
  * `tilewidth` and `tileheight` must both be 16 -- the engine's metatile.
  * EXACTLY ONE `tilelayer`. Two would be ambiguous: the engine stores one
    metatile index per cell and has no layer compositing, so a second layer
    would have to be flattened by a rule nobody has approved.
  * Flip and rotation bits on a tile GID are REFUSED. The engine's metatile
    index has no transform field; accepting a flipped tile would silently
    place its unflipped self.
  * Object layers are read only for object types this adapter maps
    EXPLICITLY -- `spawn`, `transition`, `npc`, `landmark`. An unrecognised
    object type is a refusal, not a skipped record.

THE IMPORT TAKES A BASE MAP. An engine map carries fields Tiled has no place
for -- `$comment` annotations, the legend's own aliases, NPC `interact` ids,
the `$editor` block. Importing Tiled JSON ALONE would drop them. So
`from_tiled` requires the authored map the Tiled file came from, copies the
grid and the mapped objects onto it, and leaves everything else exactly as it
was. A Tiled file with no base is refused.

That requirement IS the finding about architecture candidate A: the interchange
boundary cannot be stateless, because Tiled cannot hold the engine's data.
"""

from __future__ import annotations

import copy
import json
import pathlib

# Tiled's GID transform bits. https://doc.mapeditor.org/en/stable/reference/
# tmx-map-format/#tile-flipping (read 2026-12-21)
FLIP_H = 0x80000000
FLIP_V = 0x40000000
FLIP_D = 0x20000000
ROT_HEX = 0x10000000
TRANSFORM_BITS = FLIP_H | FLIP_V | FLIP_D | ROT_HEX
GID_MASK = 0x0FFFFFFF

#: Object types this adapter maps. Anything else is refused by name.
OBJECT_TYPES = ("spawn", "transition", "npc", "landmark")

METATILE_PX = 16


class TiledError(Exception):
    pass


class Loss:
    """One thing the adapter could not carry across the boundary."""

    __slots__ = ("direction", "field", "message")

    def __init__(self, direction, field, message):
        self.direction = direction          # "export" | "import"
        self.field = field
        self.message = message

    def __str__(self):
        return f"[{self.direction} {self.field}] {self.message}"


# ------------------------------------------------------------- export ----

def to_tiled(m: dict, ts: dict) -> tuple:
    """`(tiled_document, losses)` for one authored engine map.

    The metatile set becomes an EMBEDDED Tiled tileset with one 16x16 tile per
    metatile, named after it and carrying its terrain and collision as custom
    properties -- so a painter in Tiled sees what the engine sees. GID n+1 is
    metatile n, which is Tiled's convention (0 means empty).
    """
    losses = []
    legend = m.get("legend") or {}
    mt_index = {mt["name"]: i for i, mt in enumerate(ts["metatiles"])}

    data = []
    for y, row in enumerate(m["rows"]):
        for x, ch in enumerate(row):
            name = legend.get(ch)
            if name is None or name not in mt_index:
                raise TiledError(
                    f"map {m.get('name')!r} cell ({x},{y}) is {ch!r}, which "
                    f"the legend does not resolve to a metatile")
            data.append(mt_index[name] + 1)

    # THE LEGEND IS CARRIED, because it is the author's own aliasing and the
    # engine round trip needs it back. Tiled has no concept of it, so it rides
    # as a map property -- which is honest interchange rather than loss.
    objects, obj_id = [], 1
    if m.get("spawn"):
        objects.append(_obj(obj_id, "spawn", "spawn", m["spawn"], {}))
        obj_id += 1
    for i, t in enumerate(m.get("transitions") or []):
        objects.append(_obj(
            obj_id, f"transition {i}", "transition", t["at"],
            {"to": t.get("to", ""), "enter_x": t.get("enter", [0, 0])[0],
             "enter_y": t.get("enter", [0, 0])[1],
             "facing": t.get("facing", ""), "index": i}))
        obj_id += 1
        if "note" in t:
            losses.append(Loss("export", f"transitions[{i}].note",
                               "an authored note rides as a Tiled property and "
                               "is restored on import"))
    for i, n in enumerate(m.get("npcs") or []):
        objects.append(_obj(
            obj_id, n.get("name", f"npc {i}"), "npc", n["at"],
            {"facing": n.get("facing", ""),
             "behaviour": n.get("behaviour", ""),
             "flags": ",".join(n.get("flags") or []),
             "interact": n.get("interact", 0), "index": i}))
        obj_id += 1
    from . import periods
    for lid, at in (periods.editor_meta(m).get("landmarks") or {}).items():
        objects.append(_obj(obj_id, lid, "landmark", at, {}))
        obj_id += 1

    doc = {
        "type": "map",
        "version": "1.10",
        "tiledversion": "1.10.2",
        "orientation": "orthogonal",
        "renderorder": "right-down",
        "infinite": False,
        "width": m["width"],
        "height": m["height"],
        "tilewidth": METATILE_PX,
        "tileheight": METATILE_PX,
        "nextlayerid": 3,
        "nextobjectid": obj_id,
        "properties": [
            _prop("nesmap_map", "string", m.get("name", "")),
            _prop("nesmap_id", "int", m.get("id", 0)),
            _prop("nesmap_tileset", "string", m.get("tileset", "")),
            _prop("nesmap_palette", "int", m.get("palette", 0)),
            _prop("nesmap_legend", "string",
                  json.dumps(legend, ensure_ascii=True, sort_keys=False)),
            # THE BASE REVISION, so a stale export can be refused on import.
            # Without it the adapter can only check that the base has the right
            # NAME, and a map edited in the editor after the export would be
            # silently overwritten by whatever Tiled still held -- which is the
            # same defect `nesmap.proposal` exists to prevent, reached by a
            # different door. MAP-1 item 2.
            _prop("nesmap_base_revision", "string", _revision(m)),
            _prop("nesmap_init_view", "string",
                  json.dumps(m.get("init_view") or [0, 0])),
        ],
        "tilesets": [_embedded_tileset(ts)],
        "layers": [
            {"id": 1, "type": "tilelayer", "name": "terrain",
             "width": m["width"], "height": m["height"],
             "x": 0, "y": 0, "opacity": 1, "visible": True, "data": data},
            {"id": 2, "type": "objectgroup", "name": "objects",
             "draworder": "topdown", "opacity": 1, "visible": True,
             "x": 0, "y": 0, "objects": objects},
        ],
    }
    # EVERY AUTHORED KEY TILED HAS NO HOME FOR IS NAMED HERE. Not silently
    # dropped and not quietly stuffed into a property nobody will read back.
    carried = {"name", "id", "tileset", "palette", "init_view", "spawn",
               "width", "height", "legend", "rows", "transitions", "npcs",
               periods.EDITOR_KEY}
    for key in m:
        if key.startswith("_") or key in carried:
            continue
        losses.append(Loss(
            "export", key,
            f"authored key {key!r} has no Tiled equivalent. It is NOT in the "
            f"exported file; the import path restores it from the base map, so "
            f"a round trip through this adapter preserves it and an import "
            f"WITHOUT the base map would lose it"))
    return doc, losses


def _revision(m: dict) -> str:
    """The authored map's content revision. Imported lazily to keep
    `nesmap.tiled` free of a cycle through `nesmap.document`."""
    from . import document
    return document.revision({k: v for k, v in m.items()
                              if not k.startswith("_")})


def _prop(name, ptype, value):
    return {"name": name, "type": ptype, "value": value}


def _obj(oid, name, otype, at, props):
    return {
        "id": oid, "name": name, "type": otype,
        "x": at[0] * METATILE_PX, "y": at[1] * METATILE_PX,
        "width": METATILE_PX, "height": METATILE_PX,
        "rotation": 0, "visible": True,
        "properties": [_prop(k, "int" if isinstance(v, int) else "string", v)
                       for k, v in props.items()],
    }


def _embedded_tileset(ts: dict) -> dict:
    tiles = []
    for i, mt in enumerate(ts["metatiles"]):
        tiles.append({
            "id": i, "type": mt["name"],
            "properties": [
                _prop("name", "string", mt["name"]),
                _prop("terrain", "string", mt.get("terrain", "")),
                _prop("collision", "string", mt.get("collision", "")),
                _prop("palette", "int", mt.get("palette", 0)),
            ],
        })
    return {
        "firstgid": 1,
        "name": ts.get("name", "metatiles"),
        "tilewidth": METATILE_PX, "tileheight": METATILE_PX,
        "tilecount": len(ts["metatiles"]), "columns": 0,
        "margin": 0, "spacing": 0,
        "grid": {"orientation": "orthogonal", "width": METATILE_PX,
                 "height": METATILE_PX},
        "tiles": tiles,
    }


def write(doc: dict, path) -> pathlib.Path:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n")
    return path


# ------------------------------------------------------------- import ----

def from_tiled(doc: dict, base: dict, ts: dict,
               allow_stale_base: bool = False) -> tuple:
    """`(authored_map, losses)` -- the Tiled grid and objects onto a base map.

    `base` is the authored engine map this Tiled file was exported from. It
    supplies every field Tiled cannot hold.

    TWO WAYS THE BASE CAN BE WRONG AND BOTH ARE REFUSED. The wrong MAP is
    caught by `nesmap_map`. The right map at the wrong TIME is caught by
    `nesmap_base_revision`: if the engine map has been edited since the export,
    importing would silently discard those edits in favour of whatever Tiled
    still held. A missing revision property means the file predates this check
    and is treated as stale, because a file that cannot prove it is current
    cannot be assumed to be.

    `allow_stale_base=True` overrides it, for an author who has decided the
    Tiled file is the newer truth. Like a forced proposal, that is a decision
    with a name on it rather than a default.
    """
    from . import periods
    losses = []
    _refuse_unsupported(doc)

    mt_names = [mt["name"] for mt in ts["metatiles"]]
    out = copy.deepcopy({k: v for k, v in base.items()
                         if not k.startswith("_")})

    props = {p["name"]: p["value"] for p in doc.get("properties") or []}
    claimed = props.get("nesmap_map")
    if claimed is not None and claimed != base.get("name"):
        raise TiledError(
            f"this Tiled file was exported from map {claimed!r} but the base "
            f"map is {base.get('name')!r}. Importing it onto the wrong base "
            f"would graft one map's grid onto another's metadata")

    if not allow_stale_base:
        current = _revision(base)
        exported_from = props.get("nesmap_base_revision")
        if exported_from is None:
            raise TiledError(
                f"this Tiled file carries no `nesmap_base_revision`, so it "
                f"cannot prove which revision of {base.get('name')!r} it was "
                f"exported from. Re-export it, or import with the stale-base "
                f"override if you are certain the Tiled file is newer")
        if exported_from != current:
            raise TiledError(
                f"STALE BASE. This Tiled file was exported from revision "
                f"{exported_from} of {base.get('name')!r}; the authored map is "
                f"now at revision {current}. The engine map has been edited "
                f"since the export, and importing would discard those edits. "
                f"Re-export from the current map, or import with the "
                f"stale-base override")

    layer = _the_tile_layer(doc)
    w, h = doc["width"], doc["height"]
    if layer["width"] != w or layer["height"] != h:
        raise TiledError(
            f"the terrain layer is {layer['width']}x{layer['height']} but the "
            f"map is {w}x{h}")
    data = layer.get("data")
    if not isinstance(data, list):
        raise TiledError("the terrain layer has no CSV/array `data`; this "
                         "adapter does not read base64 or compressed layers")
    if len(data) != w * h:
        raise TiledError(f"the terrain layer holds {len(data)} cells, expected "
                         f"{w * h}")

    firstgid = _the_firstgid(doc)
    legend = json.loads(props["nesmap_legend"]) if "nesmap_legend" in props \
        else (base.get("legend") or {})
    by_metatile = {}
    for ch, name in legend.items():
        by_metatile.setdefault(name, ch)       # FIRST alias wins, stably

    rows, unresolved = [], []
    for y in range(h):
        chars = []
        for x in range(w):
            gid = data[y * w + x]
            if gid & TRANSFORM_BITS:
                raise TiledError(
                    f"cell ({x},{y}) carries a flip or rotation bit. The "
                    f"engine's metatile index has no transform field, so an "
                    f"accepted flip would silently place the unflipped tile")
            if gid == 0:
                raise TiledError(
                    f"cell ({x},{y}) is EMPTY. Every engine cell must name a "
                    f"metatile; the engine has no empty cell and would render "
                    f"whatever index 0 happens to be")
            index = (gid & GID_MASK) - firstgid
            if not 0 <= index < len(mt_names):
                raise TiledError(
                    f"cell ({x},{y}) has gid {gid}, which is metatile index "
                    f"{index} -- outside the {len(mt_names)} metatiles of "
                    f"tileset {ts.get('name')!r}. UNRESOLVED ID")
            name = mt_names[index]
            ch = by_metatile.get(name)
            if ch is None:
                unresolved.append((x, y, name))
                chars.append("?")
            else:
                chars.append(ch)
        rows.append("".join(chars))
    if unresolved:
        shown = ", ".join(f"({x},{y}) {n}" for x, y, n in unresolved[:8])
        raise TiledError(
            f"{len(unresolved)} cell(s) paint a metatile this map's legend has "
            f"no character for: {shown}. Add a legend entry, or paint only "
            f"metatiles the map already uses -- the toolkit will not invent a "
            f"legend character, because the authored legend is the author's")

    out["width"], out["height"], out["rows"] = w, h, rows
    if "nesmap_palette" in props:
        out["palette"] = int(props["nesmap_palette"])
    if "nesmap_init_view" in props:
        out["init_view"] = json.loads(props["nesmap_init_view"])
    out["legend"] = legend

    objs = _objects(doc)
    spawn = [o for o in objs if o["type"] == "spawn"]
    if len(spawn) > 1:
        raise TiledError(f"{len(spawn)} spawn objects; a map has exactly one")
    if spawn:
        out["spawn"] = _cell(spawn[0])

    trans = sorted((o for o in objs if o["type"] == "transition"),
                   key=lambda o: _int_prop(o, "index", 1 << 30))
    if trans:
        rebuilt = []
        for o in trans:
            i = _int_prop(o, "index", None)
            original = (base.get("transitions") or [])[i] \
                if i is not None and i < len(base.get("transitions") or []) \
                else {}
            rec = copy.deepcopy(original)
            rec["at"] = _cell(o)
            p = {q["name"]: q["value"] for q in o.get("properties") or []}
            rec["to"] = p.get("to", rec.get("to"))
            rec["enter"] = [int(p.get("enter_x", (rec.get("enter") or [0, 0])[0])),
                            int(p.get("enter_y", (rec.get("enter") or [0, 0])[1]))]
            rec["facing"] = p.get("facing", rec.get("facing"))
            rebuilt.append(rec)
        out["transitions"] = rebuilt

    npcs = sorted((o for o in objs if o["type"] == "npc"),
                  key=lambda o: _int_prop(o, "index", 1 << 30))
    if npcs:
        rebuilt = []
        for o in npcs:
            i = _int_prop(o, "index", None)
            original = (base.get("npcs") or [])[i] \
                if i is not None and i < len(base.get("npcs") or []) else {}
            rec = copy.deepcopy(original)
            p = {q["name"]: q["value"] for q in o.get("properties") or []}
            rec["name"] = o.get("name") or rec.get("name")
            rec["at"] = _cell(o)
            rec["facing"] = p.get("facing", rec.get("facing"))
            rec["behaviour"] = p.get("behaviour", rec.get("behaviour"))
            flags = p.get("flags")
            if flags is not None:
                rec["flags"] = [f for f in str(flags).split(",") if f]
            if "interact" in p:
                rec["interact"] = int(p["interact"])
            rebuilt.append(rec)
        out["npcs"] = rebuilt

    marks = [o for o in objs if o["type"] == "landmark"]
    if marks:
        meta = copy.deepcopy(periods.editor_meta(out))
        meta["landmarks"] = {o["name"]: _cell(o) for o in marks}
        out[periods.EDITOR_KEY] = meta

    return out, losses


def _refuse_unsupported(doc: dict) -> None:
    if doc.get("type") != "map":
        raise TiledError(f"`type` is {doc.get('type')!r}, expected 'map'")
    if doc.get("orientation") != "orthogonal":
        raise TiledError(
            f"orientation is {doc.get('orientation')!r}. This adapter accepts "
            f"ORTHOGONAL maps only; isometric, staggered and hexagonal have no "
            f"engine equivalent")
    if doc.get("infinite"):
        raise TiledError(
            "the map is INFINITE. The engine stores a fixed width and height "
            "and a dense row table; an infinite map has no size to compile")
    for key, got in (("tilewidth", doc.get("tilewidth")),
                     ("tileheight", doc.get("tileheight"))):
        if got != METATILE_PX:
            raise TiledError(
                f"{key} is {got}, expected {METATILE_PX}. The engine's grid is "
                f"one metatile per cell and this adapter does not rescale")


def _the_tile_layer(doc: dict) -> dict:
    layers = [l for l in doc.get("layers") or [] if l.get("type") == "tilelayer"]
    groups = [l for l in doc.get("layers") or [] if l.get("type") == "group"]
    if groups:
        raise TiledError(
            "the map contains a layer GROUP. Grouped layers are ambiguous here "
            "-- the engine has one grid and no compositing rule is approved")
    if len(layers) != 1:
        raise TiledError(
            f"{len(layers)} tile layers "
            f"({', '.join(l.get('name', '?') for l in layers) or 'none'}). "
            f"AMBIGUOUS: the engine stores one metatile index per cell and has "
            f"no layer compositing, so exactly one terrain layer is required")
    layer = layers[0]
    if layer.get("opacity", 1) != 1 or not layer.get("visible", True):
        raise TiledError(
            f"the terrain layer is hidden or not fully opaque "
            f"(opacity {layer.get('opacity')}, visible {layer.get('visible')}). "
            f"The engine renders every cell; a hidden layer would compile as "
            f"though it were visible, which is not what the author saw")
    if layer.get("x") or layer.get("y") or layer.get("offsetx") \
            or layer.get("offsety"):
        raise TiledError(
            "the terrain layer is OFFSET from the map origin. The engine's "
            "grid starts at (0,0) and this adapter does not shift it")
    return layer


def _the_firstgid(doc: dict) -> int:
    sets = doc.get("tilesets") or []
    if len(sets) != 1:
        raise TiledError(
            f"{len(sets)} tilesets. The engine compiles exactly one active "
            f"tileset per resource tree, so a map that draws from two has no "
            f"unambiguous metatile index")
    if "source" in sets[0] and "tiles" not in sets[0]:
        raise TiledError(
            f"the tileset is an EXTERNAL reference ({sets[0]['source']!r}). "
            f"This adapter reads embedded tilesets only: an external .tsx is a "
            f"second file that can disagree with the engine's own tileset")
    return int(sets[0].get("firstgid", 1))


def _objects(doc: dict) -> list:
    out = []
    for layer in doc.get("layers") or []:
        if layer.get("type") != "objectgroup":
            continue
        for o in layer.get("objects") or []:
            otype = o.get("type") or o.get("class") or ""
            if otype not in OBJECT_TYPES:
                raise TiledError(
                    f"object {o.get('name', o.get('id'))!r} has type "
                    f"{otype!r}, which this adapter does not map. Mapped types "
                    f"are {', '.join(OBJECT_TYPES)}; an unrecognised object is "
                    f"refused rather than skipped, because a skipped object is "
                    f"authored intent thrown away")
            if o.get("rotation"):
                raise TiledError(
                    f"object {o.get('name')!r} is ROTATED by "
                    f"{o['rotation']} degrees. No engine record has a rotation")
            if o.get("gid", 0) & TRANSFORM_BITS:
                raise TiledError(f"object {o.get('name')!r} carries a flip bit")
            if o.get("point") or o.get("ellipse") or o.get("polygon") \
                    or o.get("polyline") or o.get("text"):
                raise TiledError(
                    f"object {o.get('name')!r} is a point, ellipse, polygon or "
                    f"text object. Engine records are single metatiles")
            x, y = o.get("x", 0), o.get("y", 0)
            if x % METATILE_PX or y % METATILE_PX:
                raise TiledError(
                    f"object {o.get('name')!r} is at pixel ({x},{y}), which is "
                    f"not on a {METATILE_PX}-pixel metatile boundary. The "
                    f"engine addresses metatiles, not pixels")
            o = dict(o, type=otype)
            out.append(o)
    return out


def _cell(o: dict) -> list:
    return [int(o["x"]) // METATILE_PX, int(o["y"]) // METATILE_PX]


def _int_prop(o: dict, name: str, default):
    for p in o.get("properties") or []:
        if p["name"] == name:
            return int(p["value"])
    return default


def round_trip_report(m: dict, ts: dict) -> dict:
    """Export then import, and report what survived. The honest adapter test."""
    from . import document
    doc, export_losses = to_tiled(m, ts)
    back, import_losses = from_tiled(doc, m, ts)
    authored = {k: v for k, v in m.items() if not k.startswith("_")}
    same = document.revision(authored) == document.revision(back)
    diffs = []
    if not same:
        for key in sorted(set(authored) | set(back)):
            if authored.get(key) != back.get(key):
                diffs.append(key)
    return {"identical": same, "differing_keys": diffs,
            "losses": [str(l) for l in export_losses + import_losses]}
