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
./studio
```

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
 Map [watermill_i •▾]  Period [1: watermill_i ▾]  UNSAVED: 1 map    Undo Redo Save Draft Reopen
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
* **Brush** — the terrain you are painting with. Click one; its name,
  whether it blocks the player, and its colour set are underneath.
* **Capacity** — how much of the cartridge this is using. The numbers come
  from the engine's own limits, and the save is refused if you exceed them.
* **Diagnostics** — click a finding to jump to the cell it is about.

Press **Help** for the full key list.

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
**refuses**. It tells you what refused it and why. **Nothing is written.** Your
edits are still open, and the previous playable export is untouched.

It then offers a **draft** — a complete copy of your edits, written *outside*
the project with a file in it saying `DRAFT — NOT A PROJECT` and listing the
errors. That is how work in progress is kept without pretending it is
shippable.

Press **Reopen** to throw the broken edit away and start again from disk.
Then repeat steps 1–3 with something harmless and watch the Save succeed:
the chip goes `VALIDATING` and then `SAVED`, and the Undo history is cleared,
because what is on disk is now the new starting point.

---

## 7. What Studio will not do

Stated so you are not surprised:

* It will not save a project the engine's compiler rejects, and it has **no
  "save anyway"** for a broken route or a failed compile. Drafts exist instead.
* It will not write outside your copy. Shared art reached through a shortcut
  is **copied into your project** rather than written through — writing into
  another project cannot yet be made safe to interrupt, so it is switched off.
* It will not reach the network. If your browser shows a connection error, the
  `./studio` terminal has been closed.
* It is a **review build**. Terrain automation, object and NPC authoring,
  wider AI authoring and full period management are later milestones.

---

## 8. Tested where

Studio was qualified in **Firefox 153.8.0esr on Linux x86-64**, driven through
real pointer and keyboard events. That is the only environment it is claimed to
work in. It uses no framework and no browser-specific feature, so other current
desktop browsers are likely to work — but they have not been tested, and this
build does not claim them.
