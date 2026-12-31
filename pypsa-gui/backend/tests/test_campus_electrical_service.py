"""Campus electrical study, the service (plan C6).

A capacity-expansion (hub) project, once solved and saved, can be taken to
its electrical design. The service lets the user:
* draft a campus description from the project's own network;
* edit and save that description;
* run the study (prepare, rank and size the campus, then buy the electrical
  assets from the library);
* keep a per-project copy of the asset library (plan C9);
* read the results back, with the hub's own system cost beside the
  electrical cost.

The service refuses:
* a project of another kind (409);
* a project not yet saved, or saved but not solved (422);
* a description that does not build (422, naming the field);
* a draft that would overwrite the user's edits without being asked (409);
* a library that does not load (422, naming the entry and field) or is over
  the size cap (413).
"""
import json
import uuid

import numpy as np
import pandas as pd
import pypsa
import pytest
import yaml
from fastapi import HTTPException

from db.models import Project, User
from services import campus_electrical_service as ce
from services import gridspine_service as gs
from services import project_registry

H = 12


@pytest.fixture
def user_and_db(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        yield db, db.get(User, seeded_identity["user_id"])


def hub_network(solved=True, priced=False):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-07-01", periods=H, freq="h"))
    n.add("Bus", "grid", v_nom=110.0)
    n.add("Bus", "mv", v_nom=20.0)
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=500.0)
    n.add("Link", "grid_import", bus0="grid", bus1="mv", p_nom=60.0, efficiency=0.99)
    n.add("Load", "dc_load", bus="mv", p_set=40.0)
    n.add("Generator", "pv", bus="mv", carrier="solar", p_nom=20.0)
    n.add("StorageUnit", "bess", bus="mv", carrier="battery", p_nom=10.0, max_hours=2.0)
    if priced:
        n.generators.loc["grid_supply", "marginal_cost"] = 50.0
    n.buses["eh_poc"] = [True, False]
    n.buses["eh_sk_mva"] = [2000.0, float("nan")]
    if solved:
        k = np.arange(H)
        pv = np.clip(np.sin(np.pi * k / H), 0, None) * 20.0
        bess = np.where(k % 2 == 0, -5.0, 5.0)
        load = np.full(H, 40.0)
        n.generators_t.p = pd.DataFrame({"pv": pv, "grid_supply": load - pv - bess}, index=n.snapshots)
        n.storage_units_t.p = pd.DataFrame({"bess": bess}, index=n.snapshots)
        n.loads_t.p = pd.DataFrame({"dc_load": load}, index=n.snapshots)
        n.links_t.p0 = pd.DataFrame({"grid_import": (load - pv - bess) / 0.99}, index=n.snapshots)
        n.links_t.p1 = -0.99 * n.links_t.p0
    return n


@pytest.fixture
def hub(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Campus Hub")
    hub_network(priced=True).export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    return row


@pytest.fixture
def study(user_and_db):
    db, user = user_and_db
    created = gs.create_study(db, user, "Planning Study", config={"hours": 24, "k": 1, "window": 24, "overlap": 0})
    return db.get(Project, uuid.UUID(created["id"]))


@pytest.mark.parametrize("action", [
    lambda p: ce.get_state(p),
    lambda p: ce.draft(p),
    lambda p: ce.save_campus(p, "campus: {}"),
    lambda p: ce.run(p, {}),
    lambda p: ce.get_library(p),
    lambda p: ce.save_library(p, "x: 1"),
    lambda p: ce.reset_library(p),
    lambda p: ce.get_investment(p),
])
def test_every_action_refuses_a_project_of_another_kind(study, action):
    with pytest.raises(HTTPException) as exc:
        action(study)
    assert exc.value.status_code == 409 and exc.value.detail["error_kind"] == "campus_wrong_project_kind"


def test_a_project_never_saved_cannot_be_drafted(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Never Saved")
    with pytest.raises(HTTPException) as exc:
        ce.draft(row)
    assert exc.value.status_code == 422 and "save" in exc.value.detail


def test_a_project_saved_but_not_solved_cannot_be_drafted(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Unsolved")
    hub_network(solved=False).export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    with pytest.raises(HTTPException) as exc:
        ce.draft(row)
    assert exc.value.status_code == 422 and "solve" in exc.value.detail


def test_a_draft_comes_from_the_project_and_is_kept_as_the_campus_file(hub):
    out = ce.draft(hub)
    spec = yaml.safe_load(out["campus_yaml"])
    assert spec["campus"]["pcc"]["pypsa_name"] == "grid"
    state = ce.get_state(hub)
    assert state["campus_yaml"] == out["campus_yaml"] and state["results"] is None
    assert "eu_rfg_dcc_ce" in state["profiles"]


def test_drafting_again_does_not_overwrite_edits_unless_asked(hub):
    ce.draft(hub)
    with pytest.raises(HTTPException) as exc:
        ce.draft(hub)
    assert exc.value.status_code == 409 and "overwrite" in exc.value.detail
    assert ce.draft(hub, overwrite=True)["campus_yaml"]


def _with_blocks(hub, **blocks):
    """The hub's campus file with ``blocks`` added by hand; returns the file and its text."""
    spec = yaml.safe_load(ce.draft(hub, overwrite=True)["campus_yaml"])
    spec["campus"].update(blocks)
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    return path, path.read_text()


SWITCHES = {"BC-20": {"kind": "bus_coupler", "from_bus": "A", "to_bus": "B", "normal_position": "open"}}
INTERLOCKS = {"IL": {"members": ["T1", "T2"], "max_closed": 1}}


@pytest.mark.parametrize("blocks, named", [
    ({"switches": SWITCHES}, "switches"), ({"interlocks": INTERLOCKS}, "interlocks"),
    ({"switches": SWITCHES, "interlocks": INTERLOCKS}, "switches and interlocks")])
@pytest.mark.parametrize("draft", [ce.draft, ce.planned_draft])
def test_drafting_again_never_drops_switches_or_interlocks(hub, blocks, named, draft):
    path, text = _with_blocks(hub, **blocks)
    with pytest.raises(HTTPException) as exc:
        draft(hub, overwrite=True)
    assert exc.value.status_code == 422
    assert f"The campus file has {named}, which a new draft would delete" in exc.value.detail
    assert path.read_text() == text


@pytest.mark.parametrize("text", ["campus: {switches: null, interlocks: {}}", "campus: [", "- a", "", "campus: null"])
def test_a_file_without_switches_or_that_cannot_be_read_is_still_replaced(hub, text):
    path, _ = _with_blocks(hub)
    path.write_text(text)
    assert ce.draft(hub, overwrite=True)["campus_yaml"] == path.read_text()


@pytest.mark.parametrize("raw", [b"campus:\n  switches: {BC: {kind: tie}\n", b"switches: {BC: 1}\n", b"\xff\nswitches:\n",
                                 b"campus:\n  switches: " + b"[" * 5_000 + b"]" * 5_000, b"campus:\n  switches: " + b"9" * 5_000,
                                 "campus: {switches: {BC: 1}}".encode("utf-16")],
                         ids=["yaml error", "beside the campus", "not text", "very deep", "long number", "UTF-16"])
def test_a_file_that_is_no_campus_but_names_switches_is_not_replaced(hub, raw):
    path, _ = _with_blocks(hub)
    path.write_bytes(raw)
    with pytest.raises(HTTPException) as exc:
        ce.draft(hub, overwrite=True)
    assert exc.value.status_code == 422 and "The campus file has switches" in exc.value.detail
    assert path.read_bytes() == raw


@pytest.mark.parametrize("blocks, named", [({"switches": SWITCHES}, "switches"), ({"interlocks": INTERLOCKS}, "interlocks")])
@pytest.mark.parametrize("draft", [ce.draft, ce.planned_draft])
def test_drafting_again_never_drops_a_block_beside_the_campus(hub, blocks, named, draft):
    path, text = _with_blocks(hub)
    path.write_text(text := text + yaml.safe_dump(blocks))
    with pytest.raises(HTTPException) as exc:
        draft(hub, overwrite=True)
    assert exc.value.status_code == 422
    assert f"The campus file has {named}, which a new draft would delete" in exc.value.detail
    assert path.read_text() == text


@pytest.mark.parametrize("beside, says", [(False, "unknown bus 'A'"), (True, "switches stand beside “campus”")])
def test_a_campus_with_wrong_switches_is_not_saved_and_not_run(hub, beside, says):
    path, text = _with_blocks(hub, **({} if beside else {"switches": SWITCHES}))
    if beside:
        path.write_text(text := text + yaml.safe_dump({"switches": SWITCHES}))
    for action in (lambda: ce.save_campus(hub, text), lambda: ce.run(hub, {})):
        with pytest.raises(HTTPException) as exc:
            action()
        assert exc.value.status_code == 422 and says in str(exc.value.detail)
    assert path.read_text() == text
    assert not (ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_YAML).exists()
    assert ce.get_state(hub)["campus_yaml"] == text


def test_a_saved_campus_is_validated_and_a_bad_one_is_refused_with_the_field(hub):
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 1e9
    with pytest.raises(HTTPException) as exc:
        ce.save_campus(hub, yaml.safe_dump(spec))
    assert exc.value.status_code == 422 and "sk_min_mva" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        ce.save_campus(hub, "campus: [unclosed")
    assert exc.value.status_code == 422 and "YAML" in exc.value.detail
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 1500.0
    ce.save_campus(hub, yaml.safe_dump(spec))
    assert yaml.safe_load(ce.get_state(hub)["campus_yaml"]) == spec


def test_an_oversized_campus_file_is_refused(hub):
    with pytest.raises(HTTPException) as exc:
        ce.save_campus(hub, "x" * (ce.MAX_CAMPUS_BYTES + 1))
    assert exc.value.status_code == 413


def test_running_without_a_campus_asks_for_one(hub):
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, {})
    assert exc.value.status_code == 422 and "campus" in exc.value.detail


def test_a_run_sizes_the_campus_and_its_results_read_back(hub):
    ce.draft(hub)
    out = ce.run(hub, {"k": 1, "pf": 0.95, "margin": 0.1, "n_minus_1": True})
    res = out["results"]
    assert [r["check"] for r in res["compliance"]] == [
        "pcc_reactive", "pcc_voltage", "campus_voltage", "transformer_loading", "switchgear", "pcc_q_band",
        "pcc_power_factor"]
    # what no steady-state check can show, for the app's "Needs an RMS study" line
    assert isinstance(res["reported_requirements"], list)
    assert all(r["status"] == "reported" and r["requirement"] for r in res["reported_requirements"])
    assert res["transformers"][0]["margin"] == 0.1
    assert res["requirement"]["pf"] == 0.95 and res["requirement"]["source"] == "assumed"
    assert res["selection"] and {"period", "hour", "reasons"} <= set(res["selection"][0])
    assert res["short_circuit"] and res["compensation"]
    state = ce.get_state(hub)
    assert state["results"] == res and state["settings"]["pf"] == 0.95 and not state["stale"]


def test_the_sizing_judges_every_hour_and_reports_each_one(hub):
    ce.draft(hub)
    done = []
    res = ce.run(hub, {"k": 1, "invest": False}, hour_progress=lambda *of: done.append(of))["results"]
    assert res["hours"]["hours_total"] == res["hours"]["hours_judged"] == H and done[-1][0] == done[-1][1] and 1 < len(done) <= H
    row = next(r for r in res["compliance"] if r["check"] == "transformer_loading")
    assert (row["hours_judged"], row["hours_failing"], row["hours_unsolved"]) == (H, 0, 0)
    # the reactive table lists the studied hours, not all of them
    studied = ce.cs.study_hours(ce.campus_dir(hub) / "run")
    assert {(r["period"], r["hour"]) for r in res["reactive"]} == set(zip(studied["period"], studied["hour"]))
    assert len(studied) < H


@pytest.mark.parametrize("older", ["no record", "no rule"])
def test_a_run_that_judged_the_chosen_hours_only_is_out_of_date(hub, older):
    ce.draft(hub)
    assert ce.run(hub, {"k": 1, "invest": False})["chosen_hours_only"] is False
    record = ce.campus_dir(hub) / "run" / ce.cs.HOURS_JSON
    if older == "no record":
        record.unlink()
    else:
        record.write_text(json.dumps({k: v for k, v in json.loads(record.read_text()).items() if k != "hours_rule"}))
    state = ce.get_state(hub)
    assert state["stale"] is True and state["chosen_hours_only"] is True
    assert state["results"]["compliance"]
    (record.parent / ce.cs.COMPLIANCE_CSV).unlink()       # a run without checks judged nothing
    assert not ce._judged_chosen_hours_only(ce.campus_dir(hub))


def test_a_stop_between_two_hours_keeps_the_earlier_run(hub):
    ce.draft(hub)
    before = ce.run(hub, {"k": 1, "invest": False})
    seen = []
    with pytest.raises(ce.CampusRunAborted):
        ce.run(hub, {"k": 1, "invest": False, "margin": 0.3}, hour_progress=lambda *of: seen.append(of),
               should_stop=lambda: len(seen) >= 2)
    assert 2 <= len(seen) < H
    after = ce.get_state(hub)
    assert after["results"] == before["results"] and after["stale"] is False


def _curve_profile(hub, name="with_curve"):
    """A published profile with a per-unit reactive capability curve (DC 15; generic values, SAGC-1)."""
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code("generic_assumed", raw=True)
    p["q_capability_unit"] = {"points": [[0.0, -0.5, 0.5], [0.5, -0.95, 0.95], [1.0, -0.3, 0.3]],
                              "clause": "generic test clause", "source": "code"}
    ce.grid_codes_dir(hub).mkdir(parents=True, exist_ok=True)
    (ce.grid_codes_dir(hub) / f"{name}.yaml").write_text(yaml.safe_dump(p, sort_keys=False))
    return name


def test_the_unit_q_curve_table_reads_back_only_for_a_grid_code_with_the_curve(hub):
    ce.draft(hub)
    res = ce.run(hub, {"k": 1, "profile": _curve_profile(hub)})["results"]
    rows = res["ibr_q_curve"]
    assert rows and {"unit", "p_pu", "q_min_req_mvar", "q_max_req_mvar", "available_mvar", "shortfall_mvar",
                     "status", "detail", "clause", "source"} <= set(rows[0])
    assert {r["status"] for r in rows} <= {"pass", "fail", "reported"} and not res["ibr_q_curve_not_computed"]
    assert {r["clause"] for r in rows} == {"generic test clause"}
    res = ce.run(hub, {"k": 1})["results"]                      # the default profile has no curve
    assert res["ibr_q_curve"] is None and not res["ibr_q_curve_not_computed"]


def test_a_run_from_before_the_q_curve_table_says_it_was_not_computed(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1, "profile": _curve_profile(hub)})
    run = ce.campus_dir(hub) / "run"
    # A run from before the table and the kept profile: neither file.
    (run / ce.cs.IBR_Q_CURVE_CSV).unlink()
    (run / ce.PROFILE_USED_FILE).unlink()
    res = ce.get_state(hub)["results"]
    assert res["ibr_q_curve"] is None and res["ibr_q_curve_not_computed"] is True
    # The same old run held to a grid code without the curve has nothing to say.
    settings = json.loads((ce.campus_dir(hub) / ce.SETTINGS_FILE).read_text())
    (ce.campus_dir(hub) / ce.SETTINGS_FILE).write_text(json.dumps({**settings, "profile": "generic_assumed"}))
    assert ce.get_state(hub)["results"]["ibr_q_curve_not_computed"] is False


@pytest.mark.parametrize("plant, pf, stale", [(True, None, True), (False, None, False), (True, 0.95, False)])
def test_a_run_from_before_the_site_class_is_out_of_date_only_for_a_generating_plant(hub, plant, pf, stale):
    """Such a run judged every site by the limit for demand sites; a stated power factor holds for both classes."""
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    spec["campus"]["pcc"]["generating_plant"] = plant
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, {"k": 1, "n_minus_1": False, "pf": pf})
    assert ce.get_state(hub)["stale"] is False
    f = ce.campus_dir(hub) / "run" / "campus_requirement.json"
    req = json.loads(f.read_text())
    for key in ("generating_plant", "site_class", "site_class_stated"):
        del req[key]
    f.write_text(json.dumps(req))
    assert ce.get_state(hub)["stale"] is stale


