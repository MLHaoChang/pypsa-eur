# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The delivered share of a contract over many years of drawn outages (``product_reliability``)."""

from __future__ import annotations

import multiprocessing
import threading
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from tests.test_product_system import CONTRACT, YEAR, _hub

from services.adequacy import product_reliability as R
from services.adequacy.assumed_ranges import (
    BAD_COLS,
    CLASS_COL,
    GOOD_COLS,
    OWN,
    End,
)
from services.adequacy.common_cause import CommonCauseError, CommonCauseGroup
from services.adequacy.mc import BatchStopped
from services.adequacy.product_dispatch import Dispatch
from services.adequacy.product_range import worst_years
from services.adequacy.product_workers import Crew
from services.adequacy.product_system import (
    Machine,
    ProductTerms,
    SystemRefusal,
    at_ends,
    ranges_of,
    read_system,
)


@pytest.fixture(autouse=True)
def few_worst_years(monkeypatch):
    """The years begun in the worst state take most of a small study's time, and ``test_product_range`` tests them."""
    monkeypatch.setitem(worst_years.__kwdefaults__, "starts", 3)
    monkeypatch.setitem(worst_years.__kwdefaults__, "runs", 3)


def _failing(q: float = 0.01, mttr: float = 24.0, **kw):
    """The hub without a store, whose electrolyser is out ``q`` of the time."""
    return _hub(
        0.0, outage_rate_value=q, outage_rate_basis="FOR", mttr_hours=mttr, **kw
    )


def _study(n, draws: int, **kw) -> dict:
    return R.product_reliability(n, **{"looks": (draws,), "workers": 1} | kw)


def _machines(*names, q=0.05, mttr=20.0):
    return [Machine(name, q, mttr, "test") for name in names]


def test_a_rate_goes_in_and_comes_out():
    """1.00 % out is 1.00 % missed when nothing stands behind the machine."""
    found = _study(_failing(), 60, seed=3)["periods"]["ALL"]
    share = found["products"]["h2"]
    low, high = share["in_time"]["share_ci"]
    # The unfavourable end is a year begun in the worst state: another day of 24 h without the machine.
    assert low < 0.99 < high and high - low < 0.04
    assert share["contract"] == pytest.approx(CONTRACT * YEAR)
    assert share["missed"] == pytest.approx(
        (1 - share["in_time"]["share"]) * CONTRACT * YEAR
    )
    # A day's outage is 600 MWh, and 15.8 MWh an hour are to spare: back within the 720 h unless outages crowd.
    assert share["with_make_up"]["share"] > 0.999
    assert share["made_up"] <= share["missed"]
    worst = share["in_time"]["worst_years"]
    assert len(worst) == 5 and worst == sorted(worst) and worst[0] < 0.98
    # A year without an outage has the chance exp(-365 x 0.01) = 3 %, so about 58 of the 60 have one.
    assert 50 <= share["in_time"]["years_with_a_loss"] <= 60


def test_a_machine_out_as_often_as_drawn():
    out = R.draw_outages(_machines("a", q=0.05, mttr=10.0), 20_000, 50, 1)["a"]
    assert out.shape == (50, 20_000)
    assert out.mean() == pytest.approx(0.05, abs=0.002)
    starts = (out[:, 1:] & ~out[:, :-1]).sum()
    assert out.sum() / starts == pytest.approx(10.0, rel=0.05)


def test_a_new_machine_changes_no_other_draw():
    few = R.draw_outages(_machines("a", "b"), 2000, 4, 7)
    more = R.draw_outages(_machines("new", "b", "a"), 2000, 4, 7)
    assert set(more) == {"a", "b", "new"}
    for name in few:
        np.testing.assert_array_equal(few[name], more[name])
    assert not np.array_equal(more["a"], more["b"])
    other = R.draw_outages(_machines("a"), 2000, 4, 8)["a"]
    assert not np.array_equal(few["a"], other)


def test_more_years_keep_the_first_ones():
    system = read_system(_failing())
    with Crew(1) as crew:
        years = R.Years(system, crew, seed=5)
        few = years.upto(3)[0]["h2"]["in_time"]
        more = years.upto(12)[0]["h2"]["in_time"]
        at_once = R.Years(system, crew, seed=5).upto(12)[0]["h2"]["in_time"]
    np.testing.assert_array_equal(few, more[:3])
    np.testing.assert_array_equal(more, at_once)
    assert len(more) == 12 and len(set(more.tolist())) > 6


