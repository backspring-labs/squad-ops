-- A stand-in for what a Roblox client's scripts run on, for testing a client module under Lune
-- (SIP-0118 R5.16; #3334): signals, a task scheduler on a clock the test steps, frames, input,
-- tweens, remotes and the local player.
--
-- It ships with the framework and is never copied into a product (R5.17). A product's client
-- specs reach it through `spec_runner.luau`, beside it (R5.18), and a reading taken on it is
-- named by this file's digest, since a change here can change what a spec reads.
--
-- The instance tree is NOT modelled here. It is Lune's own (`@lune/roblox`): real classes, real
-- property names, types and defaults, so a module that sets a property its class doesn't have
-- raises here as it does in Studio. This file adds the runtime that library leaves out.
--
-- What it models, and how it differs from the engine. A test that passes here has passed against
-- this model, never against Studio:
--   * A signal's handlers each run in a thread of their own, in the order they connected.
--   * A property's, an attribute's or the children's change is noticed at a FLUSH (after each
--     driver action, each resumed thread and each frame), by comparing with the last value. So a
--     value set twice between flushes fires once, and one set and put back fires nothing. The
--     engine fires per set.
--   * Time is the test's: `step(seconds)` runs frames of 1/60 s. In each: RenderStepped, Stepped,
--     running tweens, Heartbeat, the threads whose wait is over, then a flush. Nothing runs
--     between frames, and `task.wait()` returns on the next frame, after its Heartbeat.
--   * A tween moves linearly whatever its easing style, and ends exactly on its goals. A
--     repeating or reversing tween is refused.
--   * `Changed` exists on value objects only (IntValue and the like).
--   * A click reaches a button only when it and every GUI ancestor is visible and enabled.
--   * A remote's FireServer is recorded for the test to read. Nothing answers it.
--   * Text is a string here: Lune refuses a number assigned to a string property, which the
--     engine would convert.
-- A member the engine has and this doesn't model raises "is not a valid member", as a typo does.
local roblox = require("@lune/roblox")
local luau = require("@lune/luau")

local FRAME = 1 / 60
local EPSILON = 1e-9

local client = {}

-- The one world of this process. Lune's class extensions are process-wide, so there is one.
local world

local Signal = {}
Signal.__index = Signal

local function new_signal(name)
	return setmetatable({ name = name, handlers = {}, waiting = {} }, Signal)
end

function Signal:Connect(handler)
	assert(type(handler) == "function", self.name .. ":Connect takes a function")
	local entry = { handler = handler, connection = { Connected = true } }
	function entry.connection.Disconnect(connection)
		connection.Connected = false
		local at = table.find(self.handlers, entry)
		if at then
			table.remove(self.handlers, at)
		end
	end
	table.insert(self.handlers, entry)
	return entry.connection
end

function Signal:Once(handler)
	local connection
	connection = self:Connect(function(...)
		connection:Disconnect()
		handler(...)
	end)
	return connection
end

function Signal:Wait()
	local thread = coroutine.running()
	table.insert(self.waiting, thread)
	world.parked[thread] = self.name .. ":Wait()"
	return coroutine.yield()
end

local function resume(thread, ...)
	world.parked[thread] = nil
	local ok, problem = coroutine.resume(thread, ...)
	if not ok then
		table.insert(world.errors, tostring(problem))
	end
end

local function spawn(callable, ...)
	local thread = if type(callable) == "thread" then callable else coroutine.create(callable)
	resume(thread, ...)
	return thread
end

local function fire(signal, ...)
	for _, entry in table.clone(signal.handlers) do
		if entry.connection.Connected then
			spawn(entry.handler, ...)
		end
	end
	local waiting = signal.waiting
	signal.waiting = {}
	for _, thread in waiting do
		resume(thread, ...)
	end
end

-- A signal kept per instance (or service) and name.
local function signal_of(instance, name)
	local held = world.signals[instance]
	if not held then
		held = {}
		world.signals[instance] = held
	end
	if not held[name] then
		held[name] = new_signal(instance.Name .. "." .. name)
	end
	return held[name]
end

-- A value read at each flush, with what to do when it differs from the last reading.
local function watch(key, read, changed)
	if world.watches[key] then
		return
	end
	world.watches[key] = { read = read, last = read(), changed = changed }
	table.insert(world.watch_order, key)
end

local function same(a, b)
	if type(a) == "table" and type(b) == "table" then
		if #a ~= #b then
			return false
		end
		for index, item in a do
			if b[index] ~= item then
				return false
			end
		end
		return true
	end
	return a == b
