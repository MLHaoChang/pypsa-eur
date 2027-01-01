"""A measured load upload, read into the load family (ticket 01, slice B3).

`load_upload.read_load_upload` turns a CSV/xlsx meter export into hourly MW
columns over one calendar year on UTC hours, with ``provenance: measured``,
then the series goes through `assign_profile` like a generated one. It is
strict on what it cannot know (the unit, a coarse resolution, a long hole)
and says what it did with what it could repair (sub-hourly means, short
gaps, a timezone, a rescale).
"""
from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest

from services.profile_gen.apply import assign_profile
from services.profile_gen.load_upload import (
    UploadCoverageError,
    UploadFormatError,
    UploadUnitError,
    read_load_upload,
)
from services.pypsa_service import PyPSAService

NOW = "2026-10-20T00:00:00+00:00"


def _year(year: int = 2023, freq: str = "h") -> pd.DatetimeIndex:
    return pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq=freq,
                         inclusive="left")


def _csv(frame: pd.DataFrame) -> bytes:
    frame = frame.copy()
    frame.index.name = "timestamp"
    return frame.to_csv().encode()


def _ramp(idx) -> np.ndarray:
    return 1.0 + (np.arange(len(idx)) % 24) / 10.0


def test_an_hourly_mw_year_reads_as_is_with_measured_provenance():
    idx = _year()
    blob = _csv(pd.DataFrame({"office": _ramp(idx)}, index=idx))
    up = read_load_upload(blob, "meter.csv", unit="MW")
    assert list(up.frame.columns) == ["office"]
    assert len(up.frame) == 8760
    assert np.allclose(up.frame["office"].to_numpy(), _ramp(idx))
    m = up.meta
    assert m["family"] == "load"
    assert m["source"] == "upload"
    assert m["provenance"] == "measured"
    assert m["unit"] == "MW"
    assert m["weather_year"] == 2023
    assert m["upload"]["filename"] == "meter.csv"
    assert len(m["upload"]["sha256"]) == 64


def test_quarter_hourly_kw_becomes_hourly_mw_means():
    idx = _year(freq="15min")
    vals = np.tile([1000.0, 2000.0, 3000.0, 4000.0], len(idx) // 4)
    up = read_load_upload(_csv(pd.DataFrame({"plant": vals}, index=idx)),
                          "m.csv", unit="kW")
    assert len(up.frame) == 8760
    assert up.frame["plant"].iloc[0] == pytest.approx(2.5)
    assert up.meta["upload"]["resolution_in"] == "15min"
    assert "resampled_to_hourly" in up.notes


def test_energy_per_step_is_turned_into_power():
    idx = _year(freq="15min")
    up = read_load_upload(_csv(pd.DataFrame({"plant": 250.0}, index=idx)),
                          "m.csv", unit="kWh")
    # 250 kWh per 15 min is 1 MW.
    assert float(up.frame["plant"].mean()) == pytest.approx(1.0)


def test_the_unit_can_come_from_the_column_header():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"office [kW]": 500.0}, index=idx)),
                          "m.csv", unit=None)
    assert list(up.frame.columns) == ["office"]
    assert float(up.frame["office"].iloc[0]) == pytest.approx(0.5)


def test_no_unit_anywhere_is_refused():
    idx = _year()
    with pytest.raises(UploadUnitError, match="unit"):
        read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                         "m.csv", unit=None)


def test_a_header_unit_disagreeing_with_the_stated_one_is_refused():
    idx = _year()
    with pytest.raises(UploadUnitError, match="kW"):
        read_load_upload(_csv(pd.DataFrame({"office (kW)": 1.0}, index=idx)),
                         "m.csv", unit="MW")


def test_an_unknown_unit_is_refused():
    idx = _year()
    with pytest.raises(UploadUnitError):
        read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                         "m.csv", unit="horsepower")


