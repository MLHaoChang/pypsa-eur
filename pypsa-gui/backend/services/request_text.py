r"""
Refuse a JSON request body that holds an invalid character.

JSON can spell half of a surrogate pair (``\ud800``). Python's parser accepts
it, but no such text can be encoded as UTF-8, so it can be neither stored nor
sent. This app-level dependency runs after FastAPI has parsed the body and
before the endpoint. A route that reads its own body asks
``invalid_text_message`` after it has parsed it.
"""

import math
import re

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError

MESSAGE = "The text has an invalid character. Remove it and try again."
#: A parsed text can hold a lone surrogate only through an escape of one, or in
#: a body that is not plain UTF-8 (``json.loads`` also reads UTF-16 and UTF-32).
_SUSPECT = re.compile(rb"\\u[dD][89a-fA-F]|\x00")
#: The place named in the refusal is the sender's own text: this much of it.
_MAX_KEYS, _MAX_KEY = 8, 60


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _invalid_text(data) -> tuple | None:
    """The place of such a text: its keys from the top, shortened.

    A key with an invalid character is left out: its object is named. Without
    recursion, since the parser accepts more levels than a function can recurse;
    each place links to its parent, so a long path is written only once.
    """
    if isinstance(data, str):
        return None if _encodable(data) else ()
    stack = [(None, data)] if isinstance(data, (dict, list)) else []
    while stack:
        place, holder = stack.pop()
        if isinstance(holder, dict):
            if not all(map(_encodable, holder)):
                return _keys(place)
            items = holder.items()
        else:
            items = enumerate(holder)
        for key, value in items:
            if isinstance(value, str):
                if not _encodable(value):
                    return _keys((place, key))
            elif isinstance(value, (dict, list)):
                stack.append(((place, key), value))
    return None


def _keys(place: tuple | None) -> tuple:
    keys = []
    while place is not None:
        place, key = place
        if isinstance(key, str) and len(key) > _MAX_KEY:
            key = key[:_MAX_KEY] + "…"
        keys.append(key)
    keys.reverse()
    return tuple(keys if len(keys) <= _MAX_KEYS else [*keys[:_MAX_KEYS], "…"])


def sendable(data, levels: int = 40):
    """``data`` of a file as an answer can carry it: "?" for half of a surrogate pair, None for a number that JSON
    or a float cannot hold and for what nests deeper than ``levels``."""
    if isinstance(data, str):
        return data.encode("utf-8", "replace").decode()
    if isinstance(data, (dict, list, tuple)):
        if not levels:
            return None
        if isinstance(data, dict):
            return {sendable(k): sendable(v, levels - 1) for k, v in data.items()}
        return [sendable(v, levels - 1) for v in data]
    if isinstance(data, (int, float)):
        try:
            return data if math.isfinite(data) else None
        except OverflowError:
            return None
    return data


def invalid_text_message(data) -> str | None:
    """The refusal for parsed JSON, or None: for a route that reads its own body."""
    place = _invalid_text(data)
    if place is None:
        return None
    return ": ".join([*([".".join(map(str, place))] if place else []), MESSAGE])


async def refuse_invalid_characters(request: Request) -> None:
    # Only a body FastAPI itself parsed as JSON: never read an upload here.
    if not hasattr(request, "_json"):
        return
    raw = await request.body()  # cached by the parse
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        if not _SUSPECT.search(raw):
            return
    place = await run_in_threadpool(_invalid_text, await request.json())
    if place is not None:
        raise RequestValidationError(
            [{"type": "invalid_character", "loc": ("body", *place), "msg": MESSAGE}]
        )
