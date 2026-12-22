# MAP-4-R2 — Design workflow and basic NPC placement

**Closure package. Executive usability review.**
Built on MAP-4, which stands unchanged in behaviour except where this revision
deliberately replaces it.

---

## 0. The short version

The sentence this revision was written for:

> A designer can build a cottage over Carter, finish the street, **save the
> unfinished village**, quit Studio, come back later and **move Carter** — and
> the last playable export is exactly where they left it throughout.

All seven steps now work, in a real browser, and each one is checked.

The defect underneath it was not that Studio refused to move a character. It
was that **there was no way to save unfinished work at all.** The only save
Studio had was the gated export, so a village with a character standing inside
a cottage could be built but not kept: `NPC_IN_TERRAIN` refused the write and
the afternoon's work existed only in a browser tab. That is the thing this
revision fixes.

**What changed, in four sentences.** One Save button became two acts: **Save
project** (Ctrl+S) keeps the whole editable project, conflicts and all, with no
validation, no compiler and no network; **Export playable…** validates and
promotes engine resources, and a refused export now writes *nothing* — not the
resources, not the project. Characters became a layer of their own, with show,
lock, a quiet grouped notice instead of a dialog mid-gesture, and a deferred
list. Characters can be placed, moved, edited and removed from Studio, with the
engine's own budgets and with references reported before a removal. And **New /
Open…** creates a genuinely blank map, sized against the real cartridge budget
before it exists.

**Test results**

```
headless   test_toolkit 61   test_map1 40   test_map2 51   test_map3 25
           test_studio  32   test_diagnostics 23   test_map4 35
           test_map4r2  37                                ─── 304 total
browser    checks A–Q: 459 of 459, in a real Firefox
hardware   R2 check F: 25 of 25 in Mesen 2.1.1, on the ROM Studio's export built
           MAP-4 check F: 17 of 17, a rule-shaped map walked
measured   MAP-4 check G: responsiveness, nothing over budget on three map sizes
everything python3 tools/run_all.py --engine build/engine-m2f6 → 35 of 35 steps
```

**Try it in ten seconds:**

