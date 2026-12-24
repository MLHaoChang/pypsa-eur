"""Every field of a transformer comes back from each way out of the app, or the way in names what it leaves out."""

from __future__ import annotations

import io

import numpy as np
import openpyxl
import pandas as pd
import pypsa
import pytest

from gridspine.ingest import excel_layout as L
from services import excel_workbook
from services.pypsa_service import PyPSAService

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A value for every input of a transformer, none of them PyPSA's own default.
VALUES = {
    "bus0": "HV",
    "bus1": "LV",
    "model": "pi",
    "x": 0.12,
    "r": 0.01,
    "g": 0.002,
    "b": -0.03,
    "s_nom": 40.0,
    "s_nom_mod": 5.0,
    "s_nom_extendable": True,
    "s_nom_min": 10.0,
    "s_nom_max": 90.0,
    "s_nom_set": 50.0,
    "s_max_pu": 0.9,
    "capital_cost": 1000.0,
    "overnight_cost": 12000.0,
    "discount_rate": 0.06,
    "fom_cost": 30.0,
    "num_parallel": 2.0,
    "tap_ratio": 1.05,
    "tap_side": 1,
    "tap_position": 2,
    "phase_shift": 30.0,
    "active": False,
    "build_year": 2031,
    "lifetime": 35.0,
    "v_ang_min": -20.0,
    "v_ang_max": 20.0,
}
#: The app's own column on a transformer from a grid file.
OWN = ["s_nom_source"]
TYPE = "40 MVA 110/20 kV"


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["HV", "LV"], v_nom=[110.0, 20.0])
    n.add("Generator", "grid", bus="HV", p_nom=60.0)
    n.add("Load", "site", bus="LV", p_set=5.0)
    n.add("Transformer", "full", **VALUES)
    n.add("Transformer", "typed", bus0="HV", bus1="LV", type=TYPE)
    # PyPSA's own circuit, beside one that is not: a field lost on one row only shows too.
    n.add(
        "Transformer",
        "plain",
        bus0="HV",
        bus1="LV",
        x=0.1,
        s_nom=25.0,
        s_max_pu=[0.5, 0.8],
    )
    n.transformers["s_nom_source"] = ["assumed", "", "file"]
    return n


def _inputs(n) -> list[str]:
    d = n.components.transformers.defaults
    status = d["status"].astype(str).str.strip()
    return [
        a for a in d.index[d["static"] & status.str.startswith("Input")] if a != "name"
    ]


def _table(n) -> pd.DataFrame:
    """The inputs and the app's own marks; no mark is a blank one."""
    return n.transformers.loc[["full", "typed", "plain"], [*_inputs(n), *OWN]].fillna(
        dict.fromkeys(OWN, "")
    )


def _upload(client, ctx, kind: str, name: str) -> pypsa.Network:
    out = client.get(f"/api/io/export/{kind}")
    assert out.status_code == 200, out.text
    back = client.post(
        f"/api/io/import/{kind}",
        files={"file": (name, out.content, out.headers["content-type"])},
    )
    assert back.status_code == 200, back.text
    assert not (back.json().get("report") or {}).get("unmapped")
    return ctx(client).network


def _workbook(client, ctx, n) -> pypsa.Network:
    """The project's input workbook, by the app's own writer and reader."""
    data = excel_workbook._write(
        n, {"solver_config.json": {"discount_rate": 0.08}}, template=False
    )
    prepared = excel_workbook.prepare(data, "n.xlsx", new_project=True)
    assert not prepared.report.unmapped, prepared.report.unmapped
    return prepared.network


def _undo(client, ctx, n) -> pypsa.Network:
    got = client.delete("/api/network/transformers/full")
    assert got.status_code in (200, 204), got.text
    assert client.post("/api/network/undo").status_code == 200
    return ctx(client).network


def _edit(client, ctx, n) -> pypsa.Network:
    """An edit of another field, sent as the edit form sends it."""
    for name in ("full", "typed", "plain"):
        got = client.put(
            f"/api/network/transformers/{name}",
            json={"name": name, "bus0": "HV", "bus1": "LV", "capital_cost": 7.0},
        )
        assert got.status_code == 200, got.text
    n = ctx(client).network
    assert (n.transformers["capital_cost"] == 7.0).all()
    n.transformers["capital_cost"] = [VALUES["capital_cost"], 0.0, 0.0]
    return n


