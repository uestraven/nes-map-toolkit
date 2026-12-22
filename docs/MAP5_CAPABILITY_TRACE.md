# MAP-5 — what the engine actually does with each authored field

**Traced at engine `m2f6-complete`, commit `81436ee`, from the authored JSON
through `tools/gen_world_assets.py` to the runtime that reads the byte.**

Nothing here is inferred from a comment or a field name. Each row names the
runtime site that reads the value, and the three rows that say *no engine
support* say it because nothing reads them, not because nothing writes them.

---

## 0. The verdict, in one table

| feature | Studio | compiler | runtime reader | verdict |
|---|---|---|---|---|
| transition trigger `at` | yes | record bytes 0–1 | `player.s::trans_check` — linear scan of the map's own list on the frame a step **completes** | **playable** |
| transition `to` | yes | byte 2, resolved to a map id | `trans_validate`, then `demo_map` | **playable** |
| transition `enter` | yes | bytes 3–4 | `entry_mt_x` / `entry_mt_y` | **playable** |
| transition `facing` | yes | byte 5 (`DIR_*`) | `entry_dir` | **playable** |
| transition `note` | yes | **not emitted** | — | **editor-only** |
| NPC `at` | yes | bytes 0–1, **absolute** | `npc_activate` → `ent_mt_x` / `ent_mt_y` | **playable** |
| NPC `facing` | yes | byte 2 (`DIR_*`) | `ent_dir`, drawn by `metasprite.s` | **playable** |
| NPC `appearance` | **new in MAP-5** | byte 3, an index into the compiled sprite sets | `metasprite.s` frame set | **playable, single-valued** — see §3 |
| NPC `behaviour` | yes | byte 4 (`ENT_BEH_*`) | `npc_tick` / `ent_update_all` | **playable** |
| NPC `flags: solid` | yes | byte 5 (`ENT_F_SOLID`, `$40`) | `occupancy.s`, and `player_can_enter` | **playable** |
| NPC `interact` | yes | byte 6 | `interact.s` → `act_id`, `act_result`, a screen flash | **playable as an IDENTITY ONLY** — see §4 |
| NPC `name`, `note` | yes | identity checks only | — | **editor-only** |
| **dialogue text** | drafts only | not emitted | **nothing** | **needs an engine change** — §5 |
| **chests / searchable objects** | markers only | — | **nothing** | **needs an engine change** — §6 |
| **non-transition triggers** | markers only | — | **nothing** | **needs an engine change** — §6 |
| **encounter areas** | markers only | — | battles are entered by **SELECT**, from `demo.s::handle_input`; nothing map-authored | **needs an engine change** — §6 |

---

## 1. Transitions — fully playable, and the trigger rule matters

`TRANSITION_BYTES = 6`, one field each, no bit packing, at most
`MAX_TRANSITIONS_PER_MAP = 16`:

```
0 trigger metatile x      3 destination metatile x
1 trigger metatile y      4 destination metatile y
2 destination map id      5 destination facing (DIR_*)
```

**The firing rule, read from `trans_check`'s *code*, because the whole of loop
protection is in it — and because the comment block above that code describes a
different rule:**

* `player_init` records the **arrival metatile** in `trans_sup_x/y` and sets
  `trans_sup_valid`, at **every** scene load, the first one included;
* `trans_check` clears the suppression **first and unconditionally** as soon as
  the player's metatile differs from it;
* a trigger found on the suppressed square does nothing; **every other trigger
  fires normally**.

So the player arrives with **one square** suppressed — typically the door they
came through — and must step off *that square*. Holding a direction button
through a transition is therefore safe. A trigger reached by the step that
*leaves* the suppressed square **does** fire, on that step.

