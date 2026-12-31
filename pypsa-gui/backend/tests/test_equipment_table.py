"""Equipment tables onto assets, cell by cell (data-to-model slice 1, owner AI-567/567b).

`services/equipment_table.py` maps an uploaded CSV/XLSX onto assets of one class;
`apply_equipment_mapping` writes it through the edit card. Cases are this slice's
own numbering of the #567 study's I-series (research only):

- ET-01 (I08) a two-line table: one card, a row per changed cell naming its
  file/sheet/cell, native readback verified, provenance names the cell;
- ET-02 units: the display unit converts by the schema's scale, any other unit
  or none stays unmapped (I03/I04);
- ET-03 entities and fields: unknown/duplicate names, derived fields, gaps (I04);
- ET-04 (I01) inert file: formulas never evaluated, CSV text never executed,
  oversize refused rather than truncated;
- ET-05 (I06) deny writes nothing; ET-06 (I07) changed bytes refuse;
- ET-07 (I09) a repeat apply changes nothing; ET-08 (I10) a part-way refusal is
  reported as partial; ET-09 one undo reverts the whole table;
- ET-10 money: a cost column needs currency and money year, a different base
  year needs the user's confirmation;
- ET-11 (I07) the HTTP apply refuses a card that is not current.

Gatekeeper review (GO WITH CHANGES), each with its case:

- ET-12 the live loop writes only the cells the card's copy preview accepted, and
  refuses before the first write when the network moved since the card;
- ET-13 one undo through the HTTP route reverts the whole batch;
- ET-14 a zip bomb or a DOCTYPE/entity refuses before openpyxl opens the workbook;
- ET-15 time-series fields stay out; static-or-series fields are written as static;
- ET-16 the card's digest binds the source cell, not the raw text in it;
- ET-18 the 200-cell card bound counts changed cells only, and left-out cells are
  listed up to 50 with the rest counted;
- ET-17 the route sits behind the foreign-lock gate and the undo middleware, both
  tools are lock-gated, the apply is undo-captured, and an anonymous apply is refused.

The manual-mapping form (PR-2), with the gatekeeper's PR-1 fold-ins:

- ET-19 the form's preview route is a read (no undo snapshot, no edit-counter bump,
  outside the results-clearing prefix); its card is the one the apply accepts;
- ET-20 the preview gives the class's mappable fields, and no card while a cell needs
  a money basis or nothing would change;
- ET-21 the in-lock check refuses a card whose `new` differs from the value written;
- ET-22 the assistant's apply carries the digest of the card the user approved;
- ET-23 through the real dispatch (turn loop, worker thread), the route receives the
  digest of the card the user clicked, and the binding is gone after the turn.
"""
from __future__ import annotations

import io
import json

import pypsa
import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from services import chat_service, chat_tools, upload_service
from services import equipment_table as T
from services.asset_schema import provenance
from services.pypsa_service import PyPSAService


@pytest.fixture
def grid(tmp_projects_dir, install_network):
    n = pypsa.Network()
    n.set_snapshots(range(2))
    for bus in ("B1", "B2", "B3"):
        n.add("Bus", bus, v_nom=110)
    n.add("Line", "L1", bus0="B1", bus1="B2", x=12.1, r=0.1, s_nom=300, length=10)
    n.add("Line", "L2", bus0="B2", bus1="B3", x=8.0, r=0.1, s_nom=200, length=20)
    n.add("StorageUnit", "Battery", bus="B2", p_nom=20, max_hours=4)
    install_network(n, name="P")
    (tmp_projects_dir / "P").mkdir(parents=True, exist_ok=True)
    (tmp_projects_dir / "P" / "network.nc").write_bytes(b"")
    session = chat_service.ChatSession()
    chat_tools.set_chat_session(session)
    yield session
    chat_tools.set_chat_session(None)


def _csv(text: str, filename: str = "lines.csv") -> str:
    return upload_service.add_upload("P", text.encode(), filename, "text/csv").file_id


def _xlsx(rows: list[list], sheet: str = "Lines") -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return upload_service.add_upload("P", buf.getvalue(), "lines.xlsx", mime).file_id


def _dispatch(session, name, args, decision="approve"):
    cards, collector = [], []
    gen = chat_service._dispatch_real_tool_call(session, {"id": "tu-1", "name": name, "input": args}, collector)
    for event, data in gen:
        if event == "tool_pending_confirmation":
            cards.append(data)
            session.record_decision(data["confirmation_token"], decision)
    result = None
    if collector and not collector[-1].get("is_error"):
        content = collector[-1]["content"]
        text = content if isinstance(content, str) else content[0]["text"]
        result, _ = json.JSONDecoder().raw_decode(text[text.index("{"):])
    return cards, result, collector


LINES = "name,rating,reactance\nL1,500,10.5\nL2,450,7.25\n"
LINE_COLUMNS = {"rating": {"field": "s_nom", "unit": "MVA"}, "reactance": {"field": "x", "unit": "Ohm"}}


