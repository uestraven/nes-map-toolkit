# Watermill Village — Studio review build

**For the Executive. Fifteen minutes, no programming.**

Studio is a small program that runs on your own machine and opens in your own
web browser. Nothing is uploaded, nothing is downloaded, and no account is
involved. Once the repository is on the machine it works with the network
disconnected.

---

## 1. Start it

Open a terminal in the repository folder and run:

```
./studio --project review/watermill-map4 --engine build/engine-m2f6
```

That is the **review sample**: your own copy, with the terrain brushes already
set up so you can draw a river in the first ten seconds. It is rebuilt from
scratch by `tools/run_all.py`, so if you ever want a clean start, run

```
python3 tools/make_map4_sample.py --engine build/engine-m2f6 --force
```

Plain `./studio` opens the earlier review copy instead, where the brushes still
have to be switched on.

That is the whole command. It will print something like

```
NES Map Toolkit Studio
  project /home/you/nes-map-toolkit/review/watermill-review
  engine  /home/you/jrpg-engine
  drafts  /home/you/nes-map-toolkit/build/studio-drafts
  opened  4 map(s): mill_interior, watermill_i, watermill_ii, watermill_iii

  >>> http://127.0.0.1:41715/

  Loopback only: this port is not reachable from another machine.
  Press Ctrl+C here to stop Studio. Unsaved edits live in this process, so
  save or Draft first.
  opening your browser…
```

Your browser should open by itself. If it does not, copy the `http://127.0.0.1:…`
line into the address bar. **To stop Studio, press Ctrl+C in that terminal.**

If something is missing it says exactly what and how to fix it. The two you
are most likely to see:

* *no project at …* — run `python3 tools/make_review_copy.py --engine <engine>`.
* *no asset compiler* — Studio will still let you edit, validate and take
  drafts; it will refuse to save to the live project, because a project it
  cannot compile is a project it cannot show you is playable.

> **Your copy is yours.** Everything you do lands in `review/watermill-review/`,
> an independent copy with no connection to the game, the engine or the
> project's test data — not even a shortcut. Nothing you click can damage any
> of them. Drafts land in `build/studio-drafts/`, never inside your copy.

---

## 2. What you are looking at

```
 Map [watermill_i •▾]  Period [1: watermill_i ▾]  UNSAVED: 1 map   Design Playable
 +New Map  New Project…  Open…  Undo Redo  Save project  Export playable…
 Player start S  (3,12)  Clear   Copy Paste Cancel
 Pencil1 Rect2 Fill3 Pick4 Select5 | Copy Paste Cancel | − + Fit 1:1 2× | ☑overlays   Artwork… Help

 ┌───────────────┬──────────────────────────────────┬────────────────────────┐
 │ BRUSH         │                                  │ INSPECTOR              │
 │  [16×16 tile] │                                  │  what is in this cell  │
 │  filter…      │            the map               │ CAPACITY               │
 │  'H' bridge   │                                  │  tiles / metatiles /   │
 │  'D' door     │                                  │  CHR / map bytes       │
 │  '.' grass    │                                  │ DIAGNOSTICS            │
 │  '#' path  ◀  │                                  │  errors and warnings   │
 │  'W' riverbank│                                  │ PROPOSAL               │
 │  '~' water    │                                  │ HISTORY                │
 └───────────────┴──────────────────────────────────┴────────────────────────┘
   (12, 7) '.' grass open                  pencil: 4 cell(s) changed
```

* **Map** — which map is open. A **•** means that map has unsaved edits.
  Switching maps **keeps** your edits; it does not throw them away.
* **Period** — the same place at a different point in the story. Watermill
  Village has three. Editing one does not touch the others.
* The **chip** beside it is the honest state: `CLEAN`, `UNSAVED: 2 maps,
  tileset`, `VALIDATING`, `SAVED`, `FAILED` or `DRAFT`.
* **Design / Playable** — the two modes. Design is for building; Playable is
  the readiness review. Switching changes no data and exports nothing.
* **Save project** and **Export playable…** — two different acts, §2c.
* **+ New Map** and **New Project…** — a blank map in this project, or a
  whole new workspace of your own, §2d. **Open…** lists what already exists.
* **Player start** (`S`) — where the player arrives. A new map has none until
  you place it, §2d.
