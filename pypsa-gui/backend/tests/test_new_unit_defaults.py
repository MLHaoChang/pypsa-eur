"""One default per parameter (task 89): `services/asset_schema/new_unit_defaults.py` is the one place that holds what a
new unit gets when nothing is entered. These tests fail on a second copy (the request schema, the creation form, the
quick add, the connect dialog), on a new disagreement between two ways of adding, and when the same new battery made by
form, assistant, quick add and file differs in more than the listed columns."""

from __future__ import annotations

import ast
import io
import json
import pathlib
import re

import openpyxl
import pandas as pd
import pypsa
import pytest

from models import schemas
from services.asset_schema import new_unit_defaults as N
from smoke import assistant_control_matrix as matrix

BACKEND = pathlib.Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend" / "src"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The columns two ways of adding still fill differently, checked on master 01dbd662 (also in
#: `.scratch/defaults-disagree/list.md`): the assistant's and a bare request's value, then each way that differs.
#: The owner chooses the value of each; a column leaves with the change that makes its ways agree, and nothing may
#: join or move.
KNOWN_DISAGREEMENTS = {
    ("Line", "length"): (1.0, {"form:line": 10.0}),
    ("Line", "r"): (0.0, {"quick_add": 0.01, "form:line": 0.3}),
    ("Line", "s_nom"): (
        0.0,
        {"quick_add": 100.0, "connect": 100.0, "form:line": 100.0},
    ),
    ("Line", "x"): (0.01, {"quick_add": 0.1, "connect": 0.1, "form:line": 3.0}),
    ("Link", "committable"): (False, {"form:process_unit": True}),
    ("Link", "efficiency"): (
        1.0,
        {
            "form:electrolyzer": 0.7,
            "form:fuel_cell": 0.55,
            "form:power_to_heat": 3.5,
            "form:chp": 0.4,
        },
    ),
    ("Link", "efficiency2"): (1.0, {"form:chp": 0.4}),
    ("Link", "min_down_time"): (0, {"form:process_unit": 8}),
    ("Link", "min_up_time"): (0, {"form:process_unit": 24}),
    ("Link", "p_min_pu"): (0.0, {"form:process_unit": 0.4}),
    ("Link", "p_nom"): (
        0.0,
        {
            "form:electrolyzer": 100.0,
            "form:fuel_cell": 50.0,
            "form:process_unit": 100.0,
            "form:power_to_heat": 50.0,
            "form:chp": 100.0,
        },
    ),
    ("StorageUnit", "max_hours"): (
        6.0,
        {
            "form:battery": 4.0,
            "form:hydrogen": 24.0,
            "form:caes": 12.0,
            "form:flywheel": 0.25,
        },
    ),
    ("Store", "e_cyclic"): (False, {"form:thermal_storage": True}),
    ("Store", "e_nom"): (0.0, {"form:thermal_storage": 100.0}),
    ("Transformer", "s_nom"): (0.0, {"connect": 100.0, "form:transformer": 100.0}),
}

#: The other storage types of the form keep their own efficiency; a battery's is the library's and is never written
#: in a test. It is listed as differing from a non-battery's for as long as the library's value is not that.
_OTHER_STORAGE = ("psh", "hydrogen", "caes", "flywheel")


def _known_disagreements() -> dict:
    known = dict(KNOWN_DISAGREEMENTS)
    for col in ("efficiency_dispatch", "efficiency_store"):
        base = N.class_default("StorageUnit", col)
        differing = {f"form:{i}": N.FORM[i][col] for i in _OTHER_STORAGE}
        library = N.battery_defaults()[col]
        if not N.same(library, base):
            differing["form:battery"] = library
        known[("StorageUnit", col)] = (base, differing)
    return known


#: The same new battery by the four ways: the columns in which a way still differs from the assistant's battery.
BATTERY_KNOWN_DIFFERENCES = {
    "form": set(),
    "quick add": set(),
    "file": set(),
}


def test_no_disagreement_between_two_ways_of_adding_appears_or_moves():
    """Per column: what the assistant and a bare request get, and every way that gets something else."""
    found = {}
    for key, row in N.disagreements().items():
        base = row["schema"]
        found[key] = (base, {way: v for way, v in row.items() if not N.same(v, base)})
    assert found == _known_disagreements()


def test_a_way_that_alone_differs_is_listed(monkeypatch):
    monkeypatch.setitem(N.WAYS["quick_add"], "Load", {"p_set": 1.0})
    assert N.disagreements()[("Load", "p_set")] == {"schema": 0.0, "quick_add": 1.0} | {
        f"form:{item}": 0.0 for item in ("load_elec", "load_h2", "load_heat")
    }
    with pytest.raises(KeyError):
        N.written("form:battery", "Line")


