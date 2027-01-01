"""Behavior of the combined Library catalogue, without routes or solves."""

import hashlib
import json
from collections import Counter
from dataclasses import FrozenInstanceError, asdict, replace
from time import perf_counter
from unittest.mock import patch
from uuid import UUID

import pandas as pd
import pytest
from sqlalchemy import select

from db.models import LibraryItem
from gridspine.templates.campus_assets import load_asset_library
from services.library import common, items, series_store, shelves
from services.library.defaults_pack.loader import available_regions, load_defaults_pack
from services.library.europe_reference import load_europe_technology_reference
from services.library.reference_catalogue import list_references
from tests.test_library_items import AGREEMENT, PPA, TARIFF


def _collect(pack, *, types=None, references=(), rules=()):
    return shelves.collect(
        pack=pack,
        references=references,
        types=types or {},
        items=(),
        series=(),
        rules=rules,
    )


def _entry(number, unit="MVA", *, voltages=(110, 33), id=None):
    return shelves.Entry(
        id=id or f"type:{number}-{unit}",
        shelf="equipment",
        kind="Transformer",
        name="North transformer",
        size=(number, unit),
        voltages_kv=voltages,
        source="Sample published catalogue",
    )


def test_pack_technologies_and_figures_are_present_once_without_conversion():
    pack = load_defaults_pack()
    ref = list_references()[0]
    detail = load_europe_technology_reference(ref.technology, ref.projection_year)
    entries = _collect(pack, types=load_asset_library(), references=[detail])
    technologies = [e.pack_technology for e in entries if e.pack_technology]
    assert Counter(technologies) == Counter(pack.technologies())
    assert len({entry.id for entry in entries}) == len(entries)
    reference = next(entry for entry in entries if entry.id.startswith("reference:"))
    assert reference.figures[0].value == detail.cost_part.overnight.value
    assert not shelves.left_out(pack, entries)

    figures = [f for e in entries for f in e.figures if f.pack_key]
    expected = {r.key: r for r in pack.assumption_rows() if r.section != "load_profile"}
    assert len(figures) == len(expected)
    assert {f.pack_key for f in figures} == expected.keys()
    for figure in figures:
        row = expected[figure.pack_key]
        assert (figure.value, figure.unit) == (row.value, row.unit)
        assert figure.money_year == row.currency_year
        assert (figure.low, figure.high, figure.range_source) == (
            row.range_low,
            row.range_high,
            row.range_source,
        )
    for row in pack.values():
        figure = next(f for f in figures if f.pack_key == row.key)
        assert figure.projection_year == row.projection_year

    technology = "transformer.tr_132_33_40"
    transformer = next(
        entry for entry in entries if entry.pack_technology == technology
    )
    assert transformer.id == "type:TR_132_33_40"
    assert "transformer" in transformer.name.casefold()
    assert transformer.size == (40, "MVA")
    assert transformer.voltages_kv == (132, 33)
    assert any(figure.label == "Rated power" for figure in transformer.figures)
    expected = sorted(row.key for row in pack.values() if row.technology == technology)
    assert shelves.left_out(pack, (e for e in entries if e != transformer)) == expected
    with pytest.raises(FrozenInstanceError):
        transformer.mark = "sourced"


def test_switchgear_keeps_the_catalogue_peak_rating():
    entries = _collect(load_defaults_pack(), types=load_asset_library())
    switchgear = [entry for entry in entries if entry.kind == "Switchgear"]
    assert switchgear
    for entry in switchgear:
        figures = {figure.label: figure for figure in entry.figures}
        peak = figures["Peak current"]
        assert peak.unit == "kA"
        assert peak.value == 2.5 * figures["Short-circuit current"].value


