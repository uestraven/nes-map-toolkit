-- MAP-4-R2 acceptance check F, on hardware: the character Studio moved.
--
-- WHAT THIS EXISTS TO SETTLE. Studio can now move a character, and every other
-- check of that is a check on the toolkit's own arithmetic -- the records it
-- wrote, the bytes it encoded, the panel it drew. None of them can say whether
-- the engine PUTS HIM THERE. This runs the ROM built from the export Studio
-- promoted and asks the running machine four questions:
--
--   1. is he at the NEW square?
--   2. is the OLD square empty -- not a second copy, not a ghost?
--   3. is he still SOLID: does a step into him get refused?
--   4. does INTERACTION still reach him, and publish HIS authored identity?
--
-- EXECUTION MODE: AUTHENTIC. The player walks the route the toolkit analysed;
-- there is no injected state, no memory write and no cheat. The only reason
-- the route is passed in rather than searched for here is that a greedy walker
-- in Lua cannot route around a cottage -- and handing the analysed path to the
-- emulator turns this into a check on the ANALYSIS too: if the toolkit's own
-- path cannot be walked on hardware, this fails and says at which step.

local STEP_FRAMES = 16
local ACT_NONE, ACT_RESOLVED = 0, 2
local ENT_FREE = 0xFF
-- The engine's own entity-table capacity, not a number written in here: the
-- arrays are ENT_MAX long and reading past them reads somebody else's RAM.
local ENT_MAX = (WORLD_NPC_PLAN and WORLD_NPC_PLAN.ent_max) or 8

local function arg2(name, dx, dy)
  local s = ARGS and ARGS[name] or ""
  local a, b = string.match(s, "^(%-?%d+),(%-?%d+)$")
  if a == nil then
    H.check(false, "malformed " .. name .. ": " .. tostring(s))
    return dx, dy
  end
  return tonumber(a), tonumber(b)
end

local MAP_ID = tonumber((ARGS and ARGS.MAP_ID) or "0")
local NEW_X, NEW_Y = arg2("NEW", 0, 0)
local OLD_X, OLD_Y = arg2("OLD", 0, 0)
local STAND_X, STAND_Y = arg2("STAND", 0, 0)
local NPC_INDEX = tonumber((ARGS and ARGS.NPC_INDEX) or "0")
local NPC_COUNT = tonumber((ARGS and ARGS.NPC_COUNT) or "0")
local ROUTE = (ARGS and ARGS.ROUTE) or ""

local function at()
  return H.u8("player_mt_x"), H.u8("player_mt_y")
end

-- READY MEANS READY. An earlier version waited only for `player_step`, read
-- the entity table while the scene was still loading, and found sixteen
-- "occupied" slots and a count of zero -- which is uninitialised RAM, not a
-- population. The scene is ready when the redraw queue is empty, the fade is
-- over and the player is standing.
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

local function stepSettle()
  for _ = 1, STEP_FRAMES + 8 do
    H.wait(1)
    if H.u8("player_step") == 0 then break end
  end
  H.wait(2)
end

-- One step, returning whether the player actually moved. A REFUSED STEP STILL
-- TURNS THE PLAYER, which is how a real player ends up facing what they walked
-- into, and is what check 4 relies on.
local function step(button)
  local x0, y0 = at()
  for _ = 1, STEP_FRAMES - 4 do H.hold(button, 1) end
  H.release(1)
  stepSettle()
  local x, y = at()
  return (x ~= x0 or y ~= y0), x, y
end

local BUTTON = {r = "right", l = "left", d = "down", u = "up"}

-- THE FIRST PRESS AFTER THE SCENE LOADS IS ABSORBED, measured rather than
-- assumed: a probe pressed down six times from the spawn and the first was
-- refused with no occupancy refusal recorded, while every press after it was
-- honoured. So a route step is allowed a second press, and says when it needed
-- one. The solidity check below does NOT get a second press -- by then ten
-- consecutive single presses have been honoured, so a refusal there is the
-- character and not the pad.
local function walkRoute()
  for i = 1, #ROUTE do
    local c = string.sub(ROUTE, i, i)
    local b = BUTTON[c]
    if b == nil then
      H.check(false, "npc-move: malformed route character " .. c)
      return false
    end
    local moved, x, y = step(b)
    if not moved then
      H.log("INFO route step " .. i .. " (" .. c .. ") was absorbed at ("
            .. x .. "," .. y .. "); pressing again")
      moved, x, y = step(b)
    end
    if not moved then
      H.check(false, "npc-move: the analysed route was refused at step " .. i
                     .. " (" .. c .. ") at (" .. x .. "," .. y .. ")")
      return false
    end
  end
  return true
end

-- Every occupied entity slot, as {index, x, y}.
local function entities()
  local out = {}
  for i = 0, ENT_MAX - 1 do
    if H.u8("ent_def", i) ~= ENT_FREE then
      out[#out + 1] = {i = i, def = H.u8("ent_def", i),
                       x = H.u8("ent_mt_x", i), y = H.u8("ent_mt_y", i)}
    end
  end
  return out
end

local function countAt(x, y)
  local n = 0
  for _, e in ipairs(entities()) do
    if e.x == x and e.y == y then n = n + 1 end
  end
  return n
end

-- act_result is a ONE-FRAME publication: interact_update clears it at the top
-- of every frame and sets it only on the frame a press resolves, so it is
-- sampled every frame from the press onward rather than looked at afterwards.
local function tapA(watch)
  watch = watch or 12
  local result, def, id, map, published = ACT_NONE, ENT_FREE, 0, 0, 0
  local function sample()
    if H.u8("act_result") ~= ACT_NONE then
      published = published + 1
      if result == ACT_NONE then
        result = H.u8("act_result")
        def = H.u8("act_def")
        id = H.u8("act_id")
        map = H.u8("act_map")
      end
    end
  end
  H.hold("a", 1)
  sample()
  H.release(1)
  sample()
  for _ = 1, watch do
    H.wait(1)
    sample()
  end
  return result, def, id, map, published
