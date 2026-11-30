"""template-e2e 09 (b) / 12 (a): the staged concentrator's default horizon is one chronological window
per period (owner decision TE0912-HORIZON-1; GK A (40) W1–W5, B1–B5).

The window: 1,030 consecutive hours from cycle 12 (hour 6,048, day 252) of the template's year, two
vessels at the year's own rate (8,760 h / 17 vessels), weighted to the year. The full year stays a
builder option and builds exactly today's network."""

from __future__ import annotations

import filecmp
import hashlib
import importlib.util
import pathlib

import numpy as np
import pandas as pd
import pytest

from project_templates import eh_templates as T
from services.solver import process_uc as PU
from services.validation_service import _check_inventory_cadence

TID = "eh_concentrator_staged"
TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
#: `_digest` of the year build on master adb3db68 / e22144e0, before the window (B2).
YEAR_DIGEST = "c70df3498a1a886483c7da77381895ca5a972b19d096a91578327dbfd38237b0"


def _module():
    """The concentrator module ``eh_templates`` registered (loaded by file path)."""
    return T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"].__globals__


def _digest(n) -> str:
    """The network's static and time-varying data, weightings included. ``efficiency2`` on a Link with no
    ``bus2`` is not read by the LP and is blanked: it reads NaN on a process's first build and 1.0 after
    (pre-existing, not the window's)."""
    h = hashlib.sha256()
    for name in ("buses", "generators", "links", "loads", "stores", "storage_units", "carriers"):
        df = getattr(n, name)
        if name == "links":
            df = df.copy()
            df.loc[df["bus2"].fillna("") == "", "efficiency2"] = np.nan
        h.update(name.encode())
        h.update(pd.util.hash_pandas_object(df.sort_index(axis=1).astype(str), index=True).values.tobytes())
        h.update(",".join(sorted(df.columns)).encode())
        for attr, ts in sorted(getattr(n, name + "_t").items()):
            if ts.empty:
                continue
            h.update(attr.encode())
            h.update(pd.util.hash_pandas_object(ts.sort_index(axis=1), index=True).values.tobytes())
    h.update(pd.util.hash_pandas_object(n.snapshot_weightings, index=True).values.tobytes())
    h.update(pd.util.hash_pandas_object(n.investment_period_weightings, index=True).values.tobytes())
    return h.hexdigest()


@pytest.fixture(scope="module")
def window():
    return T.BUILDERS[TID]()


@pytest.fixture(scope="module")
def year():
    C = _module()
    return C["build_eh_concentrator_staged"](T, time_base="year")


def test_the_default_is_one_window_per_period(window):
    C = _module()
    assert (C["WINDOW_START_H"], C["WINDOW_HOURS"]) == (12 * C["SHIP_CYCLE_H"], 1030)
    sns = window.snapshots
    assert len(sns) == 3 * 1030
    for y in C["YEARS"]:
        ts = pd.DatetimeIndex(sns[sns.get_level_values(0) == y].get_level_values(1))
        assert ts[0] == C["year_index"]()[6048]                      # the cycle boundary, day 252
        assert (ts[1:] - ts[:-1] == pd.Timedelta(hours=1)).all()    # chronological, hourly


def test_the_window_is_weighted_to_the_year_and_stores_count_hours(window):
    w = window.snapshot_weightings
    per_period = w.groupby(level=0).sum()
    assert np.allclose(per_period["objective"], 8760.0)
    assert np.allclose(per_period["generators"], 8760.0)
    assert np.allclose(w["stores"], 1.0)


def test_the_window_carries_its_marker_and_passes_the_cadence_check(window):
    assert window.meta.get("time_base") == "window"
    assert PU.is_window_base(window) and not PU.is_year_base(window)
    assert _check_inventory_cadence(window) == []


def test_the_window_holds_two_vessels_at_the_years_rate(window):
    C = _module()
    ship = window.loads_t.p_set["shipments"]
    first = ship.xs(C["YEARS"][0], level=0).to_numpy() > 0
    starts = np.flatnonzero(first & ~np.r_[False, first[:-1]])
    assert len(starts) == 2
    # 8,760 / 1,030 × 2 = 17.0 vessels a year, as the year's 17.
    assert 8760 / len(first) * len(starts) == pytest.approx(C["VESSELS"], rel=0.01)


def test_the_year_option_builds_todays_network(year):
    assert "time_base" not in year.meta
    assert PU.is_year_base(year)
    assert _digest(year) == YEAR_DIGEST


def test_the_window_has_no_weighted_start_cost(window):
    """W2: the process units start and stop at no cost, so the weighting cannot misstate one."""
    assert PU.weighted_start_cost_units(window) == []
    units = window.links.loc[window.links.committable.astype(bool)]
    assert len(units) and (units[["start_up_cost", "shut_down_cost"]] == 0).all().all()


def test_the_check_samples_two_weeks_inside_each_window(window):
    C = _module()
    for y in C["YEARS"]:
        wins = PU._windows(window, y)
        assert [h for h, _ in wins] == [173, 688]
        assert all(len(s) == PU.CHECK_WINDOW for _, s in wins)
    assert "2 sampled weeks per period" in PU.plain_note(window)


def test_the_template_recommends_six_calculation_steps():
    assert T.TEMPLATE_META[TID]["budget_solves"] == 6


def test_only_the_concentrators_sidecars_differ_from_a_fresh_write(tmp_path):
    """B1: every template's sidecars on disk equal a fresh `write_sidecars`."""
    spec = importlib.util.spec_from_file_location("_eh_templates_b1", TEMPLATES / "eh_templates.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for tid in mod.TEMPLATE_META:
        out = tmp_path / tid
        out.mkdir()
        mod.write_sidecars(out, tid)
        for f in sorted(p for p in out.rglob("*") if p.is_file()):
            rel = f.relative_to(out)
            assert filecmp.cmp(f, TEMPLATES / tid / rel, shallow=False), f"{tid}/{rel}"
