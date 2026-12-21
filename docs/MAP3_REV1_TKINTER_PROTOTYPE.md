# MAP-3 Rev 1 — the Tkinter prototype stage

> **SUPERSEDED as a closure package by MAP-3 Rev 2**, which retires D4 and
> redirects new interface work to a local browser application. This document is
> retained because the work it records is retained: the MAP2-R1 fix, the
> portable write path, `nesmap/gestures.py`, the shared undo timeline and the
> independent review copy all carry forward unchanged, and the Tkinter editor
> remains as a prototype with its regression evidence. **Sections 3 (D4) and
> 5.5 (OS launchers) are withdrawn**; see `MAP3_STUDIO_REPORT.md`.

**Visual map editor, Tkinter stage · includes MAP2-R1 (linked-directory
isolation) · base `2cdb5f2` · 21 December 2026 · Engineering agent: Claude
Code**

Companions, all retained as baseline evidence:
**[MAP-2](MAP2_REPORT.md)** · **[MAP-1](MAP1_REPORT.md)** ·
**[capacity note](MAP1_CAPACITY_NOTE.md)** · **[MAP-0](MAP0_DECISION_PACKAGE.md)**.

**The runnable review package is [`review/START-HERE.md`](../review/START-HERE.md).**

---

## 0. Summary

| | |
|---|---|
| **MAP2-R1** local copy through a linked directory | **CLOSED** |
| **D4** native Windows 11 | **implementation done and tested; VERIFICATION PENDING — no Windows host** |
| visual editing workflow | built; driven end to end |
| acceptance walkthrough | **PASS** |
| headless tests | **177** (61 MAP-0 + 40 MAP-1 + 51 MAP-2 + **25 MAP-3**) |
| driven-UI steps | **180** (44 + 62 + **74**), Xvfb, kept separate |
| Mesen checks | **97** (29 + 21 + 17 + **30**) |
| `run_all.py` | **25 of 25 steps** |
| production sources | **unchanged** — engine `git status` clean throughout |

**Three further defects surfaced while building this and are reported in §4.**

---

## 1. Revisions

| | |
|---|---|
| toolkit base | `2cdb5f2` |
| engine | `2e746a18a67477fde58863e6c1812efd7851c316`, `m2f5-complete-21-g2e746a1`, branch `m2f6-resonance`, clean, 21 ahead of `origin/main` |
| ROM config | `config/engine-demo.json`, map format 4, tileset format 1 |
| acceptance ROM | `b502c5264446e7bc294b575c74e13d687970470dbbbe2774f8c3f2da75bea7ed` |
| host | Linux, Python 3.15.2 (toolkit) / 3.10.12 with Tk 8.6 under Xvfb (UI) |

---

## 2. MAP2-R1 — local copy through a linked directory

### 2.1 Reproduced exactly as reported

```python
fixture/tiles -> ../shared          # a symlinked DIRECTORY
shared/tile   == b"old"
stage_and_promote(write "new" to tiles/tile, shared_policy="localize")
```

At `2cdb5f2`:

```
ok            : True
promoted      : True
shared listed : ['tiles/tile']
link remains  : True
shared/tile   : b'new'          <-- the original was changed
```

**Why.** MAP-2's `localize` rewrote a linked **leaf**. A linked **parent** was
left in place, and `atomic_write_bytes(live_root / "tiles/tile")` resolves
through it — the temp file was created in `shared/` and `os.replace` replaced
`shared/tile`. The leaf-only `shared_paths` check reported the path as shared
and then did nothing about it.

### 2.2 The fix: replace the LINK, not the leaf

`export.localize(root, link_rel, journal)`:

* a linked **file** becomes a real file with the same bytes;
* a linked **directory** becomes a real directory holding copies of
  **everything the target held** — siblings intact, which matters because
  `tiles/` may hold twenty sheets and one is being edited;
* the swap is **journalled before it happens**: the replacement is built under
  a temporary name, the link is renamed aside, the replacement is renamed into
  place, and only then is the old link removed. `recover` puts the link back if
  the sequence was cut in the middle.

A directory cannot be `os.replace`d onto a symlink — `rename(2)` refuses a
directory onto a non-directory — which is why the link is moved aside rather
than overwritten.

`shared_paths` now tests **every component of the path**, not just the last,
and reports which link is responsible.

