"""Contracts for the pure draw.io reader and proposal builder."""
from __future__ import annotations

import base64
import json
import urllib.parse
import zlib

import pytest

from services import diagram_file as df


def _page(cells: str) -> str:
    return f'<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>{cells}</root></mxGraphModel>'


def _vertex(ident: str, label: str, x: float, y: float, w: float, h: float,
            style: str = "") -> str:
    return (f'<mxCell id="{ident}" value="{label}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
            '</mxCell>')


def _edge(ident: str, source: str | None, target: str | None, *, label: str = "",
          sx: float | None = None, sy: float | None = None,
          tx: float | None = None, ty: float | None = None) -> str:
    src = f' source="{source}"' if source else ""
    dst = f' target="{target}"' if target else ""
    pts = ""
    if sx is not None and sy is not None:
        pts += f'<mxPoint x="{sx}" y="{sy}" as="sourcePoint"/>'
    if tx is not None and ty is not None:
        pts += f'<mxPoint x="{tx}" y="{ty}" as="targetPoint"/>'
    return (f'<mxCell id="{ident}" value="{label}" edge="1" parent="1"{src}{dst}>'
            f'<mxGeometry relative="1" as="geometry">{pts}</mxGeometry></mxCell>')


CELLS = "".join([
    _vertex("g", "Grid", 0, 100, 60, 40),
    _vertex("t", "Transformer TR1", 120, 100, 60, 40),
    _vertex("b", "Busbar B1", 240, 100, 100, 20),
    _vertex("l", "Load L1", 400, 100, 60, 40),
    _vertex("bat", "Battery B1 4 h", 240, 220, 60, 40),
    _vertex("sol", "Solar PV1 25 MW", 400, 220, 60, 40),
    _edge("e1", "g", "t"), _edge("e2", "t", "b"),
    _edge("e3", "b", "l"), _edge("e4", "b", "bat"), _edge("e5", "b", "sol"),
])


def _plain(cells: str = CELLS) -> bytes:
    page = _page(cells)
    return f'<mxfile><diagram id="p1" name="Page 1">{page}</diagram></mxfile>'.encode()


def _packed(cells: str = CELLS) -> bytes:
    page = _page(cells).encode()
    compressed = zlib.compressobj(wbits=-15)
    data = compressed.compress(urllib.parse.quote_from_bytes(page).encode()) + compressed.flush()
    encoded = base64.b64encode(data).decode()
    return f'<mxfile><diagram id="p1" name="Page 1">{encoded}</diagram></mxfile>'.encode()


def test_six_unit_five_link_diagram_and_plain_packed_equivalence():
    plain = df.read_drawing(_plain(), "grid.drawio")
    packed = df.read_drawing(_packed(), "grid.drawio")
    assert plain == packed
    result = df.propose(plain)
    assert {u["id"] for u in result["units"]} == {"g", "t", "b", "l", "bat", "sol"}
    assert len(result["connections"]) == 5
    assert not result["open"]
    assert {u["kind"] for u in result["units"]} == {
        "grid", "transformer", "busbar", "load", "battery", "solar"}


def test_group_offset_is_included_in_child_place():
    cells = (_vertex("grp", "Container", 100, 200, 300, 300, "group") +
             _vertex("child", "Battery", 10, 20, 40, 30) +
             _edge("line", "child", "bus"))
    # The child has a local position relative to a parent group; its global place is retained.
    drawing = df.read_drawing(_plain(cells.replace('id="child" value="Battery" style="" vertex="1" parent="1">', 'id="child" value="Battery" style="" vertex="1" parent="grp">')), "g.drawio")
    child = next(s for s in drawing.pages[0].shapes if s.id == "child")
    assert (child.x, child.y) == (110, 220)
    assert "Container" in child.inside


def test_loose_end_and_missing_endpoint_are_open_not_guessed():
    cells = _vertex("box", "Load", 0, 0, 30, 30) + _edge("loose", "box", None)
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert not result["connections"]
    assert any(item.get("id") == "loose" for item in result["open"])


