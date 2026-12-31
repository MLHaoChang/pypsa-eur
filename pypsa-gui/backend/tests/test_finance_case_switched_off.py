"""The investment case charges nothing for a switched-off plant (e2e-2026-12-22 grid audit, issue 29).

A plant that was sized by an earlier run, then switched off, must give the case it gives when it was never on,
and a plant of a fixed size the case of a project without it.
"""

from __future__ import annotations

import copy
import threading
from datetime import date

import pandas as pd
import pytest

from services.finance.engine import run_case
from services.period_utils import in_the_run
from routers.results import _ic_assumptions
from services.finance.investment_case_runner import assumptions_digest
from services.solver_service import SolverConfig
from services.results.finance_case import network_rules, owner_assets_digest
from tests.test_finance_case_adapter import OWNED, _case, _edge7, _fin, _refused
from tests.test_value_flow_reconciliation import _commercial, _network, _solve

PLANTS = {"pv": "Generator", "bess": "StorageUnit"}


def _net(staged: bool):
    n = _network(multi=True) if staged else _edge7()
    n.storage_units["p_nom_extendable"] = True
    n.storage_units["p_nom_min"] = 5.0
    n.storage_units["p_nom_max"] = 5.0
    n.generators.loc["pv", ["overnight_cost", "build_year", "lifetime"]] = [
        700_000.0,
        2030,
        25.0,
    ]
    later = 2040 if staged else 2030
    n.storage_units.loc["bess", ["overnight_cost", "build_year", "lifetime"]] = [
        1_000_000.0,
        later,
        15.0,
    ]
    return n


def _fix(n, plant: str) -> None:
    c = n.c[PLANTS[plant]]
    c.static.loc[plant, ["p_nom_extendable", "p_nom"]] = [False, 5.0]


def _solved(n, staged: bool, without: str | None = None):
    vf = copy.deepcopy(OWNED)
    if without:
        vf["asset_owners"] = [a for a in vf["asset_owners"] if a["asset_id"] != without]
    return _solve(n, _commercial(vf, contracts=[]), multi=staged)


def _first_year(n) -> int:
    """The build year of the first plant in the run."""
    years = pd.concat([in_the_run(n.generators), in_the_run(n.storage_units)])[
        "build_year"
    ]
    return int(years.reindex(PLANTS).min())


def _money(n, cfg, cods=None) -> dict:
    case = _case(
        n,
        cfg,
        _fin(
            annualise=True,
            cod_by_asset=cods or {},
            degradation_by_asset={"pv": 0.005}
            if "pv" in in_the_run(n.generators).index
            else {},
            financial_close=date(_first_year(n) - 1, 1, 1),
        ),
    )
    result = run_case(case)
    return {
        "cod": case.cod,
        "stages": case.asset_cod,
        "assets": case.assets,
        "flags": sorted(f for f in case.flags if not f.startswith("switched_off:")),
        "metrics": result.metrics,
        "lines": {
            (i, line.key): line.amount
            for i, t in enumerate((*case.templates, *case.counterfactual))
            for line in t.lines
            if line.amount != 0
        },
    }


@pytest.mark.live_solve
@pytest.mark.parametrize("staged", [False, True], ids=["one stage", "two stages"])
@pytest.mark.parametrize("plant", PLANTS)
def test_a_plant_switched_off_after_a_run_is_as_one_never_on(
    reset_backend, plant, staged
):
    never = _net(staged)
    never.c[PLANTS[plant]].static.loc[plant, "active"] = False
    want = _money(*_solved(never, staged))

    n, cfg = _solved(_net(staged), staged)
    assert len(_money(n, cfg)["assets"]) == 2
    assert n.c[PLANTS[plant]].static.at[plant, "p_nom_opt"] > 1
    n.c[PLANTS[plant]].static.loc[plant, "active"] = False
    n, cfg = _solved(n, staged)
    assert n.c[PLANTS[plant]].static.at[plant, "p_nom_opt"] == 0
    got = _money(n, cfg)
    assert [a.name for a in got["assets"]] == [p for p in PLANTS if p != plant]
    _same(got, want)


