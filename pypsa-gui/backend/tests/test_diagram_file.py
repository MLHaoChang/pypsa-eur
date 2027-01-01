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


def _vertex(ident, label, x, y, w, h, style=""):
    return f'<mxCell id="{ident}" value="{label}" style="{style}" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'


def _edge(ident, source, target, *, label="", sx=None, sy=None, tx=None, ty=None):
    src = f' source="{source}"' if source else ""
    dst = f' target="{target}"' if target else ""
    points = "".join(
        f'<mxPoint x="{x}" y="{y}" as="{name}"/>'
        for name, x, y in (("sourcePoint", sx, sy), ("targetPoint", tx, ty))
        if x is not None and y is not None
    )
    return f'<mxCell id="{ident}" value="{label}" edge="1" parent="1"{src}{dst}><mxGeometry relative="1" as="geometry">{points}</mxGeometry></mxCell>'


CELLS = "".join(
    [
        _vertex("g", "Grid", 0, 100, 60, 40),
        _vertex("t", "Transformer TR1", 120, 100, 60, 40),
        _vertex("b", "Busbar B1", 240, 100, 100, 20),
        _vertex("l", "Load L1", 400, 100, 60, 40),
        _vertex("bat", "Battery B1 4 h", 240, 220, 60, 40),
        _vertex("sol", "Solar PV1 25 MW", 400, 220, 60, 40),
        _edge("e1", "g", "t"),
        _edge("e2", "t", "b"),
        _edge("e3", "b", "l"),
        _edge("e4", "b", "bat"),
        _edge("e5", "b", "sol"),
    ]
)


def _plain(cells: str = CELLS) -> bytes:
    page = _page(cells)
    return f'<mxfile><diagram id="p1" name="Page 1">{page}</diagram></mxfile>'.encode()


def _packed(cells: str = CELLS) -> bytes:
    page = _page(cells).encode()
    compressed = zlib.compressobj(wbits=-15)
    data = (
        compressed.compress(urllib.parse.quote_from_bytes(page).encode())
        + compressed.flush()
    )
    encoded = base64.b64encode(data).decode()
    return (
        f'<mxfile><diagram id="p1" name="Page 1">{encoded}</diagram></mxfile>'.encode()
    )


def _propose(cells):
    return df.propose(df.read_drawing(_plain(cells), "x.drawio"))


def test_six_unit_five_link_diagram_and_plain_packed_equivalence():
    plain = df.read_drawing(_plain(), "grid.drawio")
    packed = df.read_drawing(_packed(), "grid.drawio")
    assert plain == packed
    result = df.propose(plain)
    assert {u["id"] for u in result["units"]} == {"g", "t", "b", "l", "bat", "sol"}
    assert len(result["connections"]) == 5
    assert not result["open"]
    assert {u["kind"] for u in result["units"]} == {
        "grid",
        "transformer",
        "busbar",
        "load",
        "battery",
        "solar",
    }


def test_loose_end_and_missing_endpoint_are_open_not_guessed():
    cells = _vertex("box", "Load", 0, 0, 30, 30) + _edge("loose", "box", None)
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert not result["connections"]
    assert any(item.get("id") == "loose" for item in result["open"])
    loop = _propose(_vertex("a", "Grid", 0, 0, 20, 20) + _edge("loop", "a", "a"))
    assert not loop["connections"] and any(
        item.get("id") == "loop" for item in loop["open"]
    )


def test_ambiguous_kind_is_unknown_with_candidates():
    drawing = df.read_drawing(
        _plain(_vertex("x", "Solar battery", 0, 0, 20, 20)), "x.drawio"
    )
    unit = df.propose(drawing)["units"][0]
    assert unit["kind"] == "unknown"
    assert set(unit["candidates"]) == {"solar", "battery"}
    fallback = _propose(_vertex("n", "Station X", 0, 0, 20, 20, "shape=transformer"))[
        "units"
    ][0]
    assert fallback["kind"] == "transformer" and fallback["why"] == "shape name"


def test_values_preserve_original_unit_and_count_contract():
    drawing = df.read_drawing(
        _plain(
            _vertex(
                "x", "Storage 3 x 2.5 MW, 4 h; 110/20 kV, 5 mWh, 2 MVA", 0, 0, 20, 20
            )
        ),
        "x.drawio",
    )
    values = df.propose(drawing)["values"]
    assert {v["unit_text"] for v in values} == {"MW", "h", "kV", "mWh", "MVA"}
    assert next(v for v in values if v["unit_text"] == "MW")["value"] == "3 x 2.5"
    assert "7.5" not in json.dumps(values)
    assert next(v for v in values if v["unit_text"] == "mWh")["quantity"] == "energy"


@pytest.mark.parametrize(
    "blob,name",
    [
        (b"", "x.drawio"),
        (b"<mxfile>", "x.drawio"),
        (b"random", "x.drawio"),
        (b"<mxfile><diagram/></mxfile>", "x.txt"),
        (
            b'<!DOCTYPE mxfile><mxfile><diagram name="Page 1"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>',
            "x.drawio",
        ),
    ],
)
def test_bad_or_wrong_xml_has_one_fixed_refusal(blob, name):
    with pytest.raises(df.DiagramFileError) as err:
        df.read_drawing(blob, name)
    assert str(err.value) == df.REFUSAL
    assert "ParseError" not in str(err.value) and "path" not in str(err.value)


