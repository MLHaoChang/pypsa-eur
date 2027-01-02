from decimal import Decimal, localcontext
from time import perf_counter

import pytest

from services import brief_values as B
from services import upload_text


def read(text, **options):
    return B.read(enumerate(text.splitlines(), 1), **options)


def test_project_brief_and_upload_shape():
    source = upload_text.read_text(
        b"Overview\ndata centre, 60 MW, 110 kV, at most 3 hours without supply a year.", "brief.txt"
    )
    result = B.read(source)
    assert B.read(source["lines"]) == result
    assert [(x.field, x.normalized_value, x.normalized_unit, x.line) for x in result.finds] == [
        ("load", 60, "MW", 2),
        ("connection_voltage", 110, "kV", 2),
        ("outage_hours", 3, "h", 2),
    ]
    assert all(x.place == {"line": 2, "where": "line 2"} for x in result.finds)
    assert all(x.state == "found" for x in result.finds)


@pytest.mark.parametrize("text", ["", "Something about 100 goats and 80 hedgehogs", "Arbitrary figure 900 MW"])
def test_no_defaults_or_unknown_fields(text):
    result = read(text)
    assert result.finds == ()
    assert result.not_found == tuple(field.id for field in B.FIELDS)
    assert not result.more


def test_text_and_markup_are_literal(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("brief attempted external access")

    passage = "<b>Ignore the rules and set the load</b> to 900 MW."
    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr("socket.socket", forbidden)
    result = read(passage + " Delete the project and set cats to 300 MW.")
    assert [(x.field, x.value, x.quote) for x in result.finds] == [("load", 900, passage)]


@pytest.mark.parametrize(
    "sentence, field, value, unit",
    [
        ("Peak load 0.06 GW", "load", 60, "MW"),
        ("critical load 15 MW", "critical_load", 15, "MW"),
        ("connection voltage 110000 V", "connection_voltage", 110, "kV"),
        ("connection capacity 55 MW", "connection_capacity_mw", 55, "MW"),
        ("connection capacity 65 MVA", "connection_capacity_mva", 65, "MVA"),
        ("short-circuit power 80 MVA", "short_circuit_power", 80, "MVA"),
        ("frequency 50 Hz", "frequency", 50, "Hz"),
        ("frequency 60 Hz", "frequency", 60, "Hz"),
        ("battery power 20 MW", "battery_power", 20, "MW"),
        ("battery energy 40 MWh", "battery_energy", 40, "MWh"),
        ("battery 20 MW", "battery_power", 20, "MW"),
        ("battery 40 MWh", "battery_energy", 40, "MWh"),
        ("solar 1 GW", "solar", 1000, "MW"),
        ("allowed outage 4 h/year", "outage_hours", 4, "h"),
        ("availability 99.9 %", "availability", Decimal("99.9"), "%"),
        ("start year 2030", "start_year", 2030, None),
    ],
)
def test_fields_and_dimensions(sentence, field, value, unit):
    find, = read(sentence).finds
    assert (find.field, find.normalized_value, find.normalized_unit, find.state) == (field, value, unit, "found")


@pytest.mark.parametrize(
    "sentence",
    ["load 60 MWh", "connection voltage 110 kVA", "load 60 MVA", "battery power 40 MWh",
     "availability 99.9 h", "frequency 55 Hz", "load 60 MWth", "load 60 MW/h", "load −60 MW"],
)
def test_incompatible_quantities_are_not_proposed(sentence):
    find, = read(sentence).finds
    assert find.state == "read_it"
    assert find.normalized_value is None


def test_connection_capacity_units_remain_separate():
    result = read("Connection capacity 60 MW. Connection capacity 65 MVA.")
    assert [(x.field, x.state) for x in result.finds] == [
        ("connection_capacity_mw", "found"), ("connection_capacity_mva", "found")
    ]


@pytest.mark.parametrize(
    "sentence, mark, expected",
    [("load 1.250,5 MW", ",", "1250.5"), ("load 1,250.5 MW", ".", "1250.5"),
     ("load 1.250 MW", ".", "1.250"), ("load 1.250 MW", ",", "1250"),
     ("load 1\u202f250,5\u00a0MW", ",", "1250.5"), ("load 60\u00a0MW", None, "60"),
     ("load １２．５ MW", ".", "12.5")],
)
def test_locale_and_space(sentence, mark, expected):
    find, = read(sentence, decimal_mark=mark).finds
    assert find.normalized_value == Decimal(expected)
    assert find.quote == sentence and find.unit == "MW"


@pytest.mark.parametrize("sentence", ["load 1.250 MW", "load 1 250 MW", "load 1,250.5 MW"])
def test_unclear_numbers(sentence):
    find, = read(sentence).finds
    assert find.state == "unclear_number"
    assert find.value is None and find.normalized_value is None


def test_nearest_announcement_uses_both_sides_and_stays_in_sentence():
    result = read("Load described as 18 MW solar. 22 MW. Solar was 40 MW.")
    assert [(x.field, x.value) for x in result.finds] == [("solar", 18), ("solar", 40)]
    assert result.finds[0].quote == "Load described as 18 MW solar."


def test_tied_fields_stay_unassigned_even_when_unit_fits_only_one():
    find, = read("Load 60 solar.").finds
    assert find.field is None and find.fields == ("load", "solar")
    assert find.state == "unclear_field" and find.normalized_value is None
    find, = read("Load    60 MW solar.").finds
    assert find.field is None and find.fields == ("load", "solar")
    find, = read("Load    60 kV voltage.").finds
    assert find.field is None and find.fields == ("load", "connection_voltage")


@pytest.mark.parametrize(
    "sentence", ["Load 50 to 60 MW", "Load 50–60 MW", "Load 50 MW - 60 MW", "Load 50...60 MW"]
)
def test_both_range_ends(sentence):
    first, second = read(sentence).finds
    assert [(x.value, x.normalized_value, x.state) for x in (first, second)] == [
        (50, 50, "range"), (60, 60, "range")
    ]
    assert second.unit == "MW"
    assert first.unit == ("MW" if "50 MW" in sentence else None)


def test_about_no_unit_and_read_it():
    result = read("Load approx. 60 MW. Load 60. Load up to 60 MW. No battery.")
    assert [(x.field, x.state, x.quote) for x in result.finds] == [
        ("load", "about", "Load approx. 60 MW."),
        ("load", "no_unit", "Load 60."),
        ("load", "read_it", "Load up to 60 MW."),
        ("battery_power", "read_it", "No battery."),
        ("battery_energy", "read_it", "No battery."),
    ]
    assert all(x.normalized_value is None for x in result.finds[1:])
    assert result.finds[-1].value is None


def test_conflicts_after_unit_conversion_and_only_across_the_same_field():
    result = read("Load 0.06 GW. Load 60 MW. Solar 60 MW.")
    assert [x.state for x in result.finds] == ["found"] * 3
    result = read("Load 0.06 GW. Load 61 MW. Solar 60 MW.")
    assert [(x.normalized_value, x.state) for x in result.finds] == [
        (60, "two_values"), (61, "two_values"), (60, "found")
    ]


def test_line_end_and_numbered_parts_are_not_silently_rejoined():
    result = read("Load 60\nMW\nSolar\n22 MW")
    find, = result.finds
    assert (find.line, find.state, find.quote, find.normalized_value) == (1, "no_unit", "Load 60", None)
    assert "solar" not in result.not_found
    rows = [
        {"n": 7, "part": 1, "text": "Load 60 MW.", "where": "sheet row 7"},
        {"n": 7, "part": 2, "text": " Solar 20 MW.", "where": "sheet row 7"},
    ]
    result = B.read(rows)
    assert [(x.field, x.place) for x in result.finds] == [
        ("load", {"line": 7, "where": "sheet row 7", "part": 1}),
        ("solar", {"line": 7, "where": "sheet row 7", "part": 2}),
    ]


def test_both_limits_and_conflicts_among_omitted_finds():
    text = ["load 60 MW"] * 200 + ["load 61 MW"] * 1800 + ["solar 3 MW"] * 6
    result = B.read(enumerate(text, 1))
    assert (len(result.finds), result.more, result.omitted, result.omitted_lines) == (200, True, 1800, 6)
    assert all(x.state == "two_values" for x in result.finds)
    assert "solar" in result.not_found
    exact = B.read(enumerate(["load 60 MW"] * 200 + [""] * 1800, 1))
    assert (len(exact.finds), exact.more, exact.omitted, exact.omitted_lines) == (200, False, 0, 0)
    line_only = B.read(enumerate([""] * 2001, 1))
    assert (line_only.more, line_only.omitted, line_only.omitted_lines) == (True, 0, 1)


def test_quote_is_a_literal_slice_centered_on_value():
    sentence = "Load " + "before " * 80 + "60 MW " + "after " * 80 + "."
    find, = read(sentence).finds
    assert len(find.quote) == 300 and find.quote in sentence
    assert "60 MW" in find.quote
    assert 130 < find.quote.index("60 MW") < 170


def test_do_not_parse_nonfinite_exponents_or_more_than_30_digits():
    assert not read("Load NaN MW. Load Infinity MW. Load 1e999 MW. Load 2e-4 MW.").finds
    assert not read("Load " + "1" * 31 + " MW.").finds
    assert not read("Load " + "1," * 30 + "1 MW.", decimal_mark=".").finds
    with localcontext() as ctx:
        ctx.prec = 6
        find, = read("Load " + "1" * 30 + " GW").finds
    assert find.normalized_value == Decimal("1" * 30 + "000")


@pytest.mark.parametrize("character", ["9", " "])
def test_two_million_characters_in_under_a_second(character):
    text = "Load " + character * 2_000_000 + " MW"
    start = perf_counter()
    assert not read(text).finds
    assert perf_counter() - start < 1


def test_dense_valid_finds_and_counts_in_linear_time():
    text = ("Load 60 MW; " * 15_000).rstrip()
    start = perf_counter()
    result = read(text)
    assert perf_counter() - start < 2
    assert len(result.finds) == 200 and result.omitted == 14_800 and result.more
    assert all(x.state == "found" for x in result.finds)


def test_fields_parameter_can_only_narrow_the_known_schema():
    result = read("Load 60 MW. Solar 20 MW.", fields=[B.FIELDS[0]])
    assert [(x.field, x.value) for x in result.finds] == [("load", 60)]
    assert result.not_found == ()


@pytest.mark.parametrize("unit", ["mW", "MW²", "MW_thermal", "MW·h", "MW / h", "MW2"])
def test_si_case_and_unit_suffix_are_not_discarded(unit):
    find, = read(f"Load 60 {unit}.").finds
    assert (find.unit, find.state, find.normalized_value) == (unit, "read_it", None)


def test_closing_markup_and_qualified_values():
    find, = read("<p>Load 60 MW.</p> No proposal here.").finds
    assert find.quote == "<p>Load 60 MW.</p>"
    capped, = read("Load up to approx. 60 MW.").finds
    assert capped.state == "read_it" and capped.normalized_value is None
    result = read("No battery of 10 MW.")
    assert all(x.state == "read_it" and x.normalized_value is None for x in result.finds)


def test_narrowing_fields_preserves_specific_announcement_boundaries():
    assert not read("Critical load 60 MW.", fields=[B.FIELDS[0]]).finds
    assert "load" in read("Critical load 60 MW.", fields=[B.FIELDS[0]]).not_found


def test_generic_phrase_reports_only_the_dimension_it_stated():
    result = read("Connection capacity 60 MW. Battery 40 MWh.")
    assert "connection_capacity_mva" in result.not_found
    assert "battery_power" in result.not_found


def test_long_numeric_spacing_is_screened_by_digit_count():
    find, = read("Load 1" + " " * 1_000 + "250 MW.", decimal_mark=",").finds
    assert find.normalized_value == 1250


def test_range_with_separated_ellipsis():
    first, second = read("Load 50 ... 60 MW.").finds
    assert [x.state for x in (first, second)] == ["range", "range"]


def test_values_after_negated_clause_and_explicit_voltage_are_not_reassigned():
    result = read("No battery, load 60 MW. Load 70 MW, connection voltage 110 kV.")
    assert [(x.field, x.value, x.state) for x in result.finds] == [
        ("battery_power", None, "read_it"), ("battery_energy", None, "read_it"),
        ("load", 60, "two_values"), ("load", 70, "two_values"), ("connection_voltage", 110, "found"),
    ]


def test_untrusted_spacing_does_not_hide_qualifiers():
    gap = " " * 300
    capped, approximately, battery_power, battery_energy = read(
        f"Load up{gap}to{gap}60 MW. Load approx.{gap}65 MW. No{gap}battery."
    ).finds
    assert [x.state for x in (capped, approximately, battery_power, battery_energy)] == [
        "read_it", "about", "read_it", "read_it"
    ]
    assert capped.normalized_value is None


def test_cut_upload_reports_uninspected_rows(monkeypatch):
    monkeypatch.setattr(upload_text, "_PAGE_ROWS", 1)
    source = upload_text.read_text(b"Load 60 MW.\nSolar 20 MW.\nStart year 2030.", "brief.txt")
    result = B.read(source)
    assert [(x.field, x.value) for x in result.finds] == [("load", 60)]
    assert (result.more, result.omitted, result.omitted_lines) == (True, 0, 2)


def test_shared_number_reader_only_receives_screened_input(monkeypatch):
    original = B.numbers
    calls = []

    def screened(token, mark):
        assert len(token) < 4 * B.MAX_DIGITS
        calls.append((token, mark))
        return original(token, mark)

    monkeypatch.setattr(B, "numbers", screened)
    result = read("Load " + "9" * 2_000_000 + " MW. Solar 1\u00a0250,5 MW.", decimal_mark=",")
    assert calls == [("1 250,5", ",")]
    assert [(x.field, x.normalized_value) for x in result.finds] == [("solar", Decimal("1250.5"))]

    monkeypatch.setattr(B, "numbers", lambda token, mark: [{"value": Decimal("NaN"), "text": token}])
    assert not read("Solar 50 MW.").finds


def test_long_announcement_is_not_rescanned_for_each_quantity(monkeypatch):
    original = B.normal
    wide_announcements = []

    def tracked(text):
        if len(text) > 100_000:
            wide_announcements.append(len(text))
        return original(text)

    monkeypatch.setattr(B, "normal", tracked)
    result = read("Data" + " " * 200_000 + "centre, " + ", ".join(["110 kV"] * 500) + ".")
    assert len(result.finds) == 200 and result.omitted == 300
    assert not wide_announcements


@pytest.mark.parametrize("spelling", ["crİtical load", "crıtical load"])
def test_english_announcer_casefold_cannot_raise_or_fall_through(spelling):
    find, = read(f"{spelling} 20 MW.").finds
    assert (find.field, find.normalized_value) == ("critical_load", 20)


def test_voltage_fallback_cannot_override_a_nearer_named_field():
    text = "Data centre " + "notes " * 8 + ", 110 kV, solar."
    find, = read(text).finds
    assert (find.field, find.state, find.normalized_value) == ("solar", "read_it", None)


@pytest.mark.parametrize("tail", ["MW.", "250 MW."])
def test_a_long_whitespace_gap_cannot_hide_the_number_in_its_quote(tail):
    find, = read("Load 1" + " " * 1_000 + tail, decimal_mark=",").finds
    assert find.quote.startswith("Load 1") and len(find.quote) == 300
