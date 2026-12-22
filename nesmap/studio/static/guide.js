/* The Studio guide. Content only -- no behaviour, no network, no dependency.
 *
 * WHY IT IS DATA AND NOT PROSE IN THE PAGE. Three things need the same words:
 * the side panel, the search index, and the "Learn more" link on a diagnostic.
 * Keeping them as one structure means a topic cannot be reachable from a
 * diagnostic and missing from search, and the search index is built at load
 * from the text itself rather than maintained by hand beside it.
 *
 * EVERY TOPIC DESCRIBES WHAT THIS BUILD ACTUALLY DOES. A guide that documents
 * an intention is worse than no guide: it sends a first-time designer looking
 * for a control that is not there. Where something is deferred to a later
 * milestone it says so.
 *
 * `keys` carries the words a designer might search for that the body does not
 * contain -- everyday synonyms, and the exact diagnostic codes, so searching
 * ROUTE_START_BLOCKED or "can't start" both land on the route page.
 */
'use strict';

const GUIDE = [

/* ------------------------------------------------------- first contact -- */
{
  id: 'start',
  title: 'Start here — Watermill Village in ten minutes',
  keys: ['intro', 'introduction', 'tutorial', 'walkthrough', 'first', 'begin',
         'getting started', 'new', 'help'],
  body: [
    {h: 'What you are looking at'},
    {p: 'The middle is the map: Watermill Village, a river running down the ' +
        'centre with a bridge across it and the mill on the east bank. The ' +
        'left strip is your brush and the terrain you can paint with. The ' +
        'right strip is the inspector, the cartridge budget, and anything ' +
        'Studio thinks is wrong.'},
    {p: 'Nothing you do here touches the game, the engine, or the project\'s ' +
        'test data. You are editing your own copy.'},

    {h: 'Six things to try, in order'},
    {steps: [
      'Click <b>\'#\' path</b> in the brush list, then drag across the grass. ' +
      'That is one change — <b>Undo</b> takes the whole drag back.',
      'Press <b>3</b> for Fill and click once on the path. It floods from ' +
      'the square you clicked and stops at the bridge. Undo.',
      'Change <b>Period</b> to 2. The village is older. Your edit is not ' +
      'here, because this is a different map of the same place. Go back to ' +
      'Period 1 and it is still waiting.',
      'Click <b>Artwork…</b>, pick the <b>bank_dry</b> tile, and drag on the ' +
      'big grid. You are painting the riverbank in every period that shares ' +
      'it — the panel tells you which. Close the dialog.',
      'Press <b>7</b> for <b>Terrain</b>, pick <b>River</b>, and drag a bend ' +
      'through the grass north of the path. The banks appear by themselves.',
      'Press <b>8</b> for <b>Building</b> and drag out a cottage. The ghost ' +
      'shows its door and the square a player would stand on.',
      'Pick <b>\'Z\' stone_wall</b> with the pencil and paint over the four ' +
      'bridge squares. Press <b>Save project</b> (Ctrl+S). It <i>saves</i> — ' +
      'unfinished work is still work. Now press <b>Export playable…</b>. ' +
      'That is refused, and it tells you why: the far bank cannot be ' +
      'reached. The last playable export is exactly where it was.',
      'Press <b>Reopen</b> to throw that away, then paint something harmless ' +
      'and export again. The chip reads SAVED.'
    ]},

    {h: 'The one habit worth having'},
    {p: 'Read the <b>Issues</b> list on the right before you save. Each entry ' +
        'says what is wrong, what it costs, and what to do. <b>Show on map</b> ' +
        'takes you to the square. You do not have to understand the engine to ' +
        'fix most of them.'}
  ]
},

/* ------------------------------------------------------------- the tools -- */
{
  id: 'pencil',
  title: 'Pencil',
  tool: 'pencil',
  keys: ['paint', 'draw', 'brush', 'stroke', 'drag', '1'],
  body: [
    {purpose: 'Paints the brush terrain onto every square you drag across.'},
    {steps: [
      'Click a terrain in the brush list on the left.',
      'Press and drag across the map. Squares change as you cross them.',
      'Release.'
    ]},
    {example: 'To widen the path: click <b>\'#\' path</b>, then drag along ' +
              'the row just above the existing path.'},
    {undo: 'The whole drag is one change. <b>Ctrl+Z</b> takes all of it back ' +
           '— not one square at a time.'},
    {p: 'Right-click any square to pick up the terrain under it without ' +
        'changing anything.'}
  ]
},
{
  id: 'rectangle',
  title: 'Rectangle',
  tool: 'rectangle',
  keys: ['rect', 'box', 'block', 'fill area', '2'],
  body: [
    {purpose: 'Fills a solid box between two corners with the brush terrain.'},
    {steps: [
      'Choose a brush.',
      'Press at one corner and drag to the opposite one. An outline follows ' +
      'the cursor; nothing has changed yet.',
      'Release to fill the box.'
    ]},
    {example: 'To clear a courtyard: pick <b>\'S\' stone</b> and drag a box ' +
              'across the area.'},
    {undo: 'One change for the whole box. <b>Ctrl+Z</b>. To abandon it before ' +
           'releasing, drag back to the starting square.'}
  ]
},
{
  id: 'fill',
  title: 'Fill',
  tool: 'fill',
  keys: ['flood', 'bucket', 'paint can', 'four-connected', 'connected', '3'],
  body: [
    {purpose: 'Replaces a connected run of identical squares, starting from ' +
              'the one you click.'},
    {steps: [
      'Choose a brush.',
      'Click a square. Studio looks at what is there, then spreads outwards ' +
      'across every touching square holding the same thing.',
      'That is it — one click.'
    ]},
    {h: 'Four-connected, and seeded where you clicked'},
    {p: 'It spreads <b>up, down, left and right only</b> — never diagonally. ' +
        'Two areas that touch at a corner are two areas, and filling one ' +
        'leaves the other alone.'},
    {p: 'It starts at <b>the square you clicked</b>, not at the top-left of ' +
        'the map. Click the eastern path and only the eastern path changes; ' +
        'the bridge is different terrain, so the flood stops there.'},
    {example: 'Click the path west of the river with <b>\',\' grass_tuft</b> ' +
              'selected: the thirteen path squares west of the bridge become ' +
              'tufted grass, and the seven east of it do not.'},
    {undo: 'One change however many squares it covered. <b>Ctrl+Z</b>.'}
  ]
},
{
  id: 'pick',
  title: 'Pick',
  tool: 'eyedropper',
  keys: ['eyedropper', 'dropper', 'sample', 'copy terrain', '4'],
  body: [
    {purpose: 'Takes the terrain under the cursor and makes it your brush.'},
    {steps: ['Press <b>4</b>, then click any square.'],
    },
    {example: 'You are not sure which green is which: click the grass next to ' +
              'the mill and the brush panel names it.'},
    {undo: 'Nothing to undo — it changes the brush, not the map. ' +
           '<b>Right-click</b> with any tool does the same thing.'}
  ]
},
{
  id: 'select',
  title: 'Select, copy and paste',
  tool: 'select',
  keys: ['selection', 'copy', 'paste', 'clipboard', 'duplicate', 'region',
         'area', '5', 'ctrl+c', 'ctrl+v'],
  body: [
    {purpose: 'Marks a rectangle so you can copy it and stamp it elsewhere.'},
    {steps: [
      'Press <b>5</b> and drag a box. A dashed outline marks it.',
      '<b>Ctrl+C</b> copies it.',
      '<b>Ctrl+V</b> starts a paste. An outline follows the cursor — nothing ' +
      'has been written yet.',
      'Click to place it.'
    ]},
    {example: 'Copy the mill roof (the five squares across its top) and stamp ' +
              'it over a second building.'},
    {undo: '<b>Escape</b> cancels a paste or a selection before it lands. ' +
           'Once placed, <b>Ctrl+Z</b> takes the whole paste back.'},
    {p: 'A paste that hangs over the edge is trimmed to fit, and Studio says ' +
        'how many squares it trimmed. The map never grows.'}
  ]
},
{
  id: 'screen',
  title: 'Screen — the first screen the player sees',
  tool: 'screen',
  keys: ['viewport', 'init_view', 'camera', 'first screen', 'shift', 'dashed',
         'move screen', 'starting view', '6',
         'INIT_VIEW', 'INIT_VIEW_ODD', 'INIT_VIEW_OUTSIDE', 'BELOW_VIEWPORT'],
  body: [
    {purpose: 'Moves the dashed box — the 16×15 squares the player sees when ' +
              'the map opens.'},
    {steps: [
      'Press <b>6</b>. The <b>NES screen</b> overlay turns on by itself.',
      'Drag from <b>anywhere inside</b> the dashed box. The proposed position ' +
      'appears as a solid amber box, labelled with where it would land.',
      'Release. The status line confirms the move.'
    ]},
    {example: 'The village opens looking at the west bank. Press <b>6</b> and ' +
              'drag the box six squares right: the label reads <b>NES screen ' +
              '(6, 2)</b> as you drag, and the player now opens looking at the ' +
              'bridge.'},
    {undo: '<b>Ctrl+Z</b> — it is one change like any other. A drag that ends ' +
           'where it started, or that is already hard against the edge of the ' +
           'map, changes nothing and says so.'},
    {h: 'The shortcut, with any tool'},
    {p: '<b>Shift+drag</b> inside the box does the same thing without changing ' +
        'tool. The cursor becomes a move cursor wherever a grab would work, so ' +
        'you can see it will catch before you press.'},
    {h: 'Why the shortcut needs Shift'},
    {p: 'The box covers a third of this map. Without a modifier, every brush ' +
        'stroke that merely crossed it would move the screen instead of ' +
        'painting. The <b>Screen</b> tool needs no modifier precisely because ' +
        'choosing it says that is what you meant.'},
    {h: 'Why it snaps to even squares'},
    {p: 'The NES anchors its colour grid to pairs of squares. An odd starting ' +
        'square shifts every colour by half a square, so Studio rounds to the ' +
        'nearest even one and the checker refuses an odd one anyway. The ' +
        'practical effect: <b>the screen moves in twos</b>. Drag one square ' +
        'and it moves two; there is no one-square position to land on. The ' +
        'amber label always shows the square it will actually land on.'}
  ]
},

/* -------------------------------------------------------------- concepts -- */
{
  id: 'terrain',
  title: 'Terrain — rules that shape what you paint',
  tool: 'terrain',
  keys: ['automation', 'auto', 'autotile', 'river', 'road', 'path', 'forest',
         'fence', 'bank', 'rule', 'rules', 'brush', 'variation', 'tuft', '7',
         'shape', 'edges', 'joins', 'junction', 'bend'],
  body: [
    {purpose: 'Paints a whole kind of terrain and shapes the cells around it ' +
              'so the edges, bends, junctions and ends look right.'},
    {steps: [
      'Press <b>7</b>, then pick a brush — <b>River</b>, <b>Dirt road</b>, ' +
      '<b>Stone path</b>, <b>Forest</b>, <b>Fence</b> or ' +
      '<b>Grass variation</b>.',
      'Drag on the map. A preview appears: <b>green</b> outlines the cells ' +
      'you drew, <b>amber</b> the ones the rule reached on its own.',
      'Release to apply, or press <b>Escape</b> to cancel it.'
    ]},
    {example: 'Pick <b>River</b> and drag a bend through the grass. The water ' +
              'goes where you dragged; the land either side grows a sandy ' +
              'bank on exactly the corners the water reaches, including ' +
              'diagonally.'},
    {undo: '<b>Ctrl+Z</b> — the stroke and everything the rule did with it are ' +
           'one change. <b>Escape</b> cancels before it is applied.'},

    {h: 'The first time: adding the map tiles'},
    {p: 'A brush is built from 16×16 map tiles for every shape it needs. If ' +
        'your project does not have them, Studio says so and offers to add ' +
        'them, <b>showing the cost first</b>. They are assembled from 8×8 ' +
        'artwork you already have, so they cost map-tile slots and <b>no ' +
        'graphics memory at all</b>. Nothing is ever added without asking.'},

    {h: 'Which neighbours matter'},
    {p: 'A <b>road</b>, a <b>fence</b> and a <b>forest</b> shape themselves ' +
        'from their four <b>orthogonal</b> neighbours — up, down, left, ' +
        'right. Two cells touching only at a corner are two separate runs, ' +
        'which is what you want: a road does not connect diagonally.'},
    {p: 'A <b>river</b> works the other way round. The water stays water and ' +
        'the <b>land around it</b> shapes itself, from all <b>eight</b> ' +
        'neighbours, because a corner of a cell can touch water diagonally ' +
        'and the shoreline has to show it.'},
    {p: 'The edge of the map counts as whatever the brush declares. A road ' +
        'running off the edge grows no end cap; a river gets its bank drawn ' +
        'against the border. The Terrain panel on the right says which, for ' +
        'the brush you have picked.'},

    {h: 'Which rule wins where two meet'},
    {p: 'Each brush has a rank. Where two would claim a cell the higher one ' +
        'wins, and the lower one treats it as foreign — so a road keeps its ' +
        'way through a forest, and painting forest across a road <b>leaves ' +
        'the road</b> and tells you which outranks which. Erase the road ' +
        'first if you really want trees there.'},
    {p: 'Some cells are <b>protected</b> by every brush: a bridge, a door. ' +
        'Widen a river across a bridge and the bridge survives. That is how ' +
        'an intentional crossing or ford stays put.'},

    {h: 'Erasing, and repairing what is left'},
    {p: 'Switch the second menu to <b>erase</b>. Taking a cell out of the ' +
        'middle of a road leaves the two remaining ends capped rather than ' +
        'dangling, and removing a river segment lets the bank beside it go ' +
        'back to plain ground.'},

    {h: 'Decoration that stays put'},
    {p: '<b>Grass variation</b> scatters tufts. The choice for a cell is ' +
        'worked out from the map name and the cell itself, so <b>the same ' +
        'cell always gets the same one</b> — it survives a reload, an ' +
        'unrelated edit and an undo. Switch to <b>reroll</b> and drag over a ' +
        'patch to ask for different ones; only that patch changes.'},
    {p: 'A variation can never change walkability: every alternative is ' +
        'declared with the same collision class and terrain as what it ' +
        'replaces.'},

    {h: 'When a shape has no artwork'},
    {p: 'If a rule wants a shape your project has no map tile for, Studio ' +
        'marks the affected squares with a <b>?</b>, leaves them as they ' +
        'were, and says how many. It does not invent one and it never ' +
        'changes a collision class to make missing art fit.'}
  ]
},
{
  id: 'pins',
  title: 'Pinning a cell you edited by hand',
  keys: ['pin', 'pinned', 'lock', 'keep', 'protect', 'hand edit', 'manual',
         'p'],
  body: [
    {purpose: 'Fixes one cell so no terrain rule will ever change it.'},
    {steps: [
      'Paint the cell however you like with the ordinary <b>pencil</b>.',
      'Hover it and press <b>P</b>. A magenta cross appears over it.',
      'Press <b>P</b> again to release it.'
    ]},
    {example: 'You hand-place a stone slab where the bank meets the path. ' +
              'Pin it, then keep painting river nearby: the slab stays, and ' +
              'everything around it still shapes itself normally.'},
    {undo: 'Pinning and releasing are each one change, so <b>Ctrl+Z</b> takes ' +
           'them back. A pin never changes a cell — it only stops something ' +
           'else from changing one.'},
    {p: 'Pins are kept with the map and <b>survive a save and a reopen</b>. ' +
        'Painting a pinned cell with a terrain brush is refused and says ' +
        'which cell and why, rather than being quietly ignored.'}
  ]
},
{
  id: 'buildings',
  title: 'Buildings — cottage, workshop and mill',
  tool: 'building',
  keys: ['building', 'cottage', 'workshop', 'watermill', 'mill', 'house',
         'roof', 'door', 'window', 'footprint', 'preset', '8', 'resize'],
  body: [
    {purpose: 'Drags out a whole building — roof, walls, windows and a door — ' +
              'in one go.'},
    {steps: [
      'Press <b>8</b> and choose a preset and a door side.',
      'Press where the top-left corner should go and <b>drag out the ' +
      'footprint</b>. A ghost shows the roof, walls, windows, the door, and ' +
      'a dashed square for where a player would stand to use it.',
      'Release to place it.'
    ]},
    {example: 'Drag a <b>Cottage</b> from 3×3 up to 10×8 — it stops growing ' +
              'at its limit rather than being refused afterwards. A ' +
              '<b>Workshop</b> starts at 5×4 and has a deeper roof; the ' +
              '<b>Watermill</b> is a fixed 5×4, because a stretched mill ' +
              'stops reading as a mill.'},
    {undo: '<b>Ctrl+Z</b> — one building is one change. <b>Escape</b> cancels ' +
           'the preview.'},

    {h: 'The door is scenery'},
    {p: 'A painted door is a <b>picture of a door</b>. It leads nowhere until ' +
        'somebody links it to a real transition, and Studio says so every ' +
        'time rather than letting you assume otherwise. Nothing is created ' +
        'for it: no destination, no character, no event.'},
    {p: 'The door may sit anywhere along its side <b>except a corner</b>, ' +
        'because a corner is where two walls meet and cannot hold one.'},

    {h: 'The approach'},
    {p: 'The dashed square in front of the door is where a player has to ' +
        'stand. If it is not walkable — a wall, water, or the building ' +
        'itself when the door faces into it — Studio flags it before you ' +
        'release.'},

    {h: 'Whole, or not at all'},
    {p: 'A building that does not fit on the map is <b>refused</b>, not ' +
        'cropped: a cropped building is one with a wall missing. A footprint ' +
        'over a starting position, a character, an arrival square, an exit or ' +
        'a landmark is <b>reported but allowed</b> — that is your call, not ' +
        'the tool\'s — and nothing underneath is erased from the map\'s own ' +
        'records.'}
  ]
},
{
  id: 'stamps',
  title: 'Stamps — save a selection and reuse it',
  tool: 'stamp',
  keys: ['stamp', 'stamps', 'template', 'library', 'reuse', 'copy', 'paste',
         'transparent', '9', 'duplicate', 'rename'],
  body: [
    {purpose: 'Turns any rectangle you have drawn into a named piece you can ' +
              'place again, in this session or a year from now.'},
    {steps: [
      'Press <b>5</b> and drag a box around what you want to keep.',
      'In the <b>Stamps</b> panel press <b>Save selection as a stamp…</b> ' +
      'and name it. Studio asks whether grass should be transparent.',
      'Press <b>9</b>, pick it from the menu, and click to place it.'
    ]},
    {example: 'Select the mill and its surroundings, save it as ' +
              '<b>mill_block</b> with grass transparent, and stamp it ' +
              'elsewhere — the grass you drew stays, and only the solid parts ' +
              'of the stamp land on top.'},
    {undo: '<b>Ctrl+Z</b> — one placement is one change. <b>Escape</b> ' +
           'cancels the preview.'},

    {h: 'The library outlives the session'},
    {p: 'Stamps are kept with the project and come back after a restart. ' +
        'They are editor-only: the game never reads them.'},
    {p: '<b>Deleting a stamp cannot disturb a copy you already placed.</b> A ' +
        'placed copy is ordinary cells — there is no link back from the map ' +
        'to the library, deliberately.'},

    {h: 'When a stamp cannot be placed'},
    {p: 'A stamp that would hang over the edge is refused whole, like a ' +
        'building. One that uses artwork this project does not have is ' +
        'refused with the names of the missing map tiles and what to do about ' +
        'it. One made from a different tileset is refused rather than placed ' +
        'on a guess, because the same name can mean different artwork in two ' +
        'projects.'}
  ]
},
{
  id: 'characters',
  title: 'Characters — moving Carter',
  tool: 'npc',
  keys: ['npc', 'npcs', 'character', 'characters', 'carter', 'move', 'place',
         'remove', 'delete', 'facing', 'behaviour', 'behavior', 'interact',
         'lock', 'hide', 'layer', '0', 'scanline',
         'NPC_IN_TERRAIN', 'NPC_STACKED', 'NPC_OUTSIDE'],
  body: [
    {purpose: 'Selects, moves, adds and removes the characters standing on ' +
              'the map.'},
    {steps: [
      'Press <b>0</b>, or click a character in the <b>Characters</b> panel.',
      'Click a square to move the selected one. The square you are over is ' +
      'checked before you click.',
      '<b>Delete</b> removes the selected one — after its references are ' +
      'checked.'
    ]},
    {example: 'Build a cottage over Carter, finish the street, save the ' +
              'project and come back tomorrow. Press <b>0</b>, click Carter, ' +
              'click a square of grass outside the wall. He moves; everything ' +
              'else about him stays exactly as it was.'},
    {undo: '<b>Ctrl+Z</b> — each completed action is one step: a move, an ' +
           'add, a field change, a removal.'},

    {h: 'What is preserved'},
    {p: 'Moving a character changes <b>its position and nothing else</b>. Its ' +
        'facing, behaviour, interaction id, flags, its place in the order and ' +
        'any field this build does not understand all survive untouched — and ' +
        'the panel lists those unknown fields rather than hiding them.'},

    {h: 'What is refused, and why'},
    {steps: [
      '<b>Standing on another character</b> — refused. Two on one square ' +
      'means only one is visible, so nobody is evicted to make room.',
      '<b>Over the engine\'s budget</b> — refused. This engine draws a fixed ' +
      'number of characters per scanline and keeps a fixed number active per ' +
      'map; the Characters panel shows both.',
      '<b>Off the map</b> — refused.'
    ]},
    {p: '<b>Blocked terrain is a warning, not a refusal.</b> You may park a ' +
        'character on a wall and fix the ground later: the project still ' +
        'saves, and the export is what refuses until it is sorted.'},

    {h: 'Removing one'},
    {p: 'Before anything is removed, Studio works out what depends on it — ' +
        'including <b>by position</b>. Removing a character shifts every later ' +
        'one down an index, and anything that refers to a character by ' +
        'position would then refer to the wrong one, so the shift is named ' +
        'and confirmed rather than assumed harmless.'},
    {p: 'A character carrying a field this build does not understand is ' +
        '<b>refused for removal</b>, because that field may be a reference and ' +
        'integrity cannot be established. It can still be moved.'},

    {h: 'Hiding and locking'},
    {p: 'Clear <b>show</b> to hide the layer. <b>A hidden character is still ' +
        'in the project</b>, still in the saved file and still checked when ' +
        'you export — hiding changes the picture, not the data.'},
    {p: 'Tick <b>lock</b> to stop character edits while still painting the ' +
        'scenery beneath them. A character lock is <b>not</b> a terrain pin: ' +
        'they are separate safeguards and neither does the other\'s job.'},

    {h: 'Not in this build'},
    {p: 'Dialogue, behaviour scripting, events and linking a door to a ' +
        'transition are all later work. This build moves characters and edits ' +
        'their facing, behaviour and interaction id.'}
  ]
},
{
  id: 'collision',
  title: 'Walkable, solid and water',
  keys: ['collision', 'blocked', 'solid', 'passable', 'walk', 'stuck',
         'BLOCKED_SPAWN', 'NPC_IN_TERRAIN', 'NPC_OUTSIDE', 'NPC_STACKED',
         'SPAWN_MISSING', 'SPAWN_OUTSIDE', 'TRANSITION_ENTER_BLOCKED',
         'starting position', 'spawn'],
  body: [
    {p: 'Every map tile is <b>walkable</b>, <b>solid</b> or <b>water</b>. ' +
        'The player can only stand on walkable ones. Water is not walkable ' +
        'either, even though it is not solid.'},
    {h: 'Seeing it'},
    {p: 'Turn on the <b>collision</b> overlay. Solid squares get a red wash, ' +
        'water a blue one, and walkable squares are left plain so you can ' +
        'still judge the artwork underneath.'},
    {h: 'The starting position'},
    {p: 'Every map has one square where the player appears. Turn on the ' +
        '<b>spawn</b> overlay to see it, marked <b>S</b>. If you paint ' +
        'something solid over it the player would materialise inside a wall, ' +
        'and the save is refused.'},
    {h: 'Characters'},
    {p: 'Characters stand on squares too. Paint something solid under one and ' +
        'the save is refused. Studio will <b>not</b> move a character for ' +
        'you; it tells you and leaves the decision alone.'},
    {p: 'Studio warns you <i>while you are painting</i> if the stroke you are ' +
        'about to make would block the starting position, a character, or a ' +
        'square another map arrives at.'}
  ]
},
{
  id: 'routes',
  title: 'Required paths',
  keys: ['route', 'routes', 'reachable', 'unreachable', 'path', 'walk to',
         'ROUTE_UNREACHABLE', 'ROUTE_START_BLOCKED', 'ROUTE_OPTIONAL',
         'GATE_OPEN', 'ROUTE_DECLARATION', 'gated', 'optional', 'required'],
  body: [
    {p: 'A map can declare that certain squares <b>must</b> be walkable from ' +
        'certain starts — the mill door from the player\'s starting ' +
        'position, for instance. Studio checks every one of them, and a ' +
        'broken required path refuses the save.'},
    {h: 'The three kinds'},
    {steps: [
      '<b>Required</b> — must be walkable. A failure stops the save.',
      '<b>Optional</b> — reported either way, never a failure.',
      '<b>Gated</b> — must <i>not</i> be walkable yet, because something in ' +
      'the story opens it later. Studio warns if it has come open by accident.'
    ]},
    {h: 'Seeing them'},
    {p: 'Turn on the <b>routes</b> overlay. Each declared path is drawn as a ' +
        'dashed line along the shortest walk, green if it works and red if a ' +
        'required one does not.'},
    {h: 'What the check can and cannot promise'},
    {p: 'It looks at <b>terrain only</b>. A solid character standing in a ' +
        'one-square gap can block a path in play, and this check will not see ' +
        'it. Use the NPC overlay alongside it.'},
    {h: 'Two different failures'},
    {p: 'If the <b>destination itself</b> is not walkable, paint that square. ' +
        'If the destination is fine but something <b>in between</b> is in the ' +
        'way, turn on collision and find the obstruction. Studio says which ' +
        'of the two it found.'}
  ]
},
{
  id: 'periods',
  title: 'Periods and landmarks',
  keys: ['period', 'periods', 'era', 'time', 'landmark', 'landmarks',
         'LANDMARK_INCOMPLETE', 'LANDMARK_TERRAIN_DRIFT', 'LANDMARK_OUTSIDE',
         'compare', 'same place'],
  body: [
    {p: 'Watermill Village exists three times: the same place at three points ' +
        'in the story. They are three separate maps. Painting in one does ' +
        '<b>not</b> change the others.'},
    {h: 'Switching'},
    {p: 'Use the <b>Period</b> list. Your unsaved edits stay exactly where ' +
        'they are — a dot appears beside every map that has some, and one ' +
        '<b>Save</b> writes all of them.'},
    {h: 'Landmarks'},
    {p: 'A landmark is a <b>name for a square</b>, so the three periods can ' +
        'be compared square for square — <i>bridge west</i>, <i>mill ' +
        'door</i>. It is not a copy of what is there: a period may move one, ' +
        'and Studio reports the difference rather than quietly syncing it.'},
    {p: 'Turn on the <b>landmarks</b> overlay to see them. Two warnings you ' +
        'may meet are a landmark that is walkable in some periods and not in ' +
        'others, and one declared in only some periods. Both can be ' +
        'deliberate, so both are warnings and neither stops a save.'}
  ]
},
{
  id: 'artwork',
  title: 'Tiles, map tiles and colours',
  keys: ['art', 'artwork', 'pixel', 'pixels', 'tile', 'tiles', 'metatile',
         'palette', 'colour', 'color', 'backdrop', 'draw',
         'INVALID_METATILE', 'METATILE_QUADRANTS', 'METATILE_PALETTE',
         'METATILE_DANGLING_TILE', 'PALETTE_COLOUR', 'UNIVERSAL_COLOUR',
         'TILE_NOT_DRAWN', 'TILE_DRAWN_NOT_LISTED', 'quadrant'],
  body: [
    {p: 'Press <b>Artwork…</b> in the toolbar.'},
    {h: 'Two sizes'},
    {p: 'A <b>tile</b> is 8×8 pixels — the smallest picture the NES has. A ' +
        '<b>map tile</b> is 16×16, assembled from four tiles in a square, ' +
        'and that is what one square of the map holds.'},
    {h: 'Painting pixels'},
    {steps: [
      'Choose a tile from the list.',
      'Click a colour swatch, then drag on the big grid.',
      'The whole drag is one change.'
    ]},
    {p: 'The <b>native scale</b> panel underneath shows the tile at the size ' +
        'it will really be on a television, repeated. That is the size worth ' +
        'judging; the big grid is for aiming.'},
    {h: 'Only four colours'},
    {p: 'A map tile uses one set of four colours. The <b>first colour of ' +
        'every set is shared</b> across all four sets — the NES has one ' +
        'backdrop colour and that is it. Change it and all four change ' +
        'together. Studio says so and makes it one change rather than four.'},
    {h: 'Building a map tile'},
    {p: 'Choose its four quadrants, its colour set, whether it is walkable, ' +
        'and its terrain. The preview beside it shows the result, and ' +
        '<b>On the map</b> shows it in place among its neighbours.'}
  ]
},
{
  id: 'sharing',
  title: 'Shared artwork, and changing one period only',
  keys: ['share', 'shared', 'local copy', 'variant', 'project-wide', 'global',
         'who uses this', 'LEGEND_REVARIANTED', 'weathered'],
  body: [
    {p: 'Artwork is <b>shared</b>. The riverbank tile is the same tile in all ' +
        'three periods, so painting it changes all three. That is usually ' +
        'what you want, and it is why it is the default.'},
    {h: 'Know before you paint'},
    {p: '<b>Who shares this</b> in the artwork dialog lists, for the selected ' +
        'tile, how many squares use it and in which periods. Read it first.'},
    {h: 'When you want one period to differ'},
    {steps: [
      'In <b>Change one period only</b>, tick the periods that should get ' +
      'their own copy.',
      'Press <b>Preview</b>. It names the new tile and what it costs in ' +
      'tiles and map tiles.',
      'Press <b>Make local copy</b>.'
    ]},
    {example: 'Tick Period 3, suffix <b>_weathered</b>: Period 3 gets ' +
              '<b>bank_dry_weathered</b> to itself, Periods 1 and 2 keep the ' +
              'original untouched, and Studio names which.'},
    {undo: '<b>Ctrl+Z</b> — the whole local copy is one change.'},
    {p: 'Artwork reached through a shortcut from <i>another project</i> is a ' +
        'different matter: Studio copies it into yours rather than writing ' +
        'through, because a write into another project could not be safely ' +
        'recovered if it were interrupted.'}
  ]
},
{
  id: 'capacity',
  title: 'What fits on the cartridge',
  keys: ['capacity', 'budget', 'bytes', 'space', 'full', 'overflow', 'limit',
         'TILE_CAPACITY', 'METATILE_CAPACITY', 'BANK_OVERFLOW',
         'OVERSIZED_MAP', 'ABOVE_ENGINE_LIMIT', 'TRANSITION_COUNT',
         'graphics memory', 'map storage', 'RESMAP', 'CHR'],
  body: [
    {p: 'The <b>Capacity</b> panel is the real cartridge, not an estimate. ' +
        'The numbers come from the engine\'s own limits, and a save that ' +
        'exceeds them is refused.'},
    {h: 'Three separate budgets'},
    {steps: [
      '<b>Graphics memory</b> — the 8×8 tiles. The hardware holds 256, but ' +
      'the game\'s font takes everything from 128 up, so 128 is the real ' +
      'ceiling.',
      '<b>Map tiles</b> — up to 256, because a square stores one byte.',
      '<b>Map storage</b> — every map in the project shares one 8,192-byte ' +
      'bank. The panel shows what each map costs.'
    ]},
    {p: 'They are separate. Running out of graphics memory says nothing about ' +
        'map storage, which is why they are listed apart rather than as one ' +
        'number.'},
    {h: 'If something will not fit'},
    {p: 'Share artwork between map tiles instead of duplicating it, remove ' +
        'map tiles nothing uses, or make a map smaller. A capacity problem ' +
        'has no single square to show you, so Studio offers the Capacity ' +
        'panel instead of a location.'}
  ]
},
{
  id: 'doorways',
  title: 'Doorways between maps',
  keys: ['transition', 'transitions', 'exit', 'entrance', 'door', 'doorway',
         'MISSING_DESTINATION', 'TRANSITION_AT', 'TRANSITION_ENTER',
         'TRANSITION_DUPLICATE', 'TRANSITION_FACING',
         'TRANSITION_UNREACHABLE_TRIGGER', 'TRANSITION_AT_OUTSIDE',
         'TRANSITION_ENTER_OUTSIDE'],
  body: [
    {p: 'A doorway is a square that sends the player to another map, and a ' +
        'square on that map where they arrive. Turn on the <b>exits</b> and ' +
        '<b>entrances</b> overlays to see both ends.'},
    {p: 'Studio checks that the trigger can be walked to and that the arrival ' +
        'square is walkable. Either failing refuses the save, and painting ' +
        'the square usually fixes it.'},
    {p: 'Doorways themselves — where they are and where they lead — cannot be ' +
        'edited from Studio in this build. Painting around them can.'}
  ]
},
{
  id: 'modes',
  title: 'Design Mode and Playable Mode',
  keys: ['mode', 'modes', 'design', 'playable', 'readiness', 'review',
         'unfinished', 'switch'],
  body: [
    {purpose: 'Two ways of looking at the same project: one for building, one ' +
              'for finding out what still has to be true.'},
    {h: 'Design Mode — the default'},
    {p: 'Build freely. A cottage may go over a character, a road may run ' +
        'through an unfinished junction, and a stamp may land on anything. ' +
        'Nothing is skipped, nothing is cropped, and there is no dialog in ' +
        'the middle of a gesture.'},
    {p: 'When a gesture leaves something to sort out, a <b>quiet notice</b> ' +
        'appears at the bottom of the map — for example <i>"1 character needs ' +
        'repositioning. Carter is standing inside the cottage."</i> — with ' +
        '<b>Move Carter</b> and <b>Review later</b>. It never interrupts and ' +
        'it never undoes what you did.'},
    {h: 'Playable Mode — the readiness review'},
    {p: 'The same project, with everything that stands between it and a ' +
        'playable export. Corrections can be made here too.'},
    {p: '<b>Switching modes changes no data and exports nothing.</b> It is a ' +
        'different view, not a different file.'},
    {steps: [
      'Press <b>Design</b> or <b>Playable</b> at the top left.',
      'In Playable Mode, read the Issues panel and fix what matters.',
      'Switch back and keep building.'
    ]},
    {undo: 'There is nothing to undo — switching is not an edit.'}
  ]
},
{
  id: 'projects',
  title: 'Projects, maps, saving and exporting — which is which',
  keys: ['project', 'new project', 'workspace', 'difference', 'what is a',
         'create', 'export', 'save', 'confused'],
  body: [
    {purpose: 'Four words that sound similar and mean different things.'},
    {h: 'A PROJECT is a workspace'},
    {p: 'Its own artwork, its own maps, its own stamps, its own export. ' +
        '<b>New Project…</b> makes one, with a copy of the starter artwork ' +
        'and the engine files a project needs — and <b>nothing else</b>. No ' +
        'maps, characters, doorways, landmarks, routes, pins or history come ' +
        'with it. Projects live in <code>projects/</code>.'},
    {h: 'A MAP is one place inside a project'},
    {p: '<b>+ New Map</b> adds a blank one to the project you have open. ' +
        'Every map in a project shares the project\'s single tileset, ' +
        'because the engine compiles exactly one.'},
    {h: 'SAVE PROJECT keeps your work'},
    {p: 'Ctrl+S. Unfinished, conflicted, with no starting position — it ' +
        'saves anyway, offline, with no compiler. This is the one you press ' +
        'at the end of an afternoon.'},
    {h: 'EXPORT PLAYABLE writes engine resources'},
    {p: 'It validates and compiles, and refuses if anything would not work. ' +
        'A refused export changes nothing: not your project, not the last ' +
        'good export. It does <b>not</b> build a ROM — that is a separate ' +
        'step in the engine\'s own Makefile.'},
    {undo: 'Creating a project or a map cannot be undone with Ctrl+Z; ' +
           'nothing is written until you save, so closing without saving ' +
           'leaves things as they were.'}
  ]
},
{
  id: 'doors',
  title: 'Doors — linking two maps',
  keys: ['door', 'doors', 'link', 'transition', 'connection', 'connect',
         'entrance', 'exit', 'interior', 'inside', 'house', 'one way',
         'paired', 'return'],
  tool: 'door',
  body: [
    {purpose: 'A door is one thing that lives on two maps at once.'},
    {h: 'Making one'},
    {steps: [
      'Press <b>D</b>, then click the square the door is <b>on</b>.',
      'Choose where it <b>goes</b>, and the square the player <b>arrives</b> '
      + 'on. <b>Pick on the map…</b> opens the destination so you can see '
      + 'what is actually there — typing coordinates for a map you cannot see '
      + 'is how an arrival ends up inside a wall.',
      'Leave <b>and a way back</b> ticked for a paired door. Studio makes '
      + 'both ends, and <b>one undo takes both back</b> — a pair made as two '
      + 'edits can be half undone, which leaves a room with no way out.',
    ]},
    {example: 'Clicking (10,16) in the village and arriving at (6,13) inside '
              + 'the house gives you a door and its return. Studio reads back '
              + '<i>out: (10,16) grass → (6,13) floor, facing down</i> and '
              + '<i>back:</i> the other way, before anything is made.'},
    {h: 'What the engine does, and why it matters'},
    {p: 'A door fires on the frame a step <b>completes</b> onto it. The engine '
        + 'suppresses <b>the arrival square, and only that square</b>, so the '
        + 'player arrives standing on the way back and nothing fires until '
        + 'they step off it. Holding a direction through a door is safe, and '
        + 'Studio tells you this is normal rather than warning about it. '
        + 'Any <i>other</i> door works at once — including one the player '
        + 'reaches with the very step that leaves the arrival square, which '
        + 'is why a return door placed <b>next to</b> the arrival square gets '
        + 'a warning.'},
    {h: 'One-way doors'},
    {p: 'Untick <b>and a way back</b>. Studio warns that nothing returns and '
        + '<b>will not invent a return link</b> — if the player is meant to be '
        + 'stuck, that is how you say so.'},
    {h: 'What is refused, and why'},
    {p: 'A destination that does not exist, a trigger or arrival square the '
        + 'player cannot stand on, a character standing on either, two doors '
        + 'on one square (the engine would take whichever it scanned first), '
        + 'and more than <b>16 doors</b> on one map. Every one of those is a '
        + 'build failure if it reaches the compiler.'},
    {h: 'Periods'},
    {p: 'A door carries <b>one</b> destination map. That is why the shared '
        + 'mill interior has three return doors, one per period: a '
        + 'destination cannot be "whichever period you came from". Studio '
        + 'shows the period of both ends and never picks one for you.'},
    {undo: '<b>Ctrl+Z</b> — a paired door is one step, both ends.'}
  ]
},
{
  id: 'planning',
  title: 'Chests, triggers and encounters — planned, not playable',
  keys: ['chest', 'treasure', 'searchable', 'search', 'trigger', 'encounter',
         'battle', 'object', 'event', 'plan', 'planning', 'marker',
         'not playable', 'unsupported'],
  tool: 'plan',
  body: [
    {purpose: 'Record gameplay this engine cannot run yet, without '
              + 'pretending it can.'},
    {h: 'What the engine actually has'},
    {p: 'Nothing for any of them. There is no chest record, no searchable '
        + 'object, no trigger other than a door, and no encounter area — '
        + 'battles start when <b>SELECT</b> is pressed, from the engine\'s own '
        + 'input handler. No opcode, no persistent flag storage, no reward '
        + 'table.'},
    {h: 'So what a marker is'},
    {p: 'A note with coordinates. Press <b>M</b> and click a square. It is '
        + 'kept with the project, it survives save and reopen, it is drawn '
        + '<b>dashed and hollow</b> because it is not there, and <b>it is '
        + 'never exported</b>. An export tells you what it left behind rather '
        + 'than dropping it quietly.'},
    {steps: [
      'Press <b>M</b>, click a square.',
      'Choose what it would be. Studio names the exact engine dependency that '
      + 'is in the way.',
      'Give it a label and any notes to yourself.',
    ]},
    {example: 'A chest at (5,16) called "Under the floorboards", with '
              + '<i>contents = a brass key</i>. Studio says what is missing: '
              + 'a record type, and somewhere to remember it was opened — '
              + 'without a save-state contract a chest is a sprite that does '
              + 'nothing twice.'},
    {h: 'Why not just build it anyway'},
    {p: 'Because a stub that looks like a chest and does nothing is worse '
        + 'than an honest note. Studio invents no runtime opcode, no '
        + 'persistent flag and no reward.'},
    {undo: 'Removing a marker is one step, from the panel.'}
  ]
},
{
  id: 'interaction',
  title: 'Talking to people — what actually happens',
  keys: ['dialogue', 'dialog', 'talk', 'speak', 'interact', 'interaction',
         'conversation', 'text', 'line', 'says', 'press a'],
  body: [
    {purpose: 'An interaction id is an identity. It is not a conversation.'},
    {h: 'What happens when the player presses A'},
    {p: 'Stand next to a solid character, face them, press <b>A</b>. The '
        + 'engine resolves which character it is, publishes that character\'s '
        + '<b>interaction id</b>, and <b>flashes the screen</b>. That is the '
        + 'whole of it, and it is real — it is verified on hardware in Mesen.'},
    {h: 'What does NOT happen'},
    {p: '<b>No text appears.</b> Nothing in this engine reads the published '
        + 'id any further: there is no dialogue interpreter, no script, no '
        + 'event system. A text renderer exists, and it is explicitly not a '
        + 'dialogue system — the only part of the game that uses it is the '
        + 'battle screen.'},
    {h: 'So what is a dialogue draft'},
    {p: 'A line you write now so the words are not lost. Studio keeps it with '
        + 'the project, attached to the interaction id, labelled unavailable, '
        + 'and <b>never exports it</b>. When the engine gains a dialogue '
        + 'system the drafts are already written and already checked for '
        + 'length and characters.'},
    {p: 'Those length limits are <b>Studio\'s own</b>, not the engine\'s. The '
        + 'engine declares none, because it has nothing to declare them for.'},
    {h: 'Giving somebody an id'},
    {steps: [
      'Press <b>0</b> and click the character.',
      'Set <b>Interaction id</b> to anything from 1 to 255. <b>0 means no '
      + 'reference</b> — pressing A beside them resolves to nothing.',
      'Two characters cannot share an id: the reference would be ambiguous.',
      'Then <b>Dialogue draft…</b> if you want to write the words down.',
    ]},
    {undo: '<b>Ctrl+Z</b> — each field change is one step.'}
  ]
},
{
  id: 'spawn',
  title: 'The starting position — where the player arrives',
  keys: ['start', 'starting position', 'spawn', 'player', 'arrive',
         'unassigned', 'where does the player', 'begin', 's key'],
  tool: 'spawn',
  body: [
    {purpose: 'The one square the player is standing on when the map opens.'},
    {h: 'A new map has none, on purpose'},
    {p: 'It reads <b>Unassigned</b>, and nothing is chosen for you. Studio ' +
        'used to drop one at the top-left corner, which sounds helpful and ' +
        'is a lie: on a water map that is underwater, and the designer never ' +
        'picked it. An unassigned start saves perfectly well and <b>stops an ' +
        'export</b>, which is the honest consequence.'},
    {steps: [
      'Press <b>S</b>, or <b>Set Starting Position</b> in the panel.',
      'Move the pointer over the map. The square under it is <b>named</b> ' +
      'and says whether the player could stand there, <i>before</i> you click.',
      'Click a <b>walkable</b> square. The marker is a green ring.',
      'Press <b>S</b> again and click elsewhere to move it. <b>Clear</b> ' +
      'unassigns it again.'
    ]},
    {example: 'On a water map, clicking the water is refused and says why: ' +
              'the player would start inside it and be unable to move. ' +
              'Nothing changes — the previous start, assigned or not, is ' +
              'exactly as it was. Paint an island first, then place the start ' +
              'on the grass.'},
    {h: 'What it does NOT do'},
    {p: 'It never erases a character, alters terrain, moves a landmark or ' +
        'rewrites a route. Paths that depend on where the player starts are ' +
        're-checked after every change, and a path that is broken for its ' +
        'own reasons stays broken and stays visible.'},
    {undo: '<b>Ctrl+Z</b> — setting, moving and clearing the start are each ' +
           'one step.'}
  ]
},
{
  id: 'proposals',
  title: 'Proposals — asking an assistant for a layout',
  keys: ['proposal', 'proposals', 'ai', 'assistant', 'chatgpt', 'claude',
         'llm', 'generate', 'layout', 'brief', 'prompt', 'schema', 'import',
         'paste', 'json', 'village layout', 'lay out', 'ask an ai',
         'nesmap-proposal'],
  body: [
    {purpose: 'Describe what you want built, hand the description to whatever '
              + 'assistant you like, and bring the answer back — then review '
              + 'every square of it before anything changes.'},
    {h: 'Studio does not talk to anyone'},
    {p: 'There is <b>no account, no key, no upload and no network call</b> in '
        + 'this workflow. Studio writes a brief; <b>you</b> copy or download '
        + 'it and paste it wherever you like; you bring the reply back by '
        + 'paste or as a file inside the project. Everything after that '
        + 'happens here, offline.'},
    {h: 'Three steps'},
    {steps: [
      'Choose <b>the whole map</b> or <b>my selection</b> (press <b>5</b> for '
      + 'Select and drag a box), write what you want in your own words, and '
      + 'press <b>Make a brief…</b>.',
      'Read it. The dialog shows the prompt and <b>every byte that will '
      + 'leave Studio</b> — the map, its size, the coordinate convention, '
      + 'your selection, the terrain in it, the squares that must not be '
      + 'touched, and the brushes and buildings <i>this</i> project has. '
      + 'Nothing names a file, a folder, an account or another map. Then '
      + '<b>Download the brief</b> or <b>Copy the prompt</b>.',
      'When the reply comes back, press <b>Paste a reply…</b> and paste it, '
      + 'or put the file in the project and press <b>Import a file…</b>. '
      + 'Importing changes nothing.'
    ]},
    {h: 'What a reply may ask for'},
    {table: [
      ['route', 'a connected line — a road, a river, a path, a fence — '
                + 'through two or more points'],
      ['area', 'a filled rectangle of one brush: a wood, a public square'],
      ['clear', 'erase one brush from a rectangle, repairing the edges'],
      ['building', 'one building from a preset, placed whole or not at all'],
      ['approach', 'a walkable way from a building door to somewhere a '
                   + 'player can already reach']
    ]},
    {p: 'A reply names <b>your project\'s own brushes and presets</b> — never '
        + 'a metatile, never a legend character, never a colour or a file. '
        + 'That is what lets the same reply work on a project with different '
        + 'artwork, and it is why Studio can refuse an operation by name '
        + 'instead of writing a broken square. Streets and settlements are '
        + 'these five things combined.'},
    {h: 'Reviewing it'},
    {p: 'The map redraws <b>as the proposal would leave it</b>, at the same '
        + 'zoom and the same scroll position, with every changed square '
        + 'outlined. <b>Showing: after / before</b> toggles between them. '
        + 'Each operation is a card with a tick: untick one and the whole '
        + 'plan is <b>computed again from your map as it is now</b> — so the '
        + 'automatic shaping an operation caused goes away with it, rather '
        + 'than being left behind.'},
    {p: 'An operation whose <b>reason for existing</b> you rejected is held '
        + 'back as <b>orphaned</b> rather than applied or silently dropped: '
        + 'reject a cottage and the path to its door waits for you to decide. '
        + 'A <b>building is one unit</b> — the smallest thing you can reject '
        + 'is the whole cottage. For a road or a wood you can press '
        + '<b>Show the squares…</b> and untick them one at a time.'},
    {h: 'What it will not do'},
    {p: 'It will not write over a <b>pin</b>, a <b>character</b>, your '
        + '<b>starting position</b>, a <b>door</b>, the square players '
        + '<b>arrive</b> on, a <b>landmark</b>, a <b>planning marker</b> or '
        + 'terrain the rule set <b>protects</b> — including a bridge. An '
        + 'operation that asks for one is <b>refused and the square named</b>.'},
    {p: 'It will not write <b>outside your selection</b>, and that includes '
        + 'the squares an automatic edge repair would want. Studio will not '
        + 'widen the selection for you: it shows you where the work wanted to '
        + 'go and asks you to expand the selection or change the plan.'},
    {p: 'It will not send anything anywhere, save, or export. <b>Save '
        + 'project</b> and <b>Export playable…</b> stay yours, and the export '
        + 'gates are unchanged — a proposal cannot smuggle anything past '
        + 'them.'},
    {h: 'Applying it'},
    {p: 'Apply writes <b>exactly the subset you reviewed</b>, as <b>one undo '
        + 'step</b>. If the map moved between the preview and Apply — '
        + 'another tab, your own stroke — Studio <b>refuses</b> and offers a '
        + 'fresh preview rather than forcing a plan nobody looked at. Then '
        + 'press <b>▶ Playtest</b> and walk it.'},
    {example: 'Ask for "a village street leading to the existing bridge, two '
              + 'cottages facing a small square, a grove to the north". '
              + 'Reject the grove and one cottage, accept the rest, apply, '
              + 'and walk across the bridge to the remaining front door. One '
              + 'Ctrl+Z takes all of it back.'},
    {h: 'What the checks say'},
    {p: 'The review panel runs the project\'s own validation over the '
        + 'proposed map and tells <b>new</b> problems apart from the ones '
        + 'that were already there. A proposal that breaks a required route '
        + 'is reported as breaking it.'},
    {undo: '<b>Ctrl+Z</b> — the whole proposal is one step. Importing, '
           + 'previewing and rejecting make no step at all, because they '
           + 'change nothing.'}
  ]
},
{
  id: 'playtest',
  title: 'Playtest — walking your map, without the engine',
  keys: ['playtest', 'play', 'walk', 'test', 'try', 'preview', 'simulate',
         'simulator', 'f5', 'run', 'celestina', 'move', 'walk it',
         'play it', 'does it play', 'free movement', 'noclip', 'overlay',
         'coverage', 'music', 'audio', 'restart', 'can i play it'],
  body: [
    {purpose: 'Walk the project as it is right now — including work you have '
              + 'not saved — and find out whether it plays. It needs no '
              + 'engine checkout, no compiler, no ROM and no emulator, and it '
              + 'works with the network unplugged.'},
    {h: 'What it is, and what it is not'},
    {p: 'It is a <b>Studio preview</b>, and the frame says so the whole time. '
        + 'It enforces <b>no</b> graphics, bank, sprite or scanline budget: a '
        + 'map that walks perfectly here can still be refused by <b>Export '
        + 'playable…</b>, and the export is the authority. <b>Mesen remains '
        + 'the production qualification path.</b> Dialogue and planning '
        + 'markers shown here are <b>drafts and plans</b> — this engine has '
        + 'no dialogue system and no runtime for chests, triggers or '
        + 'encounters at all.'},
    {h: 'Starting'},
    {steps: [
      'Press <b>▶ Playtest</b>, or <b>F5</b> with the map in focus. Every '
      + 'shortcut on this page has a button too.',
      'Right-click a square with <b>Shift</b> held for <b>Playtest from '
      + 'here</b>. A plain right-click still picks up the colour under it. '
      + 'The button for the same thing is <b>Pick on the map…</b> in the '
      + '<i>Playtest from where?</i> dialog; <b>Escape</b> cancels it, and '
      + 'the click that starts a playtest never paints.',
      'With no starting position, Studio offers a <b>walkable square</b> '
      + 'instead — and <b>does not assign one</b>. Your authored start is '
      + 'left exactly as it was. If nothing on the map can be stood on, it '
      + 'says so rather than starting you inside a wall.',
      'After one run it also offers <b>where you left off</b>, and a map '
      + 'something is linked to. A remembered square is re-checked against '
      + 'the project as it is now; if you have painted over it, the launch is '
      + 'refused and says which square.'
    ]},
    {h: 'Walking'},
    {p: 'Arrows or <b>WASD</b> to walk; hold <b>Shift</b> to run. One press '
        + 'turns, holding walks, and the player always stops <i>on</i> a '
        + 'square. <b>Space</b> or <b>Enter</b> interacts, turns the page of '
        + 'a line, and closes it. <b>Escape</b> closes an open line first and '
        + 'only then leaves the playtest. <b>R</b> restarts the run, '
        + '<b>C</b> turns the collision overlay on and <b>F</b> turns on free '
        + 'movement.'},
    {p: 'Keys held when the window loses focus are released, and time does '
        + 'not accumulate while the tab is hidden — coming back does not '
        + 'produce one enormous step through every wall in between.'},
    {h: 'Doors'},
    {p: 'A door takes the player to its authored arrival square, facing the '
        + 'way the record says. The engine suppresses <b>that square and only '
        + 'that square</b>, so standing on the way back does nothing until '
        + 'you step off it — and the preview does the same. If a door leads '
        + 'to a map that is not in the project, or arrives somewhere the '
        + 'player cannot stand, the preview <b>stops and explains it</b>, '
        + 'leaves the player where they were, and <b>will not invent a return '
        + 'door</b> or change the period for you.'},
    {h: 'Drafts, and things that are only plans'},
    {p: 'Stand next to a character and press <b>Space</b>: if they have an '
        + 'interaction id and you have drafted a line for it, the preview '
        + 'shows <b>exactly that draft</b>, paginated, labelled <b>DRAFT</b> '
        + 'every time. Chests, searchable squares, triggers and encounter '
        + 'areas behave for <b>this run only</b> — a chest opens once, an '
        + 'encounter area <b>announces itself and starts no battle</b>, and '
        + 'nothing is remembered after you leave. Whatever you typed into a '
        + 'marker is shown back as <b>data</b>; the preview never runs it.'},
    {h: 'Views'},
    {p: '<b>NES 256×240</b> is one screen, enlarged by a whole number so the '
        + 'pixels stay square. <b>Fit the window</b> shows more of a big map '
        + 'at once, which the machine could not. <b>Fullscreen</b> works in '
        + 'either, keeps your framing when you leave it, and honours the '
        + 'browser\'s own way out. <b>Exit Playtest</b> is always on screen.'},
    {h: 'Finding out why something does not work'},
    {p: '<b>C</b> draws collision over the map with a legend: walkable, '
        + 'solid, water, doors, characters, and one symbol and colour per '
        + 'kind of planning marker. The panel on the right names the square '
        + 'you are on, its terrain, your facing and speed, what is in front '
        + 'of you, and — when you are blocked — <b>which square and why</b>.'},
    {p: 'Underneath it, <b>Traversal</b> counts the squares reachable from '
        + 'where this run began, how many you have visited, which exits you '
        + 'have used, and names the characters whose solidity blocks a way '
        + 'through — telling apart the ones that stand still from the ones '
        + 'that pace, because a pacing character may or may not be in the way '
        + 'when the player arrives. It states its assumptions.'},
    {h: 'Free movement is for diagnosis, not for proof'},
    {p: '<b>F</b> walks through walls. The bar says so while it is on, and '
        + '<b>squares reached that way are excluded from the traversal '
        + 'figures</b> — walking through a wall proves nothing about whether '
        + 'a route works, and a number that counted it would be evidence for '
        + 'a claim it cannot support.'},
    {h: 'Preview music'},
    {p: 'Assign a local <b>.wav</b>, <b>.mp3</b> or <b>.ogg</b> from inside '
        + 'the project to a map and it loops while you walk it, stops when '
        + 'you cross to another map, and is released when you leave. It is '
        + '<b>editor metadata</b>: the compiler never reads it and '
        + '<b>no audio ships in a ROM</b>. A file that is missing or will not '
        + 'play leaves the map perfectly walkable and says what happened. '
        + 'Browsers do not play sound until you have clicked something, so '
        + 'the first run after a reload may be silent until you press a key.'},
    {h: 'What a playtest cannot do to your work'},
    {p: 'It <b>never saves and never exports</b>. It cannot change authored '
        + 'data, a file on disk, your save or export status, the undo '
        + 'history, or another project. Leaving puts you back on the same '
        + 'map, period, zoom, scroll position, tool, brush, selection, panel '
        + 'and mode you left — with your unsaved work exactly as unsaved as '
        + 'it was.'},
    {h: 'Where the preview differs from the engine'},
    {p: 'Written down rather than guessed at, and shown in the panel: '
        + 'movement matches the engine\'s one-pixel-per-frame rate but not '
        + 'its exact frame boundaries; no budget is enforced; character '
        + 'pacing timing and the engine\'s eight-active-character limit are '
        + 'not reproduced; dialogue and markers are drafts and plans with no '
        + 'runtime behind them; and the camera clamps like the engine but can '
        + 'be asked to draw more than one screen.'},
    {undo: 'Nothing. A playtest makes no edit, so there is nothing to undo.'}
  ]
},
{
  id: 'modes-quiet',
  title: 'Why Design Mode is quiet',
  keys: ['quiet', 'design mode', 'summary', 'collapsed', 'issues', 'noise',
         'review issues', 'gameplay issues'],
  body: [
    {purpose: 'Building a map means it is unfinished. Unfinished is not an ' +
              'emergency.'},
    {h: 'One line, collapsed'},
    {p: 'Design Mode shows something like <i>"4 gameplay issues to review · ' +
        'Project can be saved"</i> and leaves it alone. It counts <b>grouped ' +
        'issues</b>, not raw checks, and it never expands by itself, moves ' +
        'the canvas, steals focus or pretends a save failed.'},
    {p: 'Press <b>Review issues</b> to open the full list whenever you want ' +
        'it. <b>Nothing is dropped by being summarised</b> — every finding is ' +
        'still there, errors and warnings are still told apart, and the ' +
        'export still enforces every one of them.'},
    {h: 'What is never quiet'},
    {p: 'A save that actually failed, a corrupt project record, an unsafe ' +
        'write, a recovery problem. Those are not gameplay readiness — they ' +
        'are the project being in trouble, and they are reported ' +
        'immediately and in full.'},
    {h: 'Playable Mode is the readiness review'},
    {p: 'The same project, with every finding, its severity, what to do ' +
        'about it, <b>Show on map</b>, <b>Learn more</b> and the technical ' +
        'checks underneath. Switching modes changes no data, no period, no ' +
        'zoom, no selection and no undo history.'}
  ]
},
{
  id: 'newmap',
  title: 'Starting a new map',
  keys: ['new', 'new map', 'create', 'blank', 'start screen', 'open', 'recent',
         'recents', 'size', 'how big', 'dimensions', 'demonstration'],
  body: [
    {purpose: 'A blank map of your own, sized against the real cartridge ' +
              'budget before it exists.'},
    {h: 'Where it is'},
    {p: 'Press <b>New / Open…</b> in the toolbar. The start screen shows ' +
        'what is open now, the projects you have opened recently, and the ' +
        'fields for a new map.'},
    {h: 'The size guidance is live, and it is the real limits'},
    {p: 'Type a width and a height and Studio says what that map would cost ' +
        'in map storage, how much of the bank is free, and how much would be ' +
        'left. It also refuses, <i>before</i> the map exists, a map smaller ' +
        'than one screen (the engine draws a whole screen at once), one over ' +
        'the engine maximum of 255 &times; 128, and one that will not fit in ' +
        'the remaining bank.'},
    {h: 'What you get'},
    {p: 'Exactly what you asked for and nothing else: the size, filled with ' +
        'the terrain you chose, and <b>one start square</b> so the map is ' +
        'playable from the moment it exists. <b>No characters, no doorways ' +
        'and no story are copied from the demonstration.</b>'},
    {p: 'The name becomes the filename, so it uses letters, digits and ' +
        'underscores. A name already in the project is refused — Studio will ' +
        'not overwrite a map.'},
    {h: 'It is not saved yet'},
    {p: 'A new map lives in this session until you <b>Save project</b> ' +
        '(Ctrl+S). Studio says so and offers to save it straight away. ' +
        'Creating it writes nothing to the playable export.'},
    {h: 'About the Watermill maps'},
    {p: 'They are a <b>demonstration and a regression fixture</b>. What you ' +
        'have open is a writable copy; the originals are never edited.'},
    {undo: 'Undo does not remove a map. Nothing is written until you save, ' +
           'so closing without saving leaves the project as it was.'}
  ]
},
{
  id: 'saving',
  title: 'Save, Draft and Reopen',
  keys: ['save', 'draft', 'reopen', 'refused', 'rejected', 'export', 'write',
         'ctrl+s', 'compile', 'validation', 'lost', 'cannot save'],
  body: [
    {h: 'Save project — Ctrl+S'},
    {p: 'Saves <b>the whole editable project</b>, including anything still ' +
        'unresolved. A cottage built over a character, a half-finished road, ' +
        'a character parked on a wall: all of it is kept. It needs no engine ' +
        'and no compiler and works offline.'},
    {p: 'A map that fails gameplay validation is <b>still a perfectly valid ' +
        'editable project</b>. That is the whole point.'},
    {h: 'Export playable'},
    {p: 'A different act with a different promise. Studio validates an ' +
        'immutable snapshot, runs the engine\'s own compiler, and only then ' +
        'replaces the playable resources. It writes <b>every map you have ' +
        'edited</b>, not just the one on screen.'},
    {p: '<b>Exporting is not building a ROM.</b> It writes validated engine ' +
        'resources; building a cartridge is a separate step in the engine\'s ' +
        'own Makefile.'},
    {p: 'A successful export clears the undo history, because what is on disk ' +
        'is the new starting point and an undo past it would be a lie.'},
    {h: 'Four states, told apart'},
    {steps: [
      '<b>Unsaved edits</b> — work that is only in this tab.',
      '<b>Saved project</b> — kept on disk, playable or not.',
      '<b>Export blockers</b> — what stands between it and a playable result.',
      '<b>Last successful export</b> — what is actually playable right now.'
    ]},
    {h: 'If an export is refused'},
    {p: 'Three things are always true, and Studio always says them: ' +
        '<b>nothing was written</b>, the last good export on disk is exactly ' +
        'as it was, and <b>your editable project is untouched</b>. Studio ' +
        'never quietly falls back to exporting an older snapshot.'},
    {p: 'There is <b>no "save anyway"</b> for a broken path or a failed ' +
        'compile. An export that cannot be shown to work is not offered.'},
    {h: 'Draft'},
    {p: 'Instead, Studio offers a <b>Draft</b>: a complete copy of your edits ' +
        'written <i>outside</i> the project, with a file in it saying ' +
        '<b>DRAFT — NOT A PROJECT</b> and listing the problems. That is how ' +
        'work in progress is kept without pretending it is shippable. You ' +
        'can also press <b>Draft</b> at any time.'},
    {p: 'A draft is never compiled or shipped. Fix the problems in Studio and ' +
        'save properly, then delete it.'},
    {h: 'Reopen'},
    {p: 'Throws away every unsaved edit and reloads from disk. Studio asks ' +
        'first. Use it when an experiment has gone far enough wrong that ' +
        'undoing is tedious.'},
    {h: 'If the files changed underneath you'},
    {p: 'Studio notices and says so in the status line. Reopen to take the ' +
        'new files, or save to have the change refused and keep yours.'}
  ]
},
{
  id: 'troubleshooting',
  title: 'When something looks wrong',
  keys: ['trouble', 'problem', 'stuck', 'broken', 'error', 'unknown', 'bug',
         'crash', 'blank', 'nothing happens', 'frozen'],
  body: [
    {h: 'The map is blank or the page will not load'},
    {p: 'The <code>./studio</code> terminal has probably been closed. Start ' +
        'it again and reload. Studio is served from your own machine; there ' +
        'is nothing remote to be down.'},
    {h: 'A brush stroke did nothing'},
    {p: 'You were probably painting the terrain that was already there — the ' +
        'status line says <i>0 squares changed</i>, which is the honest ' +
        'answer. Check the brush panel on the left.'},
    {h: 'An issue I do not understand'},
    {p: 'Open <b>Technical details</b> on it. That is the checker\'s own ' +
        'words, its code, the map and the coordinates, and you can copy all ' +
        'of it. If Studio has no plain-language explanation it says so ' +
        'rather than inventing one.'},
    {h: 'I need to keep work that will not save'},
    {p: 'Press <b>Draft</b>. It writes everything, outside the project, ' +
        'clearly labelled. Nothing is lost.'},
    {h: 'What is NOT in this build'},
    {p: 'Automatic terrain tidying, adding or moving characters and doorways, ' +
        'wider AI authoring, and managing which periods exist are all later ' +
        'milestones. Studio will tell you when a repair is outside what it ' +
        'can do, rather than suggesting one that does not exist.'}
  ]
},
{
  id: 'keys',
  title: 'Every key',
  keys: ['keyboard', 'shortcut', 'shortcuts', 'hotkey', 'keys', 'ctrl'],
  body: [
    {table: [
      ['1 2 3 4 5 6', 'pencil · rectangle · fill · pick · select · screen'],
      ['7 8 9', 'terrain · building · stamp'],
      ['P', 'pin or release the cell under the cursor'],
      ['0', 'characters: select, move, add, remove'],
      ['Delete', 'remove the selected character (references checked first)'],
      ['S', "player start: click a walkable square to set where the player arrives"],
      ['D', 'door: link this map to another'],
      ['M', 'plan a chest, trigger or encounter area (not playable)'],
      ['Ctrl+S', 'save the project -- conflicts and all'],
      ['drag', 'paint (one change per drag)'],
      ['right-click', 'pick up the terrain under the cursor'],
      ['Ctrl+Z / Ctrl+Y', 'undo / redo'],
      ['Ctrl+C / Ctrl+V', 'copy selection / paste with a preview'],
      ['Escape', 'cancel a preview or a selection'],
      ['Ctrl+wheel', 'zoom at the pointer'],
      ['F', 'fit the whole map'],
      ['N', 'native scale (one screen pixel per NES pixel)'],
      ['G', 'grid'],
      ['Shift+drag', 'move the NES screen outline (or press 6 first)'],
      ['middle-drag, or Space+drag', 'pan'],
      ['?', 'open this guide'],
      ['Escape (in the guide)', 'back to the inspector']
    ]},
    {h: 'Proposals'},
    {p: 'The Proposals panel has no shortcuts of its own — every step is a '
        + 'button, because each one is a decision rather than a gesture. '
        + '<b>5</b> selects the region, <b>Ctrl+Z</b> takes an applied '
        + 'proposal back, and <b>F5</b> walks the result.'},
    {h: 'While a playtest is running'},
    {p: 'A playtest takes the keyboard for itself, so none of the editing '
        + 'keys above do anything until you leave it. <b>Every one of these '
        + 'has a button in the bar as well.</b>'},
    {table: [
      ['F5, or ▶ Playtest', 'start a playtest (F5 while a run is going '
                            + 'restarts it)'],
      ['Shift+right-click', 'Playtest from that square'],
      ['arrows, or W A S D', 'walk'],
      ['Shift (held)', 'run'],
      ['Space, or Enter', 'interact · next page · close'],
      ['Escape', 'close an open line; press it again to leave the playtest'],
      ['R', 'restart this run from where it began'],
      ['C', 'collision overlay, with its legend'],
      ['F', 'free movement -- walls ignored, excluded from the figures'],
      ['Exit Playtest', 'back to the editor, exactly where you left it']
    ]}
  ]
},
{
  id: 'mapfile',
  title: 'Things only the map file can fix',
  keys: ['rows', 'dimension', 'id', 'legend', 'ROW_WIDTH', 'ROW_COUNT',
         'DIMENSION', 'MAP_ID', 'MAP_ID_DUPLICATE', 'MAP_ID_SPARSE',
         'LEGEND_KEY', 'SPAWN_SHAPE', 'NPC_AT', 'read only'],
  body: [
    {p: 'A few problems are about the shape of the map file itself rather ' +
        'than anything you painted — a row of the wrong length, a duplicated ' +
        'map id, a legend entry that is not a single letter.'},
    {p: 'Studio cannot repair these in this build, and says so plainly ' +
        'instead of offering a control that does not exist. Press ' +
        '<b>Draft</b> to keep your work, and pass the <b>Technical ' +
        'details</b> on to whoever maintains the project files.'}
  ]
}
];

