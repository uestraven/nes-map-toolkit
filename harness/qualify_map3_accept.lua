-- MAP-3 acceptance, on hardware: the edited map and the edited artwork.
--
-- The assignment asks for graphics, traversal, water collision and transitions
-- on the ROM built from the tree the editor actually saved. Graphics are read
-- out of the RUNNING PPU rather than compared against another copy of the
-- toolkit's own arithmetic -- a captured frame proves something was drawn, not
-- WHICH PATTERN.
--
-- EXECUTION MODE: AUTHENTIC. The only non-gameplay control is the engine's own
-- diagnostic map selector, used to reach Period II; the engine's own world
-- qualification items use it for exactly this, because a map-data test has to
-- reach each map without a chain of transitions between them. Every crossing,
-- refusal and transition below is the player walking.
--
-- What it establishes:
--   1. the named tiles in the PPU are EXACTLY what the editor drew, including
--      the repainted bridge plank
--   2. Period II's bridge carries on its NEW row -- traversal
--   3. the old row is water and refuses a step -- water collision
--   4. the mill door still arrives in the interior and the return door comes
--      back out -- transitions

local MAP_I, MAP_II, MAP_INTERIOR = 0, 1, 3
local SPAWN_X, SPAWN_Y = 3, 12
local OLD_ROW = 12
local RIVER_X0, RIVER_X1 = 14, 17
local DOOR_X, DOOR_Y = 23, 11
local RETURN_Y = 12
local STEP_FRAMES = 16
local BG_PATTERN_BASE = 0x0000
local TILE_BYTES = 16

local BRIDGE_ROW = tonumber((ARGS and ARGS.BRIDGE_ROW) or "7")

local function pos()
  return H.u8("demo_map"), H.u8("player_mt_x"), H.u8("player_mt_y")
end

local function settle()
  for _ = 1, STEP_FRAMES + 8 do
    H.wait(1)
    if H.u8("player_step") == 0 then break end
  end
  H.wait(2)
end

local function step(button)
  local _m, x0, y0 = pos()
  for _ = 1, STEP_FRAMES - 4 do H.hold(button, 1) end
  H.release(1)
  settle()
  local m, x, y = pos()
  return (x ~= x0 or y ~= y0), m, x, y
end

local function walkTo(tx, ty)
  for _ = 1, 200 do
    local _m, x, y = pos()
    if x == tx and y == ty then return true end
    local button
    if x ~= tx then button = (tx > x) and "right" or "left"
    else button = (ty > y) and "down" or "up" end
    if not step(button) then
      if x ~= tx and y ~= ty then
        if not step((ty > y) and "down" or "up") then return false end
      else
        return false
      end
    end
  end
  return false
end

local function patternHex(index)
  local out = {}
  for i = 0, TILE_BYTES - 1 do
    out[#out + 1] = string.format(
        "%02x", H.ppu8(BG_PATTERN_BASE + index * TILE_BYTES + i))
  end
  return table.concat(out)
end

local function checkTiles()
  local spec = ARGS and ARGS.TILES or ""
  local n = 0
  for entry in string.gmatch(spec, "[^,]+") do
    local name, index, want = string.match(entry, "^([^:]+):(%d+):(%x+)$")
    if name == nil then
      H.check(false, "malformed TILES entry: " .. entry)
    else
      index = tonumber(index)
      H.checkEq(patternHex(index), string.lower(want),
                "PPU background tile " .. index .. " is the pattern the "
                .. "editor drew for '" .. name .. "'")
      H.meta("ppu_tile_" .. name, patternHex(index))
      n = n + 1
    end
  end
  H.check(n > 0, "at least one tile pattern was compared")
  H.meta("ppu_tiles_compared", n)
end

local function selectTo(target)
  for _ = 1, 6 do
    if H.u8("demo_map") == target then return true end
    if not H.selectMap() then return false end
  end
  return H.u8("demo_map") == target
end

local function crossAt(row, label)
  H.check(walkTo(RIVER_X0 - 1, row),
          label .. ": reached the west bank at row " .. row)
  local crossed = 0
  for col = RIVER_X0, RIVER_X1 do
    local moved, _m, x = step("right")
    if moved and x == col then crossed = crossed + 1 end
  end
  H.meta(label .. "_crossed", crossed)
  return crossed
end