> **The engine's own comment is stale, and this matters.** The block above
> `trans_check` still describes a `trans_armed` flag that a crossing clears and
> a step onto a non-trigger sets. Under that rule, a player arriving next to a
> door and stepping straight onto it would find it dead. Under the code, it
> works. MAP-5's Mesen round trip measures this directly: after arriving
> outside the cottage at (14,13), **one** step up onto the door at (14,12)
> re-enters the interior. The code, and the measurement, are authoritative;
> MAP-5-R1 corrected this document, Studio's guide and the simulator to match.
> No Studio refusal or warning changed — both rules make the same prediction
> for a paired door, which is why the error survived MAP-5.

**What this means for Studio.** An immediate re-entry loop is *already*
prevented by the engine when the arrival square is itself the return trigger,
which is what a paired door looks like. The loop Studio must warn about is the
other shape: an arrival square that is a **different** trigger from the one the
player came through, where stepping off and back on is a legitimate crossing
but arriving can chain. Studio reports the shape; it does not pretend the
engine has no protection.

The destination is validated at runtime (`trans_validate`): an unknown map id,
bad magic or unsupported format version is **refused**, and `entry_valid` is
not set, so the player is not moved into a map that did not load. A walked
transition also resets `demo_region` to zero — a destination always starts at
its first region.

---

## 2. NPC records — six of seven bytes are read

`NPC_BYTES = 7`, absolute coordinates, no bit packing:

```
0 metatile x (ABSOLUTE)   4 behaviour classification (ENT_BEH_*)
1 metatile y (ABSOLUTE)   5 persistent entity flags (ENT_F_*)
2 initial facing (DIR_*)  6 interaction id
3 appearance / frame set
```

`npc.s`'s own header says the interaction id is "carried in the record and
ignored" — **and that is true of `npc.s` only.** `interact.s`, added later by
assignment 012, reads byte 6 through `npc_field` at `NPC_OFF_INTERACT`. Taking
that comment at face value would have under-reported the engine; reading both
files is why this document exists.

**Authorable flags are exactly one:** `solid` → `ENT_F_SOLID`. `ACTIVE`,
`VISIBLE` and `DRAWN` are runtime bits the engine owns per frame and the
compiler **refuses** to let a map author them.

**Behaviours are exactly four:** `still`, `anim`, `pace_h`, `pace_v`.
`pace_h` and `pace_v` move, which is why the compiler expands a pacing NPC's
footprint when it checks the scanline budget — and why Studio must treat a
pacing NPC's route obstruction as *uncertain* rather than static.

---

## 3. Appearance is playable and single-valued

The compiler resolves `appearance` against the project's compiled sprite sets
and **requires exactly one**:

> `M1-B compiles exactly one sprite set` — a second would need a runtime
> selector nothing asks for yet.

So the field reaches the runtime and is read, and in any project there is
exactly **one legal value**. Studio offers it, validated against the project's
actual sprite directory rather than a hard-coded name, and says plainly that
there is one to choose from. It is not editor-only — the byte is read — but it
cannot yet express a difference.

---

## 4. Interaction: an identity, not a conversation

**What exists.** Stand next to a solid NPC, face it, press **A**:
`interact_update` calls `player_can_enter` (so the terrain contract is applied
by the same routine movement uses), picks the target, and publishes

* `act_def` — the authored NPC index,
* `act_id` — **byte 6 of that NPC's record**,
* `act_map` — the map it happened on,
* `act_result` — `ACT_RESOLVED` when the id is non-zero, `ACT_NO_REF` when it
  is zero,

for exactly **one frame**, plus a **screen flash** (green emphasis in
`ppu_mask`) as demonstration feedback. MAP-4-R2's check F already proves this
end to end in Mesen.

**What does not exist.** `interact.s`'s own header: *"Nothing interprets the
reference: this milestone delivers the resolution and the publication, and
deliberately not dialogue, scripts, shops, quests or any kind of event
interpreter."*

A text renderer **does** exist — `wtext.s`, positioned strings, decimal
numbers, region clearing, a queue budget — and it is explicit that it is **not**
a dialogue interpreter: *"No dialogue interpreter, proportional font, animated
text, window framework or menu system."* Nothing maps an `act_id` to a string,
and nothing in the world scene draws one in response to `act_result`.

