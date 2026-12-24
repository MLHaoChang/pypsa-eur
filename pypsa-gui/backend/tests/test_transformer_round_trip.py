"""Every field of a transformer comes back from each way out of the app, or the way in names what it leaves out."""

from __future__ import annotations

import io

import numpy as np
import openpyxl
import pandas as pd
import pypsa
import pytest

from gridspine.ingest import excel_layout as L
from services import assumed_rating, excel_workbook
from services.pypsa_service import PyPSAService
from tests.test_excel_workbook_routes import _import, _preview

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


def _changed(n, tab: str, name: str, edits: dict) -> bytes:
    """The project's input workbook with cells changed as a person would."""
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
    return out.getvalue()


def _sheet(n, tab: str, name: str, edits: dict) -> excel_workbook.Prepared:
    """The changed workbook, read back."""
    data = _changed(n, tab, name, edits)
    return excel_workbook.prepare(data, "n.xlsx", new_project=True)


def test_a_rating_typed_into_the_workbook_is_a_stated_one():
    got = _sheet(_network(), "Transformers", "full", {"s_nom": 60.0})
    assert got.network.transformers.at["full", "s_nom"] == 60
    assert got.network.transformers.at["full", "s_nom_source"] == "file"
    assert (
        "The sheet gives a rating for transformer “full”, where the app had assumed one. Its x, r, g and b are per "
        "unit of the rating. Check that they fit the new rating."
    ) in got.report.warnings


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
    assert [w for w in got.report.warnings if "the app had assumed" in w]


@pytest.mark.parametrize("mark", ["assumed", " assumed ", "assumed by me"])
def test_a_mark_without_its_number_reads_as_stated(mark):
    """As the plain Excel export wrote it before: nothing says whether the rating was typed over."""
    n = _network()
    got = _sheet(n, "Transformers", "full", {"s_nom_source": mark})
    assert got.network.transformers.at["full", "s_nom_source"] == "file"
    said = [
        w
        for w in got.report.warnings
        if w
        == "The sheet marks the rating of transformer “full” as assumed, but does not say which number was assumed. "
        "It now counts as a stated rating, so check it."
    ]
    assert len(said) == (mark.strip() == "assumed")


@pytest.mark.parametrize("typed, want", [(None, "assumed"), (60.0, "file")])
@pytest.mark.parametrize("tab, name", [("transformers", "full"), ("lines", "l1")])
def test_a_rating_typed_into_the_plain_excel_export_is_a_stated_one(
    client, install_network, session_ctx, tab, name, typed, want
):
    n = install_network(_marked())
    out = client.get("/api/io/export/excel")
    assert out.status_code == 200, out.text
    assert getattr(n, tab).at[name, "s_nom_source"] == "assumed"
    book = openpyxl.load_workbook(io.BytesIO(out.content))
    sheet = book[tab]
    head = [c.value for c in sheet[1]]
    row = next(r for r in sheet.iter_rows(min_row=2) if r[0].value == name)
    if typed:
        row[head.index("s_nom")].value = typed
    data = io.BytesIO()
    book.save(data)
    back = client.post(
        "/api/io/import/excel", files={"file": ("n.xlsx", data.getvalue(), XLSX)}
    )
    assert back.status_code == 200, back.text
    now = getattr(session_ctx(client).network, tab).loc[name]
    assert now["s_nom_source"] == want
    said = [w for w in back.json()["report"]["warnings"] if "the app had assumed" in w]
    assert len(said) == (typed is not None and tab == "transformers")


def _marked() -> pypsa.Network:
    n = _network()
    n.add("Line", ["l1", "l2"], bus0="HV", bus1="HV", x=1.0, s_nom=[250.5, 80.0])
    n.lines["s_nom_source"] = ["assumed", "file"]
    n.add("Generator", "second", bus="LV", p_nom=5.0)
    n.generators["p_nom_source"] = ["assumed", "file"]
    return n


@pytest.mark.parametrize("cell", [5, 2.5, True])
@pytest.mark.parametrize(
    "tab, name, column, attr",
    [
        ("Transformers", "full", "s_nom_source", "transformers"),
        ("Lines", "l1", "s_nom_source", "lines"),
        ("Generators", "grid", "p_nom_source", "generators"),
    ],
)
def test_a_mark_that_is_no_text_is_read_as_a_stated_rating(
    client, session_ctx, tab, name, column, attr, cell
):
    """Through both routes: the project's file holds one kind of value in a column."""
    data = _changed(_marked(), tab, name, {column: cell})
    seen = _preview(client, data)
    assert seen.status_code == 200, seen.text
    made = _import(client, data)
    assert made.status_code in (200, 201), made.text
    got = excel_workbook.prepare(data, "n.xlsx", new_project=True).network
    marks = getattr(got, attr)[column]
    assert all(isinstance(v, str) for v in marks) and marks[name] != "assumed"


def test_the_blank_template_does_not_offer_the_mark():
    book = openpyxl.load_workbook(io.BytesIO(excel_workbook.template_bytes()))
    for tab in ("Transformers", "Lines", "Generators"):
        keys = [c.value for c in book[tab][L.ROW_KEY]]
        assert "name" in keys
        assert not {"s_nom_source", "p_nom_source"} & set(keys)


