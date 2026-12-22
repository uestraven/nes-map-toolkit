# MAP-4-R3 — Creative workspace, map creation and diagnostic isolation

**Closure package. Executive usability review.**
Baseline `a00ad19`. Built on MAP-4, MAP-4-R1, MAP-4-R2 and the HQ corrections,
all of which stand.

---

## 0. The short version

The sentence this revision was written for:

> A designer opens Studio, starts a clean project, draws an island on a blank
> water map, saves it unfinished, returns later, places the player and exports
> a playable result — **without touching a source file.**

Every step of that now works, in a real browser, and each one is checked.

**The one design decision worth arguing about, stated first.** A new map has
**no starting position**. The previous build placed one at (1,1) so a map was
"playable from the moment it exists". On a water map that is underwater; on any
map it is a coordinate the designer never chose. An unassigned start is the
**absence** of `spawn` — not a sentinel — and `SPAWN_MISSING`, already an
export-blocking error, is the honest consequence. Studio will not decide where
your game begins.

**Launch it:**

```sh
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

Then press **New Project…**. Nothing below needs a terminal.

**Results**

```
headless    61+40+51+25+32+23+35+37+17+29 = 350 tests, 0 failed
            tests/test_map4r3.py is new: 29 of 29
browser     checks A-S: 528 of 528, in a real Firefox
hardware    R3 check B 13/13, MAP-4 check F 17/17, R2 check F 25/25 (Mesen)
measured    check G: responsiveness within budget on every legal map size
preserved   review/ and projects/ byte-identical after every run, pass or fail
everything  python3 tools/run_all.py --engine build/engine-m2f6
            -> 39 of 39 steps passed
