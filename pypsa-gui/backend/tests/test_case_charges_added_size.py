"""E1-14: one rule for both sites of the case. The size the comparison site keeps is not bought by the project."""

import time
from datetime import date

import numpy as np
import pytest

from services.finance.baseline_text import start_size_rows
from services.finance.engine import run_case
from models.finance import FinanceInputs, Incentive
from services.finance.packs.base import load_pack
from services.results import baseline as B
from services.results.finance_case import network_rules, start_sizes
from tests.test_finance_baseline import _baseline_case, _case, _existing, _fin, _site
from tests.test_value_flow_reconciliation import _commercial, _solve
from tests.test_finance_case_adapter import OWNED, _edge7

PRICE = 500_000.0


@pytest.fixture(autouse=True)
def _fresh_cache():
    B.clear_cache()
    yield
    B.clear_cache()


def _pv(start, final, price=PRICE, battery_exists=True):
    """The site's PV may grow from `start`; its final size is forced to `final` MW."""
    if battery_exists:
        n, com = _site()
    else:
        n, com = _edge7(), _commercial(OWNED, contracts=[])
        com.pop("connection")
        n.storage_units["p_nom_extendable"] = False
        n.storage_units[["overnight_cost", "discount_rate"]] = [1_000.0, 0.07]
    n.generators.loc["pv", ["p_nom_extendable", "p_nom", "p_nom_min", "p_nom_max"]] = [
        True,
        start,
        final,
        final,
    ]
    n.generators.loc["pv", ["overnight_cost", "discount_rate", "lifetime"]] = [
        price,
        0.07,
        25.0,
    ]
    return _solve(n, com)


def _there(**kw):
    return _fin(annualise=True, start_size_by_asset={"pv": "there"}, **kw)


def _capex(case):
    return {a.name: a.overnight_cost for a in case.assets}


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "start, final, added", [(5.0, 5.0, 0.0), (5.0, 9.0, 4.0), (0.0, 5.0, 5.0)]
)
def test_only_the_size_added_to_the_start_size_is_bought(
    reset_backend, start, final, added
):
    case, base = _baseline_case(*_pv(start, final), _there())
    assert _capex(case)["pv"] == pytest.approx(added * PRICE)
    assert sum(size for _c, a, size in base.plan.fixed if a == "pv") == start
    told = [f for f in case.flags if f.startswith("start_size_not_charged:")]
    assert told == (["start_size_not_charged:pv:5 MW"] if start else [])


@pytest.mark.live_solve
def test_a_plan_that_adds_nothing_to_a_priced_start_size_is_worth_nothing(
    reset_backend,
):
    """Upkeep is on both sides and there is no purchase, renewal or end value, so every year nets to 0."""
    n, cfg = _pv(5.0, 5.0)
    n.generators.loc["pv", "lifetime"] = 5.0  # a renewal would fall inside the case
    case, _base = _baseline_case(n, cfg, _there(replacement_rule="part_lifetimes"))
    result = run_case(case)
    assert np.allclose(result.op_incremental["net"], 0.0, atol=0.01)
    assert abs(result.metrics["project_pre_tax_npv"]) < 1.0


@pytest.mark.live_solve
@pytest.mark.parametrize("final", [5.0, 9.0])
def test_an_unanswered_start_size_leaves_the_npv_not_established(reset_backend, final):
    """The start size need not equal the smallest size: any priced size the comparison keeps is asked about."""
    n, cfg = _pv(5.0, final)
    n.generators.loc["pv", "p_nom_min"] = 0.0
    case, _base = _baseline_case(n, cfg)
    assert _capex(case)["pv"] is None
    assert f"start_size_unanswered:pv:5 MW:{5 * PRICE:.0f}" in case.flags
    result = run_case(case)
    assert result.metrics["project_pre_tax_npv"] is None
    assert result.metrics["project_pre_tax_irr"] is None
    reasons = str(result.op.reasons)
    assert "start_size_unanswered:pv" in reasons
    assert "overnight_cost_missing:pv" not in reasons