@pytest.mark.parametrize("cell, want", [("T", "t"), (" PI ", "pi"), (None, "t")])
def test_the_circuit_in_a_sheet_is_read_as_meant(cell, want):
    got = _sheet(_network(), "Transformers", "full", {"model": cell})
    assert got.network.transformers.at["full", "model"] == want


@pytest.mark.parametrize("cell", ["zz", "pi-model", 5])
def test_another_circuit_in_a_sheet_is_refused_by_name(client, cell):
    data = _changed(_network(), "Transformers", "full", {"model": cell})
    for got in (_preview(client, data), _import(client, data)):
        assert got.status_code == 422, got.text
        message = got.json()["detail"]["message"]
        assert "Transformers · model: “full”: " in message
        assert "must be “t” or “pi”; got “" in message
        assert message.endswith("Nothing was imported.")


@pytest.mark.parametrize("cell", ["zz", "T", ""])
def test_another_circuit_is_refused_in_an_edit_and_a_bulk_edit(
    client, install_network, session_ctx, cell
):
    """PyPSA calculates every text but "t" as a pi circuit."""
    install_network(_network())
    row = {"name": "full", "bus0": "HV", "bus1": "LV"}
    url = "/api/network/transformers/full"
    got = client.put(url, json={**row, "model": cell})
    assert got.status_code == 422, got.text
    assert "must be “t” or “pi”" in got.text
    body = {"component_class": "Transformer"}
    for part in (
        {"names": ["full", "plain"], "updates": {"model": cell}},
        {"rows": [{"name": "plain", "updates": {"model": cell}}]},
    ):
        got = client.patch("/api/network/_bulk", json={**body, **part})
        assert got.status_code == 422, got.text
        assert "must be “t” or “pi”" in got.text
    assert client.put(url, json={**row, "model": "t"}).status_code == 200
    n = session_ctx(client).network
    assert n.transformers["model"].tolist() == ["t", "t", "t"]


@pytest.mark.parametrize(
    "count, said",
    [
        (2, "“t0” and “t1”"),
        (5, "“t0”, “t1”, “t2”, “t3” and “t4”"),
        (7, "“t0”, “t1”, “t2”, “t3”, “t4” and 2 more"),
    ],
)
def test_the_question_about_impedances_names_five(count, said):
    n = _network()
    names = [f"t{i}" for i in range(count)]
    n.add("Transformer", names, bus0="HV", bus1="LV", x=0.1, s_nom=60.0)
    n.transformers["s_nom_source"] = "file"
    n.transformers.loc[names, "s_nom_source"] = "assumed 50.0"
    (said_now,) = assumed_rating.keep_unchanged(n)
    assert said_now == (
        f"The sheet gives ratings for transformers {said}, where the app had assumed them. Their x, r, g and b are "
        "per unit of the rating. Check that they fit the new ratings."
    )


def test_a_typed_rating_is_a_stated_one_where_every_rating_was_assumed():
    n = _network()
    n.transformers["s_nom_source"] = "assumed"
    got = _sheet(n, "Transformers", "full", {"s_nom": 60.0})
    marks = got.network.transformers["s_nom_source"].tolist()
    assert marks == ["file", "assumed", "assumed"]


def test_a_transformer_with_a_type_has_no_impedance_to_check():
    n = _network()
    n.transformers["s_nom_source"] = ["", "assumed 50.0", ""]
    assert assumed_rating.keep_unchanged(n) == []
    assert n.transformers.at["typed", "s_nom_source"] == "file"


@pytest.mark.parametrize("kind, refused", [("", True), ("40 MVA 110/20", False)])
def test_a_rating_that_a_type_gives_may_be_left_out(kind, refused):
    """A type brings its own impedance, so there is none to lose."""
    row = {"type": kind, "s_nom_source": "assumed"}
    said = assumed_rating.no_rating_problem("Transformer", "s_nom", 0, row)
    assert (said is not None) == refused


def test_marks_without_a_number_are_named_with_their_kind():
    n = _marked()
    (said,) = assumed_rating.keep_unchanged(n)
    assert said == (
        "The sheet marks the ratings of line “l1”, transformer “full” and generator “grid” as assumed, but does not "
        "say which number was assumed. They now count as stated ratings, so check them."
    )


@pytest.mark.parametrize("value", [0, -1, None])
def test_an_assumed_rating_is_not_cleared(value):
    row = {"type": "", "s_nom_source": "assumed"}
    assert assumed_rating.no_rating_problem("Transformer", "s_nom", value, row) == (
        "The rating must be above 0, because the transformer's impedance is per unit of it. Enter the real rating, "
        "or keep the assumed one."
    )


def test_a_circuit_refused_on_the_open_network_says_it_is_unchanged():
    n = _network()
    n.transformers.loc["full", "model"] = "zz"
    with pytest.raises(Exception, match="got “zz”. The open network is unchanged."):
        excel_workbook.refuse_bad_circuit(n, " The open network is unchanged.")
