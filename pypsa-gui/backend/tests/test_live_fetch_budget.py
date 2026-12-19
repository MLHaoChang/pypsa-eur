"""SCU 05 L4 PR4b2: the §10 budgets and rate limits, and the append-only guard.

Security plan §10 and §11 rows T-BUD-01..07
(`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`); security
review of #2901, finding (4). No real network: the fetches run against the
PR4b1 TLS fixture server through the stub resolver and the dial seam.

The shared test database keeps every usage row, so each test makes its own
org, and the host-rate tests use host keys nobody else uses.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, delete, select, text, update
from sqlalchemy.orm import sessionmaker

from db.models import LiveFetchAudit, LiveFetchOrgBudget, LiveFetchUsage, Organization
from services.library import live_fetch_budget as budgets
from services.library import live_fetch_ledger as ledger
from services.library.live_fetch_budget import WINDOW
from services.library.live_fetch_policy import Refused
from tests import _live_fetch_fixture as _fx
from tests._live_fetch_fixture import (
    AUDIT_KEY,
    PERMISSIVE_BUDGET,
    page_target,
    redirect,
    response,
)
from tests.test_live_fetch_policy import REG, TSO

pki, server, net, live = _fx.pki, _fx.server, _fx.net, _fx.live

PAGE = ("fixture-regulator", "grid-tariff", {"year": 2026, "grid": "lv"})
MB = 1024 * 1024


def _new_org(sessions) -> uuid.UUID:
    org_id = uuid.uuid4()
    with sessions() as db:
        db.add(
            Organization(id=org_id, name=f"bud-{org_id}", created_at=datetime.now(UTC))
        )
        db.commit()
    return org_id


@pytest.fixture(scope="module")
def mdb(tmp_path_factory):
    """A SQLite database built by the real migration chain, so the 0018
    append-only triggers are live (GK B (106) C5); the shared test database
    is built by `create_all` and has no triggers."""
    import local_bootstrap
    from alembic import command

    path = tmp_path_factory.mktemp("live-fetch-budget") / "migrated.db"
    url = f"sqlite+pysqlite:///{path.as_posix()}"
    command.upgrade(local_bootstrap._alembic_config(url), "head")
    engine = create_engine(url)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture
def bud(live, mdb):
    """`live`, but on the migrated database, a fresh org and fresh chat and
    turn ids, with the deployment's default caps except the host interval
    (other tests hit the same fixture hosts)."""
    sessions = mdb
    org = _new_org(sessions)
    ctx = ledger.Context(
        org, live["ctx"].user_id, None, f"chat-{org}", f"turn-{org}", "call-1"
    )
    ledger.set_org_enabled(org, True, sessions)
    ledger.save_org_hosts(
        ctx, live["allow"].hosts, live["allow"], AUDIT_KEY.encode(), sessions
    )
    env = {k: v for k, v in live["env"].items() if k not in PERMISSIVE_BUDGET}
    env["PYPSA_GUI_LIVE_FETCH_BUDGET_HOST_INTERVAL"] = "0.000001"
    return {**live, "sessions": sessions, "ctx": ctx, "org": org, "env": env}


def _fetcher(b, net, *, turn=None, env=None, **kw):
    ctx = (
        b["ctx"]
        if turn is None
        else ledger.Context(
            b["org"], b["ctx"].user_id, None, b["ctx"].chat_session_id, turn, "call-1"
        )
    )
    return _fx.fetcher({**b, "ctx": ctx}, net, env={**b["env"], **(env or {})}, **kw)


def _audit(b, **where):
    return _fx.rows(b, **where)


def _usage(sessions, org):
    with sessions() as db:
        found = db.scalars(
            select(LiveFetchUsage).where(LiveFetchUsage.org_id == org)
        ).all()
        db.expunge_all()
    return list(found)


def _org_sum(sessions, org):
    rows = [r for r in _usage(sessions, org) if r.scope == "org"]
    return sum(r.requests for r in rows), sum(r.bytes for r in rows)


def _budget_refusal(call, budget, reason=budgets.BUDGET_EXHAUSTED):
    with pytest.raises(Refused) as info:
        call()
    assert info.value.reason == reason, info.value
    assert isinstance(info.value, budgets.BudgetRefused)
    assert info.value.budget == budget
    assert f"{budget} budget; resets " in str(info.value)
    return info.value


# --- T-BUD-01 / 02: turn and chat --------------------------------------------------


def test_t_bud_01_turn_budget(bud, net, server):
    server.route(REG, page_target(), response())
    _fetcher(bud, net).fetch_page(*PAGE)
    dialled = len(net.dialled)
    refusal = _budget_refusal(lambda: _fetcher(bud, net).fetch_page(*PAGE), "turn")
    assert refusal.resets_at is None and "resets on the next turn" in str(refusal)
    assert len(net.dialled) == dialled  # no socket
    row = _audit(bud, reason=budgets.BUDGET_EXHAUSTED)[-1]
    assert (row.decision, row.hop) == ("refused", 0)
    assert "turn budget" in row.detail
    # A new turn in the same chat may fetch again.
    _fetcher(bud, net, turn=f"turn2-{bud['org']}").fetch_page(*PAGE)


def test_t_bud_02_chat_budget(bud, net, server):
    server.route(REG, page_target(), response())
    env = {"PYPSA_GUI_LIVE_FETCH_BUDGET_CHAT": "2"}
    for n in range(2):
        _fetcher(bud, net, turn=f"t{n}-{bud['org']}", env=env).fetch_page(*PAGE)
    dialled = len(net.dialled)
    refusal = _budget_refusal(
        lambda: _fetcher(bud, net, turn=f"t9-{bud['org']}", env=env).fetch_page(*PAGE),
        "chat",
    )
    assert "resets in a new chat" in str(refusal)
    assert len(net.dialled) == dialled
    assert "chat budget" in _audit(bud, reason=budgets.BUDGET_EXHAUSTED)[-1].detail


def test_turn_and_chat_ids_are_required(bud, net, server):
    """A fetch with no turn or chat id is refused (fail closed)."""
    b = {**bud, "ctx": ledger.Context(bud["org"], bud["ctx"].user_id, None, None, None)}
    _budget_refusal(
        lambda: _fx.fetcher(b, net, env=bud["env"]).fetch_page(*PAGE),
        "state_unreadable",
    )
    assert net.dialled == []


# --- T-BUD-03 / 04: org requests and bytes, per hop --------------------------------


def test_t_bud_03_org_requests_run_out_at_a_redirect_hop(bud, net, server):
    server.route(REG, page_target(), redirect(f"https://{TSO}/files/b.pdf"))
    server.route(TSO, "/files/b.pdf", response())
    env = {"PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_REQUESTS": "1"}
    refusal = _budget_refusal(
        lambda: _fetcher(bud, net, env=env).fetch_page(*PAGE), "org_requests"
    )
    assert refusal.resets_at is not None
    assert len(net.dialled) == 1  # the first hop only; the redirect hop never connects
    assert [r.hop for r in _audit(bud, decision="attempt")] == [0]
    refused = _audit(bud, reason=budgets.BUDGET_EXHAUSTED)
    assert [r.hop for r in refused] == [1]
    assert (
        _org_sum(bud["sessions"], bud["org"])[0] == 1
    )  # the earlier hop stays counted


def test_t_bud_04_org_bytes_run_out_at_an_attachment(bud, net, server):
    server.route(REG, page_target(), response())
    server.route(TSO, "/files/a.pdf", response())
    limits = _fx.lf.Limits(
        connect_timeout=1, read_timeout=1, doc_wall=3, fetch_wall=6, doc_bytes=4 * MB
    )
    env = {"PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_BYTES": str(4 * MB + 1)}
    f = _fetcher(bud, net, env=env, limits=limits)
    doc = f.fetch_page(*PAGE)
    # The page reserved 4 MB and released all but what it read.
    assert _org_sum(bud["sessions"], bud["org"]) == (1, len(doc.body))
    dialled = len(net.dialled)
    _budget_refusal(
        lambda: f.fetch_attachment(f"https://{TSO}/files/a.pdf"), "org_bytes"
    )
    assert len(net.dialled) == dialled  # the attachment was not requested
    assert _audit(bud, reason=budgets.BUDGET_EXHAUSTED)[-1].host == TSO


SMALL = dict(connect_timeout=1, read_timeout=1, doc_wall=3, fetch_wall=6)


@pytest.mark.parametrize(
    "reply, limits, env, used",
    [
        # read in full, then refused: the bytes read stay counted
        (response(b"not a pdf at all"), {}, {}, len(b"not a pdf at all")),
        # cut at the cap mid-body: the whole cap was read
        (response(_fx.PDF + b"x" * 400, length=False), {"doc_bytes": 64}, {}, 64),
        # refused on Content-Length before reading: nothing read
        (response(_fx.PDF + b"x" * 400), {"doc_bytes": 64}, {}, 0),
        # TLS fails before any byte: nothing read
        (response(), {}, {"PYPSA_GUI_LIVE_FETCH_CA_FILE": ""}, 0),
    ],
    ids=["refused-after-read", "cut-mid-body", "length-over-cap", "tls-failed"],
)
def test_c2_a_failed_hop_releases_what_it_did_not_read(
    bud, net, server, reply, limits, env, used
):
    """GK B (106) C2: the request counts in full, the bytes only as read."""
    server.route(REG, page_target(), reply)
    lim = _fx.lf.Limits(**SMALL, **limits)
    with pytest.raises(Refused):
        _fetcher(bud, net, env=env, limits=lim).fetch_page(*PAGE)
    assert len(net.dialled) == 1
    assert _org_sum(bud["sessions"], bud["org"]) == (1, used)


def test_c2_a_failed_attempt_row_releases_its_bytes(bud, net, server, monkeypatch):
    server.route(REG, page_target(), response())
    real = ledger.record

    def no_attempt(ctx, decision, *a, **kw):
        if decision == "attempt":
            raise ledger.AuditFailed("x")
        return real(ctx, decision, *a, **kw)

    monkeypatch.setattr(ledger, "record", no_attempt)
    with pytest.raises(Refused) as info:
        _fetcher(bud, net).fetch_page(*PAGE)
    assert info.value.reason == ledger.AUDIT_FAILED
    assert net.dialled == []
    assert _org_sum(bud["sessions"], bud["org"]) == (1, 0)


def test_a_hop_refused_before_its_reservation_reserves_nothing(bud, net, server):
    net.answers[REG] = ["10.0.0.1"]
    with pytest.raises(Refused):
        _fetcher(bud, net).fetch_page(*PAGE)
    assert _org_sum(bud["sessions"], bud["org"]) == (0, 0)


# --- T-BUD-05: two parallel reservations never overrun --------------------------


@pytest.mark.parametrize("round_", range(20))
def test_t_bud_05_parallel_reservations_never_overrun(mdb, round_):
    sessions = mdb
    org = _new_org(sessions)
    ctx = ledger.Context(org, None, None, "c", "t")
    caps = budgets.Caps(org_bytes=15, host_interval=0.000001)
    barrier = threading.Barrier(2)
    outcomes: list = []

    def run(n):
        b = budgets.Budget(caps, sessions)
        barrier.wait()
        try:
            outcomes.append(b.reserve_hop(ctx, f"par-{org}-{n}.test", 10))
        except Refused as refusal:
            outcomes.append(refusal)

    threads = [threading.Thread(target=run, args=(n,)) for n in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    granted = [o for o in outcomes if isinstance(o, budgets.Reservation)]
    refused = [o for o in outcomes if isinstance(o, Refused)]
    assert len(granted) == 1 and len(refused) == 1
    assert refused[0].budget == "org_bytes"  # serialised, not a lock error
    requests, nbytes = _org_sum(sessions, org)
    assert nbytes <= caps.org_bytes and (requests, nbytes) == (1, 10)


# --- T-BUD-06: per-host rate ------------------------------------------------------


def test_t_bud_06_host_rate(bud, net, server):
    server.route(REG, page_target(), response())
    _fetcher(bud, net, turn=f"a-{bud['org']}").fetch_page(*PAGE)
    dialled = len(net.dialled)
    env = {"PYPSA_GUI_LIVE_FETCH_BUDGET_HOST_INTERVAL": "30"}
    refusal = _budget_refusal(
        lambda: _fetcher(bud, net, turn=f"b-{bud['org']}", env=env).fetch_page(*PAGE),
        "host_rate",
        budgets.RATE_LIMITED,
    )
    assert refusal.resets_at > datetime.now(UTC)
    assert len(net.dialled) == dialled
    row = _audit(bud, reason=budgets.RATE_LIMITED)[-1]
    assert row.host == REG and "host_rate budget" in row.detail


def test_host_rate_is_deployment_wide_and_keyed_by_host(mdb):
    sessions = mdb
    a, b = _new_org(sessions), _new_org(sessions)
    host = f"rate-{a}.test"
    clock = [datetime.now(UTC)]
    budget = budgets.Budget(
        budgets.Caps(host_interval=2.0), sessions, clock=lambda: clock[0]
    )
    budget.reserve_hop(ledger.Context(a, None), host, 0)
    refusal = _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(b, None), host, 0),
        "host_rate",
        budgets.RATE_LIMITED,
    )
    assert refusal.resets_at == clock[0] + timedelta(seconds=2)
    budget.reserve_hop(ledger.Context(b, None), f"other-{host}", 0)  # another host
    clock[0] += timedelta(seconds=2)
    # exactly one interval later: the last request is no longer inside it
    budget.reserve_hop(ledger.Context(b, None), host, 0)


# --- T-BUD-07: the rolling window and pruning --------------------------------------


def _row(org, created_at, requests=1, nbytes=0, scope="org", key=None, rid=None):
    return LiveFetchUsage(
        id=uuid.uuid4(),
        created_at=created_at,
        org_id=org,
        scope=scope,
        scope_key=key or str(org),
        reservation_id=rid or uuid.uuid4(),
        requests=requests,
        bytes=nbytes,
    )


def test_t_bud_07_window_and_pruning(mdb):
    sessions = mdb
    org = _new_org(sessions)
    now = datetime.now(UTC)
    with sessions() as db:
        db.add_all(
            [
                _row(org, now - timedelta(hours=24, seconds=1), requests=2),
                _row(org, now - timedelta(hours=49, seconds=1)),
                # Just past the trigger's 48 h floor, with microseconds: inside
                # the prune margin, so the prune never hits the guard.
                _row(org, now - timedelta(hours=48, microseconds=300_000)),
                _row(
                    org,
                    now - timedelta(hours=49, seconds=1),
                    scope="turn",
                    key="old-turn",
                ),
                _row(org, now - timedelta(hours=47)),
            ]
        )
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_requests=1, host_interval=0.000001), sessions
    )
    # The 47 h row is outside the window, so one more request still fits.
    budget.reserve_hop(ledger.Context(org, None), f"w-{org}.test", 0)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"w2-{org}.test", 0),
        "org_requests",
    )
    ages = sorted(
        (now - budgets._utc(r.created_at), r.scope) for r in _usage(sessions, org)
    )
    # The org row past 48 h + the 1 h margin is pruned; the 24 h, 47 h and
    # 48 h rows stay; turn rows are never pruned.
    assert [s for _, s in ages].count("turn") == 1
    assert not any(age > timedelta(hours=49) and s == "org" for age, s in ages)
    assert sum(1 for age, s in ages if s == "org" and age > timedelta(hours=24)) == 3


def test_resets_at_is_when_the_oldest_counting_reservation_leaves(mdb):
    sessions = mdb
    org = _new_org(sessions)
    now = datetime.now(UTC)
    with sessions() as db:
        db.add(_row(org, now - timedelta(hours=20)))
        db.commit()
    budget = budgets.Budget(budgets.Caps(org_requests=1), sessions, clock=lambda: now)
    refusal = _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"r-{org}.test", 0),
        "org_requests",
    )
    assert abs(refusal.resets_at - (now + timedelta(hours=4))) < timedelta(seconds=1)


def test_a_release_whose_reservation_left_the_window_does_not_count(mdb):
    sessions = mdb
    org = _new_org(sessions)
    now = datetime.now(UTC)
    rid = uuid.uuid4()
    with sessions() as db:
        db.add(_row(org, now - timedelta(hours=25), nbytes=100, rid=rid))
        db.add(_row(org, now - timedelta(hours=23), requests=0, nbytes=-90, rid=rid))
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_bytes=100, host_interval=0.000001), sessions
    )
    budget.reserve_hop(
        ledger.Context(org, None), f"x-{org}.test", 100
    )  # -90 is not credit
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"y-{org}.test", 1),
        "org_bytes",
    )


# --- release, caps, failure ------------------------------------------------------


def test_release_is_bounded_by_the_reservation(mdb):
    sessions = mdb
    org = _new_org(sessions)
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), sessions)
    res = budget.reserve_hop(ledger.Context(org, None), f"rel-{org}.test", 100)
    assert budget.release(res, 30) == 70
    assert budget.release(res, 30) == 0  # already settled
    assert budget.release(res, 0) == 30  # never below zero held
    assert budget.release(res, 0) == 0
    forged = budgets.Reservation(res.id, org, 10**9)
    assert budget.release(forged, 0) == 0
    assert _org_sum(sessions, org) == (1, 0)
    with pytest.raises(ValueError):
        budget.release(res, -1)


def test_release_never_goes_below_what_was_used(mdb):
    sessions = mdb
    org = _new_org(sessions)
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), sessions)
    res = budget.reserve_hop(ledger.Context(org, None), f"rel2-{org}.test", 100)
    assert budget.release(budgets.Reservation(res.id, org, 40), 10) == 30
    assert _org_sum(sessions, org) == (1, 70)
    assert budget.release(res, 200) == 0  # used over the reservation releases nothing
    assert _org_sum(sessions, org) == (1, 70)


def test_org_caps_only_lower_the_deployment_caps(mdb):
    sessions = mdb
    org = _new_org(sessions)
    caps = budgets.Caps(org_requests=5, org_bytes=1000, host_interval=0.000001)
    with pytest.raises(ValueError):
        budgets.set_org_caps(org, 6, None, caps, sessions)
    with pytest.raises(ValueError):
        budgets.set_org_caps(org, None, 1001, caps, sessions)
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            budgets.set_org_caps(org, bad, None, caps, sessions)
    budgets.set_org_caps(org, 1, 5, caps, sessions)
    budget = budgets.Budget(caps, sessions)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"c-{org}.test", 6),
        "org_bytes",
    )
    budget.reserve_hop(ledger.Context(org, None), f"c-{org}.test", 5)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"d-{org}.test", 0),
        "org_requests",
    )
    budgets.set_org_caps(org, None, None, caps, sessions)
    budget.reserve_hop(ledger.Context(org, None), f"e-{org}.test", 0)
    with sessions() as db:
        assert db.get(LiveFetchOrgBudget, org).max_requests is None


def test_caps_come_from_server_env_only():
    assert budgets.Caps.from_env({}) == budgets.Caps(1, 10, 200, 250 * MB, 2.0)
    caps = budgets.Caps.from_env(
        {
            "PYPSA_GUI_LIVE_FETCH_BUDGET_TURN": "2",
            "PYPSA_GUI_LIVE_FETCH_BUDGET_CHAT": "3",
            "PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_REQUESTS": "4",
            "PYPSA_GUI_LIVE_FETCH_BUDGET_ORG_BYTES": "5",
            "PYPSA_GUI_LIVE_FETCH_BUDGET_HOST_INTERVAL": "0.5",
        }
    )
    assert caps == budgets.Caps(2, 3, 4, 5, 0.5)
    for name, bad in [
        ("TURN", "0"),
        ("CHAT", "-1"),
        ("ORG_BYTES", "1.5"),
        ("HOST_INTERVAL", "nan"),
        ("HOST_INTERVAL", "0"),
    ]:
        with pytest.raises(ValueError):
            budgets.Caps.from_env({f"PYPSA_GUI_LIVE_FETCH_BUDGET_{name}": bad})
    with pytest.raises(ValueError):
        budgets.Caps(turn=True)


def test_a_bad_cap_refuses_to_start(live, net):
    with pytest.raises(ValueError):
        _fx.fetcher(
            live, net, env={**live["env"], "PYPSA_GUI_LIVE_FETCH_BUDGET_TURN": "0"}
        )


def test_unreadable_budget_state_refuses(bud, net, server):
    class Broken(budgets.Budget):
        def _locked(self, org_id, host=None):
            raise RuntimeError("database is locked")

    server.route(REG, page_target(), response())
    broken = Broken(budgets.Caps(), bud["sessions"])
    _budget_refusal(
        lambda: _fetcher(bud, net, budget=broken).fetch_page(*PAGE), "state_unreadable"
    )
    assert net.dialled == []
    assert "state_unreadable" in _audit(bud, reason=budgets.BUDGET_EXHAUSTED)[-1].detail
    _budget_refusal(
        lambda: broken.reserve_hop(bud["ctx"], "h.test", 0), "state_unreadable"
    )
    _budget_refusal(
        lambda: broken.reserve_hop(ledger.Context(None, None), "h.test", 0),
        "state_unreadable",
    )
    _budget_refusal(lambda: broken.reserve_hop(bud["ctx"], "", 0), "state_unreadable")
    _budget_refusal(
        lambda: broken.reserve_hop(bud["ctx"], "h.test", -1), "state_unreadable"
    )


def test_an_unknown_org_refuses(mdb):
    budget = budgets.Budget(budgets.Caps(), mdb)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(uuid.uuid4(), None), "u.test", 0),
        "state_unreadable",
    )


def test_a_failed_release_keeps_the_result(bud, net, server):
    class NoRelease(budgets.Budget):
        def release(self, reservation, used):
            raise budgets.BudgetRefused("state_unreadable")

    server.route(REG, page_target(), response())
    nr = NoRelease(budgets.Caps.from_env(bud["env"]), bud["sessions"])
    doc = _fetcher(bud, net, budget=nr).fetch_page(*PAGE)
    assert doc.body == _fx.PDF
    assert _org_sum(bud["sessions"], bud["org"]) == (1, _fx.lf.Limits().doc_bytes)


def test_budget_refused_names_its_budget():
    when = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    r = budgets.BudgetRefused("org_bytes", when)
    assert r.reason == budgets.BUDGET_EXHAUSTED and r.decision == "refused"
    assert r.detail == "org_bytes budget; resets 2026-12-20T10:00:00Z"
    assert budgets.BudgetRefused("host_rate", when).reason == budgets.RATE_LIMITED
    assert budgets.BudgetRefused("state_unreadable").detail.endswith("resets unknown")
    with pytest.raises(ValueError):
        budgets.BudgetRefused("model_says_so")


# --- finding (4): the database-level append-only guard -------------------------------


@pytest.fixture
def migrated(tmp_path):
    """A SQLite database built by the real migration chain (the triggers are
    in 0018, not in the models)."""
    import local_bootstrap
    from alembic import command

    url = f"sqlite+pysqlite:///{(tmp_path / 'guard.db').as_posix()}"
    command.upgrade(local_bootstrap._alembic_config(url), "head")
    engine = create_engine(url)
    sessions = sessionmaker(bind=engine)
    org = _new_org(sessions)
    yield engine, sessions, org
    engine.dispose()


def _audit_row(org):
    return LiveFetchAudit(
        id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        created_at=datetime.now(UTC) - timedelta(days=400),
        org_id=org,
        egress_mode="direct",
        hop=0,
        decision="refused",
    )


def test_finding_4_audit_rows_cannot_be_updated_or_deleted(migrated):
    engine, sessions, org = migrated
    row = _audit_row(org)
    row_id = row.id
    with sessions() as db:
        db.add(row)
        db.commit()
    for stmt in (
        update(LiveFetchAudit).where(LiveFetchAudit.id == row_id).values(reason="x"),
        delete(LiveFetchAudit).where(LiveFetchAudit.id == row_id),
    ):
        with pytest.raises(Exception, match="append-only"):
            with sessions() as db:
                db.execute(stmt)
                db.commit()
    with pytest.raises(Exception, match="append-only"):
        with sessions() as db:
            db.get(LiveFetchAudit, row_id).reason = "x"
            db.commit()
    with pytest.raises(Exception, match="append-only"):
        with sessions() as db:
            db.delete(db.get(LiveFetchAudit, row_id))
            db.commit()
    for raw in (
        "UPDATE live_fetch_audit SET reason = 'x'",
        "DELETE FROM live_fetch_audit",
    ):
        with pytest.raises(Exception, match="append-only"):
            with engine.begin() as conn:
                conn.exec_driver_sql(raw)
    with sessions() as db:
        assert db.get(LiveFetchAudit, row_id).reason is None


def test_finding_4_usage_rows_are_append_only_until_48_hours(migrated):
    engine, sessions, org = migrated
    now = datetime.now(UTC)
    young, old = (
        _row(org, now - timedelta(hours=47)),
        _row(org, now - timedelta(hours=50)),
    )
    young_id, old_id = young.id, old.id
    with sessions() as db:
        db.add_all([young, old])
        db.commit()
    with pytest.raises(Exception, match="append-only"):
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE live_fetch_usage SET requests = 0")
    with pytest.raises(Exception, match="append-only"):
        with sessions() as db:
            db.get(LiveFetchUsage, old_id).bytes = -1
            db.commit()
    with pytest.raises(Exception, match="only after 48 h"):
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM live_fetch_usage WHERE id = :i"), {"i": young_id.hex}
            )
    with pytest.raises(Exception, match="only after 48 h"):
        with sessions() as db:
            db.delete(db.get(LiveFetchUsage, young_id))
            db.commit()
    # The budget's own pruning runs under the trigger and removes only the old row.
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), sessions)
    budget.reserve_hop(ledger.Context(org, None), "g.test", 0)
    ids = {r.id for r in _usage(sessions, org)}
    assert young_id in ids and old_id not in ids


def test_finding_4_budget_works_on_the_migrated_schema(migrated):
    """The 0018 tables match the models: reserve, release and refuse there."""
    _engine, sessions, org = migrated
    budget = budgets.Budget(
        budgets.Caps(org_requests=1, host_interval=0.000001), sessions
    )
    res = budget.reserve_hop(ledger.Context(org, None), "m.test", 50)
    assert budget.release(res, 20) == 30
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), "n.test", 0),
        "org_requests",
    )
    rid = budget.reserve_fetch(ledger.Context(org, None, None, "chat", "turn"))
    assert isinstance(rid, uuid.UUID)


def test_finding_4_downgrade_drops_the_triggers(tmp_path):
    import local_bootstrap
    from alembic import command

    url = f"sqlite+pysqlite:///{(tmp_path / 'down.db').as_posix()}"
    cfg = local_bootstrap._alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0017_live_fetch")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            names = (
                conn.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger'"
                )
                .scalars()
                .all()
            )
        assert not [n for n in names if n.startswith("live_fetch")]
    finally:
        engine.dispose()


def test_c8_resets_when_enough_room_frees_for_this_reservation(mdb):
    sessions = mdb
    org = _new_org(sessions)
    now = datetime.now(UTC)
    with sessions() as db:
        db.add_all(
            [
                _row(org, now - timedelta(hours=20), nbytes=60),
                _row(org, now - timedelta(hours=10), nbytes=30),
            ]
        )
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_bytes=100, host_interval=0.000001), sessions, clock=lambda: now
    )
    ctx = ledger.Context(org, None)
    # 20 more bytes need only the oldest (60) to leave; 80 need both.
    r = _budget_refusal(
        lambda: budget.reserve_hop(ctx, f"a-{org}.test", 20), "org_bytes"
    )
    assert abs(r.resets_at - (now + timedelta(hours=4))) < timedelta(seconds=1)
    r = _budget_refusal(
        lambda: budget.reserve_hop(ctx, f"a-{org}.test", 80), "org_bytes"
    )
    assert abs(r.resets_at - (now + timedelta(hours=14))) < timedelta(seconds=1)
    r = _budget_refusal(
        lambda: budget.reserve_hop(ctx, f"a-{org}.test", 101), "org_bytes"
    )
    assert r.resets_at is None and "never" in str(r)


def test_c1_a_release_just_after_its_reservation_leaves_with_it(mdb):
    """GK B (106) C1: reservation at t-24h+e, release at t-24h+2e, read at t+e."""
    sessions = mdb
    org = _new_org(sessions)
    t = datetime.now(UTC)
    e = timedelta(seconds=5)
    rid = uuid.uuid4()
    with sessions() as db:
        db.add(_row(org, t - WINDOW + e, nbytes=100, rid=rid))
        db.add(_row(org, t - WINDOW + 2 * e, requests=0, nbytes=-90, rid=rid))
        db.add(_row(org, t - timedelta(hours=1), nbytes=40))
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_bytes=100, host_interval=0.000001),
        sessions,
        clock=lambda: t + e,
    )
    ctx = ledger.Context(org, None)
    # In the window: only the 40-byte row. The -90 release left with its
    # reservation, so the sum is 40 (>= 0), not -50.
    _budget_refusal(lambda: budget.reserve_hop(ctx, f"c1-{org}.test", 61), "org_bytes")
    budget.reserve_hop(ctx, f"c1-{org}.test", 60)


def test_c4_chat_and_turn_rows_outlive_the_prune(mdb):
    sessions = mdb
    org = _new_org(sessions)
    old = datetime.now(UTC) - timedelta(hours=72)
    with sessions() as db:
        db.add(_row(org, old, scope="chat", key="long-chat"))
        db.add(_row(org, old, scope="turn", key="old-turn"))
        db.add(_row(org, old, scope="host", key=f"h-{org}.test"))
        db.add(_row(org, old))
        db.commit()
    budget = budgets.Budget(budgets.Caps(chat=1, host_interval=0.000001), sessions)
    budget.reserve_hop(
        ledger.Context(org, None), f"h-{org}.test", 0
    )  # prunes its own org and host rows
    left = {
        (r.scope, r.scope_key)
        for r in _usage(sessions, org)
        if budgets._utc(r.created_at) < old + timedelta(seconds=1)
    }
    assert left == {("chat", "long-chat"), ("turn", "old-turn")}
    _budget_refusal(
        lambda: budget.reserve_fetch(
            ledger.Context(org, None, None, "long-chat", "new-turn")
        ),
        "chat",
    )
    _budget_refusal(
        lambda: budget.reserve_fetch(
            ledger.Context(org, None, None, "other-chat", "old-turn")
        ),
        "turn",
    )


@pytest.mark.parametrize(
    "age, allowed",
    [
        (timedelta(hours=48) - timedelta(minutes=1), False),
        (timedelta(hours=48) + timedelta(minutes=1), True),
    ],
    ids=["48h-minus", "48h-plus"],
)
def test_c5_usage_delete_boundary_at_48_hours(migrated, age, allowed):
    engine, sessions, org = migrated
    row = _row(org, datetime.now(UTC) - age)
    row_id = row.id
    with sessions() as db:
        db.add(row)
        db.commit()
    stmt = text("DELETE FROM live_fetch_usage WHERE id = :i")
    if allowed:
        with engine.begin() as conn:
            assert conn.execute(stmt, {"i": row_id.hex}).rowcount == 1
    else:
        with pytest.raises(Exception, match="only after 48 h"):
            with engine.begin() as conn:
                conn.execute(stmt, {"i": row_id.hex})


def test_c5_page_redirect_and_attachment_audit_under_the_triggers(bud, net, server):
    """A §11 audit path (attempt and outcome rows, a redirect hop and an
    attachment) runs with the append-only triggers installed."""
    server.route(REG, page_target(), redirect(f"https://{TSO}/files/b.pdf"))
    server.route(TSO, "/files/b.pdf", response())
    server.route(TSO, "/files/a.pdf", response())
    f = _fetcher(bud, net)
    assert f.fetch_page(*PAGE).body == _fx.PDF
    assert f.fetch_attachment(f"https://{TSO}/files/a.pdf").body == _fx.PDF
    decisions = [r.decision for r in _audit(bud)]
    assert decisions.count("attempt") == 3 and decisions.count("allowed") == 3
    assert _org_sum(bud["sessions"], bud["org"]) == (3, 2 * len(_fx.PDF))


def test_c6_postgres_ddl_is_paired_with_its_downgrade():
    """No Postgres in CI and no SQL parser installed (GK B (106) C6): pin at
    least that every Postgres trigger is dropped on downgrade, both tables
    are guarded against UPDATE, DELETE and TRUNCATE, and the usage DELETE
    exception is the 48 h one."""
    import importlib.util
    import re
    from pathlib import Path

    path = Path(__file__).parents[1] / "alembic/versions/0018_live_fetch_budget.py"
    spec = importlib.util.spec_from_file_location("m0018", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    up = "\n".join(m._POSTGRES)
    created = set(re.findall(r"CREATE TRIGGER (\w+)", up))
    dropped = set(
        re.findall(r"DROP TRIGGER IF EXISTS (\w+)", "\n".join(m._POSTGRES_DOWN))
    )
    assert created == dropped and len(created) == 4
    for table in ("live_fetch_audit", "live_fetch_usage"):
        assert f"BEFORE UPDATE OR DELETE ON {table}\n    FOR EACH ROW" in up
        assert f"BEFORE TRUNCATE ON {table}\n    FOR EACH STATEMENT" in up
    assert "OLD.created_at < now() - interval '48 hours'" in up
    assert "TG_TABLE_NAME = 'live_fetch_usage'" in up
    assert set(re.findall(r"CREATE TRIGGER (\w+)", "\n".join(m._SQLITE))) == set(
        m._SQLITE_TRIGGERS
    )


def test_c4_the_guard_never_deletes_chat_or_turn_rows(migrated):
    engine, sessions, org = migrated
    old = datetime.now(UTC) - timedelta(hours=72)
    rows = [_row(org, old, scope=scope, key=f"{scope}-k") for scope in ("chat", "turn")]
    ids = [r.id for r in rows]
    with sessions() as db:
        db.add_all(rows)
        db.commit()
    for rid in ids:
        with pytest.raises(Exception, match="only after 48 h"):
            with engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM live_fetch_usage WHERE id = :i"), {"i": rid.hex}
                )


# --- mutant killers (C7): guards with a real budget, and exact boundaries -----


@pytest.mark.parametrize(
    "turn, chat",
    [("", "c"), ("t", ""), ("", "")],
    ids=["no-turn", "no-chat", "neither"],
)
def test_empty_turn_or_chat_id_refuses_on_a_real_budget(mdb, turn, chat):
    org = _new_org(mdb)
    budget = budgets.Budget(budgets.Caps(), mdb)
    _budget_refusal(
        lambda: budget.reserve_fetch(ledger.Context(org, None, None, chat, turn)),
        "state_unreadable",
    )
    assert _usage(mdb, org) == []


@pytest.mark.parametrize(
    "host, nbytes", [("", 0), ("neg.test", -1)], ids=["no-host", "negative-bytes"]
)
def test_empty_host_or_negative_bytes_refuses_on_a_real_budget(mdb, host, nbytes):
    org = _new_org(mdb)
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), mdb)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), host, nbytes),
        "state_unreadable",
    )
    assert _usage(mdb, org) == []


def test_no_org_refuses_on_a_real_budget(mdb):
    budget = budgets.Budget(budgets.Caps(), mdb)
    _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(None, None), "o.test", 0),
        "state_unreadable",
    )
    _budget_refusal(
        lambda: budget.reserve_fetch(ledger.Context(None, None, None, "c", "t")),
        "state_unreadable",
    )


def test_caps_refuse_a_float_count_and_infinity():
    with pytest.raises(ValueError):
        budgets.Caps(org_bytes=1.5)
    with pytest.raises(ValueError):
        budgets.Caps.from_env({"PYPSA_GUI_LIVE_FETCH_BUDGET_HOST_INTERVAL": "inf"})


def test_an_org_cap_may_equal_the_deployment_cap(mdb):
    org = _new_org(mdb)
    caps = budgets.Caps(org_requests=5, org_bytes=1000)
    budgets.set_org_caps(org, 5, 1000, caps, mdb)
    with mdb() as db:
        row = db.get(LiveFetchOrgBudget, org)
        assert (row.max_requests, row.max_bytes) == (5, 1000)


def test_window_and_prune_boundaries_are_strict(mdb):
    """A reservation exactly 24 h old has left the window; a row exactly at
    the prune cutoff stays."""
    org = _new_org(mdb)
    now = datetime.now(UTC)
    edge = _row(org, now - WINDOW)
    cutoff = _row(org, now - budgets.PRUNE_AFTER - budgets._PRUNE_MARGIN)
    cutoff_id = cutoff.id
    with mdb() as db:
        db.add_all([edge, cutoff])
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_requests=1, host_interval=0.000001), mdb, clock=lambda: now
    )
    budget.reserve_hop(ledger.Context(org, None), f"edge-{org}.test", 0)
    assert cutoff_id in {r.id for r in _usage(mdb, org)}


def test_a_zero_release_writes_no_row(mdb):
    org = _new_org(mdb)
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), mdb)
    res = budget.reserve_hop(ledger.Context(org, None), f"z-{org}.test", 10)
    before = len(_usage(mdb, org))
    assert budget.release(res, 10) == 0
    assert len(_usage(mdb, org)) == before


def test_c8_a_release_row_is_not_a_reservation_when_freeing(mdb):
    """The reset time walks reservations only; a release row is not counted
    a second time as if it freed its reservation's bytes again."""
    org = _new_org(mdb)
    now = datetime.now(UTC)
    rid = uuid.uuid4()
    with mdb() as db:
        db.add_all(
            [
                _row(org, now - timedelta(hours=20), nbytes=60, rid=rid),
                _row(org, now - timedelta(hours=19), requests=0, nbytes=-10, rid=rid),
                _row(org, now - timedelta(hours=10), nbytes=30),
            ]
        )
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_bytes=100, host_interval=0.000001), mdb, clock=lambda: now
    )
    # Use 80; 80 more needs 60 freed: the 50 net of the oldest is not enough,
    # so both reservations must leave (at +14 h), not the release row (+5 h).
    r = _budget_refusal(
        lambda: budget.reserve_hop(ledger.Context(org, None), f"f-{org}.test", 80),
        "org_bytes",
    )
    assert abs(r.resets_at - (now + timedelta(hours=14))) < timedelta(seconds=1)