@pytest.mark.live_solve
def test_a_start_size_stated_as_bought_equals_a_start_size_of_zero(reset_backend):
    def npv(start, stated):
        n, cfg = _pv(start, 9.0)
        cfg.finance = {"start_size_by_asset": stated}
        case, base = _baseline_case(
            n, cfg, _fin(annualise=True, start_size_by_asset=stated)
        )
        assert _capex(case)["pv"] == pytest.approx(9.0 * PRICE)
        # The answer that moves the NPV is stated in the report, with its size.
        told = [f for f in case.flags if f.startswith("start_size_")]
        assert told == (["start_size_bought:pv:5 MW"] if start else [])
        assert base.network.generators.at["pv", "p_nom_opt"] < 1e-3
        return run_case(case).metrics["project_pre_tax_npv"]

    assert npv(5.0, {"pv": "bought"}) == pytest.approx(npv(0.0, {}), abs=1.0)


US = load_pack("us_federal", as_of=date(2026, 1, 1))


def _us_result(start, final, upkeep=0.0, there=("pv",), battery=False):
    """The case under US rules with a credit of 30 per MWh; `battery`: the site battery grows instead."""
    n, cfg = _pv(0.0 if battery else start, 4.0 if battery else final)
    n.generators.loc["pv", "carrier"] = "solar"
    n.generators.loc["pv", "fom_cost"] = upkeep
    if battery:
        n.storage_units.loc["bess", ["p_nom_extendable", "p_nom", "p_nom_min"]] = [
            True,
            start,
            final,
        ]
        n.storage_units.loc["bess", "p_nom_max"] = final
        n.storage_units.loc["bess", ["overnight_cost", "discount_rate", "lifetime"]] = [
            PRICE,
            0.07,
            25.0,
        ]
        n.storage_units.loc["bess", "fom_cost"] = upkeep
    n, cfg = _solve(n, cfg.commercial)
    fin = _fin(
        annualise=True,
        currency="USD",
        construction_start=date(2026, 7, 1),
        acquisition_date=date(2026, 7, 1),
        depreciation_class_by_asset={"pv": "macrs_5", "bess": "macrs_5"},
        state_rate=0.0,
        degradation_by_asset={"pv": 0.005, "bess": 0.0},
        incentives=[Incentive(kind="ptc", rate=30.0, feoc_flag=False)],
        start_size_by_asset={a: "there" for a in there} if start else {},
    )
    case, _base = _baseline_case(n, cfg, fin)
    return run_case(case, US)


@pytest.mark.live_solve
@pytest.mark.parametrize("upkeep", [0.0, 10_000.0])
def test_energy_of_the_size_already_there_earns_no_credit_and_dilutes_no_lcoe(
    reset_backend, upkeep
):
    """PV 5 → 9 MW with 5 already there is the same project as 0 → 4 MW bought."""
    bought, grown = _us_result(0.0, 4.0, upkeep), _us_result(5.0, 9.0, upkeep)
    assert bought.incentives.ptc.sum() > 1e6
    assert grown.incentives.ptc == pytest.approx(bought.incentives.ptc, rel=1e-6)
    for key in (
        "project_post_tax_npv",
        "equity_post_tax_npv",
        "lcoe_nominal_per_mwh",
        "lcoe_real_per_mwh",
    ):
        assert bought.metrics[key] is not None, bought.reasons
        assert grown.metrics[key] == pytest.approx(bought.metrics[key], rel=1e-5), key


@pytest.mark.live_solve
def test_a_plan_that_adds_nothing_earns_no_credit_and_has_no_lcoe(reset_backend):
    r = _us_result(5.0, 5.0, 10_000.0)
    assert np.all(r.incentives.ptc == 0.0)
    assert abs(r.metrics["project_post_tax_npv"]) < 1.0
    assert r.metrics["lcoe_nominal_per_mwh"] is r.metrics["lcoe_real_per_mwh"] is None
    assert "lcoe_not_established:investment_adds_almost_no_energy" in r.flags


@pytest.mark.live_solve
def test_the_storage_lcos_takes_the_added_size_s_throughput_and_upkeep(reset_backend):
    r = _us_result(1.0, 4.0, 10_000.0, there=("bess",), battery=True)
    rec = r.lcos["assets"]["bess"]
    assert rec["reasons"] == []
    d = 1.07 ** np.arange(r.tl.n)
    sy = [t.storage["bess"] for t in r.case.templates][0]
    assert rec["discharge_mwh_year1"] == pytest.approx(0.75 * sy.discharge_mwh)
    upkeep = sum(-r.op.lines[k] for k in sy.om_keys)
    assert rec["pv_om"] == pytest.approx(0.75 * np.sum(upkeep / d))
    capex = next(a.overnight_cost for a in r.case.assets if a.name == "bess")
    assert capex == pytest.approx(3.0 * PRICE)
    none = _us_result(4.0, 4.0, 10_000.0, there=("bess",), battery=True)
    assert none.lcos["reasons"] == none.lcos["assets"]["bess"]["reasons"]
    assert none.lcos["reasons"] == ["nothing_added:bess"]


