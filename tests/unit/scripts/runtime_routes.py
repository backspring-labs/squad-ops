"""Whether the runtime serves a path, for the scripts' fakes of its API: a fake that answers a path
the runtime doesn't have would agree with a script that has it wrong (#3547's first trial)."""

from __future__ import annotations

from functools import cache

from fastapi.routing import APIRoute

from tests.unit.api.test_route_lanes import _registered_routers


@cache
def _gets() -> tuple:
    routes = [r for _, router in _registered_routers() for r in router.routes]
    return tuple(r.path_regex for r in routes if isinstance(r, APIRoute) and "GET" in r.methods)


def assert_served(path: str) -> None:
    assert any(served.match(path) for served in _gets()), f"the runtime serves no GET {path}"
