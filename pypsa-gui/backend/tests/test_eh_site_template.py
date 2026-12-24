"""The generic site template ``eh_site`` (generic-site E2E, slice G1).

One parametrized site for anything that is not a data center: a site type
preset (industrial, commercial, hospital, campus, other) with every parameter
overridable. Each preset builds a multi-period plan that follows the staged
data center's rules, ships commercial and finance blocks that bind, and is
physically plausible: every stage's modelled peak is at or below the
connection energized in it, so the investment case's grid-only comparison
runs under its own connection (owner, Q1).
"""
from __future__ import annotations

import json
import pathlib
import queue
import sys
import threading
from datetime import date

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TPL_DIR = BACKEND / "project_templates"
sys.path.insert(0, str(TPL_DIR))
import eh_site as S  # noqa: E402
from services.asset_schema import provenance  # noqa: E402

TID = "eh_site"


@pytest.fixture(scope="module", params=S.SITE_TYPES)
def site(request):
    p = S.site_params({"site_type": request.param})
    return p, S.build_eh_site(p)


def _years(p):
    return [s["year"] for s in p["stages"]]


# ── 1. the build ────────────────────────────────────────────────────────────

def test_every_stage_peak_is_the_preset_peak_and_fits_the_energized_connection(site):
    p, n = site
    total = n.loads_t.p_set.sum(axis=1)
    cap = n.links_t["eh_energization_mw"]["grid_import"]
    for s in p["stages"]:
        y = s["year"]
        assert total.loc[y].max() == pytest.approx(s["peak_mw"], rel=1e-9)
        assert total.loc[y].max() <= cap.loc[y].min() + 1e-9
        assert cap.loc[y].max() <= n.links.at["grid_import", "p_nom"] + 1e-9


def test_periods_weigh_a_year_each_and_their_own_length(site):
    p, n = site
    years = _years(p)
    assert list(n.investment_periods) == years
    w = n.investment_period_weightings
    want = S.period_years(years, p["horizon_end"])
    assert w["years"].tolist() == [float(want[y]) for y in years]
    assert w["objective"].tolist() == [float(want[y]) for y in years]
    assert sum(want.values()) == p["horizon_end"] - years[0]
    for y in years:
        assert n.snapshot_weightings.objective.loc[y].sum() == pytest.approx(8760.0)
    assert (n.snapshot_weightings.stores == 1.0).all()


def test_one_candidate_per_period_that_outlives_the_horizon(site):
    p, n = site
    for name in S.candidate_names(p):
        y = int(name.rsplit("_", 1)[1])
        df = n.storage_units if name.startswith("bess") else n.generators
        assert df.at[name, "build_year"] == y and bool(df.at[name, "p_nom_extendable"])
        assert y + float(df.at[name, "lifetime"]) >= p["horizon_end"], name


def test_storage_cycles_within_each_period(site):
    """One representative week stands for several years: no state of charge
    is carried from one period into the next."""
    _p, n = site
    assert n.storage_units["cyclic_state_of_charge"].all()
    assert n.storage_units["cyclic_state_of_charge_per_period"].all()


def test_the_existing_site_is_sunk_and_the_poc_chain_is_loss_free(site):
    p, n = site
    for a in S.existing_assets(p):
        for frame in ("generators", "storage_units", "links"):
            df = getattr(n, frame)
            if a in df.index:
                assert df.at[a, "overnight_cost"] == 0.0, a
                cls = {"generators": "Generator", "storage_units": "StorageUnit", "links": "Link"}
                stamp = provenance.get(n, cls[frame], a)["overnight_cost"]
                # the template's assumption, a code default: never the pack price, never user-set
                assert (stamp["status"], stamp["source"]) == ("default", S.SUNK_COST_SOURCE), a
    assert n.links.at["grid_import", "efficiency"] == 1.0
    assert n.links.at["critical_feeder", "efficiency"] == 1.0
    # the PoC meter link stays untyped (not an investment)
    assert n.links.at["grid_import", "overnight_cost"] != n.links.at["grid_import",
                                                                     "overnight_cost"]


