"""The island plan keeps room for the site's losses and energy in each
grid-forming battery (E3-10; owner decisions MG-REPAIR-1 and RESERVE-TIME-1).

By hand, for a battery of 10 MW that delivers and stores at 0.9 and has to
last 20 s: 10 · 20 / 3600 / 0.9 = 0.0617 MWh above its floor, and room for
10 · 20 / 3600 · 0.9 = 0.05 MWh.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from gridspine.static import frequency as F
from services.solver import island as I
from tests.test_island_rows import _BESS, _a, _genset, _island

OUT_20S, IN_20S = 10.0 * 20.0 / 3600.0 / 0.9, 10.0 * 20.0 / 3600.0 * 0.9


def _net(
    *,
    holding=1.0,
    sizable=False,
    cyclic=True,
    initial=0.0,
    floor=None,
    load=0.0,
    hours=4,
):
    """A battery of 10 MW and 20 MWh; each MWh·h it holds costs ``holding``."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", "site")
    n.add("Load", "crit", bus="site", p_set=load)
    n.add("Generator", "grid", bus="site", p_nom=100.0, marginal_cost=10.0)
    # sizable, as the rows are left out of a solve that sizes nothing; 20 MW all the same
    n.add(
        "Generator",
        "g",
        bus="site",
        p_nom_extendable=True,
        p_nom_min=20.0,
        p_nom_max=20.0,
        marginal_cost=1000.0,
    )
    n.add(
        "StorageUnit",
        "b",
        bus="site",
        p_nom=10.0,
        max_hours=2.0,
        efficiency_dispatch=0.9,
        efficiency_store=0.9,
        cyclic_state_of_charge=cyclic,
        state_of_charge_initial=initial,
        marginal_cost_storage=holding,
    )
    if sizable:  # 10 MW all the same; a row without a variable is checked, not added
        n.storage_units.loc["b", ["p_nom_extendable", "p_nom_min", "p_nom_max"]] = (
            True,
            10.0,
            10.0,
        )
    if floor is not None:
        n.storage_units.loc["b", "e_min_pu"] = floor
    return n


def _sidecar(genset=None, more=None, **req):
    island = _island(
        units={
            "crit": {"kind": "load", "critical": True},
            "b": dict(_BESS),
            "g": genset or _genset(start_s=10.0, sync_s=5.0, unit_mw=_a(5.0)),
            **(more or {}),
        },
        k=0,
        scenarios=("seamless",),
        rocof=1e6,
        qss=1e6,
        sustained_h=1.0,
        bridge_s=1.0,
    )
    values = island["requirements"]["values"]
    del values["island_loss_mw"], values["battery_reserve_s"]  # the defaults
    values.update(req)
    return island


def _solve(n, island, dp=0.0):
    status, cond = n.optimize(
        solver_name="highs",
        extra_functionality=I.island_extra_functionality(island, delta_p_plus=dp),
    )
    assert (status, cond) == ("ok", "optimal")
    return n.storage_units_t.state_of_charge["b"]


def test_every_hour_keeps_the_energy_to_last_until_the_event_settles():
    assert _solve(_net(), _sidecar()).tolist() == pytest.approx([OUT_20S] * 4, abs=1e-6)


def test_the_energy_stands_above_the_batterys_own_floor():
    soc = _solve(_net(floor=0.1), _sidecar())
    assert soc.min() == pytest.approx(2.0 + OUT_20S, abs=1e-6)


def test_every_hour_keeps_room_to_take_as_much():
    soc = _solve(_net(holding=-1.0), _sidecar())
    assert soc.max() == pytest.approx(20.0 - IN_20S, abs=1e-6)


def test_the_slowest_genset_sets_the_time_when_it_takes_longer():
    n = _net()
    soc = _solve(n, _sidecar(_genset(start_s=30.0, sync_s=10.0, unit_mw=_a(5.0))))
    assert soc.min() == pytest.approx(2.0 * OUT_20S, abs=1e-6)
    assert n._island_facts["reserve"]["seconds"] == 40.0
    assert "g" in n._island_facts["reserve"]["for"]


