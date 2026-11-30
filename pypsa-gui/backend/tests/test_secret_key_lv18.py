"""live-voice 18: the server never runs on a public SECRET_KEY.

`.scratch/live-voice/issues/18-default-secret-key-not-refused.md` and GK B's
plan GO conditions: fail closed outside an explicitly flagged dev or desktop
run, a per-install key in app data for those runs (safe when several processes
boot at once, never a bad file), the refusal pinned in `Settings` too, and the
key never in an error or a log line.
"""

from __future__ import annotations

import logging
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from pydantic import ValidationError

from services import secret_key
from settings import Settings

_BACKEND = Path(__file__).resolve().parent.parent
_FLAGS = ("PYPSAGUI_DEV", "PYPSAGUI_LOCAL_MODE")


@pytest.fixture
def app_data(tmp_path, monkeypatch):
    data_dir = tmp_path / "PyPSA Studio"  # not created: a fresh machine
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(data_dir))
    return data_dir


def _key_file(data_dir: Path) -> Path:
    return data_dir / secret_key.KEY_FILE


# ── refusal ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        "dev-only-change-me",
        "change-me",
        "local-dev-only-change-for-any-shared-deployment",
    ],
)
def test_a_missing_or_public_key_without_a_flag_is_refused(app_data, value):
    env = {} if value is None else {"SECRET_KEY": value}
    with pytest.raises(secret_key.SecretKeyError) as err:
        secret_key.resolve_secret_key(env)
    message = str(err.value)
    assert "SECRET_KEY" in message and "README" in message
    if value and value.strip():
        assert value not in message
    assert not _key_file(app_data).exists()


@pytest.mark.parametrize("flag_value", ["0", "", "false", "no"])
def test_a_flag_that_is_not_set_to_true_does_not_count(app_data, flag_value):
    for flag in _FLAGS:
        with pytest.raises(secret_key.SecretKeyError):
            secret_key.resolve_secret_key({flag: flag_value})


@pytest.mark.parametrize("value", ["", "dev-only-change-me", "change-me", "  "])
def test_settings_refuses_a_public_key_and_does_not_echo_it(value):
    with pytest.raises(ValidationError) as err:
        Settings(secret_key=value)
    assert "SECRET_KEY" in str(err.value)
    if value.strip():
        assert value not in str(err.value)


def test_settings_keeps_a_real_key():
    assert Settings(secret_key="a-real-deployment-key-1234").secret_key == (
        "a-real-deployment-key-1234"
    )


# ── a real key ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("flag", [None, *_FLAGS])
def test_a_real_key_is_kept_and_no_file_is_written(app_data, flag):
    env = {"SECRET_KEY": "a-real-deployment-key-1234"}
    if flag:
        env[flag] = "1"
    secret_key.resolve_secret_key(env)
    assert env["SECRET_KEY"] == "a-real-deployment-key-1234"
    assert not _key_file(app_data).exists()


# ── the per-install key ──────────────────────────────────────────────────────


@pytest.mark.parametrize("flag", _FLAGS)
@pytest.mark.parametrize("start", [None, "dev-only-change-me"])
def test_a_flagged_run_gets_a_private_per_install_key_that_lasts(app_data, flag, start):
    env = {flag: "1"} if start is None else {flag: "1", "SECRET_KEY": start}
    secret_key.resolve_secret_key(env)
    key = env["SECRET_KEY"]
    assert len(key) >= 32 and not secret_key.is_public(key)
    path = _key_file(app_data)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    again = {flag: "true"}
    secret_key.resolve_secret_key(again)  # the next boot
    assert again["SECRET_KEY"] == key


def test_processes_booting_at_once_share_one_key(app_data):
    """GK B condition 1: whoever loses the race reads the winner's key."""
    envs = [{"PYPSAGUI_DEV": "1"} for _ in range(16)]
    gate = threading.Barrier(len(envs))
    errors = []

    def boot(env):
        gate.wait()
        try:
            secret_key.resolve_secret_key(env)
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=boot, args=(env,)) for env in envs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    assert len({env["SECRET_KEY"] for env in envs}) == 1
    assert [p.name for p in app_data.iterdir()] == [secret_key.KEY_FILE]


@pytest.mark.parametrize("content", ["", "  \n", "\n"])
def test_an_empty_key_file_is_refused_naming_its_path(app_data, content):
    """GK B condition 2: refuse, never use it; the reason names the path."""
    app_data.mkdir(parents=True)
    path = _key_file(app_data)
    path.write_text(content)
    os.chmod(path, 0o600)
    env = {"PYPSAGUI_DEV": "1"}
    with pytest.raises(secret_key.SecretKeyError) as err:
        secret_key.resolve_secret_key(env)
    assert str(path) in str(err.value)
    assert "SECRET_KEY" not in env