def test_the_tags_make_it_an_energy_hub(site):
    p, n = site
    assert n.buses.index[n.buses.eh_poc].tolist() == ["grid"]
    assert n.buses.index[n.buses.eh_critical].tolist() == ["critical"]
    assert n.links.at["grid_import", "eh_role"] == "grid_import"
    assert n.loads.at["critical_load", "bus"] == "critical"
    # SCR at the PoC passes (the connection is not SCR-weak)
    assert n.buses.at["grid", "eh_sk_mva"] / n.buses.at["grid", "eh_ibr_mva"] > 3.0


def test_the_island_sidecar_is_valid_and_its_blocks_cover_the_critical_peak(site):
    from services.adequacy.island_config import validate

    p, _n = site
    isl = S.island_config(p)
    assert isl is not None                             # every preset has a UPS
    checked = validate(isl)
    from gridspine.schema.island import check_island

    check_island(checked, p["critical_share"] * p["stages"][-1]["peak_mw"])
    assert isl["units"]["ups_battery"]["it_load"] == ["critical_load"]
    for name in S.candidate_names(p):
        assert name in isl["units"], name


def test_a_hospital_starts_its_gensets_within_ten_seconds():
    isl = S.island_config(S.site_params({"site_type": "hospital"}))
    gens = [u for u in isl["units"].values() if u["kind"] == "genset"]
    assert gens and all(u["start_s"]["value"] + u["sync_s"]["value"] <= 10.0 for u in gens)


# ── 2. the parameters ───────────────────────────────────────────────────────

def test_a_stage_above_its_energized_connection_is_refused_naming_the_shortfall():
    with pytest.raises(S.SiteParamsError) as exc:
        S.site_params({"site_type": "hospital",
                       "energization": [{"year": 2027, "mw": 8.0}, {"year": 2030, "mw": 4.5},
                                        {"year": 2035, "mw": 8.0}]})
    msg = str(exc.value)
    assert "stage 2030" in msg and "short by 0.5 MW" in msg


def test_a_peak_above_the_connection_is_refused():
    with pytest.raises(S.SiteParamsError, match="stage 2035.*short by 2 MW"):
        S.site_params({"site_type": "industrial", "connection_mw": 13.0,
                       "stages": [{"year": 2027, "peak_mw": 8.0},
                                  {"year": 2035, "peak_mw": 15.0}]})


@pytest.mark.parametrize("raw, field", [
    ({"site_type": "spaceport"}, "site_type"),
    ({"peak": 3}, "peak"),
    ({"stages": []}, "stages"),
    ({"stages": [{"year": 2030, "peak_mw": 5}, {"year": 2027, "peak_mw": 6}]}, "stages"),
    ({"existing": {"gensets": {"count": 20}}}, "existing.gensets.count"),
    ({"existing": {"ups": {"mw": 1.0}}}, "existing.ups.mw"),
    ({"existing": {"ups": {"minutes": 5.0}}}, "existing.ups.minutes"),
    ({"critical_share": 0}, "critical_share"),
    ({"load_profile": "brewery"}, "load_profile"),
])
def test_bad_parameters_are_refused_naming_the_field(raw, field):
    with pytest.raises(S.SiteParamsError, match=field.replace(".", r"\.")) as exc:
        S.site_params(raw)
    assert exc.value.field == field


def test_overrides_lay_over_the_preset():
    p = S.site_params({"site_type": "hospital", "connection_mw": 10.0,
                       "stages": [{"year": 2028, "peak_mw": 7.0}],
                       "existing": {"pv_mw": 0.0}, "candidates": {"pv": {"enabled": False}}})
    assert p["existing"]["gensets"]["count"] == 3                    # from the preset
    # the UPS follows the critical load it protects unless it is set
    assert p["existing"]["ups"]["mw"] == pytest.approx(1.1 * 0.5 * 7.0)
    assert p["energization"] == [{"year": 2028, "mw": 10.0}]
    n = S.build_eh_site(p)
    assert list(n.investment_periods) == [2028]
    assert "site_pv" not in n.generators.index
    assert not any(g.startswith("pv_new") for g in n.generators.index)
    assert S.site_params(p) == p                                     # idempotent


# ── 3. the commercial and finance blocks ───────────────────────────────────

def _no_ref(ref):
    raise AssertionError(f"the template's commercial config names a Library ref: {ref!r}")


