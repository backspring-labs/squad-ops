-- A stand-in for the Roblox datamodel a harness program reads (SIP-0118 R5.11; #3334), built from a
-- described world so a program can be run under Lune, where there is no Studio.
--
-- It models only what the engine does that a program's reading depends on:
--   * an instance has a class, a name, a parent, children, properties and attributes;
--   * FindFirstChild finds a CHILD by name, never a property. A player's Character is a property
--     that refers to a model elsewhere in the tree (#3298);
--   * indexing an instance reads a property, then a child of that name, and raises for anything else;
--   * IsA follows the class's ancestry.
-- A world is a table:
--   { context = "client" | "server", local_player = <name>?, services = { <instance>... } }
-- and an instance is:
--   { class, name, properties = {..}?, attributes = {..}?, children = { <instance>... }?,
--     refs = { <property> = "<full name of another instance>" }?,
--     unset = { <property>... }? }      properties the class has that hold nothing

local standins = {}

-- Each class's parent class, for IsA. Only the classes a described world may use.
local ANCESTRY = {
	Instance = false,
	Players = "Instance",
	Workspace = "Instance",
	ReplicatedStorage = "Instance",
	Player = "Instance",
	Folder = "Instance",
	PlayerGui = "Instance",
	Model = "Instance",
	BasePart = "Instance",
	Part = "BasePart",
	Humanoid = "Instance",
	LayerCollector = "Instance",
	ScreenGui = "LayerCollector",
	GuiObject = "Instance",
	Frame = "GuiObject",
	TextLabel = "GuiObject",
	TextButton = "GuiObject",
	ValueBase = "Instance",
	IntValue = "ValueBase",
	StringValue = "ValueBase",
}

local INSTANCE = {} -- the tag every stand-in instance's metatable carries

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

local meta = { __tag = INSTANCE }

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
		__attributes = described.attributes or {},
		properties = table.clone(described.properties or {}),
		declared = {},
	}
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

-- The `game` of a described world, with the services a harness program asks for.
function standins.game(world, serde)
	local by_full_name, pending = {}, {}
	local root_state = {
		ClassName = "DataModel",
		Name = "game",
		__parent = nil,
		__children = {},
		__attributes = {},
		properties = {},
		declared = {},
	}
	ANCESTRY.DataModel = "Instance"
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

	local run_service = {
		IsClient = function()
			return world.context == "client"
		end,
		IsServer = function()
			return world.context == "server"
		end,
	}
	local http_service = {
		JSONDecode = function(_, text)
			return serde.decode("json", text)
		end,
		JSONEncode = function(_, value)
			return serde.encode("json", value)
		end,
	}
	local extra = { RunService = run_service, HttpService = http_service }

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
