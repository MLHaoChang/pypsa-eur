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
    yield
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


def test_mixed_resolutions_in_one_document_refuse_and_nothing_is_resampled():
    s = utc(2024, 1, 10, 23)
    hourly = period(s, s + timedelta(hours=2), "PT60M", [(1, 1), (2, 2)])
    quarter = period(
        s + timedelta(hours=2),
        s + timedelta(hours=3),
        "PT15M",
        [(1, 1), (2, 2), (3, 3), (4, 4)],
    )
    assert refused(doc(hourly, quarter))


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


def test_route_native_flag_defaults_off_and_adds_no_key():
    from routers import market_prices as R

    assert R.DayAheadIn(zone="DE-LU", year=2024).native is False
    assert set(R.DayAheadOut.model_fields) == {
        "ref",
        "zone",
        "year",
        "fetched",
        "source",
    }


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
