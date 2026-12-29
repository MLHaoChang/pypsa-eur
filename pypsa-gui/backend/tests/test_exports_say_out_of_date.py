"""No file leaves the app with an earlier run's figures unsaid (E8-43).

`REGISTER` lists every route that sends a file. A new one fails here until it is entered: with the
test that shows what it does once the run is out of date, or with why it can never be.
"""

from __future__ import annotations

import inspect
import io
import pathlib
import re

import openpyxl
import pytest

import main
from services import out_of_date
from tests.test_pg13_edit_keeps_run import _solved_site, _wait_idle
from tests.test_project_flow import site  # noqa: F401
from tests.test_write_surface_lock_policy import _walk_routes

HERE = "test_exports_say_out_of_date.py::"
NETWORK = "test_network_exports_say_out_of_date.py::test_a_file_says_it_while_the_run_is_out_of_date"
STUDY_REPORT = (
    "test_study_report_routes.py::test_a_ledger_edit_after_assembly_sets_stale"
)
INPUTS = "inputs only, no result of a run"
FROZEN = "a version kept as it was issued, never the current run"

#: Route: the test that shows it says so, withholds or refuses; or, after "never:", why it cannot be out of date.
REGISTER = {
    "/api/io/export/netcdf": NETWORK,
    "/api/io/export/csv": NETWORK,
    "/api/io/export/excel": NETWORK,
    "/api/io/export/matpower": HERE + "test_the_matpower_case_holds_no_result",
    "/api/results/workbook.xlsx": "test_results_workbook.py::test_route_refuses_a_stale_run_and_exports_the_stored_one_on_request",
    "/api/results/energy_flows.csv": "test_pg14_stale_run_snapshot.py::test_the_energy_flows_csv_of_a_stale_run_says_out_of_date",
    "/api/results/investment_case/export.xlsx": "test_investment_case_routes.py::test_the_workbook_names_what_changed_in_the_pages_words",
    "/api/results/fmeca.xlsx": "test_adequacy_fmeca_http.py::test_a_sweep_that_is_not_current_gives_no_number",
    "/api/results/asset/{component_class}/{name}/export.xlsx": HERE
    + "test_the_asset_workbook_withholds_with_the_reason",
    "/api/results/run-evidence.json": "never: one past run, named by its id",
    "/api/projects/{name}/studies/{study_id}/options/{option_id}/case.xlsx": "test_study_compiled_hash.py::_refused",
    "/api/projects/{name}/studies/{study_id}/report.html": STUDY_REPORT,
    "/api/projects/{name}/studies/{study_id}/report.docx": STUDY_REPORT,
    "/api/projects/{name}/studies/{study_id}/report.xlsx": STUDY_REPORT,
    "/api/projects/{name}/studies/{study_id}/ledger.csv": f"never: {INPUTS}",
    "/api/campus-electrical/{name}/equipment-schedule.xlsx": HERE
    + "test_the_equipment_schedule_says_it_on_its_first_sheet",
    "/api/campus-electrical/{name}/psse/{bundle}/download": "test_campus_psse_bundles.py::test_a_bundle_of_an_older_run_is_listed_and_served_as_stale",
    "/api/campus-electrical/{name}/powerfactory/{bundle}/download": "test_campus_powerfactory_bundles.py::test_a_bundle_of_an_older_run_says_so_in_the_zip",
    "/api/campus-electrical/{name}/control-settings/{file}": "test_campus_control_settings_sheet.py::test_a_sheet_out_of_date_says_so_in_the_file",
    "/api/campus-electrical/{name}/dc-load/smoothing/export.csv": "test_load_smoothing_view.py::test_anything_moved_reads_stale_and_withholds_every_figure",
    "/api/gridspine/{name}/bundles/{hour}": "test_gridspine_service.py::test_the_bundle_of_a_study_out_of_date_says_so",
    "/api/grid-compliance/{name}/deliverables/{code}/pack": f"never: {FROZEN}",
    "/api/projects/{name}/reports/{report_id}/figures/{figure_id}": f"never: {FROZEN}",
    "/api/projects/{name}/report-charts/{chart_id}.png": f"never: {FROZEN}; the report says it was out of date when added",
    "/api/projects/{name}/reports/{report_id}/export": f"never: {FROZEN}",
    "/api/chat/export": "never: the conversation as it was said",
    "/api/chat/answers/{answer_id}/export": f"never: {FROZEN}",
    "/api/projects/{name}/bundle": "never: the whole project, whose pages mark its run when it is opened again",
    "/api/projects/{name}/workbook": f"never: {INPUTS}",
    "/api/projects/{name}/study-chain/data-request": f"never: {INPUTS}",
    "/api/network/snapshots/weightings.csv": f"never: {INPUTS}",
    "/api/network/loads/template": f"never: {INPUTS}",
    "/api/network/generators/template": f"never: {INPUTS}",
    "/api/network/links/template": f"never: {INPUTS}",
    "/api/workbook/template": f"never: {INPUTS}",
    "/api/projects/{name}/uploads/{file_id}/blob": "never: the user's own file",
    "/api/projects/{name}/sites/{site_id}/scene/exports": f"never: {INPUTS}",
    "/api/projects/{name}/sites/{site_id}/scene/artifacts/{artifact_id}": f"never: {INPUTS}",
}
#: Routes the search finds that send no file.
NO_FILE = {
    "/api/simulation/log_stream",
    "/api/simulation/queue/{job_id}/log_stream",
    "/api/chat/{session_id}/progress",
    "/{full_path:path}",
}
_SENDS = re.compile(
    r"[Cc]ontent[-_][Dd]isposition|FileResponse|StreamingResponse|_xlsx_response|_render_headers"
)
_FILE_PATH = re.compile(
    r"\.(xlsx|csv|docx|html|json|png|zip|pdf|m|nc)$|/(export|download)$"
)


