-- Aim the camera, hide all overlays and hold the scene still. capture.py
-- prepends the CAM table and puts the current freeze.lua beside this file.
-- The world's own copy dates from when it was built, so do not rely on it.
local S = math.asin(1 / math.sqrt(3))

-- Replace at load time. Every source goes through these two.
core.add_particle = function() end
core.add_particlespawner = function() return -1 end

-- showcase_freeze (set by capture.py) starts it frozen; skip its chat command.
assert(loadfile(core.get_modpath(core.get_current_modname()) .. "/freeze.lua"))({
	command = function() end,
})

-- The freeze covers spin set at activation; this catches any set later.
local function still(entity)
	local props = entity.object:get_properties() -- nil once removed
	if props and props.automatic_rotate ~= 0 then
		entity.object:set_properties({ automatic_rotate = 0 })
	end
end

local function aim(p)
	p:set_physics_override({ gravity = 0, speed = 0, jump = 0 })
	p:add_velocity(-p:get_velocity()) -- gravity 0 keeps the fall speed
	p:set_pos(CAM.pos)
	p:set_look_horizontal(7 * math.pi / 4)
	p:set_look_vertical(S)
	p:set_fov(CAM.fov)
end

local function clean(p)
	for id in pairs(p:hud_get_all()) do
		p:hud_remove(id)
	end
	core.close_formspec(p:get_player_name(), "")
end

local function setup(p)
	-- zoom_fov lets the server extend its send range for a narrow view
	p:set_properties({ eye_height = 1.625, zoom_fov = CAM.zoom_fov })
	p:set_eye_offset({ x = 0, y = 0, z = 0 }, { x = 0, y = 0, z = 0 })
	p:set_camera({ mode = "first" })
	p:hud_set_flags({ hotbar = false, healthbar = false, crosshair = false,
		wielditem = false, breathbar = false, minimap = false,
		minimap_radar = false, chat = false, basic_debug = false })
	if CAM.sky then
		-- The default sky eases for a minute or more; a plain one does not.
		p:set_sky({ type = "plain", base_color = CAM.sky, clouds = false,
			fog = { fog_distance = CAM.fog_distance, fog_start = 0.99 } })
		p:set_clouds({ density = 0 })
		p:set_sun({ visible = false, sunrise_visible = false })
		p:set_moon({ visible = false })
		p:set_stars({ visible = false })
	end
	p:set_lighting()
	p:override_day_night_ratio(1)
	core.set_timeofday(0.5)
	aim(p)
end

-- capture.py writes a new sky color here between --transparent shots.
local function read_sky()
	local f = io.open(core.get_worldpath() .. "/screenshot_sky")
	if not f then return end
	local color = f:read("*a"):match("^#%x%x%x%x%x%x$") -- not half-written
	f:close()
	CAM.sky = color or CAM.sky
end

local function on_join(p)
	local name = p:get_player_name()
	local function later(delay, fn)
		core.after(delay, function()
			local player = core.get_player_by_name(name)
			if player then
				fn(player)
			end
		end)
	end
	setup(p)
	later(2, setup) -- after the game's own join handlers
	later(4, function(player)
		clean(player)
		local info = core.get_player_window_information
			and core.get_player_window_information(name)
		if info then
			-- capture.py checks this on macOS
			core.log("action", ("SCREENSHOT window %dx%d"):format(
				info.size.x, info.size.y))
		end
		core.log("action", "SCREENSHOT ready")
	end)
	local function sweep(player)
		read_sky()
		setup(player) -- games may change sky, time or camera later
		clean(player)
		for _, entity in pairs(core.luaentities) do
			still(entity) -- spin set after activation
		end
		later(0.5, sweep)
	end
	later(4.5, sweep)
end

-- This mod loads first. Register late so setup() runs after the game's own join
-- handlers, or a game that sets gravity there drops the player.
core.register_on_mods_loaded(function()
	core.register_on_joinplayer(on_join)
end)
