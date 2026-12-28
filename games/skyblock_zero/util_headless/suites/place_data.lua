-- Positions shared by the place_seed and place_check suites (util_headless/placement.py).
-- Meteorites sit beyond the attractor radius (200), or they would be pulled around.
local function at(x, y, z) return { x = x, y = y, z = z } end

local data = {
    -- meteorite staticdata as an old world can hold it
    meteorites = {
        { key = "valid", pos = at(-240, 20, -240), data = "matter_blob" },
        { key = "table", pos = at(-230, 20, -240), data = 'return {type="emitter"}' },
        { key = "empty", pos = at(-220, 20, -240), data = "" },
        { key = "garbage", pos = at(-210, 20, -240), data = "garbage" },
    },
    emerging = at(-200, 20, -240),
    attractor = at(30, 4, 30),
    repulsor = at(36, 4, 30),
    orphan = at(42, 4, 30),
    screen = at(0, 4, 20),
    drawer = at(6, 4, 20),
    chest = at(12, 4, 20),
    drop = at(18, 5, 20),
    tool_meta = "kept by placement",
}

-- Emerge and forceload every position, then call done(). A block must be in
-- memory before forceloading can activate its objects.
function data.load(done)
    local spots = {}
    for _, value in pairs(data) do
        if type(value) == "table" and value.x then spots[#spots + 1] = value end
    end
    for _, m in ipairs(data.meteorites) do spots[#spots + 1] = m.pos end
    local pending = #spots
    for _, p in ipairs(spots) do
        core.emerge_area(p, p, function(_, _, remaining)
            if remaining > 0 then return end
            core.forceload_block({ x = math.floor(p.x / 16) * 16, y = math.floor(p.y / 16) * 16,
                z = math.floor(p.z / 16) * 16 }, true)
            pending = pending - 1
            -- Forceloaded blocks activate on the next active block update (2 s).
            if pending == 0 then core.after(3, done) end
        end)
    end
end

return data
