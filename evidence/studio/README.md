# Studio screenshots

Captured by `tools/studio_shots.py` from the front end in
`nesmap/studio/static/`, in a real Firefox, against a throwaway copy
of `fixtures/watermill-art`.

* `01-startup.png` — Watermill Village, Period I, as Studio opens it
* `02-overlays.png` — every overlay on: collision, spawn, entrances, exits, NPCs, landmarks, the declared routes and the NES screen
* `03-rectangle.png` — a rectangle previewed before release -- nothing is committed yet
* `04-artwork.png` — the artwork editor on the shared riverbank: indexed pixels, the four colours, native scale, who shares it, and the local-copy alternative
* `05-refusal.png` — the EXPORT refused: the far bank can no longer be reached, nothing was written, and a draft is offered instead
* `06-saved.png` — the same project exported: validated, compiled, promoted, history cleared
* `07-keys.png` — the key list, reachable from the toolbar
* `07b-screen-drag.png` — moving the NES screen: the proposed position drawn solid and labelled while the drag is in progress, the current one still dashed underneath
* `08-guide.png` — the side guide: searchable, open beside a live map, on the walkthrough page
* `09-guide-search.png` — searching by an exact diagnostic code lands on the right page
* `10-issues.png` — the Executive's five findings as two primary issues, with the preview warning on the status line
* `11-technical.png` — Technical details: every underlying finding, both routes kept distinct, copyable
* `12-show-on-map.png` — Show on map centred and highlighted the square, and named its terrain and walkability
* `13-learn-more.png` — Learn more opened the matching guide page beside the issue, map still live
* `14-terrain-preview.png` — a river bend, previewed mid-drag: green is what the designer drew, amber what the rule reached on its own, and the status line counts both
* `15-terrain-applied.png` — the same stroke applied: the banks took shape around the water, and the bridge downstream is untouched
* `16-forest-road.png` — a road kept through a forest: the road outranks the trees, so re-running the forest leaves its way open
* `17-building-preview.png` — a cottage footprint dragged out: roof, walls, windows, the door, and a dashed square for where a player must stand to use it -- which Studio says is scenery until it is linked
* `18-building-placed.png` — the same cottage, placed
* `19-native-scale.png` — the automated terrain at NATIVE scale -- one screen pixel per NES pixel, which is the only honest way to judge it
* `20-notice.png` — a cottage built straight over Carter in Design Mode: the whole footprint went down, no dialog interrupted the gesture, and a QUIET NOTICE says one character needs repositioning
* `21-saved-blocked.png` — THE SAVED-BUT-BLOCKED PROJECT: the unfinished village is saved, offline and ungated, while the panel states plainly that one thing still has to be fixed before it can be exported -- and that the last playable export is untouched
* `22-export-refused.png` — pressing Export on the same project: refused, by name, with the editable project and the last export both left exactly as they were
* `23-characters.png` — the Characters layer: every character on the map with its index, Carter marked as standing in solid terrain, and show and lock as separate controls
* `24-move-preview.png` — hovering a new square for Carter: the terrain under it is named, and whether he could stand there
* `25-exported.png` — THE CORRECTED EXPORT: Carter moved out of the cottage, every gate passed, the playable resources promoted -- and the status line says plainly that this is not a ROM
* `26-new-map.png` — + NEW MAP: a friendly name with the identifier it will be stored under, the six types, the size presets and the NES screen footprint, the illustrated terrain choices, the project's one active tileset -- and the storage arithmetic reconciled before anything is created
* `27-capacity-refusal.png` — the same dialog refusing 61x128 BEFORE the map exists: it fits the 8,192-byte bank and exceeds the 8,000-byte PER-MAP budget, and the guidance says which constraint failed and by how much
* `28-new-project.png` — NEW PROJECT: its own workspace, its own starter artwork, and its first map created in the same act -- with nothing inherited, no characters, and no starting position
* `29-design-quiet.png` — DESIGN MODE: four squares of water over the start and three characters, and the whole report is one collapsed line -- "gameplay issues to review · Project can be saved". No alert, no expanded list, no misleading failed-save chip
* `30-playable-readiness.png` — PLAYABLE MODE: the same project, every finding in full, with severity, what it costs, what to do, Show on map, Learn more and the technical checks underneath
* `31-player-start.png` — SET STARTING POSITION: the square under the pointer is named and judged before the click, the marker is a green ring, and the panel says plainly what happens when there is none
* `32-connections.png` — CONNECTIONS: what leaves this map and what arrives at it -- inbound found by scanning every other map, because a transition lives on the map it leaves. Each end names its square and its terrain, and the map's own starting position is kept distinct from a door's arrival
* `33-door-link.png` — LINKING A DOOR: both ends previewed before anything is made -- the way out, the way back, the terrain at each end, and a note that the engine's arrival suppression already handles arriving on the return door. Studio makes both ends as ONE transaction, so one undo takes the pair
* `34-planning.png` — PLANNING WHAT THE ENGINE CANNOT RUN: a chest, with the exact engine dependency in the way -- a record type AND a persistence surface, because without one a chest is a sprite that does nothing twice. Kept with the project, never exported, and counted at export rather than dropped
* `35-character-fields.png` — THE FIELDS THE RUNTIME ACTUALLY READS: facing, behaviour, appearance, solidity and an interaction id, each with what the engine does with it -- including that appearance has one legal value because the engine compiles one sprite set, and that pressing A publishes the id and displays NO TEXT, because this engine has no dialogue interpreter
* `36-playtest.png` — WALKING THE LIVE PROJECT, with no engine, no ROM and no emulator: the frame says STUDIO PREVIEW the whole time, the panel says which budgets are NOT enforced here and that the export remains the authority, and the traversal figures state their own assumptions. Nothing was saved or exported to get here
* `37-playtest-overlay.png` — WHY THE PLAYER CANNOT GET THROUGH: collision drawn over the live map with a legend -- walkable, solid, water, doors, characters, and one symbol and colour for each kind of planning marker. The inspector names the square ahead and the reason it is blocked; the legend cannot intercept a key or a click
* `38-playtest-draft.png` — THE DRAFT, SHOWN AS A DRAFT: the player walked through an UNSAVED door into an interior and spoke to the resident the interaction id resolves to. The line is exactly what was typed, paginated, and labelled DRAFT every time -- because this engine has no dialogue system and a preview that looked like gameplay would be a lie
* `39-proposal-brief.png` — WHAT WILL LEAVE STUDIO, BEFORE IT LEAVES: the prompt and the whole brief, on screen to read first. It carries the map, its size, the coordinate convention, the selected region, the terrain in it, the squares that must not be touched -- and no file path, no folder, no account and no other map. Studio sends nothing: copying or downloading it is something the designer does by hand
* `40-proposal-review.png` — THE PROPOSAL, DRAWN IN PLACE: the map as it would be, at the same zoom and scroll position, with every changed square outlined and the authorized region dashed. One card per operation, each with a tick -- and the project's own validation run over the proposed map, telling NEW problems apart from the ones that were already there. Nothing has been written
* `41-proposal-rejected.png` — REJECTING ONE THING RE-PLANS THE WHOLE PROPOSAL from the map as it is now, so the automatic shaping that cottage caused goes with it. The path that led to its door is HELD BACK as orphaned rather than applied or silently dropped -- its reason for existing is gone, and the designer decides. A building is one unit: the smallest thing that can be rejected is the whole cottage, and the panel says so
