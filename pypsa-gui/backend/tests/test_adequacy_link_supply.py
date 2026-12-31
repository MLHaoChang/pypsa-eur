# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Adequacy loops 01: the loops sample the Links that supply an electrical
bus (`services.adequacy.link_supply`), under GK A (20) AL-1..AL-9."""

from __future__ import annotations

import dataclasses
import math
import pickle

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import coupling, link_supply
from services.adequacy.link_supply import nothing_to_sample, sampled_fleet
from services.adequacy.mc import mc_adequacy, sample_capacity, snapshot_inputs
from services.adequacy.occurrence import OutageRateError

WEIGHT = 3.0  # AL / point 3: non-unit snapshot weightings throughout


def _outage(df, name, rate, mttr):
    for col in ("outage_rate_value", "mttr_hours"):
        if col not in df.columns:
            df[col] = float("nan")
    df.at[name, "outage_rate_value"] = rate
    df.at[name, "mttr_hours"] = mttr


def _net(
    *, periods=False, load=50.0, import_mw=40.0, diesel_mw=5.0, import_data=(0.01, 12.0)
):
    """A template-like hub: a 1000 MW grid generator (no outage data) behind
    an `eh_role=grid_import` Link, a hub load and a small diesel unit."""
    n = pypsa.Network()
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], range(6)]))
        n.investment_periods = [2030, 2040]
    else:
        n.set_snapshots(range(12))
    n.snapshot_weightings.loc[:, :] = WEIGHT
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "hub", carrier="AC")
    n.add("Generator", "grid_supply", bus="grid", p_nom=1000.0)
    n.add("Load", "site", bus="hub", p_set=load)
    n.add("Generator", "diesel", bus="hub", p_nom=diesel_mw)
    _outage(n.generators, "diesel", 0.05, 24.0)
    n.add(
        "Link", "grid_import", bus0="grid", bus1="hub", p_nom=import_mw, efficiency=1.0
    )
    n.links["eh_role"] = ""
    n.links.at["grid_import", "eh_role"] = "grid_import"
    if import_data is not None:
        _outage(n.links, "grid_import", *import_data)
    return n


def _fuel_cell(
    n,
    *,
    bus0="gas",
    carrier="gas",
    p_nom=40.0,
    eff=0.5,
    data=(0.0, 24.0),
    fuel=True,
    **kw,
):
    if bus0 not in n.buses.index:
        n.add("Bus", bus0, carrier=carrier)
    if fuel:
        n.add("Generator", f"{bus0}_supply", bus=bus0, p_nom=1000.0)
    n.add("Link", "fuel_cell", bus0=bus0, bus1="hub", p_nom=p_nom, efficiency=eff, **kw)
    if "eh_role" in n.links.columns:
        n.links.at["fuel_cell", "eh_role"] = "fuel_cell"
    if data is not None:
        _outage(n.links, "fuel_cell", *data)
    return n


def _lole(inputs, draws=200):
    return float(
        mc_adequacy(inputs, draws=draws, seed=7, max_draws=draws)["lole_hours"]
    )


def _names(inputs):
    return [u.name for u in inputs.units]


# ── AL-5: byte-equal ──────────────────────────────────────────────────────


def test_a_generator_only_network_gets_snapshot_inputs_unchanged():
    n = _net()
    n.remove("Link", "grid_import")
    for kz in (False, True):
        a = snapshot_inputs(n, keep_zero_capacity=kz)
        b = sampled_fleet(n, keep_zero_capacity=kz)
        assert pickle.dumps(a) == pickle.dumps(b)
        assert nothing_to_sample(b) is None
    # E4-38: without the import Link nothing joins the grid's supply to the load.
    assert mc_adequacy(b, draws=50, max_draws=50)["fleet_notes"] == [
        "Supply “grid_supply” is not counted in any time step: no connection leads from it to a load. If it should "
        "count, connect it to a load."
    ]


@pytest.mark.parametrize("builder", ["build_3bus", "build_ieee14", "build_ieee39"])
def test_shipped_templates_without_a_trusted_import_link_are_byte_equal(builder):
    """AL-5 on the shipped non-EH templates (belgium needs workflow output
    the test tree does not carry; every EH template has an
    `eh_role=grid_import` Link and is split on purpose)."""
    from project_templates import _build

    n = getattr(_build, builder)()
    for kz in (False, True):
        assert pickle.dumps(snapshot_inputs(n, keep_zero_capacity=kz)) == pickle.dumps(
            sampled_fleet(n, keep_zero_capacity=kz)
        )


def test_an_untrusted_import_link_leaves_the_fleet_byte_equal():
    """No eh_role and no eh_poc: the carrier fallback never splits."""
    n = _net()
    n.links.at["grid_import", "eh_role"] = ""
    a, b = snapshot_inputs(n), sampled_fleet(n)
    assert pickle.dumps(a) == pickle.dumps(b)


# ── Grid import (AL-2, AL-3, AL-9) ────────────────────────────────────────


def test_grid_import_is_sampled_on_the_hub_side_and_the_grid_drops_out():
    n = _net()
    b = sampled_fleet(n)
    assert _names(b) == ["diesel", "link:grid_import"]
    unit = b.units[-1]
    assert unit.capacity_mw == pytest.approx(40.0)
    assert (unit.q, unit.mttr_hours) == (pytest.approx(0.01), pytest.approx(12.0))
    # The 1000 MW grid generator is no longer netted: residual = hub load.
    np.testing.assert_allclose(b.residual, 50.0)
    assert b.supply_links == ("grid_import",)
    assert b.weights[0] == WEIGHT


def test_the_import_cap_below_peak_demand_now_binds():
    """AL-9: delivered cap (p_nom x p_max_pu x eff) 40 + diesel 5 < 50 MW."""
    n = _net()
    old = snapshot_inputs(n)
    assert _lole(old) == 0.0  # the copper plate netted 1000 MW must-take
    assert _lole(sampled_fleet(n)) > 0.0


def test_an_import_link_without_outage_data_is_a_disclosed_firm_block():
    n = _net(import_data=None)
    b = sampled_fleet(n)
    assert _names(b) == ["diesel"]
    np.testing.assert_allclose(b.residual, 50.0 - 40.0)
    assert b.fleet_notes == (
        "grid import taken as never failing: no outage data for grid_import",
    )
    assert mc_adequacy(b, draws=50, max_draws=50)["fleet_notes"] == list(b.fleet_notes)


def test_eh_h2_hub_names_its_firm_grid_import():
    """AL-2 on the shipped hub: with grid_import's data cleared it is a firm
    block, the refusal's words name it, and nothing else is claimed."""
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_h2_hub"]()
    n.links.loc["grid_import", ["outage_rate_value", "mttr_hours"]] = float("nan")
    b = sampled_fleet(n, keep_zero_capacity=True)
    assert (
        "grid import taken as never failing: no outage data for grid_import"
        in b.fleet_notes
    )
    msg = nothing_to_sample(b)
    assert msg.startswith(coupling.NOTHING_TO_SAMPLE)
    assert "grid import taken as never failing: no outage data for grid_import" in msg
    assert "firm Link fuel_cell: not credited (0 MW)" in msg


