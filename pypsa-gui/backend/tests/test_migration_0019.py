"""Migration 0019 (LG-21 PR-0): the research and ENTSO-E egress channels.

GK B's shared shape: `live_fetch_audit.channel`, two org switches and two
deployment switches, with no behaviour change. Runs on SQLite only; Postgres
is the named SCU 05 CI gap.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import sessionmaker

from db.models import LiveFetchAudit, LiveFetchSettings, Organization
from services.library import live_fetch_ledger as ledger

PRE = "0018_live_fetch_budget"
HEAD = "0019_egress_channels"
_TRIGGERS = {"live_fetch_audit_no_update", "live_fetch_audit_no_delete"}


def _cfg(path):
    import local_bootstrap

    url = f"sqlite+pysqlite:///{path.as_posix()}"
    return local_bootstrap._alembic_config(url), url


@pytest.fixture
def seeded(tmp_path):
    """A database at 0018 holding one org, the settings row and one audit row."""
    from alembic import command

    cfg, url = _cfg(tmp_path / "m.db")
    command.upgrade(cfg, PRE)
    engine = create_engine(url)
    org = uuid.uuid4().hex
    now = datetime.now(UTC).isoformat(sep=" ")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, created_at, live_fetch_enabled)"
                " VALUES (:id, 'o', :now, 1)"
            ),
            {"id": org, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO live_fetch_settings (id, suspended, updated_at)"
                " VALUES (1, 1, :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO live_fetch_audit (id, attempt_id, created_at, hop,"
                " egress_mode, decision) VALUES (:id, :a, :now, 0, 'direct', 'attempt')"
            ),
            {"id": uuid.uuid4().hex, "a": uuid.uuid4().hex, "now": now},
        )
    yield cfg, engine
    engine.dispose()


def _one(engine, sql):
    with engine.connect() as conn:
        return conn.execute(text(sql)).mappings().one()


def _triggers(engine):
    with engine.connect() as conn:
        return {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }


def _columns(engine, table):
    return {c["name"] for c in inspect(engine).get_columns(table)}


def test_upgrade_backfills_existing_rows(seeded):
    from alembic import command

    cfg, engine = seeded
    before_audit = _one(engine, "SELECT * FROM live_fetch_audit")
    command.upgrade(cfg, HEAD)
    engine.dispose()

    org = _one(engine, "SELECT * FROM organizations")
    assert org["research_fetch_enabled"] == 0
    assert org["market_prices_fetch_enabled"] == 1  # GK B: ENTSO-E stays on
    assert org["live_fetch_enabled"] == 1
    settings = _one(engine, "SELECT * FROM live_fetch_settings")
    assert settings["research_suspended"] == 0
    assert settings["market_prices_suspended"] == 0
    assert settings["suspended"] == 1
    audit = _one(engine, "SELECT * FROM live_fetch_audit")
    assert audit["channel"] == "live_lookup"
    assert {k: v for k, v in audit.items() if k != "channel"} == dict(before_audit)


def test_upgrade_keeps_the_append_only_triggers(seeded):
    from alembic import command

    cfg, engine = seeded
    assert _TRIGGERS <= _triggers(engine)
    command.upgrade(cfg, HEAD)
    engine.dispose()
    assert _TRIGGERS <= _triggers(engine)
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("UPDATE live_fetch_audit SET channel = 'research'"))
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM live_fetch_audit"))


def test_downgrade_drops_the_columns_and_keeps_rows_and_triggers(seeded):
    from alembic import command

    cfg, engine = seeded
    command.upgrade(cfg, HEAD)
    command.downgrade(cfg, PRE)
    engine.dispose()
    assert "channel" not in _columns(engine, "live_fetch_audit")
    assert not {"research_fetch_enabled", "market_prices_fetch_enabled"} & _columns(
        engine, "organizations"
    )
    assert not {"research_suspended", "market_prices_suspended"} & _columns(
        engine, "live_fetch_settings"
    )
    assert _TRIGGERS <= _triggers(engine)
    assert _one(engine, "SELECT count(*) AS n FROM live_fetch_audit")["n"] == 1
    assert (
        _one(engine, "SELECT live_fetch_enabled FROM organizations")[
            "live_fetch_enabled"
        ]
        == 1
    )


def test_model_defaults_for_new_rows(tmp_path):
    """A row created after 0019 reads the same defaults as a backfilled one."""
    from alembic import command

    cfg, url = _cfg(tmp_path / "n.db")
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    sessions = sessionmaker(bind=engine)
    now = datetime.now(UTC)
    with sessions() as db:
        db.add(Organization(id=uuid.uuid4(), name="n", created_at=now))
        db.add(LiveFetchSettings(id=1, updated_at=now))
        db.commit()
        org = db.query(Organization).one()
        assert org.research_fetch_enabled is False
        assert org.market_prices_fetch_enabled is True
        assert org.live_fetch_enabled is False
        s = db.get(LiveFetchSettings, 1)
        assert (s.suspended, s.research_suspended, s.market_prices_suspended) == (
            False,
            False,
            False,
        )
    with engine.begin() as conn:  # the server defaults, not only the ORM's
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, created_at)"
                " VALUES (:id, 'raw', :now)"
            ),
            {"id": uuid.uuid4().hex, "now": now.isoformat(sep=" ")},
        )
    raw = _one(engine, "SELECT * FROM organizations WHERE name = 'raw'")
    assert (raw["research_fetch_enabled"], raw["market_prices_fetch_enabled"]) == (0, 1)
    engine.dispose()


@pytest.fixture
def head_sessions(tmp_path):
    from alembic import command

    cfg, url = _cfg(tmp_path / "h.db")
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    yield sessionmaker(bind=engine)
    engine.dispose()


_CTX = ledger.Context(None, None, None, "chat-1", "turn-1", "call-1")
_KEY = b"k" * 32


def test_ledger_writes_live_lookup_by_default(head_sessions):
    ledger.record(_CTX, "attempt", _KEY, sessions=head_sessions)
    with head_sessions() as db:
        assert [r.channel for r in db.query(LiveFetchAudit)] == ["live_lookup"]


@pytest.mark.parametrize("channel", ["live_lookup", "research", "entsoe"])
def test_ledger_writes_each_channel(head_sessions, channel):
    ledger.record(_CTX, "refused", _KEY, sessions=head_sessions, channel=channel)
    with head_sessions() as db:
        assert [r.channel for r in db.query(LiveFetchAudit)] == [channel]


@pytest.mark.parametrize("channel", ["", "Research", "web", "live-lookup", None])
def test_ledger_refuses_an_unknown_channel_and_writes_nothing(head_sessions, channel):
    with pytest.raises(ValueError):
        ledger.record(_CTX, "attempt", _KEY, sessions=head_sessions, channel=channel)
    with head_sessions() as db:
        assert db.query(LiveFetchAudit).count() == 0


def test_channels_are_the_closed_set():
    assert ledger.CHANNELS == ("live_lookup", "research", "entsoe")


def test_research_default_is_off_until_the_owner_answers():
    """The one place the research default lives (models + 0019 read it)."""
    from db import models

    assert models.RESEARCH_FETCH_DEFAULT is False
