"""The campus study driver (plan C2): from a saved project network and a
campus description to a campus run directory.

``draft_from_project(network_path)`` is the "generate" button: a campus
draft from the saved, solved ``network.nc``.

``prepare_campus(run_dir, campus, network_path)`` writes everything the
later stages read:

* ``campus.yaml``, the campus exactly as used;
* ``campus_hourly.csv`` and ``campus_pcc.csv``;
* ``campus_manifest.json``, which records both inputs by content hash so a
  stale run can be recognised.

It validates everything before writing anything, so a refused campus leaves
the run directory as it found it.
"""
import json

import pytest
import yaml

from gridspine.drivers.campus_study import (
    CAMPUS_MANIFEST,
    CAMPUS_YAML,
    COMPLIANCE_INVESTED_CSV,
    COST_CSV,
    INVEST_DISPATCH_CSV,
    INVEST_HISTORY_CSV,
    INVESTED_YAML,
    INVESTMENT_CSV,
    campus_tables,
    draft_from_project,
    invest_campus,
    load_run_campus,
    prepare_campus,
    rank_campus,
    selected_hours,
    size_campus,
)
from gridspine.schema.campus import HOURLY_CSV, PCC_CSV
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_hourly import solved_hub


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "network.nc"
    solved_hub(periods=[2030, 2040]).export_to_netcdf(str(path))
    return path


def _judged(comp):
    """The rows a profile without SAGC-type limits judges. Its new PCC rows
    (no Q band, no power-factor limit set) are unknown, never pass or fail."""
    checks = comp.index if comp.index.name == "check" else comp["check"]
    new = checks.isin(("pcc_q_band", "pcc_power_factor"))
    assert set(comp[new]["status_with_measures"]) == {"unknown"}
    return comp[~new]


def test_a_draft_comes_from_the_saved_project(project):
    draft = draft_from_project(project)
    assert draft.spec["campus"]["pcc"]["pypsa_name"] == "grid"


def test_a_missing_project_is_refused(tmp_path):
    with pytest.raises(ContractError, match="not found"):
        draft_from_project(tmp_path / "nope.nc")


def test_prepare_writes_the_campus_the_tables_and_a_manifest(tmp_path, project):
    run = tmp_path / "run"
    summary = prepare_campus(run, draft_from_project(project).spec, project)
    for name in (CAMPUS_YAML, HOURLY_CSV, PCC_CSV, CAMPUS_MANIFEST):
        assert (run / name).is_file(), name
    hourly, pcc = campus_tables(run)
    assert sorted(hourly["period"].unique()) == [2030, 2040]
    assert len(pcc) == 12
    manifest = json.loads((run / CAMPUS_MANIFEST).read_text())
    assert manifest["periods"] == [2030, 2040]
    assert len(manifest["campus_sha256"]) == 64 and len(manifest["network_sha256"]) == 64
    assert summary["periods"] == [2030, 2040] and summary["units"] == len(hourly["unit_id"].unique())
    # the campus is stored exactly as used, and builds again from the run
    assert yaml.safe_load((run / CAMPUS_YAML).read_text()) == draft_from_project(project).spec
    assert load_run_campus(run).net.bus["name"].tolist()


def test_the_manifest_hash_changes_when_the_campus_changes(tmp_path, project):
    spec = draft_from_project(project).spec
    prepare_campus(tmp_path / "a", spec, project)
    spec["campus"]["pcc"]["sk_max_mva"]["value"] = 1500.0
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 1500.0
    prepare_campus(tmp_path / "b", spec, project)
    a = json.loads((tmp_path / "a" / CAMPUS_MANIFEST).read_text())
    b = json.loads((tmp_path / "b" / CAMPUS_MANIFEST).read_text())
    assert a["campus_sha256"] != b["campus_sha256"] and a["network_sha256"] == b["network_sha256"]


def test_a_refused_campus_writes_nothing(tmp_path, project):
    spec = draft_from_project(project).spec
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 1e9                  # above sk_max
    run = tmp_path / "run"
    with pytest.raises(ContractError, match="sk_min_mva"):
        prepare_campus(run, spec, project)
    assert not run.exists() or not any(run.iterdir())


