"""
The shipped (`common`) Library tariffs: EU-C09, TenneT's 2026 transport tariff
(ACM tarievenbesluit TenneT 2026, dictum table 2), as Library items every
organization sees and none can overwrite (GS-EU Part 2, slice P2d).

The bill fixture is the oracle: a direct HS customer with 10 MW contracted, a
full 2026, billed by the native tariff engine. The weighted monthly peak
(Tarievencode elektriciteit 2026 art. 3.9 lid 5) is not modelled, so the bill
names it and has no total; it is never presented as complete.
"""

from __future__ import annotations

import json
import uuid

import numpy as np
import pandas as pd
import pytest

from models import commercial as M
from services.commercial.tariff_engine import rate
from services.library import common
from services.library import items as I

HS, EHS = "nl-tennet-2026-hs", "nl-tennet-2026-ehs"
LIANDER = "nl-liander-2026-ms"


@pytest.fixture
def db(_auth_db):
    session = _auth_db[1]()
    yield session
    session.close()


@pytest.fixture
def org_id(second_identity):
    return second_identity["org_id"]


def _tariff(name: str) -> M.Tariff:
    return M.Tariff.model_validate(common.payload("tariff", name))


def _year_2026(peaks_mw: list[float]) -> pd.DataFrame:
    """Hourly 2026 import: 6 MW base, each month's peak in one hour."""
    idx = pd.date_range("2026-01-01", "2027-01-01", freq="h", inclusive="left")
    imp = pd.Series(6.0, index=idx)
    for month, peak in enumerate(peaks_mw, start=1):
        imp[idx[idx.month == month][100]] = peak
    return pd.DataFrame({"import_mw": imp, "export_mw": 0.0})


# ── the bill fixture (the gatekeeper's first test) ─────────────────────────


def test_hs_full_year_bill_fixture():
    dispatch = _year_2026([8, 8.5, 9, 9.5, 10, 10, 9, 8, 8.5, 9, 9.5, 10])
    res = rate(
        dispatch,
        _tariff(HS),
        step_hours=1.0,
        timezone=None,
        billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")),
        capacity_kw=10_000.0,
    )
    assert res.per_item["vastrecht"] == pytest.approx(2_760.00, abs=0.005)
    assert res.per_item["kw_contracted"] == pytest.approx(65.62 * 10_000, abs=0.005)
    # The weighted monthly peak is not modelled: named, and the bill has no total.
    assert res.total is None
    assert any(
        "kw_max_gewogen_per_maand" in f and "art. 3.9 lid 5" in f
        for f in res.flags["_tariff"]
    )


def test_ehs_vastrecht_is_the_annual_figure_to_the_cent_at_full_precision():
    payload = common.payload("tariff", EHS)
    monthly = next(i for i in payload["items"] if i["id"] == "vastrecht")["periods"][0][
        "rate"
    ]
    assert monthly == 12_478.96 / 12  # never rounded to cents
    res = rate(
        _year_2026([200.0] * 12),
        _tariff(EHS),
        step_hours=1.0,
        timezone=None,
        billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")),
        capacity_kw=150_000.0,
    )
    assert res.per_item["vastrecht"] == pytest.approx(12_478.96, abs=0.005)
    assert res.per_item["kw_contracted"] == pytest.approx(49.28 * 150_000, abs=0.005)


def test_a_part_year_prorates_vastrecht_by_the_engines_hours_rule():
    q1 = _year_2026([9.0] * 12).loc["2026-01-01":"2026-03-31 23:00"]
    res = rate(q1, _tariff(HS), step_hours=1.0, timezone=None, capacity_kw=10_000.0)
    assert res.per_item["vastrecht"] == pytest.approx(3 * 2_760.00 / 12, abs=0.005)
    assert "capacity_prorated_by_represented_hours" in res.notes["kw_contracted"]