def test_offset_timestamps_land_on_utc_hours():
    idx = _year().tz_localize("UTC").tz_convert("Europe/Berlin")
    frame = pd.DataFrame({"office": _ramp(idx)}, index=idx)
    up = read_load_upload(_csv(frame), "m.csv", unit="MW")
    assert up.frame.index[0] == pd.Timestamp("2023-01-01T00:00")
    assert np.allclose(up.frame["office"].to_numpy(), _ramp(idx))
    assert up.meta["source_time_basis"] == "UTC (from the file's offsets)"


def test_a_stated_timezone_reads_naive_wall_clock_through_dst():
    # A Berlin meter export on its wall clock: 23 h on the spring Sunday and
    # 25 h on the autumn one (the repeated hour appears twice, in order).
    utc = pd.date_range("2022-12-31T23:00", "2024-01-01T00:00", freq="h", tz="UTC")
    local = utc.tz_convert("Europe/Berlin").tz_localize(None)
    frame = pd.DataFrame({"office": np.arange(len(utc), dtype=float) + 1.0},
                         index=local)
    up = read_load_upload(_csv(frame), "m.csv", unit="MW", timezone="Europe/Berlin")
    assert len(up.frame) == 8760
    # Local midnight on 1 Jan is 23:00 UTC on 31 Dec: outside the UTC year.
    assert float(up.frame["office"].iloc[0]) == pytest.approx(2.0)
    assert up.meta["source_time_basis"] == "UTC (read from Europe/Berlin wall clock)"


def test_naive_timestamps_without_a_timezone_are_read_as_utc_and_noted():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                          "m.csv", unit="MW")
    assert up.meta["source_time_basis"] == "UTC (assumed; the file states no zone)"
    assert "time_basis_assumed_utc" in up.notes


def test_a_short_gap_is_interpolated():
    idx = _year()
    vals = pd.Series(_ramp(idx), index=idx)
    holed = vals.drop(idx[100:103])
    up = read_load_upload(_csv(holed.to_frame("office")), "m.csv", unit="MW")
    assert len(up.frame) == 8760
    assert up.meta["upload"]["gaps_filled"]["office"] == {"interpolated_h": 3,
                                                          "copied_week_h": 0}


def test_a_day_long_gap_is_copied_from_the_week_before():
    idx = _year()
    vals = pd.Series(_ramp(idx), index=idx)
    vals.iloc[1000:1024] = np.nan
    up = read_load_upload(_csv(vals.to_frame("office")), "m.csv", unit="MW")
    s = up.frame["office"]
    assert float(s.iloc[1000]) == pytest.approx(float(s.iloc[1000 - 168]))
    assert up.meta["upload"]["gaps_filled"]["office"]["copied_week_h"] == 24


def test_a_gap_longer_than_a_week_is_refused():
    idx = _year()
    vals = pd.Series(_ramp(idx), index=idx)
    vals.iloc[2000:2200] = np.nan
    with pytest.raises(UploadCoverageError, match="office"):
        read_load_upload(_csv(vals.to_frame("office")), "m.csv", unit="MW")


def test_a_daily_series_is_refused_as_too_coarse():
    idx = _year(freq="D")
    with pytest.raises(UploadFormatError, match="hourly"):
        read_load_upload(_csv(pd.DataFrame({"office": 24.0}, index=idx)),
                         "m.csv", unit="MW")


def test_two_full_years_need_the_year_named():
    idx = pd.date_range("2022-01-01", "2024-01-01", freq="h", inclusive="left")
    blob = _csv(pd.DataFrame({"office": 1.0}, index=idx))
    with pytest.raises(UploadCoverageError, match="2022, 2023"):
        read_load_upload(blob, "m.csv", unit="MW")
    up = read_load_upload(blob, "m.csv", unit="MW", year=2023)
    assert up.meta["weather_year"] == 2023