def _args(upload_id, columns=LINE_COLUMNS, klass="Line", **extra):
    preview = chat_tools.preview_equipment_mapping(upload_id, klass, "name", columns, **{
        k: v for k, v in extra.items() if k in ("sheet", "currency", "money_year", "confirm")})
    return preview, {"upload_id": upload_id, "component_class": klass, "name_column": "name", "columns": columns,
                     "source_sha256": preview["source"]["sha256"], **extra}


def test_et01_two_lines_one_card_with_cell_lineage_and_verified_readback(grid):
    uid = _csv(LINES)
    preview, args = _args(uid)
    assert preview["changed_cells"] == 4 and preview["unmapped"] == []
    assert len(preview["source"]["sha256"]) == 64
    assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 300  # preview wrote nothing

    cards, result, _ = _dispatch(grid, "apply_equipment_mapping", args)
    assert len(cards) == 1
    rows = {(r["name"], r["field"]): r for r in cards[0]["edit_card"]["rows"] if r["role"] == "typed"}
    assert set(rows) == {("L1", "s_nom"), ("L1", "x"), ("L2", "s_nom"), ("L2", "x")}
    l2x = rows[("L2", "x")]
    assert (l2x["old"], l2x["new"], l2x["unit"]) == (8.0, 7.25, "Ohm")
    assert l2x["source"] == {"upload_id": uid, "filename": "lines.csv", "sha256": preview["source"]["sha256"], "sheet": "(csv)",
                             "row": 3, "column": "C", "cell": "C3", "header": "reactance",
                             "raw": "7.25", "raw_unit": "Ohm"}

    # RAW-NAMES-1: the card's summary names each row as the preview does (class, quoted name, field label).
    says = cards[0]["edit_card"]["says"]
    assert says.startswith("Line \u201cL1\u201d: ") and "Line \u201cL2\u201d: " in says
    assert "L1 s_nom" not in says

    n = PyPSAService.get_network()
    assert n.lines.at["L1", "s_nom"] == 500 and n.lines.at["L2", "x"] == 7.25
    assert result["_edit_receipt"]["outcome"] == "verified"
    assert result["written"] == {"L1": {"s_nom": 500, "x": 10.5}, "L2": {"s_nom": 450, "x": 7.25}}
    stamp = provenance.get(n, "Line", "L2")["x"]
    assert stamp["status"] == "customised"
    assert stamp["source"] == f"upload:{uid}#{preview['source']['sha256'][:16]} (csv)!C3"


def test_et02_display_unit_converts_by_the_schema_scale_and_other_units_stay_out(grid):
    uid = _csv("name,energy cost,eff\nBattery,150,95\n", "battery.csv")
    preview = chat_tools.preview_equipment_mapping(
        uid, "StorageUnit", "name", {"energy cost": {"field": "inv_energy_overnight", "unit": "EUR/kWh"},
                                     "eff": {"field": "efficiency_store", "unit": "%"}},
        currency="EUR", money_year=2025)
    cells = {c["field"]: c for c in preview["cells"]}
    assert cells["inv_energy_overnight"]["value"] == 150_000  # EUR/MWh stored, exactly
    assert cells["efficiency_store"]["value"] == 0.95

    for unit, kind in (("kVA", "unit_mismatch"), ("", "unit_missing"), (None, "unit_missing")):
        out = chat_tools.preview_equipment_mapping(_csv(LINES), "Line", "name",
                                                   {"rating": {"field": "s_nom", "unit": unit}})
        assert out["cells"] == []
        assert [u["kind"] for u in out["unmapped"]] == [kind]
        assert out["unmapped"][0]["accepted_units"] == ["MVA"]


def test_et03_unknown_and_duplicate_names_derived_fields_and_gaps_stay_unmapped(grid):
    uid = _csv("name,rating,capex\nL1,500,9\nL9,1,1\nL2,,1\nL2,400,1\n,7,\n")
    out = chat_tools.preview_equipment_mapping(uid, "Line", "name", {
        "rating": {"field": "s_nom", "unit": "MVA"}, "capex": {"field": "capital_cost", "unit": "EUR/MVA/yr"}})
    kinds = sorted(u["kind"] for u in out["unmapped"])
    assert kinds == ["component_not_found", "derived_field", "duplicate_entity", "duplicate_entity",
                     "name_missing"]
    assert [(c["name"], c["field"], c["value"]) for c in out["cells"]] == [("L1", "s_nom", 500)]

    gaps = chat_tools.preview_equipment_mapping(_csv("name,rating\nL1,\nL2,1.2.3\nL3x,-4\n"), "Line", "name",
                                                {"rating": {"field": "s_nom", "unit": "MVA"}})
    assert sorted(u["kind"] for u in gaps["unmapped"]) == ["component_not_found", "empty_cell", "unparsed_number"]
    negative = chat_tools.preview_equipment_mapping(_csv("name,rating\nL1,-4\n"), "Line", "name",
                                                    {"rating": {"field": "s_nom", "unit": "MVA"}})
    assert negative["cells"] == [] and negative["unmapped"][0]["kind"] == "invalid_edit_value"


