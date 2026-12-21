-- MAP-0 step 7: the Watermill Village fixture, under the pinned Mesen build.
--
-- EXECUTION MODE: AUTHENTIC. Everything here happens because the player walked
-- there. No memory is written, no map id is poked, no save state is loaded --
-- which is the only way the answers mean anything: the step asks whether the
-- player can walk across the bridge and through the door, and an injected
-- position would answer a different question.
--
-- What it establishes, in order:
--   1. the fixture ROM boots and map 0 is the Period I map at its spawn
--   2. the river BLOCKS: a step north from the bridge into water does not move
--      the player, and neither does a step into the bank from the path
--   3. the bridge CARRIES: the player crosses all four river columns on row 12
--   4. the camera SCROLLS: cam_x moves as the player walks east on a map that
--      is twice the viewport wide, and clamps at both ends
--   5. the door TRANSITIONS: stepping onto (23,11) arrives in mill_interior
--   6. the return door TRANSITIONS BACK: the Period I door returns to (23,12)
--
-- Coordinates come from tools/make_watermill_fixture.py and are restated here
-- rather than imported, because Mesen's Lua sandbox has no `require`. If the
-- fixture layout changes, this script must change with it -- the assertions
-- below are what make that failure loud instead of silent.

local MAP_WATERMILL_I = 0
local MAP_INTERIOR = 3

local SPAWN_X, SPAWN_Y = 3, 12
local BRIDGE_ROW = 12
local BRIDGE_X0, BRIDGE_X1 = 14, 17
local DOOR_X, DOOR_Y = 23, 11
local RETURN_X, RETURN_Y = 23, 12
local INTERIOR_ENTER_X, INTERIOR_ENTER_Y = 4, 13
local INTERIOR_DOOR_X, INTERIOR_DOOR_Y = 4, 14

-- ONE STEP IS A TAP, NOT A HOLD, AND THE DIFFERENCE COST A FALSE RUN.
--
-- `H.hold(button, n)` sets the button down and waits n frames; it does NOT
-- release. A first draft did `H.hold(dir, 12)` then `H.wait(16)`, which holds
-- the button for 28 frames -- one and three quarter steps at
-- MOVE_STEP_FRAMES = 16 -- so the player moved two metatiles per call and
-- every column assertion was off by one and then two. Worse, the button was
-- still down when the next direction was set, so a leftover eastward step
-- landed during the northward test and made a BLOCKED move look like a
-- successful one.
--
-- So this is `tapStep` from the engine's own qualify_world_collision.lua: hold
-- for STEP_FRAMES - 4, RELEASE, then wait for the ROM's own `player_step` to
-- clear. Waiting on the ROM's variable rather than on a frame count is what
-- makes the position reading meaningful -- mid-step the metatile coordinate
-- has already committed to the destination.
local STEP_FRAMES = 16

local function pos()
  return H.u8("demo_map"), H.u8("player_mt_x"), H.u8("player_mt_y")
end

local function camx()
  return H.u16("cam_x")
end

-- A TRANSITION IS NOT DONE WHEN `demo_map` CHANGES, and reading the position
-- then is what made a first run report the arrival coordinates of the map the
-- player had just LEFT. The id is written early; the destination position, the
-- scene rebuild and the fade back in all come after. So wait for the ROM's own
-- three completion signals before reading anything.
local function waitTransition(target, limit)
  limit = limit or 600
  for _ = 1, limit do
    if H.u8("demo_map") == target
       and H.u8("trans_pending") == 0
       and H.u8("demo_redraw") == 0
       and H.u8("fade_level") == 0 then
      break
    end
    H.wait(1)
  end
  H.wait(4)
end

local function settle()
  for _ = 1, STEP_FRAMES + 8 do
    H.wait(1)
    if H.u8("player_step") == 0 then break end
  end
  H.wait(2)
end

-- Take one step and report whether the logical position changed. A step that
-- does not move the player is how collision is OBSERVED rather than asserted:
-- the engine refuses a blocked move, so the metatile coordinate simply stays.
local function step(button)
  local _m, x0, y0 = pos()
  for _ = 1, STEP_FRAMES - 4 do H.hold(button, 1) end
  H.release(1)
  settle()
  local m, x, y = pos()
  return (x ~= x0 or y ~= y0), m, x, y, x0, y0
end

-- Walk towards a column, one step at a time, stopping early if a step is
-- refused. Returns the column reached, so a blocked route reports WHERE it
-- stopped instead of timing out.
local function walk_to_x(target)
  local _m, x = pos()
  local button = target > x and "right" or "left"
  for _ = 1, 64 do
    local _m2, cur = pos()
    if cur == target then break end
    local moved = step(button)
    if not moved then break end
  end
  local _m3, finalx = pos()
  return finalx
end

local function walk_to_y(target)
  local _m, _x, y = pos()
  local button = target > y and "down" or "up"
  for _ = 1, 64 do
    local _m2, _x2, cur = pos()
    if cur == target then break end
    local moved = step(button)
    if not moved then break end
  end
  local _m3, _x3, finaly = pos()
  return finaly