end

local function flush()
	for _ = 1, 100 do
		local moved = false
		while #world.deferred > 0 do
			moved = true
			local entry = table.remove(world.deferred, 1)
			if not world.cancelled[entry.thread] then
				resume(entry.thread, table.unpack(entry.args, 1, entry.args.n))
			end
		end
		for _, key in table.clone(world.watch_order) do
			local held = world.watches[key]
			local now = held.read()
			if not same(now, held.last) then
				local before = held.last
				held.last = now
				moved = true
				held.changed(now, before)
			end
		end
		local still = {}
		for _, waiter in world.child_waits do
			local found = waiter.parent:FindFirstChild(waiter.name)
			if found then
				moved = true
				resume(waiter.thread, found)
			elseif waiter.deadline and waiter.deadline <= world.now + EPSILON then
				moved = true
				resume(waiter.thread, nil)
			else
				table.insert(still, waiter)
			end
		end
		world.child_waits = still
		if not moved then
			return
		end
	end
	table.insert(world.errors, "the signals did not settle in 100 rounds of one flush")
end

-- The task library, on the world's clock.
local task = {}

function task.spawn(callable, ...)
	return spawn(callable, ...)
end

function task.defer(callable, ...)
	local thread = if type(callable) == "thread" then callable else coroutine.create(callable)
	table.insert(world.deferred, { thread = thread, args = table.pack(...) })
	return thread
end

function task.delay(seconds, callable, ...)
	local thread = if type(callable) == "thread" then callable else coroutine.create(callable)
	world.order += 1
	table.insert(world.sleepers, {
		at = world.now + math.max(seconds or 0, 0),
		order = world.order,
		thread = thread,
		args = table.pack(...),
	})
	return thread
end

function task.wait(seconds)
	local thread = coroutine.running()
	local started = world.now
	world.order += 1
	table.insert(world.sleepers, {
		at = world.now + math.max(seconds or 0, 0),
		order = world.order,
		thread = thread,
		waited_from = started,
	})
	world.parked[thread] = "task.wait(" .. tostring(seconds or "") .. ")"
	coroutine.yield()
	return world.now - started
end

function task.cancel(thread)
	world.cancelled[thread] = true
	world.parked[thread] = nil
	if coroutine.status(thread) == "suspended" then
		coroutine.close(thread)
	end
end

local function run_sleepers()
	table.sort(world.sleepers, function(a, b)
		if a.at ~= b.at then
			return a.at < b.at
		end
		return a.order < b.order
	end)
	local due, later = {}, {}
	for _, sleeper in world.sleepers do
		table.insert(if sleeper.at <= world.now + EPSILON then due else later, sleeper)
	end
	world.sleepers = later
	for _, sleeper in due do
		if not world.cancelled[sleeper.thread] then
			if sleeper.args then
				resume(sleeper.thread, table.unpack(sleeper.args, 1, sleeper.args.n))
			else
				resume(sleeper.thread)
			end
		end
	end
end

-- Tweens.
local TweenInfo = {}

function TweenInfo.new(seconds, style, direction, repeat_count, reverses, delay_time)
	return {
		Time = seconds or 1,
		EasingStyle = style or roblox.Enum.EasingStyle.Quad,
		EasingDirection = direction or roblox.Enum.EasingDirection.Out,
		RepeatCount = repeat_count or 0,
		Reverses = reverses or false,
		DelayTime = delay_time or 0,
	}
end

local function between(from, to, alpha)
	if type(from) == "number" then
		return from + (to - from) * alpha
	end
	local ok, value = pcall(function()
		return from:Lerp(to, alpha)
	end)
	-- A value with no Lerp (a boolean, a string, an enum) holds until the tween ends.
	return if ok then value else from
end

local function run_tweens()
	for _, tween in table.clone(world.tweens) do
		local elapsed = world.now - tween.started - tween.info.DelayTime
		if elapsed + EPSILON >= tween.info.Time then
			for property, goal in tween.goals do
				tween.instance[property] = goal
			end
			table.remove(world.tweens, table.find(world.tweens, tween))
			tween.PlaybackState = roblox.Enum.PlaybackState.Completed
			fire(tween.Completed, roblox.Enum.PlaybackState.Completed)
		elseif elapsed > 0 then
			for property, goal in tween.goals do
				tween.instance[property] = between(tween.from[property], goal, elapsed / tween.info.Time)
			end
		end
	end
end