@pytest.mark.parametrize("text", ["{", "[1]", "null", None])
def test_a_run_whose_requirement_cannot_be_read_is_out_of_date(hub, text):
    ce.draft(hub)
    ce.run(hub, {"k": 1, "n_minus_1": False})
    assert ce.get_state(hub)["stale"] is False
    f = ce.campus_dir(hub) / "run" / "campus_requirement.json"
    f.unlink() if text is None else f.write_text(text)
    assert ce._stale(hub, ce.campus_dir(hub)) is True
def test_results_from_before_the_check_for_one_connection_are_stale(hub, monkeypatch):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    run = ce.campus_dir(hub) / "run"
    assert not ce.get_state(hub)["stale"] and not ce.unstated_not_recorded(run)
    pair = {"C1": ["grid_export", "grid_import"]}
    asked = []
    monkeypatch.setattr(ce.cs, "run_unstated", lambda r: asked.append(r) or pair)
    ce._unstated_in_run.cache_clear()
    assert ce.get_state(hub)["stale"] and ce.get_state(hub)["stale"]
    assert asked == [run]                                     # the project is read once per run
    m = json.loads((run / ce.cs.CAMPUS_MANIFEST).read_text())
    (run / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps({**m, ce.cs.UNSTATED: pair}))
    assert not ce.get_state(hub)["stale"]                     # it says so itself: its passes are already "not judged"
    ce._unstated_in_run.cache_clear()


@pytest.mark.parametrize("periods, build_year, life, moved", [
    ([2030, 2040], 0, 25.0, True),
    ([2030, 2040], 2030, 25.0, False),
    ([2030, 2040], 0, float("inf"), False),
    ([2030], 0, 25.0, True),
    ([], 0, 25.0, False),
])
def test_a_run_that_read_other_years_than_the_solve_is_stale(hub, tmp_path, periods, build_year, life, moved):
    n = hub_network(priced=True)
    if periods:
        n.set_investment_periods(periods)
    n.generators.loc["pv", ["build_year", "lifetime"]] = [build_year, life]
    n.export_to_netcdf(str(project_registry.project_dir(hub) / "network.nc"))
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert ce.run_changes(hub) == ()
    path = ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_MANIFEST
    m = json.loads(path.read_text())
    assert m.pop("years_rule") == 1
    path.write_text(json.dumps(m))                            # as a run from before the rule
    assert ce.run_changes(hub) == ((ce.RUN_OTHER_YEARS,) if moved else ())
    assert ce.get_state(hub)["stale"] is moved
    # the project's folder moved, and the file at the old place is gone or another one since
    stray = tmp_path / "network.nc"
    stray.write_bytes(b"another")
    for old in ("/old/place/network.nc", str(stray)):
        path.write_text(json.dumps({**m, "network_path": old}))
        assert ce.run_changes(hub) == ((ce.RUN_OTHER_YEARS,) if moved else ())
    network = project_registry.project_dir(hub) / "network.nc"
    network.write_bytes(b"saved again")                       # no file as the run read it: the other checks answer
    assert ce.run_changes(hub) == (ce.RUN_INPUTS_CHANGED,)


def _older_run(hub, edit):
    """A run whose own campus file is ``edit``-ed, as an earlier version of the app may have left it."""
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    path = ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_YAML
    spec = yaml.safe_load(path.read_text())
    edit(spec["campus"])
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    ce._unstated_in_run.cache_clear()
    ce._unbuilt_in_run.cache_clear()
    return path.parent


def _name_no_text(campus):
    for block in ("transformers", "cables"):
        for element in (campus.get(block) or {}).values():
            element["pypsa_name"] = ["grid_import"]


def _unit_no_mapping(campus):
    campus["units"] = {uid: None for uid in campus["units"]}


def test_an_older_run_the_connection_check_cannot_read_is_out_of_date_and_the_page_opens(hub, monkeypatch):
    n = hub_network(priced=True)
    n.add("Link", "grid_export", bus0="mv", bus1="grid", p_nom=60.0)
    n.links_t.p0["grid_export"] = n.links_t.p1["grid_export"] = 0.0
    n.export_to_netcdf(str(project_registry.ensure_project_dir(hub) / "network.nc"))
    run = _older_run(hub, _name_no_text)
    path = run / ce.cs.CAMPUS_MANIFEST
    m = json.loads(path.read_text())
    m.pop(ce.cs.UNSTATED, None)
    path.write_text(json.dumps(m))
    monkeypatch.setattr(ce, "_counted_unbuilt", lambda run: False)     # this check alone
    with pytest.raises(TypeError):
        ce.cs.run_unstated(run)
    assert ce.unstated_not_recorded(run) is True
    state = ce.get_state(hub)
    assert state["stale"] and state["results"] is not None


def test_an_older_run_the_unbuilt_check_cannot_read_is_out_of_date_and_the_page_opens(hub, monkeypatch):
    run = _older_run(hub, _unit_no_mapping)
    table = pd.read_csv(run / ce.cs.HOURLY_CSV)
    table.assign(status=1, p_mw=0.0).to_csv(run / ce.cs.HOURLY_CSV, index=False)
    monkeypatch.setattr(ce, "unstated_not_recorded", lambda run: False)     # this check alone
    with pytest.raises(AttributeError):
        ce.cs.counted_unbuilt(run)
    assert ce._counted_unbuilt(run) is True
    state = ce.get_state(hub)
    assert state["stale"] and state["results"] is not None


@pytest.mark.parametrize("name, check", [("run_unstated", "unstated_not_recorded"), ("counted_unbuilt", "_counted_unbuilt")])
def test_a_check_that_cannot_read_a_run_is_asked_once_and_says_out_of_date(tmp_path, monkeypatch, name, check):
    """The page asks at every poll; the project is not read again each time."""
    asked = []

    def broken(run):
        asked.append(run)
        raise KeyError("any")

    monkeypatch.setattr(ce.cs, name, broken)
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"as the run read it")
    manifest = tmp_path / ce.cs.CAMPUS_MANIFEST
    manifest.write_text(json.dumps({"network_path": str(nc), "network_sha256": ce._file_digest(nc)}))
    for file in (ce.cs.CAMPUS_YAML, ce.cs.HOURLY_CSV):
        (tmp_path / file).write_text("")
    assert getattr(ce, check)(tmp_path) is True and getattr(ce, check)(tmp_path) is True
    assert asked == [tmp_path]
    manifest.write_text("cut off")
    assert getattr(ce, check)(tmp_path) is True


def test_the_unbuilt_check_follows_the_run_s_own_campus_file(hub, monkeypatch):
    """Without the file no stage reads the run; a changed one is read again."""
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    path = ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_YAML
    asked = []
    monkeypatch.setattr(ce.cs, "counted_unbuilt", lambda run: asked.append(run))
    ce._unbuilt_in_run.cache_clear()
    assert not ce._counted_unbuilt(path.parent) and not ce._counted_unbuilt(path.parent)
    assert len(asked) == 1
    text = path.read_text()
    path.write_text(text + "# changed\n")
    assert not ce._counted_unbuilt(path.parent) and len(asked) == 2
    path.unlink()
    monkeypatch.setattr(ce.cs, "counted_unbuilt", lambda run: ["bess"])
    assert ce._counted_unbuilt(path.parent) is False
    path.write_text(text + "# back\n")
    assert ce._counted_unbuilt(path.parent) is True
    ce._unbuilt_in_run.cache_clear()


def test_results_that_counted_a_unit_the_solve_did_not_build_are_stale_until_the_next_run(hub):
    """A run from before the limit of 1 W: the file's battery in service, the project's at a solver's remainder."""
    ce.draft(hub)
    n = hub_network(priced=True)
    n.storage_units.loc["bess", "p_nom"] = 1.4e-14
    n.storage_units_t.p[:] = 0.0
    n.export_to_netcdf(str(project_registry.ensure_project_dir(hub) / "network.nc"))
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    path = ce.campus_dir(hub) / "run" / ce.cs.HOURLY_CSV
    table = pd.read_csv(path)
    assert (table["status"] == 0).any()
    table.assign(status=1).to_csv(path, index=False)
    assert ce.get_state(hub)["stale"]
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]


def test_only_the_project_the_run_read_is_searched_for_open_links(tmp_path, monkeypatch):
    """No file of the run, no project path, a project that is gone or changed since: each is reported on its own."""
    monkeypatch.setattr(ce.cs, "run_unstated", lambda r: {"C1": ["a", "b"]})
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"as the run read it")
    read = {"network_path": str(nc), "network_sha256": ce._file_digest(nc)}

    def asked(manifest):
        if manifest is not None:
            (tmp_path / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
        ce._unstated_in_run.cache_clear()
        return ce.unstated_not_recorded(tmp_path)

    assert asked(None) is False
    assert asked({}) is False
    assert asked(read) is False                               # without its campus file no stage reads the run
    (tmp_path / ce.cs.CAMPUS_YAML).write_text("campus: {}")
    assert asked(read) is True
    assert asked({**read, "network_path": str(tmp_path / "gone.nc")}) is False
    nc.write_bytes(b"edited")
    assert asked(read) is False
    ce._unstated_in_run.cache_clear()


def test_the_app_prepares_a_run_before_it_sizes_it(hub, monkeypatch):
    """So a run from before links that may be one connection were looked for is never sized as it is."""
    order = []
    for name in ("prepare_campus", "size_campus"):
        real = getattr(ce.cs, name)
        monkeypatch.setattr(ce.cs, name, lambda *a, _n=name, _f=real, **k: (order.append(_n), _f(*a, **k))[1])
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert order == ["prepare_campus", "size_campus"]


@pytest.mark.parametrize(("as_is", "after", "says"), [
    ("unknown", "unknown", "Not judged: two links may be one connection."),
    ("fail", "fail", "The split of the flow over two links may be the only cause."),
    ("fail", "unknown", "As is: the split of the flow over two links may be the only cause. With the assets: not judged."),
    ("fail", "not_applicable", "As is: the split of the flow over two links may be the only cause."),
])
def test_a_compliance_row_says_what_open_links_mean_for_each_verdict(tmp_path, as_is, after, says):
    pair = {"C1": ["a", "b"], "C2": ["a", "b"]}
    why = ce.cs.unstated_reason(pair)
    note = {"fail": ce.cs.SPLIT_FAIL_NOTE, "unknown": ce.cs.UNJUDGED_NOTE}
    row = {"check": "pcc_reactive", "status_as_is": as_is, "status_with_measures": after,
           "detail": f"{note[as_is]}{why}{ce.cs.AS_DRAWN}as is",
           "detail_with_measures": f"{note.get(after, '')}{why}{ce.cs.AS_DRAWN}worst at POI"}
    other = {"check": "pcc_voltage", "status_as_is": "pass", "status_with_measures": "pass", "detail": "x",
             "detail_with_measures": "y"}
    (tmp_path / ce.cs.CAMPUS_MANIFEST).write_text("{}")
    plain = {"compliance": None, "compliance_invested": [dict(row), dict(other)]}
    assert ce._links_reason(tmp_path, json.loads(json.dumps(plain))) == plain
    (tmp_path / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps({ce.cs.UNSTATED: pair}))
    out = ce._links_reason(tmp_path, plain)
    got, untouched = out["compliance_invested"]
    assert out["links_reason"] == why and (got["links_note"], got["as_drawn"]) == (says, "worst at POI")
    assert untouched == other


def test_results_turn_stale_when_the_campus_changes(hub):
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    ce.run(hub, {"k": 1})
    spec["campus"]["pcc"]["sk_max_mva"]["value"] = 2500.0
    ce.save_campus(hub, yaml.safe_dump(spec))
    assert ce.get_state(hub)["stale"]


def _summary(text):
    """A run's summary with ``text``'s rules and the others as they are now; any other ``text`` as it stands."""
    from gridspine.static.every_hour import HOURS_RULE
    from gridspine.static.frequency import EVENT_RULE, RUNNING_RULE
    from gridspine.static.island_sc import FAULT_RULE

    now = {"running_rule": RUNNING_RULE, "fault_rule": FAULT_RULE, "event_rule": EVENT_RULE, "hours_rule": HOURS_RULE}
    if "_rule" not in text:
        return text
    return json.dumps({**now, **{k: now[k] if v == "%s" else v for k, v in json.loads(text).items()}})


@pytest.mark.parametrize("name, text, stale", [
    (ce.cs.FREQ_SUMMARY_JSON, '{"hours_rule": null}', True),          # judged at the critical hours only
    (ce.cs.ISLAND_STATIC_SUMMARY_JSON, '{"hours_rule": null}', False),  # its own hours, its own mark
    *((name, text, stale) for name in (ce.cs.FREQ_SUMMARY_JSON, ce.cs.ISLAND_STATIC_SUMMARY_JSON) for text, stale in (
        ('{"running_rule": "%s"}', False), ('{"running_rule": "older"}', True), ("{}", True), ("[]", True), ("{", True)))])
def test_a_run_whose_island_checks_counted_the_gensets_by_another_rule_is_stale(hub, name, text, stale):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    path = ce.campus_dir(hub) / "run" / name
    path.write_text(_summary(text))
    assert bool(ce.get_state(hub)["stale"]) is stale


@pytest.mark.parametrize("stored", [{}, {"event_rule": "older"}])
def test_a_run_whose_frequency_events_were_judged_by_another_rule_is_stale(hub, stored):
    from gridspine.static.frequency import RUNNING_RULE

    ce.draft(hub)
    ce.run(hub, {"k": 1})
    run = ce.campus_dir(hub) / "run"
    (run / ce.cs.ISLAND_STATIC_SUMMARY_JSON).write_text(_summary('{"running_rule": "%s"}'))
    assert not ce.get_state(hub)["stale"]                     # the steady state has no events
    (run / ce.cs.FREQ_SUMMARY_JSON).write_text(json.dumps({"running_rule": RUNNING_RULE, **stored}))
    assert ce.get_state(hub)["stale"]


@pytest.mark.parametrize("text, stale", [
    ('{"fault_rule": "%s"}', False), ('{"fault_rule": "older"}', True), ("{}", True), ("[]", True), ("{", True)])
def test_a_run_whose_island_fault_currents_were_calculated_another_way_is_stale(hub, text, stale):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    path = ce.campus_dir(hub) / "run" / ce.cs.ISLAND_STATIC_SUMMARY_JSON
    path.write_text(_summary(text))
    assert bool(ce.get_state(hub)["stale"]) is stale


@pytest.mark.parametrize("kv, old_table, stale", [
    (0.4, True, True), (1.0, True, True), (20.0, True, False), (0.4, False, False)])
def test_a_run_with_the_earlier_minimum_at_low_voltage_is_stale(hub, kv, old_table, stale):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    path = ce.campus_dir(hub) / "run" / ce.cs.SHORT_CIRCUIT_CSV
    table = pd.read_csv(path)
    assert "ikss_min_end_ka" in table and not ce.get_state(hub)["stale"]
    table.loc[0, "vn_kv"] = kv
    (table.drop(columns="ikss_min_end_ka") if old_table else table).to_csv(path, index=False)
    assert bool(ce.get_state(hub)["stale"]) is stale


@pytest.mark.parametrize("text", ["", "bus\nA\n", "vn_kv\nlow\n"])
def test_a_fault_table_that_cannot_be_read_counts_as_the_earlier_minimum(tmp_path, text):
    assert ce._low_voltage_pins(tmp_path) == []
    (tmp_path / ce.cs.SHORT_CIRCUIT_CSV).write_text(text)
    assert ce.pin_stale("low-voltage-test", ce._low_voltage_pins(tmp_path))


@pytest.mark.parametrize("settings, match", [
    ({"k": 0}, "k"),
    ({"pf": 1.5}, "pf"),
    ({"margin": -0.1}, "margin"),
    ({"profile": "nowhere"}, "nowhere"),
    ({"cable_derating": 0}, "cable_derating"),
    ({"cable_derating": 80}, "cable_derating"),
    ({"cable_derating": True}, "cable_derating"),
    ({"cable_derating": "0.8"}, "cable_derating"),
])
def test_bad_settings_are_refused(hub, settings, match):
    ce.draft(hub)
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, settings)
    assert exc.value.status_code == 422 and match in exc.value.detail