### 2.3 Proved on every shape the assignment names

| link shape | original after | link after | siblings | leftovers |
|---|---|---|---|---|
| linked parent directory | **`old`** | gone, real dir | intact | none |
| linked file leaf | **`old`** | gone, real file | intact | none |
| nested links (link → link → dir) | **`old`** | gone, real dir | intact | none |
| ordinary directory | — | n/a | intact | none, and **not reported as shared at all** |

And on all four outcomes:

| outcome | result |
|---|---|
| **success** | original unchanged; the link is replaced by an independent copy |
| **refusal** (a gate says no) | original unchanged, **and the link is still a link** — localization happens only after every gate passes |
| **interruption** (`fail_at="before_replace"`) | original unchanged mid-flight **and** after recovery; recovery completes the validated set |
| **recovery** | journal cleared, tree compiles |

**The real case, not just the bench:** the MAP-0/1 fixture links the engine's
own `tilesets/village.json`. A test attempts to edit it, is refused by default,
succeeds with `localize`, and asserts **the engine's own tileset is
byte-identical** afterwards. The `battle/` link, untouched by that save, is
**left exactly as it was**.

### 2.4 Unknown policies, and cross-tree writes

* `shared_policy="localise"` (a plausible misspelling) **raises** rather than
  falling through to a default that writes.
* **Cross-tree follow is distinct from a global edit**, which MAP-2's wording
  conflated:
  * a **global edit** is editing an asset many metatiles, cells or periods
    share *inside one project* — ordinary, safe, fully journalled, and what the
    art panel does when it paints a tile;
  * a **cross-tree follow** writes *through a link into another project*. It is
    not journalled, because the target is outside this transaction's tree.
* **It is disabled** unless `allow_cross_tree_follow=True` is passed as well as
  the policy. **The review build never passes it** and the editor does not
  offer it: `_ask_local_copy` offers a local copy or nothing. **D9 stays
  open.**

### 2.5 Additions, changes and removals

MAP-2 reported two categories; the result now carries `added`, `modified` and
`removed` separately — a new resource is not a change to an old one, and the
destructive gate judges them differently. A **removal** is refused: promotion
adds and replaces, it does not delete.

### 2.6 The full gates on every editor export

`compiler.default_gates` is still `[destructive, validation, compiler]`, built
by default, and the editor cannot omit it. Re-asserted on the MAP-3 path: an
unreachable required route is refused at the **validation** gate with **every
live hash unchanged**. Proved again through the widgets in §5.

---

## 3. D4 — native Windows 11

### 3.1 The reported defect

`atomic_write_bytes` called `os.open(path.parent, os.O_DIRECTORY)` **after**
`os.replace`. Windows has no `O_DIRECTORY` and refuses `fsync` on a directory
handle, so on Windows **every single write would have raised `AttributeError`
after the data had already landed** — the save would have succeeded and the
editor would have reported a failure.

### 3.2 The fix

* `export.CAN_FSYNC_DIR` is computed once from `hasattr(os, "O_DIRECTORY")`.
* `export.fsync_dir` returns **whether it actually happened** rather than
  assuming, and swallows `OSError` as well as the missing attribute.
* `atomic_write_bytes` returns a report: `{"file_fsynced", "dir_fsynced", …}`.
* `export.durability_note()` states what the platform can promise. Where a
  directory cannot be fsynced it says so, and says what **is** still true:
  *"the replacement is still ATOMIC — a reader sees the old bytes or the new
  ones, never a mix — and recovery still works, because the journal is written
  the same way."*
* **`WriteFailure` carries `after_replace`**, distinguishing a failure before
  the replacement (the target is untouched; retry freely) from one after it
  (the new bytes are in place and only the durability flush did not finish; a
  rollback would undo a write that succeeded).

### 3.3 Tested, including the missing flag

`tests/test_map3.py` deletes `os.O_DIRECTORY`, reloads the module, and asserts
that a write still lands atomically, that `dir_fsynced` is `False`, that the
note says so, and that **a whole journalled promotion still completes**. The
module is restored afterwards. A pre-replacement failure and a symlinked target
are both asserted to report `after_replace == False` with the target untouched,
and an injected interruption mid-promotion still recovers the whole set.

### 3.4 D4 record — **VERIFICATION PENDING**

