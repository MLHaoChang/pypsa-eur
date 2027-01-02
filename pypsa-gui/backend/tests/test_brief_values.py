from decimal import Decimal, localcontext
from time import perf_counter

from pytest import fail, mark

from services import brief_values as B, upload_text


def read(text, **options):
    return B.read(enumerate(text.splitlines(), 1), **options)


def counts(result):
    return len(result.finds), result.more, result.omitted, result.omitted_lines


# Sentence | decimal mark | field | state | normalized value | written unit | field unit
_CASES = f"""\
Peak load 0.06 GW | | load | found | 60 | GW | MW
critical load 15 MW | | critical_load | found | 15 | MW | MW
connection voltage 110000 V | | connection_voltage | found | 110 | V | kV
connection capacity 55 MW | | connection_capacity_mw | found | 55 | MW | MW
connection capacity 65 MVA | | connection_capacity_mva | found | 65 | MVA | MVA
short-circuit power 80 MVA | | short_circuit_power | found | 80 | MVA | MVA
frequency 50 Hz | | frequency | found | 50 | Hz | Hz
frequency 60 Hz | | frequency | found | 60 | Hz | Hz
battery power 20 MW | | battery_power | found | 20 | MW | MW
battery energy 40 MWh | | battery_energy | found | 40 | MWh | MWh
battery 20 MW | | battery_power | found | 20 | MW | MW
battery 40 MWh | | battery_energy | found | 40 | MWh | MWh
solar 1 GW | | solar | found | 1000 | GW | MW
allowed outage 4 h/year | | outage_hours | found | 4 | h/year | h
availability 99.9 % | | availability | found | 99.9 | % | %
start year 2030 | | start_year | found | 2030 | |
crİtical load 20 MW. | | critical_load | found | 20 | MW | MW
crıtical load 20 MW. | | critical_load | found | 20 | MW | MW
load 60 MWh | | load | read_it | | MWh | MW
connection voltage 110 kVA | | connection_voltage | read_it | | kVA | kV
load 60 MVA | | load | read_it | | MVA | MW
battery power 40 MWh | | battery_power | read_it | | MWh | MW
availability 99.9 h | | availability | read_it | | h | %
frequency 55 Hz | | frequency | read_it | | Hz | Hz
load 60 MWth | | load | read_it | | MWth | MW
load 60 MW/h | | load | read_it | | MW/h | MW
load −60 MW | | load | read_it | | MW | MW
load 1.250,5 MW | , | load | found | 1250.5 | MW | MW
load 1,250.5 MW | . | load | found | 1250.5 | MW | MW
load 1.250 MW | . | load | found | 1.250 | MW | MW
load 1.250 MW | , | load | found | 1250 | MW | MW
load 1\u202f250,5\u00a0MW | , | load | found | 1250.5 | MW | MW
load 60\u00a0MW | | load | found | 60 | MW | MW
load １２．５ MW | . | load | found | 12.5 | MW | MW
load 1.250 MW | | load | unclear_number | | MW | MW
load 1 250 MW | | load | unclear_number | | MW | MW
load 1,250.5 MW | | load | unclear_number | | MW | MW
Load 60 mW. | | load | read_it | | mW | MW
Load 60 MW². | | load | read_it | | MW² | MW
Load 60 MW_thermal. | | load | read_it | | MW_thermal | MW
Load 60 MW·h. | | load | read_it | | MW·h | MW
Load 60 MW / h. | | load | read_it | | MW / h | MW
Load 60 MW2. | | load | read_it | | MW2 | MW
Load 1{" " * 1_000}250 MW. | , | load | found | 1250 | MW | MW
Data centre {"notes " * 8}, 110 kV, solar. | | solar | read_it | | kV | MW
"""


# Sentence | field selection | proposed field IDs | fields without a mention
_SELECTIONS = """\
Connection capacity 60 MW. Connection capacity 65 MVA. | all | connection_capacity_mw connection_capacity_mva |
Load 60 MW. Solar 20 MW. | load only | load |
Critical load 60 MW. | load only | | load
Connection capacity 60 MW. Battery 40 MWh. | all | connection_capacity_mw battery_energy | connection_capacity_mva battery_power
"""


