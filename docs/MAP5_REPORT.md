# MAP-5 — Gameplay objects and world interactivity

**Closure package. Executive usability review.**
Baseline `a326a88`. MAP-4-R3 and both HQ corrections present and asserted.

---

## 0. The short version

The primary acceptance scenario, all ten steps, end to end:

> Create a village → construct a house → create its interior → pair the
> entrance and return → place and configure a resident → assign an interaction
> identity → export and compile → **enter the house in Mesen** → **interact
> with the correct resident** → **return to the village at the intended
> location.**

**29 of 29 checks pass on real hardware**, including the crossing repeated to
prove it does not loop.

**The trace came first, and it decided what could be built.** Every authored
field was followed from the JSON, through `tools/gen_world_assets.py`, to the
runtime site that reads the byte — `docs/MAP5_CAPABILITY_TRACE.md`. Transitions
and NPC records are fully playable. **Dialogue display, chests, searchable
objects, non-transition triggers and encounter areas have no runtime consumer
at all.** They are authored as labelled, persistent, never-exported intent, and
counted at export rather than dropped.

**Launch it:**

```sh
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

Press **D** for a door, **0** for a character, **M** to plan.

**Results**

```
headless    61+40+51+25+32+23+35+37+29+17+38 = 388 tests, 0 failed
            tests/test_map5.py is new: 38 of 38
browser     checks A-U: 583 of 583, in a real Firefox
hardware    MAP-5 round trip 29/29 · R3 13/13 · MAP-4 F 17/17 · R2 F 25/25
everything  python3 tools/run_all.py --engine build/engine-m2f6
            -> 41 of 41 steps passed
