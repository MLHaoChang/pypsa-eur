# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Call the local dev API as the browser's sign-in: api.py GET|POST|PUT <path> [json]."""

import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request

SCRATCH = os.environ["E2E_SCRATCH"]
BASE = "http://127.0.0.1:8000"
jar = http.cookiejar.CookieJar()
with open(os.path.join(SCRATCH, "ck.json")) as fh:
    for c in json.load(fh):
        jar.set_cookie(
            http.cookiejar.Cookie(
                0, c["name"], c["value"], None, False, "127.0.0.1", False, False,
                c["path"], True, False, None, True, None, None, {},
            )
        )  # fmt: skip
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar)
)


def call(method, path, body=None):
    """Return (status, parsed JSON or raw bytes)."""
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "content-type": "application/json",
            "Origin": "http://127.0.0.1:5173",
        },
    )
    for c in jar:
        if "csrf" in c.name.lower():
            req.add_header("X-CSRF-Token", c.value)
    try:
        res = opener.open(req, timeout=60)
    except urllib.error.HTTPError as err:
        res = err
    data = res.read()
    try:
        return res.status, json.loads(data)
    except ValueError:
        return res.status, data


if __name__ == "__main__":
    print(
        call(
            sys.argv[1],
            sys.argv[2],
            json.loads(sys.argv[3]) if len(sys.argv) > 3 else None,
        )
    )
