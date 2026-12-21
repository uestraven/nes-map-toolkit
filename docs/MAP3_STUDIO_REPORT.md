# MAP-3 Rev 2 — NES Map Toolkit Studio

**Closure package. Executive usability review.**
Supersedes MAP-3 Rev 1 (`docs/MAP3_REV1_TKINTER_PROTOTYPE.md`), which is
retained with its evidence.

---

## 0. The short version

Studio is built, runs from one command, and has been qualified in a real
desktop browser. **Checks A–G: 119 of 119 pass**, including a run inside a
network namespace with nothing but loopback up, which is the offline claim
tested rather than asserted.

Three defects were found **by** these checks and fixed. One of them was a
data-loss path that predates this milestone and was not specific to the
browser:

| | defect | where it came from |
|---|---|---|
| **S1** | **Switching maps silently discarded unsaved edits.** `Session.open_map` reloaded the next map from disk; the undo timeline kept entries whose closures pointed at the discarded document. A three-period place is edited by switching between periods, so this was on the main path. | `nesmap/session.py`, inherited from the single-document model the Tk prototype also used |
| **S2** | **The NES-screen outline swallowed brush strokes.** Pressing anywhere on the 58-cell dashed outline started a viewport drag instead of painting — on the Watermill fixture that was all of row 16 and both of columns 0 and 15. The viewport drag itself never moved anything, because it read a delta off state `pointerup` had already cleared. | `studio.js`, new |
| **S3** | **A snapshot without rows blanked the client's grid.** Calls that cannot change cells ask for a reply without the 32 KB of rows; the client replaced its whole state with that reply and lost the grid. | `studio.js`, new |

All three are fixed and each has a check that fails without the fix.

**One thing to decide, and it is not mine:** the engine checkout this was
measured against has thirteen modified files of someone else's in-progress
battle work. §8 records exactly what, and why it does not affect the map-side
figures.

---

## 1. What was asked and what was done

| the assignment | state |
|---|---|
| Retire D4 — remove OS launchers, packaging, platform testing, OS sign-off | **done.** `review/Edit-Watermill.cmd` deleted; §3 and §5.5 of the Rev 1 report withdrawn; no packaging or per-OS gate remains |
| A local browser application: Python service serving HTML/CSS/JS/Canvas plus a project API | **done.** `nesmap/studio/` |
| Launch without importing Tkinter or needing its display | **done and tested.** `tests/test_studio.py::the_session_opens_without_importing_tkinter`, plus an import with Tk blocked by a meta-path hook |
| Retain the Tkinter prototype and its regression evidence | **done.** `nesmap/editor.py`, `artpanel.py`, `tools/gui_smoke.py`, `gui_map2.py`, `gui_map3.py` all retained and all still passing (44 + 62 + 74) |
| Reuse the Python data model, artwork, routes, proposals, accounting, compiler, recovery — one authoritative implementation | **done.** Every rule lives in `nesmap.session` and below. The front end draws answers and sends gestures; it decides pixels and nothing else |
| Work on an independent writable copy of `fixtures/watermill-art` | **done.** `review/watermill-review`, fully materialized, no symlink anywhere in it |
| Qualify in a real desktop browser; record the environment; limit claims to it | **done.** §3 and §9 |
| Bind loopback only; restrict host and origin; per-session token; confine files to authorized roots; validated identifiers; fixed compiler actions; no arbitrary filesystem or shell in the API | **done and tested.** §6 |
| Disable cross-tree writes through shared links pending a recoverable D9 design | **done.** `shared_policy` is only ever `refuse` or `localize`; the escape hatch is not reachable from Studio, and a test asserts the source cannot pass it |
| Bundle assets locally; edit offline after setup, no account, no CDN | **done and tested offline.** §7 |

Deferred by the assignment and **not** attempted: terrain automation (MAP-4),
object authoring (MAP-5), expanded AI authoring (MAP-6), full period
management (MAP-7). D1 (production capacity) remains with Engine Headquarters.

---

## 2. How to run it

From the repository root:

```
./studio
```

It picks a free loopback port, prints the URL, opens a browser when one can be
launched, and says how to stop it. `--help` lists `--project`, `--engine`,
`--port`, `--drafts`, `--no-browser`, `--verbose`.