* **Door** (`D`) — link two maps, both ends in one step, §2f.
* **Plan** (`M`) — record gameplay this engine cannot run yet, §2f.
* **Tools** — pencil, rectangle, fill, pick, select, **Screen** (`6`), the
  three that do more than one cell at a time — **Terrain** (`7`),
  **Building** (`8`), **Stamp** (`9`) — and **Characters** (`0`).
* **Brush** — the terrain you are painting with. Click one; its name,
  whether it blocks the player, and its colour set are underneath.
* **Capacity** — how much of the cartridge this is using. The numbers come
  from the engine's own limits, and the save is refused if you exceed them.
* **Issues** — what Studio thinks is wrong, in plain words. Each one says
  what happened, what it costs you, and what to do about it, with
  **Show on map**, **Learn more** and **Technical details**.
* **Guide** — the second tab. It stays open while you paint.

Press **?** at any time for the guide, or **Keys** for just the key list.

---

## 2a. The guide, which does not get in the way

Press **?**, or click the **Guide** tab on the right.

* It opens **on the page for whatever tool you are holding** — press `3` for
  Fill and it shows you Fill.
* The map stays live beside it. **You can keep painting while you read**, and
  the page stays where you left it.
* **Search** takes everyday words (`can't save`, `flood`, `stuck`), technical
  terms (`metatile`, `collision`), and **the exact code from any error**
  (`ROUTE_START_BLOCKED`). All three land on the right page.
* **Escape** goes back to the editing panel. Nothing is lost — your edits,
  selection, zoom, scroll position and undo history are all exactly where you
  left them.
* Every tool page says what it is for, the steps, a worked example on this
  village, and how to undo or cancel it.
* The **›** button hides the whole right-hand panel if you want a wider map.
  A **‹** handle brings it back.

Everything is on your machine. The guide works with the network disconnected.

---

## 2b. Five minutes: a river, a road and a cottage

This is the whole of MAP-4 in five minutes.

**A winding river.** Press **7** for **Terrain**, pick **River**, and drag a
bend through the grass north of the path. While you drag, a preview appears:
**green** outlines the cells you drew, **amber** the ones the rule worked out
for itself. Release. The water goes where you dragged and the land either side
grows a sandy bank on exactly the corners the water reaches.

> Drag the same stroke again. **Nothing happens** — it tells you so. A rule
> that has already been satisfied has nothing left to do.

**Widen it across the bridge.** Drag the river along row 12, right across the
four bridge squares. The bridge **survives**, and the status line says it was
left alone because it is protected. That is how a crossing you meant to keep
stays put.

**A road to the crossing.** Pick **Dirt road** and drag from the west edge
towards the bridge, then turn a corner. The ends, the bend and the straights
each take their own shape. Now switch the second menu to **erase** and click
the corner: the two remaining ends **cap themselves** rather than being left
dangling.

**A forest with a path through it.** Pick **Forest** and drag out a block.
Pick **Dirt road** and drag a line straight through it. Now pick **Forest**
again and drag over the whole block: **the road stays**, and Studio says the
road outranks the forest. Erase the road first if you really want trees there.

**A fence with a gate.** Pick **Fence**, drag a run, then **erase** one cell in
the middle. The gap stays a gap — the two ends cap themselves rather than
reaching across it.

**A cottage.** Press **8**, pick **Cottage**, and drag out a footprint from
3×3 up to 10×8. The ghost shows the roof, the walls, the windows, the door, and
a dashed square for where a player would have to stand to use it. Change the
door side and watch it move. Release to place it.

> The door is a **picture of a door**. Studio says so every time: it leads
> nowhere until somebody links it to a real transition, and nothing was created
> for it.

**Save it for reuse.** Press **5**, drag a box around the cottage, and press
**Save selection as a stamp…** in the Stamps panel. Press **9**, pick it, and
click elsewhere to place another. It is still there after a restart — and
deleting the template later cannot disturb the copies you placed.

**Keep one corner by hand.** Paint a cell with the ordinary **pencil**, hover
it and press **P**. A magenta cross appears. Now paint river right next to it:
the pinned cell **stays exactly as you left it**, and everything around it still
shapes itself normally. Press **P** again to release it.

---