local function new_tween(instance, info, goals)
	assert(
		info.RepeatCount == 0 and not info.Reverses,
		"the stand-in doesn't model a repeating or reversing tween"
	)
	local tween = {
		instance = instance,
		info = info,
		goals = goals,
		Completed = new_signal("Tween.Completed"),
		PlaybackState = roblox.Enum.PlaybackState.Begin,
	}
	function tween.Play(self)
		self.from = {}
		for property in self.goals do
			self.from[property] = self.instance[property]
		end
		self.started = world.now
		self.PlaybackState = roblox.Enum.PlaybackState.Playing
		if not table.find(world.tweens, self) then
			table.insert(world.tweens, self)
		end
	end
	function tween.Cancel(self)
		local at = table.find(world.tweens, self)
		if at then
			table.remove(world.tweens, at)
			self.PlaybackState = roblox.Enum.PlaybackState.Cancelled
			fire(self.Completed, roblox.Enum.PlaybackState.Cancelled)
		end
	end
	return tween
end

-- Whether a click would reach a GUI object: it and every GUI ancestor shown.
local function reachable(instance)
	local at = instance
	while at do
		if at:IsA("GuiObject") and not at.Visible then
			return false, at.Name .. " is not visible"
		end
		if at:IsA("LayerCollector") and not at.Enabled then
			return false, at.Name .. " is not enabled"
		end
		at = at.Parent
	end
	return true
end

-- A value as the answer's JSON holds it: plain values as they are, an instance by its full
-- name, any other engine value as its text.
local function plain(value)
	local kind = typeof(value)
	if kind == "string" or kind == "number" or kind == "boolean" or kind == "nil" then
		return value
	end
	if kind == "Instance" then
		return value:GetFullName()
	end
	if kind == "table" then
		local out = {}
		for key, item in value do
			out[if type(key) == "number" then key else tostring(key)] = plain(item)
		end
		return out
	end
	return tostring(value)
end

local EVENTS = {
	Instance = { "ChildAdded", "ChildRemoved", "AttributeChanged", "Destroying" },
	ValueBase = { "Changed" },
	GuiButton = { "Activated", "MouseButton1Click" },
	GuiObject = { "MouseEnter", "MouseLeave", "InputBegan", "InputEnded" },
	TextBox = { "FocusLost", "Focused" },
	RemoteEvent = { "OnClientEvent" },
	UserInputService = { "InputBegan", "InputEnded", "InputChanged" },
	RunService = { "Heartbeat", "RenderStepped", "Stepped" },
	Player = { "CharacterAdded", "CharacterRemoving" },
	Players = { "PlayerAdded", "PlayerRemoving" },
	ProximityPrompt = { "Triggered" },
}

local function children_names(instance)
	local names = {}
	for _, child in instance:GetChildren() do
		table.insert(names, child)
	end
	return names
end

local installed = false