# --- GK B (106) review of 86a93422 --------------------------------------------


def _gzip_with_comment(payload: bytes, comment: bytes) -> bytes:
    """One gzip member whose FCOMMENT header field carries `comment`."""
    import struct
    import zlib

    deflate = zlib.compressobj(9, zlib.DEFLATED, -15)
    data = deflate.compress(payload) + deflate.flush()
    header = b"\x1f\x8b\x08\x10" + b"\0\0\0\0" + b"\0\xff" + comment + b"\0"
    trailer = struct.pack("<II", zlib.crc32(payload) & 0xFFFFFFFF, len(payload))
    return header + data + trailer


def test_a_success_settles_on_the_bytes_received_not_decoded(bud, net, server):
    """A gzip member with a 1 MB header comment decodes to the small PDF; the
    hop still counts the megabyte it received."""
    body = _gzip_with_comment(_fx.PDF, b"c" * MB)
    server.route(
        REG, page_target(), response(body, headers=("Content-Encoding: gzip",))
    )
    doc = _fetcher(bud, net).fetch_page(*PAGE)
    assert doc.body == _fx.PDF
    assert _org_sum(bud["sessions"], bud["org"]) == (1, len(body))


def test_a_redirect_hop_settles_on_what_it_received(bud, net, server):
    server.route(REG, page_target(), redirect(f"https://{TSO}/files/b.pdf"))
    server.route(TSO, "/files/b.pdf", response())
    _fetcher(bud, net).fetch_page(*PAGE)
    # Two requests; the redirect's body is never read, so only the PDF counts.
    assert _org_sum(bud["sessions"], bud["org"]) == (2, len(_fx.PDF))


