---
template_id: request.proposal_place_map
version: "4"
required_variables:
  - baseline_tree
  - reader
  - state_lines
  - instance_lines
  - value_lines
optional_variables:
  - reads_as_section
  - omitted_section
---
### The place's map, read on tree `{{baseline_tree}}`

What a play of this place can reach, read from the place itself by {{reader}}. A scenario reads and
acts only on what this map holds, or on what your change adds. A scenario that reads a path the map
doesn't hold, in the context it names, is refused, and so is one that compares a value with one of
another type, or that clicks something no state lets a player act on.

**Its states.** Each is reached from the start of a play by its route, and read by its reading:

{{state_lines}}

**Its instances,** each by its path, its class and the context it is read in. Where it differs by
state, each state says whether it is shown and whether a player can act on it. An instance that
exists isn't always shown, and one that is shown isn't always active:

{{instance_lines}}

**Its values,** each by the observation that reads it, with the type it holds. Compare a value only
with one of its type: a number with a number, text with text. A text value says what it read at each
state, so you can tell which label shows a number, and check a readout by its whole text, as it reads
after your change, rather than by a number inside it. A value that moves, a timer or a count, read
what it showed at that moment:

{{value_lines}}{{reads_as_section}}{{omitted_section}}

**What your change adds.** A scenario may read an instance or a value your change adds, which the
map can't hold yet. Name each one in `adds`, beside `footprint`: an instance by its path, a value by
the observation that reads it and its type. What an added instance holds is added with it. Name only
what isn't on the map. One the map holds in another context is named with the context your change
adds it in (`context: client` or `context: server`):

```yaml
adds:
  - path: "@player.PlayerGui.Deck.Valve"
  - kind: attribute
    path: "@player"
    name: "Valve"
    type: number          # number | text | boolean
```
