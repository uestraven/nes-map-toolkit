# MAP-3-R1 — Integrated user guide and clearer diagnostics

**Closure package. Executive usability review.**
Built on MAP-3 Rev 2 (`docs/MAP3_STUDIO_REPORT.md`), which stands.

---

## 0. The short version

A first-time designer can now find instructions without leaving the canvas,
read why a save failed, jump to the square at fault, repair it, and see the
list empty. **Browser checks A–I: 266 of 266 pass**, 147 of them new.

The message catalog covers **every one of the 90 finding codes the toolkit can
raise** — nothing falls back to the generic entry — and the Executive's exact
five reported findings come out as **two primary issues with all five checks
accessible**, reproduced both from the pasted records and from a live validator
run compared by identity and multiplicity.

Two defects were found by the new checks and fixed. Both were mine, both were
introduced by this milestone's own work, and both were the same mistake —
**something drawn over the map that swallowed clicks on the squares beneath**:

| | defect | found by |
|---|---|---|
| **R1-1** | The **first-use card floated over the bottom-right corner of the canvas**. A designer who left it open could not paint there. It is now inside the right-hand panel, where it covers nothing. | check B's paste-over-the-edge case failing to place a clip at (30,23) |
| **R1-2** | The **preview warning bar took vertical space when it appeared**, shrinking the canvas and moving the map under the pointer *in the middle of the very gesture the warning was about*. It is now overlaid, with `pointer-events: none`. | the same check, still failing after R1-1 was fixed |
| **R1-3** | **Moving the NES screen was effectively undiscoverable.** The grab target was the outline's *one-cell perimeter*, it needed a modifier held at the same time, nothing was drawn moving until release, and there was no cursor hint — so the only way to learn whether a grab had caught was to let go, and a miss painted terrain instead. §5a. | Executive feedback |

A new check samples the four corners and the centre of the visible canvas and
requires the canvas itself to be what is there, so neither can come back.

**The engine checkout is clean again.** §8 of the Rev 2 report asked for a
re-measurement once the in-progress battle work landed; it has (`431c76d`,
`git status` empty), and everything still reconciles.

---

## 1. Baseline

| | |
|---|---|
| built on | **`9b2df0b`** (MAP-3 Rev 2) and **`4e9e70a`** (its coordinate-readout fix), which was `HEAD` with a clean tree |
| engine | `/home/paulcoh/workplace/jrpg-engine` at **`431c76d`**. The authored resources are untouched and `tests/test_map3.py` asserts them byte-identical after every exercise. The checkout was **clean** when the closure run was taken; three engine-side files appeared afterwards (`docs/milestones/M2F6_CLOSURE.md`, `M2F7_HANDOFF.md`, and a build log under `evidence/`) — documentation and evidence from the engine team's own M2F6 closure, none of it a resource and none of it written by this toolkit |
| browser | **Mozilla Firefox 153.8.0esr** (`rv:153.0`), headless, over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64, Python 3.15.2 |
| launch | `./studio` — unchanged |

---

## 2. What was asked and what was done

### Side guide