def test_preparing_again_replaces_the_previous_run(tmp_path, project):
    run = tmp_path / "run"
    spec = draft_from_project(project).spec
    prepare_campus(run, spec, project)
    spec["campus"]["units"] = {k: v for k, v in spec["campus"]["units"].items() if v["kind"] != "pv"}
    prepare_campus(run, spec, project)
    hourly, _ = campus_tables(run)
    kinds = {v["kind"] for v in yaml.safe_load((run / CAMPUS_YAML).read_text())["campus"]["units"].values()}
    assert "pv" not in kinds
    assert len(hourly["unit_id"].unique()) == len(spec["campus"]["units"])


def test_tables_of_a_run_that_was_never_prepared_are_refused(tmp_path):
    with pytest.raises(ContractError, match="prepare"):
        campus_tables(tmp_path)


def test_ranking_a_prepared_run_stores_the_selection_with_its_reasons(tmp_path, project):
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    sel = rank_campus(run, k=1)
    stored = selected_hours(run)
    assert stored[["period", "hour"]].values.tolist() == sel[["period", "hour"]].values.tolist()
    assert list(stored["reasons"]) == list(sel["reasons"])
    assert set(stored["period"]) == {2030, 2040}
    assert all(r.startswith("max_") for rs in stored["reasons"] for r in rs)


def test_ranking_before_preparing_is_refused(tmp_path):
    with pytest.raises(ContractError, match="prepare"):
        rank_campus(tmp_path)


def test_sizing_a_ranked_run_solves_every_hour_and_sizes_each_transformer(tmp_path, project):
    import pandas as pd
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    sel = rank_campus(run, k=1)
    out = size_campus(run)
    sizing = out["transformers"]
    pcc = pd.read_csv(run / "campus_lf_pcc.csv")
    intact = pcc[pcc["case"] == "intact"]
    every = pd.read_csv(run / "campus_pcc.csv")
    assert intact[["period", "hour"]].values.tolist() == every[["period", "hour"]].values.tolist() and len(every) > len(sel)
    assert intact["converged"].all()
    assert len(sizing) == 1 and sizing.iloc[0]["group"] == "GRID_IMPORT"
    assert sizing.iloc[0]["recommended_unit_mva"] >= sizing.iloc[0]["required_unit_mva"]
    assert (run / "campus_sizing_trafo.csv").is_file() and (run / "campus_lf_bus.csv").is_file()
    assert list(pd.read_csv(run / "campus_lf_line.csv").columns) == ["period", "hour", "case", "cable", "i_ka"]


def test_sizing_corrects_each_selected_hour_into_the_pcc_band_and_records_the_rule(tmp_path, project):
    import pandas as pd
    run = tmp_path / "run"
    spec = draft_from_project(project).spec
    spec["campus"]["units"] = {k: dict(v, pf={"value": 0.7, "source": "assumed"}) if v["kind"] == "load" else v
                               for k, v in spec["campus"]["units"].items()}
    spec["campus"]["pcc"]["p_connection_mw"] = {"value": 60.0, "source": "measured"}
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    out = size_campus(run, pf=0.98)
    req = out["requirement"]
    assert req["p_ref_mw"] == 60.0 and req["p_ref_from"] == "campus file p_connection_mw"
    assert req["source"] == "assumed" and "0.98" in req["clause"]
    q = pd.read_csv(run / "campus_reactive.csv")
    assert q["converged"].all()
    assert (q["q_final_mvar"].abs() <= req["q_limit_mvar"] + 0.011).all()
    comp = out["compensation"].set_index("direction")
    assert comp.at["capacitive", "required_mvar"] > 0      # pf 0.7 loads need support
    stored = json.loads((run / "campus_requirement.json").read_text())
    assert stored == req


def test_without_a_connection_capacity_the_peak_import_is_used_and_said_so(tmp_path, project):
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    req = size_campus(run)["requirement"]
    assert req["p_ref_from"].startswith("peak |import|") and req["source"] == "code"


