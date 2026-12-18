"""
The L4 tariff parser, parent side: the sandbox child and the re-validation of
what it returns (SCU 05 PR4; plan
`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md` §12a).

`parse_tariff_document(document, fmt, profile)` runs `live_parse.main` in a
child process and returns a `ParsedTariff`: the validated `Tariff` (or None
when no value mapped), each proposed value with its source span, the refused
values with their reasons, and `meta` (operator, timezone, price basis).

The child: `python -I -B -c BOOTSTRAP` with an empty environment (no proxy,
no keys, no `DATABASE_URL`), its working directory an empty temporary folder,
the profile and document on stdin and one JSON envelope on stdout; stderr is
discarded. BOOTSTRAP sets the OS limits before it imports anything but
`sys` and `resource` (never a `preexec_fn`, which is unsafe in a threaded
server): CPU 10 s, address space 512 MB (`RLIMIT_DATA` on macOS), file size
0, 16 open files. It then refuses the import of any HTTP or mail client and
only then imports the parser. The parent kills the child's process group at
20 s wall time or past 1 MB of output; a kill or a non-zero exit is
`LiveParseLimit` and nothing is returned. Where there is no `resource` module
(the Windows desktop build) nothing is spawned: `LiveParseUnavailable`, so
live fetch stays off there (fail closed).

What the child prints is hostile too: it must match a strict envelope (no
extra key, every string capped, typed refusal codes), its tariff passes
`items.validate_payload("tariff", …)`, and its identity fields, values and
meta must agree with the server's profile, or the whole result is refused.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from models import commercial as M
from services.library import items
from services.library.live_parse import (
    DOCUMENT_MAX,
    FORMATS,
    QUOTE_MAX,
    REFUSED_MAX,
    TEXT_MAX,
    VALUES_MAX,
    PriceBasis,
    RefusalCode,
    TariffProfile,
)

BACKEND_DIR = str(Path(__file__).resolve().parents[2])


@dataclass(frozen=True)
class Limits:
    cpu_s: int = 10
    memory_bytes: int = 512 * 1024 * 1024
    nofile: int = 16
    wall_s: float = 20.0
    output_bytes: int = 1024 * 1024


DEFAULT_LIMITS = Limits()

# Run with `-I -B -c`; argv: backend dir, cpu s, memory bytes, nofile.
BOOTSTRAP = r"""
import resource, sys
_cpu, _mem, _nofile = (int(a) for a in sys.argv[2:5])
resource.setrlimit(resource.RLIMIT_CPU, (_cpu, _cpu + 1))
resource.setrlimit(resource.RLIMIT_DATA if sys.platform == "darwin" else resource.RLIMIT_AS,
                   (_mem, _mem))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_NOFILE, (_nofile, _nofile))
_BANNED = ("http.client", "http.server", "urllib.request", "httpx", "requests", "urllib3",
           "aiohttp", "ftplib", "smtplib", "imaplib", "poplib", "telnetlib", "xmlrpc")
class _NoNetwork:
    def find_spec(self, name, path=None, target=None):
        if any(name == b or name.startswith(b + ".") for b in _BANNED):
            raise ImportError(name + " is not importable in the parser child")
        return None
sys.meta_path.insert(0, _NoNetwork())
sys.path.insert(0, sys.argv[1])
from services.library.live_parse import main
sys.exit(main())
"""


class LiveParseUnavailable(Exception):
    """No OS limits on this platform: the parser never runs (fail closed)."""

    kind = "live_fetch_parse_unavailable"


class LiveParseLimit(Exception):
    """The child hit a limit, was killed, or exited abnormally."""

    kind = "live_fetch_parse_limit"


class LiveParseFailed(Exception):
    """The document, or the child's output, was refused as a whole."""

    kind = "live_fetch_parse_failed"


# --- the envelope the child must print --------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SourceSpan(_Strict):
    loc: str = Field(max_length=TEXT_MAX)
    quote: str = Field(max_length=QUOTE_MAX)


class ParsedValue(_Strict):
    item_id: str = Field(max_length=64)
    period: str = Field(max_length=64)
    value: float = Field(ge=0, allow_inf_nan=False)
    unit: M.TariffUnit
    source_value: str = Field(max_length=TEXT_MAX)
    source_unit: str = Field(max_length=TEXT_MAX)
    span: SourceSpan


class Refusal(_Strict):
    label: str = Field(max_length=TEXT_MAX)
    quote: str = Field(max_length=QUOTE_MAX)
    loc: str | None = Field(max_length=TEXT_MAX)
    reason: RefusalCode


class ParseMeta(_Strict):
    operator: str = Field(max_length=TEXT_MAX)
    timezone: str = Field(max_length=64)
    price_basis: PriceBasis
    format: Literal["xlsx", "pdf", "html"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class _Result(_Strict):
    tariff: dict[str, Any] | None
    values: list[ParsedValue] = Field(max_length=VALUES_MAX)
    refused: list[Refusal] = Field(max_length=REFUSED_MAX)
    meta: ParseMeta


class _Envelope(_Strict):
    ok: bool
    result: _Result | None = None
    kind: Literal["live_fetch_parse_limit", "live_fetch_parse_failed"] | None = None
    reason: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9_]+$")

    @model_validator(mode="after")
    def _shape(self) -> _Envelope:
        if self.ok != (self.result is not None) or self.ok == (self.kind is not None):
            raise ValueError("envelope: ok needs result, not ok needs kind")
        return self