def test_the_time_is_the_checks_own(monkeypatch):
    """One function for the plan and the check: change it, and the plan follows."""
    monkeypatch.setattr(F, "battery_must_last", lambda gensets, *a: (50.0, "a test"))
    assert _solve(_net(), _sidecar()).min() == pytest.approx(2.5 * OUT_20S, abs=1e-6)


def test_the_user_can_set_a_longer_time_and_the_facts_say_whose_it_is():
    n = _net()
    assert _solve(n, _sidecar(battery_reserve_s=60.0)).min() == pytest.approx(
        3.0 * OUT_20S, abs=1e-6
    )
    said = n._island_facts["reserve"]
    assert said["seconds"] == 60.0 and said["needed_s"] == 20.0


@pytest.mark.parametrize("held, warned", [(5.0, True), (20.0, False), (60.0, False)])
def test_the_solve_says_so_when_the_users_time_is_shorter_than_the_check_needs(
    held, warned
):
    said = []
    n = _net()
    n.optimize.create_model()
    I.add_island_rows(
        n,
        n.snapshots,
        _sidecar(battery_reserve_s=held),
        delta_p_plus=0.0,
        emit=said.append,
    )
    short = [line for line in said if "hold energy for 5 s" in line]
    assert len(short) == warned, said
    assert not warned or "needs 20 s" in short[0]


def test_a_first_hour_that_starts_without_the_energy_is_refused_with_what_it_lacks():
    with pytest.raises(I.IslandRefusal, match="b.*start.*MWh.*short by 0.06173"):
        _solve(_net(cyclic=False, initial=0.0), _sidecar())
    _solve(_net(cyclic=False, initial=OUT_20S + 1e-6), _sidecar())


@pytest.mark.parametrize("loss, charging", [(0.0, 0.0), (0.5, 0.3)])
def test_the_losses_are_held_on_top_of_the_step(loss, charging):
    """The battery's 10 MW cover a step of 9.8 MW; with 0.5 MW of losses it
    has to take 0.3 MW in every hour to have the room."""
    n = _net()
    _solve(n, _sidecar(island_loss_mw=loss), dp=9.8)
    assert n.storage_units_t.p["b"].tolist() == pytest.approx([-charging] * 4, abs=1e-6)


def test_without_an_amount_one_percent_of_the_peak_load_is_held():
    n = _net(load=8.0)
    _solve(n, _sidecar())
    assert n._island_facts["reserve"]["loss_mw"] == {"None": pytest.approx(0.08)}
    n = _net(load=8.0)
    _solve(n, _sidecar(island_loss_mw=0.025))
    assert n._island_facts["reserve"]["loss_mw"] == {"None": 0.025}


def test_only_a_site_that_opens_the_tie_without_warning_holds_its_losses():
    n, island = _net(load=8.0), _sidecar(island_loss_mw=0.5)
    req = island["requirements"]
    assert I._loss_mw(n, n.snapshots, req) == 0.5
    assert I._loss_mw(n, n.snapshots, {**req, "scenarios": ["planned"]}) == 0.0


def _rows_of(n, island):
    """``{row: its right-hand side in the first hour}`` of the rows a solve adds."""
    n.optimize.create_model()
    I.add_island_rows(n, n.snapshots, island, delta_p_plus=1.0)
    return {
        str(name): float(n.model.constraints[name].rhs.values.ravel()[0])
        for name in n.model.constraints
        if str(name).startswith("Island-")
    }


