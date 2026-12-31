r"""
A JSON request body with an invalid character (half of a surrogate pair, which
JSON can spell as ``\ud800`` and UTF-8 cannot carry) is refused with a 422 that
names the field, on every route.
"""

# ruff: noqa: F811 -- imported pytest fixtures

import gc
import json
import re
import time
from contextlib import contextmanager

import main
import pytest
from fastapi import Body, Depends, FastAPI, Request
from fastapi.testclient import TestClient
from services.request_text import (
    MESSAGE,
    _invalid_text,
    refuse_invalid_characters,
)

from tests.test_viewer_role_gate import KIND, as_user, baseline, world  # noqa: F401

BAD = "\\ud800"  # the six characters of the JSON escape, as they are sent
JSON = {"Content-Type": "application/json"}


def _refusal(*loc):
    return {
        "detail": [{"type": "invalid_character", "loc": ["body", *loc], "msg": MESSAGE}]
    }


def _answers(client, project=""):
    """What each route with a JSON body answers to one, `project` in its path."""
    answers = {}
    for path, operations in main.app.openapi()["paths"].items():
        url = re.sub(r"\{\w+\}", project or "x", path)
        for method, operation in operations.items():
            content = operation.get("requestBody", {}).get("content", {})
            if "application/json" in content:
                r = client.request(
                    method, url, content=f'{{"a": "{BAD}"}}', headers=JSON
                )
                answers[method, path] = (r.status_code, r.json())
    assert len(answers) > 200
    return answers


REFUSED = (422, _refusal("a"))


def test_every_route_refuses_it_and_the_answer_says_nothing_of_the_project(
    world, client, other_org_client
):
    """An own project, somebody else's and one that does not exist."""
    for who, project in (
        (client, world["project"]),
        (other_org_client, world["project"]),
        (other_org_client, "no-such-project"),
    ):
        answers = _answers(who, project)
        assert {k: a for k, a in answers.items() if a != REFUSED} == {}


def test_a_viewers_write_still_gets_the_viewers_answer(world, as_user):
    answers = _answers(as_user(world["viewer"]), world["project"])
    other = [a for a in answers.values() if a != REFUSED]
    assert len(other) > 50
    assert {(status, body["detail"]["error_kind"]) for status, body in other} == {
        (403, KIND)
    }


def test_without_sign_in_the_answer_stays_401(anon_client):
    statuses = [status for status, _ in _answers(anon_client).values()]
    assert set(statuses) == {401, 422}
    assert statuses.count(422) < 20  # the routes that are open without sign-in


@pytest.fixture(scope="module")
def small():
    """The check in front of routes that take any body and say what they got."""
    app = FastAPI(dependencies=[Depends(refuse_invalid_characters)])
    app.exception_handler(main.RequestValidationError)(main._request_validation_as_422)

    @app.api_route("/parsed", methods=["POST", "DELETE"])
    def parsed(body=Body(None)):
        return {"got": body if isinstance(body, dict) else type(body).__name__}

    @app.post("/typed")
    def typed(a: str = Body(embed=True)):
        return {"got": a}

    @app.post("/raw")
    async def raw(request: Request):
        return {"already read": hasattr(request, "_body")}

    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(
    "body, loc",
    [
        (f'"{BAD}"', []),
        (f'{{"a": 1, "b": [1, {{"c": "x{BAD}"}}]}}', ["b", 1, "c"]),
        (f'{{"a": {{"{BAD}": 1}}}}', ["a"]),
        (b'{"a": "\xed\xa0\x80"}', ["a"]),
        ('{"a": "\ud800"}'.encode("utf-16", "surrogatepass"), ["a"]),
        ('{"a": "\ud800"}'.encode("utf-32", "surrogatepass"), ["a"]),
        ('{"a": "\ud800\u4e80"}'.encode("utf-16-le", "surrogatepass"), ["a"]),
        (f'{{"a": "\\ud83d\\ude00", "b": "{BAD}", "c": "{BAD}"}}', ["b"]),
    ],
    ids=[
        "whole body",
        "nested",
        "key",
        "raw bytes",
        "utf-16",
        "utf-32",
        "utf-16 with no mark",
        "first",
    ],
)
def test_the_refusal_names_the_field_and_never_repeats_the_text(small, body, loc):
    r = small.post("/parsed", content=body, headers=JSON)
    assert r.status_code == 422, r.text[:200]
    assert r.json() == _refusal(*loc)