@dataclass(frozen=True)
class ParsedTariff:
    tariff: M.Tariff | None
    values: list[ParsedValue]
    refused: list[Refusal]
    meta: ParseMeta


# --- running the child -------------------------------------------------------


def sandbox_supported() -> bool:
    """True where the OS limits can be set (Linux, macOS)."""
    try:
        import resource  # noqa: F401
    except ImportError:
        return False
    return os.name == "posix"


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _run_child(payload: bytes, limits: Limits) -> bytes:
    out = bytearray()
    over = threading.Event()
    with tempfile.TemporaryDirectory(prefix="live-parse-") as cwd:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                BOOTSTRAP,
                BACKEND_DIR,
                str(limits.cpu_s),
                str(limits.memory_bytes),
                str(limits.nofile),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            cwd=cwd,
            close_fds=True,
            start_new_session=True,
        )

        def pump_in() -> None:
            try:
                proc.stdin.write(payload)
            except OSError:
                pass  # the child stopped reading: its exit says why
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

        def pump_out() -> None:
            while chunk := proc.stdout.read1(65536):
                out.extend(chunk)
                if len(out) > limits.output_bytes:
                    over.set()
                    _kill(proc)
                    return

        threads = [
            threading.Thread(target=pump_in, daemon=True),
            threading.Thread(target=pump_out, daemon=True),
        ]
        for t in threads:
            t.start()
        try:
            proc.wait(timeout=limits.wall_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill(proc)
            proc.wait()
        for t in threads:
            t.join(timeout=5)
        proc.stdout.close()
    if timed_out:
        raise LiveParseLimit("wall_time")
    if over.is_set() or len(out) > limits.output_bytes:
        raise LiveParseLimit("output_size")
    if proc.returncode != 0:
        raise LiveParseLimit("child_exit")
    return bytes(out)


def _accept(raw: bytes, profile: TariffProfile, fmt: str) -> ParsedTariff:
    try:
        env = _Envelope.model_validate_json(raw)
    except ValidationError as exc:
        raise LiveParseFailed("child_output_invalid") from exc
    if not env.ok:
        cls = (
            LiveParseLimit if env.kind == "live_fetch_parse_limit" else LiveParseFailed
        )
        raise cls(env.reason or "unknown")
    res = env.result
    want_meta = ParseMeta(
        operator=profile.operator,
        timezone=profile.timezone,
        price_basis=profile.price_basis,
        format=fmt,
        currency=profile.currency,
    )
    if res.meta != want_meta:
        raise LiveParseFailed("child_meta_mismatch")
    tariff = None
    if res.tariff is not None:
        try:
            tariff = items.validate_payload("tariff", res.tariff)
        except ValueError as exc:
            raise LiveParseFailed("tariff_invalid") from exc
        if (
            tariff.id,
            tariff.name,
            tariff.jurisdiction,
            tariff.dso_or_retailer,
            tariff.currency,
            tariff.valid_from,
            tariff.valid_to,
        ) != (
            profile.tariff_id,
            profile.name,
            profile.jurisdiction,
            profile.operator,
            profile.currency,
            profile.valid_from,
            profile.valid_to,
        ):
            raise LiveParseFailed("child_tariff_mismatch")
    rates = {
        (i.id, p.name): (p.rate, i.unit)
        for i in (tariff.items if tariff else [])
        for p in i.periods
    }
    for v in res.values:
        if rates.get((v.item_id, v.period)) != (v.value, v.unit):
            raise LiveParseFailed("child_value_mismatch")
    if len(res.values) != len(rates):
        raise LiveParseFailed("child_value_mismatch")
    return ParsedTariff(
        tariff=tariff, values=list(res.values), refused=list(res.refused), meta=res.meta
    )


def parse_tariff_document(
    document: bytes,
    fmt: str,
    profile: TariffProfile,
    *,
    limits: Limits = DEFAULT_LIMITS,
) -> ParsedTariff:
    """Parse `document` (`fmt` one of `FORMATS`) with the server's `profile` in the
    sandbox child. `limits` may only be tighter than `DEFAULT_LIMITS` (tests)."""
    for f in fields(Limits):
        got, cap = getattr(limits, f.name), getattr(DEFAULT_LIMITS, f.name)
        if not 0 < got <= cap:
            raise ValueError(f"limits.{f.name} must be in (0, {cap}]")
    if fmt not in FORMATS:
        raise LiveParseFailed("format_unknown")
    if not isinstance(document, bytes):
        raise TypeError("document must be bytes")
    if len(document) > DOCUMENT_MAX:
        raise LiveParseLimit("document_size")
    if not sandbox_supported():
        raise LiveParseUnavailable("no OS resource limits on this platform")
    header = json.dumps(
        {"fmt": fmt, "profile": profile.model_dump(mode="json")}, ensure_ascii=True
    ).encode()
    return _accept(_run_child(header + b"\n" + document, limits), profile, fmt)