def test_a_partial_year_is_refused():
    idx = pd.date_range("2023-01-01", "2023-07-01", freq="h", inclusive="left")
    with pytest.raises(UploadCoverageError):
        read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                         "m.csv", unit="MW")


def test_scaling_to_an_annual_energy_is_recorded():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"office": _ramp(idx)}, index=idx)),
                          "m.csv", unit="MW", annual_mwh=1000.0)
    assert float(up.frame["office"].sum()) == pytest.approx(1000.0)
    assert up.meta["upload"]["rescaled_from_mwh"]["office"] == pytest.approx(
        float(_ramp(idx).sum()))


def test_a_negative_reading_is_refused():
    idx = _year()
    vals = _ramp(idx)
    vals[5] = -1.0
    with pytest.raises(UploadFormatError, match="negative"):
        read_load_upload(_csv(pd.DataFrame({"office": vals}, index=idx)),
                         "m.csv", unit="MW")


def test_a_non_numeric_column_is_refused():
    idx = _year()
    frame = pd.DataFrame({"office": ["x"] * len(idx)}, index=idx)
    with pytest.raises(UploadFormatError, match="office"):
        read_load_upload(_csv(frame), "m.csv", unit="MW")


def test_qa_findings_ride_along():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"office": 0.0}, index=idx)),
                          "m.csv", unit="MW")
    assert up.warnings and up.warnings[0]["column"] == "office"


def test_an_xlsx_export_reads_like_a_csv():
    idx = _year()
    buf = io.BytesIO()
    pd.DataFrame({"office": _ramp(idx)}, index=idx.rename("timestamp")).to_excel(buf)
    up = read_load_upload(buf.getvalue(), "meter.xlsx", unit="MW")
    assert np.allclose(up.frame["office"].to_numpy(), _ramp(idx))


def test_a_measured_series_applies_through_the_one_path():
    n = PyPSAService.get_network()
    idx = _year()
    snaps = idx.copy()
    snaps.name = "snapshot"
    n.set_snapshots(snaps)
    n.add("Bus", "B1")
    n.add("Load", "office", bus="B1")
    up = read_load_upload(_csv(pd.DataFrame({"office": _ramp(idx)}, index=idx)),
                          "m.csv", unit="MW")
    out = assign_profile(PyPSAService.get_active_context(), "office",
                         up.frame["office"], up.meta,
                         component_type="loads", attribute="p_set", now=NOW)
    assert out["profile_annual_mwh"] == pytest.approx(float(_ramp(idx).sum()))
    assert np.allclose(n.loads_t.p_set["office"].to_numpy(), _ramp(idx))


# ── review round 1 ──────────────────────────────────────────────────────────

def _local_year(tz: str, year: int = 2023, freq: str = "h") -> pd.DatetimeIndex:
    """A meter's calendar year on its own wall clock, as exported with
    offsets (one row per real instant)."""
    return pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq=freq,
                         inclusive="left", tz=tz)


@pytest.mark.parametrize("tz", ["Europe/Berlin", "America/New_York"])
def test_a_local_calendar_year_with_offsets_is_read(tz):
    idx = _local_year(tz)
    up = read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                          "m.csv", unit="MW")
    assert up.meta["weather_year"] == 2023
    assert len(up.frame) == 8760
    # The few UTC hours outside the local year are filled from the adjacent week.
    assert up.meta["upload"]["gaps_filled"]["office"]["copied_week_h"] > 0


def test_a_naive_local_year_with_a_stated_timezone_is_read():
    idx = _local_year("Europe/Berlin").tz_localize(None)
    up = read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                          "m.csv", unit="MW", timezone="Europe/Berlin")
    assert len(up.frame) == 8760


def test_a_collapsed_repeated_dst_hour_is_filled_not_refused():
    # One value per local wall-clock hour: the autumn 02:00 appears once.
    local = pd.date_range("2023-01-01", "2024-01-01", freq="h", inclusive="left")
    up = read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=local)),
                          "m.csv", unit="MW", timezone="Europe/Berlin")
    assert len(up.frame) == 8760
    assert np.isfinite(up.frame["office"]).all()