```

§8 lists the four defects these checks found — including one that made every
reopened project export a mixture of new and stale maps, and one that left a
whole required-route hazard unreported.

---

## 1. Revisions

| | |
|---|---|
| baseline | **`a326a88`** — MAP-4-R3, as instructed |
| this package | two commits: **`f37866a`** (part 1) and this one. **I have pushed nothing** — `git push` is not available to me. |
| local vs published | **`origin/main` is at `f37866a`.** Its reflog shows `update by push` for `f37866a`, `a326a88` and `a00ad19`, so **MAP-5 part 1 and everything before it are already published** — pushed from outside this session, consistent with Headquarters having "independently inspected the pushed implementation". **This closure commit is local only** until somebody pushes it. |
| engine | **`m2f6-complete`, commit `81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`** — read-only `git archive` in `build/engine-m2f6/`. The checkout at `~/workplace/jrpg-engine` was **not touched**. |
| browser | Firefox 153.8.0esr (`rv:153.0`), headless, over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2 |
| emulator | Mesen 2.1.1, in the engine's own container, authentic mode |

Run independently of ENV-001 and the multiple-tileset assessment; one
compatible tileset throughout. Qualification writes only under `build/qualify`
and `build/map5`; `review/` and `projects/` are hashed before the first step
and verified byte-identical after the last, **on failing runs as well as
passing ones**.

---

## 2. Capability matrix

The deliverable the assignment asked for first. Full trace with the runtime
sites in `docs/MAP5_CAPABILITY_TRACE.md`; `test_map5.py` asserts its claims
against the engine source so the document cannot drift.

| feature | classification | the runtime site that reads it |
|---|---|---|
| transition trigger, destination, arrival, facing | **playable** | `player.s::trans_check`, `trans_validate`, `entry_mt_x/y`, `entry_dir` |
| NPC position, facing, behaviour, solid flag | **playable** | `npc.s::npc_activate`, `occupancy.s`, `metasprite.s` |
| NPC appearance | **playable, single-valued** | byte 3 → frame set. The engine compiles **exactly one** sprite set, so there is one legal value |
| NPC interaction id | **playable as an identity** | `interact.s` → `act_def`, `act_id`, `act_map`, `act_result`, plus a screen flash |
| transition note, NPC name/note, map type, period, display name | **editor-only** | nothing; not emitted |
| **dialogue text** | **engine change required** | nothing reads `act_id` further |
| **chests, searchable objects** | **engine change required** | no record type, no effect vocabulary, **no persistence surface** |
| **non-transition triggers** | **engine change required** | the only map-authored trigger is a transition, and it changes scene |
| **encounter areas** | **engine change required** | battles are entered when **SELECT** is pressed in `demo.s` |

**Two findings worth stating plainly.**

`npc.s` says the interaction id is *"carried in the record and ignored"* — and
that is true **of `npc.s` only**. `interact.s`, added by a later assignment,
reads byte 6 and publishes it. Believing the comment would have under-reported
the engine by a whole feature.

A text renderer **does** exist (`wtext.s`) and is explicit that it is **not** a
dialogue interpreter. Its only caller in the world build is the **battle**
scene. So interaction identity is proven and dialogue display is not claimed.

---

## 3. Connections

Maps are listed by **friendly name, identifier and period**. Links are shown
**both ways** — and inbound is not derivable from one map alone, because a
transition lives on the map it *leaves*, so what arrives here is found by
scanning everybody else. A designer who sees only outbound links cannot tell
whether anyone can get back.

Each end describes its square from that map's own grid: coordinates, terrain,
and whether the player can stand there. **Follow** opens either end and
highlights it. **A map's starting position is kept distinct from a transition
arrival** — they look identical on the canvas and mean completely different
things, so the panel says which is which.

Incomplete links are handled in Design Mode: a destination that does not exist
is marked **MISSING** in the panel, reported as `MISSING_DESTINATION` by the
validator, and refused at export — while the project still saves. Stable
references survive unrelated edits, asserted.

---

## 4. Doors

Select a square, choose a destination and the arrival, and see **both ends
previewed before anything is made**. **Pick on the map…** opens the destination
so the arrival can be chosen on the canvas that shows it — typing coordinates
for a map you cannot see is how an arrival ends up inside a wall.

**A pair is one transaction across both maps**, and that is the point: a pair
made as two edits can be **half undone**, leaving a door into a room with no way
out and an undo history that looks like it worked. One undo takes both ends; one
redo puts both back; removing a pair removes both.

**Refusals, every one derived from an engine rule:** a destination that does not
exist, a trigger or arrival outside the map, either square not walkable, a
character standing on either, **two doors on one square** (the engine would take
whichever it scanned first), and more than **16 doors** on a map.

**Immediate re-entry is explained, not warned about.** The engine's own rule —
the **arrival square, and only that square**, is suppressed until the player
stands somewhere else — already prevents the obvious loop, so arriving on the
return door is reported as **normal**.

> **Corrected by MAP-5-R1.** This paragraph first described the rule as a
> `trans_armed` flag that a crossing clears and a step onto a non-trigger
> re-arms, which is what the comment block above `trans_check` says. The code
> suppresses one square instead, and §10 below measured the difference without
> anyone noticing: one step off the arrival square straight onto a door fires
> it. **No refusal, warning or exported byte changed** — the two rules predict
> the same thing for a paired door. See `docs/MAP5_CAPABILITY_TRACE.md` §2.

Telling a designer that correct data is a loop would send them to fix something
that is right. A return door a *step away* gets a warning instead, because the
player has to walk to it — and, under the corrected rule, walks straight
through it.

**One-way links are explicit.** Studio warns that nothing comes back and **will
not invent a return**: a stranded player may be the intent. **Decorative doors
stay available** — a painted door with no transition is scenery and nothing
objects. **No implicit period switching:** a door carries one destination map
id, which is why the shared interior has three return doors; Studio shows both
periods and never picks.

---

## 5. Characters

The five fields the runtime reads — **facing, appearance, behaviour, solidity,
interaction id** — each with what the engine does with it, in plain language.
Unknown fields, record order and index references are preserved, asserted.

Engine limits are explained rather than enforced silently: **appearance has one
legal value** because the engine compiles one sprite set; `solid` is the **only**
authorable flag, since ACTIVE, VISIBLE and DRAWN are runtime bits the compiler
refuses to let a map set; **interaction id 0 means no reference**, and two
characters may not share a non-zero one.

**NPC obstruction of required routes is now rechecked, including single-cell
passages** — see §8.2, because it was not before. The result is labelled
**terrain-only** and distinguishes a **static** blocker (`still`, `anim` — blocked
every time) from an **uncertain** one (`pace_h`, `pace_v` — it moves, so whether
it blocks depends on when the player arrives, and Studio says it cannot tell).

---

## 6. Dialogue and planning

**Dialogue drafts** are authored against the interaction id, kept with the
project, validated for length and glyphs, labelled unavailable, and **never
exported**. The limits are **Studio's own and said to be** — the engine declares
none, because it has nothing to declare them for. Interaction *identity* is
verified independently, on hardware (§7).

**Planning markers** — chest, searchable, trigger, encounter, note — carry a
label, free-form properties, and **the exact engine dependency in the way**. For
a chest that is not just a record type: *without a save-state contract a chest
is a sprite that does nothing twice.* They are drawn **dashed and hollow**
because they are not there, they survive save, restart and reopen, and an export
**reports them**:

> *2 planned thing(s) were NOT exported, because this engine has no way to run
> them: 1 chest, 1 dialogue draft(s). They are still in the project.*

A `note` marker is not counted as unresolved gameplay — it is a note. Nothing
invents a runtime opcode, a persistent flag or a reward, and `test_map5.py`
asserts that on the **emitted resources** rather than claiming it.

---

## 7. Acceptance evidence

```sh
python3 tools/run_all.py --engine build/engine-m2f6        # everything
python3 tests/test_map5.py --engine build/engine-m2f6      # 38 headless
python3 tools/studio_checks.py --engine build/engine-m2f6 --only TU
python3 tools/run_map5_runtime.py --engine build/engine-m2f6   # the round trip
```

### The round trip on hardware — 29 of 29

A project **Studio created**, a house **Studio built**, an interior **Studio
created**, a door **Studio linked**, a resident **Studio placed and configured**:

| | |
|---|---|
| the village | boots, and the player stands on **the square the designer chose** |
| crossing in | walks the analysed route, steps onto the door, and the **interior map id** and **arrival coordinates** are both as authored |
| no bounce | standing on the return door, **nothing fires** — the arrival square is suppressed |
| the resident | is **solid** (stepping into them is refused), the player **faces** them |
| **the interaction** | one press of A publishes **once**, `ACT_RESOLVED`, with **that resident's** authored identity and **their** interaction id, on the interior map |
| **no text asserted** | deliberately — there is no dialogue interpreter, so a harness checking for a line would check a promise the engine never made |
| crossing out | the **village map id** and the **arrival coordinates** are as authored |
| repeat | **one step** off the suppressed arrival square onto the door **crosses again**, arriving at the same square — the engine's real rule, measured |

ROM hash and every coordinate in `evidence/map5/runtime-summary.json`;
emulator report and log in `evidence/map5/rom/`.

### Browser groups

| group | what it demonstrates | checks |
|---|---|---|
| **T** | connections and doors: both directions, follow either end, link a pair, **one undo takes both**, one-way warned, duplicate trigger refused | 25 |
| **U** | the five character fields, a dialogue draft labelled unavailable, all four marker kinds with their dependencies, and an export that reports what it left | 22 |

Plus every retained group A–S, including the integrity checks on passing and
failing runs.

### Screenshots

| | |
|---|---|
| `32-connections.png` | inbound and outbound, with the start kept distinct |
| `33-door-link.png` | both ends previewed, with the suppression note |
| `34-planning.png` | a chest, and the engine dependency in the way |
| `35-character-fields.png` | the five fields, each explained |

---

## 8. Defects found by these checks, and fixed

**8.1 — Every reopened project exported a mixture of new and stale maps.**
`_write_fn` emitted only the *changed* maps. That was right while the staging
copy always came from the tree the session had read — and wrong the moment it
did not. After a reopen the session reads the **project store** (every map,
including ones created since); an export stages from the **resource tree**
(whatever was last promoted). So the MAP-5 scenario staged a new interior over
an **old village**, and the export was refused for a missing starting position
the designer had set and saved an hour earlier. The writer now emits **every**
map; promotion compares bytes, so identical files are not promoted. Found by
walking the acceptance scenario, not by any test. *This is the same shape as
MAP-4-R2's defect 8.3, which fixed it for the tileset only.*

**8.2 — A character standing in a one-tile gap on a required path was not
reported at all.** The route check is terrain-only and says so — but that left a
real hazard unreported: a solid character on the fixture's **bridge**, the
single-cell crossing the entire Watermill route set depends on, and every check
passed. There is now a second flood that treats solid characters as walls; the
difference names which character blocks which required route, and distinguishes
static from uncertain.

**8.3 — Reading `by_name` after an edit reported the map as it sits on disk.**
`document_for` loads a *separate* dict, so the connections panel showed a door
that had just been removed and missed one that had just been made. One
accessor, `live()`, now does the substitution that `merged_maps` already did
for validation.

**8.4 — Undo left the connections panel stale.** Undo refreshed the routes and
not the cross-map panels, so a door that had just been undone was still listed.
Neither connections nor planning markers are in the snapshot — inbound links
are found by scanning every other map, and markers are editor metadata — so
both are refreshed explicitly after anything that can change them.

**And one of my own, in the test rather than the product:** calling only an
exact arrival-square match "paired" reported the fixture's own working mill
door as one-way. Pairing and *"is there any way back"* are now separate facts.

---

## 9. Resource ledger

Read from the engine's own compiler, not duplicated — see §8 of the HQ report
for why that matters.

| | bytes | cap |
|---|---:|---|
| map header | 23 | — |
| transition record | **6** | **16 per map** |
| NPC record | **7** | **8 active per map**, 32 in the format, **3 per scanline** |
| RESMAP bank | — | 8,192 total, 8,000 per map |

The acceptance project (village 32×24 + interior 16×15, one paired door, one
resident) uses **1,234 of 8,192** bytes, leaving 6,958. Capacity is shown in the
New Map dialog before anything is created, and the connections panel quotes the
per-map door budget and the record width.

---

## 10. What remains open, explicitly

* **Runtime dialogue display** — the engine dependency, stated as a contract in
  `MAP5_CAPABILITY_TRACE.md` §7.1. Studio is ready: drafts are authored, stored
  and validated; only the emit step and a runtime reader are missing.
* **Map-authored encounter regions** — §7.2.
* **Interactive objects with persistent state** — §7.3. The hard part is not
  the object; it is that there is no save-state surface for one to remember it
  was used.
* **No PPU evidence for the round trip.** The run asserts map ids, coordinates,
  solidity, facing and the published identity from CPU state, plus the emulator's
  own screenshots. It does not read back tiles — there is no authored graphic
  whose appearance is in question, unlike MAP-3's acceptance which did.
* **One resident, one door, one interior.** The scenario is the assignment's,
  not a sweep: several residents on one map, a door chain three maps deep, and
  a one-way door in a *finished* project are not covered on hardware.
* **Dialogue limits are Studio's assumption.** 96 characters, 28 per line,
  printable ASCII. Labelled as Studio's everywhere it appears; when the engine
  declares real ones, these should be replaced by them.
* **Marker properties are free text.** Bounded in shape (12 entries, 120
  characters, no nesting) but not in meaning — Studio does not know what
  `contents = a brass key` would do, because nothing does yet.

---

## 11. Engine Headquarters request

In `docs/MAP5_CAPABILITY_TRACE.md` §7, smallest first: a dialogue consumer for
`act_id` (string table, world-scene reader inside the 84-byte queue budget,
dismissal input, declared glyphs and limits); map-authored encounter regions;
and a persistence surface, without which interactive objects cannot be more
than scenery.

Studio needs no engine change for anything it currently claims.
