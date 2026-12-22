"""One server process per project store, and how many workers serve this app.

``hold_project_store`` runs before anything else at startup (owner decision
ONE-PROCESS-1): networks, results and the solve queue live in process memory,
so a second process on the same database or projects folder refuses to start.
The rest of this module is the older per-feature gate (live-voice 09).

Durable conversations and their voice bridge support ONE authoritative
worker: ownership is pinned per process, and nothing coordinates pins across
processes yet. ``detected()`` reads the count from, in order:

1. a declaration by the launcher that starts the server in-process (the
   desktop launcher pins ``uvicorn.Config(workers=1)`` and declares it, so a
   stray ``WEB_CONCURRENCY`` cannot count);
2. uvicorn's ``--reload`` (or ``UVICORN_RELOAD``), which serves with one
   process and ignores any worker count;
3. ``--workers N`` / ``--workers=N`` (uvicorn, gunicorn) or ``-w N``
   (gunicorn) on the command line, which spawned workers inherit;
4. ``UVICORN_WORKERS``, which uvicorn ranks above the next one;
5. ``WEB_CONCURRENCY``, which uvicorn reads when ``--workers`` is absent;
6. otherwise one, uvicorn's documented default when neither is given.

An unreadable value is ignored and the next source decides. That reading
cannot see every launcher (a gunicorn ``-c`` config file, ``GUNICORN_CMD_ARGS``,
``uvicorn.run(workers=N)`` in code), so it is only an early, clearer refusal.
The gate itself fails closed: ``hold_store_lock`` takes a non-blocking
exclusive lock on each durable store this process serves and keeps it for the
process lifetime, so a second worker on the same store is refused
(``source: lock``) however it was started. A dead worker's lock is released
by the OS, which is what lets a restarted worker take over.
"""
from __future__ import annotations

import errno
import logging
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from fastapi import HTTPException

logger = logging.getLogger(__name__)

_DECLARED: tuple[int, str] | None = None
# Every lock this process holds, by the resolved path of its lock file. A second
# open of a file this process already locked would conflict with itself.
_HELD: dict[str, object] = {}
_HELD_LOCK = threading.Lock()
_STARTUP_LOCK = threading.Lock()
_TAKE_LOCK = threading.Lock()
LOCK_NAME = '.worker.lock'
PROJECTS_LOCK_NAME = '.studio-server.lock'
DATABASE_LOCK_SUFFIX = '.studio-server.lock'
# How long a start waits for a lock another process holds: a server that is
# still stopping, or an OS that is slow to release a dead process's lock.
BUSY_WAIT_S = 5.0
# How long a start waits for the projects folder to answer at all. macOS blocks
# the first read until the user answers its consent dialog.
FOLDER_WAIT_S = 5.0
# How often to look again at a folder macOS refused; the user can allow it later.
FOLDER_RETRY_S = 30.0
_BUSY_ERRNOS = frozenset({errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK})


def declare(workers: int, *, source: str) -> None:
    """Record the worker count a launcher configured itself."""
    global _DECLARED
    _DECLARED = (int(workers), source)


def _positive(value: str | None) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None


def _from_argv(argv: list[str]) -> int | None:
    if not argv:
        return None
    first = Path(argv[0])
    program = first.name
    if program == '__main__.py':  # `python -m uvicorn` / `python -m gunicorn`
        program = first.parent.name
    gunicorn = program.startswith('gunicorn')
    if not (gunicorn or program.startswith('uvicorn') or 'uvicorn' in argv[1:3]):
        return None
    for index, arg in enumerate(argv):
        if arg.startswith('--workers='):
            return _positive(arg.split('=', 1)[1])
        if arg == '--workers' or (gunicorn and arg == '-w'):
            return _positive(argv[index + 1] if index + 1 < len(argv) else None)
    return None


def _uvicorn_reloads(argv: list[str]) -> bool:
    """Uvicorn serves with one process under ``--reload``, whatever the count.
    gunicorn's own ``--reload`` keeps its workers."""
    if any(Path(arg).name.startswith('gunicorn') or Path(arg).parent.name == 'gunicorn'
           for arg in argv[:1]):
        return False
    return '--reload' in argv or os.environ.get('UVICORN_RELOAD', '').lower() in (
        '1', 'true', 't', 'yes', 'y', 'on')


def detected() -> tuple[int, str]:
    """The worker count and which source said so."""
    if _DECLARED is not None:
        return _DECLARED
    if _uvicorn_reloads(list(sys.argv)):
        return 1, 'reload'
    from_argv = _from_argv(list(sys.argv))
    if from_argv is not None:
        return from_argv, 'argv'
    for name in ('UVICORN_WORKERS', 'WEB_CONCURRENCY'):
        from_env = _positive(os.environ.get(name))
        if from_env is not None:
            return from_env, name
    return 1, 'default'


