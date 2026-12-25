"""DC study chain 20: the firm-power rule and the availability target as planning rows, and the per-asset cost
split (``services/solver/firm_power.py``).

The rule, per active period P: the dispatchable on-site fleet at nameplate x static p_max_pu, plus each credited
battery at min(p_max_pu, max_hours x efficiency_dispatch / D), covers the period's peak after the k largest
active units trip. Generic engineering only (SAGC-1): no client figures; every MW here is a made-up test value.
"""

from __future__ import annotations

import types

import pandas as pd
import pypsa
import pytest

from services.solver import adequacy as A
from tests.test_margin_batteries import stated


# ── the shared fixture: one of each member kind the walk classifies ───────────────────────────────────


def _fixture() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    for c in ("AC", "gas", "solar", "battery", "mystery", "ups_x"):
        n.add("Carrier", c)
    n.add("Bus", "site", carrier="AC")
    n.add("Bus", "grid", carrier="AC")
    n.add(
        "Load",
        "it",
        bus="site",
        p_set=pd.Series([30.0, 40.0, 50.0, 45.0], index=n.snapshots),
    )
    # Behind the point of connection: reaches the site only through the grid_import Link.
    n.add(
        "Generator",
        "grid_supply",
        bus="grid",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=80.0,
    )
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=60.0)
    n.links["eh_role"] = ""
    n.links.loc["grid_import", "eh_role"] = "grid_import"
    # On site: a fixed modular fleet (2 x 10 MW), an extendable CCGT module, an extendable fuel cell with its
    # own outage rate, a profiled PV unit, and a unit with no outage data and no profile.
    n.add(
        "Generator",
        "genset_fleet",
        bus="site",
        carrier="gas",
        p_nom=20.0,
        p_nom_mod=10.0,
        marginal_cost=120.0,
    )
    n.add(
        "Generator",
        "ccgt_new",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=60.0,
        p_nom_mod=20.0,
        capital_cost=90_000.0,
        marginal_cost=60.0,
    )
    n.add(
        "Generator",
        "fuel_cell_new",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=30.0,
        capital_cost=150_000.0,
        marginal_cost=70.0,
        p_max_pu=0.9,
    )
    n.generators["outage_rate_value"] = float("nan")
    n.generators.loc["fuel_cell_new", "outage_rate_value"] = 0.03
    n.add(
        "Generator",
        "pv",
        bus="site",
        carrier="solar",
        p_nom=15.0,
        p_max_pu=pd.Series([0.0, 0.4, 0.8, 0.2], index=n.snapshots),
    )
    n.add(
        "Generator",
        "mystery_unit",
        bus="site",
        carrier="mystery",
        p_nom=5.0,
        marginal_cost=10.0,
    )
    # Storage: a credited battery (role both), a load-side smoothing battery, and one with no outage data.
    n.add(
        "StorageUnit",
        "bess_new",
        bus="site",
        carrier="battery",
        p_nom_extendable=True,
        p_nom_max=30.0,
        max_hours=4.0,
        efficiency_dispatch=0.95,
        capital_cost=40_000.0,
    )
    n.add(
        "StorageUnit",
        "bess_smoothing",
        bus="site",
        carrier="battery",
        p_nom=5.0,
        max_hours=1.0,
    )
    n.add(
        "StorageUnit",
        "ups_store",
        bus="site",
        carrier="ups_x",
        p_nom=8.0,
        max_hours=0.25,
    )
    n.storage_units["eh_bess_role"] = ""
    n.storage_units.loc["bess_new", "eh_bess_role"] = "both"
    n.storage_units.loc["bess_smoothing", "eh_bess_role"] = "load_side"
    return n


def _plain(v):
    if isinstance(v, pd.Series):
        return [round(float(x), 12) for x in v]
    return round(v, 12) if isinstance(v, float) else v


def _prm_pin(facts: dict) -> dict:
    """The reserve-margin facts as plain data: the per-period LP coefficients and every stash number."""
    return {
        "terms": {
            P: [(m["name"], round(float(d), 12)) for m, d in rows]
            for P, rows in facts["terms"].items()
        },
        "unpriceable": list(facts["unpriceable"]),
        "carrier_default": list(facts["carrier_default"]),
        "import_group_extendable": facts["import_group_extendable"],
        "import_link_extendable": facts["import_link_extendable"],
        "periods": {
            P: {
                k: _plain(v)
                for k, v in per.items()
                if k
                not in ("flow", "largest", "deciding", "import_averaged", "too_slow")
            }  # test_margin_branch_limits.py holds those
            for P, per in facts["stash"]["periods"].items()
        },
        "assets": [
            {k: _plain(v) for k, v in a.items() if k != "profile"}
            for a in facts["stash"]["assets"]
        ],
        "horizon_wide": facts["stash"]["horizon_wide"],
    }


# Taken from master before the shared walk was extracted (GK A (60) F1, GK A (57) 1).
PRM_PIN = {
    "terms": {
        "ALL": [("ccgt_new", 0.95), ("fuel_cell_new", 0.873), ("bess_new", 0.98)]
    },
    "unpriceable": ["mystery_unit", "ups_store"],
    "carrier_default": ["grid_supply", "genset_fleet", "ccgt_new", "bess_new"],
    "import_group_extendable": [],
    "import_link_extendable": [],
    "periods": {
        "ALL": {
            "peak_mw": 50.0,
            "peak_snapshots": ["2030-01-01 02:00:00"],
            "n_peak_hours": 1,
            "required_mw": 57.5,
            "firm_fixed_mw": 88.0,
            "max_achievable_mw": 200.59,
            "demand_mw": [30.0, 40.0, 50.0, 45.0],
            "peak_hours_override": None,
        }
    },
    "assets": [
        {
            "name": "grid_supply",
            "period": "ALL",
            "kind": "generator",
            "capacity_mw": 100.0,
            "derate": 0.95,
            "q": 0.05,
            "basis": "EFORd",
            "source": "carrier_default",
            "extendable": False,
            "energy_limited": False,
            "profile_kind": "none",
            "nettable": False,
            "peak_hours_reached": 1,
            "credit_mw": 57.0,
        },
        {
            "name": "genset_fleet",
            "period": "ALL",
            "kind": "generator",
            "capacity_mw": 20.0,
            "derate": 0.95,
            "q": 0.05,
            "basis": "EFORd",
            "source": "carrier_default",
            "extendable": False,
            "energy_limited": False,
            "profile_kind": "none",
            "nettable": False,
            "peak_hours_reached": 1,
            "credit_mw": 19.0,
        },
        {
            "name": "ccgt_new",
            "period": "ALL",
            "kind": "generator",
            "capacity_mw": None,
            "derate": 0.95,
            "q": 0.05,
            "basis": "EFORd",
            "source": "carrier_default",
            "extendable": True,
            "energy_limited": False,
            "profile_kind": "none",
            "nettable": False,
            "peak_hours_reached": 1,
        },
        {
            "name": "fuel_cell_new",
            "period": "ALL",
            "kind": "generator",
            "capacity_mw": None,
            "derate": 0.873,
            "q": 0.03,
            "basis": "FOR",
            "source": "asset",
            "extendable": True,
            "energy_limited": False,
            "profile_kind": "none",
            "nettable": False,
            "peak_hours_reached": 1,
        },
        {
            "name": "pv",
            "period": "ALL",
            "kind": "generator",
            "capacity_mw": 15.0,
            "derate": 0.8,
            "q": 0.0,
            "basis": "",
            "source": "missing",
            "extendable": False,
            "energy_limited": False,
            "profile_kind": "varying",
            "nettable": True,
            "peak_hours_reached": 1,
            "credit_mw": 12.0,
        },
        {
            "name": "bess_new",
            "period": "ALL",
            "kind": "storage",
            "capacity_mw": None,
            "derate": 0.98,
            "q": 0.02,
            "basis": "FOR",
            "source": "carrier_default",
            "extendable": True,
            "energy_limited": False,
            "profile_kind": "none",
            "nettable": False,
            "peak_hours_reached": 1,
        },
    ],
    "horizon_wide": True,
}


