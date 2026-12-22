-- MAP-5's primary acceptance scenario, on hardware.
--
-- A village Studio created, a house Studio built, an interior Studio created,
-- a paired door Studio linked across both maps, a resident Studio placed and
-- gave an interaction identity to. Compiled into a ROM and walked:
--
--   1. start in the village, on the square the designer chose
--   2. walk to the door and CROSS IT
--   3. verify the interior map id AND the arrival coordinates
--   4. walk to the resident, face them, press A
--   5. verify the published identity is THAT resident's and not a neighbour's
--   6. leave through the return door
--   7. verify the exterior map id and the arrival coordinates
--   8. cross again, to prove the crossing is repeatable and does not loop
--
-- INTERACTION IDENTITY IS VERIFIED INDEPENDENTLY OF DIALOGUE DISPLAY, because
-- there is no dialogue display: `act_id` is published and nothing in this
-- engine reads it further. This harness asserts the publication and asserts
-- nothing about text, which is the honest extent of what the engine does.
--
-- THE RE-ARM RULE is what makes step 8 meaningful. A trigger fires only while
-- `trans_armed` is set; crossing clears it; completing a step onto a square
-- that is NOT a trigger sets it again. So the player arrives standing on the
-- return door and NOTHING FIRES until they step off -- and this run proves
-- that by arriving, waiting, and checking the map has not changed.
--
-- EXECUTION MODE: AUTHENTIC. No injected state, no memory write, no cheat.

local STEP_FRAMES = 16
local ACT_NONE, ACT_NO_REF, ACT_RESOLVED = 0, 1, 2

local function at() return H.u8("player_mt_x"), H.u8("player_mt_y") end
local function mapId() return H.u8("demo_map") end

local function settle()
  for _ = 1, 480 do
    H.wait(1)
    if H.u8("demo_redraw") == 0 and H.u8("fade_level") == 0
       and H.u8("player_step") == 0 and H.u8("trans_pending") == 0 then
      H.wait(2)
      return true
    end
  end
  return false
end

-- One step. Returns moved, x, y -- and the map, because a step onto a door
-- changes the scene and the caller needs to know that happened.
local function step(button)
  local m0, x0, y0 = mapId(), H.u8("player_mt_x"), H.u8("player_mt_y")
  for _ = 1, STEP_FRAMES - 4 do
    H.hold(button, 1)
    if mapId() ~= m0 then break end
  end
  H.release(1)
  for _ = 1, STEP_FRAMES + 12 do
    H.wait(1)
    if mapId() ~= m0 then break end
    if H.u8("player_step") == 0 then break end
  end
  if mapId() ~= m0 then settle() else H.wait(2) end
  local x, y = at()
  return (x ~= x0 or y ~= y0 or mapId() ~= m0), x, y
end

local BUTTON = {r = "right", l = "left", d = "down", u = "up"}

-- The first press after a scene load is absorbed -- measured in MAP-4-R2's
-- runtime check. A walking step may press twice and says when it needed to.
local function walk(route, label, stopOnMapChange)
  local m0 = mapId()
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
                     .. ") standing at (" .. x .. "," .. y .. ") on map "
                     .. mapId())
      return false
    end
    if stopOnMapChange and mapId() ~= m0 then
      H.log("INFO " .. label .. ": crossed after " .. i .. " step(s)")
      return true
    end
  end
  return true
end

-- act_result is a ONE-FRAME publication: sampled every frame from the press.
local function tapA(watch)
  watch = watch or 12
  local result, def, id, map, published = ACT_NONE, 0xFF, 0, 0, 0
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
  for _ = 1, watch do H.wait(1); sample() end
  return result, def, id, map, published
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

local function num(name, dflt)
  return tonumber((ARGS and ARGS[name]) or dflt)
end

