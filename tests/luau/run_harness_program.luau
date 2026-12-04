-- Runs one rendered harness program against a described world, under Lune (SIP-0118 R5.11; #3334):
--   lune run tests/luau/run_harness_program.luau <program.luau> <world.json>
-- It prints the program's answer, the string the program returns to the worker in Studio, and
-- nothing else. The program's text is the one the worker sends: this file changes none of it.
local fs = require("@lune/fs")
local luau = require("@lune/luau")
local process = require("@lune/process")
local serde = require("@lune/serde")
local stdio = require("@lune/stdio")

local standins = require("./standins/datamodel")

local program_path, world_path = process.args[1], process.args[2]
assert(program_path and world_path, "usage: run_harness_program.luau <program.luau> <world.json>")

local world = serde.decode("json", fs.readFile(world_path))
local game = standins.game(world, serde)

-- `typeof` as the engine answers it for an instance; everything else as Luau does.
local function engine_typeof(value)
	if standins.is_instance(value) then
		return "Instance"
	end
	return typeof(value)
end

local program = luau.load(fs.readFile(program_path), {
	debugName = program_path,
	environment = { game = game, typeof = engine_typeof },
})
local answer = program()
assert(type(answer) == "string", "a harness program answers with a string, and this one returned " .. type(answer))
stdio.write(answer)