## 2c. Carter: build over him now, move him tomorrow

This is MAP-4-R2 in one go, and it is the thing Studio could not do before.

**Build a cottage on top of a character.** Press **8**, pick **Cottage**, and
drag a footprint over Carter — the character standing north-west of the mill.
It goes down **whole**: no dialog in the middle, no skipped square, nothing
cropped. Carter's record is not touched.

A quiet notice appears at the bottom of the map:

> 1 character needs repositioning. Carter is standing inside the cottage.
> **[Move Carter]**  **[Review later]**

**Finish the street.** Press **Review later** and keep going — press **7**,
pick **Dirt road**, and drag a road along below the cottage. Nothing
interrupts you. The thing you put off is in the **To do later** panel on the
right, and it is still checked when you export.

**Save the unfinished village.** Press **Ctrl+S** or **Save project**. It
saves. The chip reads **SAVED** and the Project panel says:

> Project saved at … · 1 thing(s) must be fixed before this can be exported:
> NPC_IN_TERRAIN · Nothing has been exported from this project yet.

That is the point of MAP-4-R2. **A map that fails gameplay validation is still
a perfectly good editable project.** Saving needs no engine and no compiler,
and the last playable export on disk is untouched.

**Quit and come back.** Press Ctrl+C in the terminal, then start Studio again
with the same command. The cottage is there, the road is there, and Carter is
still standing in the wall.

**Move him.** Press **0** for **Characters**, or click Carter in the Characters
panel. Hover a square of grass — Studio tells you the terrain and whether it is
walkable before you click. Click. He moves, and **everything else about him
stays exactly as it was**: his facing, his behaviour, his interaction id, his
flags and his place in the order.

**Ctrl+Z** puts him back in the wall; **Ctrl+Y** moves him out again. One step
each way.

**Export.** Press **Export playable…**. It validates, compiles, and replaces
the playable resources — and tells you it has written **engine resources, not a
ROM**.

### Two buttons, not one

* **Save project** keeps your work, playable or not. Offline, no compiler.
* **Export playable…** validates and promotes a playable result.

A refused export changes **nothing**: not the editable project, not the last
good export. Studio never quietly falls back to exporting something older.

### Hiding and locking characters

Clear **show** to hide them — but a hidden character **is still in the project
and still checked when you export**. Tick **lock** to stop character edits
while still painting the scenery beneath them. A character lock is not a
terrain pin; they are separate.

---

## 2d. Five minutes: your own project, an island, and a playable export

This is the whole of MAP-4-R3 in one go. **Nothing here needs a terminal.**

1. Press **New Project…** on the toolbar.
2. Call it **Thornbury Marsh**. Underneath the name, Studio shows the folder it
   will be stored as.
3. Its **first map** is created at the same time. Call it **Blue Water**, leave
   the size at *Small village — 32 × 24*, and set **Filled with** to
   `water — water (cannot be walked on)`.
4. Press **Create project**. You now have your own workspace: its own artwork,
   its own export, **nothing inherited** — no Watermill maps, no characters,
   no doorways, no landmarks, no routes.

> The panel on the right says **Starting position: UNASSIGNED**. That is
> deliberate. Studio will not guess where your game begins, and on a map made
> of water there is nowhere honest to guess.

5. Press **Export playable…**. It is **refused**: there is no starting
   position. Your project is untouched and so is the last good export.
6. **Draw an island.** The brush list on the left shows only `water`, because
   that is all this map carries — scroll to **"more in this project's tileset"**
   underneath and click **`+ grass`**. It is added to this map and selected.
   Now drag a patch of grass in the middle of the sea.
7. Press **S** for **Player start**. Move the pointer over the water: the bar
   says it is **not walkable**. Click it anyway — **refused**, with the reason,
   and nothing changes. Now click your island: a **green ring** appears.
8. Press **Ctrl+Z**, then **Ctrl+Y**. The start comes back and goes again.
9. Press **Ctrl+S**. Saved — unfinished work and all.
10. Press **Export playable…**. This time every gate passes.

### A second map

Press **+ New Map**. Give it a friendly name, a **type**, a **size preset**,
a **terrain** and a **period** — *Independent* unless you say otherwise. Watch
the storage line as you change the size: it shows this map's cost, its
map-table entry, what the project already uses, the projected total and what
would be left. Try a **Custom** size of `61 × 128`: it is refused **before the
map exists**, because one map may not exceed 8,000 bytes — even though it would
fit the 8,192-byte cartridge.