def test_a_stored_profile_with_an_angle_limit_of_90_degrees_or_more_refuses_the_run_with_422(hub):
    """A published profile written before the 90 degree bound: a clean 422 naming the key, never a 500."""
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code("generic_assumed", raw=True)
    p["angle_limit_deg"] = {"value": 120.0, "clause": "Clause X.1", "source": "code"}
    ce.grid_codes_dir(hub).mkdir(parents=True, exist_ok=True)
    (ce.grid_codes_dir(hub) / "wide_angle.yaml").write_text(json.dumps(p))
    ce.draft(hub)
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, {"k": 1, "profile": "wide_angle"})
    assert exc.value.status_code == 422 and "angle_limit_deg" in exc.value.detail


def test_the_defaults_match_the_engines(hub):
    from gridspine.drivers import campus_study
    assert ce.DEFAULTS["k"] == campus_study.DEFAULT_K
    assert ce.DEFAULTS["profile"] == campus_study.DEFAULT_PROFILE


def test_a_build_without_the_engine_answers_503(hub, monkeypatch):
    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    monkeypatch.setattr(ce, "CAMPUS_IMPORT_ERROR", "no gridspine")
    with pytest.raises(HTTPException) as exc:
        ce.get_state(hub)
    assert exc.value.status_code == 503 and "no gridspine" in exc.value.detail


# --------------------------------------------------------------------------
# the asset library and the investment step (plan C9)
# --------------------------------------------------------------------------

def default_library_text() -> str:
    from gridspine.drivers import campus_study
    return campus_study.ASSET_LIBRARY_PATH.read_text()


def library_with(change) -> str:
    data = yaml.safe_load(default_library_text())
    change(data)
    return yaml.safe_dump(data, sort_keys=False)


def scaled_capex(factor):
    def change(data):
        for kind in ("transformers", "capacitor_banks", "shunt_reactors", "statcoms", "switchgear"):
            for e in data[kind]:
                e["capex_eur"]["value"] *= factor
        for e in data["cables"]:
            e["capex_eur_per_km"]["value"] *= factor
    return change


def test_the_library_is_the_shipped_default_until_the_user_saves_a_copy(hub):
    out = ce.get_library(hub)
    assert out["is_default"] is True and out["yaml"] == default_library_text()
    assert not (ce.campus_dir(hub) / ce.LIBRARY_FILE).exists()


def test_a_saved_library_is_kept_in_the_project_and_read_back(hub):
    text = library_with(scaled_capex(2))
    out = ce.save_library(hub, text)
    assert out == {"yaml": text, "is_default": False}
    assert (ce.campus_dir(hub) / ce.LIBRARY_FILE).read_text() == text
    assert ce.get_library(hub) == {"yaml": text, "is_default": False}


def test_a_library_that_does_not_load_is_refused_with_the_field_and_nothing_is_kept(hub):
    def break_it(data):
        data["transformers"][0]["capex_eur"]["value"] = -5
    with pytest.raises(HTTPException) as exc:
        ce.save_library(hub, library_with(break_it))
    assert exc.value.status_code == 422
    assert "capex_eur" in exc.value.detail and data_id(0) in exc.value.detail
    assert ce.get_library(hub)["is_default"] is True


def data_id(i):
    return yaml.safe_load(default_library_text())["transformers"][i]["id"]


def test_a_missing_field_is_named(hub):
    def drop(data):
        del data["cables"][0]["max_i_ka"]
    with pytest.raises(HTTPException) as exc:
        ce.save_library(hub, library_with(drop))
    assert exc.value.status_code == 422 and "max_i_ka" in exc.value.detail


@pytest.mark.parametrize("text, match", [("transformers: [unclosed", "YAML"), ("- just\n- a list\n", "mapping")])
def test_a_library_that_is_not_a_yaml_mapping_is_refused(hub, text, match):
    with pytest.raises(HTTPException) as exc:
        ce.save_library(hub, text)
    assert exc.value.status_code == 422 and match in exc.value.detail
    assert ce.get_library(hub)["is_default"] is True


def test_an_oversized_library_is_refused_and_a_bad_save_keeps_the_previous_copy(hub):
    good = library_with(scaled_capex(2))
    ce.save_library(hub, good)
    with pytest.raises(HTTPException) as exc:
        ce.save_library(hub, "x" * (ce.MAX_LIBRARY_BYTES + 1))
    assert exc.value.status_code == 413
    with pytest.raises(HTTPException):
        ce.save_library(hub, "not: a library")
    assert ce.get_library(hub)["yaml"] == good
    assert sorted(p.name for p in ce.campus_dir(hub).iterdir() if p.is_file()) == [ce.LIBRARY_FILE]


def test_a_library_exactly_at_the_size_cap_is_not_refused_for_size(hub):
    text = default_library_text()
    text += "\n" + "#" * (ce.MAX_LIBRARY_BYTES - len(text.encode()) - 1)
    assert len(text.encode()) == ce.MAX_LIBRARY_BYTES
    assert ce.save_library(hub, text)["is_default"] is False


def test_reset_deletes_the_project_copy(hub):
    ce.save_library(hub, library_with(scaled_capex(2)))
    out = ce.reset_library(hub)
    assert out == {"yaml": default_library_text(), "is_default": True}
    assert not (ce.campus_dir(hub) / ce.LIBRARY_FILE).exists()
    assert ce.reset_library(hub)["is_default"] is True          # nothing to delete is not an error


INVESTMENT_KEYS = {"need", "library_id", "kind", "units", "invest_period", "capex_eur", "annualised_eur_per_a",
                   "existing", "status", "reason"}


def test_a_run_buys_the_assets_and_the_state_reads_them_back(hub):
    ce.draft(hub)
    out = ce.run(hub, {"k": 1, "pf": 0.95})
    res = out["results"]
    assert res["investment"] and INVESTMENT_KEYS <= set(res["investment"][0])
    chosen = [r for r in res["investment"] if r["status"] == "chosen"]
    assert chosen and all(r["capex_eur"] > 0 and r["annualised_eur_per_a"] > 0 for r in chosen)
    assert res["cost"][0]["period"] == 2030
    assert res["cost"][0]["capex_eur"] == pytest.approx(sum(r["capex_eur"] for r in chosen))
    assert res["cost"][0]["annualised_eur_per_a"] == pytest.approx(sum(r["annualised_eur_per_a"] for r in chosen))
    assert "value_with_measures" in res["compliance_invested"][0]
    assert {r["check"] for r in res["compliance_invested"]} >= {"pcc_reactive", "transformer_loading", "cable_loading"}
    assert res["history"] == [] and res["unresolved"] == []
    assert ce.get_state(hub)["results"] == res and out["settings"]["invest"] is True


def test_a_run_without_invest_has_no_investment_and_clears_the_previous_one(hub):
    ce.draft(hub)
    first = ce.run(hub, {"k": 1, "invest": True})["results"]
    assert first["investment"]
    run_dir = ce.campus_dir(hub) / "run"
    assert (run_dir / ce.cs.INVESTMENT_CSV).is_file()
    out = ce.run(hub, {"k": 1, "invest": False})
    res = out["results"]
    for key in ("investment", "cost", "compliance_invested", "history", "unresolved"):
        assert res[key] is None, key
    assert res["compliance"] and out["settings"]["invest"] is False
    for name in (ce.cs.INVESTMENT_CSV, ce.cs.COST_CSV, ce.cs.INVESTED_YAML, ce.cs.COMPLIANCE_INVESTED_CSV,
                 ce.cs.INVEST_HISTORY_CSV, ce.cs.INVEST_DISPATCH_CSV, ce.cs.INVEST_TAPS_CSV, ce.USED_LIBRARY_FILE):
        assert not (run_dir / name).exists(), name
    assert res["taps"] is None and res["tap_hours_moved"] is None
    assert not out["stale"]


def test_invest_defaults_to_on_and_the_operator_owns_no_switchgear_by_default():
    assert ce.DEFAULTS["invest"] is True
    assert ce.DEFAULTS["pcc_switchgear_by_operator"] is False
    assert ce.DEFAULTS["pcc_tap_control"] == "campus"                  # plan C15: the campus moves its PCC taps


def pcc_switchgear_rows(res):
    return [r for r in res["investment"] if r["need"] == "switchgear GRID"]


