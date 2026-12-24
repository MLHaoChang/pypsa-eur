"""
LG-11 slice 1: ENTSO-E day-ahead prices at their source granularity, bound to a
semantic manifest (`market_prices.parse_a44_native` / `land_native`).

Every expectation is a literal table written here from the A44 layout, never
produced by the code under test. All documents are synthetic: no real ENTSO-E
value is committed.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timedelta, UTC
from decimal import Decimal
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from services import app_secrets
from services import market_prices as M

NS = "urn:iec62325.351:tc57wg16:451-3:publicationdocument:7:3"
DE_LU = "10Y1001A1001A82H"
TOKEN = "entsoe-test-token-5d0e1c42-8f3a-4b7e-a2c1-9e6d3b7f4a10"
NOW = datetime(2026, 11, 21, tzinfo=UTC)
FIXTURE = Path(__file__).parent / "fixtures" / "entsoe" / "de_lu_2024_a44.xml.gz"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    previous, shell = os.environ.get(M.TOKEN_NAME), app_secrets._SHELL_NAMES
    os.environ.pop(M.TOKEN_NAME, None)
    app_secrets._SHELL_NAMES = frozenset()
    # LG-22: a fetch needs a guard; the audit and switches are tested in
    # test_market_prices_egress.py, these tests run the request straight through.
    guard = M._GUARD.set(lambda _zone, _year, download: download())
    yield
    M._GUARD.reset(guard)
    app_secrets._SHELL_NAMES = shell
    if previous is not None:
        os.environ[M.TOKEN_NAME] = previous


@pytest.fixture()
def db(_auth_db):
    _engine, session_local = _auth_db
    with session_local() as s:
        yield s


def z(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%MZ")


def period(start, end, res, points, curve="A01"):
    pts = "".join(
        f"<Point><position>{p}</position><price.amount>{v}</price.amount></Point>"
        for p, v in points
    )
    return (
        "<TimeSeries><mRID>1</mRID>"
        "<contract_MarketAgreement.type>A01</contract_MarketAgreement.type>"
        f'<in_Domain.mRID codingScheme="A01">{DE_LU}</in_Domain.mRID>'
        f'<out_Domain.mRID codingScheme="A01">{DE_LU}</out_Domain.mRID>'
        "<currency_Unit.name>EUR</currency_Unit.name>"
        "<price_Measure_Unit.name>MWH</price_Measure_Unit.name>"
        f"<curveType>{curve}</curveType><Period><timeInterval><start>{z(start)}</start>"
        f"<end>{z(end)}</end></timeInterval><resolution>{res}</resolution>{pts}"
        "</Period></TimeSeries>"
    )


def doc(*series, mrid="DOC-1", rev="1", created="2024-01-01T10:00:00Z", ns=NS):
    return (
        f'<?xml version="1.0" encoding="utf-8"?><Publication_MarketDocument xmlns="{ns}">'
        f"<mRID>{mrid}</mRID><revisionNumber>{rev}</revisionNumber><type>A44</type>"
        f"<createdDateTime>{created}</createdDateTime>{''.join(series)}"
        "</Publication_MarketDocument>"
    ).encode()


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def native(xml, **kw):
    return M.parse_a44_native(xml, "DE-LU", 2024, require_complete=False, **kw)


def refused(xml, **kw):
    with pytest.raises(M.MarketPriceError) as e:
        native(xml, **kw)
    return e.value


# ── LG-11-01: labels, durations ────────────────────────────────────────────


def test_lg_11_01_interval_start_labels_and_quarter_hour_duration():
    day = utc(2024, 1, 10, 23)  # the delivery day 11 Jan starts 23:00Z (CET)
    pts = [(1, "10.5"), (2, "11.25"), (3, "-0.5"), (4, "12")]
    got = native(doc(period(day, day + timedelta(hours=1), "PT15M", pts)))
    assert got.resolution == "PT15M"
    # explicit independent table: interval START labels, UTC
    expect = {
        "2024-01-10T23:00:00": 10.5,
        "2024-01-10T23:15:00": 11.25,
        "2024-01-10T23:30:00": -0.5,
        "2024-01-10T23:45:00": 12.0,
    }
    assert {t.strftime("%Y-%m-%dT%H:%M:%S"): v for t, v in got.series.items()} == expect
    assert str(got.series.index.tz) == "UTC"
    assert got.series.index.freq is None or got.series.index.freq == pd.Timedelta(
        "15min"
    )


# ── LG-11-02: DST days and negative prices ─────────────────────────────────


@pytest.mark.parametrize(
    "start,end,quarters",
    [
        (utc(2024, 3, 30, 23), utc(2024, 3, 31, 22), 92),  # CET→CEST: 23 h
        (utc(2024, 10, 26, 22), utc(2024, 10, 27, 23), 100),  # CEST→CET: 25 h
    ],
)
def test_lg_11_02_dst_days_have_92_and_100_quarter_hours_and_keep_negatives(
    start, end, quarters
):
    prices = [(p, str(p - 50)) for p in range(1, quarters + 1)]  # -49 … positive
    got = native(doc(period(start, end, "PT15M", prices)))
    assert len(got.series) == quarters
    assert got.series.index.is_unique and got.series.index.is_monotonic_increasing
    expected_ts = [start + timedelta(minutes=15 * i) for i in range(quarters)]
    assert [t.to_pydatetime() for t in got.series.index] == expected_ts
    assert list(got.series.values) == [float(p - 50) for p in range(1, quarters + 1)]
    assert got.series.min() == -49.0


# ── H2: curve and structure refusals ───────────────────────────────────────


def test_a03_repeats_the_previous_price_and_a01_gap_refuses():
    s = utc(2024, 1, 10, 23)
    e = s + timedelta(hours=1)
    ok = native(doc(period(s, e, "PT15M", [(1, "5"), (3, "7")], curve="A03")))
    assert list(ok.series.values) == [5.0, 5.0, 7.0, 7.0]
    assert refused(doc(period(s, e, "PT15M", [(1, "5"), (3, "7")], curve="A01")))


def test_unknown_curve_duplicate_position_and_position_beyond_count_refuse():
    s = utc(2024, 1, 10, 23)
    e = s + timedelta(hours=1)
    pts = [(1, "1"), (2, "2"), (3, "3"), (4, "4")]
    assert refused(doc(period(s, e, "PT15M", pts, curve="A02")))
    assert refused(doc(period(s, e, "PT15M", pts + [(2, "9")])))
    assert refused(doc(period(s, e, "PT15M", pts + [(5, "9")])))


def test_overlapping_series_refuse():
    s = utc(2024, 1, 10, 23)
    a = period(s, s + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)])
    b = period(
        s + timedelta(minutes=30),
        s + timedelta(minutes=90),
        "PT15M",
        [(1, 1), (2, 2), (3, 3), (4, 4)],
    )
    assert refused(doc(a, b))


def test_hourly_then_quarter_hourly_holds_the_hourly_price_per_quarter():
    s = utc(2024, 1, 10, 23)
    hourly = period(s, s + timedelta(hours=2), "PT60M", [(1, "10.5"), (2, "-3")])
    quarter = period(
        s + timedelta(hours=2),
        s + timedelta(hours=3),
        "PT15M",
        [(1, "1"), (2, "2"), (3, "3"), (4, "4")],
    )
    got = native(doc(hourly, quarter))
    assert got.resolution == "PT15M" and got.held is True
    # literal table: each hourly price copied to its 4 quarter-hours, nothing averaged
    assert list(got.series.values) == [10.5] * 4 + [-3.0] * 4 + [1.0, 2.0, 3.0, 4.0]
    assert [t.to_pydatetime() for t in got.series.index] == [
        s + timedelta(minutes=15 * i) for i in range(12)
    ]
    assert got.segments == [
        {"from": "2024-01-10T23:00Z", "to": "2024-01-11T01:00Z", "resolution": "PT1H"},
        {"from": "2024-01-11T01:00Z", "to": "2024-01-11T02:00Z", "resolution": "PT15M"},
    ]


def test_quarter_then_hourly_and_cross_resolution_overlap_refuse():
    s = utc(2024, 1, 10, 23)
    quarter = period(
        s, s + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)]
    )
    hourly_after = period(
        s + timedelta(hours=1), s + timedelta(hours=2), "PT60M", [(1, 9)]
    )
    assert refused(doc(quarter, hourly_after)).message == (
        "ENTSO-E sent a coarser price period after a finer one."
    )
    hourly_over = period(
        s - timedelta(hours=1), s + timedelta(hours=1), "PT60M", [(1, 8), (2, 9)]
    )
    assert refused(doc(hourly_over, quarter)).message == (
        "ENTSO-E sent overlapping price periods."
    )


def test_wrong_zone_wrong_product_and_wrong_currency_refuse():
    s = utc(2024, 1, 10, 23)
    base = period(s, s + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)])
    assert refused(doc(base.replace(DE_LU, "10YFR-RTE------C")))  # other zone
    assert refused(  # a different market agreement than day-ahead (A01)
        doc(
            base.replace(
                "<contract_MarketAgreement.type>A01",
                "<contract_MarketAgreement.type>A07",
            )
        )
    )
    assert refused(
        doc(base.replace("<currency_Unit.name>EUR", "<currency_Unit.name>GBP"))
    )
    # a missing marker is not assumed to be day-ahead either
    assert refused(
        doc(
            base.replace(
                "<contract_MarketAgreement.type>A01</contract_MarketAgreement.type>", ""
            )
        )
    )


def test_a_full_year_must_be_complete_when_required():
    s = utc(2024, 1, 1)
    short = doc(
        period(s, s + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)])
    )
    with pytest.raises(M.MarketPriceError) as e:
        M.parse_a44_native(short, "DE-LU", 2024)
    assert e.value.kind == "incomplete"


def full_year_doc(price, rev="1", mrid="DOC-1"):
    """A synthetic complete 2024 in 15-min steps, one TimeSeries per UTC day."""
    out, day = [], utc(2024, 1, 1)
    while day < utc(2025, 1, 1):
        n = 96
        out.append(
            period(
                day,
                day + timedelta(days=1),
                "PT15M",
                [(p, price(day, p)) for p in range(1, n + 1)],
            )
        )
        day += timedelta(days=1)
    return doc(*out, rev=rev, mrid=mrid)


def sine(day, p):
    return round(40 + 30 * np.sin((day.timetuple().tm_yday * 96 + p) / 17), 3)


def test_full_year_parses_complete_with_revision_facts():
    xml = full_year_doc(sine)
    got = M.parse_a44_native(xml, "DE-LU", 2024)
    assert len(got.series) == 366 * 96
    rev = got.revision
    assert rev["mrid"] == "DOC-1" and rev["revision_number"] == "1"
    assert rev["created"] == "2024-01-01T10:00:00Z"
    assert rev["sha256"] == hashlib.sha256(xml).hexdigest()


# ── LG-11-03: product and node cannot be confused at bind time ─────────────


class Replay:
    def __init__(self, body):
        self.body = body
        self.calls = 0

        def handler(req):
            self.calls += 1
            return httpx.Response(200, content=self.body)

        self.transport = httpx.MockTransport(handler)


def land(db, org, tmp_path, body, **kw):
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    return M.land_native(
        db,
        org,
        "DE-LU",
        2024,
        transport=Replay(body).transport,
        now=NOW,
        root=tmp_path,
        **kw,
    )


def test_lg_11_03_landed_series_is_bound_as_day_ahead_for_its_zone_only(
    db, seeded_identity, tmp_path
):
    from services.library import series_semantics as SS

    org = seeded_identity["org_id"]
    ref, fetched = land(db, org, tmp_path, full_year_doc(sine))
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert (m.product, m.node, m.unit, m.currency) == (
        "day_ahead",
        "DE-LU",
        "EUR/MWh",
        "EUR",
    )
    assert (m.interval_label, m.resolution, m.timezone, m.basis) == (
        "period_start",
        "PT15M",
        "UTC",
        "nominal",
    )
    assert m.revision.source_id == "ENTSOE-DA" and m.revision.resource_sha256
    assert SS.monetary_refusal(m, currency="EUR", product="day_ahead") is None
    assert SS.monetary_refusal(m, currency="EUR", product="reserve_capacity")
    assert SS.monetary_refusal(m, currency="USD", product="day_ahead")


# ── LG-11-04: consumer and independent cashflow ────────────────────────────


def test_lg_11_04_quarter_hour_cost_matches_decimal_oracle_on_native_and_hourly_axes(
    db, seeded_identity, tmp_path
):
    from services.commercial import lp_bindings as LB
    from services.library import series_store as S

    org = seeded_identity["org_id"]
    xml = full_year_doc(sine)
    ref, _ = land(db, org, tmp_path, xml)
    series = S.resolve(db, org, ref, root=tmp_path)
    # independent table: the first day's quarter-hour prices from the literal formula
    day = utc(2024, 3, 5)
    prices = [Decimal(str(sine(day, p))) for p in range(1, 97)]
    energy = Decimal("0.25")  # a fixed 0.25 MWh in every quarter hour
    expected = sum(p * energy for p in prices)

    q = pd.date_range("2024-03-05", periods=96, freq="15min")
    native_axis = LB.align_to_snapshots(series, q, timezone="UTC")
    got = sum(Decimal(str(round(v, 3))) * energy for v in native_axis)
    assert got == expected

    h = pd.date_range("2024-03-05", periods=24, freq="h")
    hourly = LB.align_to_snapshots(
        series, h, timezone="UTC"
    )  # explicit mean over 4 steps
    got_h = sum(Decimal(str(float(v))) * Decimal("1") for v in hourly)  # 1 MWh per hour
    assert abs(got_h - expected) < Decimal("0.0001")


# ── LG-11-05: a revised edition is a new version; pins keep their bytes ────


def test_lg_11_05_revised_document_is_a_new_version_and_the_pin_keeps_its_bytes(
    db, seeded_identity, tmp_path
):
    from services.library import series_semantics as SS, series_store as S

    org = seeded_identity["org_id"]
    first, _ = land(db, org, tmp_path, full_year_doc(sine, rev="1"))
    before = S.resolve(db, org, first, root=tmp_path).copy()
    # a complete year is cached; a later re-fetch is a new document
    M._native_cache_file("DE-LU", 2024).unlink()
    revised, _ = land(
        db, org, tmp_path, full_year_doc(lambda d, p: sine(d, p) + 1, rev="2")
    )
    assert revised.version > first.version and revised.hash != first.hash
    assert revised.semantics.version >= 1
    assert SS.resolve(db, org, revised, root=tmp_path).revision.edition != (
        SS.resolve(db, org, first, root=tmp_path).revision.edition
    )
    again = S.resolve(db, org, first, root=tmp_path)  # the pinned ref
    pd.testing.assert_series_equal(before, again)
    # the same document again changes nothing
    M._native_cache_file("DE-LU", 2024).unlink()
    same, _ = land(db, org, tmp_path, full_year_doc(sine, rev="1"))
    assert same.hash == first.hash  # identical numbers
    again2, _ = land(db, org, tmp_path, full_year_doc(sine, rev="1"))
    assert again2 == same  # a repeat of the same fetch adds no version


# ── H3: the default path is byte-identical ─────────────────────────────────


def test_default_path_values_and_meta_are_pinned_by_literal_hashes():
    x = gzip.open(FIXTURE).read()
    s, notes = M.parse_a44(x, "DE-LU", 2024)
    assert hashlib.sha256(s.to_numpy().astype("<f8").tobytes()).hexdigest() == (
        "d8013ab0cd084e469909098ccd7db7d9a02f42849c6fd92bb72b35b61c02541e"
    )
    meta = M.series_meta("DE-LU", 2024, notes, "2026-11-21")
    assert hashlib.sha256(json.dumps(meta).encode()).hexdigest() == (
        "a98c44f70d9ae51ce1a40d3417d7177764730437aafdf051e2d3c43b6ec7f992"
    )


# ── H4: the production caller (route) ──────────────────────────────────────


def test_route_native_flag_defaults_off_and_a_default_response_names_no_resolution():
    from routers import market_prices as R

    assert R.DayAheadIn(zone="DE-LU", year=2024).native is False
    out = R.DayAheadOut.model_fields
    assert out["resolution"].default is None and out["held"].default is False


# ── H7: guards the mutant run found unpinned ───────────────────────────────


def test_acknowledgement_and_empty_documents_are_no_data():
    ack = (
        f'<?xml version="1.0" encoding="utf-8"?><Acknowledgement_MarketDocument xmlns="{NS}">'
        "<mRID>x</mRID></Acknowledgement_MarketDocument>"
    ).encode()
    assert refused(ack).kind == "no_data"
    assert refused(doc()).kind == "no_data"  # a price list with no series


def test_only_the_requested_year_is_kept():
    s = utc(2023, 12, 31, 23)  # first hour belongs to 2023
    got = native(
        doc(period(s, s + timedelta(hours=2), "PT15M", [(p, p) for p in range(1, 9)]))
    )
    assert got.series.index[0].to_pydatetime() == utc(2024, 1, 1)
    assert list(got.series.values) == [5.0, 6.0, 7.0, 8.0]


def test_a_complete_year_is_cached_and_no_token_is_refused(
    db, seeded_identity, tmp_path
):
    org = seeded_identity["org_id"]
    with pytest.raises(M.MarketPriceError) as e:
        M.land_native(db, org, "DE-LU", 2024, now=NOW, root=tmp_path)
    assert e.value.kind == "no_token"
    rep = Replay(full_year_doc(sine))
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    for _ in range(2):
        M.land_native(
            db, org, "DE-LU", 2024, transport=rep.transport, now=NOW, root=tmp_path
        )
    assert rep.calls == 1


def _four(s, **over):
    base = period(s, s + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)])
    for a, b in over.items():
        base = base.replace(*b) if isinstance(b, tuple) else base
    return base


def test_unit_resolution_ragged_period_first_price_and_finite_refuse():
    s = utc(2024, 1, 10, 23)
    base = _four(s)
    assert refused(
        doc(
            base.replace("<price_Measure_Unit.name>MWH", "<price_Measure_Unit.name>KWH")
        )
    )
    assert refused(doc(base.replace("PT15M</resolution>", "PT10M</resolution>")))
    ragged = period(s, s + timedelta(minutes=50), "PT15M", [(1, 1), (2, 2), (3, 3)])
    assert refused(doc(ragged))
    empty = period(s, s, "PT15M", [])
    assert refused(doc(empty))
    assert refused(
        doc(
            period(
                s,
                s + timedelta(hours=1),
                "PT15M",
                [(2, 2), (3, 3), (4, 4)],
                curve="A03",
            )
        )
    )
    assert refused(
        doc(
            period(
                s, s + timedelta(hours=1), "PT15M", [(1, "nan"), (2, 2), (3, 3), (4, 4)]
            )
        )
    )
    assert refused(
        doc(
            period(s, s + timedelta(hours=1), "PT15M", [(0, 1), (1, 1), (2, 2), (3, 3)])
        )
    )


def test_a_missing_curve_type_is_a_complete_curve_not_a_repeating_one():
    s = utc(2024, 1, 10, 23)
    base = period(s, s + timedelta(hours=1), "PT15M", [(1, 1), (3, 3)])
    nocurve = base.replace("<curveType>A01</curveType>", "")
    assert refused(doc(nocurve))


def test_a_damaged_native_cache_is_refetched(db, seeded_identity, tmp_path):
    org = seeded_identity["org_id"]
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    body = full_year_doc(sine)
    rep = Replay(body)
    M.land_native(
        db, org, "DE-LU", 2024, transport=rep.transport, now=NOW, root=tmp_path
    )
    path = M._native_cache_file("DE-LU", 2024)
    good = json.loads(path.read_text())
    for bad in (
        {**good, "version": 99},
        {**good, "zone": "FR"},
        {**good, "year": 2023},
        {**good, "values": good["values"][:-1]},
        {**good, "values": [float("nan")] + good["values"][1:]},
    ):
        path.write_text(json.dumps(bad))
        assert M._read_native_cache("DE-LU", 2024) is None
    path.write_text(json.dumps(good))
    assert M._read_native_cache("DE-LU", 2024) is not None


# ── GK B (104) review of #2906: N2 route, N3 messages, N4 edition, H3 stored ──


def test_default_landing_pins_the_stored_index_and_meta(db, seeded_identity, tmp_path):
    from db.models import LibraryItem

    org = seeded_identity["org_id"]
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    ref, _ = M.land(
        db,
        org,
        "DE-LU",
        2024,
        transport=Replay(gzip.open(FIXTURE).read()).transport,
        now=NOW,
        root=tmp_path,
    )
    (row,) = db.query(LibraryItem).filter_by(org_id=org, name=ref.id).all()
    # identical before and after LG-11 (checked against master's market_prices.py)
    assert (
        ref.hash == "aff7e6dd05bdcb808d4e0f50318fb75e760a14c1f98c91dbaf306b7e24736679"
    )
    assert hashlib.sha256(row.meta_json.encode()).hexdigest() == (
        "671bf106be4420357f04c15084a62d3e9d63fed39b4242945486c56d049e260b"
    )
    assert ref.semantics is None


def test_past_count_positions_refuse_with_the_outside_period_message():
    s = utc(2024, 1, 10, 23)
    e = s + timedelta(hours=1)
    msg = "ENTSO-E sent a price outside its period."
    # A03 repeats gaps, so only the beyond-count guard can refuse this
    assert (
        refused(
            doc(period(s, e, "PT15M", [(1, 1), (2, 2), (5, 5)], curve="A03"))
        ).message
        == msg
    )
    # A01 {1,2,3,5}: position 5 is refused as outside, before any gap is counted
    assert (
        refused(doc(period(s, e, "PT15M", [(1, 1), (2, 2), (3, 3), (5, 5)]))).message
        == msg
    )
    assert (
        refused(
            doc(period(s, e, "PT15M", [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)]))
        ).message
        == msg
    )


def _edition(xml, fetched="2026-11-21"):
    return M.native_semantics("DE-LU", 2024, native(xml), fetched)["revision"][
        "edition"
    ]


def test_edition_text_is_pinned_and_each_part_changes_it():
    s = utc(2024, 1, 10, 23)
    pts = [(1, 1), (2, 2), (3, 3), (4, 4)]
    body = period(s, s + timedelta(hours=1), "PT15M", pts)
    xml = doc(body)
    assert _edition(xml) == (
        "fetched 2026-11-21; mRID DOC-1; revision 1; created 2024-01-01T10:00:00Z; "
        f"sha256 {hashlib.sha256(xml).hexdigest()}"
    )
    base = _edition(xml)
    assert _edition(xml, fetched="2026-11-22") != base
    for kw in ({"mrid": "DOC-2"}, {"rev": "2"}, {"created": "2024-01-02T10:00:00Z"}):
        other = doc(body, **kw)
        assert list(native(other).series.values) == list(native(xml).series.values)
        assert _edition(other) != base


def _route(db, seeded_identity, tmp_path, monkeypatch, native_flag):
    import routers.market_prices as R
    from tests.test_market_prices_routes import _project, _user

    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    calls = {"native": 0, "hourly": 0}
    real_native, real_hourly = M.day_ahead_native, M.day_ahead

    def n(*a, **k):
        calls["native"] += 1
        return real_native(*a, transport=Replay(full_year_doc(sine)).transport, **k)

    def h(*a, **k):
        calls["hourly"] += 1
        return real_hourly(
            *a, transport=Replay(gzip.open(FIXTURE).read()).transport, **k
        )

    monkeypatch.setattr(M, "day_ahead_native", n)
    monkeypatch.setattr(M, "day_ahead", h)
    out = R.post_day_ahead(
        body=R.DayAheadIn(zone="DE-LU", year=2024, native=native_flag),
        project=_project(tmp_path, seeded_identity["org_id"]),
        db=db,
        user=_user(db, seeded_identity),
    )
    return out, calls


def test_route_native_true_fetches_native_and_stores_the_bound_series(
    db, seeded_identity, tmp_path, monkeypatch
):
    from services.library import series_semantics as SS

    out, calls = _route(db, seeded_identity, tmp_path, monkeypatch, True)
    assert calls == {"native": 1, "hourly": 0}
    assert (out.resolution, out.held) == ("PT15M", False)
    assert out.ref.id == "entsoe_da_DE-LU_2024_native" and out.ref.semantics is not None
    m = SS.resolve(db, seeded_identity["org_id"], out.ref)
    assert (m.resolution, m.product, m.node) == ("PT15M", "day_ahead", "DE-LU")
    from services.library import series_store

    assert out.label == "DE-LU day-ahead 2024 (PT15M)"
    assert (
        out.label
        == series_store.series_meta(db, seeded_identity["org_id"], out.ref)["label"]
    )


def test_route_native_false_is_the_unchanged_hourly_landing(
    db, seeded_identity, tmp_path, monkeypatch
):
    out, calls = _route(db, seeded_identity, tmp_path, monkeypatch, False)
    assert calls == {"native": 0, "hourly": 1}
    assert (out.resolution, out.held) == (None, False)
    assert out.ref.id == "entsoe_da_DE-LU_2024" and out.ref.semantics is None


def test_route_native_must_be_a_real_boolean():
    import routers.market_prices as R
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        R.DayAheadIn(zone="DE-LU", year=2024, native="yes")
    with pytest.raises(ValidationError):
        R.DayAheadIn(zone="DE-LU", year=2024, native=1)


# ── D1–D5 (GK B N1 design): the 1 Oct 2025 go-live ─────────────────────────


def _go_live_doc():
    """Local 29-30 Sep 2025 hourly (CEST), local 1 Oct 2025 quarter-hourly."""
    h0, boundary = utc(2025, 9, 29, 22), utc(2025, 9, 30, 22)
    hourly = period(h0, boundary, "PT60M", [(p, 100 + p) for p in range(1, 25)])
    quarter = period(
        boundary,
        boundary + timedelta(days=1),
        "PT15M",
        [(p, 200 + p) for p in range(1, 97)],
    )
    return doc(hourly, quarter)


def test_d1_d2_boundary_day_table_and_stated_hold():
    got = M.parse_a44_native(_go_live_doc(), "DE-LU", 2025, require_complete=False)
    assert got.resolution == "PT15M" and got.held is True
    assert got.segments == [
        {"from": "2025-09-29T22:00Z", "to": "2025-09-30T22:00Z", "resolution": "PT1H"},
        {"from": "2025-09-30T22:00Z", "to": "2025-10-01T22:00Z", "resolution": "PT15M"},
    ]
    assert len(got.series) == 24 * 4 + 96
    v = got.series
    # D1: grouping the held part back to hours reproduces the source prices exactly
    held = v[v.index < pd.Timestamp("2025-09-30T22:00Z")]
    per_hour = [list(held.values[i * 4 : i * 4 + 4]) for i in range(24)]
    assert per_hour == [[100.0 + h + 1] * 4 for h in range(24)]
    # and the quarter-hour part equals the source points
    assert list(v[v.index >= pd.Timestamp("2025-09-30T22:00Z")].values) == [
        200.0 + p for p in range(1, 97)
    ]
    # D2: the statement names the boundary instant in UTC
    text = M._hold_text(got)
    assert text == "PT1H prices held per PT15M interval before 2025-09-30T22:00Z"
    fields = M.native_semantics("DE-LU", 2025, got, "2026-11-21")
    assert fields["resolution"] == "PT15M"
    assert text in fields["revision"]["locator"]
    assert '"from":"2025-09-29T22:00Z"' in fields["revision"]["locator"]
    meta = M.native_meta("DE-LU", 2025, got, "2026-11-21")
    assert text in meta["notes"]
    assert (
        "source_segments:PT1H 2025-09-29T22:00Z/2025-09-30T22:00Z, PT15M 2025-09-30T22:00Z/2025-10-01T22:00Z"
        in meta["notes"]
    )


def test_d3_uniform_years_carry_no_segments_and_no_hold():
    uniform = M.parse_a44_native(full_year_doc(sine), "DE-LU", 2024)
    assert uniform.segments is None and uniform.held is False
    s = utc(2024, 1, 10, 23)
    h = native(doc(period(s, s + timedelta(hours=2), "PT60M", [(1, 1), (2, 2)])))
    assert h.resolution == "PT1H" and h.segments is None and not h.held
    assert list(h.series.values) == [1.0, 2.0]  # nothing held, nothing added
    meta = M.native_meta("DE-LU", 2024, h, "2026-11-21")
    assert not any(n.startswith(("source_segments", "PT")) for n in meta["notes"])
    assert (
        "source segments"
        not in M.native_semantics("DE-LU", 2024, h, "x")["revision"]["locator"]
    )


def test_a_period_outside_the_year_does_not_make_the_year_mixed():
    s = utc(2023, 12, 31, 22)  # a PT60M day before 2024, then PT60M inside
    got = native(
        doc(period(s, s + timedelta(hours=4), "PT60M", [(p, p) for p in range(1, 5)]))
    )
    assert got.segments is None and got.resolution == "PT1H"
    q = utc(2023, 12, 31, 23)  # quarter-hours before the year start, hourly after
    d = doc(
        period(q, q + timedelta(hours=1), "PT15M", [(p, p) for p in range(1, 5)]),
        period(
            q + timedelta(hours=1), q + timedelta(hours=3), "PT60M", [(1, 7), (2, 8)]
        ),
    )
    with pytest.raises(M.MarketPriceError):
        native(d)  # still a coarser period after a finer one: refused whole


def test_d5_held_hourly_cost_equals_hourly_price_times_hourly_energy():
    got = M.parse_a44_native(_go_live_doc(), "DE-LU", 2025, require_complete=False)
    energy_h = Decimal("2")  # 2 MWh in every hour = 0.5 MWh per quarter
    hourly = sum(Decimal(100 + p) * energy_h for p in range(1, 25))
    held = got.series[got.series.index < pd.Timestamp("2025-09-30T22:00Z")]
    quarter = sum(Decimal(str(v)) * Decimal("0.5") for v in held.values)
    assert quarter == hourly


def test_a_mixed_year_lands_as_one_pt15m_series_with_the_stated_hold(
    db, seeded_identity, tmp_path
):
    from services.library import series_semantics as SS

    org = seeded_identity["org_id"]
    boundary = utc(2025, 9, 30, 22)
    n_hours = int((boundary - utc(2025, 1, 1)) / timedelta(hours=1))
    n_quarters = int((utc(2026, 1, 1) - boundary) / timedelta(minutes=15))
    xml = doc(
        period(
            utc(2025, 1, 1),
            boundary,
            "PT60M",
            [(p, 50 + p % 7) for p in range(1, n_hours + 1)],
        ),
        period(
            boundary,
            utc(2026, 1, 1),
            "PT15M",
            [(p, 300 + p % 5) for p in range(1, n_quarters + 1)],
        ),
    )
    d = M.parse_a44_native(xml, "DE-LU", 2025)
    assert len(d.series) == 8760 * 4 and d.series.index.is_unique
    ref = M.store_native(db, org, "DE-LU", 2025, d, "2026-11-21", root=tmp_path)
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert m.resolution == "PT15M"
    assert "PT1H prices held per PT15M interval before" in m.revision.locator


# ── GK B (104) review #2: E1 cache, E2 in-year filter, route held, 422 pair ──


def mixed_2025_doc():
    boundary = utc(2025, 9, 30, 22)
    n_hours = int((boundary - utc(2025, 1, 1)) / timedelta(hours=1))
    n_quarters = int((utc(2026, 1, 1) - boundary) / timedelta(minutes=15))
    return doc(
        period(
            utc(2025, 1, 1),
            boundary,
            "PT60M",
            [(p, 50 + p % 7) for p in range(1, n_hours + 1)],
        ),
        period(
            boundary,
            utc(2026, 1, 1),
            "PT15M",
            [(p, 300 + p % 5) for p in range(1, n_quarters + 1)],
        ),
    )


def test_e1_a_mixed_year_round_trips_through_the_cache(db, seeded_identity, tmp_path):
    org = seeded_identity["org_id"]
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    rep = Replay(mixed_2025_doc())
    ref1, _ = M.land_native(
        db, org, "DE-LU", 2025, transport=rep.transport, now=NOW, root=tmp_path
    )
    fresh = M.parse_a44_native(mixed_2025_doc(), "DE-LU", 2025)
    cached, fetched = M._read_native_cache("DE-LU", 2025)
    assert fetched == "2026-11-21" and cached.held is True
    assert (
        cached.segments
        == fresh.segments
        == [
            {
                "from": "2025-01-01T00:00Z",
                "to": "2025-09-30T22:00Z",
                "resolution": "PT1H",
            },
            {
                "from": "2025-09-30T22:00Z",
                "to": "2026-01-01T00:00Z",
                "resolution": "PT15M",
            },
        ]
    )
    pd.testing.assert_series_equal(cached.series, fresh.series, check_freq=False)
    assert cached.revision == fresh.revision
    ref2, _ = M.land_native(
        db, org, "DE-LU", 2025, transport=Replay(b"x").transport, now=NOW, root=tmp_path
    )
    assert rep.calls == 1 and ref2 == ref1  # from the cache, same bound result


@pytest.mark.parametrize(
    "segments",
    ["PT1H", ["PT1H"], [{"from": "a", "to": "b"}], {"from": "a"}],
)
def test_e1_a_corrupt_segments_entry_means_refetch(
    db, seeded_identity, tmp_path, segments
):
    org = seeded_identity["org_id"]
    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    M.land_native(
        db,
        org,
        "DE-LU",
        2025,
        transport=Replay(mixed_2025_doc()).transport,
        now=NOW,
        root=tmp_path,
    )
    path = M._native_cache_file("DE-LU", 2025)
    good = json.loads(path.read_text())
    assert M._read_native_cache("DE-LU", 2025) is not None
    path.write_text(json.dumps({**good, "segments": segments}))
    assert M._read_native_cache("DE-LU", 2025) is None


def test_e2_cet_local_mixed_year_clips_segments_to_the_year():
    cet_start = utc(2024, 12, 31, 23)  # local 1 Jan 2025 00:00
    boundary = utc(2025, 9, 30, 22)  # local 1 Oct 2025 00:00
    n_h = int((boundary - cet_start) / timedelta(hours=1))
    d = doc(
        period(cet_start, boundary, "PT60M", [(p, p) for p in range(1, n_h + 1)]),
        period(
            boundary,
            utc(2026, 1, 1, 1),
            "PT15M",
            [
                (p, 1000 + p)
                for p in range(
                    1, int((utc(2026, 1, 1, 1) - boundary) / timedelta(minutes=15)) + 1
                )
            ],
        ),
    )
    got = M.parse_a44_native(d, "DE-LU", 2025, require_complete=False)
    assert got.segments == [  # crosses lo (clipped up) and crosses hi (clipped down)
        {"from": "2025-01-01T00:00Z", "to": "2025-09-30T22:00Z", "resolution": "PT1H"},
        {"from": "2025-09-30T22:00Z", "to": "2026-01-01T00:00Z", "resolution": "PT15M"},
    ]
    assert got.series.index[0].to_pydatetime() == utc(2025, 1, 1)
    assert got.series.index[-1].to_pydatetime() == utc(2025, 12, 31, 23, 45)
    assert len(got.series) == 8760 * 4
    # the first kept hourly price is the SECOND source hour (the first is before the year)
    assert list(got.series.values[:4]) == [2.0] * 4


def test_e2_periods_wholly_outside_the_year_do_not_mix_it():
    q = utc(2025, 1, 1)
    quarter = period(
        q, q + timedelta(hours=1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)]
    )
    before = period(utc(2024, 12, 31, 23), q, "PT60M", [(1, 9)])  # ends exactly at lo
    got = M.parse_a44_native(
        doc(before, quarter), "DE-LU", 2025, require_complete=False
    )
    assert got.segments is None and got.held is False and got.resolution == "PT15M"
    assert list(got.series.values) == [1.0, 2.0, 3.0, 4.0]
    # a hourly year followed by a finer period starting exactly at hi
    hourly = period(utc(2025, 12, 31, 22), utc(2026, 1, 1), "PT60M", [(1, 5), (2, 6)])
    after = period(
        utc(2026, 1, 1), utc(2026, 1, 1, 1), "PT15M", [(1, 1), (2, 2), (3, 3), (4, 4)]
    )
    got = M.parse_a44_native(doc(hourly, after), "DE-LU", 2025, require_complete=False)
    assert (
        got.segments is None
        and got.resolution == "PT1H"
        and list(got.series.values) == [5.0, 6.0]
    )


def test_route_native_true_reports_held_for_a_mixed_year(
    db, seeded_identity, tmp_path, monkeypatch
):
    import routers.market_prices as R
    from tests.test_market_prices_routes import _project, _user

    app_secrets.set_secret(M.TOKEN_NAME, TOKEN)
    real = M.day_ahead_native
    monkeypatch.setattr(
        M,
        "day_ahead_native",
        lambda *a, **k: real(*a, transport=Replay(mixed_2025_doc()).transport, **k),
    )
    out = R.post_day_ahead(
        body=R.DayAheadIn(zone="DE-LU", year=2025, native=True),
        project=_project(tmp_path, seeded_identity["org_id"]),
        db=db,
        user=_user(db, seeded_identity),
    )
    assert (out.resolution, out.held) == ("PT15M", True)


@pytest.mark.parametrize("native", ["yes", 1, "true"])
def test_http_native_must_be_a_json_boolean(client, api_project, native):
    name = api_project("lg11")
    r = client.post(
        f"/api/projects/{name}/market-prices/day-ahead",
        json={"zone": "DE-LU", "year": 2024, "native": native},
    )
    assert r.status_code == 422


def test_adjacent_periods_of_one_resolution_form_one_segment():
    s = utc(2025, 1, 1)
    h1 = period(s, s + timedelta(hours=2), "PT60M", [(1, 1), (2, 2)])
    h2 = period(
        s + timedelta(hours=2), s + timedelta(hours=4), "PT60M", [(1, 3), (2, 4)]
    )
    q = period(
        s + timedelta(hours=4),
        s + timedelta(hours=5),
        "PT15M",
        [(1, 5), (2, 6), (3, 7), (4, 8)],
    )
    got = M.parse_a44_native(doc(h1, h2, q), "DE-LU", 2025, require_complete=False)
    assert got.segments == [
        {"from": "2025-01-01T00:00Z", "to": "2025-01-01T04:00Z", "resolution": "PT1H"},
        {"from": "2025-01-01T04:00Z", "to": "2025-01-01T05:00Z", "resolution": "PT15M"},
    ]