def _same(got: dict, want: dict) -> None:
    for key in ("cod", "stages", "assets", "flags"):
        assert got[key] == want[key], key
    for key in ("metrics", "lines"):
        assert list(got[key]) == list(want[key]), key
        for name, value in want[key].items():
            if value is None:
                assert got[key][name] is None, name
            else:
                assert got[key][name] == pytest.approx(value, rel=1e-6, abs=1e-3), name


@pytest.mark.live_solve
@pytest.mark.parametrize("staged", [False, True], ids=["one stage", "two stages"])
@pytest.mark.parametrize("plant", PLANTS)
def test_a_switched_off_plant_of_a_fixed_size_is_as_one_left_out(
    reset_backend, plant, staged
):
    gone = _net(staged)
    gone.remove(PLANTS[plant], plant)
    want = _money(*_solved(gone, staged, without=plant))
    assert staged or want["metrics"]["project_pre_tax_irr"] is not None

    n = _net(staged)
    _fix(n, plant)
    n.c[PLANTS[plant]].static.loc[plant, "active"] = False
    n, cfg = _solved(n, staged)
    # Its own date names no plant of the case.
    _same(_money(n, cfg, {plant: date(2028, 1, 1)}), want)
    assert (
        f"switched_off:{plant}"
        in _case(n, cfg, _fin(annualise=True, cod_by_asset={})).flags
    )


GAS = [
    ("Bus", "gas", {"carrier": "gas"}, True),
    (
        "Generator",
        "gas_supply",
        {"bus": "gas", "p_nom": 50.0, "marginal_cost": 5.0},
        True,
    ),
]
ENGINE = {"bus0": "gas", "bus1": "site", "efficiency": 0.4, "p_nom": 5.0}
H2 = [("Bus", "h2", {"carrier": "H2"}, True)]
#: Parts that stand beside the plants: ``(class, name, values, whether it is on)``.
BESIDE = {
    "a gas engine": [*GAS, ("Link", "engine", ENGINE, False)],
    "a generator of someone else": [
        ("Generator", "theirs", {"bus": "site", "p_nom": 5.0}, False)
    ],
    "a load": [("Load", "hall_load", {"bus": "site", "p_set": 1.0}, False)],
    "an electric boiler with its own load": [
        ("Bus", "heat", {"carrier": "heat"}, True),
        ("Link", "boiler", {"bus0": "site", "bus1": "heat", "p_nom": 1.0}, False),
    ],
    "a second supply": [
        (
            "Generator",
            "dear",
            {"bus": "grid", "p_nom": 50.0, "marginal_cost": 90.0},
            False,
        )
    ],
    "a second connection": [
        ("Link", "tie", {"bus0": "grid", "bus1": "site", "p_nom": 50.0}, False)
    ],
    "a line past the meter": [
        (
            "Line",
            "past",
            {"bus0": "grid", "bus1": "site", "x": 0.1, "s_nom": 50.0},
            False,
        )
    ],
    "a feeder with losses to a load": [
        ("Bus", "hall", {"carrier": "AC"}, True),
        ("Load", "hall_load", {"bus": "hall", "p_set": 1.0}, True),
        ("Link", "clean", {"bus0": "site", "bus1": "hall", "p_nom": 5.0}, True),
        (
            "Link",
            "lossy",
            {"bus0": "site", "bus1": "hall", "p_nom": 5.0, "efficiency": 0.9},
            False,
        ),
    ],
    "an electrolyser of an engine's fuel": [
        *GAS,
        ("Link", "engine", ENGINE, True),
        ("Link", "maker", {"bus0": "site", "bus1": "gas", "p_nom": 1.0}, False),
    ],
    "the supply of a fuel cell": [
        *H2,
        ("Link", "maker", {"bus0": "site", "bus1": "h2", "p_nom": 1.0}, True),
        ("Link", "cell", {"bus0": "h2", "bus1": "site", "p_nom": 1.0}, True),
        ("Generator", "h2_supply", {"bus": "h2", "p_nom": 5.0}, False),
    ],
}


@pytest.mark.live_solve
@pytest.mark.parametrize("staged", [False, True], ids=["one stage", "two stages"])
@pytest.mark.parametrize("beside", BESIDE)
def test_a_switched_off_part_beside_the_plants_is_as_one_left_out(
    reset_backend, beside, staged
):
    """The export split, the supply's price, the meter and the losses are read from the parts in the run."""

    def money(off: bool) -> dict:
        n = _net(staged)
        for component, name, values, on in BESIDE[beside]:
            if on or off:
                n.add(component, name, active=on, **values)
        return _money(*_solved(n, staged))

    _same(money(True), money(False))


