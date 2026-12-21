# Capacity note for Engine Headquarters — map resource addressing

**Prepared under MAP-1 · 21 December 2026 · Engine revision `2e746a18`
(`m2f5-complete-21-g2e746a1`, branch `m2f6-resonance`, 21 commits ahead of
`origin/main`)**

**No runtime change is implemented or proposed as implemented.** MAP-1's
assignment reserves the runtime design decision to Engine Headquarters. This
note supplies measurements, the shape of each option and what each one touches,
so that decision can be made on figures rather than estimates.

---

## 1. Current use, measured three ways

Every figure below was produced by the toolkit's ledger, the engine's own
`gen_world_assets.py` report and `ld65`'s `RESMAP` segment size. **All three
agree to the byte on every tree that compiles**, including one built to land on
8,192 exactly.

| tree | maps | bytes | map table | `ld65` RESMAP | free |
|---|---:|---:|---:|---:|---:|
| production (`assets/world`) | 6 | **6,351** | 12 | **6,351** | **1,841** |
| MAP-0/1 pilot (`fixtures/watermill`) | 4 | 2,930 | 8 | 2,930 | — |
| boundary probe, four 117×17 | 4 | 8,192 | 8 | **8,192** | 0 |

Per-map breakdown of the production set:

| id | map | metatiles | bytes | header | row table | tile data | transitions | NPCs |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 0 | `village` | 16 × 15 | 346 | 23 | 30 | 240 | 18 | 35 |
| 1 | `overworld` | 32 × 30 | 1,091 | 23 | 60 | 960 | 6 | 42 |
| 2 | `interior` | 16 × 15 | 320 | 23 | 30 | 240 | 6 | 21 |
| 3 | `palette_demo` | 16 × 15 | 293 | 23 | 30 | 240 | 0 | 0 |
| 4 | `expanse` | 64 × 60 | 3,983 | 23 | 120 | 3,840 | 0 | 0 |
| 5 | `storeroom` | 16 × 15 | 306 | 23 | 30 | 240 | 6 | 7 |

**Tile data is 90.7 % of the bank** (5,760 of 6,351 bytes). Headers, row
tables, transitions, NPC records and the map table together are 591. Any
option that does not reduce tile data does not materially change the problem.

---

## 2. Projected loads

Measured with the engine's own size function; `+2` per map is the map-table
entry, which lives in the same bank.

| shape | per map | note |
|---|---:|---|
| 32 × 24, 4 transitions, 6 NPCs | 907 | a village-scale area |
| 48 × 40, same | 2,091 | a large village |
| 56 × 48, same | 2,875 | |
| 64 × 60 (`expanse` today) | 3,985 | |
| 96 × 64, same | 6,363 | a world map |
| 117 × 17 | 2,046 | the boundary probe, not a design |

### What fits beside the current six

| shape | fits in the 1,841 free |
|---|---:|
| 32 × 24 | **2** (27 bytes left) |
| 48 × 40 | 0 |
| 96 × 64 | 0 |

### The three loads that matter

1. **Three period maps of one place, 32 × 24.** Synthetic (6 NPCs, 4
   transitions each): **2,721** — **880 over** the 1,841 free, which is the
   figure the assignment quotes. The *real* MAP-1 pilot maps carry 3 NPCs and
   1–2 transitions and cost **2,610** — **769 over**. Both exceed the free
   space; the 111-byte gap between them is entirely NPC and transition records
   and is worth knowing only so the two figures are not mistaken for a
   discrepancy.
2. **Production plus pilot in one bank.** 6,351 + 2,930 = **9,281 — 1,089
   over.** This is why the pilot is a separate resource tree.
3. **A plausible production chapter: one 96 × 64 world plus three 48 × 40
   villages.** 6,363 + 3 × 2,091 + table = **12,636 — 4,444 over an EMPTY
   bank**, 10,795 over what is free today. No authoring discipline closes this.

**One 8 KiB bank supports roughly one world map, or about nine village-scale
areas, and not both.**

---

## 3. Options

### A — Multi-bank addressing

Add a bank number to the map table so maps can live in more than one PRG bank.

