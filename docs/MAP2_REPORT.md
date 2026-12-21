# MAP-2 closure package

**Tileset and pixel art editor · includes the MAP-1 save corrections R1 and R2 ·
base `3c98201` · 21 December 2026 · Engineering agent: Claude Code**

Companions: **[MAP-1 closure](MAP1_REPORT.md)** · **[Engine HQ capacity
note](MAP1_CAPACITY_NOTE.md)** · **[MAP-0 decision package](MAP0_DECISION_PACKAGE.md)**,
all retained as baseline evidence.

---

## 0. Summary

| | |
|---|---|
| **R1** required-route errors block live export | **CLOSED** |
| **R2** live files protected during staging and interrupted writes | **CLOSED** |
| test counts | **61 MAP-0 + 40 MAP-1 + 51 MAP-2 headless = 152**; **44 + 61 driven-UI steps**; **29 + 21 + 17 Mesen checks** |
| `run_all.py` | **22 of 22 steps** |
| production sources | **unchanged** — engine `git status` clean, `assets/world` never written |
| D1 | stays with Engine Headquarters; no runtime banking, compression, dynamic gate or map migration implemented |
| D4 | **still due** — Windows 11 launch/paint/undo/save/reopen; no machine |

**Both findings were real and both were mine.** R1 and R2 are quoted below
against the code at `3c98201`, fixed, and then demonstrated by driving the
actual editor and by injecting real failures. **Three further defects surfaced
while doing it** — one of them another path into the engine checkout — and are
reported in §5.

---

## 1. Revisions

| | |
|---|---|
| toolkit base | `3c98201` (`main`) |
| engine | `2e746a18a67477fde58863e6c1812efd7851c316`, `m2f5-complete-21-g2e746a1`, branch `m2f6-resonance`, clean, 21 ahead of `origin/main` |
| ROM config | `config/engine-demo.json`, map format 4, tileset format 1 |
| MAP-2 art ROM | `f9ab0fe0bc2d9da0663428494e090ff23f6ec27770ea32b1ba1a57145def4e71` |

---

## 2. R1 — required-route errors block live export

### 2.1 The finding, quoted

At `3c98201`, `nesmap/editor.py`:

```python
result = self._validate_with(self.doc.map)
if not result["ok"]:
    if not self.messagebox.askyesno("Validation failed", "… Save anyway? …"):
        return
…
res = compiler.staged_export(write_fn, self.resource_root, self.engine)
…
    res = compiler.staged_export(write_fn, self.resource_root,
                                 self.engine, allow_destructive=True)
```

**Both `staged_export` calls omit `precheck=`**, so the validation gate was not
in the export at all, and "Save anyway?" was therefore load-bearing: the engine
compiles terrain that strands a required exit, so a broken route reached live
resources. `compiler.toolkit_precheck` also **closed over the LIVE tileset**,
which was harmless while only maps were editable and wrong the moment MAP-2 let
the tileset be edited.

### 2.2 What changed

**The gate list is built by default and cannot be omitted.**
`compiler.default_gates(engine, live_root, allow_destructive)` returns
`[("destructive", …), ("validation", …), ("compiler", …)]` and
`staged_export` uses it unless a caller passes an explicit list. There is no
longer a `precheck=` argument to forget.

| gate | answers | relaxable |
|---|---|---|
| `destructive` | *does this throw authored work away?* needs both states | `allow_destructive=True`, **and nothing else** |
| `validation` | *is the result legal by the toolkit's rules?* routes, periods, capacity, **and the tileset** | **not relaxable** |
| `compiler` | the engine's own asset compiler | **not relaxable** |

* **The validation gate reads the STAGED tileset and the STAGED tile sheet**,
  so a metatile added in the same save validates against the art it is about to
  be compiled with. Asserted by a test that adds a metatile and uses it in one
  save.
* **A destructive confirmation authorises the destructive edit only.** Accepting
  it re-runs the export with `allow_destructive=True`; gates 2 and 3 still run.
