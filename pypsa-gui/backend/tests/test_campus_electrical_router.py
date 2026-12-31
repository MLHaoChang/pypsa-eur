"""`/api/campus-electrical` is a wrapper layer (plan C6).

These tests check two things:
* each route calls its ONE service function, with the project row and the
  request's arguments;
* authorization behaves like every other project-scoped router: another
  org's project is a 404, never a 403.

What the service does is ``test_campus_electrical_service.py``'s business.
"""
import re

import pypsa
import pytest

from db.models import Project, User
from services import project_registry
from services import campus_electrical_service as ce
from tests.test_campus_electrical_service import hub_network
from tests.test_worksheet_foreign_lock import _is_lock_refusal, same_org_other_user  # noqa: F401


@pytest.fixture
def hub(client, _auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        project_registry.create_root(db, user, "Router Hub")


@pytest.mark.parametrize("method, path, function, payload, expected_args", [
    ("get", "", "get_state", None, ()),
    ("post", "/draft", "draft", {"overwrite": True}, (True,)),
    ("put", "/campus", "save_campus", {"yaml": "campus: {}"}, ("campus: {}",)),
    ("get", "/library", "get_library", None, ()),
    ("put", "/library", "save_library", {"yaml": "discount_rate: {}"}, ("discount_rate: {}",)),
    ("post", "/library/reset", "reset_library", None, ()),
    ("get", "/owner-assets", "owner_assets_response", None, ()),
    ("get", "/control-settings", "control_settings_sheet", None, ()),
])
def test_each_route_calls_its_service_function_with_the_row(client, hub, monkeypatch, method, path, function,
                                                            payload, expected_args):
    calls = []

    def fake(*args):
        calls.append(args)
        return {"ok": function}

    monkeypatch.setattr(ce, function, fake)
    resp = getattr(client, method)(f"/api/campus-electrical/Router Hub{path}",
                                   **({"json": payload} if payload is not None else {}))
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": function}
    assert len(calls) == 1
    project, *rest = calls[0]
    assert isinstance(project, Project) and project.name == "Router Hub"
    assert tuple(rest) == expected_args


@pytest.mark.parametrize("payload, expected", [
    ({"k": 2, "pf": 0.95}, {"k": 2, "pf": 0.95, "profile": None,
                                                    "margin": 0.2, "n_minus_1": True, "invest": True,
                                                    "pcc_switchgear_by_operator": False,
                                                    "pcc_tap_control": "campus", "cable_derating": 0.8}),
    ({"invest": False}, {"k": 3, "pf": None, "profile": None,
                                                  "margin": 0.2, "n_minus_1": True, "invest": False,
                                                  "pcc_switchgear_by_operator": False,
                                                  "pcc_tap_control": "campus", "cable_derating": 0.8}),
    ({"pcc_switchgear_by_operator": True}, {"k": 3, "pf": None, "profile": None,
                                                                   "margin": 0.2, "n_minus_1": True, "invest": True,
                                                                   "pcc_switchgear_by_operator": True,
                                                                   "pcc_tap_control": "campus", "cable_derating": 0.8}),
    ({"pcc_tap_control": "grid_operator"}, {"k": 3, "pf": None, "profile": None,
                                                                     "margin": 0.2, "n_minus_1": True, "invest": True,
                                                                     "pcc_switchgear_by_operator": False,
                                                                     "pcc_tap_control": "grid_operator", "cable_derating": 0.8}),
])
def test_run_queues_the_study_with_the_settings_and_answers_202(client, hub, monkeypatch, payload, expected):
    """The run is a solve-queue job (E2E demo plan 2026-10-14, D1): the route
    answers the job, 202, and hands the service the parsed settings."""
    calls = []

    def fake(project, settings, user):
        calls.append((project, settings))
        return {"id": "job", "kind": "campus", "status": "queued"}

    monkeypatch.setattr(ce, "enqueue_run", fake)
    resp = client.post("/api/campus-electrical/Router Hub/run", json=payload)
    assert resp.status_code == 202, resp.text
    assert resp.json()["kind"] == "campus"
    (project, settings), = calls
    assert isinstance(project, Project) and project.name == "Router Hub"
    assert settings == expected


@pytest.mark.parametrize("body", [{"k": 0}, {"pf": 1.5}, {"margin": -1}, {"profile": ""},
                                  {"pcc_tap_control": "operator"}])
def test_bad_run_settings_are_422_before_the_service(client, hub, monkeypatch, body):
    monkeypatch.setattr(ce, "enqueue_run", lambda *a: pytest.fail("the service must not be reached"))
    resp = client.post("/api/campus-electrical/Router Hub/run", json=body)
    assert resp.status_code == 422, resp.text


def test_an_oversized_library_is_413_from_the_service_not_a_422_from_the_model(client, hub):
    from services import campus_electrical_service as real
    resp = client.put("/api/campus-electrical/Router Hub/library", json={"yaml": "x" * (real.MAX_LIBRARY_BYTES + 1)})
    assert resp.status_code == 413, resp.text


def test_the_library_round_trips_over_http_and_a_bad_one_is_422_naming_the_field(client, hub):
    base = "/api/campus-electrical/Router Hub/library"
    default = client.get(base).json()
    assert default["is_default"] is True and "transformers:" in default["yaml"]
    bad = re.sub(r"^(\s+)opex_frac:", r"\1opex_fraction:", default["yaml"], count=1, flags=re.M)
    assert bad != default["yaml"]
    resp = client.put(base, json={"yaml": bad})
    assert resp.status_code == 422 and "opex_fraction" in resp.json()["detail"], resp.text
    assert client.put(base, json={"yaml": default["yaml"] + "\n# mine\n"}).json()["is_default"] is False
    assert client.get(base).json()["yaml"].endswith("# mine\n")
    assert client.post(base + "/reset").json() == default
    assert client.put(base, json={}).status_code == 422


def test_every_write_is_refused_under_another_users_lock_and_a_read_is_not(client, hub, same_org_other_user,  # noqa: F811
                                                                          monkeypatch):
    for function in ("save_library", "reset_library", "run", "draft", "save_campus", "get_library"):
        monkeypatch.setattr(ce, function, lambda *a: {"ok": True})
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    other = same_org_other_user
    for method, path, payload in [("put", "/library", {"yaml": "x"}), ("post", "/library/reset", None),
                                  ("post", "/run", {}), ("post", "/draft", {}), ("put", "/campus", {"yaml": "x"})]:
        kw = {"json": payload} if payload is not None else {}
        resp = getattr(other, method)(f"/api/campus-electrical/Router Hub{path}", **kw)
        assert _is_lock_refusal(resp), (method, path, resp.status_code, resp.text)
    assert other.get("/api/campus-electrical/Router Hub/library").status_code == 200


def test_another_orgs_project_is_404_not_403(other_org_client, hub):
    for method, path in (("get", ""), ("post", "/draft"), ("post", "/run"), ("get", "/library"),
                         ("put", "/library"), ("post", "/library/reset"), ("get", "/owner-assets")):
        kw = {"json": {}} if method in ("post", "put") else {}
        resp = getattr(other_org_client, method)(f"/api/campus-electrical/Router Hub{path}", **kw)
        assert resp.status_code == 404, (path, resp.status_code)


def test_the_owner_assets_are_a_read_that_a_lock_does_not_refuse_and_a_write_verb_cannot_reach(
        client, hub, same_org_other_user, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ce, "owner_assets_response", lambda *a: {"assets": [], "source_hash": None, "stale": False})
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    base = "/api/campus-electrical/Router Hub/owner-assets"
    assert same_org_other_user.get(base).status_code == 200
    assert client.get(base).json() == {"assets": [], "source_hash": None, "stale": False}
    for verb in ("post", "put", "delete"):
        assert getattr(client, verb)(base).status_code == 405, verb


def test_the_owner_assets_of_a_project_with_no_run_are_empty_with_no_hash_over_http(client, hub):
    resp = client.get("/api/campus-electrical/Router Hub/owner-assets")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"assets": [], "source_hash": None, "stale": False, "study_method": None,
                           "unresolved": [], "preliminary": None}


