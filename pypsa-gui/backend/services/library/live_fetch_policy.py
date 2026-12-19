"""L4 live fetch: the pure rules (security plan §2–§4, `.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`).

No network and no database here. The switches are evaluated from values the
caller read fresh (`live_fetch_ledger.read_switches`); the allowlist is the
shipped `live_fetch_hosts.json`; URLs are built only from a template and typed
params, then validated in the plan's §3 order; resolved addresses are checked
by §4. Every refusal is a `Refused` carrying one typed reason.
"""

from __future__ import annotations

import ipaddress
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import idna

HOSTS_FILE = Path(__file__).with_name("live_fetch_hosts.json")

DISABLED = "live_fetch_disabled"
HOST_NOT_ALLOWED = "live_fetch_host_not_allowed"
URL_REFUSED = "live_fetch_url_refused"
ADDRESS_REFUSED = "live_fetch_address_refused"

OPT_IN_ENV = "PYPSA_GUI_LIVE_FETCH"
LOCAL_MODE_ENV = "PYPSAGUI_LOCAL_MODE"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
MAX_URL = 2048

# Switch keys a `live_fetch_disabled` refusal names (§2 and GK B (104) B1/B4).
KEY_OPT_IN = "deployment_opt_in"
KEY_SUSPENDED = "deployment_suspended"
KEY_ORG = "org_disabled"
KEY_ROOT = "root_process"
KEY_CAPABILITY = "process_capability"
KEY_PLATFORM = "sandbox_unsupported"
KEY_AUDIT_KEY = "audit_key_missing"

# Capabilities that bypass RLIMIT_NPROC as root does (GK B (104) B1).
CAP_SYS_ADMIN = 21
CAP_SYS_RESOURCE = 24
# Platforms whose parser sandbox rlimits bind (plan §12a); elsewhere K1 refuses.
SANDBOX_PLATFORMS = ("linux", "darwin")


class Refused(Exception):
    """A typed refusal: `reason` is a §8 reason, `key` names a switch.

    `decision` is the audit decision: `refused`, or `cut` / `aborted` when a
    body was being read.
    """

    def __init__(
        self,
        reason: str,
        detail: str = "",
        key: str | None = None,
        decision: str = "refused",
    ):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail[:200]
        self.key = key
        self.decision = decision


# --- §2 switches -------------------------------------------------------------


@dataclass(frozen=True)
class ProcessFacts:
    """What K1 needs to know about the process (B1); read by `process_facts`."""

    platform: str
    euid: int | None
    cap_eff: int | None  # None: unreadable (Linux) or not applicable
    ruid: int | None = None  # RLIMIT_NPROC counts per real uid
    cap_prm: int | None = None  # permitted: can be raised into CapEff
    cap_amb: int | None = None  # ambient: kept across exec


def process_facts(status_path: str = "/proc/self/status") -> ProcessFacts:
    import os

    euid = os.geteuid() if hasattr(os, "geteuid") else None
    ruid = os.getuid() if hasattr(os, "getuid") else None
    caps: dict[str, int] = {}
    if sys.platform == "linux":
        try:
            with open(status_path, encoding="ascii") as fh:
                for line in fh:
                    name = line.partition(":")[0]
                    if name in ("CapEff", "CapPrm", "CapAmb"):
                        caps[name] = int(line.split()[1], 16)
        except (OSError, ValueError, IndexError):
            caps = {}
    return ProcessFacts(
        sys.platform,
        euid,
        caps.get("CapEff"),
        ruid,
        caps.get("CapPrm"),
        caps.get("CapAmb"),
    )


def process_refusal(facts: ProcessFacts) -> str | None:
    """The key K1 refuses with for this process, or None (B1)."""
    if facts.platform not in SANDBOX_PLATFORMS:
        return KEY_PLATFORM
    if facts.euid is None or facts.euid == 0 or facts.ruid == 0:
        return KEY_ROOT
    if facts.platform == "linux":
        # Security review of #2901, finding (3): a permitted or ambient
        # capability can be raised into the effective set, so all three count.
        for caps in (facts.cap_eff, facts.cap_prm, facts.cap_amb):
            if caps is None:
                return KEY_CAPABILITY
            if caps & ((1 << CAP_SYS_ADMIN) | (1 << CAP_SYS_RESOURCE)):
                return KEY_CAPABILITY
    return None


