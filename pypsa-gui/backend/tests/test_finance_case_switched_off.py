"""The investment case charges nothing for a switched-off plant (e2e-2026-12-22 grid audit, issue 29).

A plant that was sized by an earlier run, then switched off, must give the case it gives when it was never on,
and a plant of a fixed size the case of a project without it.
"""

from __future__ import annotations

import copy
from datetime import date

import pandas as pd
import pytest

from services.finance.engine import run_case
from services.period_utils import in_the_run
from services.results.finance_case import owner_assets_digest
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
    for key in ("cod", "stages", "assets"):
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