```sh
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

§8 lists the twelve defects these checks found — including two in the order of
writes around an export, which is where the promise this revision is built on
was twice nearly lost — and §9 the limitations and what was not run.

---

## 1. Baseline, recorded

| | |
|---|---|
| started from | **`15391b0`** — MAP-4-R2 part 1, a descendant of the reported `881b5fc`, which is itself a descendant of `7ac7fa1` (MAP-4 part 1) and `8acd22e`. Verified present locally with a clean tree before anything was changed. |
| toolkit revisions in this package | `7ac7fa1`, `881b5fc` (MAP-4), `15391b0` (R2 part 1), plus this closing commit. None of them has been pushed. |
| engine | **`m2f6-complete`, commit `81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`** — read-only `git archive` of the tag into `build/engine-m2f6/`, produced by `tools/extract_engine.py`, with `PROVENANCE-NOT-A-CHECKOUT.md` beside it. |
| why an export, not the checkout | `~/workplace/jrpg-engine` is on `m2f7-battle-outcomes` with uncommitted work and moved three times during this revision. Compiling against a moving, dirty tree makes every byte figure unreproducible, and switching its branch would disturb somebody else's work. **The checkout was not touched.** |
| browser | Mozilla Firefox 153.8.0esr (`rv:153.0`), headless, over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2 |
| launch | `./studio` — unchanged, offline, no account, no CDN |

**Concurrent MAP-4-R1 work was preserved.** Nothing in this revision touches the
MAP-4-R1 files, and MAP-4-R1's runtime and responsiveness qualification remains
in scope for MAP-4 closure — it is *not* claimed here. See §9.

---

## 2. Unfinished work is a first-class project

### Two acts, not one

| | **Save project** (Ctrl+S) | **Export playable…** |
|---|---|---|
| what it writes | the whole editable project | validated engine resources |
| where | `<project>/.nesmap-studio/project/` | `<project>/maps`, `tilesets`, `tiles` |
| gates | **none** | destructive → validation → compiler, all three |
| needs the engine | no | yes |
| works offline | yes | the compiler is local, so yes |
| works with conflicts | **yes** | no, and says which |
| touches the last export | **never** | only on success, atomically |

The project store is a separate tree, not a patch, so it is read back as a
project and nothing in Studio has to know whether it is reading the store or
the resource tree. On a reopen the **store wins**, which is what brings the
unfinished work back rather than the last thing that happened to validate.

### The four states, told apart

The project panel distinguishes things that used to be one word:

* **unsaved edits**, and which maps have them;
* **the project is saved**, and when;
* **how many things still block an export**, and their codes;
* **the last successful export**, and separately the last *refused attempt*
  with the reason.

And it states, because everyone assumes otherwise: *exporting writes validated
engine resources; it does **not** build a ROM — that is a separate step in the
engine's own Makefile.*

### A refused export writes nowhere

This is the promise, and §8.1 and §8.2 are the two ways I got it wrong before
it held. A refused export leaves the editable project and the last good export
both byte-identical, never falls back to promoting an older snapshot, and
**Reopen really does discard** the broken edit.

The one thing a refused export does record is the *attempt*, in
`.nesmap-studio/project.json`, so the panel can say "the last export attempt was
refused by the project's validator; the previous export is untouched." That file
is editor metadata, not project data, and is excluded from every byte comparison
in the checks.

### Durability

A project save is the same journalled, atomic, recover-before-read promotion the
export uses, with the gate list empty. `an_interrupted_project_save_recovers`
injects a failure at four points — after staging, mid-promotion, after the
journal is written, and during the record write — and asserts that the next read
recovers to a coherent state and loses nothing. A stale revision is refused with
`409` on **both** paths.

---

## 3. Characters are not terrain

A terrain gesture may not delete, move or silently disable a character. In
Design Mode a cottage goes over Carter **whole and uninterrupted** — all 25
squares, none skipped, no dialog mid-gesture — and Carter's record is untouched:
position, facing, behaviour, interact and flags all verified field by field.

What happens instead is a **quiet notice** at the bottom of the map:

> *1 character needs repositioning. Carter is standing inside the cottage.*
> **Move Carter**  **Review later**

It never interrupts and it never undoes. **Review later** puts it on a deferred
list which clears itself when the conflict is actually gone.

**Show** and **lock** are separate controls and neither is a lie:

* a **hidden** character is still in the project and **still blocks an export** —
  checked, because a hidden blocker that stopped being reported would be the
  worst possible outcome of a visibility control;
* a **locked** Characters layer stops character edits and **nothing else** — the
  scenery beneath a locked character still paints, and a terrain pin can still
  be set and cleared. A character lock is not a terrain pin; they are separate
  and both are checked.

---

## 4. Official NPC placement

Press **0** for the Characters tool. Every character on the open map is listed
with **its index**, because the index is the identity the engine uses — an
`interact` id and any index-based reference depend on the order, so it is
reported and never inferred from the display name.

* **Hovering** a target square previews it: the terrain under it by name, and
  whether a character could stand there.
* **Moving** preserves every unrelated field, and is one undoable action.
* **Adding** refuses a duplicate name and refuses to stack two characters on one
  square — it never evicts anybody to make room.
* **Removing** first reports **which references the removal would shift**, and
  refuses one whose references it cannot account for.
* **Editing** is limited to `facing`, `behaviour` and `interact`. Dialogue,
  scripting, events and door linking are **not** in this revision, and the API
  validator is a fixed list of three fields rather than an open name — a client
  that could name any field could write one.
* A record carrying fields this build does not understand is **preserved**, not
  dropped.

The budgets come from the engine's own configuration, not from this toolkit:
**8 characters active per map, 32 in the format, 3 per scanline.** Blocked
terrain under a character **warns** rather than refusing — standing in a wall
is a thing a designer may legitimately do on the way to somewhere else, and an
export is where it stops being allowed.

---

## 5. A clean starting point

**New / Open…** in the toolbar opens the start screen: what is open now, recent
projects, and the fields for a new map.

The **size guidance is live, and it is the service's answer, not the page's
arithmetic** — the byte formula, the one-screen minimum and the 255 × 128 maximum
are engine rules, and a copy of them in the front end would be a second place to
be wrong. Type a size and Studio says what that map would cost in map storage,
how much of the bank is free, and how much would be left; `8 × 8` and `255 × 128`
are each refused **before the map exists**, with the reason.

What you get is exactly what was asked for: the size, filled with a metatile this
project's tileset already declares, and **one start square** so the map is
playable from the moment it exists. **No characters, no doorways and no story
are copied from the demonstration.** Map ids stay dense from zero, and a gap is
filled rather than extended, because the engine's map table has to be dense.

A new map is created **unsaved** — it is the one thing in Studio a closed tab
could lose — so Studio says so and offers to save it immediately. Creating it
writes nothing to the playable export. A name already in the project, or one
that would collide with an existing map's filename, is **refused by name**.

**The guide was corrected.** Every "characters cannot be moved from Studio in
this build" repair instruction is gone (`grep -c` → 0); those diagnostics now say
to press **0** and use the Characters panel, and point at the new `characters`
topic. Two new topics were added (`modes`, `characters`), a third for starting a
new map (`newmap`), the `saving` topic was rewritten for the two-button split,
and the walkthrough's refusal step now presses **Export playable…** rather than
Save — because pressing Save there no longer refuses, which is the point.

---

## 6. Acceptance demonstration

```sh
# everything, in order
python3 tools/run_all.py --engine build/engine-m2f6

