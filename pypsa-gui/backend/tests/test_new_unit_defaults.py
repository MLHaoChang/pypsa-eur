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
    "file": {
        "max_hours",
        "efficiency_store",
        "efficiency_dispatch",
        "cyclic_state_of_charge",
        "state_of_charge_initial",
    },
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


def _workbook_with_a_blank_battery() -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet, rows in {
        "buses": [["name", "v_nom", "carrier"], ["B1", 110.0, "AC"]],
        "storage_units": [
            [
                "name",
                "bus",
                "carrier",
                "p_nom",
                "max_hours",
                "efficiency_store",
                "efficiency_dispatch",
                "cyclic_state_of_charge",
                "state_of_charge_initial",
            ],
            ["file", "B1", "battery", 0.0, None, None, None, None, None],
        ],
    }.items():
        ws = wb.create_sheet(sheet)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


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