* **A shared-artwork confirmation chooses local copy or global edit**, and
  nothing else. A global edit needs *two* answers: decline the local copy, then
  confirm the global edit by name.
* **A validation or compiler refusal has no override.** The editor offers a
  **draft outside the live resources** instead, carrying
  `DRAFT-NOT-A-RESOURCE-TREE.md` which states why it was refused and says not
  to compile it.
* **Warnings never refuse.** `error` refuses, `warning` is a design question
  (an open gate, a drifted landmark, an appearance variant), `info` is an
  observation. The fixture carries two landmark warnings and still exports.
* **Every refusal is attributed**: the result carries `stage`, and the editor's
  dialog says *"Refused by the toolkit's validator"*, *"…by the engine's asset
  compiler"*, *"…by the destructive-edit check"*, etc.

### 2.3 Driving the actual editor — 61 of 61 steps

`tools/gui_map2.py`, under Xvfb, building the real `EditorApp` and `ArtPanel`
and synthesising real Tk events. **Every offered confirmation is accepted** —
`FakeBox.answer = True` for the whole R1 section — because a save that can be
pushed through by clicking Yes is the defect.

| scenario | result |
|---|---|
| paint water over the bridge row (compiler-valid, route-breaking), then Save | **refused**, attributed to *the toolkit's validator*, message contains `ROUTE_UNREACHABLE` |
| live hashes afterwards | **every one unchanged** (`export.tree_hashes` over the whole tree) |
| the unsaved edits | **retained** — `doc.dirty` true, `(15,12)` still `~` |
| the draft that was offered | written **outside** the live tree, labelled, naming `ROUTE_UNREACHABLE` |
| the same edit **plus** dropping NPCs, Save | the destructive dialog **does not appear**: validation refuses first. No sequence of accepted dialogs reaches a live write |
| a purely **destructive and valid** save | the dialog **does** appear, accepting it **promotes** — the legitimate path still works |
| a **forced stale proposal**, override accepted, Save | the override applied the proposal as asked, and the save was **still refused by the validator**; live hashes unchanged |
| Period III with its sealed loft | **validates**; the gated route reports *closed as declared* |
| **the successful control** | asks nothing, promotes, and `changed == ["maps/watermill_ii.json"]` — only the edited map |

Captures: `evidence/map2/gui/01–04`.

---

## 3. R2 — live files protected during staging and interrupted writes

### 3.1 The findings, quoted

At `3c98201`:

1. `nesmap/compiler.py`: `shutil.copytree(resource_root, staged, symlinks=True)`
   — **staging preserved symlinks**. The MAP-0/1 fixture links the engine's
   `tilesets/village.json`, and `pathlib.write_text` **follows a symlink**, so a
   staged tileset edit would have written **into the production engine
   checkout**.
2. `nesmap/compiler.py`: `write_fn(resource_root)` — **promotion re-ran the
   writer**, so the promoted bytes were re-derived, not the ones that passed.
3. `nesmap/engineio.py`: `target.write_text(text)` — **not atomic**. An
   interruption between truncate and write leaves a zero-length map.

### 3.2 What changed — `nesmap/export.py`

* **Staging materializes.** `materialize()` resolves every symlink and copies
  the content, so the staged tree contains **no symlink at all** (asserted) and
  nothing in it can point out. A broken link refuses staging rather than
  surprising a later read.
* **`save_map` is atomic and refuses symlinks.** `write_text_atomic` writes a
  temp file **in the target's own directory**, `fsync`s it, `os.replace`s, then
  `fsync`s the directory — without the directory fsync the rename itself can be
  lost. A path that *is* a symlink is **refused**, because local-copy-or-global-
  edit is the author's decision.
* **Promotion copies the validated bytes.** The writer runs **once**, in the
  staging area (asserted by recording its call), and promotion copies the
  staged bytes whose hashes were taken. The promoted file's sha256 equals the
  reported hash.