# just this revision, headless
python3 tests/test_map4r2.py --engine build/engine-m2f6

# just this revision, in a real browser
python3 tools/studio_checks.py --engine build/engine-m2f6 --only MNOPQ
```

Browser groups added by this revision:

| group | what it demonstrates | checks |
|---|---|---|
| **M** | Design Mode and the project save — the cottage over Carter, saved blocked | 30 |
| **N** | The Characters layer — show, lock, and what each does and does not do | 15 |
| **O** | Repair and export — Carter moved, corrected export, every record intact | 21 |
| **P** | Character placement — add, move, edit, remove, references, budgets | 21 |
| **Q** | A clean starting point — the start screen and a real new map | 25 |

**The Carter walkthrough, as photographed** (`evidence/studio/`):

| | |
|---|---|
| `20-notice.png` | the cottage over Carter: whole footprint, no dialog, a quiet notice |
| `21-saved-blocked.png` | **the saved-but-blocked project** |
| `22-export-refused.png` | the same project refused for export, by name |
| `23-characters.png` | the Characters layer with Carter marked as stuck |
| `24-move-preview.png` | hovering his new square |
| `25-exported.png` | **the corrected export** |
| `26-new-map.png` | live size guidance refusing an 8 × 8 map |

---

## 6a. Check F: the moved character, on hardware

```sh
python3 tools/run_map4r2_runtime.py --engine build/engine-m2f6
```

Everything else in this package is the toolkit checking its own arithmetic —
the records it wrote, the bytes it encoded, the panel it drew. None of it can
say whether the **engine puts him there**. So the whole journey is run once more
through the same `Session` methods the browser calls, a ROM is compiled and
linked from the resources the export promoted, and **Mesen 2.1.1** is asked:

| | |
|---|---|
| the scene | boots into the village; the map's characters are instantiated and the engine's own `ent_count` agrees |
| **where he is** | exactly one character stands on **(6,14)** — and it is him, by the authored identity Studio moved |
| **where he is not** | **nobody** is left on (6,10); not a second copy, not a ghost |
| **solidity** | the player walks the toolkit's own analysed route to (6,13) and steps into him: **refused**, twice, and he is not pushed off the square |
| **facing** | checked before the press, because standing on the right square facing the wrong way looks identical afterwards |
| **interaction** | one press of A publishes **once**, `RESOLVED`, with **his** authored identity, on this map |

**25 of 25 checks pass.** Execution mode is **authentic**: no injected state,
no memory write, no cheat. The route is passed in rather than searched for,
which makes the run a check on the analysis too — if the toolkit's own path
cannot be walked on hardware, it fails and says at which step. It did, twice,
and both were real: the first version routed the player straight **through**
Carter's new square (reachability here is terrain-only and does not know he is
standing there), and the runner now refuses any analysed path that crosses a
character. Evidence and the ROM's hash land in `evidence/map4r2/`.

---

## 7. The demonstration NPC count: ten, not eleven

**The assignment says "all eleven demonstration NPC records". There are ten.**
This is reported rather than quietly rounded to the number in the brief.

Each Watermill fixture carries **ten** NPC records across its four maps:

| map | records | names |
|---|---|---|
| `watermill_i` | 3 | carter, child, fisher |
| `watermill_ii` | 3 | warden, carter, mason |
| `watermill_iii` | 3 | surveyor, child, walker |
| `mill_interior` | 1 | miller |
| **total** | **10** | 8 distinct names; `carter` and `child` each appear in two periods |

Both fixtures (`fixtures/watermill`, the geometry fixture, and
`fixtures/watermill-art`) carry the same ten, so twenty across both. The
engine's own demonstration world carries fifteen across its maps. **Nothing in
this repository has eleven.** The regression check asserts **10** with a comment
saying why, so if the real figure is eleven somewhere I have not looked, the
check fails loudly rather than passing on a coincidence.

Please tell me which set of eleven was meant, and I will point the check at it.

---

## 8. Defects found by these checks, and fixed

**8.1 — A successful export reverted the very edit it had just exported.**
`save()` reloads the tree on success and `_load_tree` prefers the project store,
so an export promoted the new bytes and then reloaded the *stale* store over the
top of them. Silent, and it ate the edit.

**8.2 — Fixing 8.1 the obvious way broke the promise this revision exists for.**
Bringing the store up to date *before* promotion made the two agree — and meant
a **refused** export persisted the broken state into the editable project.
Reopen, whose whole job is to discard edits, then brought the walled bridge
straight back. Caught by the full A–Q run, three groups downstream of where it
happened. The store is now written **between promotion and reload**, from the
same writer, so a refused export writes nowhere and a promoted one agrees with
itself. Both wrong orders are recorded in the code, because each one looks right.

**8.3 — The export staged artwork the staged maps had never heard of.**
`_write_fn` emitted the tileset and sheet only when *this session* had dirtied
them. After a reopen the session reads the project store (which holds artwork a
terrain brush provisioned) while an export stages from the resource tree (which
does not), so staged maps referenced map tiles the staged tileset did not
declare: `INVALID_METATILE`, from an export of a perfectly valid project. The
writer now always emits the complete current state; promotion compares bytes, so
identical files are not promoted.

**8.4 — A project save was seeded with a copy of itself.** `export.materialize`
had no `skip`, so seeding the store from the project root copied
`.nesmap-studio` into `.nesmap-studio/project`.

**8.5 — The notice bar swallowed clicks on the bottom row of the map, even
when hidden.** An author `display: flex` beats the browser's own
`[hidden] { display: none }`, so the bar was laid out whether or not there was
anything to say — and being the one overlay that must take clicks, because it
has buttons, it quietly ate them. Found by the check that samples the four
corners of the canvas.

**8.6 — Group E was reading the wrong string.** The legacy Save tests were
pointed at Export, as asked, but the new "there are things to fix first" prompt
changed the dialog sequence they depended on, so the draft-path check parsed a
refusal message instead of a path. The helper now answers only that prompt, and
only when the project actually has blockers, and leaves a *verdict* dialog for
the caller to read.

**8.7 — A pre-existing one, outside this revision's scope but found by it.**
`check_a_startup` did not assert the landing mode, so group M was asserting it
instead and inherited whatever mode the preceding groups had left behind.
Startup now owns that check and M presses Design explicitly.

**8.8 — A slower answer could put the page a step BACK.** Every reply carries
the whole state, and the snapshot was taken *after* the lock was released — so
two calls in flight at once could each answer with the other's state, and the
reply that arrived last won even when the service had answered it first. Two
checkboxes toggled in the same tick was enough: **show** and **lock** together
left the service correctly locked and the page showing unlocked. The handler
now snapshots under the same lock and numbers the answer, and the page ignores
an answer older than one it has already applied.

**8.9 — A preview that could not describe itself said nothing at all.** The
drawing appeared and the status line silently kept whatever it said before,
which reads as "this gesture has nothing to tell you" rather than as a fault.

**8.10 — A caution that had stopped being true was left standing.** *"Painting
here would block a character at (6,10)"* is false the moment that character is
somewhere else, and a stale warning in the one bar an author trusts is worse
than no warning. Moving, adding or removing a character now clears it. Found in
a screenshot, then made into a check.

**8.11 — The analysed route walked straight through him** (§6a). Reachability
is terrain-only; the engine also refuses a square a solid character stands on.
The runtime runner now refuses any analysed path that crosses a character,
rather than discovering it as an emulator failure at step five.

**8.12 — And two in the runtime harness itself, both recorded because they
looked like engine faults.** Waiting for `demo_redraw`, `fade_level` and
`player_step` to go quiet returned on frame one, *before* the first scene
existed — reading an entity table that had not been initialised yet: eight
slots of `$00`, which looks like eight characters with identity zero, beside a
count of nought. And the first d-pad press after a scene load is absorbed,
measured with a probe rather than assumed, so a route step is allowed a second
press and says when it needed one — while the solidity check deliberately gets
only one, because by then ten consecutive single presses have been honoured.

---

## 9. Known limitations and what was not run

**MAP-4-R1's two outstanding items are now closed**, on the Executive's
instruction, under this assignment's authorization. Both run inside
`tools/run_all.py` and both are written up in `docs/MAP4_REPORT.md` §8.1 and
§8.2:

* **A rule-shaped map, walked in Mesen** — `tools/run_map4_runtime.py`. The
  road the rule shaped carries the player, the water it painted refuses a step,
  a cottage wall refuses a step, the bank it shaped is standable, and the
  hand-authored bridge still crosses after automation ran. **17 of 17.**
* **Responsiveness, measured** — `tools/run_map4_responsiveness.py`, with every
  clock inside the page and the budgets stated before the numbers. **Nothing
  exceeds budget on any map size**; the worst interactive figure is a terrain
  preview at **93 ms p95** on the widest map the bank can hold. A **255×128**
  map cannot be measured because it cannot exist — 32,919 bytes against an
  8,192-byte bank — so the widest (**255×31**) and tallest (**61×128**) maps
  that do fit were measured instead.

**Nothing in MAP-4 or MAP-4-R2 is now left unrun.**

**Deliberately not in this revision:** dialogue, scripting, events, door
linking, object authoring (MAP-5), expanded AI workflows (MAP-6) and
cross-period management (MAP-7). Doorways themselves still cannot be edited from
Studio; painting around them can.

**Limitations of what is here:**

* **Recent Projects and Open Demonstration are informational.** The start screen
  lists them and says what they are; switching the open project from the browser
  is not wired, because the session is one project by construction and changing
  that safely is a larger change than this revision should make.
* **The quiet notice covers the bottom row of the map while it is showing.** It
  has buttons, so unlike the warning bar it cannot pass clicks through. It is
  dismissible with **Review later** and it never appears without a reason.
* **Check F walks one character on one map.** It is the Executive's case end to
  end, not a sweep: a second character, a tier-2 population over the
  eight-active limit, and a move across periods are not covered on hardware.
* **The responsiveness figures are from one host.** Amazon Linux 2, Linux
  5.10.276 x86-64, Firefox 153.8.0esr, headless. They are a measurement, not a
  guarantee on other hardware; the tool is in `run_all.py` so any host can
  produce its own.
* **A big map has to be alone in the project.** The fixture's four maps already
  occupy 2,930 of the 8,192-byte bank, so the widest and tallest maps were
  measured in projects containing only themselves. That is a property of the
  cartridge, not of Studio, but it means the big-map figures are not
  "the fixture plus a big map".
* **Cross-tree writes through shared links stay disabled** (D9), as directed.
  Shared artwork reached through a shortcut is copied into the project instead.
* **A refused export records the attempt** in `.nesmap-studio/project.json`. That
  is editor metadata, not project data, and no project or export byte changes —
  but it is a write, and it is named here rather than left for someone to find.
* The project store has **no link out of it**, asserted directly: a save cannot
  reach the engine, the source fixtures or any other project.

**Reproduction caveat, carried over from MAP-4:** `run_all.py --engine
<elsewhere>` relinks the fixtures' borrowed symlinks. Restore them with

```sh
python3 tools/link_fixture.py --engine ~/workplace/jrpg-engine
```

---

## 10. Decisions — raised, and answered

All four were put to the Executive and all four are settled. Recorded here so
the reasoning is not lost.

1. **The demonstration NPC count: ten, not eleven** (§7). **Correction
   accepted** after independent verification of the pushed resources; the
   assignment's count was wrong. The ten-record regression assertion stays as
   it is.
2. **A refused export records the attempt** in `.nesmap-studio/project.json`
   (§9). **Approved as persistent metadata** — knowing when an export failed
   and why is useful — on the condition that the authored map content and the
   previous playable export are unchanged, which §2 and the checks in groups
   E, I, M and N establish byte for byte.
3. **MAP-4-R1's two outstanding items.** **Complete both under existing
   authorization.** Done: §9 and `docs/MAP4_REPORT.md` §8.1 and §8.2. The R2
   character verification was accepted as satisfying its own requirement; R1's
   terrain walk and responsiveness measurement were independently outstanding
   and are now closed.
4. **Resetting the review sample.** **No further action required** — the
   qualification run established that the sample is current, because
   `run_all.py` rebuilds it with `--force` on every run.
