"""The server's SECRET_KEY: never a public value (live-voice 18).

The key signs progress-stream epochs (`harness/progress_ids.py`), assurance and
run-evidence MACs and the pid/host digest (`security.py`). A value from this
repository would let anyone forge those, so the server refuses to start on one.

`resolve_secret_key` runs in `app_secrets.bootstrap_environment`, before
`settings.get_settings()` is first read. A real SECRET_KEY is kept. A missing
or public one is replaced only on a run that says what it is: the desktop
launcher (`PYPSAGUI_LOCAL_MODE`) or a developer's (`PYPSAGUI_DEV`, set by
`pixi run gui-backend`, `start.sh` and `start.bat`). Those get a per-install key
kept in the app-data directory, the way `local_bootstrap` keeps the dev admin
password. Anything else, an unset environment included, refuses to start.

The key's value is never logged or put in an error.
"""

from __future__ import annotations

import logging
import os
import secrets
import stat
import tempfile
from collections.abc import MutableMapping
from pathlib import Path

import app_paths

logger = logging.getLogger("pypsa_gui.secret_key")

KEY_FILE = "secret-key"
DEV_FLAG = "PYPSAGUI_DEV"
LOCAL_MODE_FLAG = "PYPSAGUI_LOCAL_MODE"
_TRUTHY = frozenset({"1", "true", "yes", "on"})

# Values this repository has shipped as a SECRET_KEY: the old settings default,
# the `.env.example` line and the README's old local-auth example. An empty or
# blank value counts as one too.
PUBLIC_KEYS = frozenset(
    {
        "dev-only-change-me",
        "change-me",
        "local-dev-only-change-for-any-shared-deployment",
    }
)

MISSING = (
    "SECRET_KEY is not set, or is a placeholder from this repository. Set "
    "SECRET_KEY in the environment or in backend/.env to a long random value "
    "(see 'Secret key' in pypsa-gui/README.md). For a local development run, "
    f"set {DEV_FLAG}=1 instead and a per-install key is kept in the app-data "
    "directory."
)


class SecretKeyError(RuntimeError):
    """The server has no usable SECRET_KEY; the message says how to set one."""


def is_public(value: str | None) -> bool:
    """Whether `value` is missing, blank or a key this repository has shipped."""
    return value is None or not value.strip() or value.strip() in PUBLIC_KEYS


def _flagged(env: MutableMapping[str, str]) -> bool:
    return any(
        env.get(name, "").strip().lower() in _TRUTHY
        for name in (DEV_FLAG, LOCAL_MODE_FLAG)
    )


def resolve_secret_key(env: MutableMapping[str, str] | None = None) -> None:
    """Make sure `env["SECRET_KEY"]` is a private key, or raise SecretKeyError."""
    env = os.environ if env is None else env
    if not is_public(env.get("SECRET_KEY")):
        return
    if not _flagged(env):
        raise SecretKeyError(MISSING)
    env["SECRET_KEY"] = load_or_create(app_paths.app_data_dir() / KEY_FILE)


def load_or_create(path: Path) -> str:
    """The per-install key at `path`, made on first use.

    Several processes can boot at once (workers, the desktop app beside a
    smoke run). The key is written whole to a temporary file and linked into
    place, which fails if the file exists, so there is one key and no reader
    sees a half-written file: whoever loses reads the winner's.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(32)
    fd, tmp = tempfile.mkstemp(prefix=".secret-key-", dir=path.parent)  # mode 0600
    try:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(key)
        try:
            os.link(tmp, path)
        except FileExistsError:
            return _read(path)
        except OSError as exc:
            # A filesystem without hard links fails here too: fail closed.
            raise SecretKeyError(
                f"Could not create the key file {path}: {exc.strerror}. Set "
                "SECRET_KEY instead."
            ) from None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    logger.info("generated a per-install secret key at %s", path)
    return key


def _read(path: Path) -> str:
    """An existing key file, refused when it is not a usable key."""
    try:
        if os.name != "nt" and stat.S_IMODE(path.stat().st_mode) & 0o077:
            os.chmod(path, 0o600)
            logger.warning("tightened the secret key file %s to mode 0600", path)
        key = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or "it is not text"
        raise SecretKeyError(
            f"The key file {path} cannot be read ({reason}). Fix or delete it, or "
            "set SECRET_KEY."
        ) from None
    if is_public(key):
        raise SecretKeyError(
            f"The key file {path} is empty or holds a placeholder. Delete it to "
            "generate a new key, or set SECRET_KEY."
        )
    return key
