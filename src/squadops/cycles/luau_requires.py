"""What a Luau script requires, read from its text and the tree's paths (SIP-0118 R5.13, #3339).

A game's script names a module by an instance path: ``require(script.Parent.Pricing)``, or
``require(Shared.Modules.Pricing)`` where ``Shared`` is a local the file set from a service. A
tree synced by folder holds each instance as a file at the same path, so most of those names can
be followed to a file without running anything.

**Every rule here is one-sided.** A require is read as *missing* only when the folder it names is
in the tree and holds nothing by that name. Anything this reader can't follow (a computed name,
an alias it can't see the value of, a folder the tree doesn't hold, a package installed at run
time) is *unknown*, and unknown never fails a check. A reader that calls a working require
missing refuses a correct change, which is worse than missing a broken one: the play still
reports that one.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

LUAU_EXTENSIONS = (".luau", ".lua")

RESOLVED = "resolved"
MISSING = "missing"
UNKNOWN = "unknown"

#: A file's class is in its name (the ``luau-gameplay`` skill's rule, and Rojo's): ``X.server``
#: is a Script, ``X.client`` and ``X.local`` a LocalScript, and the instance is ``X``.
_SCRIPT_KINDS = ("server", "client", "local")
_INIT = "init"
_PARENT = ".."
_ALIAS_DEPTH = 16

_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_STRING = r"""(?:"([^"\\\n]*)"|'([^'\\\n]*)')"""
#: One step of an instance path: ``.Name``, ``["Name"]``, or a lookup by name. A lookup's
#: second argument (a timeout) is skipped. Any other step leaves the path unread.
_STEP = re.compile(
    rf"\s*(?:\.\s*({_IDENT})"
    rf"|\[\s*{_STRING}\s*\]"
    rf"|:\s*(WaitForChild|FindFirstChild|GetService)\s*\(\s*{_STRING}\s*(?:,[^()]*)?\))"
)
_ROOT = re.compile(rf"\s*({_IDENT})")
_WHOLE_STRING = re.compile(rf"\s*{_STRING}\s*$")
_REQUIRE = re.compile(r"(?<![A-Za-z0-9_.:])require\s*\(")
_LOCAL = re.compile(rf"^[ \t]*local\s+({_IDENT})\s*(?::[^=\n]+)?=\s*([^\n]+)$", re.MULTILINE)
_CAST = re.compile(r"\s*::.*$")
#: A string's text is kept only when it could be a name or a path, so a ``require(`` written
#: inside a message is never read as a call.
_PLAIN_STRING = re.compile(r"^[A-Za-z0-9_ ./@-]*$")


@dataclass(frozen=True)
class Require:
    """One ``require(...)`` call: its line, and its argument as written."""

    line: int
    expression: str


@dataclass(frozen=True)
class Resolution:
    """Where a require leads: the module files it names (``resolved``), the folder that holds
    nothing by its name (``missing``, with ``reason``), or ``unknown``."""

    state: str
    paths: tuple[str, ...] = ()
    reason: str = ""


_UNREAD = Resolution(UNKNOWN)


def code_of(source: str) -> str:
    """``source`` with every comment blanked and every string's text blanked unless it could be
    a name or a path. Lines keep their numbers."""
    out: list[str] = []
    i, n = 0, len(source)
    while i < n:
        ch = source[i]
        if source.startswith("--", i):
            long = _long_bracket(source, i + 2)
            end = _long_close(source, i + 2, long) if long is not None else source.find("\n", i)
            end = n if end == -1 else end
            out.append(_blank(source[i:end]))
            i = end
        elif ch == "[" and (level := _long_bracket(source, i)) is not None:
            end = _long_close(source, i, level)
            out.append(_blank(source[i:end]))
            i = end
        elif ch in "\"'`":
            end = _string_close(source, i)
            body = source[i + 1 : end - 1]
            keep = ch != "`" and _PLAIN_STRING.match(body) and source[end - 1 : end] == ch
            out.append(source[i:end] if keep else ch + _blank(body) + source[end - 1 : end])
            i = end
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _blank(text: str) -> str:
    return "".join(c if c == "\n" else " " for c in text)


def _long_bracket(source: str, at: int) -> int | None:
    """The level of the long bracket opening at ``at`` (``[[`` is 0, ``[=[`` is 1), or None."""
    if not source.startswith("[", at):
        return None
    j = at + 1
    while source.startswith("=", j):
        j += 1
    return j - at - 1 if source.startswith("[", j) else None


def _long_close(source: str, at: int, level: int) -> int:
    end = source.find("]" + "=" * level + "]", at)
    return len(source) if end == -1 else end + level + 2


def _string_close(source: str, at: int) -> int:
    """The index after the quoted string opening at ``at``: its closing quote, or its line's end
    when it is never closed."""
    quote, i, n = source[at], at + 1, len(source)
    while i < n:
        if source[i] == "\\":
            i += 2
        elif source[i] == quote:
            return i + 1
        elif source[i] == "\n" and quote != "`":
            return i
        else:
            i += 1
    return n


