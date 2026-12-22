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


class PostgresLock:
    """Holds the lock and takes it again when the connection breaks."""

    def __init__(self, url: URL) -> None:
        self._engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
        self._connection: Connection | None = None
        self._stop = threading.Event()
        self.store = f"the Postgres database {url.database} on {url.host or 'this machine'}"

    def _try_lock(self) -> bool:
        """True when this process now holds the lock; raises when unreachable."""
        connection = self._engine.connect()
        try:
            connection.execute(_KEEP_OPEN)
            connection.execute(_KEEPALIVE)
            if connection.execute(_LOCK).scalar():
                self._connection = connection  # its transaction stays open
                return True
        except BaseException:
            connection.close()
            raise
        connection.close()
        return False

    def acquire(self) -> None:
        started = time.monotonic()
        busy_since: float | None = None
        while True:
            try:
                if self._try_lock():
                    break
            except SQLAlchemyError as exc:
                waited = time.monotonic() - started
                if waited >= UNREACHABLE_WAIT_S:
                    raise app_workers.StoreRefused(
                        f"Cannot reach {self.store} ({type(exc).__name__}) after "
                        f"{waited:.0f} s. Start the database, then start this server again."
                    ) from exc
                logger.warning("%s is not reachable (%s); trying again for up to %.0f s",
                               self.store, type(exc).__name__, UNREACHABLE_WAIT_S - waited)
                time.sleep(RETRY_S)
                continue
            now = time.monotonic()
            busy_since = now if busy_since is None else busy_since
            if now - busy_since >= app_workers.BUSY_WAIT_S:
                raise app_workers.in_use(self.store)
            time.sleep(0.2)
        threading.Thread(target=self._watch, name="postgres-store-lock", daemon=True).start()

    def _alive(self) -> bool:
        try:
            self._connection.execute(text("SELECT 1"))
            return True
        except SQLAlchemyError:
            return False

    def _watch(self) -> None:
        lost_at: float | None = None
        while not self._stop.wait(CHECK_S):
            if lost_at is None:
                if self._alive():
                    continue
                lost_at = time.monotonic()
                logger.error("lost the server lock on %s; taking it again", self.store)
                self._drop()
            try:
                if self._try_lock():
                    lost_at = None
                    logger.warning("holding the server lock on %s again", self.store)
                    continue
            except SQLAlchemyError as exc:
                logger.error("%s is not reachable (%s); no server lock until it is",
                             self.store, type(exc).__name__)
                continue
            if time.monotonic() - lost_at >= OWN_GHOST_S:
                logger.critical(
                    "Two servers are running on %s: another one took its lock while this one "
                    "was disconnected. Save your work and stop this server (process %d).",
                    self.store, os.getpid())
            else:
                logger.error("the server lock on %s is still taken, by this server's old "
                             "connection or by another server; trying again", self.store)

    def _drop(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.invalidate()
                connection.close()
            except SQLAlchemyError:
                pass

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._drop()
        self._engine.dispose()


def hold(url: URL) -> PostgresLock:
    lock = PostgresLock(url)
    try:
        lock.acquire()
    except BaseException:
        lock.__exit__()
        raise
    return lock
