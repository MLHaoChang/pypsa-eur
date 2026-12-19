"""Fixtures for the L4 live-fetch tests: a local TLS server, a test CA, a stub resolver.

CI never touches the network (security plan §11). The fixture hosts resolve,
through `Net.resolver`, to public-looking addresses; `Net.dial` records the
address the fetcher pinned and connects it to the local server instead. The
test CA is made with the openssl CLI and passed through the CA-file setting,
never by turning verification off. On CI a missing openssl fails (GK B (104) B8).
"""

from __future__ import annotations

import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
import uuid
from pathlib import Path

import pytest

from services.library import live_fetch as lf
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy

HOSTS = ("tariffs.fixture.test", "data.tso.fixture.test", "other.fixture.test")
PUBLIC_V4, PUBLIC_V6 = "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"
PROXY = ("proxy.internal", 3128)
AUDIT_KEY = "k" * 40
PDF = b"%PDF-1.7\n" + b"x" * 200


def _openssl(*args: str, cwd: Path) -> None:
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


def _sign_expired(root: Path, name: str) -> None:
    """A leaf valid only in 2020. `openssl ca` takes explicit dates on every
    OpenSSL 3.x; newer `x509 -days` refuses a negative count."""
    (root / "ca.cnf").write_text(
        "[ca]\ndefault_ca = test\n[test]\ndatabase = index.txt\n"
        "new_certs_dir = .\nserial = ca.serial\ndefault_md = sha256\n"
        "policy = any\n[any]\ncommonName = supplied\n"
    )
    (root / "index.txt").write_text("")
    (root / "ca.serial").write_text("1000\n")
    _openssl(
        "ca",
        "-batch",
        "-notext",
        "-config",
        "ca.cnf",
        "-cert",
        "ca.pem",
        "-keyfile",
        "ca.key",
        "-in",
        f"{name}.csr",
        "-startdate",
        "20200101000000Z",
        "-enddate",
        "20200102000000Z",
        "-extfile",
        f"{name}.ext",
        "-out",
        f"{name}.pem",
        cwd=root,
    )


def make_pki(root: Path) -> dict[str, Path]:
    """A test CA, a leaf for the fixture hosts, a wrong-name leaf and a self-signed leaf."""
    if shutil.which("openssl") is None:
        if os.environ.get("CI"):
            pytest.fail("openssl is required for the live-fetch TLS tests on CI")
        pytest.skip("openssl is not installed (off CI only)")
    _openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "3650",
        "-subj",
        "/CN=Live fetch test CA",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
        cwd=root,
    )
    for name, sans, days in (
        ("good", HOSTS, "3650"),
        ("wrong", ("elsewhere.test",), "3650"),
        ("expired", HOSTS, None),  # signed below with fixed dates in the past
    ):
        (root / f"{name}.ext").write_text(
            "subjectAltName=" + ",".join(f"DNS:{h}" for h in sans)
        )
        _openssl(
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            f"/CN={sans[0]}",
            "-keyout",
            f"{name}.key",
            "-out",
            f"{name}.csr",
            cwd=root,
        )
        if days is None:
            _sign_expired(root, name)
            continue
        _openssl(
            "x509",
            "-req",
            "-in",
            f"{name}.csr",
            "-CA",
            "ca.pem",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-days",
            days,
            "-extfile",
            f"{name}.ext",
            "-out",
            f"{name}.pem",
            cwd=root,
        )
    _openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "3650",
        "-subj",
        f"/CN={HOSTS[0]}",
        "-addext",
        "subjectAltName=" + ",".join(f"DNS:{h}" for h in HOSTS),
        "-keyout",
        "self.key",
        "-out",
        "self.pem",
        cwd=root,
    )
    return {
        "ca": root / "ca.pem",
        **{n: root / n for n in ("good", "wrong", "self", "expired")},
    }


def response(
    body: bytes = PDF,
    ctype: str | None = "application/pdf",
    status: str = "200 OK",
    headers: tuple[str, ...] = (),
    length: bool = True,
) -> bytes:
    lines = [f"HTTP/1.1 {status}"]
    if ctype:
        lines.append(f"Content-Type: {ctype}")
    if length:
        lines.append(f"Content-Length: {len(body)}")
    lines += [*headers, "Connection: close"]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def redirect(location: str, status: str = "302 Found") -> bytes:
    return response(b"", None, status, (f"Location: {location}",))


