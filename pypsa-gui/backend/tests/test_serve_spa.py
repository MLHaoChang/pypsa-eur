"""
Serving the built SPA from FastAPI (spec workstream C).

Placement is the whole task. FastAPI matches routes in registration order, and
`@app.get("/api/health")` is declared AFTER the last include_router — so a
catch-all inserted between them matches GET /api/health first,
`is_static_asset("/api/health")` returns True, and health 404s. That breaks
spa.html's pre-React boot gate and AuthModeProvider, which is a confusing
failure to diagnose from the browser. `test_api_routes_are_not_swallowed` is the
regression guard.

The dist fixture builds a throwaway tree rather than using the real
frontend/dist: the real one has content-hashed asset names that change on every
build, and depending on a build artifact would make these tests fail on a clean
checkout.
"""
import gzip
import os
import time

import pytest
from fastapi.testclient import TestClient

import local_mode
import main
import settings as settings_module
import static_gate


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html data-pypsa-page='login'></html>", encoding="utf-8")
    (d / "login.html").write_text("<html data-pypsa-page='login'></html>", encoding="utf-8")
    (d / "spa.html").write_text("<html id='spa'></html>", encoding="utf-8")
    (d / "assets" / "spa.js").write_text("console.log(1)", encoding="utf-8")
    (d / "brand.css").write_text("body{}", encoding="utf-8")
    return d


@pytest.fixture
def local_spa_client(_auth_db, dist, monkeypatch, tmp_path):
    monkeypatch.setenv("PYPSAGUI_LOCAL_MODE", "1")
    # local mode's lifespan calls ensure_app_dirs(); without this it would
    # mkdir the developer's real ~/Library/Application Support/PyPSA GUI/.
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    # Set FIRST, then clear — clearing first would repopulate from the old env
    # on the next read. Same ordering contract as test_dynamic_origin.
    settings_module.get_settings.cache_clear()
    _engine, session_local = _auth_db
    with session_local() as db:
        local_mode.ensure_local_identity(db)
    try:
        with TestClient(main.app) as c:
            c.cookies.clear()
            yield c
    finally:
        settings_module.get_settings.cache_clear()
        with session_local() as db:
            local_mode.remove_local_identity(db)


def test_serves_spa_at_root(local_spa_client):
    r = local_spa_client.get("/")
    assert r.status_code == 200 and "id='spa'" in r.text


@pytest.mark.parametrize("path", ["/projects", "/app", "/admin/users"])
def test_serves_spa_for_deep_links(local_spa_client, path):
    r = local_spa_client.get(path)
    assert r.status_code == 200 and "id='spa'" in r.text


def test_assets_are_served_verbatim(local_spa_client):
    """
    Load-bearing for the mount being resolved per request rather than at import.
    `frontend_dist` points at the real dist when main.py is imported, so a mount
    that captured its directory then would serve THAT tree and 404 here.
    """
    assert local_spa_client.get("/assets/spa.js").status_code == 200
    assert local_spa_client.get("/brand.css").status_code == 200


def test_api_routes_are_not_swallowed(local_spa_client):
    """Regression guard for the catch-all placement."""
    r = local_spa_client.get("/api/health")
    assert r.status_code == 200 and "auth_enabled" in r.json()


def test_unknown_asset_404s_rather_than_returning_html(local_spa_client):
    assert local_spa_client.get("/assets/missing.js").status_code == 404


def test_traversal_is_refused(local_spa_client):
    assert local_spa_client.get("/assets/../../settings.py").status_code == 404


# ── `_entry_under`: the id is a lookup key, never a path fragment ───────────
#
# The case above cannot reach the handler with a traversal in it: httpx
# resolves `..` against the URL before sending, so `/assets/../../settings.py`
# leaves as `/settings.py`. It still asserts something worth asserting — that
# a real backend source file is not served — but it does NOT exercise the
# containment logic, so these go at the helper.
#
# `_entry_under` replaced `(dist / full_path).resolve()` plus an
# `is_relative_to` check. Both refuse traversal; only one refuses it by
# construction, and the difference is why CodeQL reported the request tainted
# into `FileResponse` (`py/path-injection` does not model `is_relative_to` as
# a barrier).

def test_entry_under_finds_a_real_file(dist):
    got = main._entry_under(dist, "brand.css")
    assert got is not None and got.is_file()
    assert got.read_text() == "body{}"


def test_entry_under_walks_nested_segments(dist):
    got = main._entry_under(dist, "assets/spa.js")
    assert got is not None and got.name == "spa.js"
    assert got.parent.name == "assets"