def test_every_value_held_differs_from_the_engine_s_or_from_the_class_s():
    """A row that repeats the engine's default, or a way's row that repeats the class's, is a second copy."""
    eng = N.engine_defaults()
    for cls, row in N.CLASS.items():
        for col, v in row.items():
            if isinstance(v, N.FromLibrary):
                continue  # the library's value, whatever it is
            assert not N.same(v, eng[(cls, col)]), (
                f"{cls}.{col} repeats the engine's default"
            )
    for way, by_cls in N.WAYS.items():
        for cls, row in by_cls.items():
            for col, v in row.items():
                assert (cls, col) in eng, f"{way}: {cls}.{col} is not a column"
                if col in N.CLASS.get(cls, {}):
                    assert not N.same(v, N.CLASS[cls][col]), (
                        f"{way}: {cls}.{col} repeats the class's default"
                    )
    for item, row in N.FORM.items():
        for key, v in row.items():
            own = {
                k: c
                for k, c in N.CLASS.get(N.FORM_CLASS[item], {}).items()
                if not isinstance(c, N.FromLibrary)
            }
            assert key not in own or not N.same(v, own[key]), (
                f"form {item}.{key} repeats the class's default"
            )


def _create_classes():
    return {cls: getattr(schemas, f"{cls}Create") for cls in N.CLASS_ATTR}


def _new_call(value: ast.Call) -> ast.Call | None:
    """`_new(...)`, or `Field(default_factory=lambda: _new(...))` for a value read when the request arrives."""
    if getattr(value.func, "id", "") == "_new":
        return value
    if getattr(value.func, "id", "") == "Field":
        for kw in value.keywords:
            if kw.arg == "default_factory" and isinstance(kw.value, ast.Lambda):
                inner = kw.value.body
                if (
                    isinstance(inner, ast.Call)
                    and getattr(inner.func, "id", "") == "_new"
                ):
                    return inner
    return None


def test_a_new_battery_s_efficiency_is_the_library_s_when_the_request_arrives(
    monkeypatch,
):
    """Not a number of this file or of the schema: a changed library row is the new default, with no edit."""
    from services.library.defaults_pack.loader import load_defaults_pack

    row = load_defaults_pack().value("battery.round_trip_efficiency").value
    unit = schemas.StorageUnitCreate(name="a", bus="b", carrier="battery")
    assert unit.efficiency_store == unit.efficiency_dispatch == pytest.approx(row**0.5)
    assert unit.efficiency_store * unit.efficiency_dispatch == pytest.approx(row)
    assert unit.max_hours == 4.0

    monkeypatch.setattr(
        N,
        "_library_value",
        lambda version, key: {"battery.round_trip_efficiency": 0.64}[key],
    )
    assert schemas.StorageUnitCreate(
        name="a", bus="b"
    ).efficiency_store == pytest.approx(0.8)
    battery = N.payload("StorageUnit")["battery"]["values"]
    assert battery["efficiency_dispatch"] == pytest.approx(0.8)
    assert (
        "efficiency_store"
        not in schemas.StorageUnitCreate(name="a", bus="b").model_fields_set
    )


def test_the_request_schema_holds_no_default_of_its_own():
    """A default in `models/schemas.py` is the engine's, unset, or read from the one place by `_new(...)`."""
    eng = N.engine_defaults()
    tree = ast.parse((BACKEND / "models" / "schemas.py").read_text())
    by_new: set[tuple[str, str]] = set()
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name.endswith("Create")):
            continue
        cls = node.name.removesuffix("Create")
        for stmt in node.body:
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.value, ast.Call)
                and (call := _new_call(stmt.value)) is not None
            ):
                assert [a.value for a in call.args] == [cls, stmt.target.id], (
                    ast.unparse(stmt)
                )
                by_new.add((cls, stmt.target.id))
    assert by_new == {(cls, col) for cls, row in N.CLASS.items() for col in row}
    for cls, model in _create_classes().items():
        for col, field in model.model_fields.items():
            if (cls, col) not in eng or field.is_required() or (cls, col) in by_new:
                continue
            default = field.get_default(call_default_factory=True)
            assert default is None or N.same(default, eng[(cls, col)]), (
                f"{cls}.{col} = {default!r} is neither the engine's default nor read from new_unit_defaults"
            )


def _form_fields() -> dict[str, list[dict]]:
    return matrix._parse_field_map(matrix.CREATION_FORM.read_text())


