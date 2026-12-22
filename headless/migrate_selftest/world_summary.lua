-- Pure helpers for suite `world_grid`: skip reasons and the per-tag summary.
-- No engine globals, so busted can test this with fakes. The summary is the
-- contract read by tools/headless/world_scan.py (`format` bumps on change).

local M = { FORMAT = 2 }

M.SETTLE_DEFAULT = 2
M.SETTLE_MAX = 30
M.SCOPES = { accessible = true, all = true }
M.MAX_LATE_ERRORS = 5
M.MAX_REOPEN_LISTED = 20

M.MAX_LISTED = 100 -- cap per list; counts stay exact

---Return why a registered node cannot go in the grid, or nil if it can.
---@param def table? registered node definition
---@param placeable boolean? result of grid.placeable()
---@return string?
function M.skip_reason(def, placeable)
    if type(def) ~= "table" then return "not registered" end
    if placeable then return nil end
    if def.liquidtype == "flowing" then return "flowing liquid" end
    return "drawtype " .. tostring(def.drawtype or "normal") .. " not placeable"
end

---Split accessible names into placed candidates and skipped ones.
---@param names string[] accessible node names
---@param registered table name -> def
---@param is_placeable fun(name: string, def: table?): boolean
---@return string[] candidates
---@return table[] skipped sorted { name, reason }
function M.split(names, registered, is_placeable)
    local candidates, skipped = {}, {}
    for _, name in ipairs(names) do
        local def = registered[name]
        local reason = M.skip_reason(def, def ~= nil and is_placeable(name, def))
        if reason then
            skipped[#skipped + 1] = { name = name, reason = reason }
        else
            candidates[#candidates + 1] = name
        end
    end
    table.sort(skipped, function(a, b) return a.name < b.name end)
    return candidates, skipped
end

local function capped(list)
    local out = {}
    for i = 1, math.min(#list, M.MAX_LISTED) do
        out[i] = list[i]
    end
    return out, #list > M.MAX_LISTED
end

---Build the summary table.
---@param i table { accessible, skipped, placed, occupied, errors, vanished,
---  devkit_version, rule, adapter_error?, dump_extra_error?, emerge_failed?, emerge_timed_out?,
---  game_version?, engine?, settle?, scope?, layout?, origin?, maxp?, late_error_count?, late_errors?,
---  late_meta? }
---@return table
function M.build(i)
    local skipped, skipped_cut = capped(i.skipped or {})
    local errors, errors_cut = capped(i.errors or {})
    local vanished, vanished_cut = capped(i.vanished or {})
    local late_meta, late_meta_cut = capped(i.late_meta or {})
    local late_errors = {}
    for n = 1, math.min(#(i.late_errors or {}), M.MAX_LATE_ERRORS) do
        late_errors[n] = i.late_errors[n]
    end
    local emerge_failed = i.emerge_failed == true
    local timed_out = i.emerge_timed_out == true
    local bad = emerge_failed or timed_out or (i.placed or 0) == 0 or i.dump_extra_error ~= nil
    local outcome = bad and "unsupported" or "ok"
    return {
        format = M.FORMAT,
        outcome = outcome,
        devkit_version = i.devkit_version,
        accessibility_rule = i.rule or "unknown",
        adapter_error = i.adapter_error,
        dump_extra_error = i.dump_extra_error,
        game_version = i.game_version,
        engine = i.engine,
        accessible = i.accessible or 0,
        placed = i.placed or 0,
        occupied = i.occupied or 0,
        skipped_count = #(i.skipped or {}),
        skipped = skipped,
        skipped_truncated = skipped_cut,
        construct_error_count = #(i.errors or {}),
        construct_errors = errors,
        construct_errors_truncated = errors_cut,
        vanished_count = #(i.vanished or {}),
        vanished = vanished,
        vanished_truncated = vanished_cut,
        settle = i.settle or M.SETTLE_DEFAULT,
        scope = i.scope or "accessible",
        layout = i.layout,
        origin = i.origin,
        maxp = i.maxp,
        late_error_count = i.late_error_count or 0,
        late_errors = late_errors,
        late_meta_count = #(i.late_meta or {}),
        late_meta = late_meta,
        late_meta_truncated = late_meta_cut,
        emerge_failed = emerge_failed,
        emerge_timed_out = timed_out,
    }
end

---Parse suite words (`settle=SECONDS`, `scope=accessible|all`, `filter=SUBSTRING`,
---`layout=NAME`, `center=X,Y,Z` or `origin=X,Y,Z`; the grid module checks the position text).
---@param words string[]?
---@return table? args { settle, scope, filter?, layout?, center?, origin? }
---@return string? err
function M.parse_args(words)
    local out = { settle = M.SETTLE_DEFAULT, scope = "accessible" }
    for _, word in ipairs(words or {}) do
        local key, val = word:match("^(%w+)=(.*)$")
        if key == "settle" then
            if not val:match("^%d+$") or tonumber(val) > M.SETTLE_MAX then
                return nil, "settle must be an integer 0.." .. M.SETTLE_MAX .. ": " .. word
            end
            out.settle = tonumber(val)
        elseif key == "filter" then
            if not val:match("^[%w_:]+$") then return nil, "filter must be letters, digits, _ or :: " .. word end
            out.filter = val
        elseif key == "scope" then
            if not M.SCOPES[val] then return nil, "scope must be accessible or all: " .. word end
            out.scope = val
        elseif key == "layout" then
            if not val:match("^%l+$") then return nil, "layout must be a layout name: " .. word end
            out.layout = val
        elseif key == "center" or key == "origin" then
            if not val:match("^%-?%d+,%-?%d+,%-?%d+$") then return nil, key .. " must be X,Y,Z integers: " .. word end
            if out.center or out.origin then return nil, "give one center= or origin=: " .. word end
            out[key] = val
        else
            return nil, "unknown argument: " .. word
        end
    end
    return out
end

---Count ERROR lines after line `from` of a log; return the count and the first few.
---@param lines string[]
---@param from integer? lines already seen (default 0)
---@return integer count
---@return string[] first
function M.error_lines(lines, from)
    local count, first = 0, {}
    for n = (from or 0) + 1, #lines do
        if lines[n]:find("ERROR[", 1, true) then
            count = count + 1
            if #first < M.MAX_LATE_ERRORS then first[#first + 1] = lines[n]:sub(1, 200) end
        end
    end
    return count, first
end

---List names whose meta flag turned on between two snapshots.
---@param names string[]
---@param before boolean[]
---@param after boolean[]
---@return table[] { name }
function M.late_meta(names, before, after)
    local out = {}
    for n, name in ipairs(names) do
        if not before[n] and after[n] then out[#out + 1] = { name = name } end
    end
    return out
end

---Render "x y z name" lines, one per node.
---@param nodes table[] { x, y, z, name }
---@return string
function M.format_nodes(nodes)
    local lines = {}
    for n, v in ipairs(nodes) do
        lines[n] = v.x .. " " .. v.y .. " " .. v.z .. " " .. v.name
    end
    return table.concat(lines, "\n") .. "\n"
end

---Parse the text made by format_nodes; bad lines are skipped.
---@param text string
---@return table[] nodes
function M.parse_nodes(text)
    local out = {}
    for line in (text or ""):gmatch("[^\r\n]+") do
        local x, y, z, name = line:match("^(-?%d+) (-?%d+) (-?%d+) (%S+)$")
        if x then out[#out + 1] = { x = tonumber(x), y = tonumber(y), z = tonumber(z), name = name } end
    end
    return out
end

---Compare expected nodes with the names found after a reopen.
---@param expected table[] { name }
---@param found (string|false)[] node names, same order (false when unreadable)
---@return table report
function M.reopen_report(expected, found)
    local r = { expected = #expected, persisted = 0, changed = 0, missing = 0, changed_list = {}, missing_list = {} }
    for n, want in ipairs(expected) do
        local got = found[n]
        if got == want.name then
            r.persisted = r.persisted + 1
        elseif not got or got == "air" or got == "ignore" then
            r.missing = r.missing + 1
            if #r.missing_list < M.MAX_REOPEN_LISTED then
                r.missing_list[#r.missing_list + 1] = { name = want.name, to = got or "unreadable" }
            end
        else
            r.changed = r.changed + 1
            if #r.changed_list < M.MAX_REOPEN_LISTED then
                r.changed_list[#r.changed_list + 1] = { name = want.name, to = got }
            end
        end
    end
    return r
end

---Return the reason a reopen report makes the run unsupported, or nil.
---@param r table
---@return string?
function M.reopen_failure(r)
    if r.emerge_failed then return "emerge failed" end
    if r.emerge_timed_out then return "emerge timed out" end
    if r.expected == 0 then return "no expected nodes" end
end

---Return the reason a summary makes the run unsupported, or nil.
---@param s table
---@return string?
function M.failure(s)
    if s.dump_extra_error then return "dump_extra: " .. s.dump_extra_error end
    if s.emerge_failed then return "emerge failed" end
    if s.emerge_timed_out then return "emerge timed out" end
    if s.placed == 0 then return "no node was placed" end
end

return M