def test_the_commercial_block_binds_unchanged_and_the_finance_inputs_validate(site):
    from models.commercial import CommercialConfig
    from models.finance import FinanceInputs
    from services.commercial import binding

    p, n = site
    cfg = S.solver_config(p, n)
    parsed = CommercialConfig.model_validate(cfg["commercial"])
    assert parsed.poc_link == "grid_import" and parsed.import_tariff is not None
    assert binding.bind_commercial(n, parsed, project_dir=None, resolve_ref=_no_ref,
                                   resolve_item=_no_ref) == cfg["commercial"]
    owned = {o["asset_id"] for o in cfg["commercial"]["value_flows"]["asset_owners"]}
    assert set(S.existing_assets(p)) | set(S.candidate_names(p)) <= owned
    fin = FinanceInputs.model_validate(cfg["finance"])
    assert cfg["finance"] == fin.model_dump(mode="json")
    first = _years(p)[0]
    assert fin.cod_by_asset == {a: date(first, 1, 1) for a in S.existing_assets(p)}
    assert first + fin.analysis_years == p["horizon_end"]
    assert fin.wacc_nominal == cfg["discount_rate"]
    assert cfg["multi_investment_periods"] and cfg["island_constraints"]


def test_the_ledger_states_the_assumptions():
    meta = S.template_meta(S.site_params({"site_type": "industrial"}))
    items = {r["item"]: r for r in meta["ledger"]}
    assert "industrial_two_shift" in items["load shape"]["note"]
    assert "PF 0.98" in items["power factor and load damping"]["value"]
    assert "gridspine" not in str(items["power factor and load damping"])
    assert "solar-rooftop.investment.overnight" in items["PV candidate"]["note"]
    assert "not modelled" in items["PoC and feeder losses"]["note"]
    assert items["import tariff"]["source"] == "synthetic"
    assert meta["site_type"] == "industrial" and meta["recommended_archetype"] == "weak_flexible"
    assert meta["site_type_label"] == "Industrial plant"
    assert [r["peak_mw"] for r in meta["projected_load"]] == [8.0, 12.0, 15.0]


def test_the_pv_ledger_row_is_the_pack_row_the_candidate_is_priced_at(site):
    """The ledger's figure and the candidate's cost both come from the pack's values.csv
    row, read here from the file, not copied from the template (#1379)."""
    import csv

    p, n = site
    if not p["candidates"]["pv"]["enabled"]:
        pytest.skip("no PV candidate")
    path = (BACKEND / "services/library/defaults_pack/versions" / S.PACK_VERSION / "values.csv")
    with path.open(newline="") as f:
        row = next(r for r in csv.DictReader(f) if r["key"] == "solar-rooftop.investment.overnight")
    items = {r["item"]: r for r in S.template_meta(p)["ledger"]}
    assert f"{float(row['original_value']):.2f} {row['original_unit']}" in items["PV candidate"]["value"]
    assert row["money_year"] in items["PV candidate"]["value"]
    assert (row["original_unit"], row["unit"]) == ("EUR/kW_e", "EUR/MW")
    eur_per_mw = float(row["original_value"]) * 1000.0
    pv = [g for g in n.generators.index if g.startswith("pv_new")]
    assert pv and all(abs(n.generators.at[g, "overnight_cost"] - eur_per_mw) < 1e-3 for g in pv)


# ── 4. the route ────────────────────────────────────────────────────────────

def test_from_template_builds_the_site_from_the_body_and_binds_its_blocks(
        client, tmp_projects_dir):
    body = {"site_type": "hospital", "connection_mw": 10.0}
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "clinic"}, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == "clinic"
    assert r.json().get("solver_config_issues", []) == []
    p = S.site_params(body)
    cfg = client.get("/api/simulation/solver_config").json()
    want = S.solver_config(p)
    # An API read states the tariff's currency (`DE` → EUR; gridspine-library-eu 01 C2).
    tariff = {**want["commercial"]["import_tariff"], "currency": "EUR"}
    assert cfg["commercial"] == {**want["commercial"], "import_tariff": tariff}
    assert client.get("/api/simulation/finance").json()["finance"] == want["finance"]
    meta = client.get("/api/projects/clinic/eh_template")
    assert meta.status_code == 200, meta.text
    assert meta.json()["site_type"] == "hospital"
    assert meta.json()["pack_overrides"] == {"import_p_nom_mw": 10.0}
    # the fields the user set, told from the preset's defaults
    assert meta.json()["entered"] == ["connection_mw", "site_type"]