| the assignment | state |
|---|---|
| Extend Help into a collapsible, searchable right-side guide | **done.** The right strip is now two panels on one surface: **Editing** and **Guide**. `›` collapses the whole strip; a `‹` handle brings it back |
| Keep the map usable while reading | **done and tested.** The guide is a panel, not a dialog. Check H paints two squares *while the guide is open* and confirms both the paint and the page |
| Quick return to the inspector and diagnostics | **done.** `Escape`, the **Editing** tab, or **Back** |
| Preserve scroll, selection, zoom, period, edits, undo on switching | **done and tested.** Switching only shows and hides DOM — nothing is re-fetched or re-rendered, so these survive by construction. Check H establishes all six, reads the guide, and compares every one |
| A short Watermill walkthrough | **done.** `Start here — Watermill Village in ten minutes`, six numbered things to try |
| A dismissible first-use introduction that can be reopened | **done.** Shown once (remembered in `localStorage`), reopenable from the Guide tab for ever after |
| Cover painting, selection, shortcuts, artwork, palettes, shared vs local, periods, collision, routes, landmarks, capacity, troubleshooting, Save/Draft/Reopen | **done.** 14 topics |
| Describe only features that work in this build | **done.** Where a repair is outside this build the guide says so and names the milestone |
| Each tool: purpose, steps, a concrete example, how to undo or cancel | **done and tested.** Check H asserts all four blocks on all five tool pages |
| Explain four-connected fill, Shift-drag for the NES viewport, Save covering every edited map, keeping a draft | **done.** Each has its own section |
| Contextual help for the active tool | **done.** `?` opens the page for the tool in hand, and the page follows the tool while the guide is open |
| Links from each diagnostic | **done.** **Learn more** on every issue card |
| Stay on a chosen page while painting | **done and tested** |
| Search by everyday language, technical terms, and exact codes | **done and tested.** Six queries checked: `can't save`→saving, `flood`→fill, `metatile`→artwork, `ROUTE_START_BLOCKED`→routes, `BANK_OVERFLOW`→capacity, `NPC_IN_TERRAIN`→collision |
| Hover and keyboard-focus hints, visible focus, accessible names, text labels for severity | **done.** Every control has a `title` and an accessible name; focus rings are visible; severity reads **Must fix** / **Check this** / **For information** in text beside the colour |
| Keep help shortcuts out of text fields | **done and tested.** Check H types `fill`, then `g` and `3`, into the search box and confirms the tool and the grid are untouched |

### Diagnostic presentation

| the assignment | state |
|---|---|
| Inventory all Studio-visible failures | **done.** §4 |
| A reusable catalog keyed by stable codes and structured context | **done.** `nesmap/diagnostics.py`, 92 entries |
| Keep the existing validator authoritative | **done and tested.** `presentation_does_not_change_findings_or_the_save_decision` |
| Add structured fields where necessary without changing verdicts | **done.** Exactly two: `goal_blocked` and `start_blocked` on route findings. §5 |
| Never infer a cause from a string; never hard-code the fixture | **done.** Every association comes from `detail`, the authored map or the tileset. There is no fixture name in the module |
| Headline, location, consequence, repair the interface supports | **done** for all 92 entries |
| Use map display name, period, character name, terrain, route endpoints | **done.** `Watermill Village · Period I · (3,12)`; `Carter cannot stand here`; `from the starting position to mill door` |
| Prefer the designer's words; keep technical terms for lookup | **done.** starting position, walkable, map tile (16×16), graphics memory, map storage — with `terms` carrying the technical ones into search |
| Show actual usage, limit and excess for capacity | **done and tested.** `Using 8321 of 8192 — 129 over the limit.` |
| **Show on map**: right map and period, centred, highlighted, with terrain and walkability | **done and tested**, including from a different map while zoomed to 4× and scrolled away |
| Routes: distinguish endpoints from a proven obstruction | **done.** A blocked destination is told to paint that square; an obstruction in between is told to look for it |
| **Learn more** opens the relevant topic beside the issue | **done and tested** |
| **Technical details** preserves severity, code, map, coordinates, route identity, original text and metadata, copyable | **done and tested** |
| Preserve distinct routes even when code and cell match | **done and tested.** Check I asserts `route: #0` and `route: #2` are both present |
| Distinguish blocking errors, warnings, information in text as well as colour | **done** |
| For a refused save: previous export, edits, whether a draft was written | **done and tested.** §6 |
| A safe fallback for unknown errors; no invented fix; no traceback in a headline | **done and tested** |
| Offer an appropriate action instead of a meaningless location | **done.** Chosen by topic, not by scope alone |

### Related errors and editing warnings

