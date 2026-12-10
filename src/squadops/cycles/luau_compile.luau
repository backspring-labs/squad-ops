--!strict
-- The compile check's Lune program (SIP-0118 R5.13, #3339). Run as
--   lune run luau_compile.luau <request.json>
-- from the tree's root. The request is {"files": [path, ...]}. The answer, on stdout, is one
-- JSON object: {"files": {path: {"compiles": bool, "error": string?, "returns": bool?}}}.
--
-- It compiles and never runs what it compiles. `returns` is read from the grammar: a `return`
-- is the last statement of its block, so a chunk that still compiles with a statement added
-- after it does not end in one, and a module that doesn't end in one returns nothing.
local fs = require("@lune/fs")
local luau = require("@lune/luau")
local process = require("@lune/process")
local serde = require("@lune/serde")
local stdio = require("@lune/stdio")

local request = serde.decode("json", fs.readFile(process.args[1]))
local answer = {}
for _, path in request.files do
	local read, source = pcall(fs.readFile, path)
	if not read then
		answer[path] = { compiles = false, error = "unreadable" }
		continue
	end
	local compiled, problem = pcall(luau.compile, source)
	if compiled then
		local extended = pcall(luau.compile, source .. "\nlocal _ = nil\n")
		answer[path] = { compiles = true, returns = not extended }
	else
		-- The compiler's message is its first line; a traceback of this program follows it.
		answer[path] = { compiles = false, error = (string.split(tostring(problem), "\n"))[1] }
	end
end
stdio.write(serde.encode("json", { files = answer }))
