# SPDX-License-Identifier: MIT
"""A contract on plant the project builds does not exist on today's site (engine check E5-26): the
comparison drops it, so its fixed fee counts. Before, the fee was on both sides and cancelled."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.results import baseline as B
from tests.test_finance_baseline import _baseline_case, _site
from tests.test_finance_case_adapter import _fin
from tests.test_value_flow_reconciliation import LEASE, _solve

FEE = 120_000.0


def _lease(*assets, cid="lease", fee=FEE, **terms):
    return {
        **LEASE,
        "id": cid,
        "annual_payment": fee,
        "asset_ids": list(assets),
        "tenor_years": 10,
        **terms,
    }


def _plan(removed=(), kept=(), fixed=()):
    return B.BaselinePlan(
        removed=tuple(("Generator", a, k) for a, k in removed),
        flags=(),
        kept=tuple(("Generator", a) for a in kept),
        fixed=tuple(("Generator", a, k) for a, k in fixed),
    )


@pytest.mark.parametrize(
    "assets,plan,dropped",
    [
        (("new",), _plan(removed=[("new", 0.0)]), True),
        (("new", "new2"), _plan(removed=[("new", 0.0), ("new2", 0.0)]), True),
        # A stage that built nothing is no plant that stays.
        (
            ("new", "idle"),
            _plan(removed=[("new", 0.0)], fixed=[("new", 0.0), ("idle", 0.0)]),
            True,
        ),
        # A part of the plant stays, or it was there before: kept whole.
        (("grown",), _plan(removed=[("grown", 2.0)]), False),
        (("new", "old"), _plan(removed=[("new", 0.0)], kept=["old"]), False),
        (("old",), _plan(removed=[("new", 0.0)], kept=["old"]), False),
        (("someone_elses",), _plan(removed=[("new", 0.0)]), False),
        # Nothing of it was built: the project has no plant for it either.
        (("idle",), _plan(removed=[("new", 0.0)], fixed=[("idle", 0.0)]), False),
    ],
)
def test_a_contract_goes_when_all_its_plant_goes(assets, plan, dropped):
    demand_response = {"type": "dr", "id": "dr", "load_ids": ["l"]}
    cfg = SimpleNamespace(
        commercial={"contracts": [_lease(*assets), demand_response], "poc_link": "in"},
        voll=1.0,
    )
    got = B.without_contracts(cfg, plan)
    assert [c["id"] for c in got.commercial["contracts"]] == (
        ["dr"] if dropped else ["lease", "dr"]
    )
    # The project's own config is never touched, and nothing dropped is the same config: same key.
    assert len(cfg.commercial["contracts"]) == 2 and (got is cfg) is (not dropped)
    assert got.voll == 1.0 and got.commercial["poc_link"] == "in"


def test_a_config_without_contracts_is_left_alone():
    for commercial in (None, {}, {"contracts": []}):
        cfg = SimpleNamespace(commercial=commercial)
        assert B.without_contracts(cfg, _plan(removed=[("new", 0.0)])) is cfg


def _run(*contracts, pv_cost=500_000.0):
    from services.finance.engine import run_case

    n, com = _site(pv_cost=pv_cost)
    com["contracts"] = [dict(c) for c in contracts]
    n, cfg = _solve(n, com)
    case, base = _baseline_case(
        n,
        cfg,
        _fin(
            annualise=True,
            escalation={c: 0.0 for c in ("opex", "tariff", "export", "ppa", "capex")},
        ),
    )
    return case, run_case(case), base


KEPT = "counterfactual_keeps_contract_fee:lease"


@pytest.mark.live_solve
def test_the_fee_of_a_contract_on_new_plant_counts_in_every_year_it_runs(reset_backend):
    _, plain, _ = _run()
    case, leased, base = _run(_lease("pv"))
    assert not any(
        ln.contract_id == "lease" for t in case.counterfactual for ln in t.lines
    )
    first = leased.op.tl.index(2030)
    gap = leased.op_incremental["net"] - plain.op_incremental["net"]
    assert list(gap[first : first + 10]) == pytest.approx([-FEE] * 10, abs=0.01)
    assert list(gap[first + 10 :]) == pytest.approx(
        [0.0] * len(gap[first + 10 :]), abs=0.01
    )
    assert KEPT not in case.flags


@pytest.mark.live_solve
def test_the_fee_of_a_contract_on_standing_plant_does_not_count_and_the_case_says_so(
    reset_backend,
):
    _, plain, _ = _run()
    case, leased, _ = _run(_lease("pv", "bess"))  # the battery stands today
    assert leased.op_incremental["net"] == pytest.approx(
        plain.op_incremental["net"], abs=0.01
    )
    assert KEPT in case.flags


def _service(cid, **fee):
    return {
        "type": "eaas",
        "id": cid,
        "provider": "Leasing GmbH",
        "customer": "site",
        "asset_ids": ["bess"],
        "tenor_years": 10,
        **fee,
    }


@pytest.mark.live_solve
def test_the_case_names_a_yearly_service_fee_and_no_fee_that_follows_the_energy(
    reset_backend,
):
    case, _, _ = _run(
        _service("yearly", fee_eur_per_year=FEE),
        _service("by_energy", fee_eur_per_mwh=5.0),
    )
    paid = {
        ln.contract_id
        for t in case.counterfactual
        for ln in t.lines
        if ln.contract_id and ln.amount
    }
    assert paid == {"yearly", "by_energy"}
    named = [f for f in case.flags if f.startswith("counterfactual_keeps_contract_fee")]
    assert named == ["counterfactual_keeps_contract_fee:yearly"]


def test_the_site_as_it_stands_is_solved_without_the_contract_too():
    n, com = _site(pv_cost=500_000.0)
    com["contracts"] = [_lease("pv"), _lease("bess", cid="stands")]
    cfg = SimpleNamespace(commercial=com, island_constraints=False)
    seen = []

    def solve(conf, *_a, **_kw):
        seen.append([c["id"] for c in conf.commercial["contracts"]])
        return "warning", "infeasible"

    plan = B.BaselinePlan(
        removed=(("Generator", "pv", 0.0),),
        kept=(("StorageUnit", "bess"),),
        flags=(),
        fixed=(),
    )
    with pytest.raises(B.BaselineRefused):
        B.solve_baseline(n, cfg, plan, solve=solve)
    assert seen == [["stands"]] and len(cfg.commercial["contracts"]) == 2


def test_only_a_case_with_a_fixed_fee_reads_out_of_date():
    from services.finance.investment_case_runner import case_rules

    def moved(contract):
        return "contract_on_new_plant" in case_rules({"contracts": [contract]})

    assert moved(_lease("pv"))
    assert moved({"type": "eaas", "fee_eur_per_year": 5.0})
    assert moved({"type": "ppa", "kind": "baseload"})
    assert not moved({"type": "eaas", "fee_eur_per_mwh": 5.0})
    assert not moved({"type": "ppa", "kind": "pay_as_produced"})