def test_energy_per_step_follows_each_rows_own_step():
    hourly = pd.date_range("2023-01-01", "2023-05-01", freq="h", inclusive="left")
    quarter = pd.date_range("2023-05-01", "2024-01-01", freq="15min", inclusive="left")
    frame = pd.concat([pd.DataFrame({"plant": 1000.0}, index=hourly),
                       pd.DataFrame({"plant": 250.0}, index=quarter)])
    up = read_load_upload(_csv(frame), "m.csv", unit="kWh")
    assert np.allclose(up.frame["plant"].to_numpy(), 1.0)


@pytest.mark.parametrize("bad", [float("nan"), -5.0, 0.0])
def test_annual_mwh_must_be_positive(bad):
    idx = _year()
    with pytest.raises(UploadFormatError, match="annual_mwh"):
        read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                         "m.csv", unit="MW", annual_mwh=bad)


def test_only_the_named_columns_are_read():
    idx = _year()
    frame = pd.DataFrame({"office": 1.0, "junk": -3.0}, index=idx)
    up = read_load_upload(_csv(frame), "m.csv", unit="MW", only={"office"})
    assert list(up.frame.columns) == ["office"]
    assert up.unmatched == ["junk"]


def test_a_header_that_is_a_load_name_keeps_its_name():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"pump (W)": 2.0}, index=idx)),
                          "m.csv", unit="MW", only={"pump (W)"})
    assert list(up.frame.columns) == ["pump (W)"]
    assert float(up.frame["pump (W)"].iloc[0]) == pytest.approx(2.0)


def test_mixed_offset_and_naive_timestamps_are_refused():
    idx = _year()
    text = pd.DataFrame({"office": 1.0}, index=idx).to_csv()
    lines = text.splitlines()
    lines[5] = lines[5].replace(",", "+01:00,", 1)
    with pytest.raises(UploadFormatError, match="offset"):
        read_load_upload("\n".join(lines).encode(), "m.csv", unit="MW")


def test_a_stray_off_hour_row_is_averaged_into_its_hour():
    idx = _year()
    frame = pd.DataFrame({"office": 1.0}, index=idx)
    frame.loc[pd.Timestamp("2023-03-01T00:30")] = 3.0
    up = read_load_upload(_csv(frame.sort_index()), "m.csv", unit="MW")
    assert float(up.frame["office"].loc["2023-03-01T00:00"]) == pytest.approx(2.0)


def test_a_european_csv_with_semicolons_and_decimal_commas_is_read():
    idx = _year()
    lines = ["timestamp;office"] + [f"{t:%Y-%m-%d %H:%M};1,5" for t in idx]
    up = read_load_upload("\n".join(lines).encode(), "m.csv", unit="MW")
    assert float(up.frame["office"].iloc[0]) == pytest.approx(1.5)


def test_lowercase_units_are_read():
    idx = _year()
    up = read_load_upload(_csv(pd.DataFrame({"office [kw]": 500.0}, index=idx)),
                          "m.csv", unit=None)
    assert float(up.frame["office"].iloc[0]) == pytest.approx(0.5)


def test_a_stated_timezone_beside_offsets_is_ignored_and_says_so():
    idx = _local_year("Europe/Berlin")
    up = read_load_upload(_csv(pd.DataFrame({"office": 1.0}, index=idx)),
                          "m.csv", unit="MW", timezone="America/New_York")
    assert up.meta["upload"]["timezone"] is None
    assert "timezone_ignored_file_has_offsets" in up.notes


