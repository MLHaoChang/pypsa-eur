# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC study chain 61: every candidate a data-centre study offers is in the investment case like the genset it competes
with, and a built asset that no owner entry names is said with its cost, never left out silently."""

import copy
import dataclasses
import json
import pathlib

import pytest

import project_templates.eh_templates as T
from models.flex_archetypes import DataCentreLoadSpec
from services.finance.without_owner import without_owner_flag, without_owner_words
from services.results.finance_case import _unowned_entries, owner_assets_digest
from tests.test_finance_case_adapter import COD
from tests.test_finance_case_extra_assets import _ext
from tests.test_finance_case_storage_and_meters import (
    _build,
    _commercial,
    _fin,
    _single_owner,
    _site,
)
from tests.test_value_flow_reconciliation import _solve

SINGLE, STAGED = "eh_datacenter", "eh_datacenter_staged"
CANDIDATES = {
    "ccgt": {"ccgt_candidate": True},
    "scgt": {"scgt_candidate": True},
    "fuel_cell": {"fuel_cell_candidate": "sofc"},
}


def _spec(tid, **toggles):
    return DataCentreLoadSpec.model_validate({**T.dc_load_preset(tid), **toggles})


def _settings(tmp_path, tid, **toggles):
    T.write_sidecars(tmp_path, tid, load_spec=_spec(tid, **toggles))
    return json.loads((tmp_path / T.SOLVER_FILE).read_text())


def _names(tid, unit):
    if tid == SINGLE:
        return [f"{unit}_new"]
    return [f"{unit}_new_{y}" for y in T.NATIVE_PLANNING[tid].years]


# ── every candidate is owned like the genset ───────────────────────────────


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
@pytest.mark.parametrize("unit", list(CANDIDATES))
def test_a_candidate_has_the_gensets_owner_dates_ageing_and_write_off(
    tmp_path, tid, unit
):
    cfg = _settings(tmp_path, tid, **CANDIDATES[unit])
    fin, owners = (
        cfg["finance"],
        {
            (o["component"], o["asset_id"]): o["owner"]
            for o in cfg["commercial"]["value_flows"]["asset_owners"]
        },
    )
    for name, genset in zip(_names(tid, unit), _names(tid, "genset")):
        assert owners[("Generator", name)] == owners[("Generator", genset)] == "site"
        # The staged case reads the start from the build year, for the genset too.
        assert fin["cod_by_asset"].get(name) == fin["cod_by_asset"].get(genset)
        assert fin["degradation_by_asset"][name] == 0.0
        assert (
            fin["depreciation_class_by_asset"][name]
            == fin["depreciation_class_by_asset"][genset]
            == "afa_19"
        )
    assert (tid == SINGLE) == (f"{unit}_new" in fin["cod_by_asset"])
    for field in (
        "cod_by_asset",
        "degradation_by_asset",
        "depreciation_class_by_asset",
    ):
        assert cfg["finance_assumed"][field]["value"] == fin[field]


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_generator_only_the_study_offers_needs_no_line_of_its_own(tid, monkeypatch):
    """The next candidate cannot be forgotten: it is read from the build, not from a list."""
    build = T.BUILDERS[tid]

    def with_another(planning=None, load_spec=None):
        n = build(planning=planning, load_spec=load_spec)
        if load_spec is not None:
            n.add("Generator", "microturbine_new", bus=n.buses.index[0], carrier="gas")
        return n

    monkeypatch.setitem(T.BUILDERS, tid, with_another)
    cfg = T._with_candidates_owned(T.solver_config(tid), tid, None, _spec(tid))
    assert "microturbine_new" in [
        o["asset_id"] for o in cfg["commercial"]["value_flows"]["asset_owners"]
    ]


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_study_without_candidates_keeps_its_settings(tid):
    shipped = T.solver_config(tid)
    assert T._with_candidates_owned(shipped, tid, None, None) == shipped
    assert T._with_candidates_owned(shipped, tid, None, _spec(tid)) == shipped


def test_without_a_genset_owner_the_candidate_stays_unowned_but_ages():
    """An owner is never guessed; the case names the built unit instead."""
    cfg = copy.deepcopy(T.solver_config(SINGLE))
    vf = cfg["commercial"]["value_flows"]
    vf["asset_owners"] = [
        o for o in vf["asset_owners"] if o["asset_id"] != "genset_new"
    ]
    got = T._with_candidates_owned(
        cfg, SINGLE, None, _spec(SINGLE, **CANDIDATES["scgt"])
    )
    assert got["commercial"] == cfg["commercial"]
    assert got["finance"]["degradation_by_asset"]["scgt_new"] == 0.0
    assert "scgt_new" not in got["finance"]["cod_by_asset"]


def test_settings_that_lack_the_finance_tables_are_read_as_empty_ones():
    ccgt, plain = _spec(SINGLE, **CANDIDATES["ccgt"]), _spec(SINGLE)
    for cfg in ({"solver": "highs"}, {"finance": {}}):
        assert T._with_candidates_owned(cfg, SINGLE, None, ccgt) == cfg
    cfg = {"finance": {"inflation": 0.02}}
    assert T._with_candidates_owned(cfg, SINGLE, None, plain) == cfg
    got = T._with_candidates_owned(cfg, SINGLE, None, ccgt)
    assert got["finance"]["degradation_by_asset"] == {"ccgt_new": 0.0}
    assert "commercial" not in got
    owners = [{"asset_id": "genset_new", "component": "Generator", "owner": "site"}]
    cfg["commercial"] = {"value_flows": {"asset_owners": owners}}
    got = T._with_candidates_owned(cfg, SINGLE, None, ccgt)
    assert not got["finance"]["cod_by_asset"]
    assert [o["owner"] for o in got["commercial"]["value_flows"]["asset_owners"]] == [
        "site",
        "site",
    ]


def test_a_removed_candidate_takes_its_start_date_with_it():
    from services import dc_candidates as C

    on = T._with_candidates_owned(
        T.solver_config(SINGLE), SINGLE, None, _spec(SINGLE, **CANDIDATES["ccgt"])
    )
    on["finance"]["cod_by_asset"]["genset_1"] = "2031-01-01"  # the user's own edit
    off = C.finance(on, T, SINGLE, None, _spec(SINGLE), ["ccgt_candidate"])
    assert "ccgt_new" in on["finance"]["cod_by_asset"]
    assert "ccgt_new" not in json.dumps(off)
    assert off["finance"]["cod_by_asset"]["genset_1"] == "2031-01-01"


# ── a built asset without an owner is named ────────────────────────────────


def _case(unowned=("pv",), change=None, extras=(), **fin):
    n = _site()
    if change:
        change(n)
    vf = _single_owner(n)
    vf["asset_owners"] = [o for o in vf["asset_owners"] if o["asset_id"] not in unowned]
    n, cfg = _solve(n, _commercial(vf))
    if extras:
        import routers.results as R
        from services.results.finance_case import build_finance_case

        return (
            n,
            cfg,
            build_finance_case(
                n, cfg, _fin(**fin), result_df=R._result_df, extra_assets=extras
            ),
        )
    return n, cfg, _build(n, cfg, _fin(**fin))


def _said(case):
    return [f for f in case.flags if f.startswith("built_without_owner")]


@pytest.mark.live_solve
def test_a_built_asset_without_an_owner_is_named_with_its_cost(reset_backend):
    _n, _cfg, case = _case(currency="EUR")
    assert "pv" not in {a.name for a in case.assets}  # its 2 MW × 800,000 are left out
    assert _said(case) == ["built_without_owner:pv:EUR:1600000"]


@pytest.mark.live_solve
def test_an_owned_site_names_nothing(reset_backend):
    n, cfg, case = _case(unowned=())
    assert _said(case) == []
    # A grid-side plant cannot be owned, so its cost is no gap in the owner's case.
    n.generators.loc["grid_supply", "overnight_cost"] = 500_000.0
    assert _said(_build(n, cfg)) == []


@pytest.mark.live_solve
def test_an_asset_that_was_not_built_or_costs_nothing_is_not_named(reset_backend):
    def dear(n):
        n.generators.loc["pv", "p_nom_extendable"] = True
        n.generators.loc["pv", "p_nom_max"] = 2.0
        n.generators.loc["pv", "overnight_cost"] = 1e9

    n, cfg, case = _case(change=dear)
    assert n.generators.at["pv", "p_nom_opt"] < 1e-3 and _said(case) == []
    assert _unowned_entries(n, cfg.commercial) == []

    def free(n):
        n.generators.loc["pv", "overnight_cost"] = 0.0

    n, cfg, case = _case(change=free)
    assert _said(case) == [] and _unowned_entries(n, cfg.commercial) == []
    # A part's lifetime or upkeep share is no price.
    n.generators.loc["pv", ["inv_stack_lifetime", "inv_stack_fom_share"]] = [10.0, 0.5]
    assert _unowned_entries(n, cfg.commercial) == []


@pytest.mark.live_solve
def test_a_cost_known_only_per_year_is_named_without_an_amount(reset_backend):
    """A capital cost can hold fixed O&M too, so no purchase cost is read from it (rule C12)."""

    def yearly(n):
        n.generators.loc["pv", "overnight_cost"] = float("nan")
        n.generators.loc["pv", "capital_cost"] = 70_000.0

    assert _said(_case(change=yearly)[2]) == ["built_without_owner:pv:EUR:"]


@pytest.mark.live_solve
def test_an_element_the_grid_study_buys_is_not_named_again(reset_backend):
    def link(n):
        n.add("Bus", "it", carrier="AC")
        n.add(
            "Link", "T: 1", bus0="site", bus1="it", p_nom=10.0, carrier="AC",
            overnight_cost=100_000.0, lifetime=40.0, discount_rate=0.07,
        )  # fmt: skip

    drawn = dataclasses.replace(_ext(name="campus:TR#1"), stands_for=("T: 1",))
    assert _said(_case(("T: 1",), link)[2]) == ["built_without_owner:T: 1:EUR:1000000"]
    assert _said(_case(("T: 1",), link, (drawn,))[2]) == []


@pytest.mark.live_solve
def test_an_asset_that_is_not_the_owners_to_buy_is_not_named(reset_backend):
    n, cfg, case = _case()
    assert _said(case)
    # A plant whose seller is outside the site is the seller's.
    vf = cfg.commercial["value_flows"]
    ppa = {
        "id": "ppa", "type": "ppa", "kind": "pay_as_produced", "buyer": "site", "seller": "Solar BV",
        "asset_ids": ["pv"], "price": 50.0, "tenor_years": 10,
    }  # fmt: skip
    theirs = {
        **cfg.commercial,
        "contracts": [ppa],
        "value_flows": {**vf, "externals": [*vf["externals"], "Solar BV"]},
    }
    named = [{"component": "Generator", "asset_id": "pv"}]
    assert _unowned_entries(n, cfg.commercial) == named
    assert _unowned_entries(n, theirs) == []
    # What the site sells itself is still the site's, under a PPA or a CfD.
    cfd = {"id": "cfd", "type": "cfd", "strike": 50.0, "tenor_years": 10,
           "asset_ids": ["pv"], "generator_owner": "site", "counterparty": "Solar BV"}  # fmt: skip
    for own in ({**ppa, "seller": "site", "buyer": "Solar BV"}, cfd):
        assert _unowned_entries(n, {**theirs, "contracts": [own]}) == named


@pytest.mark.live_solve
def test_a_case_that_compares_with_no_site_says_only_the_cost(reset_backend):
    """A developer's case is its total cash, so the savings do not stand on two sides."""
    import routers.results as R
    from services.results.finance_case import build_finance_case

    n = _site()
    vf = _single_owner(n)
    dev = {"id": "developer", "name": "Dev", "role": "developer"}
    vf["participants"] = [*vf["participants"], dev]
    vf["asset_owners"] = [
        {"component": "Generator", "asset_id": "pv", "owner": "developer"}
    ]
    n, cfg = _solve(n, _commercial(vf))
    fin = _fin(cod_by_asset={"pv": COD}, degradation_by_asset={"pv": 0.0})
    case = build_finance_case(n, cfg, fin, owner="developer", result_df=R._result_df)
    assert case.counterfactual == ()
    (flag,) = _said(case)
    assert flag.startswith("built_without_owner_total:bess:")
    assert "NPV" not in without_owner_words([flag])


