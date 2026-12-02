"""
Operator-supplied secrets that the running app can set for itself (U-1).

WHY THIS EXISTS. `pypsa-gui/backend/.env` is deliberately kept OUT of the frozen
bundle (`pypsa-gui.spec`, asserted by `smoke/check_bundle.py`) because it holds
a real `ANTHROPIC_API_KEY` *and* the `SECRET_KEY` that signs sessions; shipping
it would hand every install the developer's secrets. Correct — but nothing
replaced it. The packaged app therefore had no supported way to receive an API
key at all: `_build_anthropic_client` returned `missing_api_key` on every turn
and the chat panel was permanently dead in the shipped artifact, with no
setting, no prompt and no documentation saying why.

WHAT REPLACES IT. A single `user.env` in app-data (`app_paths.user_env_file()`),
written by the app itself when a super-admin saves a key, and applied to
`os.environ` at startup. It survives app updates, and it belongs to the person
who typed the key rather than to whoever built the `.app`.

PRECEDENCE — shell env  >  user.env  >  backend/.env.

  * The launching shell wins outright. An operator who runs
    `ANTHROPIC_API_KEY=… pypsa-gui` means it, and `main.py` has documented that
    contract since the `.env` loader was added.
  * `user.env` beats `backend/.env` on purpose. The alternative traps a
    developer: they save a key through Settings, it works for the rest of the
    process because the route also sets `os.environ`, and then it silently
    reverts to the stale `.env` value on the next restart. A setting that
    un-sets itself overnight is worse than no setting.

ALLOWLIST. Only names that `is_managed_key` accepts are ever read out of
`user.env` or written into it: the fixed `KNOWN_PROVIDER_KEYS` (aliased as
`MANAGED_KEYS` for existing callers), plus any `PYPSA_GUI_LLM_KEY__<SLOT>` name
whose suffix is uppercase letters, digits and underscores — one slot per
saved provider profile — and the same shape under `PYPSA_GUI_MCP_KEY__<SLOT>`,
the credentials an admin's MCP servers receive (`harness/mcp_client.py`). This is a security boundary, not tidiness: without
it, anything that could write this file could set `SECRET_KEY` (forging
session cookies) or `PYPSAGUI_APP_DATA_DIR` (repointing the database), and the
second is circular besides — the file lives *inside* the directory that
variable names. The rule is membership, never enumeration: it widens to admit
new slots, but every check — read, write, and the four call-site guards below
— still runs every name through `is_managed_key` rather than trusting a fixed
list to have already been iterated.

STORAGE. Plaintext, mode 0600. Written to a uniquely-named temp file created
at 0600 and `os.replace`d into place, so the key is never briefly
world-readable AND a failed or interrupted write cannot destroy the previous
contents (A3/A5 — the earlier in-place `O_TRUNC` write did both). Not the OS keychain: `keyring` would need
bundling plus a platform backend on each of macOS and Windows, and the threat
model here is the same one `backend/.env` already accepts — an attacker who can
read files as this user has already lost the game. Documented rather than
hidden. On Windows `chmod` is close to a no-op; the file's protection there is
the per-user profile directory it sits in.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
from pathlib import Path

import app_paths

logger = logging.getLogger(__name__)

# The fixed set of provider keys this module has always known about.
KNOWN_PROVIDER_KEYS: tuple[str, ...] = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "MOONSHOT_API_KEY",
    "DASHSCOPE_API_KEY",
    "XAI_API_KEY",
)

# Alias kept for existing callers (`local_settings.py`, `routers/`) that refer
# to specific names, not the tuple itself.
MANAGED_KEYS: tuple[str, ...] = KNOWN_PROVIDER_KEYS

# Data-service credentials (not LLM providers): the user's own ENTSO-E
# Transparency Platform token for day-ahead prices (SCU06 S1,
# `services/market_prices.py`). Stored and redacted exactly like a provider key.
DATA_SERVICE_KEYS: tuple[str, ...] = ("ENTSOE_API_TOKEN",)

# Per-profile key slots: PYPSA_GUI_LLM_KEY__<SLOT>, SLOT uppercase-only.
# Uppercase-only, not case-insensitive, because `os.environ` upper-cases keys
# on Windows — a mixed-case slot name would pass here but silently fail the
# `_SHELL_NAMES` precedence check on that platform.
_LLM_KEY_PREFIX = "PYPSA_GUI_LLM_KEY__"
_LLM_KEY_SLOT_RE = re.compile(r"\A[A-Z0-9_]{1,64}\Z")
# MCP server credential slots (`harness/mcp_client.KEY_PREFIX`), same slot rule.
_MCP_KEY_PREFIX = "PYPSA_GUI_MCP_KEY__"

# Longest value accepted. Some provider keys (e.g. long-lived tokens) run well
# past a typical Anthropic key; this is a sanity bound against a paste of an
# entire file into the field, not a format assertion.
MAX_VALUE_LENGTH = 2000


def is_managed_key(name: str) -> bool:
    """
    True iff `name` may be read from, or written to, `user.env`.

    This is the allowlist rule itself — the security boundary the module
    docstring describes. `KNOWN_PROVIDER_KEYS` covers the fixed built-in
    providers; the `PYPSA_GUI_LLM_KEY__<SLOT>` prefix covers one slot per
    saved provider profile, and `PYPSA_GUI_MCP_KEY__<SLOT>` one per MCP
    server credential, with the slot restricted to uppercase letters,
    digits and underscores so it can never collide with, or be mistaken for,
    an unrelated environment variable such as `SECRET_KEY` or
    `PYPSAGUI_APP_DATA_DIR`.
    """
    if name in KNOWN_PROVIDER_KEYS or name in DATA_SERVICE_KEYS:
        return True
    for prefix in (_LLM_KEY_PREFIX, _MCP_KEY_PREFIX):
        if name.startswith(prefix):
            return bool(_LLM_KEY_SLOT_RE.match(name[len(prefix):]))
    return False


# Names that were already in the process environment when `bootstrap_environment`
# ran — i.e. set by the launching shell, before any file was loaded. Nothing in
# `user.env` overrides these. Empty until bootstrap runs, which is correct for
# tests: they get file-wins semantics unless they say otherwise.
_SHELL_NAMES: frozenset[str] = frozenset()

# A2 — read-modify-write serialisation. `set_secret`/`clear_secret` read the
# whole file, mutate a dict and rewrite the whole file; `put_llm_profile_key`
# and `put_anthropic_key` are plain `def`, so FastAPI dispatches them on the
# AnyIO threadpool and two saves from the Settings UI are genuinely
# concurrent. Measured: four concurrent saves lost keys on every trial.
_WRITE_LOCK = threading.Lock()


class SecretValueError(ValueError):
    """The supplied value cannot be stored as an environment value."""


def _parse(text: str) -> dict[str, str]:
    """
    Parse `KEY=VALUE` lines. Blank lines and `#` comments are skipped.

    Deliberately not `dotenv.load_dotenv`: that resolves `${VAR}` interpolation
    and executes `export` prefixes, neither of which should apply to a file
    whose values are opaque credentials. A key containing a literal `$` would
    otherwise be silently mangled into something that fails to authenticate,
    with no error anywhere to explain it.

    Surrounding single or double quotes are stripped, because a person editing
    this file by hand will reasonably add them.
    """
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name:
            values[name] = value
    return values


def _read_managed() -> dict[str, str]:
    """Every allowlisted name currently in `user.env`, with a value set."""
    path = app_paths.user_env_file()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError:
        # Unreadable file is a degraded state, not a crash: the app must still
        # start, just without whatever the file would have supplied.
        logger.warning("user.env exists but could not be read", exc_info=True)
        return {}
    parsed = _parse(text)
    return {k: v for k, v in parsed.items() if is_managed_key(k) and v}


def _write_managed(values: dict[str, str]) -> None:
    """Rewrite `user.env` from `values`, 0600, never world-readable."""
    path = app_paths.user_env_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Iterate `values`, not the allowlist: the allowlist is a membership rule,
    # not an enumerable set, so it can only ever act as a filter here. Iterating
    # a fixed tuple instead would silently drop every PYPSA_GUI_LLM_KEY__* slot
    # on the next save.
    body = "".join(
        f"{name}={values[name]}\n"
        for name in sorted(values)
        if is_managed_key(name) and values.get(name)
    )
    header = (
        "# PyPSA Studio — settings written by the app.\n"
        "# Edit by hand only if you know what you are doing; the app rewrites\n"
        "# this file whenever a key is saved or cleared from Settings.\n"
    )
    # A3 + A5 — write a fresh temp file, then rename it over the target.
    #
    # This used to open the LIVE file `O_TRUNC` and write in place, so a
    # failure between open and flush (ENOSPC, SIGTERM, power loss) left
    # `user.env` empty — and it is the only copy of the operator's keys, now
    # one slot per provider profile. Measured: an injected write error took a
    # two-key file to `{}`.
    #
    # It also closes the mode window A5 found. `O_CREAT` applies its mode only
    # to a file it CREATES, so re-saving over a pre-existing 0644 file wrote
    # the secret first and chmodded after; a watcher observed 0644 with the
    # value already on disk. The docstring above claimed `O_EXCL`-style flags
    # were preventing exactly that, which was never true. A temp file created
    # with `O_EXCL` at 0600 and `os.replace`d into place is atomic for
    # readers, never world-readable for any window, and leaves the previous
    # contents intact if anything fails.
    #
    # The temp name is UNIQUE per write, not a fixed `.tmp`. A fixed name
    # opened `O_EXCL` turns the one crash this routine exists to survive into
    # a permanent brick: the temp a SIGKILL leaves behind makes every later
    # save raise `FileExistsError`, and `user.env` is the only copy of the
    # operator's keys. `mkstemp` keeps the `O_EXCL` and the 0600 and drops
    # the collision.
    #
    # NOT `services.atomic_io`: that helper deliberately has no `fsync` and no
    # mode control, and its FIXED `.tmp` sibling is a documented contract there
    # (a leftover one is the crash signal `storage_reconcile` reports). Neither
    # fits a 0600 credential file, and its scan covers the projects root, not
    # app-data — so nothing reaps what is written here either way.
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=path.name + ".", suffix=".tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(header + body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        # Leave the previous file untouched, and do not strand the temp.
        try:
            tmp.unlink()
        except OSError:  # pragma: no cover
            pass
        raise


def validate_value(value: str) -> str:
    """Return the storable form of `value`, or raise `SecretValueError`."""
    cleaned = value.strip()
    if not cleaned:
        raise SecretValueError("The key cannot be empty.")
    if len(cleaned) > MAX_VALUE_LENGTH:
        raise SecretValueError(
            f"The key is longer than {MAX_VALUE_LENGTH} characters — "
            "check you pasted only the key."
        )
    # A newline would end the line early and silently truncate the stored key;
    # any other control character would travel into an HTTP header. Both are
    # rejected rather than stripped, because silently altering a credential
    # produces an authentication failure with no visible cause.
    if any(ch < " " or ch == "\x7f" for ch in cleaned):
        raise SecretValueError("The key contains characters that cannot be stored.")
    return cleaned


def bootstrap_environment(backend_env: Path | None = None) -> None:
    """
    Populate `os.environ` from `backend/.env` then `user.env`, in that order.

    MUST run before anything reads configuration. `main.py` calls it as its
    first statement for exactly that reason — `settings.get_settings()` is
    cached on first call, so a later load would be read too late to matter.
    """
    global _SHELL_NAMES
    # Captured before any file is applied: this is the set the shell supplied,
    # and the one thing no file may override.
    #
    # A1 — a name whose LIVE value already equals what `user.env` holds was
    # injected by a previous run of this function, not supplied by the shell,
    # and must not be counted here. Without that subtraction a second
    # `bootstrap_environment()` re-snapshotted an `os.environ` that already
    # contained everything the first call injected, so every stored key looked
    # shell-supplied — and `clear_secret` then removed it from the file while
    # leaving it LIVE in the process, so revoking a leaked key did nothing
    # until restart. `set_secret` silently no-opped in-process for the same
    # reason.
    #
    # Stateless on purpose: a module-level "already bootstrapped" flag would
    # have to be reset by every test that resets `_SHELL_NAMES`, and four
    # fixtures already do the latter by hand. A shell that happens to export
    # exactly the stored value is indistinguishable here and is treated as
    # file-supplied — harmless, since the value in effect is the same either
    # way.
    _stored_now = _read_managed()
    _SHELL_NAMES = frozenset(
        name for name in os.environ
        if not (name in _stored_now and os.environ.get(name) == _stored_now[name])
    )

    if backend_env is not None and backend_env.exists():
        try:
            from dotenv import load_dotenv  # noqa: PLC0415
        except ImportError:
            logger.debug("python-dotenv not installed; skipping %s", backend_env)
        else:
            # override=False so a shell-set variable still wins, matching the
            # contract this loader has had since it was introduced.
            load_dotenv(dotenv_path=backend_env, override=False)

    for name, value in _read_managed().items():
        if name in _SHELL_NAMES:
            # The shell set it explicitly. Leave it alone and say so, because
            # otherwise the Settings page shows a key that is not the one in use.
            logger.info("%s: using the value from the environment, not Settings.", name)
            continue
        os.environ[name] = value

    # Operator / cloud-agent alias: some environments inject the Kimi product
    # key as KIMI_KPI_KEY while the moonshot preset reads MOONSHOT_API_KEY.
    # Fill the preset slot only when it is unset so an explicit MOONSHOT_API_KEY
    # (shell or user.env) still wins.
    if not os.environ.get("MOONSHOT_API_KEY"):
        alias = os.environ.get("KIMI_KPI_KEY")
        if alias:
            os.environ["MOONSHOT_API_KEY"] = alias

    # Live-voice 18: last, so backend/.env has been read; before anything reads
    # settings. Refuses to go on without a private SECRET_KEY.
    from services import secret_key  # noqa: PLC0415

    secret_key.resolve_secret_key()


def get_stored(name: str = "ANTHROPIC_API_KEY") -> str | None:
    """
    The value held in `user.env`, or None. Blank and absent are one answer.

    This is the one accessor that returns a secret, and it exists because a
    caller sometimes needs the value rather than a description of it — the
    local-settings surface computes its own hint from the last four characters
    and cannot do that from `status()`, whose hint is already formatted and
    reports the LIVE value rather than the stored one. Those differ exactly
    when a shell-set key is masking a stored one, which is the case the
    Settings pane most needs to render honestly.

    It never reaches an HTTP response: `routers/local_settings.py` passes the
    result straight to `api_key_hint` and returns only the hint.
    """
    if not is_managed_key(name):
        raise SecretValueError(f"{name} is not a managed setting.")
    return _read_managed().get(name) or None


def _redaction_floor() -> int:
    """The floor, for messages only — see `_is_redactable` on the import."""
    from services.redaction import MIN_SUBSTITUTION_LENGTH  # noqa: PLC0415

    return MIN_SUBSTITUTION_LENGTH


def _is_redactable(value: str) -> bool:
    """
    Whether `redaction` can blot `value` out of a log line or a transcript.

    Function-local import, mirroring `redaction._snapshot_values`' import of
    THIS module in the other direction and for the same reason: `redaction`
    is imported by `chat_service` and by the provider modules, and keeping
    both edges deferred means neither module has to stay clear of a cycle
    forever. The floor itself is deliberately not duplicated here — see
    `redaction.will_be_substituted`.
    """
    from services.redaction import will_be_substituted  # noqa: PLC0415

    return will_be_substituted(value)


def status(name: str = "ANTHROPIC_API_KEY") -> dict[str, object]:
    """
    Whether `name` is configured, where it came from, and a non-reversible hint.

    Never returns the value. The hint is the last four characters, which is
    enough for a person to tell two of their own keys apart and not enough to
    reconstruct either.
    """
    if not is_managed_key(name):
        raise SecretValueError(f"{name} is not a managed setting.")
    live = os.environ.get(name) or ""
    stored = _read_managed().get(name)
    if name in _SHELL_NAMES and live:
        source: str | None = "environment"
    elif stored and live == stored:
        source = "settings"
    elif live:
        # In `os.environ` but not from the shell and not matching the file:
        # `backend/.env`, or something set in-process since bootstrap.
        source = "environment"
    else:
        source = None
    return {
        "configured": bool(live),
        "source": source,
        # A9 — `>= 4` returned a 4-character key IN FULL as its own
        # "non-reversible" hint, and this reaches an HTTP response. The hint
        # must always be a strict suffix.
        "hint": f"…{live[-4:]}" if len(live) > 4 else None,
        # True when a shell-set value is masking a stored one, so the UI can
        # explain why saving appeared to do nothing.
        "overridden_by_environment": bool(stored) and name in _SHELL_NAMES,
        # A8 — whether redaction can actually blot this value out of logs and
        # `chat.jsonl`. False means it cannot: the value is below
        # `redaction.MIN_SUBSTITUTION_LENGTH` and will travel verbatim.
        #
        # NULL when nothing is configured, per ADR-0001: "not configured" is
        # not "will leak", and shipping False for an absent key would render
        # it exactly like a leaking one.
        #
        # Computed from the LIVE value, which is what redaction sees — a
        # shell-set short key is just as unredactable as a stored one, and
        # reading `stored` here would report the wrong one whenever the shell
        # is masking the file.
        "redactable": _is_redactable(live) if live else None,
        "storage_path": str(app_paths.user_env_file()),
    }


def set_secret(name: str, value: str) -> dict[str, object]:
    """Persist `name` and apply it to this process immediately."""
    if not is_managed_key(name):
        raise SecretValueError(f"{name} is not a managed setting.")
    cleaned = validate_value(value)
    if not _is_redactable(cleaned):
        # A8 — the operator is the only one who can act on this and they are
        # at the keyboard right now. NAME ONLY, never the value: a warning
        # written to say a value cannot be redacted must not be the thing
        # that leaks it, and this is emitted from the one module holding the
        # plaintext. `status()["redactable"]` carries the same fact to the UI.
        logger.warning(
            "%s is shorter than the redaction floor (%d characters): it "
            "cannot be blotted out of logs or chat transcripts and will "
            "appear in them verbatim.",
            name,
            _redaction_floor(),
        )
    # A2 — read + mutate + write under one lock, or a concurrent save of a
    # DIFFERENT key reads the file before this one has written it and then
    # rewrites the whole thing without it.
    with _WRITE_LOCK:
        values = _read_managed()
        values[name] = cleaned
        _write_managed(values)
    if name in _SHELL_NAMES:
        # Persist it — the operator asked — but do NOT clobber the shell value
        # in this process, or a restart would change behaviour without anyone
        # touching a setting. `status()` reports the mask.
        logger.info("%s saved, but the environment value stays in effect.", name)
    else:
        # Applied in-process on purpose: every consumer reads `os.environ` at
        # call time (`chat_service._build_anthropic_client`,
        # `routers/chat.py:chat_health`), so the chat panel comes alive on the
        # next poll instead of after a restart the user has no way to trigger
        # from inside a packaged app.
        os.environ[name] = cleaned
    return status(name)


def clear_secret(name: str) -> dict[str, object]:
    """Forget `name` — remove it from the file and from this process."""
    if not is_managed_key(name):
        raise SecretValueError(f"{name} is not a managed setting.")
    with _WRITE_LOCK:  # A2 — same read-modify-write hazard as `set_secret`.
        values = _read_managed()
        values.pop(name, None)
        _write_managed(values)
    if name not in _SHELL_NAMES:
        os.environ.pop(name, None)
    return status(name)


def live_secret_values() -> frozenset[str]:
    """
    Every non-blank value currently in effect for a managed key, from either
    source — the live `os.environ` scan, unioned with what is on disk.

    This is what Task 4's redaction consumes: it must also catch a managed key
    that a shell set directly and that never touches `user.env` at all (e.g. an
    operator-exported `OPENAI_API_KEY`), which a file-only read would miss.
    """
    from_env = {
        value for name, value in os.environ.items() if is_managed_key(name) and value
    }
    from_file = {value for value in _read_managed().values() if value}
    return frozenset(from_env | from_file)