def test_et04_formulas_are_never_evaluated_and_oversize_refuses(grid):
    uid = _xlsx([["name", "rating"], ["L1", "=200+300"], ["L2", 450]])
    out = chat_tools.preview_equipment_mapping(uid, "Line", "name", {"rating": {"field": "s_nom", "unit": "MVA"}},
                                               sheet="Lines")
    assert [(c["name"], c["value"], c["source"]["cell"]) for c in out["cells"]] == [("L2", 450, "B3")]
    assert out["unmapped"][0]["kind"] == "formula_without_value"
    assert out["source"]["sheet"] == "Lines"

    text = chat_tools.preview_equipment_mapping(_csv('name,rating\nL1,"=cmd|\' /C calc\'!A0"\n'), "Line", "name",
                                                {"rating": {"field": "s_nom", "unit": "MVA"}})
    assert text["unmapped"][0]["kind"] == "unparsed_number"

    big = "name,rating\n" + "".join(f"L{i},1\n" for i in range(T.MAX_ROWS + 1))
    with pytest.raises(HTTPException) as exc:
        chat_tools.preview_equipment_mapping(_csv(big), "Line", "name", {"rating": {"field": "s_nom", "unit": "MVA"}})
    assert exc.value.detail["error_kind"] == "table_too_large"


def test_et05_deny_writes_nothing(grid):
    _, args = _args(_csv(LINES))
    cards, result, _ = _dispatch(grid, "apply_equipment_mapping", args, decision="deny")
    assert len(cards) == 1 and result is None
    n = PyPSAService.get_network()
    assert n.lines.at["L1", "s_nom"] == 300 and n.lines.at["L2", "x"] == 8.0


def test_et06_changed_bytes_refuse_before_any_card(grid):
    _, args = _args(_csv(LINES))
    args["source_sha256"] = "0" * 64
    cards, result, collector = _dispatch(grid, "apply_equipment_mapping", args)
    assert cards == [] and result is None
    assert "source_changed" in json.dumps(collector[-1]["content"])
    assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 300


def test_et07_a_repeat_apply_changes_nothing(grid):
    _, args = _args(_csv(LINES))
    _dispatch(grid, "apply_equipment_mapping", args)
    cards, result, collector = _dispatch(grid, "apply_equipment_mapping", args)
    assert cards == [] and result is None
    assert "nothing_to_change" in json.dumps(collector[-1]["content"])


def _card(args):
    from harness import edit_card

    return edit_card.preview("apply_equipment_mapping", args, with_state=False)


def test_et08_a_refusal_part_way_is_reported_as_partial(grid, monkeypatch):
    args = {"upload_id": _csv(LINES), "component_class": "Line", "name_column": "name", "columns": LINE_COLUMNS}
    p, card = T.plan_active(args), _card(args)
    real = chat_tools.update_component

    def update(klass, name, attrs, *a, **k):
        if name == "L2":
            raise HTTPException(409, {"error_kind": "study_in_flight", "message": "a run holds the network"})
        return real(klass, name, attrs, *a, **k)

    monkeypatch.setattr(chat_tools, "update_component", update)
    out = T.apply(p, card, approved_by=None)
    assert out["partial"] is True
    assert out["written"] == {"L1": {"s_nom": 500, "x": 10.5}}
    assert out["failed"]["name"] == "L2" and out["failed"]["error_kind"] == "study_in_flight"
    n = PyPSAService.get_network()
    assert n.lines.at["L1", "s_nom"] == 500 and n.lines.at["L2", "s_nom"] == 200
    assert "x" in provenance.get(n, "Line", "L1") and provenance.get(n, "Line", "L2") == {}


def test_et09_one_undo_reverts_the_whole_table(grid):
    _, args = _args(_csv(LINES))
    _, result, _ = _dispatch(grid, "apply_equipment_mapping", args)
    assert result["_edit_receipt"]["undo"]["available"] is True
    chat_tools.undo_last()
    n = PyPSAService.get_network()
    assert (n.lines.at["L1", "s_nom"], n.lines.at["L2", "s_nom"], n.lines.at["L2", "x"]) == (300, 200, 8.0)