Before binding anything it diagnoses the two setup problems that actually
happen — no review copy, and no asset compiler — and names the command that
fixes each. A missing compiler is **not** fatal: editing, validation and
drafts all work; saving to the live project is refused, because a project that
cannot be compiled cannot be shown to be playable.

The Executive walkthrough is `review/START-HERE.md`, rewritten for the browser.

---

## 3. Environment qualified in

| | |
|---|---|
| browser | **Mozilla Firefox 153.8.0esr** (`rv:153.0`), headless, driven over Marionette |
| host | Amazon Linux 2, Linux 5.10.276 x86-64 |
| Python | 3.15.2 (the service); 3.10.12 + Tk 8.6 in the container the retained Tk checks use |
| engine | `/home/paulcoh/workplace/jrpg-engine` at `2e746a1` — **see §8** |
| compiler | `tools/gen_world_assets.py`, invoked with fixed arguments under `python3 -I` |
| linker | cc65 2.19 (`ca65`, `ld65`) at `~/.local/cc65-2.19` |
| emulator | Mesen 2.1.1 in `nes-jrpg-mesen:2.1.1` |

**Chromium and Chrome are not installed on this host, so no claim is made for
them.** Studio uses no framework, no bundler and no browser-specific feature —
`<dialog>`, Pointer Events, Canvas 2D and `imageSmoothingEnabled` are the whole
platform surface, all of them long-standing in current desktop browsers — so
others are likely to work. *Likely* is not *tested*, and the review build does
not claim them.

---

## 4. What was built

```
nesmap/session.py              1172  the GUI-free orchestration BOTH front ends use
nesmap/studio/__init__.py        16
nesmap/studio/server.py         455  the service, its boundary, 35 fixed routes
nesmap/studio/__main__.py       146  the launcher: free port, diagnosis, browser
nesmap/studio/static/
  index.html                    231
  studio.css                    204  system fonts only, no webfont, no asset
  studio.js                    1624  the front end
studio                           11  `./studio`
tools/browser.py                261  a dependency-free Marionette client
tools/studio_checks.py         1108  checks A-G through a real browser
tools/studio_shots.py           162  the screenshots this report refers to
tests/test_studio.py            645  the session and the HTTP boundary, no browser
```

Revisions (sha256, first 16):

```
nesmap/session.py              1cb1b23ed7f807cc
nesmap/studio/server.py        78cf8dd19491a2be
nesmap/studio/__main__.py      8ea2eb950cb642f4
nesmap/studio/static/index.html 3710828b4475065f
nesmap/studio/static/studio.css ac0fa0024ec6949f
nesmap/studio/static/studio.js  129d3e1fb079446f
```

### The split, and why it is where it is

`nesmap/session.py` holds every decision: which gestures are legal, what a
revision is, when a save may be promoted, what a refusal says. It imports no
HTTP and no toolkit. `nesmap/studio/server.py` is transport — it validates the
shape of what arrives and calls a session method. `studio.js` rasterises
metatiles, converts pointers to cells, and previews a gesture before
committing it.

That is why **the whole editing workflow is testable without a browser** (32
tests, 8 seconds) and why there is one implementation of the engine's rules
rather than one per front end. It is also why S1 was found: it was a session
defect, and the browser checks caught it because they exercised a path the
single-document tests never had reason to.

---

## 5. Checks A–G

Run: `python3 tools/studio_checks.py --engine ~/workplace/jrpg-engine`
(55 seconds; also a step in `tools/run_all.py`).

Every gesture below is a **real pointer or key event** delivered by Firefox's
own input pipeline to a real Canvas, at coordinates computed from the element's
real layout box. No synthetic `click()` stands in for a drag, and no check
calls the page's own gesture functions to "perform" a gesture. The page records
every exception it throws and several checks fail on a non-empty list, so a
silent error cannot pass.