@pytest.mark.parametrize("hostile", [
    "../settings.py",
    "../../settings.py",
    "assets/../../settings.py",
    "..",
    ".",
    "./brand.css",
    "/etc/passwd",
    "assets/../brand.css",      # would resolve INSIDE dist, and is still refused:
                                # `..` is not an entry name, so it cannot match
])
def test_entry_under_never_leaves_the_dist_tree(dist, tmp_path, hostile):
    """
    `iterdir()` never yields an entry named `.` or `..`, so a segment naming
    either matches nothing. Traversal is not rejected here — it is
    unrepresentable.
    """
    # A real file one level up, so "refused" cannot be confused with "absent".
    (tmp_path / "settings.py").write_text("SECRET = 1", encoding="utf-8")
    assert main._entry_under(dist, hostile) is None


def test_entry_under_refuses_a_symlink_out_of_the_dist_tree(dist, tmp_path):
    """
    THE ONE THE FIRST VERSION GOT WRONG, and the reason the containment check
    is not decorative.

    `iterdir()` yields a symlink as an ordinary child, so it matches by name,
    and `is_file()` follows it. A walk that only checks "does each segment name
    a real entry" therefore MATCHES, opens and serves `dist/escape.css ->
    /etc/passwd`. The code this replaced resolved the path and failed
    `is_relative_to`, so it 404'd — meaning the rewrite was a regression, not a
    refactor, until the resolve came back.

    An independent review found it; nothing in this file did, because no case
    here had ever created a symlink.
    """
    secret = tmp_path / "SECRET.txt"
    secret.write_text("backend source", encoding="utf-8")
    (dist / "escape.css").symlink_to(secret)

    assert main._entry_under(dist, "escape.css") is None


def test_entry_under_still_serves_a_symlink_that_stays_inside(dist):
    """
    The other half, so the fix is a containment check and not a symlink ban:
    the old code resolved and required containment, so a link pointing WITHIN
    `dist` was served. That still holds.
    """
    (dist / "alias.css").symlink_to(dist / "brand.css")

    got = main._entry_under(dist, "alias.css")
    assert got is not None and got.read_text() == "body{}"


def test_the_route_refuses_an_escaping_symlink(local_spa_client, dist, tmp_path):
    """At the route, not just the helper: a 404, not the file's contents."""
    secret = tmp_path / "SECRET.txt"
    secret.write_text("backend source", encoding="utf-8")
    (dist / "leak.css").symlink_to(secret)

    resp = local_spa_client.get("/leak.css")
    assert resp.status_code == 404, resp.text
    assert "backend source" not in resp.text


def test_entry_under_refuses_a_directory(dist):
    """`assets` exists but is not a file; FileResponse on a directory is a 500."""
    assert main._entry_under(dist, "assets") is None


def test_entry_under_refuses_an_empty_or_missing_name(dist):
    assert main._entry_under(dist, "") is None
    assert main._entry_under(dist, "/") is None
    assert main._entry_under(dist, "nope.css") is None


def test_entry_under_refuses_descending_through_a_file(dist):
    """`brand.css/anything` — `iterdir()` on a file raises, and that is a miss
    rather than a 500."""
    assert main._entry_under(dist, "brand.css/nested.css") is None


def test_head_is_supported(local_spa_client):
    assert local_spa_client.head("/projects").status_code == 200


# ── Compressed and cached assets ────────────────────────────────────────────

APP_JS = "/assets/spa-B7rHIZCa.js"
SOURCE = b"console.log('app');" * 200
YEAR = "public, max-age=31536000, immutable"


def _vary(response) -> set[str]:
    return {name.strip() for name in response.headers.get("vary", "").split(",")}


def _set_age(file, seconds):
    changed = time.time() - seconds
    os.utime(file, (changed, changed))


@pytest.fixture
def built(dist):
    """The app script as the build leaves it: the file and its `.gz`."""
    script = dist / APP_JS.lstrip("/")
    script.write_bytes(SOURCE)
    packed = script.with_name(script.name + ".gz")
    packed.write_bytes(gzip.compress(SOURCE))
    for file in (script, packed):
        _set_age(file, 3600)
    return script


@pytest.mark.parametrize("header, expected", [
    ("gzip, deflate, br, zstd", True),
    ("GZIP", True),
    ("br;q=1.0, gzip;q=0.8", True),
    ("*", True),
    ("", False),
    ("identity", False),
    ("br", False),
    ("gzip;q=0", False),
    ("gzip; q=0.000", False),
    ("*, gzip;q=0", False),
    ("gzip;q=high", False),
    ("x-gzipped", False),
])
def test_accepts_gzip(header, expected):
    assert static_gate.accepts_gzip(header) is expected