def test_the_pcc_switchgear_is_costed_to_the_campus_unless_the_operator_owns_it(hub):
    ce.draft(hub)
    mine = ce.run(hub, {"k": 1, "pf": 0.95})
    from gridspine.static.campus_invest import ParallelRules
    hours = {"hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12}
    rules = ParallelRules().scope()                   # plan C13: the rules for adding units, written with the run
    def scope(res):                                   # plan C14 adds the horizon, the hub's one period: one year
        assert res["results"]["scope"]["horizon"]["period_years"] == {"2030": 1}
        assert res["results"]["scope"]["band_distance"] and res["results"]["scope"]["band_hours_outside"] == 0
        return {k: v for k, v in res["results"]["scope"].items()
                if k not in ("horizon", "band_distance", "band_hours_outside")}
    assert scope(mine) == {"pcc_switchgear": "campus", "parallel": rules, "pcc_tap_control": "campus", **hours}
    assert mine["settings"]["pcc_switchgear_by_operator"] is False
    assert [r["status"] for r in pcc_switchgear_rows(mine["results"])] == ["chosen"]
    theirs = ce.run(hub, {"k": 1, "pf": 0.95, "pcc_switchgear_by_operator": True})
    assert scope(theirs) == {"pcc_switchgear": "grid_operator", "parallel": rules, "pcc_tap_control": "campus",
                             **hours}
    assert theirs["settings"]["pcc_switchgear_by_operator"] is True
    assert not [r for r in pcc_switchgear_rows(theirs["results"]) if r["status"] == "chosen"]
    assert theirs["results"]["cost"][0]["capex_eur"] < mine["results"]["cost"][0]["capex_eur"]


def test_the_engine_is_told_who_buys_the_pcc_switchgear(hub, monkeypatch):
    ce.draft(hub)
    seen = []
    real = ce.cs.invest_campus
    monkeypatch.setattr(ce.cs, "invest_campus",
                        lambda run_dir, library=None, **kw: seen.append(kw["pcc_switchgear"]) or real(run_dir, library, **kw))
    ce.run(hub, {"k": 1})
    ce.run(hub, {"k": 1, "pcc_switchgear_by_operator": True})
    assert seen == [True, False]


def test_who_moves_the_pcc_taps_reaches_the_engine_and_is_saved_with_the_settings(hub, monkeypatch):
    """Plan C15: ``pcc_tap_control`` is a run setting (campus by default),
    passed to the engine, saved, and written to the scope; anything else
    is a 422 before the engine runs."""
    ce.draft(hub)
    seen = []
    real = ce.cs.invest_campus
    monkeypatch.setattr(ce.cs, "invest_campus",
                        lambda run_dir, library=None, **kw: seen.append(kw["pcc_tap_control"]) or real(run_dir, library, **kw))
    mine = ce.run(hub, {"k": 1})
    theirs = ce.run(hub, {"k": 1, "pcc_tap_control": "grid_operator"})
    assert seen == ["campus", "grid_operator"]
    assert mine["settings"]["pcc_tap_control"] == "campus"
    assert theirs["settings"]["pcc_tap_control"] == "grid_operator"
    assert theirs["results"]["scope"]["pcc_tap_control"] == "grid_operator"
    with pytest.raises(HTTPException) as e:
        ce.run(hub, {"k": 1, "pcc_tap_control": "operator"})
    assert e.value.status_code == 422 and "pcc_tap_control" in e.value.detail
    assert seen == ["campus", "grid_operator"]


def test_the_usable_cable_current_reaches_both_tools_and_is_saved_with_the_settings(hub, monkeypatch):
    """CABLE-80-1: one share for the investment and the equipment schedule, 80 % unless the user types another."""
    from services import equipment_schedule

    assert ce.DEFAULTS["cable_derating"] == ce.cs.CableAssumptions().derating == 0.8
    ce.draft(hub)
    seen = []
    for name in ("invest_campus", "rate_campus"):
        real = getattr(ce.cs, name)
        monkeypatch.setattr(ce.cs, name, lambda *a, _n=name, _r=real, **kw: seen.append((_n, kw["cables"].derating)) or _r(*a, **kw))

    def shown():
        rows = equipment_schedule.for_project(hub)["assumptions"]
        return next((a["value"], a["unit"], a["source"]) for a in rows if a["name"] == "derating")

    assert ce.run(hub, {"k": 1})["settings"]["cable_derating"] == 0.8
    assert shown() == (80.0, "% of rated", "assumed")
    assert ce.run(hub, {"k": 1, "cable_derating": 0.7})["settings"]["cable_derating"] == 0.7
    assert shown() == (70.0, "% of rated", "declared")
    assert sorted(seen) == [("invest_campus", 0.7), ("invest_campus", 0.8), ("rate_campus", 0.7), ("rate_campus", 0.8)]


def test_a_study_that_bought_a_cable_at_its_full_current_is_out_of_date(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    d = ce.campus_dir(hub)
    saved = d / ce.SETTINGS_FILE
    old = {k: v for k, v in json.loads(saved.read_text()).items() if k != "cable_derating"}
    path = d / "run" / ce.cs.INVESTMENT_CSV
    bought = pd.read_csv(path)
    saved.write_text(json.dumps(old))
    assert not ce._stale(hub, d)                          # it bought no cable: nothing changes for it
    bought.loc[0, ["kind", "status"]] = ["cable", "unresolved"]
    bought.to_csv(path, index=False)
    assert not ce._stale(hub, d)
    bought.loc[0, "status"] = "chosen"
    bought.to_csv(path, index=False)
    assert ce._stale(hub, d)
    chosen = ce._settings({"k": 1, "cable_derating": 1.0}, ce.profiles(hub), hub)
    assert chosen["cable_derating"] == 1.0
    saved.write_text(json.dumps(chosen))                            # chosen by the user: up to date
    assert not ce._stale(hub, d)
    saved.write_text(json.dumps(old))
    path.unlink()                                                   # sized without an investment
    assert not ce._stale(hub, d)
    saved.unlink()
    assert not ce._stale(hub, d)


def test_the_hours_that_moved_a_tap_are_counted_once_each(tmp_path, monkeypatch):
    """Counted by hand: hour 7 moved two units in two cases, hour 19 one,
    hour 3 none; a run that did not invest has no count. The rows handed out
    are the furthest moves, in the table's own order."""
    row = lambda h, case, unit, moved: {"period": 2030, "hour": h, "case": case, "transformer": unit,
                                        "group": "TR1+TR2", "tap_pos": moved, "ratio_pct": 100.0, "moved_by": moved}
    taps = [row(7, "intact", "TR1", -2), row(7, "intact", "TR2", -2), row(7, "N-1:TR1", "TR2", -4),
            row(19, "intact", "TR1", 1), row(3, "intact", "TR1", 0)]
    table = tmp_path / "taps.csv"
    assert ce._taps(table) == {"taps": None, "tap_positions": None, "tap_hours_moved": None}
    pd.DataFrame(taps).to_csv(table, index=False)
    assert ce._taps(table) == {"taps": taps, "tap_positions": 5, "tap_hours_moved": 2}
    monkeypatch.setattr(ce, "TAP_ROWS", 2)
    assert ce._taps(table) == {"taps": [taps[0], taps[2]], "tap_positions": 5, "tap_hours_moved": 2}
    pd.DataFrame(taps[:0], columns=list(taps[0])).to_csv(table, index=False)
    assert ce._taps(table) == {"taps": [], "tap_positions": 0, "tap_hours_moved": 0}


def test_the_taps_are_read_back_with_the_results_and_the_hours_that_moved_one_are_counted(hub):
    """The drafted campus has no tap data: the taps table is empty and no
    hour moved a tap. With on-load taps on every transformer, the table
    lists them per hour and case, and the count is the hours where any
    moved (by hand from the table)."""
    ce.draft(hub)
    res = ce.run(hub, {"k": 1})["results"]
    assert res["taps"] == [] and res["tap_hours_moved"] == 0
    d = ce.campus_dir(hub)
    spec = yaml.safe_load((d / ce.CAMPUS_FILE).read_text())
    for tr in spec["campus"]["transformers"].values():
        tr["existing"] = True
        tr["tap"] = {"changer": "on_load", "side": "hv", "neutral": 0, "min": -9, "max": 9,
                     "step_percent": {"value": 1.5, "source": "assumed"}, "pos": 4}
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    res = ce.run(hub, {"k": 1})["results"]
    taps = res["taps"]
    assert taps and set(taps[0]) == {"period", "hour", "case", "transformer", "group", "tap_pos", "ratio_pct",
                                     "moved_by"}
    moved = {(r["period"], r["hour"]) for r in taps if r["moved_by"] != 0}
    assert res["tap_hours_moved"] == len(moved)

def test_a_run_without_invest_has_no_scope(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    out = ce.run(hub, {"k": 1, "invest": False})
    assert out["results"]["scope"] is None
    assert not (ce.campus_dir(hub) / "run" / ce.cs.INVEST_SCOPE_JSON).exists()


def test_a_run_buys_from_the_project_library_and_the_shipped_one_without_a_copy(hub):
    ce.draft(hub)
    base = ce.run(hub, {"k": 1})["results"]["cost"][0]["capex_eur"]
    ce.save_library(hub, library_with(scaled_capex(2)))
    doubled = ce.run(hub, {"k": 1})["results"]["cost"][0]["capex_eur"]
    assert doubled == pytest.approx(2 * base)
    ce.reset_library(hub)
    assert ce.run(hub, {"k": 1})["results"]["cost"][0]["capex_eur"] == pytest.approx(base)


def test_the_engine_gets_the_project_library_or_none(hub, monkeypatch):
    ce.draft(hub)
    seen = []
    real = ce.cs.invest_campus

    def spy(run_dir, library=None, **kw):
        seen.append((library, None if library is None else open(library).read(), kw))
        return real(run_dir, library, **kw)
    monkeypatch.setattr(ce.cs, "invest_campus", spy)
    ce.run(hub, {"k": 1, "pf": 0.95, "profile": "eu_rfg_dcc_ce", "margin": 0.1, "n_minus_1": False})
    library, _text, kw = seen[0]
    assert library is None
    assert kw["pf"] == 0.95 and kw["profile"] == "eu_rfg_dcc_ce"
    assert kw["criteria"].margin == 0.1 and kw["criteria"].n_minus_1 is False
    assert tuple(kw["profile_dirs"]) == (ce.grid_codes_dir(hub),)
    text = library_with(scaled_capex(2))
    ce.save_library(hub, text)
    ce.run(hub, {"k": 1})
    library, content, _kw = seen[1]
    assert library is not None and content == text


def test_a_library_that_loads_no_more_is_a_422_at_run_not_a_500(hub):
    ce.draft(hub)
    (ce.campus_dir(hub) / ce.LIBRARY_FILE).write_text("transformers: []\n")          # hand-edited on disk
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, {"k": 1})
    assert exc.value.status_code == 422


def test_results_turn_stale_when_the_library_changes_and_not_otherwise(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    ce.save_library(hub, library_with(scaled_capex(2)))
    assert ce.get_state(hub)["stale"]
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    ce.reset_library(hub)                                    # back to the default, which the run did not use
    assert ce.get_state(hub)["stale"]
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]


def test_a_run_without_invest_does_not_go_stale_with_the_library(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1, "invest": False})
    ce.save_library(hub, library_with(scaled_capex(2)))
    assert not ce.get_state(hub)["stale"]


def test_a_changed_default_library_makes_a_default_run_stale(hub, monkeypatch, tmp_path):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    other = tmp_path / "default.yaml"
    other.write_text(library_with(scaled_capex(3)))
    monkeypatch.setattr(ce.cs, "ASSET_LIBRARY_PATH", other)
    assert ce.get_state(hub)["stale"]


def test_the_run_keeps_the_library_it_used(hub):
    ce.draft(hub)
    text = library_with(scaled_capex(2))
    ce.save_library(hub, text)
    ce.run(hub, {"k": 1})
    assert (ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).read_text() == text


# the hub's own system cost, beside the electrical one

def test_the_state_carries_the_hubs_system_cost_once_a_study_has_run(hub):
    assert ce.get_state(hub)["hub_cost"] is None
    ce.draft(hub)
    out = ce.run(hub, {"k": 1})
    cost = out["hub_cost"]
    k = np.arange(H)
    pv = np.clip(np.sin(np.pi * k / H), 0, None) * 20.0
    bess = np.where(k % 2 == 0, -5.0, 5.0)
    expected = float(((40.0 - pv - bess) * 50.0).sum())       # grid_supply is the only priced term
    assert cost["basis"] == "single_period" and cost["per_period"] is None
    assert cost["total"] == pytest.approx(expected)
    assert out["hub_cost_reason"] is None


def test_hub_cost_is_null_with_a_reason_when_it_cannot_be_computed_and_the_state_still_answers(hub, monkeypatch):
    ce.draft(hub)
    ce.run(hub, {"k": 1})

    def boom(*a, **k):
        raise RuntimeError("statistics blew up")
    monkeypatch.setattr(ce, "_HUB_COST_CACHE", {})
    monkeypatch.setattr("services.results.cost_breakdown.compute_cost_breakdown", boom)
    state = ce.get_state(hub)
    assert state["hub_cost"] is None and "statistics blew up" in state["hub_cost_reason"]
    assert state["results"]["investment"]


def test_hub_cost_is_null_with_a_reason_when_the_project_prices_nothing(hub, monkeypatch):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    monkeypatch.setattr(ce, "_HUB_COST_CACHE", {})
    monkeypatch.setattr("services.results.cost_breakdown.compute_cost_breakdown", lambda n, cfg: None)
    state = ce.get_state(hub)
    assert state["hub_cost"] is None and "no cost statistics" in state["hub_cost_reason"]


def test_hub_cost_follows_the_network_and_is_not_served_stale_from_a_cache(hub):
    ce.draft(hub)
    first = ce.run(hub, {"k": 1})["hub_cost"]["total"]
    again = ce.get_state(hub)["hub_cost"]["total"]
    assert again == first
    n = hub_network(priced=True)
    n.generators.loc["grid_supply", "marginal_cost"] = 100.0
    n.export_to_netcdf(str(ce.project_registry.project_dir(hub) / "network.nc"))
    assert ce.get_state(hub)["hub_cost"]["total"] == pytest.approx(2 * first)


def multi_period_network():
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]))
    n.investment_periods = [2030, 2040]
    n.investment_period_weightings["years"] = [10.0, 5.0]
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "g", bus="b", p_nom=10.0, marginal_cost=10.0)
    n.generators_t.p = pd.DataFrame({"g": [2.0, 2.0, 4.0, 4.0]}, index=n.snapshots)
    return n


def test_hub_cost_of_a_multi_period_network_is_the_annual_cost_per_period(hub):
    out = ce.hub_cost_of(multi_period_network(), None)
    # period cost (years-weighted) / years: 2 snapshots at 2 MW x 10 EUR = 40 a year, then 80
    assert out["basis"] == "per_period"
    assert out["per_period"] == {"2030": pytest.approx(40.0), "2040": pytest.approx(80.0)}
    assert out["total"] == pytest.approx(40.0 * 10 + 80.0 * 5)


def test_the_investment_summary_for_the_copilot_carries_the_caveats_with_the_numbers(hub):
    ce.draft(hub)
    before = ce.get_investment(hub)
    assert before["investment"] is None and "run the study" in before["reason"]
    ce.run(hub, {"k": 1})
    out = ce.get_investment(hub)
    assert out["investment"] and out["cost"] and out["unresolved"] == [] and out["history"] == []
    assert out["compliance_invested"] and out["hub_cost"]["total"] > 0
    assert out["library_is_default"] is True and out["stale"] is False
    from gridspine.static.campus_invest import ParallelRules
    # the tightest hour against the reactive band, per direction (CAP-RESERVE-1)
    assert out["scope"]["band_hours_outside"] == 0
    assert {"direction", "hour", "mvar", "band_mvar"} <= set(out["scope"]["band_distance"][0])
    assert {k: v for k, v in out["scope"].items()
            if k not in ("horizon", "band_distance", "band_hours_outside")} == {
        "pcc_switchgear": "campus", "parallel": ParallelRules().scope(), "pcc_tap_control": "campus",
        "hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12}
    # plan C14: the hub is one period, so the horizon is one year, said with the run
    h = out["scope"]["horizon"]
    assert h["period_years"] == {"2030": 1} and h["source"] == {"2030": "single period: one year"}
    assert any("not ranked" in n for n in h["notes"])
    text = " ".join(out["notes"])
    assert "reference values, not quotes" in text and "literature" in text and "assumed" in text and "tap" in text
    # plan C15: the taps act inside the re-check, per hour and case, and the notes say how
    assert "on-load taps" in text and "pcc_tap_control" in text and "not optimised" not in text
    assert out["taps"] == [] and out["tap_hours_moved"] == 0
    assert "scope.parallel" in text and "vector group" in text          # plan C13: additions and their rules
    assert "renew" in text and "scope.horizon" in text and "not ranked" in text and "no replacement" not in text
    ce.save_library(hub, library_with(scaled_capex(2)))
    out = ce.get_investment(hub)
    assert out["library_is_default"] is False and out["stale"] is True


def test_the_investment_summary_says_so_when_the_run_did_not_invest(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1, "invest": False})
    out = ce.get_investment(hub)
    assert out["investment"] is None and "invest" in out["reason"]