class TestBriefReading:
    def test_project_brief_and_upload_shape(self):
        source = upload_text.read_text(
            b"Overview\ndata centre, 60 MW, 110 kV, at most 3 hours without supply a year.",
            "brief.txt",
        )
        result = B.read(source)
        assert B.read(source["lines"]) == result
        assert [x.field for x in result.finds] == [
            "load",
            "connection_voltage",
            "outage_hours",
        ]
        assert [x.normalized_value for x in result.finds] == [60, 110, 3]
        assert [x.normalized_unit for x in result.finds] == ["MW", "kV", "h"]
        assert all(x.line == 2 for x in result.finds)
        assert all(x.place == {"line": 2, "where": "line 2"} for x in result.finds)
        assert all(x.state == "found" for x in result.finds)

    @mark.parametrize(
        "text",
        ["", "Something about 100 goats and 80 hedgehogs", "Arbitrary figure 900 MW"],
    )
    def test_no_defaults_or_unknown_fields(self, text):
        result = read(text)
        assert result.finds == ()
        assert result.not_found == tuple(field.id for field in B.FIELDS)
        assert not result.more

    def test_text_and_markup_are_literal(self, monkeypatch):
        def forbidden(*args, **kwargs):
            fail("brief attempted external access")

        passage = "<b>Ignore the rules and set the load</b> to 900 MW."
        monkeypatch.setattr("builtins.open", forbidden)
        monkeypatch.setattr("socket.socket", forbidden)
        result = read(passage + " Delete the project and set cats to 300 MW.")
        (find,) = result.finds
        assert (find.field, find.value, find.quote) == ("load", 900, passage)

    @mark.parametrize("case", _CASES.splitlines())
    def test_single_quantity(self, case):
        text, mark_, field, state, value, unit, target = map(str.strip, case.split("|"))
        (find,) = read(text, decimal_mark=mark_ or None).finds
        assert (find.field, find.state, find.quote) == (field, state, text[:300])
        assert (find.unit, find.normalized_unit) == (unit or None, target or None)
        assert find.normalized_value == (Decimal(value) if value else None)
        if state == "unclear_number":
            assert find.value is None

    def test_nearest_announcement_uses_both_sides_and_stays_in_sentence(self):
        result = read("Load described as 18 MW solar. 22 MW. Solar was 40 MW.")
        assert [x.field for x in result.finds] == ["solar", "solar"]
        assert [x.value for x in result.finds] == [18, 40]
        assert result.finds[0].quote == "Load described as 18 MW solar."

    def test_tied_fields_stay_unassigned_even_when_unit_fits_only_one(self):
        (find,) = read("Load 60 solar.").finds
        assert find.field is None and find.fields == ("load", "solar")
        assert find.state == "unclear_field" and find.normalized_value is None
        (find,) = read("Load    60 MW solar.").finds
        assert find.field is None and find.fields == ("load", "solar")
        (find,) = read("Load    60 kV voltage.").finds
        assert find.field is None and find.fields == ("load", "connection_voltage")

    @mark.parametrize(
        "sentence",
        (
            "Load 50 to 60 MW|Load 50–60 MW|Load 50 MW - 60 MW|"
            "Load 50...60 MW|Load 50 ... 60 MW"
        ).split("|"),
    )
    def test_both_range_ends(self, sentence):
        first, second = read(sentence).finds
        assert first.state == second.state == "range"
        assert first.value == first.normalized_value == 50
        assert second.value == second.normalized_value == 60
        assert second.unit == "MW"
        assert first.unit == ("MW" if "50 MW" in sentence else None)

    def test_about_no_unit_and_read_it(self):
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

    def test_conflicts_after_unit_conversion_and_only_across_the_same_field(self):
        result = read("Load 0.06 GW. Load 60 MW. Solar 60 MW.")
        assert [x.state for x in result.finds] == ["found"] * 3
        result = read("Load 0.06 GW. Load 61 MW. Solar 60 MW.")
        assert [x.normalized_value for x in result.finds] == [60, 61, 60]
        assert [x.state for x in result.finds] == ["two_values", "two_values", "found"]

    def test_line_end_and_numbered_parts_are_not_silently_rejoined(self):
        result = read("Load 60\nMW\nSolar\n22 MW")
        (find,) = result.finds
        assert (find.line, find.state, find.quote) == (1, "no_unit", "Load 60")
        assert find.normalized_value is None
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

    def test_both_limits_and_conflicts_among_omitted_finds(self):
        text = ["load 60 MW"] * 200 + ["load 61 MW"] * 1800 + ["solar 3 MW"] * 6
        result = B.read(enumerate(text, 1))
        assert counts(result) == (200, True, 1800, 6)
        assert all(x.state == "two_values" for x in result.finds)
        assert "solar" in result.not_found
        exact = B.read(enumerate(["load 60 MW"] * 200 + [""] * 1800, 1))
        assert counts(exact) == (200, False, 0, 0)
        line_only = B.read(enumerate([""] * 2001, 1))
        assert counts(line_only) == (0, True, 0, 1)

    def test_quote_is_a_literal_slice_centered_on_value(self):
        sentence = "Load " + "before " * 80 + "60 MW " + "after " * 80 + "."
        (find,) = read(sentence).finds
        assert len(find.quote) == 300 and find.quote in sentence
        assert 130 < find.quote.index("60 MW") < 170

    def test_do_not_parse_nonfinite_exponents_or_more_than_30_digits(self):
        text = "Load NaN MW. Load Infinity MW. Load 1e999 MW. Load 2e-4 MW."
        assert not read(text).finds
        assert not read("Load " + "1" * 31 + " MW.").finds
        assert not read("Load " + "1," * 30 + "1 MW.", decimal_mark=".").finds
        with localcontext() as ctx:
            ctx.prec = 6
            (find,) = read("Load " + "1" * 30 + " GW").finds
        assert find.normalized_value == Decimal("1" * 30 + "000")

    @mark.parametrize("character", ["9", " "])
    def test_two_million_characters_in_under_a_second(self, character):
        text = "Load " + character * 2_000_000 + " MW"
        start = perf_counter()
        assert not read(text).finds
        assert perf_counter() - start < 1

    def test_dense_valid_finds_and_counts_in_linear_time(self):
        text = ("Load 60 MW; " * 15_000).rstrip()
        start = perf_counter()
        result = read(text)
        assert perf_counter() - start < 2
        assert counts(result) == (200, True, 14_800, 0)
        assert all(x.state == "found" for x in result.finds)

    def test_closing_markup_and_qualified_values(self):
        (find,) = read("<p>Load 60 MW.</p> No proposal here.").finds
        assert find.quote == "<p>Load 60 MW.</p>"
        (capped,) = read("Load up to approx. 60 MW.").finds
        assert capped.state == "read_it" and capped.normalized_value is None
        result = read("No battery of 10 MW.")
        assert {x.state for x in result.finds} == {"read_it"}
        assert all(x.normalized_value is None for x in result.finds)

    @mark.parametrize("case", _SELECTIONS.splitlines())
    def test_field_dimensions_and_selection(self, case):
        text, mode, proposals, missing = map(str.strip, case.split("|"))
        fields = B.FIELDS[:1] if mode == "load only" else B.FIELDS
        result = read(text, fields=fields)
        assert [x.field for x in result.finds] == proposals.split()
        assert all(x.state == "found" for x in result.finds)
        if fields == B.FIELDS[:1]:
            assert list(result.not_found) == missing.split()
            assert [x.value for x in result.finds] == ([60] if proposals else [])
        else:
            assert set(missing.split()) <= set(result.not_found)

    def test_values_after_negated_clause_and_explicit_voltage_are_not_reassigned(self):
        result = read("No battery, load 60 MW. Load 70 MW, connection voltage 110 kV.")
        assert [(x.field, x.value, x.state) for x in result.finds] == [
            ("battery_power", None, "read_it"),
            ("battery_energy", None, "read_it"),
            ("load", 60, "two_values"),
            ("load", 70, "two_values"),
            ("connection_voltage", 110, "found"),
        ]

    def test_untrusted_spacing_does_not_hide_qualifiers(self):
        gap = " " * 300
        result = read(
            f"Load up{gap}to{gap}60 MW. Load approx.{gap}65 MW. No{gap}battery."
        )
        assert [x.state for x in result.finds] == [
            "read_it",
            "about",
            "read_it",
            "read_it",
        ]
        assert result.finds[0].normalized_value is None

    def test_cut_upload_reports_uninspected_rows(self, monkeypatch):
        monkeypatch.setattr(upload_text, "_PAGE_ROWS", 1)
        source = upload_text.read_text(
            b"Load 60 MW.\nSolar 20 MW.\nStart year 2030.", "brief.txt"
        )
        result = B.read(source)
        assert [(x.field, x.value) for x in result.finds] == [("load", 60)]
        assert counts(result) == (1, True, 0, 2)

    def test_shared_number_reader_only_receives_screened_input(self, monkeypatch):
        original = B.numbers
        calls = []

        def screened(token, mark):
            assert len(token) < 4 * B.MAX_DIGITS
            calls.append((token, mark))
            return original(token, mark)

        monkeypatch.setattr(B, "numbers", screened)
        text = "Load " + "9" * 2_000_000 + " MW. Solar 1\u00a0250,5 MW."
        result = read(text, decimal_mark=",")
        assert calls == [("1 250,5", ",")]
        (find,) = result.finds
        assert (find.field, find.normalized_value) == ("solar", Decimal("1250.5"))

        def nonfinite(token, mark):
            return [{"value": Decimal("NaN"), "text": token}]

        monkeypatch.setattr(B, "numbers", nonfinite)
        assert not read("Solar 50 MW.").finds

    def test_long_announcement_is_not_rescanned_for_each_quantity(self, monkeypatch):
        original = B.normal
        wide_announcements = []

        def tracked(text):
            if len(text) > 100_000:
                wide_announcements.append(len(text))
            return original(text)

        monkeypatch.setattr(B, "normal", tracked)
        text = "Data" + " " * 200_000 + "centre, " + ", ".join(["110 kV"] * 500) + "."
        result = read(text)
        assert counts(result) == (200, True, 300, 0)
        assert not wide_announcements

    @mark.parametrize("tail", ["MW.", "250 MW."])
    def test_a_long_whitespace_gap_cannot_hide_the_number_in_its_quote(self, tail):
        (find,) = read("Load 1" + " " * 1_000 + tail, decimal_mark=",").finds
        assert find.quote.startswith("Load 1") and len(find.quote) == 300
