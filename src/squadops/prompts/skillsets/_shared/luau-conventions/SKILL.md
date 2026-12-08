---
name: luau-conventions
description: How a Roblox game's Luau files are written, so a new or changed file reads like its neighbours.
---

# Luau conventions

Write a file the way the files around it are written. Before you add or change a file, read two of
its neighbours: the folder it sits in, how they name things, how they require each other, how they
log. **Where a convention below and the project's own files disagree, the project wins.** A game is
consistent with itself long before it is consistent with any guide.

What holds in nearly every Roblox project:

- **Services come from `game:GetService`,** once, at the top of the file:
  `local ReplicatedStorage = game:GetService("ReplicatedStorage")`. Never `game.ReplicatedStorage`.
- **A module is required by its instance,** never by a string path, unless the project's own files
  use string requires. Reach it the way its neighbours do: from a service
  (`require(ReplicatedStorage.Shared.Inventory)`), or relative to the script
  (`require(script.Parent.Inventory)`).
- **On a player's device, wait for what replicates.** A client script reaches instances under
  `ReplicatedStorage`, `Workspace` or the player's `PlayerGui` with `WaitForChild`, because they may
  not have arrived yet. The server made them, so server code indexes them directly.
- **A ModuleScript returns one value,** almost always a table of its functions: `local Inventory = {}`,
  then `function Inventory.add(bag, item)`, then `return Inventory`. It does no work when required
  beyond building that table, so requiring it twice or in a test is safe.
- **Types on what crosses a boundary:** a public function's parameters and return value, and the
  arguments a remote's handler receives. Locals don't need them. Use them only if the project does.
- **A tuning value has one home.** A number a designer would change (a price, a cooldown, a reward)
  lives where the project keeps such numbers, usually a config module, and the logic reads it from
  there. Don't write a second copy as a literal.
- **Names follow the file.** PascalCase or camelCase for functions, the suffix a kind of module
  carries (`Service`, `Controller`, `Config`, ...), a log line's prefix: copy the neighbours.
- **No globals.** Everything a file uses is a `local` or a require.
- **Luau, not Lua 5.1:** `+=` and `-=`, string interpolation with backticks
  (`` `{player.Name} joined` ``), `continue`, and `if a then b else c` as an expression are all
  available. `.lua` and `.luau` files are both Luau: keep the extension the project uses.