@pytest.mark.live_solve
def test_a_meter_link_without_a_cost_of_its_own_is_not_named(reset_backend):
    def yearly(n):
        n.links.loc["import", "capital_cost"] = 50_000.0

    assert _said(_case(("import",), yearly)[2]) == []

    def bought(n):
        n.links.loc["import", "overnight_cost"] = 1_000.0

    assert _said(_case(("import",), bought)[2]) == [
        "built_without_owner:import:EUR:10000"
    ]


def test_an_asset_in_service_in_no_period_is_not_named():
    n = _site()
    cfg = _commercial(_single_owner(n))
    cfg["value_flows"]["asset_owners"] = [
        o for o in cfg["value_flows"]["asset_owners"] if o["asset_id"] != "pv"
    ]
    assert _unowned_entries(n, cfg)
    n.generators.loc["pv", "active"] = False
    assert _unowned_entries(n, cfg) == []

    n.generators.loc["pv", "active"] = True
    n.generators.loc["pv", ["build_year", "lifetime"]] = [2000, 25.0]
    n.set_investment_periods([2030, 2040])
    assert _unowned_entries(n, cfg) == []  # gone before the first period
    n.generators.loc["pv", "build_year"] = 2010
    assert _unowned_entries(n, cfg)


@pytest.mark.live_solve
def test_a_stored_case_that_left_one_out_reads_out_of_date(reset_backend):
    """The digest behind "out of date" covers the asset the case names, and only then."""
    n, cfg, _case_ = _case()
    whole = _commercial(_single_owner(n))
    entries = [
        o
        for o in cfg.commercial["value_flows"]["asset_owners"]
        if o["asset_id"] != "pv"
    ]
    before = owner_assets_digest(n, cfg.commercial)
    n.generators.loc["pv", "overnight_cost"] = 900_000.0
    assert owner_assets_digest(n, cfg.commercial) != before
    # Without a readable commercial config no case can be built, so nothing is added.
    unreadable = {"value_flows": {"asset_owners": entries}}
    a = owner_assets_digest(n, unreadable)
    n.generators.loc["pv", "overnight_cost"] = 950_000.0
    assert owner_assets_digest(n, unreadable) == a
    none = {"value_flows": {"asset_owners": []}}
    assert owner_assets_digest(n, {"value_flows": {}}) == owner_assets_digest(n, none)
    owned = owner_assets_digest(n, whole)
    n.generators.loc["grid_supply", "overnight_cost"] = 1.0
    assert owner_assets_digest(n, whole) == owned


