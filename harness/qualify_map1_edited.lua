-- MAP-1 item 6: EDITED resources, in a real ROM, under the pinned Mesen build.
--
-- MAP-0 qualified the fixture as authored. This qualifies the fixture AFTER an
-- edit has been made through the toolkit -- the Period II bridge moved from row
-- 12 to row 7 -- which is the half MAP-0 did not cover: the compiled-byte
-- comparison proved Periods I and III were untouched, but nothing had walked
-- the edited map on hardware.
--
-- EXECUTION MODE: AUTHENTIC for all movement. The only non-gameplay control is
-- the engine's own diagnostic MAP SELECTOR, used to reach maps 1 and 2 -- the
-- engine's own world qualification items use it for exactly this, because a
-- map-data test must be able to reach each map without authoring a chain of
-- transitions between them. Every crossing, every refusal and every position
-- below is the player walking.
--
-- What it establishes:
--   1. Period I (map 0) still carries at row 12 -- the edit did not reach it
--   2. Period II (map 1) REFUSES the old row-12 crossing: it is water now
--   3. Period II carries at row 7 -- the moved bridge works on hardware
--   4. Period III (map 2) carries at BOTH row 12 and row 18 -- the alternate
--      route the D3 analysis relies on is real

local MAP_I, MAP_II, MAP_III = 0, 1, 2
local SPAWN_X, SPAWN_Y = 3, 12
local BRIDGE_ROW, MOVED_ROW, FORD_ROW = 12, 7, 18
local RIVER_X0, RIVER_X1 = 14, 17

-- See qualify_map0_watermill.lua for why a step is a TAP and not a hold:
-- `H.hold` does not release, so holding across a wait runs two steps and
-- leaves the button down for the next direction. Duplicated rather than
-- shared because Mesen's Lua sandbox has no `require`.
local STEP_FRAMES = 16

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
  for _ = 1, 160 do
    local _m, x, y = pos()
    if x == tx and y == ty then return true end
    local button
    if x ~= tx then button = (tx > x) and "right" or "left"
    else button = (ty > y) and "down" or "up" end
    if not step(button) then
      -- Blocked on the direct line. Try the other axis once before giving up,
      -- which is enough to get round a single obstacle and not enough to hide
      -- a genuinely unreachable target.
      if x ~= tx and y ~= ty then
        if not step((ty > y) and "down" or "up") then return false end
      else
        return false
      end
    end
  end
  return false
end

-- Cross the four river columns on `row` from the west bank, reporting whether
-- every column was entered. The west bank cell is (RIVER_X0 - 1, row).
local function crossAt(row, label)
  H.check(walkTo(RIVER_X0 - 1, row),
          label .. ": reached the west bank at row " .. row)
  local crossed = 0
  for col = RIVER_X0, RIVER_X1 do
    local moved, _m, x = step("right")
    if moved and x == col then crossed = crossed + 1 end
  end
  local _m2, fx, fy = pos()
  H.meta(label .. "_crossed", crossed)
  H.meta(label .. "_end", fx .. "," .. fy)
  return crossed, fx, fy
end

local function selectTo(target)
  for _ = 1, 6 do
    if H.u8("demo_map") == target then return true end
    if not H.selectMap() then return false end
  end
  return H.u8("demo_map") == target
end

local function main()
  H.wait(120)

  -- ---------------------------------------------------------------- 1 --
  local m, x, y = pos()
  H.checkEq(m, MAP_I, "boots on Period I")
  H.checkEq(x, SPAWN_X, "spawns at the authored column")
  H.checkEq(y, SPAWN_Y, "spawns at the authored row")
  local crossed = crossAt(BRIDGE_ROW, "period_i_row12")
  H.checkEq(crossed, 4,
            "Period I still crosses all four river columns on row 12 -- the "
            .. "Period II edit did not reach it")
  H.screenshot("map1-period-i-crossing")

  -- ---------------------------------------------------------------- 2 --
  H.check(selectTo(MAP_II), "reached Period II with the map selector")
  H.wait(30)
  local m2, x2, y2 = pos()
  H.checkEq(m2, MAP_II, "Period II is loaded")
  H.checkEq(x2, SPAWN_X, "Period II spawns at the authored column")
  H.checkEq(y2, SPAWN_Y, "Period II spawns at the authored row")

  H.check(walkTo(RIVER_X0 - 1, BRIDGE_ROW),
          "Period II: reached the west bank at the OLD bridge row")
  local movedOld = step("right")
  local _m3, ox, oy = pos()
  H.check(not movedOld,
          "Period II REFUSES the old row-12 crossing: the edit replaced it "
          .. "with water")
  H.checkEq(ox, RIVER_X0 - 1, "the player did not enter the river")
  H.checkEq(oy, BRIDGE_ROW, "and did not leave the row")
  H.meta("period_ii_row12_blocked", not movedOld)
  H.screenshot("map1-period-ii-old-row-blocked")

  -- ---------------------------------------------------------------- 3 --
  local crossed2 = crossAt(MOVED_ROW, "period_ii_row7")
  H.checkEq(crossed2, 4,
            "Period II crosses all four river columns on row 7 -- the moved "
            .. "bridge carries on hardware")
  H.screenshot("map1-period-ii-moved-crossing")

  -- ---------------------------------------------------------------- 4 --
  H.check(selectTo(MAP_III), "reached Period III with the map selector")
  H.wait(30)
  H.checkEq(H.u8("demo_map"), MAP_III, "Period III is loaded")
  local crossed3 = crossAt(BRIDGE_ROW, "period_iii_row12")
  H.checkEq(crossed3, 4, "Period III crosses on row 12")
  local crossed4 = crossAt(FORD_ROW, "period_iii_row18")
  H.checkEq(crossed4, 4,
            "Period III ALSO crosses on row 18 -- the ford the alternate-route "
            .. "analysis depends on is real terrain, not a declaration")
  H.screenshot("map1-period-iii-ford")

  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 60000)