def test_semicolon_readings_refuse_the_first_ambiguous_dot_in_file_order():
    idx = _year(2025)
    data = pd.DataFrame({"Office [MW]": "980", "Plant [MW]": "1,25"}, index=idx)
    data.iloc[0, 1] = "1.250"
    data.iloc[1, 0] = "1.125"
    with pytest.raises(
        UploadFormatError,
        match=r"row 2, column Plant[^:]*: 1\.250 can be a decimal",
    ):
        read_load_upload(data.to_csv(sep=";").encode(), "readings.csv", unit=None)


def test_semicolon_readings_honor_clear_decimal_comma_and_thousands():
    idx = _year(2025)
    cells = np.resize(["980", "1,25", "1.250,5", "2.350.500"], len(idx))
    data = pd.DataFrame({"office [MW]": cells, "ignored [MW]": "1.250"}, index=idx)
    result = read_load_upload(
        data.to_csv(sep=";").encode(), "load.csv", unit=None, only={"office"}
    )
    np.testing.assert_array_equal(result.frame.iloc[:4, 0], [980, 1.25, 1250.5, 2350500])


def test_date_only_hyphen_midnights_stay_on_the_naive_wall_clock():
    hours = _year(2025)
    labels = [
        stamp.strftime("%d-%m-%Y" if stamp.hour == 0 else "%d-%m-%Y %H:%M")
        for stamp in hours
    ]
    values = np.asarray(hours.month * 100 + hours.day, dtype=float)
    result = read_load_upload(
        _csv(pd.DataFrame({"office [MW]": values}, index=labels)),
        "readings.csv",
        unit=None,
    )
    np.testing.assert_array_equal(result.frame["office"], values)
    assert result.frame.loc["2025-02-01 12:00", "office"] == 201
    assert "time_basis_assumed_utc" in result.notes


def test_date_only_hyphen_row_does_not_supply_a_utc_offset():
    csv = b"time,office [MW]\n31-01-2025,131\n31-01-2025 01:00+0000,132\n"
    with pytest.raises(UploadFormatError, match="some timestamps carry a UTC offset"):
        read_load_upload(csv, "readings.csv", unit=None)


def test_text_workbook_refuses_first_ambiguous_requested_cell():
    idx = _year(2025)
    data = pd.DataFrame(
        {"Office [MW]": 100, "Plant [MW]": 200, "Ignored [MW]": "1.250"}, index=idx
    ).astype(object)
    data.iloc[1, 1] = "1.250"
    data.iloc[2, 0] = "2.375"
    stream = io.BytesIO()
    data.to_excel(stream, engine="openpyxl")
    with pytest.raises(UploadFormatError, match=r"row 3.*Plant.*1\.250"):
        read_load_upload(
            stream.getvalue(), "readings.xlsx", unit=None, only={"Office", "Plant"}
        )


def test_workbook_preserves_zero_leading_text_and_native_numbers():
    idx = _year(2025)
    data = pd.DataFrame({"Office [MW]": 100}, index=idx).astype(object)
    data.iloc[:4, 0] = ["0.125", 2.375, 0.125, 1250]
    stream = io.BytesIO()
    data.to_excel(stream, engine="openpyxl")
    result = read_load_upload(stream.getvalue(), "readings.xlsx", unit=None)
    np.testing.assert_array_equal(result.frame.iloc[:4, 0], [0.125, 2.375, 0.125, 1250])


def test_semicolon_zero_leading_decimal_point_is_unambiguous():
    idx = _year(2025)
    data = pd.DataFrame({"Office [MW]": "980"}, index=idx)
    data.iloc[:3, 0] = ["0.125", "0,250", "0.375"]
    result = read_load_upload(data.to_csv(sep=";").encode(), "readings.csv", unit=None)
    np.testing.assert_array_equal(result.frame.iloc[:3, 0], [0.125, 0.25, 0.375])