* **A recoverable transaction.** Phase 1 writes each new file to a journal
  sidecar and backs up the current live bytes; phase 2 marks the journal
  `committing` and `os.replace`s each target. A journal found `prepared` is
  discarded (nothing was touched); one found `committing` is **completed
  forward**, because the new set is the validated one; a replace that fails
  **rolls back** from the backups.
* **Recovery runs before any read.** `engineio.resource_root_maps` and
  `resource_root_tileset` call `export.recover` first, which is what makes "no
  mixed version is exposed to compilation" a fact rather than a likelihood.
* **Source drift is detected.** Live hashes are taken at stage time and
  re-checked before promotion; a concurrent edit is refused at the
  `source_drift` gate rather than silently discarded.
* **Shared artwork is a decision.** `shared_policy` is `refuse` by default,
  with `localize` (replace the link with this tree's own file; the original is
  untouched) and `follow` (write through — a global edit).

### 3.3 Failure injection — all four points recover coherently

`tools/run_map2_r2.py`, two interdependent maps per transaction:

| injected at | on disk before recovery | journal | after the ordinary read path | the two maps agree | engine compiles |
|---|---|---|---|---|---|
| `prepare` | 0 files differ | `prepared` | 0 differ (discarded) | ✓ | ✓ |
| `before_replace` | 0 files differ | `committing` | **both** new | ✓ | ✓ |
| `after_first` | **1** file differs | `committing` | **both** new | ✓ | ✓ |
| `between_files` | **1** file differs | `committing` | **both** new | ✓ | ✓ |

The `after_first` and `between_files` rows are the mixed-version case: one file
had landed, and after recovery **both** are new. The journal is cleared in every
case and the recovered tree compiles.

**Controls.** A clean save promotes and a reopen finds `recovery: none`. A
tileset edit in the linked MAP-0/1 fixture is **refused at the `shared` gate**
by default; with `localize` it promotes, the link becomes this tree's own file,
and **the engine's own tileset is byte-identical**.

### 3.4 The recovery boundary

Shipped as `export.RECOVERY_BOUNDARY` and asserted by a test, so it travels
with the code. In brief —

**Guaranteed:** a promotion lands completely or not at all as seen by any read
that goes through `recover`; no mix of old and new interdependent resources
survives recovery; previous good data is preserved on a failed save; a symlink
is never written through.

**Not guaranteed:** atomicity across filesystems (the journal and temp files are
created inside the tree so `os.replace` stays on one); protection from a writer
that changes a file *during* the replace sequence (a concurrent edit before it
is detected and refused); recovery from filesystem or hardware corruption, or a
filesystem whose rename is not atomic.

---

## 4. The visual authoring workflow

### 4.1 Opening authored artwork without losing it

`art.TileSheet` keeps **the file's own lines** and splices edits into them.
This matters because the engine's `village.tiles` carries a 25-line header
**and section comments interleaved between tiles** — a `{name: rows}` dict
cannot put either back.

* Both sheets (the engine's and the fixture's) **re-emit byte-identically**.
* A one-pixel edit produces **one changed line** of diff.
* A round of add / rename / remove leaves **every comment intact** and the
  sheet parseable.
* A test asserts that the dict-based re-emit **does** lose comments, so nobody
  reverts the class.

The checked-out compiler and `config/engine-demo.json` are the authority for
limits throughout; `validate.check_tileset` mirrors
`gen_world_assets.validate_tileset` and the compiler still gates.

### 4.2 The pixel editor

Indexed 8×8 pencil, right-click colour picker, flood fill, clear, undo/redo
(**a stroke is one undo step**), grid toggle, and a **native-scale preview**
repeated 3×3 — because an 8×8 tile at 24× magnification always looks
deliberate and only 1:1 shows a texture that shimmers.

The palette swatches show the **selected background palette** and name entry 0
as the **universal backdrop**. `UNIVERSAL_COLOUR` is an error when the four
palettes disagree on it, because the hardware has one of it and four values
render as whichever was written last.