| | |
|---|---|
| OS | **Not run on Windows 11.** No Windows host was available in MAP-0, MAP-1, MAP-2 or MAP-3. |
| what WAS run | Linux, Python 3.15.2 (toolkit) and Python 3.10.12 / Tk 8.6 under Xvfb (UI). `sys.platform == "linux"`, `CAN_FSYNC_DIR == True`. |
| what was run FOR Windows | the missing-`O_DIRECTORY` path, by removing the flag and reloading the module; the pre/post-replacement distinction; an injected interruption. These exercise the Windows code path on Linux. **They are not a Windows test.** |
| Windows junctions | **not verified.** A junction is a reparse point; `os.path.islink` reports `True` for one on Python 3.8+, so `shared_paths` should detect it and `localize` should materialize it — but *should* is not *does*, and this needs a Windows host. |
| what is still due | launch, paint, undo, redo, save, exit, reopen with the saved change visible, plus the pixel-art change through the same save path, on Windows 11. The launcher `review/Edit-Watermill.cmd` and the walkthrough in `review/START-HERE.md` are the script for it. |
| to record when run | OS build, Python version, Tk version, engine path, each step and its result |

**Xvfb is separate evidence and is not offered as a substitute.** It is
recorded on its own at `evidence/gui/`, `evidence/map2/gui/` and
`evidence/map3/gui/`.

---

## 4. Three further defects found while building this

1. **Undo could rewrite a document nobody was looking at.** An edit's closures
   mutate the `MapDocument` they were made from. Switching maps and then
   undoing a map edit silently rewrote the closed document: the change vanished
   and the open map was untouched. **Fixed** — every map edit carries a
   `scope`, and the editor opens that map before applying or reverting it, so
   undo takes back the last thing the author did wherever they did it.
2. **Undo across a save was unsound.** A successful save reloads the tree and
   replaces the document objects those closures mutate, so every recorded
   "before" referred to bytes no longer on disk. **Fixed** — a successful save
   clears the timeline. The saved state is the new baseline.
3. **The MAP-3 rewrite dropped the AI-proposal UI.** `pending_proposal`,
   *Load proposal* and *Apply proposal* were lost when the editor was
   restructured, which would have silently retired a MAP-1 guarantee the
   assignment requires be preserved. **Caught by the retained MAP-0/1 UI
   driver, restored**, with its own pane, its red overlay on the cells a
   proposal would change, and the staleness refusal intact.

A fourth, in the harness: the emulator's walker could not route around the mill
and stopped at the roof. **Fixed by passing the route the toolkit analysed** —
which turns the emulator run into a *check on the analysis*: if the computed
path is not walkable on hardware, the run fails and names the step.

---

## 5. The visual editing workflow

### 5.1 Browser, previews, selectors, state, coordinates, view

* **Illustrated metatile browser** — every metatile in the open map's legend,
  drawn, with its character, name, collision class, terrain and palette.
* **Brush preview** at 4× beside the browser, with its collision and terrain.
* **Map and period selectors** — the period selector lists the periods of the
  open map's *place*; a map that is not a period of anything says so rather
  than offering an empty list.
* **Unsaved state** in three places: beside the selectors (`UNSAVED: map,
  art`), in the window title (`*UNSAVED*`), and in the history pane.
* **Coordinates** bottom-left: cell, legend character, metatile name, collision
  class and any landmark on it — **correct at any zoom and any scroll**, which
  is asserted both headlessly (`gestures.cell_from_canvas`) and through the
  widgets at 3× on a scrolled view.
* **Pan** — middle-drag or hold space and drag. **Cursor-centred zoom** —
  Ctrl+wheel, or `-`/`+`; the cell under the pointer stays under it.
  **Fit map**, **1:1 native scale**, **grid toggle**, and a **16 × 15 screen
  preview** drawn as the initial view's rectangle.
* **Laptop reachable** — three short toolbar rows and abbreviated labels,
  because a single row ran off the right edge at 1366 × 768 (measured: the
  *Move landmark* button was half cut off). Minimum window 1024 × 620; the
  side panels are in a paned window the author can drag narrower. The driven
  run is performed at **1366 × 768**. Full wording lives in **help**.

### 5.2 Tools