class Server:
    """A threaded TLS server. `routes` maps (host, target) to raw bytes or a callable(sock)."""

    def __init__(self, pki: dict[str, Path]):
        self.pki, self.cert = pki, "good"
        self.tls_max: ssl.TLSVersion | None = None  # cap the server's TLS version
        self.methods: list[str] = []
        self.alpn: list[str | None] = []
        self.routes: dict[tuple[str, str], object] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.connects: list[bytes] = []
        self.proxy_reply = b"HTTP/1.1 200 Connection established\r\n\r\n"
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def route(self, host: str, target: str, reply) -> None:
        self.routes[(host, target)] = reply

    def _context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.set_alpn_protocols(["http/1.1", "h2"])
        if self.tls_max is not None:
            ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
            ctx.maximum_version = self.tls_max
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        ctx.load_cert_chain(
            self.pki[self.cert].with_suffix(".pem"),
            self.pki[self.cert].with_suffix(".key"),
        )
        return ctx

    def _serve(self) -> None:
        while True:
            try:
                sock, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(sock,), daemon=True).start()

    @staticmethod
    def _head(sock) -> bytes:
        buf = b""
        while b"\r\n\r\n" not in buf:
            data = sock.recv(4096)
            if not data:
                break
            buf += data
        return buf

    def _handle(self, sock: socket.socket) -> None:
        try:
            sock.settimeout(5)
            if sock.recv(7, socket.MSG_PEEK) == b"CONNECT":
                self.connects.append(self._head(sock).split(b"\r\n")[0])
                parts = self.proxy_reply  # bytes, or a list sent part by part
                for i, part in enumerate(parts if isinstance(parts, list) else [parts]):
                    if i:
                        time.sleep(0.05)
                    sock.sendall(part)
            tls = self._context().wrap_socket(sock, server_side=True)
            head = self._head(tls).decode("latin-1").split("\r\n")
            target = head[0].split(" ")[1]
            self.methods.append(head[0].split(" ")[0])
            self.alpn.append(tls.selected_alpn_protocol())
            headers = {
                k.lower(): v.strip()
                for k, _, v in (h.partition(":") for h in head[1:] if h)
            }
            self.requests.append((headers.get("host", ""), target, headers))
            reply = self.routes.get(
                (headers.get("host", ""), target),
                response(b"missing", "text/html", "404 Not Found"),
            )
            if callable(reply):
                reply(tls)
            else:
                tls.sendall(reply)
            tls.close()
        except (OSError, ssl.SSLError):
            pass
        finally:
            sock.close()

    def close(self) -> None:
        self.listener.close()


class Net:
    """The stub resolver and the dial seam; both record every call."""

    def __init__(self, server: Server):
        self.server = server
        self.answers: dict[str, list] = {h: [PUBLIC_V4, PUBLIC_V6] for h in HOSTS}
        self.resolved: list[str] = []
        self.dialled: list[tuple[str, int, float]] = []
        self.on_dial = None

    def resolver(self, host: str) -> list[str]:
        self.resolved.append(host)
        answer = self.answers[host]
        return answer.pop(0) if answer and isinstance(answer[0], list) else list(answer)

    def dial(self, address: str, port: int, timeout: float) -> socket.socket:
        self.dialled.append((address, port, timeout))
        if self.on_dial is not None:
            self.on_dial(address, port, timeout)
        if (address, port) not in ((PUBLIC_V4, 443), (PUBLIC_V6, 443), PROXY):
            raise ConnectionRefusedError(address)
        return socket.create_connection(
            ("127.0.0.1", self.server.port), timeout=timeout
        )


@pytest.fixture(scope="session")
def pki(tmp_path_factory):
    return make_pki(tmp_path_factory.mktemp("live-fetch-pki"))


@pytest.fixture
def server(pki):
    srv = Server(pki)
    yield srv
    srv.close()


@pytest.fixture
def net(server):
    return Net(server)


PERMISSIVE_BUDGET = {
    "PYPSA_GUI_LIVE_FETCH_BUDGET_TURN": "1000000",
    "PYPSA_GUI_LIVE_FETCH_BUDGET_CHAT": "1000000",
    "PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_REQUESTS": "1000000",
    "PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_BYTES": str(10**15),
    "PYPSA_GUI_LIVE_FETCH_BUDGET_HOST_INTERVAL": "0.000001",
}


@pytest.fixture
def live(_auth_db, seeded_identity, pki):
    """The org with all three keys on and every fixture host enabled; reset after."""
    _engine, sessions = _auth_db
    org = seeded_identity["org_id"]
    ctx = ledger.Context(
        org, seeded_identity["user_id"], None, "chat-1", "turn-1", "call-1"
    )
    allow = policy.load_allowlist()
    ledger.set_org_enabled(org, True, sessions)
    ledger.save_org_hosts(ctx, allow.hosts, allow, AUDIT_KEY.encode(), sessions)
    env = {
        "PYPSA_GUI_LIVE_FETCH": "1",
        ledger.AUDIT_KEY_ENV: AUDIT_KEY,
        lf.CA_FILE_ENV: str(pki["ca"]),
        "SECRET_KEY": "s" * 40,
        # §10 budgets out of the way of the §3–§8 matrix (the shared test DB
        # keeps every usage row); `test_live_fetch_budget.py` tests them.
        **PERMISSIVE_BUDGET,
    }
    yield {"ctx": ctx, "sessions": sessions, "env": env, "org": org, "allow": allow}
    ledger.set_org_enabled(org, False, sessions)
    ledger.set_suspended(False, None, sessions)


def fetcher(live, net, *, env=None, limits=None, facts=None, **kw) -> lf.Fetcher:
    return lf.Fetcher(
        live["ctx"],
        env=env or live["env"],
        sessions=live["sessions"],
        resolver=net.resolver,
        dialer=net.dial,
        limits=limits
        or lf.Limits(connect_timeout=1, read_timeout=1, doc_wall=3, fetch_wall=6),
        facts=facts or policy.ProcessFacts("linux", 1000, 0, 1000, 0, 0),
        **kw,
    )


def rows(live, **where) -> list:
    """Audit rows of this test's org, oldest first, filtered by column values."""
    from sqlalchemy import select

    from db.models import LiveFetchAudit

    with live["sessions"]() as db:
        found = db.scalars(
            select(LiveFetchAudit)
            .where(LiveFetchAudit.org_id == live["org"])
            .order_by(LiveFetchAudit.created_at)
        ).all()
        db.expunge_all()
    return [r for r in found if all(getattr(r, k) == v for k, v in where.items())]


def page_target(year: int = 2026, grid: str = "lv") -> str:
    return f"/tariffs/{year}/{grid}.pdf"


def new_id() -> str:
    return uuid.uuid4().hex