---

## 2e. Design Mode stays out of the way

Paint water over the starting square and a character or two, and the right-hand
panel says one thing:

> ▸ **6 gameplay issues to review · Project can be saved**

That is the whole report until you press **Review issues**. No alarm, no
expanding list, no jumping canvas, and the chip does **not** claim a failed
save — because the save works. Press **Playable** for the full readiness
review: every finding, its severity, what to do, **Show on map** and **Learn
more**.

A genuine problem — a refused save, a corrupt project, an unsafe write — is
never summarised away. Those appear immediately and in full.

---

## 2f. Five minutes: a house you can walk into

1. Press **8** for **Building**, pick **Cottage**, and drag one out on the
   grass. Its door is the square at the bottom.
2. Press **+ New Map**, call it **Thornbury Cottage**, choose **Small
   interior**, fill it with **floor**, type **Interior**. Create it.
3. Go back to the village, press **D** for **Door**, and click the cottage's
   door square.
4. Choose the interior as the destination, and **Pick on the map…** — Studio
   opens the interior so you can click where the player should come out.
   Leave **and a way back** ticked.
5. Read the preview. It shows **both ends**, the terrain at each, and tells you
   that arriving on the return door is normal: the engine suppresses the
   arrival square, so it cannot fire again until the player steps off it.
   Press **Link them**.
6. Press **Ctrl+Z**. **Both ends** vanish — a pair is one step, because a half
   undone pair is a room with no way out. **Ctrl+Y** puts both back.
7. In the interior, press **0**, **Add a character…**, and place a resident.
   Select them and the panel opens five fields: facing, behaviour, appearance,
   solid and an **interaction id**. Set the id to **4**.
8. Press **Ctrl+S**, then **Export playable…**.

**What you just made works in the game.** The door, the arrival square, the
facing, the resident, their solidity, and the identity published when the
player presses A beside them — all of it is verified on real hardware in Mesen.

### What does *not* work, and is said so everywhere

Press **Dialogue draft…** and write a line. Studio keeps it, and tells you
plainly it **will not appear in the game**: this engine publishes the
interaction id and has nothing that displays text for it.

Press **M** and click a square to plan a **chest**, a **searchable**, a
**trigger** or an **encounter area**. Studio names the exact engine dependency
in the way — for a chest, somewhere to remember it was opened. Markers are
drawn **dashed and hollow** because they are not there, they survive save and
reopen, and an export tells you what it left behind rather than dropping it.

> Studio will not build a stub that looks like a chest and does nothing. An
> honest note is worth more.

---

## 2g. Five minutes: walk into the house you just made

**Do not save first.** That is the point.

1. Press **▶ Playtest**, or **F5**. You are standing on the village's starting
   position, as Celestina, in a frame that says **▶ STUDIO PREVIEW** and keeps
   saying it. To start somewhere else, **Shift + right-click** a square — or
   press the button for it, **Pick on the map…**, in the *Playtest from where?*
   dialog. Neither one paints the square.
2. Walk with the **arrow keys** or **WASD**. Hold **Shift** to run. One press
   turns; holding walks; the player always stops *on* a square. Walk into the
   river — you stop, and the panel on the right names the square and says
   **why**.
3. Walk to the cottage door and step onto it. You are **inside the interior
   you have not saved**, on the arrival square you picked, facing the way the
   door says.
4. Stand next to the resident, face them, and press **Space**. There is the
   line you drafted — **exactly** as you typed it, paginated, labelled
   **DRAFT** every time, because the engine still has nothing that displays
   it.
5. Walk back onto the return door. You are outside again, on the authored
   square, and **standing there does not send you back in**. Step onto it
   again and you go in again. That is the engine's own rule, reproduced.
6. Press **C**. Collision is drawn over the map with a legend, and
   **Traversal** counts how much of the map is reachable from where this run
   began — telling *unvisited* apart from *unreachable*, and naming the
   characters whose solidity is in the way.
7. Press **F**. Now you can walk through walls. The bar says so, and squares
   reached that way are **excluded** from those figures: walking through a
   wall proves nothing about whether a route works.
