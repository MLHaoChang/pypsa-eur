"""
LG-11 slice 2: the CAISO OASIS LMP parser (`services/caiso_oasis.py`).

Every expectation is a literal table written here from the OASIS PRC_LMP /
PRC_INTVL_LMP layout (Interface Specification v5.1.2), never produced by the
code under test. Every file is synthetic: no CAISO value is committed. The
layout itself is pinned from the spec and unverified against a real file.
"""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from services import caiso_oasis as C

NODE = "TESTNODE_1_B1"
# 2024-03-05T08:00Z is Pacific midnight (PST, UTC-8): OPR_DT 2024-03-05, OPR_HR 1.
DAY = datetime(2024, 3, 5, 8, 0, tzinfo=UTC)
COLS = (
    "INTERVALSTARTTIME_GMT,INTERVALENDTIME_GMT,OPR_DT,OPR_HR,OPR_INTERVAL,NODE_ID_XML,"
    "NODE_ID,NODE,MARKET_RUN_ID,LMP_TYPE,XML_DATA_ITEM,PNODE_RESMRID,GRP_TYPE,POS,MW,GROUP"
)
ITEM = {
    "LMP": "LMP_PRC",
    "MCE": "LMP_ENE_PRC",
    "MCC": "LMP_CONG_PRC",
    "MCL": "LMP_LOSS_PRC",
}

# 24 literal hourly totals (negative and zero included), $/MWh.
HOURLY = [
    "31.25", "28.5", "27", "26.75", "27.5", "30", "38.25", "52", "47.5", "41",
    "35.25", "30.5", "24", "18.75", "-3.5", "0", "22.5", "49.75", "78", "92.5",
    "70.25", "55", "43.5", "36",
]  # fmt: skip


def gmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S-00:00")