def test_from_template_without_a_body_uses_the_default_preset(client, tmp_projects_dir):
    r = client.post(f"/api/projects/from_template/{TID}")
    assert r.status_code == 200, r.text
    assert r.json()["imported"].startswith("Industrial plant Energy Hub")


def test_a_refused_site_creates_no_project(client, tmp_projects_dir):
    before = {row["name"] for row in client.get("/api/projects/").json()}
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "too_big"},
                    json={"site_type": "commercial", "connection_mw": 3.0})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["code"] == "site_params_invalid" and detail["field"] == "stages[2].peak_mw"
    assert "stage 2035" in detail["message"] and "short by 1 MW" in detail["message"]
    assert {row["name"] for row in client.get("/api/projects/").json()} == before


def test_other_templates_take_no_parameters(client, tmp_projects_dir):
    r = client.post("/api/projects/from_template/eh_microgrid", json={"site_type": "hospital"})
    assert r.status_code == 422


# ── 5. the plan solves and the investment case computes ────────────────────

@pytest.fixture
def solved_case(site, reset_backend, monkeypatch, tmp_path):
    """The site solved multi-period through run_simulation with its own
    solver settings (island rows from its sidecar), then the finance case."""
    import routers.results as R
    import routers.simulation as sim_router
    from models.finance import FinanceInputs
    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.finance.engine import run_case
    from services.pypsa_service import PyPSAService
    from services.results.finance_case import build_finance_case
    from services.solver import island as I
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    p, _n = site
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(S.island_config(p)))
    isl = load_island_config(tmp_path / SIDECAR_NAME)
    isl["cuts"] = []
    monkeypatch.setattr(I, "load_project_island", lambda: isl)

    install_network_into_backend(S.build_eh_site(p))
    cfg = _solver_config_from_dict(S.solver_config(p))
    sim_router._state["solver_config"] = cfg
    n = PyPSAService.get_network()
    state: dict = {}
    status, cond = run_simulation(cfg, n, PyPSAService.get_lock(), threading.Event(),
                                  queue.SimpleQueue(), state_update=lambda **k: state.update(k))
    assert status in ("ok", "optimal"), (p["site_type"], status, cond)
    case = build_finance_case(n, cfg, FinanceInputs.model_validate(cfg.finance),
                              result_df=R._result_df, lost_load=state.get("last_lost_load"))
    return p, n, case, run_case(case)


@pytest.mark.live_solve
def test_every_preset_solves_to_an_investment_case_against_a_feasible_grid_only_site(solved_case):
    p, n, case, r = solved_case
    first = _years(p)[0]
    assets = {a.name: a for a in case.assets}
    for a in S.existing_assets(p):
        assert a in assets and assets[a].overnight_cost == 0.0, a
    assert case.cod == date(first, 1, 1)
    # The grid-only comparison serves the load under the connection.
    assert "counterfactual_exceeds_connection" not in r.flags, r.flags
    assert not [f for f in r.flags if f.startswith("counterfactual_not_established")], r.flags
    assert r.op.status == {"operating": "ok", "capex": "ok", "terminal": "ok"}, r.op.reasons
    for k in ("project_pre_tax_npv",):
        assert r.metrics[k] is not None, (k, r.reasons)
    # Each storage unit ends every period where it started (cyclic per period).
    for su in n.storage_units.index:
        if float(n.storage_units.at[su, "p_nom_opt"]) <= 1e-6:
            continue
        for y in _years(p):
            soc = n.storage_units_t.state_of_charge[su].loc[y]
            disp = n.storage_units_t.p[su].loc[y]
            eta = (float(n.storage_units.at[su, "efficiency_store"]),
                   float(n.storage_units.at[su, "efficiency_dispatch"]))
            # soc_0 = soc_end + η_s·charge_0 − dispatch_0/η_d  (one-hour steps)
            p0 = float(disp.iloc[0])
            step = -p0 / eta[1] if p0 > 0 else -p0 * eta[0]
            assert float(soc.iloc[0]) == pytest.approx(float(soc.iloc[-1]) + step, abs=1e-3), (su, y)
    # The import never exceeds the energized connection.
    cap = n.links_t["eh_energization_mw"]["grid_import"]
    assert (n.links_t.p0["grid_import"] <= cap + 1e-4).all()