def test_import_capacity_is_per_period_on_a_multi_period_network():
    """AL-3: a Link built for 2040 only delivers nothing in 2030."""
    n = _net(periods=True)
    n.links.at["grid_import", "build_year"] = 2040
    n.links.at["grid_import", "lifetime"] = 30
    b = sampled_fleet(n)
    unit = b.units[-1]
    assert unit.name == "link:grid_import" and unit.capacity_mw == pytest.approx(40.0)
    np.testing.assert_allclose(unit.capacity_series[:6], 0.0)
    np.testing.assert_allclose(unit.capacity_series[6:], 40.0)


def test_eh_h2_hub_staged_import_is_per_period_under_its_own_weightings():
    """AL-3 on the shipped staged hub (weightings of 52 h): an import Link
    built for 2030 delivers nothing in 2027."""
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_h2_hub_staged"]()
    assert float(n.snapshot_weightings.objective.iloc[0]) > 1.0
    n.links.at["grid_import", "build_year"] = 2030
    n.links.at["grid_import", "lifetime"] = 30
    [unit] = [u for u in sampled_fleet(n).units if u.name == "link:grid_import"]
    period = n.snapshots.get_level_values(0)
    assert unit.capacity_mw == pytest.approx(200.0)
    np.testing.assert_allclose(unit.capacity_series[period == 2027], 0.0)
    np.testing.assert_allclose(unit.capacity_series[period != 2027], 200.0)


def test_an_extendable_import_link_uses_its_solved_capacity():
    n = _net()
    n.links.at["grid_import", "p_nom_extendable"] = True
    n.links["p_nom_opt"] = 0.0
    n.links.at["grid_import", "p_nom_opt"] = 25.0
    assert sampled_fleet(n).units[-1].capacity_mw == pytest.approx(25.0)


def test_links_that_do_not_separate_the_sides_fall_back_to_the_whole_network():
    """AL-6: a parallel Line means no hub boundary; no import Link sampled."""
    n = _net()
    n.add("Line", "parallel", bus0="grid", bus1="hub", x=0.1, s_nom=100.0)
    b = sampled_fleet(n)
    assert _names(b) == ["diesel"]
    assert any("do not separate the hub from the grid" in s for s in b.fleet_notes)
    np.testing.assert_allclose(b.residual, snapshot_inputs(n).residual)


def test_a_bad_import_rate_is_refused():
    n = _net(import_data=(1.5, 12.0))
    with pytest.raises(OutageRateError, match="import Link"):
        sampled_fleet(n)


# ── Firm backup (AL-1) ────────────────────────────────────────────────────


def test_a_fuel_cell_on_an_unlimited_fuel_is_credited_at_its_delivered_cap():
    n = _fuel_cell(_net())
    b = sampled_fleet(n)
    assert _names(b) == ["diesel", "link:grid_import", "link:fuel_cell"]
    assert b.units[-1].capacity_mw == pytest.approx(20.0)  # 40 x 0.5
    assert b.units[-1].capacity_series is None  # the same in every hour
    assert b.supply_links == ("grid_import", "fuel_cell")


def test_a_store_fed_fuel_cell_is_not_credited_and_lole_shows_it():
    """AL-1: full output in every hour would hide the empty store."""

    def hub(store_fed):
        n = _net(load=10.0, import_mw=0.0, diesel_mw=5.0)
        n.remove("Link", "grid_import")
        n.remove("Generator", "grid_supply")
        if store_fed:
            _fuel_cell(n, bus0="h2", carrier="H2", fuel=False)
            n.add("Store", "h2_store", bus="h2", e_nom=1.0)
        else:
            _fuel_cell(n)
        return sampled_fleet(n)

    limited, unlimited = hub(True), hub(False)
    assert _names(limited) == ["diesel"]
    assert any(
        s.startswith("firm Link fuel_cell: not credited (0 MW)")
        for s in limited.fleet_notes
    )
    assert _lole(unlimited) == 0.0
    assert _lole(limited) > 0.0


