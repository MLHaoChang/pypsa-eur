"""What an edit of the network can't hold is refused in words, and the network stays as it was."""

import io
import json
import zipfile
from datetime import datetime

import openpyxl
import pytest

from tests.conftest import build_network

HUGE = 10**400


@pytest.fixture
def unit(install_network):
    n = build_network()
    n.generators["own_note"] = 1.0
    install_network(n)
    return n


def _send(client, method, path, body):
    return client.request(
        method,
        path,
        content=json.dumps(body),
        headers={"content-type": "application/json"},
    )


@pytest.mark.parametrize("value", [HUGE, [1], {"a": 1}], ids=["huge", "list", "object"])
@pytest.mark.parametrize("field", ["p_nom", "p_nom_set", "weight", "own_note"])
def test_an_edit_refuses_a_value_that_no_cell_holds(client, unit, field, value):
    path, gas = (
        "/api/network/generators/gas",
        {"name": "gas", "bus": unit.generators.at["gas", "bus"]},
    )
    assert _send(client, "PUT", path, {**gas, field: 1.5}).status_code == 200
    before = unit.generators.loc["gas"].copy()
    said = _send(client, "PUT", path, {**gas, field: value})
    assert said.status_code == 422, said.text[:300]
    assert before[field] == 1.5
    assert unit.generators.loc["gas"].equals(before) and len(said.content) < 2000


def test_a_bulk_edit_refuses_a_number_that_is_too_large(client, unit):
    before = unit.generators.at["gas", "p_nom"]
    body = {
        "component_class": "Generator",
        "names": ["gas"],
        "updates": {"p_nom": HUGE},
    }
    said = _send(client, "PATCH", "/api/network/_bulk", body)
    assert said.status_code == 422 and "too large" in said.text
    assert unit.generators.at["gas", "p_nom"] == before
    body["updates"] = {"p_nom": 7}
    assert _send(client, "PATCH", "/api/network/_bulk", body).status_code == 200


HALF = "a\ud800"


def test_the_cost_page_answers_when_a_stored_note_holds_half_a_character(
    client, unit, session_ctx
):
    from services.solver import built_rings, pcs_statcom

    ring = {"sized": [["Line", HALF]], "gap": 0.1, "more_as_entered": 0.1}
    held = {
        pcs_statcom.LOADS_KEY: HALF,
        pcs_statcom.BASIS_KEY: pcs_statcom.MAX_BASIS,
        pcs_statcom.LPS_KEY: HALF,
        built_rings.META_KEY: {
            HALF: {
                **ring,
                "keeps_impedance": [],
                "entered_fails": False,
                "not_tried": False,
                "prices_held": False,
            }
        },
    }
    unit.optimize(solver_name="highs")
    session_ctx(client).solver_state["condition"] = "optimal"
    unit.meta.update(held)
    said = client.get("/api/results/cost_breakdown")
    assert said.status_code == 200, said.text[:300]
    assert any("a?" in note for note in said.json()["pcs_statcom_notes"])
    assert "a?" in said.json()["ring_notes"][0]


def test_the_lever_table_answers_with_what_a_file_can_hold(client, unit, session_ctx):
    session_ctx(client).solver_state["eh_lever_comparison"] = {
        "options": [{"name": HALF, "cost": float("inf"), "size": 10**400}]
    }
    said = client.get("/api/results/eh_levers")
    assert said.status_code == 200
    assert said.json() == {"options": [{"name": "a?", "cost": None, "size": None}]}


@pytest.mark.parametrize("stored", [5, "yesterday", HALF, None, ["x"]], ids=repr)
def test_a_project_row_shows_a_date_and_says_when_the_stored_one_is_none(
    client, api_project, project_storage_dir, stored
):
    name = api_project("p")
    path = project_storage_dir(name) / "metadata.json"

    def row(created_at):
        meta = json.loads(path.read_text()) | {"created_at": created_at}
        path.write_text(json.dumps(meta))
        (said,) = (p for p in client.get("/api/projects/").json() if p["name"] == name)
        return said

    said = row(stored)
    assert datetime.fromisoformat(said["created_at"])
    assert said["details_unreadable"] is True
    said = row("2030-01-02T03:04:05+00:00")
    assert said["created_at"] == "2030-01-02T03:04:05+00:00"
    assert said["details_unreadable"] is False


def _csv(value):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        zf.writestr("network.csv", "name,pypsa_version\nx,1.1.2\n")
        zf.writestr("snapshots.csv", "snapshot\nnow\n")
        zf.writestr("buses.csv", "name\na\nb\n")
        zf.writestr(
            "lines.csv", f"name,bus0,bus1,s_nom,s_max_pu\nl,a,b,{value},{value}\n"
        )
        zf.writestr(
            "links.csv", f"name,bus0,bus1,p_nom,efficiency\nk,a,b,{value},{value}\n"
        )
    return "csv", "x.zip", data.getvalue()


def _excel(value):
    book = openpyxl.Workbook()
    for sheet, rows in {
        "buses": [["name"], ["a"], ["b"]],
        "lines": [
            ["name", "bus0", "bus1", "s_nom", "s_max_pu"],
            ["l", "a", "b", value, value],
        ],
        "links": [
            ["name", "bus0", "bus1", "p_nom", "efficiency"],
            ["k", "a", "b", value, value],
        ],
    }.items():
        page = book.create_sheet(sheet)
        for row in rows:
            page.append(row)
    book.remove(book.worksheets[0])
    data = io.BytesIO()
    book.save(data)
    return "excel", "x.xlsx", data.getvalue()


def _matpower(value):
    bus = "\n".join(
        f"{i} {kind} 10 0 0 0 1 1 0 110 1 1.1 0.9;" for i, kind in ((1, 3), (2, 1))
    )
    text = f"mpc.baseMVA = 100;\nmpc.bus = [\n{bus}\n];\nmpc.gen = [\n1 0 0 0 0 1 100 1 {value} 0;\n];\n"
    text += f"mpc.branch = [\n1 2 0.01 0.1 0 {value} 0 0 0 0 1 -360 360;\n];\n"
    return "matpower", "x.m", text.encode()


@pytest.mark.parametrize(
    "value", ["9" * 400, "text", "[1]", "1e999", ""], ids=lambda x: x[:5] or "blank"
)
@pytest.mark.parametrize("make", [_csv, _excel, _matpower])
def test_an_import_brings_in_numbers_or_nothing(
    client, install_network, session_ctx, make, value
):
    install_network(build_network())
    kind, name, data = make("7")
    good = client.post(f"/api/io/import/{kind}", files={"file": (name, data)})
    assert good.status_code == 200, good.text[:300]
    kind, name, data = make(value)
    said = client.post(f"/api/io/import/{kind}", files={"file": (name, data)})
    assert said.status_code == 200 or 400 <= said.status_code < 500, said.text[:300]
    n = session_ctx(client).network
    held = [n.lines[c] for c in ("s_nom", "s_max_pu")] + [
        n.links[c] for c in ("p_nom", "efficiency")
    ]
    assert [column.dtype.kind for column in [*held, n.generators.p_nom]] == ["f"] * 5
