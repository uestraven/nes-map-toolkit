# Watermill Village — editor review build

**For the Executive. Fifteen minutes, no programming.**

---

## 1. Start it

**Windows 11:** double-click **`review\Edit-Watermill.cmd`**.

**Linux or macOS:** run **`review/edit-watermill.sh`**.

The script finds Python, checks that the window toolkit is installed, makes
your own writable copy of the maps the first time, and opens the editor on
**Watermill Village, Period II**.

If anything is missing it says exactly what and how to fix it — it will not
fail silently. If Python is not installed, get it from
<https://www.python.org/downloads/> and **tick "tcl/tk and IDLE"** during
install.

> **Your copy is yours.** Everything you do lands in
> `review\watermill-review\`, which is an independent copy with no connection
> to the game, the engine or the project's test data. Nothing you click can
> damage any of them.

---

## 2. What you are looking at

```
 map  [watermill_ii v]  period [2: watermill_ii v]   saved
 Save  Draft  Reopen  Undo  Redo  Validate | Landmark...  Proposal...  Apply  Tiles...
 tool ◆penc1 ○rect2 ○fill3 ○eyed4 ○sele5  Copy Paste Cancel | zoom - + fit 1:1  3x
      ☑grid ☑coll ☑spawn ☐entr ☑exits ☐NPC ☑marks ☐routes ☐screen        help

 ┌──────────┬───────────────────────────────┬──────────────────────┐
 │ brush    │                               │ capacity             │
 │ [image]  │        the map                │ tiles / metatiles /  │
 │          │                               │ CHR / map bytes      │
 │ metatile │                               ├──────────────────────┤
 │ browser  │                               │ proposal             │
 │ with     │                               ├──────────────────────┤
 │ names,   │                               │ diagnostics          │
 │ collision│                               ├──────────────────────┤
 │ terrain  │                               │ history              │
 └──────────┴───────────────────────────────┴──────────────────────┘
 (12, 7) 'H' bridge open          │ status messages
```

* **map / period** — which map is open, and which period of the place it is.
  Switching period switches map.
* **saved / UNSAVED** — next to the selectors, and in the window title.
* **brush** and the **metatile browser** — every metatile this map's legend
  offers, drawn, with its name, collision class, terrain and palette. Click one
  to pick it up.
* **capacity** — tiles, metatiles, background graphics bytes and map bytes,
  **reported separately**, because they are four different budgets in different
  places.
* **diagnostics** — everything the toolkit found. **Click one to go to its
  cell.**
* the bottom-left readout — the cell under the cursor, correct at any zoom and
  any scroll position.

Press **help** for the full key list.

---

## 3. A fifteen-minute walkthrough

### Look around
1. Press **fit** to see the whole map, then **1:1** for native scale — one
   screen pixel per NES pixel, which is the only honest preview of what a
   television shows.
2. **Ctrl + mouse wheel** zooms **at the cursor**. **Middle-drag**, or hold
   **space** and drag, to pan.
3. Tick **coll** to see which terrain blocks the player, and **screen** to see
   the 16 × 15 area the game shows first.

### Change terrain
4. Choose the **bridge** brush in the browser. Pick the **pencil** tool and
   drag across the four river cells on **row 7** — the whole drag is **one**
   change, so one Undo takes all of it back.
5. Click the river cells on **row 12** with the **water** and **riverbank**
   brushes to take the old crossing out.
6. Look at the **diagnostics** pane. It now objects: the landmark called
   `bridge_west` still points at row 12, which is water. **Click the
   diagnostic** — the view jumps to the cell.

### See the gameplay effect
7. Tick **routes**. Green lines are the walks the game requires; red means a
   required walk is impossible. The status bar says the count, and says plainly
   that this is **terrain-only** — a solid villager standing in a one-tile gap
   can still block a path in play, and this view cannot see that.
8. Press **Landmark…**, type `bridge_west`, and hover the new bridge's west end
   first. It asks before moving, and tells you what terrain it is moving onto.
   Do the same for `bridge_east`. The diagnostics clear.

### Undo, save, reopen
9. **Ctrl-Z** repeatedly: everything comes back, in the order you did it —
   including the landmark moves and anything you changed in the artwork window.
   **Ctrl-Y** replays it.
10. **Save**. If it is refused, nothing is written, your edits stay open, and
    you are told which check refused and offered a **Draft** — a labelled copy
    outside the live resources. A draft is never a saved map.
11. Switch the **period** selector to Period I, then back to Period II. Your
    change is still there. Periods I and III were not touched.

### Try a refusal on purpose
12. Open **Period I**, and paint water over its only crossing. Press **Save**.
    It refuses, names the route that can no longer be walked, and leaves every
    file alone. Press **Ctrl-Z** until it is back.

### Change a picture
13. Press **Tiles…**. Pick a tile, pick a colour, and draw. **fill** floods
    from the pixel you click. The right-hand pane tells you which metatiles,
    which map cells and which **periods** share that tile — so you know what
    else you are about to change.
14. To change one period only, press **Local copy…** and name that period. The
    editor makes a private copy of the tile for it and leaves the others
    exactly as they were.

---

## 4. What the editor will not let you do

These are deliberate, and each one says why when it happens.

* **Save a map the game cannot play.** A required route that cannot be walked
  refuses the save outright. There is no "save anyway" for the live files —
  only a clearly labelled draft.
* **Lose work without being asked.** Shrinking a map, deleting a metatile other
  maps use, or removing a tile a metatile needs all stop and say what would be
  lost, with counts.
* **Change the game's own artwork by accident.** Anything shared is refused
  until you choose a local copy. Your review copy has nothing shared in it at
  all, so this will not come up here.
* **Leave a half-written file behind.** A save that is interrupted is either
  completely applied or completely undone the next time the folder is opened.

---

## 5. If something goes wrong

| what you see | what to do |
|---|---|
| "Python was not found" | install it from python.org, ticking *tcl/tk and IDLE* |
| "This Python has no Tk support" | reinstall, ticking *tcl/tk and IDLE* |
| "The engine checkout was not found" | set `NESMAP_ENGINE` to the `jrpg-engine` folder, or type the path when asked |
| a save is refused | read the dialog: it names the check and the problem. Your edits are still open. |
| you want to start over | delete `review\watermill-review\` and run the launcher again |

---

## 6. What is NOT in this build

* **Placing villagers, doors or chests** — object authoring is MAP-5.
* **Automatic terrain rules** (draw a coast, get the right corners) — MAP-4.
* **Side-by-side period comparison** — MAP-7. The period selector and the
  landmark report are here; the comparison view is not.
* **Final artwork.** Everything drawn here is provisional and implies no art
  decision.
* **Writing into another project.** Deliberately disabled: an interruption
  part-way through such a write could not be recovered.