def test_the_reserve_margin_coefficients_are_pinned_across_the_shared_walk():
    cfg = types.SimpleNamespace(reserve_margin=0.15, prm_storage_duration_h=4.0)
    assert _prm_pin(A.reserve_margin_facts(stated(_fixture()), cfg)) == PRM_PIN


# ── the firm-power rule ───────────────────────────────────────────────────────────────────────────

from services.solver import firm_power as F  # noqa: E402


def _cfg(**kw):
    base = dict(
        firm_power_k=None,
        firm_power_availability_target=None,
        firm_power_bess_duration_h=None,
        firm_power_unit_mw={},
        reserve_margin=None,
    )
    base.update(kw)
    return types.SimpleNamespace(**base)


def _small(
    peak=(30.0, 50.0), *, ccgt=True, fuel_cell=True, bess=False, gensets=2
) -> pypsa.Network:
    """A site with `gensets` fixed 10 MW gensets, an extendable 20 MW CCGT module, an extendable fuel cell
    (5 MW modules) and optionally a 4 h battery. No grid: firm power is the whole supply."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(peak), freq="h"))
    for c in ("AC", "gas", "battery", "load_shedding"):
        n.add("Carrier", c)
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "it", bus="site", p_set=pd.Series(list(peak), index=n.snapshots))
    for i in range(gensets):
        n.add(
            "Generator",
            f"genset_{i + 1}",
            bus="site",
            carrier="gas",
            p_nom=10.0,
            marginal_cost=100.0,
        )
    if ccgt:
        n.add(
            "Generator",
            "ccgt_new",
            bus="site",
            carrier="gas",
            p_nom_extendable=True,
            p_nom_mod=20.0,
            p_nom_max=40.0,
            capital_cost=50_000.0,
            marginal_cost=40.0,
        )
    if fuel_cell:
        n.add(
            "Generator",
            "fuel_cell_new",
            bus="site",
            carrier="gas",
            p_nom_extendable=True,
            p_nom_max=20.0,
            capital_cost=120_000.0,
            marginal_cost=60.0,
        )
    if bess:
        n.add(
            "StorageUnit",
            "bess_new",
            bus="site",
            carrier="battery",
            p_nom_extendable=True,
            p_nom_max=40.0,
            max_hours=4.0,
            efficiency_dispatch=0.9,
            capital_cost=30_000.0,
        )
    # The involuntary slack tier: keeps any plan feasible, never credited (slack_generator_mask).
    n.add(
        "Generator",
        "shed",
        bus="site",
        carrier="load_shedding",
        p_nom=1_000.0,
        marginal_cost=10_000.0,
    )
    return n


def _solve(n, cfg):
    fn = F._wrap_with_firm_power(n, None, cfg)
    n.optimize(solver_name="highs", extra_functionality=fn)
    F.finish(n)
    return n


def test_off_returns_the_callers_function_and_drops_a_stale_record():
    n = _small()
    n.meta[F.META_KEY] = {"stale": True}

    def mine(n, s):
        return None

    assert F._wrap_with_firm_power(n, mine, _cfg()) is mine
    assert F._wrap_with_firm_power(n, None, _cfg(firm_power_k=0)) is None
    assert F.META_KEY not in n.meta
    assert F.facts(n, _cfg()) is None


@pytest.mark.parametrize(
    "kw, words",
    [
        (dict(firm_power_k=-1), "whole number"),
        (dict(firm_power_k=True), "whole number"),
        (dict(firm_power_k=1.5), "whole number"),
        (dict(firm_power_availability_target=1.0), "(0, 1)"),
        (
            dict(firm_power_availability_target=float("nan")),
            "firm_power_availability_target",
        ),
        (
            dict(firm_power_k=1, firm_power_bess_duration_h=0.0),
            "firm_power_bess_duration_h",
        ),
        (
            dict(firm_power_k=1, firm_power_unit_mw={"ccgt_new": -5}),
            "firm_power_unit_mw[ccgt_new]",
        ),
        (dict(firm_power_k=1, firm_power_unit_mw=[1]), "firm_power_unit_mw"),
    ],
)
def test_a_bad_setting_is_refused_before_any_build(kw, words):
    with pytest.raises(F.FirmPowerRefusal, match=_esc(words)):
        F._wrap_with_firm_power(_small(), None, _cfg(**kw))


def _esc(s):
    import re

    return re.escape(s)


def test_the_largest_unit_trip_is_covered_on_a_hand_case():
    # Peak 50; units: 2 x 10 fixed, CCGT module 20 (can trip), fuel cell needs a rating.
    f = F.facts(
        _small(), _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0})
    )
    per = f["periods"]["ALL"]
    assert per["peak_mw"] == 50.0
    assert per["trip_units"] == [{"name": "ccgt_new", "rating_mw": 20.0}]
    assert per["loss_assumed_mw"] == 20.0
    assert per["required_mw"] == 70.0
    assert per["fixed_credit_mw"] == 20.0
    assert per["terms"] == [
        {"name": "ccgt_new", "var": "Generator-p_nom", "coef": 1.0},
        {"name": "fuel_cell_new", "var": "Generator-p_nom", "coef": 1.0},
    ]
    assert f["not_credited"] == []
    assert [c["name"] for c in f["credited"]] == [
        "genset_1",
        "genset_2",
        "ccgt_new",
        "fuel_cell_new",
    ]


def test_the_ccgt_and_the_fuel_cell_are_built_to_meet_the_rule():
    # Without the rule the 2 x 10 MW gensets and the CCGT carry the peak; with N-1 the fleet must hold
    # 50 + 20 = 70 MW: both gensets (20), both CCGT modules (40) and 10 MW of fuel cell.
    off = _solve(_small(), _cfg())
    assert off.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(
        0.0, abs=1e-6
    )
    n = _solve(
        _small(), _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0})
    )
    assert n.generators.at["ccgt_new", "p_nom_opt"] == pytest.approx(40.0)
    assert n.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(10.0)
    assert "firm_power_ALL" in n.model.constraints
    per = n.meta[F.META_KEY]["periods"]["ALL"]
    assert per["solved_firm_mw"] == pytest.approx(70.0)
    assert per["loss_built_mw"] == pytest.approx(20.0)
    assert per["forced_by_unbuilt_mw"] == pytest.approx(0.0)
    assert per["margin_after_trip_mw"] == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("duration, coef", [(2.0, 1.0), (8.0, 0.45)])
def test_a_battery_is_credited_for_the_duration_it_must_carry(duration, coef):
    # 4 h at D = 2 h: min(p_max_pu, 4 x 0.9 / 2 = 1.8) = 1.0; at D = 8 h: 4 x 0.9 / 8 = 0.45 (0.5 x eta).
    f = F.facts(
        _small(bess=True),
        _cfg(
            firm_power_k=1,
            firm_power_bess_duration_h=duration,
            firm_power_unit_mw={"fuel_cell_new": 5.0},
        ),
    )
    terms = {t["name"]: t["coef"] for t in f["periods"]["ALL"]["terms"]}
    assert terms["bess_new"] == pytest.approx(coef)
    assert f["starts_full"] is True


def test_a_battery_capped_below_one_per_unit_keeps_its_cap():
    n = _small(bess=True)
    n.storage_units.at["bess_new", "p_max_pu"] = 0.8
    f = F.facts(
        n,
        _cfg(
            firm_power_k=1,
            firm_power_bess_duration_h=1.0,
            firm_power_unit_mw={"fuel_cell_new": 5.0},
        ),
    )
    assert {t["name"]: t["coef"] for t in f["periods"]["ALL"]["terms"]}[
        "bess_new"
    ] == pytest.approx(0.8)


def test_a_credited_battery_without_a_duration_is_refused():
    with pytest.raises(
        F.FirmPowerRefusal, match="bess_new.*firm_power_bess_duration_h"
    ):
        F.facts(
            _small(bess=True),
            _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}),
        )


def test_the_not_credited_list_names_each_member_and_its_reason():
    n = _fixture()
    n.add("Store", "h2_tank", bus="site", carrier="battery", e_nom=100.0)
    f = F.facts(
        n,
        _cfg(
            firm_power_k=1,
            firm_power_bess_duration_h=2.0,
            firm_power_unit_mw={"fuel_cell_new": 10.0},
        ),
    )
    assert f["not_credited"] == [
        {"name": "pv", "reason": F.NO_CREDIT["profile"]},
        {"name": "bess_smoothing", "reason": F.NO_CREDIT["load_side"]},
        {"name": "h2_tank", "reason": F.NO_CREDIT["store"]},
        {"name": "grid_supply", "reason": F.NO_CREDIT["behind_import"]},
    ]
    # A unit without outage data needs none for N-k alone (GK A (60) F3): mystery_unit and ups_store count.
    names = [c["name"] for c in f["credited"]]
    assert "mystery_unit" in names and "ups_store" in names
    # grid_supply (100 MW) would be the largest unit to trip if it counted as on site.
    assert f["periods"]["ALL"]["trip_units"] == [
        {"name": "ccgt_new", "rating_mw": 20.0}
    ]


def test_an_extendable_unit_with_no_rating_is_refused_by_name():
    with pytest.raises(
        F.FirmPowerRefusal,
        match="fuel_cell_new: an extendable unit needs a unit rating",
    ):
        F.facts(_small(), _cfg(firm_power_k=1))


def test_a_fixed_fleet_that_is_not_whole_units_trips_its_real_units():
    n = _small(peak=(2.0,), ccgt=False, fuel_cell=False)
    n.generators.at["genset_1", "p_nom_mod"] = 4.0  # 10 MW: 4, 4 and 2
    (got,) = F.facts(n, _cfg(firm_power_k=3))["periods"].values()
    trips = [(u["name"], u["rating_mw"]) for u in got["trip_units"]]
    assert trips == [("genset_2", 10.0), ("genset_1", 4.0), ("genset_1", 4.0)]


def test_more_units_than_a_plant_can_have_are_refused_by_name():
    n = _small(ccgt=False, fuel_cell=False)
    n.generators.at["genset_1", "p_nom_mod"] = 0.001
    with pytest.raises(F.FirmPowerRefusal, match="genset_1.*Check the unit size"):
        F.facts(n, _cfg(firm_power_k=1))


def test_a_fixed_modular_fleet_trips_one_module_at_a_time():
    n = _small(peak=(40.0,), ccgt=False)
    n.generators.at["genset_1", "p_nom"] = 30.0
    n.generators.at["genset_1", "p_nom_mod"] = 10.0
    f = F.facts(n, _cfg(firm_power_k=2, firm_power_unit_mw={"fuel_cell_new": 5.0}))
    assert f["periods"]["ALL"]["trip_units"] == [
        {"name": "genset_1", "rating_mw": 10.0},
        {"name": "genset_1", "rating_mw": 10.0},
    ]


def test_a_period_with_no_credited_unit_is_refused_by_name():
    n = _small(ccgt=False, fuel_cell=False, gensets=0)  # only the slack tier is left
    with pytest.raises(
        F.FirmPowerRefusal, match="period ALL: no on-site unit is credited"
    ):
        F.facts(n, _cfg(firm_power_k=1))


def test_an_unreachable_period_is_refused_not_left_to_an_infeasible_solve():
    with pytest.raises(
        F.FirmPowerRefusal, match="period ALL: firm power needs 100.0 MW"
    ):
        F.facts(
            _small(peak=(80.0,)),
            _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}),
        )


# ── the availability target (the agreed metric) ───────────────────────────────────────────────────


def _target_fleet() -> pypsa.Network:
    """Four fixed 10 MW gensets and a fuel cell of up to four 5 MW modules, every unit q = 0.05: eight
    identical units, so the outage count is binomial(8, 0.05)."""
    n = _small(peak=(15.0,), ccgt=False, gensets=4)
    n.generators["outage_rate_value"] = float("nan")
    n.generators.loc[
        ["genset_1", "genset_2", "genset_3", "genset_4", "fuel_cell_new"],
        "outage_rate_value",
    ] = 0.05
    return n


@pytest.mark.parametrize(
    "target, k, p_exceed, loss, built",
    [
        # P(more than k of 8 out), by hand: k=2 -> 0.00578821792969 <= 0.01; k=3 -> 3.71751367188e-4 > 1e-4,
        # k=4 -> 1.54048828129e-5 <= 1e-4.
        (0.99, 2, 0.00578821792969, 20.0, 0.0),
        (0.9999, 4, 1.54048828129e-05, 40.0, 15.0),
    ],
)
def test_the_target_sets_k_and_raising_it_raises_the_solved_capacity(
    target, k, p_exceed, loss, built
):
    cfg = _cfg(
        firm_power_availability_target=target, firm_power_unit_mw={"fuel_cell_new": 5.0}
    )
    n = _solve(_target_fleet(), cfg)
    rec = n.meta[F.META_KEY]
    per = rec["periods"]["ALL"]
    assert per["k"] == k
    assert per["p_exceed"] == pytest.approx(p_exceed, rel=1e-9)
    assert per["loss_assumed_mw"] == loss
    assert n.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(
        built, abs=1e-6
    )
    from services.study_chain.availability import metric_ref

    assert rec["metric"] == metric_ref() and rec["availability_target"] == target


def test_the_set_k_is_a_floor_under_the_targets_k():
    cfg = _cfg(
        firm_power_k=3,
        firm_power_availability_target=0.99,
        firm_power_unit_mw={"fuel_cell_new": 5.0},
    )
    assert F.facts(_target_fleet(), cfg)["periods"]["ALL"]["k"] == 3


def test_a_unit_without_an_outage_rate_is_refused_when_the_target_is_on():
    n = _target_fleet()
    n.generators.at["genset_2", "carrier"] = "mystery"
    n.add("Carrier", "mystery")
    n.generators.at["genset_2", "outage_rate_value"] = float("nan")
    with pytest.raises(F.FirmPowerRefusal, match="genset_2: no usable outage rate"):
        F.facts(
            n,
            _cfg(
                firm_power_availability_target=0.99,
                firm_power_unit_mw={"fuel_cell_new": 5.0},
            ),
        )
    n.generators.at["genset_2", "outage_rate_value"] = (
        1.0  # always out is no rate either
    )
    with pytest.raises(F.FirmPowerRefusal, match="genset_2: no usable outage rate"):
        F.facts(
            n,
            _cfg(
                firm_power_availability_target=0.99,
                firm_power_unit_mw={"fuel_cell_new": 5.0},
            ),
        )


def test_an_extendable_with_no_largest_fleet_is_refused_when_the_target_is_on():
    n = _target_fleet()
    n.generators.at["fuel_cell_new", "p_nom_max"] = float("inf")
    with pytest.raises(
        F.FirmPowerRefusal, match="fuel_cell_new: an extendable unit with no p_nom_max"
    ):
        F.facts(
            n,
            _cfg(
                firm_power_availability_target=0.99,
                firm_power_unit_mw={"fuel_cell_new": 5.0},
            ),
        )


def test_a_fleet_that_would_all_count_as_out_is_refused():
    from services.adequacy.ram_exchange import FLEET_ALL_OUT

    n = _small(peak=(5.0,), ccgt=False, fuel_cell=False, gensets=1)
    n.generators.at["genset_1", "outage_rate_value"] = 0.5
    with pytest.raises(F.FirmPowerRefusal, match=_esc(FLEET_ALL_OUT)):
        F.facts(n, _cfg(firm_power_availability_target=0.9))


# ── per period (GK A (60) F4) ─────────────────────────────────────────────────────────────────────


def test_a_later_vintage_does_not_trip_in_an_earlier_period():
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]
        )
    )
    n.investment_periods = [2030, 2040]
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "it", bus="site", p_set=20.0)
    for i in range(3):
        n.add(
            "Generator",
            f"genset_{i + 1}",
            bus="site",
            carrier="gas",
            p_nom=10.0,
            build_year=2025,
            lifetime=50,
        )
    n.add(
        "Generator",
        "big_2040",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_mod=30.0,
        p_nom_max=30.0,
        build_year=2040,
        lifetime=30,
    )
    f = F.facts(n, _cfg(firm_power_k=1))
    assert f["periods"]["2030"]["trip_units"] == [
        {"name": "genset_1", "rating_mw": 10.0}
    ]
    assert f["periods"]["2030"]["terms"] == []
    assert f["periods"]["2040"]["trip_units"] == [
        {"name": "big_2040", "rating_mw": 30.0}
    ]
    assert f["periods"]["2040"]["loss_assumed_mw"] == 30.0


# ── the disclosure of the constant loss (GK A (60) F5) ────────────────────────────────────────────


def test_an_unbuilt_large_candidate_is_disclosed_with_the_mw_it_forced():
    # Peak 20. The 40 MW candidate is counted as able to trip, so the fleet must hold 20 + 40 = 60 MW:
    # both gensets (20) and both CCGT modules (40). The candidate itself is too dear and stays unbuilt,
    # so the built fleet's largest unit is a 20 MW CCGT module: 40 - 20 = 20 MW was forced by it.
    n = _small(peak=(20.0,), fuel_cell=False)
    n.add(
        "Generator",
        "big_new",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_mod=40.0,
        p_nom_max=40.0,
        capital_cost=1e7,
        marginal_cost=40.0,
    )
    n = _solve(n, _cfg(firm_power_k=1))
    per = n.meta[F.META_KEY]["periods"]["ALL"]
    assert per["loss_assumed_mw"] == 40.0
    assert n.generators.at["big_new", "p_nom_opt"] == pytest.approx(0.0, abs=1e-6)
    assert n.generators.at["ccgt_new", "p_nom_opt"] == pytest.approx(40.0)
    assert per["solved_firm_mw"] == pytest.approx(60.0)
    assert per["loss_built_mw"] == pytest.approx(20.0)
    assert per["forced_by_unbuilt_mw"] == pytest.approx(20.0)
    assert per["margin_after_trip_mw"] == pytest.approx(20.0)


# ── both firm rows on (GK A (60) F6) ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "margin, k, binding",
    [
        # Gensets 2 x 10 (derate 0.95), fuel cell extendable in 5 MW units (an LP: no modules, so duals exist).
        # margin 1.5: PRM needs 0.95 (20 + FC) >= 50, FC >= 32.6; N-1 needs 20 + FC >= 30, FC >= 10. PRM binds.
        (1.5, 1, "reserve_margin_ALL"),
        # margin 0.01: PRM needs FC >= 1.26; N-2 needs 20 + FC >= 40, FC >= 20. Firm power binds.
        (0.01, 2, "firm_power_ALL"),
    ],
)
def test_the_reserve_margin_and_the_firm_power_rows_bind_independently(
    margin, k, binding
):
    from services.solver.adequacy import _wrap_with_reserve_margin

    n = _small(peak=(20.0,), ccgt=False)
    n.generators.at["fuel_cell_new", "p_nom_max"] = 60.0
    cfg = _cfg(
        firm_power_k=k,
        firm_power_unit_mw={"fuel_cell_new": 5.0},
        reserve_margin=margin,
        prm_storage_duration_h=4.0,
    )
    fn = F._wrap_with_firm_power(n, _wrap_with_reserve_margin(n, None, cfg), cfg)
    n.optimize(solver_name="highs", extra_functionality=fn)
    cons = n.model.constraints
    assert "reserve_margin_ALL" in cons and "firm_power_ALL" in cons
    assert F.META_KEY in n.meta and n._reserve_margin_targets["margin"] == margin
    duals = {
        c: abs(float(cons[c].dual.values))
        for c in ("reserve_margin_ALL", "firm_power_ALL")
    }
    other = next(c for c in duals if c != binding)
    assert duals[binding] > 1e-6 and duals[other] == pytest.approx(0.0, abs=1e-9)


# ── strategy ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "strategy, refused", [("full", False), ("rolling", True), ("myopic", True)]
)
def test_a_windowed_strategy_is_refused(strategy, refused):
    from services.validation_service import _check_firm_power

    issues = _check_firm_power(_cfg(firm_power_k=1, solve_strategy=strategy))
    assert [i.code for i in issues] == (
        ["firm_power_unsupported_strategy"] if refused else []
    )
    assert _check_firm_power(_cfg(solve_strategy=strategy)) == []


def _run(n, cfg):
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    PyPSAService.set_network(n)
    status, cond = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), cond
    return n


# ── the per-asset cost split (GK A (60) F8) ───────────────────────────────────────────────────────


def test_the_cost_split_closes_on_the_objective_with_a_hand_residual():
    from services.solver_service import SolverConfig

    n = _small(fuel_cell=True)
    n.generators.at["fuel_cell_new", "p_nom_mod"] = 0.0
    # A starting capacity on an extendable: PyPSA leaves its cost out of n.objective (objective_constant).
    n.generators.at["fuel_cell_new", "p_nom"] = 5.0
    n.generators.at["fuel_cell_new", "p_nom_min"] = 5.0
    cfg = SolverConfig(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0})
    # Through the app's solve: the split reads the LP's own cost basis (periodized_capital_costs), which
    # scales each fixed cost to the modelled horizon, here 2 h of 8760.
    n = _run(n, cfg)
    split = F.cost_split(n, cfg)
    rows = {r["name"]: r for r in split["rows"]}
    horizon = 2.0 / 8760.0
    # Hand residual: -(120 000 EUR/MW x the horizon share x the fuel cell's 5 MW starting capacity).
    assert split["residual"]["objective_constant"] == pytest.approx(
        -120_000.0 * horizon * 5.0, rel=1e-9
    )
    # The rows alone, with PyPSA's own objective_constant, close on the objective (GK A (60) A3); the
    # unexplained rest was measured at 6.5e-13 EUR on this fixture; pinned at 1e-6 EUR for headroom.
    rows_total = sum(r["total_eur"] for r in split["rows"])
    assert rows_total - n.objective_constant == pytest.approx(n.objective, rel=1e-9)
    assert abs(split["residual"]["unexplained"]) <= 1e-6
    # CCGT and fuel cell share the gas carrier and stay apart.
    assert rows["ccgt_new"]["carrier"] == rows["fuel_cell_new"]["carrier"] == "gas"
    assert rows["ccgt_new"]["capex_eur"] == pytest.approx(
        50_000.0 * horizon * n.generators.at["ccgt_new", "p_nom_opt"], rel=1e-9
    )
    assert rows["fuel_cell_new"]["capex_eur"] == pytest.approx(
        120_000.0 * horizon * n.generators.at["fuel_cell_new", "p_nom_opt"], rel=1e-9
    )
    for r in split["rows"]:
        assert r["total_eur"] == pytest.approx(r["capex_eur"] + r["opex_eur"])
    # A fixed asset's fixed cost is outside the objective and outside total_eur.
    assert rows["genset_1"]["capex_eur"] == 0.0
    gas = split["by_carrier"]["gas"]
    assert gas["total_eur"] == pytest.approx(
        sum(r["total_eur"] for r in split["rows"] if r["carrier"] == "gas")
    )


def test_the_cost_split_refuses_an_unsolved_or_multi_period_network():
    from services.solver_service import SolverConfig

    with pytest.raises(F.FirmPowerRefusal, match="needs a solved network"):
        F.cost_split(_small(), SolverConfig())
    n = _small()
    n.set_snapshots(pd.MultiIndex.from_product([[2030], n.snapshots]))
    with pytest.raises(F.FirmPowerRefusal, match="single-period"):
        F.cost_split(n, SolverConfig())


def test_an_extendable_cap_that_is_not_whole_units_has_a_smaller_last_one():
    n = _small(peak=(30.0,))
    n.generators.at["ccgt_new", "p_nom_max"] = 50.0  # 20, 20 and 10
    unit = {"fuel_cell_new": 5.0}
    (got,) = F.facts(n, _cfg(firm_power_k=3, firm_power_unit_mw=unit))[
        "periods"
    ].values()
    assert [u["rating_mw"] for u in got["trip_units"]] == [20.0, 20.0, 10.0]


def test_a_period_whose_only_credited_unit_is_a_battery_has_nothing_to_trip():
    # No generator can trip, so the target asks for k = 0 (never the all-out refusal) and the battery
    # alone must cover the peak for its duration.
    n = _small(peak=(10.0,), ccgt=False, fuel_cell=False, gensets=0, bess=True)
    per = F.facts(
        n, _cfg(firm_power_availability_target=0.999, firm_power_bess_duration_h=2.0)
    )["periods"]["ALL"]
    assert (per["k"], per["p_exceed"], per["loss_assumed_mw"], per["required_mw"]) == (
        0,
        0.0,
        0.0,
        10.0,
    )


@pytest.mark.parametrize(
    "field, value",
    [
        ("firm_power_k", -1),
        ("firm_power_availability_target", 1.0),
        ("firm_power_availability_target", 0.0),
        ("firm_power_bess_duration_h", 0.0),
        ("firm_power_unit_mw", {"ccgt_new": 0.0}),
        ("firm_power_unit_mw", {"ccgt_new": float("inf")}),
    ],
)
def test_the_schema_refuses_an_out_of_range_setting(field, value):
    from pydantic import ValidationError

    from models.schemas import SolverConfigSchema

    with pytest.raises(ValidationError):
        SolverConfigSchema(**{field: value})


# ── edges the mutant run found untested (GK A (60) F10) ───────────────────────────────────────────


@pytest.mark.parametrize(
    "kw, words",
    [
        (dict(firm_power_k=1, firm_power_bess_duration_h="2"), "must be a number"),
        (dict(firm_power_k=1, firm_power_bess_duration_h=True), "must be a number"),
        (
            dict(firm_power_k=1, firm_power_bess_duration_h=float("inf")),
            "finite number above 0",
        ),
        (dict(firm_power_availability_target=0.0), "firm_power_availability_target"),
        (dict(firm_power_availability_target=1.5), "firm_power_availability_target"),
    ],
)
def test_a_bad_duration_or_target_is_refused_with_its_name(kw, words):
    with pytest.raises(F.FirmPowerRefusal, match=_esc(words)):
        F.settings(_cfg(**kw))


def test_k_zero_without_a_target_is_off_and_a_null_unit_map_is_empty():
    assert F.settings(_cfg(firm_power_k=0)) is None
    st = F.settings(_cfg(firm_power_k=1, firm_power_unit_mw=None))
    assert st["unit_mw"] == {} and st["k"] == 1


def test_a_network_without_a_loads_frame_is_refused():
    n = types.SimpleNamespace(buses=None, loads=None, snapshots=pd.RangeIndex(1))
    with pytest.raises(F.FirmPowerRefusal, match="needs the network's buses and loads"):
        F.facts(n, _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}))


def test_a_retired_fixed_unit_and_a_fixed_cap_are_not_counted_as_units():
    # genset_2 is at p_nom 0 (no rating, nothing to trip); genset_1 carries a p_nom_max that is not whole
    # 10 MW units, which only an extendable's cap must be.
    # genset_1 is derated to 0.5 per unit, so it gives 5 MW of firm power.
    n = _small(peak=(40.0,))
    n.generators.at["genset_2", "p_nom"] = 0.0
    n.generators.at["genset_1", "p_nom_max"] = 15.0
    n.generators.at["genset_1", "p_max_pu"] = 0.5
    n = _solve(n, _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}))
    per = n.meta[F.META_KEY]["periods"]["ALL"]
    assert per["fixed_credit_mw"] == 5.0
    assert per["trip_units"] == [{"name": "ccgt_new", "rating_mw": 20.0}]
    assert per["solved_firm_mw"] == pytest.approx(60.0)


def test_an_extendable_trips_no_more_units_than_its_cap_holds():
    # N-3 on a CCGT capped at two 20 MW modules: the third trip is a 10 MW genset, not a third module.
    f = F.facts(
        _small(peak=(20.0,)),
        _cfg(firm_power_k=3, firm_power_unit_mw={"fuel_cell_new": 5.0}),
    )
    assert f["periods"]["ALL"]["loss_assumed_mw"] == 50.0


def test_the_reach_counts_a_derated_candidate_at_its_derated_firm_power():
    # Peak 55 + 20 = 75 MW; gensets 20 + CCGT 40 + fuel cell 20 x 0.5 = 70 MW cannot reach it.
    n = _small(peak=(55.0,))
    n.generators.at["fuel_cell_new", "p_max_pu"] = 0.5
    with pytest.raises(F.FirmPowerRefusal, match="tops out at 70.0 MW"):
        F.facts(n, _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}))


def test_a_unit_that_is_never_out_counts_for_the_target():
    n = _target_fleet()
    n.generators.at["genset_1", "outage_rate_value"] = 0.0
    f = F.facts(
        n,
        _cfg(
            firm_power_availability_target=0.99,
            firm_power_unit_mw={"fuel_cell_new": 5.0},
        ),
    )
    assert f["periods"]["ALL"]["k"] >= 1


def test_an_extendable_that_gives_no_firm_power_has_no_term():
    n = _small(peak=(40.0,))
    n.generators.at["fuel_cell_new", "p_max_pu"] = 0.0
    f = F.facts(n, _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}))
    assert [t["name"] for t in f["periods"]["ALL"]["terms"]] == ["ccgt_new"]


def test_a_derated_candidate_is_built_to_its_derated_firm_power():
    # Peak 50, N-1 loses a 20 MW CCGT module: 70 MW. Gensets 20 + CCGT 40 leave 10 MW for a fuel cell
    # rated at 0.5 per unit, so 20 MW of it is built and its solved firm power is 10.
    n = _small()
    n.generators.at["fuel_cell_new", "p_max_pu"] = 0.5
    n = _solve(n, _cfg(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}))
    assert n.generators.at["fuel_cell_new", "p_nom_opt"] == pytest.approx(20.0)
    assert n.meta[F.META_KEY]["periods"]["ALL"]["solved_firm_mw"] == pytest.approx(70.0)


def test_the_cost_split_refuses_a_non_finite_objective():
    n = types.SimpleNamespace(snapshots=pd.RangeIndex(1), objective=float("nan"))
    with pytest.raises(F.FirmPowerRefusal, match="needs a solved network"):
        F.cost_split(n, _cfg())


# ── GK A (60) asks A1, A2, A4, A5, A7 ─────────────────────────────────────────────────────────────


def test_an_unreadable_activity_mask_is_refused_not_read_as_all_active(monkeypatch):
    from services.adequacy import activity

    real = activity.active_mask

    def broken(
        n, comp, period
    ):  # the generators' walk reads its own mask; the storage mask fails
        if comp == "storage_units":
            raise ValueError("no active column")
        return real(n, comp, period)

    monkeypatch.setattr(activity, "active_mask", broken)
    with pytest.raises(
        F.FirmPowerRefusal,
        match="period ALL: the active units in period ALL cannot be read",
    ):
        F.facts(
            _small(bess=True),
            _cfg(
                firm_power_k=1,
                firm_power_bess_duration_h=2.0,
                firm_power_unit_mw={"fuel_cell_new": 5.0},
            ),
        )


def _with_unrated_supply(on_site: bool) -> pypsa.Network:
    """The target fleet plus a 100 MW supply with no outage rate, either behind a grid_import Link or on
    the site bus."""
    n = _target_fleet()
    n.add("Carrier", "mystery")
    n.add("Bus", "grid", carrier="AC")
    n.add(
        "Generator",
        "grid_supply",
        bus="site" if on_site else "grid",
        carrier="mystery",
        p_nom=100.0,
        marginal_cost=80.0,
    )
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=60.0)
    n.links["eh_role"] = "grid_import"
    n.generators.at["grid_supply", "outage_rate_value"] = float("nan")
    # A grid-side candidate with no unit rating: refused on site, ignored behind the import.
    n.add(
        "Generator",
        "grid_new",
        bus="site" if on_site else "grid",
        carrier="mystery",
        p_nom_extendable=True,
        p_nom_max=50.0,
        capital_cost=1e6,
    )
    n.generators.at["grid_new", "outage_rate_value"] = float("nan")
    return n


def test_a_unit_the_rows_never_count_is_not_held_to_the_target_rules():
    cfg = _cfg(
        firm_power_availability_target=0.99, firm_power_unit_mw={"fuel_cell_new": 5.0}
    )
    n = _solve(_with_unrated_supply(on_site=False), cfg)
    rec = n.meta[F.META_KEY]
    assert {"name": "grid_supply", "reason": F.NO_CREDIT["behind_import"]} in rec[
        "not_credited"
    ]
    assert rec["periods"]["ALL"]["k"] == 2
    for gone, refused in (
        ("grid_supply", "grid_new: an extendable unit needs a unit rating"),
        ("grid_new", "grid_supply: no usable outage rate"),
    ):
        on_site = _with_unrated_supply(on_site=True)
        on_site.remove("Generator", gone)
        with pytest.raises(F.FirmPowerRefusal, match=refused):
            F.facts(on_site, cfg)


@pytest.mark.parametrize("bad", [[], "", 0])
def test_a_falsy_unit_map_that_is_not_a_mapping_is_refused(bad):
    with pytest.raises(
        F.FirmPowerRefusal, match="firm_power_unit_mw must map asset names to MW"
    ):
        F.settings(_cfg(firm_power_k=1, firm_power_unit_mw=bad))


def test_the_cost_split_refuses_a_fixed_cost_that_is_not_a_number(monkeypatch):
    from services.solver import periodized_costs

    n = _solve(_small(), _cfg())
    monkeypatch.setattr(
        periodized_costs,
        "periodized_capital_costs",
        lambda n, cfg: {"generators": {"ccgt_new": {"fixed_cost": float("nan")}}},
    )
    with pytest.raises(
        F.FirmPowerRefusal,
        match="Generator ccgt_new: its fixed cost is not a finite number",
    ):
        F.cost_split(n, _cfg())


@pytest.mark.parametrize("strategy", ["rolling", "myopic"])
def test_the_wrapper_refuses_a_windowed_strategy_without_preflight(strategy):
    with pytest.raises(F.FirmPowerRefusal, match=f"the '{strategy}' solve strategy"):
        F._wrap_with_firm_power(
            _small(), None, _cfg(firm_power_k=1, solve_strategy=strategy)
        )


def test_a_refusal_at_the_build_reaches_the_solve_result_as_its_message():
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    n = _small(peak=(80.0,))
    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 5.0}),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status == "error"
    assert (
        cond.startswith("period ALL: firm power needs 100.0 MW")
        and "FirmPowerRefusal" not in cond
    )


# ── the reserve margin's own rules across the shared walk (GK A (60) A6) ──────────────────────────


def _prm(n, **kw):
    from services.solver.adequacy import reserve_margin_facts

    return reserve_margin_facts(n, _cfg(reserve_margin=0.1, **kw))


def _prm_terms(f):
    return {m["name"]: (m["q"], m["avail_static"], c) for m, c in f["terms"]["ALL"]}


def test_the_margin_is_off_without_a_margin_or_a_loads_frame():
    from services.solver.adequacy import reserve_margin_facts

    assert reserve_margin_facts(_fixture(), _cfg()) is None
    bare = types.SimpleNamespace(buses=None, loads=None, snapshots=pd.RangeIndex(1))
    assert reserve_margin_facts(bare, _cfg(reserve_margin=0.1)) is None


@pytest.mark.parametrize("bad", [0.0, -1.0, float("inf"), float("nan")])
def test_a_nonsense_storage_duration_falls_back_to_four_hours(bad):
    n = stated(_fixture())
    n.storage_units.at["bess_new", "max_hours"] = 2.0  # 2 h / 4 h = 0.5
    assert _prm_terms(_prm(n, prm_storage_duration_h=bad))["bess_new"][
        1
    ] == pytest.approx(0.5)


@pytest.mark.parametrize("given, kept", [(None, None), (0, None), (1, 1), (2.7, 2)])
def test_the_peak_hours_override_is_a_whole_number_of_at_least_one(given, kept):
    periods = _prm(_fixture(), prm_peak_hours=given)["stash"]["periods"]
    assert [p["peak_hours_override"] for p in periods.values()] == [kept]


@pytest.mark.parametrize("q, priced", [(0.0, True), (1.0, False), (1.5, False)])
def test_an_outage_rate_outside_zero_to_one_is_unpriceable(q, priced):
    n = stated(_fixture())
    n.generators.at["ccgt_new", "outage_rate_value"] = q
    n.storage_units["outage_rate_value"] = float("nan")
    n.storage_units.at["bess_new", "outage_rate_value"] = q
    f = _prm(n)
    for name in ("ccgt_new", "bess_new"):
        assert (name in _prm_terms(f)) is priced and (
            name in f["unpriceable"]
        ) is not priced


def test_the_walk_reads_a_storage_module_and_leaves_no_basis_blank_as_none():
    from services.solver.adequacy import firm_walk

    n = _fixture()
    n.storage_units.at["bess_new", "p_nom_mod"] = 5.0
    rows = {r["name"]: r for r in firm_walk(n, {"site", "grid"})}
    assert rows["bess_new"]["p_nom_mod"] == 5.0
    assert rows["pv"]["basis"] == "" and rows["ups_store"]["basis"] == ""


def test_the_margins_mask_on_a_known_component_without_a_frame_is_empty(monkeypatch):
    """The one absorbed case, checked up front: a known PyPSA component the network has no frame for
    has no assets, so its mask is empty and the engine's mask is never asked."""
    from services.adequacy import activity

    calls: list = []
    monkeypatch.setattr(
        activity, "active_mask", lambda n, comp, period: calls.append(comp)
    )
    out = A.active_mask(types.SimpleNamespace(), "storage_units", "ALL")
    assert out.empty and out.dtype == bool
    assert calls == []