def test_inputs_without_an_answer_keep_their_stored_form():
    """An empty answer in the stored form would make every stored case read out of date."""
    kw = {"financial_close": "2029-01-01"}
    plain = FinanceInputs(**kw).model_dump(mode="json")
    assert "start_size_by_asset" not in plain
    assert FinanceInputs(**kw, start_size_by_asset={}).model_dump(mode="json") == plain
    told = FinanceInputs(**kw, start_size_by_asset={"pv": "there"})
    assert told.model_dump(mode="json")["start_size_by_asset"] == {"pv": "there"}


@pytest.mark.live_solve
def test_a_plan_below_the_start_size_gets_no_refund(reset_backend):
    case, _base = _baseline_case(*_pv(5.0, 3.0), _there())
    assert _capex(case)["pv"] == 0.0


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "answer, charged", [("there", 4.0), ("bought", 9.0), (None, None)]
)
@pytest.mark.parametrize("battery", [False, True], ids=["the only plant", "a battery"])
def test_the_answer_in_the_project_s_settings_decides_with_and_without_other_plant(
    reset_backend, battery, answer, charged
):
    """The settings' answer reaches the compared site too, also when it holds nothing but the growing PV."""
    from services.results.finance_case import baseline_plan

    n, cfg = _pv(5.0, 9.0, battery_exists=battery)
    cfg.finance = {"start_size_by_asset": {"pv": answer}} if answer else {}
    plan = baseline_plan(n, cfg)
    assert plan.needed is (battery or answer != "bought")
    assert dict((a, k) for _c, a, k in plan.fixed)["pv"] == (
        0.0 if answer == "bought" else 5.0
    )
    base = B.solve_baseline(n, cfg, plan) if plan.needed else None
    fin = _fin(annualise=True, **cfg.finance)
    case = _case(n, cfg, fin, **({"baseline": base} if base else {}))
    assert _capex(case)["pv"] == (
        None if charged is None else pytest.approx(charged * PRICE)
    )
    told = [f.split(":")[0] for f in case.flags if f.startswith("start_size_")]
    assert told == [
        {
            "there": "start_size_not_charged",
            "bought": "start_size_bought",
            None: "start_size_unanswered",
        }[answer]
    ]


def test_the_list_holds_only_what_the_case_asks_about():
    n = _edge7()
    _existing(n, "bess", comp="StorageUnit")
    n.links["p_nom_extendable"] = False
    n.generators["p_nom_extendable"] = False
    n.generators.loc["pv", ["p_nom", "overnight_cost", "p_nom_extendable"]] = [
        5.0,
        PRICE,
        True,
    ]

    def listed(owner="site", asset="pv", **com):
        owners = [{"asset_id": asset, "owner": owner}]
        return [
            r["asset"]
            for r in start_sizes(n, {"value_flows": {"asset_owners": owners}, **com})
        ]

    assert listed() == listed("DevCo", site_party="DevCo") == ["pv"]
    assert listed("DevCo") == []  # its case has no compared site
    assert listed(asset="bess") == []
    n.investment_periods = [2030, 2035]
    n.generators.loc["pv", "build_year"] = 2030
    assert listed() == ["pv"]
    n.generators.loc["pv", "build_year"] = 2035  # today's site has none of it
    assert listed() == []
    assert "start_size" not in network_rules(n)


@pytest.mark.live_solve
def test_the_report_and_the_finance_inputs_carry_the_start_sizes(reset_backend):
    from routers import simulation
    from services.finance.report import assemble_finance_sections
    from services.pypsa_service import PyPSAService

    n, cfg = _pv(5.0, 9.0)
    case, _base = _baseline_case(n, cfg)
    report = assemble_finance_sections(run_case(case), case)
    rows = report.sections["project"].payload["counterfactual"]["start_sizes"]
    assert [(r["asset"], r["answer"]) for r in rows] == [("pv", None)]
    PyPSAService.set_network(n)
    simulation._state["solver_config"] = cfg
    assert simulation.get_finance()["start_sizes"] == [{"asset": "pv", "size": "5 MW"}]


