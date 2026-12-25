"""A stored plan from before switched-off loads were left out (#3185) reads out of date where it could differ."""

from types import SimpleNamespace

import pytest

from services.solver import solve_rules
from services.solver.adequacy import reserve_margin_facts, supply_paths
from tests.test_margin_reach import _cfg, _firm_cfg, _per, _site


def _off(carrier="AC", **load):
    """The hand case with one more load, switched off."""
    n = _site()
    n.add("Bus", "aside", carrier=carrier)
    n.add("Load", "old", **{"bus": "aside", "p_set": 5.0} | load)
    n.loads["active"] = n.loads.index != "old"
    return n


def _limit(permyriad):
    return SimpleNamespace(ens_cap_permyriad=permyriad)


def _stale(n, cfg):
    return "loads_switched_off" in solve_rules.outdated(n, cfg)


@pytest.mark.parametrize("cfg", [_cfg(), _firm_cfg(firm_power_k=1), _limit(5.0)])
def test_a_plan_whose_standard_counted_a_switched_off_load_is_out_of_date(cfg):
    n = _off()
    assert _stale(n, cfg)
    solve_rules.record(n, cfg)
    assert not _stale(n, cfg)
    n = _off()
    n.loads["active"] = True
    assert not _stale(n, cfg)


@pytest.mark.parametrize("cfg", [None, SimpleNamespace(), _limit(None), _limit(0.0)])
def test_without_a_limit_or_a_standard_the_plan_stays(cfg):
    assert not _stale(_off(), cfg)


def test_a_shortfall_limit_reads_electric_loads_only():
    """A margin still reads the others: a load of any carrier is something to reach."""
    n = _off(carrier="H2")
    assert not _stale(n, _limit(5.0))
    assert _stale(n, _cfg())


def test_a_supply_beside_a_switched_off_load_serves_nothing():
    n = _off()
    n.add("Generator", "beside", bus="aside", carrier="gas", p_nom=30.0)
    n.generators.loc["beside", ["outage_rate_value", "mttr_hours"]] = n.generators.loc[
        "diesel", ["outage_rate_value", "mttr_hours"]
    ]
    here = supply_paths(n, ["poc"])
    assert "aside" not in here["served"] and not here["connected"]["aside"].any()
    off = _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"]
    n.remove("Generator", "beside")
    assert off == pytest.approx(_per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"])