# ── the joint optimisation as a background job (plan C12) ──────────────────

RUNNING = {"state": "running", "iteration": None, "max_iter": None, "best_cost": None, "c8_cost": 1.0,
           "message": "the least-cost run first"}


def test_the_milp_routes_answer_202_200_and_200_and_call_their_service_functions(client, hub, monkeypatch):
    calls = []
    monkeypatch.setattr(ce, "start_milp_job", lambda p, s: calls.append(("start", p.name, s)) or RUNNING)
    monkeypatch.setattr(ce, "milp_job_status", lambda p: calls.append(("status", p.name)) or RUNNING)
    monkeypatch.setattr(ce, "cancel_milp_job",
                        lambda p: calls.append(("cancel", p.name)) or {"state": "running", "cancelling": True})
    base = "/api/campus-electrical/Router Hub/milp"
    resp = client.post(base, json={"k": 2, "pf": 0.95})
    assert resp.status_code == 202 and resp.json() == RUNNING, resp.text
    resp = client.get(base)
    assert resp.status_code == 200 and resp.json() == RUNNING
    resp = client.post(base + "/cancel")
    assert resp.status_code == 200 and resp.json() == {"state": "running", "cancelling": True}
    assert calls == [("start", "Router Hub", {"k": 2, "pf": 0.95, "profile": None, "margin": 0.2,
                                              "n_minus_1": True, "invest": True, "pcc_switchgear_by_operator": False,
                                              "pcc_tap_control": "campus", "cable_derating": 0.8}),
                     ("status", "Router Hub"), ("cancel", "Router Hub")]