| tool | behaviour |
|---|---|
| **pencil** | a drag paints a continuous stroke — Bresenham between motion events, so a fast diagonal has no gaps |
| **eyedropper** | picks up the brush under the cursor (also right-click, in any tool) |
| **rectangle** | drag two corners, either direction; previewed as an outline until release |
| **fill** | contiguous, **from the clicked cell** |
| **select** | drag a box; **Ctrl-C** copies, **Ctrl-V** previews a paste, click places it, **Escape** cancels |

**Every gesture is one undoable operation** — asserted for the stroke, the
rectangle, the fill and the paste. **Boundaries are explicit**: a drag off the
edge is clamped, a paste that overhangs is **clipped and says how many cells it
dropped**, and a fill seeded outside returns nothing rather than raising. A
paste whose characters the target map's legend does not define is refused by
name.

**D10 is fixed.** The tile editor's fill had no seed — it flooded from (0, 0)
unconditionally, so filling a shape anywhere else was impossible and the button
was a trap. One seeded `gestures.flood` now serves the map editor and the tile
editor, because the two were always the same problem. Proved on a diamond: from
(0, 0) six pixels, from (4, 4) forty, and the two do not overlap.

**Undo is consistent across art and map edits** — `document.History` is one
timeline both windows push to, and `undo` walks the single sequence in the
order things happened. Asserted headlessly by interleaving a map edit and an
art edit, and in the driven run by a pixel fill landing on the same timeline as
the map strokes.

### 5.3 Overlays and diagnostics

Toggles for **collision, spawn, entrances, transitions, NPCs, landmarks,
declared routes** and the **16 × 15 screen**. Routes are drawn as their shortest
walk, green for a required route that walks, **red for one that does not**,
orange for a declared gate.

**Reachability is identified honestly.** The status line says: *"routes: N of M
walk. TERRAIN-ONLY reachability — a solid NPC in a one-tile gap can still block
one in play."* The caption was moved off the canvas because drawn at the origin
it covered the map's own top-left corner.

**Selecting a diagnostic centres its cell** — switching map first if the
finding belongs to another one — and flashes it.

**Landmark editing is preserved and deliberate.** *Landmark…* asks which one,
moves it to the hovered cell, and **names the terrain it is moving onto** in
the confirmation, because a landmark on water is usually the mistake. Nothing
is synchronised: the other periods keep their own.

Object authoring, automatic terrain rules and full period comparison are **left
to MAP-5, MAP-4 and MAP-7**, and `review/START-HERE.md` §6 says so to the
Executive.

### 5.4 Capacity

Shown from the active compiler profile, four budgets apart:

```
  tiles             39 of 128    89 free   (the background pattern table holds 256
                                            tiles, but the production font is written
                                            at tile 128 and the compiler refuses a
                                            tileset that reaches it)
  metatiles         20 of 256   236 free   (a map cell stores a one-byte metatile index)
  background CHR   624 of 2048 1424 free bytes
  (RESMAP map bytes are a SEPARATE budget in another bank)
  map bank: 2930 of 8192 bytes (35.8%), 5262 free -- 4 maps plus a 8-byte map table
```

The art fixture's authored figures — **40 of 128 tiles, 21 of 256 metatiles,
640 of 2,048 CHR bytes** — are the ones the assignment quotes, and are what the
editor shows after the Period III variant is applied. The review copy before
any edit shows 39 / 20 / 624. **No silent renumbering**: metatiles are appended,
never inserted, and reordering them is an error.

### 5.5 Launching, dependencies and the review copy

* **`review/Edit-Watermill.cmd`** (Windows) and **`review/edit-watermill.sh`**
  (Linux/macOS) — find Python, **check Tk**, locate the engine (environment
  variable, two conventional siblings, then ask), make the writable copy on
  first run, and launch.
* **Actionable diagnostics**: each failure names the cause and the fix —
  *"reinstall from python.org and keep tcl/tk and IDLE ticked"*,
  *"`<path>` does not look like the engine checkout: tools/gen_world_assets.py
  is not in it"*.
* **`tools/make_review_copy.py`** makes `review/watermill-review`
  **materialized** — no symlink anywhere in it, asserted — so no save it ever
  performs can reach the engine or another project whatever is clicked. It
  validates and compiles the copy before handing it over, and **refuses to
  overwrite a copy that has edits** unless `--force`.
* **A failed save retains edits and distinguishes a draft from a live export.**
  The refusal names the check, the live resources are untouched, the edits stay
  open, and the offered draft carries `DRAFT-NOT-A-RESOURCE-TREE.md` saying why
  it was refused and not to compile it.