def test_no_declared_contracted_capacity_is_not_established_never_billed():
    res = rate(
        _year_2026([9.0] * 12),
        _tariff(HS),
        step_hours=1.0,
        timezone=None,
        billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")),
        capacity_kw=None,
    )
    assert res.per_item["kw_contracted"] is None
    assert "capacity_not_established" in res.flags["kw_contracted"]


# ── the source cells ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name,fixed,contracted", [(EHS, 12_478.96, 49.28), (HS, 2_760.00, 65.62)]
)
def test_rates_are_the_acm_dictum_cells(name, fixed, contracted):
    meta = common.meta("tariff", name)
    assert meta["source_cells"]["vastrecht_per_year"]["value"] == fixed
    assert meta["source_cells"]["kw_contracted_per_year"]["value"] == contracted
    items = {i["id"]: i for i in common.payload("tariff", name)["items"]}
    assert items["kw_contracted"]["periods"][0]["rate"] == contracted
    assert items["vastrecht"]["periods"][0]["rate"] == fixed / 12
    assert set(items) == {"vastrecht", "kw_contracted"}


@pytest.mark.parametrize("name", [EHS, HS])
def test_meta_carries_scope_licence_validity_and_what_is_not_modelled(name):
    meta = common.meta("tariff", name)
    assert meta["scope"] == "common" and meta["source_url"].startswith(
        "https://www.acm.nl/"
    )
    assert len(meta["source_sha256"]) == 64 and meta["licence"] and meta["attribution"]
    notes = " ".join(meta["notes"])
    for needle in (
        "art. 3.9 lid 5",
        "600",
        "VAT",
        "energy tax",
        "direct",
        "per_month",
        "contracted transport capacity",
    ):
        assert needle in notes, needle
    payload = common.payload("tariff", name)
    assert (payload["jurisdiction"], payload["valid_from"], payload["valid_to"]) == (
        "NL",
        "2026-01-01",
        "2026-12-31",
    )


# ── common scope in the Library ────────────────────────────────────────────


def test_payload_hashes_are_pinned():
    for (kind, name), digest in common.PINNED.items():
        assert common.ref(kind, name).hash == digest


def test_common_items_are_listed_and_resolve_in_any_org(db, org_id):
    refs = {r.id: r for r in I.list_items(db, org_id, "tariff")}
    assert {HS, EHS} <= set(refs)
    assert I.resolve(db, org_id, refs[HS]) == common.payload("tariff", HS)
    assert I.item_meta(db, org_id, refs[HS])["scope"] == "common"
    assert I.latest_ref(db, org_id, "tariff", HS) == refs[HS]


def test_common_items_are_read_only_and_never_shadowed(db, org_id):
    with pytest.raises(I.LibraryItemCommonReadonly):
        I.put_item(db, org_id, "tariff", HS, common.payload("tariff", HS))
    payload = dict(common.payload("tariff", HS), name="mine")
    ref = I.put_item(db, org_id, "tariff", "mine", payload)
    assert ref.id == "mine"
    with pytest.raises(ValueError, match="common"):
        I.put_item(db, org_id, "tariff", "mine", payload, {"scope": "common"})


def test_a_pinned_ref_to_a_common_item_stays_resolvable_and_a_wrong_hash_is_stale(
    db, org_id
):
    ref = common.ref("tariff", HS)
    assert I.resolve(db, org_id, ref)["id"] == HS
    with pytest.raises(I.LibraryRefStale):
        I.resolve(db, org_id, ref.model_copy(update={"hash": "0" * 64}))


def test_a_pinned_ref_to_another_version_of_a_common_item_is_not_found(db, org_id):
    ref = common.ref("tariff", HS)
    with pytest.raises(I.LibraryRefNotFound, match="shipped common item"):
        I.resolve(db, org_id, ref.model_copy(update={"version": ref.version + 1}))