def test_the_milp_status_of_a_project_that_never_ran_it_is_null_and_cancel_is_404(client, hub):
    base = "/api/campus-electrical/Router Hub/milp"
    resp = client.get(base)
    assert resp.status_code == 200 and resp.json() is None
    assert client.post(base + "/cancel").status_code == 404


def test_a_second_milp_job_is_409_and_bad_settings_are_422_before_the_service(client, hub, monkeypatch):
    from fastapi import HTTPException

    def busy(p, s):
        raise HTTPException(status_code=409, detail="a joint optimisation (MILP) is already running")

    monkeypatch.setattr(ce, "start_milp_job", busy)
    base = "/api/campus-electrical/Router Hub/milp"
    assert client.post(base, json={}).status_code == 409
    monkeypatch.setattr(ce, "start_milp_job", lambda *a: pytest.fail("the service must not be reached"))
    assert client.post(base, json={"k": 0}).status_code == 422


def test_starting_and_cancelling_the_milp_are_refused_under_another_users_lock_and_the_status_is_not(
        client, hub, same_org_other_user, monkeypatch):  # noqa: F811
    for function in ("start_milp_job", "cancel_milp_job", "milp_job_status"):
        monkeypatch.setattr(ce, function, lambda *a: {"ok": True})
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    base = "/api/campus-electrical/Router Hub/milp"
    assert _is_lock_refusal(same_org_other_user.post(base, json={}))
    assert _is_lock_refusal(same_org_other_user.post(base + "/cancel"))
    assert same_org_other_user.get(base).status_code == 200
    assert client.post(base, json={}).status_code == 202                      # the lock holder may


def test_another_orgs_project_cannot_reach_the_milp_routes(other_org_client, hub):
    base = "/api/campus-electrical/Router Hub/milp"
    for method, path in (("post", ""), ("get", ""), ("post", "/cancel")):
        kw = {"json": {}} if method == "post" else {}
        assert getattr(other_org_client, method)(base + path, **kw).status_code == 404, path


def test_the_psse_bundles_are_reads_a_lock_does_not_refuse_and_the_zip_names_its_staleness(
        client, hub, same_org_other_user, other_org_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ce, "psse_bundles", lambda *a: {"has_run": True, "stale": False, "run_at": None,
                                                         "bundles": [], "skipped": None, "error": None})
    monkeypatch.setattr(ce, "psse_bundle_zip", lambda project, name: (b"PK-" + name.encode(), True))
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    base = "/api/campus-electrical/Router Hub/psse"
    assert same_org_other_user.get(base).json()["has_run"] is True                 # a read under another's lock
    resp = same_org_other_user.get(f"{base}/case_p2030_h1/download")
    assert resp.status_code == 200 and resp.content == b"PK-case_p2030_h1"
    assert resp.headers["content-type"] == "application/zip" and resp.headers["x-run-stale"] == "true"
    assert 'filename="case_p2030_h1.zip"' in resp.headers["content-disposition"]
    for verb in ("post", "put", "delete"):
        assert getattr(client, verb)(base).status_code == 405, verb
    assert other_org_client.get(base).status_code == 404 and other_org_client.get(f"{base}/x/download").status_code == 404


def test_the_powerfactory_bundles_are_reads_a_lock_does_not_refuse_and_the_zip_names_its_staleness(
        client, hub, same_org_other_user, other_org_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ce, "powerfactory_bundles", lambda *a: {
        "has_run": True, "has_powerfactory": True, "stale": False, "run_at": None,
        "bundles": [], "skipped": None, "error": None})
    monkeypatch.setattr(ce, "powerfactory_bundle_zip", lambda project, name: (b"PK-" + name.encode(), True))
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    base = "/api/campus-electrical/Router Hub/powerfactory"
    assert same_org_other_user.get(base).json()["has_powerfactory"] is True        # a read under another's lock
    resp = same_org_other_user.get(f"{base}/hub_p2030_h1/download")
    assert resp.status_code == 200 and resp.content == b"PK-hub_p2030_h1"
    assert resp.headers["content-type"] == "application/zip" and resp.headers["x-run-stale"] == "true"
    assert 'filename="hub_p2030_h1.zip"' in resp.headers["content-disposition"]
    for verb in ("post", "put", "delete"):
        assert getattr(client, verb)(base).status_code == 405, verb
    assert other_org_client.get(base).status_code == 404 and other_org_client.get(f"{base}/x/download").status_code == 404


