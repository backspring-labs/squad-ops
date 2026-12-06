-- The framework's runner for a Roblox product's client specs (SIP-0118 R5.17, R5.18; #3334):
--   lune run spec_runner.luau <job.json>
-- It runs from outside the product and writes nothing into it. The product's own runner
-- (`lune run tests/run.luau`) stays the product's, and this never stands in for it.
--
-- The job:
--   { root = <the product's tree>,
--     scripts = { { instance = "ReplicatedStorage.Shared.Rules", class = "ModuleScript",
--                   file = "src/Shared/Rules.luau" }, ... },   -- where the tree's scripts sit in the place
--     local_player = <name>,
--     specs = { { name = <the name its lines carry>, file = <its path> }, ... } }
--
-- What a spec sees:
--   test(name, fn), beforeEach(fn)
--   check.equal / deepEqual / truthy / falsy / raises
--   game, workspace, Instance, Enum and the engine's data types, task, require
--   client.start(script)             run a LocalScript, or require a module, as the client does at its start
--   client.step(seconds)             run that many seconds of frames
--   client.press(key, processed) / client.release(key, processed)
--   client.click(button)             delivered only when the button and its GUI ancestors are shown
--   client.fire_client(remote, ...)  the server firing a remote at this client
--   client.fired()                   what the scripts sent with FireServer, in order
--   client.errors()                  what the scripts raised since it was last read
--   client.waiting() / client.not_delivered() / client.printed() / client.warned()
--
-- The rules a spec's result rests on:
--   * Each test runs in a place of its own. The place holds the tree's scripts where the game
--     keeps them, the services, and one local player with a PlayerGui. What else the game's
--     place holds (GUI made in Studio, remotes, parts) the test makes, with Instance.new.
--   * The file's top level runs again for each test, in that test's place. So a local the top
--     level sets from `game` is that test's own.
--   * A script runs where the tree puts it. The engine copies a player's scripts and GUI to the
--     player at the start; nothing is copied here.
--   * A test can't wait. Time moves when it calls client.step.
--   * A script's error fails the test, unless the test read it with client.errors().
--   * Everything in the stand-in's own header holds: a pass here was read on that model of the
--     client's runtime, never in Studio, and is never play evidence.
--
-- It prints the Luau runner contract (SIP-0117 R5.13), one line per test and one summary:
--   PASS <file> > <name>
--   FAIL <file> > <name> [assertion] ...   a check failed
--   FAIL <file> > <name> [error] ...       the test or a client script raised
--   FAIL <file> > <name> [setup] ...       what the test needs didn't load
--   FAIL <file> [setup] ...                the file itself didn't load
--   Tests: <p> passed, <f> failed, <e> errored, <s> setup, <t> total
-- and exits 1 when anything didn't pass. A failure of the runner itself exits 2 and prints no summary.
local fs = require("@lune/fs")
local luau = require("@lune/luau")
local process = require("@lune/process")
local roblox = require("@lune/roblox")
local serde = require("@lune/serde")
local stdio = require("@lune/stdio")

local standin = require("./standin")

-- A job that can't be read is the runner's own failure, like any other before its summary:
-- stderr says why and the exit is 2. Lune's own exit for an uncaught error is 1, which is
-- also a failing run's.
local job_read, job = pcall(function()
	local job_path = process.args[1]
	assert(job_path, "usage: spec_runner.luau <job.json>")
	return serde.decode("json", fs.readFile(job_path))
end)
if not job_read then
	stdio.ewrite("the job couldn't be read: " .. string.gsub(tostring(job), "%s+", " ") .. "\n")
	process.exit(2)
end

-- A name the place makes as its own class, where a folder of that name would be the wrong thing.
local CONTAINERS = { StarterPlayerScripts = true, StarterCharacterScripts = true }

local ASSERTION, ERROR, SETUP = "assertion", "error", "setup"

-- A failure a spec's helpers raise, with the tag its line carries. Lune hands a raised table
-- on as text, so the failure is kept here and the raise carries only its mark.
local MARK = "squadops-client-spec-failure"
local failure

local function fail(tag, message)
	failure = { tag = tag, message = message }
	error(MARK, 0)
end

-- A raised value's helper failure, taken, or nil when something else was raised.
local function helper_failure(problem)
	local held = failure
	failure = nil
	if held and string.find(tostring(problem), MARK, 1, true) then
		return held
	end
	return nil
end

-- One line of a message, without the runtime's traceback.
local function one_line(message)
	local text = tostring(message)
	local trace = string.find(text, "stack traceback:", 1, true)
	if trace then
		text = string.sub(text, 1, trace - 1)
	end
	text = string.gsub(text, "^runtime error: ", "")
	text = string.gsub(text, "%s+", " ")
	text = string.gsub(text, "^ ", "")
	text = string.gsub(text, " $", "")
	return text
end

-- What was raised, as its tag and message: a helper's own failure, or anything else as `otherwise`.
local function raised(problem, otherwise)
	local held = helper_failure(problem)
	if held then
		return held.tag, one_line(held.message)
	end
	return otherwise, one_line(problem)
end

local function shown(value)
	if type(value) == "string" then
		return string.format("%q", value)
	end
	return tostring(value)
end

local function deep_equal(a, b)
	if type(a) ~= "table" or type(b) ~= "table" then
		return a == b
	end
	for key, value in a do
		if not deep_equal(value, b[key]) then
			return false
		end
	end
	for key in b do
		if a[key] == nil then
			return false
		end
	end
	return true
end

local function labelled(label, message)
	return if label then tostring(label) .. ": " .. message else message
end

local check = {}

function check.equal(actual, expected, label)
	if actual ~= expected then
		fail(ASSERTION, labelled(label, "expected " .. shown(expected) .. ", got " .. shown(actual)))
	end
end

function check.deepEqual(actual, expected, label)
	if not deep_equal(actual, expected) then
		fail(
			ASSERTION,
			labelled(label, "expected " .. serde.encode("json", expected) .. ", got " .. serde.encode("json", actual))
		)
	end
end

function check.truthy(value, label)
	if not value then
		fail(ASSERTION, labelled(label, "expected a truthy value, got " .. shown(value)))
	end
end

function check.falsy(value, label)
	if value then
		fail(ASSERTION, labelled(label, "expected a falsy value, got " .. shown(value)))
	end
end

function check.raises(fn, pattern, label)
	local ok, problem = pcall(fn)
	if ok then
		fail(ASSERTION, labelled(label, "expected an error, and nothing was raised"))
	end
	local held = helper_failure(problem)
	local text = if held then held.message else tostring(problem)
	if pattern and not string.find(text, pattern, 1, true) then
		fail(ASSERTION, labelled(label, "expected an error containing " .. shown(pattern) .. ", got " .. shown(text)))
	end
end

-- The place a test runs in: the tree's scripts where the job puts them, and the local player.
local function place()
	local driver = standin.new({}, function()
		error("the runner reads each script itself")
	end)
	local game = driver.game
	for _, script in job.scripts do
		local at
		local names = string.split(script.instance, ".")
		for index, name in names do
			if index == 1 then
				at = game:GetService(name)
			elseif index == #names then
				local made = roblox.Instance.new(script.class)
				made.Name = name
				local read, source = pcall(fs.readFile, job.root .. "/" .. script.file)
				if not read then
					error("the tree holds no " .. script.file .. ", placed at " .. script.instance, 0)
				end
				made.Source = source
				-- A module that is its folder's `init` is the folder: what the folder held is its.
				local held = at:FindFirstChild(name)
				if held then
					for _, child in held:GetChildren() do
						child.Parent = made
					end
					held:Destroy()
				end
				made.Parent = at
			else
				local found = at:FindFirstChild(name)
				if not found then
					found = roblox.Instance.new(if CONTAINERS[name] then name else "Folder")
					found.Name = name
					found.Parent = at
				end
				at = found
			end
		end
	end
	local players = game:GetService("Players")
	local player = roblox.Instance.new("Player")
	player.Name = job.local_player
	for _, class in { "PlayerGui", "PlayerScripts" } do
		local made = roblox.Instance.new(class)
		made.Name = class
		made.Parent = player
	end
	player.Parent = players
	players.LocalPlayer = player
	return driver
end

-- The spec's `client`, over one test's driver.
local function client_of(driver)
	local client = {}

	function client.start(script)
		check.truthy(typeof(script) == "Instance", "client.start takes a script of the place")
		local ok, problem = pcall(driver.run, script)
		if not ok then
			fail(SETUP, script:GetFullName() .. " didn't load: " .. one_line(problem))
		end
	end

	client.step = driver.step
	client.press = driver.press
	client.release = driver.release
	client.click = driver.click

	function client.fire_client(remote, ...)
		driver.fire_client(remote, table.pack(...))
	end

	function client.fired()
		return driver.report().fired
	end

	client.errors = driver.take_errors

	for _, name in { "waiting", "not_delivered", "printed", "warned" } do
		client[name] = function()
			return driver.report()[name]
		end
	end

	return client
end

-- One run of a spec's top level in a place of its own: the tests and hooks it declares, or why
-- it didn't load.
local function declared(source, name)
	local driver = place()
	local tests, hooks = {}, {}
	local env = driver.globals()
	local base_require = env.require
	env.require = function(module)
		local ok, value = pcall(base_require, module)
		if not ok then
			local what = if typeof(module) == "Instance" then module:GetFullName() else tostring(module)
			local held = helper_failure(value)
			fail(SETUP, "require(" .. what .. ") failed: " .. one_line(if held then held.message else value))
		end
		return value
	end
	env.check = check
	env.client = client_of(driver)
	env.test = function(test_name, fn)
		table.insert(tests, { name = test_name, fn = fn })
	end
	env.beforeEach = function(fn)
		table.insert(hooks, fn)
	end
	local ok, chunk = pcall(luau.load, source, { debugName = name, environment = env })
	if not ok then
		return nil, one_line(chunk)
	end
	local thread = coroutine.create(chunk)
	local ran, problem = coroutine.resume(thread)
	if not ran then
		local _, message = raised(problem, SETUP)
		return nil, message
	end
	if coroutine.status(thread) ~= "dead" then
		return nil, "the file's top level waited: nothing moves time there"
	end
	return { driver = driver, tests = tests, hooks = hooks }
end

-- Why a file's declared tests can't be run and reported, or nil.
local function misdeclared(tests)
	local seen = {}
	for _, entry in tests do
		local name = entry.name
		if type(name) ~= "string" or name == "" or string.find(name, "[\n\r%[]") or string.find(name, " > ", 1, true) then
			return "a test's name is one line with no [ and no ' > ' in it: " .. shown(name)
		end
		if type(entry.fn) ~= "function" then
			return "test " .. shown(name) .. " has no function"
		end
		if seen[name] then
			return "two tests are named " .. shown(name)
		end
		seen[name] = true
	end
	return nil
end

-- Run a function to its end in a thread of its own. A function that waits never ends: time
-- moves only when the test steps it.
local function to_its_end(fn, what)
	local thread = coroutine.create(fn)
	local ok, problem = coroutine.resume(thread)
	if not ok then
		return problem
	end
	if coroutine.status(thread) ~= "dead" then
		failure = { tag = ERROR, message = what .. " waited: step time with client.step, a test can't wait" }
		return MARK
	end
	return nil
end

local counts = { passed = 0, [ASSERTION] = 0, [ERROR] = 0, [SETUP] = 0 }
local lines = {}

local function failed(file, name, tag, message)
	counts[tag] += 1
	local which = if name then file .. " > " .. name else file
	table.insert(lines, "FAIL " .. which .. " [" .. tag .. "] " .. message)
end

local function run_spec(spec)
	local read, source = pcall(fs.readFile, spec.file)
	if not read then
		failed(spec.name, nil, SETUP, "the spec couldn't be read")
		return
	end
	local first, why = declared(source, spec.name)
	why = why or misdeclared(first.tests)
	if why then
		failed(spec.name, nil, SETUP, why)
		return
	end
	if #first.tests == 0 then
		failed(spec.name, nil, SETUP, "the file declares no test")
		return
	end
	for index, entry in first.tests do
		-- The first test runs in the place its declaration was read in, and each later one in a
		-- place of its own, where the top level has run again.
		local run = first
		if index > 1 then
			run, why = declared(source, spec.name)
			if not run or not run.tests[index] or run.tests[index].name ~= entry.name then
				failed(spec.name, entry.name, SETUP, why or "the file declared other tests when it ran again")
				continue
			end
		end
		local tag, message
		for _, hook in run.hooks do
			local problem = to_its_end(hook, "a beforeEach")
			if problem then
				tag, message = SETUP, select(2, raised(problem, SETUP))
				break
			end
		end
		if not tag then
			local problem = to_its_end(run.tests[index].fn, "the test")
			if problem then
				tag, message = raised(problem, ERROR)
			end
		end
		if not tag then
			local errors = run.driver.take_errors()
			if #errors > 0 then
				tag, message = ERROR, "a client script raised: " .. one_line(errors[1])
			end
		end
		if tag then
			failed(spec.name, entry.name, tag, message)
		else
			counts.passed += 1
			table.insert(lines, "PASS " .. spec.name .. " > " .. entry.name)
		end
	end
end

-- The runner's own failure (a placed script the tree lacks, a job it can't read) is no test's
-- result: it says so on stderr and exits 2, where a run that read its specs exits 0 or 1.
local ran, problem = pcall(function()
	for _, spec in job.specs do
		run_spec(spec)
	end
end)
if not ran then
	stdio.ewrite(one_line(problem) .. "\n")
	process.exit(2)
end

local total = counts.passed + counts[ASSERTION] + counts[ERROR] + counts[SETUP]
table.insert(
	lines,
	string.format(
		"Tests: %d passed, %d failed, %d errored, %d setup, %d total",
		counts.passed,
		counts[ASSERTION],
		counts[ERROR],
		counts[SETUP],
		total
	)
)
stdio.write(table.concat(lines, "\n") .. "\n")
process.exit(if total == counts.passed then 0 else 1)
