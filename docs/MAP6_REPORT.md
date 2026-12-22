# MAP-6 — Hybrid map proposals

**Closure package. Executive review. Option C: the complete browser workflow in
one milestone.**

Baseline: accepted MAP-5-R1 (`ebad9b2`). Engine **m2f6-complete**, commit
`81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`, read through a read-only
`git archive` at `build/engine-m2f6/` — **not** a checkout. No engine source was
read for this milestone beyond the record limits the toolkit already reads, and
none was modified.

---

## 1. What a designer can now do

Select a meadow. Ask an external assistant for a village layout. Bring the
result back into Studio. Keep the street and the cottages, reject the forest.
Walk the result. Undo the whole change once.

**Everything inside Studio works offline.** No provider account, no API key, no
automated upload, no engine checkout, no compiler and no ROM build is needed to
propose, inspect, apply or walk a layout. Studio writes a brief; the designer
hands it over by hand; the reply comes back as a paste or as a file inside the
project. **There is no network call anywhere in the proposals path** — the only
outward act in the whole feature is the designer pressing *Download* or *Copy*.

---

## 2. Giving the assistant the right context

**A visible Proposals panel**, with *the whole map* or *my selection* as the
region. It reads the **current unsaved document**, and a brand-new blank map is
a valid target.

**The brief** (`nesmap-brief/1`) carries the map, its display name, period and
kind; its dimensions; the coordinate convention in words; the selection
rectangle and the rule that every square must be inside it; the terrain in the
selection **as metatile names, row by row**; a **ring of context one square
deep outside it**, so a road can be asked to meet what is already there; every
protected square **with its reason**; the brushes and building presets *this*
project has, each marked ready or not and saying what is missing; the five
actions; the limits; the reply contract; and **a valid example generated from
this project's own brushes** — an example that named a brush the reader's
project lacked would be worse than none.

**What stays out, by construction rather than by filtering**: file paths, the
project's location, credentials, other maps' contents, the narrative, the
character roster. The headless suite asserts the absence of each.

**Studio issues the identifiers and computes every hash.** The brief's
`echo_these_verbatim` block carries the map name, the base revision and a
`brief_id` that is a hash of *(map, revision, region)*. An assistant cannot
invent one Studio will accept, and a reply echoing one is a reply to a brief
that really existed.

**The designer reads it first.** The dialog shows the prompt and the entire
brief as text, with *Download the brief*, *Copy the prompt* and *Copy the
brief* beside it. **Sharing remains a manual action.**

---

## 3. Interpreting a versioned proposal locally

**`nesmap-proposal/1` is untouched** — the cell-list format, its CLI commands
and its four regression tests in `tests/test_toolkit.py` all still work, and
`tests/test_map6.py` asserts both that a version-1 file still applies *and*
that the version-2 path recognises one and says so instead of mangling it.

**`nesmap-proposal/2` says what to build, not which characters to write.** Five
actions, each with stable operation ids, labels, dependencies, a target and
deterministic parameters:

| action | what it is |
|---|---|
| `route` | a connected line — a road, a river, a path, a fence — through two or more points, joined in order |
| `area` | a filled rectangle of one brush: a wood, a clearing's paving, a public square |
| `clear` | erase one brush's terrain from a rectangle, repairing what it leaves behind |
| `building` | one building from a preset, placed whole or not at all |
| `approach` | a walkable way from a building's door to somewhere a player can already reach |

Streets and settlement layouts are these five combined — the sample's reply is
a street, a square, two cottages and two door approaches. **The schema is
published** (`proposal_schema`, downloadable from the dialog) as JSON Schema
2020-12, and it is descriptive: `proposal.parse` is the validator, because a
second one that could disagree with it would be worse than none.

**Both import paths go through one validator and one planner.** A pasted string
and a file inside the project produce byte-identical plans — the walkthrough
asserts exactly that, because the file path is the one an attacker reaches for.

**Resolved against the active project.** Every operation names a brush or a
preset from the brief's own lists; an operation naming something this project
does not have is refused **by name, with the available list**. There is no
hard-coded Watermill glyph, no ENV asset and no automatic tileset replacement
anywhere in the path: `tests/test_map6.py` applies the same operations to a map
with a different legend and watches the legend entries arrive **inside the same
transaction**.