def test_an_unreadable_key_file_is_refused_naming_its_path(app_data):
    _key_file(app_data).mkdir(parents=True)  # a directory where the file goes
    with pytest.raises(secret_key.SecretKeyError) as err:
        secret_key.resolve_secret_key({"PYPSAGUI_DEV": "1"})
    assert str(_key_file(app_data)) in str(err.value)
    assert "Is a directory" in str(err.value)


def test_a_key_file_that_is_not_text_is_refused(app_data):
    app_data.mkdir(parents=True)
    path = _key_file(app_data)
    path.write_bytes(b"\xff\xfe not ascii")
    os.chmod(path, 0o600)
    with pytest.raises(secret_key.SecretKeyError) as err:
        secret_key.resolve_secret_key({"PYPSAGUI_DEV": "1"})
    assert str(path) in str(err.value) and "it is not text" in str(err.value)


def test_a_key_file_that_cannot_be_created_is_refused(app_data, monkeypatch):
    def denied(*_a):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(secret_key.os, "link", denied)
    env = {"PYPSAGUI_DEV": "1"}
    with pytest.raises(secret_key.SecretKeyError) as err:
        secret_key.resolve_secret_key(env)
    assert str(_key_file(app_data)) in str(err.value)
    assert "Set SECRET_KEY" in str(err.value)
    assert "SECRET_KEY" not in env
    assert list(app_data.iterdir()) == []  # the temporary file is gone


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_key_file_open_to_others_is_tightened_before_use(app_data):
    app_data.mkdir(parents=True)
    path = _key_file(app_data)
    path.write_text("an-existing-per-install-key-0123456789")
    os.chmod(path, 0o644)
    env = {"PYPSAGUI_LOCAL_MODE": "1"}
    secret_key.resolve_secret_key(env)
    assert env["SECRET_KEY"] == "an-existing-per-install-key-0123456789"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_key_is_never_logged(app_data, caplog):
    caplog.set_level(logging.DEBUG)
    env = {"PYPSAGUI_DEV": "1"}
    secret_key.resolve_secret_key(env)
    secret_key.resolve_secret_key(dict(env, SECRET_KEY="change-me"))
    assert env["SECRET_KEY"] not in caplog.text
    assert str(_key_file(app_data)) in caplog.text  # where, never what
    assert "tightened" not in caplog.text  # its own 0600 file is left alone


# ── boot ─────────────────────────────────────────────────────────────────────


def test_bootstrap_resolves_the_key_before_settings_are_read(
    app_data, tmp_path, monkeypatch
):
    from services import app_secrets

    monkeypatch.delenv("SECRET_KEY", raising=False)
    for flag in _FLAGS:
        monkeypatch.delenv(flag, raising=False)
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("")
    with pytest.raises(secret_key.SecretKeyError):
        app_secrets.bootstrap_environment(backend_env=empty_env)
    monkeypatch.setenv("PYPSAGUI_DEV", "1")
    app_secrets.bootstrap_environment(backend_env=empty_env)
    assert os.environ["SECRET_KEY"] == _key_file(app_data).read_text().strip()


def _import_main(env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", "import main"],
        cwd=_BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )


def test_the_app_refuses_to_boot_without_a_key_or_a_flag(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", *_FLAGS)}
    env["PYPSAGUI_APP_DATA_DIR"] = str(tmp_path / "appdata")
    env["DATABASE_URL"] = f"sqlite+pysqlite:///{(tmp_path / 'boot.db').as_posix()}"
    proc = _import_main(env)
    assert proc.returncode != 0
    assert "SECRET_KEY" in proc.stderr


@pytest.mark.parametrize(
    "tool",
    ["bootstrap_super_admin", "bootstrap_local", "import_legacy", "reconcile_storage"],
)
def test_a_tool_honours_the_flag_like_the_server(tool, tmp_path):
    """Review finding: the tools read settings too, so they bootstrap first."""
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", *_FLAGS)}
    env["PYPSAGUI_APP_DATA_DIR"] = str(tmp_path / "appdata")
    program = (
        f"import runpy, sys; sys.argv = ['{tool}', '--help']\n"
        f"runpy.run_path('tools/{tool}.py', run_name='not_main')\n"
        "from settings import get_settings; get_settings()\n"
    )
    run = lambda e: subprocess.run(  # noqa: E731
        [sys.executable, "-c", program],
        cwd=_BACKEND,
        env=e,
        capture_output=True,
        text=True,
        timeout=240,
    )
    refused = run(env)
    assert refused.returncode != 0 and "SECRET_KEY" in refused.stderr
    served = run(dict(env, PYPSAGUI_DEV="1"))
    assert served.returncode == 0, served.stderr[-800:]