def test_a_common_cause_takes_its_members_together():
    machines = _machines("a", "b", q=0.04)
    group = CommonCauseGroup("room", "shared_switchgear", ("a", "b"), 0.5)
    alone = R.draw_outages(machines, 40_000, 20, 2)
    joined = R.draw_outages(machines, 40_000, 20, 2, [group])
    for name in ("a", "b"):
        assert joined[name].mean() == pytest.approx(0.04, abs=0.003)
    assert (alone["a"] & alone["b"]).mean() == pytest.approx(0.0016, abs=0.0006)
    assert (joined["a"] & joined["b"]).mean() == pytest.approx(0.02, abs=0.003)


def test_a_machine_without_data_is_named_and_does_not_fail():
    found = _study(_hub(0.0), 2)["periods"]["ALL"]
    assert "link:electrolyser" in found["without_failure_data"]
    assert found["products"]["h2"]["in_time"]["share"] == 1.0
    assert found["products"]["h2"]["in_time"]["years_with_a_loss"] == 0


def _two_periods():
    n = _failing(mttr=10.0)
    years = pd.MultiIndex.from_product([[2030, 2035], n.snapshots])
    n.set_snapshots(years)
    n.investment_periods = [2030, 2035]
    n.snapshot_weightings.loc[:, :] = YEAR / 24
    contract = np.where(years.get_level_values(0) == 2030, 10.0, CONTRACT)
    n.loads_t.p_set["offtake"] = pd.Series(contract, n.snapshots)
    return n


def test_every_period_has_its_own_contract():
    found = _study(_two_periods(), 5)["periods"]
    contracts = [x["products"]["h2"]["contract"] for x in found.values()]
    assert len(found) == 2
    np.testing.assert_allclose(contracts, [10.0 * YEAR, CONTRACT * YEAR])
    # The same outages in both, and no store: the same share.
    shares = [x["products"]["h2"]["in_time"]["share"] for x in found.values()]
    assert shares[0] == pytest.approx(shares[1], abs=1e-6) and shares[0] < 1.0


def test_the_result_says_what_it_covers():
    result = _study(_failing(), 2)
    assert result["engine"] == R.PRODUCT_ENGINE_REVISION >= 1
    assert result["range_covers"].endswith("rare outages, assumed failure values")
    notes = " ".join(result["periods"]["ALL"]["notes"])
    assert "Prices play no part" in notes and "real share can be lower" in notes
    assert "even with every machine running" not in notes


def test_the_limit_of_the_worst_state_is_named_where_something_can_fail():
    for n, named in ((_failing(), True), (_hub(0.0), False)):
        notes = _study(n, 5)["periods"]["ALL"]["notes"]
        assert any("tested, not proven" in x for x in notes) == named


def test_a_site_short_without_outages_is_named():
    n = _hub(0.0, power=30.0)
    found = _study(n, 2)["periods"]["ALL"]
    missed = found["products"]["h2"]["missed_without_outages"]
    assert missed == pytest.approx((CONTRACT - 30 * 0.68) * YEAR, rel=1e-4)
    assert any("“h2” misses part of its contract even" in x for x in found["notes"])


def test_without_a_make_up_period_both_shares_agree():
    terms = [ProductTerms("h2", make_up_hours=0)]
    result = _study(_failing(), 4, terms=terms)
    share = result["periods"]["ALL"]["products"]["h2"]
    assert share["made_up"] == 0.0
    assert share["in_time"] == share["with_make_up"]


def test_a_range_without_a_loss_seen_is_not_a_point():
    """The store covers every outage drawn in 20 years; the lower end still allows for the one it can't cover."""
    n = _failing(q=0.002, mttr=12.0)
    n.add("Store", "tank", bus="h2", e_nom=3000.0)
    found = _study(n, 20)["periods"]["ALL"]
    share = found["products"]["h2"]["in_time"]
    assert (share["share"], share["years_with_a_loss"]) == (1.0, 0)
    low, high = share["share_ci"]
    assert high == 1.0 and 0.99 < low < 0.99999
    assert found["rare_outages"] == []