def test_a_failed_investment_leaves_no_half_purchase_and_is_a_422(hub, monkeypatch):
    from gridspine.schema.contracts import ContractError
    ce.draft(hub)
    ce.run(hub, {"k": 1})

    def refuse(*a, **k):
        raise ContractError("the library has no 20/0.4 kV transformer")
    monkeypatch.setattr(ce.cs, "invest_campus", refuse)
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, {"k": 1})
    assert exc.value.status_code == 422 and "20/0.4" in exc.value.detail
    run_dir = ce.campus_dir(hub) / "run"
    assert not (run_dir / ce.USED_LIBRARY_FILE).exists() and not (run_dir / ce.cs.INVESTMENT_CSV).exists()
    assert not ce.get_state(hub)["stale"]


def test_a_publish_that_dies_mid_rename_is_put_back(tmp_path):
    published = tmp_path / "run"
    published.mkdir()
    (published / "kept.txt").write_text("previous")
    backup = tmp_path / ce._RUN_BACKUP
    published.rename(backup)                                 # died after the first rename
    ce._recover_run(published)
    assert (published / "kept.txt").read_text() == "previous" and not backup.exists()
    work = tmp_path / ce._RUN_PARTIAL
    work.mkdir()
    (work / "new.txt").write_text("next")
    ce._publish_run(work, published, {"margin": 0.4})
    assert json.loads((tmp_path / ce.SETTINGS_FILE).read_text()) == {"margin": 0.4}
    assert (published / "new.txt").read_text() == "next"
    assert not (published / "kept.txt").exists()
    assert not work.exists() and not backup.exists()


@pytest.mark.parametrize("end", ["stopped before the purchases", "purchase refused"])
def test_the_settings_shown_are_those_of_the_sizing_shown(hub, monkeypatch, end):
    """E8-40: the sizing was published before the purchases and its settings
    after them, so a run that ended between the two showed the new sizing
    beside the previous margin, and called it up to date. Since E9-01 both
    are published at the end: a stop leaves the earlier run, a refusal the new sizing."""
    from gridspine.schema.contracts import ContractError

    ce.draft(hub)
    ce.run(hub, {"k": 1, "margin": 0.2})
    run_dir = ce.campus_dir(hub) / "run"
    before = {p.relative_to(run_dir).as_posix(): p.read_bytes() for p in run_dir.rglob("*") if p.is_file()}
    seen, sized, size = [], [], ce.cs.size_campus

    def spy(run_dir, criteria, **kw):
        sized.append(criteria.margin)
        return size(run_dir, criteria, **kw)

    monkeypatch.setattr(ce.cs, "size_campus", spy)
    kwargs = {}
    if end == "purchase refused":
        def refuse(*_a, **_k):
            raise ContractError("the library has no 20/0.4 kV transformer")
        monkeypatch.setattr(ce.cs, "invest_campus", refuse)
    else:
        kwargs = {
            "progress": lambda name, *_: seen.append(name),
            "should_stop": lambda: seen[-1:] == ["strength"],
        }
    with pytest.raises((ce.CampusRunAborted, HTTPException)):
        ce.run(hub, {"k": 1, "margin": 0.6}, **kwargs)
    state = ce.get_state(hub)
    after = {p.relative_to(run_dir).as_posix(): p.read_bytes() for p in run_dir.rglob("*") if p.is_file()}
    assert sized == [0.6]
    assert (after == before) is (end == "stopped before the purchases")
    shown = 0.6 if end == "purchase refused" else 0.2
    assert state["settings"]["margin"] == shown and state["stale"] is False


@pytest.mark.parametrize("first", [True, False])
def test_settings_that_cannot_be_saved_leave_the_study_as_it_was(tmp_path, monkeypatch, first):
    published, work = tmp_path / "run", tmp_path / ce._RUN_PARTIAL
    saved = tmp_path / ce.SETTINGS_FILE
    if not first:
        published.mkdir()
        (published / "kept.txt").write_text("previous")
        saved.write_text('{"margin": 0.2}')
    work.mkdir()

    def full(*_a, **_k):
        raise OSError("no space left on device")

    monkeypatch.setattr("services.atomic_io.atomic_write_text", full)
    with pytest.raises(OSError, match="no space"):
        ce._publish_run(work, published, {"margin": 0.6})
    if first:
        assert not published.exists() and not saved.exists()
    else:
        assert (published / "kept.txt").read_text() == "previous"
        assert saved.read_text() == '{"margin": 0.2}'
    assert not (tmp_path / ce._RUN_BACKUP).exists()


def test_a_leftover_backup_beside_a_published_study_is_dropped(tmp_path):
    """A publish that finished its renames and died while deleting ``run.bak``
    leaves the new study in ``run`` and the old one beside it. The next open
    must keep the new study. Restoring the backup would throw the sizing away."""
    published = tmp_path / "run"
    published.mkdir()
    (published / "kept.txt").write_text("current")
    backup = tmp_path / ce._RUN_BACKUP
    backup.mkdir()
    (backup / "kept.txt").write_text("stale")
    ce._recover_run(published)
    assert (published / "kept.txt").read_text() == "current"
    assert not backup.exists()


def test_a_symlinked_study_is_replaced_without_deleting_its_target(tmp_path):
    """``run`` and ``run.partial`` can be links planted in the project directory.
    Removing one unlinks the link. It must not walk into the target and delete
    whatever that directory holds."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("keep")
    partial = tmp_path / ce._RUN_PARTIAL
    partial.symlink_to(outside, target_is_directory=True)
    ce._remove_tree(partial)
    assert not partial.exists() and not partial.is_symlink()
    assert (outside / "secret.txt").read_text() == "keep"

    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "missing-target")
    ce._remove_tree(dangling)
    assert not dangling.is_symlink()

    published = tmp_path / "run"
    published.symlink_to(outside, target_is_directory=True)
    work = tmp_path / "next-study"
    work.mkdir()
    (work / "new.txt").write_text("next")
    ce._publish_run(work, published, {})
    assert (published / "new.txt").read_text() == "next"
    assert not published.is_symlink()
    assert (outside / "secret.txt").read_text() == "keep"
    assert not (tmp_path / ce._RUN_BACKUP).exists()
    assert not work.exists()


def test_an_abort_before_sizing_keeps_the_previous_study(hub, monkeypatch):
    """Aborting during the island checks used to leave the new critical hours
    beside the previous sizing and purchases, and the study still read as
    fresh. The previous study stays until the new sizing replaces it."""
    ce.draft(hub)
    ce.run(hub, {"k": 1, "invest": False})
    run_dir = ce.campus_dir(hub) / "run"
    (run_dir / ce.cs.INVESTMENT_CSV).write_text(
        "need,status,reason,asset\ntransformer,kept,,old purchase\n")
    before = {p.relative_to(run_dir).as_posix(): p.read_bytes()
              for p in run_dir.rglob("*") if p.is_file()}

    def abort(*_a, **_k):
        raise ce.CampusRunAborted("aborted during island_checks")

    monkeypatch.setattr(ce, "_run_island_hours", abort)
    with pytest.raises(ce.CampusRunAborted):
        ce.run(hub, {"k": 3, "invest": True})
    after = {p.relative_to(run_dir).as_posix(): p.read_bytes()
             for p in run_dir.rglob("*") if p.is_file()}
    assert after == before
    assert not (run_dir.parent / ce._RUN_PARTIAL).exists()
    assert not (run_dir.parent / ce._RUN_BACKUP).exists()
    state = ce.get_state(hub)
    assert state["results"]["investment"][0]["asset"] == "old purchase"
    assert state["stale"] is False


def test_the_unresolved_needs_are_the_unresolved_rows_with_their_reasons():
    rows = [
        {"need": "transformer T", "status": "chosen", "reason": None},
        {"need": "reactive", "status": "unresolved", "reason": "campus_voltage: 0.88 pu; needs a tap change"},
        {"need": "switchgear MV", "status": "kept", "reason": None},
    ]
    assert ce._unresolved(rows) == [{"need": "reactive", "reason": "campus_voltage: 0.88 pu; needs a tap change"}]
    assert ce._unresolved([]) == [] and ce._unresolved(None) is None


def test_an_unresolved_row_reaches_the_state_and_the_copilot_summary(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    path = ce.campus_dir(hub) / "run" / ce.cs.INVESTMENT_CSV
    df = pd.read_csv(path)
    df.loc[1, ["status", "reason"]] = ["unresolved", "campus_voltage: needs a tap change"]
    df.to_csv(path, index=False)
    want = [{"need": df.loc[1, "need"], "reason": "campus_voltage: needs a tap change"}]
    assert ce.get_state(hub)["results"]["unresolved"] == want
    assert ce.get_investment(hub)["unresolved"] == want


# --------------------------------------------------------------------------
# part three, D1a: the discount rate and the price year come from the project
# --------------------------------------------------------------------------
#
# The library's own 0.07 and price year are stand-alone defaults. A project
# that has saved a solver config annualises at that config's discount rate,
# and one that has finance inputs states its money year there. The engine
# is handed a copy of the library with the project's rate, and that copy is
# the one kept as run/campus_assets_used.yaml.

def save_solver_config(project, **fields):
    import json
    path = project_registry.project_dir(project) / ce.SOLVER_CONFIG_FILE
    path.write_text(json.dumps(fields))
    return path


def finance_with(currency_year):
    return {"currency_year": currency_year}


def library_rate(text):
    return yaml.safe_load(text)["discount_rate"]["value"]


def library_entry(library_id, text=None):
    data = yaml.safe_load(text or default_library_text())
    return next(e for kind in data if isinstance(data[kind], list) for e in data[kind] if e["id"] == library_id)


def annualised(row, rate):
    from gridspine.templates.campus_assets import annuity
    life = library_entry(row["library_id"])["lifetime_a"]["value"]
    return row["capex_eur"] * annuity(rate, life) + row["opex_eur_per_a"]


def test_without_a_saved_solver_config_the_library_keeps_its_rate_and_year(hub):
    ce.draft(hub)
    out = ce.run(hub, {"k": 1})
    basis = out["results"]["cost_basis"]
    assert basis["discount_rate"] == 0.07 and basis["discount_rate_from"] == "asset library"
    assert basis["price_year"] == 2025 and basis["price_year_from"] == "asset library"
    assert basis["library_price_year"] == 2025 and basis["price_year_mismatch"] is False
    assert basis["currency"] == "EUR"
    assert (ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).read_text() == default_library_text()


def test_a_solver_config_that_states_no_discount_rate_leaves_the_librarys(hub):
    """The loader's 0.07 default is not a rate the project stated: a saved
    config with only finance inputs keeps the library's rate, labelled as
    the library's, and hands the library over byte for byte."""
    ce.draft(hub)
    save_solver_config(hub, finance=finance_with(2024))
    basis = ce.run(hub, {"k": 1})["results"]["cost_basis"]
    assert basis["discount_rate_from"] == "asset library"
    assert basis["price_year"] == 2024 and basis["price_year_from"] == "project finance inputs"
    assert (ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).read_text() == default_library_text()


def test_the_projects_discount_rate_replaces_the_librarys_for_the_engine_and_the_snapshot(hub, monkeypatch):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.03)
    seen = []
    real = ce.cs.invest_campus

    def spy(run_dir, library=None, **kw):
        seen.append(open(library).read() if library is not None else None)
        return real(run_dir, library, **kw)
    monkeypatch.setattr(ce.cs, "invest_campus", spy)
    out = ce.run(hub, {"k": 1})
    assert seen and seen[0] is not None and library_rate(seen[0]) == 0.03
    assert library_rate((ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).read_text()) == 0.03
    basis = out["results"]["cost_basis"]
    assert basis["discount_rate"] == 0.03 and basis["discount_rate_from"] == "project solver config"
    chosen = [r for r in out["results"]["investment"] if r["status"] == "chosen"]
    assert chosen
    for r in chosen:
        assert r["annualised_eur_per_a"] == pytest.approx(annualised(r, 0.03))
        assert r["annualised_eur_per_a"] != pytest.approx(annualised(r, 0.07))


def test_the_rate_override_also_applies_to_the_projects_own_library_copy(hub):
    ce.draft(hub)
    ce.save_library(hub, library_with(scaled_capex(2)))
    save_solver_config(hub, discount_rate=0.10)
    out = ce.run(hub, {"k": 1})
    used = yaml.safe_load((ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).read_text())
    assert used["discount_rate"]["value"] == 0.10
    assert used["transformers"][0]["capex_eur"]["value"] == 2 * yaml.safe_load(default_library_text())[
        "transformers"][0]["capex_eur"]["value"]                       # the rest of the copy is as saved
    assert out["results"]["cost_basis"]["discount_rate_from"] == "project solver config"
    assert yaml.safe_load(ce.get_library(hub)["yaml"])["discount_rate"]["value"] == 0.07   # the saved copy is not rewritten


def test_the_price_year_is_the_projects_when_it_has_finance_inputs(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.07, finance=finance_with(2024))
    basis = ce.run(hub, {"k": 1})["results"]["cost_basis"]
    assert basis["price_year"] == 2024 and basis["price_year_from"] == "project finance inputs"
    assert basis["library_price_year"] == 2025
    assert basis["price_year_mismatch"] is True                       # flagged; the study converts no money
    # Whether the investment case can convert them is read with the results, never kept with the run.
    kept = ce.campus_dir(hub) / "run" / ce.COST_BASIS_FILE
    assert "case_converts" not in json.loads(kept.read_text())
    assert basis["case_converts"] is False                            # no capex escalation is stated
    nominal = {**finance_with(2024), "escalation": {"capex": 0.02}}
    for finance, converts in ((nominal, True), ({**nominal, "price_basis": "real"}, False),
                              ({**nominal, "currency": "GBP"}, False)):
        save_solver_config(hub, discount_rate=0.07, finance=finance)
        state = ce.get_state(hub)
        assert state["results"]["cost_basis"]["case_converts"] is converts
        assert state["stale"] is False


def test_a_project_in_2026_money_is_a_mismatch_with_the_2025_library(hub):
    """The shipped library moved from 2026 to 2025 money: a project stated in 2026 money is flagged."""
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.07, finance=finance_with(2026))
    basis = ce.run(hub, {"k": 1})["results"]["cost_basis"]
    assert basis["price_year"] == 2026 and basis["library_price_year"] == 2025
    assert basis["price_year_mismatch"] is True


def test_a_project_money_year_equal_to_the_librarys_is_not_a_mismatch(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.07, finance=finance_with(2025))
    basis = ce.run(hub, {"k": 1})["results"]["cost_basis"]
    assert basis["price_year"] == 2025 and basis["price_year_from"] == "project finance inputs"
    assert basis["price_year_mismatch"] is False


@pytest.mark.parametrize("finance", [None, {}, {"currency_year": None}, {"currency_year": "2024"}])
def test_finance_inputs_without_a_money_year_leave_the_librarys(hub, finance):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05, finance=finance)
    basis = ce.run(hub, {"k": 1})["results"]["cost_basis"]
    assert basis["price_year"] == 2025 and basis["price_year_from"] == "asset library"
    assert basis["price_year_mismatch"] is False
    assert basis["discount_rate"] == 0.05 and basis["discount_rate_from"] == "project solver config"