def rows(market, values, *, minutes, typ="LMP", node=NODE, start=DAY, hr_shift=0):
    lead = int((start - DAY).total_seconds() // 60)  # minutes after local midnight
    out = []
    per_hour = 60 // minutes
    for i, v in enumerate(values):
        s = start + timedelta(minutes=i * minutes)
        e = s + timedelta(minutes=minutes)
        hr = (lead + i * minutes) // 60 + 1 + hr_shift
        out.append(
            f"{gmt(s)},{gmt(e)},2024-03-05,{hr},{i % per_hour + 1},{node},{node},{node},"
            f"{market},{typ},{ITEM[typ]},{node},ALL,{i + 1},{v},1"
        )
    return out


def csv_of(*blocks, header=COLS):
    return ("\n".join([header, *[r for b in blocks for r in b]]) + "\n").encode()


def dam(values=HOURLY, **kw):
    return csv_of(rows("DAM", values, minutes=60, **kw))


def parse(raw, market="DAM", node=NODE):
    return C.parse_lmp(raw, market=market, node=node)


def kind(raw, market="DAM", node=NODE):
    with pytest.raises(C.CaisoOasisError) as e:
        parse(raw, market, node)
    return e.value.kind


def zipped(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


# ── the happy paths, against literal tables ────────────────────────────────


def test_dam_hourly_prices_keep_their_interval_start_labels_and_signs():
    day = parse(dam())
    assert (day.market, day.node, day.resolution, day.minutes) == (
        "DAM",
        NODE,
        "PT1H",
        60,
    )
    assert day.series.index[0] == pd.Timestamp("2024-03-05T08:00:00Z")
    assert day.series.index[-1] == pd.Timestamp("2024-03-06T07:00:00Z")
    assert list(day.series.values) == [float(v) for v in HOURLY]
    assert day.series.iloc[14] == -3.5 and day.series.iloc[15] == 0.0


def test_rtm_five_minute_prices_keep_their_resolution():
    five = [str(20 + i) for i in range(24)]  # two whole hours
    day = parse(csv_of(rows("RTM", five, minutes=5)), "RTM")
    assert (day.resolution, day.minutes, len(day.series)) == ("PT5M", 5, 24)
    assert day.series.iloc[0] == 20.0 and day.series.iloc[23] == 43.0
    assert day.series.index[1] - day.series.index[0] == pd.Timedelta(minutes=5)


def test_a_utf8_bom_and_a_single_csv_zip_are_read():
    raw = b"\xef\xbb\xbf" + dam()
    assert list(parse(raw).series.values) == [float(v) for v in HOURLY]
    assert list(parse(zipped([("PRC_LMP.csv", dam())])).series.values) == [
        float(v) for v in HOURLY
    ]


def test_components_that_add_up_are_checked_and_never_stored_as_the_total():
    totals = HOURLY
    mce = [str(Decimal(v) - Decimal("2.5")) for v in totals]
    mcc = ["1"] * 24
    mcl = ["1.5"] * 24
    raw = csv_of(
        rows("DAM", totals, minutes=60),
        rows("DAM", mce, minutes=60, typ="MCE"),
        rows("DAM", mcc, minutes=60, typ="MCC"),
        rows("DAM", mcl, minutes=60, typ="MCL"),
    )
    day = parse(raw)
    assert day.components_checked is True
    assert list(day.series.values) == [float(v) for v in totals]


# ── the local-time columns ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "utc, expected",
    [
        (datetime(2024, 3, 5, 8, 0, tzinfo=UTC), ("2024-03-05", 1)),
        (datetime(2024, 3, 6, 7, 0, tzinfo=UTC), ("2024-03-05", 24)),
        # spring forward: local midnight 08:00Z; 18:00Z is 10 elapsed hours on
        (datetime(2024, 3, 10, 18, 0, tzinfo=UTC), ("2024-03-10", 11)),
        # fall back: a 25-hour day, its last hour starts 07:00Z next day
        (datetime(2024, 11, 4, 7, 0, tzinfo=UTC), ("2024-11-03", 25)),
    ],
)
def test_opr_date_and_hour_ending_are_pacific_elapsed_hours(utc, expected):
    assert C.local_market_time(utc) == expected


def test_opr_hr_that_disagrees_with_the_gmt_start_refuses():
    assert kind(dam(hr_shift=1)) == "caiso_local_time_mismatch"


def test_opr_dt_that_disagrees_with_the_gmt_start_refuses():
    raw = dam().replace(b",2024-03-05,24,", b",2024-03-06,24,")
    assert kind(raw) == "caiso_local_time_mismatch"


# ── refusals ───────────────────────────────────────────────────────────────


def test_a_missing_column_is_named_with_the_expected_layout():
    raw = dam().replace(b"XML_DATA_ITEM", b"XML_ITEM", 1)
    with pytest.raises(C.CaisoOasisError) as e:
        parse(raw)
    assert e.value.kind == "caiso_missing_column"
    assert "XML_DATA_ITEM" in e.value.message and "v5.1.2" in e.value.message
    assert "unverified against a real file" in e.value.message


def test_dam_and_rtm_are_never_mixed_or_relabelled():
    assert kind(dam(), "RTM") == "caiso_market_mismatch"
    mixed = csv_of(
        rows("DAM", HOURLY[:12], minutes=60),
        rows("RTM", HOURLY[:2], minutes=60, start=DAY + timedelta(hours=12)),
    )
    assert kind(mixed) == "caiso_market_mismatch"


def test_a_node_other_than_the_one_asked_for_refuses():
    assert kind(dam(), node="OTHER_NODE") == "caiso_node_mismatch"
    two = csv_of(
        rows("DAM", HOURLY[:12], minutes=60),
        rows(
            "DAM",
            HOURLY[12:],
            minutes=60,
            node="OTHER_NODE",
            start=DAY + timedelta(hours=12),
        ),
    )
    assert kind(two) == "caiso_node_mismatch"


@pytest.mark.parametrize("bad_node", ["", "a b", "x" * 49, "n;rm", "../etc"])
def test_a_malformed_node_request_refuses(bad_node):
    assert kind(dam(), node=bad_node) == "caiso_bad_request"


def test_an_unknown_market_request_refuses():
    assert kind(dam(), market="HASP") == "caiso_bad_request"


def test_an_unknown_lmp_type_and_a_type_item_mismatch_refuse():
    ghg = dam().replace(b",LMP,LMP_PRC,", b",MGHG,LMP_GHG_PRC,", 1)
    assert kind(ghg) == "caiso_unknown_item"
    swapped = dam().replace(b",LMP,LMP_PRC,", b",LMP,LMP_CONG_PRC,", 1)
    assert kind(swapped) == "caiso_unknown_item"


def test_components_without_a_total_refuse_and_are_never_summed():
    raw = csv_of(
        *(rows("DAM", ["1"] * 24, minutes=60, typ=t) for t in ("MCE", "MCC", "MCL"))
    )
    assert kind(raw) == "caiso_components_only"


def test_a_component_missing_or_short_refuses():
    raw = csv_of(
        rows("DAM", HOURLY, minutes=60),
        rows("DAM", ["1"] * 24, minutes=60, typ="MCE"),
        rows("DAM", ["1"] * 24, minutes=60, typ="MCC"),
    )
    assert kind(raw) == "caiso_components_incomplete"
    short = csv_of(
        rows("DAM", HOURLY, minutes=60),
        rows("DAM", ["1"] * 24, minutes=60, typ="MCE"),
        rows("DAM", ["1"] * 24, minutes=60, typ="MCC"),
        rows("DAM", ["1"] * 23, minutes=60, typ="MCL"),
    )
    assert kind(short) == "caiso_components_incomplete"


def _with_components(total, mce, mcc, mcl):
    n = 24
    return csv_of(
        rows("DAM", [total] * n, minutes=60),
        rows("DAM", [mce] * n, minutes=60, typ="MCE"),
        rows("DAM", [mcc] * n, minutes=60, typ="MCC"),
        rows("DAM", [mcl] * n, minutes=60, typ="MCL"),
    )


def test_the_component_tolerance_is_ten_cents_per_hundred_mwh_not_looser():
    assert C.COMPONENT_TOLERANCE == Decimal("0.01")
    ok = _with_components("30.01", "20", "5", "5")  # off by exactly 0.01
    assert parse(ok).components_checked is True
    assert (
        kind(_with_components("30.011", "20", "5", "5")) == "caiso_components_disagree"
    )
    assert (
        kind(_with_components("29.989", "20", "5", "5")) == "caiso_components_disagree"
    )
    assert kind(_with_components("35", "20", "5", "5")) == "caiso_components_disagree"


def test_a_duplicate_interval_refuses():
    two = csv_of(rows("DAM", HOURLY, minutes=60), rows("DAM", ["9"], minutes=60))
    assert kind(two) == "caiso_duplicate_interval"


def test_a_gap_refuses():
    lines = dam().decode().splitlines()
    del lines[6]  # an hour out of the middle
    assert kind(("\n".join(lines) + "\n").encode()) == "caiso_gap"


def test_a_dam_file_must_be_hourly_and_an_rtm_file_five_or_fifteen_minutes():
    assert (
        kind(csv_of(rows("DAM", ["1"] * 48, minutes=30)), "DAM") == "caiso_bad_interval"
    )
    assert (
        kind(csv_of(rows("RTM", ["1"] * 6, minutes=10)), "RTM") == "caiso_bad_interval"
    )
    assert (
        kind(csv_of(rows("RTM", ["1"] * 24, minutes=60)), "RTM") == "caiso_bad_interval"
    )
    mixed = csv_of(
        rows("RTM", ["1"] * 12, minutes=5),
        rows("RTM", ["1"] * 4, minutes=15, start=DAY + timedelta(hours=1)),
    )
    assert kind(mixed, "RTM") == "caiso_bad_interval"


def test_an_interval_off_its_boundary_or_in_another_zone_refuses():
    shifted = dam().replace(
        b"2024-03-05T08:00:00-00:00,2024-03-05T09:00:00-00:00,",
        b"2024-03-05T08:00:00+01:00,2024-03-05T09:00:00+01:00,",
        1,
    )
    assert kind(shifted) == "caiso_bad_interval"
    off = rows("RTM", ["1"] * 12, minutes=5, start=DAY + timedelta(minutes=2))
    assert kind(csv_of(off), "RTM") == "caiso_bad_interval"


def test_a_partial_hour_window_refuses():
    five = csv_of(rows("RTM", ["1"] * 13, minutes=5))
    assert kind(five, "RTM") == "caiso_partial_hours"
    late = csv_of(
        rows("RTM", ["1"] * 12, minutes=15, start=DAY + timedelta(minutes=15))
    )
    assert kind(late, "RTM") == "caiso_partial_hours"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "nan",
        "inf",
        "-Infinity",
        "abc",
        '"1,5"',
        "1E+400",
        "-1E+400",
        "1E+999999999999",
    ],
)
def test_a_value_that_is_not_a_finite_number_refuses_as_bad_value(bad):
    assert kind(dam(HOURLY[:3] + [bad] + HOURLY[4:])) == "caiso_bad_value"


