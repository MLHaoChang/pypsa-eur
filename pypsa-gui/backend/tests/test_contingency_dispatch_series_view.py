"""DC 27 PR1: `contingency_dispatch_view.read` serves each event's stored dispatch series, re-checked.

Most records are written by hand: the reader copies what is stored, so a stored shape is all it needs. The
master-shape tests strip `dispatch` from a solved record (GK A (66) P5, GK B (113) R9).
"""

from __future__ import annotations

import copy
import json
import types

import pytest

from services.solver import contingency_dispatch as cd
from services.solver import contingency_dispatch_view as V
from tests.conftest import install_network_into_backend
from tests.test_contingency_dispatch_view import URL, solved  # noqa: F401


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
        "period": None,
        "note": cd.DISPATCH_NOTE,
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


def _got(d):
    return _event(_record(d))["dispatch"]


# ── absent, unreadable, too large (R6) ────────────────────────────────────────


def test_an_old_record_reads_as_before_with_a_named_line():
    old = V.read(_record(with_key=False))
    assert old["events"][0]["dispatch"] is None
    assert old["events"][0]["dispatch_message"] == V.DISPATCH_NOT_RECORDED
    new = V.read(_record(_dispatch()))
    assert new["events"][0]["dispatch_message"] is None
    for e in (*old["events"], *new["events"]):
        e.pop("dispatch"), e.pop("dispatch_message")
    assert old == new


def test_reading_never_writes_back():
    rec = _record(with_key=False)
    before = copy.deepcopy(rec.meta)
    V.read(rec)
    assert rec.meta == before


def test_a_stored_null_is_unreadable():
    ev = _event(_record(None))
    assert (ev["dispatch"], ev["dispatch_message"]) == (None, V.DISPATCH_UNREADABLE)


@pytest.mark.parametrize(
    "bad",
    [
        "x",
        [],
        {"snapshots": "abc", "series": []},
        {"snapshots": ["a"], "series": "x"},
        {"snapshots": ["a"], "series": []},  # no series at all
        {
            "snapshots": ["a"],
            "series": [{"kind": "x", "carrier": "x", "mw": [1.0]}],
        },  # all dropped
    ],
)
def test_an_unreadable_block_is_null_with_its_line(bad):
    ev = _event(_record(bad))
    assert (ev["dispatch"], ev["dispatch_message"]) == (None, V.DISPATCH_UNREADABLE)


@pytest.mark.parametrize("bad", [1, None, b"x"])
def test_a_snapshot_that_is_not_text_makes_the_block_unreadable(bad):
    d = _dispatch()
    d["snapshots"][1] = bad
    assert _got(d) is None


@pytest.mark.parametrize("total", [0, None, "x", True])
def test_an_empty_window_without_a_positive_total_is_unreadable(total):
    d = _dispatch(0)
    d["total"] = total
    ev = _event(_record(d))
    assert (ev["dispatch"], ev["dispatch_message"]) == (None, V.DISPATCH_UNREADABLE)


def test_a_bool_total_is_not_a_count():
    d = _dispatch(1)
    d["total"] = True
    got = _got(d)
    assert (got["total"], got["truncated"]) == (None, True)


def test_a_window_too_large_to_keep_says_so():
    d = _dispatch(0)
    d["total"] = 8760
    ev = _event(_record(d))
    got = ev["dispatch"]
    assert (got["shown"], got["total"], got["truncated"], got["snapshots"]) == (
        0,
        8760,
        True,
        [],
    )
    assert ev["dispatch_message"] == V.DISPATCH_TOO_LARGE
    assert got["complete"] is False


# ── a served block ────────────────────────────────────────────────────────────


def test_a_well_formed_block_reads_as_stored():
    d = _dispatch()
    got = _got(copy.deepcopy(d))
    assert got == {
        **d,
        "series_total": 4,
        "series_dropped": 0,
        "null_values": 0,
        "complete": True,
    }


def test_negative_values_go_out_unchanged():
    d = _dispatch()
    d["series"][1]["mw"] = [-1.5, 0.0, 2.5]
    assert _got(d)["series"][1]["mw"] == [-1.5, 0.0, 2.5]


def test_period_and_note_are_texts_cut_to_their_caps():
    d = _dispatch()
    d["period"], d["note"] = "2030" * 100, "n" * 5000
    got = _got(d)
    assert (got["period"], got["note"]) == ("2030" * 20, "n" * V.TEXT_CAP)
    d["period"], d["note"] = 2030, ["x"]
    got = _got(d)
    assert (got["period"], got["note"]) == (None, None)


def test_snapshot_labels_are_cut():
    d = _dispatch()
    d["snapshots"][0] = "x" * 500
    assert _got(d)["snapshots"][0] == "x" * V.NAME_CAP


# ── counts (R5, R7) ───────────────────────────────────────────────────────────


def test_a_cut_window_says_so():
    d = _dispatch()
    d["total"] = 9
    got = _got(d)
    assert (got["total"], got["shown"], got["truncated"], got["complete"]) == (
        9,
        3,
        True,
        False,
    )


@pytest.mark.parametrize("total", [None, "many", 2.0, True, 2, -1])
def test_an_unreadable_or_too_small_total_reads_null_and_cut(total):
    d = _dispatch()
    d["total"] = total
    if total is None:
        d.pop("total")
    got = _got(d)
    assert (got["total"], got["shown"], got["truncated"], got["complete"]) == (
        None,
        3,
        True,
        False,
    )