def test_a_campus_at_the_grids_voltage_has_no_transformer_and_still_sizes(tmp_path):
    # eh_site at 10-30 MW: a 20 kV grid feeds a 20 kV site, so no transformer
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    n.buses.loc["grid", "v_nom"] = 20.0
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    assert not spec["campus"]["transformers"]
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    out = size_campus(run)
    assert out["transformers"].empty and "adequate" in out["transformers"].columns
    comp = out["compliance"].set_index("check")
    assert "transformer_loading" not in comp.index and {"pcc_reactive", "switchgear"} <= set(comp.index)
    note = "no transformer between the PCC and the site buses (20/20 kV): transformer loading not assessed"
    assert comp.at["campus_voltage", "detail"].endswith(note)
    invested = invest_campus(run)["compliance"].set_index("check")
    assert "transformer_loading" not in invested.index and note in invested.at["campus_voltage", "detail"]


def test_a_pcc_that_never_imports_needs_a_connection_capacity_and_is_told_so(tmp_path):
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    n.links_t.p0["grid_import"] = 0.0                    # an open tie: the site runs on its own
    n.links_t.p1["grid_import"] = 0.0
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    with pytest.raises(ContractError, match="p_connection_mw"):
        size_campus(run)


def test_a_normally_open_tie_sizes_against_its_rating_and_says_the_tie_is_open(tmp_path):
    # the microgrid: its PCC tie is normally open, so it never imports
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    n.links.loc["grid_import", "p_max_pu"] = 0.0
    n.links_t.p0["grid_import"] = 0.0
    n.links_t.p1["grid_import"] = 0.0
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    pcc = spec["campus"]["pcc"]
    assert pcc["p_connection_mw"] == {"value": 60.0, "source": "project"} and pcc["tie_normally_open"] is True
    tie = next(k for k, v in spec["campus"]["transformers"].items() if v["pypsa_name"] == "grid_import")
    drafted = spec["campus"]["transformers"][tie]
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    out = size_campus(run)
    req = out["requirement"]
    assert req["p_ref_mw"] == 60.0 and req["q_limit_mvar"] > 0 and req["tie_open"] is True
    assert req["p_ref_from"] == "normally open tie: its rating, the campus file p_connection_mw (grid-connected checks)"
    label = "applies with the tie closed (grid-connected operation), not to islanded operation"
    assert label in req["clause"]
    # the tie is not sized from islanded hours: no sizing row, and the checks say so
    assert out["transformers"].empty
    comp = out["compliance"].set_index("check")
    for check in ("pcc_reactive", "pcc_voltage", "transformer_loading"):
        assert label in comp.at[check, "clause"], check
    assert "not sized from islanded hours" in comp.at["transformer_loading", "detail"]
    inv = invest_campus(run)
    assert not inv["investment"]["need"].str.startswith("transformer").any()      # nothing bought for the tie
    assert inv["spec"]["campus"]["transformers"][tie] == drafted                  # the drafted rating survives
    invested = inv["compliance"].set_index("check")
    for check in ("pcc_reactive", "pcc_voltage", "transformer_loading"):
        assert label in invested.at[check, "clause"], check


def test_a_tie_flagged_normally_open_that_conducts_is_refused_in_size_and_invest(tmp_path, project):
    spec = draft_from_project(project).spec
    spec["campus"]["pcc"].update(p_connection_mw={"value": 60.0, "source": "assumed"}, tie_normally_open=True)
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    for stage in (size_campus, invest_campus):
        with pytest.raises(ContractError, match="tie_normally_open is set, but the PCC imports"):
            stage(run)


def test_sizing_checks_short_circuit_per_period_with_that_periods_units(tmp_path, project):
    run = tmp_path / "run"
    spec = draft_from_project(project).spec
    mv = next(k for k, v in spec["campus"]["buses"].items() if v["pypsa_name"] == "mv")
    spec["campus"]["buses"][mv]["ik_rated_ka"] = {"value": 25.0, "source": "datasheet"}
    for u in spec["campus"]["units"].values():
        if u["kind"] == "load":                     # else the rating is not decided (E2-06)
            u["motors_total_kw"] = {"value": 0.0, "source": "datasheet"}
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    fl = size_campus(run)["short_circuit"]
    assert set(fl["period"]) == {2030, 2040}
    mv_rows = fl[fl["bus"] == mv].set_index("period")
    # the battery is built in 2040, so the MV fault level rises
    assert mv_rows.at[2040, "ikss_max_ka"] > mv_rows.at[2030, "ikss_max_ka"]
    assert mv_rows.at[2040, "rated_ka"] == 25.0 and bool(mv_rows.at[2040, "adequate"])
    assert (run / "campus_short_circuit.csv").is_file()


