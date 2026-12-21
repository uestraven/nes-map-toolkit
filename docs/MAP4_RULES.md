# Writing terrain rules and building presets

Two ordinary JSON files, in `rules/`. Nothing reads a script at runtime: edit
them, restart Studio, and it uses what the files say.

* `rules/watermill-starter.json` — terrain brushes
* `rules/watermill-buildings.json` — building presets

Both name **metatiles in the active tileset**. Neither contains a coordinate,
a map name, or anything specific to one place. A rule set written for different
artwork is a different file, not a change to the code.

---

## 1. What a terrain brush is

A brush paints one kind of terrain and then decides what the cells around it
should look like. The decision is a lookup: a 4-bit **mask** describing the
neighbourhood, and a metatile name for each of the sixteen values.

There are **two shaping modes**, because terrain divides in two.

### `self` — the painted cells shape themselves

A road, a fence and a forest. Whether a cell is an end, a bend, a straight or a
junction depends on which of its **four orthogonal neighbours** are the same
terrain.

```
mask bits:  N = 1   E = 2   S = 4   W = 8
```

So `mask 10` is `E|W` — a straight run east–west. `mask 12` is `S|W` — a bend.
`mask 1` is `N` alone — an end cap pointing north. `mask 0` is an isolated cell.

**Diagonals do not connect.** Two road cells touching only at a corner are two
separate roads, which is what a player walking it would find.

### `fringe` — the ground around them shapes itself

A river. The water stays water; what changes is the **land beside it**. Here the
mask has one bit per **quadrant** of the 16×16 cell, and a quadrant is set when
any of the three neighbours meeting at that corner is the painted terrain.

```
mask bits:  tl = 1   tr = 2   bl = 4   br = 8
```

This is **eight-way**, because a river passing diagonally has to show on the
corner of the cell it passes.

---

## 2. A family, field by field

```json
"river": {
  "label": "River",
  "mode": "fringe",
  "paints": "water",
  "ground": "grass",
  "edge_is": "different",
  "precedence": 30,
  "protected": ["bridge", "door"],
  "members": [],
  "masks": {"1": "bank_01", "2": "bank_02", "...": "..."},
  "variants": [],
  "note": "Paints water. The land beside it grows a sandy bank...",
  "collision_note": "Water is impassable and the bank is walkable..."
}
```

| field | meaning |
|---|---|
| `label` | what the designer sees in the brush menu |
| `mode` | `self` or `fringe` |
| `paints` | the metatile the stroke itself lays down |
| `ground` | what `fringe` shaping applies to, and what `erase` reverts to |
| `edge_is` | `same` or `different` — what **outside the map** counts as |
| `precedence` | who wins where two families meet (higher wins) |
| `protected` | metatiles **no** family may ever overwrite |
| `members` | other metatiles that count as this terrain |
| `masks` | mask value → metatile name |
| `variants` | decorative alternatives, for `reroll` |
| `note` | shown in the Terrain panel; say what it does |
| `collision_note` | shown too; say what it does to walkability |

### `edge_is`, and why it is per family

A road running off the edge of the map should not sprout an end cap — the road
continues, the map does not. So a road declares `"edge_is": "same"`.

A river should have its bank drawn against the border, so it declares
`"different"`.

### `precedence`, and what it protects

Where two families would claim a cell, the higher `precedence` wins and the
lower treats that cell as foreign. In the starter set:

```
fence        50      a fence crosses everything
path_stone   45      stone outranks dirt where they meet
road_dirt    40
river        30
forest       20      a road keeps its way through the trees
grass_var    10      decoration yields to everything
```

Precedence also protects a cell **inside a lower-ranked stroke**, not only at a
boundary: dragging a forest across a road leaves the road and says which family
outranks which. Erase the road first to put trees there deliberately.

### `protected`, which is stronger

A metatile listed in **any** family's `protected` is protected from **all** of
them. Protection is a property of the cell, not of the brush — which is how a
bridge or a ford survives the river being widened around it.

---

## 3. Provisioning — where the metatiles come from

A brush needs up to sixteen metatiles. Rather than demanding they exist, the
rule set says **how to build each one out of 8×8 tiles the artwork already
has**:

```json
"provision": {
  "metatiles": {
    "bank_05": {
      "tiles": ["bank_dry", "grass_b", "bank_dry", "grass_b"],
      "palette": 0,
      "collision": "open",
      "terrain": "grass",
      "note": "riverbank: water touches quadrant(s) tl+bl"
    }
  }
}
```

`tiles` is the four quadrants in the engine's own order: **top-left, top-right,
bottom-left, bottom-right**.

Studio shows the whole plan and its cost and **asks**. It never adds a metatile
silently, it refuses an over-budget plan before the artwork grows, and adding
them is one undoable change. In the starter set it adds **72 metatiles and no
8×8 tiles at all**, so it costs map-tile slots and no graphics memory.

`collision` must be one the engine knows — `open`, `solid` or `water`. `terrain`
must be one of `void, grass, path, forest, water, structure, doorway, floor`,
or an alias (`stone`→`floor`, `boundary`→`structure`). A recipe that gets this
wrong is caught by `tests/test_map4.py`, not by the compiler at save time.

### Generating a starter set

`tools/make_rules.py` computes the 72 mask-to-metatile mappings and their
recipes from the mask arithmetic, which is how they stay consistent:

```sh
python3 tools/make_rules.py \
    --tileset fixtures/watermill-art/tilesets/watermill.json \
    --out rules/watermill-starter.json
```

The output is ordinary data and nothing reads the script afterwards.

---

## 4. Extending the starter set

**Add a brush to the existing artwork.** Copy a family, change `paints`,
`ground` and the mask names, and add a recipe per new metatile. If the shapes
follow the same mask arithmetic, add a block to `make_rules.py` instead and
regenerate — that is what it is for.

**Write a set for different artwork.** The starter set assumes the Watermill
tileset has `grass_a`, `grass_b`, `bank_dry`, `dirt_a`, `dirt_b`, `stone_a`,
`stone_b`, `stonework`, `tree_tl..br`, `fence_post` and `fence_rail`.
`make_rules.py` refuses outright if any are missing rather than producing a set
that half works. For other artwork, write the JSON by hand or adapt the
generator.

**What the starter set does not do.** Every shape is binary — a quadrant is
either the terrain or the background — because the Watermill artwork has no
*shaped* shoreline or road-edge tiles. The result is readable and blocky at NES
resolution and costs no graphics memory, which is the right trade for
provisional art. A richer set needs new 8×8 tiles: shaped corners for a
shoreline, and left and right road edges to match `dirt_top` and `dirt_bot`.
That is artwork, and artwork is not something a rule file can invent.

---

## 5. Building presets

```json
"cottage": {
  "label": "Cottage",
  "resizable": true,
  "min_width": 3, "min_height": 3,
  "max_width": 10, "max_height": 8,
  "roof_rows": 1,
  "windows": true,
  "door_sides": ["south", "north", "east", "west"],
  "parts": {"roof": "roof", "wall": "wall",
            "door": "door", "window": "window"},
  "note": "Timber walls under a tiled roof..."
}
```

The layout: `roof_rows` of roof across the top, walls below, windows in the wall
row above the door when `windows` is true and there is room, and the door in the
chosen side. **Corners are walls** — a corner is where two walls meet and the
engine has one metatile per cell, so a door cannot go there. `min_width` and
`min_height` exist because a building too small has nowhere to put one.

`parts` must name metatiles the tileset has; `roof`, `wall` and `door` are
required. A preset whose parts are missing is reported before it is offered.

### What a preset deliberately cannot do

* **Create anything but cells.** No destination, no character, no event. A
  painted door is scenery and Studio says so every time.
* **Be cropped.** A footprint that does not fit is refused whole.
* **Erase the map's own records.** A footprint over a starting position, a
  character, an arrival, an exit or a landmark is *reported* and allowed —
  that is the designer's call — and nothing underneath is removed.

---

## 6. Stamps

Stamps are not authored in a file: a designer selects a rectangle and saves it.
They live in `<project>/.nesmap-studio/stamps.json`, which is **editor-only** —
outside staging, promotion and the external-change check, and never read by the
compiler.

A cell recorded as `null` is **transparent**: whatever is underneath survives
placement.

A placed copy is ordinary cells. There is no link back from the map to the
library, deliberately, so **deleting a template cannot disturb what was already
placed**.

A stamp records the tileset it came from. Placing it into a project with a
different tileset is refused rather than guessed, because the same metatile name
can mean different artwork in two projects.