@pytest.mark.parametrize(
    "exclusion, words",
    [
        ("store", "bus0 gas carries a Store (energy-limited): s"),
        ("storage_unit", "bus0 gas carries a StorageUnit (energy-limited): su"),
        ("load", "bus0 gas carries a Load: gas_use"),
        ("feeder", "bus0 gas is fed by another Link: p2g"),
        ("sharer", "bus0 gas is shared with another Link: boiler"),
        ("sharer_port2", "bus0 gas is shared with another Link: chp"),
        (
            "capped_fuel",
            "bus0 gas has no fuel Generator without an energy cap (e_sum_max)",
        ),
        ("no_fuel", "bus0 gas has no fuel Generator without an energy cap (e_sum_max)"),
    ],
)
def test_each_exclusion_of_the_unlimited_fuel_rule_alone_withholds_credit(
    exclusion, words
):
    """#1257 F1a: every condition of the rule, one at a time."""
    n = _fuel_cell(_net(), fuel=exclusion != "no_fuel")
    if exclusion == "store":
        n.add("Store", "s", bus="gas", e_nom=10.0)
    elif exclusion == "storage_unit":
        n.add("StorageUnit", "su", bus="gas", p_nom=10.0, max_hours=1.0)
    elif exclusion == "load":
        n.add("Load", "gas_use", bus="gas", p_set=1.0)
    elif exclusion == "feeder":
        n.add("Link", "p2g", bus0="hub", bus1="gas", p_nom=5.0)
    elif exclusion == "sharer":
        n.add("Bus", "heat", carrier="heat")
        n.add("Link", "boiler", bus0="gas", bus1="heat", p_nom=5.0)
    elif exclusion == "sharer_port2":
        n.add("Bus", "heat", carrier="heat")
        n.add("Bus", "steam", carrier="heat")
        n.add("Link", "chp", bus0="heat", bus1="steam", bus2="gas", p_nom=5.0)
    elif exclusion == "capped_fuel":
        n.generators.at["gas_supply", "e_sum_max"] = 100.0
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    [note] = [s for s in b.fleet_notes if "fuel_cell" in s]
    assert note == f"firm Link fuel_cell: not credited (0 MW) — {words}"


def test_a_fuel_cell_without_outage_data_is_not_credited():
    n = _fuel_cell(_net(), data=None)
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert "firm Link fuel_cell: not credited (0 MW) — no outage data" in b.fleet_notes


def test_the_fuel_generators_capacity_bounds_the_credit():
    n = _fuel_cell(_net())
    n.generators.at["gas_supply", "p_nom"] = 10.0
    assert sampled_fleet(n).units[-1].capacity_mw == pytest.approx(5.0)  # 10 x 0.5


def test_a_split_storage_power_link_is_never_a_firm_backup():
    from services.adequacy.link_supply import firm_backup_units
    from services.solver import storage_inventory

    n = _fuel_cell(_net())

    class _E:
        charger, discharger = "x", "fuel_cell"

    orig = storage_inventory.list_storages
    storage_inventory.list_storages = lambda _n: [_E()]
    try:
        assert firm_backup_units(n) == ([], [], [])
    finally:
        storage_inventory.list_storages = orig


def test_firm_backup_is_per_period_on_a_multi_period_network():
    n = _fuel_cell(_net(periods=True))
    n.links.at["fuel_cell", "build_year"] = 2040
    n.links.at["fuel_cell", "lifetime"] = 30
    unit = sampled_fleet(n).units[-1]
    assert unit.name == "link:fuel_cell"
    np.testing.assert_allclose(unit.capacity_series[:6], 0.0)
    np.testing.assert_allclose(unit.capacity_series[6:], 20.0)


def test_a_bad_firm_rate_is_refused():
    n = _fuel_cell(_net(), data=(-0.2, 24.0))
    with pytest.raises(OutageRateError, match="firm Link"):
        sampled_fleet(n)


# ── AL-4: CRN and membership ──────────────────────────────────────────────


def test_generator_substreams_are_unchanged_by_the_appended_links():
    n = _fuel_cell(_net())
    b = sampled_fleet(n)
    gens_only = b.units[:1]
    H = len(b.residual)
    links = frozenset(i for i, u in enumerate(b.units) if u.name.startswith("link:"))
    with_links = sample_capacity(b.units, H, 64, 11, exclude=links)
    alone = sample_capacity(gens_only, H, 64, 11)
    np.testing.assert_array_equal(with_links, alone)


def test_link_membership_is_stable_across_iterates_that_build_differently():
    def iterate(built):
        n = _fuel_cell(_net())
        n.links["p_nom_extendable"] = True
        n.links["p_nom_opt"] = built
        return sampled_fleet(n, keep_zero_capacity=True)

    a, b = iterate(40.0), iterate(0.0)
    assert _names(a) == _names(b) == ["diesel", "link:grid_import", "link:fuel_cell"]
    assert [u.capacity_mw for u in b.units[1:]] == [0.0, 0.0]


# ── The shared refusal (AL-7, #1318 F1) ───────────────────────────────────