def requires_in(source: str) -> list[Require]:
    """Every ``require(...)`` call in ``source``, comments and strings set aside."""
    code = code_of(source)
    found: list[Require] = []
    for match in _REQUIRE.finditer(code):
        depth, i = 1, match.end()
        while i < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[i], 0)
            i += 1
        if depth == 0:
            line = code.count("\n", 0, match.start()) + 1
            found.append(Require(line, " ".join(code[match.end() : i - 1].split())))
    return found


def _chain(expression: str) -> tuple[str, tuple[str, ...]] | None:
    """An instance path as its root name and its steps, a step up written ``..``. None when the
    expression is anything else."""
    expression = _CAST.sub("", expression)
    root = _ROOT.match(expression)
    if not root:
        return None
    steps: list[str] = []
    at = root.end()
    while at < len(expression):
        step = _STEP.match(expression, at)
        if not step:
            return None if expression[at:].strip() else (root.group(1), tuple(steps))
        name = next(g for g in step.groups()[:3] + step.groups()[4:] if g is not None)
        steps.append(_PARENT if step.group(1) == "Parent" else name)
        at = step.end()
    return root.group(1), tuple(steps)


def _aliases(code: str) -> dict[str, tuple[str, tuple[str, ...]] | None]:
    """Each local the file sets to an instance path. A name set twice to different values is
    kept as None: which one a later line reads can't be told from the text."""
    table: dict[str, tuple[str, tuple[str, ...]] | None] = {}
    for match in _LOCAL.finditer(code):
        name, value = match.group(1), match.group(2).rstrip().rstrip(";")
        chain = _chain(value)
        if chain is None or (name in table and table[name] != chain):
            table[name] = None
        else:
            table[name] = chain
    return table


def _expanded(
    chain: tuple[str, tuple[str, ...]], aliases: Mapping[str, tuple[str, tuple[str, ...]] | None]
) -> tuple[str, tuple[str, ...]] | None:
    """``chain`` with its root followed through the file's locals, to ``script``, ``game`` or a
    name the file never sets. None when a local on the way has no one readable value."""
    root, steps = chain
    for _ in range(_ALIAS_DEPTH):
        if root in ("script", "game") or root not in aliases:
            return root, steps
        value = aliases[root]
        if value is None:
            return None
        root, steps = value[0], value[1] + steps
    return None


def _walked(
    start: tuple[str, ...], steps: tuple[str, ...], *, floor: int = 0
) -> tuple[str, ...] | None:
    """``start`` after ``steps``, or None when a step up leaves it or goes above ``floor``
    parts."""
    parts = list(start)
    for step in steps:
        if step == _PARENT:
            if not parts:
                return None
            parts.pop()
            if len(parts) < floor:
                return None
        else:
            parts.append(step)
    return tuple(parts)


def instance_of(path: str) -> tuple[str, ...]:
    """The instance a script file is, as path parts: ``a/Pricing.luau`` and
    ``a/Pricing.server.luau`` are ``a/Pricing``, and ``a/Pricing/init.luau`` is too."""
    pure = PurePosixPath(path)
    stem = pure.name
    for extension in LUAU_EXTENSIONS:
        stem = stem.removesuffix(extension)
    name, _, kind = stem.rpartition(".")
    if name and kind in _SCRIPT_KINDS:
        stem = name
    parent = pure.parent.parts
    return tuple(parent) if stem == _INIT else (*parent, stem)