def test_the_assistant_creates_a_site_and_still_creates_the_other_templates(
        client, tmp_projects_dir):
    """The chat tool calls the route handler as a plain function: `params`
    must reach it as a value (a raw `Body` default would refuse every
    template), and the site's parameters must reach eh_site."""
    from harness import catalogue
    from services import chat_tools

    tool = next(t for t in catalogue.TOOLS if t["name"] == "create_project_from_template")
    assert "eh_site" in tool["input_schema"]["properties"]["template_id"]["enum"]
    assert "params" in tool["input_schema"]["properties"]
    create = chat_tools.DISPATCHERS["create_project_from_template"]
    assert create(template_id="eh_microgrid", new_name="chat_island")["imported"] == "chat_island"
    out = create(template_id=TID, new_name="chat_clinic", params={"site_type": "hospital"})
    assert out["imported"] == "chat_clinic" and out.get("solver_config_issues", []) == []
    meta = client.get("/api/projects/chat_clinic/eh_template").json()
    assert meta["site_type"] == "hospital" and meta["entered"] == ["site_type"]


def test_the_form_data_carries_every_preset_resolved(client, tmp_projects_dir):
    r = client.get("/api/projects/from_template/eh_site/form")
    assert r.status_code == 200, r.text
    form = r.json()
    assert [t["id"] for t in form["site_types"]] == list(S.SITE_TYPES)
    for t in S.SITE_TYPES:
        p = form["presets"][t]
        assert p == json.loads(json.dumps(S.site_params({"site_type": t})))
        assert p["existing"]["ups"]["mw"] > 0              # resolved, never None
        assert len(p["energization"]) == len(p["stages"])
    assert {lp["id"] for lp in form["load_profiles"]} == set(S.LOAD_PROFILES)
    assert form["bounds"]["max_stages"] == S.MAX_STAGES


def test_the_frontend_fixture_is_the_form_data():
    """The Guided form's tests run on `siteFormFixture.json`; it must be what
    the backend serves, or they test a form the user never sees. Regenerate
    with `json.dumps(eh_site.form_schema(), indent=1)`."""
    fixture = BACKEND.parent / "frontend/src/pages/hubDesign/siteFormFixture.json"
    assert json.loads(fixture.read_text()) == json.loads(json.dumps(S.form_schema()))


# ── grid-outage ride-through (owner decision: opt-in, default off) ──────────

@pytest.mark.parametrize("site_type, mwh", [
    ("commercial", 210.0), ("hospital", 1210.0), ("other", 810.0), ("industrial", None), ("campus", None)])
def test_a_diesel_site_comes_with_an_assumed_tank_of_72_h_at_full_power(site_type, mwh):
    """FUEL-TANK-2 (owner): 72 h x the standing gensets' MW x 2.8, rounded up to 10; gas comes by pipeline."""
    p = S.site_params({"site_type": site_type})
    req = S.island_config(p)["requirements"]
    row = [r for r in S.template_meta(p)["ledger"] if r["item"] == "fuel tank and delivery"]
    if mwh is None:
        assert "fuel_tank_mwh" not in req and "fuel_delivery_h" not in req and not row
        return
    g = p["existing"]["gensets"]
    assert g["count"] * g["unit_mw"] * 72 * 2.8 <= mwh < g["count"] * g["unit_mw"] * 72 * 2.8 + 10
    assert req["fuel_tank_mwh"] == {"value": mwh, "source": "assumed"}
    assert req["fuel_delivery_h"] == {"value": 72.0, "source": "assumed"}
    assert row[0]["source"] == "assumed" and f"{mwh:g} MWh" in row[0]["value"]