def test_every_loop_site_imports_the_one_predicate(monkeypatch):
    import inspect
    import types

    from services.adequacy import (
        coupling_loop_runner,
        eh_stages,
        margin_loop_runner,
        mc_loop_runner,
        site_shortfall,
    )

    assert eh_stages.nothing_to_sample is link_supply.nothing_to_sample
    # E4-13: these three ask it unless the grid behind the import Link can fail.
    for mod in (coupling_loop_runner, margin_loop_runner, mc_loop_runner):
        assert "site_shortfall.nothing_fails(" in inspect.getsource(mod)
    monkeypatch.setattr(link_supply, "nothing_to_sample", lambda inputs: inputs)
    site = types.SimpleNamespace(zonal_inputs=None, mc_inputs="fleet")
    assert site_shortfall.nothing_fails(site) == "fleet"
    assert coupling.NOTHING_TO_SAMPLE == (
        "nothing to sample: no electrical generator carries resolvable occurrence data"
    )


def test_the_refusal_without_any_supplying_link_says_only_that():
    n = _net(diesel_mw=5.0)
    n.remove("Link", "grid_import")
    n.generators.loc["diesel", ["outage_rate_value", "mttr_hours"]] = float("nan")
    msg = nothing_to_sample(sampled_fleet(n))
    assert msg.startswith(
        f"{coupling.NOTHING_TO_SAMPLE} (unavailability + MTTR), "
        "so the sampled fleet is empty"
    )
    assert "Link" not in msg  # nothing about Links was established


def test_two_firm_links_on_one_fuel_bus_are_not_each_credited_the_whole_fuel():
    """Review of adequacy loops 01: the fuel would be counted twice."""
    n = _fuel_cell(_net())
    n.add("Link", "fuel_cell_2", bus0="gas", bus1="hub", p_nom=40.0, efficiency=0.5)
    _outage(n.links, "fuel_cell_2", 0.0, 24.0)
    b = sampled_fleet(n)
    assert _names(b) == ["diesel", "link:grid_import"]
    for lk, other in (("fuel_cell", "fuel_cell_2"), ("fuel_cell_2", "fuel_cell")):
        assert (
            f"firm Link {lk}: not credited (0 MW) — "
            f"bus0 gas is shared with another Link: {other}"
        ) in b.fleet_notes


def test_a_slack_generator_on_the_fuel_bus_is_not_a_fuel():
    from services.adequacy.slack import SLACK_NAME_PREFIXES

    n = _fuel_cell(_net(), fuel=False)
    n.add("Generator", f"{SLACK_NAME_PREFIXES[0]}gas", bus="gas", p_nom=1000.0)
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — "
        "bus0 gas has no fuel Generator without an energy cap (e_sum_max)"
    ) in b.fleet_notes


def test_a_fuel_cell_without_a_finite_mttr_is_not_credited():
    n = _fuel_cell(_net(), data=(0.05, float("inf")))
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — no finite MTTR in its outage data"
    ) in b.fleet_notes


def test_an_import_link_without_capacity_is_kept_only_for_stable_membership():
    """AL-4: a zero-capacity import Link is a 0 MW unit when the caller keeps
    membership stable, and "not counted" otherwise; without usable occurrence
    data it is never a unit."""
    n = _net(import_mw=0.0)
    kept = sampled_fleet(n, keep_zero_capacity=True)
    [unit] = [u for u in kept.units if u.name == "link:grid_import"]
    assert unit.capacity_mw == 0.0 and unit.q == 0.01 and unit.mttr_hours == 12.0
    [live] = [
        u
        for u in sampled_fleet(_net(), keep_zero_capacity=True).units
        if u.name == "link:grid_import"
    ]
    assert live.capacity_mw == pytest.approx(40.0)  # a live Link keeps its capacity
    dropped = sampled_fleet(n)
    assert "link:grid_import" not in _names(dropped)
    assert (
        "import Link grid_import: no capacity in any hour; not counted"
        in dropped.fleet_notes
    )
    m = _net(import_mw=0.0, import_data=None)
    assert "link:grid_import" not in _names(sampled_fleet(m, keep_zero_capacity=True))
    # E4-12: a rate without a repair time is refused before a loop builds the Link.
    for hours in (float("inf"), 0.0):
        m = _net(import_mw=0.0, import_data=(0.01, hours))
        with pytest.raises(
            OutageRateError,
            match="The import link “grid_import” has an outage rate but no repair time",
        ):
            sampled_fleet(m, keep_zero_capacity=True)
        assert "link:grid_import" not in _names(sampled_fleet(m))


def test_a_firm_link_without_capacity_is_kept_only_for_stable_membership():
    n = _fuel_cell(_net(), p_nom=0.0)
    assert "link:fuel_cell" not in _names(sampled_fleet(n))
    kept = sampled_fleet(n, keep_zero_capacity=True)
    assert kept.units[-1].name == "link:fuel_cell"
    assert kept.units[-1].capacity_mw == 0.0
    assert kept.units[-1].capacity_series is None


@pytest.mark.parametrize("how", ["name", "carrier"])
def test_a_slack_link_is_never_a_firm_backup(how):
    from services.adequacy.slack import SLACK_CARRIERS, SLACK_NAME_PREFIXES

    n = _net()
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", p_nom=1000.0)
    name = f"{SLACK_NAME_PREFIXES[0]}fc" if how == "name" else "fc"
    carrier = sorted(SLACK_CARRIERS)[0] if how == "carrier" else ""
    n.add("Link", name, bus0="gas", bus1="hub", p_nom=40.0, carrier=carrier)
    _outage(n.links, name, 0.0, 24.0)
    b = sampled_fleet(n)
    assert f"link:{name}" not in _names(b) and name not in b.supply_links