**Changing a palette does not touch indexed pixel data** — asserted: the
metatile's pixel indices are identical before and after, and only the colours
differ.

### 4.3 The metatile assembler

Four **named** quadrants (tl, tr, bl, br — asserted against the encoder, not a
comment), palette, collision and the supported terrain set from the engine's own
tables. The assembled 16×16 is shown **beside its neighbourhood on the open
map**, because a metatile in isolation cannot show a seam. Unsupported and
unrecognised fields are carried through; dropping one is
`METATILE_FIELD_DROPPED`.

### 4.4 Sharing, capacity and the explicit choice

For any selected asset the panel shows **which metatiles, which map cells and
which periods** use it:

```
tile 'bank_dry'
  1 metatile(s): riverbank (tl/tr)
  136 map cell(s): watermill_i x46, watermill_ii x46, watermill_iii x44
  place 'watermill_village': period(s) 1, 2, 3
```

**Capacity is reported separately from RESMAP**, because they are three
resources in three places:

```
  tiles             40 of 128    88 free   (the background pattern table holds 256
                                            tiles, but the production font is written
                                            at tile 128 and the compiler refuses a
                                            tileset that reaches it)
  metatiles         21 of 256   235 free   (a map cell stores a one-byte metatile index)
  background CHR   640 of 2048 1408 free bytes
  (RESMAP map bytes are a SEPARATE budget in another bank)
```

**The effective tile cap is 128, not the 256 the config declares.** The
production font is written at tile 128 and `build_chr` refuses a tileset that
reaches it. An editor showing "217 free" would have been wrong by 89. A test
builds a 129-tile tileset and confirms the compiler refuses it naming the font.

**Nothing is silently renumbered, deduplicated or overwritten.** Metatiles are
**appended, never inserted** — metatile order *is* the index in every map cell.
`METATILE_ORDER_CHANGED` is an **error**; `TILE_ORDER_CHANGED` is a **warning**,
because metatiles name tiles rather than index them so nothing breaks, but tile
order is the CHR index and the whole binary moves.

### 4.5 Create, duplicate, rename, safe removal

| action | behaviour |
|---|---|
| new / duplicate tile or metatile | refused when capacity is exhausted, naming *why* |
| rename a tile | **rewrites every metatile quadrant that referenced it** — a rename that left them behind would be the dangling reference |
| remove a tile | **refused** while any metatile uses it, listing them |
| remove a metatile | **refused** while any legend names it, listing the maps and the cell count |
| collision change | reported with **every map it affects**, and those maps are revalidated — asserted by measuring the reachable set, which grew by 46 cells when the riverbank became walkable |
| the local-copy variant | **one** undoable operation covering the sheet, the tile list, the metatile list and the legend repoints |

MAP-1's proposal checks are preserved: a forced stale proposal still faces the
whole gate (§2.3).

---

## 5. Three further defects found while doing this

Reported because each is the kind that hides.

1. **Promotion could reach the engine checkout through a symlinked
   *directory*.** `battle/` is a link, so `battle/battle.json` is not itself a
   link and still resolves out of the tree. Worse, `Path.rglob` does not descend
   into a symlinked directory, so the live tree hashed as if it had no battle
   resources while the materialized staging copy hashed all ten — every one
   looked **new**, and promotion tried to write them. Identical content meant no
   damage; the mechanism was wrong. **Fixed**: `tree_hashes` walks with
   `os.walk(followlinks=True)` so both sides are walked the same way, and
   `shared_paths` tests **every** path component, not just the leaf.
2. **The art panel loaded its own copy of the tile sheet.** A tile added in the
   panel was listed in the tileset the app would save and **absent from the
   sheet** the app would save; the export refused with *"tile listed but not
   defined"* — the compiler catching an editor bug. **Fixed**: one `TileSheet`
   object, shared.