def test_an_outage_too_rare_to_be_drawn_has_its_own_line():
    n = _failing(q=1e-5, mttr=500.0)
    found = _study(n, 10)["periods"]["ALL"]
    (rare,) = found["rare_outages"]
    assert rare["name"] == "link:electrolyser"
    # Out at first, or failing in one of two years and 720 h: 18,240 h x 1e-5 / 500 h, and 1e-5.
    assert rare["chance"] == pytest.approx(18_240 * 1e-5 / 500 + 1e-5, rel=0.01)
    low, high = found["products"]["h2"]["in_time"]["share_ci"]
    # 500 h of 8,760 are 5.7 %; its upper end from the few runs of these tests is up to five times that.
    assert high == 1.0 and 0.057 < (1.0 - low) / rare["chance"] < 0.29


# ── assumed failure values ────────────────────────────────────────────────

GOOD, BAD = End(2.0, 20.0), End(6.0, 60.0)


def _assume(n, component: str, name: str, good=GOOD, bad=BAD):
    """Failure values between two ends of its own, as a user types them."""
    df = getattr(n, component)
    for col in (CLASS_COL, *GOOD_COLS, *BAD_COLS):
        if col not in df.columns:
            df[col] = None if col == CLASS_COL else np.nan
    df.loc[name, CLASS_COL] = OWN
    ends = (good.failures_per_year, good.hours_to_repair)
    ends += (bad.failures_per_year, bad.hours_to_repair) if bad else (np.nan, np.nan)
    df.loc[name, [*GOOD_COLS, *BAD_COLS]] = ends


@pytest.fixture
def runs(monkeypatch):
    """In place of the simulation: every product misses the sum of the rates of what fails. The rates of every run."""
    seen = []

    class Years:
        looks = 1

        def __init__(self, system, crew, **_how):
            batteries = [s.reduced_by for s in system.stores if s.battery]
            self.system = system
            self.rates = {m.name: m.q for m in (*system.machines, *batteries)}

        def upto(self, draws):
            seen.append(self.rates)
            share = 1.0 - sum(q or 0.0 for q in self.rates.values())
            year = {"contract": 1.0, "in_time": np.full(draws, share)}
            year |= {"made_up": np.zeros(draws), "missed_without_outages": 0.0}
            return {p: {**year, "lines": None} for p in self.system.products}, []

        def held_back(self, _draws):
            return {}

        def bought_in(self, _product, _draws):
            return None

    monkeypatch.setattr(R, "Years", Years)
    return seen


def test_the_range_spans_both_ends_of_an_assumed_value():
    n = _hub(0.0)
    _assume(n, "links", "electrolyser")
    found = _study(n, 20, seed=2)["periods"]["ALL"]
    assert found["assumed"] == ["link:electrolyser"]
    assert found["without_a_bad_end"] == []
    assert "link:electrolyser" not in found["without_failure_data"]
    bad = found["products"]["h2"]["in_time"]
    good = found["products"]["h2"]["at_good_ends"]["in_time"]
    assert bad["share"] == pytest.approx(1 - BAD.out, abs=0.01)
    assert good["share"] == pytest.approx(1 - GOOD.out, abs=0.002)
    assert bad["share_ci"][0] < bad["share"] < good["share"] < bad["share_ci"][1]
    assert bad["share_ci"][1] == good["share_ci"][1]


def test_with_several_loads_every_machine_has_its_turn(runs):
    """Three assumed machines. For h2 the link to b only takes power away: its failure helps."""
    n = _hub(0.0)
    n.add("Bus", "b", carrier="H2")
    n.add("Link", "make b", bus0="hub", bus1="b", p_nom=30.0, efficiency=0.5)
    n.add("Load", "b", bus="b", p_set=5.0)
    names = ["supply", "link:electrolyser", "link:make b"]
    for name in names:
        of = "links" if name.startswith("link:") else "generators"
        _assume(n, of, name.removeprefix("link:"))
    found = _study(n, 2)["periods"]["ALL"]
    seen = [tuple(x[m] for m in names) for x in runs]
    assert len(seen) == len(set(seen))  # shared between the products
    g, b, never = GOOD.out, BAD.out, 0.0
    # All bad, all good, and for h2: the machine that helps fails in the good case and never in the bad one.
    assert {(b, b, b), (b, b, never), (g, g, b)} <= set(seen)
    # One alone at its other end, from either side.
    assert {(g, b, never), (b, g, never), (b, b, b)} <= set(seen)
    assert {(b, g, b), (g, b, b), (g, g, never)} <= set(seen)
    assert R.NOTE_TURNED_ALONE in found["notes"]
    # h2 at its best: only the machine that helps it still fails. All at the bad end: every rate at once.
    h2, other = (found["products"][p] for p in ("h2", "b"))
    assert h2["in_time"]["share"] == pytest.approx(1 - 3 * b)
    assert h2["in_time"]["share_ci"] == pytest.approx([1 - 3 * b, 1 - 2 * g])
    assert h2["at_good_ends"]["in_time"]["share"] == pytest.approx(1 - 2 * g - b)
    assert other["with_make_up"]["share_ci"] == pytest.approx([1 - 3 * b, 1 - 2 * g])