def test_the_fuel_generators_availability_series_bounds_the_credit():
    n = _fuel_cell(_net())
    n.generators.at["gas_supply", "p_nom"] = 10.0
    pu = np.where(np.arange(len(n.snapshots)) < 6, 0.2, 1.0)
    n.generators_t.p_max_pu["gas_supply"] = pu
    unit = sampled_fleet(n).units[-1]
    assert unit.capacity_mw == pytest.approx(5.0)
    np.testing.assert_allclose(unit.capacity_series, pu * 10.0 * 0.5)


def test_a_fuel_cell_with_a_zero_mttr_is_not_credited():
    n = _fuel_cell(_net(), data=(0.05, 0.0))
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — no finite MTTR in its outage data"
    ) in b.fleet_notes


def test_the_firm_links_own_availability_bounds_the_credit():
    n = _fuel_cell(_net(), p_max_pu=0.5)
    assert sampled_fleet(n).units[-1].capacity_mw == pytest.approx(
        10.0
    )  # 40 x 0.5 x 0.5


def test_a_fuel_generator_with_a_blank_energy_cap_is_unlimited():
    n = _fuel_cell(_net())
    n.generators["e_sum_max"] = float("inf")
    n.generators.at["gas_supply", "e_sum_max"] = float("nan")
    assert sampled_fleet(n).units[-1].name == "link:fuel_cell"


def test_the_fuel_generators_availability_bounds_the_credit():
    n = _fuel_cell(_net())
    n.generators.at["gas_supply", "p_nom"] = 10.0
    n.generators.at["gas_supply", "p_max_pu"] = 0.2
    assert sampled_fleet(n).units[-1].capacity_mw == pytest.approx(1.0)  # 2 x 0.5


def test_the_refusal_does_not_borrow_a_note_about_a_longer_link_name():
    n = _fuel_cell(_net(import_data=None), data=None)
    n.generators.loc["diesel", ["outage_rate_value", "mttr_hours"]] = float("nan")
    b = dataclasses.replace(sampled_fleet(n), supply_links=("fuel",))
    assert not b.units
    msg = nothing_to_sample(b)
    assert "and no Link supplying an electrical bus is sampled (fuel)" in msg


def test_the_refusal_names_each_supplying_links_own_reason():
    n = _fuel_cell(_net(import_data=None), data=None)
    n.generators.loc["diesel", ["outage_rate_value", "mttr_hours"]] = float("nan")
    msg = nothing_to_sample(sampled_fleet(n))
    assert "grid import taken as never failing: no outage data for grid_import" in msg
    assert "firm Link fuel_cell: not credited (0 MW) — no outage data" in msg
    assert "and no Link supplying an electrical bus is sampled (" in msg


def test_freeze_fixed_plan_refuses_with_the_shared_message_and_reads_bad_rates():
    import threading

    from services.adequacy.eh_stages import freeze_fixed_plan

    class _Cfg:
        voll = 1000.0

    n = _net()
    n.remove("Link", "grid_import")
    n.generators.loc["diesel", ["outage_rate_value", "mttr_hours"]] = float("nan")
    snap = freeze_fixed_plan(n, _Cfg(), threading.Lock())
    assert snap.mc_error == nothing_to_sample(snapshot_inputs(n))
    bad = _fuel_cell(_net(), data=(2.0, 24.0))
    snap = freeze_fixed_plan(bad, _Cfg(), threading.Lock())
    assert snap.mc_error.startswith(
        "MC snapshot refused: outage rate outside [0, 1) on firm Link(s)"
    )


def test_freeze_fixed_plan_samples_the_same_firm_backup():
    import threading

    from services.adequacy.eh_stages import freeze_fixed_plan

    class _Cfg:
        voll = 1000.0

    n = _fuel_cell(_net())
    n.remove("Link", "grid_import")
    snap = freeze_fixed_plan(n, _Cfg(), threading.Lock())
    assert [u.name for u in snap.mc_inputs.units] == _names(sampled_fleet(n))
    assert math.isfinite(snap.mc_inputs.nyears)


# ── The routes: each site refuses on the fleet it samples (GK A (20)) ─────


def _h2_hub():
    from project_templates import eh_templates as T

    return T.BUILDERS["eh_h2_hub"]()


def _install(client, install_network, n):
    from project_templates import eh_templates as T

    install_network(n)
    body = {
        k: v
        for k, v in {
            **T.SOLVER_CONFIG,
            **T.SOLVER_CONFIG_EXTRA.get("eh_h2_hub", {}),
        }.items()
        if k in ("solver_name", "voll", "solve_strategy")
    }
    body.setdefault("voll", 3000.0)
    assert client.put("/api/simulation/solver_config", json=body).status_code == 200


def test_the_mc_study_samples_the_h2_hub_on_the_loops_fleet(client, install_network):
    """Follow-up 03: mc_loop samples `sampled_fleet` too, so the H2 hub's
    import Link is a unit and the study no longer refuses it."""
    _install(client, install_network, _h2_hub())
    r = client.post("/api/results/mc", json={"draws": 50})
    assert r.status_code == 200, r.text
    import time

    deadline = time.time() + 300.0
    while client.get("/api/results/mc").json().get("status") == "running":
        assert time.time() < deadline
        time.sleep(0.05)
    assert client.get("/api/results/mc").json()["status"] == "done"


@pytest.mark.parametrize(
    "url", ["/api/results/coupling_loop", "/api/results/margin_loop"]
)
def test_a_bad_import_rate_is_a_typed_refusal_at_both_loops(
    client, install_network, url
):
    n = _h2_hub()
    n.links.at["grid_import", "outage_rate_value"] = 1.5
    _install(client, install_network, n)
    r = client.post(url, json={"max_solves": 2, "target_lole_h": 2.0})
    assert r.status_code == 422, r.text
    assert "outage rate outside [0, 1) on import Link(s): grid_import" in str(
        r.json()["detail"]
    )


