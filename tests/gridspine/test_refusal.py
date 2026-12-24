# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the parsers of user-written files share: ``gridspine/schema/refusal.py``."""

import datetime

import pytest
import yaml

from gridspine.ingest.campus import load_campus
from gridspine.schema import refusal
from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import clip, is_finite_number, load_yaml, short, text_name
from gridspine.templates.campus_assets import DEFAULT_PATH, load_asset_library
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import t
from tests.gridspine.test_refusal_every_place import nested


def test_short_is_repr_up_to_its_bounds():
    for v in (
        1,
        1.5,
        None,
        True,
        "a'b",
        {"value": 1, "a": [1, 2]},
        list(range(99)),
        "x" * 500,
        2**256 - 1,
        b"ab",
    ):
        assert short(v) == repr(v)
    assert short(list(range(100))) == "[0, 1, 2, 3, 4, 5, ...]"
    assert short({k: k for k in range(49)}) == repr({k: k for k in range(49)})
    assert short({k: k for k in range(50)}) == "{0: 0, 1: 1, 2: 2, 3: 3, ...}"
    assert short("x" * 501) == "'" + "x" * 27 + "..." + "x" * 28 + "'"
    assert short(-(2**256)) == "a whole number of about 78 digits"
    assert len(short(nested())) <= 503
    assert short({k: nested(1) for k in range(20)}).startswith("{0: [")


def test_a_number_a_float_cannot_hold_is_not_finite():
    assert is_finite_number(1) and is_finite_number(-1.5)
    for v in (True, "1", None, float("inf"), 10**400):
        assert not is_finite_number(v)


def test_a_name_is_text_or_a_plain_number():
    assert text_name("a", "bus", 7) == "7" and text_name("a", "bus", None) == "None"
    assert text_name("a", "bus", 2**256 - 1) == str(2**256 - 1)
    with pytest.raises(
        ContractError,
        match="a.bus must be a name, got a whole number of about 401 digits",
    ):
        text_name("a", "bus", 10**400)
    for v in ({"a": 1}, ["PCC"], ("PCC",)):
        with pytest.raises(ContractError) as exc:
            text_name("a", "bus", v)
        assert str(exc.value) == f"a.bus must be a name, got {v!r}"


# ── the text ─────────────────────────────────────────────────────────────────


def test_a_file_the_app_wrote_reads_back():
    tag = t(1.0)
    data = {
        "a": tag,
        "b": [tag, tag],
        "c": {"d": tag},
        "when": datetime.date(2030, 1, 1),
    }
    text = yaml.safe_dump(data)
    assert "*id001" in text
    assert load_yaml(text) == data
    assert load_yaml("base: &b {x: 1}\nmine: {<<: *b, y: 2}") == {
        "base": {"x": 1},
        "mine": {"x": 1, "y": 2},
    }
    assert load_yaml("") is None and load_yaml("a:") == {"a": None}


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("a: " + "[" * 1000 + "]" * 1000, "nested more than 50 deep"),
        ("a: " + "[" * 50 + "]" * 50, "line 1: values are nested more than 50 deep"),
        ("a: " + "9" * 5000, "line 1: a whole number has more than 3000 digits"),
        ("a: 0x" + "f" * 5000, "line 1: a whole number has more than 3000 digits"),
        ("a: 2030-02-31", "line 1: a value cannot be read as its type$"),
        ("a: !!bool foo", "line 1: a value cannot be read as its type$"),
        ("a: !!timestamp foo", "line 1: a value cannot be read as its type$"),
        ('a: !!int ""', "line 1: a value cannot be read as its type$"),
        ("a: 1" + ":1" * 400 + ".5", "line 1: a value cannot be read as its type$"),
        ("a: !!float " + "x" * 5000, "line 1: a value cannot be read as its type$"),
        (
            "a: 1\nb: [2,\n  !!int ''\n]\nc: 3",
            "line 3: a value cannot be read as its type$",
        ),
        ('a: 1\n"b\\ud800": 1', "line 2: a text holds a character that cannot be"),
        ('a: 1\nb: "\\udfff"', "line 2: a text holds a character that cannot be"),
        ("\na: &a [*a]", "line 2: the value contains itself"),
    ],
)
def test_a_text_that_cannot_be_read_is_refused_by_name(text, match):
    with pytest.raises(ContractError, match=match) as exc:
        load_yaml(text)
    assert len(str(exc.value)) < 200