def test_the_place_is_shortened(small):
    body = f'"{BAD}"'
    for _ in range(9):
        body = f'{{"{"k" * 61}": {body}}}'
    r = small.post("/parsed", content=body, headers=JSON)
    assert r.json() == _refusal(*["k" * 60 + "…"] * 8, "…")


@pytest.mark.parametrize(
    "body, got",
    [
        ('{"a": "\\ud83d\\ude00"}', "😀"),
        ('{"a": "😀"}', "😀"),
        ('{"a": "\\\\ud800"}', "\\ud800"),
        ('{"a": "😀"}'.encode("utf-16"), "😀"),
        ('{"a": "\\u0000"}', "\0"),
    ],
    ids=["escaped pair", "raw pair", "an escape as plain text", "utf-16", "nul"],
)
def test_valid_text_is_untouched(small, body, got):
    r = small.post("/parsed", content=body, headers=JSON)
    assert (r.status_code, r.json()) == (200, {"got": {"a": got}})


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_other_json_types_and_a_delete_are_covered(small, method):
    r = small.request(
        method,
        "/parsed",
        content=f'{{"a": "{BAD}"}}',
        headers={"Content-Type": "application/merge-patch+json"},
    )
    assert r.json() == _refusal("a")


def test_a_body_the_route_reads_itself_is_not_read_here(small):
    r = small.post("/raw", content=f'{{"a": "{BAD}"}}', headers=JSON)
    assert r.json() == {"already read": False}


def _parses(depth):
    try:
        json.loads("[" * depth + "]" * depth)
    except RecursionError:
        return False
    return True


def _deepest():
    low, high = 1, 1_000_000
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (mid, high) if _parses(mid) else (low, mid)
    return low


def test_the_deepest_body_the_parser_accepts_is_searched(small):
    deepest = _deepest()
    for depth in (deepest // 2, deepest, 2 * deepest):
        body = "[" * depth + f'"{BAD}"' + "]" * depth
        r = small.post("/parsed", content=body, headers=JSON)
        assert 400 <= r.status_code < 500, (depth, r.status_code)
    data = "\ud800"
    for _ in range(100_000):
        data = [data]
    assert _invalid_text(data) == (0,) * 8 + ("…",)


@contextmanager
def _pause_gc():
    # A full collection here can charge the search for objects left by earlier tests.
    enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()


@pytest.mark.parametrize("item", ["😀", []], ids=["texts", "lists"])
def test_a_wide_and_deep_body_is_searched_in_a_moment(item):
    """About 0.1 s; writing each place in full would take 1,000 times the work."""
    data = [item] * 200_000
    for _ in range(1_000):
        data = [data]
    with _pause_gc():
        start = time.perf_counter()
        assert _invalid_text(data) is None
        elapsed = time.perf_counter() - start
    assert elapsed < 3


def test_a_refusal_leaves_out_an_input_too_deep_to_repeat(small):
    error = {"type": "string_type", "loc": ["body", "a"]}
    for depth, repeated in ((3, True), (_deepest() // 2, False)):
        body = f'{{"a": {"[" * depth}"\\ud83d\\ude00"{"]" * depth}}}'
        r = small.post("/typed", content=body, headers=JSON)
        assert r.status_code == 422
        assert r.json()["detail"][0].items() >= error.items()
        assert ("input" in r.json()["detail"][0]) == repeated
