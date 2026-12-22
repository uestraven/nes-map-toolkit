# MAP-5-R1 — Interactive map playtesting

**Closure package. One Executive review.**

Reference revision `28df944` (MAP-5 part 2). Engine **m2f6-complete**, commit
`81436ee2cc40b6db1b9d70fc5ed6158e678d35a4`, read through a read-only
`git archive` at `build/engine-m2f6/` — **not** a checkout, and nothing in the
Executive's `~/workplace/jrpg-engine` was read, written or moved.

---

## 1. What this is, in one paragraph

**▶ Playtest** walks the project **as it is right now**, including work that has
not been saved, in the browser. No engine checkout, no compiler, no ROM, no
emulator, no network, no playable export. It **never calls Save or Export**,
and it cannot change a byte of authored data. It is labelled a **Studio
preview** in its own frame, in its side panel, and in the payload it is built
from, because it enforces **no** graphics, bank, sprite or scanline budget: a
map that walks perfectly here can still be refused by **Export playable…**, and
**the export is the authority**. **Mesen remains the production qualification
path**, unchanged.

The experience the assignment asked for works, end to end, and is pressed key
by key by `tools/run_map5r1_walkthrough.py`: draw a street and a cottage, link
the door, put a resident inside with a drafted line, press Playtest **without
saving**, walk through the door as Celestina, speak to the resident, leave,
return to the same editing session, change the street and immediately walk it
again.

---

## 2. A defect found in the engine's own documentation, and corrected here

This is first because it changed the code, three documents and a test.

MAP-5 traced the transition firing rule from the **comment block** above
`player.s::trans_check`, which describes a `trans_armed` flag: a trigger fires
only while armed, crossing clears it, and completing a step onto a square that
is *not* a trigger sets it again. **The code does not do that.** It reads
`trans_sup_valid` / `trans_sup_x` / `trans_sup_y`, which `player_init` sets to
the **arrival metatile** at every scene load, and which `trans_check` clears
first and unconditionally the moment the player's metatile differs. The
engine's own comment explains why the narrower rule was chosen:

> Suppressing the one tile rather than disarming triggers wholesale is what
> lets the player walk directly onto an exit that happens to be adjacent.

The two rules disagree in exactly one case: a player who arrives next to a
*different* trigger and steps straight onto it. Under the stale comment nothing
fires; under the code the door works. **MAP-5's own Mesen round trip already
measured the real behaviour** — after arriving outside the cottage at (14,13),
**one** step up onto the door at (14,12) re-enters the interior — and the check
that measured it was *described* in the stale language while *asserting* the
true thing. That is how the error survived a milestone.

**What changed.** The simulator now suppresses the arrival square and only the
arrival square (`nesmap/studio/static/playtest.js`, `arrivedOnCell`/`cross`).
`docs/MAP5_CAPABILITY_TRACE.md` §2, `docs/MAP5_REPORT.md`, `nesmap/session.py`,
Studio's guide, `review/START-HERE.md` and the Mesen harness's own wording were
corrected, each saying plainly that the engine's comment is stale so nobody
re-derives it. A headless test
(`the_simulator_implements_the_engines_arrival_rule_not_its_comment`) pins the
simulator to the code rather than the comment.

**What did not change.** No Studio refusal, warning or exported byte. Both
rules predict the same thing for a paired door, which is every door the fixture
and the samples contain. **No engine source was modified** — the engine's
comment is still wrong, and correcting it is the engine team's call, not this
toolkit's.

> **For HQ.** The engine's `trans_check` comment block contradicts its code.
> Nothing in this assignment authorises an engine change, so it is reported
> rather than fixed.

---

## 3. Package A — exploration

**Getting in.** A prominent **▶ Playtest** button on the toolbar; **F5** with
the editor focused (Studio takes the key, so the browser does not reload and
lose the session); **Shift + right-click** a square for *Playtest from here* (a
plain right-click still eyedroppers). Every shortcut has a visible button, and
the keys table in the guide lists them all with their buttons beside them.

**Where a run starts.** The authored starting position; a square picked on the
map; the position the last run finished on; or a map something is linked to,
at that door's arrival square. For an **absent or blocked** start, Studio offers
a walkable square and **does not assign one** — asking never authors a spawn,
which is asserted twice in the headless suite. Where nothing on a map can be
stood on, it says so rather than starting the player inside a wall. A remembered
or chosen square is **re-validated against the snapshot being played**: a cell
painted over since the last run is refused by name, and the authored start is
explicitly promised untouched in the refusal text.