local function main()
  H.check(settle(), "roundtrip: the first scene became ready")

  -- ---- 1: the village, and the start the designer chose ----------------
  local village = num("VILLAGE_ID", "0")
  local interior = num("INTERIOR_ID", "1")
  H.checkEq(mapId(), village, "roundtrip: the ROM boots into the village")

  -- THE POSITION IS READ AFTER THE SCENE IS REALLY UP, not before. The first
  -- settle returns on frame one -- `demo_redraw`, `fade_level`, `player_step`
  -- and `trans_pending` are ALL zero before any scene exists -- so reading
  -- the player then reports (0,0), which is uninitialised RAM and not a
  -- starting position. Waiting for rendering to be enabled is the positive
  -- signal that a scene has actually been composed.
  for _ = 1, 600 do
    if H.u8("ppu_mask") ~= 0 then break end
    H.wait(1)
  end
  H.check(settle(), "roundtrip: the village settled")

  local sx, sy = arg2("START")
  local px, py = at()
  H.checkEq(px, sx, "roundtrip: the player starts on the chosen column")
  H.checkEq(py, sy, "roundtrip: and the chosen row")
  H.log("INFO village start (" .. px .. "," .. py .. ")")

  -- ---- 2 and 3: cross into the house -----------------------------------
  H.check(walk((ARGS and ARGS.TO_DOOR) or "", "roundtrip: walked to the door",
               true),
          "roundtrip: reached the door")
  if mapId() == village then
    -- Standing beside it; the last step onto it is the crossing.
    local dir = (ARGS and ARGS.INTO_DOOR) or "up"
    step(dir)
    settle()
  end
  H.checkEq(mapId(), interior, "roundtrip: INSIDE -- the interior map loaded")
  local ix, iy = arg2("ARRIVE_IN")
  local ax, ay = at()
  H.checkEq(ax, ix, "roundtrip: arrived on the authored column")
  H.checkEq(ay, iy, "roundtrip: and the authored row")
  H.log("INFO inside at (" .. ax .. "," .. ay .. ") on map " .. mapId())
  H.meta("arrive_in", ax .. "," .. ay)

  -- THE RE-ARM RULE: standing on the return door, nothing fires.
  for _ = 1, 40 do H.wait(1) end
  H.checkEq(mapId(), interior,
            "roundtrip: standing on the return door does NOT bounce back -- "
            .. "the crossing disarmed it")

  -- ---- 4 and 5: the resident, and WHICH resident -----------------------
  H.check(walk((ARGS and ARGS.TO_NPC) or "", "roundtrip: walked to the "
               .. "resident"),
          "roundtrip: reached the resident")
  local nx, ny = arg2("STAND_BY_NPC")
  local bx, by = at()
  H.checkEq(bx, nx, "roundtrip: standing beside them, column")
  H.checkEq(by, ny, "roundtrip: and row")

  -- Bump into them to face them: a refused step still assigns player_dir,
  -- which is how a real player ends up facing somebody they walked into.
  local face = (ARGS and ARGS.FACE_NPC) or "up"
  local moved = step(face)
  H.check(not moved,
          "roundtrip: the resident is SOLID -- stepping into them is refused")
  local wantDir = ({down = 0, up = 1, left = 2, right = 3})[face]
  H.checkEq(H.u8("player_dir"), wantDir, "roundtrip: facing them")
  H.checkEq(H.u8("player_step"), 0, "roundtrip: standing, not mid-step")

  local result, def, id, map, published = tapA(12)
  H.checkEq(published, 1, "roundtrip: one press published once")
  H.checkEq(result, ACT_RESOLVED,
            "roundtrip: it RESOLVED against an authored reference")
  H.checkEq(def, num("NPC_INDEX", "0"),
            "roundtrip: and it is the right resident, by authored identity")
  H.checkEq(id, num("INTERACT_ID", "1"),
            "roundtrip: publishing THEIR interaction id")
  H.checkEq(map, interior, "roundtrip: on the interior map")
  H.log("INFO interaction: result " .. result .. " def " .. def
        .. " id " .. id .. " map " .. map)
  H.meta("interact_def", def)
  H.meta("interact_id", id)
  -- WHAT IS NOT ASSERTED, and the omission is deliberate: no text. This
  -- engine publishes the identity and has no dialogue interpreter, so a
  -- harness that checked for a line would be checking for a thing the
  -- engine never promised.
  H.meta("dialogue_displayed", "not applicable -- no dialogue interpreter")

  -- ---- 6 and 7: back out --------------------------------------------
  H.check(walk((ARGS and ARGS.TO_RETURN) or "", "roundtrip: walked to the "
               .. "return door", true),
          "roundtrip: reached the return door")
  if mapId() == interior then
    local dir = (ARGS and ARGS.INTO_RETURN) or "down"
    step(dir)
    settle()
  end
  H.checkEq(mapId(), village, "roundtrip: OUT -- back in the village")
  local rx, ry = arg2("ARRIVE_OUT")
  local ox, oy = at()
  H.checkEq(ox, rx, "roundtrip: arrived outside on the authored column")
  H.checkEq(oy, ry, "roundtrip: and the authored row")
  H.meta("arrive_out", ox .. "," .. oy)
  for _ = 1, 40 do H.wait(1) end
  H.checkEq(mapId(), village,
            "roundtrip: and standing on the outside door does not bounce "
            .. "back in either")

  -- ---- 8: do it again, to prove it is repeatable ----------------------
  local again = (ARGS and ARGS.REPEAT_IN) or (ARGS and ARGS.INTO_DOOR) or "up"
  step(again)
  settle()
  -- THIS STEP IS THE ONE THAT SETTLES THE RULE, and it disagrees with the
  -- comment block above `trans_check`. That comment describes a `trans_armed`
  -- flag disarmed by a crossing and re-armed by a step onto a non-trigger;
  -- under that rule this single step, which lands directly on a trigger,
  -- could not fire. The code reads `trans_sup_*` instead, which suppresses
  -- THE ARRIVAL SQUARE ONLY, so leaving it is enough. The engine fires here.
  H.checkEq(mapId(), interior,
            "roundtrip: the crossing REPEATS -- one step off the suppressed "
            .. "arrival square onto the trigger is enough, which is what "
            .. "player.s actually does")
  local a2x, a2y = at()
  H.checkEq(a2x, ix, "roundtrip: arriving at the same column each time")
  H.checkEq(a2y, iy, "roundtrip: and the same row")

  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 120000)