@pytest.mark.live_solve
def test_a_case_with_every_plant_off_is_refused_in_words(reset_backend):
    n = _net(False)
    for plant, component in PLANTS.items():
        n.c[component].static.loc[plant, "active"] = False
    n, cfg = _solved(n, False)
    assert (
        _refused(n, cfg, _fin(annualise=True, cod_by_asset={})).code
        == "owner_has_no_assets"
    )


def test_only_a_case_with_a_switched_off_plant_reads_out_of_date():
    n, commercial = _net(False), _commercial(copy.deepcopy(OWNED))
    stored = owner_assets_digest(n, commercial)
    n.storage_units["active"] = True
    assert owner_assets_digest(n, commercial) == stored
    n.storage_units["active"] = False
    assert owner_assets_digest(n, commercial) != stored


SWITCHED = {"switched_off_beside": 1}
# Settings the case can read: what it cannot read is version 0 of the rule that asks for it (`demand_months`).
# No ageing rate is stated, so the `ageing` rule is not in question here.
FINANCE = _fin(degradation_by_asset={}).model_dump(mode="json")


def test_a_case_with_a_switched_off_part_beside_the_plants_reads_out_of_date():
    """The part changed the case before; the owner's own plants are in `owner_assets_digest`."""
    commercial = _commercial(copy.deepcopy(OWNED))
    n = _net(False)
    n.add("Load", "hall", bus="site", p_set=1.0)
    assert network_rules(n, commercial, FINANCE) == {}
    for plant, component in PLANTS.items():
        n.c[component].static.loc[plant, "active"] = False
    assert network_rules(n, commercial, FINANCE) == {}
    n.loads.loc["hall", "active"] = False
    assert network_rules(n, commercial, FINANCE) == SWITCHED
    assert network_rules(None, commercial, FINANCE) == {
        "switched_off_beside": 0,
        "site_boundary": 0,
        "running_costs": 0,
        "demand_months": 0,
    }


@pytest.mark.parametrize(
    "component",
    ["Load", "Generator", "Link", "Line", "Transformer", "Store", "StorageUnit"],
)
def test_every_kind_of_part_beside_the_plants_counts(component):
    n = _net(False)
    branch = component in ("Link", "Line", "Transformer")
    ends = {"bus0": "grid", "bus1": "site"}
    n.add(component, "beside", active=False, **(ends if branch else {"bus": "site"}))
    # Such a branch also read as a connection past the meter (E1-55).
    past = {"site_boundary": 1} if branch else {}
    rules = network_rules(n, _commercial(copy.deepcopy(OWNED)), FINANCE)
    assert rules == SWITCHED | past
    # Nobody owns anything: the same part, and no plant to leave to the other digest.
    assert network_rules(n, None, None) == SWITCHED


def test_the_key_of_a_case_asks_the_network_with_its_owners():
    """The call the routes and the runner go through."""
    cfg = SolverConfig(commercial=_commercial(copy.deepcopy(OWNED)))
    n = _net(False)

    def key():
        return _ic_assumptions(cfg, n, lock=threading.RLock(), extra_assets=None)

    before, parts = key()
    assert SWITCHED.items() - (parts.get("case_rules") or {}).items()
    n.storage_units.loc["bess", "active"] = False  # the owner's own
    assert SWITCHED.items() - (key()[1].get("case_rules") or {}).items()
    n.storage_units.loc["bess", "active"] = True
    assert key()[0] == before
    n.add("StorageUnit", "other", bus="site", active=False)
    after, parts = key()
    assert after != before
    assert SWITCHED.items() <= parts["case_rules"].items()


def test_the_key_of_every_other_case_stays():
    # No price growth of equipment, so E5-24's rule stays out.
    base = {
        "finance": {"escalation": {"capex": 0.0}},
        "commercial": None,
        "dispatch": "d",
        "packs": {},
    }
    assert assumptions_digest(**base) == assumptions_digest(**base, network_rules={})
    new, parts = assumptions_digest(**base, network_rules=SWITCHED)
    assert new != assumptions_digest(**base)[0]
    assert parts["case_rules"] == SWITCHED