def test_a_mismatched_year_does_not_change_a_single_cost(hub):
    ce.draft(hub)
    plain = ce.run(hub, {"k": 1})["results"]["cost"]
    save_solver_config(hub, discount_rate=0.07, finance=finance_with(2019))
    assert ce.run(hub, {"k": 1})["results"]["cost"] == plain


def test_a_project_rate_outside_the_librarys_range_is_a_422_naming_the_rate(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=1.5)
    with pytest.raises(HTTPException) as exc:
        ce.run(hub, {"k": 1})
    assert exc.value.status_code == 422 and "1.5" in exc.value.detail and "solver config" in exc.value.detail
    assert not (ce.campus_dir(hub) / "run" / ce.USED_LIBRARY_FILE).exists()


def test_a_run_without_invest_has_no_cost_basis(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.03)
    ce.run(hub, {"k": 1})
    out = ce.run(hub, {"k": 1, "invest": False})
    assert out["results"]["cost_basis"] is None
    assert not (ce.campus_dir(hub) / "run" / ce.COST_BASIS_FILE).exists()


def test_a_change_of_the_projects_discount_rate_makes_the_results_stale(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05)
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    save_solver_config(hub, discount_rate=0.06)
    assert ce.get_state(hub)["stale"]
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]


def test_saving_or_removing_the_solver_config_changes_the_basis_and_so_the_staleness(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1})                                              # the library's 0.07, no config
    assert not ce.get_state(hub)["stale"]
    path = save_solver_config(hub, discount_rate=0.04)
    assert ce.get_state(hub)["stale"]
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    path.unlink()
    assert ce.get_state(hub)["stale"]


def test_a_change_to_something_else_in_the_solver_config_is_not_a_change_of_the_results(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05, solver_name="highs")
    ce.run(hub, {"k": 1})
    save_solver_config(hub, discount_rate=0.05, solver_name="gurobi")
    assert not ce.get_state(hub)["stale"]


def test_a_change_of_the_money_year_makes_the_results_stale_since_the_basis_is_shown(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05, finance=finance_with(2025))
    ce.run(hub, {"k": 1})
    assert not ce.get_state(hub)["stale"]
    save_solver_config(hub, discount_rate=0.05, finance=finance_with(2024))
    assert ce.get_state(hub)["stale"]


def test_a_run_that_fails_leaves_no_cost_basis_behind(hub, monkeypatch):
    from gridspine.schema.contracts import ContractError
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    monkeypatch.setattr(ce.cs, "invest_campus", lambda *a, **k: (_ for _ in ()).throw(ContractError("no")))
    with pytest.raises(HTTPException):
        ce.run(hub, {"k": 1})
    assert not (ce.campus_dir(hub) / "run" / ce.COST_BASIS_FILE).exists()


def test_the_investment_summary_for_the_copilot_carries_the_cost_basis(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05)
    ce.run(hub, {"k": 1})
    assert ce.get_investment(hub)["cost_basis"]["discount_rate"] == 0.05


# --------------------------------------------------------------------------
# part three, D2: the chosen equipment as extra owner assets
# --------------------------------------------------------------------------
#
# ``extra_owner_assets`` turns what the last investment run bought into the
# list the investment case (IC) engine takes: one entry per purchased item that
# is neither existing nor unresolved, in the shape of the IC's ``ExtraOwnerAsset``
# (``services/finance/case.py``, added by the IC session): eight top-level
# fields and everything else under ``meta``. ``upfront_per_unit`` is per basis
# unit (lump: the unit; per_km: the km of one cable; per_bay: the bay), and
# ``quantity`` the number of basis units.

INVEST_COLUMNS = ["need", "library_id", "kind", "units", "length_km", "invest_period", "capex_eur",
                  "opex_eur_per_a", "annualised_eur_per_a", "existing", "status", "reason"]


def inv_row(need, library_id, kind, units, *, length_km=None, period=2030, capex=1.0, existing=False,
            status="chosen", reason=None):
    return {"need": need, "library_id": library_id, "kind": kind, "units": units, "length_km": length_km,
            "invest_period": period, "capex_eur": capex, "opex_eur_per_a": 0.0, "annualised_eur_per_a": 0.0,
            "existing": existing, "status": status, "reason": reason}