@pytest.mark.parametrize("separator", [";", ","])
def test_load_header_limit_precedes_full_reader(monkeypatch, separator):
    from services.profile_gen import load_upload

    calls = []
    reader = pd.read_csv

    def track(*args, **kwargs):
        calls.append(kwargs.get("nrows"))
        return reader(*args, **kwargs)

    monkeypatch.setattr(load_upload.pd, "read_csv", track)
    headings = ["Time", *[f"Meter {i} [MW]" for i in range(2001)]]
    data = (separator.join(headings) + "\n").encode()
    with pytest.raises(load_upload.UploadFormatError, match="up to 2,000 columns"):
        load_upload._read_table(data, "load.csv")
    assert calls in ([], [0])


@pytest.mark.parametrize("values", [["1234.567"], ["1.250", "12.5"], ["1.250", "0.75"]])
def test_unambiguous_dot_is_decimal(values):
    from services.profile_gen import load_upload

    table = pd.DataFrame({"meter": values})
    load_upload._read_number_text(table, decimal_comma=True)
    assert pd.to_numeric(table["meter"]).tolist() == [float(value) for value in values]


@pytest.mark.parametrize("value", ["inf", "-inf"])
def test_infinite_reading_is_not_a_number(value):
    from services.profile_gen import load_upload

    data = f"Time,Office [MW]\n2025-01-01 00:00,{value}\n2025-01-01 01:00,1\n".encode()
    with pytest.raises(load_upload.UploadFormatError, match="not a number"):
        load_upload.read_load_upload(data, "load.csv", unit=None)


@pytest.mark.parametrize("load_columns", [2000, 2001])
def test_workbook_load_column_limit_counts_only_loads(load_columns):
    from services.profile_gen import load_upload

    buffer = io.BytesIO()
    headings = [f"Meter {i} [MW]" for i in range(load_columns)]
    frame = pd.DataFrame(columns=headings)
    frame.index.name = "Time"
    frame.to_excel(buffer, engine="openpyxl")
    if load_columns == 2001:
        with pytest.raises(load_upload.UploadFormatError, match="up to 2,000 columns"):
            load_upload._read_table(buffer.getvalue(), "load.xlsx")
    else:
        table, kind = load_upload._read_table(buffer.getvalue(), "load.xlsx")
        assert kind == "workbook"
        assert table.columns.tolist() == headings


def test_decimal_evidence_cannot_cross_load_columns():
    from services.profile_gen import load_upload

    table = pd.DataFrame({"Example A": ["1234.567", "12.5"], "Example B": ["1.250", "2"]})
    with pytest.raises(UploadFormatError, match=r"row 2, column Example B: 1\.250"):
        load_upload._read_number_text(table, decimal_comma=True)


@pytest.mark.parametrize(
    ("values", "row"),
    [
        (["1.250,5", "12.5", "1.250"], 4),
        (["1.250.000", "1.250", "12.5"], 3),
        (["850,5", "12.5", "1.250"], 4),
    ],
)
def test_semicolon_decimal_evidence_does_not_override_grouping(values, row):
    rows = "\n".join(f"2025-01-01 0{hour}:00Z;{value}" for hour, value in enumerate(values))
    data = f"Time;Office [MW]\n{rows}\n".encode()
    with pytest.raises(UploadFormatError, match=rf"row {row}, column Office.*1\.250 can be"):
        read_load_upload(data, "readings.csv", unit=None)


def test_measured_load_accepts_compact_utc_dates():
    idx = _year(2025)
    data = pd.DataFrame({"Office [MW]": np.arange(len(idx)) + 1}, index=idx.strftime("%Y%m%dT%H%MZ"))
    result = read_load_upload(data.to_csv().encode(), "readings.csv", unit=None)
    assert result.frame.loc["2025-02-01 00:00", "Office"] == 745


def test_numeric_text_normalization_keeps_native_values():
    from services.profile_gen import load_upload

    table = pd.DataFrame({"meter": [1250, "850,5", None]})
    load_upload._read_number_text(table, decimal_comma=True)
    assert table["meter"].iloc[:2].tolist() == [1250, "850.5"]
    assert pd.isna(table["meter"].iloc[2])