def test_with_one_load_the_rule_decides(runs):
    n = _hub()
    for of, name in (("links", "electrolyser"), ("stores", "tank")):
        _assume(n, of, name)
    found = _study(n, 2)["periods"]["ALL"]
    assert len(runs) == 2 and R.NOTE_TURNED_ALONE not in found["notes"]
    share = found["products"]["h2"]["in_time"]["share_ci"]
    assert share == pytest.approx([1 - 2 * BAD.out, 1 - 2 * GOOD.out])


def test_a_battery_is_smaller_at_its_bad_end(runs):
    n = _hub(0.0)
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("StorageUnit", "battery", bus="hub", p_nom=10.0, max_hours=4.0)
    _assume(n, "storage_units", "battery")
    system = read_system(n)
    assert list(ranges_of(system)) == ["battery:battery"]
    for end in (GOOD, BAD, None):
        up = 1.0 - (end.out if end else 0.0)
        (battery,) = at_ends(system, {"battery:battery": end}).stores
        assert (battery.power_in, battery.power_out) == pytest.approx((10 * up,) * 2)
        assert battery.size.max() == pytest.approx(40 * up)
    found = _study(n, 2)["periods"]["ALL"]
    assert found["assumed"] == ["battery:battery"]
    assert {x["battery:battery"] for x in runs} == {GOOD.out, BAD.out}
    assert R.NOTE_TURNED_ALONE not in found["notes"]  # there is only one to turn


def test_a_machine_without_a_bad_end_is_named(runs):
    n = _hub(0.0)
    _assume(n, "links", "electrolyser", bad=None)
    found = _study(n, 2)["periods"]["ALL"]
    assert found["without_a_bad_end"] == ["link:electrolyser"]
    # What is shown is the end there is, not a machine that never fails.
    assert found["products"]["h2"]["in_time"]["share"] == pytest.approx(1 - GOOD.out)


def test_one_connection_has_one_range():
    n = _hub(0.0)
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", ["import", "export"], bus0="grid", bus1="hub", p_nom=5.0)
    n.links["physical_connection"] = ["", "cable", "cable"]
    _assume(n, "links", "import")
    _assume(n, "links", "export")
    assert len(ranges_of(read_system(n))) == 1
    _assume(n, "links", "export", good=End(1.0, 20.0))
    with pytest.raises(SystemRefusal, match="are one connection"):
        read_system(n)


def test_what_it_cannot_do_is_refused():
    with pytest.raises(ValueError, match="two years"):
        _study(_hub(), 1)
    with pytest.raises(SystemRefusal, match="electrolyser"):
        _study(_hub(p_min_pu=-1.0, ramp_limit_up=0.1), 2)
    stop = threading.Event()
    stop.set()
    with pytest.raises(BatchStopped):
        _study(_hub(), 2, stop_event=stop)


def test_the_network_is_only_held_while_it_is_read(monkeypatch):
    lock = threading.Lock()
    seen, held = [], []
    read = R.read_system
    monkeypatch.setattr(
        R, "read_system", lambda *a, **kw: held.append(lock.locked()) or read(*a, **kw)
    )

    class Stop:
        def is_set(self):
            seen.append(lock.locked())
            return False

    _study(_failing(), 2, lock=lock, stop_event=Stop())
    assert seen and not any(seen)
    assert held == [True]


# ── looks ─────────────────────────────────────────────────────────────────


def test_the_drawing_ends_at_the_look_that_decides():
    n, seen = _failing(), []

    def decided(result) -> bool:
        seen.append(result)
        return len(seen) == 2

    last = _study(n, 0, looks=(5, 10, 20), decided=decided, seed=4)
    assert [x["years_drawn"] for x in seen] == [5, 10] and last is seen[1]
    assert last["looks"] == [5, 10, 20] and last["stopped"] is False
    first, second = (x["periods"]["ALL"]["products"]["h2"]["in_time"] for x in seen)
    alone = _study(n, 10, seed=4)["periods"]["ALL"]["products"]["h2"]["in_time"]
    # The same ten years as in a run of ten, with a wider range: this look is one of three.
    assert second["share"] == alone["share"] != first["share"]
    low, high = second["share_ci"]
    assert low < alone["share_ci"][0] and high >= alone["share_ci"][1]