def test_the_palette_items_are_the_form_s():
    palette = (FRONTEND / "layout" / "paletteData.ts").read_text()
    block = palette[palette.index("PALETTE_COMPONENT_TYPE") :]
    assert (
        dict(re.findall(r"(\w+):\s*'(\w+)'", block[: block.index("}")])) == N.FORM_CLASS
    )
    assert set(_form_fields()) == set(N.FORM_CLASS)
    assert set(N.FORM) <= set(N.FORM_CLASS)


def test_the_creation_form_holds_no_default_of_its_own():
    """A literal starting value in `FIELD_MAP` is a text (a carrier, a type), zero for an input that is not a column,
    or the engine's default. Every other one is read from `GET /api/network/new_unit_defaults`."""
    eng = N.engine_defaults()
    # The reader below knows a single-quoted literal and the helper's `carrier`; nothing else may stand there.
    source = matrix.CREATION_FORM.read_text()
    tables = source[
        source.index("const genFields") : source.index("const COMPONENT_TYPE")
    ]
    assert tables.count("defaultValue:") > 50
    assert not re.findall(r"defaultValue:\s*+(?!'[^']*'|carrier\b)[^,}\n]*", tables)
    for item, fields in _form_fields().items():
        cls = N.FORM_CLASS[item]
        keys = {f["key"] for f in fields}
        assert set(N.FORM.get(item, {})) <= keys, (
            f"{item}: new_unit_defaults holds a key the form has not"
        )
        for f in fields:
            literal = f["default"]
            if literal is None or f["parameter_type"] not in ("number", "checkbox"):
                continue
            key = f["key"]
            assert key not in N.FORM.get(item, {}) and key not in N.CLASS.get(
                cls, {}
            ), (
                f"{item}.{key}: '{literal}' in CreationForm.tsx beside the value in new_unit_defaults"
            )
            value = (
                literal == "true"
                if f["parameter_type"] == "checkbox"
                else float(literal)
            )
            want = eng.get((cls, key), 0.0)
            assert N.same(value, want), (
                f"{item}.{key}: '{literal}' in CreationForm.tsx is a default of its own; hold it in new_unit_defaults"
            )


#: A number a view would fall back to by itself: after `||` or `??` (bare, quoted or in `Number(...)`), as a
#: `useState` start, or as the else of a `? :`. Zero is no default of its own.
_NUMBER = r"""['"]?(?!0['"]?(?![.\d]))\d"""
_OWN_FALLBACK = re.compile(
    rf"""(?:\|\||\?\?)\s*(?:Number\(\s*)?{_NUMBER}|useState(?:<[^>]*>)?\(\s*{_NUMBER}|\?[^?:\n]*:\s*{_NUMBER}"""
)


@pytest.mark.parametrize(
    "text",
    [
        "|| 6",
        "?? 6",
        "|| '6'",
        "|| Number('6')",
        "useState(100)",
        'useState("100")',
        "useState<string>('100')",
        "c > 0 ? c : 1",
        "|| 0.1",
        "useState('0.1')",
    ],
)
def test_the_fallback_guard_sees_a_number_of_its_own(text):
    assert _OWN_FALLBACK.search(text), text


@pytest.mark.parametrize(
    "text",
    ["|| 0", "?? 0", "useState('')", "useState('0')", "|| fallback('x')", "a ? b : c"],
)
def test_the_fallback_guard_lets_zero_and_names_pass(text):
    assert not _OWN_FALLBACK.search(text), text


@pytest.mark.parametrize(
    "path, start, end",
    [
        ("layout/PropertiesPanel.tsx", "function AddForm", "\nfunction "),
        ("components/MapConnectDialog.tsx", "function MapConnectDialogBody", None),
        ("pages/TopologyCanvas.tsx", "function NewConnectionDialogBody", "\nfunction "),
    ],
)
def test_quick_add_and_connect_dialogs_hold_no_default_of_their_own(path, start, end):
    """Neither falls back to a number of its own (`|| 6`, `useState('100')`): both read the route."""
    src = (FRONTEND / path).read_text()
    body = src[src.index(start) :]
    if end:
        body = body[: body.index(end, len(start))]
    found = [m.group(0) for m in _OWN_FALLBACK.finditer(body)]
    assert not found, f"{path}: {found}"


FRONTEND_FIXTURE = FRONTEND / "test" / "fixtures" / "newUnitDefaults.json"