| the assignment | state |
|---|---|
| Group by a *demonstrated* shared cause within the same map and period | **done.** §5 |
| For a blocked start, link routes using that start and routes whose destination is that same blocked cell | **done and tested** |
| An unrelated path failure, including one with a nearby coordinate, stays visible | **done and tested** |
| Keep ambiguous findings separate | **done and tested.** The pasted records, which carry no map or route identity, are deliberately *not* grouped |
| Show both the number of issues and the underlying checks | **done.** `2 to fix · 5 errors · 3 warnings`, and `Technical details — 4 checks` |
| Never remove findings from the validator, logs or the save decision | **done and tested.** `every_finding_survives_grouping`, and the snapshot carries both lists |
| Refresh after painting, undo, redo, period change, artwork/collision change | **done.** Every mutation answers with the new state, issues included |
| Recompute after repair and discard stale responses | **done.** The issues are recomputed from the revision; the warning uses a sequence number so a later gesture discards an earlier reply |
| A newly revealed route failure appears immediately | **done and tested** |
| Preserve required / optional / gated | **done and tested** |
| Explain that route checks examine terrain only | **done.** In the guide, in the API response, and in the repair text |
| Warn during a preview when terrain would block a start, character or required entrance | **done and tested** |
| Summarise large operations without repeated dialogs | **done and tested.** 108 squares → one sentence |
| Warn on completion when a preview is unavailable | **done.** Fill and paste warn after the fact, because a flood's extent is not knowable until it has run |
| Avoid warnings for walkable replacements | **done and tested** |
| Each gesture stays one undo operation | **unchanged and still tested** |
| Never move characters, repair terrain or change the map automatically | **done and tested.** `the_warning_never_repairs_anything` compares the whole snapshot before and after |

---

## 3. What was built

```
nesmap/diagnostics.py                1002  the catalog, the context, the grouping
nesmap/studio/static/guide.js         569  14 topics, the search index
tests/test_diagnostics.py             579  23 tests, no browser
nesmap/studio/static/studio.js       2226  (+602)  issue cards, guide panel, warnings, Screen tool
nesmap/studio/static/studio.css       343  (+139)  the new surfaces
nesmap/studio/static/index.html       292   (+61)  the two panels, the warning bar, Screen
nesmap/session.py                    1290  (+118)  issues(), preview_warnings()
nesmap/studio/server.py               462    (+7)  /api/issues, /api/preview
nesmap/routes.py                            (+18)  route identity in the detail
tools/studio_checks.py               1896  (+788)  checks H and I, the screen drag
```

Revisions (sha256, first 16):

```
nesmap/diagnostics.py            42e91be9b1ac7f04
nesmap/studio/static/guide.js    4ca50b18795a60eb
nesmap/studio/static/studio.js   090002e3d184dfe4
nesmap/studio/static/studio.css  56b0978d64e53da3
nesmap/studio/static/index.html  d0fa6f2ebfe2d3b3
nesmap/session.py                7f37932f4dbf6a59
nesmap/studio/server.py          ff85b659a63ff5e6
nesmap/routes.py                 e3e5484f8acb841b
```

### Where the line is

`nesmap/diagnostics.py` is **presentation only**. It does not validate, does
not change a severity, does not add or remove a finding, and has no effect on
whether a save is refused. The module's own docstring says so first because it
is the whole constraint, and a test asserts it.

The one thing it reads a message string for is **displaying it verbatim**.
Every association it draws comes from structured context, so rewording a
message cannot silently change what Studio groups or claims.

---

## 4. Catalog coverage

| | |
|---|---|
| finding codes the toolkit can raise | **90** (`validate` 57, `safety` 27, `routes` 5, `periods` 3, `shared` 2 — two shared with `validate`) |
| explicit catalog entries | **92** (the 90, plus two aliases) |
| **falling back to the generic entry** | **0** |

By guide topic: artwork 21, saving 27, collision 11, doorways 10, mapfile 6,
routes 5, capacity 5, screen 4, periods 3.
By scope: project 46, cell 26, map 16, set 4.

Also catalogued, outside the 90:

* **Six save stages** — `validation`, `compiler`, `destructive`, `shared`,
  `source_drift`, `staging` — each with a headline and the guide topic to read.
* **The refusal guarantee**, which is the same for every refusal and is stated
  every time: nothing written, previous export intact, edits still open.
* **The unknown-code fallback**, which states only what is known, offers only
  the Draft, and keeps the original text out of the headline and in the
  technical block.

### The fallback list

Nothing falls back today. The fallback exists for a code this build has never
seen — a checker added later, or one the engine starts emitting. Its behaviour
is tested (`an_unknown_code_gets_a_safe_fallback`): headline names the code,
no invented repair, no traceback promoted, original text preserved in full.

### Where guidance is still generic

Stated plainly, because the assignment asked:

* **27 destructive-change codes share one repair** — "undo back to before the
  change, or confirm it deliberately when Studio asks." That is genuinely the
  only thing to do about any of them, and each still gets its own headline
  naming what would be lost. It is generic because the answer is.
* **6 map-file codes** (`ROW_WIDTH`, `ROW_COUNT`, `DIMENSION`, `MAP_ID*`,
  `LEGEND_KEY`) say Studio cannot repair them in this build and point at the
  Draft. That is not generic so much as honest: the controls do not exist.
* **21 artwork codes** mostly resolve to "Open Artwork… and correct it there."
  Each names the specific thing that is wrong; the action is the same because
  there is one place to do it.

---

## 5. Grouping: what it will and will not claim

The only association drawn: **a cell proven not walkable, in a given map and
period, absorbs the path failures that provably hinge on that same cell** — a
path whose *start* is that cell, and a path whose *destination* is that cell
and which the route analysis reports as blocked at the destination.

"Proven" means a finding said so with structure, or the project's own terrain
does. A coincidence of coordinates is not a proof.

What it deliberately does not do, each with a test:

* **Never across maps or periods.** The same square blocked in Period I and
  Period II is two problems, each keeping its own four checks.
* **Never a path failure that merely passes nearby.** After the start is
  repaired, three crossing failures appear as three separate issues, each with
  one check, even though two of them share coordinates with repaired squares.
* **Never anything whose structured context is missing.** The Executive's
  pasted records carry no map and no route identity, so they are presented as
  **five separate issues** — uncertainty preserved until the map and routes
  establish the cause, exactly as asked.
* **Never removes a finding.** Every one is inside some issue's `technical`
  list, in the snapshot's raw `findings`, and in the save decision.

### The two structured fields added

`nesmap/routes.py` now records, on route findings only:

* **`goal_blocked` and `start_blocked`** — which of two different failures this
  was. The verdict was already decided by `ok`; these record whether the
  destination itself is unwalkable or something between the ends is, because
  the repairs differ — "paint that square" versus "something in between is in
  the way" — and presentation must not have to guess.
* **The route's full identity on `ROUTE_START_BLOCKED`** — `start_label`,
  `goal_label`, `requirement` and the author's `note`, which the verdict path
  already carried and this one did not. Two declared paths can start on the
  same square; a reader has to be able to tell which is which, and the
  technical block showed `?` for all of it before.

No severity, message or verdict changed. The whole retained regression suite
was re-run after this edit and confirms it.

---

## 5a. Moving the NES screen

Reported by the Executive as *"shift dragging is very hard and there's no
visual indicator that I am successfully dragging"*. Both halves were true, and
there were four separate causes:

| | was | now |
|---|---|---|
| **Target** | the outline's **one-cell perimeter**, on a 32-pixel grid | **anywhere inside the 16×15 box** |
| **Modifier** | Shift, always | a **Screen tool** (`6`) that needs none; Shift remains the shortcut for any other tool |
| **Feedback during** | nothing — `continueDrag` explicitly set the preview to empty and redrew the outline at its **old** position | the proposed position is drawn **solid, tinted and labelled** `NES screen (6, 2)`, with the current position left dashed underneath, and the status line names the square live |
| **Feedback before** | nothing | the cursor becomes a **move** cursor wherever a grab would catch, tracked on pointer move *and* on Shift being pressed or released |
| **Feedback after** | a snap message that fired only when the position changed | *"NES screen moved from (0, 2) to (6, 2). Ctrl+Z puts it back."* |

The ghost and the commit now call **one function**, `proposedView()`, so the
square that is drawn is the square that is written — a preview computed
separately from the action it previews is a preview that can lie.

Choosing the Screen tool also **turns its overlay on by itself**, because a
tool that silently does nothing until a checkbox is found is not a tool.

### A claim I had to correct

The guide, the help text and this report's first draft all said a one-square
drag "rounds back to where it began". It does not: `Math.round(1/2)` is 1, so
**a one-square drag moves two**. The behaviour is the better of the two — a
small drag gets a response rather than nothing — so the behaviour stands and
the claim was corrected in all four places. Studio now says *"it moves in
TWOS: the attribute grid needs an even square"*, and a check asserts a
one-square drag proposes `(2, 2)` rather than asserting the comfortable thing.