def test_a_huge_but_finite_component_sum_is_a_refusal_not_a_crash():
    big = "1.7E+308"
    n = 24
    raw = csv_of(
        rows("DAM", [big] * n, minutes=60),
        rows("DAM", [big] * n, minutes=60, typ="MCE"),
        rows("DAM", [big] * n, minutes=60, typ="MCC"),
        rows("DAM", [big] * n, minutes=60, typ="MCL"),
    )
    assert kind(raw) == "caiso_components_disagree"


def test_a_repeated_header_column_refuses_by_name():
    raw = dam().replace(b",MW,GROUP", b",MW,MW,GROUP", 1)
    with pytest.raises(C.CaisoOasisError) as e:
        parse(raw)
    assert e.value.kind == "caiso_bad_row" and "MW" in e.value.message


def test_a_ragged_row_and_an_empty_or_header_only_file_refuse():
    assert kind(dam() + b"1,2,3\n") == "caiso_bad_row"
    assert kind(b"") == "caiso_no_data"
    assert kind((COLS + "\n").encode()) == "caiso_no_data"


# ── untrusted bytes ────────────────────────────────────────────────────────


def test_only_utf8_with_an_optional_bom_is_read():
    assert kind(dam().decode().encode("utf-16")) == "caiso_bad_encoding"
    assert kind(dam() + b"\xff\xfe") == "caiso_bad_encoding"
    assert kind(dam().replace(b"DAM", b"D\x00M", 1)) == "caiso_bad_encoding"


def test_the_row_cap_is_exact_at_cap_and_cap_plus_one(monkeypatch):
    monkeypatch.setattr(C, "MAX_ROWS", 24)  # 24 data rows plus the header
    assert len(parse(dam()).series) == 24
    monkeypatch.setattr(C, "MAX_ROWS", 23)
    assert kind(dam()) == "caiso_too_large"


def test_the_line_cap_is_exact_at_cap_and_cap_plus_one(monkeypatch):
    longest = max(len(x) for x in dam().decode().splitlines())
    monkeypatch.setattr(C, "MAX_LINE", longest)
    assert len(parse(dam()).series) == 24
    monkeypatch.setattr(C, "MAX_LINE", longest - 1)
    assert kind(dam()) == "caiso_bad_row"
    crlf = dam().replace(b"\n", b"\r\n")  # the terminator is not part of the line
    monkeypatch.setattr(C, "MAX_LINE", longest)
    assert len(parse(crlf).series) == 24


def test_the_csv_field_limit_is_left_alone():
    import csv

    before = csv.field_size_limit()
    parse(dam())
    kind(dam() + b'"' + b"x" * 200_000 + b"\n")
    assert csv.field_size_limit() == before


def test_the_body_cap_is_exact(monkeypatch):
    monkeypatch.setattr(C, "MAX_BODY", len(dam()))
    parse(dam())
    monkeypatch.setattr(C, "MAX_BODY", len(dam()) - 1)
    assert kind(dam()) == "caiso_body_too_large"