```

§7 lists the five defects these checks found — including one that made an
entire capability impossible and had gone unnoticed because nobody had tried to
paint on a blank map.

---

## 1. Revisions, recorded

| | |
|---|---|
| baseline | **`a00ad19`** — MAP-4-HQ-001/002, as instructed |
| this package | one commit on top of it; **nothing pushed** |
| engine | **`m2f6-complete`, commit `81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`** — a read-only `git archive` of the tag in `build/engine-m2f6/`, with `PROVENANCE-NOT-A-CHECKOUT.md` beside it. The checkout at `~/workplace/jrpg-engine` was not touched. |
| browser | Mozilla Firefox 153.8.0esr (`rv:153.0`), headless, over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2 |

**The accepted work is present and checked, not assumed** —
`test_map4r3.py::the_three_accepted_corrections_are_still_here` asserts the
HQ-001 per-map capacity rule, HQ-002's qualification isolation, and the new-map
palette fix. MAP-4-R2's character placement, the two save actions, every manual
and automated brush, the guide, undo and project recovery are all retained and
still covered by their own suites.

**Qualification stays off your work.** New projects created during a check run
go to `build/qualify/newprojects/`, never `projects/`; `run_all.py` hashes every
project under **both** `review/` and `projects/` before its first step and
verifies byte-identity after its last, on a failing run as well as a passing
one.

---

## 2. Two creation actions, both obvious

| | where | what it makes |
|---|---|---|
| **+ New Map** | the main toolbar | a blank map in the project you have open |
| **New Project…** | the main toolbar, and the opening screen | an independent workspace, with its first map |
| **Open…** | the main toolbar | existing projects, and the labelled demonstration |

Neither needs a terminal once Studio is running, and `./studio --project … `
still works unchanged.

**A new project is genuinely new.** It gets its own copy of the starter artwork
and the engine files a resource tree needs to compile — sprites, the character
roster, battle data — and **nothing else**: no maps, characters, doorways,
landmarks, routes, pins, stamps, history, project save or export. It contains
**no symlink at all**, so no save it performs can reach the engine checkout, the
source fixtures or another project. It lives in `projects/`, which is neither
`build/` (disposable) nor `review/` (the Executive's).

**Its first map is created in the same act**, and that is a decision rather than
a convenience: a resource tree with no maps is not something the rest of the
toolkit can open, and the alternative — making the open document nullable
everywhere — trades one honest constraint for a nullable in several hundred
places. The whole project is built in a **staging directory** and renamed into
place only when it is complete, so a refused creation leaves **no project at
all** rather than an incoherent one.

**Cancel leaves the active workspace intact**, and so does a refusal: a name
collision, a size that will not fit, or a symlink in the way all leave the
designer exactly where they were. Switching away from unsaved work asks first,
names what is unsaved, and says plainly that nothing on disk is written or
removed.

---

## 3. The New Map dialog

| control | behaviour |
|---|---|
| **Name** | a friendly display name — *Watermill Village* — with the identifier it will be stored under shown **before** creation (`watermill_village.json`). The display name is kept in editor metadata and survives a reopen. A clash gets a numeric suffix rather than overwriting anything. |
| **Type** | interior, village, wilderness, dungeon, overworld, custom. The engine has no field for any of them, so they live in `$editor` and reach the compiler never. |
| **Size** | the five presets plus Custom, in 16×16 map tiles, with the **NES screen footprint** shown (`2 × 1.6 NES screens (16×15 each)`). |
| **Initial terrain** | every metatile the project's tileset declares, each labelled with what it means — `water — water (cannot be walked on)`. Non-walkable terrain is allowed; that is the whole point of a blank water map. |
| **Tileset** | the active one, named, with the single-active-tileset contract explained and **a separate project named as the way out**. Shared artwork is never substituted or replaced. |
| **Period** | **Independent** by default. Period I, II or III persist and reload. No sibling maps are created and no time-travel link is inferred. |
| **Characters** | none, with the required empty list present. |
| **Starting position** | **Unassigned**, placed on the canvas after creation. |

### Capacity, reconciled rather than summarised

```
this map               839 bytes
its map-table entry      2
already used          2930 (4 map(s))
projected total       3771 of 8192
remaining             4421 bytes free
This size is fine.
```

The same configuration-driven calculation the capacity panel uses — the
corrected `project.size_guidance`, which enforces all five constraints from the
engine's own configuration. Nothing is hard-coded and **no preset bypasses
anything**: a preset is an offer, and one that does not fit is refused with the
arithmetic shown. When a size would have been legal in an empty project, the
dialog says so and names the three ways out:

> *This size WOULD fit an empty project. It is this project's existing maps
> that leave too little room — make it smaller, or start a separate project.*

A custom `61 × 128` is refused **before the map exists**, by the per-map budget
and not the bank, with Create disabled — HQ-001, now visible in the interface
(`evidence/studio/27-capacity-refusal.png`).

---

## 4. Set Starting Position

Press **S**, or the button in the panel. A **green ring** marks it.

* The square under the pointer is **named and judged before the click** —
  `(16,12) grass · walkable. Click to start the player here.`
* An invalid target is **explained and refused**, and the previous start —
  assigned or not — is exactly as it was: *"water is water, so the player would
  start inside it and be unable to move. Paint this square with something
  walkable first, or pick another."*
* **Cancel, undo, redo and clear** all work, each one step.

**An unassigned start survives a project save, a restart and a reopen**, and is
represented as an absence rather than an invented coordinate. Nothing picks a
fallback, erases a character, alters terrain, moves a landmark or rewrites a
route — asserted field by field. Every validator and preview handles it without
raising, and a **missing or blocked start prevents a playable export**.

A route rooted at the start gets its own finding, `ROUTE_START_UNASSIGNED`,
rather than being reported as a malformed route declaration — the route is
fine, the start is missing, and the two belong under one heading pointing at one
tool. Dependent paths are recomputed after every change, and **a path broken
for its own reasons stays broken and stays visible**: if the west approach is
underwater, moving the start does not hide it.

---

## 5. Design Mode is quiet

> **4 gameplay issues to review · Project can be saved**

One collapsed line. It counts **grouped issues, not raw checks**, and it stays
collapsed through ordinary editing — no repeated alerts, no automatic focus
changes, no canvas movement, and no failed-save indicator for something that
saves perfectly well. **Review issues** opens the full list when the designer
wants it.

**What may wait** is decided **by topic**, not by a list of codes: starting
positions, characters, routes, periods, collision and doorways. A code list was
tried first and was wrong the moment the validator grew one —
`LANDMARK_TERRAIN_DRIFT` is plainly a gameplay observation and landed in the
urgent pile purely because nobody had added it to a list.

**What is never quiet**: an actual save failure, a corrupt record, an unsafe
write, a recovery problem, and anything about capacity, artwork, map-file shape
or the project's integrity. Those are not readiness; they are the project being
in trouble, and they are reported immediately and in full. Unlinked decorative
doors remain informational. Capacity guidance stays visible.

**Nothing is dropped by being summarised.** `findings` and `issues` are
unchanged, errors and warnings are still told apart, and **Export Playable
enforces every existing gate from either mode**, hidden characters included.

Changing mode preserves project content, period, zoom, selection and undo
history — asserted.

---

## 6. Acceptance evidence

```sh
# everything, in order
python3 tools/run_all.py --engine build/engine-m2f6

