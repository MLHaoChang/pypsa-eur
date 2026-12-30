"""A study fed by the SOLVED NETWORK of one of the user's own projects
(increment 5, D3) — the flow the product exists for: solve a capacity-expansion
project in the GUI, save it, study its dispatch.

The service never takes a path from a caller for this. `{"from_project":
name}` is resolved under the acting user like every other lookup (404 for
unknown and foreign alike), refused for anything that is not a solved, saved
capacity-expansion project, and stored as the absolute path of that project's
`network.nc` — which the driver then checks against the detailed grid's unit
set (the identity map; `tests/gridspine/test_network_source.py`).

The source network is the IEEE 39-bus TEMPLATE the GUI bundles, solved here
once (a 24 h MILP, seconds) and copied into each test's project — so this file
also holds the template to the shape the identity map needs.

Runtime: one 24 h exact unit commitment for the fixture; one study of it with
k=1 and no screening (~10 s).
"""
import json
import shutil
import uuid

import pytest
from fastapi import HTTPException

from db.models import Project, User
from project_templates._build import build_ieee39
from services import gridspine_service as gs
from services import project_registry, saved_solve

CONFIG = {"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False}
_NC = {}


def _solved_template_nc(tmp_path_factory):
    """`build_ieee39()` solved and saved, once per session."""
    if "path" not in _NC:
        n = build_ieee39()
        status, condition = n.optimize(solver_name="highs")
        assert (status, condition) == ("ok", "optimal")
        path = tmp_path_factory.mktemp("solved39") / "network.nc"
        n.export_to_netcdf(str(path))
        _NC["path"] = path
    return _NC["path"]


@pytest.fixture
def user_and_db(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        yield db, db.get(User, seeded_identity["user_id"])


@pytest.fixture
def study(user_and_db):
    db, user = user_and_db
    created = gs.create_study(db, user, "Network Study", config=CONFIG)
    return db.get(Project, uuid.UUID(created["id"]))


@pytest.fixture
def solved(user_and_db, tmp_path_factory):
    """A capacity-expansion project holding the solved template network."""
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Solved 39")
    shutil.copy(_solved_template_nc(tmp_path_factory), project_registry.ensure_project_dir(row) / "network.nc")
    return row


def _nc(row):
    return str(project_registry.project_dir(row) / "network.nc")


# --------------------------------------------------------------------------
# the template is the detailed grid
# --------------------------------------------------------------------------

def test_the_ieee39_template_is_the_detailed_grids_unit_set_on_its_buses():
    from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net

    registry = registry_from_net(load_case39_res())
    n = build_ieee39()
    assert set(n.generators.index) == set(registry.index)
    for unit in registry.index:
        assert n.generators.at[unit, "bus"] == registry.at[unit, "bus"], unit
    assert len(n.snapshots) == 24 and hasattr(n.snapshots, "hour")   # a DatetimeIndex, as the GUI expects
    assert set(n.generators["carrier"]) == {"thermal", "import", "wind", "solar"}
    assert n.generators_t.p.empty                                      # shipped UNSOLVED, like every template


# --------------------------------------------------------------------------
# choosing the source
# --------------------------------------------------------------------------

def test_a_solved_project_becomes_the_source_by_name_and_reads_back_by_name(user_and_db, study, solved):
    db, user = user_and_db
    out = gs.set_dispatch_source(db, study, {"from_project": "Solved 39"}, user=user)
    assert out["from_network"] == _nc(solved)
    assert out["from_dispatch"] is None
    stored = json.loads((gs.gridspine_dir(study) / "config.json").read_text())
    assert stored["from_network"] == _nc(solved)
    assert gs.get_config(study, db=db)["from_project"] == "Solved 39"
    assert gs.get_config(study)["from_project"] is None      # no db, no name — never a guess


def test_an_unknown_or_foreign_project_is_404_like_every_lookup(user_and_db, study):
    db, user = user_and_db
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "No Such Project"}, user=user)
    assert exc.value.status_code == 404


def test_the_study_itself_and_another_study_are_refused(user_and_db, study):
    db, user = user_and_db
    gs.create_study(db, user, "Other Study", config=CONFIG)
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "Network Study"}, user=user)
    assert exc.value.status_code == 422 and "own dispatch source" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "Other Study"}, user=user)
    # refused for its KIND, not for lacking a network — the reason a user can act on
    assert exc.value.status_code == 422 and "capacity-expansion" in exc.value.detail


def test_a_project_without_a_saved_network_is_refused(user_and_db, study):
    db, user = user_and_db
    project_registry.create_root(db, user, "Never Saved")
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "Never Saved"}, user=user)
    assert exc.value.status_code == 422
    assert "no saved network" in exc.value.detail