def test_counts_balance_in_base_and_every_regional_pack():
    marks = ("sourced", "assumed", "yours", "missing")
    for region in (None, *available_regions()):
        pack = load_defaults_pack(region=region)
        entries = _collect(pack, types=load_asset_library())
        for e in entries:
            no_values = bool(e.figures) and all(f.value is None for f in e.figures)
            assert (e.mark == "missing") == no_values
        counts = shelves.counts(entries)
        assert set(counts) == {"equipment", "prices", "series", "rules"}
        assert counts["rules"] == dict.fromkeys(("total", *marks), 0)
        assert sum(values["total"] for values in counts.values()) == len(entries)
        for shelf, values in counts.items():
            assert sum(values[mark] for mark in marks) == values["total"]
            assert values["total"] == sum(entry.shelf == shelf for entry in entries)
        assert not shelves.left_out(pack, entries)
        if region:
            missing = set(pack.region_info.unpriced)
            for entry in entries:
                regional_gaps = [f for f in entry.figures if f.pack_key in missing]
                assert all(
                    f.value is None and f.label in entry.missing for f in regional_gaps
                )
                if regional_gaps and regional_gaps == list(entry.figures):
                    assert entry.name != regional_gaps[0].label


def test_shelf_load_uses_the_selected_regional_version(monkeypatch):
    monkeypatch.setattr(shelves, "_org_entries", lambda *args: ())
    entries = shelves.load(None, UUID(int=1), region="uk", version="2026-10-26")
    versions = {entry.origin_version for entry in entries if entry.pack_technology}
    assert versions == {"2026-10-26+uk"}


def test_shelf_load_rejects_a_region_without_a_version():
    with pytest.raises(ValueError, match="Select a version"):
        shelves.load(None, UUID(int=1), region="uk")


def test_illustrative_values_and_explicit_assumptions_mark_entries_but_ranges_do_not():
    pack = load_defaults_pack()
    sample = next(
        row for row in pack.cost_values if row.value is not None and row.range
    )
    assumed_range = sample.range.model_copy(update={"source": "assumed"})
    examples = (
        ("demo-a", "Example generator", "Published catalogue", True),
        ("demo-b", "Measured generator", "Published catalogue", False),
        ("demo-c", "Assumed generator", "assumed", False),
    )
    rows = []
    for key, label, source, illustrative in examples:
        row = dict(key=key, technology=key, label=label, source=source)
        row.update(illustrative=illustrative, range=assumed_range)
        rows.append(sample.model_copy(update=row))
    entries = {
        e.pack_technology: e
        for e in _collect(pack.model_copy(update={"cost_values": rows}))
    }
    assert entries["demo-a"].mark == entries["demo-c"].mark == "assumed"
    assert entries["demo-a"].assumed_because == ("Example generator",)
    assert entries["demo-c"].assumed_because == ("Assumed generator",)
    assert entries["demo-b"].mark == "sourced"
    assert entries["demo-b"].figures[0].range_source == "assumed"


def test_unavailable_pack_values_are_named_and_never_zero():
    pack = load_defaults_pack()
    rows = [row for row in pack.values() if row.status == "not_available"]
    assert rows
    entries = _collect(pack)
    found = {f.pack_key: (e, f) for e in entries for f in e.figures}
    for row in rows:
        entry, figure = found[row.key]
        assert figure.label in entry.missing and figure.value is None


@pytest.mark.parametrize(
    "query",
    [
        "transformer 110 to 33 kV, 40 MVA",
        "transformer 33/110 kV, 40000 kVA",
        "transformer 110000 to 33000 V, 40000kVA",
    ],
)
def test_search_nearest_rating_in_matching_voltages(query):
    entries = [_entry(number) for number in (125, 40, 63)]
    hits = shelves.search(entries, query)
    assert [hit.entry.size[0] for hit in hits] == [40, 63, 125]
    assert hits[0].score > hits[1].score > hits[2].score