def test_the_note_names_the_size_and_how_to_buy_it():
    text = B.flag_text("start_size_not_charged:fuel_cell:10 MW")
    assert "10 MW of “fuel_cell” is already on the site" in text
    assert "only the size that is added" in text
    ask = B.flag_text("start_size_unanswered:fuel_cell:10 MW:7346917")
    assert "“fuel_cell” starts at 10 MW, worth €\xa07.3\xa0m." in ask
    assert "need the answer" in ask
    rows = start_size_rows(
        [
            "start_size_unanswered:a:b:10 MW:7346917",
            "start_size_not_charged:pv:5 MW",
            "start_size_bought:tank:20 MWh",
        ]
    )
    assert [(r["asset"], r["size"], r["answer"]) for r in rows] == [
        ("a:b", "10 MW", None),
        ("pv", "5 MW", "there"),
        ("tank", "20 MWh", "bought"),
    ]
    assert rows[2]["note"] == (
        "The project buys the 20 MWh that “tank” starts with, so the case charges the full size."
    )
    assert "worth $" in B.flag_text("start_size_unanswered:pv:5 MW:9", "USD")


@pytest.mark.parametrize(
    "start, price, extendable, touched",
    [
        (5.0, PRICE, True, True),
        (0.0, PRICE, True, False),
        (5.0, 0.0, True, False),
        (5.0, PRICE, False, False),
    ],
)
def test_the_case_key_changes_only_for_a_priced_start_size(
    start, price, extendable, touched
):
    n = _edge7()
    _existing(n, "bess", comp="StorageUnit")
    n.generators["p_nom_extendable"] = False
    n.links["p_nom_extendable"] = False
    n.generators.loc["pv", ["p_nom", "overnight_cost", "p_nom_extendable"]] = [
        start,
        price,
        extendable,
    ]
    assert (network_rules(n).get("start_size") == 1) is touched
    commercial = {
        "value_flows": {"asset_owners": [{"asset_id": "pv", "owner": "site"}]}
    }
    listed = [{"asset": "pv", "size": "5 MW"}] if touched else []
    assert start_sizes(n, commercial, 0.07) == listed
    assert start_sizes(n, None) == []


@pytest.mark.live_solve
@pytest.mark.slow
@pytest.mark.parametrize("existing", [False, True])
def test_an_existing_asset_beside_the_hybrid_plant_does_not_make_its_wind_and_pv_free(
    client, session_ctx, session_state, monkeypatch, existing
):
    """With an existing asset the case gets a comparison site; the wind and PV are still bought."""
    import services.finance.engine as engine

    def done(url):
        deadline = time.time() + 600
        while (got := client.get(url).json()).get("status") in ("running", "queued"):
            assert time.time() < deadline, url
            time.sleep(0.2)
        return got

    cases, run = [], engine.run_case
    monkeypatch.setattr(
        engine,
        "run_case",
        lambda case, *a, **k: (cases.append(case), run(case, *a, **k))[1],
    )
    assert (
        client.post(
            "/api/projects/from_template/eh_ipp_hybrid", params={"name": "ipp"}
        ).status_code
        == 200
    )
    n, cfg = session_ctx(client).network, session_state(client)["solver_config"]
    if existing:
        n.add(
            "Generator",
            "old_pv",
            bus="poi",
            carrier="solar",
            p_nom=1.0,
            overnight_cost=0.0,
            discount_rate=0.07,
            lifetime=float("inf"),
        )
        n.generators_t.p_max_pu["old_pv"] = n.generators_t.p_max_pu["pv_plant"]
        cfg.commercial["value_flows"]["asset_owners"].append(
            {"asset_id": "old_pv", "component": "Generator", "owner": "ipp"}
        )
        cfg.finance["degradation_by_asset"]["old_pv"] = 0.0
        if cfg.finance.get("cod_by_asset"):
            cfg.finance["cod_by_asset"]["old_pv"] = cfg.finance["cod_by_asset"][
                "wind_farm"
            ]
    assert client.post("/api/simulation/run").status_code == 200
    assert done("/api/simulation/status")["condition"] == "optimal"
    started = client.post("/api/results/investment_case", json={})
    assert started.status_code < 300, started.text
    ran = done("/api/results/investment_case")
    assert ran["status"] == "done", ran
    case = cases[-1]
    assert ("counterfactual_basis:site_today" in case.flags) is existing
    assert _capex(case)["wind_farm"] == pytest.approx(60.0 * 1_383_305.9, rel=1e-6)
    assert _capex(case)["pv_plant"] == pytest.approx(125.0 / 3.0 * 482_478.5, rel=1e-6)
    assert not [f for f in case.flags if f.startswith("start_size_not_charged:")]
