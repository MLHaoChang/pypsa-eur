"""REAL-RATE-1, the paths beside the plain solve: every way to a solver config, the routes that write or read an
annual cost, the sizing loop, the island cost study, contracts over two periods and the finance step."""

from __future__ import annotations

import copy
import dataclasses
import json
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import periodized_costs as PC
from services.solver_service import SolverConfig
from tests import test_campus_island_service as _island
from tests import test_finance_staged as FS
from tests import test_lp_ppa_dispatch as PPA
from tests import test_sizing_loop_commercial as SL
from tests.test_bundle_manifest import _bundle_from, _dry, _post
from tests.test_real_rate import (
    NINE,
    REAL,
    T,
    cfg,
    columns,
    assert_same,
    crf,
    load,
    net,
)

project, user_and_db = _island.project, _island.user_and_db

URL = "/api/simulation/solver_config"
PARTS = {
    "inv_power_overnight": 100.0,
    "inv_power_lifetime": 10.0,
    "inv_energy_overnight": 50.0,
    "inv_energy_lifetime": 25.0,
}


def two_part(r, hours=4.0):
    return 100 * crf(r, 10) + 50 * hours * crf(r, 25)


# ── a config by every route ───────────────────────────────────────────────


@pytest.fixture
def old(client, api_project, session_ctx):
    """An open project from before REAL-RATE-1 with an inflation: the nominal basis."""
    api_project("old")
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"] = load(discount_rate=0.07, inflation_rate=0.02)
    return ctx


def test_no_partial_write_moves_an_old_project_to_the_real_rate(client, old):
    assert (
        client.put(URL, json={"voll": 5000.0, "inflation_rate": 0.03}).status_code
        == 200
    )
    assert (
        client.put("/api/simulation/finance", json={"finance": None}).status_code == 200
    )
    c = old.solver_state["solver_config"]
    assert (c.annuity_rate_basis, c.inflation_rate) == ("nominal", 0.03)
    assert client.get(URL).json()["annuity_rate_basis"] == "nominal"
    assert client.put(URL, json={"annuity_rate_basis": "real"}).status_code == 200
    assert old.solver_state["solver_config"].annuity_rate_basis == "real"


def test_a_saved_old_project_opens_on_the_basis_it_was_solved_with(
    client, old, project_storage_dir, session_ctx
):
    assert (
        client.post(
            "/api/projects/old", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    path = project_storage_dir("old") / "solver_config.json"
    stored = json.loads(path.read_text())
    assert stored["annuity_rate_basis"] == "nominal"
    del stored["annuity_rate_basis"]  # as every file from before is
    path.write_text(json.dumps(stored))
    assert client.get("/api/projects/old").status_code == 200
    assert (
        session_ctx(client).solver_state["solver_config"].annuity_rate_basis
        == "nominal"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"inflation_rate": 0.09},
        {"discount_rate": 0.01, "inflation_rate": 0.02},
        {"inflation_rate": -1.0},
    ],
)
def test_a_rate_and_inflation_without_a_usable_real_rate_are_refused_and_nothing_changes(
    client, api_project, session_ctx, body
):
    api_project("refuse")
    state = session_ctx(client).solver_state
    before = dataclasses.asdict(state["solver_config"])
    r = client.put(URL, json=body)
    assert r.status_code == 422, r.text
    assert "inflation" in r.json()["detail"]["message"]
    assert dataclasses.asdict(state["solver_config"]) == before