end

local function main()
  -- ---------------------------------------------------------------- 1 --
  H.wait(120)
  local m, x, y = pos()
  H.checkEq(m, MAP_WATERMILL_I, "boots on map 0")
  H.checkEq(x, SPAWN_X, "spawns at the authored column")
  H.checkEq(y, SPAWN_Y, "spawns at the authored row")
  H.check(H.renderingEnabled(), "background and sprite rendering are enabled")
  H.meta("boot_map", m)
  H.meta("boot_cam_x", camx())
  H.screenshot("map0-boot")

  -- ---------------------------------------------------------------- 2 --
  -- COLLISION FIRST, BEFORE THE CROSSING. On the path at row 12, the metatile
  -- directly north on the west bank is grass and passable, so the river test
  -- has to be taken from the bridge itself where north and south are water.
  local reached = walk_to_x(BRIDGE_X0)
  H.checkEq(reached, BRIDGE_X0, "walks east along the path to the west bank")
  H.meta("cam_x_at_west_bank", camx())

  local movedNorth = step("up")
  local _m1, nx, ny = pos()
  H.check(not movedNorth, "a step north from the bridge is BLOCKED by water")
  H.checkEq(ny, BRIDGE_ROW, "the player did not leave the bridge row")
  local movedSouth = step("down")
  H.check(not movedSouth, "a step south from the bridge is BLOCKED by water")
  H.meta("collision_north_blocked", not movedNorth)
  H.meta("collision_south_blocked", not movedSouth)
  H.screenshot("map0-bridge-west")

  -- ---------------------------------------------------------------- 3 --
  for col = BRIDGE_X0 + 1, BRIDGE_X1 do
    local moved, _m2, cx = step("right")
    H.check(moved, "crosses onto river column " .. col)
    H.checkEq(cx, col, "stands on river column " .. col)
  end
  local _m3, bx, by = pos()
  H.checkEq(bx, BRIDGE_X1, "reaches the east bank of the crossing")
  H.checkEq(by, BRIDGE_ROW, "crossed without leaving the bridge row")
  H.screenshot("map0-bridge-east")

  -- ---------------------------------------------------------------- 4 --
  -- SCROLLING. The map is 32 metatiles wide against a 16-metatile viewport,
  -- so cam_x must have moved by now and must clamp rather than run past the
  -- right edge: 32 - 16 = 16 metatiles = 256 pixels.
  local camMid = camx()
  H.check(camMid > 0, "the camera scrolled east of the origin")
  H.meta("cam_x_mid", camMid)
  walk_to_x(31)
  local camRight = camx()
  H.meta("cam_x_right_edge", camRight)
  H.checkEq(camRight, 256, "cam_x clamps at (32 - 16) * 16 = 256")
  H.screenshot("map0-right-clamp")
  walk_to_x(0)
  local camLeft = camx()
  H.meta("cam_x_left_edge", camLeft)
  H.checkEq(camLeft, 0, "cam_x clamps at the left edge")

  -- ---------------------------------------------------------------- 5 --
  -- BACK TO THE DOOR AND THROUGH IT. The route is along the path to the
  -- column below the door, then one step north onto the door itself.
  walk_to_x(BRIDGE_X0)
  for col = BRIDGE_X0 + 1, DOOR_X do
    step("right")
  end
  local _m4, dx, dy = pos()
  H.checkEq(dx, DOOR_X, "stands on the path below the mill door")
  H.checkEq(dy, RETURN_Y, "stands on the path row")
  H.screenshot("map0-below-door")

  for _ = 1, STEP_FRAMES - 4 do H.hold("up", 1) end
  H.release(1)
  waitTransition(MAP_INTERIOR)
  settle()
  local im, ix, iy = pos()
  H.checkEq(im, MAP_INTERIOR, "stepping onto the door enters mill_interior")
  H.checkEq(ix, INTERIOR_ENTER_X, "arrives at the authored entry column")
  H.checkEq(iy, INTERIOR_ENTER_Y, "arrives at the authored entry row")
  H.check(H.renderingEnabled(), "rendering is on again after the transition")
  H.meta("interior_map", im)
  H.screenshot("map0-interior")

  -- ---------------------------------------------------------------- 6 --
  -- THE RETURN. The Period I return door is directly south of the entry tile.
  for _ = 1, STEP_FRAMES - 4 do H.hold("down", 1) end
  H.release(1)
  waitTransition(MAP_WATERMILL_I)
  settle()
  local rm, rx, ry = pos()
  H.checkEq(rm, MAP_WATERMILL_I, "the return door comes back to Period I")
  H.checkEq(rx, RETURN_X, "returns to the authored return column")
  H.checkEq(ry, RETURN_Y, "returns to the authored return row")
  H.check(H.renderingEnabled(), "rendering is on after the return")
  H.screenshot("map0-returned")

  H.meta("interior_door", INTERIOR_DOOR_X .. "," .. INTERIOR_DOOR_Y)
  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 40000)