def test_sizing_ends_with_the_compliance_report(tmp_path, project):
    import pandas as pd
    from gridspine.static.campus_compliance import CHECKS
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    out = size_campus(run)
    stored = pd.read_csv(run / "campus_compliance.csv")
    assert list(stored["check"]) == list(CHECKS) == list(out["compliance"]["check"])
    assert set(stored["status_as_is"]) <= {"pass", "fail", "not_rated", "unknown"}
    # the EU profile sets no P-dependent Q band and no power-factor limit: unknown, never pass or fail
    new = stored.set_index("check").loc[["pcc_q_band", "pcc_power_factor"]]
    assert set(new["status_as_is"]) == set(new["status_with_measures"]) == {"unknown"}
    assert (new["detail"] == "The grid code sets no limit for this.").all()


def test_an_unsolved_project_cannot_be_drafted(tmp_path):
    n = solved_hub()
    for ts, attr in (("generators_t", "p"), ("storage_units_t", "p"), ("loads_t", "p"), ("links_t", "p0")):
        setattr(getattr(n, ts), attr, __import__("pandas").DataFrame(index=n.snapshots))
    path = tmp_path / "unsolved.nc"
    n.export_to_netcdf(str(path))
    with pytest.raises(ContractError, match="not solved"):
        draft_from_project(path)


def test_investing_a_sized_run_buys_from_the_library_and_re_solves_the_compliance(tmp_path, project):
    """The hub end to end with the shipped library: prepare, rank, size,
    invest. Every check with measures is an AC result that passes (or has
    no rating to judge), and the invested campus file loads."""
    import pandas as pd
    from gridspine.ingest.campus import load_campus
    from gridspine.static.campus_invest import INVEST_CHECKS
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    size_campus(run)
    out = invest_campus(run)
    for name in (INVESTMENT_CSV, COST_CSV, INVESTED_YAML, COMPLIANCE_INVESTED_CSV, INVEST_HISTORY_CSV,
                 INVEST_DISPATCH_CSV):
        assert (run / name).is_file(), name
    comp = pd.read_csv(run / COMPLIANCE_INVESTED_CSV)
    assert list(comp["check"]) == list(INVEST_CHECKS)
    assert set(_judged(comp)["status_with_measures"]) <= {"pass", "not_rated"}
    inv = pd.read_csv(run / INVESTMENT_CSV)
    assert set(inv["status"]) <= {"chosen", "kept", "not_needed"}
    assert inv["library_id"].dropna().str.len().gt(0).all()
    camp = load_campus(run / INVESTED_YAML)
    assert set(camp.net.trafo["name"]) == set(yaml.safe_load((run / INVESTED_YAML).read_text())["campus"]["transformers"])
    cost = pd.read_csv(run / COST_CSV)
    assert list(cost["period"]) == [2030, 2040] and (cost["annualised_eur_per_a"] > 0).all()
    assert set(out) >= {"investment", "cost", "compliance", "history", "dispatch", "spec", "unresolved"}
    assert out["unresolved"] == []


def test_a_project_library_replaces_the_shipped_one(tmp_path, project):
    import pandas as pd
    from gridspine.templates.campus_assets import DEFAULT_PATH
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    lib = yaml.safe_load(DEFAULT_PATH.read_text())
    lib["transformers"] = [e for e in lib["transformers"] if e["id"] != "TR_110_20_63"]
    path = tmp_path / "project_assets.yaml"
    path.write_text(yaml.safe_dump(lib))
    shipped = invest_campus(run)["investment"]
    edited = invest_campus(run, library=path)["investment"]
    assert "TR_110_20_63" not in set(edited["library_id"].dropna())
    assert len(shipped) and len(edited)
    with pytest.raises(ContractError, match="not found"):
        invest_campus(run, library=tmp_path / "nope.yaml")
    assert pd.read_csv(run / INVESTMENT_CSV)["library_id"].fillna("").tolist() == edited["library_id"].fillna("").tolist()