def flag(env: Mapping[str, str], name: str) -> bool:
    return env.get(name, "").strip().lower() in _TRUTHY


def switch_refusal(
    env: Mapping[str, str], *, suspended: bool, org_enabled: bool
) -> str | None:
    """The first switch that is off, or None when all three keys are on.

    The opt-in is exactly `1`. Local mode (the explicit launcher flag only,
    never inferred) has no org: the deployment keys alone gate it.
    """
    if env.get(OPT_IN_ENV) != "1":
        return KEY_OPT_IN
    if suspended:
        return KEY_SUSPENDED
    if not flag(env, LOCAL_MODE_ENV) and not org_enabled:
        return KEY_ORG
    return None


def k1_refusal(
    env: Mapping[str, str],
    *,
    suspended: bool,
    org_enabled: bool,
    facts: ProcessFacts,
    has_audit_key: bool,
) -> str | None:
    """K1, the check at the start of every fetch: the three keys, then the
    process (B1), then the audit key (B4). The first that refuses names itself."""
    return (
        switch_refusal(env, suspended=suspended, org_enabled=org_enabled)
        or process_refusal(facts)
        or (None if has_audit_key else KEY_AUDIT_KEY)
    )


# --- §3 allowlist ------------------------------------------------------------

_PARAM_TYPES = ("enum", "int", "date", "country")  # no free text (SCU05-TEXT)
_COUNTRY = re.compile(r"[A-Z]{2}\Z")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_SLOT = re.compile(r"\{([a-z_]+)\}")


@dataclass(frozen=True)
class Template:
    id: str
    path: str
    query: tuple[str, ...]
    params: Mapping[str, Mapping]


@dataclass(frozen=True)
class Host:
    id: str
    host: str
    country: str
    operator: str
    prefixes: tuple[str, ...]
    templates: Mapping[str, Template]
    # The operator's parse profile (live_parse.TariffProfile): server state of
    # the entry, required by load_allowlist; None only for hosts built in code.
    profile: object | None = None


@dataclass(frozen=True)
class Allowlist:
    version: str
    hosts: Mapping[str, Host]

    def by_host(self, canonical: str) -> Host | None:
        return next((h for h in self.hosts.values() if h.host == canonical), None)


def load_allowlist(path: Path = HOSTS_FILE) -> Allowlist:
    """The shipped list, refused whole when any entry breaks a §3 rule."""
    from services.library.live_parse import TariffProfile

    raw = json.loads(path.read_text(encoding="utf-8"))
    hosts: dict[str, Host] = {}
    for entry in raw["hosts"]:
        name = entry["host"]
        if canonical_host(name) != name or entry["id"] in hosts:
            raise ValueError(
                f"allowlist entry {entry['id']} is not canonical or repeats"
            )
        prefixes = tuple(entry["prefixes"])
        if not prefixes or any(
            not p.startswith("/") or not p.endswith("/") for p in prefixes
        ):
            raise ValueError(f"allowlist entry {entry['id']} has a bad prefix")
        templates = {}
        for tid, t in entry.get("templates", {}).items():
            params = t.get("params", {})
            slots = set(_SLOT.findall(t["path"])) | set(t.get("query", ()))
            if slots != set(params) or any(
                p["type"] not in _PARAM_TYPES for p in params.values()
            ):
                raise ValueError(f"template {tid} params do not match its slots")
            if not _under_prefix(t["path"].split("{")[0] or "/", prefixes):
                raise ValueError(f"template {tid} is outside its host's prefixes")
            templates[tid] = Template(tid, t["path"], tuple(t.get("query", ())), params)
        try:
            profile = TariffProfile.model_validate(entry["profile"])
        except (KeyError, ValueError):
            raise ValueError(
                f"allowlist entry {entry['id']} has no valid parse profile"
            ) from None
        hosts[entry["id"]] = Host(
            entry["id"],
            name,
            entry["country"],
            entry["operator"],
            prefixes,
            templates,
            profile,
        )
    return Allowlist(str(raw["version"]), hosts)