def test_the_compressed_file_is_served_to_a_browser_that_takes_it(local_spa_client, built):
    r = local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip, deflate, br"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) == len(gzip.compress(SOURCE))
    assert r.content == SOURCE  # httpx decodes it, as a browser does
    assert r.headers["content-type"].startswith("text/javascript")
    assert "Accept-Encoding" in _vary(r)
    assert r.headers["cache-control"] == YEAR


@pytest.mark.parametrize("accept", ["identity", "br", "gzip;q=0"])
def test_the_plain_file_is_served_to_any_other_client(local_spa_client, built, accept):
    r = local_spa_client.get(APP_JS, headers={"Accept-Encoding": accept})
    assert "content-encoding" not in r.headers
    assert int(r.headers["content-length"]) == len(SOURCE)
    assert r.content == SOURCE
    # Without Vary here too, a shared cache would hand this copy to everyone.
    assert "Accept-Encoding" in _vary(r)
    assert r.headers["cache-control"] == YEAR


def test_a_build_without_compressed_files_still_works(local_spa_client, built):
    built.with_name(built.name + ".gz").unlink()
    r = local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.content == SOURCE
    assert "content-encoding" not in r.headers


@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_head_matches_get(local_spa_client, built, accept):
    headers = {"Accept-Encoding": accept}
    get = local_spa_client.get(APP_JS, headers=headers)
    head = local_spa_client.head(APP_JS, headers=headers)
    assert head.status_code == 200 and head.content == b""
    for name in ("content-length", "content-type", "content-encoding", "etag", "vary", "cache-control"):
        assert head.headers.get(name) == get.headers.get(name), name


@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_a_range_is_cut_from_the_file_a_full_request_gets(local_spa_client, built, accept):
    stored = gzip.compress(SOURCE) if accept == "gzip" else SOURCE
    with local_spa_client.stream(
        "GET", APP_JS, headers={"Accept-Encoding": accept, "Range": "bytes=10-19"}
    ) as r:
        body = b"".join(r.iter_raw())
    assert r.status_code == 206
    assert body == stored[10:20]
    assert r.headers["content-range"] == f"bytes 10-19/{len(stored)}"
    assert r.headers.get("content-encoding") == ("gzip" if accept == "gzip" else None)
    assert "Accept-Encoding" in _vary(r)


def test_a_resumed_download_never_joins_the_two_files(local_spa_client, built):
    """A client holding compressed bytes that then asks for the plain file's
    rest gets the whole file, because the ETags differ."""
    etag = local_spa_client.head(APP_JS, headers={"Accept-Encoding": "gzip"}).headers["etag"]
    r = local_spa_client.get(
        APP_JS, headers={"Accept-Encoding": "identity", "Range": "bytes=10-", "If-Range": etag}
    )
    assert r.status_code == 200 and r.content == SOURCE


@pytest.mark.parametrize("accept", ["gzip", "identity"])
def test_an_unchanged_asset_revalidates_to_304(local_spa_client, built, accept):
    headers = {"Accept-Encoding": accept}
    etag = local_spa_client.get(APP_JS, headers=headers).headers["etag"]
    r = local_spa_client.get(APP_JS, headers={**headers, "If-None-Match": etag})
    assert r.status_code == 304 and r.content == b""
    assert "content-encoding" not in r.headers
    assert "Accept-Encoding" in _vary(r) and r.headers["cache-control"] == YEAR


def test_the_gz_file_is_not_a_page_of_its_own(local_spa_client, built):
    assert local_spa_client.get(f"{APP_JS}.gz").status_code == 404


def test_a_compressed_symlink_out_of_the_assets_is_refused(local_spa_client, built, tmp_path):
    secret = tmp_path / "secret.gz"
    secret.write_bytes(gzip.compress(b"secret"))
    packed = built.with_name(built.name + ".gz")
    packed.unlink()
    packed.symlink_to(secret)
    r = local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip"})
    assert r.content == SOURCE and "content-encoding" not in r.headers


def test_encoded_traversal_is_refused_with_gzip(local_spa_client, built, dist):
    (dist.parent / "outside.js").write_bytes(SOURCE)
    (dist.parent / "outside.js.gz").write_bytes(gzip.compress(SOURCE))
    for path in ("/assets/%2e%2e/%2e%2e/outside.js", "/assets/..%2f..%2foutside.js"):
        r = local_spa_client.get(path, headers={"Accept-Encoding": "gzip"})
        assert r.status_code == 404, path


