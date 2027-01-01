"""The in-app addresses a page links to, and whether the app has a page there (#3935).

A page or component names an address where it links or navigates: ``<Link>``, ``<NavLink>``,
``<a href>``, ``<Navigate>``, ``navigate()``, ``router.push`` / ``replace`` and ``redirect()``.
An address is right only when a declared route matches it with **every written-out part matched
literally**, and only a part built from data fills a route's parameter: ``/runs/new`` against
``/create`` and ``/runs/:runId`` names no page, ``/runs/${run.id}`` does.

Nothing is guessed. An address the code does not write out (a variable, a prop, a function's
result, or ``/`` followed by data alone) is not judged, and neither is another site, a relative
address or a fragment. A query, a fragment and a trailing slash are dropped before matching.

An ``<a href>`` is also right when it names a declared API endpoint, or a file that is present where
the stack serves files from (``served_asset_paths``). A name that only looks like a file is neither.

tree-sitter reads the file, in the contained worker of :mod:`squadops.cycles.structural_jsx`.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from squadops.cycles.structural_jsx import _first_error, _grammar_for, _in_worker, _parser
from squadops.stacks.route_paths import PathSegment, path_segments
from squadops.stacks.scaffold import served_asset_paths_for

#: Stands for one part of an address that is built from data. No source text holds a NUL.
DATA = "\x00"

#: The task input that carries the app's declared addresses, for every task of a run whose
#: manifest declares page routes and for each repair of one.
DECLARED_PAGE_ROUTES_KEY = "declared_page_routes"

#: The attributes that hold an address, by element. ``Link`` is React Router's ``to`` and Next's
#: ``href``.
_ELEMENT_ATTRIBUTES = {
    "Link": ("to", "href"),
    "NavLink": ("to",),
    "Navigate": ("to",),
    "a": ("href",),
}
#: The hooks whose result navigates, whatever the code names it.
_NAVIGATE_HOOK = "useNavigate"
_ROUTER_HOOK = "useRouter"
_ROUTER_METHODS = ("push", "replace")


@dataclass(frozen=True)
class PageLink:
    """One address a file writes out. ``address`` holds ``DATA`` where data fills it, ``written``
    is the source text, and ``anchor`` marks ``<a href>``, which may also name an API endpoint or
    a served file."""

    line: int
    written: str
    address: str
    anchor: bool = False


def read_page_links(path: str, content: str) -> tuple[PageLink, ...] | None:
    """The addresses ``content`` writes out, or ``None`` when the file could not be read: a
    suffix no grammar reads, a parse error, or a parser that died on it. ``None`` is *unread*,
    never *no links*. Raises ``ImportError`` where tree-sitter is not installed."""
    if _grammar_for(path) is None:
        return None
    ok, result = _in_worker(_read_here, path, content)
    return result if ok else None


def _read_here(path: str, content: str) -> tuple[PageLink, ...] | None:
    grammar = _grammar_for(path)
    if grammar is None:
        return None
    root = _parser(grammar).parse(content.encode("utf-8")).root_node
    if _first_error(root) is not None:
        return None
    navigators, routers = {"navigate"}, {"router"}
    nodes = list(_walk(root))
    for node in nodes:
        if node.type != "variable_declarator":
            continue
        name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
        if name is None or value is None or value.type != "call_expression":
            continue
        hook = _text(value.child_by_field_name("function"))
        if hook == _NAVIGATE_HOOK:
            navigators.add(_text(name))
        elif hook == _ROUTER_HOOK:
            routers.add(_text(name))

    links: list[PageLink] = []
    for node in nodes:
        if node.type in ("jsx_opening_element", "jsx_self_closing_element"):
            links.extend(_element_links(node))
        elif node.type == "call_expression":
            links.extend(_call_links(node, navigators, routers))
    return tuple(links)


def _walk(node: Any) -> Iterable[Any]:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def _text(node: Any) -> str:
    return "" if node is None else node.text.decode("utf-8", errors="replace")


def _element_links(element: Any) -> Iterable[PageLink]:
    tag = _text(element.child_by_field_name("name"))
    attributes = _ELEMENT_ATTRIBUTES.get(tag, ())
    for attribute in element.named_children:
        if attribute.type != "jsx_attribute" or len(attribute.named_children) < 2:
            continue
        name, value = attribute.named_children[0], attribute.named_children[-1]
        if _text(name) not in attributes:
            continue
        if value.type == "jsx_expression":
            inner = [c for c in value.named_children if c.type != "comment"]
            if not inner:
                continue
            value = inner[0]
        yield from _links_of(value, anchor=tag == "a")


def _call_links(call: Any, navigators: set[str], routers: set[str]) -> Iterable[PageLink]:
    function = call.child_by_field_name("function")
    arguments = call.child_by_field_name("arguments")
    if function is None or arguments is None:
        return
    navigates = _text(function) in navigators or _text(function) == "redirect"
    if not navigates and function.type == "member_expression":
        navigates = (
            _text(function.child_by_field_name("object")) in routers
            and _text(function.child_by_field_name("property")) in _ROUTER_METHODS
        )
    values = [c for c in arguments.named_children if c.type != "comment"]
    if navigates and values:
        yield from _links_of(values[0])


def _links_of(node: Any, *, anchor: bool = False) -> Iterable[PageLink]:
    """The links one address expression writes out: two for a conditional, none for a value the
    code does not write."""
    for value in _written_values(node):
        address = _address(value)
        if address is not None:
            yield PageLink(value.start_point.row + 1, _text(value), address, anchor)


def _written_values(node: Any) -> Iterable[Any]:
    """The expressions an address can be: a conditional's branches, a fallback's right side, an
    object's ``pathname``."""
    if node.type == "parenthesized_expression" and node.named_children:
        yield from _written_values(node.named_children[0])
    elif node.type == "ternary_expression":
        for field in ("consequence", "alternative"):
            yield from _written_values(node.child_by_field_name(field))
    elif node.type == "binary_expression" and _operator(node) in ("||", "??"):
        yield from _written_values(node.child_by_field_name("right"))
    elif node.type == "object":
        for pair in node.named_children:
            if pair.type == "pair" and _text(pair.child_by_field_name("key")) == "pathname":
                yield from _written_values(pair.child_by_field_name("value"))
    else:
        yield node