def test_et10_cost_columns_state_their_money_and_a_different_base_year_needs_confirmation(grid):
    uid = _csv("name,energy cost,life\nBattery,150,15\n", "battery.csv")
    columns = {"energy cost": {"field": "inv_energy_overnight", "unit": "EUR/kWh"},
               "life": {"field": "inv_energy_lifetime", "unit": "years"}}
    bare = chat_tools.preview_equipment_mapping(uid, "StorageUnit", "name", columns)
    assert [c["field"] for c in bare["cells"]] == ["inv_energy_lifetime"]
    assert bare["unmapped"][0]["kind"] == "money_basis_missing"
    usd = chat_tools.preview_equipment_mapping(uid, "StorageUnit", "name", columns, currency="USD", money_year=2024)
    assert usd["unmapped"][0]["kind"] == "currency_mismatch"

    n = PyPSAService.get_network()
    p = T.plan(n, T.read_table("P", uid), "StorageUnit", "name", columns,
               money={"currency": "EUR", "money_year": 2020}, base_year=2025,
               fields=__import__("harness.edit_card", fromlist=["x"])._fields("StorageUnit"))
    assert p["missing"] == ["money_year"]
    assert ("2020 EUR price data. The sizing reads it as 2025 money, not adjusted for inflation. The investment "
            "case converts it if its “Currency year” is set.") in p["needs"][0]["text"]
    # A cost the case does not convert, alone or beside one it does: no such promise.
    for fields in (["marginal_cost"], ["marginal_cost", "overnight_cost"], []):
        assert T.money_needs({2020: "EUR"}, 2025, fields=fields)[0][0]["disclosure"] == (
            "2020 EUR price data, read as 2025 money: not adjusted for inflation.")
    with pytest.raises(HTTPException) as exc:
        T.require_confirmed(p)
    assert exc.value.detail["error_kind"] == "table_confirmation_needed"

    cards, result, _ = _dispatch(grid, "apply_equipment_mapping", {
        "upload_id": uid, "component_class": "StorageUnit", "name_column": "name", "columns": columns,
        "currency": "EUR", "money_year": 2025, "source_sha256": bare["source"]["sha256"]})
    typed = {r["field"]: r for r in cards[0]["edit_card"]["rows"] if r["role"] == "typed"}
    assert "money" not in typed["inv_energy_lifetime"]
    assert typed["inv_energy_overnight"]["money"] == {"currency": "EUR", "money_year": 2025}
    stamp = provenance.get(PyPSAService.get_network(), "StorageUnit", "Battery")["inv_energy_overnight"]
    assert (stamp["currency"], stamp["currency_year"]) == ("EUR", 2025)



def test_et11_the_http_apply_refuses_a_card_that_is_not_current(client, grid):
    """The UI's apply (its preview route arrives with the manual-mapping form) needs the
    digest of the card the user saw; any other refuses and writes nothing."""
    n = PyPSAService.get_network()
    _, args = _args(_csv(LINES))
    r = client.post("/api/network/equipment_table/apply", json={**args, "digest": "f" * 64})
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "edit_preview_stale", r.text
    assert n.lines.at["L1", "s_nom"] == 300 and n.lines.at["L2", "x"] == 8.0


def test_et12_the_live_loop_writes_only_what_the_copy_accepted_and_refuses_a_moved_network(grid):
    args = {"upload_id": _csv(LINES), "component_class": "Line", "name_column": "name", "columns": LINE_COLUMNS}
    p, card = T.plan_active(args), _card(args)
    n = PyPSAService.get_network()
    n.lines.loc["L2", "x"] = 9.0  # another write after the card was shown
    with pytest.raises(HTTPException) as exc:
        T.apply(p, card, approved_by=None)
    assert exc.value.status_code == 409 and exc.value.detail["error_kind"] == "edit_preview_stale"
    assert n.lines.at["L1", "s_nom"] == 300  # nothing written, not even the unmoved asset

    n.lines.loc["L2", "x"] = 8.0
    fewer = {**card, "rows": [r for r in card["rows"] if (r["name"], r.get("field")) != ("L2", "x")]}
    with pytest.raises(HTTPException) as exc:
        T.apply(p, fewer, approved_by=None)
    assert exc.value.detail["error_kind"] == "edit_preview_stale"
    assert n.lines.at["L1", "s_nom"] == 300


def test_et13_one_undo_through_the_http_route_reverts_the_whole_batch(client, grid, session_ctx):
    from tests.test_chat_tools_dispatch import _bound_to

    def lines():
        rows = {ln["name"]: ln for ln in client.get("/api/network/lines").json()}
        return rows["L1"]["s_nom"], rows["L1"]["x"], rows["L2"]["s_nom"], rows["L2"]["x"]

    # A saved project the client's session owns, as a real user's apply runs on.
    assert client.post("/api/projects/P", params={"force": True, "rebind": True}).status_code == 200
    with _bound_to(session_ctx(client)):
        _, args = _args(_csv(LINES))
        digest = _card(args)["digest"]
    r = client.post("/api/network/equipment_table/apply", json={**args, "digest": digest})
    assert r.status_code == 200, r.text
    assert r.json()["written"] == {"L1": {"s_nom": 500, "x": 10.5}, "L2": {"s_nom": 450, "x": 7.25}}
    assert r.json()["receipt"]["outcome"] == "verified"
    assert lines() == (500, 10.5, 450, 7.25)
    assert client.get("/api/network/undo/info").json()["depth"] == 1  # one snapshot for the batch

    assert client.post("/api/network/undo").status_code == 200
    assert lines() == (300, 12.1, 200, 8.0)


