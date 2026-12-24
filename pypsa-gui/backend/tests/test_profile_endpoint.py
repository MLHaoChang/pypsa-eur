"""
A model profile with its own address uses that address and only its own key.

A real SDK client talks to servers on this machine that record what arrives;
every value is made up and nothing leaves the machine.
"""

from __future__ import annotations

import ast
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from harness.protocol import LLMRequest, ProviderError
from harness.providers import wiring
from services import llm_config

OWN_KEY = "made-up-profile-key"
SLOT = "PYPSA_GUI_LLM_KEY__MY_SERVER"


class _Server:
    """Records the headers of every request; answers 401, or a redirect."""

    def __init__(self, redirect_to: str | None = None):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("content-length") or 0))
                seen.append({k.lower(): v for k, v in self.headers.items()})
                self.send_response(307 if redirect_to else 401)
                if redirect_to:
                    self.send_header("location", redirect_to + self.path)
                self.send_header("content-length", "0")
                self.end_headers()

            do_GET = do_POST

            def log_message(self, *_):
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._httpd.server_port}"
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def server():
    started = []

    def start(redirect_to=None):
        started.append(_Server(redirect_to))
        return started[-1]

    yield start
    for one in started:
        one.close()


@pytest.fixture
def instance(server, monkeypatch, tmp_path):
    """The instance's own endpoint, with every variable the SDK reads set."""
    own = server()
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", own.address)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-instance-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "made-up-instance-token")
    monkeypatch.setenv(
        "ANTHROPIC_CUSTOM_HEADERS",
        "X-Gateway: made-up-instance-gateway\n"
        "AUTHORIZATION: Bearer made-up-instance-header\n"
        "X-Api-Key: made-up-instance-header\n"
        "Anthropic-Version: 2023-06-01",
    )
    monkeypatch.setenv(SLOT, OWN_KEY)
    return own


def _profile(**overrides) -> llm_config.LLMProfile:
    values = dict(
        id="my-server",
        label="My server",
        preset="custom",
        wire="anthropic",
        base_url=None,
        model="m",
        tools=True,
        vision=True,
        auth="bearer",
        fallback_model=None,
        max_output_tokens=None,
    )
    return llm_config.LLMProfile(**{**values, **overrides})


REQUEST = LLMRequest(
    model="m",
    max_tokens=1,
    system_blocks=[],
    tools=[],
    tools_stable=False,
    messages=[{"role": "user", "content": "x"}],
    history_stable_anchor=None,
)


def _turn(profile):
    provider, err = wiring._provider_for_profile(profile)
    assert err is None
    with pytest.raises(ProviderError):
        list(provider.stream(REQUEST))


def _connection_test(profile):
    provider, err = wiring._provider_for_profile(profile)
    assert err is None
    provider.probe("m")
    provider.probe_models()


def _image(profile):
    # What `reconstruct_network_from_image` does with a turn's profile.
    client, err = wiring._anthropic_client_for_profile(profile)
    assert err is None
    with pytest.raises(Exception):
        with client.messages.stream(
            model="m",
            max_tokens=1,
            messages=[{"role": "user", "content": "x"}],
        ):
            pass


USES = pytest.mark.parametrize("use", [_turn, _connection_test, _image])


@USES
@pytest.mark.parametrize("preset", ["custom", "not-in-the-catalogue"])
@pytest.mark.parametrize("auth", ["bearer", "none"])
def test_own_address_gets_only_the_profiles_credential(
    use,
    preset,
    auth,
    server,
    instance,
):
    target = server()
    use(_profile(base_url=target.address, preset=preset, auth=auth))

    assert target.seen and instance.seen == []
    for headers in target.seen:
        assert headers.get("x-api-key") == (OWN_KEY if auth == "bearer" else None)
        assert "authorization" not in headers
        assert not [v for v in headers.values() if "made-up-instance" in v]
        assert headers["anthropic-version"]


@USES
def test_a_redirect_is_not_followed(use, server, instance):
    second = server()
    target = server(redirect_to=second.address)
    use(_profile(base_url=target.address))
    assert target.seen
    assert second.seen == [] and instance.seen == []


def test_a_redirect_error_names_no_address(server, instance):
    target = server(redirect_to="http://second.invalid")
    provider, _ = wiring._provider_for_profile(_profile(base_url=target.address))
    with pytest.raises(ProviderError) as raised:
        list(provider.stream(REQUEST))
    assert raised.value.kind == "invalid_request"
    assert "redirect" in str(raised.value)
    assert "second.invalid" not in str(raised.value)
    assert "127.0.0.1" not in str(raised.value)


def test_without_an_address_the_instances_endpoint_gets_the_profiles_key(instance):
    client, err = wiring._anthropic_client_for_profile(_profile())
    assert err is None
    assert client.api_key == OWN_KEY
    assert str(client.base_url).rstrip("/") == instance.address


@pytest.mark.parametrize(
    "overrides",
    [
        {"auth": "none"},
        {"base_url": "http://"},
        {"base_url": "http:///v1"},
        {"base_url": "http://host:99999"},
        {"base_url": "http://host/?a=b"},
    ],
)
def test_an_unusable_endpoint_is_refused(overrides, instance):
    profile = _profile(**overrides)
    assert llm_config.endpoint_problem(profile)
    assert wiring._provider_for_profile(profile) == (None, "invalid_request")
    assert instance.seen == []


def test_one_place_builds_sdk_clients():
    backend = Path(__file__).resolve().parents[1]
    found = set()
    for path in backend.rglob("*.py"):
        relative = path.relative_to(backend).as_posix()
        if relative.startswith("tests/"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(
                node.func, "attr", getattr(node.func, "id", None)
            ) in {"Anthropic", "AsyncAnthropic"}:
                found.add(relative)
    # local_settings checks the instance's own key and uses no profile.
    assert found == {"harness/providers/anthropic.py", "routers/local_settings.py"}