def test_a_zip_must_hold_exactly_one_plain_csv():
    assert kind(zipped([])) == "caiso_bad_archive"
    assert kind(zipped([("a.csv", dam()), ("b.csv", dam())])) == "caiso_bad_archive"
    assert kind(zipped([("a.xml", dam())])) == "caiso_bad_archive"
    assert kind(zipped([("dir/a.csv", dam())])) == "caiso_bad_archive"
    assert (
        kind(zipped([("inner.zip", zipped([("a.csv", dam())]))])) == "caiso_bad_archive"
    )
    assert kind(b"PK\x03\x04 not a zip") == "caiso_bad_archive"


def test_an_encrypted_zip_refuses():
    raw = bytearray(zipped([("a.csv", dam())]))
    raw[6] |= 1
    central = raw.index(b"PK\x01\x02")
    raw[central + 8] |= 1
    with pytest.raises(C.CaisoOasisError) as e:
        parse(bytes(raw))
    assert e.value.kind == "caiso_bad_archive" and "encrypted" in e.value.message


def test_a_zip_bomb_is_refused_by_the_decompressed_size(monkeypatch):
    monkeypatch.setattr(C, "MAX_CSV", 1000)
    bomb = zipped([("a.csv", b"0" * 5000)])
    assert len(bomb) < 1000
    assert kind(bomb) == "caiso_too_large"


def test_a_member_whose_declared_size_lies_never_yields_the_extra_bytes(monkeypatch):
    monkeypatch.setattr(C, "MAX_CSV", 1000)
    raw = bytearray(zipped([("a.csv", b"0" * 5000)]))
    for sig, off in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        at = raw.index(sig)
        raw[at + off : at + off + 4] = (10).to_bytes(4, "little")
    assert kind(bytes(raw)) == "caiso_bad_archive"


# ── semantics and the consumer ─────────────────────────────────────────────


@pytest.fixture()
def db(_auth_db):
    _engine, session_local = _auth_db
    with session_local() as s:
        yield s


def test_dam_is_bound_as_a_day_ahead_usd_price_for_its_node(
    db, seeded_identity, tmp_path
):
    from services.library import series_semantics as SS

    org = seeded_identity["org_id"]
    day = parse(dam())
    ref = C.store(db, org, day, "2026-12-19", root=tmp_path)
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert (m.product, m.node, m.unit, m.currency, m.basis) == (
        "day_ahead",
        NODE,
        "USD/MWh",
        "USD",
        "nominal",
    )
    assert (m.interval_label, m.resolution, m.timezone) == (
        "period_start",
        "PT1H",
        "UTC",
    )
    assert m.revision.source_id == "CAISO-OASIS-LMP" and m.revision.resource_sha256
    assert m.revision.edition.startswith("fetched 2026-12-19; PRC_LMP DAM; sha256 ")
    assert SS.monetary_refusal(m, currency="USD", product="day_ahead") is None
    assert SS.monetary_refusal(m, currency="EUR", product="day_ahead")
    assert SS.monetary_refusal(m, currency="USD", product="reserve_capacity")


def test_the_locator_states_the_source_segment_the_layout_risk_and_stays_in_bounds():
    for market, raw in (
        ("DAM", dam()),
        ("RTM", csv_of(rows("RTM", ["1"] * 12, minutes=5))),
    ):
        sem = C.native_semantics(parse(raw, market), "2026-12-19")
        loc = sem["revision"]["locator"]
        assert len(loc) <= 500 and len(sem["revision"]["edition"]) <= 200
        assert "unverified vs real file" in loc and "total not summed" in loc
        assert '"from":"2024-03-05T08:00Z"' in loc
    assert "(exact: re-aggregates to the source)" in C._locator(parse(dam()))
    assert "RESAMPLE" in loc and "not exact" in loc


def test_rtm_binds_as_other_so_a_day_ahead_use_refuses_it(
    db, seeded_identity, tmp_path
):
    from services.library import series_semantics as SS

    org = seeded_identity["org_id"]
    day = parse(csv_of(rows("RTM", [str(i) for i in range(12)], minutes=5)), "RTM")
    ref = C.store(db, org, day, "2026-12-19", root=tmp_path)
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert (m.product, m.resolution, m.currency) == ("other", "PT5M", "USD")
    assert m.revision.edition.startswith(
        "fetched 2026-12-19; PRC_INTVL_LMP RTM; sha256 "
    )
    refusal = SS.monetary_refusal(m, currency="USD", product="day_ahead")
    assert refusal is not None and refusal[0] == "product_mismatch"


def test_stored_meta_says_what_the_series_is(db, seeded_identity, tmp_path):
    day = parse(dam())
    meta = C.series_meta(day, "2026-12-19")
    assert meta["unit"] == "USD/MWh" and meta["vintage_year"] == 2024
    for note in (
        "currency:USD",
        "price_basis:nominal",
        "market:DAM",
        "resolution:PT1H",
        "layout:pinned from OASIS spec v5.1.2, unverified against a real file",
    ):
        assert note in meta["notes"]
    assert C.series_name(day) == f"caiso_dam_{NODE}_20240305_20240306"