def _xlsx_bytes(parts: dict[str, bytes], method=None) -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method or zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_et14_a_zip_bomb_or_a_doctype_refuses_before_openpyxl_opens_it(grid, monkeypatch):
    import openpyxl

    opened = []
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: opened.append(1) or (_ for _ in ()).throw(
        AssertionError("openpyxl opened an unsafe workbook")))
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    columns = {"rating": {"field": "s_nom", "unit": "MVA"}}

    bomb = upload_service.add_upload("P", _xlsx_bytes({"xl/worksheets/sheet1.xml": b"\0" * (8 * 1024 * 1024)}),
                                     "bomb.xlsx", mime).file_id
    with pytest.raises(HTTPException) as exc:
        chat_tools.preview_equipment_mapping(bomb, "Line", "name", columns)
    assert exc.value.detail["error_kind"] == "table_unsafe"

    xxe = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><worksheet>&e;</worksheet>'
    dtd = upload_service.add_upload("P", _xlsx_bytes({"xl/worksheets/sheet1.xml": xxe}), "xxe.xlsx", mime).file_id
    with pytest.raises(HTTPException) as exc:
        chat_tools.preview_equipment_mapping(dtd, "Line", "name", columns)
    assert exc.value.detail["error_kind"] == "table_unsafe" and "DOCTYPE" in exc.value.detail["message"]

    # Any member name, and an encoding the byte scan cannot read, refuse too.
    for parts in ({"xl/worksheets/sheet1.bin": xxe},
                  {"xl/worksheets/sheet1.xml": xxe.decode().replace("1.0\"?", "1.0\" encoding=\"UTF-16\"?")
                   .encode("utf-16")},
                  {"xl/worksheets/sheet1.xml": b'<?xml version="1.0" encoding="UTF-16LE"?><worksheet/>'}):
        bad = upload_service.add_upload("P", _xlsx_bytes(parts), "x.xlsx", mime).file_id
        with pytest.raises(HTTPException) as exc:
            chat_tools.preview_equipment_mapping(bad, "Line", "name", columns)
        assert exc.value.detail["error_kind"] == "table_unsafe", parts.keys()
    assert opened == []


_SHEET = "xl/worksheets/sheet1.xml"
_CELL = b"<c><v>1</v></c>"


def _rows(*rows: bytes) -> dict[str, bytes]:
    data = b"".join(b"<row>" + r + b"</row>" for r in rows)
    return {_SHEET: b"<worksheet><sheetData>" + data + b"</sheetData></worksheet>"}


@pytest.mark.parametrize(("parts", "limit"), [
    (_rows(_CELL * 16_385), "row_cells"),
    (_rows(_CELL.replace(b"<", b"<x:").replace(b"<x:/", b"</x:") * 16_385), None),
    (_rows(*[b"<c/>" * 200] * 2_501), "cells"),
    ({_SHEET: b"<worksheet>" + b"<a/>" * 1_500_001 + b"</worksheet>"}, "elements"),
    ({"xl/sharedStrings.xml": b"<sst>" + b"<si/>" * 1_000_001 + b"</sst>"}, "texts"),
    ({"xl/sharedStrings.xml": b"<sst><si><t>" + b"a" * 20 * 1024 * 1024 + b"</t></si></sst>"}, "text_bytes"),
    ({_SHEET: b"<row " + b"".join(b"a%d = '1' " % i for i in range(50_000)) + b"/>"}, "element_attributes"),
    ({_SHEET: b"<row>" + (b"<c " + b"a='1' " * 3 + b"/>") * 199 + b"</row>" + b"<b a='1' b='2'/>" * 1_000_001}, "attributes"),
], ids=list("abcdefgh"))
def test_et14c_a_very_large_workbook_refuses_before_openpyxl_opens_it(parts, limit, monkeypatch):
    import openpyxl

    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: pytest.fail("the workbook was opened"))
    monkeypatch.setattr(T, "MAX_XLSX_RATIO", 10**6)  # the counts alone are asked here
    with pytest.raises(HTTPException) as exc:
        T._read_xlsx(_xlsx_bytes(parts), None)
    assert exc.value.detail["error_kind"] == "table_too_large"
    assert list(exc.value.detail["limits"]) == [limit or "row_cells"]
    assert "Save the one sheet as its own file." in exc.value.detail["message"]


def test_et14g_a_reader_of_larger_tables_gives_its_own_limits(monkeypatch):
    monkeypatch.setattr(T, "MAX_XLSX_RATIO", 10**6)
    blob = _xlsx_bytes(_rows(*[b"<c/>" * 200] * 2_501))
    T._check_xlsx(blob, cells=2_000_000, elements=5_000_000)
    with pytest.raises(HTTPException):
        T._check_xlsx(blob)


def test_et14d_the_counts_hold_wherever_the_file_is_cut():
    data = _rows(_CELL * 150, b'<c r="A1"><v>1</v></c>' * 150)[_SHEET]
    for step in (1, 7, 64, len(data)):
        counts, tail = T._Counts(10**6, 10**6, 10**6), b""
        counts.part(len(data))
        for at in range(0, len(data), step):
            joined = tail + data[at : at + step]
            counts.chunk(len(tail), joined)
            tail = joined[-16:]
        assert (counts.cells, counts.row, counts.elements, counts.attributes) == (300, 150, 604, 150), step


@pytest.mark.parametrize("sheet", [
    b'<row><c r="XFD1"><v>1</v></c></row>',
    b'<row r="90000000"><c r="A90000000"><v>1</v></c></row>',
    b"<row><c><v>1</v></c></row>" * 502,
], ids=list("abc"))
def test_et14e_reading_stops_at_the_first_row_past_the_limits(sheet):
    with pytest.raises(HTTPException) as exc:
        T._read_xlsx(_workbook(sheet), None)
    assert exc.value.detail["error_kind"] == "table_too_large"


