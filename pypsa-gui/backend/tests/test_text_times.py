# SPDX-License-Identifier: MIT
"""Timestamp order is consistent across the production upload readers."""

import io

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException

from services.profile_gen.load_upload import UploadFormatError, read_load_upload
from services.study.packs import PackError, parse_load_upload
from services.user_timeseries import _parse_upload

_YEAR = pd.date_range("2025-01-01", "2026-01-01", freq="h", inclusive="left")
_VALUES = np.asarray(_YEAR.month * 100 + _YEAR.day, dtype=float)


def _file(timestamps, *, kind="csv", values=_VALUES):
    table = pd.DataFrame({"load [MW]": values}, index=timestamps)
    if kind == "xlsx":
        stream = io.BytesIO()
        table.to_excel(stream, engine="openpyxl")
        return stream.getvalue()
    return table.to_csv(sep=";" if kind == "semicolon" else ",").encode()


def _measured(blob, kind):
    return read_load_upload(
        blob, "load.xlsx" if kind == "xlsx" else "load.csv", unit=None
    ).frame.iloc[:, 0]


def _study(blob, kind):
    del kind  # Study intake accepts comma CSV only.
    read = parse_load_upload(blob, unit=None, year=2025)
    assert read.has_timestamps
    return pd.Series(read.values, index=_YEAR)


def _user(blob, kind):
    return _parse_upload(blob, "load.xlsx" if kind == "xlsx" else "load.csv").iloc[:, 0]


@pytest.mark.parametrize(
    ("reader", "kind"),
    [
        (_measured, "csv"),
        (_measured, "semicolon"),
        (_measured, "xlsx"),
        (_study, "csv"),
        (_user, "csv"),
        (_user, "xlsx"),
    ],
)
def test_german_year_matches_iso_at_every_hour(reader, kind):
    german = _file(_YEAR.strftime("%d.%m.%Y %H:%M"), kind=kind)
    iso = _file(_YEAR.strftime("%Y-%m-%dT%H:%M:%S"), kind=kind)
    actual = reader(german, kind)
    expected = reader(iso, kind)
    pd.testing.assert_series_equal(actual, expected)
    np.testing.assert_array_equal(actual.to_numpy(), _VALUES)
    assert actual.loc["2025-02-01 12:00"] == 201
    assert actual.loc["2025-01"].mean() == 116


@pytest.mark.parametrize(
    "reader,error", [(_measured, UploadFormatError), (_user, HTTPException)]
)
def test_real_excel_dates_keep_load_hours_and_mixed_year_last_is_refused(reader, error):
    expected = reader(_file(_YEAR, kind="xlsx"), "xlsx")
    np.testing.assert_array_equal(expected.to_numpy(), _VALUES)
    mixed = list(_YEAR)
    mixed[750] = _YEAR[750].strftime("%d.%m.%Y %H:%M")
    with pytest.raises(error) as caught:
        reader(_file(mixed, kind="xlsx"), "xlsx")
    reason = caught.value.detail if reader is _user else str(caught.value)
    assert "mixes workbook dates" in reason


@pytest.mark.parametrize("reader", [_measured, _study, _user])
def test_slash_dates_use_later_evidence_to_disambiguate_earlier_rows(reader):
    american = _file(_YEAR.strftime("%m/%d/%Y %H:%M"))
    expected = reader(_file(_YEAR), "csv")
    pd.testing.assert_series_equal(reader(american, "csv"), expected)


@pytest.mark.parametrize(
    ("reader", "error"),
    [(_measured, UploadFormatError), (_study, PackError), (_user, HTTPException)],
)
def test_28_dates_that_fit_both_orders_are_refused(reader, error):
    stamps = [
        f"{month:02}/{day:02}/2025 12:00"
        for month in range(1, 4)
        for day in range(1, 13 if month < 3 else 5)
    ]
    data = _file(stamps, values=np.arange(28))
    with pytest.raises(error) as caught:
        reader(data, "csv")
    reason = caught.value.detail if reader is _user else str(caught.value)
    assert "The dates can be read in two ways (day or month first)." in reason
    assert "2025-02-01" in reason
    if reader is _study:
        assert caught.value.code == "load_upload_timestamps_invalid"
    if reader is _user:
        assert caught.value.status_code == 400