def test_dam_held_onto_quarter_hours_reaggregates_to_the_source_exactly():
    from services.commercial import lp_bindings as LB

    series = parse(dam()).series
    q = pd.date_range("2024-03-05 08:00", periods=96, freq="15min")
    held = LB.align_to_snapshots(series, q, timezone="UTC")
    assert not held.isna().any()
    per_hour = held.to_numpy().reshape(24, 4)
    assert (per_hour == per_hour[:, :1]).all()  # each hour: one price, held
    assert (per_hour[:, 0] == series.to_numpy()).all()  # == the source, bit for bit
    assert (per_hour.mean(axis=1) == series.to_numpy()).all()


def test_rtm_five_minutes_averaged_to_hourly_follows_the_pinned_rule():
    from services.commercial import lp_bindings as LB

    five = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120] + [5] * 12
    series = parse(csv_of(rows("RTM", [str(v) for v in five], minutes=5)), "RTM").series
    hours = pd.date_range("2024-03-05 08:00", periods=2, freq="h")
    got = LB.align_to_snapshots(series, hours, timezone="UTC")
    # equal 5-minute steps: the time-weighted mean is the arithmetic mean
    assert list(got.values) == [65.0, 5.0]


def test_a_dam_cashflow_equals_the_decimal_oracle_on_hourly_and_quarter_axes():
    from services.commercial import lp_bindings as LB

    series = parse(dam()).series
    expected = sum(Decimal(v) * Decimal("2") for v in HOURLY)  # 2 MWh every hour
    hourly = LB.align_to_snapshots(
        series, pd.date_range("2024-03-05 08:00", periods=24, freq="h"), timezone="UTC"
    )
    assert sum(Decimal(str(v)) * 2 for v in hourly) == expected
    quarter = LB.align_to_snapshots(
        series,
        pd.date_range("2024-03-05 08:00", periods=96, freq="15min"),
        timezone="UTC",
    )
    assert sum(Decimal(str(v)) * Decimal("0.5") for v in quarter) == expected


def test_check_fetched_is_a_past_or_current_iso_date():
    now = datetime(2026, 12, 19, 12, tzinfo=UTC)
    assert C.check_fetched(None, now) == "2026-12-19"
    assert C.check_fetched("2026-12-18", now) == "2026-12-18"
    for bad in ("2026-12-20", "19/12/2026", "2026-1-5", "x"):
        with pytest.raises(C.CaisoOasisError) as e:
            C.check_fetched(bad, now)
        assert e.value.kind == "caiso_bad_request"


# ── the route ──────────────────────────────────────────────────────────────


def _call(db, seeded_identity, tmp_path, body, **kw):
    import routers.market_prices as R
    from tests.test_market_prices_routes import _project, _user

    args = {"market": "DAM", "node": NODE, "fetched": "2026-12-19", **kw}
    return R.post_caiso_oasis(
        project=_project(tmp_path, seeded_identity["org_id"]),
        body=body,
        db=db,
        user=_user(db, seeded_identity),
        **args,
    )


def test_the_route_lands_a_bound_series(db, seeded_identity, tmp_path):
    out = _call(db, seeded_identity, tmp_path, dam())
    assert out.ref.id == f"caiso_dam_{NODE}_20240305_20240306"
    assert out.ref.semantics is not None
    assert (out.market, out.resolution, out.rows) == ("DAM", "PT1H", 24)
    assert (out.first, out.last) == ("2024-03-05T08:00Z", "2024-03-06T07:00Z")


def test_the_route_refuses_a_bad_file_with_its_kind_and_status(
    db, seeded_identity, tmp_path
):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        _call(db, seeded_identity, tmp_path, dam(), market="RTM")
    assert e.value.status_code == 422
    assert e.value.detail["kind"] == "caiso_market_mismatch"
    with pytest.raises(HTTPException) as e:
        _call(db, seeded_identity, tmp_path, dam(), node="bad node")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        _call(db, seeded_identity, tmp_path, dam(), fetched="2999-01-01")
    assert (e.value.status_code, e.value.detail["kind"]) == (400, "caiso_bad_request")


def test_a_viewer_is_refused_with_403_and_nothing_is_stored(
    db, seeded_identity, tmp_path, monkeypatch
):
    from fastapi import HTTPException
    from services import project_write_gate
    from services.library import series_store

    monkeypatch.setattr(project_write_gate, "is_viewer", lambda *a, **k: True)
    with pytest.raises(HTTPException) as e:
        _call(db, seeded_identity, tmp_path, dam())
    assert e.value.status_code == 403
    assert not any(
        s.id.startswith("caiso_")
        for s in series_store.list_series(db, seeded_identity["org_id"])
    )


def test_the_http_route_caps_the_body_and_reads_a_file(
    client, api_project, monkeypatch
):
    name = api_project("caiso1")
    url = f"/api/projects/{name}/market-prices/caiso-oasis"
    params = {"market": "DAM", "node": NODE}
    cap = len(dam())
    monkeypatch.setattr(C, "MAX_BODY", cap)
    at_cap = client.post(url, params=params, content=dam())
    assert at_cap.status_code == 200, at_cap.text
    over = client.post(url, params=params, content=dam() + b"x")
    assert over.status_code == 413
    assert over.json()["detail"]["kind"] == "caiso_body_too_large"
    refused = client.post(url, params={**params, "market": "RTM"}, content=dam())
    assert refused.status_code == 422
    assert refused.json()["detail"]["kind"] == "caiso_market_mismatch"


