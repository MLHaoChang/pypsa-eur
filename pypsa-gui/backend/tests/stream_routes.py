"""Find the routes that answer with a stream or a file, from the code itself."""

from __future__ import annotations

import inspect
import sys
from functools import cache
from pathlib import Path
from types import CodeType, FunctionType, ModuleType

from starlette.responses import FileResponse, StreamingResponse

BACKEND = str(Path(__file__).resolve().parents[1])
RESPONSES = (StreamingResponse, FileResponse)


def _names(code: CodeType) -> set[str]:
    """Every global, attribute and import a function's code names, nested functions included."""
    names = set(code.co_names)
    for const in code.co_consts:
        if isinstance(const, CodeType):
            names |= _names(const)
    return names


@cache
def _uses(function: FunctionType) -> tuple[object, ...]:
    """The classes and functions `function` names, through its modules too."""
    names = _names(function.__code__)
    scopes = [function.__globals__]
    for name in names:
        module = function.__globals__.get(name, sys.modules.get(name))
        if isinstance(module, ModuleType):
            scopes.append(vars(module))
    found = {id(s[n]): s[n] for s in scopes for n in names if n in s}
    return tuple(
        v for v in found.values() if inspect.isclass(v) or inspect.isfunction(v)
    )


def _streams(endpoint: FunctionType) -> bool:
    """True when `endpoint`, or a helper it uses, names a stream or file response."""
    seen, todo = set(), [endpoint]
    while todo:
        function = inspect.unwrap(todo.pop())
        if function in seen:
            continue
        seen.add(function)
        for used in _uses(function):
            if inspect.isclass(used):
                if issubclass(used, RESPONSES):
                    return True
            elif used.__code__.co_filename.startswith(BACKEND):
                todo.append(used)
    return False


def stream_and_file_routes(app) -> set[tuple[str, str]]:
    """(method, full path) of every route of `app` that answers with one."""
    found = set()

    def walk(routes) -> None:
        for route in routes:
            effective = getattr(route, "effective_route_contexts", None)
            if callable(effective):
                walk(effective())
                continue
            original = getattr(route, "original_route", route)
            endpoint = getattr(original, "endpoint", None)
            if not inspect.isfunction(endpoint) or not getattr(
                original, "methods", None
            ):
                continue
            declared = getattr(original, "response_class", None)
            if _streams(endpoint) or (
                inspect.isclass(declared) and issubclass(declared, RESPONSES)
            ):
                found.update((method, route.path) for method in original.methods)

    walk(app.routes)
    return found