8. Press **Escape**. You are back in the editor, on the same map, period,
   zoom, scroll position, tool and brush you left — with **nothing saved and
   nothing exported**, and your unsaved work exactly as unsaved as it was.
9. Paint one square of the street solid and press **▶ Playtest** again. The
   next run walks into the change. Still nothing saved.

**What this is.** A browser simulation of your live project. No engine
checkout, no compiler, no ROM, no emulator, no network — it works with the
cable out. It enforces **no** graphics, bank, sprite or scanline budget, so a
map that walks perfectly here can still be refused by **Export playable…**,
and **the export is the authority**. **Mesen remains the production
qualification path.** Where the preview is known to differ from the machine, it
says so in the panel rather than leaving you to find out.

**A map with no starting position** still walks: Studio offers a walkable
square and **does not assign one**. If nothing on the map can be stood on, it
says that instead of putting you inside a wall.

**Preview music.** Assign a local `.wav`, `.mp3` or `.ogg` from inside the
project and it loops while you walk that map. It is **editor metadata** — the
compiler never reads it and **no audio ships in a ROM**. There is a
rights-cleared test tone in the toolkit: `tools/make_test_sound.py` synthesises
one from arithmetic, so there is no third-party audio anywhere in this repo.

> **A sample, if you would rather not build one.**
> `python3 tools/make_map5r1_sample.py --engine build/engine-m2f6` builds a
> disposable village under `build/` — street, cottage, linked door, resident
> with a drafted line, a chest to open once, and a preview track — and prints
> the one command that launches Studio on it. Its own README numbers the same
> walk, and `tools/run_map5r1_walkthrough.py` presses every key in it.

---

## 2h. Five minutes: ask an assistant for a village

**Studio does not talk to anyone.** There is no account, no key, no upload and
no network call in this workflow. Studio writes a *brief*; **you** copy or
download it and give it to whatever assistant you like; you bring the reply
back by paste or as a file in the project. Everything after that happens here,
offline.

1. Press **5** for **Select** and drag a box over some open ground.
2. In the **Proposals** panel choose **my selection**, type what you want —
   *"a village street leading to the existing bridge, two cottages facing a
   small square, a grove to the north"* — and press **Make a brief…**.
3. **Read it.** The dialog shows the prompt and **every byte that will leave
   Studio**: the map, its size, the coordinate convention, your selection, the
   terrain in it, the squares that must not be touched, and the brushes and
   buildings *this* project has. It names no file, no folder, no account and
   no other map. Then **Download the brief** or **Copy the prompt** — that is
   the whole of the sharing mechanism.
4. When the reply comes back, press **Paste a reply…**. **Importing changes
   nothing.** If Studio cannot read it, it says why, in the dialog, beside the
   text.
5. The map redraws **as the proposal would leave it**, at the same zoom and
   scroll position, with every changed square outlined. **Showing: after /
   before** toggles between them.
6. Untick the grove. Untick one cottage. The plan is **computed again from
   your map as it is now**, so the shaping that cottage caused goes away with
   it — and the path to its front door is **held back as orphaned**, because
   its reason for existing is gone. A building is one unit: the smallest thing
   you can reject is the whole cottage, and the panel says so. For a road or a
   wood, **Show the squares…** lets you untick them one at a time.
7. **Accept all**, then **Apply**. One undo step. Nothing is saved or
   exported.
8. Press **▶ Playtest** and walk across the bridge to the front door.
   **Escape**, then **Ctrl+Z** once: all of it goes back.

**What it will not do.** It will not write over a **pin**, a **character**,
your **starting position**, a **door**, the square players **arrive** on, a
**landmark**, a **planning marker** or terrain the rule set **protects** —
including a bridge. An operation that asks for one is **refused and the square
named**. It will not write **outside your selection**, including the squares an
automatic edge repair would want: Studio shows you where the work wanted to go
and asks you to expand the selection, rather than widening it silently. If the
map moves between the preview and Apply — another tab, your own stroke — Apply
**refuses** and offers a fresh preview.

**A reply names your project's own brushes and buildings**, never a metatile or
a legend character. That is what lets the same reply work on a project with
different artwork, and it is why Studio can refuse an operation *by name*
instead of writing a broken square.