Thirteen checks cover it, including that the ghost is **actually drawn** —
sampled from the canvas, not inferred from state — and that Shift+drag with the
pencil selected moves the screen and **paints nothing**.

---

## 6. The refused-save panel

A refusal used to be a dialog, and a dismissed dialog takes its explanation
with it. It is now also a card at the top of the Issues panel, stating in
order the three things Studio knows for certain:

> **Save refused — the map has problems to fix first**
> Nothing was written. The last export on disk is exactly as it was, and your
> edits are still open — undo and redo still work.
> No draft has been written. Press Draft to keep this work outside the project.
> Refused by the project's validator.
> ▸ Technical details — 3 line(s)

Take the draft and the card updates to say *A draft WAS written to …, outside
the project and labelled DRAFT — NOT A PROJECT.* Every line of that is checked,
and `the last valid export is BYTE-IDENTICAL after the refusal` compares the
actual bytes on disk rather than taking the claim on trust.

---

## 7. The Executive regression case

Independent copy of the fixture, materialized, no symlink. Original terrain
recorded: **(3,12) was `path`** — the starting position *and* the
`west_approach` landmark — and **(6,10) was `grass`** — Carter's position. Both
painted with `stone_wall` (solid).

### Pasted records against the live validator

Compared by identity and multiplicity, independent of ordering:

| code | cell | reported | live |
|---|---|---|---|
| `BLOCKED_SPAWN` | (3,12) | 1 | 1 |
| `ROUTE_START_BLOCKED` | (3,12) | 2 | 2 |
| `ROUTE_UNREACHABLE` | (3,12) | 1 | 1 |
| `NPC_IN_TERRAIN` | (6,10) | 1 | 1 |

**Exact match on all five.**

**Documented differences in the live run**, asserted so they cannot change
silently: the live run adds **three warnings** the report omitted —
`LANDMARK_TERRAIN_DRIFT` at (3,12) and two `LANDMARK_INCOMPLETE`
(`ford_south`, `loft_door`, which exist only in Period III). The report listed
errors only. The live run also carries full structured detail where the pasted
records carry none, which is why the live run groups and the pasted one does
not.

### What Studio shows

Two primary issues, five checks accessible — matching the assignment's examples:

> **Must fix — The starting position is blocked**
> Watermill Village · Period I · (3,12)
> The player appears here when the map opens and cannot move: this square is
> stone_wall (not walkable). Two required paths start here and one path ends here.
> → Paint this square with a walkable tile such as path or grass.
> ▸ Technical details — 4 checks (BLOCKED_SPAWN, ROUTE_START_BLOCKED, ROUTE_UNREACHABLE)

> **Must fix — Carter cannot stand here**
> Watermill Village · Period I · (6,10)
> Carter is standing on stone_wall (not walkable), so the character would be
> stuck inside it.
> → Paint the highlighted square with grass, path or another walkable tile.
> ▸ Technical details — 1 check (NPC_IN_TERRAIN)

"Two required paths start here and one path ends here" is counted from the
absorbed findings' own structured identity, not written into the fixture.

### The walkthrough the assignment specifies

1. **Restore `path` at (3,12).** One problem remains, and it is Carter. ✓
2. **Restore `grass` at (6,10).** The list empties; both squares read their
   original terrain; **the clean baseline saves**. ✓
3. **Repeat with the only bridge removed.** While the start is blocked only
   that is reported — the route analysis does not flood from an unwalkable
   start, which is the validator's own behaviour. Repair the start and the
   crossing failure **appears immediately**, as its own issue, with one check,
   presented as a path failure and not as a blocked start. ✓
4. **The same coordinates in another period.** Two problems, named by period,
   four checks each, not merged. ✓

---

## 8. Everything run

### New

| | |
|---|---|
| `tests/test_diagnostics.py` | **23 passed, 0 failed** — catalog, grouping, the pasted case, the live comparison, warnings, the no-change guarantee |
| `tools/studio_checks.py` **H** (the side guide) | **64 passed, 0 failed** |
| `tools/studio_checks.py` **I** (diagnostics and repair) | **64 passed, 0 failed** |

### Retained, re-run at closure

