-- Node grid for testing: layout, filter parsing, batched placement and
-- the on_construct pass. Engine API (`core.*`) only: no game globals, no mod
-- dependencies. Like dump.lua it is loaded with loadfile, so it also works on
-- any release:
--   local grid = assert(loadfile(path))({ accessible_nodes = fn })
--
-- Contract: every public helper returns a table and never throws. Success is
-- `{ ok = true, ... }`, failure is `{ ok = false, reason = "..." }`, and both
-- carry `meta = { devkit_version = N, ... }`. Helpers that pick nodes also set
-- `meta.accessibility_rule`.
--
-- Layouts:
--   diagonal  (default) one sloped plane facing a body diagonal, like a pyramid
--             side: three faces of every node show and neighbors touch edges.
--             Starts at foot level and rises until no node hits terrain.
--   spiral    A flat square spiral around a center node (see CENTER_NODES), level
--             with it, with a one-node gap between nodes.
--   chains    compact block of diagonal chains.
--
-- Options (all optional):
--   accessible_nodes  function returning a list of node names. A dump module
--                     (devkit_dump_lib) works as is. Without one, or when it
--                     fails, the core rule applies: description present, not
--                     hidden from creative, unless it is a craft output.
--                     A failing adapter is recorded in `meta.adapter_error`.
--
-- Without `core` the pure helpers (parse_param, parse_pos, placeable, layout,
-- offset) still work; the registry and placement helpers fail with a reason.

local opts = ... or {}

local DEVKIT_VERSION = 2

local MAX_HEIGHT = 40
local DEFAULT_SPACING = 2
local MAX_SPACING = 8
local BATCH_MAX = 200
local TIME_BUDGET_US = 15000
local EMERGE_TIMEOUT = 30
local EMERGE_TRIES = 20
local POS_FILE = "/node_grid_positions.txt"
local MAP_LIMIT = 31000

local DEFAULT_LAYOUT = "diagonal"
local LAYOUT_SPACING = { diagonal = 1, spiral = DEFAULT_SPACING, chains = DEFAULT_SPACING }
local LAYOUT_NAMES = "diagonal, spiral, chains"
-- Diagonal: x + z distance of the first row from the viewer's feet.
local DIAGONAL_DISTANCE = 6
local LIFT_WINDOW = 64 -- heights searched per emerge
local MAX_LIFT = 512
-- Spiral center nodes of known games; the devkit_center_node setting wins.
local CENTER_NODES = { "sbz_resources:the_core" } -- Skyblock Zero

---The registered node the spiral is built around.
---@return string?
local function center_node()
    local set = core.settings and core.settings:get("devkit_center_node")
    if set and set ~= "" then return core.registered_nodes[set] and set or nil end
    for _, name in ipairs(CENTER_NODES) do
        if core.registered_nodes[name] then return name end
    end
end
local SPIRAL_MARGIN = 2 -- extra rings to replace occupied spots

local RULE_CORE = "core: description present, not hidden from creative unless craft output"
local RULE_ADAPTER = "adapter: opts.accessible_nodes"

local M = { DEVKIT_VERSION = DEVKIT_VERSION }

local VALID_DRAWTYPES = {}
for _, dt in ipairs({
    "normal", "liquid", "glasslike", "glasslike_framed", "glasslike_framed_optional", "allfaces",
    "allfaces_optional", "torchlike", "signlike", "plantlike", "firelike", "fencelike", "raillike", "nodebox",
    "mesh", "plantlike_rooted",
}) do
    VALID_DRAWTYPES[dt] = true
end

---Return the first line of an error, capped.
---@param err any
---@return string
local function short(err)
    return (tostring(err):match("^[^\n]*") or ""):sub(1, 300)
end

---@param reason any
---@return table
local function fail(reason)
    return { ok = false, reason = short(reason) }
end

---Wrap a helper so errors become `{ ok = false, reason }` and meta is always set.
---@param fn function
---@return function
local function safe(fn)
    return function(...)
        local ok, res = pcall(fn, ...)
        if not ok then res = fail(res) end
        if type(res) ~= "table" then res = fail("helper returned " .. type(res)) end
        local meta = { devkit_version = DEVKIT_VERSION }
        for k, v in pairs(res.meta or {}) do
            meta[k] = v
        end
        res.meta = meta
        return res
    end
end