def test_ambiguous_kind_is_unknown_with_candidates():
    drawing = df.read_drawing(_plain(_vertex("x", "Solar battery", 0, 0, 20, 20)), "x.drawio")
    unit = df.propose(drawing)["units"][0]
    assert unit["kind"] == "unknown"
    assert set(unit["candidates"]) == {"solar", "battery"}


def test_values_preserve_original_unit_and_count_contract():
    drawing = df.read_drawing(_plain(_vertex("x", "Storage 3 x 2.5 MW, 4 h; 110/20 kV", 0, 0, 20, 20)), "x.drawio")
    values = df.propose(drawing)["values"]
    assert {v["unit_text"] for v in values} == {"MW", "h", "kV"}
    assert next(v for v in values if v["unit_text"] == "MW")["value"] == "3 x 2.5"
    assert "7.5" not in json.dumps(values)


@pytest.mark.parametrize("blob,name", [
    (b"", "x.drawio"), (b"<mxfile>", "x.drawio"), (b"random", "x.drawio"),
    (b"<mxfile><diagram/></mxfile>", "x.txt"),
    (b'<!DOCTYPE mxfile><mxfile/>', "x.drawio"),
])
def test_bad_or_wrong_xml_has_one_fixed_refusal(blob, name):
    with pytest.raises(df.DiagramFileError) as err:
        df.read_drawing(blob, name)
    assert str(err.value) == df.REFUSAL
    assert "ParseError" not in str(err.value) and "path" not in str(err.value)


def test_small_file_cap_is_enforced_before_parsing(monkeypatch):
    monkeypatch.setattr(df, "MAX_FILE_BYTES", 8)
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(_plain(), "x.drawio")


def test_unpack_limit_counts_decoded_packed_page(monkeypatch):
    monkeypatch.setattr(df, "MAX_UNPACKED_BYTES", 128)
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(_packed(), "x.drawio")


def test_empty_page_and_page_without_lines_are_valid():
    blob = b'<mxfile><diagram name="Empty"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>'
    drawing = df.read_drawing(blob, "x.drawio")
    result = df.propose(drawing)
    assert result["units"] == result["connections"] == result["values"] == []
    assert result["open"] == []


def test_nonfinite_and_negative_geometry_is_open():
    cell = '<mxCell id="x" value="Load" vertex="1" parent="1"><mxGeometry x="1e308" y="0" width="-2" height="4" as="geometry"/></mxCell>'
    result = df.propose(df.read_drawing(_plain(cell), "x.drawio"))
    assert not result["units"]
    assert result["open"]


def test_result_is_finite_json_safe_and_bounded():
    result = df.propose(df.read_drawing(_plain(), "x.drawio"))
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    assert len(encoded) < 1_000_000
    assert b"\\ud800" not in encoded


def test_busbar_box_with_six_explicit_line_ends_keeps_all_connections():
    cells = _vertex("bar", "Busbar", 100, 100, 200, 20)
    cells += "".join(_vertex(f"u{i}", f"Load {i}", 350, 70 + i * 30, 50, 20) for i in range(6))
    cells += "".join(_edge(f"e{i}", None, f"u{i}", sx=110 + i * 30, sy=110,
                           tx=350, ty=80 + i * 30) for i in range(6))
    result = df.propose(df.read_drawing(_plain(cells), "bus.drawio"))
    assert len(result["connections"]) == 6
    assert not result["open"]


def test_line_ending_on_another_line_is_a_junction():
    cells = (_vertex("a", "Grid", 0, 0, 20, 20) + _vertex("b", "Load B", 100, 0, 20, 20) +
             _vertex("c", "Load C", 200, 0, 20, 20) + _edge("e1", "a", "e2") +
             _edge("e2", "b", "c"))
    result = df.propose(df.read_drawing(_plain(cells), "joint.drawio"))
    assert {(c["from"], c["to"]) for c in result["connections"]} == {
        ("a", "b"), ("a", "c"), ("b", "c")}


def test_group_place_names_container_and_deep_group_chain_is_open():
    cells = (_vertex("grp", "Container", 100, 200, 300, 300, "group") +
             _vertex("child", "Battery", 10, 20, 40, 30) + _edge("line", "child", "bus"))
    cells = cells.replace('id="child" value="Battery" style="" vertex="1" parent="1">',
                          'id="child" value="Battery" style="" vertex="1" parent="grp">')
    result = df.propose(df.read_drawing(_plain(cells), "g.drawio"))
    assert "Container" in result["units"][0]["place"]
    assert (next(s for s in df.read_drawing(_plain(cells), "g.drawio").pages[0].shapes
                 if s.id == "child").x) == 110


