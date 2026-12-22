"""A network file exported after an edit says that its results are the earlier run's
(microgrid walkthrough issue 14)."""

from __future__ import annotations

import io
import zipfile

import openpyxl
import pypsa

from services.dispatch_status import EDIT_KEPT_KEY, EDIT_KEPT_TEXT
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import site  # noqa: F401


def _edit(client, cost):
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["g"],
            "updates": {"marginal_cost": cost},
        },
    )
    assert r.status_code == 200, r.text


def _exports(client, tmp_path) -> dict[str, bool]:
    """Whether each format's file holds the sentence."""
    csv = client.get("/api/io/export/csv")
    excel = client.get("/api/io/export/excel")
    netcdf = client.get("/api/io/export/netcdf")
    assert {r.status_code for r in (csv, excel, netcdf)} == {200}
    files = zipfile.ZipFile(io.BytesIO(csv.content))
    book = openpyxl.load_workbook(io.BytesIO(excel.content))
    cells = [
        c for ws in book for row in ws.iter_rows(values_only=True) for c in row if c
    ]
    path = tmp_path / "network.nc"
    path.write_bytes(netcdf.content)
    return {
        "csv": any(EDIT_KEPT_TEXT in files.read(f).decode() for f in files.namelist()),
        "excel": any(EDIT_KEPT_TEXT in str(c) for c in cells),
        "netcdf": pypsa.Network(path).meta.get(EDIT_KEPT_KEY) == EDIT_KEPT_TEXT,
    }


def test_every_format_says_it_while_the_run_is_out_of_date(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
):
    _solved_site(client, site, "exports_out_of_date")
    cost = float(session_ctx(client).network.generators.at["g", "marginal_cost"])
    assert not any(_exports(client, tmp_path).values())
    _edit(client, cost + 900.0)
    assert all(_exports(client, tmp_path).values())
    _edit(client, cost)  # undone: the results match the inputs again
    assert not any(_exports(client, tmp_path).values())
