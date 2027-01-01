"""Contracts for the pure draw.io reader and proposal builder."""

from __future__ import annotations

import base64
import html
import json
import urllib.parse
import zlib

import pytest

from services import diagram_file as df


def _page(cells: str) -> str:
    return f'<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>{cells}</root></mxGraphModel>'


def _vertex(ident, label, x=0, y=0, w=20, h=20, style="", *, parent="1"):
    return f'<mxCell id="{ident}" value="{label}" style="{style}" vertex="1" parent="{parent}"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'


def _edge(ident, source, target, *, point=""):
    src = f' source="{source}"' if source else ""
    dst = f' target="{target}"' if target else ""
    return f'<mxCell id="{ident}" edge="1" parent="1"{src}{dst}><mxGeometry relative="1" as="geometry">{point}</mxGeometry></mxCell>'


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
    quoted = urllib.parse.quote_from_bytes(_page(cells).encode())
    data = zlib.compress(quoted.encode(), wbits=-15)
    encoded = base64.b64encode(data).decode()
    return f"<mxfile><diagram name='Page 1'>{encoded}</diagram></mxfile>".encode()


def _propose(cells):
    return df.propose(df.read_drawing(_plain(cells)))


def test_six_unit_five_link_diagram_and_plain_packed_equivalence():
    drawing = df.read_drawing(_plain())
    assert drawing == df.read_drawing(_packed())
    result = df.propose(drawing)
    assert {u["id"] for u in result["units"]} == {"g", "t", "b", "l", "bat", "sol"}
    assert len(result["connections"]) == 5
    assert not result["open"]
    kinds = "grid transformer busbar load battery solar".split()
    assert {u["kind"] for u in result["units"]} == set(kinds)


def test_loose_end_and_missing_endpoint_are_open_not_guessed():
    cells = _vertex("box", "Load", 0, 0, 30, 30) + _edge("loose", "box", None)
    result = _propose(cells)
    assert not result["connections"]
    assert any(item.get("id") == "loose" for item in result["open"])
    loop = _propose(_vertex("a", "Grid", 0, 0, 20, 20) + _edge("loop", "a", "a"))
    assert not loop["connections"]
    assert [row["id"] for row in loop["open"]] == ["loop"]


def test_ambiguous_kind_is_unknown_with_candidates():
    unit = _propose(_vertex("x", "Solar battery"))["units"][0]
    assert unit["kind"] == "unknown"
    assert set(unit["candidates"]) == {"solar", "battery"}
    units = _propose(_vertex("n", "Station X", style="shape=transformer"))["units"]
    fallback = units[0]
    assert fallback["kind"] == "transformer" and fallback["why"] == "shape name"


def test_values_preserve_original_unit_and_count_contract():
    label = "Storage 3 x 2.5 MW, 4 h; 110/20 kV, 5 mWh, 2 MVA"
    values = _propose(_vertex("x", label))["values"]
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
        (bytearray(), "x.drawio"),
        (_plain(), None),
        (_plain().replace(b"mxfile", b"unrelated"), "x.drawio"),
        (_plain().replace(b"mxGraphModel", b"unrelated"), "x.drawio"),
        (b"<mxfile><diagram/></mxfile>", "x.txt"),
        (b"<!DOCTYPE mxfile>" + _plain(), "x.drawio"),
    ],
)
def test_bad_or_wrong_xml_has_one_fixed_refusal(blob, name):
    with pytest.raises(df.DiagramFileError) as err:
        df.read_drawing(blob, name)
    assert str(err.value) == df.REFUSAL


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
    assert _propose("") == dict(units=[], connections=[], values=[], open=[])


def test_nonfinite_and_negative_geometry_is_open():
    cell = '<mxCell id="x" value="Load" vertex="1" parent="1"><mxGeometry x="1e308" y="0" width="-2" height="4" as="geometry"/></mxCell>'
    result = _propose(cell)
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
    result = _propose(cells)
    assert len(result["connections"]) == 6
    assert not result["open"]


def test_line_ending_on_another_line_with_two_anchors_is_a_junction():
    cells = (
        _vertex("a", "Grid", 0, 0, 20, 20)
        + _vertex("b", "Load B", 100, 0, 20, 20)
        + _edge("e1", "a", "e2")
        + _edge("e2", "b", "a")
    )
    result = _propose(cells)
    assert {(c["from"], c["to"]) for c in result["connections"]} == {("a", "b")}