---

## 6. Acceptance

### 6.1 Through the widgets — 74 of 74

`tools/gui_map3.py`, Xvfb at 1366 × 768, driving the real `EditorApp` with real
Tk events. Captures: `evidence/map3/gui/01`–`09`.

| step | result |
|---|---|
| Period II open, period selector shows `2: watermill_ii` and offers all three | ✓ |
| fit / 1:1 / 3× / every overlay | ✓ |
| **scrolled to 25 %, 30 % at 3×**, hover (20, 19) → readout reads `( 20, 19)` | ✓ |
| eyedropper at 3× on a scrolled view | ✓ |
| pencil drag of five cells → **one** history entry; one undo takes it back | ✓ |
| rectangle 5 × 4 → one entry | ✓ |
| fill from (25, 21) spreads, **does not cross the river or the path**, undoes | ✓ |
| select 3 × 2, copy, paste **preview**, Escape → nothing written | ✓ |
| paste committed → one entry | ✓ |
| **move the bridge to row 7** → the validator objects: the landmark is still on row 12 | ✓ |
| **move both landmarks** deliberately → clears | ✓ |
| **inspect the route** → all required routes walk; the mill door is now **31 steps** instead of 21 | ✓ |
| **undo** everything, **redo** everything, landmarks included | ✓ |
| **save** → passes every gate; **only `maps/watermill_ii.json` written** | ✓ |
| **close and reopen** → the saved change is visible; the timeline was cleared | ✓ |
| **Periods I and III and the interior byte-identical** | ✓ |
| **remove Period I's only crossing → REFUSED** by the validator, `ROUTE_UNREACHABLE`, **every live hash unchanged**, edits retained, labelled draft written outside the tree | ✓ |
| selecting the diagnostic reports its cell | ✓ |
| **restore the crossing** → Period I back to its authored bytes | ✓ |
| **a pixel change through the same save path** → seeded fill at (1,1) on the shared timeline, saved, `tiles/watermill.tiles` written | ✓ |

### 6.2 On hardware — 30 of 30

`tools/run_map3_acceptance.py` takes that tree, moves the bridge and its
landmarks through the real gates, repaints the bridge plank, links a ROM
(`b502c526…`) and runs it under Mesen 2.1.1, authentic execution.

* **Graphics from the running PPU** — the background pattern table read at
  `$0000 + index × 16` and compared byte-for-byte with what the editor drew,
  including the repainted plank:

  | tile | index | pattern verified |
  |---|---:|---|
  | `plank_l` | 12 | `ffffffffffffffffff81ff81ff81ff81` |
  | `rail_l` | 14 | `ffffff007e007e00ff8100ff81ff81ff` |
  | `bank_dry` | 10 | `ffffffffffffffffddbbde77dbb7dd6b` |
  | `grass_a` | 1 | `ffefffbefffbff7d0010004100040082` |

* **Traversal** — the moved bridge carries the player across all four river
  columns on row 7.
* **Water collision** — a step north and a step south off the middle of the new
  bridge are both refused, and **the old row 12 refuses a step from the west
  bank**, which a crossing test alone cannot show.
* **Transitions** — the **31-step route the toolkit analysed** is walked step by
  step and **every step was walkable**; the mill door arrives in the interior
  and the return door comes back to Period II on the authored row.
* Periods I, III and the interior **byte-identical** through the whole run.

Captures: `evidence/map3/rom/authentic/`. Views at native scale and 3× in
`evidence/map3/views-native/` and `evidence/map3/views/`.

---

## 7. Implementation versus tests actually run

### 7.1 Implemented

`nesmap/export.py` (localize, journalled link swap, portable durability,
added/modified/removed, policy validation, cross-tree gating) ·
`nesmap/gestures.py` (new) · `nesmap/document.py` (`History`, edit scope) ·
`nesmap/editor.py` (rewritten: browser, selectors, tools, overlays, capacity,
diagnostics, proposals, landmark move, draft) · `nesmap/artpanel.py` (seeded
fill, shared timeline) · `tools/make_review_copy.py` (new) ·
`review/Edit-Watermill.cmd`, `review/edit-watermill.sh`,
`review/START-HERE.md` (new) · `harness/qualify_map3_accept.lua` (new).

### 7.2 Run, with counts