> **A sample, if you would rather not build one.**
> `python3 tools/make_map6_sample.py --engine build/engine-m2f6` builds a
> disposable meadow under `build/` — a river with one **pinned** crossing, a
> resident, a starting position and a selection ready — and writes the brief,
> the prompt and **a reply of the right shape, written by hand**: no assistant
> was called, because what the sample demonstrates is Studio's side of the
> exchange. Its own README numbers the same walk, and
> `tools/run_map6_walkthrough.py` presses every button in it.

---

## 3. Paint something

1. Click **`'#' path`** in the brush list.
2. **Drag** across the grass. A whole drag is one change: **Undo** takes the
   whole stroke back, not one square of it.
3. Try **Rect** (drag two corners) and **Fill** (click once — it floods from
   *that* square, four-connected, and stops at anything different).
4. **Select**, then **Copy**, then **Paste**: an outline follows the cursor;
   click to place it, or press **Escape** to change your mind. A paste that
   hangs over the edge is trimmed and Studio says how much it trimmed.
5. Right-click any square to pick up the terrain under it.

**The NES screen.** The large dashed box is the 16×15 squares the player sees
when the map opens. Press **6** for the **Screen** tool and drag from anywhere
inside it — the proposed position appears as a solid amber box, labelled with
exactly where it will land, and the status line confirms the move on release.
**Shift+drag** does the same without changing tool, and the cursor becomes a
move cursor wherever a grab would catch. It moves in **twos**: the NES anchors
its colour grid to pairs of squares, so there is no odd position to land on.

Zoom with **Ctrl + mouse wheel** — it zooms at the pointer, so what you are
looking at stays where it is. **Fit** shows the whole map; **1:1** shows one
screen pixel per NES pixel, which is the only honest way to judge pixel art.

---

## 4. See that the periods are separate

1. Paint a few squares in **Period 1**.
2. Change **Period** to **2**. Your squares are not there — that is correct,
   it is a different map of the same village.
3. Paint something different in Period 2.
4. Go back to **Period 1**. Your first edit is still there, and the **Map**
   list now shows **•** against both. One **Save** writes both.

---

## 5. Change the artwork

Click **Artwork…**.

* The big grid on the left is one **8×8 tile**, the smallest piece of picture
  the NES has. Drag on it to paint; a whole drag is one Undo.
* There are only **four colours** at a time, shown as swatches. **Index 0 is
  the universal backdrop** — the NES shares it across all four colour sets, so
  changing it changes every one of them. Studio says so and does it as one
  change rather than pretending otherwise.
* **Native scale** underneath shows the tile at the size it will actually be
  on a television, tiled, which is the size that matters.
* **Who shares this** tells you, *before* you paint, which periods and how many
  squares use this piece of art. Painting it is a **project-wide** change.
* **Change one period only** is the alternative: it gives the periods you tick
  their own independent copy and leaves the others exactly as they were.
  Press **Preview** first — it tells you what it will cost in tiles.

---

## 6. See a refusal

This is the important one, and it is meant to fail.

1. Close the artwork dialog. Pick the brush **`'Z' stone_wall`**.
2. Paint over the **four bridge squares** in the middle of the map — the ones
   crossing the river.
3. Press **Save**.

Studio validates, finds that the far bank can no longer be walked to, and
**refuses**. A card appears at the top of the Issues panel saying, in order:

* **Nothing was written.** The last export on disk is exactly as it was.
* Your **edits are still open** — undo and redo still work.
* Whether a **draft** was written, and if so, where.
* What refused it, with the checker's own words under Technical details.

It then offers a **draft** — a complete copy of your edits, written *outside*
the project with a file in it saying `DRAFT — NOT A PROJECT` and listing the
errors. That is how work in progress is kept without pretending it is
shippable.

Press **Reopen** to throw the broken edit away and start again from disk.
Then repeat steps 1–3 with something harmless and watch the Save succeed:
the chip goes `VALIDATING` and then `SAVED`, and the Undo history is cleared,
because what is on disk is now the new starting point.

---

## 6a. Read an issue

Try this one deliberately. Pick **\'Z\' stone_wall** and paint over the square
the green **S** marker is on — the player\'s starting position — and over
**Carter**, the character standing north-west of the mill.