**Therefore Studio does not claim displayed dialogue.** Interaction ids are
authored and proven as identities; dialogue lines are kept as **drafts in
editor metadata**, labelled unavailable in gameplay, and never emitted. The
exact missing contract is in §7.

---

## 5. Objects, events and encounters — assessed individually

| type | what the engine has | verdict |
|---|---|---|
| **chest** | nothing. No record type, no opcode, no persistent flag storage, no reward table. | planning marker |
| **searchable object** | nothing. | planning marker |
| **trigger (non-transition)** | nothing. The only map-authored trigger is a transition, and it does exactly one thing: change scene. | planning marker |
| **encounter area** | nothing map-authored. `battle_enter` is called from `demo.s::handle_input` when **SELECT** is pressed, and runs a whole battle in its own loop. There is no encounter record, no region, no rate, no table. | planning marker |

A planning marker in Studio is **editor metadata**, persistent, clearly
labelled, exported never, and **counted at export as an unresolved intent**
rather than silently dropped. Studio invents no opcode, no flag and no reward.

---

## 6. What Studio must not do, and why

* **No invented runtime opcodes, persistent flags or rewards.** There is no
  save-state surface for a chest to mark itself opened; inventing one would be
  a claim about a system that does not exist.
* **No implicit period switching.** A transition carries one destination map
  id. The shared mill interior has three return doors — one per period —
  precisely because a destination cannot be "whichever period you came from".
  Studio shows the period of each end and never picks one.
* **No automatic return links.** A one-way door is a legitimate authored
  choice. Studio warns about a stranded player and lets the designer decide.
* **No dialogue claimed from an id assertion.** §4.

---

## 7. Engine Headquarters request

Three dependencies, smallest first. Each is stated as a contract, not a
design.

### 7.1 Dialogue display — the one that unblocks the most

**Needed:** a consumer for `act_id`.

* a ROM string table the compiler can emit from authored map data, addressed
  by interaction id;
* a world-scene reader that, on `act_result == ACT_RESOLVED`, draws the string
  for `act_id` through `wtext.s` inside the existing `Q_BUDGET_WORLD` of 84
  bytes per frame, and reports a refusal rather than truncating;
* a dismissal input and a defined state while text is up (is the player frozen?
  is `interact_update` suspended?);
* a declared glyph set and a maximum length per line and per interaction, so
  Studio can validate before export rather than after.

**Studio is ready for all of it:** drafts are already authored, stored and
validated for length and glyphs; only the emit step and the runtime reader are
missing.

### 7.2 Map-authored encounter regions

**Needed:** a record type (region or per-tile rate), a table of encounter
compositions, and a trigger point in `player_update` — plus a decision about
what suspends exploration, since `battle_enter` already owns the main thread.

### 7.3 Interactive objects with persistent state

**Needed, and the hard part is not the object:** a persistence surface. A chest
that can be opened once requires somewhere to record that it was, surviving a
scene change and ideally a reset. Until there is a save-state contract, a chest
is a sprite that does nothing twice.

---

## 8. How to re-derive this

```sh
# the record layouts and the compiler's validation
sed -n '640,700p' build/engine-m2f6/tools/gen_world_assets.py
sed -n '1205,1260p' build/engine-m2f6/tools/gen_world_assets.py

# the trigger rule
grep -n 'proc trans_check' -A 30 build/engine-m2f6/src/world/player.s

# what reads the interaction id, and what does not
sed -n '1,40p'    build/engine-m2f6/src/world/npc.s
sed -n '325,360p' build/engine-m2f6/src/world/interact.s
sed -n '1,10p'    build/engine-m2f6/src/world/wtext.s

# and what enters a battle
grep -n 'battle_enter' build/engine-m2f6/src/world/demo.s
```
