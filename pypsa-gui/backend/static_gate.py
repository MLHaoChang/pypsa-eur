"""
Server-side port of `frontend/vite.auth-gate.ts`.

That gate is a Vite DEV-SERVER plugin: it rewrites `req.url` per request and
emits nothing into `dist/`. Serving the built SPA from FastAPI therefore needs
the logic reimplemented, not copied. `vite.config.ts:13` also sets
`appType: 'mpa'`, which disables Vite's own SPA history fallback, so there is no
built-in behaviour to fall back on either.

Two traps a stock `StaticFiles(html=True)` mount walks into:
  * `dist/index.html` is the LOGIN page and contains no React entry. A catch-all
    that serves it for `/projects` renders a sign-in form instead of the app.
  * Wiring "/" to spa.html instead loops: spa.html's pre-React boot gate does
    `location.replace('/?needLogin=…')` on a 401, and "/" would serve spa.html
    again.

Deliberately pure functions — the FastAPI wiring lives in main.py so this stays
testable without a TestClient.

One shape difference from the TypeScript original, which is not an oversight:
`vite.auth-gate.ts` carries a three-state `backend` ('auth-on' / 'auth-off' /
'unreachable') because a dev-server plugin probes the API over HTTP and has to
fail closed when it cannot reach it. In-process there is no such state — this
code IS the backend — so the parameter collapses to `local_mode`.
"""
from __future__ import annotations

import re

SPA = "spa.html"
LOGIN = "index.html"

# `/src/`, `/@` and `/node_modules/` from the TS original are dev-server-only
# and have no meaning against a built dist. `/img/` and `/brand.css` are the
# real dist's other two asset roots.
_ASSET_PREFIXES = ("/assets/", "/img/", "/api/", "/favicon")
_ASSET_FILES = ("/brand.css",)

# Pages an anonymous user must reach to finish onboarding. Exact match only;
# the token is checked (and consumed once) by the API, not by this gate.
ANON_SPA_PATHS = frozenset({"/set-password", "/reset-password"})

Decision = tuple[str, str]

IMMUTABLE = "public, max-age=31536000, immutable"
NO_STORE = "no-store"

# Vite's `[name]-[hash].[ext]`, whose hash is eight base64url characters.
_HASHED_NAME = re.compile(r"-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+$")


# A build into a folder that is being served rewrites its files in place. One
# changed this recently may still be half written.
SETTLED_SECONDS = 60


def asset_cache_control(path: str, *, age: float) -> str:
    """
    For a file under /assets: a year if its name changes with its content.

    `age` is the seconds since the file changed. A young file is not kept, or a
    browser could hold a half-written script for that year. A negative age (a
    file dated in the future) counts as young.
    """
    if not _HASHED_NAME.search(path):
        return unhashed_cache_control(path)
    return IMMUTABLE if age >= SETTLED_SECONDS else NO_STORE


def unhashed_cache_control(path: str) -> str:
    """
    For a file that keeps its name across versions, such as /brand.css.

    Styles and scripts must match the page, so they are never kept: on the back
    button browsers reuse a `no-cache` copy without asking, which paired an
    updated page with the old brand.css. Fonts, images and models are kept but
    checked on every load.
    """
    return NO_STORE if path.endswith((".css", ".js")) else "no-cache"


def accepts_gzip(accept_encoding: str) -> bool:
    """Whether an Accept-Encoding header allows gzip. `gzip;q=0` refuses it."""
    weights: dict[str, float] = {}
    for item in accept_encoding.lower().split(","):
        coding, _, weight = item.partition(";")
        try:
            weights[coding.strip()] = float(weight.strip().removeprefix("q=") or 1)
        except ValueError:
            weights[coding.strip()] = 0.0
    return weights.get("gzip", weights.get("*", 0.0)) > 0


def is_static_asset(path: str) -> bool:
    """True for anything served verbatim rather than routed."""
    if path.startswith(_ASSET_PREFIXES) or path in _ASSET_FILES:
        return True
    leaf = path.rsplit("/", 1)[-1]
    # Any leaf with an extension is a file request — except .html, which is a
    # document this gate is responsible for routing.
    return "." in leaf and not leaf.endswith(".html")


def decide_route(path: str, *, local_mode: bool, authed: bool) -> Decision:
    """Which document to serve. Returns ("serve", filename) or ("redirect", location)."""
    if local_mode:
        # No login exists. Every HTML route is the app — including "/", which is
        # what breaks the redirect loop described above.
        return ("serve", SPA)

    if path == "/login.html":
        # login.html, not index.html. vite.auth-gate.ts:49 passes this path
        # through to dist/login.html. The two differ only in the /brand.css
        # address the build writes, but the port should not quietly substitute
        # one file for the other.
        return ("serve", "login.html")

    if authed:
        if path in ("/", "/index.html"):
            return ("redirect", "/projects")
        return ("serve", SPA)

    if path == f"/{SPA}":
        return ("redirect", "/")
    if path in ANON_SPA_PATHS:
        return ("serve", SPA)
    return ("serve", LOGIN)