def test_the_route_carries_what_a_new_unit_starts_from(client):
    body = client.get("/api/network/new_unit_defaults").json()
    assert body == json.loads(json.dumps(N.payloads()))
    assert body["StorageUnit"]["defaults"]["max_hours"] == N.class_default(
        "StorageUnit", "max_hours"
    )
    assert set(body["StorageUnit"]["form"]) == {
        "battery",
        "psh",
        "hydrogen",
        "caes",
        "flywheel",
    }
    assert set(body["Line"]["ways"]) == {"quick_add", "connect"}


#: What the fixture shows where the route reads the library: plainly not a real efficiency.
LIBRARY_STAND_IN = 0.5


def fixture_payloads() -> dict:
    return N.payloads(library=lambda ref: LIBRARY_STAND_IN)


def test_the_frontend_fixture_is_the_route_s_body():
    """The frontend's tests read `newUnitDefaults.json` in place of the route, with a stand-in where the route reads
    the library (no copy holds a library value). Regenerate it, from pypsa-gui/backend:
    `python -c "import json,tests.test_new_unit_defaults as t;
    t.FRONTEND_FIXTURE.write_text(json.dumps(t.fixture_payloads(), indent=1) + chr(10))"`"""
    assert json.loads(FRONTEND_FIXTURE.read_text(encoding="utf-8")) == json.loads(
        json.dumps(fixture_payloads())
    )


STORAGE_HEAD = ["name", "bus", "carrier", "p_nom", *N.CLASS["StorageUnit"]]