**Everything arriving is data.** Bounded before it is allocated or iterated:
256 KiB, 12 levels of nesting, 64 operations, 64 points per route, 4,096
squares per rectangle, and **20,000 squares of expanded work across the whole
proposal, estimated before a single cell is computed**. Refused by name:
malformed JSON, prose around it, an unknown top-level field, a made-up
revision, fractional or textual or boolean coordinates, an unknown action, a
field an action does not use, a missing required field, a duplicate id, an id
with punctuation in it, a dependency that does not exist or comes later or is
itself, an approach from something that is not a building, a proposal for
another map, and an out-of-bounds write.

**Labels are plain text.** Control characters are stripped; the rest is kept
verbatim and rendered with `textContent`, never parsed as markup. **Nothing is
executed, fetched or opened** — `proposal.py` imports no `subprocess`, no
`urllib`, no `socket`, and contains no `eval` or `exec`, which is asserted
rather than asserted-in-prose. The file route is confined to `.json` inside the
open project by the same check the MAP-5-R1 media route uses. Studio's token,
revision and origin protections are unchanged.

**Every refusal names the operation, the location where there is one, the cause
and the repair.** A conflict adds *"Ask for this work to go round it, or move
the thing in the way yourself first — Studio will not write over it."*

---

## 4. Preview and choose

**The original and the proposed map at matching zoom and position**: the canvas
redraws from the proposed rows in place, and *Showing: after / before* swaps
them without moving the zoom or the scroll position by a pixel (asserted).
Every changed square is outlined, the authorized region is dashed, squares two
operations write are marked in amber and conflicts in red with a cross.

**Per-operation controls, Accept all and Reject all**, with counts. For a
route, an area, a clearing or an approach, *Show the squares…* lists them and
lets the designer untick them one at a time. **A building is one unit** and the
card says so: *"a building is placed whole or not at all — the smallest thing
you can reject here is this building."*

**Recomputed from the same baseline after every selection change.** Not
filtered: `enabled` and `excluded` change the *input*, and the whole plan is
computed again from the map as it is now. Rejecting a cottage removes the
shaping its walls caused; excluding one square of a road makes the rule **shape
what is actually left** around the gap rather than leaving a bend to nowhere.
The measured cost of that decision is in §8 — 16 ms at worst, on the largest
map this engine can hold.

**Dependencies are explained, and orphans are never silently re-enabled or
silently applied.** An operation whose reason for existing was rejected is held
back in a fourth state, `orphaned`, with the reason: *"cottage-west was
rejected"*. Accepting what it needed brings it back **when the designer says
so**, never on its own.

**Identical input yields identical results**, asserted over the whole plan —
cells, rows, legend and operations — three times in a row, not over a count.

**Protected, and refused by name:** pins, characters, the starting position,
doors, the squares players arrive on, landmarks, planning markers and terrain
the rule set protects (a bridge, a doorway). A subtlety worth stating: the
terrain rules *skip* a pinned or protected square rather than refusing it, which
is right for a designer's own brush — they can see the pin they placed. A
proposal is written by something that cannot, so Studio checks the squares an
operation **asked for** as well as the ones it changed, and refuses the
operation.

**Every write inside the authorized region, including automatic edge repairs.**
An operation whose shaping reaches outside the selection is held back in the
state `outside`, with the squares named: *"Studio will not widen the selection
for you: expand it and plan again, or move the operation."*

**Findings before and after, told apart.** The project's own validator runs over
the same map set with the proposed rows substituted in; `new`, `fixed` and
`unchanged_count` are reported separately, so an existing problem is never
presented as something the proposal caused. Capacity before and after is
reported with the note that a repaint costs nothing and a new map tile does.

---

## 5. Apply, walk and undo

**Import, preview, cancellation and rejection write nothing** — not a square,
not a history entry, not a byte on disk. Asserted by hashing the project before
and after three full rounds of import, preview, choose, exclude and discard.