def _refuse(workers: int | None, source: str) -> None:
    raise HTTPException(status_code=503, detail={
        'error_kind': 'multi_worker_unsupported',
        'message': (
            'Durable conversations need a single application worker; '
            'run the server with one worker.'
        ),
        'workers': workers,
        'source': source,
    })


def require_single_worker() -> None:
    """Refuse durable-conversation controls when more than one worker runs."""
    workers, source = detected()
    if workers > 1:
        _refuse(workers, source)


def hold_store_lock(directory: str | os.PathLike) -> None:
    """Own ``directory``'s worker lock for this process's lifetime, or refuse.

    Non-blocking: when another live process holds it, this one is a second
    worker on the same store and gets 503 ``multi_worker_unsupported``.
    """
    from harness import durable

    directory = os.path.realpath(directory)
    path = os.path.join(directory, LOCK_NAME)
    with _HELD_LOCK:
        if path in _HELD:
            return
        os.makedirs(directory, exist_ok=True)
        holder = durable.file_lock(
            path, timeout=0,
            busy='another application worker serves this store',
        )
        try:
            holder.__enter__()
        except TimeoutError:
            _refuse(None, 'lock')
        _HELD[path] = holder  # never exited: released when the process ends


class StoreRefused(RuntimeError):
    """This process must not serve the store. The text is for the operator."""


def startup_refusal() -> str | None:
    """Why the last start was refused; the desktop splash shows it."""
    return _REFUSAL


_REFUSAL: str | None = None
_PID_WIDTH = 12
_WHAT_TO_DO = (
    'Only one server can use a project store at a time. Stop the other server or '
    'close the PyPSA Studio desktop app, then start this one again.'
)


def in_use(store: str, pid: int | None = None) -> StoreRefused:
    who = f' (process {pid})' if pid else ''
    return StoreRefused(
        f'Another PyPSA Studio server{who} is already using {store}. {_WHAT_TO_DO}')


def _holder_pid(path: str) -> int | None:
    """The process number in a lock file. For the message only: it can be missing
    or belong to another container."""
    try:
        with open(path, 'rb', buffering=0) as stream:
            stream.seek(1)
            return _positive(stream.read(_PID_WIDTH).decode('ascii'))
    except (OSError, ValueError):
        return None


def _write_pid(path: str) -> None:
    """Behind byte 0 and without truncating: Windows locks that byte, and
    `file_lock` cannot open a file there whose first byte is locked but missing."""
    try:
        with open(path, 'r+b', buffering=0) as stream:
            stream.seek(1)
            stream.write(str(os.getpid()).ljust(_PID_WIDTH).encode('ascii'))
    except OSError:  # the lock itself is what counts
        pass


def _take_file(path: str, store: str) -> bool:
    """Hold the lock file at ``path`` until this process ends, or raise
    ``StoreRefused``. False when this process already holds it."""
    from harness import durable

    path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    with _TAKE_LOCK:
        if path in _HELD:
            return False
        holder = durable.file_lock(path, timeout=BUSY_WAIT_S, busy='store in use')
        try:
            holder.__enter__()
        except TimeoutError as busy:
            # `file_lock` reports every failed attempt as busy; the last OS error,
            # kept as the context, says whether a lock was refused or impossible.
            cause = busy.__context__
            if isinstance(cause, OSError) and cause.errno not in _BUSY_ERRNOS:
                raise StoreRefused(
                    f'Cannot lock {store}: {cause.strerror or cause}. The disk must support '
                    'file locks, so that two servers never use one store. Move the store to '
                    'a disk that does.') from cause
            raise in_use(store, _holder_pid(path)) from None
        except durable.LockPathError as exc:
            raise StoreRefused(f'Cannot lock {store}: {path} is a link to another place.') from exc
        except PermissionError as exc:
            raise StoreRefused(
                f'Cannot open the lock file {path}: {exc.strerror or exc}. It probably belongs '
                'to another user who ran the server before. Make sure that no server is '
                'running on this store, then delete that file and start again.') from exc
        except OSError as exc:
            raise StoreRefused(
                f'Cannot create the lock file {path}: {exc.strerror or exc}.') from exc
        _HELD[path] = holder
        _write_pid(path)
    return True


def _release(path: str) -> None:
    holder = _HELD.pop(path, None)
    if holder is not None:
        holder.__exit__(None, None, None)


def sqlite_file(url) -> str | None:
    """The resolved path of a SQLite database file; None when it is in memory."""
    name = url.database or ''
    if not name or name == ':memory:' or url.query.get('mode') == 'memory':
        return None
    if name.startswith('file:'):
        parts = urlsplit(name)
        name = unquote(parts.path)
        if not name or name == ':memory:' or parse_qs(parts.query).get('mode') == ['memory']:
            return None
        if os.name == 'nt' and name[:1] == '/' and name[2:3] == ':':
            name = name[1:]
    return os.path.realpath(name)


