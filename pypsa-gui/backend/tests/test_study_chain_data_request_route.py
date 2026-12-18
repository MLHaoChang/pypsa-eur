"""The data-request workbook routes (DC chain 41)."""

from __future__ import annotations

import io
import json
from zipfile import BadZipFile

from openpyxl import load_workbook

from tests import test_viewer_role_gate as gate

baseline, helpers_state, world, as_user = (
    gate.baseline,
    gate.helpers_state,
    gate.world,
    gate.as_user,
)

LEDGER = [
    {
        "item": "gen_size",
        "label": "Unit size",
        "value": 10.0,
        "unit": "MW",
        "source": "assumed",
        "component": "Generator",
        "entity": "gas",
        "field": "p_nom",
    }
]
KEY = "field:Generator/gas/p_nom"


def _url(name):
    return f"/api/projects/{name}/study-chain/data-request"


def _project(api_project, project_storage_dir, name):
    n = api_project(name)
    d = project_storage_dir(n)
    (d / "eh_template.json").write_text(
        json.dumps({"template": "eh_datacenter", "ledger": LEDGER})
    )
    return n, d


def _filled(data: bytes, value) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Generation"]
    ws["G5"], ws["H5"], ws["I5"] = value, "client-supplied", "confirmed"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_download_then_upload_replaces_the_assumed_row(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "req_round")
    got = client.get(_url(name))
    assert got.status_code == 200 and "spreadsheetml" in got.headers["content-type"]
    up = client.post(_url(name), files={"file": ("a.xlsx", _filled(got.content, 12.5))})
    assert up.status_code == 200 and up.json() == {"applied": 1, "problems": []}
    row = json.loads((d / "eh_template.json").read_text())["ledger"][0]
    assert row["value"] == 12.5 and row["source"] == "client-supplied"
    rows = client.get(f"/api/projects/{name}/study-chain/assumptions").json()["rows"]
    mine = [r for r in rows if r["key"] == f"ledger:{KEY}"]
    assert (
        mine[0]["provenance"] == "client-supplied" and mine[0]["status"] == "confirmed"
    )


def test_an_out_of_range_cell_is_reported_and_not_stored(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "req_range")
    data = client.get(_url(name)).content
    body = client.post(_url(name), files={"file": ("a.xlsx", _filled(data, -4))}).json()
    assert body["applied"] == 0
    assert body["problems"][0]["cell"] == "Generation!G5"
    assert body["problems"][0]["allowed"] == [0.0, 100000.0]
    assert (
        json.loads((d / "eh_template.json").read_text())["ledger"][0]["value"] == 10.0
    )


def test_a_file_that_is_not_a_workbook_is_a_422(
    client, api_project, project_storage_dir
):
    name, _ = _project(api_project, project_storage_dir, "req_junk")
    r = client.post(_url(name), files={"file": ("a.xlsx", b"not a zip")})
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "data_request_unreadable"


def test_a_project_without_a_template_is_a_409(client, api_project):
    name = api_project("req_plain")
    data = client.get(_url(name))
    assert data.status_code == 200
    r = client.post(_url(name), files={"file": ("a.xlsx", data.content)})
    assert r.status_code == 409


def test_a_viewer_downloads_but_cannot_upload(world, as_user):
    url = _url(world["project"])
    viewer = as_user(world["viewer"])
    assert viewer.get(url).status_code == 200
    r = viewer.post(url, files={"file": ("a.xlsx", b"x")})
    assert r.status_code in (403, 404)


def _stored(d):
    return (d / "eh_template.json").read_text()


def test_an_oversized_upload_is_a_413_and_writes_nothing(
    client, api_project, project_storage_dir, monkeypatch
):
    from routers import study_chain as route

    name, d = _project(api_project, project_storage_dir, "req_big")
    monkeypatch.setattr(route, "_MAX_REQUEST_BYTES", 1024)
    before = _stored(d)
    r = client.post(_url(name), files={"file": ("a.xlsx", b"x" * 4096)})
    assert r.status_code == 413
    assert _stored(d) == before


def test_good_and_bad_rows_in_one_file_apply_only_the_good(
    client, api_project, project_storage_dir
):
    ledger = LEDGER + [
        {
            "item": "eff",
            "label": "Round trip",
            "value": 90.0,
            "unit": "%",
            "source": "assumed",
            "component": "StorageUnit",
            "entity": "bess",
            "field": "efficiency",
        }
    ]
    name = api_project("req_mixed")
    d = project_storage_dir(name)
    (d / "eh_template.json").write_text(json.dumps({"template": "t", "ledger": ledger}))
    data = client.get(_url(name)).content
    wb = load_workbook(io.BytesIO(data))
    g, b = wb["Generation"], wb["BESS and PCS"]
    g["G5"], g["H5"] = 12, "datasheet"
    b["G5"], b["H5"] = 250, "datasheet"  # a percentage cannot be 250
    buf = io.BytesIO()
    wb.save(buf)
    body = client.post(_url(name), files={"file": ("a.xlsx", buf.getvalue())}).json()
    assert body["applied"] == 1 and [p["cell"] for p in body["problems"]] == [
        "BESS and PCS!G5"
    ]
    rows = json.loads(_stored(d))["ledger"]
    assert (rows[0]["value"], rows[0]["source"]) == (12.0, "datasheet")
    assert (rows[1]["value"], rows[1]["source"]) == (90.0, "assumed")