@pytest.fixture
def campus(reset_backend, monkeypatch, tmp_path):
    """The staged campus with one candidate on free fuel (so it is built), solved as the investment-case route
    solves it, and its case; ``settings`` may change the written solver settings."""
    import pathlib
    import queue
    import threading

    import routers.results as R
    import routers.simulation as sim_router
    from models.finance import FinanceInputs
    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService
    from services.results.finance_case import build_finance_case
    from services.solver import island
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    def run(unit, settings=lambda cfg: cfg):
        isl = load_island_config(
            pathlib.Path(T.__file__).resolve().parent / STAGED / SIDECAR_NAME
        )
        isl["cuts"] = []
        monkeypatch.setattr(island, "load_project_island", lambda: isl)
        n = T.BUILDERS[STAGED](load_spec=_spec(STAGED, **CANDIDATES[unit]))
        for col in (
            "marginal_cost",
            "stand_by_cost",
            "start_up_cost",
            "fuel_price",
            "om_cost_per_mwh",
        ):
            if col in n.generators:
                n.generators.loc[_names(STAGED, unit), col] = 0.0
        install_network_into_backend(n)
        cfg = _solver_config_from_dict(
            settings(_settings(tmp_path, STAGED, **CANDIDATES[unit]))
        )
        sim_router._state["solver_config"] = cfg
        n = PyPSAService.get_network()
        state: dict = {}
        status, cond = run_simulation(
            cfg,
            n,
            PyPSAService.get_lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **k: state.update(k),
        )
        assert status in ("ok", "optimal"), (status, cond)
        return n, build_finance_case(
            n,
            cfg,
            FinanceInputs.model_validate(cfg.finance),
            result_df=R._result_df,
            lost_load=state.get("last_lost_load"),
        )

    return run


