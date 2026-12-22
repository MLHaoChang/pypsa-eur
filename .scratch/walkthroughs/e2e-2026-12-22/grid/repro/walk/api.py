import http.cookiejar
import json
import os
import pathlib
import urllib.request

B = "http://127.0.0.1:8000/api"
CJ = http.cookiejar.MozillaCookieJar("/tmp/claude-0/s/013575320718/scratchpad/w/cj.txt")
try:
    CJ.load(ignore_discard=True)
except Exception:
    pass
OP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CJ))


def call(m, p, body=None, raw=False, timeout=300, files=None, form=None):
    h = {}
    d = None
    if files is not None:
        b = "XXBOUNDXX"
        out = b""
        for k, v in (form or {}).items():
            out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, fn, data in files:
            out += (
                f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
                + data
                + b"\r\n"
            )
        d = out + f"--{b}--\r\n".encode()
        h["Content-Type"] = f"multipart/form-data; boundary={b}"
    elif body is not None:
        d = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    for c in CJ:
        if "csrf" in c.name.lower():
            h["X-CSRF-Token"] = c.value
    r = urllib.request.Request(B + p, data=d, headers=h, method=m)
    try:
        x = OP.open(r, timeout=timeout)
        t = x.read()
        s = x.status
    except urllib.error.HTTPError as e:
        t = e.read()
        s = e.code
    CJ.save(ignore_discard=True)
    if raw:
        return s, t
    try:
        return s, json.loads(t)
    except Exception:
        return s, t[:500]


def login():
    pw = (
        pathlib.Path(
            os.path.expanduser("~/.local/share/PyPSA Studio/dev-admin-password")
        )
        .read_text()
        .strip()
    )
    return call("POST", "/auth/login", {"email": "admin@example.com", "password": pw})