# ── GK A (21) review of #1341: F1–F6 ──────────────────────────────────────


def _with_h2_port(*, fuel=True, eff2=-1.0):
    n = _net()
    n.add("Bus", "h2", carrier="H2")
    if fuel:
        n.add("Generator", "h2_supply", bus="h2", p_nom=1000.0)
    return _fuel_cell(n, bus2="h2", efficiency2=eff2)


def test_a_fuel_cell_drawing_on_a_store_through_a_second_port_is_not_credited():
    """F1: bus0 has an unlimited fuel, bus2 (efficiency2 = -1) has only a
    1 MWh Store. The store bounds the output, so no credit."""
    n = _with_h2_port(fuel=False)
    n.add("Store", "tank", bus="h2", e_nom=1.0)
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — "
        "bus2 h2 carries a Store (energy-limited): tank; "
        "bus2 h2 has no fuel Generator without an energy cap (e_sum_max)"
    ) in b.fleet_notes


@pytest.mark.parametrize(
    "exclusion, words",
    [
        ("storage_unit", "bus2 h2 carries a StorageUnit (energy-limited): su"),
        ("load", "bus2 h2 carries a Load: h2_use"),
        ("feeder", "bus2 h2 is fed by another Link: ely"),
        ("sharer", "bus2 h2 is shared with another Link: burner"),
        (
            "capped_fuel",
            "bus2 h2 has no fuel Generator without an energy cap (e_sum_max)",
        ),
    ],
)
def test_each_exclusion_applies_to_a_second_input_port(exclusion, words):
    n = _with_h2_port()
    if exclusion == "storage_unit":
        n.add("StorageUnit", "su", bus="h2", p_nom=10.0, max_hours=1.0)
    elif exclusion == "load":
        n.add("Load", "h2_use", bus="h2", p_set=1.0)
    elif exclusion == "feeder":
        n.add("Link", "ely", bus0="hub", bus1="h2", p_nom=5.0)
    elif exclusion == "sharer":
        n.add("Bus", "heat", carrier="heat")
        n.add("Link", "burner", bus0="h2", bus1="heat", p_nom=5.0)
    elif exclusion == "capped_fuel":
        n.generators.at["h2_supply", "e_sum_max"] = 100.0
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    [note] = [s for s in b.fleet_notes if "fuel_cell" in s]
    assert note == f"firm Link fuel_cell: not credited (0 MW) — {words}"


def test_a_second_input_port_with_its_own_fuel_bounds_the_credit():
    """F1: both ports fuelled. bus2 takes 2 per MW sent and has 30 MW of
    fuel, so 15 MW is sent and 7.5 MW delivered (not 40 x 0.5)."""
    n = _with_h2_port(eff2=-2.0)
    n.generators.at["h2_supply", "p_nom"] = 30.0
    b = sampled_fleet(n)
    assert _names(b)[-1] == "link:fuel_cell"
    assert b.units[-1].capacity_mw == pytest.approx(7.5)
    assert not b.fleet_notes


def test_a_second_port_that_delivers_is_not_an_input_port():
    """F1: efficiency2 > 0 is an output (waste heat), so a Store there does
    not withhold the credit."""
    n = _net()
    n.add("Bus", "heat", carrier="heat")
    n.add("Store", "heat_tank", bus="heat", e_nom=1.0)
    n = _fuel_cell(n, bus2="heat", efficiency2=0.3)
    b = sampled_fleet(n)
    assert b.units[-1].name == "link:fuel_cell"
    assert b.units[-1].capacity_mw == pytest.approx(20.0)


def test_an_input_port_on_an_electrical_bus_withholds_the_credit():
    n = _net()
    n = _fuel_cell(n, bus2="hub", efficiency2=-0.1)
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — "
        "bus2 hub is an electrical bus the Link draws from"
    ) in b.fleet_notes


def test_delivered_capacity_is_never_negative():
    """F2: a negative efficiency in some hours is no delivery then; the unit
    being up must not add shortfall."""
    n = _fuel_cell(_net())
    eff = pd.Series(0.5, index=n.snapshots)
    eff.iloc[:4] = -0.5
    n.links_t.efficiency["fuel_cell"] = eff
    b = sampled_fleet(n)
    unit = b.units[-1]
    assert unit.name == "link:fuel_cell" and unit.capacity_mw == pytest.approx(20.0)
    assert unit.capacity_series.min() == 0.0
    assert list(unit.capacity_series[:5]) == [0.0, 0.0, 0.0, 0.0, 20.0]


@pytest.mark.parametrize("eff", [0.0, -0.5])
def test_a_link_that_never_delivers_is_not_a_firm_candidate(eff):
    """F2: efficiency <= 0 in every hour is a consumer on bus1."""
    n = _fuel_cell(_net(), eff=eff)
    b = sampled_fleet(n, keep_zero_capacity=True)
    assert "link:fuel_cell" not in _names(b)
    assert b.supply_links == ("grid_import",)
    assert not any("fuel_cell" in s for s in b.fleet_notes)