def test_a_build_without_gridspine_stays_a_503_not_a_422(
    client, api_project, project_storage_dir, monkeypatch
):
    from fastapi import HTTPException
    from services import excel_workbook

    name, _ = _project(api_project, project_storage_dir, "req_503")
    data = client.get(_url(name)).content

    def unavailable():
        raise HTTPException(503, {"error_kind": "excel_workbook_unavailable"})

    monkeypatch.setattr(excel_workbook, "_gs", unavailable)
    assert client.post(_url(name), files={"file": ("a.xlsx", data)}).status_code == 503


def test_a_busy_marker_lock_is_a_409_and_writes_nothing(
    client, api_project, project_storage_dir, monkeypatch
):
    from services import template_marker

    name, d = _project(api_project, project_storage_dir, "req_busy")
    data = client.get(_url(name)).content
    before = _stored(d)

    def busy(*a, **k):
        raise TimeoutError("template marker busy")

    monkeypatch.setattr(template_marker, "write_lock", busy)
    r = client.post(_url(name), files={"file": ("a.xlsx", _filled(data, 12.5))})
    assert r.status_code == 409 and _stored(d) == before


def test_another_editors_lock_is_a_409_and_the_ledger_is_unchanged(world, as_user):
    path = world["path"]
    (path / "eh_template.json").write_text(
        json.dumps({"template": "eh_datacenter", "ledger": LEDGER})
    )
    before = _stored(path)
    url = _url(world["project"])
    editor = as_user(world["editor"])
    assert editor.post(f"/api/projects/{world['project']}/lock").status_code == 200
    other = gate._member(world["session_local"], gate._org_of(world))
    gate._grant(
        world["session_local"], world["project"], other, "editor", by=world["editor"]
    )
    client = as_user(other)
    data = client.get(url).content
    r = client.post(url, files={"file": ("a.xlsx", _filled(data, 12.5))})
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_locked"
    assert _stored(path) == before


def test_a_harness_run_refuses_the_upload_and_the_ledger_is_unchanged(
    client, api_project, project_storage_dir, monkeypatch
):
    from services import harness_locks

    name, d = _project(api_project, project_storage_dir, "req_harness")
    data = client.get(_url(name)).content
    before = _stored(d)
    monkeypatch.setattr(harness_locks, "refuses", lambda uuid: True)
    r = client.post(_url(name), files={"file": ("a.xlsx", _filled(data, 12.5))})
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_locked"
    assert _stored(d) == before


def _zip(files: dict[str, str]) -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def test_each_kind_of_unreadable_file_is_a_422_and_logged(
    client, api_project, project_storage_dir, caplog
):
    name, d = _project(api_project, project_storage_dir, "req_unreadable")
    before = _stored(d)
    cases = {
        "not a zip": b"not a zip",  # BadZipFile
        "plain zip": _zip({"a.txt": "x"}),  # KeyError
        "bad content types": _zip({"[Content_Types].xml": "<Types"}),  # SyntaxError
        "wrong extension": b"",  # empty file
    }
    for label, blob in cases.items():
        caplog.clear()
        with caplog.at_level("INFO", logger="routers.study_chain"):
            r = client.post(_url(name), files={"file": ("a.xlsx", blob)})
        assert r.status_code == 422, label
        assert r.json()["detail"]["error_kind"] == "data_request_unreadable", label
        assert any(rec.exc_info for rec in caplog.records), label
    assert _stored(d) == before


def test_each_parse_time_exception_class_reads_as_a_bad_workbook(
    client, api_project, project_storage_dir, monkeypatch
):
    """Every class in _PARSE_ERRORS is a 422, so dropping one from the tuple fails here."""
    from openpyxl.utils.exceptions import InvalidFileException
    from services.study_chain import data_request

    name, d = _project(api_project, project_storage_dir, "req_classes")
    before = _stored(d)
    for exc in (
        BadZipFile("x"),
        InvalidFileException("x"),
        ValueError("x"),
        KeyError("x"),
        SyntaxError("x"),
    ):

        def boom(*a, _exc=exc, **k):
            raise _exc

        monkeypatch.setattr(data_request, "_read_answers", boom)
        r = client.post(_url(name), files={"file": ("a.xlsx", b"x")})
        assert r.status_code == 422, type(exc).__name__
        assert r.json()["detail"]["error_kind"] == "data_request_unreadable"
    assert _stored(d) == before


def test_a_write_side_error_is_not_reported_as_a_bad_workbook(
    client, api_project, project_storage_dir, monkeypatch
):
    from services.study_chain import data_request

    name, _ = _project(api_project, project_storage_dir, "req_ours")
    data = client.get(_url(name)).content

    def boom(*a, **k):
        raise ValueError("ours")

    monkeypatch.setattr(data_request, "apply_answers", boom)

    from fastapi.testclient import TestClient

    quiet = TestClient(client.app, raise_server_exceptions=False)
    quiet.headers.update(client.headers)
    quiet.cookies.update(client.cookies)
    r = quiet.post(_url(name), files={"file": ("a.xlsx", _filled(data, 12.5))})
    assert r.status_code == 500
    assert r.status_code != 422


def test_the_download_of_an_unreadable_ledger_is_a_409(
    client, api_project, project_storage_dir
):
    name, d = _project(api_project, project_storage_dir, "req_dl409")
    (d / "eh_template.json").write_text("{not json")
    r = client.get(_url(name))
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "study_chain_ledger_unreadable"
