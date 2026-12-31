# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Planned stops of process units in the product simulation (task 83, PR 1)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import product_dispatch as P
from services.adequacy.product_reliability import product_reliability
from services.adequacy.product_system import read_system
from services.adequacy.ram_inputs import YEAR_H, Window

RATE = 100.0  # t an hour: what the mill makes, and what the contract takes
STOP = (100, 340)  # hours of the year: a planned stop of 240 h
RUN = 480  # hours followed: the stop and some days around it


def _mill(
    hours: int = YEAR_H,
    start: str = "2030-01-01",
    weight: float | None = None,
    stock: float = 0.0,
    **unit,
) -> pypsa.Network:
    """One mill of 100 t/h in front of a contract of 100 t/h: no spare, so nothing can be made up."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range(start, periods=hours, freq="h"))
    n.snapshot_weightings["objective"] = n.snapshot_weightings["generators"] = (
        weight or YEAR_H / hours
    )
    n.add("Carrier", ["AC", "ore"])
    n.add("Bus", "site", carrier="AC")
    n.add("Bus", "concentrate", carrier="ore", unit="t")
    n.add("Generator", "supply", bus="site", p_nom=50.0)
    n.add("Link", "mill", bus0="site", bus1="concentrate", p_nom=10.0, efficiency=10.0, eh_process=True, **unit)  # fmt: skip
    n.add("Load", "contract", bus="concentrate", p_set=RATE)
    if stock:
        n.add("Store", "stockpile", bus="concentrate", e_nom=stock)
    return n


def _missed(system, down=None, hours: int = RUN) -> np.ndarray:
    account = P.Dispatch(system).run(down or {}, system.year[:hours])
    return account.short["concentrate"]


def _out(*spans, hours: int = RUN) -> np.ndarray:
    out = np.zeros(hours, dtype=bool)
    for a, z in spans:
        out[a:z] = True
    return out


def test_a_stop_of_240_h_at_100_t_an_hour_misses_24000_t():
    """By hand: 240 h x 100 t/h = 24,000 t, with no stock and nothing to make it up with."""
    system = read_system(_mill(), windows=[Window("mill", *STOP)])
    missed = _missed(system)
    assert missed.sum() == pytest.approx(24_000.0)
    np.testing.assert_allclose(missed[slice(*STOP)], RATE)
    assert system.planned == (("link:mill", 240),)
    assert system.not_counted == ()


def test_without_windows_the_system_is_the_one_it_was():
    n = _mill(168)
    plain, same = read_system(n), read_system(n, windows=())
    np.testing.assert_array_equal(plain.year, same.year)
    np.testing.assert_array_equal(plain.flows[1].high, same.flows[1].high)
    assert plain.flows[1].high.size == 168
    assert plain.planned == () and plain.not_counted == ()
    assert _missed(plain).sum() == 0.0


@pytest.mark.parametrize("weight", [52.0, None])
def test_a_week_that_stands_for_the_year_has_the_stop_once(weight):
    """One week repeated: the stop is 240 h of the year, not 240 h of every week (GK A2 (14) item 1)."""
    system = read_system(_mill(168, weight=weight), windows=[Window("mill", *STOP)])
    mill = next(f for f in system.flows if f.machine == "link:mill")
    assert np.flatnonzero(mill.high == 0.0).tolist() == list(range(*STOP))
    assert system.planned == (("link:mill", 240),)
    assert _missed(system).sum() == pytest.approx(24_000.0)


def test_a_repeated_week_counts_the_year_from_its_first_modelled_hour():
    """The week begins on 1 March, hour 1,416 of the year: a stop in hours 0 to 240 of the year comes that much before
    the year is round."""
    first = 59 * 24
    system = read_system(_mill(168, start="2030-03-01"), windows=[Window("mill", 0, 240)])  # fmt: skip
    mill = next(f for f in system.flows if f.machine == "link:mill")
    begin = YEAR_H - first
    assert np.flatnonzero(mill.high == 0.0).tolist() == list(range(begin, begin + 240))


def test_a_year_on_its_dates_puts_the_stop_on_its_dates():
    system = read_system(_mill(start="2030-03-01"), windows=[Window("mill", 0, 240)])
    mill = next(f for f in system.flows if f.machine == "link:mill")
    begin = YEAR_H - 59 * 24
    assert np.flatnonzero(mill.high == 0.0).tolist() == list(range(begin, begin + 240))


def test_a_failure_in_the_stop_counts_nothing_twice():
    system = read_system(_mill(), windows=[Window("mill", *STOP)])
    inside = _missed(system, {"link:mill": _out((200, 220))})
    assert inside.sum() == pytest.approx(24_000.0)
    # 10 h more: the hours of the failure that lie outside the stop.
    across = _missed(system, {"link:mill": _out((330, 350))})
    assert across.sum() == pytest.approx(25_000.0)


def test_a_stock_that_covers_the_stop_leaves_nothing_missed():
    system = read_system(_mill(stock=24_000.0), windows=[Window("mill", *STOP)])
    assert _missed(system).sum() == pytest.approx(0.0, abs=1e-3)


def test_half_the_stock_covers_half_the_stop():
    system = read_system(_mill(stock=12_000.0), windows=[Window("mill", *STOP)])
    assert _missed(system).sum() == pytest.approx(12_000.0, abs=1e-3)


def test_the_stop_forces_a_unit_off_whatever_its_running_time_and_ramp():
    """A mill that is on or off, runs 24 h at least and ramps a tenth an hour (GK A2 (14) item 3)."""
    limits = dict(committable=True, p_min_pu=0.4, min_up_time=24, min_down_time=8, ramp_limit_up=0.1, ramp_limit_down=0.1)  # fmt: skip
    system = read_system(_mill(**limits), windows=[Window("mill", *STOP)])
    account = P.Dispatch(system).run({}, system.year[:RUN])
    np.testing.assert_allclose(account.short["concentrate"][slice(*STOP)], RATE)
    np.testing.assert_allclose(account.loads["link:mill"][slice(*STOP)], 0.0)
    # It ran before the stop and runs again after it.
    assert account.loads["link:mill"][: STOP[0] - 12].min() > 0.0
    assert account.loads["link:mill"][-24:].min() > 0.0


def test_two_stops_of_one_unit_and_a_stop_of_the_supply():
    windows = [Window("mill", 100, 120), Window("mill", 200, 230), Window("supply", 300, 310)]  # fmt: skip
    system = read_system(_mill(), windows=windows)
    assert system.planned == (("link:mill", 50), ("supply", 10))
    assert _missed(system).sum() == pytest.approx(6_000.0)


@pytest.mark.parametrize(
    "name, says",
    [
        ("pump", "“pump” is not a unit of this simulation"),
        ("stockpile", "“stockpile” is a store"),
    ],
)
def test_a_stop_that_is_not_counted_is_named(name, says):
    system = read_system(_mill(stock=500.0), windows=[Window(name, *STOP), Window("mill", 0, 24)])  # fmt: skip
    assert len(system.not_counted) == 1 and says in system.not_counted[0]
    assert system.planned == (("link:mill", 24),)


def test_without_dates_no_stop_is_placed_and_the_result_says_so():
    n = _mill(168)
    n.set_snapshots(range(168))
    n.snapshot_weightings["generators"] = YEAR_H / 168
    n.loads_t.p_set = n.loads_t.p_set.iloc[0:0]
    system = read_system(n, windows=[Window("mill", *STOP)])
    assert system.planned == ()
    assert len(system.not_counted) == 1 and "no dates" in system.not_counted[0]


def test_the_result_names_the_stops_and_what_is_not_counted():
    windows = [Window("mill", *STOP), Window("pump", 0, 24)]
    result = product_reliability(_mill(), looks=(2,), windows=windows, workers=1)
    period = result["periods"]["ALL"]
    assert period["planned_stops"] == [{"name": "mill", "hours": 240}]
    assert period["not_counted"] and "“pump”" in period["not_counted"][0]
    assert period["products"]["concentrate"]["missed_without_outages"] == pytest.approx(24_000.0)  # fmt: skip
    assert any("planned stop" in note.lower() for note in period["notes"])


def test_a_result_without_stops_keeps_its_keys():
    period = product_reliability(_mill(168), looks=(2,), workers=1)["periods"]["ALL"]
    assert "planned_stops" not in period and "not_counted" not in period