def test_the_last_look_ends_the_drawing_undecided():
    last = _study(_hub(0.0), 0, looks=(2, 4), decided=lambda _result: False)
    assert last["years_drawn"] == 4 and last["stopped"] is False


def test_a_stop_keeps_the_last_look():
    stop = threading.Event()

    def decided(_result) -> bool:
        stop.set()
        return False

    kw = {"looks": (5, 30), "decided": decided, "stop_event": stop}
    last = _study(_failing(), 0, **kw)
    assert last["years_drawn"] == 5 and last["stopped"] is True


@pytest.mark.parametrize("looks", [(), (1, 5), (5, 5), (10, 5)])
def test_looks_that_make_no_sense_are_refused(looks):
    with pytest.raises(ValueError, match="looks need two years"):
        _study(_hub(), 0, looks=looks, decided=bool)


def test_several_looks_need_something_to_decide():
    with pytest.raises(ValueError, match="something to decide"):
        _study(_hub(), 0, looks=(5, 10))


def test_a_stop_after_a_look_does_not_wait_for_the_work_at_hand():
    """The processes are ended, not waited for. The first look is there and stays."""
    stop, begun = threading.Event(), []

    def decided(_result) -> bool:
        begun.append(time.monotonic())
        threading.Timer(2.0, stop.set).start()
        return False

    kw = {"looks": (5, 100_000), "decided": decided, "stop_event": stop, "workers": 2}
    last = _study(_failing(), 0, **kw)
    assert last["years_drawn"] == 5 and last["stopped"] is True
    assert time.monotonic() - begun[0] < 15.0
    assert not multiprocessing.active_children()


def _staged_pair():
    """Two electrolysers, the second from the second period on."""
    n = _failing()
    days = pd.date_range("2030-01-01", periods=24, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], days]))
    n.investment_periods = [2030, 2035]
    n.snapshot_weightings["generators"] = 365.0
    row = n.links.loc["electrolyser"]
    same = ("bus0", "bus1", "p_nom", "efficiency", "outage_rate_value")
    same += ("outage_rate_basis", "mttr_hours")
    n.add("Link", "second", build_year=2035, lifetime=30, **{k: row[k] for k in same})
    return n


def test_a_common_cause_counts_once_all_its_members_are_there():
    group = CommonCauseGroup(
        "room", "shared_switchgear", ("link:electrolyser", "link:second"), 0.5
    )
    periods = _study(_staged_pair(), 3, groups=[group])["periods"]
    first, second = periods.values()
    said = R.NOTE_NOT_SHARED.format("room")
    assert said in first["notes"] and said not in second["notes"]
    # Without it, two that fail one by one miss less.
    alone = _study(_staged_pair(), 3)["periods"]
    p1, p2 = (list(alone.values())[k]["products"]["h2"]["missed"] for k in (0, 1))
    assert first["products"]["h2"]["missed"] == p1
    assert second["products"]["h2"]["missed"] > p2


def test_a_common_cause_with_an_unknown_member_is_refused():
    group = CommonCauseGroup(
        "room", "shared_switchgear", ("link:electrolyser", "link:gone"), 0.5
    )
    with pytest.raises(CommonCauseError, match="“link:gone”, no longer in the network"):
        _study(_staged_pair(), 3, groups=[group])


def test_a_common_cause_with_what_never_fails_here_is_not_counted():
    """A battery is reduced instead of drawn, and a transformer is no machine of this simulation. Both exist."""
    n = _failing()
    n.add("StorageUnit", "bess", bus="hub", p_nom=5.0, max_hours=2.0)
    groups = [
        CommonCauseGroup(x, "shared_switchgear", ("link:electrolyser", x), 0.5)
        for x in ("battery:bess", "transformer:main")
    ]
    with pytest.raises(CommonCauseError, match="“transformer:main”"):
        _study(n, 2, groups=groups)
    found = _study(n, 2, groups=groups, diagram_names={"transformer:main"})
    notes = found["periods"]["ALL"]["notes"]
    assert all(R.NOTE_NOT_SHARED.format(g.name) in notes for g in groups)