def _saved(client, ctx, n) -> pypsa.Network:
    """A project as the app stores and opens it, which is also how a copy of it is made."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        PyPSAService.export_network_to_netcdf(n, Path(d) / "network.nc")
        return pypsa.Network(Path(d) / "network.nc")


WAYS = {
    "NetCDF": lambda client, ctx, n: _upload(client, ctx, "netcdf", "n.nc"),
    "CSV": lambda client, ctx, n: _upload(client, ctx, "csv", "n.zip"),
    "Excel": lambda client, ctx, n: _upload(client, ctx, "excel", "n.xlsx"),
    "input workbook": _workbook,
    "stored project": _saved,
    "copy": lambda client, ctx, n: n.copy(),
    "undo": _undo,
    "edit": _edit,
}


def test_the_case_sets_every_field():
    """A field that a new PyPSA adds has to be given a value here."""
    n = _network()
    assert set(_inputs(n)) == {*VALUES, "type"}
    defaults = n.components.transformers.defaults["default"]
    same = [a for a, v in VALUES.items() if a in defaults and v == defaults[a]]
    assert same == []


@pytest.mark.parametrize("way", WAYS)
def test_every_field_of_a_transformer_comes_back(
    client, install_network, session_ctx, way
):
    n = install_network(_network())
    before = _table(n).copy()
    limits = n.transformers_t.s_max_pu.copy()
    after = WAYS[way](client, session_ctx, n)
    pd.testing.assert_frame_equal(
        _table(after), before, check_dtype=False, check_names=False
    )
    np.testing.assert_allclose(
        after.transformers_t.s_max_pu["plain"].to_numpy(), limits["plain"].to_numpy()
    )


def _sheet(n, tab: str, name: str, edits: dict) -> excel_workbook.Prepared:
    """The project's input workbook with cells changed as a person would, read back."""
    data = excel_workbook._write(
        n, {"solver_config.json": {"discount_rate": 0.08}}, template=False
    )
    book = openpyxl.load_workbook(io.BytesIO(data))
    sheet = book[tab]
    keys = {c.value: c.column for c in sheet[L.ROW_KEY]}
    row = next(
        r
        for r in range(L.FIRST_DATA_ROW, sheet.max_row + 1)
        if sheet.cell(r, 1).value == name
    )
    for key, value in edits.items():
        sheet.cell(row, keys[key]).value = value
    out = io.BytesIO()
    book.save(out)
    return excel_workbook.prepare(out.getvalue(), "n.xlsx", new_project=True)


def test_a_rating_typed_into_the_workbook_is_a_stated_one():
    got = _sheet(_network(), "Transformers", "full", {"s_nom": 60.0})
    assert got.network.transformers.at["full", "s_nom"] == 60
    assert got.network.transformers.at["full", "s_nom_source"] == "file"
    assert [w for w in got.report.warnings if "the app had assumed: full. " in w]


def test_another_cell_leaves_the_rating_assumed():
    got = _sheet(_network(), "Transformers", "full", {"capital_cost": 7.0})
    assert got.network.transformers.at["full", "s_nom_source"] == "assumed"
    assert not [w for w in got.report.warnings if "the app had assumed" in w]


def test_writing_the_workbook_leaves_the_network_as_it_is():
    n = _network()
    excel_workbook._write(n, {}, template=False)
    assert n.transformers["s_nom_source"].tolist() == ["assumed", "", "file"]


def test_the_marks_of_lines_and_generators_come_back_too():
    n = _network()
    n.add("Line", ["l1", "l2"], bus0="HV", bus1="HV", x=1.0, s_nom=[250.5, 80.0])
    n.lines["s_nom_source"] = ["assumed", "file"]
    n.generators["p_nom_source"] = "assumed"
    got = _sheet(n, "Lines", "l1", {})
    assert got.network.lines["s_nom_source"].tolist() == ["assumed", "file"]
    assert got.network.generators["p_nom_source"].tolist() == ["assumed"]
    got = _sheet(n, "Lines", "l1", {"s_nom": 90.0})
    assert got.network.lines["s_nom_source"].tolist() == ["file", "file"]
    # A line's impedance is in ohms: nothing to check.
    assert not [w for w in got.report.warnings if "the app had assumed" in w]


@pytest.mark.parametrize("rating", [400 / 3, 0.1 + 0.2, 123456789.12345679, 250.0])
def test_a_rating_that_nobody_touched_stays_assumed_with_all_its_digits(rating):
    """A sheet keeps fewer digits than Python does."""
    n = _network()
    n.transformers.loc["full", "s_nom"] = rating
    got = _sheet(n, "Transformers", "full", {})
    assert got.network.transformers.at["full", "s_nom"] == pytest.approx(rating, 1e-12)
    assert got.network.transformers.at["full", "s_nom_source"] == "assumed"
    assert not [w for w in got.report.warnings if "the app had assumed" in w]


@pytest.mark.parametrize("cell", [None, 0, 250.001])
def test_a_cleared_or_slightly_changed_rating_is_no_longer_the_assumed_one(cell):
    n = _network()
    n.transformers.loc["full", "s_nom"] = 250.0
    got = _sheet(n, "Transformers", "full", {"s_nom": cell})
    assert got.network.transformers.at["full", "s_nom_source"] == "file"
    assert [w for w in got.report.warnings if "changes a rating that the app" in w]


@pytest.mark.parametrize("mark", ["assumed", "assumed by me", "assumed "])
def test_a_mark_without_its_number_never_fails_the_import(mark):
    n = _network()
    got = _sheet(n, "Transformers", "full", {"s_nom_source": mark})
    want = "assumed" if mark == "assumed" else "file"
    assert got.network.transformers.at["full", "s_nom_source"] == want