@pytest.mark.parametrize("comp", ["no_such_frame", "generator", "storage_unit"])
def test_the_margins_mask_refuses_a_name_pypsa_does_not_know(comp):
    """B3: a misspelt or unknown component name is refused by name, never read as empty."""
    with pytest.raises(
        A.ReserveMarginError,
        match=rf"reserve margin: {comp} is not a PyPSA component.*period ALL",
    ):
        A.active_mask(_fixture(), comp, "ALL")


def test_the_margins_mask_on_a_present_frame_is_the_engines(monkeypatch):
    from services.adequacy import activity

    n = _fixture()
    want = pd.Series(False, index=n.generators.index, dtype=bool)
    monkeypatch.setattr(activity, "active_mask", lambda n_, comp, P: want)
    assert A.active_mask(n, "generators", "ALL") is want


@pytest.mark.parametrize("exc_type", [RuntimeError, AttributeError])
def test_the_margins_mask_lets_an_unexpected_error_propagate(monkeypatch, exc_type):
    """Only what the engine and PyPSA raise for bad input is refused by name; any other exception is
    a bug and surfaces by its own type, never as an all-True mask (GK A (60) A1). AttributeError is
    one: the missing-`active` case it used to signal is refused up front."""
    from services.adequacy import activity

    def broken(n, comp, period):
        raise exc_type("boom in the engine")

    monkeypatch.setattr(activity, "active_mask", broken)
    with pytest.raises(exc_type, match="boom in the engine") as err:
        A.active_mask(_fixture(), "generators", "ALL")
    assert type(err.value) is exc_type


