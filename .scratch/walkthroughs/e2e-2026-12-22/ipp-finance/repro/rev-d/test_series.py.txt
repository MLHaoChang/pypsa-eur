"""Series import: (a) naive + timezone refused though the tool text offers it; (b) missing quarter-hours averaged silently."""

import pandas as pd
from services.commercial import lp_bindings as L
from services.library import series_io as S


def test_a():
    ix = pd.date_range("2030-01-01", periods=48, freq="h")
    for tz in (None, "Europe/Berlin"):
        try:
            s = S.series_from([str(t) for t in ix], [1.0] * 48, tz)
            print("AA", tz, "ok", s.index[:1])
        except S.SeriesInputError as e:
            print("AA", tz, "REFUSED", e)


def test_b():
    q = pd.date_range("2030-01-01", periods=96, freq="15min")
    v = [10.0, 10.0, 10.0, 490.0] * 24
    keep = [
        i for i in range(96) if i % 4 != 3 or i >= 48
    ]  # the expensive quarter is missing for 12 h
    try:
        s = S.series_from([str(q[i]) for i in keep], [v[i] for i in keep])
        print("BB accepted", len(s))
    except S.SeriesInputError as e:
        return print("BB refused", e)
    r = L.align_to_snapshots(s, pd.date_range("2030-01-01", periods=24, freq="h"))
    print("BB", r.iloc[[0, 1, 12, 13]].tolist(), r.isna().sum(), "right 130 or NaN")
    keep = list(range(0, 92))
    s = S.series_from(
        [str(q[i]) for i in keep if i % 4 != 0 or i > 8],
        [1.0] * len([i for i in keep if i % 4 != 0 or i > 8]),
    )
    print(
        "BB",
        L.align_to_snapshots(s, pd.date_range("2030-01-01", periods=24, freq="h"))
        .isna()
        .sum(),
    )


def test_c():
    from harness.edit_card_library import _series_cells

    ix = pd.date_range("2030-01-01", periods=48, freq="h")
    a, b = (pd.Series(v, index=ix) for v in (50.0, 5000.0))
    print("CC", _series_cells(a), _series_cells(a) == _series_cells(b))
