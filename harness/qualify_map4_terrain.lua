-- MAP-4 check F, on hardware: a map the terrain rules shaped.
--
-- WHAT THIS SETTLES. Terrain automation decides collision: the river rule
-- paints water, the bank rule paints the land beside it, a building rule
-- paints walls. Every other check of that is the toolkit agreeing with itself
-- -- the metatiles it chose, the grid it flooded, the ledger it reconciled.
-- This runs a ROM built from the export Studio promoted and asks the machine
-- to walk it:
--
--   * a road the rules shaped CARRIES the player, every square of it
--   * water the rules painted REFUSES a step
--   * a building's wall REFUSES a step
--   * the bridge still crosses
--
-- THE ITINERARY IS COMPUTED BY THE TOOLKIT and handed in as a program, so the
-- run is also a check on the analysis: if a path the toolkit says is walkable
-- cannot be walked here, this fails and says at which step. Each leg starts
-- where the previous one ended -- there is no teleport, because there is no
-- teleport in the game.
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

-- THE FIRST PRESS AFTER A SCENE LOAD IS ABSORBED -- measured, not assumed, and
-- the same thing MAP-4-R2's runtime check found. A walking step may therefore
-- press twice and says when it needed to. A BUMP never gets a second chance
-- here, because by the time one happens the player has already taken several
-- single-press steps, so a refusal is the terrain and not the pad.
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

local function bump(dir, label)
  local x0, y0 = at()
  local moved, x, y = step(dir)
  if moved then
    H.check(false, label .. ": the step was ALLOWED -- the player moved from ("
                   .. x0 .. "," .. y0 .. ") to (" .. x .. "," .. y .. ")")
    -- Put the player back, so one failure does not cascade into every leg
    -- after it reporting a position error instead of its own result.
    local back = {down = "up", up = "down", left = "right", right = "left"}
    step(back[dir])
    return false
  end
  H.check(true, label)
  return true
end

local function expect(x, y, label)
  local px, py = at()
  H.check(px == x and py == y,
          label .. ": expected to be standing at (" .. x .. "," .. y
          .. ") but am at (" .. px .. "," .. py .. ")")
end

-- The program: instructions separated by '|', fields by ':'.
--   walk:<route>:<label>:<x>,<y>     walk, then expect to be at (x,y)
--   bump:<direction>:<label>         step and require it to be REFUSED
local function runProgram(program)
  for instr in string.gmatch(program, "[^|]+") do
    local kind = string.match(instr, "^([a-z]+):")
    if kind == "walk" then
      -- PARSED FROM THE END, because a label is prose and prose contains
      -- colons. Matching the coordinates as the last field and letting the
      -- label take everything between is the only split that survives that.
      local route, label, tx, ty = string.match(
          instr, "^walk:([rldu]*):(.*):(%d+),(%d+)$")
      if route == nil then
        H.check(false, "malformed walk instruction: " .. instr)
        return
      end
      if not walk(route, label) then return end
      expect(tonumber(tx), tonumber(ty), label)
    elseif kind == "bump" then
      local dir, label = string.match(instr, "^bump:([a-z]+):(.+)$")
      if dir == nil then
        H.check(false, "malformed bump instruction: " .. instr)
        return
      end
      bump(dir, label)
    else
      H.check(false, "unknown instruction: " .. instr)
      return
    end
  end
end

local function main()
  H.check(settle(), "terrain: the first scene became ready")
  H.checkEq(H.u8("demo_map"), tonumber((ARGS and ARGS.MAP_ID) or "0"),
            "terrain: the shaped map is the scene the ROM boots into")
  -- A positive signal that the scene is really up, not merely quiet: the
  -- map's own header count. See MAP-4-R2's runtime check for why.
  for _ = 1, 600 do
    if H.u8("map_npc_count") > 0 then break end
    H.wait(1)
  end
  H.check(settle(), "terrain: the scene settled after the load")

  local sx, sy = at()
  H.log("INFO starting at (" .. sx .. "," .. sy .. ")")
  H.meta("spawn", sx .. "," .. sy)

  runProgram((ARGS and ARGS.PROGRAM) or "")

  local ex, ey = at()
  H.meta("finished_at", ex .. "," .. ey)
  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 90000)
