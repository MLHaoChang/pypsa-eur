# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-02 and E4-03: the Monte Carlo against hand sums, enumeration and the LP.

E4-02: capacity that exactly covers the load is not short. E4-03: batteries
and repairs run on the time index's steps, not on one hour per step.
"""

import dataclasses
import itertools
import types

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy.copt import CoptUnit
from services.adequacy.elcc import baseline_key
from services.adequacy.link_supply import sampled_fleet

STEPS = [("15min", 0.25), ("h", 1.0), ("3h", 3.0)]


# ── E4-03: a battery through 12 h without sun ──────────────────────────────


def _night(freq, step, energy_mwh=40.0, tiny=True):
    """10 MW load, sun except hours 12 to 24, a full 10 MW battery."""
    n = pypsa.Network()
    k = int(48 / step)
    n.set_snapshots(pd.date_range("2030-01-01", periods=k, freq=freq))
    n.snapshot_weightings.loc[:, :] = step
    hour = np.arange(k) * step
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    sun = pd.Series(np.where((hour >= 12) & (hour < 24), 0.0, 1.0), index=n.snapshots)
    n.add("Generator", "sun", bus="b", p_nom=20.0, carrier="solar", p_max_pu=sun)
    # The study needs one sampled unit; it never fails and gives nothing.
    if tiny:
        n.add(
            "Generator", "tiny", bus="b", p_nom=1e-9, carrier="x",
            outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=10.0,
        )  # fmt: skip
    n.add(
        "StorageUnit", "bat", bus="b", p_nom=10.0, max_hours=energy_mwh / 10.0,
        carrier="x", state_of_charge_initial=energy_mwh,
    )  # fmt: skip
    return n


@pytest.mark.parametrize(
    "freq, step, energy, lole, eue",
    [
        # 40 MWh carry 10 MW for 4 h: 8 h and 80 MWh are lost. A 3 h step that
        # is short counts whole: 1 of 4 steps is carried, 1 in part, so 9 h.
        ("15min", 0.25, 40.0, 8.0, 80.0),
        ("h", 1.0, 40.0, 8.0, 80.0),
        ("3h", 3.0, 40.0, 9.0, 80.0),
        # F4: 30 MWh end on a step's edge at every step length.
        ("15min", 0.25, 30.0, 9.0, 90.0),
        ("h", 1.0, 30.0, 9.0, 90.0),
        ("3h", 3.0, 30.0, 9.0, 90.0),
    ],
)
def test_a_battery_holds_the_same_energy_at_every_step(freq, step, energy, lole, eue):
    inp = sampled_fleet(_night(freq, step, energy))
    res = M.mc_adequacy(inp, draws=4, max_draws=4, seed=1)
    assert res["lole_hours"] == pytest.approx(lole, abs=1e-9)
    assert res["eue_mwh"] == pytest.approx(eue, abs=1e-6)


@pytest.mark.parametrize("freq, step", STEPS)
def test_without_outages_the_eue_is_the_lps_unserved_energy(freq, step):
    # F3. The battery starts full and need not end full, in both.
    n = _night(freq, step)
    res = M.mc_adequacy(sampled_fleet(n), draws=4, max_draws=4, seed=1)
    n.add("Generator", "voll", bus="b", p_nom=100.0, marginal_cost=1000.0)
    status, _ = n.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    unserved = (n.generators_t.p["voll"] * n.snapshot_weightings.generators).sum()
    assert unserved == pytest.approx(80.0, abs=1e-4)
    assert res["eue_mwh"] == pytest.approx(unserved, abs=1e-4)


@pytest.mark.parametrize("freq, step", STEPS)
def test_a_battery_charges_step_times_power(freq, step):
    # 12 h of 5 MW surplus into an empty 10 MW / 100 MWh store at 80 %, then
    # 12 h of 10 MW need at 50 %: 60 x 0.8 x 0.5 = 24 MWh served of 120.
    k = int(24 / step)
    half = k // 2
    inp = M.MCInputs(
        units=(CoptUnit("u", 5.0, 0.0, mttr_hours=5.0),),
        residual=np.r_[np.zeros(half), np.full(k - half, 15.0)],
        weights=np.full(k, step),
        periods=(("ALL", 0, k),),
        storage=(M.StorageSpec("s", 10.0, 100.0, 0.8, 0.5),),
        nyears=1.0,
        step_h=None if step == 1.0 else np.full(k, step),
    )
    _, eue = M.simulate(inp, draws=2, seed=0, initial_soc_frac=0.0)
    assert eue == pytest.approx([96.0, 96.0], abs=1e-9)


def test_steps_of_different_lengths_use_their_own():
    # 40 MWh against 10 MW over steps of 1, 3 and 2 h (6 h): 20 MWh missing,
    # all of it in the last step.
    step = np.array([1.0, 3.0, 2.0])
    inp = M.MCInputs(
        units=(CoptUnit("u", 1.0, 0.0, mttr_hours=5.0),),
        residual=np.full(3, 11.0),
        weights=step,
        periods=(("ALL", 0, 3),),
        storage=(M.StorageSpec("s", 10.0, 40.0, 1.0, 1.0),),
        nyears=1.0,
        step_h=step,
    )
    lole, eue = M.simulate(inp, draws=1, seed=0)
    assert (lole[0], eue[0]) == (2.0, pytest.approx(20.0))


# ── E4-03: repairs ─────────────────────────────────────────────────────────


def _outage_hours(step, mttr, q=0.2, hours=60_000):
    k = int(hours / step)
    unit = CoptUnit("u", 10.0, q, mttr_hours=mttr)
    up = M.sample_unit_states(
        (unit,), k, 8, 3, step_h=None if step == 1.0 else np.full(k, step)
    )[0]
    down = ~up
    starts = (down[:, 1:] & up[:, :-1]).sum()
    return down.sum() * step / starts, down.mean()


@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_outages_last_the_repair_time_in_hours(step):
    length, share = _outage_hours(step, mttr=12.0)
    assert length == pytest.approx(12.0, rel=0.03)
    assert share == pytest.approx(0.2, rel=0.03)


def test_a_repair_shorter_than_the_step_keeps_the_rate():
    length, share = _outage_hours(3.0, mttr=1.0)
    assert length == pytest.approx(3.0, rel=0.03)  # one step
    assert share == pytest.approx(0.2, rel=0.03)


@pytest.mark.parametrize(
    "q, mttr, step, repair, fail",
    [
        (0.2, 12.0, 3.0, 0.25, 0.0625),  # step/MTTR
        (0.2, 0.5, 0.25, 0.5, 0.125),  # an MTTR under 1 h is not floored
        (0.2, 1.0, 3.0, 1.0, 0.25),  # never above 1
        (0.8, 6.0, 3.0, 0.25, 1.0),  # (1-q)/q keeps the failure at most 1
        (0.0, 12.0, 3.0, 0.25, 0.0),
    ],
)
def test_the_hazards_per_step(q, mttr, step, repair, fail):
    t = M.transition_probs(q, mttr, step_h=step)
    assert (t.p_repair, t.p_fail) == (pytest.approx(repair), pytest.approx(fail))
    assert t.mttr_hours == pytest.approx(step / repair)
    assert t.mttf_hours == (float("inf") if fail == 0 else pytest.approx(step / fail))


def test_the_mttf_refusal_does_not_depend_on_the_step():
    for step in (0.25, 1.0, 3.0):
        with pytest.raises(ValueError, match="implied MTTF"):
            M.transition_probs(0.9, 2.0, step_h=step)


def test_the_step_before_decides_the_change():
    # 400 h steps repair for certain and 1e-6 h steps never: a unit down in a
    # long step is up after it, and keeps its state through a short one.
    unit = CoptUnit("u", 1.0, 0.5, mttr_hours=100.0)
    step = np.array([1e-6, 400.0, 1e-6, 400.0])
    up = M.sample_unit_states((unit,), 4, 400, 5, step_h=step)[0]
    assert np.array_equal(up[:, 0], up[:, 1])
    assert np.array_equal(up[:, 2], ~up[:, 1])
    assert np.array_equal(up[:, 3], up[:, 2])


def test_shared_events_and_feeders_run_on_the_step():
    k = 20_000
    step = np.full(k, 3.0)
    event = types.SimpleNamespace(name="ev", q=0.2, mttr_hours=12.0, members=(0,))
    unit = CoptUnit("u", 10.0, 0.0, mttr_hours=12.0)
    up = M.sample_unit_states((unit,), k, 8, 3, common_cause=(event,), step_h=step)[0]
    cut = M._pocket_cuts(
        (M.PocketSpec("P", (("f", 0.2, 12.0),), np.ones(k)),),
        k, 8, 3, (("ALL", 0, k),), step,
    )[0].T  # fmt: skip
    for down in (~up, cut):
        starts = (down[:, 1:] & ~down[:, :-1]).sum()
        assert down.sum() * 3.0 / starts == pytest.approx(12.0, rel=0.05)


# ── E4-03: the step read from the index ────────────────────────────────────


def _clock(index, weights, blocks=None):
    return M.step_clock(index, weights, blocks or (("ALL", 0, len(index)),))


def test_an_hourly_axis_says_nothing():
    t = pd.date_range("2030-01-01", periods=5, freq="h")
    assert _clock(t, np.ones(5)) == (None, None)
    assert _clock(pd.Index(range(5)), np.ones(5)) == (None, None)
    assert _clock(t[:0], np.ones(0)) == (None, None)


def test_a_three_hour_axis():
    t = pd.date_range("2030-01-01", periods=5, freq="3h")
    step, clock = _clock(t, np.full(5, 3.0))
    assert step.tolist() == [3.0] * 5
    assert clock["step_hours"] == [3.0] and len(clock["notes"]) == 1
    assert "3 h" in clock["notes"][0]


def test_a_weighted_week_keeps_one_hour_and_names_the_difference():
    t = pd.date_range("2030-01-01", periods=5, freq="h")
    step, clock = _clock(t, np.full(5, 52.0))
    assert step is None
    assert clock["stores_weight_hours"] == [52.0]
    assert len(clock["notes"]) == 1 and "52 h" in clock["notes"][0]


def test_a_jump_between_typical_days_is_not_a_long_step():
    a = pd.date_range("2030-01-01", periods=4, freq="3h")
    b = pd.date_range("2030-07-01", periods=4, freq="3h")
    step, _ = _clock(a.append(b), np.full(8, 3.0))
    assert step.tolist() == [3.0] * 8


def test_a_segmented_axis_follows_its_stores_weights():
    t = pd.DatetimeIndex(
        ["2030-01-01 00:00", "2030-01-01 01:00", "2030-01-01 02:00",
         "2030-01-01 07:00"]
    )  # fmt: skip
    step, clock = _clock(t, np.array([1.0, 1.0, 5.0, 4.0]))
    assert step.tolist() == [1.0, 1.0, 5.0, 4.0]
    assert len(clock["notes"]) == 1 and "1 to 5 h" in clock["notes"][0]


def test_each_period_has_its_own_steps():
    t = pd.date_range("2030-01-01", periods=4, freq="3h")
    h = pd.date_range("2040-01-01", periods=4, freq="h")
    index = pd.MultiIndex.from_arrays([[2030] * 4 + [2040] * 4, t.append(h)])
    step, _ = _clock(index, np.ones(8), ((2030, 0, 4), (2040, 4, 8)))
    assert step.tolist() == [3.0] * 4 + [1.0] * 4


@pytest.mark.parametrize("bad", [[1.0], [1.0, 0.0], [1.0, np.nan], [1.0, -3.0]])
def test_bad_steps_are_refused(bad):
    with pytest.raises(ValueError, match="step_h must be 2 finite"):
        M.MCInputs(
            units=(), residual=np.zeros(2), weights=np.ones(2),
            periods=(("ALL", 0, 2),), nyears=1.0, step_h=np.array(bad),
        )  # fmt: skip


def test_the_result_names_the_step_only_when_it_is_not_one_hour():
    assert "clock" not in M.mc_adequacy(sampled_fleet(_night("h", 1.0)), draws=2)
    n = _night("3h", 3.0)
    n.add(
        "Generator", "quick", bus="b", p_nom=0.001, carrier="x",
        outage_rate_value=0.01, outage_rate_basis="FOR", mttr_hours=2.0,
    )  # fmt: skip
    clock = M.mc_adequacy(sampled_fleet(n), draws=2, max_draws=2)["clock"]
    assert clock["step_hours"] == [3.0]
    assert "counts in full" in clock["notes"][0]
    assert "quick" in clock["notes"][1] and "tiny" not in clock["notes"][1]


def test_the_step_note_names_every_fast_repair():
    # Events, feeders and the grid side repair on their own chains too.
    z = _zonal(3.0)
    fast = CoptUnit("grid-gen", 1.0, 0.1, mttr_hours=2.0)
    slow = CoptUnit("slow-gen", 1.0, 0.1, mttr_hours=3.0)  # not under a step
    k = len(z.hub.step_h)
    clock = {"step_hours": [3.0], "stores_weight_hours": [3.0], "notes": ["first"]}
    hub = dataclasses.replace(
        z.hub, clock=clock,
        pockets=(M.PocketSpec("P", (("feeder", 0.1, 1.0),), np.ones(k)),),
    )  # fmt: skip
    grid = dataclasses.replace(z.areas[0].grid, units=(fast, slow))
    area = dataclasses.replace(
        z.areas[0], grid=grid,
        common_mode=(Z.CommonMode(link="imp", q=0.1, mttr_hours=1.0, stream=0),),
    )  # fmt: skip
    res = Z.zonal_mc_adequacy(Z.ZonalInputs(hub, (area,)), draws=2, max_draws=2)
    first, second = res["clock"]["notes"]
    assert first == "first"
    assert second.startswith(
        "Repair time shorter than a step of 3 h: grid-gen, common-mode event of "
        "imp, feeder. "
    )
    event = types.SimpleNamespace(name="ev", q=0.1, mttr_hours=1.0, members=(0,))
    single = dataclasses.replace(z.hub, clock=clock, common_cause=(event,))
    assert "3 h: ev. " in M.clock_field(single)["clock"]["notes"][1]
    many = [types.SimpleNamespace(name=f"u{i}", q=0.1, mttr_hours=1.0) for i in range(7)]
    note = M.clock_field(dataclasses.replace(z.hub, clock=clock), many)["clock"]["notes"][1]
    assert "u4 and 2 more" in note and "u5" not in note


def test_the_baseline_key_reads_the_step():
    kw = dict(draws=10, seed=0, cov_target=0.05, max_draws=10, batch=10)
    inp = sampled_fleet(_night("3h", 3.0))
    hourly = dataclasses.replace(inp, step_h=None)
    keys = {
        baseline_key(i, **kw)
        for i in (inp, hourly, dataclasses.replace(inp, step_h=inp.step_h * 2))
    }
    assert len(keys) == 3
    # Master's key for this fixed input: without a step the key is unmoved.
    fixed = M.MCInputs(
        units=(CoptUnit("u", 10.0, 0.1, mttr_hours=5.0),),
        residual=np.arange(4.0), weights=np.ones(4),
        periods=(("ALL", 0, 4),), nyears=1.0,
    )  # fmt: skip
    assert baseline_key(fixed, **kw) == MASTER_KEY


MASTER_KEY = "3083cdf728bc3c7fd616eb56c6ca0a9a9d1aecd69fedf7e9e24253a9067c0d63"


# ── E4-03 in the two-area engine and the pockets ───────────────────────────


def _zonal(step, grid_step=...):
    """A 10 MW hub fed over a perfect 10 MW link by a grid whose own unit is
    gone; its 40 MWh battery is all there is for 12 h."""
    k = int(12 / step)
    s = None if step == 1.0 else np.full(k, step)
    base = dict(weights=np.full(k, step), periods=(("ALL", 0, k),), nyears=1.0)
    hub = M.MCInputs(
        units=(CoptUnit("link:imp", 10.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, 10.0), step_h=s, **base,
    )  # fmt: skip
    grid = M.MCInputs(
        units=(CoptUnit("g", 1.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, 1.0),
        storage=(M.StorageSpec("gs", 10.0, 40.0, 1.0, 1.0),),
        step_h=s if grid_step is ... else grid_step, **base,
    )  # fmt: skip
    area = Z.GridArea(
        import_idx=(0,), firm_import_mw=np.zeros(k),
        delivery_ratio=np.ones(k), grid=grid,
    )  # fmt: skip
    return Z.ZonalInputs(hub=hub, areas=(area,))


@pytest.mark.parametrize("step, lole", [(0.25, 8.0), (1.0, 8.0), (3.0, 9.0)])
def test_a_grid_battery_holds_the_same_energy_at_every_step(step, lole):
    trace: dict = {}
    out = Z.simulate_zonal_blocks(_zonal(step), draws=2, seed=0, trace=trace)
    got_lole, got_eue = out["ALL"]
    assert got_lole.tolist() == [lole] * 2
    assert got_eue == pytest.approx([80.0, 80.0])
    assert trace["areas"][0]["support_mwh"] == pytest.approx(80.0)  # 2 draws x 40


def test_the_grid_and_the_hub_must_share_their_steps():
    for bad in (None, np.full(4, 2.0)):
        with pytest.raises(ValueError, match="length of the time steps"):
            Z.simulate_zonal_blocks(_zonal(3.0, grid_step=bad), draws=2, seed=0)


@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_a_cut_off_pocket_runs_its_battery_on_the_step(step):
    # The pocket's one feeder is (almost) always out; its 30 MWh carry its
    # 10 MW for 3 h of 12, and the hub itself lacks nothing.
    k = int(12 / step)
    pocket = M.PocketSpec(
        "P", (("f", 1 - 1e-9, 1e12),), np.full(k, 10.0), stores=("s",)
    )  # fmt: skip
    inp = M.MCInputs(
        units=(CoptUnit("u", 50.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, 20.0), weights=np.full(k, step),
        periods=(("ALL", 0, k),), nyears=1.0,
        storage=(M.StorageSpec("s", 10.0, 30.0, 1.0, 1.0),),
        pockets=(pocket,), step_h=None if step == 1.0 else np.full(k, step),
    )  # fmt: skip
    lole, eue = M.simulate(inp, draws=2, seed=0)
    assert lole.tolist() == [9.0, 9.0]
    assert eue == pytest.approx([90.0, 90.0])


# ── E4-02: capacity that exactly covers the load ───────────────────────────


def _fleet_net(caps, q, load, hours=8760):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    for i, c in enumerate(caps):
        n.add(
            "Generator", f"g{i}", bus="b", p_nom=c, carrier="genset",
            outage_rate_value=q, outage_rate_basis="FOR", mttr_hours=50.0,
        )  # fmt: skip
    return n


def _enumerated_lole(caps, q, load, hours=8760):
    total = 0.0
    for up in itertools.product((0, 1), repeat=len(caps)):
        if load - sum(c * u for c, u in zip(caps, up)) > 1e-9:
            total += hours * np.prod([1 - q if u else q for u in up])
    return total


@pytest.mark.parametrize(
    "caps, q, load, draws",
    [
        ([33.3] * 4, 0.02, 99.9, 300),
        ([100.1] * 2, 0.01, 100.1, 3000),  # 0.9 h/yr: rare, so more draws
        ([100.1], 0.0, 100.1, 300),
        ([33.28471] * 3, 0.03, 66.56942, 300),
    ],
)
def test_a_fleet_that_exactly_covers_the_load_is_not_short(caps, q, load, draws):
    res = M.mc_adequacy(sampled_fleet(_fleet_net(caps, q, load)), draws=300,
                        max_draws=draws, cov_target=0.0, seed=1)  # fmt: skip
    lo, hi = res["lole_ci"]
    assert lo <= _enumerated_lole(caps, q, load) <= hi


def test_a_profile_and_a_series_add_up_exactly_too():
    H = 24  # noqa: N806
    prof = np.full(H, 1 / 3)
    series = np.full(H, 33.3)
    units = (
        CoptUnit("p", 99.9, 0.0, mttr_hours=5.0, profile=prof),
        CoptUnit("s", 33.3, 0.0, mttr_hours=5.0, capacity_series=series),
        CoptUnit("x", 33.3, 0.0, mttr_hours=5.0),
    )
    inp = M.MCInputs(
        units=units, residual=np.full(H, 99.9), weights=np.ones(H),
        periods=(("ALL", 0, H),), nyears=1.0,
    )  # fmt: skip
    assert M.simulate(inp, draws=2, seed=0)[0].tolist() == [0.0, 0.0]


def test_an_import_that_exactly_covers_the_hub_is_not_short():
    H = 24  # noqa: N806
    base = dict(weights=np.ones(H), periods=(("ALL", 0, H),), nyears=1.0)
    hub = M.MCInputs(
        units=(
            CoptUnit("link:imp", 33.3, 0.0, mttr_hours=5.0),
            CoptUnit("h", 66.6, 0.0, mttr_hours=5.0),
        ),
        residual=np.full(H, 99.9), **base,
    )  # fmt: skip
    grid = M.MCInputs(
        units=(CoptUnit("g", 50.1, 0.0, mttr_hours=5.0),),
        residual=np.full(H, 16.8), **base,
    )  # fmt: skip
    area = Z.GridArea(
        import_idx=(0,), firm_import_mw=np.zeros(H),
        delivery_ratio=np.ones(H), grid=grid,
    )  # fmt: skip
    out = Z.simulate_zonal_blocks(Z.ZonalInputs(hub, (area,)), draws=2, seed=0)
    assert out["ALL"][0].tolist() == [0.0, 0.0]


@pytest.mark.parametrize("peak", [99.9, 100.1, 66.56942, 1234.567])
def test_sizes_a_solve_wrote_cover_the_load_they_were_sized_for(peak):
    # F6: a least-cost solve sizes the fleet to the peak exactly. Nothing
    # fails here, so any hour of LOLE is rounding.
    hours = 48
    n = _fleet_net([33.3], 0.0, peak, hours)
    shape = 0.7 + 0.3 * np.sin(np.arange(hours) / 24 * 2 * np.pi)
    n.loads_t.p_set["l"] = pd.Series(peak * shape / shape.max(), index=n.snapshots)
    for name, capex, opex in (("base", 60.0, 1.0), ("peak", 20.0, 3.0)):
        n.add(
            "Generator", name, bus="b", p_nom_extendable=True, carrier="genset",
            capital_cost=capex, marginal_cost=opex,
            outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=50.0,
        )  # fmt: skip
    n.generators.loc["g0", "marginal_cost"] = 2.0
    status, _ = n.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    assert (n.generators.p_nom_opt[["base", "peak"]] > 0.1).all()
    gap = peak - n.generators.p_nom_opt.sum()
    print("LP size below the peak, MW:", gap)
    assert abs(gap) < M.SHORTFALL_TOL
    res = M.mc_adequacy(sampled_fleet(n), draws=4, max_draws=4, seed=1)
    assert (res["lole_hours"], res["eue_mwh"]) == (0.0, 0.0)
