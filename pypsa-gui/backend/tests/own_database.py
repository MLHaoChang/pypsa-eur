"""`db_engine` on a database file of the test's own, for tests that patch `SessionLocal`.

conftest's `db_engine` is by default ONE in-memory SQLite connection shared by
all threads. A worker thread left over from an earlier test opens
`db.session.SessionLocal` at call time, so it lands on that connection, and its
rollback takes this test's uncommitted rows with it. With a file every session
has its own connection (see `make_auth_db` in `tests/conftest.py`).

Import the fixture into the test module; it takes the place of conftest's.
"""

from __future__ import annotations

import os

import pytest

_URL = "PYPSA_GUI_TEST_DATABASE_URL"


@pytest.fixture
def db_engine(request, tmp_path, monkeypatch):
    # A database named from outside (for example Postgres) still wins.
    monkeypatch.setenv(
        _URL, os.environ.get(_URL, f"sqlite+pysqlite:///{tmp_path / 'own.db'}")
    )
    return request.getfixturevalue("db_engine")  # conftest's, which reads the variable
