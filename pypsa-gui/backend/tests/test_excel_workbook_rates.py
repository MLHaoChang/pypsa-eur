"""REAL-RATE-1, the Excel input workbook: it carries the inflation and what the investments are annualised at, so a
project exported and imported again is sized at the same rate (GK GridSpine's five conditions, 22 December)."""

from __future__ import annotations

import io
import json

import openpyxl
import pytest

from services import excel_workbook as X
from services.solver_service import SolverConfig
from tests.test_excel_workbook_routes import _import, _network, _saved, store  # noqa: F401
from tests.test_real_rate import REAL, crf

HORIZON = "Horizon and finance"
NOTE = "The workbook states no inflation rate; 0 % is assumed."
UNREAD = "The workbook's inflation rate could not be read; 0 % is assumed."
PARTS = {
    "inv_power_overnight": 100.0,
    "inv_power_lifetime": 10.0,
    "inv_energy_overnight": 50.0,
    "inv_energy_lifetime": 25.0,
}


def book(**solver) -> bytes:
    base = {
        "discount_rate": 0.07,
        "multi_investment_periods": False,
        "investment_periods": [],
    }
    return X._write(
        _network(), {"solver_config.json": {**base, **solver}}, template=False
    )


def edit(data: bytes, fn) -> bytes:
    """The workbook with `fn(sheet, {key: row})` applied to its settings rows."""
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = next(
        w
        for w in wb
        if any(w.cell(r, 4).value == "discount_rate" for r in range(1, 12))
    )
    fn(ws, {ws.cell(r, 4).value: r for r in range(2, 12)})
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def drop(*keys):
    """As a workbook written before these rows existed."""

    def f(ws, rows):
        for r in sorted((rows[k] for k in keys), reverse=True):
            ws.delete_rows(r)

    return f


def prep(data):
    return X.prepare(data, "wb.xlsx", new_project=True)


def rates(p):
    c = p.solver_config
    return c.discount_rate, c.inflation_rate, c.annuity_rate_basis


@pytest.mark.parametrize(
    ("inflation", "basis"),
    [(0.02, "real"), (0.02, "nominal"), (0.0, "real"), (1 / 30, "real")],
)
def test_the_workbook_carries_the_rates_exactly(inflation, basis):
    p = prep(book(inflation_rate=inflation, annuity_rate_basis=basis))
    assert rates(p) == (0.07, inflation, basis)
    assert NOTE not in p.report.warnings


@pytest.mark.parametrize(("basis", "rate"), [("real", REAL), ("nominal", 0.07)])
def test_a_priced_row_costs_the_same_after_the_import(
    client,
    _auth_db,
    store,  # noqa: F811
    basis,
    rate,
):
    r = _import(client, book(inflation_rate=0.02, annuity_rate_basis=basis), "Rates")
    assert r.status_code in (200, 201), r.text
    p = prep(book(inflation_rate=0.02, annuity_rate_basis=basis))
    row = p.network.storage_units.loc["s"]
    want = row["inv_power_overnight"] * crf(rate, row["inv_power_lifetime"]) + row[
        "inv_energy_overnight"
    ] * row["max_hours"] * crf(rate, row["inv_energy_lifetime"])
    assert row["capital_cost"] == pytest.approx(want, rel=1e-12)


def test_an_older_workbook_reads_as_before_and_says_so():
    data = edit(book(inflation_rate=0.02), drop("inflation_rate", "annuity_rate_basis"))
    p = prep(data)
    assert rates(p) == (0.07, 0.0, "real") and p.report.warnings.count(NOTE) == 1
    same = prep(book(inflation_rate=0.0))
    assert (
        p.network.storage_units.at["s", "capital_cost"]
        == same.network.storage_units.at["s", "capital_cost"]
    )


def test_an_empty_inflation_cell_is_the_same_note():
    def empty(ws, rows):
        ws.cell(rows["inflation_rate"], 2).value = None

    p = prep(edit(book(inflation_rate=0.02), empty))
    assert rates(p)[1] == 0.0 and NOTE in p.report.warnings


def test_an_inflation_without_a_basis_imports_as_real_and_says_so():
    p = prep(edit(book(inflation_rate=0.02), drop("annuity_rate_basis")))
    assert rates(p) == (0.07, 0.02, "real")
    assert any("real rate is used" in w for w in p.report.warnings), p.report.warnings


def test_another_basis_text_refuses_the_import_by_name(client, store):  # noqa: F811
    def other(ws, rows):
        ws.cell(rows["annuity_rate_basis"], 2).value = "mixed"

    r = _import(client, edit(book(inflation_rate=0.02), other), "Bad")
    assert r.status_code == 422 and "mixed" in r.text and "real, nominal" in r.text


@pytest.mark.parametrize(
    ("column", "value"), [(3, "fraction"), (2, "2,0"), (2, "abc"), (2, "inf")]
)
def test_an_inflation_that_cannot_be_read_is_reported_as_such(column, value):
    def change(ws, rows):
        ws.cell(rows["inflation_rate"], column).value = value

    p = prep(edit(book(inflation_rate=0.02), change))
    assert UNREAD in p.report.warnings and NOTE not in p.report.warnings
    assert rates(p)[1] == 0.0 and any(
        "Inflation rate" in str(u) for u in p.report.unmapped
    )


@pytest.mark.parametrize(
    "solver",
    [{"discount_rate": 0.01, "inflation_rate": 0.05}, {"inflation_rate": -1.0}],
)
def test_two_rates_that_leave_no_real_rate_create_nothing(client, store, solver):  # noqa: F811
    r = _import(client, book(**solver), "Bad")
    assert r.status_code == 422 and "nflation" in r.text, r.text


@pytest.mark.parametrize("tid", ["eh_microgrid", None])
@pytest.mark.parametrize(
    "change", [{}, {"annuity_rate_basis": "nominal"}, {"inflation_rate": 0.0}]
)
def test_a_project_round_trips_to_an_equal_rate(
    client, _auth_db, project_storage_dir, api_project, tid, change
):
    if tid:
        assert client.post(
            f"/api/projects/from_template/{tid}", params={"name": "src"}
        ).status_code in (200, 201)
    else:
        api_project("src")
    path = project_storage_dir("src") / "solver_config.json"
    stored = json.loads(path.read_text()) if path.is_file() else {}
    path.write_text(json.dumps({**stored, **change}))
    before = X._saved_solver_config(project_storage_dir("src"))
    n_bytes = client.get("/api/projects/src/workbook")
    assert n_bytes.status_code == 200, n_bytes.text
    p = prep(n_bytes.content)
    for key in X.SOLVER_KEYS:
        assert getattr(p.solver_config, key) == getattr(before, key), key
    assert isinstance(p.solver_config, SolverConfig)


@pytest.mark.parametrize(
    ("solver", "words"),
    [
        ({"discount_rate": -2.0}, "discount rate cannot be used"),
        ({"inflation_rate": 0.09}, "discount and inflation rates cannot be used"),
    ],
)
def test_a_workbook_with_unusable_rates_is_refused(client, store, solver, words):  # noqa: F811
    r = _import(client, book(**{"inflation_rate": 0.0, **solver}), "Bad")
    assert r.status_code == 422 and words in r.text, r.text


def test_a_workbook_without_settings_takes_the_default_rate():
    assert X.workbook_rate({}).nominal == SolverConfig().discount_rate
