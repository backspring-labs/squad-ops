-- The harness's map program (SIP-0117 R5.39, #3332): what one play session holds, read in its
-- Server or Client datamodel, for the place's map. It reads only. Its input is PAYLOAD,
-- hex-encoded JSON in place of the token below:
--   { context, snapshot, offset, max_chars, release }
-- The first call of a snapshot walks the session and keeps its entries in _G under that
-- snapshot's id. Each call answers the entries from `offset` until `max_chars` would be passed
-- (at least one), with the total and the next offset. `release` clears the kept entries. It
-- answers { wrong_context = <why> } when it runs somewhere other than the context it names.
--
-- Each entry is JSON text, one of:
--   { e = "i", p = <path>, c = <class>, v = <shown>?, a = <actionable>? }    an instance
--   { e = "v", k = <kind>, p = <path>, n = <name>, t = <type> }              a value
--   { e = "skipped", p = <path>, why = <why> }                               one it can't address
-- A path is written as the vocabulary writes it (observe.luau): from a service, or from @player,
-- the session's one player, whose character is `@player.Character`.
--
-- Covered: every instance under the roots below, by its path and class, with whether a GUI
-- object or a screen is shown (as observe.luau's `visible` reads it) and whether a player can act
-- on it: a shown, active button or text box; an enabled prompt; a click detector with a reach.
-- Every attribute is a value of kind `attribute`, and every ValueBase's Value one of kind `value`,
-- each with its type: number, text, boolean, or other (read as its text). A stated property set
-- is listed too, as `property` values. Left out, each for its reason:
--   - scripts: no scenario observes one, and the script read-back covers them;
--   - Camera instances: Studio moves the camera whenever the viewport moves;
--   - a name holding a dot: the vocabulary can't address it, so it is named as skipped, with
--     everything under it.
local PAYLOAD = "{{PAYLOAD}}"

local HttpService = game:GetService("HttpService")
local Players = game:GetService("Players")
local RunService = game:GetService("RunService")

local job = HttpService:JSONDecode((string.gsub(PAYLOAD, "%x%x", function(pair)
	return string.char(tonumber(pair, 16))
end)))

local running = if RunService:IsClient() then "client" elseif RunService:IsServer() then "server" else "edit"
if running ~= job.context then
	return HttpService:JSONEncode({
		wrong_context = "declared for the " .. tostring(job.context) .. ", and it ran on the " .. running,
	})
end

local ROOTS = {
	client = { "Workspace", "ReplicatedStorage", "Lighting" },
	server = { "Workspace", "ReplicatedStorage", "ServerStorage", "Lighting", "Teams" },
}
local SCRIPT_CLASSES = { Script = true, LocalScript = true, ModuleScript = true }
-- The stated property set, as `property` values: for an instance that IsA the key, these.
local PROPERTIES = {
	Humanoid = { "Health", "MaxHealth", "WalkSpeed", "JumpPower" },
	BasePart = { "Transparency", "CanCollide", "Anchored" },
	TextLabel = { "Text" },
	TextButton = { "Text" },
	TextBox = { "Text" },
	GuiObject = { "Visible" },
	LayerCollector = { "Enabled" },
	ProximityPrompt = { "Enabled", "ActionText" },
}

-- #3480: a text value's own text rides on its entry, as read at this state, cut to this many
-- characters and marked with how many it held when cut.
local TEXT_CHARS = 200

local function textOf(value)
	local held = utf8.len(value) or #value
	if held <= TEXT_CHARS then
		return value, nil
	end
	local stop = utf8.offset(value, TEXT_CHARS + 1)
	return string.sub(value, 1, (stop or (#value + 1)) - 1), held
end

local function player()
	if RunService:IsClient() then
		return Players.LocalPlayer
	end
	local all = Players:GetPlayers()
	return if #all == 1 then all[1] else nil
end

local function typeName(value)
	local kind = typeof(value)
	if kind == "number" then
		return "number"
	elseif kind == "string" then
		return "text"
	elseif kind == "boolean" then
		return "boolean"
	end
	return "other"
end

local function shown(gui)
	local node = gui
	while node and node ~= game do
		if node:IsA("GuiObject") and not node.Visible then
			return false
		end
		if node:IsA("LayerCollector") then
			return node.Enabled
		end
		node = node.Parent
	end
	return false
end

local function flag(instance, name)
	local ok, value = pcall(function()
		return instance[name]
	end)
	return if ok then value else nil
end

-- Whether a player can act on it, or nil where the question doesn't apply.
local function actionable(instance, isShown)
	if instance:IsA("GuiButton") or instance:IsA("TextBox") then
		local interactable = flag(instance, "Interactable")
		return isShown and instance.Active and interactable ~= false
	elseif instance:IsA("ProximityPrompt") then
		return instance.Enabled
	elseif instance:IsA("ClickDetector") then
		return instance.MaxActivationDistance > 0
	end
	return nil
end

local function build()
	local entries = {}
	local function add(t)
		table.insert(entries, HttpService:JSONEncode(t))
	end

	local function record(instance, path)
		local entry = { e = "i", p = path, c = instance.ClassName }
		local isGui = instance:IsA("GuiObject") or instance:IsA("LayerCollector")
		local isShown = if isGui then shown(instance) else nil
		if isGui then
			entry.v = isShown
		end
		local acts = actionable(instance, isShown == true)
		if acts ~= nil then
			entry.a = acts
		end
		add(entry)
		for name, value in instance:GetAttributes() do
			add({ e = "v", k = "attribute", p = path, n = name, t = typeName(value) })
		end
		if instance:IsA("ValueBase") then
			local ok, value = pcall(function()
				return instance.Value
			end)
			add({ e = "v", k = "value", p = path, n = "", t = if ok then typeName(value) else "other" })
		end
		for class, list in PROPERTIES do
			if instance:IsA(class) then
				for _, prop in list do
					local ok, value = pcall(function()
						return instance[prop]
					end)
					if ok and value ~= nil then
						local entry = { e = "v", k = "property", p = path, n = prop, t = typeName(value) }
						if typeof(value) == "string" then
							entry.x, entry.xc = textOf(value)
						end
						add(entry)
					end
				end
			end
		end
	end

	local one = player()
	local character = if one then one.Character else nil
	-- Every player's character is left out under Workspace: its model carries the account's name,
	-- which a map never names. The session's one player's is walked once, as `@player.Character`.
	-- On the server with more than one player, none is the session's, and none is walked.
	local characters = {}
	for _, someone in Players:GetPlayers() do
		if someone.Character then
			characters[someone.Character] = true
		end
	end

	local function walk(instance, path)
		if instance:IsA("Camera") or SCRIPT_CLASSES[instance.ClassName] then
			return
		end
		if characters[instance] and path ~= "@player.Character" then
			return
		end
		record(instance, path)
		for _, child in instance:GetChildren() do
			if string.find(child.Name, ".", 1, true) then
				add({ e = "skipped", p = path .. "." .. child.Name, why = "its name holds a dot" })
			else
				walk(child, path .. "." .. child.Name)
			end
		end
	end

	for _, name in ROOTS[job.context] do
		local service = game:FindService(name)
		if service then
			walk(service, name)
		end
	end
	if one then
		walk(one, "@player")
		-- The character is the player's property, not a child (#3298).
		if character then
			walk(character, "@player.Character")
		end
	end
	table.sort(entries)
	return entries
end

local kept = _G.SquadOpsMap
if kept == nil or kept.snapshot ~= job.snapshot then
	kept = { snapshot = job.snapshot, entries = build() }
	_G.SquadOpsMap = kept
end
local entries = kept.entries
local out, used, index = {}, 0, job.offset + 1
while index <= #entries do
	local size = #entries[index] + 1
	if #out > 0 and used + size > job.max_chars then
		break
	end
	table.insert(out, entries[index])
	used += size
	index += 1
end
local total = #entries
if job.release then
	_G.SquadOpsMap = nil
end
return HttpService:JSONEncode({ total = total, next = index - 1, lines = out })