3. **`LEGEND_REMAPPED` refused MAP-2's own local-copy workflow.** Repointing
   Period III's `W` from `riverbank` to `riverbank_weathered` was treated as
   data loss. **Fixed with a principled line: behaviour.** Same collision and
   same terrain → `LEGEND_REVARIANTED`, a **warning**: the cells look different
   and behave identically. Either changed → `LEGEND_REMAPPED`, an **error**,
   with the before/after collision and terrain named.

A fourth, in the test harness rather than the toolkit: the first driven run
**hung**, because `messagebox.askyesno` blocks Tk's loop and nobody clicks. The
stub now goes in before the first action, so an unexpected question is a failed
assertion rather than a hang.

---

## 6. The Watermill demonstration

`fixtures/watermill-art` — the MAP-1 geometry on **its own tileset and its own
tile sheet**, so artwork can be edited without touching the engine checkout.
`fixtures/watermill` still links the engine's art, as before, and is retained
unchanged as MAP-0/1 regression evidence.

**The art is original and provisional.** Nothing is copied or derived from any
commercial game. It covers exactly the list item 3 names — grass, a dirt path, a
riverbank, water, a wooden bridge and a mill wall — and **implies no production
art decision and no story decision**. 39 tiles, 20 metatiles, 4 palettes;
`tools/make_watermill_art.py` generates it and hand edits splice into the file
in place. Every map's `$editor` routes and landmarks, transitions, NPCs and
spawn are carried through untouched, so the MAP-1 evidence still applies.

### 6.1 The sequence, with byte evidence

`tools/run_map2_watermill.py`:

| step | observed |
|---|---|
| **shared** | `bank_dry` → 1 metatile, **136 cells**, periods 1, 2 and 3 |
| **global edit** | promoted; `tiles/watermill.tiles` changed; **3 of 4 maps** change — `riverbank.tl` and `riverbank.tr` in every period. *Correct, and usually not what was wanted* |
| **undo** | **all ten generated artifacts identical to the baseline**; the sheet byte-identical to the authored file |
| **local copy** | +1 tile, +1 metatile, one legend repoint; changed files are exactly `maps/watermill_iii.json`, `tiles/watermill.tiles`, `tilesets/watermill.json` |

### 6.2 Periods I and II unchanged — compared where the answer lives

A local copy adds a tile, so **the shared CHR binary necessarily changes**: a
byte comparison of `world_chr.bin` says "different" and tells you nothing. So
the comparison is made on **decoded graphics** — patterns pulled back out of the
built CHR image at the indices each period's references resolve to — and on the
**references** themselves.

```
  world_chr.bin changed: True   -- NECESSARILY, a tile was added
  world_tileset.inc changed: True  -- a metatile was added

    mill_interior  decoded patterns: IDENTICAL      legend: unchanged
    watermill_i    decoded patterns: IDENTICAL      legend: unchanged
    watermill_ii   decoded patterns: IDENTICAL      legend: unchanged
    watermill_iii  decoded patterns: differs in riverbank.tl, .tr, .bl, .br
                                                   legend: 'W' riverbank -> riverbank_weathered

    mill_interior  compiled map block: BYTE-IDENTICAL
    watermill_i    compiled map block: BYTE-IDENTICAL
    watermill_ii   compiled map block: BYTE-IDENTICAL
    watermill_iii  compiled map block: differs

  required routes still walkable: 17 of 17
```

Views: `evidence/map2/views/*-before.png`, `*-after.png` and
`evidence/map2/views-native/` at native scale.

---

## 7. Qualification

### 7.1 Counts

| suite | checks | result |
|---|---:|---|
| MAP-0 headless, retained | 61 | pass |
| MAP-1 headless, retained | 40 | pass |
| **MAP-2 headless, new** | **51** | pass |
| MAP-0/1 editor session (Xvfb) | 44 | pass |
| **MAP-2 editor session (Xvfb), new** | **61** | pass |
| Mesen, MAP-0/1 fixture ROM | 29 | pass |
| Mesen, MAP-1 edited ROM | 21 | pass |
| **Mesen, MAP-2 art ROM, new** | **17** | pass |
| `run_all.py` | 22 steps | pass |