def _workbook(*sheets: bytes) -> bytes:
    """A workbook of these sheets' data, without the `<dimension>` entry some programs leave out."""
    import zipfile

    book, buf, out = Workbook(), io.BytesIO(), io.BytesIO()
    for _ in sheets[1:]:
        book.create_sheet()
    book.save(buf)
    head = b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item)
            for k, sheet in enumerate(sheets, 1):
                if item.filename == f"xl/worksheets/sheet{k}.xml":
                    data = head + sheet + b"</sheetData></worksheet>"
            dst.writestr(item.filename, data)
    return out.getvalue()


@pytest.mark.parametrize("rest", [
    (b'<row r="9"><c r="NB9" s="0"/></row>',),
    (b'<row r="900"><c r="A900" s="0"/><c r="XFD900" s="0"/></row>',),
    (b"", b"<row>" + _CELL * 366 + b"</row>"),
    (b"", b"<row>" + _CELL * 8_760 + b"</row>"),
], ids=list("abcd"))
def test_et14h_what_lies_beside_a_table_does_not_refuse_it(rest):
    table = b"<row>" + _CELL * 2 + b"</row>"
    _, _, headers, rows = T._read_xlsx(_workbook(table * 3 + rest[0], *rest[1:]), None)
    assert headers == ["1", "1"] or headers[:2] == ["1", "1"] and not any(headers[2:])
    assert len(rows) == 2


@pytest.mark.parametrize("sheet", [
    b'<row><c r="NB1" s="0"/></row><row r="2"><c r="A2"><v>1</v></c></row>',
    b"".join(b'<row r="%d"><c r="XFD%d" s="0"/></row>' % (r, r) for r in range(1, 1_300)),
], ids=list("ab"))
def test_et14i_a_wide_row_above_the_last_one_counts(sheet):
    with pytest.raises(HTTPException) as exc:
        T._read_xlsx(_workbook(sheet), None)
    assert exc.value.detail["error_kind"] == "table_too_large"


def test_et14f_a_table_with_formatted_blank_rows_below_is_read():
    book = Workbook()
    sheet = book.active
    for r in range(1, 402):
        for c in range(1, 5):
            sheet.cell(r, c, r * c)
    for r in range(402, 5_000):
        sheet.cell(r, 1).number_format = "0.00"
    buf = io.BytesIO()
    book.save(buf)
    _, _, headers, rows = T._read_xlsx(buf.getvalue(), None)
    assert headers == ["1", "2", "3", "4"] and len(rows) == 400 and rows[-1][3]["raw"] == 1604


def test_et14b_a_malformed_sheet_refuses_as_unreadable_not_a_server_error(grid):
    import zipfile

    buf = io.BytesIO()
    wb = Workbook()
    wb.active.title = "Lines"
    wb.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item)
            dst.writestr(item, b"<worksheet><sheetData><row" if item.filename.endswith("sheet1.xml") else data)
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    uid = upload_service.add_upload("P", out.getvalue(), "broken.xlsx", mime).file_id
    with pytest.raises(HTTPException) as exc:
        chat_tools.preview_equipment_mapping(uid, "Line", "name", {"rating": {"field": "s_nom", "unit": "MVA"}})
    assert exc.value.detail["error_kind"] == "unreadable_table"


def test_et15_time_series_fields_stay_out_and_static_or_series_fields_are_static(grid):
    import pandas as pd

    out = chat_tools.preview_equipment_mapping(_csv("name,flow\nL1,5\n"), "Line", "name",
                                               {"flow": {"field": "p0", "unit": "MW"}})
    assert out["cells"] == [] and out["unmapped"][0]["kind"] == "time_series_not_supported_here"

    n = PyPSAService.get_network()
    n.lines_t.s_max_pu = pd.DataFrame({"L2": [0.5, 0.6]}, index=n.snapshots)
    out = chat_tools.preview_equipment_mapping(_csv("name,smax\nL1,0.9\nL2,0.9\n"), "Line", "name",
                                               {"smax": {"field": "s_max_pu", "unit": "per unit"}})
    assert [(c["name"], c["value"]) for c in out["cells"]] == [("L1", 0.9)]
    assert [(u["name"], u["kind"]) for u in out["unmapped"]] == [("L2", "time_series_not_supported_here")]

    eff = chat_tools.preview_equipment_mapping(_csv("name,eff\nBattery,90\n", "b.csv"), "StorageUnit", "name",
                                               {"eff": {"field": "efficiency_store", "unit": "%"}})
    assert [(c["field"], c["value"]) for c in eff["cells"]] == [("efficiency_store", 0.9)]