def test_an_unsolved_project_is_refused_with_the_reason(user_and_db, study):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Unsolved 39")
    build_ieee39().export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "Unsolved 39"}, user=user)
    assert exc.value.status_code == 422
    assert "not solved" in exc.value.detail


def test_from_project_needs_an_acting_user(user_and_db, study, solved):
    db, _user = user_and_db
    with pytest.raises(HTTPException) as exc:
        gs.set_dispatch_source(db, study, {"from_project": "Solved 39"})
    assert exc.value.status_code == 422


def test_a_raw_network_path_cannot_be_set_at_creation_or_by_patch(user_and_db, study):
    db, user = user_and_db
    with pytest.raises(HTTPException) as exc:
        gs.create_study(db, user, "Raw Path", config={**CONFIG, "from_network": "/etc/passwd"})
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        gs.update_config(study, {"from_network": "/etc/passwd"})
    assert exc.value.status_code == 422


# --------------------------------------------------------------------------
# running from it, and one source at a time
# --------------------------------------------------------------------------

def test_the_study_runs_from_the_projects_network_and_the_source_is_exclusive(user_and_db, study, solved):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": "Solved 39"}, user=user)
    status = gs.run_pipeline(db, study, queued=False)
    assert status["status"] == "completed", status
    manifest = json.loads((gs.run_dir(study) / "manifest.json").read_text())
    assert manifest["dispatch_source"]["network"] == _nc(solved)
    assert manifest["window"] is None                          # the solve happened in the GUI, not here

    # a study directory as the source clears the network …
    out = gs.update_config(study, {"from_dispatch": str(gs.run_dir(study))}, db=db, user=user)
    assert out["from_dispatch"] == str(gs.run_dir(study)) and out["from_network"] is None
    # … the project clears the directory …
    out = gs.set_dispatch_source(db, study, {"from_project": "Solved 39"}, user=user)
    assert out["from_network"] == _nc(solved) and out["from_dispatch"] is None
    # … and "generate" clears both
    out = gs.set_dispatch_source(db, study, "generate", user=user)
    assert out["from_network"] is None and out["from_dispatch"] is None


def _study_of(db, user, name, source):
    gs.create_study(db, user, name, config={"k": 1, "screen": False})
    row = db.query(Project).filter(Project.name == name).one()
    gs.set_dispatch_source(db, row, source, user=user)
    assert gs.run_pipeline(db, row, queued=False)["status"] == "completed"
    return row


def _refused_as_out_of_date(run):
    with pytest.raises(HTTPException) as refused:
        run()
    assert refused.value.status_code == 409
    assert refused.value.detail["error_kind"] == "saved_solve_out_of_date"


def _files(row):
    return {p.relative_to(gs.run_dir(row)): p.read_bytes() for p in gs.run_dir(row).rglob("*") if p.is_file()}


def test_a_reused_dispatch_says_when_its_project_was_edited(user_and_db, study, solved):
    """The project is found through the studies' own configs, also behind a reuse
    of a reuse, and also when this run's manifest says otherwise."""
    from gridspine.drivers.year_study import PROJECT_NOTES

    db, user = user_and_db
    first = _study_of(db, user, "First", {"from_project": "Solved 39"})
    second = _study_of(db, user, "Second", {"from_dispatch": str(gs.run_dir(first))})
    third = _study_of(db, user, "Third", {"from_dispatch": str(gs.run_dir(second))})

    def said(row):
        st = gs.get_stage_status(row)
        return st["freshness"], st["source_unchecked"]

    assert [said(row) for row in (first, second, third)] == [("current", [])] * 3
    judged = open(_nc(solved), "rb").read()
    with open(_nc(solved), "ab") as network:
        network.write(b"saved again")
    changed = ("stale", [PROJECT_NOTES["changed"]])
    assert [said(row) for row in (first, second, third)] == [("stale", []), changed, changed]
    # the project holds another solve: neither reuse is studied again (coherence 01)
    for row in (second, third):
        before = _files(row)
        _refused_as_out_of_date(lambda row=row: gs.run_pipeline(db, row, queued=False))
        assert _files(row) == before
        assert said(row) == changed
    # the study that read the project reads something else now: nothing to compare with
    gs.set_dispatch_source(db, first, "generate", user=user)
    assert said(second) == ("unknown", [PROJECT_NOTES["unknown"]])
    assert said(third) == ("unknown", [PROJECT_NOTES["unknown"]])
    # a study that names its own run comes to an end too
    with open(_nc(solved), "wb") as network:
        network.write(judged)
    gs.update_config(first, {"from_dispatch": str(gs.run_dir(first))}, db=db, user=user)
    assert said(second) == ("unknown", [PROJECT_NOTES["unknown"]])