def test_junction_with_three_anchors_is_left_open():
    cells = (
        _vertex("a", "Grid", 0, 0, 20, 20)
        + _vertex("b", "Load B", 100, 0, 20, 20)
        + _vertex("c", "Load C", 200, 0, 20, 20)
        + _edge("e1", "a", "e2")
        + _edge("e2", "b", "c")
    )
    result = _propose(cells)
    assert not result["connections"]
    assert {item["id"] for item in result["open"]} == {"e1", "e2"}


def test_duplicate_labels_remain_distinct_authoritative_ids():
    cells = _vertex("b1", "Busbar") + _vertex("b2", "Busbar", x=50)
    result = _propose(cells)
    assert [item["id"] for item in result["units"]] == ["b1", "b2"]


def test_page_and_aggregate_part_limits(monkeypatch):
    monkeypatch.setattr(df, "MAX_PAGES", 1)
    two_pages = b'<mxfile><diagram name="a"><mxGraphModel><root/></mxGraphModel></diagram><diagram name="b"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>'
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two_pages, "x.drawio")
    monkeypatch.setattr(df, "MAX_PAGES", 20)
    monkeypatch.setattr(df, "MAX_PARTS", 5)
    page = (
        _packed(_vertex("a", "Load A"))
        .removeprefix(b"<mxfile>")
        .removesuffix(b"</mxfile>")
    )
    two = b"<mxfile>" + page * 2 + b"</mxfile>"
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(two, "x.drawio")


def test_xml_depth_limit_stops_a_small_nested_input(monkeypatch):
    monkeypatch.setattr(df, "MAX_XML_DEPTH", 8)
    nested = b"<mxfile>" + b"<a>" * 10 + b"x" + b"</a>" * 10 + b"</mxfile>"
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(nested, "x.drawio")


def test_coordinate_only_free_endpoint_inside_box_stays_open():
    cells = _vertex("box", "Load", w=40, h=40) + _vertex("other", "Grid", x=100)
    point = '<mxPoint x="20" y="20" as="sourcePoint"/>'
    cells += _edge("free", None, "other", point=point)
    result = _propose(cells)
    assert not result["connections"]
    assert any(item.get("id") == "free" for item in result["open"])


def test_child_before_parent_gets_same_offset_and_immediate_container():
    child = _vertex("child", "Battery", 10, 20, 40, 30, parent="grp")
    parent = _vertex("grp", "Container", 100, 200, 300, 300, "group")
    drawing = df.read_drawing(_plain(child + parent), "g.drawio")
    shape = next(s for s in drawing.pages[0].shapes if s.id == "child")
    assert (shape.x, shape.y, shape.inside) == (110, 220, "Container")
    assert "Container" in df.propose(drawing)["units"][0]["place"]


def test_parent_cycle_is_open():
    first = _vertex("a", "Battery A", parent="b")
    second = _vertex("b", "Battery B", parent="a")
    result = df.propose(df.read_drawing(_plain(first + second), "x.drawio"))
    assert not result["units"]
    assert {item["id"] for item in result["open"]} == {"a", "b"}


def test_text_heavy_valid_page_returns_an_omission_count(monkeypatch):
    cells = "".join(
        _vertex(f"b{i}", "Battery " + "é" * 192, i, 0, 1, 1) for i in range(10)
    )
    drawing = df.read_drawing(_plain(cells))
    monkeypatch.setattr(df, "MAX_OUTPUT_BYTES", 4096)
    result = df.propose(drawing)
    assert 0 < len(result["units"]) < 10
    omitted = 10 - len(result["units"])
    assert any(f"{omitted} units" in row["reason"] for row in result["open"])
    assert len(json.dumps(result).encode()) < 4096


def test_parent_chain_over_limit_stays_open(monkeypatch):
    monkeypatch.setattr(df, "MAX_DEPTH", 2)
    cells = _vertex("a", "A") + _vertex("b", "B", parent="a")
    result = _propose(cells + _vertex("c", "C", parent="b"))
    assert [row["id"] for row in result["open"]] == ["c"]


def test_count_limit_keeps_omission_record_inside_open_cap(monkeypatch):
    monkeypatch.setattr(df, "MAX_LIST", 2)
    cells = "".join(_edge(f"e{i}", "", "") for i in range(3))
    result = _propose(cells)
    assert len(result["open"]) == 2
    assert "2 open" in result["open"][-1]["reason"]


