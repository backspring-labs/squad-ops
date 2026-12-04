-- Runs one rendered harness program against a described world, under Lune (SIP-0118 R5.11; #3334):
--   lune run tests/luau/run_harness_program.luau <program.luau> <world.json> [<kept.json>]
-- It prints the program's answer, the string the program returns to the worker in Studio, and
-- nothing else. The program's text is the one the worker sends: this file changes none of it.
--
-- With <kept.json> the run is one call of several into the same place. Studio keeps a datamodel
-- and its `_G` between calls, so here what the program left is written back: the world as it
-- stands after the call to <world.json>, and `_G` to <kept.json>, which the next call starts from.
local fs = require("@lune/fs")
local luau = require("@lune/luau")
local process = require("@lune/process")
local serde = require("@lune/serde")
local stdio = require("@lune/stdio")

local standins = require("./standins/datamodel")

local program_path, world_path, kept_path = process.args[1], process.args[2], process.args[3]
assert(program_path and world_path, "usage: run_harness_program.luau <program.luau> <world.json> [<kept.json>]")

local world = serde.decode("json", fs.readFile(world_path))
local game = standins.game(world, serde)
local kept = {}
if kept_path and fs.isFile(kept_path) then
	kept = serde.decode("json", fs.readFile(kept_path))
end

-- `typeof` as the engine answers it for an instance or one of its own value types; everything
-- else as Luau does.
local function engine_typeof(value)
	return standins.kind_of(value) or typeof(value)
end

local program = luau.load(fs.readFile(program_path), {
	debugName = program_path,
	environment = { game = game, typeof = engine_typeof, Instance = standins.Instance, _G = kept },
})
local answer = program()
assert(type(answer) == "string", "a harness program answers with a string, and this one returned " .. type(answer))
if kept_path then
	world.services = standins.describe(game)
	fs.writeFile(world_path, serde.encode("json", world))
	fs.writeFile(kept_path, serde.encode("json", kept))
end
stdio.write(answer)