### 7.2 What the MAP-2 tests cover

**Indexed encoding against the compiler's CHR output** — every tile encoded here
is compared with the bytes `build_chr` wrote at the index the tileset's order
gives it, and then **decoded back out** and compared with the sheet.
**Quadrant order** — the top-left 8×8 of the rasterised metatile encodes to
`tiles[0]` and the bottom-right to `tiles[3]`. **Palette selection** — indices
unchanged, colours changed. **Shared references** — the riverbank across three
periods; the variant plan duplicating only the metatile that uses the tile and
only the legend in scope. **Fit and overflow** — the effective 128 cap, the
compiler refusing 129 naming the font, a variant refused before it is applied.
**No-edit round trips** — the art fixture re-saves with all ten artifacts
identical. **Failure recovery and reopen** — §3.3.

### 7.3 The art ROM, verified from PPU data

`tools/run_map2_rom.py` applies the Period III variant through the real gates,
links a ROM (`f9ab0fe0…`) and runs `harness/qualify_map2_art.lua` under Mesen
2.1.1, authentic execution, **17 of 17**.

**Why PPU data and not a screenshot alone**: a captured frame proves something
was drawn, not *which pattern* — the toolkit's rasteriser and its encoder could
agree with each other and both be wrong. The Lua item reads the background
pattern table out of the **running PPU** at `$0000 + index × 16` and compares it
byte for byte with the patterns the editor drew, passed in as an argument taken
from the tile sheet:

| tile | index | pattern verified in the PPU |
|---|---:|---|
| `bank_dry` | 10 | `ffffffffffffffffddbbde77dbb7dd6b` |
| `bank_dry_weathered` | 39 | `a56c994bb22da669a56c994bb22da669` |
| `grass_a` | 1 | `ffefffbefffbff7d0010004100040082` |
| `plank_l` | 12 | `007e007e007e007eff81ff81ff81ff81` |

The shared original **and** the variant are both present at their own indices —
the local copy did not overwrite the shared art. The fixture declares no water
animation, so R0 never switches and the reads are stable for the whole run.

Then, walking: **the wooden bridge carries** the player across all four river
columns, and **the water blocks** — a step north and a step south off the middle
of the bridge are both refused and the player never leaves the bridge row.
Captures: `evidence/map2/rom/authentic/`.

### 7.4 Preserved regression coverage

`palette_demo` and `expanse` are **untouched** in the engine's `assets/world`
and still compile in the baseline (§1). The MAP-0/1 fixture, its routes, its
gated loft and all three Mesen items are retained and re-run by `run_all.py`.

### 7.5 Unrun checks

| not run | why |
|---|---|
| **D4 — Windows 11 launch, paint, undo, save, reopen** | **Still due before MAP-3 closure.** No Windows machine in any milestone. The editor uses only bundled `tkinter` and `PhotoImage`; that is an argument, not a test. |
| Xvfb as a substitute for Windows | **not offered as one.** Kept separate: `evidence/gui/` (44 steps) and `evidence/map2/gui/` (61 steps), Linux X server, Tk 8.6 on Python 3.10. |
| A hands-on comparison in Tiled's UI | Tiled is not installed and this host has no display. Interchange was not expanded; MAP-0's record stands. |
| Row compression, multi-bank addressing, a dynamic gate system, production map migration | **not authorized here.** D1 stays with Engine Headquarters. |
| A human artistic review of the provisional art | out of scope. It implies no production art decision. |
| Emulator verification of the mill interior's art | the Mesen item walks Period I only; the interior's patterns are covered by the CHR encode/decode comparison, not by a frame. |

---

## 8. Reproducible commands