def test_wrapped_cell_and_custom_layer_keep_explicit_link():
    wrapped = '<object id="b" label="Load"><mxCell vertex="1" parent="layer"/></object>'
    layer = '<mxCell id="layer" parent="0"/>'
    result = _propose(layer + _vertex("a", "Grid") + wrapped + _edge("ab", "a", "b"))
    assert [row["kind"] for row in result["units"]] == ["grid", "load"]
    assert {(row["from"], row["to"]) for row in result["connections"]} == {("a", "b")}


def test_numbers_and_shape_evidence_are_not_partial_matches():
    label = "Outline 1e3 MW, 1..2 MW, 3×2.5 MW, 5 MW/h, 4 MW / h"
    result = _propose(_vertex("x", label, style="shape=load;tooltip=solar"))
    assert result["units"][0]["kind"] == "load"
    assert [row["value"] for row in result["values"]] == ["1e3", "3 x 2.5"]


@pytest.mark.parametrize("diagram", [_plain, _packed], ids=["plain", "packed"])
def test_multiline_labels_preserve_kind_value_and_quote(diagram):
    cells = "".join(
        _vertex(ident, html.escape(label))
        for ident, label in [
            ("t", "Transformer T1<br>40 MVA"),
            ("l", "<div>Load 2</div><div>5 MW</div>"),
            ("b", "<p>Bus 1</p><p>20 kV</p>"),
            ("s", "<table><tr><td>Solar</td><td>3.5 MW</td></tr></table>"),
        ]
    )
    result = df.propose(df.read_drawing(diagram(cells)))
    assert {u["id"]: u["kind"] for u in result["units"]} == {
        "t": "transformer",
        "l": "load",
        "b": "busbar",
        "s": "solar",
    }
    assert {
        row["unit"]: (row["value"], row["unit_text"], row["quote"].splitlines()[-1])
        for row in result["values"]
    } == {
        "t": ("40", "MVA", "40 MVA"),
        "l": ("5", "MW", "5 MW"),
        "b": ("20", "kV", "20 kV"),
        "s": ("3.5", "MW", "3.5 MW"),
    }


@pytest.mark.parametrize(
    "label", ["Load 12 000 kW", "Load 1'500 kW", "Load 10–20 MW", "T-40 MVA"]
)
def test_ambiguous_number_is_visible_without_a_partial_value(label):
    result = _propose(_vertex("x", html.escape(label)))
    assert result["values"] == []
    assert result["open"] == [
        {
            "id": "x",
            "place": result["units"][0]["place"],
            "reason": "number not clear",
            "text": label,
        }
    ]


def test_numeric_asset_suffix_and_inline_formatting_do_not_lose_a_value():
    result = _propose(_vertex("x", html.escape("Solar PV1 2<b>.5</b> MW")))
    assert [row["value"] for row in result["values"]] == ["2.5"]
    assert result["open"] == []


def test_compound_label_does_not_report_only_its_last_rating():
    labels = ["Trafo 110/20/10 kV", "Trafo 20kV/0,4kV", "Storage 3 MW/6 MWh"]
    for label in labels:
        result = _propose(_vertex("x", html.escape(label)))
        assert not result["values"]
        assert [row["text"] for row in result["open"]] == [label]
    values = _propose(_vertex("x", "Trafo 630 kVA"))["values"]
    assert [(row["value"], row["unit_text"]) for row in values] == [("630", "kVA")]


def test_line_label_is_read_from_the_parent_line():
    cells = _vertex("a", "Grid") + _vertex("b", "Load")
    cells += _edge("ab", "a", "b")
    cells += _vertex("note", "12 MW", style="edgeLabel", parent="ab")
    result = _propose(cells)
    assert {row["id"] for row in result["units"]} == {"a", "b"}
    assert [(row["unit"], row["value"]) for row in result["values"]] == [("ab", "12")]
    assert not result["open"]


@pytest.mark.parametrize("diagram", [_plain, _packed], ids=["plain", "packed"])
def test_element_budget_includes_ordinary_geometry(diagram, monkeypatch):
    monkeypatch.setattr(df, "MAX_XML_ELEMENTS", 6, raising=False)
    assert df.read_drawing(diagram("")).pages
    with pytest.raises(df.DiagramFileError, match="^" + df.REFUSAL):
        df.read_drawing(diagram(_vertex("a", "Load") + _vertex("b", "Grid")))


@pytest.mark.parametrize(
    ("label", "value"),
    [("Transformer<br>25&nbsp;MVA", "25"), ("Load −25 MW", "−25")],
)
def test_label_readback_preserves_nonbreaking_space_and_written_sign(label, value):
    result = _propose(_vertex("x", html.escape(label)))
    assert [row["value"] for row in result["values"]] == [value]
    assert result["open"] == []