**Nothing blocks local exploration.** Not an invalid distant map, not a missing
compiler, not an unrelated readiness issue, not an over-budget project — §6-G
demonstrates the last one and shows the export still refusing the same project.

**The character.** The supplied **CH001-C-R3 atlas**, byte for byte: sha256
`d2f3598239cff4fbb7b3c10535250756ed92e952a5a43ee2067ac0787ee19810`, matching
the handoff's own `SHA256SUMS.txt`. It is never edited, re-encoded or scaled;
`nesmap/studio/static/art/PROVENANCE.md` records the hash, the 48×64
three-across/four-row layout, and that it is a preview asset that is compiled
into nothing. The simulator **refuses to use it** if it does not load as 48×64,
and says why. Rows are down/up/left/right; the centre column is the rest pose;
the side poses alternate through the centre.

**Movement, measured.** One pixel per nominal NTSC frame (60.0988 px/s), 16
pixels per step, an eight-frame animation interval, driven by elapsed time.
Four-way, held movement, one press turns and holding walks, the player always
stops **on** a square, a long frame is clamped so there is no catch-up leap,
and a frame's distance is spent **one square at a time** so collision can never
be skipped. Keys held when the window loses focus are released; time does not
accumulate while the tab is hidden.

> **A defect found by measuring.** The first version stopped at the first cell
> boundary in a frame and discarded the rest of the frame, and subtracted the
> *intended* hop rather than the distance actually travelled. At 33 ms frames
> that was a **7.8% slow walk**; at 8 ms frames, 1.7%. It is **0.000%** now, and
> identical at 4 ms, 16 ms and 33 ms — see §7.

**Views.** NES 256×240 with whole-number enlargement and `image-rendering:
pixelated`; an expanded *fit the window* view; fullscreen in either framing,
preserving the framing on the way out and honouring the browser's own
dismissal. The camera follows the player, clamps at the edges, centres a map
smaller than the view with margins, hides editing overlays by default, and
**Exit Playtest** stays on screen in every framing.

**Keys.** F5 · arrows/WASD · Shift to run · Space/Enter to interact, page and
dismiss · Escape dismisses an interaction **first** and only then leaves · R
restart · C overlay · F free movement. A text field always wins, so Studio's own
prompts stay typeable; `ev.repeat` is treated as held movement rather than a
new press; a key held at launch or at exit cannot paint a cell or fire twice.

**Collision** reads the **live** metatile collision and the **authored** solid
flag, including unsaved edits — bridges, blocked water, walls, walkable banks
and pinned terrain all behave as authored. **Editor layer visibility and locks
are not in the snapshot at all**, which is the strongest available form of
"hiding a character must never remove its collision": the simulator has no way
to know. Debug free movement is counted separately and excluded from every
traversal figure.

**Doors** use the actual destination, arrival square and facing for paired and
one-way links, suppress the arrival square exactly as §2 describes, and for a
missing or obstructed destination **stop, explain, and leave the player where
they were**. They never invent a return door and never change the period.

**Characters** render with their assigned appearance where one is set and an
identifiable lettered preview otherwise; still, animated and pacing behaviours
are reproduced from the fields as they are now; an interaction resolves against
the **adjacent facing square** and the correct map-local identity; a drafted
line is shown **exactly** as typed, paginated, labelled **DRAFT** every time;
walking is suspended while text is open; a character with no id, and an id with
no draft, are each explained rather than left blank.

---

## 4. Package B — enhanced playtesting

**Preview audio.** Per-map local `.wav`/`.mp3`/`.ogg` from inside the project:
assign, preview, mute, volume. It starts after a user gesture (browsers require
one, and the panel says so), loops, stops and switches on a transition, and is
released on exit. A missing or unplayable file leaves the map **perfectly
walkable** and says what happened. It is stored as **editor metadata** under
`$editor` with a note beside it; the compiler never reads it; a headless test
proves no music field reaches the record the compiler reads. Source files are
never altered. **No audio ships in a ROM**, and nothing in the interface
suggests otherwise.

`tools/make_test_sound.py` synthesises the **rights-cleared local test sound**
from arithmetic — four square-wave notes with a decay so the loop point cannot
click. There is no sample, no recording and no third-party audio anywhere in
this repository.