def test_a_missing_column_refusal_carries_the_columns_as_a_list(client, api_project):
    name = api_project("caiso6")
    raw = dam().replace(b"MW", b"XX", 1).replace(b"XML_DATA_ITEM", b"XML_ITEM", 1)
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": "DAM", "node": NODE},
        content=raw,
    )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["kind"] == "caiso_missing_column"
    assert detail["columns"] == ["XML_DATA_ITEM", "MW"]  # literal, REQUIRED order
    assert "XML_DATA_ITEM" in detail["message"]  # the message stays as it was


def test_the_error_carries_its_columns_only_for_a_missing_column():
    with pytest.raises(C.CaisoOasisError) as e:
        parse(dam().replace(b"XML_DATA_ITEM", b"XML_ITEM", 1))
    assert e.value.columns == ["XML_DATA_ITEM"]
    with pytest.raises(C.CaisoOasisError) as e:
        parse(dam(), market="RTM")
    assert e.value.columns is None


NEXT = "Download a shorter period from OASIS and add it again."


def test_the_file_size_refusals_say_what_to_do_next(monkeypatch):
    monkeypatch.setattr(C, "MAX_BODY", len(dam()) - 1)
    with pytest.raises(C.CaisoOasisError) as e:
        parse(dam())
    assert e.value.kind == "caiso_body_too_large" and e.value.message.endswith(NEXT)
    monkeypatch.undo()
    monkeypatch.setattr(C, "MAX_ROWS", 5)
    with pytest.raises(C.CaisoOasisError) as e:
        parse(dam())
    assert e.value.kind == "caiso_too_large" and e.value.message.endswith(NEXT)
    monkeypatch.undo()
    monkeypatch.setattr(C, "MAX_CSV", 10)
    with pytest.raises(C.CaisoOasisError) as e:
        parse(zipped([("a.csv", dam())]))
    assert e.value.kind == "caiso_too_large" and e.value.message.endswith(NEXT)


def test_the_route_413_says_what_to_do_next(client, api_project, monkeypatch):
    monkeypatch.setattr(C, "MAX_BODY", 10)
    name = api_project("caiso8")
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": "DAM", "node": NODE},
        content=dam(),
    )
    assert r.status_code == 413
    assert r.json()["detail"]["message"].endswith(NEXT)


def test_a_landed_route_answer_names_the_series_readably(client, api_project):
    name = api_project("caiso7")
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": "DAM", "node": NODE},
        content=dam(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["label"] == f"CAISO DAM LMP {NODE} (PT1H)"
    stored = C.series_meta(parse(dam()), r.json()["fetched"])["label"]
    assert r.json()["label"] == stored  # the one function that writes the meta


def test_the_untrusted_input_bounds_are_the_stated_ones():
    assert C.MAX_BODY == 16 * 1024 * 1024
    assert C.MAX_CSV == 64 * 1024 * 1024
    assert (C.MAX_ROWS, C.MAX_LINE) == (1_000_000, 4096)


@pytest.mark.parametrize(
    "market, node, status, expected",
    [
        ("RTM", NODE, 422, "caiso_market_mismatch"),
        ("DAM", "bad node", 400, "caiso_bad_request"),
    ],
)
def test_the_http_route_refusal_shape_is_status_kind_and_message(
    client, api_project, market, node, status, expected
):
    name = api_project("caiso2")
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": market, "node": node},
        content=dam(),
    )
    assert r.status_code == status
    detail = r.json()["detail"]
    assert detail["kind"] == expected and detail["message"]
    assert set(detail) == {"kind", "message"}


def test_the_decompressed_cap_is_exact_for_a_zip_member(monkeypatch):
    monkeypatch.setattr(C, "MAX_CSV", len(dam()))
    assert len(parse(zipped([("a.csv", dam())])).series) == 24
    assert kind(zipped([("a.csv", dam() + b"\n")])) == "caiso_too_large"


# ── the route's guards (ask 5, 7, 8) ───────────────────────────────────────


def _chunks(raw, size=40):
    def gen():
        for i in range(0, len(raw), size):
            yield raw[i : i + size]

    return gen()


def test_a_chunked_upload_is_capped_while_it_streams(client, api_project, monkeypatch):
    name = api_project("caiso3")
    url = f"/api/projects/{name}/market-prices/caiso-oasis"
    params = {"market": "DAM", "node": NODE}
    raw = dam()
    monkeypatch.setattr(C, "MAX_BODY", len(raw))
    ok = client.post(url, params=params, content=_chunks(raw))  # no Content-Length
    assert ok.status_code == 200, ok.text
    over = client.post(url, params=params, content=_chunks(raw + b"x"))
    assert over.status_code == 413
    assert over.json()["detail"] == {
        "kind": "caiso_body_too_large",
        "message": over.json()["detail"]["message"],
    }