def _two_periods() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], range(2)]))
    n.add("Bus", "b")
    n.add("Generator", "late", bus="b", p_nom=1.0, build_year=2040, lifetime=10)
    return n


def test_the_margins_mask_reads_a_known_period():
    assert A.active_mask(_two_periods(), "generators", 2030).to_dict() == {
        "late": False
    }
    assert A.active_mask(_two_periods(), "generators", 2040).to_dict() == {"late": True}


def test_the_margins_mask_refuses_a_period_the_network_does_not_have():
    with pytest.raises(
        A.ReserveMarginError,
        match=r"cannot read which generators are active in period 2050: .*investment_periods",
    ) as err:
        A.active_mask(_two_periods(), "generators", 2050)
    assert isinstance(err.value.__cause__, ValueError)


@pytest.mark.parametrize(
    "label, cause",
    [("2030", ValueError), (None, TypeError), (float("nan"), ValueError)],
    ids=["string", "none", "nan"],
)
def test_the_margins_mask_refuses_a_label_that_is_not_a_period(label, cause):
    with pytest.raises(
        A.ReserveMarginError,
        match=rf"cannot read which generators are active in period {label}: ",
    ) as err:
        A.active_mask(_fixture(), "generators", label)
    assert type(err.value.__cause__) is cause