def test_a_stored_truncated_flag_is_kept():
    d = _dispatch()
    d["truncated"] = True
    got = _got(d)
    assert (got["truncated"], got["complete"]) == (True, False)


def test_the_stored_shown_is_not_read():
    d = _dispatch()
    d["shown"] = 99
    assert _got(d)["shown"] == 3


@pytest.mark.parametrize(
    "series",
    [
        {"kind": "nuclear", "carrier": "x", "mw": [1.0, 1.0, 1.0]},  # unknown kind
        {"kind": 3, "carrier": "x", "mw": [1.0, 1.0, 1.0]},  # kind not text
        {"kind": "generator", "carrier": 3, "mw": [1.0, 1.0, 1.0]},  # carrier not text
        {"kind": "generator", "carrier": "x", "mw": [1.0, 1.0]},  # too short
        {"kind": "generator", "carrier": "x", "mw": [1.0] * 4},  # too long
        {"kind": "generator", "carrier": "x", "mw": "111"},  # not a list
        "generator",
    ],
)
def test_a_malformed_series_is_dropped_and_counted(series):
    d = _dispatch()
    d["series"].insert(1, series)
    got = _got(d)
    assert [s["carrier"] for s in got["series"]] == [
        "diesel",
        "battery",
        "import",
        "shed",
    ]
    assert (got["series_total"], got["series_dropped"]) == (5, 1)
    assert (got["truncated"], got["complete"]) == (False, False)


@pytest.mark.parametrize(
    "x", [float("nan"), float("inf"), -float("inf"), True, "1", None, 10**400]
)
def test_an_unreadable_value_is_null_never_zero(x):
    d = _dispatch()
    d["series"][0]["mw"][1] = x
    got = _got(d)
    assert got["series"][0]["mw"] == [7.0, None, 7.0]
    assert (got["null_values"], got["truncated"], got["complete"]) == (1, False, False)


# ── caps (R8) ─────────────────────────────────────────────────────────────────


def test_points_at_the_cap_read_and_one_above_is_null(monkeypatch):
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4 * 3)
    assert _got(_dispatch()) is not None
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4 * 3 - 1)
    assert _got(_dispatch()) is None


def test_stored_snapshots_at_the_cap_read_and_one_above_is_null(monkeypatch):
    # One series, so points equal snapshots: the snapshot cap is what binds.
    d = _dispatch(5)
    d["series"] = d["series"][:1]
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 5)
    assert _got(copy.deepcopy(d)) is not None
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4)
    assert _got(copy.deepcopy(d)) is None


def test_stored_series_at_the_cap_read_and_one_above_is_null(monkeypatch):
    # Zero snapshots, so points are 0: the series-count cap is what binds.
    d = _dispatch(0)
    d["total"] = 10
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 4)
    assert _got(copy.deepcopy(d)) is not None
    monkeypatch.setattr(cd, "MAX_DISPATCH_POINTS", 3)
    assert _got(copy.deepcopy(d)) is None


# ── master's shape, through read() and the route (P5, R9) ────────────────────


def _stripped(solved):  # noqa: F811
    meta = copy.deepcopy(solved.meta)
    for res in meta[cd.META_KEY]["result"]["scenarios"].values():
        res.pop("dispatch")
    return meta


def _without_dispatch(payload):
    for ev in payload["events"]:
        ev.pop("dispatch"), ev.pop("dispatch_message")
    return payload


def test_a_record_in_masters_shape_reads_as_before(solved):  # noqa: F811
    old = _stripped(solved)
    before = copy.deepcopy(old)
    got = V.read(types.SimpleNamespace(meta=old))
    assert old == before  # never written back
    assert all(
        (ev["dispatch"], ev["dispatch_message"]) == (None, V.DISPATCH_NOT_RECORDED)
        for ev in got["events"]
    )
    assert all(ev["dispatch_message"] is None for ev in V.read(solved)["events"])
    assert _without_dispatch(got) == _without_dispatch(V.read(solved))


def _route_with_meta(client, solved, meta):  # noqa: F811
    keep = solved.meta
    solved.meta = meta
    try:
        install_network_into_backend(solved)
        return client.get(URL)
    finally:
        solved.meta = keep


def test_the_route_serves_masters_shape_as_before(client, solved):  # noqa: F811
    install_network_into_backend(solved)
    new = client.get(URL).json()
    r = _route_with_meta(client, solved, _stripped(solved))
    assert r.status_code == 200, r.text
    old = r.json()
    assert [ev["dispatch_message"] for ev in old["events"]] == [V.DISPATCH_NOT_RECORDED]
    assert _without_dispatch(old) == _without_dispatch(new)


@pytest.mark.parametrize(
    "bad", ["x", {"snapshots": [1], "series": 3}, {"series": [None]}]
)
def test_a_malformed_dispatch_through_the_route_answers_200(client, solved, bad):  # noqa: F811
    meta = copy.deepcopy(solved.meta)
    for res in meta[cd.META_KEY]["result"]["scenarios"].values():
        res["dispatch"] = bad
    r = _route_with_meta(client, solved, meta)
    assert r.status_code == 200, r.text
    assert json.loads(r.text)["events"][0]["dispatch_message"] == V.DISPATCH_UNREADABLE
