"""E6-18: the marks the sizing's floors read (smoothing battery, backup reserve) survive the Excel workbook."""

import pandas as pd
import pytest
from fastapi import HTTPException

from services import excel_workbook as X
from services.solver.envelope_floors import (
    STORE_COLUMNS,
    UNIT_COLUMNS,
    _flagged,
    smoothing_units,
)
from tests.test_dc21_workbook_technology import _data, _net

MARKS = [("StorageUnit", c) for c in UNIT_COLUMNS] + [
    ("Store", c) for c in STORE_COLUMNS
]


@pytest.mark.parametrize("cls, col", MARKS)
@pytest.mark.parametrize("on", [1.0, True])
def test_a_mark_survives_an_export_and_an_import(cls, col, on):
    n = _net(cls, rows=("row-a", "row-b"))
    n.static(cls)[col] = pd.Series({"row-a": on, "row-b": type(on)(0)})
    back = X.prepare(_data(n), "x.xlsx", new_project=True).network
    assert _flagged(back.static(cls), col) == ["row-a"]


def test_the_data_centre_template_keeps_its_smoothing_battery():
    from project_templates.eh_templates import build_eh_datacenter

    n = build_eh_datacenter()
    back = X.prepare(_data(n), "x.xlsx", new_project=True).network
    assert smoothing_units(back) == smoothing_units(n) == ["bess_smoothing_new"]


@pytest.mark.parametrize("cls, col", MARKS)
def test_a_mark_that_is_no_number_is_refused_and_a_blank_is_not(cls, col):
    n = _net(cls)
    n.static(cls)[col] = "yes"
    with pytest.raises(HTTPException) as exc:
        X.prepare(_data(n), "x.xlsx", new_project=True)
    assert exc.value.status_code == 422
    assert exc.value.detail["message"].endswith(
        f"· {col}: “row-a”: “yes” is not a mark. Enter 1 for yes, or 0 or nothing for no. Nothing was imported."
    )
    n.static(cls)[col] = float("nan")
    X.prepare(_data(n), "x.xlsx", new_project=True)


def test_a_workbook_without_marks_gets_none():
    n = _net("StorageUnit")
    back = X.prepare(_data(n), "x.xlsx", new_project=True).network
    assert "smoothing_tier" not in back.storage_units


def test_an_import_into_the_open_network_says_that_it_is_unchanged():
    n = _net("StorageUnit", rows=("row-a", "row-b"))
    n.storage_units["smoothing_tier"] = pd.Series(
        {"row-a": None, "row-b": "x"}, dtype=object
    )
    with pytest.raises(HTTPException) as exc:
        X.refuse_bad_storage_marks(n, " The open network is unchanged.")
    said = exc.value.detail["message"]
    assert "“row-b”: “x” is not a mark" in said
    assert said.endswith("or 0 or nothing for no. The open network is unchanged.")