def test_routes_list_get_and_refuse_a_put(client):
    names = [r["id"] for r in client.get("/api/library/items/tariff").json()]
    assert HS in names and EHS in names
    got = client.get(f"/api/library/items/tariff/{HS}").json()
    assert got["meta"]["scope"] == "common" and got["payload"]["id"] == HS
    r = client.put(f"/api/library/items/tariff/{HS}", json={"payload": got["payload"]})
    assert (
        r.status_code == 409
        and r.json()["detail"]["code"] == "library_item_common_readonly"
    )


# ── LG-08: Liander 2026 MS, a complete network-tariff bill ────────────────


def _liander_trace() -> pd.DataFrame:
    """Full 2026 at 15 min: 1 MW base, +0.5 MW from 12:00 to 12:15 on the 10th of each month
    (the monthly peak, 1.5 MW, in exactly one quarter-hour)."""
    idx = pd.date_range("2026-01-01", "2027-01-01", freq="15min", inclusive="left")
    imp = pd.Series(1.0, index=idx)
    imp[(idx.day == 10) & (idx.hour == 12) & (idx.minute == 0)] = 1.5
    return pd.DataFrame({"import_mw": imp, "export_mw": 0.0})


def _bill(dispatch, step_hours, capacity_kw=1_800.0, year=2026):
    return rate(
        dispatch,
        _tariff(LIANDER),
        step_hours=step_hours,
        timezone=None,
        billing_period=(
            pd.Timestamp(f"{year}-01-01"),
            pd.Timestamp(f"{year + 1}-01-01"),
        ),
        capacity_kw=capacity_kw,
    )


def test_lg_08_01_a_15min_year_matches_the_independent_line_item_arithmetic():
    dispatch = _liander_trace()
    res = _bill(dispatch, 0.25)
    kwh = float(dispatch["import_mw"].sum() * 0.25 * 1000.0)
    expected = {
        "vastrecht": 36.75 * 12,
        "kw_contracted": 27.48 * 1_800.0,
        "kw_max": 3.57 * 1_500.0 * 12,
        "kwh_normaal": 0.0226 * kwh,
    }
    for item, euro in expected.items():
        assert res.per_item[item] == pytest.approx(euro, rel=1e-9, abs=0.005), item
    assert res.complete and res.unsupported_items == [] and not any(res.flags.values())
    assert res.total == pytest.approx(sum(expected.values()), rel=1e-9)
    # each month is billed on its own (independent monthly arithmetic)
    jan = rate(
        dispatch[dispatch.index.month == 1],
        _tariff(LIANDER),
        step_hours=0.25,
        timezone=None,
        billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2026-02-01")),
        capacity_kw=1_800.0,
    )
    jan_kwh = float(
        dispatch[dispatch.index.month == 1]["import_mw"].sum() * 0.25 * 1000.0
    )
    assert jan.per_item["kw_max"] == pytest.approx(3.57 * 1_500.0, abs=0.005)
    assert jan.per_item["kwh_normaal"] == pytest.approx(0.0226 * jan_kwh, rel=1e-9)
    assert jan.per_item["vastrecht"] == pytest.approx(36.75, abs=0.005)


def test_lg_08_01_an_hourly_trace_is_noted_as_coarser_than_the_quarter_hour_settlement():
    hourly = _liander_trace().resample("h").mean()
    res = _bill(hourly, 1.0)
    assert any(
        "resolution:dispatch_1h_settlement_0.25h" in n
        for ns in res.notes.values()
        for n in ns
    )