/* A flat, lower-cased search index built from the content itself, so a topic
 * cannot be searchable and unreachable, or reachable and unsearchable. */
const GUIDE_INDEX = GUIDE.map((t) => {
  const text = [];
  const walk = (blocks) => blocks.forEach((b) => {
    Object.entries(b).forEach(([k, v]) => {
      if (Array.isArray(v)) v.forEach((x) =>
        text.push(Array.isArray(x) ? x.join(' ') : String(x)));
      else text.push(String(v));
    });
  });
  walk(t.body);
  return {
    id: t.id,
    title: t.title,
    tool: t.tool || null,
    haystack: (t.title + ' ' + (t.keys || []).join(' ') + ' ' +
               text.join(' ')).toLowerCase().replace(/<[^>]+>/g, ' '),
    keys: (t.keys || []).map((k) => k.toLowerCase()),
  };
});

const GUIDE_BY_ID = Object.fromEntries(GUIDE.map((t) => [t.id, t]));
const GUIDE_BY_TOOL = Object.fromEntries(
  GUIDE.filter((t) => t.tool).map((t) => [t.tool, t.id]));

/* Search accepts everyday language, technical terms and exact diagnostic
 * codes. A code is an exact key match and ranks above everything, so pasting
 * ROUTE_START_BLOCKED lands on the route page rather than on whatever page
 * mentions "blocked" most often. */
function guideSearch(query) {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return GUIDE_INDEX.map((t) => ({topic: t, score: 0, why: ''}));
  const words = q.split(/\s+/).filter(Boolean);
  const out = [];
  GUIDE_INDEX.forEach((t) => {
    let score = 0;
    const why = [];
    if (t.keys.includes(q)) { score += 100; why.push('exact match'); }
    if (t.title.toLowerCase().includes(q)) { score += 40; }
    words.forEach((w) => {
      if (t.keys.some((k) => k === w)) score += 20;
      else if (t.keys.some((k) => k.includes(w))) score += 8;
      if (t.haystack.includes(w)) score += 4;
    });
    if (score > 0) out.push({topic: t, score, why: why.join(', ')});
  });
  out.sort((a, b) => b.score - a.score || a.topic.title.localeCompare(b.topic.title));
  return out;
}
