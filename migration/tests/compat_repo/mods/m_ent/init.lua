local LEGACY = "m:const_stub"

-- Clean stub: nothing missing.
core.register_entity("m:stub_clean", {
    initial_properties = { physical = false, pointable = false, is_visible = false },
    on_activate = function(self)
        self.object:remove()
    end,
})

-- Sloppy stub: visible, physical, pointable is computed.
core.register_entity("m:stub_sloppy", {
    initial_properties = { physical = true, pointable = POINTABLE_FLAG },
    on_activate = function(self)
        self.object:remove()
    end,
})

-- Constant name, props unset, extra callback.
core.register_entity(LEGACY, {
    on_activate = function(self)
        self.object:remove()
    end,
    on_blast = function() end,
})

-- Foreign namespace stub with legacy top-level props, removal then re-add.
core.register_entity(":old:converter", {
    physical = false,
    pointable = false,
    is_visible = false,
    on_activate = function(self)
        local pos = self.object:get_pos()
        self.object:remove()
        core.after(0, function() core.add_entity(pos, "m:thing") end)
    end,
})

-- Real entity: removal only on a bad state, so it is not a stub.
core.register_entity("m:thing", {
    initial_properties = { physical = false },
    on_activate = function(self)
        if not self.ok then
            self.object:remove()
            return
        end
    end,
    on_step = function() end,
})

local full_def = {
    initial_properties = { physical = false },
    on_activate = function() end,
    on_step = function() end,
    get_staticdata = function() return "" end,
}
core.register_entity(":old:full", table.copy(full_def))

local dynamic_name = "m:dyn_" .. "x"
core.register_entity(dynamic_name, { on_activate = function(self) self.object:remove() end })