def test_lg_08_01_the_two_source_sheets_agree_in_ci():
    meta = common.meta("tariff", LIANDER)
    items = {i["id"]: i for i in common.payload("tariff", LIANDER)["items"]}
    cells = meta["source_cells"]
    rate_ = lambda i: items[i]["periods"][0]["rate"]  # noqa: E731
    assert rate_("vastrecht") * 12 == pytest.approx(
        cells["vastrecht_per_year"]["value"], abs=1e-9
    )
    assert "36.75 x 12 = 441" in cells["vastrecht_per_year"]["cross_check"]
    assert 2.29 * 12 == pytest.approx(
        cells["kw_contracted_per_year"]["value"], abs=1e-9
    )
    assert "2.29 x 12 = 27.48" in cells["kw_contracted_per_year"]["cross_check"]
    assert rate_("kw_contracted") == cells["kw_contracted_per_year"]["value"]
    assert rate_("kw_max") == cells["kw_max_per_month"]["value"]
    assert rate_("kwh_normaal") == cells["kwh_normaal"]["value"]
    assert (
        _tariff(LIANDER).items[2].settlement == "15min"
    )  # the canonical payload omits defaults


def test_lg_08_02_the_tso_cost_is_counted_once_and_there_is_no_tso_item():
    payload = common.payload("tariff", LIANDER)
    assert [i["id"] for i in payload["items"]] == [
        "vastrecht",
        "kw_contracted",
        "kw_max",
        "kwh_normaal",
    ]
    notes = " ".join(common.meta("tariff", LIANDER)["notes"])
    assert (
        "art. 3.7" in notes
        and "cascade" in notes
        and "never add a TenneT item" in notes
    )


def test_lg_08_03_the_eligibility_range_is_data_and_an_expired_schedule_is_flagged():
    from services.solver_service import SolverConfig
    from services.validation_service import validate_for_run
    from tests.fixtures.investment_case.edge_15min import build_edge_15min

    elig = common.meta("tariff", LIANDER)["source_cells"]["eligibility"]
    assert (
        elig["contracted_kw_exclusive_min"],
        elig["contracted_kw_inclusive_max"],
    ) == (136, 2000)
    assert elig["voltage_kv"] == "1-20"
    # The fixture models 2030, outside this 2026 tariff's validity: the commercial preflight warns.
    issues = validate_for_run(
        build_edge_15min(),
        SolverConfig(
            commercial={
                "poc_link": "import",
                "import_tariff": common.payload("tariff", LIANDER),
            }
        ),
    )
    hit = [i for i in issues if i.code == "commercial.tariff_out_of_validity"]
    assert hit and hit[0].severity == "warning" and LIANDER in str(hit[0].message)
    # Enforcing the eligibility range is the follow-up issue 08a-tariff-eligibility-preflight.md.


def test_lg_08_04_the_tennet_partial_items_keep_their_flags_and_a_none_total():
    dispatch = _year_2026([8, 8.5, 9, 9.5, 10, 10, 9, 8, 8.5, 9, 9.5, 10])
    for name in (HS, EHS):
        tariff = _tariff(name)
        assert tariff.unsupported_fields
        res = rate(
            dispatch,
            tariff,
            step_hours=1.0,
            timezone=None,
            billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")),
            capacity_kw=10_000.0,
        )
        assert res.total is None


def test_lg_08_05_scope_and_exclusions_persist_in_the_export_and_the_bill_is_complete(
    client,
):
    got = client.get(f"/api/library/items/tariff/{LIANDER}").json()
    assert got["meta"]["scope"] == "common"
    notes = " ".join(got["meta"]["notes"])
    for needle in (
        "network-tariff",
        "energy tax",
        "VAT",
        "metering",
        "connection service",
        "aansluitdienst",
    ):
        assert needle in notes, needle
    assert got["meta"]["source_cells"]["clearance_scope"]["rows"] == "58-61 only"
    assert "ODE" not in notes
    res = _bill(_liander_trace(), 0.25)
    assert (
        res.complete
        and res.total is not None
        and _tariff(LIANDER).unsupported_fields == []
    )
    # a copy of the payload carrying an unsupported weighted-peak clause is never a complete bill
    weighted = M.Tariff.model_validate(
        {
            **common.payload("tariff", LIANDER),
            "unsupported_fields": ["kw_max_gewogen (weighted peak)"],
        }
    )
    part = rate(
        _liander_trace(),
        weighted,
        step_hours=0.25,
        timezone=None,
        billing_period=(pd.Timestamp("2026-01-01"), pd.Timestamp("2027-01-01")),
        capacity_kw=1_800.0,
    )
    assert not part.complete and part.total is None
    assert part.flags["_tariff"] == ["tariff_incomplete:kw_max_gewogen (weighted peak)"]