```sh
# everything, in order (22 steps)
python3 tools/run_all.py --engine ~/workplace/jrpg-engine

# MAP-2 specifically
python3 -I tools/make_watermill_art.py --out fixtures/watermill-art \
        --from fixtures/watermill
python3 tools/link_fixture.py --engine <engine> \
        --fixture fixtures/watermill-art --only-shared
python3 tests/test_map2.py          --engine <engine>   # 51 tests
python3 tools/run_map2_r2.py        --engine <engine>   # R2 injection
python3 tools/run_map2_watermill.py --engine <engine>   # item 3
python3 tools/run_map2_rom.py       --engine <engine>   # ROM + PPU + Mesen

# the editor review build, on a host with Tk and a display
python3 -m nesmap.cli --engine <engine> edit \
        --root fixtures/watermill-art --map watermill_i
#   then press "Tiles & metatiles"

# the driven UI evidence, under Xvfb
python3 tools/gui_map2.py --engine <engine> \
        --root fixtures/watermill-art --out evidence/map2/gui
```

### The runnable editor review build

`fixtures/watermill-art` **is** the review build: an isolated tree with its own
artwork, four maps, declared routes and a gated exit. Open it with the `edit`
command above and press **Tiles & metatiles**. Everything in §4 is reachable
from those two windows. It touches no production resource: the only links are to
the sprite set, the character roster and the battle directory, none of which the
art editor writes, and a write to any of them would be refused at the `shared`
gate.

---

## 9. Remaining limitations and dependencies

| | status |
|---|---|
| **R1** required-route errors block live export | **CLOSED.** Gates are structural; no override reaches a live write. |
| **R2** live files protected | **CLOSED.** Materialized staging, atomic replacement, journalled transaction, recovery before every read, boundary documented. |
| **D1** capacity beyond one 8 KiB bank | **OPEN** — Engine Headquarters. Nothing implemented. |
| **D2** period-aware destinations | **OPEN** — MAP-7. |
| **D3** engine accepts an unreachable required exit | **CLOSED in the toolkit**, now structurally. The engine still accepts it. |
| **D4** Windows 11 qualification | **OPEN, due before MAP-3 closure.** |
| **D6** `palette_demo.json` reflows on save | **OPEN, harmless.** Whitespace only. |
| **D7** the gated-exit model is a declaration, not a mechanism | **OPEN** — MAP-5. |
| **D8** NPC blocking is outside route analysis | **OPEN, noted.** |
| **D9** *new* — a global edit is outside the transaction | **OPEN, by construction.** `shared_policy="follow"` writes through a link into **another tree**, which this transaction cannot journal. Each such write is atomic on its own and named in the result, but a global edit interrupted part-way is **not** recoverable by `export.recover`. The default refuses it and the editor requires two separate confirmations. Version control is the recovery path. |
| **D10** *new* — the fill tool seeds at (0,0) | **OPEN, minor.** An 8×8 tile is 64 pixels and a seeded fill needs a modal interaction; the fill replaces every pixel 4-connected to the top-left corner sharing its index. Stated so nobody expects a paint-bucket. |

**Nothing was escalated.** No genuine blocker and no out-of-scope dependency was
found. R1 and R2 were in scope and are closed.

---

## 10. What was preserved

* The engine checkout's working tree is **clean**, before and after
  (`git status --porcelain` empty at `2e746a18`).
* `assets/world` was **never written**. The one path that could have reached it
  — a tileset edit staged through a preserved symlink — is the R2 finding, and a
  test now asserts the engine's own `tilesets/village.json` is byte-identical
  after attempting exactly that.
* All build output went to `<toolkit>/build/`; every working tree was a copy.
* The MAP-0 and MAP-1 tests and fixtures are **retained as baseline evidence**
  and re-run by `run_all.py`. `palette_demo` and `expanse` regression coverage
  is untouched.
* The approved workflow is intact: **the AI proposes, the Executive disposes**,
  and MAP-2 adds that **the Executive chooses local or global** before shared
  artwork changes.
