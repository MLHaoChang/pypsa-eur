"""
The assistant sends only the configured key.

Checked on the wire: a server on this machine records what the real SDK client
sends. Every value is made up.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("anthropic")

KEY, TOKEN = "made-up-key", "made-up-token"


@pytest.fixture
def requests_seen(monkeypatch):
    seen: list[dict[str, str]] = []

    class _Handler(BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            seen.append({name.lower(): value for name, value in self.headers.items()})
            self.send_response(401)
            self.send_header("content-length", "0")
            self.end_headers()

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", TOKEN)
    yield seen
    server.shutdown()
    server.server_close()


def _assert_only_the_key(seen):
    assert len(seen) == 1
    headers = seen[0]
    # Which of the two headers carries the key depends on the SDK version.
    credentials = [
        headers[name] for name in ("x-api-key", "authorization") if name in headers
    ]
    assert len(credentials) == 1 and KEY in credentials[0]
    assert not [name for name, value in headers.items() if TOKEN in value]


def test_the_assistant_sends_only_the_key(requests_seen):
    from harness.providers.anthropic import AnthropicProvider, build_client

    client, error = build_client()
    assert error is None
    assert AnthropicProvider(client).probe("any-model")[0] == "unauthorized"
    _assert_only_the_key(requests_seen)


def test_the_key_check_in_settings_sends_only_the_key(requests_seen):
    from routers.local_settings import probe_api_key

    assert probe_api_key()[0] == "rejected"
    _assert_only_the_key(requests_seen)