def test_the_losses_enlarge_every_step_once_on_its_unfavourable_side():
    """In MW, except: the RoCoF rows, f0/RoCoF_max · ΔP; the bridge, ΔP⁺ over
    the 15 s to the join; the MVA rows, the losses as load."""
    none = _rows_of(_net(load=8.0, sizable=True), _sidecar(island_loss_mw=0.0))
    some = _rows_of(_net(load=8.0, sizable=True), _sidecar(island_loss_mw=0.5))
    moved = {k: some[k] - none[k] for k in some if some[k] != pytest.approx(none[k])}
    bridge = 0.5 * 15.0 / 3600.0
    assert moved == {
        "Island-deficit-lower": pytest.approx(0.5),
        "Island-headroom-up": pytest.approx(0.5),
        "Island-headroom-down": pytest.approx(0.5),
        "Island-e2-up": pytest.approx(0.5),
        "Island-e2-up-b": pytest.approx(0.5),
        "Island-n1-up-g": pytest.approx(0.5),
        "Island-rocof-up": pytest.approx(0.5 * 50.0 / 1e6),
        "Island-rocof-down": pytest.approx(0.5 * 50.0 / 1e6),
        "Island-qss-up": pytest.approx(0.5),
        "Island-qss-down": pytest.approx(0.5),
        "Island-mva-instant": pytest.approx(0.5),
        "Island-mva-steady": pytest.approx(0.5),
        "Island-energy": pytest.approx(bridge),
    }


def test_without_a_grid_forming_battery_or_the_seamless_scenario_no_reserve_row():
    island = _sidecar()
    island["requirements"]["scenarios"] = ["planned"]
    rows = _rows_of(_net(), island)
    assert not [r for r in rows if "reserve" in r]


def _long(start_s=600.0, sync_s=5.0):
    return _genset(start_s=start_s, sync_s=sync_s, unit_mw=_a(5.0))


def test_above_a_minute_one_battery_holds_each_events_need_not_its_full_rating():
    """605 s; the largest step is the load of 2 MW and 0.5 MW of losses, the
    battery idles: 2.5 · 605 / 3600 / 0.9 = 0.4668 MWh, not 10 MW's 1.867."""
    n = _net(load=2.0)
    soc = _solve(n, _sidecar(_long(), island_loss_mw=0.5))
    assert soc.tolist() == pytest.approx([2.5 * 605.0 / 3600.0 / 0.9] * 4, abs=1e-6)


def test_above_a_minute_room_is_held_for_the_surplus_not_the_full_rating():
    """1.5 MW of losses, supplied by the tie or not: 1.5 · 605 / 3600 · 0.9 MWh."""
    n = _net(holding=-1.0)
    soc = _solve(n, _sidecar(_long(), island_loss_mw=1.5))
    assert soc.max() == pytest.approx(20.0 - 1.5 * 605.0 / 3600.0 * 0.9, abs=1e-6)


def test_above_a_minute_a_battery_already_giving_keeps_that_output_too():
    """It empties into a load of 4 MW, dearer from the grid. Of its 8 MWh it
    keeps, before and after every hour, that hour's output and a step of
    4 MW, both over 605 s."""
    n = _net(load=4.0, cyclic=False, initial=8.0)
    after = _solve(n, _sidecar(_long(), island_loss_mw=0.0))
    gives = n.storage_units_t.p["b"]
    kept = (gives + 4.0) * 605.0 / 3600.0 / 0.9
    spare = pd.concat([after.shift(fill_value=8.0) - kept, after - kept])
    assert gives.max() > 1.0
    assert spare.min() == pytest.approx(0.0, abs=1e-6)


def test_the_plans_reserve_is_saved_with_the_network_and_goes_with_the_rows():
    n = _net(load=8.0)
    _solve(n, _sidecar())
    held = n.meta[I.RESERVE_META]
    assert (held["seconds"], held["loss_mw"], held["loss_assumed"]) == (
        20.0,
        {"None": 0.08},
        True,
    )
    planned = _sidecar()
    planned["requirements"]["scenarios"] = ["planned"]
    _solve(n, planned)
    assert I.RESERVE_META not in n.meta


def test_a_genset_without_a_start_time_is_refused_by_name():
    island = _sidecar()
    island["units"]["g"]["values"]["start_s"] = None
    with pytest.raises(
        I.IslandRefusal,
        match="genset g has no start.*Enter the start and synchronising time",
    ):
        I._reserve_time(island["units"], ["g"], island["requirements"]["values"])


