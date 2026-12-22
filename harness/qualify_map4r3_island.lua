-- MAP-4-R3 check B, on hardware: the island a designer drew, and the square
-- they chose for the player.
--
-- WHAT THIS SETTLES. Studio now refuses to invent a starting position, and the
-- designer places one by clicking a walkable square. Every other check of that
-- is the toolkit agreeing with itself. This runs a ROM built from the export
-- Studio promoted, from a project Studio CREATED, and asks the machine:
--
--   1. does the player actually start on the chosen cell?
--   2. can they walk on the land that was drawn?
--   3. is the water that was never painted over still refusing a step?
--
-- The map is a blank water map with an island of grass in the middle of it, so
-- (2) and (3) are the whole of its collision: there is nothing else on it.
--
-- EXECUTION MODE: AUTHENTIC. No injected state, no memory write, no cheat.

local STEP_FRAMES = 16

local function at() return H.u8("player_mt_x"), H.u8("player_mt_y") end

local function settle()
  for _ = 1, 480 do
    H.wait(1)
    if H.u8("demo_redraw") == 0 and H.u8("fade_level") == 0
       and H.u8("player_step") == 0 then
      H.wait(2)
      return true
    end
  end
  return false
end

local function step(button)
  local x0, y0 = at()
  for _ = 1, STEP_FRAMES - 4 do H.hold(button, 1) end
  H.release(1)
  for _ = 1, STEP_FRAMES + 8 do
    H.wait(1)
    if H.u8("player_step") == 0 then break end
  end
  H.wait(2)
  local x, y = at()
  return (x ~= x0 or y ~= y0), x, y
end

local BUTTON = {r = "right", l = "left", d = "down", u = "up"}

-- THE FIRST PRESS AFTER A SCENE LOAD IS ABSORBED -- measured in MAP-4-R2's
-- runtime check, not assumed. A walking step may press twice and says when it
-- needed to; a BUMP never gets a second chance, because by then several
-- single presses have been honoured and a refusal is the terrain.
local function walk(route, label)
  for i = 1, #route do
    local c = string.sub(route, i, i)
    local b = BUTTON[c]
    if b == nil then
      H.check(false, label .. ": malformed route character " .. c)
      return false
    end
    local moved, x, y = step(b)
    if not moved then
      H.log("INFO " .. label .. " step " .. i .. " (" .. c
            .. ") was absorbed at (" .. x .. "," .. y .. "); pressing again")
      moved, x, y = step(b)
    end
    if not moved then
      H.check(false, label .. ": refused at step " .. i .. " (" .. c
                     .. ") standing at (" .. x .. "," .. y .. ")")
      return false
    end
  end
  H.check(true, label)
  return true
end

local function arg2(name)
  local s = ARGS and ARGS[name] or ""
  local a, b = string.match(s, "^(%-?%d+),(%-?%d+)$")
  if a == nil then
    H.check(false, "malformed " .. name .. ": " .. tostring(s))
    return 0, 0
  end
  return tonumber(a), tonumber(b)
end

local function main()
  H.check(settle(), "island: the first scene became ready")
  H.checkEq(H.u8("demo_map"), tonumber((ARGS and ARGS.MAP_ID) or "0"),
            "island: the new project's map is the scene the ROM boots into")
  H.check(settle(), "island: the scene settled after the load")

  -- ---- 1: the player starts where the DESIGNER put them ---------------
  local sx, sy = arg2("START")
  local px, py = at()
  H.checkEq(px, sx, "island: the player starts on the chosen column")
  H.checkEq(py, sy, "island: and the chosen row")
  H.log("INFO started at (" .. px .. "," .. py .. ")")
  H.meta("start", px .. "," .. py)

  -- ---- 2: the land that was drawn carries ------------------------------
  H.check(walk((ARGS and ARGS.LAND) or "",
               "island: walked across the land that was drawn"),
          "island: the drawn land is walkable")
  local lx, ly = arg2("LAND_END")
  H.checkEq(at(), lx, "island: arrived at the expected column")
  local _ax, ay = at()
  H.checkEq(ay, ly, "island: and the expected row")

  -- ---- 3: the water that was never painted REFUSES ---------------------
  -- The player is now standing at the island's edge; one step outward is sea.
  local dir = (ARGS and ARGS.INTO_WATER) or "right"
  local bx, by = at()
  local moved, nx, ny = step(dir)
  H.check(not moved,
          "island: stepping into the water is REFUSED -- it was never "
          .. "painted over and the engine agrees")
  H.checkEq(nx, bx, "island: the player did not move x")
  H.checkEq(ny, by, "island: nor y")
  local again = step(dir)
  H.check(not again, "island: and refused again on a second press")

  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 90000)
