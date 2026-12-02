# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The results-source middleware and the shared cost figure (template-e2e 58), as units."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from services import study_solve
from services.adequacy.report import cost_before_shortfall
from services.results_source_middleware import ResultsSourceMiddleware

HEADER = study_solve.SOURCE_HEADER.lower().encode("latin-1")


def _run(scope, messages, mark=True):
    """Drive the middleware over an app that marks a study read (``mark``) and sends ``messages``;
    return what reached the server and what the app saw as the open record."""
    seen, sent = {}, []

    async def app(scope, receive, send):
        seen["served"] = study_solve._SERVED.get()
        if mark:
            study_solve.note_study_read()
        for m in messages:
            await send(dict(m))

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request"}

    asyncio.run(ResultsSourceMiddleware(app)(scope, receive, send))
    return sent, seen["served"]


def _start(headers=None):
    m = {"type": "http.response.start", "status": 200}
    if headers is not None:
        m["headers"] = headers
    return m


def test_a_study_read_under_results_gets_the_header():
    sent, served = _run(
        {"type": "http", "path": "/api/results/x"},
        [_start([]), {"type": "http.response.body"}],
    )
    assert served == {"source": "study"}
    assert (HEADER, b"study") in sent[0]["headers"]
    assert "headers" not in sent[1]  # only the start message carries headers


def test_a_start_message_without_headers_still_gets_it():
    sent, _ = _run({"type": "http", "path": "/api/results/x"}, [_start()])
    assert sent[0]["headers"] == [(HEADER, b"study")]


def test_a_live_read_gets_no_header():
    sent, _ = _run({"type": "http", "path": "/api/results/x"}, [_start([])], mark=False)
    assert sent[0]["headers"] == []


def test_other_paths_open_no_record():
    sent, served = _run(
        {"type": "http", "path": "/api/simulation/status"}, [_start([])]
    )
    assert served is None and sent[0]["headers"] == []


def test_non_http_scopes_open_no_record():
    sent, served = _run({"type": "websocket", "path": "/api/results/x"}, [_start([])])
    assert served is None and sent[0]["headers"] == []


def test_the_record_closes_after_the_request():
    _run({"type": "http", "path": "/api/results/x"}, [_start([])])
    assert study_solve._SERVED.get() is None


@pytest.mark.parametrize(
    ("captured", "expected"),
    [
        (None, 100.0),
        ({}, 100.0),
        ({"lost_load_cost_eur": None}, 100.0),
        ({"lost_load_cost_eur": 30.0}, 70.0),
    ],
)
def test_cost_before_shortfall(captured, expected):
    assert cost_before_shortfall(
        SimpleNamespace(objective=100.0), captured
    ) == pytest.approx(expected)


@pytest.mark.parametrize("objective", [None, float("nan"), float("inf"), "x"])
def test_cost_before_shortfall_without_a_finite_objective(objective):
    assert cost_before_shortfall(SimpleNamespace(objective=objective), {}) is None


@pytest.mark.parametrize("status", [204, 304, 404, 409, 500])
def test_a_reply_that_served_nothing_gets_no_header(status):
    """F4: only a 2xx with a body says it is the study's."""
    sent, _ = _run(
        {"type": "http", "path": "/api/results/x"},
        [{"type": "http.response.start", "status": status, "headers": []}],
    )
    assert sent[0]["headers"] == []
