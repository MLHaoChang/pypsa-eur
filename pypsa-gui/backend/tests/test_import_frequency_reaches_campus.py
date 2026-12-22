"""An imported file's grid frequency reaches the campus drafted from the project
(GridSpine coherence review 2026-12-22, issue 13).

The whole path through the app: import, open, solve, save, open again, draft. The
frequency lives in ``n.meta``, and `services/solver/myopic.py` notes that a solve may
reset that, so the rolling and the myopic solves run here too.
"""

from __future__ import annotations

import uuid

import pandas as pd
import pypsa
import pytest
import yaml

from db.models import Project
from services import campus_electrical_service as ce
from services.pypsa_service import PyPSAService
from tests import test_excel_workbook_routes as workbook
from tests import test_project_flow as _flow
from tests.test_model_import import _import, _preview
from tests.test_run_separability import _wait_idle

set_cfg = _flow.set_cfg


def _raw(freq) -> bytes:
    from gridspine.handoff.raw_writer import SECTIONS

    rows = {
        "BUS": ["1,'A', 110.0,3", "2,'B', 110.0,1"],
        "LOAD": ["2,'1',1,1,1,30.0,5.0"],
        "GENERATOR": [
            "1,'1',30.0,0.0,99.0,-99.0,1.0,0,100.0,0,1,0,0,1,1,100,200.0,0.0"
        ],
        "BRANCH": ["1,2,'1',0.01,0.1,0.0121,100.0"],
    }
    lines = [" 0, 100.00, 33, 0, 0" + (f", {freq}" if freq else ""), "t", "second"]
    for name in SECTIONS[33]:
        lines += [*rows.get(name, []), "0"]
    return ("\n".join(lines) + "\nQ\n").encode()


def _dgs(tmp_path, freq) -> bytes:
    import pandapower as pp

    from gridspine.handoff.dgs_writer import write_dgs

    net = pp.create_empty_network(f_hz=freq)
    a, b = (pp.create_bus(net, vn_kv=110.0, name=x) for x in "AB")
    pp.create_ext_grid(
        net,
        a,
        name="Grid",
        s_sc_max_mva=1000.0,
        s_sc_min_mva=800.0,
        rx_max=0.1,
        rx_min=0.1,
    )
    pp.create_line_from_parameters(net, a, b, 2.0, 0.1, 0.2, 100.0, 0.5, name="L")
    pp.create_load(net, b, p_mw=30.0, q_mvar=5.0, name="D")
    path = tmp_path / "case.dgs"
    write_dgs(net, path)
    return path.read_bytes()


def _workbook(freq) -> bytes:
    from services.excel_workbook import _write

    n = pypsa.Network()
    n.meta["f_hz"] = freq
    n.add("Bus", ["A", "B"], v_nom=110.0, carrier="AC")
    n.add("Generator", "Grid", bus="A", p_nom=200.0, marginal_cost=50.0)
    n.add(
        "Line", "L", bus0="A", bus1="B", r=0.1, x=0.2, b=1e-4, s_nom=100.0, length=2.0
    )
    n.add("Load", "D", bus="B", p_set=30.0)
    return _write(n, None, template=False)


def _imported(client, fmt, freq, tmp_path) -> dict:
    """The import route's answer for a two-bus file of ``fmt`` stating ``freq``."""
    if fmt == "excel":
        r = workbook._import(client, _workbook(freq), name="Imported")
    else:
        data = (
            _raw(freq and f"{freq}.00")
            if fmt == "psse"
            else _dgs(tmp_path, float(freq))
        )
        named = (f"case.{'raw' if fmt == 'psse' else 'dgs'}", data)
        sha = _preview(client, named).json()["sha256"]
        r = _import(client, named, sha=sha, name="Imported")
    assert r.status_code in (200, 201), r.text
    return r.json()


def _open(client, project_id):
    r = client.post(f"/api/projects/{project_id}/activate")
    assert r.status_code == 200, r.text


