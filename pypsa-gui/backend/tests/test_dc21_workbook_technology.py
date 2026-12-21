"""DC 21 M1: the Excel input workbook carries `eh_technology` for every class a mix holds, and an import
refuses a value the single edit refuses (GK B)."""

from __future__ import annotations

import io

import numpy as np
import openpyxl
import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import excel_workbook as X
from services.study_chain import mix as M
from tests.test_excel_workbook_routes import _import, _network, _preview, store  # noqa: F401
from tests.test_lc06_d22_undo_checkpoints import fingerprint

CLASSES = [c for c, *_ in M._FRAMES]
VALID = {
    "Generator": "ccgt",
    "Link": "scgt",
    "StorageUnit": "battery",
    "Store": "battery",
}


def _sheet(cls: str) -> str:
    return X._gs()[0].SHEET_OF[cls]


def _net(cls: str, rows=("row-a",)) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b1")
    n.add("Bus", "b2")
    for name in rows:
        ends = {"bus0": "b1", "bus1": "b2"} if cls == "Link" else {"bus": "b1"}
        n.add(cls, name, **ends)
    return n


def _data(n) -> bytes:
    return X._write(n, None, template=False)


def _refusal(data: bytes) -> str:
    with pytest.raises(HTTPException) as exc:
        X.prepare(data, "x.xlsx", new_project=True)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "invalid_edit_value"
    return exc.value.detail["message"]


def _expected_message(cls: str, name: str, value: str) -> str:
    return (
        f"{_sheet(cls)} · {M.TECHNOLOGY}: “{name}”: "
        f"{M.technology_problem(value)}. Nothing was imported."
    )


def _set_cell(data: bytes, cls: str, value) -> bytes:
    """The workbook with the class's first row's eh_technology cell holding `value`."""
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb[_sheet(cls)]
    header = next(c for row in ws.iter_rows() for c in row if c.value == M.TECHNOLOGY)
    row = next(
        c.row
        for row in ws.iter_rows(min_row=header.row + 1)
        for c in row
        if c.value == "row-a"
    )
    ws.cell(row=row, column=header.column).value = value
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _technology(n, cls: str) -> dict:
    frame = n.static(cls)
    if M.TECHNOLOGY not in frame.columns:
        return {name: "" for name in frame.index}
    return {k: "" if pd.isna(v) else v for k, v in frame[M.TECHNOLOGY].items()}


@pytest.mark.parametrize("value", ["nuclear-fusion", "ccgt "])
@pytest.mark.parametrize("cls", CLASSES)
def test_a_bad_technology_is_refused_on_every_mix_class(cls, value):
    n = _net(cls)
    n.static(cls)[M.TECHNOLOGY] = value
    assert _refusal(_data(n)) == _expected_message(cls, "row-a", value)


@pytest.mark.parametrize("cls", CLASSES)
def test_the_routes_refuse_a_bad_technology_and_change_nothing(
    cls,
    client,
    install_network,
    session_ctx,
    store,  # noqa: F811
):
    install_network(_network(stale=False))
    before, fp = store(), fingerprint(session_ctx(client).network)
    n = _net(cls)
    n.static(cls)[M.TECHNOLOGY] = "nuclear-fusion"
    data = X._write(n, {"solver_config.json": {"discount_rate": 0.08}}, template=False)
    for r in (_preview(client, data), _import(client, data, name="Bad Technology")):
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "error_kind": "invalid_edit_value",
            "message": _expected_message(cls, "row-a", "nuclear-fusion"),
        }
    assert store() == before
    assert fingerprint(session_ctx(client).network) == fp


@pytest.mark.parametrize("shape", ["set", "blank", "nan", "absent"])
@pytest.mark.parametrize("cls", CLASSES)
def test_a_round_trip_keeps_rows_and_technology(cls, shape):
    n = _net(cls, rows=("row-a", "row-b"))
    if shape != "absent":
        first = {"set": VALID[cls], "blank": "", "nan": np.nan}[shape]
        n.static(cls)[M.TECHNOLOGY] = pd.Series(
            [first, ""], index=n.static(cls).index, dtype=object
        )
    else:
        assert M.TECHNOLOGY not in n.static(cls).columns
    back = X.prepare(_data(n), "x.xlsx", new_project=True).network
    assert list(back.static(cls).index) == list(n.static(cls).index)
    assert _technology(back, cls) == _technology(n, cls)


def test_a_network_without_the_column_reads_back_with_no_technology():
    n = _network(stale=False)
    back = X.prepare(_data(n), "x.xlsx", new_project=True).network
    for cls in CLASSES:
        assert list(back.static(cls).index) == list(n.static(cls).index), cls
        assert set(_technology(back, cls).values()) <= {""}, cls


@pytest.mark.parametrize("cell", [None, float("nan")], ids=["empty", "nan"])
@pytest.mark.parametrize("cls", CLASSES)
def test_an_empty_cell_reads_as_blank(cls, cell):
    n = _net(cls, rows=("row-a", "row-b"))
    n.static(cls)[M.TECHNOLOGY] = VALID[cls]
    back = X.prepare(_set_cell(_data(n), cls, cell), "x.xlsx", new_project=True).network
    # row-b keeps its value, so the column is there and row-a's cell is read into it.
    assert back.static(cls)[M.TECHNOLOGY].to_dict() == {
        "row-a": "",
        "row-b": VALID[cls],
    }


@pytest.mark.parametrize("cell", [5, "CCGT"], ids=["number", "wrong-case"])
@pytest.mark.parametrize("cls", CLASSES)
def test_a_number_or_wrong_case_cell_is_refused(cls, cell):
    n = _net(cls)
    n.static(cls)[M.TECHNOLOGY] = VALID[cls]
    message = _refusal(_set_cell(_data(n), cls, cell))
    assert message.startswith(
        f"{_sheet(cls)} · {M.TECHNOLOGY}: “row-a”: technology '{cell}"
    )
    assert "is not one the mix knows" in message


def test_the_blank_template_has_no_technology_header():
    wb = openpyxl.load_workbook(io.BytesIO(X.template_bytes()))
    for cls in CLASSES:
        values = {c.value for row in wb[_sheet(cls)].iter_rows() for c in row}
        assert M.TECHNOLOGY not in values, cls