@pytest.fixture
def hub_folder(client, _auth_db, seeded_identity, hub):
    """The folder of ``hub`` with a solved network that ``edit_network`` changes and a drafted campus file."""
    _engine, session_local = _auth_db
    with session_local() as db:
        row = db.query(Project).filter(Project.name == "Router Hub").one()
        folder = project_registry.ensure_project_dir(row)
    hub_network().export_to_netcdf(str(folder / ce.NETWORK_FILE))
    resp = client.post("/api/campus-electrical/Router Hub/draft", json={})
    assert resp.status_code == 200, resp.text
    return folder


def edit_network(folder, change):
    path = folder / ce.NETWORK_FILE
    n = pypsa.Network(str(path))
    change(n)
    path.unlink()
    n.export_to_netcdf(str(path))


def test_an_infinite_reactive_demand_does_not_stop_the_page(client, hub_folder):
    """JSON has no infinity: the page's demands leave such a load out, and keep the others."""
    edit_network(hub_folder, lambda n: n.add("Load", ["odd", "plain"], bus="mv", p_set=1.0, q_set=[float("inf"), 0.75]))
    resp = client.get("/api/campus-electrical/Router Hub")
    assert resp.status_code == 200, resp.text
    demands = resp.json()["site_load_demands"]
    assert demands["plain"]["pf"] == pytest.approx(0.8) and "odd" not in demands


@pytest.mark.parametrize("table, name, column, section, field", [
    ("storage_units", "bess", "max_hours", "units", "e_mwh"),
    ("links", "grid_import", "p_nom", "transformers", "sn_mva"),
    ("buses", "grid", "eh_sk_mva", "pcc", "sk_max_mva"),
])
def test_an_infinite_value_of_the_project_does_not_stop_the_page(client, hub_folder, table, name, column, section, field):
    """What a draft made now would take over leaves out what JSON cannot hold."""
    edit_network(hub_folder, lambda n: getattr(n, table).__setitem__(
        column, getattr(n, table)[column].where(getattr(n, table).index != name, float("inf"))))
    resp = client.get("/api/campus-electrical/Router Hub")
    assert resp.status_code == 200, resp.text
    values = resp.json()["site_values"]
    assert all(field not in item for item in values.get(section, {}).values())
    # a transformer of infinite size is refused by the draft itself: then the form compares nothing
    assert table == "links" or values["units"]["pv"]["p_mw"]["value"] == 20.0


_BIG = "1" + "0" * 400  # a whole number no float holds
DAMAGED = {
    "a load too large for a float": f"campus:\n  pcc: {{}}\n  units:\n    L1: {{kind: load, p_mw: {_BIG}}}\n",
    "the same as a tagged value": (
        f"campus:\n  pcc: {{}}\n  units:\n    L1: {{kind: load, p_mw: {{value: {_BIG}, source: assumed}}}}\n"),
    "half a surrogate pair in a load's name": 'campus:\n  pcc: {}\n  units:\n    "\\uD83D": {kind: load, p_mw: 5.0}\n',
    "nesting too deep to walk": "campus: " + "[" * 20000 + "]" * 20000 + "\n",
    "deep nesting inside the units": "campus:\n  pcc: {}\n  units: " + "{a: " * 3000 + "1" + "}" * 3000 + "\n",
}


@pytest.mark.parametrize("what", sorted(DAMAGED))
def test_the_page_answers_for_a_damaged_campus_file_that_an_imported_project_brought(client, hub, _auth_db, what):
    """Security on #3269: the site class is read from the saved file at every reading of the page. Such a file has
    no class; the page is answered as before."""
    _engine, session_local = _auth_db
    with session_local() as db:
        row = db.query(Project).filter(Project.name == "Router Hub").one()
        hub_network(priced=True).export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
        path = ce.campus_dir(row) / ce.CAMPUS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("campus:\n  pcc: {}\n  units:\n    L1: {kind: load, p_mw: 5.0}\n")
        good = client.get("/api/campus-electrical/Router Hub")
        assert good.status_code == 200, good.text
        assert good.json()["site_class"] == {"generating_plant": False,
                                             "reason": "electrical load in the campus file: “L1”"}
        path.write_text(DAMAGED[what], encoding="utf-8", errors="surrogatepass")
        resp = client.get("/api/campus-electrical/Router Hub")
        assert resp.status_code == 200, resp.text
        assert resp.json()["site_class"] is None