@pytest.mark.live_solve
@pytest.mark.parametrize("unit", list(CANDIDATES))
def test_the_case_buys_the_candidate_it_built(campus, unit):
    n, case = campus(unit)
    built = n.generators.loc[_names(STAGED, unit), "p_nom_opt"].loc[lambda mw: mw > 1.0]
    assert len(built)
    cost = {a.name: a.overnight_cost for a in case.assets}
    for name, mw in built.items():
        assert cost[name] > 100_000.0 * mw  # every pack price is far above it
    assert _said(case) == []


@pytest.mark.live_solve
def test_a_project_made_before_names_the_turbine_it_left_out(campus):
    """A project saved with the turbine on and no owner for it keeps its settings; its case says what is missing."""

    def before(cfg):
        vf = cfg["commercial"]["value_flows"]
        vf["asset_owners"] = [
            o for o in vf["asset_owners"] if not o["asset_id"].startswith("scgt_new")
        ]
        return cfg

    n, case = campus("scgt", before)
    gens = n.generators.loc[_names(STAGED, "scgt")]
    built = gens[gens.p_nom_opt > 1e-3]
    want = (built.p_nom_opt * built.overnight_cost).round()
    assert len(want)
    assert _said(case) == [
        f"built_without_owner:{g}:EUR:{cost:.0f}" for g, cost in want.items()
    ]