| | |
|---|---|
| `tests/test_toolkit.py` (MAP-0) | 61 passed, 0 failed |
| `tests/test_map1.py` | 40 passed, 0 failed |
| `tests/test_map2.py` | 51 passed, 0 failed |
| `tests/test_map3.py` | 25 passed, 0 failed |
| `tests/test_studio.py` | 32 passed, 0 failed |
| `tools/studio_checks.py` **A–I** | **266 passed, 0 failed** |
| `tools/run_all.py` | see §10 |

Screenshots: `evidence/studio/`, `08-guide` through `13-learn-more` are new.

### Original findings and save decisions, before and after

`presentation_does_not_change_findings_or_the_save_decision` captures the
finding multiset, the validator's verdict and the error count, runs the
presentation repeatedly, and asserts all three unchanged — then asserts the
save is still refused. `the_snapshot_carries_both_the_findings_and_the_issues`
asserts the raw list in the snapshot is exactly the validator's, and that every
finding is reachable through an issue.

---

## 9. Known limitations

1. **One browser.** Firefox 153.8.0esr on Linux x86-64 remains the only tested
   environment. No Chromium-family browser is installed on this host.
2. **Search is substring and keyword matching**, not stemming. `routes` finds
   the routes page; `routing` does not. Every topic carries an explicit
   synonym list to cover the common cases, and every diagnostic code is an
   exact key.
3. **The NES screen moves in twos and cannot be moved by one.** That is the
   hardware, not a limitation of the control, and Studio says so rather than
   appearing to ignore a small drag.
4. **The first-use card is remembered in `localStorage`.** A browser with
   storage disabled shows it on every load. It is dismissible every time and
   covers nothing.
5. **Fill and paste warn after the fact**, not during, because a flood's
   extent is not knowable until the server has run it. The warning says so
   ("This is already painted — Ctrl+Z takes it back").
6. **Route checks remain terrain-only.** Said in the guide, in the API
   response and in the repair text, but it is still a limit of the analysis
   and not of its presentation.
7. **Generic guidance** where the answer genuinely is generic — §4 lists
   exactly where and why.
8. **The guide is English only** and has no print view.
9. **Deferred and untouched:** MAP-4 terrain automation, MAP-5 object
   authoring, MAP-6 wider AI authoring, MAP-7 full period management. D1
   (production capacity) remains with Engine Headquarters. D9 (cross-tree
   writes) remains disabled.

---

## 10. Closure run

`python3 tools/run_all.py` — **28 of 28 steps passed** (one new step: the
message catalog, grouping and warnings).

```
  ok   0.4s  step 2: import, re-save and compare generated bytes
  ok   0.7s  MAP-3-R1: the message catalog, grouping and warnings
  ok   8.0s  MAP-3 Rev 2: the Studio session and its HTTP boundary
  ok   1.3s  step 7: build a ROM from the fixture
  ok   8.3s  step 7: walk the fixture under Mesen 2.1.1
  ok   9.6s  MAP-3 acceptance: the edited ROM, graphics, traversal, collision
  ok   5.9s  MAP-2 item 4: the edited art ROM, verified from PPU data
  ok  16.6s  MAP-1 item 6: an EDITED tree through the compiler, linker and Mesen
  ok  96.9s  MAP-3 Rev 2 + R1: checks A-I in a real desktop browser
  …
  28 of 28 steps passed
```

**The baseline re-measurement §8 of the Rev 2 report asked for has been
taken.** The engine checkout is clean at `431c76d` — the in-progress battle
work was committed — and step 2 (*import, re-save and compare generated bytes*)
passes, as does the ld65 capacity cross-check and all four Mesen
qualifications. The byte-identical claim has an undisputed reference point
again.

---

## 11. Executive walkthrough

`review/START-HERE.md`, extended with two sections:

* **§2a The guide, which does not get in the way** — how to open it, that it
  stays open while you paint, what search accepts, and how to get back without
  losing anything.
* **§6a Read an issue** — the Executive's own case, deliberately provoked, with
  the two issue cards quoted as they appear, what the four-checks block
  contains, and what Show on map and Learn more do.

§7 now also states plainly that Studio will not move a character, repair
terrain or change the map for you, and that where a repair is outside this
build it says so rather than offering a control that does not exist.