@pytest.mark.parametrize(
    "kind, attr, sense, capped",
    [
        ("operational_limit", "gas", "<=", True),
        ("operational_limit", "gas", "==", True),
        ("operational_limit", "gas", ">=", False),
        ("operational_limit", "coal", "<=", False),
        ("primary_energy", "co2_emissions", "<=", True),
        ("primary_energy", "other_emissions", "<=", False),
        ("transmission_volume_expansion_limit", "gas", "<=", False),
    ],
)
def test_a_global_constraint_on_the_fuel_carrier_withholds_the_credit(
    kind, attr, sense, capped
):
    """F3: an energy cap on the fuel carrier is an energy limit like
    `e_sum_max`; a floor, another carrier or another type is not."""
    n = _fuel_cell(_net())
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.carriers["other_emissions"] = 0.0
    n.generators.at["gas_supply", "carrier"] = "gas"
    n.add(
        "GlobalConstraint",
        "cap",
        type=kind,
        carrier_attribute=attr,
        sense=sense,
        constant=100.0,
    )
    b = sampled_fleet(n)
    assert ("link:fuel_cell" in _names(b)) is (not capped)
    notes = [s for s in b.fleet_notes if "fuel_cell" in s]
    if capped:
        assert notes == [
            "firm Link fuel_cell: not credited (0 MW) — bus0 gas fuel Generator "
            "gas_supply (carrier gas) is under an energy cap (GlobalConstraint cap)"
        ]
    else:
        assert not notes


def test_a_fuel_generator_with_its_own_outage_data_withholds_the_credit():
    """F3: only the Link's outage is sampled, so a fuel supply that fails
    half the time cannot be credited as always there."""
    n = _fuel_cell(_net())
    _outage(n.generators, "gas_supply", 0.5, 24.0)
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert (
        "firm Link fuel_cell: not credited (0 MW) — bus0 gas fuel Generator "
        "gas_supply has its own outage data, which the Link's outage does not carry"
    ) in b.fleet_notes


def test_a_fuel_generator_on_an_assumed_range_withholds_the_credit_too():
    n = _fuel_cell(_net())
    n.generators["outage_range"] = ""
    n.generators.loc["gas_supply", "outage_range"] = "own"
    for col, v in (
        ("failures_per_year_good", 1.0),
        ("repair_hours_good", 5.0),
        ("failures_per_year_bad", 4.0),
        ("repair_hours_bad", 9.0),
    ):
        n.generators.loc["gas_supply", col] = v
    b = sampled_fleet(n)
    assert "link:fuel_cell" not in _names(b)
    assert any("gas_supply has its own outage data" in s for s in b.fleet_notes)


def test_a_carrier_default_on_the_fuel_generator_is_not_outage_data():
    """F3: a plant-class carrier default says nothing about a fuel supply."""
    n = _fuel_cell(_net())
    n.add("Carrier", "gas")
    n.generators.at["gas_supply", "carrier"] = "gas"
    b = sampled_fleet(n)
    assert b.units[-1].name == "link:fuel_cell"
    assert b.units[-1].capacity_mw == pytest.approx(20.0)


def _two_imports():
    """Two import Links in reverse name order in the network, and two
    credited firm Links on separate fuel buses, also in reverse order."""
    n = _net()
    n.remove("Link", "grid_import")
    for lk, data in (("z_imp", (0.01, 12.0)), ("a_imp", (0.02, 6.0))):
        n.add("Link", lk, bus0="grid", bus1="hub", p_nom=20.0, efficiency=1.0)
        n.links.at[lk, "eh_role"] = "grid_import"
        _outage(n.links, lk, *data)
    for lk, bus in (("z_cell", "gas_z"), ("a_cell", "gas_a")):
        n.add("Bus", bus, carrier="gas")
        n.add("Generator", f"{bus}_supply", bus=bus, p_nom=1000.0)
        n.add("Link", lk, bus0=bus, bus1="hub", p_nom=10.0, efficiency=0.5)
        n.links.at[lk, "eh_role"] = "fuel_cell"
        _outage(n.links, lk, 0.03, 24.0)
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    return n


def test_import_and_firm_links_are_each_in_sorted_name_order():
    """F5 (AL-4): generators, then import Links, then firm Links, each
    sorted, whatever the order in the network."""
    n = _two_imports()
    assert list(n.links.index) == ["z_imp", "a_imp", "z_cell", "a_cell"]
    b = sampled_fleet(n)
    assert _names(b) == [
        "diesel",
        "link:a_imp",
        "link:z_imp",
        "link:a_cell",
        "link:z_cell",
    ]
    assert [u.q for u in b.units[1:]] == [0.02, 0.01, 0.03, 0.03]
    assert b.supply_links == ("a_imp", "z_imp", "a_cell", "z_cell")


def _freeze(n, **kw):
    import threading

    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.eh_stages import freeze_fixed_plan

    class _Cfg:
        voll = 1000.0

    return freeze_fixed_plan(
        n,
        _Cfg(),
        threading.Lock(),
        overlay=ImportOverlaySpec(import_carriers=[]),
        **{"import_model": "sampled_unit", **kw},
    )


def _same_units(a, b):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        fx, fy = dataclasses.asdict(x), dataclasses.asdict(y)
        sx, sy = fx.pop("capacity_series"), fy.pop("capacity_series")
        assert fx == fy
        assert (sx is None) == (sy is None)
        if sx is not None:
            np.testing.assert_array_equal(sx, sy)