def test_investing_before_ranking_is_refused(tmp_path, project):
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    with pytest.raises(ContractError, match="campus_selected"):
        invest_campus(run)


def test_the_pcc_switchgear_scope_is_a_study_setting_and_is_written(tmp_path, project):
    import json
    from gridspine.drivers.campus_study import INVEST_SCOPE_JSON
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    pcc = draft_from_project(project).spec["campus"]["pcc"]["bus"]
    by_operator = invest_campus(run, pcc_switchgear=False)
    bays = lambda out: out["investment"].set_index("need").at[f"switchgear {pcc}", "units"]
    assert bays(by_operator) == 1                                 # the site's transformer; the grid's own bay is not its
    from gridspine.static.campus_invest import ParallelRules
    rules = ParallelRules().scope()
    hours = {"hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12}

    def scope():
        got = json.loads((run / INVEST_SCOPE_JSON).read_text())
        assert got["horizon"]["period_years"] == {"2030": 1, "2040": 1}                  # plan C14
        # the bought site's distance to the reactive limit, both ways (CAP-RESERVE-1)
        assert [d["direction"] for d in got["band_distance"]] == ["import", "export"]
        assert got["band_hours_outside"] == 0
        assert got["cable_judging"] == 2
        return {k: v for k, v in got.items() if k not in ("horizon", "band_distance", "band_hours_outside",
                                                         "cable_judging")}
    assert scope() == {"pcc_switchgear": "grid_operator", "parallel": rules, "pcc_tap_control": "campus", "not_costed": 0,
                       **hours}
    assert bays(invest_campus(run)) == 2
    assert scope() == {"pcc_switchgear": "campus", "parallel": rules, "pcc_tap_control": "campus", "not_costed": 0,
                       **hours}
    # the rules for adding units next to existing ones are passed on and written with the run (plan C13)
    invest_campus(run, parallel=ParallelRules(uk_tol=0.075))
    written = json.loads((run / INVEST_SCOPE_JSON).read_text())["parallel"]
    assert written == ParallelRules(uk_tol=0.075).scope() and written["uk_tol"]["value"] == 0.075


def test_who_moves_the_pcc_taps_is_a_study_setting_and_the_taps_are_written(tmp_path, project):
    """Plan C15: ``pcc_tap_control`` reaches the engine and the scope file,
    and ``campus_invest_taps.csv`` lists every transformer with tap data
    per hour and case. A drafted campus has no tap data: the file is a
    header. With on-load taps on every unit, the grid operator's PCC units
    never move."""
    import json
    import pandas as pd
    from gridspine.drivers.campus_study import INVEST_SCOPE_JSON, INVEST_TAPS_CSV
    from gridspine.static.campus_taps import TAP_COLUMNS
    run = tmp_path / "run"
    spec = draft_from_project(project).spec
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    invest_campus(run)
    assert list(pd.read_csv(run / INVEST_TAPS_CSV).columns) == TAP_COLUMNS
    assert pd.read_csv(run / INVEST_TAPS_CSV).empty
    c = spec["campus"]
    pcc = str(c["pcc"]["bus"])
    for tr in c["transformers"].values():
        tr["existing"] = True
        tr["tap"] = {"changer": "on_load", "side": "hv", "neutral": 0, "min": -9, "max": 9,
                     "step_percent": {"value": 1.5, "source": "assumed"}}
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    with pytest.raises(ContractError, match="pcc_tap_control"):
        invest_campus(run, pcc_tap_control="operator")
    assert not (run / INVEST_TAPS_CSV).exists() or pd.read_csv(run / INVEST_TAPS_CSV).empty
    out = invest_campus(run, pcc_tap_control="grid_operator")
    assert json.loads((run / INVEST_SCOPE_JSON).read_text())["pcc_tap_control"] == "grid_operator"
    taps = pd.read_csv(run / INVEST_TAPS_CSV)
    assert list(taps.columns) == TAP_COLUMNS and len(taps) == len(out["taps"]) > 0
    at_pcc = {n for n, tr in out["spec"]["campus"]["transformers"].items() if str(tr["hv_bus"]) == pcc}
    assert at_pcc and set(taps.loc[taps["transformer"].isin(at_pcc), "moved_by"]) == {0}


def test_investing_by_milp_writes_c8s_files_and_the_milp_history(tmp_path, project):
    """The hub end to end with ``method="milp"``: the investment files are
    the same set as C8's, plus the iteration history and the comparison
    with C8. The default stays the least-cost pick."""
    import inspect
    import pandas as pd
    from gridspine.drivers.campus_study import MILP_COMPARISON_CSV, MILP_HISTORY_CSV
    from gridspine.static.campus_invest import INVEST_CHECKS
    assert inspect.signature(invest_campus).parameters["method"].default == "least_cost"
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    out = invest_campus(run, method="milp")
    for name in (INVESTMENT_CSV, COST_CSV, INVESTED_YAML, COMPLIANCE_INVESTED_CSV, INVEST_HISTORY_CSV,
                 INVEST_DISPATCH_CSV, MILP_HISTORY_CSV, MILP_COMPARISON_CSV):
        assert (run / name).is_file(), name
    hist = pd.read_csv(run / MILP_HISTORY_CSV)
    assert list(hist.columns[:4]) == ["iteration", "cost", "feasible", "worst_violation"]
    assert hist["iteration"].iloc[0] == 0 and len(hist) >= 2
    comp = pd.read_csv(run / COMPLIANCE_INVESTED_CSV)
    assert list(comp["check"]) == list(INVEST_CHECKS)
    assert set(_judged(comp)["status_with_measures"]) <= {"pass", "not_rated"}
    s = out["summary"]
    assert s["milp_cost"] <= s["c8_cost"] + 1e-6
    # the purchase was checked at every hour of the project, the joint choice made for some of them (E9-01)
    every = {(p, h) for p in (2030, 2040) for h in range(6)}
    assert set(zip(out["pcc"]["period"], out["pcc"]["hour"])) == every
    assert s["hours_total"] == s["hours_judged"] == 12 and 2 <= s["hours_in_set"] <= 12 and s["rounds"] >= 1
    assert s["plant_from"] == ("least_cost" if s["fallback"] else "joint")
    cost = pd.read_csv(run / COST_CSV)
    assert list(cost["period"]) == [2030, 2040]
    cmp_ = pd.read_csv(run / MILP_COMPARISON_CSV)
    assert set(cmp_.columns) >= {"need", "c8_choice", "milp_choice"}
    with pytest.raises(ContractError, match="method"):
        invest_campus(run, method="greedy")


def test_a_cancelled_milp_still_writes_its_files_and_the_least_cost_pick_takes_no_hooks(tmp_path, project):
    """``invest_campus(method="milp")`` hands ``progress`` and ``should_stop``
    to the loop (plan C12): cancelled at once, it writes the same files with
    C8's result, flagged, and ``stop == "cancelled"``. Stopped before that result
    is there, either method writes nothing (E9-01)."""
    import pandas as pd
    from gridspine.drivers.campus_study import MILP_COMPARISON_CSV, MILP_HISTORY_CSV
    from gridspine.static.parallel import Stopped
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    with pytest.raises(ContractError, match="milp"):
        invest_campus(run, progress=lambda *a: None)
    for method in ("least_cost", "milp"):
        with pytest.raises(Stopped):
            invest_campus(run, method=method, should_stop=lambda: True)
    assert not (run / INVESTMENT_CSV).exists()
    seen = []
    out = invest_campus(run, method="milp", progress=lambda i, n, s: seen.append((i, n)),
                        should_stop=lambda: bool(seen))
    assert out["summary"]["stop"] == "cancelled" and out["summary"]["fallback"] is True
    assert seen == [(0, 20)]
    for name in (INVESTMENT_CSV, COST_CSV, INVESTED_YAML, COMPLIANCE_INVESTED_CSV, MILP_HISTORY_CSV,
                 MILP_COMPARISON_CSV):
        assert (run / name).is_file(), name
    assert list(pd.read_csv(run / MILP_HISTORY_CSV)["iteration"]) == [0]


# --------------------------------------------------------------------------
# plan C14: the study horizon is the project's investment-period weightings
# --------------------------------------------------------------------------

def _weighted(tmp_path, years):
    from tests.gridspine.test_campus_hourly import solved_hub
    n = solved_hub(periods=[2030, 2040])
    n.investment_period_weightings["years"] = years
    path = tmp_path / "weighted.nc"
    n.export_to_netcdf(str(path))
    return path


def test_the_manifest_records_the_projects_period_weightings_in_years(tmp_path):
    path = _weighted(tmp_path, [10.0, 15.0])
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(path).spec, path)
    manifest = json.loads((run / CAMPUS_MANIFEST).read_text())
    assert manifest["period_weightings"] == {"2030": 10, "2040": 15}
    assert manifest["period_years"] == {"2030": 10, "2040": 15}
    assert manifest["period_years_source"] == {"2030": "project", "2040": "project"}
    rank_campus(run, k=1)
    out = invest_campus(run)
    assert out["scope"]["horizon"]["period_years"] == {2030: 10, 2040: 15}
    assert out["scope"]["horizon"]["horizon_end"] == 2055


