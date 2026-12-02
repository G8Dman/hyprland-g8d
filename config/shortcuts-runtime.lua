-- Native actions stay Lua closures, including workspace and switcher state.
g8d_shortcut_overrides = {}
g8d_shortcut_owners = {}
g8d_standard_defaults = {}
local root = (os.getenv("G8D_CONFIG_DIR") or (os.getenv("HOME") .. "/.config/hyprland-g8d")) .. "/"
function g8d_load_optional(path)
    local file = io.open(path, "r")
    if not file then return end
    file:close()
    local ok, err = pcall(dofile, path)
    if not ok then io.stderr:write("g8d: ignored optional config " .. path .. ": " .. tostring(err) .. "\n") end
end
function g8d_shortcut_bind(combo, action, options)
    local modifiers = {SUPER={"Super_L","Super_R"}, CTRL={"Control_L","Control_R"}, ALT={"Alt_L","Alt_R"}, SHIFT={"Shift_L","Shift_R"}}
    local only_modifiers, names = true, {}
    for token in combo:gmatch("[^ +]+") do
        if not modifiers[token] then only_modifiers = false end
        table.insert(names, token)
    end
    if not only_modifiers then return hl.bind(combo, action, options) end
    local bindings = {}
    for _, name in ipairs(names) do
        for _, key in ipairs(modifiers[name]) do
            local opts = {}
            for k,v in pairs(options or {}) do opts[k]=v end
            opts.release = true
            table.insert(bindings, hl.bind(combo .. " + " .. key, action, opts))
        end
    end
    return bindings
end
local function combo_key(combo)
    local bits={SUPER=64,CTRL=4,ALT=8,SHIFT=1}
    local mask,keys=0,{}
    for token in combo:gmatch("[^ +]+") do
        if bits[token] then mask=mask+bits[token] else table.insert(keys,token:lower()) end
    end
    return mask .. ":" .. table.concat(keys,"+")
end
function g8d_standard_combo(id)
    local override = g8d_shortcut_overrides[id]
    return (override and override.combo) or g8d_standard_defaults[id]
end
function g8d_standard_active(id)
    local override = g8d_shortcut_overrides[id]
    local combo = g8d_standard_combo(id)
    local owner = combo and g8d_shortcut_owners[combo_key(combo)]
    return not (override and override.command) and (not owner or owner == id)
end
function g8d_bind(id, name, combo, action, options)
    g8d_standard_defaults[id] = combo
    local owner = g8d_shortcut_owners[combo_key(g8d_standard_combo(id))]
    if owner and owner ~= id then return end
    options = options or {}
    local override = g8d_shortcut_overrides[id]
    if override and override.command then
        action = hl.dsp.exec_cmd(override.command)
        -- User applications/commands run once, with the desktop unlocked.
        options = {}
        if g8d_standard_combo(id):find("mouse:", 1, true) then options.mouse = true end
    end
    options.description = "g8d-standard:" .. id
    return g8d_shortcut_bind(g8d_standard_combo(id), action, options)
end

g8d_load_optional(root .. "shortcuts.lua")