| group | checks | what it establishes |
|---|---|---|
| **A Startup** | 16 | one command gives a URL; the page reaches ready with no console error; four maps; the canvas is sized to the map; **the map is rasterised** — water, grass and path sampled from the canvas, found via the map's own legend, come out as three different colours with water blue-dominant and grass green-dominant; capacity shows the engine's real 128-tile cap; the log says how to stop it; no Tk module is loaded; **the page fetched nothing from outside this origin** (Performance API) |
| **B Editing** | 35 | pencil drags paint every cell crossed and are **one** undo step; undo/redo; rectangle fills the box between its corners; **fill floods from the clicked cell**, four-connected, stops at the bridge and does not leak into the grass; select/copy/paste with a preview that writes nothing and an Escape that cancels; a paste over the edge is clipped, counted, and does not grow the map; right-click picks up the terrain under it; **Ctrl+wheel zooms at the pointer and the cell under it stays under it**; 1:1; Fit; the coordinate readout names cell, legend and collision |
| **C Period isolation** | 9 | three periods offered; an edit in Period I is absent from II and III; each renders its own artwork; **returning to Period I finds the edit still there**; Period III reports more routes than Period I and its gated route is reported as *gated*, not as a failure |
| **D Artwork** | 20 | the editor opens in the browser; a shared tile is selectable and Studio says **who shares it before it is edited**; clicking a swatch selects a colour index; a drag paints a whole row of indexed pixels as **one** undo step; all sixteen palette entries editable; **entry 0 is labelled the universal backdrop and changing it changes all four palettes together**; a metatile quadrant can be reassigned and the change reaches the tileset; a **local copy** is previewed with its cost, then applied — after which only the chosen period uses it, the others still use the shared tile, and Studio names which |
| **E Refusal** | 13 | walling the bridge is **refused**, the refusal names what refused it and quotes the unreachable routes with the author's own notes; declining leaves the project **byte-identical**; the edits stay open; a draft is offered, written **outside** the project, and labelled `DRAFT — NOT A PROJECT`; the project is **still** byte-identical after the draft; Reopen discards the broken edit |
| **F Integrity** | 9 | the open map has a revision; a write naming a superseded revision is a **409** marked as staleness and changes nothing; a mutation without the token is **403**; a non-loopback `Host` is **403**; the service states its boundary; cross-tree writes are declared disabled; the project contains no symlink at all |
| **G Engine** | 17 | **two periods edited before one save** — both reported unsaved, both survive switching, both written to disk, the third byte-identical; the save reaches `saved`, clears the unsaved markers and clears the undo history; **what Studio saved compiles**; the toolkit's byte ledger equals the compiler's report, map by map and for the RESMAP bank, **to the byte** |

**Total: 119 of 119.**

Screenshots: `evidence/studio/` (`01-startup`, `02-overlays`, `03-rectangle`,
`04-artwork`, `05-refusal`, `06-saved`, `07-help`), captured by
`tools/studio_shots.py` from the same front end.

### Headless tests, no browser

`python3 tests/test_studio.py --engine ~/workplace/jrpg-engine` — **32 of 32**.
Sixteen cover the session (gestures, periods, the initial view, refusals,
drafts, staleness, the backdrop, local copies, the ledger against the
compiler); sixteen cover the HTTP boundary (§6).

---

## 6. The security boundary

Stated first in `nesmap/studio/server.py` because it is the point of the file.

| requirement | how | tested by |
|---|---|---|
| **Loopback only** | binds `127.0.0.1`, never `0.0.0.0` | `the_service_binds_loopback_only` — also checks the port does **not** answer on this host's own LAN name |
| **Host restricted** | every request's `Host` must be a loopback name **on the port actually bound**, which is what stops DNS rebinding | `a_rebinding_host_header_is_refused` — a foreign name, and a loopback name on the wrong port, are both 403 |
| **Origin restricted** | `Origin`, when present, must be this server | `a_foreign_origin_is_refused` |
| **Per-session token** | minted at startup, handed to the page in the HTML and **nowhere else**; every mutation must carry it | `mutations_require_the_session_token`, `the_token_is_only_ever_in_the_page` (absent from every API response and from the static JavaScript) |
| **No client path reaches the filesystem** | static names matched against a narrow pattern then resolved **inside** `static/`; anything escaping is a 404 | `no_client_path_reaches_the_filesystem` — five traversal shapes including percent- and dot-encoded |
| **Validated identifiers, never paths** | `^[A-Za-z0-9_.-]{1,64}$`, and the name must already exist in the project | `resources_are_named_by_validated_identifier` — eight malformed values refused, a well-formed unknown name refused with a helpful message |
| **Fixed compiler actions, no shell** | the compiler is invoked through `nesmap.compiler` with fixed arguments | `there_is_no_route_that_takes_a_path_or_a_command` — asserts the service source contains no `subprocess`, `os.system`, `eval(`, `exec(` or `shell=True`, and that every route name is a plain identifier |
| **Cross-tree writes disabled (D9)** | `shared_policy` is only ever `refuse` or `localize` | `cross_tree_writes_are_not_reachable_from_the_session` |
| **Bounded input** | 4 MB cap, object bodies only, malformed JSON refused | `a_malformed_or_oversized_body_is_refused` (400 / 400 / 413) |
| **Safe response headers** | `nosniff`, `DENY`, `no-store`, `no-referrer` | `the_responses_carry_the_headers_a_local_tool_should` |