def _make_campus(n, periods):
    """What the user adds before a solve: the connection point, the grid's carrier, the hours."""
    n.buses["eh_poc"] = [b == n.generators.bus.iloc[0] for b in n.buses.index]
    n.generators["carrier"] = "grid"
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    if periods:
        hours = pd.MultiIndex.from_product(
            [periods, hours], names=["period", "timestep"]
        )
    n.set_snapshots(hours)
    if periods:
        n.investment_periods = periods


def _solve_save_reopen_draft(
    client, project_id, session_local, bound_ctx, periods=(), strategy=None
):
    _open(client, project_id)
    with bound_ctx(client):
        _make_campus(PyPSAService.get_network(), list(periods))
    assert client.post("/api/simulation/run").status_code == 200
    done = _wait_idle(client)
    assert done["status"] == "completed", done
    if strategy:
        assert (
            client.get("/api/simulation/solver_config").json()["solve_strategy"]
            == strategy
        )
    r = client.post("/api/projects/Imported")
    assert r.status_code == 200, r.text
    _open(client, project_id)
    with session_local() as db:
        project = db.get(Project, uuid.UUID(project_id))
        out = ce.draft(project)
    return yaml.safe_load(out["campus_yaml"])["campus"], out["skipped"]


@pytest.mark.parametrize("freq", [50, 60])
@pytest.mark.parametrize("fmt", ["psse", "dgs", "excel"])
def test_an_import_drafts_at_its_own_frequency_after_a_solve_and_a_save(
    client, _auth_db, bound_ctx, tmp_path, fmt, freq
):
    body = _imported(client, fmt, freq, tmp_path)
    campus, notes = _solve_save_reopen_draft(
        client, body["project_id"], _auth_db[1], bound_ctx
    )
    assert campus["f_hz"] == freq
    assert [s for s in notes if s.startswith("f_hz")] == []


def test_an_assumed_frequency_still_reads_assumed_after_a_solve_and_a_save(
    client, _auth_db, bound_ctx, tmp_path
):
    """PSS/E's default for a file that states none is 60 Hz; the import report says so too."""
    body = _imported(client, "psse", None, tmp_path)
    campus, notes = _solve_save_reopen_draft(
        client, body["project_id"], _auth_db[1], bound_ctx
    )
    assert campus["f_hz"] == 60
    assert "f_hz 60 assumed (the imported file states no frequency)" in notes


@pytest.mark.parametrize(
    "cfg, periods",
    [
        ({"solve_strategy": "rolling", "rolling_horizon": 2, "rolling_overlap": 0}, ()),
        ({"solve_strategy": "myopic", "multi_investment_periods": True}, (2030, 2040)),
    ],
    ids=["rolling", "myopic"],
)
def test_the_frequency_survives_a_rolling_and_a_myopic_solve(
    client, _auth_db, bound_ctx, set_cfg, tmp_path, cfg, periods
):
    body = _imported(client, "psse", 60, tmp_path)
    _open(client, body["project_id"])
    set_cfg(**cfg)
    campus, notes = _solve_save_reopen_draft(
        client,
        body["project_id"],
        _auth_db[1],
        bound_ctx,
        periods,
        cfg["solve_strategy"],
    )
    assert campus["f_hz"] == 60
    assert [s for s in notes if s.startswith("f_hz")] == []