@pytest.mark.parametrize(
    ("bad", "says"),
    [
        (
            b'{"discount_rate": 0.01, "inflation_rate": 0.05, "annuity_rate_basis": "real"}',
            "Discount rate 1 % with inflation 5 %",
        ),
        (b'{"inflation_rate": 0.1, "annuity_rate_basis": "real"}', "inflation 10 %"),
        (
            b'{"discount_rate": 0.07, "annuity_rate_basis": "foo"}',
            "annuity_rate_basis must be one of real, nominal (got foo)",
        ),
    ],
)
def test_stored_rates_that_cannot_be_used_are_refused_on_load_restore_and_import(
    client, api_project, project_storage_dir, bad, says
):
    d = project_storage_dir(api_project("badpair"))
    snap = client.post("/api/projects/badpair/snapshots", json={}).json()["id"]
    snap_dir = next(d.rglob(snap))
    (snap_dir / "solver_config.json").write_bytes(bad)
    r = client.post(f"/api/projects/badpair/snapshots/{snap}/restore")
    assert r.status_code == 422 and says in r.json()["detail"]["message"], r.text
    data = _bundle_from(d, {"solver_config.json": bad})
    (d / "solver_config.json").write_bytes(bad)
    api_project("other")
    r = client.get("/api/projects/badpair")
    assert (
        r.status_code == 422
        and r.json()["detail"]["code"] == "invalid_solver_config_rate"
        and says in r.json()["detail"]["message"]
    ), r.text
    r = _dry(client, data, "badpair_dst")
    assert r.status_code == 422 and says in r.json()["detail"]["message"], r.text


def test_a_settings_file_that_is_no_object_states_no_rates(tmp_path):
    from routers.projects import _refuse_unusable_stored_rate

    path = tmp_path / "solver_config.json"
    path.write_text("[0.07]")
    _refuse_unusable_stored_rate(
        path, "load"
    )  # its own reader judges the file, not the rate check


def test_a_stored_null_basis_reads_as_a_config_that_names_none():
    assert (
        load(inflation_rate=0.02, annuity_rate_basis=None).annuity_rate_basis
        == "nominal"
    )
    assert load(annuity_rate_basis=None).annuity_rate_basis == "real"


def test_preflight_names_the_asset_whose_rate_the_inflation_leaves_unusable():
    from services.validation_service import validate_for_run

    n = net()
    n.generators.loc["own", "discount_rate"] = 0.01
    found = [i for i in validate_for_run(n, cfg()) if i.code == "real_rate_unusable"]
    assert [i.name for i in found] == ["own"]
    n.generators.loc["own", "discount_rate"] = 0.05
    assert not [i for i in validate_for_run(n, cfg()) if i.code == "real_rate_unusable"]


# ── stored annual costs of a battery ──────────────────────────────────────


def _battery(client, name="battery"):
    return {s["name"]: s for s in client.get("/api/network/storage_units").json()}[
        name
    ]["capital_cost"]