@pytest.fixture()
def guarded(db, seeded_identity, tmp_path, monkeypatch):
    """The route called with a project whose uuid is real (so its lock check runs)
    and every guard recorded in order."""
    import uuid

    import routers.market_prices as R
    import routers.projects as P
    from routers.deps import AuthorizedProject
    from services import project_write_gate

    calls: list[str] = []
    refuse = {"lock": None, "org": None, "gate": False}
    project = AuthorizedProject(
        name="Demo",
        directory=tmp_path,
        uuid=str(uuid.uuid4()),
        org_id=str(seeded_identity["org_id"]),
        registry_key="k",
    )
    real_parse = C.parse_lmp
    real_org = R._library_org

    def lock(db_, target, user):
        calls.append("lock")
        if refuse["lock"] == calls.count("lock"):
            raise R.HTTPException(409, "locked")

    def org(db_, user, project_):
        calls.append("org")
        if refuse["org"] == calls.count("org"):
            raise R.HTTPException(403, "org")
        return real_org(db_, user, project_)

    def parse_(*a, **k):
        calls.append("parse")
        return real_parse(*a, **k)

    def gate(user_id, project_uuid):
        calls.append("gate")
        if refuse["gate"]:
            raise project_write_gate.RequesterViewOnly()

    monkeypatch.setattr(P, "_check_project_lock", lock)
    monkeypatch.setattr(R, "_library_org", org)
    monkeypatch.setattr(R, "_require_project_writer", lambda *a, **k: None)
    monkeypatch.setattr(C, "parse_lmp", parse_)
    monkeypatch.setattr(project_write_gate, "check_requester", gate)
    stored = []

    def store_(*a, **k):
        from models.commercial import PriceSeriesRef

        stored.append(1)
        return PriceSeriesRef(id="x", version=1, hash="0" * 64, source="s")

    monkeypatch.setattr(C, "store", store_)

    def call():
        from tests.test_market_prices_routes import _user

        return R.post_caiso_oasis(
            market="DAM",
            node=NODE,
            fetched="2026-12-19",
            project=project,
            body=dam(),
            db=db,
            user=_user(db, seeded_identity),
        )

    return call, calls, refuse, stored


def test_the_first_lock_check_refuses_before_the_file_is_parsed(guarded):
    from fastapi import HTTPException

    call, calls, refuse, stored = guarded
    refuse["lock"] = 1
    with pytest.raises(HTTPException) as e:
        call()
    assert e.value.status_code == 409
    assert calls == ["lock"] and not stored


def test_the_first_org_check_refuses_before_the_file_is_parsed(guarded):
    from fastapi import HTTPException

    call, calls, refuse, stored = guarded
    refuse["org"] = 1
    with pytest.raises(HTTPException) as e:
        call()
    assert e.value.status_code == 403
    assert calls == ["lock", "org"] and not stored


def test_a_lock_taken_while_the_file_is_read_stops_the_write(guarded):
    from fastapi import HTTPException

    call, calls, refuse, stored = guarded
    refuse["lock"] = 2
    with pytest.raises(HTTPException) as e:
        call()
    assert e.value.status_code == 409
    assert calls == ["lock", "org", "parse", "org", "lock"] and not stored


def test_a_role_lost_while_the_file_is_read_stops_the_write(guarded):
    from fastapi import HTTPException

    call, calls, refuse, stored = guarded
    refuse["gate"] = True
    with pytest.raises(HTTPException) as e:
        call()
    assert e.value.status_code == 403
    assert calls == ["lock", "org", "parse", "org", "lock", "gate"] and not stored


def test_a_clean_call_runs_every_guard_in_order_and_stores(guarded):
    call, calls, refuse, stored = guarded
    call()
    assert calls == ["lock", "org", "parse", "org", "lock", "gate"] and stored


def _b(raw):
    return lambda: (raw, {})


def _lines_of(raw, drop=None, swap=None):
    text = raw.decode()
    if swap:
        text = text.replace(*swap, 1)
    return text.encode()


FAMILIES = [
    ("caiso_bad_archive", 422, lambda: (zipped([]), {})),
    ("caiso_bad_encoding", 422, lambda: (dam().decode().encode("utf-16"), {})),
    ("caiso_missing_column", 422, lambda: (dam().replace(b"MW", b"XX", 1), {})),
    ("caiso_bad_row", 422, lambda: (dam() + b"1,2,3\n", {})),
    ("caiso_bad_request", 400, lambda: (dam(), {"node": "bad node"})),
    ("caiso_market_mismatch", 422, lambda: (dam(), {"market": "RTM"})),
    ("caiso_node_mismatch", 422, lambda: (dam(), {"node": "OTHER"})),
    (
        "caiso_unknown_item",
        422,
        lambda: (dam().replace(b",LMP,LMP_PRC,", b",MGHG,LMP_GHG_PRC,", 1), {}),
    ),
    ("caiso_bad_value", 422, lambda: (dam(HOURLY[:3] + ["1E+400"] + HOURLY[4:]), {})),
    (
        "caiso_bad_interval",
        422,
        lambda: (csv_of(rows("DAM", ["1"] * 48, minutes=30)), {}),
    ),
    (
        "caiso_duplicate_interval",
        422,
        lambda: (
            csv_of(rows("DAM", HOURLY, minutes=60), rows("DAM", ["9"], minutes=60)),
            {},
        ),
    ),
    (
        "caiso_gap",
        422,
        lambda: (
            (
                "\n".join(
                    dam().decode().splitlines()[:6] + dam().decode().splitlines()[7:]
                )
                + "\n"
            ).encode(),
            {},
        ),
    ),
    (
        "caiso_partial_hours",
        422,
        lambda: (csv_of(rows("RTM", ["1"] * 13, minutes=5)), {"market": "RTM"}),
    ),
    ("caiso_local_time_mismatch", 422, lambda: (dam(hr_shift=1), {})),
    (
        "caiso_components_only",
        422,
        lambda: (
            csv_of(
                *(
                    rows("DAM", ["1"] * 24, minutes=60, typ=t)
                    for t in ("MCE", "MCC", "MCL")
                )
            ),
            {},
        ),
    ),
    (
        "caiso_components_incomplete",
        422,
        lambda: (
            csv_of(
                rows("DAM", HOURLY, minutes=60),
                rows("DAM", ["1"] * 24, minutes=60, typ="MCE"),
            ),
            {},
        ),
    ),
    (
        "caiso_components_disagree",
        422,
        lambda: (_with_components("35", "20", "5", "5"), {}),
    ),
    ("caiso_no_data", 422, lambda: ((COLS + "\n").encode(), {})),
]


