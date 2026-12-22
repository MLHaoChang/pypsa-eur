"""SCU 05 L4 PR4c3a: the server-held values of a live fetch, and the commercial apply
taking them as its source (GK B (111) plan GO, V1-V12).

- V1 one fetch applies once: the drop is a take at the write step; refusals keep it;
- V2 every miss is the one byte-identical `live_fetch_values_gone` detail;
- V3 scope from server state only: chat, user, org and project each refuse alone;
- V4 the HTTP route without a chat refuses gone; both or neither source refuses on
  the chat and the HTTP path;
- V5 the number read again from the held quote must be the held value, in its unit;
- V7 bounds: global, per scope, user and org, ORG_FLOOR, per-entry values and quotes;
- V8 no raw query anywhere; V9 a card from fetch A cannot apply fetch B;
- V10 the receipt reads back like the upload path's.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import document_values_commercial as DC
from services.library import live_fetch_tool as LT
from services.library import live_fetch_values as V
from tests.test_document_values_commercial import _dispatch, _stored, site  # noqa: F401 - fixture

PROJ = str(uuid.uuid4())
SHA = "a" * 64
PEAK_Q = "Energy charge peak 72.50 EUR/MWh"
DEMAND_Q = "Demand charge 12 EUR/kW/month"
PATH = "/tariffs/2030.html?q=sha256:" + "b" * 16
VALUES = [
    {
        "item_id": "energy",
        "period": "peak",
        "value": 0.0725,
        "unit": "per_kwh",
        "source_value": "72.50",
        "source_unit": "C/mwh",
        "quote": PEAK_Q,
    },
    {
        "item_id": "demand",
        "period": "all",
        "value": 12.0,
        "unit": "per_kw_month",
        "source_value": "12",
        "source_unit": "C/kw/month",
        "quote": DEMAND_Q,
    },
]
SOURCE = {
    "host": "tariffs.fixture.test",
    "operator": "Fixture DSO",
    "path": PATH,
    "sha256": SHA,
    "fetched_at": "2026-12-20T14:05:00Z",
    "format": "html",
}
PEAK = {
    "target": "tariff",
    "entity": "energy",
    "field": "periods[peak].rate",
    "page": 1,
    "quote": PEAK_Q,
    "unit": "EUR/MWh",
}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _store(clock=None):
    return V.ValueStore(clock or Clock())


def _put(store, fetch_id="f1", scope=("c", "u", "o"), project="p", values=VALUES):
    return store.put(fetch_id, scope, project, source=SOURCE, values=values)


# --- the store (V2, V3, V6 TTL, V7) --------------------------------------------------


def test_an_entry_is_read_only_in_its_own_chat_user_org_and_project():
    store = _store()
    assert _put(store)
    assert store.peek("f1", ("c", "u", "o"), "p").values[0]["quote"] == PEAK_Q
    assert store.peek("f1", ("c2", "u", "o"), "p") is None  # another chat
    assert store.peek("f1", ("c", "u2", "o"), "p") is None  # another user
    assert store.peek("f1", ("c", "u", "o2"), "p") is None  # another org
    assert store.peek("f1", ("c", "u", "o"), "p2") is None  # another project
    assert (
        store.peek(None, ("c", "u", "o"), "p") is None
        and store.peek(1, ("c", "u", "o"), "p") is None
    )
    assert (
        store.peek("f1", ("c", "u", "o"), "p") is not None
    )  # misses leave it in place


def test_put_needs_every_scope_part_and_keeps_only_server_fields():
    store = _store()
    for scope, project in (
        (("", "u", "o"), "p"),
        (("c", "", "o"), "p"),
        (("c", "u", ""), "p"),
        (("c", "u", "o"), ""),
    ):
        with pytest.raises(ValueError):
            _put(store, scope=scope, project=project)
    with pytest.raises(ValueError):
        _put(store, fetch_id="")
    store.put(
        "f1",
        ("c", "u", "o"),
        "p",
        source={**SOURCE, "extra": "x"},
        values=[{**VALUES[0], "span": {"loc": "x"}, "hint": "y"}],
    )
    entry = store.peek("f1", ("c", "u", "o"), "p")
    assert set(entry.source) == {
        "host",
        "operator",
        "path",
        "sha256",
        "fetched_at",
        "format",
    }
    assert set(entry.values[0]) == {
        "item_id",
        "period",
        "value",
        "unit",
        "source_value",
        "source_unit",
        "quote",
    }


def test_ttl_runs_from_the_put_and_reads_do_not_refresh_it():
    clock = Clock()
    store = _store(clock)
    _put(store)
    clock.now += V.TTL - 1
    assert store.peek("f1", ("c", "u", "o"), "p") is not None
    clock.now += 1  # exactly TTL after the put
    assert store.peek("f1", ("c", "u", "o"), "p") is None
    assert store.take("f1", ("c", "u", "o"), "p") is None


def test_take_is_single_use_and_another_scope_leaves_it():
    store = _store()
    _put(store)
    assert store.take("f1", ("c", "u2", "o"), "p") is None
    entry = store.take("f1", ("c", "u", "o"), "p")
    assert entry is not None and store.take("f1", ("c", "u", "o"), "p") is None
    store.restore(entry)
    assert store.peek("f1", ("c", "u", "o"), "p") is not None


@pytest.mark.parametrize(
    "limit, scope_of",
    [
        (V.MAX_PER_SCOPE, lambda i: ("c", "u", "o")),
        (V.MAX_PER_USER, lambda i: (f"c{i}", "u", "o")),
        (V.MAX_PER_ORG, lambda i: (f"c{i}", f"u{i}", "o")),
    ],
)
def test_each_cap_evicts_that_scopes_oldest(limit, scope_of):
    store = _store()
    for i in range(limit + 1):
        _put(store, fetch_id=f"f{i}", scope=scope_of(i))
    assert store.peek("f0", scope_of(0), "p") is None
    assert store.peek("f1", scope_of(1), "p") is not None
    assert store.peek(f"f{limit}", scope_of(limit), "p") is not None
    assert len(store._entries) == limit


def test_the_global_cap_spares_every_org_at_or_below_its_floor(monkeypatch):
    monkeypatch.setattr(V, "MAX_ENTRIES", 10)
    monkeypatch.setattr(V, "ORG_FLOOR", 3)
    store = _store()
    victim = ("cv", "uv", "victim")
    for i in range(3):
        _put(store, fetch_id=f"v{i}", scope=victim)
    k = 3  # flooding orgs, then one more (GK B (108))
    for org in range(k + 1):
        for i in range(8):
            _put(
                store,
                fetch_id=f"o{org}-{i}",
                scope=(f"c{org}-{i}", f"u{org}-{i}", f"org{org}"),
            )
            assert all(store.peek(f"v{n}", victim, "p") is not None for n in range(3))
    assert len(store._entries) <= 10


def test_a_store_full_of_floors_puts_nothing_and_evicts_no_one(monkeypatch):
    monkeypatch.setattr(V, "MAX_ENTRIES", 6)
    monkeypatch.setattr(V, "ORG_FLOOR", 3)
    store = _store()
    for org in ("a", "b"):
        for i in range(3):
            assert _put(
                store, fetch_id=f"{org}{i}", scope=(f"c{org}{i}", f"u{org}{i}", org)
            )
    assert not _put(store, fetch_id="late", scope=("cl", "ul", "late"))
    assert (
        store.peek("late", ("cl", "ul", "late"), "p") is None
        and len(store._entries) == 6
    )


def test_the_global_cap_takes_from_the_org_above_its_floor(monkeypatch):
    monkeypatch.setattr(V, "MAX_ENTRIES", 6)
    monkeypatch.setattr(V, "ORG_FLOOR", 2)
    store = _store()
    for i in range(5):
        _put(store, fetch_id=f"big{i}", scope=(f"c{i}", f"u{i}", "big"))
    _put(store, fetch_id="small0", scope=("cs", "us", "small"))
    assert _put(store, fetch_id="small1", scope=("cs1", "us1", "small"))
    assert store.peek("big0", ("c0", "u0", "big"), "p") is None
    assert store.peek("small0", ("cs", "us", "small"), "p") is not None


def test_an_entry_keeps_at_most_max_values_and_cuts_long_quotes():
    store = _store()
    many = [{**VALUES[0], "period": f"p{i}"} for i in range(V.MAX_VALUES + 1)]
    _put(store, values=many)
    entry = store.peek("f1", ("c", "u", "o"), "p")
    assert (
        len(entry.values) == V.MAX_VALUES
        and entry.values[-1]["period"] == f"p{V.MAX_VALUES - 1}"
    )
    _put(
        store,
        fetch_id="f2",
        values=[{**VALUES[0], "quote": "x" * (V.MAX_QUOTE_CHARS_KEPT + 1)}],
    )
    (value,) = store.peek("f2", ("c", "u", "o"), "p").values
    assert len(value["quote"]) == V.MAX_QUOTE_CHARS_KEPT


# --- the apply with fetch_id ----------------------------------------------------------


@pytest.fixture
def held(site, monkeypatch, seeded_identity):  # noqa: F811 - the commercial fixture
    from services import chat_tools

    user, org = str(seeded_identity["user_id"]), str(seeded_identity["org_id"])

    store = V.ValueStore(Clock())
    monkeypatch.setattr(V, "STORE", store)
    active = SimpleNamespace(org_id=org, project_uuid=PROJ)
    monkeypatch.setattr(LT, "_active", lambda: active)
    member = {"yes": True}
    monkeypatch.setattr(LT, "_member", lambda user, org: member["yes"])
    chat_tools.set_acting_user(user)
    scope = (site.session_id, user, org)
    store.put("f1", scope, PROJ, source=SOURCE, values=VALUES)
    yield SimpleNamespace(
        store=store, scope=scope, active=active, member=member, session=site, user=user
    )
    chat_tools.set_acting_user(None)


def _args(**extra):
    return {"fetch_id": "f1", "citations": [PEAK], "source_sha256": SHA, **extra}


def _gone(call) -> dict:
    with pytest.raises(HTTPException) as info:
        call()
    assert info.value.status_code == 409
    return info.value.detail


def test_preview_reads_the_held_values_and_records_the_live_source(held):
    p = DC.plan_active(_args())
    (cell,) = p["cells"]
    assert (cell["value"], cell["unit"]) == (0.0725, "/kWh")
    src = cell["source"]
    assert (
        src["fetch_id"],
        src["host"],
        src["path"],
        src["fetched_at"],
        src["sha256"],
        src["page"],
    ) == ("f1", SOURCE["host"], PATH, SOURCE["fetched_at"], SHA, 1)
    assert "upload_id" not in src
    assert held.store.peek("f1", held.scope, PROJ) is not None  # a preview only peeks


def test_one_fetch_applies_once_and_the_second_writes_nothing(held):
    cards, result, collector = _dispatch(
        held.session, "apply_commercial_document_values", _args()
    )
    assert result is not None, collector
    assert result["written"] == [
        {
            "target": "tariff",
            "entity": "energy",
            "path": "periods[peak].rate",
            "value": 0.0725,
        }
    ]
    assert result["_edit_receipt"]["outcome"] == "verified"  # V10
    entry = _stored()["provenance"]["tariff:energy/periods[peak].rate"]
    assert entry["source"].startswith(f"live:f1#{SHA[:16]} {SOURCE['host']}{PATH} v1 ")
    assert held.store.peek("f1", held.scope, PROJ) is None
    before = _stored()
    assert _gone(lambda: DC.plan_active(_args())) == V.GONE
    cards, result, _ = _dispatch(
        held.session, "apply_commercial_document_values", _args()
    )
    assert _stored() == before


def test_a_refused_apply_keeps_the_entry_for_a_retry(held, monkeypatch):
    from harness import edit_card

    p = DC.plan_active(_args())
    card = edit_card.preview(
        "apply_commercial_document_values", _args(), with_state=False
    )
    real_new_errors = DC._new_errors
    monkeypatch.setattr(DC, "_new_errors", lambda n, a, b: [("E1", "k", "n", "fails")])
    with pytest.raises(HTTPException) as info:
        DC.apply(p, card, approved_by=None)
    assert info.value.detail["error_kind"] == "commercial_preflight_failed"
    assert held.store.peek("f1", held.scope, PROJ) is not None
    monkeypatch.setattr(
        DC, "_new_errors", real_new_errors
    )  # not undo(): keep the fixture's patches
    # A save that refuses after the take puts it back.
    from routers import simulation

    def boom(*a, **k):
        raise HTTPException(422, {"error_kind": "invalid_edit_value", "message": "no"})

    monkeypatch.setattr(simulation, "update_solver_config", boom)
    with pytest.raises(HTTPException) as info:
        DC.apply(DC.plan_active(_args()), card, approved_by=None)
    assert (
        info.value.detail["error_kind"] == "invalid_edit_value"
    )  # the save's own refusal
    assert held.store.peek("f1", held.scope, PROJ) is not None

    def crash(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(simulation, "update_solver_config", crash)
    with pytest.raises(RuntimeError):
        DC.apply(DC.plan_active(_args()), card, approved_by=None)
    assert held.store.peek("f1", held.scope, PROJ) is not None


def test_the_take_happens_at_the_write_step(held, monkeypatch):
    from harness import edit_card

    p = DC.plan_active(_args())
    card = edit_card.preview(
        "apply_commercial_document_values", _args(), with_state=False
    )
    held.store.take("f1", held.scope, PROJ)  # applied in between (another request)
    before = _stored()
    assert _gone(lambda: DC.apply(p, card, approved_by=None)) == V.GONE
    assert _stored() == before


@pytest.mark.parametrize(
    "miss",
    [
        "unknown",
        "expired",
        "chat",
        "user",
        "org",
        "org_only",
        "project",
        "applied",
        "member",
    ],
)
def test_every_miss_is_the_same_gone_detail(held, miss):
    from services import chat_tools

    args = _args()
    if miss == "unknown":
        args["fetch_id"] = "f-unknown"
    elif miss == "expired":
        held.store._clock.now += V.TTL
    elif miss == "chat":
        chat_tools.set_chat_session(SimpleNamespace(session_id="another-chat"))
    elif miss == "user":
        chat_tools.set_acting_user(str(uuid.uuid4()))
    elif miss == "org":  # the chat moved to a project in another org
        held.active.org_id, held.active.project_uuid = (
            str(uuid.uuid4()),
            str(uuid.uuid4()),
        )
    elif miss == "org_only":  # the same project id under another org
        held.active.org_id = str(uuid.uuid4())
    elif miss == "project":  # another project of the same org: bound to the project too
        held.active.project_uuid = str(uuid.uuid4())
    elif miss == "applied":
        held.store.take("f1", held.scope, PROJ)
    elif miss == "member":
        held.member["yes"] = False
    try:
        assert _gone(lambda: DC.plan_active(args)) == V.GONE
    finally:
        chat_tools.set_chat_session(held.session)


def test_no_chat_in_scope_is_gone():
    assert V.request_scope() is None


@pytest.mark.parametrize("sources", [{"upload_id": "u1", "fetch_id": "f1"}, {}])
def test_both_or_neither_source_refuses_on_the_chat_path(held, sources):
    from services import chat_tools

    for call in (
        chat_tools.preview_commercial_document_values,
        chat_tools.apply_commercial_document_values,
    ):
        with pytest.raises(HTTPException) as info:
            call(
                citations=[PEAK], source_sha256=SHA, **sources
            ) if call is chat_tools.apply_commercial_document_values else call(
                citations=[PEAK], **sources
            )
        assert info.value.detail["error_kind"] == "invalid_edit_value"


def test_a_model_value_text_or_unit_that_differs_from_the_held_value_refuses(held):
    # Another number named in value_text is not in the held quote: no value, nothing taken.
    p = DC.plan_active(_args(citations=[{**PEAK, "value_text": "99"}]))
    assert p["cells"] == [] and p["unmapped"][0]["kind"] == "ambiguous_value"
    # The same quote read in another unit than the parser validated refuses outright.
    d = _gone(lambda: DC.plan_active(_args(citations=[{**PEAK, "unit": "EUR/kWh"}])))
    assert d["error_kind"] == "live_fetch_values_disagree"
    # The right number and unit onto another period, or another item, refuses.
    d = _gone(
        lambda: DC.plan_active(
            _args(citations=[{**PEAK, "field": "periods[offpeak].rate"}])
        )
    )
    assert d["error_kind"] == "live_fetch_values_disagree"
    held.store.put(
        "f4",
        held.scope,
        PROJ,
        source=SOURCE,
        values=[{**VALUES[0], "item_id": "other"}],
    )
    d = _gone(lambda: DC.plan_active(_args(fetch_id="f4")))
    assert d["error_kind"] == "live_fetch_values_disagree"
    # A PPA price from a live tariff value refuses too.
    d = _gone(
        lambda: DC.plan_active(
            _args(
                citations=[
                    {**PEAK, "target": "ppa", "entity": "ppa1", "field": "price"}
                ],
                money_year=2030,
            )
        )
    )
    assert d["error_kind"] == "live_fetch_values_disagree"


def test_a_held_value_its_quote_does_not_read_as_refuses(held):
    held.store.put(
        "f2", held.scope, PROJ, source=SOURCE, values=[{**VALUES[0], "value": 0.0726}]
    )
    d = _gone(lambda: DC.plan_active(_args(fetch_id="f2")))
    assert d["error_kind"] == "live_fetch_values_disagree"
    held.store.put(
        "f3",
        held.scope,
        PROJ,
        source=SOURCE,
        values=[{**VALUES[0], "unit": "per_kw_month"}],
    )
    d = _gone(lambda: DC.plan_active(_args(fetch_id="f3")))
    assert d["error_kind"] == "live_fetch_values_disagree"


def test_a_source_sha_that_differs_refuses(held):
    with pytest.raises(HTTPException) as info:
        DC.plan_active(_args(source_sha256="c" * 64))
    assert info.value.detail["error_kind"] == "source_changed"


def test_a_card_from_fetch_a_cannot_apply_fetch_b(held):
    from harness import edit_card
    from routers.network_document_values import CommercialValuesHttp
    from routers.network_document_values import (
        apply_commercial_document_values as route,
    )

    card_a = edit_card.preview(
        "apply_commercial_document_values", _args(), with_state=False
    )
    held.store.put(
        "fB", held.scope, PROJ, source=SOURCE, values=VALUES
    )  # same values and bytes
    before = _stored()
    body = CommercialValuesHttp(**_args(fetch_id="fB"), digest=card_a["digest"])
    with pytest.raises(HTTPException) as info:
        route(body, user=SimpleNamespace(id=held.user, email=None))
    assert info.value.detail["error_kind"] == "edit_preview_stale"
    assert _stored() == before
    assert held.store.peek("fB", held.scope, PROJ) is not None
    assert held.store.peek("f1", held.scope, PROJ) is not None


def test_no_raw_query_reaches_the_entry_the_card_or_the_provenance(held):
    raw = "secret-token=1"
    assert raw not in repr(held.store.peek("f1", held.scope, PROJ))
    cards, result, _ = _dispatch(
        held.session, "apply_commercial_document_values", _args()
    )
    assert (
        raw not in repr(cards)
        and raw not in repr(result)
        and raw not in repr(_stored()["provenance"])
    )
    assert PATH in repr(_stored()["provenance"])


def test_the_receipt_reads_not_completed_when_the_write_did_not_land(held, monkeypatch):
    real = DC.readback
    monkeypatch.setattr(
        DC, "readback", lambda args, rows: [None for _ in real(args, rows)]
    )
    cards, result, _ = _dispatch(
        held.session, "apply_commercial_document_values", _args()
    )
    assert result["_edit_receipt"]["outcome"] != "verified"


def test_the_http_route_without_a_chat_is_gone_and_checks_the_source(client, held):
    from services import chat_tools

    assert (
        client.post(
            "/api/projects/P", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    before = _stored()
    chat_tools.set_chat_session(None)
    try:
        r = client.post(
            "/api/document_values/commercial/preview",
            json={"fetch_id": "f1", "citations": [PEAK]},
        )
        assert r.status_code == 409 and r.json()["detail"] == V.GONE
        r = client.post(
            "/api/simulation/document_values/apply", json={**_args(), "digest": "x"}
        )
        assert r.status_code == 409 and r.json()["detail"] == V.GONE
        assert held.store.peek("f1", held.scope, PROJ) is not None  # still held
        assert _stored() == before  # nothing written
        for path, extra in (
            ("/api/document_values/commercial/preview", {}),
            (
                "/api/simulation/document_values/apply",
                {"source_sha256": SHA, "digest": "x"},
            ),
        ):
            for sources in ({"upload_id": "u1", "fetch_id": "f1"}, {}):
                r = client.post(path, json={"citations": [PEAK], **extra, **sources})
                assert r.status_code == 422
                assert [e["type"] for e in r.json()["detail"]] == ["invalid_edit_value"]
    finally:
        chat_tools.set_chat_session(held.session)


def test_the_store_constants_and_a_non_string_id():
    assert (V.TTL, V.MAX_VALUES, V.MAX_QUOTE_CHARS_KEPT) == (1800.0, 50, 300)
    with pytest.raises(ValueError):
        _put(_store(), fetch_id=1)


def test_a_put_purges_an_entry_expiring_exactly_now():
    clock = Clock()
    store = _store(clock)
    _put(store, fetch_id="old")
    clock.now += V.TTL
    _put(store, fetch_id="new")
    assert set(store._entries) == {"new"}


def test_a_large_value_agrees_within_its_relative_tolerance(held):
    demand = {
        "target": "tariff",
        "entity": "demand",
        "field": "periods[all].rate",
        "page": 1,
        "quote": "Demand charge 1234.5 EUR/kW/month",
        "unit": "EUR/kW/month",
    }
    value = {
        **VALUES[1],
        "value": 1234.5000000001,
        "source_value": "1234.5",
        "quote": demand["quote"],
    }
    held.store.put("f5", held.scope, PROJ, source=SOURCE, values=[value])
    (cell,) = DC.plan_active(_args(fetch_id="f5", citations=[demand]))["cells"]
    assert cell["value"] == 1234.5
    held.store.put(
        "f6", held.scope, PROJ, source=SOURCE, values=[{**value, "value": 1234.5001}]
    )
    d = _gone(lambda: DC.plan_active(_args(fetch_id="f6", citations=[demand])))
    assert d["error_kind"] == "live_fetch_values_disagree"


@pytest.mark.parametrize("part", [0, 1, 2, 3])
def test_a_stringified_missing_id_is_no_scope(part):
    parts = ["c", "u", "o", "p"]
    parts[part] = "None"
    with pytest.raises(ValueError):
        _put(_store(), scope=tuple(parts[:3]), project=parts[3])


def test_a_chat_without_an_id_has_no_scope(held):
    from services import chat_tools

    chat_tools.set_chat_session(SimpleNamespace(session_id=None))
    try:
        assert V.request_scope() is None
    finally:
        chat_tools.set_chat_session(held.session)
    assert V.request_scope() == (held.scope, PROJ)


def test_a_held_ct_per_kwh_value_applies_with_its_scale_in_the_lineage(held):
    # SCU05-CTKWH-1: the parser read 7.25 ct/kWh as 0.0725 /kWh; the citation in ct/kWh
    # agrees with it at ×1/100, and the lineage records the scale.
    quote = "Arbeitspreis Spitze 7.25 ct/kWh"
    held.store.put(
        "f5",
        held.scope,
        PROJ,
        source=SOURCE,
        values=[
            {
                **VALUES[0],
                "source_value": "7.25",
                "source_unit": "ct/kwh",
                "quote": quote,
            }
        ],
    )
    cite = {**PEAK, "quote": quote, "unit": "ct/kWh"}
    p = DC.plan_active(_args(fetch_id="f5", citations=[cite], currency="EUR"))
    (cell,) = p["cells"]
    assert (cell["value"], cell["unit"]) == (0.0725, "/kWh")
    assert (
        cell["source"]["fetch_id"],
        cell["source"]["raw_unit"],
        cell["source"]["scale"],
    ) == ("f5", "ct/kWh", "100")
    # The ct quote cited in another unit refuses the whole call, as any other disagreement.
    for unit in ("EUR/kWh", "EUR/MWh"):
        d = _gone(
            lambda unit=unit: DC.plan_active(
                _args(fetch_id="f5", citations=[{**cite, "unit": unit}], currency="EUR")
            )
        )
        assert d["error_kind"] == "live_fetch_values_disagree", unit
    # The /MWh quote read as ct/kWh is another number: it refuses, nothing is taken.
    d = _gone(
        lambda: DC.plan_active(
            _args(citations=[{**PEAK, "unit": "ct/kWh"}], currency="EUR")
        )
    )
    assert d["error_kind"] == "live_fetch_values_disagree"