**Object previews**, from the MAP-5 markers. A chest opens **once per run** and
says what the designer planned to put in it. A searchable square answers when
searched. A trigger and an encounter area **announce themselves on arrival**,
once per run. An encounter area says, on its first page, *"No battle is
started"* — this engine has no map-authored encounter system at all, so starting
one would be inventing it. Free text typed into a marker is shown back as
**data**; nothing executes it; no reward is invented; nothing is presented as
completed gameplay. Every effect lasts for **this run only**.

**Overlay and inspector.** Collision drawn over the live map — walkable, solid,
water, transitions, characters (filled when solid) — with **one symbol and one
colour per marker kind** (C, S, T, E, N), generated from the simulator's own
table so the legend and the drawing cannot disagree. The inspector names the
map, period, square, terrain, facing and speed, what is in front of the player,
and at a blocked edge **which square and why**. Every inspector element is
`pointer-events: none` or outside the stage, so none of it can intercept a key
or a click.

**Traversal history.** Squares visited, exits used by name and in order, and
how much of the map is **reachable from where this run began** — with
*unvisited* and *unreachable* told apart in words. It reuses the same collision
the player's feet use, names **static** blockers and **uncertain, because they
move** pacing blockers separately, **excludes debug movement** from the figures
and says so, and states its assumptions in the panel.

**Guide.** A new **Playtest** topic covering what the preview is and is not,
starting without a spawn, walking, doors, drafts and plans, views, the overlay
and traversal panel, free movement being for diagnosis and not for proof,
preview music, what a playtest cannot do to your work, and where the simulation
differs from the engine. It is in the offline search index with the search terms
a designer would actually type (*play*, *try*, *does it play*, *noclip*,
*can I play it*). The **Every key** topic gained a playtest table. Tooltips are
on the button and every control in the playtest bar.

---

## 5. Session integrity

**One snapshot, taken at once**, of every live map: unsaved art, new interiors,
doors, characters with every authored field, draft text, markers, preview
tracks, and each document's revision. A simulator that fetched each map as the
player reached it would walk from a map as it is now into a map as it was ten
edits ago.

**The only routes the simulator calls** are `playtest` and `playtest_starts`
(both readers), plus `open_map`, `mode` and `brush` **on the way out**, to put
the editor back where it was. There is no other write, and a test enumerates
the exact list so a new one cannot be added quietly.

**No playtest mutates** authored data, a file on disk, save or export status,
export history, undo/redo, another project or an engine save. Hashed before and
after in the headless suite, in browser groups V and W, and in the sample
walkthrough.

**Leaving** returns the exact map, period, zoom, scroll position, tool, brush,
selection, panel, mode and dirty state left at entry; stops the loop and the
audio; removes every listener through its own registry; and restores editor
focus. A failure on the way out is caught, so the exit still leaves the editor
usable with unfinished work intact.

**A stale tab** is detected by comparing the revisions the run was taken
against: the start picker marks that run *older*, says Studio will take a
**fresh snapshot and will not restore the old one**, and the stored position is
re-validated against the current project before it is used.

Qualification runs entirely in isolated directories under `build/`. The new
sample builder goes through `tools/samples.guard`, the same guard the review
sample uses: absent or unreadable generator metadata means **protected**, and
`--force` moves work aside rather than deleting it. `tests/test_preserve.py`'s
audit of every destructive tool passes with the new tools included, and
`tools/run_all.py` still reports the review projects byte-identical.

---

## 6. Acceptance

