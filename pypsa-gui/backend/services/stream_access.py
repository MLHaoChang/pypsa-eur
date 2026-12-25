# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Whether the reader of an open stream may still read it.

A route checks access once, when it answers. A stream stays open for as long as
a solve runs, so it asks again here, every `CHECK_SECONDS`, and before it sends
anything after that. Each check opens and closes its own database session: no
connection is held between two checks.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import local_mode
from db import session as db_session_module
from db.models import Project, User
from db.models import Session as SessionRow
from services import project_acl
from services.auth_service import session_is_live

logger = logging.getLogger(__name__)

CHECK_SECONDS = 2.0
RETRY_SECONDS = 1.0
#: A check that takes longer than this counts as failed.
TIMEOUT_SECONDS = 5.0

# Threads of their own, so checks never use up the workers the routes share.
_checks = ThreadPoolExecutor(max_workers=8, thread_name_prefix="stream-access")


@dataclass(frozen=True)
class Reader:
    """Who opened the stream, as plain ids: no ORM row outlives its session."""

    user_id: uuid.UUID | None
    session_id: uuid.UUID | None
    #: The one mode without sign-in sessions. Elsewhere a missing session id
    #: means no access.
    local: bool


def reader_of(session: SessionRow | None, user: User | None) -> Reader:
    return Reader(
        user_id=user.id if user is not None else None,
        session_id=session.id if session is not None else None,
        local=local_mode.is_local_mode(),
    )


def may_read_project(project_uuid: str | uuid.UUID | None) -> Callable[..., bool]:
    """The project part of a check. None is an unsaved draft: it has no
    project to ask about, so the sign-in alone decides."""

    def may_read(db, user) -> bool:
        if project_uuid is None:
            return True
        project = db.get(Project, uuid.UUID(str(project_uuid)))
        return project is not None and project_acl.can_access_project(db, user, project)

    return may_read


def access_holds(reader: Reader, may_read: Callable[..., bool]) -> bool:
    """Read now: the sign-in is live, the account active, and `may_read` holds."""
    with db_session_module.SessionLocal() as db:
        if not reader.local:
            if reader.session_id is None:
                return False
            session = db.get(SessionRow, reader.session_id)
            if session is None or not session_is_live(session):
                return False
            if session.user_id != reader.user_id:
                return False
        user = db.get(User, reader.user_id) if reader.user_id is not None else None
        if user is None or user.status != "active":
            return False
        return may_read(db, user)


class AccessGate:
    """
    Await `holds()` before every frame of a stream.

    It reads the database at most every `CHECK_SECONDS`, counted from the end
    of the last check, and per `key` when a stream carries more than one
    project. A check that fails is tried once more after `RETRY_SECONDS`; the
    stream sends nothing meanwhile. If that fails too the answer is no from
    then on: a check that hangs keeps its thread, so no third one is started.
    """

    def __init__(self, reader: Reader) -> None:
        self._reader = reader
        self._checked: dict[object, float] = {}
        self._failed = False

    async def holds(self, may_read: Callable[..., bool], key: object = None) -> bool:
        if self._failed:
            return False
        checked = self._checked.get(key)
        if checked is not None and time.monotonic() - checked < CHECK_SECONDS:
            return True
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(RETRY_SECONDS)
            try:
                answer = await asyncio.wait_for(
                    asyncio.wrap_future(
                        _checks.submit(access_holds, self._reader, may_read)
                    ),
                    TIMEOUT_SECONDS,
                )
            except Exception:  # noqa: BLE001 - a check that cannot answer is not a yes
                logger.warning("a stream's access check failed", exc_info=True)
                continue
            if answer:
                self._checked[key] = time.monotonic()
            return answer
        self._failed = True
        return False
