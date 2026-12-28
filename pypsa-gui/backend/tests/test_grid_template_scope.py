"""A project created from a grid template reads the grid scope preset
(study harness 51) through the real creation route.

The grid templates ship no ``eh_template.json``, so the preset reads the
template id the creation records in ``metadata.json``; the marker, and with it
``has_template``, stays absent.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pypsa
import pytest

import project_templates._build as classic
import project_templates.eh_templates as eh
from routers import projects as projects_router
from services import flow_scope, run_profiles, template_marker


def _create(client, tmp_path, monkeypatch, tid: str) -> str:
    src = tmp_path / tid
    src.mkdir()
    builder = {"3bus": classic.build_3bus, "ieee14": classic.build_ieee14}.get(
        tid
    ) or eh.BUILDERS[tid]
    builder().export_to_netcdf(str(src / "network.nc"))
    if tid in eh.BUILDERS:
        eh.write_sidecars(src, tid)
    monkeypatch.setattr(projects_router, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"t_{tid}"})
    assert r.status_code == 200, r.text
    return r.json().get("name", f"t_{tid}")


@pytest.mark.parametrize("tid", ["3bus", "ieee14"])
def test_a_grid_template_project_reads_the_grid_preset(
    client, project_storage_dir, tmp_path, monkeypatch, tid
):
    name = _create(client, tmp_path, monkeypatch, tid)
    pdir = project_storage_dir(name)
    assert not template_marker.present(pdir)  # no EH behaviour switched on
    assert (
        client.get("/api/simulation/solver_config").json()["run_ac_pf_after_lopf"]
        is True
    )
    assert (
        json.loads((pdir / "solver_config.json").read_text())["run_ac_pf_after_lopf"]
        is True
    )

    body = client.get(f"/api/projects/{name}/flow/scope").json()
    assert body["preset_id"] == tid
    assert (
        body["preset_label"] == {"3bus": "3-Bus Tutorial", "ieee14": "IEEE 14-Bus"}[tid]
    )
    assert body["scope"]["preset_id"] == tid
    assert "grid" in body["scope"]["groups"]
    assert "load_flow" in body["scope"]["options"]["grid"]
    reliability = next(c for c in body["cards"] if c["id"] == "reliability")
    assert all(
        o["status"] != flow_scope.AVAILABLE for o in reliability["options"]
    )  # has_template False

    scope = run_profiles.scope_for(flow_scope.preset_template(pdir))
    assert scope["preset"] == tid
    assert scope["cards"]["grid"] == ["load_flow"]
    assert "reliability" in scope["skipped"]


def test_an_eh_template_project_is_unchanged(
    client, project_storage_dir, tmp_path, monkeypatch
):
    name = _create(client, tmp_path, monkeypatch, "eh_microgrid")
    pdir = project_storage_dir(name)
    assert template_marker.present(pdir)
    assert (
        client.get(f"/api/projects/{name}/flow/scope").json()["preset_id"]
        == "eh_microgrid"
    )
    assert flow_scope.preset_template(pdir)["id"] == "eh_microgrid"
    assert (
        client.get("/api/simulation/solver_config").json()["run_ac_pf_after_lopf"]
        is False
    )


def test_a_project_with_no_recorded_template_reads_blank(
    client, project_storage_dir, tmp_path, monkeypatch
):
    name = _create(client, tmp_path, monkeypatch, "ieee14")
    pdir = project_storage_dir(name)
    meta = json.loads((pdir / "metadata.json").read_text())
    meta.pop("template_id")
    (pdir / "metadata.json").write_text(json.dumps(meta))
    assert flow_scope.preset_template(pdir) is None
    assert client.get(f"/api/projects/{name}/flow/scope").json()["preset_id"] == "blank"
    assert run_profiles.scope_for(flow_scope.preset_template(pdir))["preset"] == "blank"


@pytest.mark.parametrize("tid", ["no_such_template", "eh_microgrid", 7, None, ["3bus"]])
def test_an_unknown_or_non_string_template_id_reads_blank(
    client, project_storage_dir, tmp_path, monkeypatch, tid
):
    """GK B 65: a recorded id that is not a grid template, or not a string
    (an int, null, an unhashable list), reads the old preset and never fails."""
    name = _create(client, tmp_path, monkeypatch, "ieee14")
    pdir = project_storage_dir(name)
    meta = json.loads((pdir / "metadata.json").read_text())
    meta["template_id"] = tid
    (pdir / "metadata.json").write_text(json.dumps(meta))
    assert flow_scope.preset_template(pdir) is None
    r = client.get(f"/api/projects/{name}/flow/scope")
    assert r.status_code == 200, r.text
    assert r.json()["preset_id"] == "blank"
    assert run_profiles.scope_for(flow_scope.preset_template(pdir))["preset"] == "blank"


def test_a_save_keeps_the_recorded_template(
    client, project_storage_dir, tmp_path, monkeypatch
):
    name = _create(client, tmp_path, monkeypatch, "3bus")
    assert client.post(f"/api/projects/{name}").status_code == 200
    meta = json.loads((project_storage_dir(name) / "metadata.json").read_text())
    assert meta["template_id"] == "3bus"
    assert client.get(f"/api/projects/{name}/flow/scope").json()["preset_id"] == "3bus"


def test_the_workbook_cover_names_a_grid_template_projects_preset(
    client, project_storage_dir, tmp_path, monkeypatch
):
    """Study harness 57: About's Workflow/Template rows read the preset template (the recorded
    grid id), not the absent marker; no template keeps today's words."""
    import io

    from openpyxl import load_workbook

    from routers import results as results_router
    from services import network_lengths, results_workbook as RW
    from tests.test_results_workbook import _network, _rdf
    from services.solver_service import SolverConfig

    def about(template):
        blob = RW.build_results_workbook(
            RW.WorkbookInputs(
                network=_network(),
                cfg=SolverConfig(),
                lost_load=None,
                result_df=_rdf,
                views=[],
                preset_template=template,
            )
        )
        ws = load_workbook(io.BytesIO(blob))["About"]
        return {r[0].value: r[1].value for r in ws.iter_rows()}

    name = _create(client, tmp_path, monkeypatch, "ieee14")
    pdir = project_storage_dir(name)
    monkeypatch.setattr(network_lengths, "active_project_dir", lambda: pdir)
    assert template_marker.read_marker(pdir) is None
    template = results_router._workbook_template()
    rows = about(results_router._workbook_preset_template(template))
    assert rows["Workflow"] == "IEEE 14-Bus" and rows["Template"] == "ieee14"
    blank = about(None)
    assert blank["Workflow"] == "a blank project"
    assert blank["Template"].startswith("none")