def test_the_liander_clearance_is_scoped_to_rows_58_61_in_the_item_meta():
    meta = common.meta("tariff", LIANDER)
    assert (
        meta["source_sha256"]
        == "ca4e597803361026d5ebef0970a4b0614698540af387cfd84a99a75c190c03b6"
    )
    assert "rows 58-61" in meta["licence"] and "LG08-LIANDER" in meta["licence"]


# ── user-scoped sources never ship ─────────────────────────────────────────

USER_SCOPED = (
    "50hertz",
    "netze bw",
    "netze-bw",
    "turpe",
    "cnmc",
    "e-distribuzione",
    "arera",
    "entso-e",
    "transparency.entsoe",
    "openei",
    "urdb",
)


def test_no_user_scoped_source_is_shipped_as_common():
    for path in sorted(common.COMMON_DIR.rglob("*.json")):
        text = path.read_text("utf-8").lower()
        hits = [s for s in USER_SCOPED if s in text]
        assert not hits, f"{path.name} names user-scoped source(s) {hits}"
        assert json.loads(text)["meta"]["scope"] == "common"


def test_the_monthly_vastrecht_is_not_a_rounded_cent_value():
    for name in (EHS, HS):
        rate_ = next(
            i for i in common.payload("tariff", name)["items"] if i["id"] == "vastrecht"
        )["periods"][0]["rate"]
        assert np.isclose(
            rate_ * 12,
            common.meta("tariff", name)["source_cells"]["vastrecht_per_year"]["value"],
            rtol=0,
            atol=1e-9,
        )


# ── through the site bill on a solved network ─────────────────────────────


def test_the_site_bill_charges_the_tennet_items_and_marks_the_bill_incomplete():
    import queue
    import threading

    from services.commercial import billing as B
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation
    from tests.fixtures.investment_case import edge_15min as F

    n = F.build_edge_15min()
    n.generators.loc["grid_supply", "marginal_cost"] = 0.0
    commercial = {"poc_link": "import", "import_tariff": common.payload("tariff", HS)}
    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(commercial=commercial),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), (status, cond)
    bill = B.bill_site(n, commercial)
    res = bill.per_period[None]
    hours = len(n.snapshots) * 0.25
    p_nom_kw = (
        float(n.links.at["import", "p_nom_opt"] or n.links.at["import", "p_nom"])
        * 1000.0
    )
    assert res.per_item["kw_contracted"] == pytest.approx(
        65.62 * p_nom_kw * hours / 8760.0, rel=1e-9
    )
    assert res.per_item["vastrecht"] > 0
    assert res.total is None
    assert any(
        f.startswith("tariff_incomplete:kw_max_gewogen_per_maand") for f in bill.flags
    )


def test_a_listed_ref_dumps_as_exactly_kind_id_version_hash(db):
    """Held-tariff detection (`run_envelope._library_tariffs`) tells a shipped
    tariff from an own one by whole-ref equality, which holds only while each
    listed ref dumps as exactly these four fields. Adding a field to
    `LibraryItemRef` must fail here, not break detection silently."""
    refs = I.list_items(db, uuid.uuid4(), "tariff")
    assert refs, "the shipped tariffs are listed for every organisation"
    for ref in refs:
        assert set(ref.model_dump(mode="json")) == {"kind", "id", "version", "hash"}
    assert set(M.LibraryItemRef.model_fields) == {"kind", "id", "version", "hash"}
