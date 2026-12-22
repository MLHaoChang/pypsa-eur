"""The one-server lock of a Postgres database (owner decision ONE-PROCESS-1).

An advisory lock held by one open transaction on a connection of its own. The
server drops it when that connection ends, so a crashed process frees it at
once. A transaction lock, not a session lock: behind a transaction-pooling
PgBouncer a session lock would stay on the pooled connection after a crash.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from services import app_workers

logger = logging.getLogger(__name__)

# A stack often starts its database and this server together.
UNREACHABLE_WAIT_S = 60.0
RETRY_S = 2.0
CHECK_S = 15.0
# A network path can go silent without an error, so no step waits longer.
ANSWER_S = 15.0
# After a broken connection the database may still count our old one as alive,
# for up to the keepalive time set in `_try_lock`. Only a lock still taken after
# that belongs to another server.
OWN_GHOST_S = 75.0

# Advisory locks are per database, so the schema is part of the key.
_LOCK = text(
    "SELECT pg_try_advisory_xact_lock("
    "hashtextextended('pypsa-studio-server:' || coalesce(current_schema(), ''), 0))"
)
# A time limit on idle or long transactions would end this one. Read from
# `pg_settings` because `transaction_timeout` exists only from Postgres 17.
_KEEP_OPEN = text(
    "SELECT set_config(name, '0', true) FROM pg_settings WHERE name IN "
    "('idle_in_transaction_session_timeout', 'transaction_timeout')"
)
# Notice a holder whose machine vanished after about a minute, not two hours.
_KEEPALIVE = text(
    "SELECT set_config('tcp_keepalives_idle', '30', true), "
    "set_config('tcp_keepalives_interval', '10', true), "
    "set_config('tcp_keepalives_count', '3', true)"
)


# The same on our side of the connection.
_CONNECT = {
    "connect_timeout": 5,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 30_000,
}


def _close(connection: Connection) -> None:
    try:
        connection.invalidate()
        connection.close()
    except SQLAlchemyError:
        pass


class PostgresLock:
    """Holds the lock and takes it again when the connection breaks."""

    def __init__(self, url: URL) -> None:
        self._engine = create_engine(url, poolclass=NullPool, connect_args=_CONNECT)
        self._connection: Connection | None = None
        self._stop = threading.Event()
        self.store = (
            f"the Postgres database {url.database} on {url.host or 'this machine'}"
        )

    def _ask(self, step: Callable[[], Connection | None]) -> Connection | None:
        """Run ``step`` for at most ``ANSWER_S``; TimeoutError after that.

        A step that never answers keeps its thread. The connection stays that
        thread's: it closes it when the step ends, never while it is in use.
        """
        settle, done = threading.Lock(), threading.Event()
        state: dict = {"late": False, "result": None, "error": None}

        def _run() -> None:
            result, error = None, None
            try:
                result = step()
            except SQLAlchemyError as exc:
                error = exc
            with settle:
                state.update(result=result, error=error)
                late = state["late"]
                done.set()
            if late and result is not None:
                _close(result)

        threading.Thread(
            target=_run, name="postgres-store-lock-step", daemon=True
        ).start()
        done.wait(ANSWER_S)
        with settle:
            if not done.is_set():
                state["late"] = True
                raise TimeoutError
        if state["error"] is not None:
            raise state["error"]
        return state["result"]

    def _try_lock(self) -> Connection | None:
        """A connection that holds the lock, or None when it is taken."""
        connection = self._engine.connect()
        try:
            connection.execute(_KEEP_OPEN)
            connection.execute(_KEEPALIVE)
            if connection.execute(_LOCK).scalar():
                return connection  # its transaction stays open
        except BaseException:
            connection.close()
            raise
        connection.close()
        return None

    def acquire(self) -> None:
        started = time.monotonic()
        busy_since: float | None = None
        while True:
            try:
                self._connection = self._ask(self._try_lock)
                if self._connection is not None:
                    break
            except (SQLAlchemyError, TimeoutError) as exc:
                waited = time.monotonic() - started
                if waited >= UNREACHABLE_WAIT_S:
                    raise app_workers.StoreRefused(
                        f"Cannot reach {self.store} ({type(exc).__name__}) after "
                        f"{waited:.0f} s. Check that it runs, and the user, password and "
                        "database name in DATABASE_URL. Then start this server again."
                    ) from exc
                logger.warning(
                    "%s is not reachable (%s); trying again for up to %.0f s",
                    self.store,
                    type(exc).__name__,
                    UNREACHABLE_WAIT_S - waited,
                )
                time.sleep(RETRY_S)
                continue
            now = time.monotonic()
            busy_since = now if busy_since is None else busy_since
            if now - busy_since >= app_workers.BUSY_WAIT_S:
                raise app_workers.in_use(self.store)
            time.sleep(0.2)
        threading.Thread(
            target=self._watch, name="postgres-store-lock", daemon=True
        ).start()

    def _still_held(self) -> bool:
        connection = self._connection

        def _check() -> Connection:
            try:
                connection.execute(text("SELECT 1"))
            except SQLAlchemyError:
                _close(connection)
                raise
            return connection

        try:
            self._ask(_check)
            return True
        except (SQLAlchemyError, TimeoutError):
            self._connection = None  # closed by its step
            return False

    def _watch(self) -> None:
        lost_at: float | None = None
        while not self._stop.wait(CHECK_S):
            if lost_at is None:
                if self._still_held():
                    continue
                lost_at = time.monotonic()
                logger.error("lost the server lock on %s; taking it again", self.store)
            try:
                self._connection = self._ask(self._try_lock)
            except (SQLAlchemyError, TimeoutError) as exc:
                logger.error(
                    "%s is not reachable (%s); no server lock until it is",
                    self.store,
                    type(exc).__name__,
                )
                continue
            if self._connection is not None:
                lost_at = None
                logger.warning("holding the server lock on %s again", self.store)
            elif time.monotonic() - lost_at >= OWN_GHOST_S:
                logger.critical(
                    "Two servers are running on %s: another one took its lock while this one "
                    "was disconnected. Save your work and stop this server (process %d).",
                    self.store,
                    os.getpid(),
                )
            else:
                logger.error(
                    "the server lock on %s is still taken, by this server's old "
                    "connection or by another server; trying again",
                    self.store,
                )

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        connection, self._connection = self._connection, None
        if connection is not None:
            _close(connection)
        self._engine.dispose()


def hold(url: URL) -> PostgresLock:
    lock = PostgresLock(url)
    try:
        lock.acquire()
    except BaseException:
        lock.__exit__()
        raise
    return lock