**At Apply, everything is re-checked inside the mutation**, under the same lock:
the open map, the base revision, the reviewed revision the page sends back, the
selection, the rules and the resources. A plan that has gone stale — including
because another tab edited the project — is **refused**, with a message that
says what to do: *"take a fresh brief, or re-import the reply against the map as
it is now and look at the differences."* **There is no force door for a semantic
plan.** The version-1 explicit override contract is separate and still there.

**Exactly the reviewed subset, in one undoable transaction.** The write is a
single `document.apply_result`, which swaps rows, legend and editor metadata
together or not at all. An induced failure in that call leaves no row, no
legend entry, no revision change and no history entry — and leaves the reviewed
proposal in place to try again. Empty changes create no history, which is that
function's own contract. Undo and redo restore all of it, the legend included.

**Save Project and Export playable are still explicit** and the export gates are
unchanged. A proposal cannot smuggle anything past them: the sample's applied
result exports through the same three gates, and an unfinished map can be
previewed and walked while an invalid export is still refused.

**▶ Playtest walks the unsaved result immediately**, and exits back to the
editor with its history intact.

---

## 6. The acceptance scenario, walked

`tools/run_map6_walkthrough.py` builds the sample and presses every button:
**39 of 39**.

| | |
|---|---|
| the sample | a blank village, a river with **one pinned crossing**, a resident, a starting position, a selection around the crossing |
| the brief | describes the selected land, carries the request, and **names the pinned crossing as protected** |
| both import paths | a pasted reply and the same reply read from a file in the project produce **byte-identical plans** |
| rejecting independently | the grove and the east cottage rejected; **the east cottage's path held back as orphaned**; the west cottage and its path untouched by that decision |
| the comparison | the applied result equals the preview **square for square** |
| walking it | the player crosses the **still-pinned** bridge and reaches the retained front door; the bridge is still a bridge and the resident still stands where they were |
| undo and redo | one undo takes the whole proposal back, pin included; one redo puts all of it back |
| save, restart, reopen | the result survives, with the pin, the resident and the starting position |
| export | **it exports**, through the existing gates |

**The reply is hand-authored and says so**, in the file (`"author": "hand-authored
sample (no assistant was called)"`), in the sample's README, in the builder's
own docstring and here. No provider was called. What the sample demonstrates is
*Studio's* side of the exchange — reading a reply, resolving it against this
project's brushes and presets, previewing every square, and applying only the
part the designer keeps. Whether a particular assistant writes good JSON is not
something this toolkit can qualify, and it does not claim to.

---

## 7. The cases §4 of the assignment asked for

| case | what happens |
|---|---|
| stale input | refused, with the revision it was written against and the one the map is at now; no force door |
| overlapping operations | both named; the later one wins; the squares are marked in amber on the map and counted in the panel |
| a dependency removal | the dependent operation becomes `orphaned`, with the reason, and writes nothing |
| a boundary repair | shaping that reaches outside the selection puts the operation in `outside` and names the squares; **never silently widened** |
| unsupported terrain | refused by name, with the list of brushes this project does have, and with what the artwork is missing |
| a changed legend | the brief advertises what is ready; a brush whose map tiles are absent is refused before it runs; legend entries a brush needs arrive inside the same transaction and leave with one undo |
| wrong period | a proposal is for one named map; another map's proposal is refused, and switching maps drops a pending plan rather than carrying it |
| malformed and oversized input | nine shapes of malformed input and six distinct bounds, each refused by the limit, by name |
| cancellation | discards the plan and writes nothing; the note says so |
| an injected apply failure | **no partial edit**: no row, no legend entry, no revision, no history — and the proposal survives to be retried |
| an alternate legend | the same operations on a map with a different legend, applied and undone — **semantic portability**, which a version-1 cell list cannot do at all |

---

## 8. Numbers

**Where.** Linux 5.10 x86-64 (Intel Xeon Platinum 8252C, 8 cores), Python
3.15.2, **Firefox 153.8.0esr** driven headless over Marionette by the
dependency-free client in `tools/browser.py`.

**Revision.** Committed locally on `main`. See §11 for publication status.