def test_search_keeps_dimensions_separate_and_explains_unmatched_numbers():
    real = _entry(40, "MW")
    apparent = _entry(40, "MVA")
    energy = _entry(40, "MWh")
    wrong_voltage = _entry(40, "MW", voltages=(110, 20), id="wrong-voltage")
    entries = [apparent, wrong_voltage, energy, real]
    hits = shelves.search(entries, "sample transformer 110 to 33 kV, 40000 kW")
    assert hits[0].entry == real
    why = {hit.entry.id: " ".join(hit.why) for hit in hits}
    assert "33 kV: no matching voltage" in why[wrong_voltage.id]
    assert "40000 kW: no matching power" in why[apparent.id]
    assert "40000 kW: no matching power" in why[energy.id]
    assert shelves.search(entries, "40000 kWh")[0].entry == energy
    assert not shelves.search(entries, "transformer imaginary 40 MVA")
    assert shelves.search(entries, "transformer 907")[0].why
    assert not shelves.search(entries, "z" * 200 + " transformer")
    assert shelves.search(entries, "transformer".ljust(200) + " imaginary")


def test_search_breaks_ties_by_name_then_id_and_respects_limit():
    b = _entry(40, id="type:b")
    a = replace(b, id="type:a")
    earlier_name = replace(b, id="type:z", name="A transformer")
    wanted = [earlier_name, a, b]
    for entries in ([b, a, earlier_name], reversed(wanted)):
        hits = shelves.search(entries, "transformer", limit=2)
        assert [h.entry for h in hits] == wanted[:2]
    assert not shelves.search(wanted, "", limit=0)


def test_search_of_two_thousand_entries():
    entries = [_entry(number, id=f"type:{number}") for number in range(1, 2001)]
    started = perf_counter()
    for _ in range(3):
        hits = shelves.search(entries, "transformer 110 to 33 kV, 40000 kVA")
        assert hits[0].entry.size == (40, "MVA")
    assert (perf_counter() - started) / 3 < 1.0


def test_fits_unknown_information_and_explicit_mismatch():
    entry = replace(_entry(40), country="DE")
    assert shelves.fits(entry, voltages_kv=(33, 110), country="de") is True
    assert shelves.fits(entry, voltages_kv=(110, 20), country="DE") is False
    assert shelves.fits(entry, voltages_kv=(), country="NL") is False
    without_country = replace(entry, country=None)
    without_voltage = replace(entry, voltages_kv=())
    assert shelves.fits(without_country, voltages_kv=(33,), country="DE") is None
    assert shelves.fits(without_voltage, voltages_kv=(33,), country="DE") is None
    assert shelves.fits(without_voltage, voltages_kv=(33,), country="NL") is False


def test_caller_supplied_rules_are_listed():
    supplied = dict(id="de-grid", name="Grid rule", country="DE", origin_version=2)
    supplied["figures"] = [shelves.Figure("Voltage", 110, "kV", source="assumed")]
    entries = _collect(load_defaults_pack(), rules=[supplied])
    rule = next(e for e in entries if e.shelf == "rules")
    assert rule.name == supplied["name"]
    assert (rule.mark, rule.origin_version) == ("assumed", 2)
    assert shelves.fits(rule, voltages_kv=(), country="DE") is True