def test_a_created_edited_and_imported_battery_stores_what_the_solve_charges(
    client, install_network, session_ctx
):
    n = pypsa.Network()
    n.add("Bus", "site")
    install_network(n, name="bat")
    assert (
        client.put(
            URL, json={"discount_rate": 0.07, "inflation_rate": 0.02}
        ).status_code
        == 200
    )
    r = client.post(
        "/api/network/storage_units",
        json={
            "name": "battery",
            "bus": "site",
            "p_nom_extendable": True,
            "max_hours": 4.0,
            **PARTS,
        },
    )
    assert r.status_code == 201, r.text
    assert _battery(client) == pytest.approx(two_part(REAL))
    r = client.put(
        "/api/network/storage_units/battery",
        json={
            "name": "battery",
            "bus": "site",
            "max_hours": 8.0,
            "discount_rate": 0.05,
        },
    )
    assert r.status_code == 200, r.text
    assert _battery(client) == pytest.approx(two_part(1.05 / 1.02 - 1, 8.0))
    row = {
        a["name"]: a for a in client.get("/api/network/asset_costs").json()["assets"]
    }["battery"]
    assert row["capital_cost"] == pytest.approx(two_part(1.05 / 1.02 - 1, 8.0))

    assert (
        client.post(
            "/api/projects/bat", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    ctx = session_ctx(client)
    ctx.network.storage_units.loc["battery", "capital_cost"] = (
        1.0  # a stale annual cost travels
    )
    assert (
        client.post(
            "/api/projects/bat", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    data = client.get("/api/projects/bat/bundle").content
    assert _post(client, data, "bat_dst").status_code in (200, 201)
    assert _battery(client) == pytest.approx(two_part(1.05 / 1.02 - 1, 8.0))


def test_an_edit_refuses_a_rate_the_inflation_leaves_unusable(client, install_network):
    n = pypsa.Network()
    n.add("Bus", "site")
    install_network(n)
    assert (
        client.put(
            URL, json={"discount_rate": 0.07, "inflation_rate": 0.02}
        ).status_code
        == 200
    )
    r = client.post(
        "/api/network/storage_units",
        json={
            "name": "b",
            "bus": "site",
            "discount_rate": 0.01,
            "max_hours": 4.0,
            **PARTS,
        },
    )
    assert r.status_code == 422 and "inflation" in r.json()["detail"]["message"]


# ── what a reader works back ──────────────────────────────────────────────


def test_a_stated_overnight_cost_does_not_move_with_the_rate():
    """The integrated design reads `overnight_cost` from here (its P0)."""
    n = net()
    n.remove("Generator", "typed")
    plain, real = (
        PC.periodized_capital_costs(n, cfg(inflation_rate=i))["generators"]
        for i in (0.0, 0.02)
    )
    for name in ("own", "blank"):
        assert plain[name]["overnight_cost"] == real[name]["overnight_cost"] == 1000.0


def test_the_statcom_in_a_comparison_is_priced_at_the_real_rate():
    from services.compare.intent_inputs import statcom_cost

    assert statcom_cost(PC.rates_in_force(cfg()).real())[0] < statcom_cost(0.07)[0]


def test_the_comparison_route_prices_at_the_real_rate(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from routers import compare
    from services.adequacy import grid_readiness

    monkeypatch.setattr(grid_readiness, "grid_readiness_for", lambda *a, **k: {})
    monkeypatch.setattr(
        compare.intent_inputs, "resolve", lambda n, req, *, rate, **k: rate
    )
    project = SimpleNamespace(directory=tmp_path)
    assert compare._intent_inputs(None, project, None, cfg(), {}) == pytest.approx(REAL)


def test_the_reliability_comparison_prices_its_candidates_with_the_project(monkeypatch):
    from services.adequacy import redundancy

    seen = []

    def scenario(n, sid, *, cfg=None):
        seen.append(cfg)
        return (lambda: None), {
            "not_applicable": True,
            "cost_basis": "none",
            "applied": [],
        }

    monkeypatch.setattr(redundancy, "apply_redundancy_scenario", scenario)
    c = cfg(discount_rate=0.09, ens_cap_permyriad=1.0)
    redundancy.compare_redundancy_scenarios(
        net(),
        c,
        lock=threading.RLock(),
        stop_event=threading.Event(),
        scenarios=["n1_generation"],
    )
    assert seen and all(x is c for x in seen)


@pytest.mark.parametrize(
    ("own", "charged"),
    [(float("nan"), REAL), (0.05, 1.05 / 1.02 - 1)],
    ids=["project", "own"],
)
def test_the_investment_budget_counts_the_upfront_cost_at_the_real_rate(
    monkeypatch, own, charged
):
    """An annual cost typed directly: what it stands for upfront is worked back at the rate the solve charges. The
    solve has made the asset's own rate real already; it is not made real again."""
    from services.solver import objective

    seen = []
    real = objective.budget_coefficient

    def coefficient(*a):
        seen.append((a[2], *real(*a)))
        return seen[-1][1:]

    monkeypatch.setattr(objective, "budget_coefficient", coefficient)
    n = net()
    n.generators["build_year"] = 2030
    n.generators.loc["typed", "discount_rate"] = own
    c = cfg(capex_budget_per_period={"2030": 1e9})
    with PC.with_periodized_cost_defaults(n, c):
        n.optimize.create_model()
        objective._wrap_with_capex_budget(n, None, c)(n, n.snapshots)
    assert {k: v for k, v, _ in seen}["typed"] == pytest.approx(90 / crf(charged, 25))


def test_the_cost_log_annuitises_at_the_real_rate(monkeypatch):
    from services.solver import diagnostics

    rates = []
    monkeypatch.setattr(
        diagnostics, "_annuity", lambda r, life: rates.append(r) or crf(r, life)
    )
    n = net()
    n.generators["build_year"] = 2030
    n.generators["p_nom_opt"] = 10.0
    diagnostics._log_cost_decomposition_post_solve(
        n, cfg(), n.snapshots, None, lambda *a: None
    )
    assert sorted(rates) == pytest.approx([1.05 / 1.02 - 1, REAL])


# ── a copy of a network inside a fill ─────────────────────────────────────


def test_a_copy_of_a_filled_network_carries_real_rates_and_no_marker():
    """Why no solve may copy a network inside a fill and fill the copy: `network.copy()` loses the marker, so the
    copy would be converted twice."""
    n = net()
    with PC.with_periodized_cost_defaults(n, cfg()):
        c = n.copy()
        assert not PC.fom_is_scaled(c)
        assert c.generators.at["own", "discount_rate"] == pytest.approx(1.05 / 1.02 - 1)


# ── the other solves ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "frozen", [{}, {SL.LINK: 60.0}], ids=["free", "frozen-transformer"]
)
def test_the_sizing_loop_and_the_project_solve_charge_one_annual_cost(
    monkeypatch, frozen
):
    """The annuity per MW, as PyPSA reads it when each builds its LP, with a priced transformer that is frozen or not."""
    n = SL._campus()
    n.links.loc[SL.LINK, ["overnight_cost", "lifetime", "discount_rate"]] = [
        90_000.0,
        30.0,
        0.07,
    ]
    config = load(**T.solver_config("eh_datacenter"))
    config.commercial, config.island_constraints = SL._block(n, tariff=False), False
    seen = []

    def optimize(accessor, *a, **k):
        m = accessor._n if hasattr(accessor, "_n") else accessor.n
        seen.append(
            {
                c: m.c[c].capital_cost.copy()
                for c in ("Generator", "Link", "StorageUnit")
            }
        )
        raise RuntimeError("the costs are read")

    monkeypatch.setattr(type(n.optimize), "__call__", optimize)
    SL._project_solve(n.copy(), copy.deepcopy(config))
    SL.slr.solve_once(
        n, config, SL._inputs(), {"cuts": {}, "frozen": frozen}, reduce=False
    )
    assert len(seen) == 2
    for c in seen[0]:
        pd.testing.assert_series_equal(
            seen[0][c],
            seen[1][c].reindex(seen[0][c].index),
            check_exact=False,
            rtol=1e-12,
        )
    share = PC.fom_horizon_factor(n)
    assert seen[0]["Link"][SL.LINK] == pytest.approx(90_000.0 * crf(REAL, 30) * share)


def _staged_ppa_site():
    n = PPA._site()
    n.set_investment_periods([2030, 2040])
    n.investment_period_weightings["years"] = n.investment_period_weightings[
        "objective"
    ] = 10.0
    return n, PPA._commercial({**PPA.PPA, "price": 10.0})


def test_the_sizing_loop_deflates_a_dispatch_contract_like_the_project_solve():
    from services.commercial.lp_bindings import PPA_SPEC_ATTR

    n, commercial = _staged_ppa_site()
    undo: list = []
    SL.slr._prepare(n, cfg(commercial=commercial, multi_investment_periods=True), undo)
    price = pd.Series(getattr(n, PPA_SPEC_ATTR)["pv"], n.snapshots)
    SL.slr._restore(undo)
    assert price.loc[2030].iloc[0] == 10.0
    assert price.loc[2040].iloc[0] == pytest.approx(10.0 / 1.02**10)


def test_the_island_cost_study_charges_the_real_rate(project, monkeypatch):
    """The I2c hand case with the battery headroom priced overnight: seamless needs 10 MW of it,
    and 1 % of that for the site's losses."""
    from services import project_registry

    d = project_registry.project_dir(project)
    n = pypsa.Network(str(d / "network.nc"))
    n.storage_units.loc[
        :, ["capital_cost", "overnight_cost", "lifetime", "discount_rate"]
    ] = [0.0, 1000.0, 25.0, 0.07]
    n.export_to_netcdf(str(d / "network.nc"))
    _island.ce.save_island(project, _island._config())
    share = float(n.snapshot_weightings.objective.sum()) / 8760
    for inflation, rate in ((0.0, 0.07), (0.02, REAL)):
        (d / "solver_config.json").write_text(
            json.dumps(
                {
                    "discount_rate": 0.07,
                    "inflation_rate": inflation,
                    "annuity_rate_basis": "real",
                }
            )
        )
        out = _island.ce.run_island_study(project)
        assert out["cost_of_seamless"] == pytest.approx(
            10.1 * 1000 * crf(rate, 25) * share, rel=1e-6
        )


def test_making_rates_real_re_derives_a_battery_at_the_real_rate():
    n = net()
    PC.make_rates_real(n, cfg())
    want = 100 * crf(REAL, 10) + 4 * 50 * crf(REAL, 25)
    assert n.storage_units.at["bat", "capital_cost"] == pytest.approx(want)


def test_the_asset_costs_table_works_an_annual_cost_back_at_the_real_rate(
    client, install_network
):
    n = net()
    n.generators.loc["typed", "discount_rate"] = float("nan")
    install_network(n)
    r = client.put(URL, json={"discount_rate": 0.07, "inflation_rate": 0.02})
    assert r.status_code == 200, r.text
    assets = client.get("/api/network/asset_costs").json()["assets"]
    (part,) = next(a for a in assets if a["name"] == "typed")["parts"]
    assert part["upfront_per_unit"] == pytest.approx(90 / crf(REAL, 25))


def test_one_asset_with_an_unusable_rate_leaves_the_other_asset_costs(
    client, install_network
):
    n = net()
    n.add("Generator", "other", bus=n.buses.index[0], capital_cost=90.0, lifetime=25.0)
    n.generators.loc["typed", "discount_rate"] = 0.01
    install_network(n)
    r = client.put(URL, json={"discount_rate": 0.07, "inflation_rate": 0.02})
    assert r.status_code == 200, r.text
    r = client.get("/api/network/asset_costs")
    assert r.status_code == 200, r.text
    rows = {a["name"]: a for a in r.json()["assets"]}
    typed = rows["typed"]
    assert (typed["parts"], typed["upfront_per_unit"]) == ([], None)
    assert typed["upfront_total"] is None
    assert typed["capital_cost"] == 90
    assert "1 %" in typed["upfront_error"] and "2 %" in typed["upfront_error"]
    assert rows["other"]["upfront_error"] is None
    assert rows["other"]["upfront_per_unit"] == pytest.approx(90 / crf(REAL, 25))


def test_the_campus_library_annualises_at_the_real_rate():
    from services.campus_electrical_service import _project_rate

    assert _project_rate(cfg()) == pytest.approx(REAL)
    assert _project_rate(cfg(annuity_rate_basis="nominal")) == 0.07


def test_making_rates_real_without_inflation_writes_nothing():
    n = net()
    n.storage_units.loc["bat", "capital_cost"] = 1.0
    before = columns(n)
    PC.make_rates_real(n, cfg(inflation_rate=0.0))
    assert_same(before, columns(n))


# ── a dispatch contract over two periods ──────────────────────────────────


def test_a_dispatch_contract_is_charged_in_money_of_the_first_period_and_the_rows_add_up():
    from services.commercial.cost_rows import commercial_cost_terms

    n, commercial = _staged_ppa_site()
    config = PPA._solve(
        n, commercial, multi_investment_periods=True, inflation_rate=0.02
    )
    gap, rows = PPA._rows(n, config)
    assert abs(gap) < 1e-6
    w = n.snapshot_weightings.objective * 10.0
    paid = (w * n.generators_t.p["pv"] * 10.0).groupby(level=0).sum()
    want = paid[2030] + paid[2040] / 1.02**10
    assert paid[2040] > 0
    assert rows["ppa_settlement"] == pytest.approx(want, rel=1e-9)
    block = commercial_cost_terms(n, commercial)["block"]
    assert block["ppa_settlement_money_year"] == 2030
    assert (
        n.generators_t["ic_ppa_price"]["pv"] == 10.0
    ).all()  # the contract's own price stays nominal


def test_nothing_is_deflated_on_the_nominal_basis_or_for_a_network_solved_before():
    from services.commercial.lp_bindings import META_PPA, ppa_lp_prices

    n, commercial = _staged_ppa_site()
    PPA._solve(
        n,
        commercial,
        multi_investment_periods=True,
        inflation_rate=0.02,
        annuity_rate_basis="nominal",
    )
    assert "inflation" not in n.meta[META_PPA]
    frame = n.generators_t["ic_ppa_price"]
    pd.testing.assert_frame_equal(ppa_lp_prices(n, frame), frame, check_exact=True)


# ── the finance step ──────────────────────────────────────────────────────


def test_the_terminal_value_of_a_fixed_design_does_not_move():
    """Out of this change on purpose (issue 02): it still reads the stated rate."""
    from services.finance.case import LpBasis
    from services.finance.replacements import remaining_life_terms
    from services.finance.timeline import build_timeline

    def terms(lp):
        case = FS._case(
            parts=(FS.AssetPart("all", 500.0, 8.0),),
            lp=lp,
            fin_over={
                "replacement_rule": "part_lifetimes",
                "terminal_value": FS.TerminalValueRule(method="remaining_life_annuity"),
            },
        )
        return remaining_life_terms(case, build_timeline(case))

    assert (
        terms(LpBasis(0.07))
        == terms(LpBasis(0.07, 0.02))
        == terms(LpBasis(0.07, 0.02, annuity_rate_basis="nominal"))
    )


def test_a_stored_finance_case_keeps_its_key_unless_the_real_rate_changed_the_sizing():
    from services.finance.case import LpBasis
    from services.results.finance_case import _canon

    assert "annuity_rate_basis" not in _canon(LpBasis(0.07, 0.0))
    assert "annuity_rate_basis" not in _canon(
        LpBasis(0.07, 0.02, annuity_rate_basis="nominal")
    )
    assert _canon(LpBasis(0.07, 0.02))["annuity_rate_basis"] == "real"


@pytest.mark.parametrize("tid", NINE)
def test_a_template_as_stored_before_keeps_its_solve_key(tid):
    from services.reliability_goal import goal_free_config

    before = {
        k: v
        for k, v in T.solver_config(tid).items()
        if k not in ("inflation_rate", "annuity_rate_basis")
    }
    assert "annuity_rate_basis" not in goal_free_config(load(**before))


def test_a_guided_study_is_real_throughout():
    """Its ledger states a real rate: no inflation in the sizing, none in the finance inputs."""
    from services.finance.case import LpBasis
    from services.finance.engine import rate_legs
    from tests.test_finance_engine import _case

    fin = _case(fin_over={"price_basis": "real", "inflation": None}).inputs
    assert set(rate_legs(fin, LpBasis(0.07, 0.0)).values()) == {"ok"}
    assert SolverConfig(discount_rate=0.07).annuity_rate_basis == "real"
    assert np.isclose(PC.rates_in_force(SolverConfig(discount_rate=0.07)).real(), 0.07)


def test_a_refused_basis_is_named_in_short():
    from routers.projects import _stored_rates_problem

    text = _stored_rates_problem(
        {"discount_rate": 0.07, "annuity_rate_basis": "foo" * 100}
    )
    assert text.endswith("(got " + ("foo" * 100)[:40] + ")")


def test_a_contract_record_with_a_text_inflation_is_not_established():
    from services.commercial import lp_bindings as L
    from services.commercial.cost_rows import commercial_cost_terms

    n = pypsa.Network()
    n.set_investment_periods([2030, 2035])
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2035], pd.date_range("2030", periods=2, freq="h")]
        )
    )
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b")
    n.generators_t.p = pd.DataFrame({"g": 1.0}, index=n.snapshots)
    n.generators_t[L.PPA_PRICE_ATTR] = pd.DataFrame({"g": 10.0}, index=n.snapshots)
    n.meta[L.META_PPA] = {"generators": ["g"], "inflation": 0.02}
    assert commercial_cost_terms(n, None)["block"]["ppa_settlement"] == pytest.approx(
        20 + 20 / 1.02**5
    )
    n.meta[L.META_PPA]["inflation"] = "2 %"
    terms = commercial_cost_terms(n, None)
    assert terms["block"]["ppa_settlement"] is None
    assert "ppa_settlement_not_established" in terms["flags"]
    assert terms["items"] == []