@pytest.fixture
def old_files(monkeypatch, tmp_path):
    """An installation updated by `git pull`: this version's code beside the network files of an older one."""
    templates = tmp_path / "project_templates"
    skip = shutil.ignore_patterns("__pycache__", "*.nc")
    shutil.copytree(Path(classic.__file__).parent, templates, ignore=skip)
    for tid in ("3bus", "ieee14", "ieee39", "belgium", "eh_microgrid"):
        old = pypsa.Network()
        old.add("Bus", "old")
        (templates / tid).mkdir(exist_ok=True)
        old.export_to_netcdf(str(templates / tid / "network.nc"))
    monkeypatch.setattr(projects_router, "_PROJECT_TEMPLATES_DIR", templates)


def _buses(client, tid):
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"n_{tid}"})
    assert r.status_code == 200, r.text
    return {row["name"] for row in client.get("/api/network/buses").json()}


@pytest.mark.parametrize("tid", ["3bus", "ieee14", "ieee39", "eh_microgrid"])
def test_a_template_file_of_an_older_version_is_not_used(client, old_files, tid):
    build = {
        "3bus": classic.build_3bus,
        "ieee14": classic.build_ieee14,
        "ieee39": classic.build_ieee39,
    }.get(tid) or eh.BUILDERS[tid]
    assert _buses(client, tid) == set(build().buses.index)


def test_a_template_that_only_exists_as_a_file_is_read_from_it(client, old_files):
    assert _buses(client, "belgium") == {"old"}


def test_a_template_whose_builder_lacks_a_library_falls_back_to_its_file(
    client, old_files, monkeypatch, caplog
):
    def lacks():
        raise ImportError("no gridspine")

    monkeypatch.setattr(projects_router, "_template_builder", lambda key: lacks)
    assert _buses(client, "ieee39") == {"old"}
    assert "its file is used" in caplog.text