def test_load_scopes_both_stores_and_preserves_unreadable_entries(
    _auth_db, seeded_identity, second_identity, tmp_path, monkeypatch
):
    for store in (items, series_store):
        monkeypatch.setattr(store, "_default_root", lambda: tmp_path)
    own_org = UUID(str(seeded_identity["org_id"]))
    other_org = UUID(str(second_identity["org_id"]))
    _, session = _auth_db
    payload = {"kind": "firm", "import_cap_mw": 70.0, "available_from": "2030-01-01"}
    timestamps = pd.date_range("2030", periods=2, freq="h", tz="UTC")
    curve = pd.Series([11.0, 12.0], index=timestamps)
    kind = "connection_agreement"
    bad_items = ("broken-agreement", "invalid-hash", "invalid-provider")
    bad_series = ("broken-series", "unreadable-metadata", "invalid-label")
    with session() as db:
        for org, prefix in ((own_org, "ours"), (other_org, "other")):
            items.put_item(db, org, kind, f"{prefix}-agreement", payload)
            series_store.put_series(
                db, org, f"{prefix}-series", curve, {"label": "Our curve"}
            )
        for name in bad_items:
            items.put_item(db, own_org, kind, name, payload)
        for name in bad_series:
            series_store.put_series(db, own_org, name, curve, {})
        for row in db.scalars(select(LibraryItem).where(LibraryItem.org_id == own_org)):
            if row.name == "unreadable-metadata":
                row.meta_json = "{invalid"
            elif row.name == "invalid-hash":
                row.hash = "bad"
            elif row.name == "invalid-provider":
                row.meta_json = '{"provider":["invalid"]}'
            elif row.name == "invalid-label":
                row.meta_json = '{"label":7}'
            elif row.name.startswith("broken"):
                series_store.library_file(tmp_path, own_org, row.path).unlink()
        db.commit()

        with patch.object(items, "latest_ref", wraps=items.latest_ref) as retry:
            ours = {entry.id: entry for entry in shelves.load(db, own_org)}
            names = {call.args[-1] for call in retry.call_args_list}
            assert "invalid-hash" in names and "other-agreement" not in names
        other = {entry.id: entry for entry in shelves.load(db, other_org)}

    broken_ids = {f"item:{kind}:{name}" for name in bad_items}
    broken_ids.update(f"series:{name}" for name in bad_series)
    assert {id for id, e in ours.items() if e.mark == "yours"} == (
        {f"item:{kind}:ours-agreement", "series:ours-series"} | broken_ids
    )
    assert {id for id, e in other.items() if e.mark == "yours"} == {
        f"item:{kind}:other-agreement",
        "series:other-series",
    }
    assert ours["series:ours-series"].name == "Our curve"
    assert not broken_ids & other.keys()
    for id in broken_ids:
        assert ours[id].unreadable and "unreadable" in ours[id].name.casefold()
    for kind, mark in (("tariff", "sourced"), ("contract", "assumed")):
        for name in common.names(kind):
            key = f"item:{kind}:{name}"
            assert ours[key] == other[key]
            assert ours[key].mark == mark
            if mark == "assumed":
                assert ours[key].assumed_because == (ours[key].figures[0].label,)


@pytest.mark.parametrize("damage", ["name", "figure"])
def test_bad_stored_fields_leave_one_searchable_unreadable_entry_each(
    _auth_db, seeded_identity, tmp_path, monkeypatch, damage
):
    monkeypatch.setattr(items, "_default_root", lambda: tmp_path)
    org = UUID(str(seeded_identity["org_id"]))
    _, session = _auth_db
    broken, good = set(), set()
    cases = [
        ("tariff", TARIFF, "rate"),
        ("contract", PPA, "price"),
        ("contract", common.payload("contract", "eu-cfd"), "strike"),
        ("connection_agreement", AGREEMENT, "import_cap_mw"),
    ]
    with session() as db:
        for kind, payload, field in cases:
            valid = f"valid-{field}"
            items.put_item(db, org, kind, valid, payload)
            good.add(f"item:{kind}:{valid}")
            wrong_type = 123 if damage == "name" else "unpriced"
            bad = (wrong_type, True, float("nan"), float("inf"), 10**400, [], {})
            for i, value in enumerate(bad):
                name = f"broken-{field}-{i}"
                items.put_item(db, org, kind, name, payload)
                row = db.scalar(
                    select(LibraryItem).where(
                        LibraryItem.org_id == org, LibraryItem.name == name
                    )
                )
                # Keep the digest valid so a malformed payload reaches the reader.
                path = items.library_file(tmp_path, org, row.path)
                data = json.loads(path.read_bytes())
                if damage == "name":
                    data["name"] = value
                elif field == "rate":
                    data["items"][0]["periods"][0][field] = value
                else:
                    data[field] = value
                raw = json.dumps(data).encode()
                path.write_bytes(raw)
                row.hash = hashlib.sha256(raw).hexdigest()
                broken.add(f"item:{kind}:{name}")
        db.commit()
        entries = shelves.load(db, org)

    ours = {e.id: e for e in entries if e.mark == "yours"}
    tariff = ours["item:tariff:valid-rate"]
    assert tariff.country == TARIFF["jurisdiction"]
    assert [(f.value, f.unit) for f in tariff.figures] == [
        (period["rate"], "EUR/kWh") for period in TARIFF["items"][0]["periods"]
    ]
    assert set(ours) == broken | good
    assert {key for key, e in ours.items() if e.unreadable} == broken
    assert all(ours[key].figures[0].value is None for key in broken)
    assert all(ours[key].figures[0].value is not None for key in good)
    assert shelves.counts(entries)["prices"]["yours"] == len(ours)
    assert {h.entry.id for h in shelves.search(entries, "unreadable")} == broken
    json.dumps([asdict(e) for e in ours.values()], allow_nan=False)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,000 kVA", 1),
        ("40,5 MVA", 40.5),
        ("1,000,000 VA", None),
        ("1,000,000 kVA", 1000),
    ],
)
def test_numeric_queries_read_the_whole_rating(text, expected):
    entries = [_entry(n) for n in (0, 1, 5, 40.5, 1000)]
    hits = shelves.search(entries, text)
    if expected is None:
        assert not hits
    else:
        assert hits[0].entry.size == (expected, "MVA")
        assert hits[0].why == (f"{text}: rated {expected:g} MVA",)