def test_the_margins_mask_refuses_a_frame_without_an_active_column():
    n = _fixture()
    n.generators.drop(columns="active", inplace=True)
    with pytest.raises(
        A.ReserveMarginError,
        match=r"cannot read which generators are active in period ALL: "
        r"the generators table has no 'active' column$",
    ) as err:
        A.active_mask(n, "generators", "ALL")
    assert err.value.__cause__ is None


def test_the_margins_mask_refuses_a_key_error_by_name(monkeypatch):
    from services.adequacy import activity

    def missing(n, comp, period):
        raise KeyError("build_year")

    monkeypatch.setattr(activity, "active_mask", missing)
    with pytest.raises(
        A.ReserveMarginError,
        match=r"cannot read which links are active in period 2030: 'build_year'",
    ):
        A.active_mask(_fixture(), "links", 2030)


# ── a unit that cannot reach the site (E1-31) ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("pu", [0.0, [1.0, 1.0, 1.0, 0.0]])
def test_a_unit_whose_cable_is_shut_in_an_hour_is_not_credited(pu):
    n = _fixture()
    n.add("Bus", "far", carrier="AC")
    n.add("Generator", "remote", bus="far", carrier="gas", p_nom=70.0)
    n.generators.at["remote", "outage_rate_value"] = float("nan")
    n.add("Link", "cable", bus0="far", bus1="site", p_nom=100.0, eh_role="")
    cfg = _cfg(
        firm_power_k=1,
        firm_power_bess_duration_h=2.0,
        firm_power_unit_mw={"fuel_cell_new": 10.0},
    )
    assert "remote" in F.facts(n, cfg)["periods"]["ALL"]["fleet"]
    if isinstance(pu, list):
        n.links_t.p_max_pu["cable"] = pu
    else:
        n.links.at["cable", "p_max_pu"] = pu
    f = F.facts(n, cfg)
    assert "remote" not in f["periods"]["ALL"]["fleet"]
    assert f["periods"]["ALL"]["cut_off"] == ["remote"]
    assert {"name": "remote", "reason": F.NO_CREDIT["cut_off"]} in f["not_credited"]
    # A second way that is open in the hour the cable is shut: it is there in every hour.
    if isinstance(pu, list):
        n.add("Link", "second", bus0="far", bus1="site", p_nom=100.0, eh_role="")
        n.links_t.p_max_pu["second"] = [0.0, 0.0, 0.0, 1.0]
        assert "remote" in F.facts(n, cfg)["periods"]["ALL"]["fleet"]


def test_a_unit_at_the_grid_with_a_load_of_its_own_stays_behind_the_import():
    n = _fixture()
    n.add("Load", "town", bus="grid", p_set=1.0)
    cfg = _cfg(
        firm_power_k=1,
        firm_power_bess_duration_h=2.0,
        firm_power_unit_mw={"fuel_cell_new": 10.0},
    )
    f = F.facts(n, cfg)
    assert f["periods"]["ALL"]["behind_import"] == ["grid_supply"]
    assert f["periods"]["ALL"]["cut_off"] == []