def _operator(node: Any) -> str:
    return _text(node.child_by_field_name("operator"))


def _address(node: Any) -> str | None:
    """``node`` as an address with ``DATA`` for its data parts; ``None`` when it is not written."""
    if node.type == "string":
        return _text(node)[1:-1]
    if node.type == "template_string":
        written = node.text
        pieces: list[bytes] = []
        at = 1
        for child in node.named_children:
            if child.type != "template_substitution":
                continue
            pieces.append(written[at : child.start_byte - node.start_byte])
            pieces.append(DATA.encode())
            at = child.end_byte - node.start_byte
        pieces.append(written[at:-1])
        return b"".join(pieces).decode("utf-8", errors="replace")
    if node.type == "binary_expression" and _operator(node) == "+":
        left = _address(node.child_by_field_name("left"))
        right = _address(node.child_by_field_name("right"))
        if left is None and right is None:
            return None
        return (DATA if left is None else left) + (DATA if right is None else right)
    return None


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def served_files(served: Sequence[Path]) -> tuple[tuple[str, ...], ...]:
    """The address parts of each file present at ``served``, a stack's paths resolved in a tree."""
    found: list[tuple[str, ...]] = []
    for at in served:
        if at.is_file():
            found.append((at.name,))
        else:
            found.extend(p.relative_to(at).parts for p in at.rglob("*") if p.is_file())
    return tuple(found)


def unmatched_links(
    links: Sequence[PageLink],
    routes: Sequence[str],
    endpoints: Sequence[str] = (),
    files: Sequence[tuple[str, ...]] = (),
) -> tuple[PageLink, ...]:
    """The links that name no declared page. ``<a href>`` may also name a declared API endpoint,
    or one of ``files``, the files the app serves. An address that merely looks like a file
    names nothing."""
    pages = [path_segments(r) for r in routes]
    apis = [path_segments(e) for e in endpoints]
    wrong: list[PageLink] = []
    for link in links:
        parts = _judged_parts(link.address)
        if parts is None:
            continue
        if any(_matches(parts, page) for page in pages):
            continue
        if link.anchor and (
            any(_matches(parts, api) for api in apis) or any(_names(parts, file) for file in files)
        ):
            continue
        wrong.append(link)
    return tuple(wrong)


def _judged_parts(address: str) -> tuple[str, ...] | None:
    """The path's parts, or ``None`` for an address that is not judged."""
    # Only an address written from the app's root: not another site, a scheme, a relative
    # address or a fragment alone.
    if not address.startswith("/") or address.startswith("//"):
        return None
    for mark in ("?", "#"):
        address = address.split(mark, 1)[0]
    parts = tuple(part for part in address.split("/") if part)
    if parts and not any(part.replace(DATA, "") for part in parts):
        return None  # "/" and data alone: nothing of the page's name is written out
    return parts


def _matches(parts: tuple[str, ...], route: tuple[PathSegment, ...]) -> bool:
    # A bare catch-all is the app's not-found page, so it makes no address a right one.
    if route and route[-1].name == "*":
        head = route[:-1]
        return bool(head) and len(parts) >= len(head) and _matches(parts[: len(head)], head)
    if len(parts) != len(route):
        return False
    return all(_part_matches(part, segment) for part, segment in zip(parts, route, strict=True))


def _part_matches(part: str, segment: PathSegment) -> bool:
    if segment.param:
        return DATA in part  # written-out text never fills a parameter
    if not part.replace(DATA, ""):
        return False  # a part that is all data is not a route's written word
    if DATA not in part:
        return part == segment.name
    # Text and data in one part (`/runs${query}`): the written text must fit the route's.
    pattern = "*".join(_glob_literal(piece) for piece in part.split(DATA))
    return fnmatch.fnmatchcase(segment.name, pattern)


def _names(parts: tuple[str, ...], file: tuple[str, ...]) -> bool:
    """Whether the address names ``file``. Data may choose among files that are there."""
    if len(parts) != len(file):
        return False
    return all(
        fnmatch.fnmatchcase(name, "*".join(_glob_literal(piece) for piece in part.split(DATA)))
        for part, name in zip(parts, file, strict=True)
    )


def _glob_literal(text: str) -> str:
    return "".join(f"[{c}]" if c in "*?[" else c for c in text)


def declared_page_paths(interface_manifest: Any) -> dict[str, list[str]]:
    """``{"routes": [...], "endpoints": [...], "served": [...]}``: what ``interface_manifest``
    declares and where its stack serves files from, or ``{}`` where it declares no page route — there is then nothing to judge a link against."""
    frontend = getattr(interface_manifest, "frontend", None)
    routes = [route.path for route in getattr(frontend, "routes", None) or ()]
    if not routes:
        return {}
    api = getattr(interface_manifest, "api", None)
    base = getattr(api, "base_path", None) or ""
    # one path per place, whatever methods it answers
    endpoints = list(dict.fromkeys(base + e.path for e in getattr(api, "endpoints", None) or ()))
    served = list(served_asset_paths_for(getattr(interface_manifest, "stack", "")))
    return {"routes": routes, "endpoints": endpoints, "served": served}