def test_the_bounds_are_the_last_accepted_values(monkeypatch):
    assert load_yaml("a: " + "[" * 49 + "]" * 49)
    assert load_yaml("a: " + "9" * 3000) == {"a": int("9" * 3000)}
    assert load_yaml('a: "\\ud7ff\\ue000"') == {"a": "\ud7ff\ue000"}
    monkeypatch.setattr(refusal, "MAX_WRITTEN_CHARS", 22)
    assert load_yaml("a: b  # a comment here") == {"a": "b"}
    with pytest.raises(ContractError, match="the file is longer than 22 characters"):
        load_yaml("a: b  # a comment here.")
    monkeypatch.setattr(refusal, "MAX_WRITTEN_CHARS", 30)
    # 1 + (a 2, [bcd, ef] 8) + (b 2, [*a, *a] 17) = 30
    text = "a: &a [bcd, ef]\nb: [*a, *a]"
    assert load_yaml(text)
    monkeypatch.setattr(refusal, "MAX_WRITTEN_CHARS", 29)
    with pytest.raises(
        ContractError,
        match="the value is longer than 29 characters",
    ):
        load_yaml(text)
    with pytest.raises(yaml.YAMLError):
        load_yaml("a: [")


def test_a_plain_text_never_counts_more_than_it_has(monkeypatch):
    raw = DEFAULT_PATH.read_text()
    monkeypatch.setattr(refusal, "MAX_WRITTEN_CHARS", len(raw))
    assert load_yaml(raw) == yaml.safe_load(raw)


def test_a_long_refusal_keeps_its_start_and_its_end():
    assert clip("x" * 4000) == "x" * 4000
    text = clip(ValueError("a" * 3000 + "b" * 101 + "c" * 900))
    assert text == "a" * 3000 + " ... " + "c" * 900


def test_each_part_is_read_once():
    class Counted(list):
        reads = 0

        def __iter__(self):
            Counted.reads += 1
            return super().__iter__()

    root = yaml.compose(
        "a: &a [1, 2]\nb: [" + ", ".join(["*a"] * 20) + "]", yaml.SafeLoader
    )
    part = root.value[0][1]
    part.value = Counted(part.value)
    refusal._check_nodes(root)
    assert Counted.reads <= 3


def test_a_number_inside_a_long_list_is_shortened_by_the_same_bound():
    assert short([2**256 - 1] * 200) == f"[{', '.join([str(2**256 - 1)] * 6)}, ...]"
    assert (
        short([2**256] * 200)
        == "[" + "a whole number of about 78 digits, " * 6 + "...]"
    )


def test_a_long_list_inside_a_mapping_is_shortened():
    assert short({"a": list(range(200))}) == "{'a': [0, 1, 2, 3, 4, 5, ...]}"
    assert short({"a": [2**256]}) == "{'a': [a whole number of about 78 digits]}"


@pytest.mark.parametrize(
    "text", [b"a: 2030-02-31", b"a: " + b"9" * 5000, b"a: &a [*a]", b"a: \xff\xfe\xe9"]
)
def test_every_file_loader_refuses_a_file_that_cannot_be_read(tmp_path, text):
    file = tmp_path / "mine.yaml"
    file.write_bytes(text)
    for load in (
        lambda: load_campus(file),
        lambda: load_asset_library(file),
        lambda: load_grid_code("mine", extra_dirs=(tmp_path,)),
    ):
        with pytest.raises(
            ContractError, match="cannot be read|digits|itself|not UTF-8 text"
        ):
            load()


def test_whoever_handles_invalid_yaml_handles_a_document_past_the_bounds():
    with pytest.raises(yaml.YAMLError, match="the value contains itself"):
        load_yaml("a: &a [*a]")


def test_a_shortened_text_is_cut_only_past_its_bound(monkeypatch):
    text = "[0, 1, 2, 3, 4, 5, ...]"
    monkeypatch.setattr(refusal, "_SMALL_CHARS", len(text))
    assert short(list(range(100))) == text
    monkeypatch.setattr(refusal, "_SMALL_CHARS", len(text) - 1)
    assert short(list(range(100))) == text[:-1] + "..."


def test_long_texts_are_counted_at_the_last_accepted_number_of_values():
    texts = ["x" * 60] * 99
    assert len(short(texts)) <= 503
    assert len(short([{k: "x" * 60 for k in range(49)}])) <= 503


def test_bytes_are_read_as_utf_8():
    assert load_yaml("a: é".encode()) == {"a": "é"}
    with pytest.raises(yaml.YAMLError, match="^the file is not UTF-8 text$"):
        load_yaml("a: é".encode("latin-1"))