def test_a_battery_without_failure_data_is_named():
    n = _failing()
    n.add("StorageUnit", "bess", bus="hub", p_nom=5.0, max_hours=2.0)
    (found,) = _study(n, 2)["periods"].values()
    assert "battery:bess" in found["without_failure_data"]


def test_a_common_cause_with_assumed_values_is_named_as_a_limit(runs):
    """It takes the mean of its members' rates: one of them at another end moves the others too. That matters where a
    member helps by failing; where all only hurt, all bad and all good stay the true ends."""
    n = _failing()
    n.add("Bus", "b", carrier="H2")
    n.add("Link", "make b", bus0="hub", bus1="b", p_nom=30.0, efficiency=0.5)
    n.add("Load", "b", bus="b", p_set=5.0)
    n.links.loc["make b", ["outage_rate_value", "mttr_hours"]] = 0.01, 24.0
    n.links.loc["make b", "outage_rate_basis"] = "FOR"
    pair = ("link:electrolyser", "link:make b")
    groups = [CommonCauseGroup("room", "shared_switchgear", pair, 0.5)]

    def named(n) -> list:
        periods = _study(n, 2, groups=groups)["periods"].values()
        return [R.NOTE_SHARED.format("room") in x["notes"] for x in periods]

    assert named(n) == [False]
    n.links.loc["make b", ["outage_rate_value", "mttr_hours"]] = np.nan
    _assume(n, "links", "make b")
    assert named(n) == [True]

    n, pair = _staged_pair(), ("link:electrolyser", "link:second")
    groups = [CommonCauseGroup("room", "shared_switchgear", pair, 0.5)]
    n.links.loc["second", ["outage_rate_value", "mttr_hours"]] = np.nan
    _assume(n, "links", "second")
    assert named(n) == [False, False]


def _hub_with_little_to_spare():
    """A tank that an outage of days empties, and that takes weeks to fill again."""
    return read_system(
        _hub(3000.0, outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=100.0)
    )


def test_every_batch_of_years_has_its_own_outages():
    with Crew(1) as crew:
        found, _rare = R.Years(_hub_with_little_to_spare(), crew, seed=5).upto(30)
    years = found["h2"]["in_time"].reshape(3, R._CHUNK)
    assert np.unique(years, axis=0).shape == years.shape


def test_the_year_after_the_run_in_is_the_one_that_counts():
    system = _hub_with_little_to_spare()
    with Crew(1) as crew:
        years = R.Years(system, crew, seed=5)
        found, _rare = years.upto(R._CHUNK)
    batch = np.random.SeedSequence(5, spawn_key=(0,))
    out = R.draw_outages(system.machines, years.hours.size, R._CHUNK, batch)
    year, late = system.year.size, years.hours.size - 2 * system.year.size
    assert late == 720
    dispatch, first = Dispatch(system), []
    for d in range(R._CHUNK):
        account = dispatch.run({m: x[d] for m, x in out.items()}, years.hours)
        missed = account.short["h2"][year : 2 * year].sum()
        assert found["h2"]["in_time"][d] == pytest.approx(
            found["h2"]["contract"] - missed
        )
        first.append(account.short["h2"][:year].sum() - missed)
    assert min(map(abs, first)) > 1.0  # another year would give another figure


# ── bought in ─────────────────────────────────────────────────────────────


def _with_offers(n, **offers):
    """``offers``: ``name=(capacity, price per hour of the day)``."""
    for name, (size, price) in offers.items():
        n.add("Generator", name, bus="h2", p_nom=size, process_role="buy_in")
        if np.ndim(price):
            n.generators_t.marginal_cost[name] = price
        else:
            n.generators.loc[name, "marginal_cost"] = price
    return n


def _bought_after(n, begin: int, end: int, make_up: int, counts=slice(None)):
    system = read_system(n, terms=[ProductTerms("h2", make_up_hours=make_up)])
    hours = np.resize(system.year, 1200)
    out = np.zeros(1200, dtype=bool)
    out[begin:end] = True
    account = Dispatch(system).run({"link:electrolyser": out}, hours)
    return R._bought(system, account, hours, counts)