# just this revision
python3 tests/test_map4r3.py --engine build/engine-m2f6
python3 tools/studio_checks.py --engine build/engine-m2f6 --only QRS
python3 tools/run_map4r3_runtime.py --engine build/engine-m2f6
```

| check | where it is demonstrated | result |
|---|---|---|
| **A · Fresh project** | browser group **R** (17), `a_new_project_inherits_nothing`, `a_new_project_survives_a_restart` | clean canvas, zero characters, nothing inherited, unassigned start, survives a restart |
| **B · Playable island** | `tools/run_map4r3_runtime.py` + `harness/qualify_map4r3_island.lua`, browser group **S** (29) | **13 of 13 in Mesen 2.1.1** |
| **C · Additional map** | browser group **Q** (43 checks), `a_second_map_keeps_everything_that_was_there`, `a_duplicate_name_…`, `the_period_actually_selected_…`, `storage_overflow_…` | ids, references and unsaved edits all survive |
| **D · Watermill case** | `design_mode_summarises_and_playable_mode_does_not`, groups **I**, **M**, **N**, **O** | grouped, quiet, saves, and full in Playable Mode |
| **E · Safety** | groups **E**, **F**, `switching_projects_refuses_over_unsaved_work`, `a_new_project_does_not_disturb_the_one_that_is_open`, `the_api_validates_every_new_field`, `tests/test_preserve.py` | prior exports, review projects and originals unchanged |
| **F · Regression** | the whole suite | 350 headless, 528 browser, three Mesen runs, responsiveness, 39 of 39 steps |

### Check B on hardware, in detail

A project Studio **created**, a map Studio **drew**, a start a designer
**clicked**, compiled and linked into a ROM and walked in Mesen:

| | |
|---|---|
| the player starts | on **(13,10)** — the square that was clicked, not a fallback |
| the drawn island | **carries** the player, every square of it |
| the water never painted over | **refuses** a step, twice |
| before that | the export was **refused** while unassigned; a start in open water was **refused**; the start was moved, undone and redone |

`evidence/map4r3/runtime-summary.json` carries the ROM's hash and every
coordinate.

### Screenshots

| | |
|---|---|
| `26-new-map.png` | the New Map dialog: every control, and the reconciled arithmetic |
| `27-capacity-refusal.png` | 61 × 128 refused before it exists, by the per-map budget |
| `28-new-project.png` | New Project, with its first map and nothing inherited |
| `29-design-quiet.png` | Design Mode: four conflicts, one collapsed line |
| `30-playable-readiness.png` | Playable Mode: the same project, in full |
| `31-player-start.png` | the start tool, naming the square before the click |

---

## 7. Defects found by these checks, and fixed

**7.1 — A blank map could not be painted on at all.** The palette lists the
map's *legend*; a new water map has one legend entry; so there was no way to
put grass on it, and the island at the centre of this assignment was
impossible. Terrain rules already allocated legend characters lazily — the
manual brush never could. The palette now offers **every metatile the project's
tileset has**, below the legend and dimmer, and adding one is a single undoable
step that paints nothing. Found by trying to write check B rather than by
reading the code.

**7.2 — `route_paths` raised on an unassigned start.** The route table
deliberately keeps a route whose start does not exist, so the readiness review
can say why it cannot be judged; the overlay that draws those routes assumed
both ends were coordinates and turned it into a `TypeError` the moment anybody
cleared a start.

**7.3 — A stale capacity answer could overwrite a newer one.** Typing a width
and then a height is two calls, and the first can land last — so the dialog
showed *"This size is fine"* for a size that had already been replaced by one
that was not. The same ordering fault the snapshot had, in one field, fixed the
same way.

**7.4 — `snapshot` set `project` twice.** The root path first, the project
status second, in the same dict literal — so the path was silently discarded and
the page had no way to know which project it was showing after a switch. Two
keys now, and the project panel names the open project.

**7.5 — A blocked start pointed at the wrong guide page.** It explained what
solid terrain is, when what the designer needed was the tool that moves the
start. Retargeted, along with every other start-related diagnostic.

---

## 8. What remains editor-only

Stated plainly, because it is what the Executive will ask.

* **Map type and period** are editor metadata. The engine has no field for
  either; nothing in `$editor` reaches the compiler.
* **A map's display name** likewise. The engine carries the identifier.
* **Landmarks, pins, stamps and the project save** remain editor-only, as
  before.
* **Doorway linking is not in this revision** — a painted door is a picture of
  a door, and Studio says so. MAP-5.
* **A new project cannot be deleted or renamed from Studio.** It is a directory
  under `projects/`; moving it aside is a file-manager job, deliberately.
* **Switching projects re-reads from disk.** Unsaved edits in memory are lost if
  you say so; Studio asks first and never writes or removes anything in the
  project it is leaving.

---

## 9. Known limitations and what was not run

* **No emulator coverage of a second map's period metadata.** Check C is
  verified headlessly and in the browser; nothing in `$editor` reaches the ROM,
  so there is nothing for Mesen to see — but the claim rests on that reasoning,
  not on a run.
* **The island demonstration uses one island.** A map with several disjoint
  landmasses, or a start on an island the player cannot leave, is not covered:
  terrain-only reachability would report it, and no check asserts that it does.
* **`projects/` is protected, not backed up.** The suite verifies it is
  untouched; nothing copies it anywhere.
* **The responsiveness figures are from one host** (§1), and were not re-taken
  for this revision — the interface gained dialogs, not canvas work. The tool
  is in `run_all.py` for any host to re-run.
* **The starter tileset is the toolkit's own provisional artwork**, copied. It
  is not new art and implies no art decision; a project that wants different
  artwork edits its own copy, which is why the copy exists.
* **No cross-period creation.** New Map takes a period; it does not create the
  other two. MAP-7.

---

## 10. Decisions needing Executive attention

1. **An unassigned start is the default for every new map** (§0). It makes a
   new project unexportable until the designer places the player. That is
   deliberate and it is the biggest behavioural change in this revision; if you
   would rather a new map arrived with a start somewhere plausible, say so and
   it becomes a checkbox in the dialog rather than a reversal.
2. **New projects live in `projects/`.** Not `review/`, not `build/`. The
   qualification suite now treats both `review/` and `projects/` as the
   Executive's and verifies neither changes.
3. **Map type is metadata and nothing else.** If a type should eventually
   *mean* something — default tileset, default size, a different starter — that
   is a design decision and MAP-5's or later.