def test_numeric_queries_drop_unrelated_entries_but_keep_partial_matches():
    transformer = _entry(40)
    real = _entry(3, "MW")
    assert not shelves.search([transformer], "2 MW")
    assert not shelves.search([transformer], "907")
    assert not shelves.search([transformer], "20 kV")
    assert [h.entry for h in shelves.search([transformer, real], "2 MW")] == [real]
    partial = shelves.search([transformer], "110 kV 2 MW")
    assert partial[0].entry == transformer
    assert partial[0].score < shelves.search([transformer], "110 kV")[0].score
    assert "2 MW: no matching power" in partial[0].why
    assert shelves.search([transformer], "")[0].entry == transformer


def test_cable_current_in_amperes_and_kiloamperes():
    entries = _collect(load_defaults_pack(), types=load_asset_library())
    hits = shelves.search(entries, "cable 20 kV 300 A")
    assert hits and hits[0].entry.kind == "Cable"
    assert 20 in hits[0].entry.voltages_kv
    assert "300 A: rated" in " ".join(hits[0].why)
    for rating in ("0.3 kA", "0,300 kA"):
        other = shelves.search(entries, f"cable 20 kV {rating}")
        assert [(h.entry, h.score) for h in hits] == [(h.entry, h.score) for h in other]


def test_campus_prices_keep_the_library_year():
    types = load_asset_library()
    pack = load_defaults_pack().model_copy(update={"cost_values": []})
    entries = _collect(pack, types=types)
    campus = (e for e in entries if e.id.startswith("type:"))
    costs = [f for e in campus for f in e.figures if f.unit.startswith("EUR")]
    assert costs and {f.money_year for f in costs} == {types["price_year"]}


def test_search_matches_plurals_and_ignores_joining_words():
    entries = _collect(load_defaults_pack(), types=load_asset_library())
    for plural, singular in (
        ("transformers", "transformer"),
        ("batteries", "battery"),
        ("cables", "cable"),
        ("gensets", "genset"),
    ):
        hits = shelves.search(entries, singular)
        assert hits and hits == shelves.search(entries, plural)
    for words, plain in (
        ("a transformer with 40 MVA", "transformer 40 MVA"),
        ("transformer from 110 kV to 33 kV", "transformer 110/33 kV"),
        ("cable for 20 kV and 300 A", "cable 20 kV 300 A"),
    ):
        assert shelves.search(entries, words) == shelves.search(entries, plain)


def test_name_or_kind_outranks_a_source_mention():
    real = _entry(1.6)
    source = replace(real, name="A converter", kind="Converter", source="Transformers")
    hits = shelves.search([source, real], "transformers")
    assert [h.entry for h in hits] == [real, source]
    assert hits[0].score > hits[1].score
    assert (
        shelves.search([_entry(16), real], "transformer 110/33 kV 1,600 kVA")[0].entry
        == real
    )
