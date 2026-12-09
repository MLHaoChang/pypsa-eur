# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Say which solve a results read was served from (template-e2e 58).

After a Guided study the results routes read the study's own solve when the live network has none
(`services/study_solve.py`). This pure ASGI middleware opens a per-request record for `/api/results`
reads and, when a route marked it, adds `X-Results-Source: study` to the response, or for a stale run's
solve-time copy `X-Results-Source: snapshot` with `X-Results-State: out_of_date`. A live read adds nothing. Pure ASGI (not `BaseHTTPMiddleware`) so the record is set in the context the route runs in.
"""

from __future__ import annotations

from services import study_solve

_PREFIX = "/api/results"

# The headers a 2xx served from each source adds. A stale run's solve-time copy (provenance-graph 14) is
# served labelled out of date: the same `X-Results-State` the withholding 204 of provenance-graph 13 carries.
_LABELS = {
    "study": [(study_solve.SOURCE_HEADER.lower().encode("latin-1"), b"study")],
    "snapshot": [
        (study_solve.SOURCE_HEADER.lower().encode("latin-1"), b"snapshot"),
        (b"x-results-state", b"out_of_date"),
    ],
}


class ResultsSourceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(
            _PREFIX
        ):
            await self.app(scope, receive, send)
            return
        served, token = study_solve.open_served()

        async def send_with_source(message):
            # Only a response that served the study's figures says so: a 204 (nothing to serve) or
            # a refusal carries no source, whatever the route resolved on the way (GK A F4).
            status = message.get("status")
            source = served.get("source")
            if (
                message.get("type") == "http.response.start"
                and source in _LABELS
                and isinstance(status, int)
                and 200 <= status < 300
                and status != 204
            ):
                headers = list(message.get("headers") or [])
                headers.extend(_LABELS[source])
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_source)
        finally:
            study_solve.close_served(token)