@pytest.mark.parametrize("reader", [_measured, _user])
def test_dotted_dates_keep_the_same_offset_rules_as_iso(reader):
    dated = _YEAR.tz_localize("Etc/GMT-1")
    german = _file(dated.strftime("%d.%m.%Y %H:%M:%S%z"))
    iso = _file(dated.strftime("%Y-%m-%dT%H:%M:%S%z"))
    pd.testing.assert_series_equal(reader(german, "csv"), reader(iso, "csv"))


def test_shared_parser_uses_whole_file_and_reports_where_order_breaks():
    from services.text_times import TextTimeError, read_times

    european = read_times(["01/02/2025 12:00", "15-02-25 13:01", None])
    assert european[0] == pd.Timestamp("2025-02-01 12:00")
    assert european[1] == pd.Timestamp("2025-02-15 13:01")
    assert pd.isna(european[2])
    legacy_year = pd.to_datetime("01/01/75", format="mixed").year
    assert read_times(["01.02.75"])[0] == pd.Timestamp(legacy_year, 2, 1)
    with pytest.raises(TextTimeError, match="row 4"):
        read_times(["01/02/2025", "15/02/2025", "02-26-2025"])
    with pytest.raises(TextTimeError, match="row 3"):
        read_times(["2025-01-01", "31/04/2025"])


def test_dotted_local_dst_repeats_and_spring_gap_match_iso():
    dated = pd.date_range(
        "2025-01-01", "2026-01-01", freq="h", inclusive="left", tz="Europe/Berlin"
    ).tz_localize(None)
    values = np.asarray(dated.month * 100 + dated.day + dated.hour / 100, dtype=float)

    def read(form):
        return read_load_upload(
            _file(dated.strftime(form), values=values),
            "meter.csv",
            unit=None,
            timezone="Europe/Berlin",
        ).frame

    pd.testing.assert_frame_equal(read("%d.%m.%Y %H:%M"), read("%Y-%m-%d %H:%M"))


def test_explicit_day_first_dates_are_evidence_for_the_whole_file():
    from services.text_times import TextTimeError, read_times

    mixed = read_times(["01/03/2025", "15.02.2025"])
    assert mixed[0] == pd.Timestamp("2025-03-01")
    with pytest.raises(TextTimeError, match="row 3"):
        read_times(["15.02.2025", "02/26/2025"])


@pytest.mark.parametrize(
    "timestamp",
    [
        "Sat, 01.02.2025 12:00",
        "Sat 01.02.2025 12:00",
        "12:00 01.02.2025",
        "12:00 01/02/2025",
        "01.02.2025-12:00",
        "01.02.2025. 12:00",
        "'01.02.2025 12:00",
        "01 02 2025 12:00",
        "010225 12:00",
    ],
)
def test_unsupported_numeric_shapes_are_refused_after_the_first_row(timestamp):
    from services.text_times import TextTimeError, read_times

    with pytest.raises(TextTimeError, match="dates can be read in two ways"):
        read_times(["2025-02-01 11:00", timestamp])


def test_month_name_and_year_first_keep_their_calendar_dates():
    from services.text_times import read_times

    assert read_times(["1 February 2025", "2025-02-01"]).tolist() == [
        pd.Timestamp("2025-02-01"),
        pd.Timestamp("2025-02-01"),
    ]


@pytest.mark.parametrize("spelling", ["20250201", "01Feb2025"])
@pytest.mark.parametrize("suffix", ["", " 12:15"])
def test_compact_unambiguous_date_keeps_first_february(spelling, suffix):
    from services.text_times import read_times

    assert read_times([f"{spelling}{suffix}"])[0] == pd.Timestamp(f"2025-02-01{suffix}")


def test_compact_utc_date_retains_offset():
    from services.text_times import read_times

    assert read_times(["20250201T0000Z"], utc=True)[0] == pd.Timestamp(
        "2025-02-01T00:00Z"
    )