Two issues appear, not five:

> **Must fix — The starting position is blocked**
> Watermill Village · Period I · (3,12)
> The player appears here when the map opens and cannot move: this square is
> stone_wall (not walkable). Two required paths start here and one path ends
> here.
> → Paint this square with a walkable tile such as path or grass.

> **Must fix — Carter cannot stand here**
> Watermill Village · Period I · (6,10)
> Carter is standing on stone_wall (not walkable), so the character would be
> stuck inside it.
> → Paint the highlighted square with grass, path or another walkable tile.

Five separate checks failed. Four of them are the same square\'s fault, so they
are shown as one thing to fix with **Technical details — 4 checks** underneath.
Open it: every one of the five is there in full, with its code, its coordinates
and the checker\'s own words, and you can copy the lot.

* **Show on map** opens the right map and period, centres the square, outlines
  it, and tells you its terrain and whether it is walkable.
* **Learn more** opens the guide page for that kind of problem, beside it.

Repair the starting position first. Carter stays listed — a separate problem is
still a separate problem. Repair Carter and the list empties.

While you were painting, a **Careful** bar appeared over the bottom of the map
warning you that the square you were about to cover was the starting position.
It never stops the gesture and it never moves anything for you.

---

## 7. What Studio will not do

Stated so you are not surprised:

* It will not **export** a project the engine's compiler rejects, and it has
  **no "export anyway"** for a broken route or a failed compile. Drafts exist
  instead. It *will* **save the project** in that state — unfinished work is
  still work, and the last playable export stays exactly where it was.
* It will not overwrite a map, and it will not write into, merge with or
  replace an existing project. A name already taken is refused by name, and a
  size that cannot work is refused before the map exists.
* **It will not choose where your game begins.** A new map's starting position
  is *Unassigned* until you click a square. It saves that way and refuses to
  export that way — it does not pick a plausible-looking corner for you.
* It will not put a new project anywhere but `projects/`, and nothing
  automated writes there.
* **It will not show dialogue, open a chest, fire a trigger or start an
  encounter**, because this engine has no runtime for any of them. It records
  what you intended, labels it, keeps it through save and reopen, and tells you
  at export what it left behind. It invents no opcode, no saved flag and no
  reward.
* It will not invent a return door. A one-way door is a thing you may mean.
* **A proposal is reviewed before it is applied, never after.** Importing,
  previewing and rejecting change nothing at all — no square, no history, no
  file. Apply writes exactly the subset you ticked, as one undo step, and
  refuses outright if the map moved while you were reading it. Studio sends
  nothing to anybody: it writes a brief and you hand it over yourself.
* **A playtest will not save, export, or change anything you authored.** It
  cannot touch a file on disk, your save or export status, the undo history,
  or another project. It is not a second opinion on the budgets either: a map
  that walks in the preview can still be refused by the export, and **Mesen
  remains the production qualification path**.
* It will not write outside your copy. Shared art reached through a shortcut
  is **copied into your project** rather than written through — writing into
  another project cannot yet be made safe to interrupt, so it is switched off.
* It will not reach the network. If your browser shows a connection error, the
  `./studio` terminal has been closed.
* It will not repair terrain or change your map for you. It tells you and
  leaves the decision alone. **It will move a character**, when you tell it
  to — see §2c.
* It will not evict one character to make room for another, and it will not
  remove one whose references it cannot account for.
* Where a problem is one Studio cannot fix — a map file\'s own shape, a doorway
  that leads nowhere — it says so plainly instead of offering a control that
  does not exist.
* It will not invent artwork. If a rule wants a shape your project has no map
  tile for, it marks those squares with a **?**, leaves them alone, and says
  how many — it never changes a collision class to make missing art fit.
* It will not add map tiles without asking, and shows the cost first.
* It is a **review build**. Object and NPC authoring, wider AI authoring and
  full period management are later milestones.

---

## 8. Tested where

Studio was qualified against engine **m2f6-complete** (commit `81436ee`) in
**Firefox 153.8.0esr on Linux x86-64**, driven through
real pointer and keyboard events. That is the only environment it is claimed to
work in. It uses no framework and no browser-specific feature, so other current
desktop browsers are likely to work — but they have not been tested, and this
build does not claim them.