end

-- A POSITIVE SIGNAL, not the absence of activity. `demo_redraw`, `fade_level`
-- and `player_step` are all zero before the first scene has loaded at all, so
-- waiting for them to go quiet returned on frame one and read an entity table
-- that had not been initialised: eight slots of $00, which looks like eight
-- entities with identity zero, and a count of nought beside it. The map's own
-- NPC header count is the thing that says the scene is really up.
local function populated()
  for _ = 1, 600 do
    if H.u8("map_npc_count") > 0 and H.u8("ent_count") > 0 then return true end
    H.wait(1)
  end
  return false
end

local function main()
  H.check(settle(), "npc-move: the first scene became ready")
  H.checkEq(H.u8("demo_map"), MAP_ID,
            "npc-move: the village is the scene the ROM boots into")
  local up = populated()
  H.log("INFO map_npc_count " .. H.u8("map_npc_count")
        .. ", ent_count " .. H.u8("ent_count")
        .. ", ent_state " .. H.u8("ent_state")
        .. ", npc_tier2 " .. H.u8("npc_tier2"))
  H.check(up, "npc-move: the map's characters were instantiated")
  -- AND NOW A REAL QUIET. The first settle returned on frame one, before the
  -- scene existed; this one waits for the load and the fade that follow it,
  -- because input during a fade is ignored and the first walking steps were
  -- being eaten -- reported here as "the analysed route was refused".
  H.check(settle(), "npc-move: the scene settled after the load")

  -- ---- 1 and 2: where he is, and where he is not --------------------
  local list = entities()
  H.checkEq(#list, NPC_COUNT,
            "npc-move: the map instantiated every authored character")
  H.checkEq(H.u8("ent_count"), NPC_COUNT,
            "npc-move: and the engine's own count agrees")

  H.checkEq(countAt(NEW_X, NEW_Y), 1,
            "npc-move: exactly one character stands on the NEW square ("
            .. NEW_X .. "," .. NEW_Y .. ")")
  H.checkEq(countAt(OLD_X, OLD_Y), 0,
            "npc-move: and NOBODY is left on the old one ("
            .. OLD_X .. "," .. OLD_Y .. ")")

  local him = nil
  for _, e in ipairs(list) do
    if e.x == NEW_X and e.y == NEW_Y then him = e end
  end
  if him == nil then
    H.check(false, "npc-move: no entity at the new square, so there is "
                   .. "nothing left to check")
    return
  end
  H.checkEq(him.def, NPC_INDEX,
            "npc-move: and it is HIM -- the authored identity Studio moved")
  for _, e in ipairs(list) do
    H.log("INFO entity slot " .. e.i .. " def " .. e.def
          .. " at (" .. e.x .. "," .. e.y .. ")")
  end

  -- ---- 3: he is still solid -----------------------------------------
  H.check(walkRoute(), "npc-move: walked the analysed route to the square "
                       .. "beside him")
  local px, py = at()
  H.checkEq(px, STAND_X, "npc-move: standing x")
  H.checkEq(py, STAND_Y, "npc-move: standing y")

  local dx, dy = NEW_X - STAND_X, NEW_Y - STAND_Y
  local into
  if dy == 1 then into = "down" elseif dy == -1 then into = "up"
  elseif dx == -1 then into = "left" else into = "right" end

  local moved, nx, ny = step(into)
  H.check(not moved, "npc-move: stepping into him is REFUSED -- he kept his "
                     .. "solidity through the move")
  H.checkEq(nx, STAND_X, "npc-move: the player did not move x")
  H.checkEq(ny, STAND_Y, "npc-move: the player did not move y")
  -- AGAIN, so that "refused" cannot be a swallowed press.
  local moved2, mx, my = step(into)
  H.check(not moved2, "npc-move: and refused again on a second press")
  H.checkEq(mx, STAND_X, "npc-move: still has not moved x")
  H.checkEq(my, STAND_Y, "npc-move: still has not moved y")
  H.checkEq(countAt(NEW_X, NEW_Y), 1,
            "npc-move: and he was not pushed off the square by the bump")

  -- FACING IS CHECKED, because standing on the right square facing the wrong
  -- way looks identical in act_result.
  local wantDir
  if dy == 1 then wantDir = 0 elseif dy == -1 then wantDir = 1
  elseif dx == -1 then wantDir = 2 else wantDir = 3 end
  H.checkEq(H.u8("player_dir"), wantDir, "npc-move: the player faces him")
  H.checkEq(H.u8("player_step"), 0,
            "npc-move: and is standing, not mid-step")

  -- ---- 4: interaction still reaches him ------------------------------
  local result, def, id, map, published = tapA(12)
  H.checkEq(published, 1, "npc-move: one press published once")
  H.checkEq(result, ACT_RESOLVED,
            "npc-move: the press RESOLVED against a reference")
  H.checkEq(def, NPC_INDEX,
            "npc-move: and published HIS authored identity, not a neighbour's")
  H.checkEq(map, MAP_ID, "npc-move: on this map")
  H.log("INFO interaction published def " .. def .. " id " .. id
        .. " map " .. map)

  H.meta("npc_new", NEW_X .. "," .. NEW_Y)
  H.meta("npc_old", OLD_X .. "," .. OLD_Y)
  H.meta("npc_def", def)
  H.meta("npc_interact_id", id)
  H.meta("entities", #list)
  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 60000)