**Map lookup.** `world_map_table` is **two bytes per map, a pointer and nothing
else** (`MAP_TABLE_ENTRY_BYTES = 2`). It is read at exactly two sites,
`renderer.s:145` and `player.s:1016`, both doing `ptr = world_map_table[id]`
with `asl` on the id. A third byte per entry makes the index `id * 3`, which is
no longer a shift — both sites need a multiply-by-three or a second parallel
table. **A parallel `world_map_bank[id]` byte table costs one byte per map and
keeps both existing lookups unchanged**, which is the cheaper shape and is what
this note would suggest if asked.

**Streaming.** The engine maps bank 1 into window B **once**, in
`world_configure_banks`, and every later read assumes it is resident. Row reads
in `renderer.s:396` and the four sites in `stream.s` are plain `(row_ptr), y`
loads with no banking around them. Multi-bank means the resident bank must be
*guaranteed* at each read. Two sub-options:

* *Switch on scene load only* — set R7 from the map's bank when a map is
  loaded, and leave it. **Costs one bank write per scene load (~53 cycles,
  measured from `mmc3_set_bank`: 12 instructions, plus `ldx`/`jmp`/`jsr`) and
  zero per frame.** It works because the engine only ever reads ONE map at a
  time. This is the option with real engineering appeal.
* *Switch per access* — needed only if two maps must be read in the same frame.
  Nothing in the current engine does that, and this note does not recommend it.

**Collision.** `player_terrain_at` (`player.s:536`) reads the row table through
the same window. Under switch-on-load it needs no change at all. Under
per-access switching it needs the same guard as the renderer.

**CPU.** Switch-on-load: one 53-cycle write per transition, against a 29,780-
cycle NTSC frame — **0.18 % of one frame, once per scene load**, and scene
loads already run under forced blank. Per-access: 53 cycles on every row read
would be ruinous and is why switch-on-load is the shape worth considering.

**RAM.** Switch-on-load adds **one byte** (the resident map bank, so the window
can be restored after the battle scene borrows it). Note that **window B is
already time-shared**: bank 1 holds maps and bank 6 holds battle resources,
both linked at `$A000`. The battle scene already takes the window and
`world_configure_banks` already puts it back. A second map bank joins an
existing rotation rather than inventing one.

**Fixed banks.** `config/engine-demo.json` records bank 63 at **4,269 of 4,310
authorised, with the authorisation 55/55 consumed and zero spare**, and states
that any further net growth there requires explicit Headquarters
authorisation. The trampoline and call sites for a bank switch on the scene-
load path would be in bank 62 (world engine, 6,879 of 8,192) rather than 63,
but **the ceiling in 63 is the constraint to check before any design lands**.

**Banks available.** Banks 7–61 are `$FF`-filled and unallocated: **55 banks,
450,560 bytes**. Capacity is not the scarce resource; addressing is.

### B — Row compression

`world_maps.inc`'s own header names the row table as *"the seam where row
compression can be introduced later without the renderer changing: it only ever
asks for a row."*

**Map lookup.** Unchanged. **Streaming.** The renderer stops reading
`(row_ptr), y` directly and calls a decode that fills a row buffer.
**Collision.** `player_terrain_at` reads single cells at arbitrary rows and
would need either the same decode or a cached decoded row — this is the part
the "renderer does not change" comment does *not* cover, and it is where the
design risk sits. **CPU.** Per-row decode on every streamed row, inside the
existing per-frame streaming budget, which is already the tightest thing in the
engine. **RAM.** At least one decoded row buffer (up to 255 bytes for a
maximum-width map) plus its validity state; BSS is `$0400-$07FF`, 1,024 bytes
total, and already holds row decode buffers and the map header.

**Where the room is**: tile data is 90.7 % of the bank, and authored maps are
highly repetitive — `expanse` is 64 × 60 of largely uniform terrain. Run-length
encoding per row would plausibly halve a large map. **This is the option that
changes the ceiling rather than moving it.**

### C — Both

Not mutually exclusive, and they solve different problems. Multi-bank raises
the *total*; compression lowers the *cost per map*. Compression alone keeps one
bank and therefore keeps one bank's worth of risk; multi-bank alone leaves
large maps expensive.

**If a recommendation is wanted**: multi-bank by switch-on-load first, because
it is a one-byte table, one bank write per scene load and no change to any
read; compression second, when a map's own size rather than the set's total
becomes the binding constraint. That ordering is offered as engineering input,
not as a decision.

---

## 4. Which maps must ship, and which are replaceable test content