def test_only_hashed_names_are_kept_for_a_year(local_spa_client, dist):
    for folder in ("fonts", "img"):
        (dist / folder).mkdir()
    (dist / "fonts" / "inter-latin-wght-normal.woff2").write_bytes(b"font")
    (dist / "img" / "login-bg.jpg").write_bytes(b"image")
    looks_hashed = dist / "img" / "roof-textures.jpg"  # eight letters after the dash
    looks_hashed.write_bytes(b"image")
    _set_age(looks_hashed, 3600)
    _set_age(dist / "assets" / "spa.js", 3600)  # old, so only its name keeps it from a year
    for path, expected in {
        "/fonts/inter-latin-wght-normal.woff2": "no-cache",
        "/img/login-bg.jpg": "no-cache",
        "/img/roof-textures.jpg": "no-cache",
        "/brand.css": "no-store",
        "/assets/spa.js": "no-store",
    }.items():
        r = local_spa_client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == expected, path
        again = local_spa_client.get(path, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304, path


def test_a_file_settles_at_exactly_a_minute():
    assert static_gate.asset_cache_control(APP_JS, age=59.9) == "no-store"
    assert static_gate.asset_cache_control(APP_JS, age=60) == YEAR


@pytest.mark.parametrize("accept", ["gzip", "identity"])
@pytest.mark.parametrize("age, expected", [
    (0, "no-store"),
    (50, "no-store"),
    (70, YEAR),
    (-3600, "no-store"),  # dated in the future
])
def test_a_file_is_kept_only_once_it_has_settled(local_spa_client, built, accept, age, expected):
    """Only the file that is sent counts, so the other one gets the other age."""
    packed = built.with_name(built.name + ".gz")
    sent, other = (packed, built) if accept == "gzip" else (built, packed)
    _set_age(sent, age)
    _set_age(other, 0 if expected == YEAR else 3600)
    r = local_spa_client.get(APP_JS, headers={"Accept-Encoding": accept})
    assert r.headers.get("content-encoding") == ("gzip" if accept == "gzip" else None)
    assert r.headers["cache-control"] == expected


def test_a_half_written_script_is_not_kept(local_spa_client, built):
    """A request during a build in place: the script is cut short, its `.gz` gone."""
    built.with_name(built.name + ".gz").unlink()
    built.write_bytes(SOURCE[:200])
    cut = local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip"})
    assert cut.content == SOURCE[:200] and cut.headers["cache-control"] == "no-store"
    built.write_bytes(SOURCE)
    whole = local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip"})
    assert whole.status_code == 200 and whole.content == SOURCE


def test_a_missing_asset_is_not_cached(local_spa_client):
    r = local_spa_client.get("/assets/spa-AAAAAAAA.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 404 and "cache-control" not in r.headers


def test_an_api_response_is_not_compressed(local_spa_client):
    r = local_spa_client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "content-encoding" not in r.headers


def test_an_update_never_mixes_old_and_new_files(local_spa_client, built, dist):
    """
    A browser that used the old version comes back after an update. It may keep
    only files whose names change with their content, so the page and brand.css
    come from the new version, and the old script's name is gone, not reused.
    """
    page = dist / "spa.html"
    page.write_text(f'<script src="{APP_JS}"></script>', encoding="utf-8")
    old_css = local_spa_client.get("/brand.css")
    for path in ("/", "/projects", "/brand.css"):
        assert local_spa_client.get(path).headers["cache-control"] == "no-store", path

    new_js = "/assets/spa-Zz_9-xY1.js"
    built.unlink()
    built.with_name(built.name + ".gz").unlink()
    (dist / new_js.lstrip("/")).write_text("new", encoding="utf-8")
    page.write_text(f'<script src="{new_js}"></script>', encoding="utf-8")
    css = dist / "brand.css"
    css.write_text("html{}", encoding="utf-8")  # the same length as before
    stat = css.stat()
    os.utime(css, (stat.st_atime, stat.st_mtime + 60))

    html = local_spa_client.get("/projects").text
    assert new_js in html and APP_JS not in html
    r = local_spa_client.get("/brand.css", headers={"If-None-Match": old_css.headers["etag"]})
    assert r.status_code == 200 and r.text == "html{}"
    assert local_spa_client.get(APP_JS, headers={"Accept-Encoding": "gzip"}).status_code == 404