def test_the_tank_follows_a_critical_load_the_standing_gensets_cannot_carry():
    """1.5 MW critical against 1 MW of gensets: 1.5 x 72 x 2.8 = 302.4 MWh."""
    raw = {"site_type": "commercial", "critical_share": 0.5, "connection_mw": 12.0,
           "stages": [{"year": 2027, "peak_mw": 1.0}, {"year": 2030, "peak_mw": 3.0}]}
    assert S.fuel_tank_mwh(S.site_params(raw)) == 310.0


@pytest.mark.live_solve
def test_a_tank_that_lasts_asks_for_engines_and_a_small_one_leaves_the_plan_and_reads_missed():
    """GK A2: with an assumed tank that lasts, the engines alone carry the critical load, as with a real one. The
    cheaper plan of a tank that is too small is never shown as reached."""
    from services.adequacy.island_config import validate
    from services.solver import island as I  # noqa: N812

    p = S.site_params({"site_type": "other"})

    def planned(mwh, source="assumed"):
        n, island = S.build_eh_site(p), S.island_config(p)
        if mwh is None:
            del island["requirements"]["fuel_tank_mwh"]
        else:
            island["requirements"]["fuel_tank_mwh"] = {"value": mwh, "source": source}
        extra = I.island_extra_functionality(validate(island))
        assert n.optimize(solver_name="highs", multi_investment_periods=True, extra_functionality=extra) == ("ok", "optimal")
        return n.objective, I.fuel_if_assumed({"fuel": n._island_facts["fuel"]})

    without, small, enough, real = planned(None), planned(1.0), planned(810.0), planned(810.0, "datasheet")
    assert small[0] == pytest.approx(without[0], rel=1e-7)
    assert small[1].startswith("Missed, if the tank holds 1 MWh (assumed)")
    assert enough[0] > small[0] * 1.0005
    assert enough[0] == pytest.approx(real[0], rel=1e-7)
    assert enough[1].startswith("Reached, if the tank holds 810 MWh (assumed)")


def test_a_site_without_an_island_study_or_without_a_genset_lists_no_tank():
    """Without a UPS there is no island study, and without a genset nothing burns the fuel."""
    def has_row(p):
        return any(r["item"] == "fuel tank and delivery" for r in S.template_meta(p)["ledger"])

    none = S.site_params({"site_type": "commercial", "existing": {"ups": {"mw": 0.0}}})
    assert S.island_config(none) is None and not has_row(none)
    raw = {"site_type": "commercial", "existing": {"gensets": {"count": 0}}, "candidates": {"genset": {"enabled": False}}}
    assert S.fuel_tank_mwh(S.site_params(raw)) is None
    raw["candidates"]["genset"]["enabled"] = True
    assert S.fuel_tank_mwh(S.site_params(raw)) > 0


def test_ride_through_is_off_by_default_and_adds_the_seamless_scenario():
    p = S.site_params({"site_type": "industrial"})
    assert p["ride_through"] is False
    assert S.island_config(p)["requirements"]["scenarios"] == ["ups_bridged"]
    on = S.site_params({"site_type": "industrial", "ride_through": True})
    assert S.island_config(on)["requirements"]["scenarios"] == ["ups_bridged", "seamless"]
    row = {r["item"]: r for r in S.template_meta(on)["ledger"]}["grid-outage ride-through"]
    assert row["value"].startswith("on") and "ride-through off" in row["note"]
    assert "expected to cost more" in row["note"]
    # Off is the default and leaves the metadata as before (byte-identical).
    meta = S.template_meta(p)
    assert "ride_through" not in meta["params"]
    assert "grid-outage ride-through" not in {r["item"] for r in meta["ledger"]}


def test_ride_through_without_a_ups_studies_seamless_alone():
    p = S.site_params({"site_type": "industrial", "ride_through": True,
                       "existing": {"ups": {"mw": 0.0}}})
    isl = S.island_config(p)
    assert isl["requirements"]["scenarios"] == ["seamless"]
    assert "ups" not in json.dumps(isl).lower()          # no orphan UPS reference
    assert S.solver_config(p)["island_constraints"] is True
    from services.adequacy.island_config import validate

    validate(isl)                                         # the island validator accepts it
    row = {r["item"]: r for r in S.template_meta(p)["ledger"]}["grid-outage ride-through"]
    assert "no UPS" in row["value"]