def _hold_database(database_url: str) -> str | None:
    """Lock the database the solve queue lives in. Returns the lock taken now."""
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    backend = url.get_backend_name()
    if backend == 'postgresql':
        from services import postgres_store_lock

        key = f'postgresql:{url.render_as_string(hide_password=True)}'
        if key in _HELD:
            return None
        _HELD[key] = postgres_store_lock.hold(url)
        return key
    if backend != 'sqlite':
        logger.warning('no server lock for a %s database: start only one server', backend)
        return None
    database = sqlite_file(url)
    if database is None:
        return None
    folder, name = os.path.split(database)
    path = os.path.join(folder, f'.{name}{DATABASE_LOCK_SUFFIX}')
    store = f'the database {database}'
    try:
        os.makedirs(folder, exist_ok=True)  # a first run has no app-data folder yet
    except OSError as exc:
        raise StoreRefused(f'Cannot create the folder {folder}: {exc.strerror or exc}.') from exc
    return path if _take_file(path, store) else None


def _hold_projects_root(root: str | os.PathLike) -> None:
    """Lock the projects folder, without waiting forever for it to answer.

    A folder that does not answer (the macOS consent dialog) does not stop the
    start, nor does one macOS refuses: `fs_permission` tells the user how to allow
    it, so the server must run. The thread takes the lock once access is granted.
    """
    reachable, done = threading.Event(), threading.Event()
    settle = threading.Lock()
    state: dict = {'late': False, 'error': None}
    store = f'the projects folder {root}'

    def _open_folder() -> None:
        while True:
            try:
                os.makedirs(root, exist_ok=True)
                with os.scandir(root) as entries:
                    next(entries, None)
                return
            except PermissionError:
                if sys.platform != 'darwin':
                    raise
            with settle:
                state['late'] = True
                first = not done.is_set()
                done.set()
                reachable.set()
            if first:
                logger.warning('macOS refused access to %s; its server lock is taken once '
                               'access is allowed', store)
            time.sleep(FOLDER_RETRY_S)

    def _take() -> None:
        error: StoreRefused | None = None
        try:
            _open_folder()
            reachable.set()
            _take_file(os.path.join(os.path.realpath(root), PROJECTS_LOCK_NAME), store)
        except StoreRefused as refused:
            error = refused
        except OSError as exc:
            error = StoreRefused(f'Cannot use {store}: {exc.strerror or exc}.')
        except Exception as exc:  # noqa: BLE001 - must reach the waiting start, not die here
            error = StoreRefused(f'Cannot lock {store}: {type(exc).__name__}.')
        with settle:
            late = state['late']
            if not late:
                state['error'] = error
            done.set()
            reachable.set()
        if late and error is not None:
            logger.critical('Two servers may be running on one store. %s Save your work '
                            'and stop this server (process %d).', error, os.getpid())
        elif late:
            logger.info('%s answered; its server lock is taken', store)

    threading.Thread(target=_take, name='projects-root-lock', daemon=True).start()
    if reachable.wait(FOLDER_WAIT_S):
        done.wait(BUSY_WAIT_S + FOLDER_WAIT_S)
    with settle:
        if done.is_set():
            if state['error'] is not None:
                raise state['error']
            return
        state['late'] = True
    logger.warning('%s did not answer within %.0f s; starting without its server lock, '
                   'which is taken once it answers', store, FOLDER_WAIT_S)


def hold_project_store(database_url: str, projects_root: str | os.PathLike) -> None:
    """Make this process the only server on its database and projects folder.

    Call before anything else at startup. Raises ``StoreRefused`` when another
    live process serves either one, or more than one worker was asked for. The
    locks last until the process ends, and the OS releases them if it dies.
    """
    global _REFUSAL
    with _STARTUP_LOCK:
        _REFUSAL = None
        try:
            workers, source = detected()
            if workers > 1:
                raise StoreRefused(
                    f'{workers} worker processes were requested ({source}), but PyPSA Studio '
                    'runs as one process: projects and the solve queue live in its memory. '
                    'Start it with one worker (no --workers option, WEB_CONCURRENCY unset).')
            taken = _hold_database(database_url)
            try:
                _hold_projects_root(projects_root)
            except StoreRefused:
                if taken is not None:
                    _release(taken)
                raise
        except StoreRefused as refused:
            _REFUSAL = str(refused)
            raise


def _reset_for_tests() -> None:
    global _DECLARED, _REFUSAL
    _DECLARED = _REFUSAL = None
    with _HELD_LOCK:
        for holder in _HELD.values():
            holder.__exit__(None, None, None)
        _HELD.clear()