Read from each map's own authored header and from the engine's own
documentation. **Every one of the six is currently classified as temporary
engineering content by its own `$comment`** — the phrase *"Game-owned content
per decision record 0002"* appears in all of them, and decision record 0002
says a game repository replaces them wholesale.

| map | bytes | status | reason |
|---|---:|---|---|
| `village` | 346 | **replaceable** | *"Temporary engineering map for the M1-A world engine demonstration."* The richest NPC and transition fixture in the set; replacing it means re-siting those cases. |
| `overworld` | 1,091 | **replaceable** | Scrolling and region selection fixture. |
| `interior` | 320 | **replaceable** | Connected-environment fixture. |
| `palette_demo` | 293 | **TEST CONTENT, deletable now** | Its own header: *"This is a TEST PATTERN, not a place -- it is not meant to look like anywhere."* It exists to prove per-metatile palettes after the M1-A erratum. Nothing in a shipped game needs it. |
| `expanse` | **3,983** | **TEST CONTENT, deletable once its coverage moves** | 64 × 60 of largely uniform terrain, authored to exercise 16-bit coordinates and streaming at scale. **It is 63 % of the bank's current occupancy on its own.** |
| `storeroom` | 306 | **replaceable** | Second-room fixture. |

**Deleting `palette_demo` and `expanse` recovers 4,276 bytes of the 6,351.**
The remaining four maps occupy 2,071 (the map table drops from 12 to 8 as
well), **taking the free space from 1,841 to 6,121** — enough for one 64 × 60
area and two more village-scale ones, or six 32 × 24 areas, with no runtime
change at all.

**It is still not enough for a 96 × 64 world map**, which needs 6,363. That is
worth stating plainly: clearing the test content buys a chapter's worth of
villages, and it does not buy a world map. A world map needs option A or B.

**That is not a free win and this note will not present it as one.** Both maps
are qualification fixtures: `expanse` is the only authored map that exercises
the 16-bit coordinate paths and sustained streaming, and the engine's own Mesen
items assert against both. Deleting them means **moving that coverage into an
isolated fixture resource tree** — which is a mechanism that already exists and
is exactly how the MAP-0/1 pilot is built. The engine's Makefile already has
the `WORLD_ROOT` override and two isolated resource trees using it
(`tests/fixtures/axis-world` and `tests/fixtures/capacity-world`), plus two
more isolated builds that override the SOURCE rather than the resources. The
work is re-siting the qualification items, not re-writing the engine.

**The immediate recommendation this note does make**: before any runtime
decision, move `palette_demo` and `expanse` into an isolated fixture tree. It
is the cheapest 4,276 bytes available, it needs no engine change, and it buys
time for the runtime decision rather than pre-empting it.

---

## 5. What is not known

* **Compression ratios are not measured.** The 90.7 % figure for tile data is
  measured; "RLE would plausibly halve a large map" is an estimate and is
  labelled as one. A real figure needs a prototype encoder run over the
  authored maps, which MAP-1 did not build because MAP-1 is forbidden to
  implement a runtime change.
* **The per-frame streaming budget is not re-measured here.** The engine's own
  `world-timing` Mesen item owns that measurement, and any compression design
  must be qualified against it rather than against this note.
* **Bank 63's ceiling.** Recorded in `config/engine-demo.json` as fully
  consumed. Whether a scene-load bank switch can be accommodated in bank 62
  without touching 63 needs checking against the real call path before a design
  is approved.
* **Save-data implications are not assessed.** The ROM carries 8 KiB of
  battery-backed NVRAM; whether a resident-map-bank byte belongs in it is a
  question for whoever owns the save format.

---

## 6. Reproducing every figure in this note

```sh
python3 tools/run_map1_capacity.py --engine ~/workplace/jrpg-engine
python3 -m nesmap.cli --engine ~/workplace/jrpg-engine inventory \
    --root ~/workplace/jrpg-engine/assets/world
python3 -m nesmap.cli --engine ~/workplace/jrpg-engine ledger \
    --shape 32x24 48x40 56x48 96x64 --transitions 4 --npcs 6
```

The capacity script builds five resource trees, compiles each with the engine's
own compiler, links the ones that fit, and fails if the toolkit's ledger, the
compiler's report and `ld65`'s `RESMAP` size disagree by a byte.
