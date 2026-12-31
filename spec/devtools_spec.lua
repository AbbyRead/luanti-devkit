-- Injectable devtools and the showcase worldmod, with a stubbed core.

local dir = debug.getinfo(1, "S").source:match("^@(.*)/spec/[^/]*$") or "."

describe("devtools", function()
    local commands, items, joins, privs, settings, singleplayer

    local function load_part(name, ...)
        return assert(loadfile(dir .. "/devtools/" .. name))(...)
    end

    before_each(function()
        commands, items, joins, privs, settings, singleplayer = {}, {}, {}, {}, {}, false
        local noop = function() end
        _G.core = {
            registered_chatcommands = commands,
            registered_nodes = {},
            registered_craftitems = {},
            registered_tools = {},
            get_translator = function() return function(s) return s end end,
            get_current_modname = function() return "showcase" end,
            get_modpath = function() return "unused" end,
            get_mod_storage = function() return { get_int = function() return 0 end } end,
            registered_abms = {},
            register_chatcommand = function(name, def) commands[name] = def end,
            register_node = function(name, def) items[name] = def end,
            register_craftitem = function(name, def) items[name] = def end,
            register_tool = function(name, def) items[name] = def end,
            register_on_player_receive_fields = noop,
            register_on_leaveplayer = noop,
            register_on_joinplayer = function(fn) joins[#joins + 1] = fn end,
            register_on_mods_loaded = noop,
            register_on_shutdown = noop,
            register_globalstep = noop,
            get_all_craft_recipes = function(name) return name == "g:crafted" and {} or nil end,
            is_singleplayer = function() return singleplayer end,
            get_player_privs = function() return {} end,
            set_player_privs = function(name, p) privs[name] = p end,
            log = noop,
            settings = {
                get = function(_, k) return settings[k] end,
                get_bool = function(_, k) return settings[k] == "true" end,
            },
        }
    end)

    it("names registrations after the given mod and uses its command hook", function()
        local seen = {}
        local opts = { modname = "x", command = function(name) seen[#seen + 1] = name end }
        load_part("item_browser.lua", {}, opts)
        load_part("entity_spawner.lua", opts)
        load_part("node_tools.lua", opts)
        assert.is_not_nil(items["x:node_remover"])
        assert.is_not_nil(items["x:item_browser"])
        assert.is_not_nil(items["x:entity_spawner"])
        assert.same({ "item_browser", "entity_spawner", "entity_spawner_all", "node_remover", "place_node" }, seen)
    end)

    it("applies the core accessibility rule", function()
        core.registered_nodes["g:plain"] = { description = "Plain" }
        core.registered_nodes["g:blank"] = {}
        core.registered_nodes["g:hidden"] = { description = "H", groups = { not_in_creative_inventory = 1 } }
        core.registered_nodes["g:crafted"] = { description = "C", groups = { not_in_creative_inventory = 1 } }
        local nodes = load_part("core_registry.lua").build().nodes
        assert.is_true(nodes["g:plain"].player_accessible)
        assert.is_true(nodes["g:crafted"].player_accessible)
        assert.is_false(nodes["g:hidden"].player_accessible)
        assert.is_false(nodes["g:blank"].player_accessible)
        assert.equals("g", nodes["g:plain"].modname)
    end)

    describe("node tools", function()
        local tools

        before_each(function()
            _G.vector = {
                add = function(a, b) return { x = a.x + b.x, y = a.y + b.y, z = a.z + b.z } end,
                multiply = function(a, n) return { x = a.x * n, y = a.y * n, z = a.z * n } end,
                round = function(a)
                    return { x = math.floor(a.x + 0.5), y = math.floor(a.y + 0.5), z = math.floor(a.z + 0.5) }
                end,
            }
            tools = load_part("node_tools.lua", {})
        end)

        after_each(function() _G.vector = nil end)

        it("targets the node that far along the view", function()
            local eye = { x = 0.2, y = 1.6, z = -0.3 }
            assert.same({ x = 0, y = 2, z = 5 }, tools.target_pos(eye, { x = 0, y = 0, z = 1 }, 5))
            assert.same({ x = 0, y = -1, z = 0 }, tools.target_pos(eye, { x = 0, y = -1, z = 0 }, 3))
        end)

        it("needs a node name and a whole distance in range", function()
            assert.same({ "m:n", 7 }, { tools.parse_param(" m:n  7 ") })
            for _, bad in ipairs({ "", "m:n", "7", "m:n 0", "m:n 201", "m:n 1.5", "m:n -2", "m:n 2 x" }) do
                assert.is_nil(tools.parse_param(bad), bad)
            end
        end)
    end)

    describe("freeze", function()
        local conf, store, loaded, abm, timer, falls

        before_each(function()
            conf, store, falls = {}, {}, 0
            abm = { action = function() return "ran" end }
            timer = { on_timer = function() return false end }
            core.registered_abms = { abm }
            core.registered_nodes = { ["g:t"] = timer }
            core.registered_entities, core.luaentities = {}, {}
            core.register_chatcommand = function(name, def) commands[name] = def end
            core.check_for_falling = function() falls = falls + 1 end
            core.check_single_for_falling = function() return true end
            core.register_on_mods_loaded = function(fn) loaded = fn end
            core.register_on_shutdown = function() end
            core.serialize = function(t) return t end
            core.deserialize = function(t) return t ~= "" and t or nil end
            core.settings.has = function(_, k) return conf[k] ~= nil end
            core.settings.get = function(_, k) return conf[k] end
            core.settings.set = function(_, k, v) conf[k] = v end
            core.settings.remove = function(_, k) conf[k] = nil end
            _G.sbz_api = { enable_switching_station_globalstep = true }
        end)

        after_each(function() _G.sbz_api = nil end)

        local function load_freeze()
            local storage = {
                get_string = function(_, k) return store[k] or "" end,
                set_string = function(_, k, v) store[k] = v end,
            }
            local freeze = load_part("freeze.lua", { storage = storage })
            loaded()
            return freeze
        end

        it("holds the world and restores it", function()
            local freeze = load_freeze()
            assert.equals("ran", abm.action())
            freeze.set(true)
            assert.is_nil(abm.action())
            assert.is_true(timer.on_timer())
            core.check_for_falling()
            assert.equals(0, falls)
            assert.is_false(core.check_single_for_falling())
            assert.equals("0", conf.liquid_loop_max)
            assert.is_false(sbz_api.enable_switching_station_globalstep)
            freeze.set(false)
            assert.equals("ran", abm.action())
            assert.is_false(timer.on_timer())
            assert.is_nil(conf.liquid_loop_max)
            assert.is_true(sbz_api.enable_switching_station_globalstep)
        end)

        describe("entity spin", function()
            ---A luaentity of `def` spinning at `speed`, activated as the engine does.
            local function spawn(def, speed)
                local props = { automatic_rotate = speed }
                local entity = setmetatable({ object = {
                    get_properties = function() return props end,
                    set_properties = function(_, new)
                        for k, v in pairs(new) do props[k] = v end
                    end,
                } }, { __index = def })
                core.luaentities[#core.luaentities + 1] = entity
                entity:on_activate("data")
                return props
            end

            it("stills entities activated while frozen, until thawed", function()
                local seen
                local def = { on_activate = function(_, data) seen = data end }
                local bare = {}
                core.registered_entities = { ["g:cube"] = def, ["g:bare"] = bare }
                settings.showcase_freeze = "true"
                local freeze = load_freeze()
                local props, other = spawn(def, 0.2), spawn(bare, 1)
                assert.equals("data", seen)
                assert.equals(0, props.automatic_rotate)
                assert.equals(0, other.automatic_rotate)
                freeze.set(false)
                assert.equals(0.2, props.automatic_rotate)
                assert.equals(1, other.automatic_rotate)
            end)

            it("stills entities already active when frozen mid-session", function()
                local def = {}
                core.registered_entities = { ["g:cube"] = def }
                local freeze = load_freeze()
                local props = spawn(def, 0.2)
                assert.equals(0.2, props.automatic_rotate)
                freeze.set(true)
                assert.equals(0, props.automatic_rotate)
            end)

            it("ignores an entity that removed itself on activation", function()
                local def = {}
                core.registered_entities = { ["g:gone"] = def }
                settings.showcase_freeze = "true"
                load_freeze()
                local entity = { object = { get_properties = function() end } }
                assert.has_no.errors(function() def.on_activate(entity, "") end)
            end)
        end)

        describe("texture animations", function()
            local tmp, defs, overrides, warnings, water, sheet

            local function png(name, w, h)
                local function u32(n)
                    return string.char(math.floor(n / 16777216) % 256, math.floor(n / 65536) % 256,
                        math.floor(n / 256) % 256, n % 256)
                end
                local file = assert(io.open(tmp .. "/" .. name, "wb"))
                file:write("\137PNG\r\n\26\n", u32(13), "IHDR", u32(w), u32(h))
                file:close()
            end

            before_each(function()
                tmp = os.tmpname()
                os.remove(tmp)
                assert(os.execute("mkdir -p '" .. tmp .. "/textures'"))
                tmp = tmp .. "/textures"
                png("water.png", 16, 256)
                png("lava.png", 32, 96)
                png("big.png", 32, 32)
                water = { name = "water.png", backface_culling = false,
                    animation = { type = "vertical_frames", aspect_w = 16, aspect_h = 16, length = 2 } }
                sheet = { name = "s.png", animation = { type = "sheet_2d", frames_w = 2, frames_h = 3 } }
                defs = {
                    ["g:water"] = { tiles = { water }, special_tiles = { water, sheet } },
                    ["g:over"] = { tiles = { "a.png" },
                        overlay_tiles = { { image = "lava.png^[colorize:#f00:40", animation = water.animation } } },
                    ["g:plain"] = { tiles = { "a.png", { name = "b.png" } } },
                }
                core.registered_nodes = defs
                overrides, warnings = {}, {}
                core.override_item = function(name, redef) overrides[name] = redef end
                core.log = function(level, text)
                    if level == "warning" then warnings[#warnings + 1] = text end
                end
                core.get_game_info = function() return { path = tmp:match("(.*)/textures$") } end
                core.get_modnames = function() return {} end
                core.get_dir_list = function(dir, dirs)
                    if dirs or dir ~= tmp then return {} end
                    return { "water.png", "lava.png", "big.png" }
                end
            end)

            after_each(function() os.execute("rm -rf '" .. tmp:match("(.*)/textures$") .. "'") end)

            local function command(word)
                return select(2, commands.freeze.func("singleplayer", word))
            end

            it("loads a frozen world with the first frame of each tile", function()
                settings.showcase_freeze = "true"
                load_freeze()
                local got = overrides["g:water"]
                assert.equals("water.png^[verticalframe:16:0", got.tiles[1].name)
                assert.is_nil(got.tiles[1].animation)
                assert.is_false(got.tiles[1].backface_culling)
                assert.equals("s.png^[sheet:2x3:0,0", got.special_tiles[2].name)
                local over = overrides["g:over"]
                assert.is_nil(over.tiles)
                assert.equals("lava.png^[colorize:#f00:40^[verticalframe:3:0", over.overlay_tiles[1].name)
                assert.is_nil(over.overlay_tiles[1].image)
                assert.is_nil(overrides["g:plain"])
                -- The shared tile table is left as the game made it.
                assert.equals("water.png", water.name)
                assert.is_not_nil(water.animation)
            end)

            it("sizes composed textures by their largest layer", function()
                settings.showcase_freeze = "true"
                water.name = "(water.png^[opacity:9)^big.png"
                load_freeze()
                -- 16x256 is larger in area than 32x32.
                assert.equals(water.name .. "^[verticalframe:16:0", overrides["g:water"].tiles[1].name)
            end)

            it("leaves a tile of unknown size animated and says so", function()
                settings.showcase_freeze = "true"
                water.name = "water.png^[transformR90"
                load_freeze()
                assert.equals(water.name, overrides["g:water"].special_tiles[1].name)
                assert.is_nil(overrides["g:water"].tiles)
                assert.equals(1, #warnings)
                assert.truthy(warnings[1]:find("g:water", 1, true))
            end)

            it("tells a joining player what the textures are doing", function()
                settings.showcase_freeze = "true"
                assert.truthy(load_freeze().texture_note():find("first frame", 1, true))
            end)

            it("says textures still animate after a mid-session freeze", function()
                local freeze = load_freeze()
                command("on")
                assert.equals("Textures keep animating until the server restarts.", freeze.texture_note())
            end)

            it("has no texture note without animated nodes", function()
                defs["g:water"], defs["g:over"] = nil, nil
                settings.showcase_freeze = "true"
                assert.is_nil(load_freeze().texture_note())
            end)

            it("says that stopped textures need a restart to move again", function()
                settings.showcase_freeze = "true"
                load_freeze()
                assert.equals("World running. Textures stay still until the server restarts.", command("off"))
                assert.equals("World frozen.", command("on"))
            end)

            it("changes no definition in a running world", function()
                load_freeze()
                assert.same({}, overrides)
                assert.equals("World frozen. Textures keep animating until the server restarts.", command("on"))
                assert.same({}, overrides)
                assert.equals("World running.", command("off"))
            end)
        end)

        it("starts from the setting, then from the saved state", function()
            settings.showcase_freeze = "true"
            conf.liquid_loop_max = "500"
            local freeze = load_freeze()
            assert.is_true(freeze.is_frozen())
            freeze.set(false)
            assert.equals("500", conf.liquid_loop_max)
            assert.is_false(load_freeze().is_frozen())
        end)
    end)

    describe("light", function()
        local light

        before_each(function()
            _G.vector = {
                new = function(x, y, z) return { x = x, y = y, z = z } end,
                copy = function(a) return { x = a.x, y = a.y, z = a.z } end,
                add = function(a, n) return { x = a.x + n, y = a.y + n, z = a.z + n } end,
                subtract = function(a, n) return { x = a.x - n, y = a.y - n, z = a.z - n } end,
                combine = function(a, b, f) return { x = f(a.x, b.x), y = f(a.y, b.y), z = f(a.z, b.z) } end,
            }
            light = load_part("light.lua", { storage = {} })
        end)

        after_each(function() _G.vector = nil end)

        it("pads the grid box, or the player without a grid", function()
            local lo, hi = light.area({ { x = 0, y = 2, z = 0 }, { x = 4, y = -1, z = 1 } })
            assert.same({ x = -8, y = -9, z = -8 }, lo)
            assert.same({ x = 12, y = 10, z = 9 }, hi)
            lo = light.area({}, { x = 0, y = 0, z = 0 })
            assert.same({ x = -24, y = -24, z = -24 }, lo)
            assert.is_nil(light.area({}))
        end)

        it("cuts a box into aligned chunks that cover it once", function()
            local lo, hi = { x = -20, y = 0, z = 5 }, { x = 60, y = 3, z = 9 }
            local total = 0
            for _, c in ipairs(light.chunks(lo, hi)) do
                total = total + (c.hi.x - c.lo.x + 1) * (c.hi.y - c.lo.y + 1) * (c.hi.z - c.lo.z + 1)
            end
            assert.equals(81 * 4 * 5, total)
        end)
    end)

    describe("showcase worldmod", function()
        -- The installed worldmod holds its modules in one folder.
        local function load_showcase()
            local real = loadfile
            _G.loadfile = function(path)
                local name = path:match("^unused/(.+)$")
                if not name then return real(path) end
                return real(dir .. (name == "node_grid.lua" and "/" or "/devtools/") .. name)
            end
            local ok, err = pcall(load_part, "showcase/init.lua")
            _G.loadfile = real
            assert(ok, err)
        end

        it("prefixes commands and keeps existing ones", function()
            settings.devkit_command_prefix = "dk_"
            local own = {}
            commands.dk_node_grid = own
            load_showcase()
            assert.equals(own, commands.dk_node_grid)
            local names = { "node_grid_clear", "item_browser", "entity_spawner", "entity_spawner_all" }
            names[#names + 1] = "node_remover"
            names[#names + 1] = "place_node"
            names[#names + 1] = "freeze"
            names[#names + 1] = "light"
            for _, name in ipairs(names) do
                assert.is_not_nil(commands["dk_" .. name], name)
            end
        end)

        it("grants privileges only to the local player or server owner", function()
            settings.name = "owner"
            load_showcase()
            local function join(name)
                joins[#joins]({ get_player_name = function() return name end })
            end
            join("guest")
            join("owner")
            assert.is_nil(privs.guest)
            assert.is_true(privs.owner.server)
            singleplayer = true
            join("singleplayer")
            assert.is_true(privs.singleplayer.server)
        end)
    end)
end)