@pytest.mark.parametrize("want, status, build", FAMILIES, ids=[f[0] for f in FAMILIES])
def test_the_http_route_answers_each_refusal_with_its_status_and_kind(
    client, api_project, want, status, build
):
    name = api_project("caiso4")
    raw, over = build()
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": "DAM", "node": NODE, **over},
        content=raw,
    )
    assert r.status_code == status, r.text
    detail = r.json()["detail"]
    keys = {"kind", "message"} | (
        {"columns"} if want == "caiso_missing_column" else set()
    )
    assert detail["kind"] == want and set(detail) == keys


@pytest.mark.parametrize(
    "want, patch",
    [
        ("caiso_too_large", {"MAX_ROWS": 5}),
        ("caiso_too_large", {"MAX_CSV": 10}),
    ],
)
def test_the_http_route_answers_the_size_caps(
    client, api_project, monkeypatch, want, patch
):
    for k, v in patch.items():
        monkeypatch.setattr(C, k, v)
    name = api_project("caiso5")
    raw = zipped([("a.csv", dam())]) if "MAX_CSV" in patch else dam()
    r = client.post(
        f"/api/projects/{name}/market-prices/caiso-oasis",
        params={"market": "DAM", "node": NODE},
        content=raw,
    )
    assert (r.status_code, r.json()["detail"]["kind"]) == (422, want)


def test_every_declared_kind_has_an_http_test():
    covered = {f[0] for f in FAMILIES} | {"caiso_too_large", "caiso_body_too_large"}
    assert covered == set(C.KINDS)


def test_a_backslash_member_name_and_a_blank_line_and_loose_quoting():
    assert kind(zipped([("d\\a.csv", dam())])) == "caiso_bad_archive"
    blank = dam().decode().replace("\n", "\n\n", 3).encode()
    assert len(parse(blank).series) == 24  # blank lines are skipped, not ragged rows
    assert kind(dam().replace(b"NODE,", b'"NODE"x,', 1)) == "caiso_bad_row"  # header
    assert kind(dam().replace(b",ALL,", b',"AL"L,', 1)) == "caiso_bad_row"  # a row


def test_a_time_that_is_not_real_and_a_node_that_is_missing_refuse():
    bad = dam().replace(b"2024-03-05T08:00:00-00:00", b"2024-13-05T08:00:00-00:00", 1)
    assert kind(bad) == "caiso_bad_interval"
    assert kind(dam(), node=None) == "caiso_bad_request"


def test_a_compact_iso_fetch_date_is_refused():
    now = datetime(2026, 12, 19, 12, tzinfo=UTC)
    with pytest.raises(C.CaisoOasisError) as e:
        C.check_fetched("20261218", now)
    assert e.value.kind == "caiso_bad_request"


def test_refusal_messages_name_a_missing_market_type_and_item():
    def message(raw, market="DAM"):
        with pytest.raises(C.CaisoOasisError) as e:
            parse(raw, market)
        return e.value.message

    no_market = dam().replace(b",DAM,", b",,", 1)
    assert "(none)" in message(no_market)
    no_type = dam().replace(b",LMP,LMP_PRC,", b",,LMP_PRC,", 1)
    assert "LMP_TYPE (none) with XML_DATA_ITEM LMP_PRC" in message(no_type)
    no_item = dam().replace(b",LMP,LMP_PRC,", b",LMP,,", 1)
    assert "LMP_TYPE LMP with XML_DATA_ITEM (none)" in message(no_item)


def test_the_stored_locator_carries_the_whole_source_segment():
    loc = C._locator(parse(dam()))
    assert (
        '[{"resolution":"PT1H","from":"2024-03-05T08:00Z","to":"2024-03-06T08:00Z"}]'
        in loc
    )


def test_check_fetched_uses_the_clock_it_is_given():
    now = datetime(2020, 1, 1, tzinfo=UTC)
    assert C.check_fetched(None, now) == "2020-01-01"
    with pytest.raises(C.CaisoOasisError):
        C.check_fetched("2021-01-01", now)


def test_mismatch_messages_name_what_the_file_holds():
    def message(raw, **kw):
        with pytest.raises(C.CaisoOasisError) as e:
            parse(raw, **kw)
        return e.value.message

    assert "is market RTM, not DAM" in message(dam().replace(b",DAM,", b",RTM,", 1))
    assert "is node OTHER, not " + NODE in message(
        dam().replace(NODE.encode(), b"OTHER")
    )
    no_node = dam().replace(b"," + NODE.encode() + b",DAM,", b",,DAM,", 1)
    assert "is node (none), not " + NODE in message(no_node)
