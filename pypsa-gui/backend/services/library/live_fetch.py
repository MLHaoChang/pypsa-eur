"""L4 live fetch core (security plan §2–§8, `.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`).

One `Fetcher` per confirmed fetch: a page from a template, then at most five
attachments. Each hop is validated (§3), resolved once with every answer
checked (§4), audited with an `attempt` row committed before its socket opens
(§8), then connected to the pinned IP (or tunnelled through the operator's
proxy, §7) with TLS always verified against the hostname. HTTP/1.1 is framed
by h11 over the stdlib socket and ssl: no ambient proxy, CA or netrc setting
is ever read. Redirects are followed by hand (§5); bodies are streamed,
counted and decoded here (§6). The kill switches are re-read at K1–K6 (§2).
The §10 budgets (`live_fetch_budget`) are reserved once per fetch (turn and
chat) and once per hop (org requests and bytes, host rate) before the socket,
then settled. No chat tool calls this yet (PR4c, GK B (104) B0).
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import math
import os
import re
import socket
import ssl
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields as dc_fields, replace
from urllib.parse import urljoin, urlsplit

import certifi
import h11

from services.library import live_fetch_budget as budgets
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy
from services.library import live_parse
from services.library.live_fetch_policy import Refused

logger = logging.getLogger(__name__)

TIMEOUT = "live_fetch_timeout"
TOO_LARGE = "live_fetch_too_large"
CONTENT_TYPE = "live_fetch_content_type"
ENCODING = "live_fetch_encoding_refused"
TLS_FAILED = "live_fetch_tls_failed"
REDIRECT = "live_fetch_redirect_refused"
UPSTREAM = "live_fetch_upstream_error"

CA_FILE_ENV = "PYPSA_GUI_LIVE_FETCH_CA_FILE"
PROXY_ENV = "PYPSA_GUI_LIVE_FETCH_PROXY"
USER_AGENT = "PyPSA-Studio-live-fetch/1"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CONTENT_TYPES = ("text/html", "application/pdf", "text/csv", XLSX, "application/json")
REDIRECTS = (301, 302, 303, 307, 308)
_CHUNK = 65536
_CONTENT_LENGTH = re.compile(rb"^content-length[ \t]*:", re.IGNORECASE | re.MULTILINE)
_PROXY_STATUS = re.compile(rb"HTTP/1\.[01] 2\d\d(?: |\r\n|\Z)")
_HEAD_END = re.compile(rb"\r?\n\r?\n")  # h11 accepts bare-LF lines too
_CHARSET = re.compile(rb"^[A-Za-z0-9._:-]{1,40}\Z")


@dataclass(frozen=True)
class Limits:
    """§6 bounds: server configuration (env `PYPSA_GUI_LIVE_FETCH_<NAME>`), never model input."""

    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    doc_wall: float = 30.0
    fetch_wall: float = 90.0
    header_bytes: int = 32 * 1024
    header_fields: int = 100
    doc_bytes: int = 10 * 1024 * 1024
    fetch_bytes: int = 25 * 1024 * 1024
    attachments: int = 5
    redirects: int = 3

    def __post_init__(self):
        for f in dc_fields(self):
            value = getattr(self, f.name)
            if not (math.isfinite(value) and value > 0):
                raise ValueError(f"live fetch limit {f.name} must be a positive number")
        if self.doc_bytes > min(live_parse.INPUT_MAX.values()):
            raise ValueError("live fetch doc_bytes is over the parser's input cap")
        if self.redirects > 3:
            raise ValueError("live fetch follows at most 3 redirects (§5)")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Limits:
        values = {}
        for f in dc_fields(cls):
            raw = env.get(f"PYPSA_GUI_LIVE_FETCH_{f.name.upper()}")
            if raw:
                values[f.name] = type(f.default)(raw)
        return cls(**values)


CONCURRENCY_ENV = "PYPSA_GUI_LIVE_FETCH_CONCURRENCY"


def concurrency(env: Mapping[str, str]) -> int:
    """The per-process fetch cap; a positive whole number, else ValueError."""
    raw = env.get(CONCURRENCY_ENV, "").strip() or "4"
    if not (raw.isascii() and raw.isdigit()) or int(raw) < 1:
        raise ValueError(f"{CONCURRENCY_ENV} must be a positive whole number")
    return int(raw)


try:
    _SLOTS = threading.BoundedSemaphore(concurrency(os.environ))
except ValueError:  # every Fetcher refuses to start; never fail the import
    _SLOTS = threading.BoundedSemaphore(1)
# A timed-out getaddrinfo keeps its thread; this bounds how many can pile up.
_RESOLVERS = threading.BoundedSemaphore(8)


@dataclass(frozen=True)
class Document:
    """A fetched body; `url` is redacted and `attempt_id` names its audit rows."""

    url: str
    content_type: str
    charset: str | None  # the Content-Type charset, for the parser (PR4c)
    body: bytes
    sha256: str
    attempt_id: object
    hops: int


@dataclass(frozen=True)
class _Redirect:
    location: str


def resolve(host: str) -> list[str]:
    """A and AAAA answers, once (§4)."""
    seen: list[str] = []
    for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        if info[4][0] not in seen:
            seen.append(info[4][0])
    return seen


def dial(address: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((address, port), timeout=timeout)


def sniff_ok(declared: str, body: bytes) -> bool:
    """The declared type and the first bytes agree (§6)."""
    head = body[:1024].lstrip(b"\xef\xbb\xbf \t\r\n")
    is_pdf, is_zip = body.startswith(b"%PDF-"), body.startswith(b"PK\x03\x04")
    if declared == "application/pdf":
        return is_pdf
    if declared == XLSX:
        return is_zip
    if is_pdf or is_zip or b"\x00" in head:
        return False
    if declared == "text/html":
        return head[:1] == b"<"
    if declared == "application/json":
        return head[:1] in (b"{", b"[")
    return head[:1] != b"<"  # text/csv


def _content_type(value: bytes) -> tuple[str, str | None]:
    """The media type, and the charset parameter when it is a plain token (else None)."""
    media, *params = value.split(b";")
    charset = None
    for param in params:
        name, _, raw = param.partition(b"=")
        raw = raw.strip().strip(b'"')
        if name.strip().lower() == b"charset" and _CHARSET.match(raw):
            charset = raw.lower().decode("ascii")
    return media.strip().lower().decode("latin-1"), charset


def _proxy_target(proxy: str) -> tuple[str, int] | None:
    """`(host, port)` of a plain `http://host[:port]` proxy, else None (§7).

    An `https://` proxy (TLS to the proxy), userinfo, a path, a query or a
    fragment is refused before any resolve: the operator doc says so.
    """
    try:
        parts = urlsplit(proxy)
        port = parts.port or 3128
    except ValueError:
        return None
    if (
        parts.scheme != "http"
        or not parts.hostname
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        return None
    return parts.hostname, port


def _wire_refusal(exc: Exception) -> Refused:
    """A socket error past the dial (a reset, a broken pipe) as a typed refusal."""
    if isinstance(exc, TimeoutError):
        return Refused(TIMEOUT, "socket timed out")
    if isinstance(exc, ssl.SSLError):
        return Refused(TLS_FAILED, "TLS error after the handshake")
    if isinstance(exc, OSError):
        return Refused(UPSTREAM, "connection reset or closed")
    return Refused(UPSTREAM, "unexpected error", decision="aborted")


def _redact_logs(key: bytes) -> None:
    """Every log line of the fetcher and h11 goes through `?q=<HMAC>` redaction (§8)."""
    for name in (__name__, "h11"):
        log = logging.getLogger(name)
        if not any(isinstance(f, ledger.RedactQueries) for f in log.filters):
            log.addFilter(ledger.RedactQueries(key))


class Fetcher:
    """One confirmed fetch: `fetch_page`, then `fetch_attachment` up to the limit."""

    def __init__(
        self,
        ctx: ledger.Context,
        *,
        env: Mapping[str, str] | None = None,
        sessions: ledger.SessionFactory | None = None,
        allowlist: policy.Allowlist | None = None,
        resolver: Callable[[str], list[str]] = resolve,
        dialer: Callable = dial,
        limits: Limits | None = None,
        facts: policy.ProcessFacts | None = None,
        clock: Callable[[], float] = time.monotonic,
        budget: budgets.Budget | None = None,
    ):
        self.ctx = ctx
        self.env = dict(os.environ if env is None else env)
        self.sessions = sessions
        self.allow = allowlist or policy.load_allowlist()
        self.resolver, self.dialer, self.clock = resolver, dialer, clock
        self.limits = limits or Limits.from_env(self.env)
        concurrency(self.env)  # a bad cap refuses to start, like a bad limit
        # §10: caps from server config only; a bad one refuses to start too.
        self.budget = budget or budgets.Budget(
            budgets.Caps.from_env(self.env), sessions
        )
        self.facts = facts or policy.process_facts()
        self.proxy = self.env.get(PROXY_ENV, "").strip() or None
        self._proxy_target = _proxy_target(self.proxy) if self.proxy else None
        self.key: bytes | None = None
        self.enabled: frozenset[str] = frozenset()
        self._deadline: float | None = None
        self._bytes = 0
        self._attachments = 0
        self._page = False
        self._head: bytearray | None = None
        self._read = 0  # decoded bytes of the current hop, for its §10 settle

    # -- switches and refusals ------------------------------------------------

    def _check(self, point: str, hop: int = 0, url: str | None = None) -> None:
        """K1–K6: every key read fresh; an off key refuses with a row naming it."""
        try:
            sw = ledger.read_switches(self.ctx.org_id, self.sessions)
            why = f"off at {point}"
        except Exception:  # an unreadable switch is off (GK B (105))
            logger.warning("live fetch switches unreadable at %s", point, exc_info=True)
            sw = ledger.Switches(suspended=True, org_enabled=False)
            why = f"switches unreadable at {point}"
        if point == "K1":
            self.key = ledger.audit_key(self.env)
            key = policy.k1_refusal(
                self.env,
                suspended=sw.suspended,
                org_enabled=sw.org_enabled,
                facts=self.facts,
                has_audit_key=self.key is not None,
            )
            if key is None:
                _redact_logs(self.key)
                if self.proxy and self._proxy_target is None:
                    self._refuse(
                        Refused(UPSTREAM, "proxy setting is not http://host:port"),
                        hop,
                        url,
                    )
        else:
            key = policy.switch_refusal(
                self.env, suspended=sw.suspended, org_enabled=sw.org_enabled
            )
        if key is not None:
            if point == "K4":  # mid-stream: `_hop` writes the row under the attempt id
                raise Refused(policy.DISABLED, why, key=key, decision="aborted")
            self._refuse(Refused(policy.DISABLED, why, key=key), hop, url)

    def _refuse(
        self, refusal: Refused, hop: int, url: str | None, attempt_id=None, **fields
    ):
        """Audit `refusal` and raise it. Without an audit key no URL is stored."""
        logger.info(
            "live fetch refused at hop %d: %s %s",
            hop,
            refusal.reason,
            refusal.key or "",
        )
        try:
            ledger.record(
                self.ctx,
                refusal.decision,
                self.key or b"",
                attempt_id=attempt_id,
                hop=hop,
                url=url if self.key else None,
                reason=refusal.reason,
                switch_key=refusal.key,
                detail=refusal.detail,
                allowlist_version=self.allow.version,
                egress_mode=self._mode(),
                sessions=self.sessions,
                **fields,
            )
        except ledger.AuditFailed:
            raise Refused(ledger.AUDIT_FAILED, "refusal row not written") from None
        raise refusal

    def _mode(self) -> str:
        return "proxy" if self.proxy else "direct"

    def _left(self, deadline: float) -> float:
        left = deadline - self.clock()
        if left <= 0:
            raise Refused(TIMEOUT, "wall clock")
        return left

    # -- public ---------------------------------------------------------------

    def fetch_page(self, host_id: str, template_id: str, params: Mapping) -> Document:
        self._check("K1")
        if self._deadline is None:  # one wall clock per Fetcher, never reset
            self._deadline = self.clock() + self.limits.fetch_wall
        self.enabled = ledger.load_org_hosts(
            self.ctx, self.allow, self.key, self.sessions
        )
        host = self.allow.hosts.get(host_id)
        try:
            if host is None or host_id not in self.enabled:
                raise Refused(policy.HOST_NOT_ALLOWED, "host id is not enabled")
            url = policy.build_url(host, template_id, params)
        except Refused as refusal:
            self._refuse(refusal, 0, None, template_id=template_id)
        try:  # §10: the turn and chat budgets, once per confirmed fetch
            self.budget.reserve_fetch(self.ctx)
        except Refused as refusal:
            self._refuse(refusal, 0, url, template_id=template_id)
        doc = self._document(url, template_id, params)
        self._page = True
        return doc

    def fetch_link(self, url: str) -> Document:
        """A link an earlier page listed, fetched as its own confirmed fetch
        (plan §9: a further fetch is a new tool call with its own card). The
        URL is re-validated against §3 and the org's enabled hosts here, at
        use, whatever it passed when the link was issued."""
        self._check("K1")
        if self._deadline is None:
            self._deadline = self.clock() + self.limits.fetch_wall
        self.enabled = ledger.load_org_hosts(
            self.ctx, self.allow, self.key, self.sessions
        )
        try:
            policy.validate_url(url, self.allow, self.enabled)
        except Refused as refusal:
            self._refuse(refusal, 0, url)
        try:  # §10: the turn and chat budgets, once per confirmed fetch
            self.budget.reserve_fetch(self.ctx)
        except Refused as refusal:
            self._refuse(refusal, 0, url)
        doc = self._document(url, None, None)
        self._page = True
        return doc

    def fetch_attachment(self, url: str) -> Document:
        if not self._page:
            raise RuntimeError("an attachment needs a page fetched first")
        self._check("K6", url=url)
        self._attachments += 1
        if self._attachments > self.limits.attachments:
            self._refuse(Refused(TOO_LARGE, "attachment limit"), 0, url)
        return self._document(url, None, None)

    # -- one document, redirects included (§5) ---------------------------------

    def _document(self, url: str, template_id, params) -> Document:
        deadline = min(self.clock() + self.limits.doc_wall, self._deadline)
        seen: set[str] = set()
        hop = 0
        while True:
            try:
                valid = policy.validate_url(url, self.allow, self.enabled)
                if valid.url in seen:
                    raise Refused(REDIRECT, "redirect loop")
            except Refused as refusal:
                if hop:
                    refusal = Refused(REDIRECT, f"{refusal.reason}: {refusal.detail}")
                self._refuse(refusal, hop, url)
            seen.add(valid.url)
            self._check("K5" if hop else "K2", hop, url)
            result = self._hop(
                valid,
                hop,
                deadline,
                template_id if hop == 0 else None,
                params if hop == 0 else None,
            )
            if isinstance(result, Document):
                return replace(result, hops=hop)
            hop += 1
            if not policy._URL_CHARS.match(result.location):
                # urlsplit drops tab, CR and LF: check the raw value first.
                self._refuse(
                    Refused(
                        REDIRECT,
                        f"{policy.URL_REFUSED}: Location has a control or non-ASCII character",
                    ),
                    hop,
                    None,
                )
            try:
                url = urljoin(valid.url, result.location)
            except ValueError:  # e.g. "https://[abc/": not a URL at all
                self._refuse(
                    Refused(REDIRECT, f"{policy.URL_REFUSED}: Location is not a URL"),
                    hop,
                    None,
                )
            if hop > self.limits.redirects:
                self._refuse(
                    Refused(REDIRECT, f"more than {self.limits.redirects} redirects"),
                    hop,
                    url,
                )

    def _resolve(self, name: str, deadline: float) -> list[str]:
        """The resolver, once, bounded by the document deadline (getaddrinfo has no timeout)."""
        out: dict[str, object] = {}
        if not _RESOLVERS.acquire(blocking=False):
            raise Refused(TIMEOUT, "too many resolves outstanding")

        def run() -> None:
            try:
                out["answer"] = list(self.resolver(name))
            except OSError:
                out["error"] = True
            finally:
                _RESOLVERS.release()

        worker = threading.Thread(target=run, daemon=True)
        try:
            worker.start()
        except BaseException:
            _RESOLVERS.release()
            raise
        worker.join(self._left(deadline))
        if worker.is_alive():
            raise Refused(TIMEOUT, "resolve")
        if "answer" not in out:
            raise Refused(UPSTREAM, "resolve failed")
        return out["answer"]

    def _hop(
        self, valid: policy.ValidUrl, hop: int, deadline: float, template_id, params
    ):
        started = self.clock()
        name = valid.host.host
        base = dict(host=name, template_id=template_id)
        try:
            addresses = self._resolve(name, deadline)
        except Refused as refusal:
            self._refuse(refusal, hop, valid.url, **base)
        try:
            policy.check_addresses(addresses)
        except Refused as refusal:
            self._refuse(refusal, hop, valid.url, resolved_ips=addresses, **base)
        self._check("K3", hop, valid.url)
        # The dial gets the parsed, checked address, never the resolver's text.
        pinned = None if self.proxy else ipaddress.ip_address(addresses[0])
        base.update(
            resolved_ips=addresses,
            pinned_ip=str(pinned) if pinned else None,
            proxy=self.proxy,
        )
        # §10: every hop reserves one org request, its byte cap and the host's
        # rate slot before the attempt row and the socket; refused, it stops
        # here. From here on every path settles the reservation.
        try:
            reservation = self.budget.reserve_hop(self.ctx, name, self._byte_cap())
        except Refused as refusal:
            self._refuse(refusal, hop, valid.url, **base)
        try:
            attempt = ledger.record(
                self.ctx,
                "attempt",
                self.key,
                hop=hop,
                url=valid.url,
                params=params,
                egress_mode=self._mode(),
                allowlist_version=self.allow.version,
                sessions=self.sessions,
                **base,
            )
        except ledger.AuditFailed:
            self._settle(reservation, 0)  # no socket opened: nothing was read
            raise Refused(ledger.AUDIT_FAILED, "attempt row not written") from None
        self._read = 0
        try:
            if not _SLOTS.acquire(timeout=self._left(deadline)):
                raise Refused(TIMEOUT, "no fetch slot")
            try:
                result = self._exchange(valid, pinned, deadline, hop)
            finally:
                _SLOTS.release()
        except Refused as refusal:
            self._settle(reservation, self._read)
            self._refuse(refusal, hop, valid.url, attempt_id=attempt, **base)
        except Exception as exc:  # every attempt gets its outcome row (§8, B5)
            self._settle(reservation, self._read)
            self._refuse(_wire_refusal(exc), hop, valid.url, attempt_id=attempt, **base)
        # §10 settle (GK B (106) C2): every hop releases the bytes it did not
        # read, a failed one included; its request always stays counted.
        # Received counts as read (GK B (106) review: a gzip member whose
        # header carries megabytes decodes to a few bytes). A redirect's body
        # is never read, so its `_read` is what came over the wire.
        used = self._read
        if not isinstance(result, _Redirect):
            used = max(used, len(result[3]))
        self._settle(reservation, used)
        ms = int((self.clock() - started) * 1000)
        try:
            if isinstance(result, _Redirect):
                ledger.record(
                    self.ctx,
                    "allowed",
                    self.key,
                    attempt_id=attempt,
                    hop=hop,
                    url=valid.url,
                    egress_mode=self._mode(),
                    allowlist_version=self.allow.version,
                    duration_ms=ms,
                    detail="redirect",
                    sessions=self.sessions,
                    **base,
                )
                return result
            status, ctype, charset, body = result
            digest = hashlib.sha256(body).hexdigest()
            ledger.record(
                self.ctx,
                "allowed",
                self.key,
                attempt_id=attempt,
                hop=hop,
                url=valid.url,
                egress_mode=self._mode(),
                allowlist_version=self.allow.version,
                status=status,
                content_type=ctype,
                bytes_read=len(body),
                duration_ms=ms,
                body_sha256=digest,
                sessions=self.sessions,
                **base,
            )
        except ledger.AuditFailed:
            raise Refused(
                ledger.AUDIT_FAILED, "outcome row not written; result discarded"
            ) from None
        return Document(
            ledger.redact_url(valid.url, self.key),
            ctype,
            charset,
            body,
            digest,
            attempt,
            hop,
        )

    def _byte_cap(self) -> int:
        """The bytes this hop may read (§6), which it reserves (§10)."""
        return max(0, min(self.limits.doc_bytes, self.limits.fetch_bytes - self._bytes))

    def _settle(self, reservation: budgets.Reservation, used: int) -> None:
        """Release the unused bytes; a failed release only over-counts, and it
        is audited (its own attempt id, decision `aborted`) as well as logged."""
        try:
            self.budget.release(reservation, used)
        except Refused:
            logger.warning("live fetch budget release failed; the hop stays counted")
            try:
                ledger.record(
                    self.ctx,
                    "aborted",
                    self.key or b"",
                    reason=budgets.RELEASE_FAILED,
                    detail=f"reservation {reservation.id}; {used} bytes used",
                    allowlist_version=self.allow.version,
                    sessions=self.sessions,
                )
            except ledger.AuditFailed:
                logger.warning("live fetch budget release failure not audited")

    # -- the wire ---------------------------------------------------------------

    def _connect(self, host: str, pinned, deadline: float) -> socket.socket:
        timeout = min(self.limits.connect_timeout, self._left(deadline))
        if pinned is not None:
            target = (str(pinned), 443)
        elif self._proxy_target is not None:
            target = self._proxy_target
        else:  # K1 refuses a bad proxy setting first; never a direct fallback
            raise Refused(UPSTREAM, "proxy setting is not http://host:port")
        try:
            sock = self.dialer(target[0], target[1], timeout)
        except TimeoutError:
            raise Refused(TIMEOUT, "connect") from None
        except OSError:
            raise Refused(
                UPSTREAM, "proxy unreachable" if pinned is None else "connect failed"
            ) from None
        if pinned is None:
            try:
                self._tunnel(sock, host, deadline)
            except BaseException:
                sock.close()
                raise
        return sock

    def _tunnel(self, sock: socket.socket, host: str, deadline: float) -> None:
        """CONNECT host:443 (§7, GK B (103)); anything but 2xx fails closed."""
        sock.sendall(
            f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\nUser-Agent: {USER_AGENT}\r\n\r\n".encode()
        )
        buf = b""
        while b"\r\n\r\n" not in buf:
            if len(buf) > self.limits.header_bytes:
                raise Refused(TOO_LARGE, "proxy response headers")
            data = self._recv(sock, deadline)
            if not data:
                raise Refused(UPSTREAM, "proxy closed the tunnel")
            buf += data
        head, _, rest = buf.partition(b"\r\n\r\n")
        if len(head) > self.limits.header_bytes:
            raise Refused(TOO_LARGE, "proxy response headers")
        if head.count(b"\r\n") > self.limits.header_fields:
            raise Refused(TOO_LARGE, "too many proxy header fields")
        if rest:  # bytes before the TLS handshake are never fed into TLS
            raise Refused(UPSTREAM, "proxy sent bytes before the handshake")
        status = _PROXY_STATUS.match(head)
        if status is None:
            raise Refused(UPSTREAM, "proxy refused the tunnel")

    def _tls_context(self) -> ssl.SSLContext:
        """The certifi bundle plus the operator's CA file only: never the system default
        paths, so `SSL_CERT_FILE` and `SSL_CERT_DIR` are not read (§7)."""
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_alpn_protocols(["http/1.1"])
        ctx.load_verify_locations(cafile=certifi.where())
        ca_file = self.env.get(CA_FILE_ENV, "").strip()
        if ca_file:
            ctx.load_verify_locations(cafile=ca_file)
        return ctx

    def _recv(self, sock: socket.socket, deadline: float) -> bytes:
        sock.settimeout(min(self.limits.read_timeout, self._left(deadline)))
        try:
            return sock.recv(_CHUNK)
        except TimeoutError:
            raise Refused(TIMEOUT, "read") from None
        except OSError:
            raise Refused(UPSTREAM, "read failed") from None

    def _event(self, conn: h11.Connection, sock: socket.socket, deadline: float):
        while True:
            try:
                event = conn.next_event()
            except h11.RemoteProtocolError as exc:
                if exc.error_status_hint == 431:
                    raise Refused(TOO_LARGE, "response headers") from None
                raise Refused(UPSTREAM, "malformed HTTP response") from None
            if event is not h11.NEED_DATA:
                return event
            data = self._recv(sock, deadline)
            if self._head is not None:
                self._head += data
            conn.receive_data(data)

    def _exchange(self, valid: policy.ValidUrl, pinned, deadline: float, hop: int):
        host = valid.host.host  # the canonical IDNA host: SNI and the name check
        raw = self._connect(host, pinned, deadline)
        try:
            raw.settimeout(min(self.limits.connect_timeout, self._left(deadline)))
            try:
                sock = self._tls_context().wrap_socket(raw, server_hostname=host)
            except TimeoutError:
                raise Refused(TIMEOUT, "TLS handshake") from None
            except (ssl.SSLError, ssl.CertificateError, OSError):
                raise Refused(TLS_FAILED, "certificate or handshake refused") from None
            raw = sock
            conn = h11.Connection(
                h11.CLIENT, max_incomplete_event_size=self.limits.header_bytes
            )
            request = h11.Request(
                method="GET",
                target=valid.target,
                headers=[
                    ("Host", host),
                    ("User-Agent", USER_AGENT),
                    ("Accept-Encoding", "gzip, identity"),
                    ("Accept", ", ".join(CONTENT_TYPES)),
                    ("Connection", "close"),
                ],
            )
            sock.sendall(conn.send(request) + conn.send(h11.EndOfMessage()))
            self._head = bytearray()
            response = self._event(conn, sock, deadline)
            head, self._head = _HEAD_END.split(bytes(self._head), 1)[0], None
            if not isinstance(response, h11.Response) or response.status_code == 101:
                raise Refused(UPSTREAM, "informational or upgrade response")
            # h11 folds repeated equal Content-Length lines into one; the raw
            # head is what was sent (GK B (104) B3), and its size is the cap.
            if len(head) > self.limits.header_bytes:
                raise Refused(TOO_LARGE, "response headers")
            if len(_CONTENT_LENGTH.findall(head)) > 1:
                raise Refused(UPSTREAM, "ambiguous body framing")
            return self._response(conn, sock, response, deadline)
        finally:
            raw.close()

    def _response(self, conn, sock, response: h11.Response, deadline: float):
        headers = [(n.lower(), v) for n, v in response.headers]
        if len(headers) > self.limits.header_fields:
            raise Refused(TOO_LARGE, "too many header fields")
        values = lambda name: [v for n, v in headers if n == name]  # noqa: E731
        status = response.status_code
        if status in REDIRECTS:
            location = values(b"location")
            if len(location) != 1:
                raise Refused(REDIRECT, "redirect without one Location")
            return _Redirect(location[0].decode("latin-1"))
        if status != 200:
            raise Refused(UPSTREAM, f"status {status}")
        lengths, chunked = values(b"content-length"), values(b"transfer-encoding")
        if chunked not in ([], [b"chunked"]):
            raise Refused(UPSTREAM, "transfer coding other than one chunked")
        if len(lengths) > 1 or (lengths and chunked):
            raise Refused(UPSTREAM, "ambiguous body framing")
        encodings = values(b"content-encoding")
        tokens = [t.strip().lower() for v in encodings for t in v.split(b",")]
        if (
            len(encodings) > 1
            or len(tokens) > 1
            or tokens[:1] not in ([], [b"gzip"], [b"identity"])
        ):
            raise Refused(ENCODING, "content encoding not requested or stacked")
        types = values(b"content-type")
        ctype, charset = _content_type(types[0]) if len(types) == 1 else ("", None)
        if ctype not in CONTENT_TYPES:
            raise Refused(CONTENT_TYPE, "content type not allowed")
        cap = self._byte_cap()
        if lengths and int(lengths[0]) > cap:
            raise Refused(TOO_LARGE, "Content-Length over the cap")
        body = self._body(conn, sock, deadline, cap, tokens == [b"gzip"])
        if not sniff_ok(ctype, body):
            raise Refused(CONTENT_TYPE, "declared type and bytes disagree")
        self._bytes += len(body)
        return status, ctype, charset, body

    def _body(self, conn, sock, deadline: float, cap: int, gzip: bool) -> bytes:
        """The body, counted as it arrives. One gzip layer is decoded here, with
        `max_length` always passed and `unconsumed_tail` looped, so no chunk
        expands past the remaining cap in memory before it is counted (§6)."""
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if gzip else None
        out, raw = bytearray(), 0
        while True:
            event = self._event(conn, sock, deadline)
            if isinstance(event, h11.EndOfMessage):
                break
            if not isinstance(event, h11.Data):
                raise Refused(UPSTREAM, "unexpected HTTP event")
            self._check("K4")
            raw += len(event.data)
            # Received bytes count too (a cut hop or a gzip header chunk):
            # the hop settles max(received, decoded), never less.
            self._read = max(self._read, min(raw, cap))
            if raw > cap:
                raise Refused(TOO_LARGE, "body over the cap", decision="cut")
            if decoder is None:
                out += event.data
                self._read = max(self._read, min(len(out), cap))
            else:
                data = bytes(event.data)
                while data:  # only input max_length held back; ends on every path
                    try:
                        out += decoder.decompress(data, cap - len(out) + 1)
                    except zlib.error:
                        raise Refused(ENCODING, "bad gzip", decision="cut") from None
                    self._read = max(self._read, min(len(out), cap))
                    if len(out) > cap:
                        break
                    data = decoder.unconsumed_tail
                if decoder.unused_data:  # bytes after the first member: stacked
                    raise Refused(ENCODING, "stacked gzip", decision="cut")
            if len(out) > cap:
                raise Refused(TOO_LARGE, "body over the cap", decision="cut")
        if decoder is not None and (not decoder.eof or decoder.unused_data):
            raise Refused(ENCODING, "truncated or stacked gzip", decision="cut")
        return bytes(out)