local function main()
  H.wait(120)
  local m, x, y = pos()
  H.checkEq(m, MAP_I, "boots on Period I")
  H.checkEq(x, SPAWN_X, "spawns at the authored column")
  H.checkEq(y, SPAWN_Y, "spawns at the authored row")
  H.check(H.renderingEnabled(), "rendering is enabled")

  -- ---------------------------------------------------------------- 1 --
  checkTiles()
  H.screenshot("map3-boot")

  -- ---------------------------------------------------------------- 2 --
  H.check(selectTo(MAP_II), "reached Period II with the map selector")
  H.wait(30)
  H.checkEq(H.u8("demo_map"), MAP_II, "Period II is loaded")
  local _m2, sx, sy = pos()
  H.checkEq(sx, SPAWN_X, "Period II spawns at the authored column")
  H.checkEq(sy, SPAWN_Y, "Period II spawns at the authored row")

  local crossed = crossAt(BRIDGE_ROW, "moved_bridge")
  H.checkEq(crossed, 4,
            "TRAVERSAL: the moved bridge carries the player across all four "
            .. "river columns on row " .. BRIDGE_ROW)
  H.screenshot("map3-moved-bridge")

  -- ---------------------------------------------------------------- 3 --
  -- From the middle of the new bridge, north and south are river.
  step("left")
  step("left")
  local _m3, mx, my = pos()
  H.checkEq(my, BRIDGE_ROW, "standing on the moved bridge")
  local north = step("up")
  H.check(not north, "WATER COLLISION: a step north off the bridge is refused")
  local south = step("down")
  H.check(not south, "WATER COLLISION: a step south off the bridge is refused")
  H.meta("water_blocks_north", not north)
  H.meta("water_blocks_south", not south)

  -- And the OLD row is water now: approach it from the west bank and be
  -- refused, which is the half a crossing test cannot show.
  H.check(walkTo(RIVER_X0 - 1, OLD_ROW),
          "reached the west bank at the OLD bridge row")
  local oldRow = step("right")
  H.check(not oldRow,
          "the old row " .. OLD_ROW .. " is water now and refuses the step")
  H.meta("old_row_blocked", not oldRow)
  H.screenshot("map3-old-row-blocked")

  -- ---------------------------------------------------------------- 4 --
  -- WALK THE ROUTE THE TOOLKIT COMPUTED, step by step, from the spawn.
  --
  -- Not a greedy walk: Period II's mill stands between the east bank and the
  -- door, and a walker that heads straight for the target stops at the roof.
  -- The driver passes the analysed path as a direction string, so this run is
  -- a CHECK ON THE ANALYSIS -- if the toolkit's own route cannot be walked on
  -- hardware, it fails here and names the step.
  H.check(selectTo(MAP_I), "back to Period I to reload Period II cleanly")
  H.check(selectTo(MAP_II), "Period II reloaded at its spawn")
  H.wait(30)
  local _ms, rsx, rsy = pos()
  local wantX, wantY = string.match((ARGS and ARGS.SPAWN) or "3,12",
                                    "^(%d+),(%d+)$")
  H.checkEq(rsx, tonumber(wantX), "standing at the spawn column")
  H.checkEq(rsy, tonumber(wantY), "standing at the spawn row")

  local route = (ARGS and ARGS.ROUTE) or ""
  H.check(#route > 0, "the driver supplied an analysed route")
  local dirs = { r = "right", l = "left", u = "up", d = "down" }
  local walked = 0
  for i = 1, #route do
    local moved = step(dirs[string.sub(route, i, i)])
    if not moved then
      local _m, fx, fy = pos()
      H.check(false, "the analysed route is walkable: step " .. i
                     .. " (" .. string.sub(route, i, i) .. ") was REFUSED at ("
                     .. fx .. "," .. fy .. ")")
      break
    end
    walked = walked + 1
    if H.u8("demo_map") ~= MAP_II then break end
  end
  H.meta("route_steps_walked", walked)
  H.checkEq(walked, #route,
            "every step of the analysed route was walkable on hardware")
  H.screenshot("map3-at-the-door")
  for _ = 1, 300 do
    if H.u8("demo_map") == MAP_INTERIOR
       and H.u8("trans_pending") == 0
       and H.u8("demo_redraw") == 0
       and H.u8("fade_level") == 0 then
      break
    end
    H.wait(1)
  end
  -- The last step of the route lands ON the door, so the transition has
  -- already begun; wait for it to finish rather than pressing again.
  for _ = 1, 300 do
    if H.u8("demo_map") == MAP_INTERIOR
       and H.u8("trans_pending") == 0
       and H.u8("demo_redraw") == 0
       and H.u8("fade_level") == 0 then
      break
    end
    H.wait(1)
  end
  settle()
  local im, ix, iy = pos()
  H.checkEq(im, MAP_INTERIOR, "TRANSITION: the mill door enters the interior")
  H.meta("interior_at", ix .. "," .. iy)
  H.check(H.renderingEnabled(), "rendering is on after the transition")
  H.screenshot("map3-interior")

  for _ = 1, STEP_FRAMES - 4 do H.hold("down", 1) end
  H.release(1)
  for _ = 1, 300 do
    if H.u8("demo_map") == MAP_II
       and H.u8("trans_pending") == 0
       and H.u8("demo_redraw") == 0
       and H.u8("fade_level") == 0 then
      break
    end
    H.wait(1)
  end
  settle()
  local rm, rx, ry = pos()
  H.checkEq(rm, MAP_II, "TRANSITION: the return door comes back to Period II")
  H.checkEq(ry, RETURN_Y, "on the authored return row")
  H.meta("returned_at", rx .. "," .. ry)
  H.screenshot("map3-returned")

  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 60000)