| | | Evidence |
|---|---|---|
| **A · Live launch** | engine unavailable, network disconnected, unsaved terrain, unassigned start, pick a cell, walk, exit, edit, relaunch, next run sees the edit | group **V** (launch, unsaved-wall collision, start options, relaunch), `test_map5r1` (snapshot of unsaved work; asking never assigns a spawn), sample walkthrough step 7 |
| **B · Movement** | real browser keyboard in all directions, idle and walking frames, run, turns, collision, focus loss, boundaries, all views, timing at different simulated frame rates | group **V** — every keystroke is a real `WebDriver:PerformActions` key event, never the simulator's own `press()`; `run_map5r1_timing.py` for the rates |
| **C · Round trip** | unsaved linked interior, the correct resident, the exact draft, return and repeat without bouncing; one-way doors, blocked arrivals, missing destinations, last-position recovery | group **V**, sample walkthrough steps 3–6 |
| **D · Temporary state** | chest twice, search, trigger, encounter, music switch, restart, exit; effects reset, authored content unchanged | group **W** |
| **E · Debugging** | blocked step, overlay, traversal history, free movement; a debug crossing cannot falsely validate a required route | group **W** (`A DEBUG CROSSING DOES NOT ENLARGE THE REACHABLE SET`) |
| **F · Isolation** | pre/post hashes, in-memory editing state, dirty maps, undo/redo, repeated entry and exit, stale tabs, failed launch, missing art and audio, no forced save or export | group **W**, `test_map5r1`, `test_preserve` |
| **G · Independence** | an over-budget but renderable isolated project simulates; the real export still refuses it; existing MAP-5 tests retained; no production runtime change | group **W** `check_over_budget` — a 200×120 map (**24,263** encoded bytes against the engine's **8,000** limit) walks in the preview and is refused by the export with `OVERSIZED_MAP` and `BANK_OVERFLOW` |

---

## 7. Numbers

**Where.** Linux 5.10 x86-64 (Intel Xeon Platinum 8252C, 8 cores), Python
3.15.2, **Firefox 153.8.0esr** driven headless over Marionette by the
dependency-free client in `tools/browser.py`. Mesen **2.1.1** in the project's
container, cc65 2.19.

**`tools/run_all.py --engine build/engine-m2f6`: 44 of 44 steps passed.**

| suite | tests |
|---|---|
| `test_toolkit` · `test_map1` · `test_map2` · `test_map3` | 61 · 40 · 51 · 25 |
| `test_studio` · `test_diagnostics` · `test_map4` · `test_map4r2` | 32 · 23 · 35 · 37 |
| `test_preserve` · `test_map4r3` · `test_map5` | 17 · 29 · 38 |
| **`test_map5r1`** (new) | **25** |
| **headless total** | **413** |
| browser groups A–U (retained) | 583 |
| **browser group V** (launch, movement, round trip) | **78** |
| **browser group W** (objects, audio, debugging, isolation) | **82** |
| **browser total** | **743** |
| **sample walkthrough**, pressed key by key | **30** |
| MAP-5 round trip in Mesen (retained, unchanged) | 29, ROM `fdb11d24f4e3a3a1…` |

Zero failures anywhere. Authored projects byte-identical after the run.

**Timing** (`evidence/map5r1/timing.json`, 12 repeats each, clock inside the
page):

| | n | min | p50 | p95 | max | |
|---|---|---|---|---|---|---|
| launch — snapshot of all 4 maps, plus the first frame | 12 | 115 ms | 121 ms | **161 ms** | 171 ms | acceptable |
| exit — editor restored | 12 | 8 ms | 21 ms | **35 ms** | 45 ms | instant |
| transition — one step onto a door | 12 | 29 ms | 41 ms | **58 ms** | 143 ms | instant |

Budgets stated before the numbers: 100 ms instant, 250 ms acceptable for
something with a visible result, over 1,000 ms a defect needing progress
reporting this build does not have. **Launch is the one figure above
"instant"**, and it is the honest one to report: it fetches and builds a
snapshot of **every** map in the project, which is what makes a door crossing
cost nothing. These are the numbers from the full suite, where browsers run
back to back; on an otherwise idle machine the same measurement reads
**77 ms / 10 ms / 28 ms** p95.

A transition costs **no fetch at all** — that is the point of taking the
snapshot at once, and the 58 ms is the simulator walking the step, not waiting
for anything.

**Movement**, on a stretch the simulator itself certifies clear, driven by its
manual frame clock so the figure is the *simulated* rate and not this host's
frame scheduling:

| | measured | expected | error |
|---|---|---|---|
| walking | **60.099 px/s** | 60.099 px/s (1 px per NTSC frame) | **0.000%** |
| running | **120.198 px/s** | 120.198 px/s | **0.000%** |

and the same walk at three frame lengths: **4 ms → 60.099 px/s**, **16 ms →
60.099 px/s**, **33 ms → 60.099 px/s**. That is the elapsed-time promise,
measured rather than asserted.

**Three harness races fixed, found by this work.** They are in the shared
checks rather than in the feature, and each had been failing intermittently
for some time: the status line was read before the page had replaced
*"validating and compiling…"* with the verdict (group O); a painted square was
read before its commit had answered, which Studio's own new `S.inflight` count
now makes a real condition rather than a sleep (group C); and the provisioning
dialog was slept through rather than waited out, so the next gesture sometimes
pressed the **dialog** instead of the map and a drag that never started had no
preview to read (group J). The last one also now confirms its own press, and
`terrain_drag` reports what was under the pointer instead of returning `None`.

**Screenshots.** `evidence/studio/36-playtest.png`, `37-playtest-overlay.png`,
`38-playtest-draft.png` (captured by `tools/studio_shots.py`), plus the
seven-step capture of the sample walk in `build/map5r1/shots/`.

---

## 8. Where the simulation differs from the engine

Written down in the payload and shown in the panel, not left to be discovered.
Nine divergences, each one a thing the preview does **not** promise:

1. Movement is free pixel motion on a 16-pixel grid driven by elapsed time. The
   rate matches the engine's one pixel per NTSC frame; the **frame boundaries**
   do not.
2. **No sprite, scanline, bank or CHR budget is enforced.** The export is the
   authority.
3. NPC pacing is simulated from the authored behaviour; the engine's own
   timing, activation window and tier-2 deactivation are not reproduced.
4. Dialogue is a preview of a **draft**. The engine has no dialogue interpreter,
   so nothing shown in a dialogue box here will appear in a ROM built today.
5. Chests, searchables, triggers and encounter areas are previews of **planning
   markers**. The engine has no runtime for any of them.
6. Music is a local preview only. No audio is compiled into a ROM by anything
   in this toolkit.
7. The camera clamps and centres like the engine's, but the engine renders in
   aligned regions and streams columns; the simulator draws the whole visible
   area each frame.
8. **The engine absorbs the first d-pad press after a scene load** — measured in
   Mesen, and the reason the ROM harness presses twice. The simulator does not,
   so the first step after entering a map happens here and would not happen
   there.
9. Every character is drawn and paced here. The engine keeps only
   `NPC_MAX_ACTIVE` active at once and will not put more than
   `NPC_SCANLINE_NPCS` on a scanline, so a crowded map looks busier in the
   preview than on the machine.

---

## 9. Not tested, and not claimed

* **Only Firefox 153.8.0esr on Linux x86-64.** The simulator uses no framework
  and no browser-specific feature, so other current desktop browsers are likely
  to work — they have not been tested and are not claimed. Fullscreen in
  particular is the most browser-specific thing here.
* **Audio playback was not verified audibly.** Headless Firefox has no output
  device. What is verified: the file is served by the one media route, the
  element is created, switched on a transition and released on exit, mute and
  volume work, and a missing file leaves the map walkable with an explanation.
  **An Executive ear on the sample is the remaining check**, and it is in the
  walkthrough.
* **`.mp3` and `.ogg` are accepted but only `.wav` was played.** The test sound
  is a WAV because the toolkit can synthesise one without a dependency.
* **No touch or gamepad input.** Keyboard and pointer only.
* **Pacing characters are not timed against the engine.** Difference 3 above
  says so; matching the engine's activation window would need a Mesen
  measurement this assignment did not ask for.
* **The over-budget project in acceptance G was built in Python**, not through
  Studio — Studio's own New Map **refuses** that size, correctly. A project can
  still arrive in that shape, and that is the case the check answers.

---

## 10. The sample, and one launch command

```
python3 tools/make_map5r1_sample.py --engine build/engine-m2f6
```

builds a **disposable** village under `build/map5r1/sample` — a street, a
cottage with its door linked both ways, a resident with a two-page drafted line,
a chest to open once, and a synthesised preview track on both maps — and prints
the one command that launches Studio on it:

```
./studio --project build/map5r1/sample/projects/thornbury \
         --engine build/engine-m2f6
```

The terrain rules and building presets are the launcher's own defaults, so
there is nothing else to pass. The sample carries its own numbered
**five-minute walkthrough** (`README-MAP5R1-SAMPLE.md`), and
`tools/run_map5r1_walkthrough.py` presses every key in it and asserts every
coordinate it states, so the walkthrough and the build cannot drift apart.

The Executive walkthrough for the review build is `review/START-HERE.md` §2g,
*Five minutes: walk into the house you just made* — nine steps, no programming,
nothing saved.

---

## 11. For the Executive

1. **The engine's `trans_check` comment contradicts its code** (§2). The
   toolkit now follows the code and the Mesen measurement. Correcting the
   engine's comment needs an engine change, which is not authorised here —
   please route it.
2. **Audio has not been heard**, only driven (§9). Five minutes with the sample
   would close that.
3. Everything else in packages A and B is delivered and measured. MAP-6, engine
   implementation and production integration remain separate, and nothing in
   this revision touches the engine, the production game data or any authored
   project.