def test_a_weighting_that_is_not_positive_is_the_gap_and_flagged_assumed(tmp_path):
    path = _weighted(tmp_path, [0.0, 15.0])
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(path).spec, path)
    manifest = json.loads((run / CAMPUS_MANIFEST).read_text())
    assert manifest["period_years"] == {"2030": 10, "2040": 15}
    assert manifest["period_years_source"]["2030"] == "assumed: the gap to the next period"


def test_a_single_period_project_spans_one_year(tmp_path):
    from tests.gridspine.test_campus_hourly import solved_hub
    path = tmp_path / "single.nc"
    solved_hub().export_to_netcdf(str(path))
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(path).spec, path)
    manifest = json.loads((run / CAMPUS_MANIFEST).read_text())
    assert manifest["period_weightings"] == {"2030": None}
    assert manifest["period_years"] == {"2030": 1}
    assert manifest["period_years_source"] == {"2030": "single period: one year"}


def test_a_run_prepared_before_the_weightings_were_recorded_takes_the_gaps(tmp_path, project):
    import pandas as pd
    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    manifest = json.loads((run / CAMPUS_MANIFEST).read_text())
    for key in ("period_weightings", "period_years", "period_years_source"):
        manifest.pop(key)
    (run / CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    rank_campus(run, k=1)
    out = invest_campus(run)
    h = out["scope"]["horizon"]
    assert h["period_years"] == {2030: 10, 2040: 10}
    assert h["source"] == {2030: "assumed: the gap to the next period", 2040: "assumed: the gap from the previous period"}
    assert any("assumed" in n for n in h["notes"])
    inv = pd.read_csv(run / INVESTMENT_CSV)
    assert {"purchase", "build_year", "service_to", "replaces", "lineage", "commissioned",
            "commissioned_source"} <= set(inv.columns)
    assert "capex_replacement_eur" in pd.read_csv(run / COST_CSV).columns


def _island_sidecar():
    from gridspine.schema.island import validate_island_config
    from tests.gridspine.test_island_schema import limits, t

    return validate_island_config({"units": {}, "requirements": {
        "bridge_s": t(600.0), "sustained_h": t(24.0), "scenarios": ["seamless"], "frequency_limits": limits(),
        "rocof_window_ms": t(500.0), "gfm_margin": t(0.1)}})


def test_a_draft_with_the_island_sidecar_is_i1s_draft_of_the_saved_project(project):
    """``island=`` (campus island plan I9b) passes the sidecar to I1's
    ``draft_campus``: the oracle is that draft of the same network."""
    from gridspine.drivers.campus_study import load_solved_network
    from gridspine.producers.campus import draft_campus

    island = _island_sidecar()
    draft = draft_from_project(project, island=island)
    assert draft.spec == draft_campus(load_solved_network(project), island=island).spec
    assert "island" in draft.spec["campus"]
    assert all("island" in u for u in draft.spec["campus"]["units"].values() if u["kind"] in ("pv", "bess"))


def test_a_draft_without_the_sidecar_is_unchanged(project):
    import yaml

    from gridspine.drivers.campus_study import load_solved_network
    from gridspine.producers.campus import draft_campus

    plain = draft_from_project(project, island=None)
    assert yaml.safe_dump(plain.spec, sort_keys=False) == yaml.safe_dump(
        draft_campus(load_solved_network(project)).spec, sort_keys=False)
    assert "island" not in plain.spec["campus"]


def test_sizing_writes_the_ibr_capability_and_the_reported_requirements_beside_compliance(tmp_path, project):
    """E2E demo plan 2026-10-14 §7.3: the US profile adds IEEE 2800's IBR
    capability table and the dynamic requirements, never a compliance row
    (the measure loop reads that); the EU profile reports its dynamic
    requirements and has no capability table."""
    import pandas as pd

    from gridspine.drivers.campus_study import IBR_CAPABILITY_CSV, REPORTED_REQUIREMENTS_JSON

    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    eu = size_campus(run)
    eu_checks = list(eu["compliance"]["check"])
    assert eu["ibr_capability"] is None and not (run / IBR_CAPABILITY_CSV).is_file()
    assert all(r["status"] == "reported" for r in json.loads((run / REPORTED_REQUIREMENTS_JSON).read_text()))
    us = size_campus(run, profile="us_ieee2800_nerc")
    assert list(us["compliance"]["check"]) == eu_checks                 # no new compliance row
    table = pd.read_csv(run / IBR_CAPABILITY_CSV)
    assert list(table["unit"])[-1] == "TOTAL"
    ids = {r["id"] for r in json.loads((run / REPORTED_REQUIREMENTS_JSON).read_text())}
    assert {"frt", "vrt", "rocof", "large_load_ride_through"} <= ids
    size_campus(run)                                                     # back to EU: the table goes
    assert not (run / IBR_CAPABILITY_CSV).is_file()


def test_sizing_writes_the_unit_q_curve_only_for_a_profile_that_sets_one(tmp_path, project):
    """DC 15: a profile with ``q_capability_unit`` adds its own table beside
    the IBR capability; without one there is no table and ``ibr_q_curve`` is
    None. The deadband is a reported row. Generic test values."""
    import pandas as pd

    from gridspine.drivers.campus_study import IBR_Q_CURVE_CSV, REPORTED_REQUIREMENTS_JSON
    from gridspine.templates.grid_codes import load_grid_code

    run = tmp_path / "run"
    prepare_campus(run, draft_from_project(project).spec, project)
    rank_campus(run, k=1)
    plain = size_campus(run)
    assert plain["ibr_q_curve"] is None and not (run / IBR_Q_CURVE_CSV).is_file()
    dirs = tmp_path / "codes"
    dirs.mkdir()
    lim = {"clause": "generic test clause", "source": "code"}
    (dirs / "proj.yaml").write_text(yaml.safe_dump({
        **load_grid_code("generic_assumed", raw=True),
        "q_capability_unit": {**lim, "points": [[0.0, -0.3, 0.3], [1.0, -0.3, 0.3]]},
        "voltage_deadband_pct": {**lim, "value": 0.5}}))
    got = size_campus(run, profile="proj", profile_dirs=[dirs])
    table = pd.read_csv(run / IBR_Q_CURVE_CSV)
    assert len(table) == len(got["ibr_q_curve"]) > 0
    assert set(table["status"]) <= {"pass", "fail", "reported"}
    assert "voltage_deadband_pct" in {r["id"] for r in json.loads((run / REPORTED_REQUIREMENTS_JSON).read_text())}
    assert list(got["compliance"]["check"]) == list(plain["compliance"]["check"])    # no new compliance row
    size_campus(run)                                                     # back to a profile without one
    assert not (run / IBR_Q_CURVE_CSV).is_file()