def _workbook(*units: list, head: list[str] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet, rows in {
        "buses": [["name", "v_nom", "carrier"], ["B1", 110.0, "AC"]],
        "storage_units": [head or STORAGE_HEAD, *units],
    }.items():
        ws = wb.create_sheet(sheet)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _workbook_with_a_blank_battery() -> bytes:
    return _workbook(["file", "B1", "battery", 0.0, None, None, None, None, None])


def test_the_same_new_battery_by_form_assistant_quick_add_and_file(client, session_ctx):
    """Every column this file knows of a StorageUnit, over the four ways a battery is added with nothing entered."""
    from services import chat_tools
    from services.pypsa_service import PyPSAService

    r = client.post(
        "/api/io/import/excel",
        files={"file": ("x.xlsx", _workbook_with_a_blank_battery(), MIME)},
    )
    assert r.status_code == 200, r.text
    base = {"bus": "B1", "carrier": "battery", "p_nom": 0.0}
    # The form sends every input it shows; these are the ones it starts from a value of this file.
    form = {
        k: v
        for k, v in N.written("form:battery", "StorageUnit").items()
        if k in {f["key"] for f in _form_fields()["battery"]}
    }
    assert (
        client.post(
            "/api/network/storage_units", json={"name": "form", **base, **form}
        ).status_code
        == 201
    )
    binding = PyPSAService.bind_request_context(session_ctx(client))
    try:
        chat_tools.create_component("StorageUnit", "assistant", dict(base))
    finally:
        PyPSAService.reset_request_context(binding)
    # The quick add sends name, bus, carrier and size, and the duration only when one is typed.
    assert (
        client.post(
            "/api/network/storage_units", json={"name": "quick add", **base}
        ).status_code
        == 201
    )

    rows = {u["name"]: u for u in client.get("/api/network/storage_units").json()}
    columns = sorted(
        {c for (cls, c) in N.disagreements() if cls == "StorageUnit"}
        | set(N.CLASS["StorageUnit"])
    )
    assert len(columns) == 5
    want = N.class_defaults("StorageUnit") | N.storage_unit_defaults("battery")
    assert want["max_hours"] == 4.0
    for col in columns:
        assert N.same(rows["assistant"][col], want[col]), col
    differs = {
        way: {c for c in columns if not N.same(rows[way][c], rows["assistant"][c])}
        for way in ("form", "quick add", "file")
    }
    assert differs == BATTERY_KNOWN_DIFFERENCES


@pytest.mark.parametrize(
    "carrier, battery",
    [
        ("battery", True),
        ("", True),
        ("AC", True),
        ("DC", True),
        ("Li-ion", True),
        ("BESS", True),
        ("hydro", False),
        ("H2", False),
        ("PHS", False),
        ("air", False),
        ("flywheel", False),
        ("heat", False),
    ],
)
def test_only_a_battery_gets_the_battery_s_values(carrier, battery):
    """A pumped-hydro or hydrogen unit the assistant adds keeps what it got before: 6 h, 0.9 and 0.9."""
    unit = schemas.StorageUnitCreate(name="a", bus="b", carrier=carrier)
    got = {c: getattr(unit, c) for c in N.BATTERY}
    if battery:
        assert got == N.battery_defaults() and got["max_hours"] == 4.0
    else:
        assert got == {
            "max_hours": 6.0,
            "efficiency_store": 0.9,
            "efficiency_dispatch": 0.9,
        }
    # What the request typed always stays.
    typed = schemas.StorageUnitCreate(
        name="a", bus="b", carrier=carrier, max_hours=2.0, efficiency_store=0.5
    )
    assert (typed.max_hours, typed.efficiency_store) == (2.0, 0.5)


def test_a_new_battery_says_where_its_efficiency_comes_from_and_an_edit_does_not_rewrite_it(
    client,
):

    assert (
        client.post(
            "/api/network/buses", json={"name": "B1", "v_nom": 110.0}
        ).status_code
        == 201
    )
    base = {"bus": "B1", "p_nom": 10.0}
    for name, carrier in (("bat", "battery"), ("phs", "hydro")):
        r = client.post(
            "/api/network/storage_units",
            json={"name": name, "carrier": carrier, **base},
        )
        assert r.status_code == 201, r.text
    stamps = client.get("/api/network/asset_schema/StorageUnit/provenance/bat").json()[
        "fields"
    ]
    for col in ("efficiency_store", "efficiency_dispatch"):
        assert stamps[col]["status"] == "default"
        assert "battery.round_trip_efficiency" in stamps[col]["source"]
    assert "max_hours" not in stamps
    other = client.get("/api/network/asset_schema/StorageUnit/provenance/phs").json()[
        "fields"
    ]
    assert "efficiency_store" not in other

    # An edit of another field sends nothing this file would fill: the stored 6 h of the hydro unit stays, and a
    # battery set to 2 h is not put back to 4 h.
    r = client.put(
        "/api/network/storage_units/bat",
        json={"name": "bat", "bus": "B1", "max_hours": 2.0},
    )
    assert r.status_code == 200, r.text
    for name in ("bat", "phs"):
        r = client.put(
            f"/api/network/storage_units/{name}",
            json={"name": name, "bus": "B1", "p_nom": 12.0},
        )
        assert r.status_code == 200, r.text
    rows = {u["name"]: u for u in client.get("/api/network/storage_units").json()}
    assert (rows["bat"]["max_hours"], rows["phs"]["max_hours"]) == (2.0, 6.0)
    assert rows["phs"]["efficiency_store"] == 0.9


# -- a file's empty cells (services/new_unit_fill.py) -------------------------------------------------------------


def _read_xlsx(client, body: bytes) -> dict:
    r = client.post("/api/io/import/excel", files={"file": ("x.xlsx", body, MIME)})
    assert r.status_code == 200, r.text
    return r.json()


def _storage_rows(client) -> dict:
    cols = list(N.CLASS["StorageUnit"])
    return {
        u["name"]: {c: u[c] for c in cols}
        for u in client.get("/api/network/storage_units").json()
    }


def test_a_file_s_empty_cells_get_the_values_by_the_unit_s_carrier_and_a_zero_stays(
    client,
):
    """A battery's empty cells get the battery's values, another carrier's the class's; a cell that holds a value,
    0 and "off" included, is left alone, and so is a unit with nothing empty."""
    from services import new_unit_fill

    assert STORAGE_HEAD[4:] == list(new_unit_fill._columns())
    _read_xlsx(
        client,
        _workbook(
            ["empty battery", "B1", "battery", 10.0, None, None, None, None, None],
            ["empty hydro", "B1", "hydro", 10.0, None, None, None, None, None],
            ["zeros", "B1", "battery", 10.0, 0, None, 0, False, 0],
            ["engine", "B1", "battery", 10.0, 1.0, 1.0, 1.0, False, 0.0],
        ),
    )
    rows = _storage_rows(client)
    battery = N.class_defaults("StorageUnit") | N.storage_unit_defaults("battery")
    assert battery["max_hours"] == 4.0
    for col, v in battery.items():
        assert N.same(rows["empty battery"][col], v), col
    for col, v in N.class_defaults("StorageUnit").items():
        assert N.same(rows["empty hydro"][col], v), col
    assert rows["zeros"] == {
        "max_hours": 0.0,
        "efficiency_store": battery["efficiency_store"],
        "efficiency_dispatch": 0.0,
        "cyclic_state_of_charge": False,
        "state_of_charge_initial": 0.0,
    }
    assert rows["engine"] == {
        "max_hours": 1.0,
        "efficiency_store": 1.0,
        "efficiency_dispatch": 1.0,
        "cyclic_state_of_charge": False,
        "state_of_charge_initial": 0.0,
    }
    # The efficiency a file's battery got from the library says so, like the one made in the app.
    fields = client.get(
        "/api/network/asset_schema/StorageUnit/provenance/empty battery"
    ).json()["fields"]
    assert "battery.round_trip_efficiency" in fields["efficiency_store"]["source"]
    assert (
        client.get("/api/network/asset_schema/StorageUnit/provenance/engine")
        .json()["fields"]
        .get("efficiency_store")
        is None
    )


def test_the_report_names_every_filled_cell_and_every_column_the_file_lacks(
    client, tmp_path
):
    from services import new_unit_fill

    head = ["name", "bus", "carrier", "p_nom", "max_hours"]
    body = _workbook(
        ["a", "B1", "battery", 10.0, None], ["b", "B1", "hydro", 10.0, 2.0], head=head
    )
    (tmp_path / "x.xlsx").write_bytes(body)
    cells = new_unit_fill.empty_cells_xlsx(tmp_path / "x.xlsx")
    assert cells.by_unit == {"a": ["max_hours"]}
    assert cells.missing == [c for c in N.CLASS["StorageUnit"] if c != "max_hours"]
    said = json.dumps(_read_xlsx(client, body), ensure_ascii=False)
    assert "“a”" in said and "duration 4 h" in said
    assert "“b”" not in said
    # A column the file lacks keeps the engine's value, and the report says for how many units and what to do.
    assert "has no column for charging efficiency (efficiency_store)" in said
    assert "Its 2 storage units therefore hold" in said
    assert "charging efficiency 100 %" in said and "cyclic state of charge off" in said
    assert "add the columns and leave their cells empty" in said
    rows = _storage_rows(client)
    assert rows["a"]["max_hours"] == 4.0 and rows["a"]["efficiency_store"] == 1.0
    assert (
        rows["b"]["max_hours"] == 2.0 and rows["b"]["cyclic_state_of_charge"] is False
    )


@pytest.mark.parametrize("kind", ["excel", "csv", "netcdf"])
@pytest.mark.parametrize("with_app_values", [False, True])
def test_export_and_read_back_changes_no_storage_unit(client, kind, with_app_values):
    """The engine's export leaves a column out when every unit holds the engine's default, so a unit at 1 h, 100 %,
    cyclic off must come back as it left: alone, and beside units that hold other values."""
    units = [["engine", "B1", "battery", 10.0, 1.0, 1.0, 1.0, False, 0.0]]
    if with_app_values:
        units += [
            ["app", "B1", "battery", 10.0, 4.0, 0.96, 0.96, True, 0.5],
            ["pump", "B1", "hydro", 10.0, 6.0, 0.9, 0.9, True, 0.0],
        ]
    _read_xlsx(client, _workbook(*units))
    before = _storage_rows(client)
    assert before["engine"]["max_hours"] == 1.0
    out = client.get(f"/api/io/export/{kind}")
    assert out.status_code == 200, out.text
    name, mime = {
        "excel": ("x.xlsx", MIME),
        "csv": ("x.zip", "application/zip"),
        # A saved project is the engine's netCDF file: its values are never filled.
        "netcdf": ("x.nc", "application/x-netcdf"),
    }[kind]
    back = client.post(
        f"/api/io/import/{kind}", files={"file": (name, out.content, mime)}
    )
    assert back.status_code == 200, back.text
    assert _storage_rows(client) == before


# -- what an independent review of the file fill found ---------------------------------------------------------------


def _csv_zip(storage_csv: str, bom: bool = False) -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("buses.csv", "name,v_nom,carrier\nB1,110.0,AC\n")
        z.writestr("storage_units.csv", ("\ufeff" if bom else "") + storage_csv)
    return buf.getvalue()


@pytest.mark.parametrize("bom", [False, True])
@pytest.mark.parametrize("first", ["name", "", "StorageUnit"])
def test_a_csv_folder_s_empty_cells_are_filled_and_the_answer_says_so(
    client, bom, first
):
    """The first column is the name whatever its head says; a file saved as "CSV UTF-8" starts with a byte-order
    mark; "nan" and "N/A" are no value to the engine's reader, so they are an empty cell here too."""
    body = _csv_zip(
        f"{first},bus,carrier,p_nom,max_hours,efficiency_store,efficiency_dispatch\n"
        "a,B1,battery,10.0,,nan,N/A\n"
        "b,B1,hydro,10.0,0,0.5,\n",
        bom=bom,
    )
    r = client.post(
        "/api/io/import/csv", files={"file": ("x.zip", body, "application/zip")}
    )
    assert r.status_code == 200, r.text
    rows = _storage_rows(client)
    battery = N.storage_unit_defaults("battery")
    assert rows["a"]["max_hours"] == 4.0
    assert N.same(rows["a"]["efficiency_store"], battery["efficiency_store"])
    assert N.same(rows["a"]["efficiency_dispatch"], battery["efficiency_dispatch"])
    assert (rows["b"]["max_hours"], rows["b"]["efficiency_store"]) == (0.0, 0.5)
    assert rows["b"]["efficiency_dispatch"] == N.class_default(
        "StorageUnit", "efficiency_dispatch"
    )
    # The file has no column for these two: the engine's value stays.
    assert rows["a"]["cyclic_state_of_charge"] is False
    notes = " ".join(r.json()["notes"])
    assert "“a”" in notes and "duration 4 h" in notes and "“b”" in notes
    assert (
        "has no column for cyclic state of charge (cyclic_state_of_charge) and initial charge "
        "(state_of_charge_initial)"
    ) in notes


def test_the_assistant_s_read_back_of_a_csv_folder_fills_as_the_import_does(client):
    """`harness.outcomes` reads the file again to see whether the import landed: it must see the same network."""
    from harness import outcomes

    body = _csv_zip("name,bus,carrier,p_nom,max_hours\na,B1,battery,10.0,\n")
    n = outcomes._read_file("csv_bundle", body)
    assert n.storage_units.at["a", "max_hours"] == 4.0
    # An export's read-back compares with what was written: nothing is filled.
    kept = outcomes._read_file("csv_bundle", body, export=True)
    assert kept.storage_units.at["a", "max_hours"] == 1.0


def test_a_repeated_name_s_first_row_counts_as_it_does_for_the_reader(client, tmp_path):
    from services import new_unit_fill

    body = _workbook(
        ["s", "B1", "battery", 10.0, 2.0, 0, 0.5, False, 0],
        ["s", "B1", "battery", 10.0, None, None, None, None, None],
        ["'=t", "B1", "battery", 10.0, None, 0.5, 0.5, False, 0],
        [" u ", "B1", "battery", 10.0, None, 0.5, 0.5, False, 0],
    )
    (tmp_path / "x.xlsx").write_bytes(body)
    cells = new_unit_fill.empty_cells_xlsx(tmp_path / "x.xlsx")
    assert "s" not in cells.by_unit
    assert cells.by_unit == {"'=t": ["max_hours"], " u ": ["max_hours"]}

    # A name the reader changes (the mark before a formula-like name, the spaces around a name) is still found.
    import pandas as pd

    class Net:
        storage_units = pd.DataFrame(
            {"carrier": "battery", "max_hours": 1.0}, index=["s", "=t", "u"]
        )
        meta: dict = {}

    said = new_unit_fill.fill(Net, cells)
    assert list(Net.storage_units["max_hours"]) == [1.0, 4.0, 4.0]
    assert len(said) == 1 and "Batteries: “=t”, “u”." in said[0]


def test_the_input_workbook_s_report_does_not_say_two_things_about_one_cell(client):
    """The reader notes "left empty: the model default" for a blank cell; once the cell holds the app's value that
    line is gone, and the lines of other sheets and of columns that were not filled stay."""
    from gridspine.ingest import excel_layout as L
    from services import excel_workbook

    wb = openpyxl.load_workbook(io.BytesIO(excel_workbook.template_bytes()))

    def put(sheet, row, **cells):
        keys = [c.value for c in wb[sheet][L.ROW_KEY]]
        for key, value in cells.items():
            wb[sheet].cell(row=row, column=keys.index(key) + 1, value=value)

    put("Nodes", L.FIRST_DATA_ROW, name="B1", v_nom=110)
    put("Storage", L.FIRST_DATA_ROW, name="s1", bus="B1", carrier="battery", p_nom=10)
    put(
        "Storage",
        L.FIRST_DATA_ROW + 1,
        name="s2",
        bus="B1",
        carrier="battery",
        p_nom=10,
    )
    buf = io.BytesIO()
    wb.save(buf)
    res = excel_workbook.prepare(buf.getvalue(), "x.xlsx", new_project=True)
    assert list(res.network.storage_units["max_hours"]) == [4.0, 4.0]
    labels = dict(
        zip(
            (c.value for c in wb["Storage"][L.ROW_KEY]),
            (c.value for c in wb["Storage"][L.ROW_LABEL]),
        )
    )
    said = {
        (a.asset, a.parameter)
        for a in res.report.assumed
        if a.why.startswith("left empty")
    }
    for col in N.CLASS["StorageUnit"]:
        if col in labels:
            assert not {
                s
                for s in said
                if s[1] == labels[col] and s[0] in ("s1", "s2", "2 storage")
            }, col
    assert any("“s1”" in w and "duration 4 h" in w for w in res.report.warnings)
    # Blank cells of other columns of the sheet keep their line.
    assert any(asset in ("s1", "s2", "2 storage") for asset, _ in said)


def test_units_with_the_same_values_share_one_line_and_both_imports_answer_and_log_it(
    client,
):
    head = ["name", "bus", "carrier", "p_nom", "max_hours"]
    body = _workbook(
        *[[f"B{i}", "B1", "battery", 10.0, None] for i in range(1, 8)], head=head
    )
    r = client.post("/api/io/import/excel", files={"file": ("x.xlsx", body)})
    assert r.status_code == 200, r.text
    filled = [line for line in r.json()["notes"] if line.startswith("Empty cells")]
    assert filled == [
        "Empty cells of 7 batteries were filled with the values of a new battery: duration 4 h. "
        "Batteries: “B1”, “B2”, “B3”, “B4”, “B5” and 2 more."
    ]
    assert any("has no column for" in line for line in r.json()["notes"])
    assert filled[0] in json.dumps(
        client.get("/api/changelog/").json(), ensure_ascii=False
    )


@pytest.mark.parametrize("kind", ["excel", "csv"])
def test_a_name_held_twice_gets_the_first_row_alone(client, tmp_path, kind):
    """Both rows have empty cells and different carriers: the file imports, and only the first row is filled."""
    head = ["name", "bus", "carrier", "p_nom", "max_hours"]
    rows = [["S1", "B1", "hydro", 10.0, None], ["S1", "B1", "battery", 10.0, None]]
    from services import new_unit_fill

    if kind == "excel":
        (tmp_path / "x.xlsx").write_bytes(_workbook(*rows, head=head))
        cells = new_unit_fill.empty_cells_xlsx(tmp_path / "x.xlsx")
        _read_xlsx(client, _workbook(*rows, head=head))
    n = pypsa.Network()
    n.add("Bus", "B1")
    n.add("StorageUnit", "S1", bus="B1", carrier="hydro", max_hours=1.0)
    twice = pd.concat([n.storage_units, n.storage_units.assign(carrier="battery")])
    if kind == "csv":
        (tmp_path / "storage_units.csv").write_text(
            "name,bus,carrier,p_nom,max_hours\nS1,B1,hydro,10,\nS1,B1,battery,10,\n"
        )
        cells = new_unit_fill.empty_cells_csv(tmp_path)
    n.components["StorageUnit"].static = twice
    new_unit_fill.fill(n, cells)
    assert list(n.storage_units["max_hours"]) == [6.0, 1.0]


def test_a_unit_the_csv_reader_renames_is_filled_too(tmp_path):
    """A unit named 007 is read as 7, and 1 beside 2.0 as 1.0: the empty cells are still found."""
    from services import new_unit_fill

    for i, written in enumerate((["007"], ["1", "2.0"])):
        folder = tmp_path / str(i)
        folder.mkdir()
        (folder / "storage_units.csv").write_text(
            "name,bus,max_hours\n" + "".join(f"{w},B1,\n" for w in written)
        )
        (folder / "buses.csv").write_text("name\nB1\n")
        n = pypsa.Network()
        n.import_from_csv_folder(folder)
        said = new_unit_fill.fill(n, new_unit_fill.empty_cells_csv(folder))
        assert list(n.storage_units["max_hours"]) == [4.0] * len(written), said


def test_the_library_is_asked_once_for_units_alike(monkeypatch):
    """A file may hold many thousand units of one carrier."""
    import pypsa

    from services import new_unit_fill
    from services.asset_schema import new_unit_defaults

    n = pypsa.Network()
    n.add("Bus", "bus")
    n.add("StorageUnit", ["a", "b", "c"], bus="bus", carrier="battery")
    asked = []
    real = new_unit_defaults.library_stamps
    monkeypatch.setattr(
        new_unit_defaults,
        "library_stamps",
        lambda *args: asked.append(args) or real(*args),
    )
    cells = new_unit_fill.EmptyCells()
    cells.by_unit = {name: ["max_hours"] for name in ("a", "b", "c")}
    new_unit_fill.fill(n, cells)
    assert len(asked) == 1
    assert list(n.storage_units.max_hours) == [4.0, 4.0, 4.0]