def test_et16_the_digest_binds_the_source_cell_not_its_raw_text(grid):
    plain = _csv("name,rating\nL1,500\n")
    padded = _csv("name,rating\nL1,500.0\n")
    args = {"component_class": "Line", "name_column": "name", "columns": {"rating": {"field": "s_nom", "unit": "MVA"}}}
    a, b = _card({**args, "upload_id": plain}), _card({**args, "upload_id": padded})
    typed = [r for r in a["rows"] if r["role"] == "typed"]
    assert typed[0]["source"]["raw"] == "500"  # the card still shows it
    # Different bytes and upload: the cell's lineage differs, so the digest does.
    assert a["digest"] != b["digest"]
    from harness import edit_card

    same_cell = {**a, "rows": [{**r, "source": {**r["source"], "raw": "500.000"}} if r.get("source") else r
                               for r in a["rows"]]}
    assert edit_card._digest(same_cell) == a["digest"]
    moved = {**a, "rows": [{**r, "source": {**r["source"], "cell": "B9"}} if r.get("source") else r
                           for r in a["rows"]]}
    assert edit_card._digest(moved) != a["digest"]


def test_et17_the_route_is_gated_undo_captured_and_refuses_anonymous_callers(anon_client, grid):
    import main

    path = "/api/network/equipment_table/apply"
    assert any(path.startswith(p) for p in main._FOREIGN_LOCK_GATE_PREFIXES)
    assert any(path.startswith(p) for p in main._UNDO_PREFIXES) and path not in main._UNDO_EXCLUDE
    gated = chat_tools._lock_gated_tool_names()
    assert "apply_equipment_mapping" in gated and "apply_equipment_mapping" in chat_tools.UNDO_CAPTURED_TOOLS
    assert "preview_equipment_mapping" not in chat_tools.UNDO_CAPTURED_TOOLS

    _, args = _args(_csv(LINES))
    r = anon_client.post(path, json={**args, "digest": "f" * 64})
    assert r.status_code == 401
    assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 300


def test_et18_the_card_bound_counts_changed_cells_and_long_gap_lists_are_counted(grid, monkeypatch):
    monkeypatch.setattr(T, "MAX_CARD_CELLS", 3)
    monkeypatch.setattr(T, "MAX_LISTED_GAPS", 2)
    # Four mapped cells, two of them already equal to the network: two change.
    same = _csv("name,rating,reactance\nL1,300,12.1\nL2,450,7.25\nL7,1,1\nL8,1,1\nL9,1,1\n")
    out = chat_tools.preview_equipment_mapping(same, "Line", "name", LINE_COLUMNS)
    assert (out["changed_cells"], out["unchanged_cells"]) == (2, 2)
    assert [(c["name"], c["field"]) for c in out["cells"]] == [("L2", "s_nom"), ("L2", "x")]
    assert len(out["unmapped"]) == 2 and out["unmapped_total"] == 3
    assert out["unmapped_by_kind"] == {"component_not_found": 3}

    card = _card({"upload_id": same, "component_class": "Line", "name_column": "name", "columns": LINE_COLUMNS})
    gaps = [r for r in card["rows"] if r.get("gap")]
    assert len(gaps) == 2 and any("1 more cells are left out" in str(r) for r in card["rows"])

    with pytest.raises(HTTPException) as exc:
        chat_tools.preview_equipment_mapping(_csv(LINES), "Line", "name", LINE_COLUMNS)
    assert exc.value.detail["error_kind"] == "mapping_too_large"


# ── The manual-mapping form (data-to-model PR-2) ────────────────────────────


def test_et19_the_form_preview_is_a_read_and_its_card_is_the_one_the_apply_accepts(client, grid, session_ctx):
    import main
    from tests.test_chat_tools_dispatch import _bound_to

    path = "/api/equipment_table/preview"
    # Outside every write prefix: no undo snapshot, no edit-counter bump, no results cleared.
    for prefixes in (main._UNDO_PREFIXES, main._DISPATCH_INVALIDATE_PREFIXES, main._STUDY_EDIT_PREFIXES):
        assert not any(path.startswith(p) for p in prefixes)
    assert client.post("/api/projects/P", params={"force": True, "rebind": True}).status_code == 200
    with _bound_to(session_ctx(client)):
        uid = _csv(LINES)
    depth = client.get("/api/network/undo/info").json()["depth"]
    with _bound_to(session_ctx(client)):
        revision = PyPSAService.get_active_context().network_revision

    table = client.post(path, json={"upload_id": uid})
    assert table.status_code == 200, table.text
    body = table.json()
    assert body["table"]["headers"] == ["name", "rating", "reactance"] and body["table"]["row_count"] == 2
    assert body["table"]["rows"][1] == {"row": 3, "cells": {"name": "L2", "rating": "450", "reactance": "7.25"}}
    assert "fields" not in body and "card" not in body

    fields = client.post(path, json={"upload_id": uid, "component_class": "Line"}).json()["fields"]
    by = {f["field"]: f for f in fields}
    assert by["s_nom"]["units"][0] == "MVA" and by["x"]["units"] == ["Ohm"]
    assert "x_pu" not in by and "bus0" not in by  # derived and non-numeric fields take no column

    mapped = client.post(path, json={"upload_id": uid, "component_class": "Line", "name_column": "name",
                                     "columns": LINE_COLUMNS}).json()
    assert mapped["plan"]["changed_cells"] == 4 and mapped["plan"]["unmapped"] == []
    card = mapped["card"]
    assert {(r["name"], r["field"]) for r in card["rows"] if r["role"] == "typed"} == {
        ("L1", "s_nom"), ("L1", "x"), ("L2", "s_nom"), ("L2", "x")}
    assert card["section"]["id"] == "connection"  # the form ends on "Open Connection & grid"
    assert client.get("/api/network/undo/info").json()["depth"] == depth
    with _bound_to(session_ctx(client)):
        assert PyPSAService.get_active_context().network_revision == revision
        assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 300

    r = client.post("/api/network/equipment_table/apply", json={
        "upload_id": uid, "component_class": "Line", "name_column": "name", "columns": LINE_COLUMNS,
        "source_sha256": mapped["table"]["source"]["sha256"], "digest": card["digest"]})
    assert r.status_code == 200, r.text
    assert r.json()["receipt"]["outcome"] == "verified" and r.json()["receipt"]["digest"] == card["digest"]