def _no_former(critical):
    """A plan as built with a load of 8 MW and a genset of 0 MW as its one grid former."""
    n = _net(load=8.0)
    n.generators.loc["g", ["p_nom", "p_nom_extendable"]] = 0.0, False
    island = _sidecar()
    del island["units"]["b"]
    if not critical:
        del island["units"]["crit"]
    return n, island


def _judged(n, island):
    n.optimize(
        solver_name="highs",
        extra_functionality=I.island_extra_functionality(
            island, delta_p_plus=0.0, check=True
        ),
    )


def test_a_site_refused_for_its_losses_alone_is_told_so():
    """No critical load, so all that no source carries is 1 % of the 8 MW: 0.08 MW."""
    n, island = _no_former(critical=False)
    with pytest.raises(
        I.IslandRefusal,
        match=r"short by [\d.]+ MVA\. Without the site's losses \(0\.08 MW, assumed\) it would hold\. "
        "Nothing this solve can size adds to it$",
    ):
        _judged(n, island)


def test_a_site_short_of_more_than_its_losses_is_not_told_it_is_them():
    n, island = _no_former(critical=True)
    with pytest.raises(I.IslandRefusal) as said:
        _judged(n, island)
    assert "MVA. This includes the site's losses (0.08 MW, assumed). Nothing" in str(
        said.value
    )
    assert "it would hold" not in str(said.value)


@pytest.mark.parametrize(
    "short, loss, assumed, words",
    [
        (
            0.48,
            0.8,
            True,
            " MVA. Without the site's losses (0.8 MW, assumed) it would hold.",
        ),
        (0.96, 0.8, False, " MVA. Without the site's losses (0.8 MW) it would hold."),
        (0.97, 0.8, False, " MVA. This includes the site's losses (0.8 MW)."),
        (0.97, 0.0, False, " MVA."),
    ],
)
def test_a_refusal_says_what_the_losses_are_of_what_is_missing(
    short, loss, assumed, words
):
    """1.2 MVA per MW: 0.96 MVA are exactly 0.8 MW."""
    assert I._losses_missing(short, 1.2, loss, assumed) == words


def test_the_app_and_the_check_name_the_two_fields_alike():
    from pathlib import Path

    from gridspine.static import frequency

    words = (
        Path(__file__).parents[2] / "frontend/src/pages/islandWords.ts"
    ).read_text()
    for field, label in frequency.RESERVE_FIELDS.items():
        assert f"{field}: '{label}'" in words


def test_a_plan_solved_again_without_the_limits_forgets_what_the_earlier_one_held():
    from types import SimpleNamespace

    def wrap(n, on, **kw):
        cfg = SimpleNamespace(island_constraints=on, mode="lopf", **kw)
        return I._wrap_with_island(n, None, cfg, island=_sidecar())

    n = _net(load=8.0)
    _solve(n, _sidecar())
    held = dict(n.meta[I.RESERVE_META])
    # the same plan operated again keeps it
    setattr(n, I.OPERATIONAL_ATTR, True)
    wrap(n, False)
    assert n.meta[I.RESERVE_META] == held
    # a new plan with the limits off holds nothing
    delattr(n, I.OPERATIONAL_ATTR)
    assert wrap(n, False) is None
    assert I.RESERVE_META not in n.meta


# ── the review's own cases (GK on E3-10) ───────────────────────────────────

LONG_H = 605.0 / 3600.0


def test_the_size_a_refusal_names_solves():
    """20 s: 1/0.9 of it to give and 0.9 of it to take are 0.01117 h; with
    half the battery below its floor that is twice as many hours, 0.02233."""
    n = _net(floor=0.5)
    n.storage_units.loc["b", "max_hours"] = 0.01
    with pytest.raises(I.IslandRefusal, match=r"it needs 0\.023 h"):
        _solve(n, _sidecar())
    n.storage_units.loc["b", "max_hours"] = 0.023
    _solve(n, _sidecar())
    n.storage_units.loc["b", "max_hours"] = 0.0223
    with pytest.raises(I.IslandRefusal, match=r"it needs 0\.023 h"):
        _solve(n, _sidecar())