The token design is worth one sentence: the page is served from this origin,
another origin cannot read it, so another origin cannot learn the token, so it
cannot forge a mutation **even if it guesses the port**. The `Host` check
closes the rebinding route to the same end.

---

## 7. Offline

Two independent angles, because a static grep and a live observation fail
differently.

1. **Static.** `the_front_end_fetches_nothing_from_a_network` scans every file
   in `static/` for `http://`, `https://`, `//cdn`, `googleapis`, `unpkg`,
   `jsdelivr`, `cdnjs` and `integrity=`. None appear. Fonts are the system
   stack; there is no webfont, no icon font and no image file.
2. **Live, in a network namespace.** The full A–G run inside
   `unshare -rn` with only `lo` brought up — no default route, no DNS, no
   external interface:

   ```
   unshare -rn sh -c 'ip link set lo up; python3 tools/studio_checks.py --engine …'
   → A 16/16  B 35/35  C 9/9  D 20/20  E 13/13  F 9/9  G 17/17
     TOTAL: 119 passed, 0 failed
   ```

   Log: `build/offline-checks.log`.

No account, no remote service, no CDN. The Marionette profile used for the
checks also disables updates and telemetry, so nothing the browser itself does
is doing the work.

---

## 8. Dependency note — the engine checkout is dirty, and not by us

`git status` in `/home/paulcoh/workplace/jrpg-engine` at `2e746a1` shows
**thirteen modified files and two untracked paths** that this toolkit did not
write. They are battle-ability menu work (`026-F-R2` / `F6-UI-001`):
`src/world/battle.s`, `tools/gen_world_assets.py`, the battle tests,
`game/celestina-demo/*`, `config/engine-demo.json`,
`docs/architecture/{ABILITIES_AND_STATUS,BATTLE_SCENE}.md`, and a
`release-celestina-026fr2/` directory.

**The toolkit did not touch the engine.** Nothing in `nesmap/` writes to it;
the review copy contains no symlink, so no save can reach it; and
`tests/test_map3.py` asserts after every exercise that the engine's authored
resources are byte-identical. That assertion still passes.

Why it does not invalidate the map-side figures, checked rather than assumed:

* The `gen_world_assets.py` diff is confined to `battle.inc` emission —
  `AB_CATEGORIES`, `ability_category()`, a `category` validation and a split
  per-command ability table. Map, tileset and RESMAP emission is untouched.
* The `config/engine-demo.json` diff was compared leaf by leaf against `HEAD`:
  **two differing leaves, both prose bank-accounting notes. No limit and no
  structural value changed.** The toolkit's mirrored constants are therefore
  still mirroring the same numbers, and the ld65 cross-check agrees.
* Everything still reconciles: the toolkit ledger equals the compiler's report
  equals `ld65`'s RESMAP figure, on every tree, in this run.

What it **does** change: **ROM hashes are not comparable across this
boundary.** The MAP-3 Rev 1 acceptance ROM was `b502c526…`; today's is
`a4aa537f23e9779c…` and the MAP-0 fixture ROM is `1165ea9e5b9001d4…`. The
difference is the battle bank, not the map bank. Anyone re-running these
figures should record the engine's `git status` alongside them, as this report
does.

**For Engine Headquarters:** if the per-command ability split is intended to
land, a clean-checkout re-measurement of the map-side baseline should be taken
afterwards so the byte-identical claim has an undisputed reference point again.
Nothing needs to be done before that; this is a bookkeeping request, not a
blocker.

---

## 9. Known limitations

Stated so nobody discovers them in a review.

1. **One browser.** Firefox 153.8.0esr on Linux x86-64 is the only tested
   environment. No Chromium-family browser is installed on this host.
