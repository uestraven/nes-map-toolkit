-- MAP-2 item 4: the EDITED artwork, verified from PPU data on real hardware.
--
-- WHY PPU DATA AND NOT A SCREENSHOT ALONE. A captured frame proves something
-- was drawn; it does not prove WHICH PATTERN. The toolkit's own rasteriser and
-- the toolkit's own CHR encoder could agree with each other and both be wrong.
-- So this reads the background pattern table out of the running PPU and
-- compares it, byte for byte, with the patterns the editor drew -- passed in as
-- ARGS by the driver, which took them from the tile sheet.
--
-- PPU $0000-$0FFF is the background pattern table, filled by the MMC3 from CHR
-- units 0-3. The art fixture's tileset declares NO water animation, so R0 never
-- switches and a read at $0000 + index * 16 is the live pattern for background
-- tile `index` for the whole run.
--
-- EXECUTION MODE: AUTHENTIC. Every movement is the player walking.
--
-- What it establishes:
--   1. the ROM boots the art fixture and the named tiles in the PPU are
--      EXACTLY the patterns the editor drew
--   2. the WEATHERED variant is present at its own index, and the ORIGINAL
--      riverbank is still present at its original index -- the local copy did
--      not overwrite the shared art
--   3. the wooden bridge CARRIES: all four river columns are crossed
--   4. the water BLOCKS: a step off the bridge into the river is refused
--   5. a frame is captured for the visual record

local MAP_I = 0
local SPAWN_X, SPAWN_Y = 3, 12
local BRIDGE_ROW = 12
local RIVER_X0, RIVER_X1 = 14, 17
local STEP_FRAMES = 16

-- The pattern table's base in PPU address space.
local BG_PATTERN_BASE = 0x0000
local TILE_BYTES = 16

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
    if not step(button) then return false end
  end
  return false
end

-- Read one background pattern out of the PPU and return it as lowercase hex.
local function patternHex(index)
  local out = {}
  for i = 0, TILE_BYTES - 1 do
    out[#out + 1] = string.format("%02x",
                                  H.ppu8(BG_PATTERN_BASE + index * TILE_BYTES + i))
  end
  return table.concat(out)
end

-- ARGS.TILES is "name:index:hex,name:index:hex,..." -- the patterns the editor
-- drew, so the comparison is against the SOURCE rather than against another
-- copy of this script's own arithmetic.
local function checkTiles()
  local spec = ARGS and ARGS.TILES or ""
  local n = 0
  for entry in string.gmatch(spec, "[^,]+") do
    local name, index, want = string.match(entry, "^([^:]+):(%d+):(%x+)$")
    if name == nil then
      H.check(false, "malformed TILES entry: " .. entry)
    else
      index = tonumber(index)
      local got = patternHex(index)
      H.checkEq(got, string.lower(want),
                "PPU background tile " .. index .. " is the pattern the "
                .. "editor drew for '" .. name .. "'")
      H.meta("ppu_tile_" .. name, got)
      n = n + 1
    end
  end
  H.check(n > 0, "at least one tile pattern was compared")
  H.meta("ppu_tiles_compared", n)
end

local function main()
  -- ---------------------------------------------------------------- 1 --
  H.wait(120)
  local m, x, y = pos()
  H.checkEq(m, MAP_I, "boots on Period I of the art fixture")
  H.checkEq(x, SPAWN_X, "spawns at the authored column")
  H.checkEq(y, SPAWN_Y, "spawns at the authored row")
  H.check(H.renderingEnabled(), "background and sprite rendering are enabled")
  H.screenshot("map2-boot")

  -- ------------------------------------------------------------ 1 & 2 --
  checkTiles()

  -- ---------------------------------------------------------------- 3 --
  H.check(walkTo(RIVER_X0 - 1, BRIDGE_ROW),
          "walks east along the dirt path to the west bank")
  H.screenshot("map2-west-bank")
  local crossed = 0
  for col = RIVER_X0, RIVER_X1 do
    local moved, _m, cx = step("right")
    if moved and cx == col then crossed = crossed + 1 end
  end
  H.checkEq(crossed, 4,
            "the wooden bridge carries the player across all four river "
            .. "columns")
  local _m2, bx, by = pos()
  H.checkEq(bx, RIVER_X1, "reaches the east bank")
  H.checkEq(by, BRIDGE_ROW, "without leaving the bridge row")
  H.screenshot("map2-bridge")

  -- ---------------------------------------------------------------- 4 --
  -- Step back to the middle of the bridge and try to leave it. North and south
  -- are river, so both must be refused.
  step("left")
  step("left")
  local _m3, mx, my = pos()
  H.checkEq(my, BRIDGE_ROW, "standing on the bridge")
  local north = step("up")
  H.check(not north, "a step north off the bridge is BLOCKED by the river")
  local south = step("down")
  H.check(not south, "a step south off the bridge is BLOCKED by the river")
  local _m4, fx, fy = pos()
  H.checkEq(fy, BRIDGE_ROW, "the player never left the bridge row")
  H.meta("water_blocks_north", not north)
  H.meta("water_blocks_south", not south)
  H.screenshot("map2-water-collision")

  H.meta("failures", H.failures())
end

H.mode("authentic")
H.run(main, 40000)
