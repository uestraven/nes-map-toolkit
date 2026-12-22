# MAP-4 — Terrain automation and reusable buildings

**Closure package. Executive usability review.**
Built on MAP-3 and MAP-3-R1, both of which stand unchanged in behaviour.

---

## 0. The short version

A designer can paint a winding river and watch its banks take shape, draw a
road to the existing crossing, cut a clearing in a forest, leave a gate in a
fence, drag out a cottage, save it as a reusable stamp, and pin a hand-made
corner so the rules leave it alone — all from the browser, without editing a
rule file or writing a line of code.

**Browser checks A–L: 338 of 338 pass** when this was written; the suite has
since grown to A–Q and 459 of 459 under MAP-4-R2. 60 of the original ones were
new (groups J, K, L);
12 more were added to the guide group because every new tool has its own page.
**`tests/test_map4.py`: 35 of 35**, headless, which is where determinism and
repeated application are proved rather than from screenshots.

The starter rule set costs **72 map-tile slots and no graphics memory at all** —
every shape is assembled from 8×8 artwork the project already has, so tiles stay
at 39 of 128 and CHR at 624 of 2048.

**Open the sample and try it in ten seconds:**

```sh
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

Six defects were found by these checks and fixed; §7 lists them with the reason
each one mattered. §9 is the short list of decisions that need your attention.

---

## 1. Baseline, recorded

| | |
|---|---|
| started from | **`8acd22e`** — a verified descendant of the reported `d69ff6d`. The MAP-3-R1 commit was indeed unpushed; both it and its follow-up were present locally with a clean tree, and the guide and grouped diagnostics were verified present before anything was changed. |
| engine | **`m2f6-complete`, commit `81436ee`** — the accepted baseline, as preferred. |
| why an export | That checkout is on `m2f7-battle-outcomes` with uncommitted work in it. Compiling against a moving, dirty tree makes every byte figure unreproducible, and switching its branch would disturb somebody else's work. `tools/extract_engine.py` takes a read-only `git archive` of the tag into `build/engine-m2f6/`. The checkout is untouched. |
| browser | Mozilla Firefox 153.8.0esr (`rv:153.0`), headless, over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2 |
| launch | `./studio` — unchanged, offline, no OS-specific step |

**Baseline test results before any MAP-4 work**, against both engines:

```
test_toolkit  61/61   test_map1  40/40   test_map2  51/51
test_map3     25/25   test_studio 32/32  test_diagnostics 23/23
```

---

## 2. Safeguards

* The sample is `review/watermill-map4`, an independent **materialized** copy:
  `tools/make_map4_sample.py` refuses to produce one containing any symlink, so
  no save it performs can reach the engine, the source fixtures or any other
  project. A test asserts the same thing.
* The Executive's MAP-3 working copy (`review/watermill-review`), the source
  fixtures, the engine checkout and the game assets are untouched. The engine's
  authored resources are asserted byte-identical after every exercise by
  `tests/test_map3.py`, which still passes.
* **All automation runs in the editor.** Every cell still holds one ordinary
  metatile index; the save path, its three gates, the journal and the recovery
  logic are unchanged. There are no runtime changes, no bank expansion, no
  production replacement and no artwork approval here. D1 stays with Engine
  Headquarters.
* The sample is **resettable**: `--force` puts it back exactly as shipped, and
  it refuses without `--force` once edited, so an afternoon's work is not thrown
  away by a re-run.

---

## 3. Terrain brushes

`nesmap/terrain.py` — a rule engine with no UI and no engine in it.
`rules/watermill-starter.json` — the data. `docs/MAP4_RULES.md` — how to write
another.

### The six starter brushes

| brush | behaviour |
|---|---|
| **River** | Paints water; the **land beside it** grows a sandy bank on exactly the corners the water reaches. Narrow, widen and erase freely — bridges and doors are never overwritten. |
| **Dirt road** | Connects to neighbouring dirt: ends keep a half cell, bends three quarters, straights and junctions fill it. Erasing a segment repairs the ends either side. |
| **Stone path** | A separate material — flags with mortar at the open edges. Where the two meet, stone wins. |
| **Forest** | Continuous canopy inside, broken edge at the boundary. Cut a clearing and the trees re-form their edge; a road keeps its way through. |
| **Fence** | Runs, corners, tees and crossings, a post at every junction, an end cap at every end. A gap left in a run stays a gap. |
| **Grass variation** | Decorative tufts, chosen so the same cell always gets the same one. Walkability cannot change. |

### Which neighbours matter — stated, because it has to be

**Two shaping modes**, because terrain divides in two:

* **`self`** — a road, a fence, a forest shape themselves from their **four
  orthogonal** neighbours. Two cells touching only at a corner are two separate
  runs, which is what a player walking it would find.
* **`fringe`** — a river stays water, and the **ground around it** shapes itself
  from all **eight**, because a river passing diagonally has to show on the
  corner of the cell it passes.

**Outside the map** counts as whatever the brush declares: `same` for a road, so
one running off the edge grows no end cap; `different` for a river, so the bank
is drawn against the border.

**Precedence at a mixed boundary:** fence 50 › stone path 45 › dirt road 40 ›
river 30 › forest 20 › decoration 10. The higher wins and the lower treats that
cell as foreign — **and this protects a cell inside a lower-ranked stroke, not
only at a boundary**. Dragging a forest across a road leaves the road and says
which family outranks which; erase the road first to put trees there
deliberately.

**Protection is stronger still.** A metatile any family declares `protected` —
a bridge, a door — is touched by none of them. Widen a river across the
Watermill bridge and the bridge survives, with the reason reported.

### Only the affected cells

A stroke recomputes the cells it touched and **one ring** around them, because
that is the whole reach of either mask. Recomputing a 255×128 map would be
correct and useless: 32,640 cells per stroke.

### Determinism, tested rather than photographed

`rules_are_idempotent` paints each of the five shaping brushes and then paints
exactly the same cells again, asserting the second pass reports **zero**
changes. `a_preview_is_exactly_what_the_apply_does` compares the preview's cells
and metatiles with what the map really holds afterwards, cell by cell. Group J
does the same thing again through the browser.

Decorative variation is a hash of the map name, the cell and a per-cell salt, so
it survives a reload, an unrelated edit and an undo **without being stored at
all**. Only a deliberate **reroll** stores a salt, and only for the cells
rerolled — which is why the editor-only section stays small.

### When a shape has no artwork

The affected squares are marked, left as they were, and counted —
`fallbacks` in the plan, a `?` on the map. Nothing is invented, and **no
collision class is ever changed to make missing art fit**. A brush whose
artwork is missing entirely refuses up front and names what it needs.

---

## 4. Buildings and stamps

Three illustrated presets, provisional original art:

| preset | size | door |
|---|---|---|
| **Cottage** | 3×3 to 10×8, resizable by dragging | any of the four sides, anywhere along it except a corner |
| **Workshop** | 5×4 to 12×8, deeper roof, brick | north or south |
| **Watermill exterior** | fixed 5×4 | south |

The ghost shows roof, corners, walls, windows, the door, and a dashed square
for **where a player would have to stand to use it**. An obstructed approach is
flagged before release — including the case where a north-facing door puts its
own approach under the roof.

* **A painted door is scenery.** Studio says so every time. Nothing creates a
  destination, a character or an event, and existing transitions are preserved.
* **Whole, or not at all.** A footprint that does not fit is refused — never
  cropped, because a cropped building is one with a wall missing.
* **Conflicts are reported, not refused.** A footprint over a starting position,
  a character, an arrival square, an exit or a landmark is shown with what is
  underneath; placing it anyway is the designer's call, and nothing underneath
  is erased from the map's own records.
* **One placement or resize is one undoable action.**

### Stamps

Select a rectangle, name it, and it is reusable for ever. Transparent cells
leave what is underneath; preview, place, cancel, duplicate, rename and remove
all work; the library persists in `<project>/.nesmap-studio/stamps.json` and
comes back after a restart.

**Deleting a template cannot disturb a placed copy** — a placed copy is ordinary
cells and there is no link back from the map to the library, deliberately.

A stamp that would hang over the edge is refused whole. One using artwork the
project lacks is refused **with the names of the missing map tiles and what to
do**. One made from a different tileset is refused rather than guessed, because
the same name can mean different artwork in two projects.

---

## 5. Designer control and data integrity

| the assignment | state |
|---|---|
| Preview all affected cells, including automatic changes outside the stroke | **done.** Green for what was drawn, amber for what the rule reached, and the status line counts both |
| Escape to cancel; one-step undo/redo per gesture | **done and tested** |
| Keep the manual pencil available | **unchanged, and tested alongside the automation** |
| Pin a hand-edited cell and release it later | **done.** `P` on the cell. Honoured by every automatic change, and painting a pinned cell directly is refused **with the reason** rather than ignored |
| Respect pins during neighbouring edits, save and reopen | **done and tested, headlessly and in the browser** |
| Apply edits to the active map and period only | **done and tested** — the other three maps are byte-for-byte unchanged |
| Keep shared tileset artwork unchanged during ordinary placement | **done and tested** — the tileset and the artwork sheet are identical after terrain, a building and a stamp |
| Show footprint conflicts with spawns, characters, arrivals, exits, landmarks and declared routes | **done** |
| Group warnings using the MAP-3-R1 guide | **done.** Terrain, building and stamp refusals are catalogued as stages beside the save stages and link to their guide topics |
| Permit safe drafts; keep validation, compilation, stale-write checks and recovery mandatory | **unchanged.** Nothing in MAP-4 touches the save path |
| Persist editor-only data separately; keep the authoritative map readable without it | **done and tested.** Pins and rerolls live under `$editor`; the test strikes the whole key out and **compiles the map without it** |
| Verify recovery after interruption, stale metadata and external changes | **inherited and re-run** (`run_map2_r2.py`, the stale-write tests, `external_changes`). The stamp library is excluded from staging, promotion and the drift check, with a test |
| Make every generated tile manually editable | **done and tested** — a generated map tile has four quadrants like any other, its fields can be changed by hand, and every 8×8 tile it uses is a real editable tile |
| Preserve unrelated fields, IDs, legend aliases and comments | **done and tested** — id, name, size, spawn, init_view, transitions, npcs, tileset, every existing legend entry, the declared routes and the landmarks all survive |
| Show actual tile, metatile, CHR and map-bank costs | **done.** The provisioning dialog shows before → after against the real caps, including the font boundary at tile 128 |
| Do not silently generate tiles, renumber resources or exceed a budget | **done and tested.** An over-budget plan is refused **before the artwork grows**, with advice |
| Extend guide, contextual help, keyboard hints and diagnostics for every new tool | **done.** Four new topics — Terrain, Pins, Buildings, Stamps — each with purpose, steps, a worked example and how to undo, asserted by the guide checks |
| Distinguish manual painting, automatic neighbour changes and saved stamps | **done**, in the preview, the status line and the guide |

### Capacity, before and after

| | before | after | cap |
|---|---|---|---|
| 8×8 tiles | 39 | **39** | 128 (the font sits at 128; verified against this engine) |
| map tiles | 20 | **92** | 256 |
| background CHR | 624 | **624** | 2048 |
| map bytes (RESMAP) | 2,930 | 2,930 | 8,192 |

Automation costs **map-tile slots only**. The map byte count is unchanged
because the map's dimensions, transitions and characters are unchanged — a rule
decides *which* metatile index a cell holds, not how many bytes it takes.

An automated map **compiles**, and the toolkit's ledger agrees with the
compiler's report map by map and for the bank, to the byte.

---

## 6. Acceptance demonstration

`python3 tools/studio_checks.py --engine build/engine-m2f6` — **338 of 338**.

| group | checks | covers |
|---|---|---|
| A–I | 278 | every MAP-3 and MAP-3-R1 check, re-run unchanged |
| **J Terrain** | 28 | nothing added without asking and the cost shown; the river bend previewed and applied with the preview matching cell for cell; repeating it changes nothing; the bridge surviving a widening; a road's ends, bends and junctions; erasing a corner and both ends repairing; a forest leaving a road alone and saying which outranks which; a fence gap staying a gap |
| **K Control** | 17 | Escape cancelling a preview with nothing written; a hand edit pinned with `P`; a neighbouring terrain edit leaving it alone; painting it directly refused with the reason; one undo for a whole gesture and redo back; the pin surviving a save and a reopen; the manual pencil still working |
| **L Buildings** | 15 | a footprint dragged out; the door and its approach shown before release; the door reported unlinked; one undoable placement; an over-the-edge preset refused as a unit with nothing cropped; the door on all four sides; a selection saved as a stamp and placed |

Screenshots: `evidence/studio/` plus `J-river-preview`, `J-river-applied`,
`J-forest-road`, `K-pinned`, `L-building-preview`, `L-building-placed`,
`L-stamp-placed`.

### Mapped against the assignment's A–G

| asked | where |
|---|---|
| **A Terrain** — river bend, width, road joins, forest clearing, fence gap, edges, diagonals, borders | group J, and `test_map4.py` for determinism and repeated application |
| **B Designer control** — cancel, pin, edit nearby, undo/redo, preview equals result, pin survives restart | group K, and `a_preview_is_exactly_what_the_apply_does` |
| **C Buildings** — resize, door, presets, stamp saved and reused, clipping, missing references, blocked approaches | group L for the browser path; `test_map4.py` for clipping, missing references, incompatible tilesets and obstructed approaches |
| **D Isolation** — Period II only, other periods unchanged, fixtures and originals intact | `automation_touches_only_the_active_map`, `the_shared_artwork_is_unchanged_by_ordinary_placement`, plus group D |
| **E Safety** — obstructed crossing, grouped guidance, refusal, retained work, unchanged export; over-budget rule set; stale edits; interrupted save | group E and group I unchanged; `an_over_budget_rule_set_is_refused_before_it_is_applied`; the stale-write tests; `run_map2_r2.py` |
| **F Runtime** — compile, graphics, traversal, collision, entrance, ledger | `an_automated_map_compiles_and_the_ledger_agrees`, the four retained Mesen qualifications, and — **closed under MAP-4-R2's authorization** — `tools/run_map4_runtime.py`, which walks a rule-shaped map in Mesen: **17 of 17**. See §8.1. |
| **G Usability** — offline launch, help, search, manual tools alongside automation, responsiveness | groups A, H and K, and — **closed under MAP-4-R2's authorization** — `tools/run_map4_responsiveness.py`, measured in the browser on three map sizes. See §8.2. |

---

## 7. Defects found by these checks, and fixed

Each one is recorded with the reason it mattered, in the code.

| | defect |
|---|---|
| **M4-1** | **`Family.is_terrain` counted a fringe family's masks as its terrain**, so every repaint read the bank as water and grew another ring. Rules were not idempotent. Now a second identical pass reports zero changes, tested per family. |
| **M4-2** | **The plan logged touches instead of diffing.** A new road cell is set to the fully-connected shape and then corrected, so a repeat pass looked like ten changes and the preview disagreed with the result. `changes` is now the actual difference — which is also what makes the preview exactly equal the apply. |
| **M4-3** | **`MapDocument._mt_index` was cached at construction**, so every map tile automation added resolved to `None` — reading as "this cell resolves to nothing". Rebuilt when the tileset's length changes. |
| **M4-4** | **A brush checked whether a legend entry could be allocated, not whether the artwork had the map tile.** It would write a legend entry pointing at nothing and leave `INVALID_METATILE` for the validation gate. Separate preconditions now, refused up front. |
| **M4-5** | **The terrain action menu was sticky across a brush change** — leaving it on `erase` meant the next brush quietly deleted instead of painting, a mode with no sign of itself until the stroke had run. Changing the brush now resets it to `paint`. |
| **M4-6** | **A failing preview returned silently**, leaving the designer dragging with nothing on screen and no reason given. It now reports, which is how the next two were found. |

Two more, outside MAP-4's own scope but found on the way:

* **`EngineRef.discover` recorded whatever repository *enclosed* the engine
  tree**, because `git -C` walks upwards. An exported tag under this
  repository's own `build/` was credited with the toolkit's commit — the whole
  provenance record would have named the wrong project. It now reports a
  revision only when the tree is itself the checkout root.
* **`validate.walkable_at` raised on an unknown collision class** from inside
  the route flood, aborting the whole validation pass and replacing a precise
  `METATILE_COLLISION` finding with a traceback.

A third, in the checks rather than the product: `cell_xy` computed a pointer
target without ensuring the cell was on screen, so a group inheriting a zoomed,
scrolled view pressed on the toolbar — silently doing nothing, which reads as
"the tool is broken". It now centres first, as a designer would.

---

## 8. Known limitations and what was not run

Stated plainly.

1. ~~The emulator walk of an automated map is not written.~~ **CLOSED**, under
   the authorization given with MAP-4-R2's review.
   `tools/run_map4_runtime.py` + `harness/qualify_map4_terrain.lua` draw a
   road, a river and a cottage through the real `Session`, export through the
   three gates, compile and link a ROM, and walk it in Mesen 2.1.1 against an
   itinerary computed from the toolkit's own reachability grid:

   | | |
   |---|---|
   | the road the rule shaped | **carries the player**, all nine squares of it |
   | the water the river rule painted | **refuses** a step |
   | the cottage wall | **refuses** a step |
   | the hand-authored bridge | **still crosses** after automation ran |
   | the bank the rule shaped | is **standable** — the probe beside the water is made from it |

   **17 of 17 checks pass.** Execution mode is authentic: no injected state, no
   memory write, no cheat, and every leg starts where the last one ended
   because there is no teleport in the game. Evidence in
   `evidence/map4-runtime/`.
2. ~~Responsiveness is not instrumented.~~ **CLOSED**, under the same
   authorization. `tools/run_map4_responsiveness.py` measures it in a real
   Firefox with every clock **inside the page**, so none of the harness's own
   round trip is counted as the editor's. Budgets are stated before the
   numbers: p95 ≤ 100 ms is instant, ≤ 250 ms acceptable, > 1000 ms a defect.

   **Nothing exceeds budget on any map size.** The worst interactive figure is
   a terrain preview on the widest map that fits the bank, at **93 ms p95**.

   | | 32×24 fixture | 255×31 widest | 61×128 tallest |
   |---|---:|---:|---:|
   | redraw at 1× | 2 | 17 | 16 |
   | redraw at 2× | 5 | 45 | 40 |
   | pencil, one cell | 47 | 80 | 43 |
   | fill, a 12×8 region | 56 | 51 | 46 |
   | **terrain preview, one pointer move** | **40** | **93** | **79** |
   | terrain apply, 12 cells | 40 | 49 | 47 |
   | building preview, 5×4 | 38 | 50 | 48 |
   | project save | 123 | 125 | 133 |

   *(p95 milliseconds, 12 repeats each. Full table, including a 12-move drag
   amortised per move, in `evidence/map4-responsiveness/RESPONSIVENESS.md`.)*

   **A 255×128 map cannot be tried, because it cannot exist.** It encodes to
   **32,919 bytes** against an **8,192-byte** bank — four times the whole bank.
   The widest and tallest single maps that *do* fit are measured instead, and
   they are computed from the engine's own limits by the same
   `capacity.hypothetical` the capacity panel uses, not guessed: **255×31**
   (7,990 bytes) and **61×128** (8,087 bytes). A map that big has to be alone
   in the project, so each is measured in a project containing only itself.

   One thing the measurement found that no amount of use would have: on the
   four-map fixture, asking for a snapshot **without** rows saves almost
   nothing (37,685 against 39,405 bytes), because the payload is dominated by
   the validation findings for four maps rather than by the rows. On a lone big
   map the saving is real — 25,207 against 41,257 bytes, 39% — which is where
   it was designed to matter and where it works.
3. **Every starter shape is binary** — a quadrant is either the terrain or the
   background — because the Watermill artwork has no *shaped* shoreline or
   road-edge tiles. The result is readable and blocky at NES resolution and
   costs no graphics memory, which is the right trade for provisional art. A
   richer set needs new 8×8 tiles; that is artwork, and §9 asks about it.
4. **The stone path shapes against mortar, not grass.** Stone tiles use colour
   indices 2 and 3 and grass uses 1 and 2, so one metatile cannot hold both and
   keep its colours. Documented in `docs/MAP4_RULES.md`.
5. **A one-metatile-wide road's straights and junctions are the same picture.**
   At 16×16 a road one cell wide fills the cell; the shape shows at the ends and
   corners, which is where it matters.
6. **Buildings cannot be moved or resized after placement** — only undone and
   placed again. Nor can a door be linked to a transition from Studio.
7. **Stamp naming uses the browser's `prompt()`**, as the artwork tools already
   do.
8. **No second browser.** Firefox 153.8.0esr on Linux x86-64 remains the only
   tested environment.
9. **Deferred and untouched:** MAP-5 object authoring, MAP-6 wider AI
   workflows, MAP-7 cross-period management. D1 and D9 unchanged.

---

## 9. Decisions needing Executive attention

1. **Shaped shoreline and road-edge artwork.** The starter brushes work and
   cost no graphics memory, but they are blocky because the artwork has no
   shaped edges. Roughly **six to ten new 8×8 tiles** — shoreline corners, and
   left and right road edges to match the existing `dirt_top`/`dirt_bot` —
   would make every brush read as hand-drawn. That is **artwork**, so it needs
   a decision about who draws it and whether provisional art is acceptable in
   the sample.
2. **72 map tiles is a real commitment.** It takes the project from 20 to 92 of
   256 and costs nothing in graphics memory, so it is cheap *now* — but a
   production tileset starts from a bigger number. Worth deciding whether the
   starter set should ship trimmed (river and roads only, say 31 tiles) with
   the rest opt-in.
3. **Linking a door to a transition** is the obvious next thing a designer will
   ask for after placing a building, and it is currently MAP-5. Worth
   confirming that is where you want it.
4. ~~**Check F's emulator walk** (§8.1) — whether to complete it as a MAP-4
   follow-up or fold it into the next milestone's qualification.~~
   **Answered: complete both, under existing authorization.** §8.1 and §8.2 are
   closed; both now run inside `tools/run_all.py`.

---

## 10. What was built

```
nesmap/terrain.py                     757  the rule engine: masks, modes, plans
nesmap/buildings.py                   561  presets, layout, the stamp library
rules/watermill-starter.json                6 brushes, 79 masks, 72 recipes
rules/watermill-buildings.json              3 presets
tests/test_map4.py                    804  35 tests, no browser
tools/make_rules.py                   360  generates the starter set
tools/make_map4_sample.py             162  the ready-to-open sample
tools/extract_engine.py               101  a pristine engine at a tag
docs/MAP4_RULES.md                    247  how to write your own
nesmap/session.py                          + terrain, buildings, stamps, pins
nesmap/studio/server.py                     + 15 routes (50 in all)
nesmap/studio/static/                       + the terrain mode, the building and
                                            stamp tools, previews, pins, four
                                            guide topics
tools/studio_checks.py                      + groups J, K, L
```

Revisions (sha256, first 16):

```
nesmap/terrain.py                a48b159e95c11a0c
nesmap/buildings.py              8e3e0a5934510327
rules/watermill-starter.json     3e717ae1ea71d2d3
rules/watermill-buildings.json   904922ec2754320f
```

### Reproduction

```sh
python3 tools/extract_engine.py --tag m2f6-complete
python3 tools/make_rules.py \
    --tileset fixtures/watermill-art/tilesets/watermill.json \
    --out rules/watermill-starter.json
python3 tools/make_map4_sample.py --engine build/engine-m2f6 --force
python3 tests/test_map4.py        --engine build/engine-m2f6
python3 tools/studio_checks.py    --engine build/engine-m2f6
python3 tools/run_all.py          --engine build/engine-m2f6
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

**One caveat worth knowing.** `run_all.py --engine <somewhere else>` relinks the
fixtures' borrowed resources at that engine, which shows up as ten modified
symlinks. Put them back with:

```sh
python3 tools/link_fixture.py --engine ~/workplace/jrpg-engine
```