def _staged_nc(path, periods, build_year, life):
    """The template over three hours of each period, solved with every unit there and saved with the years entered."""
    n = build_ieee39()
    n.set_snapshots(n.snapshots[16:19])
    n.generators["committable"], n.generators["p_min_pu"] = False, 0.0
    if periods:
        n.set_investment_periods(periods)
    assert n.optimize(solver_name="highs", multi_investment_periods=bool(periods)) == ("ok", "optimal")
    n.generators["build_year"], n.generators["lifetime"] = build_year, life
    n.export_to_netcdf(path)


@pytest.mark.parametrize("periods, build_year, life, moved", [
    ([2030, 2040], 0, 25.0, True),
    ([2030, 2040], 2030, 25.0, False),
    ([2030], 0, 25.0, True),
    ([], 0, 25.0, False),
])
def test_a_run_that_read_other_years_than_the_solve_is_stale(
    user_and_db, solved, monkeypatch, periods, build_year, life, moved
):
    """A run from before the rule names none, and neither does one that reuses its dispatch."""
    from gridspine.drivers import year_study

    db, user = user_and_db
    _staged_nc(_nc(solved), periods, build_year, life)

    def fresh(row):
        st = gs.get_stage_status(row)
        return st["freshness"], st["stale_inputs"], st["resumable"]

    current = ("current", [], True)
    now = _study_of(db, user, "Now", {"from_project": "Solved 39"})
    assert fresh(now) == current
    monkeypatch.setattr(year_study, "YEARS_RULE", None)
    first = _study_of(db, user, "First", {"from_project": "Solved 39"})
    monkeypatch.undo()
    second = _study_of(db, user, "Second", {"from_dispatch": str(gs.run_dir(first))})
    if not moved:
        assert fresh(first) == fresh(second) == current
        return
    assert fresh(first) == ("stale", ["rules"], False)
    assert fresh(second) == ("stale", ["from_dispatch"], False)
    gs.run_pipeline(db, first, queued=False)
    gs.run_pipeline(db, second, queued=False)
    assert fresh(first) == fresh(second) == current


def test_the_queued_run_of_a_reuse_knows_the_project_behind_it(user_and_db, study, solved):
    """`run_study_dir` is what the queue calls; `run_pipeline(queued=False)` is not."""
    from gridspine.drivers.year_study import PROJECT_NOTES

    db, user = user_and_db
    first = _study_of(db, user, "First", {"from_project": "Solved 39"})
    second = _study_of(db, user, "Second", {"from_dispatch": str(gs.run_dir(first))})

    def written():
        gs.run_study_dir(gs.gridspine_dir(second))
        manifest = json.loads((gs.run_dir(second) / "manifest.json").read_text())
        said = [note for note in PROJECT_NOTES.values() if note in manifest["ledger"]]
        return manifest["dispatch_source"]["unchecked"], said

    assert written() == ([], [])
    with open(_nc(solved), "ab") as network:
        network.write(b"saved again")
    before = _files(second)
    _refused_as_out_of_date(written)
    assert _files(second) == before


def test_a_reuse_of_a_reuse_made_before_the_solve_check_runs_and_says_so(user_and_db, study, solved):
    """No run of the chain recorded a solve check, so nothing can be refused: the queued run finds the project
    through the studies' configs, notes that it was saved since, and reads out of date."""
    from gridspine.drivers.year_study import PROJECT_NOTES

    db, user = user_and_db
    first = _study_of(db, user, "First", {"from_project": "Solved 39"})
    second = _study_of(db, user, "Second", {"from_dispatch": str(gs.run_dir(first))})
    third = _study_of(db, user, "Third", {"from_dispatch": str(gs.run_dir(second))})
    for row in (first, second, third):
        (gs.run_dir(row) / saved_solve.CHECK_FILE).unlink()
    with open(_nc(solved), "ab") as network:
        network.write(b"saved again")

    status = gs.run_study_dir(gs.gridspine_dir(third))

    manifest = json.loads((gs.run_dir(third) / "manifest.json").read_text())
    changed = PROJECT_NOTES["changed"]
    assert manifest["dispatch_source"]["unchecked"] == [changed]
    assert changed in manifest["ledger"]
    assert (status["freshness"], status["source_unchecked"]) == ("stale", [changed])