def test_freeze_and_the_loops_sample_one_fleet():
    """F4 (Q1): the same network gives `freeze_fixed_plan` and
    `sampled_fleet` the same units in the same order (so the same CRN
    substreams), the same residual and the same notes."""
    n = _two_imports()
    n.add("Link", "c_imp", bus0="grid", bus1="hub", p_nom=5.0, efficiency=1.0)
    n.links.at["c_imp", "eh_role"] = "grid_import"  # no outage data: firm block
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "tank", bus="h2", e_nom=1.0)
    n.add("Link", "h2_cell", bus0="h2", bus1="hub", p_nom=10.0, efficiency=0.5)
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    _outage(n.links, "h2_cell", 0.03, 24.0)
    loops = sampled_fleet(n)
    snap = _freeze(n)
    assert snap.mc_error is None
    frozen = snap.mc_inputs
    assert (
        _names(frozen)
        == _names(loops)
        == [
            "diesel",
            "link:a_imp",
            "link:z_imp",
            "link:a_cell",
            "link:z_cell",
        ]
    )
    _same_units(frozen.units, loops.units)
    np.testing.assert_array_equal(frozen.residual, loops.residual)
    assert frozen.fleet_notes == loops.fleet_notes
    assert frozen.supply_links == loops.supply_links
    assert [s.split(":")[0] for s in loops.fleet_notes] == [
        "grid import taken as never failing",
        "firm Link h2_cell",
    ]


def test_freeze_carries_the_note_about_links_that_do_not_separate_the_sides():
    """F4 (AL-6): the shared assembly, so freeze no longer drops the note."""
    n = _net()
    n.add("Line", "bypass", bus0="grid", bus1="hub", x=0.1, s_nom=10.0)
    loops = sampled_fleet(n)
    frozen = _freeze(n).mc_inputs
    assert loops.fleet_notes and frozen.fleet_notes == loops.fleet_notes
    assert _names(frozen) == _names(loops)


def test_freeze_refuses_an_import_rate_outside_the_unit_interval():
    """F6 (AL-6)."""
    snap = _freeze(_net(import_data=(1.5, 12.0)))
    assert snap.mc_error.startswith(
        "MC snapshot refused: outage rate outside [0, 1) on import Link(s): "
        "grid_import (rate 1.5)"
    )
    assert snap.copt_error == snap.mc_error and snap.mc_inputs is None


@pytest.mark.parametrize(
    "url", ["/api/results/coupling_loop", "/api/results/margin_loop"]
)
def test_a_bad_firm_rate_is_a_typed_refusal_at_both_loops(client, install_network, url):
    """F6 (AL-6): the firm-backup role refuses like the import role."""
    n = _h2_hub()
    n.add("Bus", "backup_gas", carrier="gas")
    n.add("Generator", "backup_gas_supply", bus="backup_gas", p_nom=1000.0)
    # An availability profile, so the margin's coverage check prices it.
    n.generators_t.p_max_pu["backup_gas_supply"] = 0.99
    n.add("Link", "backup", bus0="backup_gas", bus1="hub", p_nom=10.0, efficiency=0.5)
    n.links.at["backup", "eh_role"] = "fuel_cell"
    _outage(n.links, "backup", 1.5, 24.0)
    _install(client, install_network, n)
    r = client.post(url, json={"max_solves": 2, "target_lole_h": 2.0})
    assert r.status_code == 422, r.text
    assert "outage rate outside [0, 1) on firm Link(s): backup (rate 1.5)" in str(
        r.json()["detail"]
    )


def test_the_firm_block_comparison_says_why_its_import_never_fails():
    """F4: with Link sampling switched off, the note names that, not a
    missing MTTR the Link does not lack."""
    frozen = _freeze(_net(), import_model="firm_block").mc_inputs
    assert _names(frozen) == ["diesel"]
    assert frozen.fleet_notes == (
        "grid import taken as never failing: Link sampling disabled "
        "(firm-block comparison) for grid_import",
    )
    with pytest.raises(
        OutageRateError,
        match="The import link “grid_import” has an outage rate but no repair time",
    ):
        sampled_fleet(_net(import_data=(0.01, float("inf"))))


def test_two_input_ports_on_one_bus_share_that_buses_fuel():
    """GK A (21) D1: bus0 = bus2 = gas with 30 MW of fuel. The Link takes
    1 + 1 per MW sent, so 15 MW is sent and 7.5 MW delivered, not 15."""
    n = _fuel_cell(_net(), bus2="gas", efficiency2=-1.0)
    n.generators.at["gas_supply", "p_nom"] = 30.0
    b = sampled_fleet(n)
    assert b.units[-1].name == "link:fuel_cell"
    assert b.units[-1].capacity_mw == pytest.approx(7.5)
    assert not b.fleet_notes


def test_two_further_ports_on_one_bus_share_that_buses_fuel():
    """D1: bus2 = bus3 = h2 at 1 and 2 per MW sent, 30 MW of h2: 10 MW is
    sent and 5 MW delivered (bus0's 1000 MW of gas does not bind)."""
    n = _net()
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2_supply", bus="h2", p_nom=30.0)
    n = _fuel_cell(n, bus2="h2", efficiency2=-1.0, bus3="h2", efficiency3=-2.0)
    b = sampled_fleet(n)
    assert b.units[-1].name == "link:fuel_cell"
    assert b.units[-1].capacity_mw == pytest.approx(5.0)
    assert not b.fleet_notes


def test_a_store_on_a_bus_two_ports_draw_from_is_named_once():
    n = _net()
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2_supply", bus="h2", p_nom=30.0)
    n.add("Store", "tank", bus="h2", e_nom=1.0)
    n = _fuel_cell(n, bus2="h2", efficiency2=-1.0, bus3="h2", efficiency3=-2.0)
    [note] = sampled_fleet(n).fleet_notes
    assert note == (
        "firm Link fuel_cell: not credited (0 MW) — "
        "bus2 h2 carries a Store (energy-limited): tank"
    )
