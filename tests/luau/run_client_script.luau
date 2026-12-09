-- Runs one client script against a described place and a list of driver steps, under Lune
-- (SIP-0118 R5.16; #3334):
--   lune run tests/luau/run_client_script.luau <scenario.json>
-- The scenario:
--   { root = <directory a script's source_file is read under>,
--     place = { <service>... }, local_player = <name>, run = <the script's full name>,
--     steps = { { ["do"] = "step", seconds = n } | { ["do"] = "press" | "release", key = <KeyCode's name>,
--               processed = bool? } | { ["do"] = "click", path } | { ["do"] = "fire_client", path, args }
--             | { ["do"] = "set_attribute", path, name, value } | { ["do"] = "set", path, property, value }
--             | { ["do"] = "read", path, property } | { ["do"] = "read_attribute", path, name }
--             | { ["do"] = "exists", path } ... } }
-- It prints one JSON object: `readings`, one per reading step in order (each `{ v = <value> }`, with
-- no `v` for nil), and what the run left (`fired`, `errors`, `waiting`, ...). The script's text is
-- the file's: this driver changes none of it.
local fs = require("@lune/fs")
local process = require("@lune/process")
local serde = require("@lune/serde")
local stdio = require("@lune/stdio")

local client = require("../../adapters/remote_execution/game_dev_roblox_studio/client/standin")

local scenario_path = process.args[1]
assert(scenario_path, "usage: run_client_script.luau <scenario.json>")
local scenario = serde.decode("json", fs.readFile(scenario_path))

local driver = client.new(scenario, function(path)
	return fs.readFile(scenario.root .. "/" .. path)
end)
driver.run(scenario.run)

local readings = {}
for index, step in scenario.steps or {} do
	local what = step["do"]
	if what == "step" then
		driver.step(step.seconds)
	elseif what == "press" then
		driver.press(step.key, step.processed)
	elseif what == "release" then
		driver.release(step.key, step.processed)
	elseif what == "click" then
		driver.click(step.path)
	elseif what == "fire_client" then
		driver.fire_client(step.path, step.args)
	elseif what == "set_attribute" then
		driver.set_attribute(step.path, step.name, step.value)
	elseif what == "set" then
		driver.set(step.path, step.property, step.value)
	elseif what == "read" then
		table.insert(readings, { v = driver.read(step.path, step.property) })
	elseif what == "read_attribute" then
		table.insert(readings, { v = driver.read_attribute(step.path, step.name) })
	elseif what == "exists" then
		table.insert(readings, { v = driver.exists(step.path) })
	else
		error("step " .. index .. " does " .. tostring(what) .. ", which the driver doesn't know")
	end
end

local report = driver.report()
report.readings = readings
stdio.write(serde.encode("json", report))