@pytest.mark.parametrize("raw", [
    {"ride_through": "yes"},
    {"ride_through": True, "candidates": {"bess": {"enabled": False}}},
])
def test_ride_through_is_refused_without_a_battery_to_form_the_island(raw):
    with pytest.raises(S.SiteParamsError) as exc:
        S.site_params({"site_type": "industrial", **raw})
    assert exc.value.field == "ride_through"


def _solve_site(p, monkeypatch, tmp_path):
    import routers.simulation as sim_router
    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService
    from services.solver import island as I
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    (tmp_path / SIDECAR_NAME).write_text(json.dumps(S.island_config(p)))
    isl = load_island_config(tmp_path / SIDECAR_NAME)
    isl["cuts"] = []
    monkeypatch.setattr(I, "load_project_island", lambda: isl)
    install_network_into_backend(S.build_eh_site(p))
    cfg = _solver_config_from_dict(S.solver_config(p))
    sim_router._state["solver_config"] = cfg
    n = PyPSAService.get_network()
    state: dict = {}
    status, cond = run_simulation(cfg, n, PyPSAService.get_lock(), threading.Event(),
                                  queue.SimpleQueue(), state_update=lambda **k: state.update(k))
    assert status in ("ok", "optimal"), (status, cond)
    return n, cfg, state


@pytest.mark.live_solve
def test_a_ride_through_site_solves_and_costs_at_least_the_ups_bridged_plan(
        reset_backend, monkeypatch, tmp_path):
    import routers.results as R
    from models.finance import FinanceInputs
    from services.finance.breakeven import island_breakeven
    from services.finance.engine import run_case
    from services.results import baseline as Bl
    from services.results.finance_case import baseline_plan, build_finance_case

    n_off, _cfg, _s = _solve_site(S.site_params({"site_type": "industrial"}), monkeypatch,
                                  tmp_path)
    off = float(n_off.objective)
    n, cfg, state = _solve_site(S.site_params({"site_type": "industrial", "ride_through": True}),
                                monkeypatch, tmp_path)
    assert float(n.objective) >= off - 1e-6 * abs(off)
    # The investment case on the site-today basis: the baseline either meets
    # the seamless rows or is re-solved without them (#302), never infeasible,
    # and then states the island capability's break-even.
    Bl.clear_cache()
    base = Bl.solve_baseline(n, cfg, baseline_plan(n, cfg))
    case = build_finance_case(n, cfg, FinanceInputs.model_validate(cfg.finance),
                              result_df=R._result_df, lost_load=state.get("last_lost_load"),
                              baseline=base)
    Bl.clear_cache()
    assert "counterfactual_basis:site_today" in case.flags
    r = run_case(case)
    assert r.metrics["project_pre_tax_npv"] is not None
    if "baseline_island_rows_relaxed" in case.flags:
        assert island_breakeven(r, case) is not None


def test_the_two_feeders_are_assumed_independent_with_the_common_cause_sensitivity():
    # DC COH 29 (GK A F1): the pass holds at beta = 0 only; the ledger says so.
    n = S.build_eh_site(S.site_params({}))
    q = [n.links.at[f, "outage_rate_value"] for f in S.CRITICAL_FEEDERS]
    assert q == [0.005, 0.005]
    assert [n.links.at[f, "mttr_hours"] for f in S.CRITICAL_FEEDERS] == [72.0, 72.0]
    # The hand check: both out together, 0.005**2 * 8760 = 0.219 h/yr.
    assert q[0] * q[1] * 8760 == pytest.approx(0.219, abs=1e-3)
    row = {r["item"]: r for r in S.template_meta(S.site_params({}))["ledger"]}[
        "feeder common-cause failure"]
    assert row["source"] == "assumed" and "beta = 0" in row["value"]
    note = row["note"]
    assert "0.22 h/yr" in note and "43.8 \u00d7 beta h/yr" in note
    # UX (53): sentence rules, no raw bus id, no "; ", names the control.
    assert note[0].isupper() and "site_mv" not in note and "; " not in note
    assert "Common-cause groups in Results" in note
    # beta 0.05 adds beta * 0.005 * 8760 = 2.19 h/yr, above the 2 h/yr goal.
    assert 0.05 * q[0] * 8760 == pytest.approx(2.19, abs=1e-2)
