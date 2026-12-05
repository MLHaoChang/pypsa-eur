"""The data-request workbook routes (DC chain 41)."""

from __future__ import annotations

import io
import json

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