def _file_routes() -> set[str]:
    found = set()
    for path, _methods, endpoint in _walk_routes(main.app.routes):
        if _FILE_PATH.search(path) or _SENDS.search(inspect.getsource(endpoint)):
            found.add(path)
    return found - NO_FILE


def test_every_route_that_sends_a_file_is_registered():
    found = _file_routes()
    assert found - REGISTER.keys() == set(), "enter the new download in REGISTER"
    assert REGISTER.keys() - found == set(), "no such route any more"


@pytest.mark.parametrize(
    "route", [r for r, w in REGISTER.items() if not w.startswith("never: ")]
)
def test_the_test_a_route_names_exists(route):
    name, test = REGISTER[route].split("::")
    assert f"def {test}(" in (pathlib.Path(__file__).parent / name).read_text()


def _edit(client, **updates):
    r = client.patch(
        "/api/network/_bulk",
        json={"component_class": "Generator", "names": ["g"], "updates": updates},
    )
    assert r.status_code == 200, r.text


def _cost(client):
    return client.get("/api/results/objective_decomposition")


def test_the_cost_comparison_of_a_run_without_a_plan_is_withheld_as_out_of_date(
    client,
    site,  # noqa: F811
):
    """After an infeasible run it answered with the earlier run's cost and said nothing."""
    assert _cost(client).json()["n_objective"] is None  # never solved: as before
    _solved_site(client, site, "cost_no_plan")
    current = _cost(client)
    assert current.status_code == 200 and "X-Results-State" not in current.headers
    cost = current.json()["n_objective"]
    _edit(client, marginal_cost=950.0)
    edited = _cost(client)  # the run's own figures, marked
    assert edited.headers["X-Results-State"] == "out_of_date"
    assert edited.json()["n_objective"] == cost
    settings = client.get("/api/simulation/solver_config").json()
    client.put("/api/simulation/solver_config", json={**settings, "voll": 0.0})
    names = [g["name"] for g in client.get("/api/network/generators").json()]
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": names,
            "updates": {"p_nom": 2.0, "p_nom_extendable": False},
        },
    )
    assert r.status_code == 200, r.text
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["condition"] == "infeasible"
    withheld = _cost(client)
    assert withheld.status_code == 204
    assert withheld.headers["X-Results-State"] == "out_of_date"


def test_the_asset_workbook_withholds_with_the_reason(client, site):  # noqa: F811
    _solved_site(client, site, "asset_file")
    url = "/api/results/asset/Generator/g/export.xlsx?scope=full"

    def cells():
        r = client.get(url)
        assert r.status_code == 200, r.text
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        return " ".join(
            str(v) for ws in wb for row in ws.values for v in row if v is not None
        )

    assert "out of date" not in cells()
    _edit(client, marginal_cost=950.0)
    assert "results are out of date" in cells()


def test_the_matpower_case_holds_no_result(client, site):  # noqa: F811
    """Sizes, demand and limits are the inputs', before and after a solve. Once the case holds a
    solve's sizes it must say when they are out of date."""
    site(name="matpower_file")

    def case():
        lines = client.get("/api/io/export/matpower").text.splitlines()
        return [line for line in lines if not line.startswith("%% Not in this file")]

    before = case()
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"
    assert case() == before


def test_the_equipment_schedule_says_it_on_its_first_sheet():
    from services import equipment_schedule as es

    def book(stale):
        out = {"rows": [], "assumptions": [], "stale": stale}
        return openpyxl.load_workbook(io.BytesIO(es.to_xlsx(out)))

    assert book(False).sheetnames == ["Schedule", "Assumptions"]
    assert book(True).sheetnames == ["Out of date", "Schedule", "Assumptions"]
    assert book(True)["Out of date"]["A1"].value == out_of_date.words("DC Grid study")