def test_ratio_and_count_values_remain_as_written():
    text = "Storage 3 x 2.5 MW, 110/20 kV"
    vals = df.propose(df.read_drawing(_plain(_vertex("x", text, 0, 0, 20, 20)), "x.drawio"))["values"]
    assert any(v["value"] == "3 x 2.5" and v["unit_text"] == "MW" for v in vals)
    assert any(v["value"] == "110/20" and v["unit_text"] == "kV" for v in vals)


@pytest.mark.parametrize("bad", [10**400, None, {}, "not bytes"])
def test_wrong_python_input_type_is_fixed_refusal(bad):
    with pytest.raises(df.DiagramFileError) as err:
        df.read_drawing(bad, "x.drawio")
    assert str(err.value) == df.REFUSAL


def test_nan_geometry_and_half_surrogate_are_refused_or_open_without_leaking():
    cell = '<mxCell id="x" value="Load" vertex="1" parent="1"><mxGeometry x="NaN" y="0" width="4" height="4" as="geometry"/></mxCell>'
    result = df.propose(df.read_drawing(_plain(cell), "x.drawio"))
    assert not result["units"] and result["open"]
    with pytest.raises(df.DiagramFileError) as err:
        df.read_drawing(b'<mxfile><diagram name="\xed\xa0\x80"/></mxfile>', "x.drawio")
    assert str(err.value) == df.REFUSAL


def test_duplicate_labels_remain_distinct_authoritative_ids():
    cells = _vertex("b1", "Busbar", 0, 0, 20, 20) + _vertex("b2", "Busbar", 50, 0, 20, 20)
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert [item["id"] for item in result["units"]] == ["b1", "b2"]


def test_page_count_and_part_count_small_limits(monkeypatch):
    monkeypatch.setattr(df, "MAX_PAGES", 1)
    two_pages = b'<mxfile><diagram name="a"><mxGraphModel><root/></mxGraphModel></diagram><diagram name="b"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>'
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two_pages, "x.drawio")
    monkeypatch.setattr(df, "MAX_PAGES", 20)
    monkeypatch.setattr(df, "MAX_PARTS", 1)
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(_plain(), "x.drawio")


def test_packed_page_part_limit_counts_across_pages(monkeypatch):
    monkeypatch.setattr(df, "MAX_PARTS", 5)
    # Two valid packed pages, each with one vertex and its standard two root cells.
    packed = _packed(_vertex("a", "Load A", 0, 0, 10, 10))
    payload = packed[packed.index(b">", packed.index(b"<diagram")) + 1:packed.index(b"</diagram>")]
    two = (b'<mxfile><diagram name="one">' + payload + b'</diagram><diagram name="two">' +
           payload + b'</diagram></mxfile>')
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two, "x.drawio")


def test_text_wins_and_shape_name_is_used_only_when_text_has_no_kind():
    cells = (_vertex("one", "Wind site", 0, 0, 20, 20, "shape=transformer") +
             _vertex("two", "Station X", 40, 0, 20, 20, "shape=transformer"))
    units = df.propose(df.read_drawing(_plain(cells), "x.drawio"))["units"]
    assert units[0]["kind"] == "wind" and units[0]["why"] == "text"
    assert units[1]["kind"] == "transformer" and units[1]["why"] == "shape name"


def test_loop_is_reported_as_open_without_inventing_a_unit_connection():
    cells = _vertex("a", "Grid", 0, 0, 20, 20) + _edge("loop", "a", "a")
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert not result["connections"]
    assert any(item.get("id") == "loop" for item in result["open"])


def test_xml_depth_limit_stops_a_small_nested_input(monkeypatch):
    monkeypatch.setattr(df, "MAX_XML_DEPTH", 8)
    nested = b"<mxfile>" + b"<a>" * 10 + b"x" + b"</a>" * 10 + b"</mxfile>"
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(nested, "x.drawio")