@pytest.mark.parametrize(
    "stated, why",
    [
        (60, "the imported network states 60 Hz"),
        (None, "the imported file states none; 60 was assumed"),
    ],
)
def test_a_redraft_keeps_the_frequency_the_user_corrected(
    client, _auth_db, bound_ctx, tmp_path, stated, why
):
    """The draft is at 60, the user corrects the campus file to 50: the redraft keeps 50, and says so."""
    project_id = _imported(client, "psse", stated, tmp_path)["project_id"]
    campus, _ = _solve_save_reopen_draft(client, project_id, _auth_db[1], bound_ctx)
    assert campus["f_hz"] == 60
    base = f"/api/campus-electrical/{project_id}"
    spec = yaml.safe_load(client.get(base).json()["campus_yaml"])
    spec["campus"]["f_hz"] = 50
    r = client.put(f"{base}/campus", json={"yaml": yaml.safe_dump(spec)})
    assert r.status_code == 200, r.text
    r = client.post(f"{base}/draft", json={"overwrite": True})
    assert r.status_code == 200, r.text
    assert yaml.safe_load(r.json()["campus_yaml"])["campus"]["f_hz"] == 50
    assert f"f_hz 50 kept from the campus file ({why})" in r.json()["skipped"]


def _store_meta(_auth_db, project_id, meta, keep=False):
    """Write ``meta`` into the project's network file; drop its campus file unless ``keep``."""
    with _auth_db[1]() as db:
        project = db.get(Project, uuid.UUID(project_id))
        path = ce.project_registry.project_dir(project) / "network.nc"
        if not keep:
            (ce.campus_dir(project) / ce.CAMPUS_FILE).unlink()
    n = pypsa.Network(str(path))
    n._meta = meta
    n.export_to_netcdf(str(path))


@pytest.mark.parametrize(
    "meta",
    [
        {"f_hz_file": "sixty"},
        {"f_hz_file": [60]},
        {"f_hz_file": None},
        {"f_hz_file": 10**400},
    ],
    ids=lambda m: str(m)[:24],
)
def test_a_project_file_with_an_unreadable_frequency_still_drafts(
    client, _auth_db, bound_ctx, tmp_path, meta
):
    """An uploaded netCDF can hold anything in its ``meta``; draft and redraft name it."""
    project_id = _imported(client, "psse", 60, tmp_path)["project_id"]
    _solve_save_reopen_draft(client, project_id, _auth_db[1], bound_ctx)
    _store_meta(_auth_db, project_id, meta)
    base = f"/api/campus-electrical/{project_id}"
    for word in ("assumed", "kept from the campus file"):
        r = client.post(f"{base}/draft", json={"overwrite": True})
        assert r.status_code == 200, r.text
        (note,) = [s for s in r.json()["skipped"] if s.startswith("f_hz")]
        assert word in note and "cannot be read" in note
    _open(client, project_id)
    assert client.get("/api/projects/Imported/workbook").status_code == 200


@pytest.mark.parametrize("value", ["sixty", [60], None, {}], ids=str)
def test_a_project_file_with_an_unusable_f_hz_is_refused_in_words(
    client, _auth_db, bound_ctx, tmp_path, value
):
    project_id = _imported(client, "psse", 60, tmp_path)["project_id"]
    _solve_save_reopen_draft(client, project_id, _auth_db[1], bound_ctx)
    _store_meta(_auth_db, project_id, {"f_hz": value})
    base = f"/api/campus-electrical/{project_id}"
    r = client.post(f"{base}/draft", json={"overwrite": True})
    assert r.status_code == 422 and "must be 50 or 60" in r.json()["detail"]
    _open(client, project_id)
    assert client.get("/api/projects/Imported/workbook").status_code == 200


def test_a_redraft_keeps_the_campus_files_frequency_over_an_unusable_one(
    client, _auth_db, bound_ctx, tmp_path
):
    project_id = _imported(client, "psse", 60, tmp_path)["project_id"]
    _solve_save_reopen_draft(client, project_id, _auth_db[1], bound_ctx)
    _store_meta(_auth_db, project_id, {"f_hz": "60"}, keep=True)
    base = f"/api/campus-electrical/{project_id}"
    r = client.post(f"{base}/draft", json={"overwrite": True})
    assert r.status_code == 200, r.text
    (note,) = [s for s in r.json()["skipped"] if s.startswith("f_hz")]
    assert "f_hz 60 kept from the campus file" in note and "cannot be read" in note