def test_a_battery_that_cannot_deliver_is_refused_by_name():
    n = _net()
    n.storage_units.loc["b", "efficiency_dispatch"] = 0.0
    with pytest.raises(I.IslandRefusal, match="battery b cannot deliver"):
        _solve(n, _sidecar())


@pytest.mark.parametrize("held_s", [None, 600.0])
def test_a_battery_that_may_not_be_emptied_at_all_is_refused_in_words(held_s):
    with pytest.raises(
        I.IslandRefusal, match="storage unit b: e_min_pu 1 is 1 or more"
    ):
        _solve(_net(floor=1.0), _sidecar(battery_reserve_s=held_s))


def test_above_a_minute_a_plan_that_starts_too_low_charges_in_its_first_hour():
    """0.2 MWh at the start give 0.2 · 0.9 / (605 / 3600) = 1.071 MW; the step
    is 2.5 MW, so the battery takes 1.429 MW from the first moment on."""
    n = _net(load=2.0, cyclic=False, initial=0.2)
    _solve(n, _sidecar(_long(), island_loss_mw=0.5))
    first = float(n.storage_units_t.p["b"].iloc[0])
    assert first == pytest.approx(0.2 * 0.9 / LONG_H - 2.5, abs=1e-6)
    assert first == pytest.approx(-1.429, abs=1e-3)


def test_above_a_minute_the_energy_stands_above_the_batterys_own_floor_too():
    soc = _solve(_net(load=2.0, floor=0.1), _sidecar(_long(), island_loss_mw=0.5))
    assert soc.tolist() == pytest.approx([2.0 + 2.5 * LONG_H / 0.9] * 4, abs=1e-6)


def test_above_a_minute_several_batteries_each_hold_their_full_rating():
    """Which of them carries how much of an event is not known to the plan."""
    n = _net(load=2.0)
    n.add("StorageUnit", "c", **n.storage_units.loc["b"].dropna().to_dict())
    island = _sidecar(_long(), more={"c": dict(_BESS)}, island_loss_mw=0.5)
    _solve(n, island)
    soc = n.storage_units_t.state_of_charge
    for battery in ("b", "c"):
        assert soc[battery].tolist() == pytest.approx(
            [10.0 * LONG_H / 0.9] * 4, abs=1e-6
        )


@pytest.mark.parametrize(
    "slow_from, slow_until", [(2030, 2039), (2030, 2100), (2040, 2100)]
)
def test_the_longest_of_the_periods_times_goes_on_record(slow_from, slow_until):
    """A genset of 45 s that is there in the first period only, in both, or in
    the later one only; the other one takes 15 s."""
    n = _net(load=2.0)
    n.set_investment_periods([2030, 2040])
    n.add(
        "Generator",
        "slow",
        bus="site",
        p_nom=20.0,
        marginal_cost=1000.0,
        build_year=slow_from,
        lifetime=slow_until - slow_from,
    )
    slow = _genset(start_s=40.0, sync_s=5.0, unit_mw=_a(5.0))
    island = _sidecar(more={"slow": slow})
    n.optimize.create_model(multi_investment_periods=True)
    I.add_island_rows(n, n.snapshots, island, delta_p_plus=0.0)
    held = n.meta[I.RESERVE_META]
    assert held["seconds"] == 45.0 and "slow" in held["for"]
    assert set(held["loss_mw"]) == {"2030", "2040"}


def test_a_charging_battery_that_trips_leaves_its_power_to_the_other():
    """Battery b keeps the room to take what c takes: with c at 6 MW and 1 MW of
    losses, b charges at no more than its 10 MW less 7."""
    n = _net(holding=-100.0, cyclic=False)
    n.add("StorageUnit", "c", **n.storage_units.loc["b"].dropna().to_dict())
    # 12 MW that never charge at more than 6, so that c has room for b's own trip
    n.storage_units.loc["c", ["max_hours", "p_nom", "p_min_pu"]] = 100.0, 12.0, -0.5
    n.storage_units.loc["c", "marginal_cost_storage"] = -200.0
    n.storage_units.loc[["b", "c"], "state_of_charge_initial"] = 5.0
    island = _sidecar(more={"c": dict(_BESS)}, island_loss_mw=1.0)
    _solve(n, island)
    p = n.storage_units_t.p
    assert p["c"].tolist() == pytest.approx([-6.0] * 4, abs=1e-6)
    assert p["b"].min() == pytest.approx(-3.0, abs=1e-6)


