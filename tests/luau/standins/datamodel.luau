-- A stand-in for the Roblox datamodel a harness program reads (SIP-0118 R5.11; #3334), built from a
-- described world so a program can be run under Lune, where there is no Studio.
--
-- It models only what the engine does that a program's reading depends on:
--   * an instance has a class, a name, a parent, children, properties and attributes;
--   * FindFirstChild finds a CHILD by name, never a property. A player's Character is a property
--     that refers to a model elsewhere in the tree (#3298);
--   * indexing an instance reads a property, then a child of that name, and raises for anything else;
--   * IsA follows the class's ancestry.
--   * HttpService writes an empty table as `[]`;
--   * a program may write: set a Name, a Parent or a property, make an instance with
--     Instance.new, and Destroy one. A world can be described again afterwards (`describe`), so a
--     test reads what a program left, and a later call starts from it.
-- A world is a table:
--   { context = "client" | "server"?, local_player = <name>?, services = { <instance>... },
--     mode = "edit" | "play"?,          what RunService answers IsEdit and IsRunning from; a
--                                       world with a context is in play, one without is in edit
--     place_id = <n>?, game_id = <n>? } game.PlaceId and game.GameId, 0 when not given
-- and an instance is:
--   { class, name, properties = {..}?, attributes = {..}?, tags = {..}?,
--     children = { <instance>... }?,
--     refs = { <property> = "<full name of another instance>" }?,
--     unset = { <property>... }? }      properties the class has that hold nothing
-- A property's value is a string, a number, a boolean, or one of the engine's own types, written
--   { ["$"] = "Vector3" | "Color3" | "CFrame", v = { <numbers> } }

local standins = {}

-- Each class's parent class, for IsA. Only the classes a described world may use.
local ANCESTRY = {
	Instance = false,
	DataModel = "Instance",
	Players = "Instance",
	Workspace = "Instance",
	Lighting = "Instance",
	ReplicatedStorage = "Instance",
	ServerScriptService = "Instance",
	ServerStorage = "Instance",
	StarterGui = "Instance",
	StarterPlayer = "Instance",
	StarterPlayerScripts = "Instance",
	Teams = "Instance",
	Player = "Instance",
	Folder = "Instance",
	PlayerGui = "Instance",
	Model = "Instance",
	Camera = "Instance",
	BasePart = "Instance",
	Part = "BasePart",
	SpawnLocation = "Part",
	Humanoid = "Instance",
	LayerCollector = "Instance",
	ScreenGui = "LayerCollector",
	GuiObject = "Instance",
	Frame = "GuiObject",
	TextLabel = "GuiObject",
	GuiButton = "GuiObject",
	TextButton = "GuiButton",
	TextBox = "GuiObject",
	ProximityPrompt = "Instance",
	ClickDetector = "Instance",
	ValueBase = "Instance",
	IntValue = "ValueBase",
	NumberValue = "ValueBase",
	BoolValue = "ValueBase",
	StringValue = "ValueBase",
	LuaSourceContainer = "Instance",
	BaseScript = "LuaSourceContainer",
	Script = "BaseScript",
	LocalScript = "BaseScript",
	ModuleScript = "LuaSourceContainer",
}
-- The classes that hold source text: a new one starts with an empty Source.
local SCRIPTS = { Script = true, LocalScript = true, ModuleScript = true }

local INSTANCE = {} -- the tag every stand-in instance's metatable carries
local VALUE = {} -- the tag a stand-in engine value's metatable carries

-- One of the engine's own value types, from its numbers: what a program reads of it.
local function engine_value(kind, numbers)
	local value = { __numbers = numbers }
	if kind == "Vector3" then
		value.X, value.Y, value.Z = numbers[1], numbers[2], numbers[3]
	elseif kind == "Color3" then
		value.R, value.G, value.B = numbers[1], numbers[2], numbers[3]
	elseif kind == "CFrame" then
		function value.GetComponents()
			return table.unpack(numbers)
		end
	else
		error("the stand-in knows no value type " .. tostring(kind))
	end
	return setmetatable(value, {
		__tag = VALUE,
		__kind = kind,
		__tostring = function()
			return table.concat(numbers, ", ")
		end,
	})
end

local function value_kind(value)
	local m = type(value) == "table" and getmetatable(value)
	return if m and m.__tag == VALUE then m.__kind else nil
end

-- A described property as the program reads it.
local function read_value(described)
	if type(described) == "table" and described["$"] then
		return engine_value(described["$"], described.v)
	end
	return described
end

local function is_a(class, wanted)
	local at = class
	while at do
		if at == wanted then
			return true
		end
		at = ANCESTRY[at]
	end
	return false
end

local methods = {}

function methods.FindFirstChild(self, name)
	for _, child in self.__children do
		if child.Name == name then
			return child
		end
	end
	return nil
end

function methods.GetChildren(self)
	return table.clone(self.__children)
end

function methods.IsA(self, class)
	return is_a(self.ClassName, class)
end

function methods.GetAttribute(self, name)
	return self.__attributes[name]
end

function methods.GetFullName(self)
	local names = {}
	local at = self
	while at and at.__parent do
		table.insert(names, 1, at.Name)
		at = at.__parent
	end
	return table.concat(names, ".")
end

function methods.GetPlayers(self)
	assert(self.ClassName == "Players", "GetPlayers is the Players service's")
	local found = {}
	for _, child in self.__children do
		if child.ClassName == "Player" then
			table.insert(found, child)
		end
	end
	return found
end

function methods.GetDescendants(self)
	local found = {}
	local function walk(instance)
		for _, child in instance.__children do
			table.insert(found, child)
			walk(child)
		end
	end
	walk(self)
	return found
end

function methods.GetAttributes(self)
	return table.clone(self.__attributes)
end

-- Move an instance under another parent, or out of the tree with nil.
local function reparent(self, parent)
	local state = rawget(self, "__state")
	if state.__parent then
		local siblings = rawget(state.__parent, "__state").__children
		local at = table.find(siblings, self)
		if at then
			table.remove(siblings, at)
		end
	end
	state.__parent = parent
	if parent then
		table.insert(rawget(parent, "__state").__children, self)
	end
end

function methods.Destroy(self)
	reparent(self, nil)
end

local meta = { __tag = INSTANCE }

function meta.__newindex(self, key, value)
	local raw = rawget(self, "__state")
	if key == "Name" then
		raw.Name = value
	elseif key == "Parent" then
		reparent(self, value)
	else
		raw.properties[key] = value
	end
end

function meta.__index(self, key)
	local raw = rawget(self, "__state")
	if key == "__children" or key == "__attributes" or key == "__parent" then
		return raw[key]
	end
	if key == "ClassName" or key == "Name" then
		return raw[key]
	end
	if key == "Parent" then
		return raw.__parent
	end
	if methods[key] then
		return methods[key]
	end
	if raw.properties[key] ~= nil then
		return raw.properties[key]
	end
	if raw.declared[key] then
		return nil -- a property the class has, holding nothing (a Character not yet spawned)
	end
	local child = methods.FindFirstChild(self, key)
	if child then
		return child
	end
	error(key .. " is not a valid member of " .. raw.ClassName .. ' "' .. raw.Name .. '"', 2)
end

local function build(described, parent, by_full_name, pending)
	assert(ANCESTRY[described.class] ~= nil, "the stand-in knows no class " .. tostring(described.class))
	local state = {
		ClassName = described.class,
		Name = described.name,
		__parent = parent,
		__children = {},
		__attributes = {},
		tags = table.clone(described.tags or {}),
		properties = {},
		declared = {},
	}
	for name, value in described.attributes or {} do
		state.__attributes[name] = read_value(value)
	end
	for name, value in described.properties or {} do
		state.properties[name] = read_value(value)
	end
	local instance = setmetatable({ __state = state }, meta)
	by_full_name[methods.GetFullName(instance)] = instance
	for property, target in described.refs or {} do
		state.declared[property] = true
		table.insert(pending, { state = state, property = property, target = target })
	end
	for _, property in described.unset or {} do
		state.declared[property] = true
	end
	for _, child in described.children or {} do
		table.insert(state.__children, build(child, instance, by_full_name, pending))
	end
	return instance
end

function standins.is_instance(value)
	local m = type(value) == "table" and getmetatable(value)
	return m ~= nil and m ~= false and m.__tag == INSTANCE
end

-- What the engine's `typeof` answers for a stand-in: "Instance", an engine value's type, or nil
-- for anything Luau's own `typeof` answers.
function standins.kind_of(value)
	if standins.is_instance(value) then
		return "Instance"
	end
	return value_kind(value)
end

-- `Instance.new`, for a program that writes.
standins.Instance = {
	new = function(class)
		assert(ANCESTRY[class] ~= nil, "the stand-in knows no class " .. tostring(class))
		local state = {
			ClassName = class,
			Name = class,
			__parent = nil,
			__children = {},
			__attributes = {},
			tags = {},
			properties = if SCRIPTS[class] then { Source = "" } else {},
			declared = {},
		}
		return setmetatable({ __state = state }, meta)
	end,
}

-- A value as a world writes it.
local function describe_value(value)
	local kind = value_kind(value)
	if kind then
		return { ["$"] = kind, v = value.__numbers }
	end
	return value
end

-- An instance as a world describes it, so what a program wrote can be read and built again.
local function describe(instance)
	local state = rawget(instance, "__state")
	local described = {
		class = state.ClassName,
		name = state.Name,
		properties = {},
		attributes = {},
		tags = table.clone(state.tags),
		refs = {},
		unset = {},
		children = {},
	}
	for name, value in state.properties do
		if standins.is_instance(value) then
			described.refs[name] = methods.GetFullName(value)
		elseif type(value) ~= "function" then
			described.properties[name] = describe_value(value)
		end
	end
	for name in state.declared do
		if state.properties[name] == nil then
			table.insert(described.unset, name)
		end
	end
	for name, value in state.__attributes do
		described.attributes[name] = describe_value(value)
	end
	for _, child in state.__children do
		table.insert(described.children, describe(child))
	end
	return described
end

-- The services of a `game`, as a world's `services` lists them.
function standins.describe(game)
	local services = {}
	for _, service in rawget(game, "__state").__children do
		table.insert(services, describe(service))
	end
	return services
end

-- The `game` of a described world, with the services a harness program asks for.
function standins.game(world, serde)
	local by_full_name, pending = {}, {}
	local root_state = {
		ClassName = "DataModel",
		Name = "game",
		__parent = nil,
		__children = {},
		__attributes = {},
		tags = {},
		properties = { PlaceId = world.place_id or 0, GameId = world.game_id or 0 },
		declared = {},
	}
	local game = setmetatable({ __state = root_state }, meta)
	for _, service in world.services or {} do
		table.insert(root_state.__children, build(service, game, by_full_name, pending))
	end
	for _, ref in pending do
		local target = by_full_name[ref.target]
		assert(target, "a ref names " .. ref.target .. ", which the world doesn't hold")
		ref.state.properties[ref.property] = target
	end

	local players = methods.FindFirstChild(game, "Players")
	if players and world.context == "client" and world.local_player then
		rawget(players, "__state").properties.LocalPlayer = methods.FindFirstChild(players, world.local_player)
	end

	local mode = world.mode or (if world.context then "play" else "edit")
	local run_service = {
		IsClient = function()
			return world.context == "client"
		end,
		IsServer = function()
			return world.context == "server"
		end,
		IsEdit = function()
			return mode == "edit"
		end,
		IsRunning = function()
			return mode == "play"
		end,
	}
	local collection_service = {
		GetTags = function(_, instance)
			return table.clone(rawget(instance, "__state").tags)
		end,
	}
	-- JSON as the engine's HttpService writes it. It differs from Lune's own encoder in one way a
	-- reader depends on: an empty table is `[]`, never `{}`. A table with a first element is an
	-- array, and any other table an object.
	local function encode(value)
		if type(value) ~= "table" then
			return serde.encode("json", value)
		end
		local parts = {}
		if next(value) == nil or value[1] ~= nil then
			for _, item in ipairs(value) do
				table.insert(parts, encode(item))
			end
			return "[" .. table.concat(parts, ",") .. "]"
		end
		local keys = {}
		for key in value do
			table.insert(keys, tostring(key))
		end
		table.sort(keys)
		for _, key in keys do
			table.insert(parts, serde.encode("json", key) .. ":" .. encode(value[key]))
		end
		return "{" .. table.concat(parts, ",") .. "}"
	end
	local http_service = {
		JSONDecode = function(_, text)
			return serde.decode("json", text)
		end,
		JSONEncode = function(_, value)
			return encode(value)
		end,
	}
	local extra = {
		RunService = run_service,
		HttpService = http_service,
		CollectionService = collection_service,
	}

	local function service(_, name)
		return extra[name] or methods.FindFirstChild(game, name)
	end
	root_state.properties.GetService = function(self, name)
		local found = service(self, name)
		assert(found, name .. " is not a service of the described world")
		return found
	end
	root_state.properties.FindService = service
	return game
end

return standins
