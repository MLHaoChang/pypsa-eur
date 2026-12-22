"""DC 27 PR1: `contingency_dispatch_view.read` serves each event's stored dispatch series, re-checked.

The records are written by hand: the reader copies what is stored, so a stored shape is all it needs.
"""

from __future__ import annotations

import copy
import types

import pytest

from services.solver import contingency_dispatch as cd
from services.solver import contingency_dispatch_view as V


def _dispatch(n=3):
    return {
        "snapshots": [f"2030-01-01T0{i}:00:00" for i in range(n)],
        "series": [
            {"kind": "generator", "carrier": "diesel", "mw": [7.0] * n},
            {"kind": "storage", "carrier": "battery", "mw": [1.0] * n},
            {"kind": "import", "carrier": "import", "mw": [0.0] * n},
            {"kind": "shed", "carrier": "shed", "mw": [2.0] * n},
        ],
        "total": n,
        "shown": n,
        "truncated": False,
    }


def _record(dispatch=None, *, with_key=True):
    res = {
        "weight": 0.001,
        "cost": 5.0,
        "covered": False,
        "served_share": 0.9,
        "expected_shortfall_mwh_per_yr": 1.0,
    }
    if with_key:
        res["dispatch"] = dispatch
    return types.SimpleNamespace(
        meta={
            cd.META_KEY: {
                "inputs": {
                    "scenarios": [
                        {
                            "name": "grid loss",
                            "kind": "grid_loss",
                            "outaged": [["Link", "import"]],
                            "frequency_per_year": 1.0,
                            "duration_h": 8.0,
                        }
                    ],
                    "critical_loads": ["dc"],
                    "voll": 10_000.0,
                },
                "result": {
                    "total": 10.0,
                    "objective": 10.0,
                    "cost": {"normal": 5.0, "emergency": 5.0},
                    "scenarios": {"grid loss": res},
                },
            }
        }
    )


def _event(rec):
    return V.read(rec)["events"][0]


def test_an_old_record_reads_as_before_with_a_null_dispatch():
    old = V.read(_record(with_key=False))
    assert old["events"][0]["dispatch"] is None
    new = V.read(_record(_dispatch()))
    for k in old:
        if k != "events":
            assert old[k] == new[k], k
    a, b = dict(old["events"][0]), dict(new["events"][0])
    a.pop("dispatch"), b.pop("dispatch")
    assert a == b


def test_a_stored_null_stays_null():
    assert _event(_record(None))["dispatch"] is None


def test_a_well_formed_block_reads_as_stored():
    d = _dispatch()
    got = _event(_record(copy.deepcopy(d)))["dispatch"]
    assert got == {**d, "series_total": 4}


def test_a_truncated_block_says_so():
    d = _dispatch()
    d["total"] = 9
    got = _event(_record(d))["dispatch"]
    assert (got["total"], got["shown"], got["truncated"]) == (9, 3, True)


@pytest.mark.parametrize(
    "bad",
    [
        "x",
        [],
        {"snapshots": "abc", "series": []},
        {"snapshots": [1, 2, 3], "series": []},
        {"snapshots": ["a"], "series": "x"},
    ],
)
def test_an_unreadable_block_is_null(bad):
    assert _event(_record(bad))["dispatch"] is None


@pytest.mark.parametrize(
    "series",
    [
        {"kind": "nuclear", "carrier": "x", "mw": [1.0, 1.0, 1.0]},  # unknown kind
        {"kind": "generator", "carrier": 3, "mw": [1.0, 1.0, 1.0]},  # carrier not text
        {"kind": "generator", "carrier": "x", "mw": [1.0, 1.0]},  # wrong length
        {"kind": "generator", "carrier": "x", "mw": "111"},  # not a list
        "generator",
    ],
)
def test_a_malformed_series_is_dropped_and_counted(series):
    d = _dispatch()
    d["series"].insert(1, series)
    got = _event(_record(d))["dispatch"]
    assert [s["carrier"] for s in got["series"]] == ["diesel", "battery", "import", "shed"]
    assert got["series_total"] == 5
    assert got["truncated"] is True


@pytest.mark.parametrize("x", [float("nan"), float("inf"), True, "1", None])
def test_an_unreadable_value_is_null_never_zero(x):
    d = _dispatch()
    d["series"][0]["mw"][1] = x
    got = _event(_record(d))["dispatch"]
    assert got["series"][0]["mw"] == [7.0, None, 7.0]
    assert got["truncated"] is False


def test_points_at_the_cap_read_and_one_above_is_null(monkeypatch):
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4 * 3)
    assert _event(_record(_dispatch()))["dispatch"] is not None
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4 * 3 - 1)
    assert _event(_record(_dispatch()))["dispatch"] is None


def test_shown_never_exceeds_total_and_snapshot_labels_are_cut():
    d = _dispatch()
    d["total"] = 1
    d["snapshots"][0] = "x" * 500
    got = _event(_record(d))["dispatch"]
    assert got["shown"] == 3
    assert got["total"] == 3
    assert got["snapshots"][0] == "x" * V.NAME_CAP


def test_counts_come_from_the_series_not_the_stored_figures():
    d = _dispatch()
    d["shown"] = 99
    d["total"] = "many"
    got = _event(_record(d))["dispatch"]
    assert (got["shown"], got["total"], got["truncated"]) == (3, 3, False)
