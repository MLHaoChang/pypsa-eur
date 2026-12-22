# ruff: noqa
"""A/B experiment only: the real app wrapped with gzip + immutable caching for /assets and /fonts."""

from starlette.middleware.gzip import GZipMiddleware
from main import app as inner


async def _cached(scope, receive, send):
    async def s(m):
        if m["type"] == "http.response.start" and scope["path"].startswith(
            ("/assets/", "/fonts/")
        ):
            m["headers"] = list(m["headers"]) + [
                (b"cache-control", b"public, max-age=31536000, immutable")
            ]
        await send(m)

    await inner(scope, receive, s if scope["type"] == "http" else send)


app = GZipMiddleware(_cached, minimum_size=1000, compresslevel=6)