| suite | tests |
|---|---|
| `test_toolkit` · `test_map1` · `test_map2` · `test_map3` | 61 · 40 · 51 · 25 |
| `test_studio` · `test_diagnostics` · `test_map4` · `test_map4r2` | 32 · 23 · 35 · 37 |
| `test_preserve` · `test_map4r3` · `test_map5` · `test_map5r1` | 17 · 29 · 38 · 25 |
| **`test_map6`** (new) | **37** |
| **headless total** | **450** |
| browser groups A–W (retained) | 743 |
| **browser group X** (brief, review, apply) | **56** |
| **browser total** | **799** |
| **the acceptance walkthrough**, button by button | **39 of 39** |
| MAP-5-R1 playtest walkthrough (retained) | 30 of 30 |
| MAP-5 round trip in Mesen (retained, unchanged) | 29 of 29 |

**Planning, measured** (`evidence/map6/timing.json`; the clock is in the
service process, around the same `Session` calls the route makes). Budgets
stated before the numbers: 250 ms comfortable for one decision, 1,000 ms
noticeable, 3,000 ms a defect.

| map | squares planned | brief | plan | **recompute a subset** | apply |
|---|---|---|---|---|---|
| a typical village, 28×20 | 87 | 0.5 ms | 2.8 ms | **5.0 ms** | 2.5 ms |
| the widest legal map, 255×31 | 314 | 4.1 ms | 13.1 ms | **32.9 ms** | 9.7 ms |
| the tallest legal map, 60×128 | 119 | 2.4 ms | 7.2 ms | **15.4 ms** | 5.5 ms |

All p95, all **comfortable** — the worst figure is 33 ms against a 250 ms
budget. The widest and tallest are computed from the engine's own limits: a map
larger than those cannot exist in an 8,192-byte RESMAP bank, so there is nothing
slower to measure. The recompute figure is the one that matters, because it is
what a designer pays every time they change their mind about one operation, and
33 ms at the worst legal size is what makes "recomputed from the baseline, every
time" an affordable promise rather than a slogan. (These are the figures from
the full suite, where browsers and compilers run alongside; on an idle machine
the same measurement reads 4.2 / 15.9 / 8.3 ms.)

**`tools/run_all.py --engine build/engine-m2f6`: 47 of 47 steps passed**,
zero failures anywhere.

**Three more harness races fixed, found by this work** — all in the shared
browser checks rather than in the feature, and all of the same shape: a click
that lands on something other than the control it aimed at. Group W left its
export-verdict dialog open over group X; the palette helper took a swallowed
click as a palette that does not respond; and group X's own geometry was
hard-coded, so it failed whenever an earlier group's planning marker landed
where the street wanted to go — which was the feature working. Each now resets
the input state, confirms the press, and says what was under the pointer when
it cannot.

**Screenshots.** `evidence/studio/39-proposal-brief.png`,
`40-proposal-review.png`, `41-proposal-rejected.png`, plus the six-step capture
of the acceptance walk in `build/map6/shots/`.

**Review-project integrity.** `tools/run_all.py` reports the authored review
projects byte-identical after the whole run, as it has since MAP-4-HQ. The
Executive's own `test2` and `thornbury_cottage` maps in
`review/watermill-map4/.nesmap-studio/` are untouched and deliberately not
committed — they are working-copy state, not toolkit output.

---

## 9. Not tested, and not claimed

* **No assistant was called, and none can be from inside Studio.** The quality
  of a real reply is outside what this toolkit can qualify. What is qualified
  is every byte of Studio's handling of one.
* **Only Firefox 153.8.0esr on Linux x86-64.** The panel uses no framework;
  `navigator.clipboard` and the blob download are the two most
  browser-specific things in it, and both have a stated fallback (the text is
  selected for Ctrl+C).
* **The `clear` action repairs edges through the terrain rules' own erase
  path.** A clearing whose repair wants a square outside the selection is held
  back rather than widened — correct, and it means some legitimate clearings
  need a slightly larger selection than a designer might first draw.
* **Overlapping operations are resolved by order, not by intent.** The later
  operation wins and both are named; Studio does not try to work out which the
  assistant meant.
* **An `approach` is an L, horizontal first.** Deliberately deterministic
  rather than clever: a route the designer can predict and the preview can
  reproduce. It is not a shortest-path search around obstacles.