-- Lune's classes gain the members the runtime adds. Each reads the process's one world.
local function install()
	if installed then
		return
	end
	installed = true
	for class, names in EVENTS do
		for _, name in names do
			roblox.implementProperty(class, name, function(instance)
				local signal = signal_of(instance, name)
				if name == "Changed" then
					watch(signal, function()
						return instance.Value
					end, function(now)
						fire(signal, now)
					end)
				elseif name == "ChildAdded" or name == "ChildRemoved" then
					watch(signal, function()
						return children_names(instance)
					end, function(now, before)
						local from, to = if name == "ChildAdded" then before else now, if name == "ChildAdded" then now else before
						for _, child in to do
							if not table.find(from, child) then
								fire(signal, child)
							end
						end
					end)
				elseif name == "AttributeChanged" then
					local seen = instance:GetAttributes()
					watch(signal, function()
						local changed = {}
						local now = instance:GetAttributes()
						for attribute, value in now do
							if seen[attribute] ~= value then
								table.insert(changed, attribute)
							end
						end
						for attribute in seen do
							if now[attribute] == nil then
								table.insert(changed, attribute)
							end
						end
						seen = now
						table.sort(changed)
						return changed
					end, function(now)
						for _, attribute in now do
							fire(signal, attribute)
						end
					end)
					-- The reading is "what changed since the last flush", so the last is always none.
					world.watches[signal].last = {}
				end
				return signal
			end)
		end
	end

	roblox.implementMethod("Instance", "GetPropertyChangedSignal", function(instance, property)
		local _ = instance[property] -- a property the class doesn't have raises here, as it does there
		local signal = signal_of(instance, "PropertyChanged:" .. property)
		watch(signal, function()
			return instance[property]
		end, function()
			fire(signal)
		end)
		return signal
	end)

	roblox.implementMethod("Instance", "GetAttributeChangedSignal", function(instance, attribute)
		local signal = signal_of(instance, "AttributeChanged:" .. attribute)
		watch(signal, function()
			return instance:GetAttribute(attribute)
		end, function()
			fire(signal)
		end)
		return signal
	end)

	roblox.implementMethod("Instance", "WaitForChild", function(instance, name, timeout)
		local found = instance:FindFirstChild(name)
		if found then
			return found
		end
		local thread = coroutine.running()
		table.insert(world.child_waits, {
			parent = instance,
			name = name,
			thread = thread,
			deadline = if timeout then world.now + timeout else nil,
		})
		world.parked[thread] = instance:GetFullName() .. ':WaitForChild("' .. name .. '")'
		return coroutine.yield()
	end)

	roblox.implementMethod("RemoteEvent", "FireServer", function(remote, ...)
		table.insert(world.fired, { remote = remote:GetFullName(), args = plain({ ... }) })
	end)

	roblox.implementMethod("TweenService", "Create", function(_, instance, info, goals)
		for property in goals do
			local _ = instance[property]
		end
		return new_tween(instance, info, goals)
	end)

	roblox.implementMethod("UserInputService", "IsKeyDown", function(_, key)
		return world.keys_down[key.Name] == true
	end)

	for name, answer in { IsClient = true, IsServer = false, IsRunning = true, IsStudio = false } do
		roblox.implementMethod("RunService", name, function()
			return answer
		end)
	end

	roblox.implementMethod("Sound", "Play", function(sound)
		table.insert(world.sounds, sound:GetFullName())
	end)
end

-- Build an instance from its description:
--   { class, name, properties = {..}?, attributes = {..}?, children = {..}?, source_file = <path>? }
-- A script's `source_file` is read into its Source. A service is found, never made.
local function build(described, parent, read_file)
	local instance
	if parent.ClassName == "DataModel" then
		instance = parent:GetService(described.class)
	else
		instance = roblox.Instance.new(described.class)
		instance.Name = described.name or described.class
	end
	for property, value in described.properties or {} do
		instance[property] = value
	end
	for attribute, value in described.attributes or {} do
		instance:SetAttribute(attribute, value)
	end
	if described.source_file then
		instance.Source = read_file(described.source_file)
	end
	if parent.ClassName ~= "DataModel" then
		instance.Parent = parent
	end
	for _, child in described.children or {} do
		build(child, instance, read_file)
	end
	return instance
end

local function at_path(path)
	if typeof(path) == "Instance" then
		return path
	end
	local at = world.game
	for name in string.gmatch(path, "[^.]+") do
		local found = at:FindFirstChild(name)
		if not found and at == world.game then
			found = world.game:GetService(name)
		end
		assert(found, "the place holds no " .. path .. " (no " .. name .. ")")
		at = found
	end
	return at
end

-- What `print` writes for its arguments: each as text, a nil too.
local function line(...)
	local parts = {}
	for index = 1, select("#", ...) do
		parts[index] = tostring((select(index, ...)))
	end
	return table.concat(parts, " ")
end

-- The globals a client script sees.
local function environment(script, output)
	local env
	local function require_module(module)
		assert(typeof(module) == "Instance" and module:IsA("ModuleScript"), "require takes a ModuleScript")
		local held = world.required[module]
		if held then
			assert(held.done, "a require cycle through " .. module:GetFullName())
			return held.value
		end
		held = { done = false }
		world.required[module] = held
		local chunk = luau.load(module.Source, {
			debugName = module:GetFullName(),
			environment = environment(module, output),
		})
		held.value = chunk()
		held.done = true
		return held.value
	end
	env = {
		game = world.game,
		workspace = world.game:GetService("Workspace"),
		script = script,
		require = require_module,
		task = task,
		wait = task.wait,
		spawn = task.spawn,
		delay = task.delay,
		tick = function()
			return 1700000000 + world.now
		end,
		time = function()
			return world.now
		end,
		print = function(...)
			table.insert(output.printed, line(...))
		end,
		warn = function(...)
			table.insert(output.warned, line(...))
		end,
		TweenInfo = TweenInfo,
	}
	for name, value in roblox do
		if type(name) == "string" and string.match(name, "^%u") then
			env[name] = value
		end
	end
	return env
end