@pytest.mark.parametrize("file_cap,blob", [(True, _plain()), (False, _packed())])
def test_file_and_unpack_limits_are_enforced(monkeypatch, file_cap, blob):
    monkeypatch.setattr(
        df,
        "MAX_FILE_BYTES" if file_cap else "MAX_UNPACKED_BYTES",
        8 if file_cap else 128,
    )
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(blob, "x.drawio")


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
    nan = '<mxCell id="n" value="Load" vertex="1" parent="1"><mxGeometry x="NaN" y="0" width="4" height="4" as="geometry"/></mxCell>'
    assert _propose(nan)["open"]


def test_busbar_box_with_six_explicit_line_ends_keeps_all_connections():
    cells = _vertex("bar", "Busbar", 100, 100, 200, 20)
    cells += "".join(
        _vertex(f"u{i}", f"Load {i}", 350, 70 + i * 30, 50, 20) for i in range(6)
    )
    cells += "".join(_edge(f"e{i}", "bar", f"u{i}") for i in range(6))
    result = df.propose(df.read_drawing(_plain(cells), "bus.drawio"))
    assert len(result["connections"]) == 6
    assert not result["open"]


def test_line_ending_on_another_line_with_two_anchors_is_a_junction():
    cells = (
        _vertex("a", "Grid", 0, 0, 20, 20)
        + _vertex("b", "Load B", 100, 0, 20, 20)
        + _edge("e1", "a", "e2")
        + _edge("e2", "b", "a")
    )
    result = df.propose(df.read_drawing(_plain(cells), "joint.drawio"))
    assert {(c["from"], c["to"]) for c in result["connections"]} == {("a", "b")}


def test_junction_with_three_anchors_is_left_open():
    cells = (
        _vertex("a", "Grid", 0, 0, 20, 20)
        + _vertex("b", "Load B", 100, 0, 20, 20)
        + _vertex("c", "Load C", 200, 0, 20, 20)
        + _edge("e1", "a", "e2")
        + _edge("e2", "b", "c")
    )
    result = df.propose(df.read_drawing(_plain(cells), "joint.drawio"))
    assert not result["connections"]
    assert {item["id"] for item in result["open"]} == {"e1", "e2"}


def test_duplicate_labels_remain_distinct_authoritative_ids():
    cells = _vertex("b1", "Busbar", 0, 0, 20, 20) + _vertex(
        "b2", "Busbar", 50, 0, 20, 20
    )
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert [item["id"] for item in result["units"]] == ["b1", "b2"]


def test_page_and_aggregate_part_limits(monkeypatch):
    monkeypatch.setattr(df, "MAX_PAGES", 1)
    two_pages = b'<mxfile><diagram name="a"><mxGraphModel><root/></mxGraphModel></diagram><diagram name="b"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>'
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two_pages, "x.drawio")
    monkeypatch.setattr(df, "MAX_PAGES", 20)
    monkeypatch.setattr(df, "MAX_PARTS", 5)
    packed = _packed(_vertex("a", "Load A", 0, 0, 10, 10))
    payload = packed[
        packed.index(b">", packed.index(b"<diagram")) + 1 : packed.index(b"</diagram>")
    ]
    two = (
        b'<mxfile><diagram name="one">'
        + payload
        + b'</diagram><diagram name="two">'
        + payload
        + b"</diagram></mxfile>"
    )
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two, "x.drawio")


def test_xml_depth_limit_stops_a_small_nested_input(monkeypatch):
    monkeypatch.setattr(df, "MAX_XML_DEPTH", 8)
    nested = b"<mxfile>" + b"<a>" * 10 + b"x" + b"</a>" * 10 + b"</mxfile>"
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(nested, "x.drawio")


def test_coordinate_only_free_endpoint_inside_box_stays_open():
    cells = _vertex("box", "Load", 0, 0, 40, 40) + _vertex(
        "other", "Grid", 100, 0, 40, 40
    )
    cells += _edge("free", None, "other", sx=20, sy=20)
    result = df.propose(df.read_drawing(_plain(cells), "x.drawio"))
    assert not result["connections"]
    assert any(item.get("id") == "free" for item in result["open"])


def test_child_before_parent_gets_same_offset_and_immediate_container():
    child = _vertex("child", "Battery", 10, 20, 40, 30).replace(
        'parent="1"', 'parent="grp"'
    )
    parent = _vertex("grp", "Container", 100, 200, 300, 300, "group")
    drawing = df.read_drawing(_plain(child + parent), "g.drawio")
    shape = next(s for s in drawing.pages[0].shapes if s.id == "child")
    assert (shape.x, shape.y, shape.inside) == (110, 220, "Container")
    assert "Container" in df.propose(drawing)["units"][0]["place"]


def test_parent_cycle_is_open():
    first = _vertex("a", "Battery A", 10, 10, 20, 20).replace(
        'parent="1"', 'parent="b"'
    )
    second = _vertex("b", "Battery B", 20, 20, 20, 20).replace(
        'parent="1"', 'parent="a"'
    )
    result = df.propose(df.read_drawing(_plain(first + second), "x.drawio"))
    assert not result["units"]
    assert {item["id"] for item in result["open"]} == {"a", "b"}