def test_the_cheapest_offer_of_the_missed_hour_is_bought_first():
    """25 MWh missed in each of 24 h. The first 12: 20 for 100 and 5 for 200; then 20 for 200 and 5 for 300."""
    a = (20.0, np.r_[np.full(12, 100.0), np.full(12, 300.0)])
    n = _with_offers(_hub(0.0), a=a, b=(20.0, 200.0), never=(20.0, 0.0))
    found = _bought_after(n, 96, 120, make_up=0)
    np.testing.assert_allclose(
        found,
        [[300.0, 24e3 + 18e3], [300.0, 12e3 + 48e3], [0.0, 0.0]],
        atol=0.1,
    )
    # More than both can supply: the rest stays lost, and an offer without a price has no cost.
    n = _with_offers(_hub(0.0), a=(10.0, 100.0), last=(5.0, 0.0))
    found = _bought_after(n, 96, 120, make_up=0)
    np.testing.assert_allclose(found, [[240.0, 24e3], [120.0, np.nan]], atol=0.1)


def test_only_what_is_lost_for_good_is_bought_and_only_in_the_year_that_counts():
    """100 h out: 15.8 MWh an hour are to spare, and each amount can come in for 48 h more."""
    n = _with_offers(_hub(0.0), a=(50.0, 100.0))
    lost = 100 * 25.0 - 48 * (60.0 * 0.68 - 25.0)
    ((amount, cost),) = _bought_after(n, 96, 196, make_up=48)
    assert (amount, cost) == pytest.approx((lost, 100.0 * lost), abs=0.5)
    ((amount, _cost),) = _bought_after(n, 96, 196, make_up=720)
    assert amount == pytest.approx(0.0, abs=1e-3)
    ((amount, _cost),) = _bought_after(n, 96, 196, make_up=0, counts=slice(100, 150))
    assert amount == pytest.approx(50 * 25.0, abs=1e-2)


def test_bought_in_product_stands_beside_the_share():
    terms = [ProductTerms("h2", make_up_hours=48)]
    kw = {"draws": 20, "seed": 3, "terms": terms}
    hub = _failing(mttr=100.0)
    alone = _study(hub, **kw)["periods"]["ALL"]
    bought = _study(_with_offers(hub, a=(50.0, 100.0)), **kw)["periods"]["ALL"]
    without, x = (p["products"]["h2"] for p in (alone, bought))
    assert without.pop("bought_in") is None
    extra = x.pop("bought_in")
    assert x == without
    lost = x["missed"] - x["made_up"]
    assert lost > 0.0 and extra["amount"] == pytest.approx(lost)
    assert extra["cost"] == pytest.approx(100.0 * lost)
    assert extra["by"] == {"a": {"amount": extra["amount"], "cost": extra["cost"]}}
    most = extra["most_in_a_year"]
    worst = (1.0 - x["with_make_up"]["worst_years"][0]) * x["contract"]
    assert most["amount"] == pytest.approx(worst)
    assert most["cost"] == pytest.approx(100.0 * worst)
    said = [y for y in bought["notes"] if y not in alone["notes"]]
    assert len(said) == 2 and "never part of the delivered share" in said[0]
    assert "delivery connection" in said[1]


def test_a_missing_price_leaves_the_cost_open():
    n = _with_offers(_failing(mttr=100.0), a=(50.0, 0.0))
    terms = [ProductTerms("h2", make_up_hours=0, delivery_limit=40.0)]
    found = _study(n, 10, seed=3, terms=terms)["periods"]["ALL"]
    x = found["products"]["h2"]["bought_in"]
    assert x["amount"] > 0.0 and x["cost"] is None and x["by"]["a"]["cost"] is None
    assert not any("delivery connection" in y for y in found["notes"])


def test_the_years_of_a_look_and_the_offers_of_a_product_are_its_own():
    """Two products, 20 years of which a look takes 5."""
    n = _with_offers(_hub(0.0), a=(50.0, 100.0))
    n.add("Bus", "b", carrier="H2")
    n.add("Link", "other", bus0="hub", bus1="b", p_nom=10.0)
    n.add("Load", "b", bus="b", p_set=5.0)
    n.add("Generator", "c", bus="b", p_nom=5.0, process_role="buy_in")
    with Crew(1) as crew:
        years = R.Years(read_system(n), crew, seed=5)
    rng = np.random.default_rng(1)
    held, bought = rng.random((1, 20)), rng.random((2, 20, 2))
    years.batches = [
        (None, held[:, k : k + 10], bought[:, k : k + 10]) for k in (0, 10)
    ]
    a, c = (years.bought_in(p, 5) for p in ("h2", "b"))
    assert list(a["by"]) == ["a"] and list(c["by"]) == ["c"]
    for i, x in enumerate((a, c)):
        assert (x["amount"], x["cost"]) == pytest.approx(
            tuple(bought[i, :5].mean(axis=0))
        )
        assert x["most_in_a_year"]["amount"] == pytest.approx(bought[i, :5, 0].max())


