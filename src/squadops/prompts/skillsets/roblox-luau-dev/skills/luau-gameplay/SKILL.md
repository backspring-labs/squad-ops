---
name: luau-gameplay
description: Writes gameplay changes in a Roblox game's Luau source, keeping the server's authority, the client and server split, and the project's own layout.
stops: ["saved data:"]
---

# Gameplay changes in a Roblox game

The game's source is Luau files in a repository, and a tool puts them into the place: Rojo, from a
project file, or Roblox's Script Sync, from folders paired in Studio. The product's own
instructions (its `AGENTS.md` or `CLAUDE.md`, when you are shown one) come first: where they say
something different from this skill, follow them.

## Where a file runs

A script runs where its instance sits in the place, not where its file sits in the repository. So
find the project's mapping before you place a file:

- **A project file** (`default.project.json`, or another `*.project.json`, at the repository's
  root) is Rojo's. Its `tree` names each service and gives the folder that fills it as `$path`:
  `"ServerScriptService": { "Server": { "$path": "src/server" } }` puts the files under
  `src/server` in `ServerScriptService.Server`.
- **With no project file,** the product's instructions say which folder is which service. Where
  nothing says, look at where the existing files of each kind are, and put yours beside the ones
  that do the same job.

What each place in the game means is the same in every project:

| in the game | runs on | what belongs there |
|---|---|---|
| `ServerScriptService`, `ServerStorage` | the server only. Players never receive it | the game's logic, and anything a player must not read or change |
| `ReplicatedStorage` | both: the server and every player's device | shared modules, config, remotes |
| `StarterPlayer.StarterPlayerScripts`, `StarterGui`, `ReplicatedFirst` | each player's device | input, camera, effects, UI |

A file's name gives its class. `X.server.luau` is a Script and `X.luau` a ModuleScript. A
LocalScript is `X.client.luau` under Rojo and `X.local.luau` under Script Sync. `X/init.luau` (or
`init.server`, `init.client`) makes the folder `X` itself the script, with the other files in `X/`
as its children. Use the suffix and the extension (`.luau` or `.lua`) the project's own files use.

Put new code in a ModuleScript beside the modules that do the same job, and require it from
there. Don't add a top-level source folder or a new entry in the project file unless your task
names it: that changes how the place is built, and nothing you write can check it.

A Part, a model or a UI made in Studio may not be in the repository at all. Where the project
makes such things from code (many make their remotes this way), make yours the same way. Don't
depend on an attribute or a tag set on a script's own instance unless the project's files already
do: not every sync tool carries them.

## The server decides

A player's device can be changed by the player. So the client sends what the player asked for, and
the server checks it and decides the outcome. For example, planting a seed in a garden game:

```luau
-- client: says which plot, and nothing else
PlantSeed:FireServer(plotId)

-- server: decides
PlantSeed.OnServerEvent:Connect(function(player, plotId)
	if typeof(plotId) ~= "number" or plotId % 1 ~= 0 then
		return
	end
	local plot = Garden.plotOf(player, plotId) -- the server's own record
	if not plot or plot.Seed then
		return
	end
	Garden.plant(player, plot)
end)
```

The client sends which plot, never the reward or how long the seed takes to grow. The first
argument of `OnServerEvent` is the player, which Roblox supplies; everything after it is whatever
the client sent. When you add a remote:
- the server checks every argument's type and range before using it;
- the server checks that the player may do this now, from its own state;
- the server rate-limits anything a player can send repeatedly;
- the client shows what the server sends back, and doesn't compute the result itself;
- the server never calls `InvokeClient`: a client that doesn't answer hangs the server's thread.

## Rules in a module of their own

Logic that only computes (a rule, a formula, a state transition over plain tables) goes in a
ModuleScript of its own, where the project keeps its shared modules, and the script that talks to
the engine calls it. Such a module loads without the game running, so a headless test can load
it. It may find the project's other modules the way the project's code does:
`require(script.Parent.X)`, or from a service with `game:GetService`.

What only runs in a live game loads only in Studio, and is tested by playing it: `Players`,
`RunService` and the engine's other services, `Instance.new`, `task`, remotes and saved data. Keep
those in the calling script, and pass what the rule needs in as plain values.

## Saved data

A player's saved profile outlives any one version of the game. A change that adds a field to the
saved profile adds its default where the game builds a fresh profile, which is also where loading
an old save fills in missing fields, so an old save never reads `nil`. A change that renames,
moves or removes a saved field is outside a gameplay change: **stop.** Write no file, and say in
one line:
`saved data: <field> would be <renamed, moved or removed>`.
**This holds when your task itself asks for the change,** names the file and lists criteria that
expect it. A task is the squad's plan. A change to what a save already holds is the product
owner's to approve, outside a cycle, and nothing in a task shows that approval. The one line above
is the right answer to such a task, and it is how the owner comes to hear of it.
Where the product's instructions ask that changes to saved data be raised first, every change to
the saved profile stops this way, saying what it would do to the field.
