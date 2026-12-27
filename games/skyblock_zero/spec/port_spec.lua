-- The ported compat (sbz_asteroids, sbz_resources, drawers) against the
-- hand-written code it replaces. The old code is read from the real source files
-- and run in a sandbox, so the comparison follows the repo. Delete this spec
-- together with the gated legacy blocks once the port is confirmed in-engine.

-- MIGRATE_SRC is the mod inside the game: <game>/mods/migrate.
local dir = assert(os.getenv("MIGRATE_SRC"), "set MIGRATE_SRC to <game>/mods/migrate")
local mods = dir .. "/.."
local factory = dofile(dir .. "/api.lua")

local FLAG = "migrate_ported_manifests"

-- Skip comparisons against Skyblock Zero sources outside that game.
local marker = io.open(mods .. "/sbz_base/init.lua", "rb")
if marker then marker:close() end
local host_it = marker and it or pending

local function read(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local text = f:read("*a")
    f:close()
    return text
end

local function must_read(path)
    return assert(read(path), "cannot read " .. path)
end

local function sorted_keys(t)
    local out = {}
    for k in pairs(t) do
        out[#out + 1] = k
    end
    table.sort(out)
    return out
end

-- Every literal register_alias(old, new) call in the given mod files.
local ALIAS_FILES = {
    "sbz_asteroids/init.lua",
    "sbz_resources/nodes.lua",
    "sbz_resources/processors_and_circuits.lua",
    "sbz_resources/stone.lua",
}

local function parse_aliases(files)
    local out = {}
    for _, file in ipairs(files) do
        local text = must_read(mods .. "/" .. file)
        for _, old, _, new in text:gmatch("register_alias%(%s*([\"'])(.-)%1%s*,%s*([\"'])(.-)%3%s*%)") do
            out[old] = new
        end
    end
    return out
end

-- Same shape as the engine: returns nil and a message on failure.
local function deserialize(text)
    local fn, err = loadstring(text)
    if not fn then return nil, err end
    setfenv(fn, {})
    local ok, value = pcall(fn)
    if not ok then return nil, value end
    return value
end

describe("ported compat", function()
    local world, fake_core, recorded

    local function asteroid_types()
        return { exists = function(name) return name == "matter_blob" or name == "emitter" end }
    end

    before_each(function()
        world = { added = {}, events = {}, logs = {}, new_obj = nil }
        recorded = { aliases = {}, entities = {} }
        fake_core = {
            registered_aliases = recorded.aliases,
            registered_entities = recorded.entities,
            deserialize = deserialize,
            register_alias = function(old, new) recorded.aliases[old] = new end,
            register_entity = function(name, def) recorded.entities[name:gsub("^:", "")] = def end,
            add_entity = function(pos, name, data)
                world.added[#world.added + 1] = { pos = pos, name = name, data = data }
                world.events[#world.events + 1] = "add"
                return world.new_obj
            end,
            log = function(level, msg) world.logs[#world.logs + 1] = level .. ": " .. msg end,
        }
    end)

    ---Run the real manifests through the real api.
    ---@param on boolean value of the gate setting
    local function load_manifests(on)
        local config = must_read(mods .. "/sbz_asteroids/config.lua")
        local env = {
            core = fake_core,
            sbz_asteroids = { asteroid_types = asteroid_types() },
        }
        setmetatable(env, { __index = _G })

        local api = factory({
            core = fake_core,
            retire = { DIG_GROUPS = {}, retire_node = function() end, retire_item = function() end },
            load = function(name) return dofile(dir .. "/" .. name .. ".lua") end,
            modnames = function() return { "drawers", "sbz_asteroids", "sbz_resources" } end,
            modpath = function(mod) return mods .. "/" .. mod end,
            read_file = read,
            load_code = function(mod)
                local text = read(mods .. "/" .. mod .. "/migrations_code.lua")
                if not text then return nil end
                local fn = assert(loadstring(text, "@" .. mod .. "/migrations_code.lua"))
                setfenv(fn, env)
                return fn()
            end,
            current_mod = function() end,
            registry = function() return {} end,
            version = 48,
            is_dev = false,
            strict = false,
            log = function(level, msg) world.logs[#world.logs + 1] = level .. ": " .. msg end,
            now = function() return 0 end,
            setting = function(name) return on and name == FLAG end,
        })
        api.start()
        return api, config
    end

    describe("gate", function()
        host_it("registers nothing while the setting is off", function()
            local api = load_manifests(false)
            assert.same({}, recorded.aliases)
            assert.same({}, recorded.entities)
            assert.equal(0, #api.entries())
            local gated = 0
            for _, f in ipairs(api._store.findings) do
                assert.equal("manifest_gated", f.code)
                gated = gated + 1
            end
            assert.equal(3, gated)
        end)

        host_it("loads every entry without findings while it is on", function()
            local api = load_manifests(true)
            assert.same({}, api._store.findings)
            assert.same({}, api._store.skipped)
            assert.equal(11 + 9 + 1 + 4, #api.entries())
        end)
    end)

    describe("aliases", function()
        host_it("cover every hand-written alias with the same target", function()
            local old = parse_aliases(ALIAS_FILES)
            assert.equal(21, #sorted_keys(old)) -- guards the parser: 12 + 9

            local api = load_manifests(true)
            local manifest, adopted = {}, {}
            for _, e in ipairs(api.entries()) do
                if e.spec.mech == "alias" then
                    for _, from in ipairs(e.froms) do
                        manifest[from] = e.to
                    end
                elseif e.kind == "adopt" and e.outcome == "alias" then
                    for _, name in ipairs(e.names) do
                        adopted[name] = true
                    end
                end
            end

            for name, target in pairs(old) do
                if adopted[name] then
                    assert.is_nil(manifest[name], name .. " is both adopted and declared")
                else
                    assert.equal(target, manifest[name], "target of " .. name)
                end
            end
            for name, target in pairs(manifest) do
                assert.equal(old[name], target, "extra or changed alias " .. name)
            end
            assert.same(manifest, recorded.aliases) -- what was registered is what was declared
        end)

        host_it("keep the adopted alias in the old code, outside the gate", function()
            local text = must_read(mods .. "/sbz_asteroids/init.lua")
            local before_gate = text:match("^(.-)\nif not sbz_asteroids.use_manifest then")
            local call = 'register_alias%("sbz_meteorites:meteorite_maker", "sbz_asteroids:asteroid_maker_off"%)'
            assert.matches(call, before_gate)
        end)
    end)

    describe("entity stubs", function()
        local ASTEROID_STUB = "sbz_meteorites:meteorite"
        local EMERGING_STUB = "sbz_meteorites:emerging_meteorite"
        local DRAWERS_STUB = "drawers:visual"

        ---Run the legacy source in a sandbox and return the entity defs it registers.
        local function old_defs(max_unloaded_time)
            local old = {}
            local env = setmetatable({
                core = {
                    deserialize = deserialize,
                    add_entity = fake_core.add_entity,
                    log = fake_core.log,
                    register_entity = function(name, def) old[name:gsub("^:", "")] = def end,
                },
                sbz_asteroids = {
                    use_manifest = false,
                    asteroid_types = asteroid_types(),
                    config = { spawn = { max_unloaded_time = max_unloaded_time } },
                },
                asteroid_types = asteroid_types(),
                ASTEROID = must_read(mods .. "/sbz_asteroids/entity.lua"):match('local ASTEROID = "([^"]+)"'),
                LEGACY_ENTITY = DRAWERS_STUB,
            }, { __index = _G })

            local function run(name, text)
                assert.is_string(text, name)
                local fn = assert(loadstring(text, "@legacy " .. name))
                setfenv(fn, env)
                fn()
            end
            local function marked(file)
                local text = must_read(mods .. "/" .. file)
                return text:match("%-%- BEGIN legacy compat[^\n]*\n(.-)\n%-%- END legacy compat")
            end
            run("entity.lua", marked("sbz_asteroids/entity.lua"))
            run("asteroid_maker.lua", marked("sbz_asteroids/asteroid_maker.lua"))
            local visuals = must_read(mods .. "/drawers/visuals.lua")
            run("visuals.lua", visuals:match("\nif not use_manifest then\n(.-)\nend\n"))
            return old
        end

        ---Activate an entity def and record everything observable.
        local function observe(def, case)
            world.added, world.events, world.logs = {}, {}, {}
            local obj = { removed = false }
            obj.get_pos = function() return (not case.no_pos) and { x = 1, y = 2, z = 3 } or nil end
            obj.get_rotation = function() return (not case.no_rot) and { x = 0, y = 1, z = 0 } or nil end
            obj.get_velocity = function() return (not case.no_vel) and { x = 4, y = 5, z = 6 } or nil end
            function obj:remove()
                self.removed = true
                world.events[#world.events + 1] = "remove"
            end

            local new = {}
            new.get_luaentity = function() return case.add ~= "no_entity" and {} or nil end
            function new:set_rotation(r) self.rotation = r end
            function new:set_velocity(v) self.velocity = v end
            world.new_obj = case.add ~= "nil" and new or nil

            local self = setmetatable({ object = obj }, { __index = def })
            def.on_activate(self, case.staticdata, case.dtime)
            return {
                events = world.events,
                added = world.added,
                rotation = new.rotation,
                velocity = new.velocity,
                kept = (not obj.removed and def.get_staticdata) and def.get_staticdata(self) or nil,
            }
        end

        local CASES = {
            { name = "plain known type", staticdata = "matter_blob", dtime = 0 },
            { name = "plain unknown type", staticdata = "bogus", dtime = 0 },
            { name = "table with a known type", staticdata = 'return {type="matter_blob"}', dtime = 0 },
            { name = "serialized string", staticdata = 'return "emitter"', dtime = 0 },
            { name = "table with an unknown type", staticdata = 'return {type="bogus"}', dtime = 0 },
            { name = "table without a type", staticdata = "return {}", dtime = 0 },
            { name = "serialized number", staticdata = "return 5", dtime = 0 },
            { name = "broken serialization", staticdata = "return {", dtime = 0 },
            { name = "table text without return", staticdata = '{type="matter_blob"}', dtime = 0 },
            { name = "empty staticdata", staticdata = "", dtime = 0 },
            { name = "nil staticdata", staticdata = nil, dtime = 0 },
            { name = "empty and unloaded", staticdata = "", dtime = 9999 },
            { name = "unloaded too long", staticdata = "matter_blob", dtime = 601 },
            { name = "unloaded exactly at the limit", staticdata = "matter_blob", dtime = 600 },
            { name = "no dtime", staticdata = "matter_blob", dtime = nil },
            { name = "no position", staticdata = "matter_blob", dtime = 0, no_pos = true },
            { name = "no rotation", staticdata = "matter_blob", dtime = 0, no_rot = true },
            { name = "no velocity", staticdata = "matter_blob", dtime = 0, no_vel = true },
            { name = "add_entity returns nil", staticdata = "matter_blob", dtime = 0, add = "nil" },
            { name = "new object has no luaentity", staticdata = "matter_blob", dtime = 0, add = "no_entity" },
            { name = "table type, add fails", staticdata = 'return {type="emitter"}', dtime = 0, add = "nil" },
        }

        local function new_defs()
            local api = load_manifests(true)
            return api, recorded.entities
        end

        host_it("meteorite: same outcome as the hand-written stub in every case", function()
            local api, new = new_defs()
            local config = must_read(mods .. "/sbz_asteroids/config.lua")
            local max_time = tonumber(config:match("max_unloaded_time = (%d+)"))
            assert.is_number(max_time)

            local entry
            for _, e in ipairs(api.entries()) do
                if e.label == "sbz_asteroids/entity sbz_meteorites:meteorite" then entry = e end
            end
            assert.equal(max_time, entry.max_unloaded_time, "manifest limit must match config.lua")
            assert.equal("sbz_asteroids:asteroid", entry.to)

            local old = old_defs(max_time)
            for _, case in ipairs(CASES) do
                local expected = observe(old[ASTEROID_STUB], case)
                local got = observe(new[ASTEROID_STUB], case)
                assert.same(expected, got, case.name)
            end
        end)

        host_it("meteorite: new stub keeps the entity when add_entity raises (old code raised)", function()
            fake_core.add_entity = function() error("boom") end
            local _, new = new_defs()
            local old = old_defs(600)
            local case = { staticdata = "matter_blob", dtime = 0 }
            assert.has_error(function() observe(old[ASTEROID_STUB], case) end)
            local got = observe(new[ASTEROID_STUB], case)
            assert.same({}, got.events)
            assert.equal("matter_blob", got.kept)
        end)

        host_it("emerging meteorite and drawers:visual: removed on activation, nothing else", function()
            local _, new = new_defs()
            local old = old_defs(600)
            for _, name in ipairs({ EMERGING_STUB, DRAWERS_STUB }) do
                for _, case in ipairs({
                    { staticdata = nil },
                    { staticdata = "" },
                    { staticdata = "anything", dtime = 5 },
                    { staticdata = "x", no_pos = true },
                }) do
                    assert.same(observe(old[name], case), observe(new[name], case), name)
                end
                assert.same({ "remove" }, observe(new[name], { staticdata = "x" }).events)
            end
        end)

        host_it("every stub the old code registered is declared (or adopted)", function()
            local api, new = new_defs()
            local old = old_defs(600)
            local adopted = {}
            for _, e in ipairs(api.entries()) do
                if e.kind == "adopt" and e.outcome == "stub" then
                    for _, name in ipairs(e.names) do
                        adopted[name] = true
                    end
                end
            end
            -- The attractor stub is in attractor.lua and is not sandboxed here: it must be adopted.
            assert.is_true(adopted["sbz_meteorites:gravitational_attractor_entity"])
            assert.same(sorted_keys(old), sorted_keys(new))
        end)
    end)

    describe("validation against the HEAD dump", function()
        local function head_registry()
            local text = read(dir .. "/../../util/migration/dumps/registry_HEAD.json")
            local ok, json = pcall(require, "dkjson")
            if not text or not ok then return nil end
            local d = json.decode(text)
            local reg = { items = {}, nodes = {}, entities = {}, aliases = {}, lbm_names = {} }
            for name in pairs(d.nodes) do
                reg.nodes[name], reg.items[name] = {}, {}
            end
            for _, key in ipairs({ "craftitems", "tools", "other_items" }) do
                for name in pairs(d[key]) do
                    reg.items[name] = {}
                end
            end
            for name in pairs(d.entities) do
                reg.entities[name] = {}
            end
            for old, new in pairs(d.aliases) do
                reg.aliases[old] = new
            end
            return reg
        end

        it("finds no errors: targets exist with the right kind, no chains, stubs carry the marker", function()
            local reg = head_registry()
            if not reg then return pending("util/migration/dumps/registry_HEAD.json or dkjson is missing") end

            local api = load_manifests(true)
            -- The manifests' own registrations replace what the old code put in the dump.
            for old, new in pairs(recorded.aliases) do
                reg.aliases[old] = new
            end
            for name, def in pairs(recorded.entities) do
                reg.entities[name] = def
            end

            local validate = dofile(dir .. "/validate.lua")
            local findings = validate.registry(api._store, reg)
            assert.same({}, validate.render(findings, "error"))
        end)
    end)
end)