2. **Naming uses `prompt()` / `alert()`.** Creating, duplicating or renaming a
   tile or metatile uses the browser's own dialogs. They work, they are not
   pretty, and a browser configured to suppress them would block those four
   buttons. Nothing else in Studio depends on them.
3. **The NES-screen drag takes Shift**, documented in Help. That is the fix for
   S2; a bare press would steal strokes again.
4. **Route analysis is terrain-only**, and Studio says so in the Help text and
   in the `/api/routes` response. A solid NPC standing in a one-tile gap can
   block a route in play and the overlay cannot see it. Unchanged from MAP-1.
5. **The proposal pane is read-only in Studio.** It previews a loaded proposal
   and reports staleness; loading one from the browser is not wired up, because
   that needs a file path and the API deliberately takes none. The Tk prototype
   retains the full load/apply path. Expanded AI authoring is MAP-6.
6. **One place at a time.** Studio opens one resource tree. Switching projects
   means restarting it. Full period management is MAP-7.
7. **No concurrent authors.** Two Studios on one project will each detect the
   other's writes (`external_changes`, surfaced in the status line) and a save
   will be refused by the drift gate, but there is no merge. One author at a
   time.
8. **The fixture carries two `LANDMARK_INCOMPLETE` warnings** —
   `ford_south` and `loft_door` exist only in Period III. These are correct
   warnings about authored content, not defects, and are deliberately warnings
   rather than errors because a landmark may legitimately be local to one
   period.
9. **D1 is unchanged.** Production plus pilot is still 9,281 bytes against
   8,192. Studio measures it accurately and refuses the save; it does not and
   cannot solve it.

---

## 10. Everything re-run at closure

`python3 tools/run_all.py` — **27 of 27 steps passed** (two new steps added:
the Studio session/HTTP tests, and checks A–G in a real browser).

| suite | result |
|---|---|
| `tests/test_toolkit.py` (MAP-0) | 61 passed, 0 failed |
| `tests/test_map1.py` | 40 passed, 0 failed |
| `tests/test_map2.py` | 51 passed, 0 failed |
| `tests/test_map3.py` | 25 passed, 0 failed |
| **`tests/test_studio.py` (new)** | **32 passed, 0 failed** |
| **`tools/studio_checks.py` A–G (new)** | **119 passed, 0 failed** |
| **the same, in a loopback-only namespace** | **119 passed, 0 failed** |
| `tools/gui_smoke.py` (Tk, retained) | 44 passed, 0 failed |
| `tools/gui_map2.py` (Tk, retained) | 62 passed, 0 failed |
| `tools/gui_map3.py` (Tk, retained) | 74 passed, 0 failed |
| `tools/run_map2_r2.py` | PASS — all four injection points recover coherently |
| `tools/run_map2_watermill.py` | PASS — the shared riverbank demonstration |
| `tools/run_map1_capacity.py` | PASS — toolkit = compiler = `ld65` on every tree |
| `tools/run_step6_rejections.py` | PASS — six rejections, previous export intact |
| Mesen `qualify_map0_watermill.lua` | 29/29, authentic |
| Mesen `qualify_map1_edited.lua` | 21/21 |
| Mesen `qualify_map2_art.lua` | 17/17 |
| Mesen `qualify_map3_accept.lua` | 30/30 |
| engine `git status` — files the toolkit wrote | **zero** |

**Implementation and tests actually run are separated above and in §5.** The
Tk suites were re-run *after* the `session.py` change, because S1's fix touched
the model both front ends share; all three still pass unchanged.

---

## 11. What I would look at next

Not requests, just what the evidence points at.

* **S1's class of defect.** The single-document assumption was load-bearing in
  more places than the one that broke. `_write_fn`, `validate`, `route_table`
  and every sharing report now go through one `merged_maps()`, which is why
  they cannot disagree about what is being edited. It is worth a look at
  whether the Tk prototype should adopt the same session rather than keeping
  its own path through `editor.py`.
* **D9.** Cross-tree writes stay off. The recoverable design needs the journal
  to span two trees, which is a real piece of work and not a Studio concern.
* **A second browser** is cheap to add to `studio_checks.py` the moment one is
  installed — `tools/browser.py` is the only Firefox-specific file, and it is
  261 lines.