def test_an_unexpected_wire_error_settles_the_hop(bud, net, server):
    """The `except Exception` path of `_hop` releases the bytes too."""
    server.route(REG, page_target(), response())

    def boom(address, port, timeout):
        raise RuntimeError("not an OSError")

    net.on_dial = boom
    with pytest.raises(Refused):
        _fetcher(bud, net).fetch_page(*PAGE)
    assert len(net.dialled) == 1
    assert _org_sum(bud["sessions"], bud["org"]) == (1, 0)


@pytest.mark.parametrize("column", ["max_requests", "max_bytes"])
def test_an_org_cap_above_the_deployment_cap_never_raises_it(mdb, column):
    """`set_org_caps` refuses a raise; the `min()` in `_org_caps` is the
    backstop for a row written another way."""
    org = _new_org(mdb)
    with mdb() as db:
        db.execute(
            text(
                f"INSERT INTO live_fetch_org_budget (org_id, {column}) VALUES (:o, :v)"
            ),
            {"o": org.hex, "v": 10**9},
        )
        db.commit()
    budget = budgets.Budget(
        budgets.Caps(org_requests=1, org_bytes=10, host_interval=0.000001), mdb
    )
    ctx = ledger.Context(org, None)
    if column == "max_requests":
        budget.reserve_hop(ctx, f"m-{org}.test", 0)
        _budget_refusal(
            lambda: budget.reserve_hop(ctx, f"n-{org}.test", 0), "org_requests"
        )
    else:
        _budget_refusal(
            lambda: budget.reserve_hop(ctx, f"n-{org}.test", 11), "org_bytes"
        )