# ── the sentence, in the exports ───────────────────────────────────────────


WORDS = json.loads(
    (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/test/fixtures/builtWithoutOwner.json"
    ).read_text()
)


@pytest.mark.parametrize("case", WORDS, ids=lambda c: str(len(c["flags"])))
def test_the_sentence_is_the_pages_own(case):
    """The page's test reads the same file, so the page and the exports cannot part."""
    assert without_owner_words(case["flags"]) == case["text"]


@pytest.mark.parametrize("flags", [None, 5, "built_without_owner:x:EUR:5", {"a": 1}])
def test_flags_that_are_no_list_say_nothing(flags):
    assert without_owner_words(flags) is None


def test_a_cost_without_a_finite_value_is_left_empty():
    """Size times an entered cost can overflow; the case still names the asset."""
    for cost in (float("inf"), float("nan")):
        assert without_owner_flag("x", "EUR", cost) == "built_without_owner:x:EUR:"


@pytest.mark.parametrize("flags", [5, *(c["flags"] for c in WORDS[-7:])])
def test_damaged_flags_of_a_stored_report_stop_no_reader(flags):
    """A stored report can come from an imported project."""
    from docx import Document

    from services.chat_tools import _ic_summary
    from services.reports.chapters import investment_disclosures, investment_payload

    said = without_owner_words(flags)
    payload = investment_payload(_report(flags))
    assert payload.get("without_owner") == said
    for line in investment_disclosures(payload):
        Document().add_paragraph(line)
    if isinstance(flags, list):  # its own list of all flags reads nothing else
        assert _ic_summary({}, _report(flags)).get("purchases_left_out") == said
    (said or "").encode("utf-8")


def test_the_flag_holds_a_name_with_a_colon_and_a_whole_amount():
    assert without_owner_flag("a:b", "EUR", 11_627_898.4) == (
        "built_without_owner:a:b:EUR:11627898"
    )
    assert without_owner_flag("pv", None, None) == "built_without_owner:pv::"


def _report(flags):
    return {
        "npv_at_wacc": 1.0,
        "sections": {"project": {"status": "ok", "payload": {"flags": flags}}},
    }


def test_the_word_report_and_the_assistant_say_it():
    from services.chat_tools import _ic_summary
    from services.reports.chapters import investment_disclosures, investment_payload

    flag = without_owner_flag("scgt_new", "EUR", 5.0)
    said = without_owner_words([flag])
    payload = investment_payload(_report([flag]))
    assert f"Investment case: {said}" in investment_disclosures(payload)
    # A report without one keeps its payload, so its stored evidence stays current.
    assert "without_owner" not in investment_payload(_report(["not_built:x"]))
    # Many flags are cut for the assistant; this one is said beside the headlines.
    many = [f"cod_from_build_year:{'unit' * 20}_{i}" for i in range(40)]
    assert _ic_summary({}, _report([*many, flag]))["purchases_left_out"] == said
    assert "purchases_left_out" not in _ic_summary({}, _report(many))


def test_the_workbook_sheet_says_it():
    from openpyxl import Workbook

    from services.results_workbook.business_case import write_business_case_sheet

    flag, book = without_owner_flag("scgt_new", "EUR", 5.0), Workbook()
    write_business_case_sheet(
        book, {"basis": {"label": "b"}, "flags": [flag]}, {"stale": False}
    )
    rows = [r[:2] for r in book["Business case"].iter_rows(values_only=True)]
    assert ("Caveat", without_owner_words([flag])) in rows


def test_the_case_workbook_says_it_first():
    import io

    from openpyxl import load_workbook

    from services.finance.engine import run_case
    from services.finance.export_xlsx import build_workbook
    from services.finance.report import assemble_finance_sections
    from tests.test_finance_write_off_per_purchase import _case as finance_case

    flag = without_owner_flag("scgt_new", "EUR", 5.0)
    case = finance_case()
    case = dataclasses.replace(case, flags=(*case.flags, flag))
    book = load_workbook(
        io.BytesIO(build_workbook(assemble_finance_sections(run_case(case), case)))
    )
    caveats = [
        r[1] for r in book["Summary"].iter_rows(values_only=True) if r[0] == "Caveat"
    ]
    assert caveats[0] == without_owner_words([flag])