@pytest.mark.parametrize("battery_from", [2030, 2040, None])
def test_every_periods_losses_go_on_record_with_or_without_a_battery(battery_from):
    """The rows hold 1 % of 8 MW in each period, also while gensets alone form the island."""
    n = _net(load=8.0)
    n.set_investment_periods([2030, 2040])
    if battery_from is None:
        n.remove("StorageUnit", "b")
    else:
        n.storage_units.loc["b", ["build_year", "lifetime"]] = battery_from, 100
    n.optimize.create_model(multi_investment_periods=True)
    running = _genset(
        start_s=10.0, sync_s=5.0, unit_mw=_a(5.0), spinning=True, p_min_pu=_a(0.1)
    )
    island = _sidecar(running)
    if battery_from is None:
        del island["units"]["b"]
    I.add_island_rows(n, n.snapshots, island, delta_p_plus=0.0)
    held = n.meta[I.RESERVE_META]
    assert held["loss_mw"] == {"2030": pytest.approx(0.08), "2040": pytest.approx(0.08)}
    assert held["seconds"] == (None if battery_from is None else 20.0)


def test_a_site_without_a_battery_is_not_told_that_nothing_is_reserved():
    from services.campus_island_report import _plan_reserve_text

    held = {"seconds": None, "needed_s": None, "for": "", "loss_mw": {"None": 0.08}}
    assert _plan_reserve_text({**held, "loss_assumed": True}) == (
        "The plan reserves 0.08 MW (assumed: 1 % of the largest load) for the island's "
        "losses. It has no grid-forming battery to hold energy in."
    )


def test_the_report_says_when_a_site_needs_no_reserve():
    from services.campus_island_report import _plan_reserve_text

    assert _plan_reserve_text({"needed": False}) == (
        "No reserve is needed: the backup requirements of this site do not ask it to carry its load through an "
        "outage of the grid without a break."
    )


def test_the_report_says_until_when_a_battery_must_last():
    """The words are gridspine's own, so the plan and the check say the same."""
    from gridspine.static.frequency import battery_must_last
    from services.campus_island_report import _plan_reserve_text

    for gensets, until in (
        ({"DIESEL": (45.0, 5.0)}, "genset DIESEL has started and synchronised"),
        ({}, "the event settles"),
    ):
        needed, what = battery_must_last(gensets)
        held = {"seconds": needed, "needed_s": needed, "for": what}
        said = _plan_reserve_text(
            {**held, "loss_mw": {"None": 0.08}, "loss_assumed": False}
        )
        assert f"It needs {needed:g} s, until {until}. The plan reserves" in said


@pytest.mark.parametrize(
    "seconds, too_short", [(20.0, True), (50.0, False), (60.0, False)]
)
def test_the_report_says_when_the_time_set_is_too_short(seconds, too_short):
    from services.campus_island_report import _plan_reserve_text

    said = _plan_reserve_text(
        {
            "seconds": seconds,
            "needed_s": 50.0,
            "for": "the event settles",
            "loss_mw": {"None": 0.08},
            "loss_assumed": False,
        }
    )
    assert said.endswith("The time set is shorter than the time needed.") is too_short


def test_a_dispatch_with_fixed_sizes_forgets_what_the_sizing_held():
    """It sizes nothing, so it gets no rows and may empty the battery."""
    n = _net(load=8.0)
    _solve(n, _sidecar())
    assert I.RESERVE_META in n.meta
    setattr(n, I.FIXED_DESIGN_ATTR, True)
    assert _solve(n, _sidecar()).max() == pytest.approx(0.0, abs=1e-6)
    assert I.RESERVE_META not in n.meta