def test_begin_immediate_serialises_the_read_too(mdb):
    """A second reservation waits for the first one's lock before it sums,
    so it sees the first one's row and is refused for the budget. With a
    plain (deferred) BEGIN the second would read the old sum first, then fail
    on the write as a lock error (`state_unreadable`)."""
    org = _new_org(mdb)
    caps = budgets.Caps(org_bytes=15, host_interval=0.000001)
    inside, go = threading.Event(), threading.Event()

    class Pausing(budgets.Budget):
        def _org_caps(self, conn, org_id, *, lock):
            caps_ = super()._org_caps(conn, org_id, lock=lock)
            if threading.current_thread().name == "first":
                inside.set()
                go.wait(10)
            return caps_

    out: dict = {}

    def run(name, host):
        try:
            out[name] = Pausing(caps, mdb).reserve_hop(
                ledger.Context(org, None), host, 10
            )
        except Refused as refusal:
            out[name] = refusal

    first = threading.Thread(target=run, args=("first", f"a-{org}.test"), name="first")
    second = threading.Thread(
        target=run, args=("second", f"b-{org}.test"), name="second"
    )
    first.start()
    assert inside.wait(10)
    second.start()
    second.join(0.5)  # the second is now blocked (IMMEDIATE) or has read (deferred)
    go.set()
    first.join(20)
    second.join(20)
    assert isinstance(out["first"], budgets.Reservation)
    assert isinstance(out["second"], budgets.BudgetRefused)
    assert out["second"].budget == "org_bytes"


def test_the_prune_touches_only_the_locked_org_and_host(mdb):
    mine, other = _new_org(mdb), _new_org(mdb)
    old = datetime.now(UTC) - timedelta(hours=60)
    theirs = [_row(other, old), _row(other, old, scope="host", key=f"t-{other}.test")]
    ids = [r.id for r in theirs]
    with mdb() as db:
        db.add_all([*theirs, _row(mine, old)])
        db.commit()
    budget = budgets.Budget(budgets.Caps(host_interval=0.000001), mdb)
    budget.reserve_hop(ledger.Context(mine, None), f"q-{mine}.test", 0)
    assert not [
        r
        for r in _usage(mdb, mine)
        if budgets._utc(r.created_at) < old + timedelta(seconds=1)
    ]
    assert {r.id for r in _usage(mdb, other)} == set(ids)