def fake_investment(project, rows, library_text=None, scope="campus"):
    """Write a run directory as an investment run leaves it, from hand-made rows."""
    import json
    run_dir = ce.campus_dir(project) / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=INVEST_COLUMNS).to_csv(run_dir / ce.cs.INVESTMENT_CSV, index=False)
    (run_dir / ce.cs.INVEST_SCOPE_JSON).write_text(json.dumps({"pcc_switchgear": scope, "hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12}))
    (run_dir / ce.USED_LIBRARY_FILE).write_text(library_text or default_library_text())
    return run_dir


def purchase_rows():
    return [
        inv_row("transformer GRID_IMPORT", "TR_132_33_63", "transformer", 2, capex=5_000_000.0),
        inv_row("cable CBL_1", "CB_33_AL240", "cable", 2, length_km=1.5, period=2032, capex=420_000.0),
        inv_row("switchgear GRID", "SG_132_31p5", "switchgear", 3, capex=1_350_000.0),
        inv_row("reactive", "CAP_33_10M", "capacitor_bank", 2, period=2035, capex=300_000.0),
        inv_row("reactive", "SR_33_5M", "shunt_reactor", 1, period=2035, capex=150_000.0),
    ]



import hashlib

CONTRACT_FIELDS = ["name", "kind", "basis", "quantity", "parts", "build_year", "source", "source_hash",
                   "voltage_kv", "only_plant"]
META_FIELDS = {"need", "library_id", "units", "length_km", "currency", "price_year", "provenance", "illustrative",
               "study_method", "action", "purchase", "lineage", "replaces", "service_to", "commissioned_source",
               "stands_for"}


def total_of(asset):
    return asset["quantity"] * asset["parts"][0]["upfront_per_unit"]


def test_each_purchased_item_is_one_owner_asset_in_the_ic_shape(hub):
    fake_investment(hub, purchase_rows())
    assets = ce.extra_owner_assets(hub)
    assert [a["name"] for a in assets] == [
        "campus:TR_132_33_63#1", "campus:CB_33_AL240#1", "campus:SG_132_31p5#1",
        "campus:CAP_33_10M#1", "campus:SR_33_5M#1"]
    digest = ce.campus_study_hash(hub)
    assert assets[0] == {
        "name": "campus:TR_132_33_63#1", "kind": "transformer", "basis": "lump", "quantity": 2.0,
        "parts": [{"name": "investment", "upfront_per_unit": 1_652_200.0, "lifetime": 40.0, "fom_share": 0.015}],
        "build_year": 2030, "source": "campus_study", "source_hash": digest,
        "voltage_kv": None, "only_plant": False,
        "meta": {"need": "transformer GRID_IMPORT", "library_id": "TR_132_33_63", "units": 2, "length_km": None,
                 "currency": "EUR", "price_year": 2025, "provenance": "literature", "illustrative": False,
                 "study_method": "least_cost",
                 "action": None,                          # a table from before plan C13 has no action column
                 # nor the purchase columns of plan C14: one first purchase, no lineage
                 "purchase": 1, "lineage": None, "replaces": None, "service_to": None, "commissioned_source": None,
                 "stands_for": []}}                       # a run without its campus file names no element


def test_a_cable_names_its_voltage_and_nothing_else_does(hub):
    fake_investment(hub, purchase_rows())
    kv = {a["kind"]: a["voltage_kv"] for a in ce.extra_owner_assets(hub)}
    assert kv.pop("cable") == 33.0 and set(kv.values()) == {None}


def test_the_top_level_keys_are_exactly_the_contract_fields_and_meta(hub):
    fake_investment(hub, purchase_rows())
    for a in ce.extra_owner_assets(hub):
        assert list(a) == [*CONTRACT_FIELDS, "meta"]
        assert set(a["meta"]) == META_FIELDS
        assert [list(p) for p in a["parts"]] == [["name", "upfront_per_unit", "lifetime", "fom_share"]]


def test_the_extras_the_ic_does_not_take_sit_under_meta_not_at_the_top(hub):
    fake_investment(hub, purchase_rows())
    for a in ce.extra_owner_assets(hub):
        assert not META_FIELDS & set(a)


def test_a_repeated_library_id_counts_up_and_the_names_are_unique(hub):
    rows = [inv_row("transformer A", "TR_132_33_63", "transformer", 1),
            inv_row("cable CBL_1", "CB_33_AL240", "cable", 1, length_km=1.0),
            inv_row("transformer B", "TR_132_33_63", "transformer", 2),
            inv_row("cable CBL_2", "CB_33_AL240", "cable", 1, length_km=2.0),
            inv_row("transformer C", "TR_132_33_63", "transformer", 1)]
    fake_investment(hub, rows)
    names = [a["name"] for a in ce.extra_owner_assets(hub)]
    assert names == ["campus:TR_132_33_63#1", "campus:CB_33_AL240#1", "campus:TR_132_33_63#2",
                     "campus:CB_33_AL240#2", "campus:TR_132_33_63#3"]
    assert len(set(names)) == len(names)


def test_a_left_out_row_does_not_use_up_a_number(hub):
    rows = [inv_row("transformer OLD", "TR_132_33_63", "transformer", 1, existing=True),
            inv_row("transformer NEW", "TR_132_33_63", "transformer", 1)]
    fake_investment(hub, rows)
    assert [a["name"] for a in ce.extra_owner_assets(hub)] == ["campus:TR_132_33_63#1"]


def test_a_transformer_is_a_lump_of_its_units(hub):
    fake_investment(hub, [inv_row("transformer T", "TR_132_33_63", "transformer", 3, capex=-1.0)])
    (a,) = ce.extra_owner_assets(hub)
    assert (a["kind"], a["basis"], a["quantity"]) == ("transformer", "lump", 3.0)
    assert a["parts"][0]["upfront_per_unit"] == 1_652_200.0          # one transformer, not the three


def test_a_cable_is_per_km_with_units_times_length_as_the_quantity(hub):
    fake_investment(hub, [inv_row("cable CBL_1", "CB_33_AL240", "cable", 2, length_km=1.5, capex=-1.0)])
    (a,) = ce.extra_owner_assets(hub)
    assert (a["kind"], a["basis"], a["quantity"]) == ("cable", "per_km", 3.0)
    assert a["parts"][0]["upfront_per_unit"] == 137_100.0            # EUR per km
    assert a["parts"][0]["lifetime"] == 40.0 and a["parts"][0]["fom_share"] == 0.0051
    assert a["meta"]["units"] == 2 and a["meta"]["length_km"] == 1.5


def test_switchgear_is_per_bay_with_the_bays_as_the_quantity(hub):
    fake_investment(hub, [inv_row("switchgear MV", "SG_20_25p0", "switchgear", 4, capex=-1.0)])
    (a,) = ce.extra_owner_assets(hub)
    assert (a["kind"], a["basis"], a["quantity"]) == ("switchgear", "per_bay", 4.0)
    assert a["parts"][0]["upfront_per_unit"] == 45_800.0             # one bay
    assert a["parts"][0]["fom_share"] == 0.015


def test_reactive_equipment_is_a_lump_of_its_units(hub):
    rows = [inv_row("reactive", "CAP_33_10M", "capacitor_bank", 2), inv_row("reactive", "SR_33_5M", "shunt_reactor", 1)]
    fake_investment(hub, rows)
    by_kind = {a["kind"]: a for a in ce.extra_owner_assets(hub)}
    assert {k: (a["basis"], a["quantity"]) for k, a in by_kind.items()} == {
        "capacitor_bank": ("lump", 2.0), "shunt_reactor": ("lump", 1.0)}


def test_quantity_times_the_unit_cost_is_the_old_total_overnight_cost(hub):
    fake_investment(hub, [inv_row("transformer T", "TR_132_33_63", "transformer", 3),
                          inv_row("cable CBL_1", "CB_33_AL240", "cable", 2, length_km=1.5),
                          inv_row("switchgear MV", "SG_20_25p0", "switchgear", 4)])
    assert [total_of(a) for a in ce.extra_owner_assets(hub)] == [3 * 1_652_200.0, 2 * 137_100.0 * 1.5, 4 * 45_800.0]


def test_the_build_year_is_the_invest_period_and_the_source_is_the_campus_study(hub):
    fake_investment(hub, purchase_rows())
    assets = ce.extra_owner_assets(hub)
    assert [a["build_year"] for a in assets] == [2030, 2032, 2030, 2035, 2035]
    assert {a["source"] for a in assets} == {"campus_study"}


def test_existing_and_unresolved_and_empty_needs_are_left_out(hub):
    rows = [
        inv_row("transformer T", "TR_132_33_63", "transformer", 1),
        inv_row("transformer OLD", "TR_132_33_40", "transformer", 1, existing=True),      # sunk, even if 'chosen'
        inv_row("transformer KEPT", None, "keep", 0, existing=True, status="kept"),
        inv_row("reactive", "CAP_33_5M", "capacitor_bank", 1, status="unresolved", reason="needs a tap change"),
        inv_row("cable NONE", None, "none", 0, status="not_needed"),
    ]
    fake_investment(hub, rows)
    assert [a["name"] for a in ce.extra_owner_assets(hub)] == ["campus:TR_132_33_63#1"]


def test_units_added_next_to_existing_ones_are_purchases_and_say_so_while_the_kept_units_are_left_out(hub):
    """Plan C13: an addition writes a keep row (existing, zero cost) and an
    add row. Only the add row is an owner asset, its action under meta; the
    top-level keys are unchanged."""
    rows = [
        {**inv_row("transformer TR1+TR2", None, "keep", 2, existing=True, status="kept", capex=0.0), "action": "keep"},
        {**inv_row("transformer TR1+TR2", "TR_132_33_63", "transformer", 1,
                   reason="added in parallel with TR1, TR2 (existing)"), "action": "add"},
        {**inv_row("transformer TR3+TR4", "TR_132_33_40", "transformer", 2), "action": "replace"},
    ]
    run_dir = fake_investment(hub, [])
    pd.DataFrame(rows, columns=[*INVEST_COLUMNS, "action"]).to_csv(run_dir / ce.cs.INVESTMENT_CSV, index=False)
    assets = ce.extra_owner_assets(hub)
    assert [(a["name"], a["quantity"], a["meta"]["action"]) for a in assets] == [
        ("campus:TR_132_33_63#1", 1.0, "add"), ("campus:TR_132_33_40#1", 2.0, "replace")]
    assert all(list(a) == [*CONTRACT_FIELDS, "meta"] for a in assets)


def test_there_are_no_owner_assets_before_a_run_or_after_a_run_that_did_not_invest(hub):
    assert ce.extra_owner_assets(hub) == [] and ce.campus_study_hash(hub) is None
    ce.draft(hub)
    assert ce.extra_owner_assets(hub) == [] and ce.campus_study_hash(hub) is None
    ce.run(hub, {"k": 1, "invest": False})
    assert ce.extra_owner_assets(hub) == [] and ce.campus_study_hash(hub) is None


def test_a_run_that_only_kept_what_exists_has_no_owner_assets(hub):
    fake_investment(hub, [inv_row("transformer KEPT", None, "keep", 0, existing=True, status="kept")])
    assert ce.extra_owner_assets(hub) == []


def test_a_project_of_another_kind_is_refused_like_every_other_action(study):
    for call in (ce.extra_owner_assets, ce.owner_assets_response):
        with pytest.raises(HTTPException) as exc:
            call(study)
        assert exc.value.status_code == 409


def test_the_engines_kinds_each_map_to_the_ic_vocabulary(hub):
    from gridspine.static import campus_invest
    engine_kinds = {"transformer", "cable", "switchgear", *campus_invest._LIB_KIND}      # what the table writes
    assert set(ce.IC_KIND) == engine_kinds
    assert set(ce.IC_KIND.values()) <= {"transformer", "cable", "capacitor_bank", "shunt_reactor", "statcom",
                                        "switchgear"}
    rows = [inv_row("n", "TR_132_33_63", "transformer", 1), inv_row("n", "CB_33_AL240", "cable", 1, length_km=1.0),
            inv_row("n", "SG_20_25p0", "switchgear", 1), inv_row("n", "CAP_33_10M", "capacitor_bank", 1),
            inv_row("n", "SR_33_5M", "shunt_reactor", 1)]
    lib = yaml.safe_load(default_library_text())
    stat = lib["statcoms"][0]["id"]
    rows.append(inv_row("n", stat, "statcom", 1))
    fake_investment(hub, rows)
    assert [a["kind"] for a in ce.extra_owner_assets(hub)] == [
        "transformer", "cable", "switchgear", "capacitor_bank", "shunt_reactor", "statcom"]


def test_an_unknown_kind_is_refused_naming_it(hub):
    fake_investment(hub, [inv_row("transformer T", "TR_132_33_63", "transformers", 1)])
    with pytest.raises(HTTPException) as exc:
        ce.extra_owner_assets(hub)
    assert exc.value.status_code == 422 and "transformers" in exc.value.detail


def test_an_unknown_kind_of_a_kept_row_is_not_looked_at(hub):
    fake_investment(hub, [inv_row("transformer T", "TR_132_33_63", "transformers", 1, existing=True)])
    assert ce.extra_owner_assets(hub) == []


def test_a_cable_whose_library_entry_has_no_per_km_cost_is_refused(hub):
    fake_investment(hub, [inv_row("cable CBL_1", "TR_132_33_63", "cable", 1, length_km=1.0)])
    with pytest.raises(HTTPException) as exc:
        ce.extra_owner_assets(hub)
    assert exc.value.status_code == 422 and "capex_eur_per_km" in exc.value.detail


def test_a_cable_row_without_a_length_is_refused(hub):
    fake_investment(hub, [inv_row("cable CBL_1", "CB_33_AL240", "cable", 1)])
    with pytest.raises(HTTPException) as exc:
        ce.extra_owner_assets(hub)
    assert exc.value.status_code == 422 and "length_km" in exc.value.detail


def test_the_cost_tag_of_the_library_is_the_provenance_and_assumed_alone_is_illustrative(hub):
    def measured(data):
        for e in data["transformers"]:
            if e["id"] == "TR_132_33_63":
                e["capex_eur"]["source"] = "datasheet"
        for e in data["cables"]:
            if e["id"] == "CB_33_AL240":
                e["capex_eur_per_km"] = {"value": 140_000, "source": "assumed"}
    fake_investment(hub, purchase_rows(), library_text=library_with(measured))
    by_id = {a["meta"]["library_id"]: a["meta"] for a in ce.extra_owner_assets(hub)}
    assert by_id["TR_132_33_63"]["provenance"] == "datasheet" and by_id["TR_132_33_63"]["illustrative"] is False
    assert by_id["CB_33_AL240"]["provenance"] == "assumed" and by_id["CB_33_AL240"]["illustrative"] is True


def test_a_literature_cost_is_cited_so_it_is_not_illustrative(hub):
    """A cost read from a cited publication (tag `literature`) is a reference value, not a quote. It is
    still not `illustrative`: in the generic defaults pack's sense that flag means "not taken from a cited
    source" (catalogue rows such as the DEA's are false), and the investment case reads it in that sense.
    That it is a reference value, not a quote, is what `provenance` says."""
    def cited(data):
        for e in data["transformers"]:
            if e["id"] == "TR_132_33_63":
                e["capex_eur"] = {"value": 1_650_000, "source": "literature", "note": "a regulator's catalogue"}
        for e in data["cables"]:
            if e["id"] == "CB_33_AL240":
                e["capex_eur_per_km"]["source"] = "literature"
        for e in data["switchgear"]:
            if e["id"] == "SG_132_31p5":
                e["capex_eur"] = {"value": 350_000, "source": "assumed"}
    fake_investment(hub, purchase_rows(), library_text=library_with(cited))
    by_id = {a["meta"]["library_id"]: a for a in ce.extra_owner_assets(hub)}
    assert by_id["TR_132_33_63"]["meta"]["provenance"] == "literature"
    assert by_id["TR_132_33_63"]["meta"]["illustrative"] is False
    assert by_id["TR_132_33_63"]["parts"][0]["upfront_per_unit"] == 1_650_000.0
    assert by_id["CB_33_AL240"]["meta"]["provenance"] == "literature"
    assert by_id["CB_33_AL240"]["meta"]["illustrative"] is False
    assert by_id["SG_132_31p5"]["meta"]["provenance"] == "assumed"
    assert by_id["SG_132_31p5"]["meta"]["illustrative"] is True


def test_a_cable_takes_the_provenance_of_its_per_km_cost(hub):
    def change(data):
        for e in data["cables"]:
            if e["id"] == "CB_33_AL240":
                e["capex_eur_per_km"]["source"] = "measured"
    fake_investment(hub, [inv_row("cable CBL_1", "CB_33_AL240", "cable", 1, length_km=2.0)], library_text=library_with(change))
    (a,) = ce.extra_owner_assets(hub)
    assert a["meta"]["provenance"] == "measured" and a["meta"]["illustrative"] is False


def test_the_currency_and_the_price_year_are_the_libraries_of_the_run(hub):
    def change(data):
        data["currency"] = "USD"
        data["price_year"] = 2021
    fake_investment(hub, purchase_rows(), library_text=library_with(change))
    assert {(a["meta"]["currency"], a["meta"]["price_year"]) for a in ce.extra_owner_assets(hub)} == {("USD", 2021)}


def test_the_owner_assets_come_from_the_library_the_run_used_not_the_one_saved_since(hub):
    fake_investment(hub, [inv_row("transformer T", "TR_132_33_63", "transformer", 1)])
    ce.save_library(hub, library_with(scaled_capex(5)))                 # saved after the run
    (asset,) = ce.extra_owner_assets(hub)
    assert asset["parts"][0]["upfront_per_unit"] == 1_652_200.0


def test_a_real_run_gives_owner_assets_that_add_up_to_its_cost_table(hub):
    ce.draft(hub)
    out = ce.run(hub, {"k": 1, "pf": 0.95})
    assets = ce.extra_owner_assets(hub)
    chosen = [r for r in out["results"]["investment"] if r["status"] == "chosen" and not r["existing"]]
    assert chosen and len(assets) == len(chosen)
    assert sum(total_of(a) for a in assets) == pytest.approx(sum(r["capex_eur"] for r in chosen))
    assert sum(total_of(a) for a in assets) == pytest.approx(out["results"]["cost"][0]["capex_eur"])
    assert out["owner_assets_count"] == len(assets)
    assert all(a["meta"]["provenance"] in ("literature", "assumed") for a in assets)
    assert all(a["meta"]["illustrative"] is (a["meta"]["provenance"] == "assumed") for a in assets)
    assert len({a["name"] for a in assets}) == len(assets)
    assert {a["kind"] for a in assets} <= {"transformer", "cable", "capacitor_bank", "shunt_reactor", "statcom",
                                           "switchgear"}


def test_the_pcc_switchgear_the_operator_owns_is_not_an_owner_asset(hub):
    ce.draft(hub)
    mine = ce.run(hub, {"k": 1, "pf": 0.95})
    assert "switchgear GRID" in [a["meta"]["need"] for a in ce.extra_owner_assets(hub)]
    theirs = ce.run(hub, {"k": 1, "pf": 0.95, "pcc_switchgear_by_operator": True})
    assert not [a for a in ce.extra_owner_assets(hub) if a["meta"]["need"] == "switchgear GRID"]
    assert theirs["owner_assets_count"] == mine["owner_assets_count"] - 1


def test_the_state_carries_the_site_class_the_saved_campus_file_gives(hub):
    assert ce.get_state(hub)["site_class"] is None
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    got = ce.get_state(hub)["site_class"]
    assert got["generating_plant"] is False
    assert got["reason"].startswith("electrical load in the campus file: ")
    # the user's own answer does not change the calculated class shown beside it
    spec["campus"]["pcc"]["generating_plant"] = True
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    assert ce.get_state(hub)["site_class"] == got
    # without the load the class changes at the next reading, with nothing written into the file
    del spec["campus"]["pcc"]["generating_plant"]
    c = spec["campus"]
    c["units"] = {k: u for k, u in c["units"].items() if u["kind"] != "load"}
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    assert ce.get_state(hub)["site_class"] == {
        "generating_plant": True, "reason": "no electrical load in the campus file"}
    (ce.campus_dir(hub) / ce.CAMPUS_FILE).write_text("campus: [")
    assert ce.get_state(hub)["site_class"] is None


def test_the_state_counts_the_owner_assets(hub):
    assert ce.get_state(hub)["owner_assets_count"] == 0
    fake_investment(hub, purchase_rows())
    assert ce.extra_owner_assets(hub) and ce.get_state(hub)["owner_assets_count"] == 5


# --- the source hash --------------------------------------------------------

def hash_by_the_contract(run_dir):
    """sha256[:16] over investment csv, used library, campus file, cost basis (when present): each file's
    name, a NUL, then its bytes."""
    h = hashlib.sha256()
    for name in ("campus_investment.csv", "campus_assets_used.yaml", "campus.yaml", "campus_cost_basis.json"):
        f = run_dir / name
        if f.is_file():
            h.update(name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:16]


def test_the_source_hash_is_the_documented_digest_of_the_runs_files_in_order(hub):
    run_dir = fake_investment(hub, purchase_rows())
    (run_dir / "campus.yaml").write_text("campus: {name: x}\n")
    (run_dir / ce.COST_BASIS_FILE).write_text('{"discount_rate": 0.07}')
    digest = ce.campus_study_hash(hub)
    assert digest == hash_by_the_contract(run_dir)
    assert len(digest) == 16 and int(digest, 16) >= 0
    assert ce.cs.CAMPUS_YAML == "campus.yaml"


def test_the_source_hash_is_the_same_for_every_entry_and_stable_across_calls(hub):
    fake_investment(hub, purchase_rows())
    first, second = ce.extra_owner_assets(hub), ce.extra_owner_assets(hub)
    assert len({a["source_hash"] for a in first}) == 1 and len(first[0]["source_hash"]) == 16
    assert first == second and ce.campus_study_hash(hub) == first[0]["source_hash"]


@pytest.mark.parametrize("name", ["campus_investment.csv", "campus_assets_used.yaml", "campus.yaml",
                                  "campus_cost_basis.json"])
def test_each_file_of_the_study_is_in_the_source_hash(hub, name):
    run_dir = fake_investment(hub, purchase_rows())
    (run_dir / "campus.yaml").write_text("campus: {name: x}\n")
    (run_dir / ce.COST_BASIS_FILE).write_text('{"discount_rate": 0.07}')
    before = ce.campus_study_hash(hub)
    with open(run_dir / name, "ab") as f:
        f.write(b"\n")
    assert ce.campus_study_hash(hub) != before


def test_the_source_hash_does_not_need_the_optional_files(hub):
    run_dir = fake_investment(hub, purchase_rows())
    assert ce.campus_study_hash(hub) == hash_by_the_contract(run_dir)


def test_the_source_hash_changes_when_the_run_changes(hub):
    ce.draft(hub)
    ce.run(hub, {"k": 1, "pf": 0.95})
    first = ce.campus_study_hash(hub)
    assert first == ce.campus_study_hash(hub)
    ce.run(hub, {"k": 1, "pf": 0.95})
    assert ce.campus_study_hash(hub) == first                           # the same study again: the same hash
    save_solver_config(hub, discount_rate=0.05)
    ce.run(hub, {"k": 1, "pf": 0.95})
    rate_hash = ce.campus_study_hash(hub)
    assert rate_hash != first
    ce.save_library(hub, library_with(scaled_capex(2)))
    ce.run(hub, {"k": 1, "pf": 0.95})
    assert ce.campus_study_hash(hub) not in (first, rate_hash)
    assert {a["source_hash"] for a in ce.extra_owner_assets(hub)} == {ce.campus_study_hash(hub)}


# --- the response of the route ---------------------------------------------

def test_the_response_is_the_assets_the_hash_and_the_stale_flag(hub):
    fake_investment(hub, purchase_rows())
    out = ce.owner_assets_response(hub)
    assert list(out) == ["assets", "source_hash", "stale", "study_method", "unresolved", "preliminary"]
    assert out["preliminary"] is True                 # no joint optimisation confirms the cost (MILP-FRESH-2)
    assert out["assets"] == ce.extra_owner_assets(hub) and out["source_hash"] == ce.campus_study_hash(hub)
    assert out["stale"] is False and out["study_method"] == "least_cost"


def test_an_empty_run_answers_no_assets_no_hash_and_not_stale(hub):
    assert ce.owner_assets_response(hub) == {"assets": [], "source_hash": None, "stale": False, "study_method": None,
                                             "unresolved": [], "preliminary": None}


def test_the_response_is_stale_after_the_discount_rate_changes_and_fresh_after_a_rerun(hub):
    ce.draft(hub)
    save_solver_config(hub, discount_rate=0.05)
    ce.run(hub, {"k": 1, "pf": 0.95})
    assert ce.owner_assets_response(hub)["stale"] is False
    save_solver_config(hub, discount_rate=0.06)
    out = ce.owner_assets_response(hub)
    assert out["stale"] is True and out["stale"] == ce.get_state(hub)["stale"]
    assert out["assets"] and out["source_hash"] == ce.campus_study_hash(hub)       # still served, but flagged
    ce.run(hub, {"k": 1, "pf": 0.95})
    assert ce.owner_assets_response(hub)["stale"] is False


# ── plan C14: one entry per purchase, replacements behind a parameter ────────

C14_COLUMNS = [*INVEST_COLUMNS, "action", "purchase", "build_year", "service_to", "replaces", "lineage", "commissioned",
               "commissioned_source"]


def c14_row(need, lid, kind, units, purchase, year, period, action, lineage, *, replaces=None, service_to=None,
            existing=False, status="chosen", commissioned=None, commissioned_source=None, length_km=None):
    return {**inv_row(need, lid, kind, units, period=period, existing=existing, status=status, length_km=length_km),
            "action": action, "purchase": purchase, "build_year": year, "service_to": service_to,
            "replaces": replaces, "lineage": lineage, "commissioned": commissioned,
            "commissioned_source": commissioned_source}


def c14_rows():
    """A hand-made run over 2030/2040/2050, ten years each (H = 2060): two
    transformers bought in 2030 with L = 12.5 (again in 2043 and 2055), a
    cable bought in 2040, an existing pair commissioned in 2000 (L = 40:
    renewed in 2040) and an existing cable assumed at mid-life."""
    t = "transformer T1"
    k = "transformer K"
    return [
        c14_row(t, "TR_132_33_63", "transformer", 2, 1, 2030, 2030, "buy", f"{t}|TR_132_33_63", service_to=2043),
        c14_row(t, "TR_132_33_63", "transformer", 2, 2, 2043, 2040, "renew", f"{t}|TR_132_33_63",
                replaces=f"{t}|TR_132_33_63|1", service_to=2055),
        c14_row(t, "TR_132_33_63", "transformer", 2, 3, 2055, 2050, "renew", f"{t}|TR_132_33_63",
                replaces=f"{t}|TR_132_33_63|2", service_to=2060),
        c14_row("cable CBL_1", "CB_33_AL240", "cable", 1, 1, 2040, 2040, "buy", "cable CBL_1|CB_33_AL240",
                service_to=2060, length_km=1.5),
        c14_row(k, "TR_132_33_40", "keep", 2, 0, 2000, 2030, "keep", f"{k}|TR1,TR2", service_to=2040, existing=True,
                status="kept", commissioned=2000, commissioned_source="datasheet"),
        c14_row(k, "TR_132_33_40", "transformer", 2, 1, 2040, 2040, "renew", f"{k}|TR1,TR2", replaces=f"{k}|TR1,TR2|0",
                service_to=2060, commissioned=2000, commissioned_source="datasheet"),
        c14_row("cable OLD", "CB_33_AL240", "keep", 1, 0, 2010, 2030, "keep", "cable OLD|OLD", service_to=2050,
                existing=True, status="kept", commissioned=2010,
                commissioned_source="assumed: mid-life at the first period", length_km=2.0),
        c14_row("cable OLD", "CB_33_AL240", "cable", 1, 1, 2050, 2050, "renew", "cable OLD|OLD",
                replaces="cable OLD|OLD|0", service_to=2060, commissioned=2010,
                commissioned_source="assumed: mid-life at the first period", length_km=2.0),
    ]


def fake_c14(project, rows):
    run_dir = fake_investment(project, [])
    pd.DataFrame(rows, columns=C14_COLUMNS).to_csv(run_dir / ce.cs.INVESTMENT_CSV, index=False)
    return run_dir


def test_by_default_only_first_purchases_are_owner_assets_with_their_lineage_under_meta(hub):
    """The investment case buys again by its own rule and refuses a build
    year after COD, so the default list is what it was before plan C14:
    the first purchases, named as before. Their lineage sits under meta."""
    fake_c14(hub, c14_rows())
    assets = ce.extra_owner_assets(hub)
    assert [(a["name"], a["build_year"]) for a in assets] == [
        ("campus:TR_132_33_63#1", 2030), ("campus:CB_33_AL240#1", 2040)]
    assert [a["meta"]["purchase"] for a in assets] == [1, 1]
    assert [a["meta"]["lineage"] for a in assets] == ["transformer T1|TR_132_33_63", "cable CBL_1|CB_33_AL240"]
    assert [a["meta"]["service_to"] for a in assets] == [2043, 2060]
    assert all(a["meta"]["replaces"] is None and a["meta"]["commissioned_source"] is None for a in assets)
    assert all(list(a) == [*CONTRACT_FIELDS, "meta"] and set(a["meta"]) == META_FIELDS for a in assets)
    assert ce.owner_assets_response(hub)["assets"] == assets


def test_with_replacements_every_purchase_is_one_owner_asset_chained_by_its_lineage(hub):
    fake_c14(hub, c14_rows())
    assets = ce.extra_owner_assets(hub, replacements=True)
    got = [(a["name"], a["build_year"], a["meta"]["purchase"], a["meta"]["replaces"], a["meta"]["action"])
           for a in assets]
    # the first purchases keep their names; the renewals count on in table order
    assert got == [
        ("campus:TR_132_33_63#1", 2030, 1, None, "buy"),
        ("campus:CB_33_AL240#1", 2040, 1, None, "buy"),
        ("campus:TR_132_33_63#2", 2043, 2, "campus:TR_132_33_63#1", "renew"),
        ("campus:TR_132_33_63#3", 2055, 3, "campus:TR_132_33_63#2", "renew"),
        ("campus:TR_132_33_40#1", 2040, 1, None, "renew"),            # the kept pair is no entry
        ("campus:CB_33_AL240#2", 2050, 1, None, "renew"),
    ]
    names = [a["name"] for a in assets]
    assert len(set(names)) == len(names)
    by = {a["name"]: a for a in assets}
    assert by["campus:TR_132_33_40#1"]["meta"]["commissioned_source"] == "datasheet"
    assert by["campus:TR_132_33_40#1"]["quantity"] == 2.0
    assert by["campus:CB_33_AL240#2"]["meta"]["commissioned_source"] == "assumed: mid-life at the first period"
    assert by["campus:CB_33_AL240#2"]["quantity"] == 2.0                     # 1 run x 2 km, like for like
    assert by["campus:TR_132_33_63#3"]["meta"]["lineage"] == by["campus:TR_132_33_63#1"]["meta"]["lineage"]
    assert by["campus:TR_132_33_63#3"]["meta"]["service_to"] == 2060
    assert all(list(a) == [*CONTRACT_FIELDS, "meta"] and set(a["meta"]) == META_FIELDS for a in assets)
    assert ce.owner_assets_response(hub, replacements=True)["assets"] == assets
    # the default list is the same first purchases, by name and content
    assert ce.extra_owner_assets(hub) == assets[:2]


def test_a_renewal_takes_its_own_build_year_not_its_period(hub):
    fake_c14(hub, c14_rows())
    assets = ce.extra_owner_assets(hub, replacements=True)
    assert [a["build_year"] for a in assets] == [2030, 2040, 2043, 2055, 2040, 2050]


def test_an_unresolved_purchase_is_left_out_with_its_renewals(hub):
    rows = c14_rows()[:3]
    for r in rows:
        r["status"] = "unresolved"
    fake_c14(hub, rows)
    assert ce.extra_owner_assets(hub, replacements=True) == []


def test_the_least_cost_total_is_what_the_selection_ranks_without_the_renewals(hub):
    rows = c14_rows()
    for i, r in enumerate(rows):
        r["annualised_eur_per_a"] = 10.0 ** i
    run_dir = fake_c14(hub, rows)
    # the first purchases (rows 0 and 3) and the zero-cost keep rows (4 and 6) count; the renewals do not
    assert ce._least_cost_total(run_dir) == pytest.approx(1.0 + 1e3 + 1e4 + 1e6)


def test_the_state_says_when_a_run_is_in_progress(hub):
    """A run answers only when it ends, so a client whose request timed out
    reads the state to learn whether the backend is still at it: the run's
    lock is held for the whole run, and the state says so until it is freed."""
    ce.draft(hub)
    assert ce.get_state(hub)["run_in_progress"] is False
    seen = []
    real = ce.cs.rank_campus

    def rank(*a, **kw):
        seen.append(ce.get_state(hub)["run_in_progress"])
        return real(*a, **kw)

    ce.cs.rank_campus = rank
    try:
        ce.run(hub, {"k": 1, "invest": False})
    finally:
        ce.cs.rank_campus = real
    assert seen == [True]
    assert ce.get_state(hub)["run_in_progress"] is False


# ── a redraft keeps the campus file's frequency (DC 19b) ─────────────────────

LINE_B_S = 1e-4


def _hub_with_line(user_and_db):
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Line Hub")
    n = hub_network(priced=True)
    n.add("Bus", "mv2", v_nom=20.0)
    n.add("Line", "tie", bus0="mv", bus1="mv2", length=2.0, r=0.1, x=0.2, b=LINE_B_S, s_nom=30.0)
    n.add("Load", "far_load", bus="mv2", p_set=1.0)
    n.loads_t.p = pd.DataFrame({"dc_load": np.full(H, 40.0), "far_load": np.full(H, 1.0)}, index=n.snapshots)
    n.export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    return row


def _set_campus_f_hz(project, f_hz):
    spec = yaml.safe_load(ce.get_state(project)["campus_yaml"])
    spec["campus"]["f_hz"] = f_hz
    ce.save_campus(project, yaml.safe_dump(spec))


def _cable_c_nf_per_km(campus_yaml):
    (cable,) = yaml.safe_load(campus_yaml)["campus"]["cables"].values()
    c = cable["c_nf_per_km"]
    return c["value"] if isinstance(c, dict) else c


@pytest.mark.parametrize("f_hz", [50, 60])
@pytest.mark.parametrize("via_tool", [False, True])
def test_a_redraft_gets_line_capacitance_at_the_campus_files_frequency(user_and_db, f_hz, via_tool):
    from services import chat_tools
    row = _hub_with_line(user_and_db)
    ce.draft(row)
    _set_campus_f_hz(row, f_hz)
    if via_tool:
        out = chat_tools.DISPATCHERS["campus_draft_campus"](project_id="Line Hub", overwrite=True)
    else:
        out = ce.draft(row, overwrite=True)
    spec = yaml.safe_load(out["campus_yaml"])
    assert spec["campus"]["f_hz"] == f_hz
    expected = LINE_B_S / (2 * np.pi * f_hz) / 2.0 * 1e9
    assert _cable_c_nf_per_km(out["campus_yaml"]) == pytest.approx(expected, rel=1e-6)
    assert not any("assumed" in s for s in out["skipped"])


def test_a_first_draft_still_assumes_50_hz(user_and_db):
    row = _hub_with_line(user_and_db)
    out = ce.draft(row)
    assert _cable_c_nf_per_km(out["campus_yaml"]) == pytest.approx(LINE_B_S / (2 * np.pi * 50) / 2.0 * 1e9, rel=1e-6)
    assert any("assumed" in s for s in out["skipped"])


def test_a_campus_file_that_states_no_frequency_keeps_the_assumed_note(user_and_db):
    row = _hub_with_line(user_and_db)
    ce.draft(row)
    spec = yaml.safe_load(ce.get_state(row)["campus_yaml"])
    del spec["campus"]["f_hz"]
    ce.save_campus(row, yaml.safe_dump(spec))
    out = ce.draft(row, overwrite=True)
    assert any("assumed" in s for s in out["skipped"])


def test_a_run_says_which_cases_had_no_solution_and_whether_its_table_does(tmp_path):
    first = "worst at MV. No load-flow solution in 1 case: period 2030 hour 0 N-1:TR1."
    hour = "worst N-1:TR2. No load-flow solution in 1 case: period 2030 hour 0 intact."

    def got(case, solved, as_is, invested=None):
        pd.DataFrame({"case": ["intact", case], "converged": [True, solved]}).to_csv(tmp_path / ce.cs.LF_PCC_CSV, index=False)
        for name, column, detail in ((ce.cs.COMPLIANCE_CSV, "detail", as_is),
                                     (ce.cs.COMPLIANCE_INVESTED_CSV, "detail_with_measures", invested)):
            (tmp_path / name).unlink(missing_ok=True)
            if detail is not None:
                pd.DataFrame({"check": ["campus_voltage", "switchgear"], column: [detail, None]}).to_csv(
                    tmp_path / name, index=False)
        return ce._unsolved(tmp_path)

    assert got("N-1:TR1", True, "worst at MV") is None
    assert got("N-1:TR1", False, first) == {"out": True, "older": False}
    assert got("N-1:TR1", False, hour) == {"out": True, "older": False}
    assert got("intact", False, hour) is None                                     # said, and nothing was out
    assert got("N-1:TR1", False, "worst at MV") == {"out": False, "older": True}  # whatever its status was
    # the page shows the table after the measures
    assert got("N-1:TR1", False, first, "worst at MV") is None
    assert got("N-1:TR1", True, "worst at MV", first) == {"out": True, "older": False}
    (tmp_path / ce.cs.LF_PCC_CSV).unlink()
    assert ce._unsolved(tmp_path) == {"out": True, "older": False}


def test_a_new_run_with_an_hour_cut_off_by_a_switch_does_not_read_as_an_old_one(tmp_path):
    def got(converged, no_supply):
        pd.DataFrame({"case": "intact", "converged": converged, "no_supply": no_supply}).to_csv(
            tmp_path / ce.cs.LF_PCC_CSV, index=False)
        pd.DataFrame({"check": ["campus_voltage"], "detail": ["worst at MV"]}).to_csv(
            tmp_path / ce.cs.COMPLIANCE_CSV, index=False)
        return ce._unsolved(tmp_path)

    assert got([True, False], ["", "DC_LOAD"]) is None
    assert got([False, False], ["", "DC_LOAD"]) == {"out": False, "older": True}    # one hour has no solution


def test_a_pass_after_the_measures_says_that_the_missing_solution_was_before_them():
    from services.run_actions import _before_measures

    assert _before_measures("worst at MV. No load-flow solution in 1 case: period 2030 hour 0 intact.") == (
        "worst at MV. No load-flow solution before the measures in 1 case: period 2030 hour 0 intact.")
    for other in ("recommended 2 x 40 MVA", "Not judged: no transformer", ""):
        assert _before_measures(other) == other