def test_et20_the_form_preview_says_what_is_missing_instead_of_a_card(client, grid, session_ctx):
    from tests.test_chat_tools_dispatch import _bound_to

    assert client.post("/api/projects/P", params={"force": True, "rebind": True}).status_code == 200
    with _bound_to(session_ctx(client)):
        uid = _csv("name,energy cost\nBattery,150\n", "battery.csv")
    path = "/api/equipment_table/preview"
    fields = {f["field"]: f for f in client.post(path, json={"upload_id": uid, "component_class": "StorageUnit"})
              .json()["fields"]}
    assert fields["inv_energy_overnight"]["currency"] == "EUR"
    columns = {"energy cost": {"field": "inv_energy_overnight", "unit": "EUR/kWh"}}
    bare = client.post(path, json={"upload_id": uid, "component_class": "StorageUnit", "name_column": "name",
                                   "columns": columns}).json()
    assert bare["card"] is None and bare["plan"]["unmapped"][0]["kind"] == "money_basis_missing"
    same = client.post(path, json={"upload_id": uid, "component_class": "Line", "name_column": "name",
                                   "columns": {"energy cost": {"field": "s_nom", "unit": "MVA"}}}).json()
    assert same["card"] is None and same["plan"]["unmapped_by_kind"] == {"component_not_found": 1}


def test_et21_the_in_lock_check_compares_each_written_value_with_the_card_new(grid):
    args = {"upload_id": _csv(LINES), "component_class": "Line", "name_column": "name", "columns": LINE_COLUMNS}
    p, card = T.plan_active(args), _card(args)
    other = {**card, "rows": [{**r, "new": 999} if (r["name"], r.get("field")) == ("L2", "x") else r
                              for r in card["rows"]]}
    with pytest.raises(HTTPException) as exc:
        T.apply(p, other, approved_by=None)
    assert exc.value.status_code == 409 and exc.value.detail["error_kind"] == "edit_preview_stale"
    n = PyPSAService.get_network()
    assert n.lines.at["L1", "s_nom"] == 300 and n.lines.at["L2", "x"] == 8.0


def test_et22_the_chat_apply_carries_the_approved_digest(grid):
    from harness import edit_card

    _, args = _args(_csv(LINES))
    # Outside a confirmed turn there is no approved card: refused, nothing written.
    with pytest.raises(HTTPException) as exc:
        chat_tools.apply_equipment_mapping(**args)
    assert exc.value.detail["error_kind"] == "edit_preview_stale"
    with edit_card.approved("f" * 64), pytest.raises(HTTPException) as exc:
        chat_tools.apply_equipment_mapping(**args)
    assert exc.value.detail["error_kind"] == "edit_preview_stale"
    assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 300

    with edit_card.approved(_card({k: v for k, v in args.items() if k != "source_sha256"})["digest"]):
        out = chat_tools.apply_equipment_mapping(**args)
    assert out["written"] == {"L1": {"s_nom": 500, "x": 10.5}, "L2": {"s_nom": 450, "x": 7.25}}


def test_et23_the_real_dispatch_hands_the_clicked_card_digest_to_the_route(grid, monkeypatch):
    from harness import edit_card
    from routers import network_equipment_table as R

    seen = []
    real = R.apply_equipment_mapping

    def spy(body, user=None):
        seen.append(body.digest)
        return real(body, user)

    monkeypatch.setattr(R, "apply_equipment_mapping", spy)
    _, args = _args(_csv(LINES))
    cards, result, _ = _dispatch(grid, "apply_equipment_mapping", args)
    assert seen == [cards[0]["edit_card"]["digest"]]
    assert result["_edit_receipt"]["outcome"] == "verified"
    assert edit_card.approved_digest() is None  # reset after the handler


def test_raw_names_1_left_out_rows_read_in_words(grid):
    """RAW-NAMES-1: a left-out row names the class in lower case and the asset in curly quotes."""
    uid = _csv("name,rating\nL9,1\nL2,5\nL2,6\n")
    out = chat_tools.preview_equipment_mapping(uid, "Line", "name", {"rating": {"field": "s_nom", "unit": "MVA"}})
    messages = sorted(u["message"] for u in out["unmapped"])
    assert "No line named \u201cL9\u201d." in messages
    assert "\u201cL2\u201d appears on 2 rows; none of them is mapped." in messages
    assert not any("'" in m for m in messages)