def unknown_host_ids(allow: Allowlist, host_ids) -> list[str]:
    """Org host ids that are not in the shipped list (T-ALLOW-01/02)."""
    return sorted(h for h in host_ids if h not in allow.hosts)


def _param(name: str, spec: Mapping, value) -> str:
    kind = spec["type"]
    if kind == "enum":
        if not isinstance(value, str) or value not in spec["values"]:
            raise Refused(URL_REFUSED, f"param {name} is not one of its values")
        return value
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise Refused(URL_REFUSED, f"param {name} is not an integer")
        if not spec.get("min", value) <= value <= spec.get("max", value):
            raise Refused(URL_REFUSED, f"param {name} is out of range")
        return str(value)
    if kind == "date":
        try:
            if not isinstance(value, str) or not _DATE.match(value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise Refused(URL_REFUSED, f"param {name} is not an ISO date") from None
        return value
    if kind == "country":
        if not isinstance(value, str) or not _COUNTRY.match(value):
            raise Refused(URL_REFUSED, f"param {name} is not an ISO country code")
        return value
    # No free-text type (owner decision SCU05-TEXT): any other type refuses.
    raise Refused(URL_REFUSED, f"param {name} has no allowed type")


def build_url(host: Host, template_id: str, params: Mapping) -> str:
    """The URL a template and typed params make, every param escaped in its slot."""
    template = host.templates.get(template_id)
    if template is None:
        raise Refused(URL_REFUSED, "unknown template")
    if set(params) - set(template.params):
        raise Refused(URL_REFUSED, "unknown param")
    values = {}
    for name, spec in template.params.items():
        if name not in params:
            if spec.get("optional"):
                continue
            raise Refused(URL_REFUSED, f"param {name} is missing")
        values[name] = quote(_param(name, spec, params[name]), safe="")
    path = _SLOT.sub(lambda m: values[m.group(1)], template.path)
    query = "&".join(f"{n}={values[n]}" for n in template.query if n in values)
    return f"https://{host.host}{path}" + (f"?{query}" if query else "")


# --- §3 URL validation -------------------------------------------------------

_ENCODED_BAD = re.compile(r"%(2f|5c|2e|25)", re.IGNORECASE)
_V4_NUMBER = re.compile(r"(0x[0-9a-f]*|[0-9]+)\Z", re.IGNORECASE)
# Printable ASCII without space: nothing that could break the request line.
_URL_CHARS = re.compile(r"[\x21-\x7e]*\Z")


def _is_ip_literal(host: str) -> bool:
    if host.startswith("["):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    # WHATWG: a host whose last label is a number is parsed as IPv4
    # (2130706433, 0177.0.0.1, 0x7f.0.0.1, 127.1).
    labels = host.split(".")
    if labels and labels[-1] == "":
        labels.pop()
    return bool(labels) and bool(_V4_NUMBER.match(labels[-1]))


def canonical_host(host: str) -> str:
    """Lowercased, one trailing dot stripped, UTS-46 IDNA; refused on failure."""
    name = host.lower()
    if name.endswith("."):
        name = name[:-1]
    if not name or _is_ip_literal(name):
        raise Refused(URL_REFUSED, "host is empty or an IP literal")
    try:
        return idna.encode(name, uts46=True).decode("ascii")
    except (idna.IDNAError, UnicodeError):
        raise Refused(URL_REFUSED, "host fails IDNA encoding") from None


def _under_prefix(path: str, prefixes) -> bool:
    return any(path.startswith(p) or path == p[:-1] for p in prefixes)


@dataclass(frozen=True)
class ValidUrl:
    url: str  # https://<canonical host><path>[?query], no fragment
    host: Host
    target: str  # request-target: path[?query]


def validate_url(url: str, allow: Allowlist, enabled: frozenset[str]) -> ValidUrl:
    """§3 validation, in the plan's order, before any DNS or socket."""
    if len(url) > MAX_URL:
        raise Refused(URL_REFUSED, "URL is over 2048 characters")
    if not _URL_CHARS.match(url):
        raise Refused(URL_REFUSED, "URL has a space or a non-ASCII character")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise Refused(URL_REFUSED, "URL does not parse") from None
    if parts.scheme != "https" or not url.startswith("https://"):
        raise Refused(URL_REFUSED, "scheme is not https")
    netloc = parts.netloc
    if "@" in netloc:
        raise Refused(URL_REFUSED, "URL has userinfo")
    if netloc.startswith("["):
        raise Refused(URL_REFUSED, "host is an IP literal")
    hostname, sep, port = netloc.partition(":")
    if sep and port != "443":
        raise Refused(URL_REFUSED, "port is not 443")
    canonical = canonical_host(hostname)
    host = allow.by_host(canonical)
    if host is None or host.id not in enabled:
        raise Refused(HOST_NOT_ALLOWED, "host is not on the enabled allowlist")
    path = parts.path or "/"
    if "\\" in path or _ENCODED_BAD.search(path):
        raise Refused(URL_REFUSED, "path has an encoded separator, dot or percent")
    # Decoded once, the path must already be normal: a `.`/`..` or empty
    # segment is refused rather than normalised, because a server that merges
    # slashes before dots would resolve it differently from RFC 3986.
    decoded = unquote(path)
    segments = decoded.split("/")[1:]
    if (
        any(seg in (".", "..") for seg in segments)
        or "" in segments[:-1]
        or not _URL_CHARS.match(decoded)
        or ";" in decoded
    ):
        raise Refused(
            URL_REFUSED, "path has a dot or empty segment, a control or non-ASCII byte"
        )
    if not _under_prefix(decoded, host.prefixes):
        raise Refused(URL_REFUSED, "path is outside the allowed prefixes")
    target = path + (f"?{parts.query}" if parts.query else "")
    return ValidUrl(f"https://{canonical}{target}", host, target)


# --- §4 addresses ------------------------------------------------------------

_METADATA = frozenset(
    ipaddress.ip_address(a)
    for a in ("169.254.169.254", "fd00:ec2::254", "100.100.100.200")
)
_SHARED = ipaddress.ip_network("100.64.0.0/10")
# Refused by name, whatever a Python version's `is_global` says (GK B (104) P4).
_NAMED = tuple(
    ipaddress.ip_network(n) for n in ("192.88.99.0/24", "fec0::/10", "3fff::/20")
)
_V6_WRAPPERS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "::ffff:0:0/96",
        "::/96",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "2002::/16",
        "2001::/32",
    )
)


def address_allowed(text: str) -> bool:
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return False
    if getattr(addr, "scope_id", None):  # #2901 finding (5): a zone is not global
        return False
    if addr in _METADATA:
        return False
    if addr.version == 6 and any(addr in net for net in _V6_WRAPPERS):
        return False
    if any(addr.version == n.version and addr in n for n in _NAMED):
        return False
    if addr.version == 4 and addr in _SHARED:
        return False
    return addr.is_global and not (
        addr.is_multicast
        or addr.is_private
        or addr.is_reserved
        or addr.is_link_local
        or addr.is_loopback
        or addr.is_unspecified
    )


def check_addresses(addresses) -> None:
    """Every answer must be global (§4), or the hop refuses."""
    if not addresses:
        raise Refused(ADDRESS_REFUSED, "no address")
    bad = [a for a in addresses if not address_allowed(a)]
    if bad:
        raise Refused(
            ADDRESS_REFUSED, f"{len(bad)} of {len(addresses)} answers are not global"
        )