| suite | checks | where |
|---|---:|---|
| MAP-0 headless, retained | 61 | this host |
| MAP-1 headless, retained | 40 | this host |
| MAP-2 headless, retained | 51 | this host |
| **MAP-3 headless, new** | **25** | this host |
| MAP-0/1 UI, retained | 44 | Xvfb, 1366 × 768 |
| MAP-2 UI, retained | 62 | Xvfb, 1366 × 768 |
| **MAP-3 UI, new** | **74** | Xvfb, 1366 × 768 |
| Mesen: MAP-0/1 fixture | 29 | container |
| Mesen: MAP-1 edited | 21 | container |
| Mesen: MAP-2 art | 17 | container |
| **Mesen: MAP-3 acceptance** | **30** | container |
| `run_all.py` | 25 steps | this host |

### 7.3 Not run

| not run | why |
|---|---|
| **Windows 11 launch, paint, undo, redo, save, exit, reopen** | **no Windows host.** §3.4 is the record; the launcher and `review/START-HERE.md` are the script. |
| **Windows junctions** | needs a Windows host. `os.path.islink` reports `True` for a junction on Python 3.8+, so detection and materialization should work — *should*, not *does*. |
| A hands-on comparison in Tiled's UI | not installed, no display; interchange was not expanded. |
| Automatic terrain rules, object authoring, period comparison | MAP-4, MAP-5, MAP-7. |
| Runtime bank changes, compression, dynamic gates, map migration | not authorized. D1 stays with Engine Headquarters. |
| Final artwork approval | out of scope. |
| A human usability trial of the editor | the walkthrough is written for one; nobody has walked it but the driver. |

---

## 8. Known limitations

| | |
|---|---|
| **D1** capacity beyond one 8 KiB bank | OPEN — Engine Headquarters. Nothing implemented. |
| **D2** period-aware destinations | OPEN — MAP-7. |
| **D4** Windows 11 | **OPEN — implementation and platform tests done, verification pending.** |
| **D9** cross-tree writes | OPEN. **Disabled** in the review build and in the editor; reachable only through the API with an explicit flag, because an interruption part-way is not recoverable. |
| **D7** gated exits are a declaration, not a mechanism | OPEN — MAP-5. |
| **D8** NPC blocking is outside route analysis | OPEN, and now stated in the editor's own status line. |
| **D11** *new* — undo is cleared by a successful save | **By design, stated.** Every recorded "before" refers to bytes no longer on disk and the document objects are replaced. Undo-past-save would need the history to hold content rather than closures. |
| **D12** *new* — the editor validates and compiles the whole set on every save | A four-map tree takes well under a second. A fifty-map tree will not. Nothing paginates yet. |
| **D13** *new* — the paste clipboard holds legend characters, not metatiles | Pasting between maps works only where both legends define the same characters; it is refused by name otherwise rather than guessed. |
| **D6** `palette_demo.json` reflows on save | OPEN, harmless, whitespace only. |

---

## 9. What was preserved

* The engine checkout's working tree is **clean**, before and after
  (`git status --porcelain` empty at `2e746a18`).
* `assets/world` was **never written**. A test attempts the one edit that could
  reach it and asserts the engine's own tileset is byte-identical afterwards.
* `fixtures/watermill` and `fixtures/watermill-art` are **retained as
  regression fixtures** and re-run by `run_all.py`; the Executive edits
  `review/watermill-review`, a separate materialized copy.
* `palette_demo` and `expanse` regression coverage is untouched.
* All build output went to `build/`; every working tree was a copy.
* The approved workflow is intact: **the AI proposes, the Executive disposes** —
  and the proposal UI, briefly lost in the rewrite, is back.

---

## 10. Reproducing it

```sh
python3 tools/run_all.py --engine ~/workplace/jrpg-engine     # 25 steps

python3 tests/test_map3.py            --engine <engine>       # 25 tests
python3 tools/make_review_copy.py     --engine <engine>
python3 tools/run_map3_acceptance.py  --engine <engine>       # ROM + Mesen

# the driven UI, under Xvfb
python3 tools/gui_map3.py --engine <engine> \
    --root review/watermill-review --out evidence/map3/gui

# the review build, on any host with Tk and a display
review/Edit-Watermill.cmd        # Windows
review/edit-watermill.sh         # Linux, macOS
```