class LuauTree:
    """A tree's paths, read for what a require in one of its files names."""

    def __init__(self, sources: Mapping[str, str]) -> None:
        self.sources = {
            path.replace("\\", "/").removeprefix("./"): text for path, text in sources.items()
        }
        self._dirs: set[tuple[str, ...]] = set()
        self._script_dirs: set[tuple[str, ...]] = set()
        for path in self.sources:
            parts = PurePosixPath(path).parts[:-1]
            self._dirs.update(parts[:i] for i in range(1, len(parts) + 1))
            if path.endswith(LUAU_EXTENSIONS):
                self._script_dirs.add(parts)
        self._requires: dict[str, list[tuple[Require, Resolution]]] = {}

    def requires_of(self, path: str) -> list[tuple[Require, Resolution]]:
        """Every require in the file at ``path``, with where it leads."""
        if path not in self._requires:
            source = self.sources.get(path, "")
            aliases = _aliases(code_of(source))
            self._requires[path] = [
                (call, self._resolve(path, call.expression, aliases))
                for call in requires_in(source)
            ]
        return self._requires[path]

    def dependants_of(self, path: str) -> list[tuple[str, Require]]:
        """Every other script whose require leads to the file at ``path``."""
        return [
            (other, call)
            for other in sorted(self.sources)
            if other != path and other.endswith(LUAU_EXTENSIONS)
            for call, resolution in self.requires_of(other)
            if path in resolution.paths
        ]

    def _resolve(self, path: str, expression: str, aliases: Mapping) -> Resolution:
        text = _WHOLE_STRING.match(expression)
        if text:
            return self._by_string(path, text.group(1) or text.group(2) or "")
        chain = _chain(expression)
        expanded = _expanded(chain, aliases) if chain else None
        if expanded is None:
            return _UNREAD
        root, steps = expanded
        if root == "script":
            target = _walked(instance_of(path), steps, floor=self._floor(path))
            return self._module_at(target) if target else _UNREAD
        # A service's own name isn't a folder of the tree: ``game.ReplicatedStorage.Shared``
        # is read from ``Shared`` down, and so is ``game:GetService("ReplicatedStorage")``.
        if root == "game":
            steps = steps[1:]
        target = _walked((), steps)
        return self._by_tail(target, rooted=root == "game") if target else _UNREAD

    def _floor(self, path: str) -> int:
        """How far up a ``script.Parent`` walk from ``path`` still mirrors the tree: the depth of
        the shallowest folder above it that holds a script directly. Above that, the game's
        hierarchy is the place's own (a synced folder's parent is a service, never the folder
        beside it on disk), so a walk that goes higher is left unread."""
        parts = PurePosixPath(path).parts[:-1]
        for depth in range(1, len(parts) + 1):
            if parts[:depth] in self._script_dirs:
                return depth
        return len(parts)

    def _by_string(self, path: str, name: str) -> Resolution:
        """A require by string, relative to the requiring file. An alias (``@pkg/x``) or a bare
        name is left unread."""
        if not name.startswith(("./", "../")):
            return _UNREAD
        target = _walked(PurePosixPath(path).parent.parts, tuple(PurePosixPath(name).parts))
        return self._module_at(target) if target else _UNREAD

    def _held(self, parts: tuple[str, ...]) -> str | None:
        """The module file the instance at ``parts`` is, when the tree holds one."""
        base = "/".join(parts)
        for candidate in (
            *(base + extension for extension in LUAU_EXTENSIONS),
            *(f"{base}/{_INIT}{extension}" for extension in LUAU_EXTENSIONS),
        ):
            if candidate in self.sources:
                return candidate
        return None

    def _something_at(self, parts: tuple[str, ...]) -> bool:
        """Whether the tree holds anything by that name: a script of another class, a data file
        a sync tool makes a module of, or a folder."""
        base = "/".join(parts)
        return parts in self._dirs or any(p.startswith(base + ".") for p in self.sources)

    def _module_at(self, parts: tuple[str, ...]) -> Resolution:
        """A name whose folder is known exactly: one file's own neighbourhood."""
        held = self._held(parts)
        if held:
            return Resolution(RESOLVED, (held,))
        if len(parts) < 2 or self._something_at(parts) or parts[:-1] not in self._dirs:
            return _UNREAD
        return Resolution(MISSING, reason=f"{'/'.join(parts[:-1])} holds no {parts[-1]}")

    def _by_tail(self, parts: tuple[str, ...], *, rooted: bool) -> Resolution:
        """A name written from a service or from a local this reader couldn't follow: the tree's
        folders whose path ends as the name's folders do, the longest ending first. Missing only
        when a folder ends as the whole of them and every such folder lacks the name, and only
        for a name anchored well enough that a folder can't match by chance: a path read from
        ``game``, or two folders deep."""
        *folders, name = parts
        if not folders:
            return _UNREAD
        whole: list[tuple[str, ...]] = []
        for length in range(len(folders), 0, -1):
            tail = tuple(folders[-length:])
            matches = [d for d in sorted(self._dirs) if d[-length:] == tail]
            held = [h for d in matches if (h := self._held((*d, name)))]
            if held:
                return Resolution(RESOLVED, tuple(held))
            if length == len(folders):
                whole = matches
        anchored = rooted or len(folders) >= 2
        if not whole or not anchored or any(self._something_at((*d, name)) for d in whole):
            return _UNREAD
        return Resolution(MISSING, reason=f"{'/'.join(whole[0])} holds no {name}")


_CLOSERS = re.compile(r"(?:end|else|elseif|until)\b|[)}\]]")
_BLOCK_OPENERS = re.compile(r"(?:if|do|while|for|repeat)\b")
_RETURN = re.compile(r"\breturn\b")


def may_return_from_a_block(source: str) -> bool:
    """Whether a chunk whose last statement isn't a ``return`` may still return a value: its
    last top-level statement is a block (``if``, ``do``, a loop) with a ``return`` inside it.

    The compiler can say that a chunk doesn't *end* in a return, and no more. A module written
    ``if RunService:IsServer() then return A else return B end`` returns on every path. Told
    from the layout: the last line that starts a statement at the left margin. When no line
    does, nothing can be told, and that reads as "may"."""
    lines = code_of(source).splitlines()
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if not line or line[0].isspace() or _CLOSERS.match(line):
            continue
        return bool(_BLOCK_OPENERS.match(line) and _RETURN.search("\n".join(lines[index:])))
    return True