def test_a_batch_holds_every_unit_and_every_offer_per_year():
    system = read_system(_with_offers(_hub(0.0), a=(50.0, 100.0)))

    class Two:
        def __init__(self):
            self.system, self.runs = system, 0

        def run(self, _out, hours):
            self.runs += 1
            none, held = np.zeros(hours.size), np.zeros(hours.size, dtype=bool)
            held[: self.runs] = True
            return SimpleNamespace(
                short={"h2": none},
                made_up={"h2": none},
                held_back={"u": held, "v": ~held},
            )

    hours, seed = system.year, np.random.SeedSequence(1)
    _found, held, bought = R._years((), (), seed, hours, slice(None), Two(), 0)
    np.testing.assert_array_equal(held[0], np.arange(1, 11))
    np.testing.assert_array_equal(held[1], hours.size - np.arange(1, 11))
    assert bought.shape == (1, 10, 2)


@pytest.mark.parametrize(
    "make_up, limit, named", [(48, None, True), (48, 40.0, False), (0, None, False)]
)
def test_an_unknown_delivery_connection_is_named_where_something_can_come_late(
    make_up, limit, named
):
    terms = [ProductTerms("h2", make_up_hours=make_up, delivery_limit=limit)]
    n = _with_offers(_hub(0.0), a=(50.0, 100.0))
    notes = _study(n, 5, terms=terms)["periods"]["ALL"]["notes"]
    assert any("delivery connection" in x for x in notes) == named


def test_the_range_allows_for_every_look():
    """The same 20 years, once as the only look and once as the last of three."""
    once, thrice = (
        _study(_failing(), 0, seed=3, **kw)["periods"]["ALL"]["products"]["h2"]
        for kw in (
            {"looks": (20,)},
            {"looks": (5, 10, 20), "decided": lambda _r: False},
        )
    )
    (low, high), (low3, high3) = (x["in_time"]["share_ci"] for x in (once, thrice))
    assert low3 < low and high < high3


# ── units with a minimum load ─────────────────────────────────────────────


def _with_unit(**more):
    limits = {"p_min_pu": 0.4, "min_up_time": 24, "min_down_time": 8}
    return _failing(committable=True, **limits | more)


def test_a_restart_lowers_the_share_and_its_rules_are_named():
    plain, unit = _study(_failing(), 20), _study(_with_unit(), 20)
    of = [x["periods"]["ALL"]["products"]["h2"] for x in (plain, unit)]
    assert of[1]["missed"] > of[0]["missed"] * 1.1
    assert of[1]["in_time"]["share_ci"][0] < of[0]["in_time"]["share_ci"][0]
    said = [" ".join(x["periods"]["ALL"]["notes"]) for x in (plain, unit)]
    for rule in ("planned 48 hours ahead", "is known in advance", "for a restart"):
        assert rule in said[1] and rule not in said[0]
    assert unit["periods"]["ALL"]["held_back_hours"] == {"link:electrolyser": 0.0}
    assert plain["periods"]["ALL"]["held_back_hours"] == {}


def test_the_hours_a_unit_is_held_back_are_named():
    """A day with five windy hours, too few for a unit that has to run for eight."""
    n = _with_unit(min_up_time=8, min_down_time=0)
    wind = np.zeros(24)
    wind[8:13] = 1.0
    n.generators_t.p_max_pu["supply"] = pd.Series(wind, n.snapshots)
    period = _study(n, 2)["periods"]["ALL"]
    hours = period["held_back_hours"]["link:electrolyser"]
    assert 0.9 * 5 * 365 < hours <= 5 * 365
    assert any(f"not started in about {hours:.0f} hours" in x for x in period["notes"])


def test_a_period_without_a_proven_plan_has_no_figures(monkeypatch):
    def fail(*_args):
        raise R.NotDecided("no plan was proven")

    monkeypatch.setattr(R, "_calm", fail)
    period = _study(_with_unit(), 2)["periods"]["ALL"]
    assert period == {"products": {}, "not_decided": "no plan was proven"}