-- A client world from a scenario's `place` and `local_player`. `read_file` reads a script's
-- source by the path its description gives.
function client.new(scenario, read_file)
	install()
	world = {
		now = 0,
		order = 0,
		signals = {},
		watches = {},
		watch_order = {},
		deferred = {},
		sleepers = {},
		cancelled = {},
		parked = {},
		child_waits = {},
		tweens = {},
		keys_down = {},
		required = {},
		fired = {},
		sounds = {},
		errors = {},
		not_delivered = {},
	}
	world.game = roblox.Instance.new("DataModel")
	for _, service in scenario.place or {} do
		build(service, world.game, read_file)
	end
	local players = world.game:GetService("Players")
	if scenario.local_player then
		local player = players:FindFirstChild(scenario.local_player)
		assert(player, "the place holds no player " .. scenario.local_player)
		players.LocalPlayer = player
	end
	local output = { printed = {}, warned = {} }
	local driver = { output = output, game = world.game }

	-- The globals a client script sees, for a caller that runs code of its own beside one (a
	-- spec). `script` is nil there: a spec is no instance.
	function driver.globals()
		return environment(nil, output)
	end

	-- The errors the run's threads have raised so far, taken: a second call returns only what
	-- was raised since.
	function driver.take_errors()
		local raised = world.errors
		world.errors = {}
		return raised
	end

	-- Run a LocalScript's source, or require a ModuleScript, as the client would at its start.
	function driver.run(path)
		local script = at_path(path)
		local env = environment(script, output)
		if script:IsA("ModuleScript") then
			spawn(function()
				env.require(script)
			end)
		else
			spawn(luau.load(script.Source, { debugName = script:GetFullName(), environment = env }))
		end
		flush()
	end

	function driver.step(seconds)
		local run_service = world.game:GetService("RunService")
		local frames = math.floor(seconds / FRAME + 0.5)
		for _ = 1, frames do
			world.frames = (world.frames or 0) + 1
			world.now = world.frames * FRAME
			fire(signal_of(run_service, "RenderStepped"), FRAME)
			fire(signal_of(run_service, "Stepped"), world.now, FRAME)
			run_tweens()
			fire(signal_of(run_service, "Heartbeat"), FRAME)
			run_sleepers()
			flush()
		end
	end

	local function key(name, state, processed)
		local input = {
			KeyCode = roblox.Enum.KeyCode[name],
			UserInputType = roblox.Enum.UserInputType.Keyboard,
			UserInputState = roblox.Enum.UserInputState[state],
		}
		world.keys_down[name] = state == "Begin" or nil
		local service = world.game:GetService("UserInputService")
		fire(signal_of(service, if state == "Begin" then "InputBegan" else "InputEnded"), input, processed == true)
		flush()
	end

	function driver.press(name, processed)
		key(name, "Begin", processed)
	end

	function driver.release(name, processed)
		key(name, "End", processed)
	end

	function driver.click(path)
		local button = at_path(path)
		local ok, why = reachable(button)
		if not ok then
			table.insert(world.not_delivered, button:GetFullName() .. ": " .. why)
			return
		end
		local input = {
			UserInputType = roblox.Enum.UserInputType.MouseButton1,
			UserInputState = roblox.Enum.UserInputState.End,
		}
		fire(signal_of(button, "Activated"), input, 1)
		fire(signal_of(button, "MouseButton1Click"))
		flush()
	end

	function driver.fire_client(path, args)
		args = args or {}
		fire(signal_of(at_path(path), "OnClientEvent"), table.unpack(args, 1, args.n or #args))
		flush()
	end

	function driver.set_attribute(path, name, value)
		at_path(path):SetAttribute(name, value)
		flush()
	end

	function driver.set(path, property, value)
		at_path(path)[property] = value
		flush()
	end

	function driver.read(path, property)
		return plain(at_path(path)[property])
	end

	function driver.read_attribute(path, name)
		return plain(at_path(path):GetAttribute(name))
	end

	function driver.exists(path)
		return (pcall(at_path, path))
	end

	-- What the run left, for the test to read.
	function driver.report()
		local waiting = {}
		for _, what in world.parked do
			table.insert(waiting, what)
		end
		table.sort(waiting)
		return {
			fired = world.fired,
			sounds = world.sounds,
			printed = output.printed,
			warned = output.warned,
			errors = world.errors,
			waiting = waiting,
			not_delivered = world.not_delivered,
			seconds = world.now,
		}
	end

	return driver
end

return client