* **The brief's ring of context is one square deep.** Enough to meet an
  existing road; not enough to reason about a whole neighbouring region.
* **No new runtime feature and no dedicated ROM build.** This is an editor
  change, and the MAP-5 Mesen round trip is retained unchanged as evidence that
  nothing in the runtime path moved.

---

## 10. The sample, and one launch command

```
python3 tools/make_map6_sample.py --engine build/engine-m2f6
./studio --project build/map6/sample/projects/meadowford --engine build/engine-m2f6
```

The builder prints the second line. The sample is **disposable**, written under
`build/` through the same guard the review sample uses: absent or unreadable
generator metadata means *protected*, and `--force` moves work aside rather than
deleting it. It carries its own numbered walkthrough
(`README-MAP6-SAMPLE.md`), the brief, the prompt, the schema and the
hand-authored reply.

The Executive walkthrough for the review build is `review/START-HERE.md` §2h,
*Five minutes: ask an assistant for a village* — eight steps, no programming,
nothing saved until you say so.

---

## 11. Two files missing from the review copy — reported, not explained

**The assignment asked that `test2` and `thornbury_cottage` in
`review/watermill-map4` be preserved. They are gone, and I cannot tell you what
removed them.** What the evidence says, exactly:

* The MAP-5-R1 closure run recorded **46 files** under `review/watermill-map4`,
  before and after — that figure is committed in
  `evidence/review-integrity.json` at `05831d5`.
* Every MAP-6 run records **44**, before and after. So the suite did not remove
  them: each run found the same count at its start and its end.
* The loss therefore happened **between** the MAP-5-R1 closure run and the
  first MAP-6 run.
* `review/watermill-map4/.nesmap-studio/project.json` was rewritten in that
  window and now lists the original five maps. The two map files are absent
  from the project store, from the resource tree, from the journal, and there
  is no `project-discarded-*` directory. They were never committed, so the
  repository does not have them either. **They are not recoverable from
  anything in this tree.**
* **No tool I invoked names that path.** `make_map4_sample.py` is the only tool
  that defaults to `review/watermill-map4`, and every invocation in the logs
  passed `--out build/qualify/watermill-map4`. Everything else in the MAP-6
  work writes under `build/` or a temporary directory.
* The toolkit's promotion path **cannot** delete: `export.stage_and_promote`
  refuses a staged tree that is missing a live file, by design. The one place
  in the toolkit that deletes a project file is `export._rollback`, which
  removes files whose `sha_before` is `None` — "the file did not exist before"
  — when an interrupted promotion is recovered. That is the shape of this loss
  (exactly the two files that were newest), but I have no journal left to prove
  it happened, and a rollback runs only when a store is opened after an
  interrupted write.

**Two things worth doing, neither of which I did without asking:**

1. **The integrity check cannot see this.** It snapshots at the start of each
   run and compares with the end of the same run, so anything lost *between*
   runs is invisible to it — which is how this went unnoticed for a day. The
   committed `evidence/review-integrity.json` already carries the counts, so
   comparing against the last committed figure would have caught it
   immediately. That is a small change to `tools/run_all.py` and I would rather
   you chose whether a drop should fail the run or only warn.
2. **`_rollback` deleting a file is correct for a half-written export and
   dangerous for a project store**, which is the only copy of anything not yet
   exported. Moving such a file aside instead of unlinking it — the way
   `project.discard` already does — would make this class of loss recoverable.
   That is an engineering change to a path MAP-6 did not touch, so it is not in
   this commit.

---

## 12. For the Executive

1. **Nothing has been published.** The work is committed locally on `main`;
   `origin/main` was at `ebad9b2` when this was written, and this session has
   never pushed. Publication is your call.
2. **The one judgement worth your attention** is §3's refusal rule: an
   operation that *asks* to write a protected square is refused outright rather
   than applied with that square skipped. It is the conservative reading, and
   it means an assistant that routes a road across a bridge gets a refusal
   instead of a road either side of it. If you would rather see the road with a
   gap, that is a different product decision and a small change.
3. **ENV-001-B, ENV-002, engine modifications and production content
   installation remain separate**, and nothing in this milestone touches the
   engine, the production game data or any authored project.