---Run a caller hook without letting it break the run.
local function call(hooks, name, ...)
    local fn = hooks and hooks[name]
    if type(fn) ~= "function" then return end
    local ok, err = pcall(fn, ...)
    if not ok and core and core.log then core.log("warning", "[node_grid] hook " .. name .. ": " .. short(err)) end
end

---@param path string
---@param text string
---@return boolean
local function write_file(path, text)
    if core and core.safe_file_write then return core.safe_file_write(path, text) == true end
    local f = io.open(path, "w")
    if not f then return false end
    f:write(text)
    f:close()
    return true
end

-- Pure helpers

---Split "[layout=NAME] [filter] [spacing]"; a trailing number is the spacing.
local function parse_param(param)
    if type(param) ~= "string" then param = "" end
    local tokens, layout_name = {}, nil
    local usage = "Usage: /node_grid [layout=NAME] [filter] [spacing]"
    for tok in param:gmatch("%S+") do
        local value = tok:match("^layout=(.*)$")
        if not value then
            tokens[#tokens + 1] = tok
        elseif layout_name then
            return fail(usage)
        else
            layout_name = value
        end
    end
    layout_name = layout_name or DEFAULT_LAYOUT
    if not LAYOUT_SPACING[layout_name] then return fail("Layout must be one of: " .. LAYOUT_NAMES) end
    local spacing
    if tonumber(tokens[#tokens]) then spacing = tonumber(table.remove(tokens)) end
    if #tokens > 1 then return fail(usage) end
    spacing = spacing or LAYOUT_SPACING[layout_name]
    if spacing ~= math.floor(spacing) or spacing < 1 or spacing > MAX_SPACING then
        return fail("Spacing must be an integer from 1 to " .. MAX_SPACING)
    end
    return { ok = true, layout_name = layout_name, filter = tokens[1] or "", spacing = spacing }
end

---Split "X,Y,Z" (integers, no spaces) into a position table.
local function parse_pos(text)
    local x, y, z = tostring(text):match("^(-?%d+),(-?%d+),(-?%d+)$")
    local pos = { x = tonumber(x), y = tonumber(y), z = tonumber(z) }
    if not x or math.max(math.abs(pos.x), math.abs(pos.y), math.abs(pos.z)) > MAP_LIMIT then
        return fail(("Position must be X,Y,Z with integers within %d: %s"):format(MAP_LIMIT, tostring(text)))
    end
    return { ok = true, pos = pos }
end

---Round a caller's position; nil when it is not three finite numbers.
local function round_pos(p)
    if type(p) ~= "table" then return nil end
    local out = {}
    for _, axis in ipairs({ "x", "y", "z" }) do
        local v = p[axis]
        if type(v) ~= "number" or v ~= v or math.abs(v) > MAP_LIMIT then return nil end
        out[axis] = math.floor(v + 0.5)
    end
    return vector.new(out.x, out.y, out.z)
end

---Tell whether a node can be placed in the grid.
local function placeable(name, def)
    if type(name) ~= "string" or type(def) ~= "table" then return { ok = true, placeable = false } end
    if name == "" or name == "air" or name == "ignore" then return { ok = true, placeable = false } end
    if def.liquidtype == "flowing" then return { ok = true, placeable = false } end
    return { ok = true, placeable = VALID_DRAWTYPES[def.drawtype or "normal"] == true }
end

---Pick chain length and chains-per-row so the grid footprint is smallest.
---Chains start on a square lattice and each step is (+1,+1,+1).
local function layout(count, spacing)
    count = math.floor(tonumber(count) or 0)
    spacing = tonumber(spacing) or DEFAULT_SPACING
    local best
    for len = 1, math.min(MAX_HEIGHT, math.max(count, 1)) do
        local chains = math.ceil(count / len)
        local width = math.ceil(math.sqrt(chains))
        local extent = (width - 1) * spacing + len
        if not best or extent < best.extent or (extent == best.extent and len > best.len) then
            best = { len = len, width = width, chains = chains, extent = extent }
        end
    end
    if not best or count < 1 then best = { len = 1, width = 1, chains = 0, extent = 1 } end
    return { ok = true, len = best.len, width = best.width, chains = best.chains, extent = best.extent }
end

---Return the offset from the grid origin of the i-th node (1-based).
local function offset(lay, spacing, i)
    assert(type(lay) == "table" and tonumber(lay.len) and tonumber(lay.width), "bad layout")
    assert(lay.len >= 1 and lay.width >= 1, "bad layout")
    spacing, i = tonumber(spacing) or DEFAULT_SPACING, tonumber(i)
    assert(i and i >= 1, "bad index")
    local idx = i - 1
    local chain = math.floor(idx / lay.len)
    local step = idx % lay.len
    local cx = chain % lay.width
    local cz = math.floor(chain / lay.width)
    return { ok = true, dx = cx * spacing + step, dy = step, dz = cz * spacing + step }
end

---Offsets from the viewer's feet of a diagonal plane of `count` nodes.
---Rows fill left to right, then upward, about as many columns as rows. The
---plane rises away from the viewer: dy = |dx| + |dz| - DIAGONAL_DISTANCE.
---@param facing {x: number, z: number}? diagonal the viewer looks along, default +X+Z
local function diagonal_offsets(count, spacing, facing)
    count = math.floor(tonumber(count) or 0)
    spacing = tonumber(spacing) or LAYOUT_SPACING.diagonal
    local sx = facing and facing.x < 0 and -1 or 1
    local sz = facing and facing.z < 0 and -1 or 1
    local width = math.max(1, math.ceil(math.sqrt(count)))
    local offsets = {}
    for i = 1, count do
        local rise = math.floor((i - 1) / width) * spacing
        -- Mirror the column so rows read left to right in every quadrant.
        local side = ((i - 1) % width - math.floor((width - 1) / 2)) * spacing * sx * sz
        local depth = DIAGONAL_DISTANCE + rise
        local a = math.floor(depth / 2) + side
        offsets[i] = { dx = sx * a, dy = rise, dz = sz * (depth - a) }
    end
    return { ok = true, offsets = offsets, width = width, rows = math.ceil(count / width) }
end

---Offsets from the center of the first `count` cells of a square spiral on a
---lattice of step `spacing`: one step out along +X, then counterclockwise.
---The center cell is never returned.
local function spiral_offsets(count, spacing)
    count = math.floor(tonumber(count) or 0)
    spacing = tonumber(spacing) or LAYOUT_SPACING.spiral
    local offsets = {}
    local x, z, dx, dz = 0, 0, 1, 0
    local leg, rings = 1, 0
    while #offsets < count do
        for _ = 1, 2 do
            for _ = 1, leg do
                if #offsets >= count then break end
                x, z = x + dx, z + dz
                offsets[#offsets + 1] = { dx = x * spacing, dy = 0, dz = z * spacing }
                rings = math.max(rings, math.abs(x), math.abs(z))
            end
            dx, dz = -dz, dx
        end
        leg = leg + 1
    end
    return { ok = true, offsets = offsets, rings = rings }
end

-- Registry helpers

---@param s any
---@return string
local function strip_escapes(s)
    if type(s) ~= "string" then return "" end
    return (s:gsub("\27%b()", ""):gsub("\27%a", ""))
end

---Apply the core accessibility rule to the registered nodes.
---@return string[]
local function core_accessible()
    local list = {}
    for name, def in pairs(core.registered_nodes or {}) do
        if type(def) == "table" and not strip_escapes(def.description):match("^%s*$") then
            local groups = type(def.groups) == "table" and def.groups or {}
            local hidden = (tonumber(groups.not_in_creative_inventory) or 0) > 0
            local crafted = false
            if hidden and type(core.get_all_craft_recipes) == "function" then
                local ok, recipes = pcall(core.get_all_craft_recipes, name)
                crafted = ok and recipes ~= nil
            end
            if not hidden or crafted then list[#list + 1] = name end
        end
    end
    table.sort(list)
    return list
end

---Return sorted node names and the rule that picked them.
---@return string[] names
---@return table meta
local function pick_accessible()
    assert(core and type(core.registered_nodes) == "table", "no core registry")
    local meta = {}
    if type(opts.accessible_nodes) == "function" then
        local ok, list = pcall(opts.accessible_nodes)
        if ok and type(list) == "table" then
            local seen, names = {}, {}
            for _, name in ipairs(list) do
                if type(name) == "string" and not seen[name] then
                    seen[name] = true
                    names[#names + 1] = name
                end
            end
            table.sort(names)
            meta.accessibility_rule = RULE_ADAPTER
            return names, meta
        end
        meta.adapter_error = short(ok and "adapter returned " .. type(list) or list)
    end
    meta.accessibility_rule = RULE_CORE
    return core_accessible(), meta
end

local function accessible_nodes()
    local names, meta = pick_accessible()
    return { ok = true, names = names, meta = meta }
end

---Return the minimum and maximum corners of a list of positions.
local function bounds(positions)
    local lo, hi = vector.copy(positions[1]), vector.copy(positions[1])
    for _, p in ipairs(positions) do
        for _, axis in ipairs({ "x", "y", "z" }) do
            if p[axis] < lo[axis] then lo[axis] = p[axis] end
            if p[axis] > hi[axis] then hi[axis] = p[axis] end
        end
    end
    return lo, hi
end

---@return vector[]
local function translate(offsets, base)
    local out = {}
    for i, o in ipairs(offsets) do
        out[i] = vector.new(base.x + o.dx, base.y + o.dy, base.z + o.dz)
    end
    return out
end

local function in_map(lo, hi)
    return math.min(lo.x, lo.y, lo.z) >= -MAP_LIMIT and math.max(hi.x, hi.y, hi.z) <= MAP_LIMIT
end

---Fill positions, corners and layout data of a chains plan.
---`origin` is the minimum corner; `center` starts the area 2 nodes above its Y.
local function plan_chains(p, params, c)
    local lay = layout(#p.names, p.spacing)
    local origin
    if params.origin ~= nil then
        origin = round_pos(params.origin)
    else
        local half = math.floor(lay.extent / 2)
        origin = vector.new(c.x - half, c.y + 2, c.z - half)
    end
    local offsets = {}
    for i = 1, #p.names do
        offsets[i] = offset(lay, p.spacing, i)
    end
    p.layout = lay
    p.positions = translate(offsets, origin)
    p.origin = origin
    p.maxp = vector.new(origin.x + lay.extent, origin.y + lay.len, origin.z + lay.extent)
end

---`feet` is the node the viewer stands in (default: one above `center`).
---`origin` pins the minimum corner instead and turns the terrain lift off.
local function plan_diagonal(p, params, c, feet)
    -- A source above other nodes washes down the plane, so sources take the
    -- bottom row, which has nothing under it.
    local sources, rest = {}, {}
    for _, name in ipairs(p.names) do
        local list = core.registered_nodes[name].liquidtype == "source" and sources or rest
        list[#list + 1] = name
    end
    for _, name in ipairs(rest) do
        sources[#sources + 1] = name
    end
    p.names = sources
    local res = diagonal_offsets(#p.names, p.spacing, params.facing)
    local positions = translate(res.offsets, feet or vector.new(c.x, c.y + 1, c.z))
    local lo = bounds(positions)
    if params.origin ~= nil then
        local origin = round_pos(params.origin)
        for i, q in ipairs(positions) do
            positions[i] = vector.new(q.x + origin.x - lo.x, q.y + origin.y - lo.y, q.z + origin.z - lo.z)
        end
    end
    p.layout = { width = res.width, rows = res.rows }
    p.positions = positions
    p.origin, p.maxp = bounds(positions)
    p.lift = params.origin == nil and 0 or nil
end

---The center is The Core; spare spots replace ones that turn out occupied.
local function plan_spiral(p, _, c)
    local rings = spiral_offsets(#p.names, 1).rings + SPIRAL_MARGIN
    local spare = (2 * rings + 1) ^ 2 - 1
    local spots = translate(spiral_offsets(spare, p.spacing).offsets, c)
    local positions = {}
    for i = 1, #p.names do
        positions[i] = vector.copy(spots[i])
    end
    p.layout = { rings = rings - SPIRAL_MARGIN }
    p.positions = positions
    p.spots = spots
    p.origin, p.maxp = bounds(positions)
end

local PLANNERS = { diagonal = plan_diagonal, spiral = plan_spiral, chains = plan_chains }

---Build a placement plan: filtered placeable names and one position for each.
---`origin` and `maxp` are the corners of the area. See the plan_* helpers for
---how `center` (default 0,0,0), `feet` and `origin` place each layout. The
---spiral takes `center` as the position of The Core and refuses `origin`.
---@param params table { layout_name?, filter?, spacing?, center?, feet?, origin?, facing? }
local function plan(params)
    params = type(params) == "table" and params or {}
    local layout_name = params.layout_name or DEFAULT_LAYOUT
    if not PLANNERS[layout_name] then return fail("Layout must be one of: " .. LAYOUT_NAMES) end
    local filter = type(params.filter) == "string" and params.filter or ""
    local spacing = tonumber(params.spacing) or LAYOUT_SPACING[layout_name]
    if spacing ~= math.floor(spacing) or spacing < 1 or spacing > MAX_SPACING then
        return fail("Spacing must be an integer from 1 to " .. MAX_SPACING)
    end

    local all, meta = pick_accessible()
    local function refuse(reason) return { ok = false, reason = reason, meta = meta } end

    local spiral = layout_name == "spiral"
    local core_node = spiral and center_node()
    if spiral and not core_node then
        return refuse("The spiral layout needs a center node: set devkit_center_node.")
    end
    local names, unplaceable = {}, 0
    for _, name in ipairs(all) do
        -- The spiral is built around The Core, so never add a second one.
        if (filter == "" or name:find(filter, 1, true)) and not (spiral and name == core_node) then
            if placeable(name, core.registered_nodes[name]).placeable then
                names[#names + 1] = name
            else
                unplaceable = unplaceable + 1
            end
        end
    end
    if #names == 0 then return refuse("No placeable nodes match the filter.") end

    local c, feet = vector.new(0, 0, 0), nil
    if params.origin ~= nil then
        if spiral then return refuse("The spiral layout takes a center, not an origin.") end
        if not round_pos(params.origin) then return refuse("Bad grid origin.") end
    else
        if params.center ~= nil then c = round_pos(params.center) end
        if not c then return refuse("Bad grid center.") end
        if params.feet ~= nil then
            feet = round_pos(params.feet)
            if not feet then return refuse("Bad grid feet position.") end
        end
    end

    local p = {
        ok = true,
        layout_name = layout_name,
        filter = filter,
        spacing = spacing,
        names = names,
        unplaceable = unplaceable,
        meta = meta,
    }
    PLANNERS[layout_name](p, params, c, feet)
    if not in_map(p.origin, p.maxp) then return refuse("The grid area leaves the map.") end
    return p
end

-- Placement state; at most one job runs at a time.

---@type vector[]
local placed = {}
local run -- active placement, nil when idle
local clearing = false

local function save_positions()
    local lines = {}
    for i, p in ipairs(placed) do
        lines[i] = p.x .. " " .. p.y .. " " .. p.z
    end
    return write_file(core.get_worldpath() .. POS_FILE, table.concat(lines, "\n") .. "\n")
end

---Read the saved position list of the world; empty when there is none.
---@return vector[]
local function read_positions()
    local list = {}
    local f = io.open(core.get_worldpath() .. POS_FILE, "r")
    if not f then return list end
    for line in f:lines() do
        local x, y, z = line:match("^(-?%d+) (-?%d+) (-?%d+)$")
        local nx, ny, nz = tonumber(x), tonumber(y), tonumber(z)
        if nx and ny and nz then list[#list + 1] = vector.new(nx, ny, nz) end
    end
    f:close()
    return list
end

local function load_positions()
    for _, pos in ipairs(read_positions()) do
        placed[#placed + 1] = pos
    end
end

---Place the i-th node of a run.
local function place_one(r, i)
    local name = r.names[i]
    local pos = vector.copy(r.plan.positions[i])

    if core.get_node(pos).name ~= "air" then
        r.occupied = r.occupied + 1
        return
    end

    -- swap_node skips on_construct; set_node would run it unprotected.
    core.swap_node(pos, { name = name })
    placed[#placed + 1] = pos

    local def = core.registered_nodes[name]
    local construct = type(def) == "table" and def.on_construct
    if construct then
        local ok, err = pcall(construct, vector.copy(pos))
        if not ok then r.errors[#r.errors + 1] = { name = name, err = tostring(err), stage = "on_construct" } end
    end
end

local function finish(r)
    run = nil
    save_positions()
    call(r.hooks, "on_done", {
        ok = true,
        filter = r.filter,
        spacing = r.spacing,
        placed = #placed,
        total = r.total,
        layout_name = r.plan.layout_name,
        lift = r.plan.lift,
        origin = r.plan.origin,
        occupied = r.occupied,
        errors = r.errors,
        emerge_failed = r.emerge_failed == true,
        emerge_timed_out = r.timed_out == true,
        meta = { devkit_version = DEVKIT_VERSION, accessibility_rule = r.rule },
    })
end

local function place_step(r)
    if r ~= run then return end

    local t0 = core.get_us_time()
    local n = 0
    while r.next <= r.total do
        local ok, err = pcall(place_one, r, r.next)
        if not ok then r.errors[#r.errors + 1] = { name = r.names[r.next], err = short(err), stage = "place" } end
        r.next = r.next + 1
        n = n + 1
        if n >= BATCH_MAX or core.get_us_time() - t0 > TIME_BUDGET_US then break end
    end

    local pct = math.floor(100 * (r.next - 1) / r.total)
    if r.next <= r.total and pct >= r.report_at then
        call(r.hooks, "on_event", "progress", r, pct)
        r.report_at = pct - pct % 25 + 25
        save_positions()
    end

    if r.next > r.total then
        finish(r)
    else
        core.after(0, place_step, r)
    end
end

---Abandon a run that cannot place anything.
local function abort(r, reason)
    if r ~= run then return end
    run = nil
    call(r.hooks, "on_done", {
        ok = false,
        reason = short(reason),
        meta = { devkit_version = DEVKIT_VERSION, accessibility_rule = r.rule },
    })
end

local function start_placing(r)
    if r ~= run or r.started then return end
    r.started = true
    call(r.hooks, "on_event", "ready", r)
    place_step(r)
end

---Emerge an area, then call `done` once: when loaded, or after a timeout.
local function emerge(r, lo, hi, done)
    local called = false
    local function go()
        if called or r ~= run then return end
        called = true
        local ok, err = pcall(done)
        if not ok then abort(r, err) end
    end
    local function load(try)
        local ok = true
        core.emerge_area(lo, hi, function(_, action, remaining)
            if action == core.EMERGE_ERRORED or action == core.EMERGE_CANCELLED then ok = false end
            if remaining > 0 or called or r ~= run then return end
            if ok then return go() end
            -- Several emerge threads can cancel each other's blocks; ask again.
            if try < EMERGE_TRIES then return core.after(0.1, load, try + 1) end
            r.emerge_failed = true
            go()
        end)
    end
    load(1)
    core.after(EMERGE_TIMEOUT, function()
        if called or r ~= run then return end
        r.timed_out = true
        call(r.hooks, "on_event", "emerge_timeout", r)
        go()
    end)
end

local function is_free(pos) return core.get_node(pos).name == "air" end

---Tell whether every planned node is free when raised by `lift`.
local function fits(positions, lift)
    for _, p in ipairs(positions) do
        if not is_free(vector.new(p.x, p.y + lift, p.z)) then return false end
    end
    return true
end

---Raise a diagonal plan to the lowest height where no node hits terrain,
---searching one emerged window of heights at a time from `from`.
local function lift_and_place(r, from)
    local p = r.plan
    local lo, hi = p.origin, p.maxp
    local top = math.min(from + LIFT_WINDOW - 1, MAP_LIMIT - hi.y)
    if from > MAX_LIFT or from > top then return abort(r, "No clear space above for the grid.") end
    emerge(r, vector.new(lo.x, lo.y + from, lo.z), vector.new(hi.x, hi.y + top, hi.z), function()
        -- Unloaded nodes look occupied, so do not search a half-loaded area.
        if r.timed_out or r.emerge_failed then return start_placing(r) end
        for lift = from, top do
            if fits(p.positions, lift) then
                for _, q in ipairs(p.positions) do
                    q.y = q.y + lift
                end
                lo.y, hi.y = lo.y + lift, hi.y + lift
                p.lift = lift
                return start_placing(r)
            end
        end
        lift_and_place(r, top + 1)
    end)
end

---Move spiral nodes past occupied spots, keeping their order along the spiral.
local function skip_occupied(p)
    local used = 0
    for _, spot in ipairs(p.spots) do
        if used >= #p.names then break end
        if is_free(spot) then
            used = used + 1
            p.positions[used] = vector.copy(spot)
        end
    end
    if used > 0 then p.origin, p.maxp = bounds(p.positions) end
end

---Start a batched placement of a plan. Events go to `hooks.on_event(kind, run, pct?)`
---("ready", "progress", "emerge_timeout"); the result goes to `hooks.on_done(result)`,
---which has `ok = false` and a `reason` when no room was found. The plan's
---positions and corners are updated to where the nodes really go.
local function start(p, hooks)
    assert(core and core.emerge_area and core.swap_node, "engine API missing")
    if type(p) ~= "table" or not p.ok then return fail("no valid plan") end
    if run or clearing then return fail("A node_grid job is still running.") end
    if #placed == 0 then load_positions() end
    if #placed > 0 then return fail("A grid exists already, run /node_grid_clear first.") end

    local r = {
        hooks = hooks or {},
        plan = p,
        filter = p.filter,
        spacing = p.spacing,
        names = p.names,
        total = #p.names,
        rule = p.meta and p.meta.accessibility_rule,
        next = 1,
        report_at = 25,
        occupied = 0,
        errors = {},
        started = false,
    }
    run = r

    if p.lift then
        lift_and_place(r, 0)
    elseif p.spots then
        local lo, hi = bounds(p.spots)
        emerge(r, lo, hi, function()
            if not (r.timed_out or r.emerge_failed) then skip_occupied(p) end
            start_placing(r)
        end)
    else
        emerge(r, p.origin, p.maxp, function() start_placing(r) end)
    end
    return { ok = true, total = r.total, layout = p.layout, origin = p.origin }
end

local function clear_step(state)
    local t0 = core.get_us_time()
    local n = 0
    while state.next <= #state.list do
        local pos = state.list[state.next]
        state.next = state.next + 1

        local node = core.get_node(pos)
        if node.name == "ignore" then
            state.unloaded = state.unloaded + 1
        elseif node.name ~= "air" then
            local def = core.registered_nodes[node.name]
            local destruct = type(def) == "table" and def.on_destruct
            if destruct then
                local ok, err = pcall(destruct, vector.copy(pos))
                if not ok then
                    state.errors[#state.errors + 1] = { name = node.name, err = tostring(err), stage = "on_destruct" }
                end
            end
            -- swap_node leaves meta and timers behind.
            core.get_meta(pos):from_table({})
            core.get_node_timer(pos):stop()
            core.swap_node(pos, { name = "air" })
            state.removed = state.removed + 1
        end

        n = n + 1
        if n >= BATCH_MAX or core.get_us_time() - t0 > TIME_BUDGET_US then break end
    end

    if state.next <= #state.list then
        core.after(0, function()
            local ok, err = pcall(clear_step, state)
            if not ok then
                clearing = false
                call(state.hooks, "on_done", {
                    ok = false,
                    reason = short(err),
                    meta = { devkit_version = DEVKIT_VERSION },
                })
            end
        end)
        return
    end

    clearing = false
    os.remove(core.get_worldpath() .. POS_FILE)
    call(state.hooks, "on_done", {
        ok = true,
        removed = state.removed,
        unloaded = state.unloaded,
        errors = state.errors,
        meta = { devkit_version = DEVKIT_VERSION },
    })
end

---Remove the placed nodes in batches (cancels a running placement). The result
---goes to `hooks.on_done(result)`.
local function clear(hooks)
    assert(core and core.swap_node, "engine API missing")
    if clearing then return fail("Already clearing.") end
    run = nil
    if #placed == 0 then load_positions() end
    if #placed == 0 then return fail("Nothing to clear.") end

    local state = { list = placed, next = 1, removed = 0, unloaded = 0, errors = {}, hooks = hooks or {} }
    placed = {}
    clearing = true
    local count = #state.list
    local ok, err = pcall(clear_step, state)
    if not ok then
        clearing = false
        return fail(err)
    end
    return { ok = true, positions = count }
end

---Return the positions saved by an earlier run in this world (read-only).
local function positions()
    assert(core and core.get_worldpath, "engine API missing")
    return { ok = true, positions = read_positions() }
end

local function status()
    return { ok = true, running = run ~= nil, clearing = clearing, placed = #placed }
end

local public = {
    parse_param = parse_param,
    parse_pos = parse_pos,
    placeable = placeable,
    layout = layout,
    offset = offset,
    diagonal_offsets = diagonal_offsets,
    spiral_offsets = spiral_offsets,
    accessible_nodes = accessible_nodes,
    plan = plan,
    start = start,
    clear = clear,
    status = status,
    positions = positions,
}
for name, fn in pairs(public) do
    M[name] = safe(fn)
end

return M
