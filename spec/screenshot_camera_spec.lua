describe("screenshot camera mod", function()
    local saved, saved_loadfile, path, opts, joins, loaded

    before_each(function()
        saved, saved_loadfile = _G.core, _G.loadfile
        joins, loaded = {}, {}
        _G.core = {
            get_current_modname = function() return "zz_screenshot" end,
            get_modpath = function() return "mod" end,
            add_particle = function() error("particle sent") end,
            add_particlespawner = function() error("spawner sent") end,
            register_on_joinplayer = function(fn) joins[#joins + 1] = fn end,
            register_on_mods_loaded = function(fn) loaded[#loaded + 1] = fn end,
        }
        local camera = assert(saved_loadfile("devtools/screenshot/camera.lua"))
        _G.loadfile = function(name)
            path = name
            return function(o) opts = o end
        end
        camera()
    end)

    after_each(function() _G.core, _G.loadfile = saved, saved_loadfile end)

    it("joins after mods that load later, so its gravity wins", function()
        local game = function() end
        core.register_on_joinplayer(game)
        for _, fn in ipairs(loaded) do fn() end
        assert.equals(2, #joins)
        assert.equals(game, joins[1])
    end)

    it("drops particles and spawners", function()
        core.add_particle({})
        assert.equals(-1, core.add_particlespawner({}))
    end)

    it("loads the current freeze without its command", function()
        assert.equals("mod/freeze.lua", path)
        assert.is_function(opts.command)
    end)
end)