def test_demand_the_solve_did_not_serve_is_refused_with_both_causes_named(user_and_db, study, solved):
    """Load shedding as the app solves it: priced generators at the loads, taken
    out again before the network is saved, so the tables miss their power."""
    from services.solver.assumptions import _apply_modelling_assumptions
    from services.solver_service import SolverConfig

    n = build_ieee39()
    n.set_snapshots(n.snapshots[16:19])
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    n.generators["p_nom"] *= 0.5
    restore, captured = _apply_modelling_assumptions(n, SolverConfig(voll=10_000.0), lambda _m: None)
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    restore()
    assert captured["lost_load_total_mwh"] > 1 and not n.generators.index.str.startswith("__voll").any()
    n.export_to_netcdf(_nc(solved))

    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": "Solved 39"}, user=user)
    with pytest.raises(HTTPException) as exc:
        gs.run_pipeline(db, study, queued=False)
    assert exc.value.status_code == 422
    status = gs.get_stage_status(study)
    assert status["status"] == "failed" and status["error"]["stage"] == "dispatch"
    cause = status["error"]["cause"]
    assert "does not balance at hour" in cause and "gap -" in cause
    assert "edited after the solve" in cause and "load shedding" in cause


# --------------------------------------------------------------------------
# what the app does around a solve (GridSpine coherence 10)
# --------------------------------------------------------------------------


def _solved_by_the_app(n, tmp_path, flow=False, **config):
    """Solve `n` as the app does, save it, and read its tables as a study does."""
    import queue
    import threading

    from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
    from gridspine.producers.pypsa_nodal import load_solved_network, tables_from_network
    from services.ac_pf_service import run_ac_pf_stage
    from services.solver_service import SolverConfig, run_simulation

    cfg = SolverConfig(**config)
    assert run_simulation(cfg, n, threading.Lock(), threading.Event(), queue.SimpleQueue())[0] == "ok"
    if flow:
        lp = n.generators_t.p.copy()
        out = run_ac_pf_stage(n, cfg, queue.Queue())
        assert out["ac_pf_converged_count"] == len(n.snapshots)
        assert (out["ac_pf_results"]["generators_t.p"] - lp).abs().max().max() > 1.0
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    net = load_case39_res()
    return tables_from_network(load_solved_network(path), net, registry_from_net(net))


def _three_hours():
    n = build_ieee39()
    n.set_snapshots(n.snapshots[16:19])
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    return n


def test_load_growth_per_carrier_is_studied_as_solved_and_named(tmp_path):
    n = _three_hours()
    n.set_investment_periods([2030, 2040, 2050])
    first, *rest = n.loads.index
    n.loads["carrier"] = "AC"
    n.loads.loc[first, "carrier"] = "industry"
    stated = n.loads_t.p_set.copy()
    _, loads, record = _solved_by_the_app(
        n, tmp_path, multi_investment_periods=True,
        load_scalers_by_carrier={
            "electrical": {"2030": 1.0, "2040": 1.1, "2050": 1.1},
            "industry": {"2030": 1.0, "2040": 1.05, "2050": 1.1},
        },
    )
    assert (n.loads_t.p_set == stated).all().all()     # the app put the stated demand back
    assert record["balance"]["checked"] is True
    said = "\n".join(record["notes"])
    assert "2030" not in said and len(record["notes"]) == 3
    assert f"Load “{first}” in period 2040: the project was solved with 1.05 times" in said
    assert f"{len(rest)} loads of carrier AC (" in said and "in period 2040: the project was solved with 1.1 times" in said
    assert "21 loads of carrier AC, industry (" in said and "in period 2050" in said
    bus = n.loads.at[first, "bus"]
    assert loads.loc[loads.bus == bus, "p_mw"].tolist()[3:6] == pytest.approx((stated[first].loc[2040] * 1.05).tolist())


def test_losses_turned_off_and_solved_again_leave_none_behind(tmp_path):
    n = _three_hours()
    n.transformers["r"] = 0.01
    _, _, lossy = _solved_by_the_app(n, tmp_path, transmission_losses=True)
    _, _, record = _solved_by_the_app(n, tmp_path)
    assert lossy["balance"]["checked"] is True and record["notes"] == []
    assert record["balance"]["checked"] is True and abs(record["balance"]["largest_gap_mw"]) < 0.01


def test_the_balance_reads_the_solve_after_an_ac_power_flow(tmp_path):
    """The flow's own losses and slack output stay out of the saved dispatch."""
    n = _three_hours()
    n.transformers["r"] = 0.001
    n.transformers["x"] *= 0.1      # the template's own flow does not converge
    n.generators["control"] = "PV"
    dispatch, loads, record = _solved_by_the_app(n, tmp_path, flow=True, transmission_losses=True)
    assert record["balance"]["checked"] is True and record["notes"] == []
    assert abs(record["balance"]["largest_gap_mw"]) < 0.1
    surplus = dispatch.groupby("hour").p_mw.sum() - loads.groupby("hour").p_mw.sum()
    assert (surplus > 1.0).all()
