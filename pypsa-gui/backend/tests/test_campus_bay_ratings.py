# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The rated current and the price of a switchgear bay as project inputs (owner decision BAY-RATING-1)."""

from __future__ import annotations

import pytest
import yaml
from fastapi import HTTPException

from services import campus_bay_ratings as br
from services import campus_electrical_service as ce
from services import equipment_schedule as es
from tests.test_campus_electrical_service import (  # noqa: F401  (fixtures)
    default_library_text,
    hub,
    user_and_db,
)


def _switchgear(text, kv):
    return [e for e in yaml.safe_load(text)["switchgear"] if e["vn_kv"]["value"] == kv]


def _levels(out):
    return {x["vn_kv"]: x for x in out["levels"]}


def _still_library(level):
    return {p["id"] for p in level["prices"] if p["still_library"]}


def test_the_default_is_the_librarys_and_marked_assumed(hub):  # noqa: F811
    got = _levels(br.get_bay_ratings(hub))
    assert list(got) == [132.0, 110.0, 33.0, 20.0, 11.0]  # no campus file yet
    assert got[11.0] == {
        "vn_kv": 11.0,
        "i_rated_a": 1250.0,
        "source": "assumed",
        "differs": False,
        "prices": [
            {
                "id": e["id"],
                "ik_rated_ka": e["ik_rated_ka"]["value"],
                "price_eur": e["capex_eur"]["value"],
                "source": e["capex_eur"]["source"],
                "still_library": None,
            }
            for e in _switchgear(default_library_text(), 11.0)
        ],
    }
    ratings = [p["ik_rated_ka"] for p in got[11.0]["prices"]]
    assert ratings == sorted(ratings) and len(ratings) > 1
    money = br.get_bay_ratings(hub)
    assert (money["price_year"], money["currency"]) == (2025, "EUR")
    assert (got[132.0]["i_rated_a"], got[132.0]["source"]) == (3150.0, "datasheet")


def test_only_the_campus_voltages_show_and_one_without_switchgear_is_named(hub):  # noqa: F811
    ce.draft(hub)
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    levels = {spec["campus"]["pcc"]["vn_kv"]}
    levels |= {b["vn_kv"] for b in spec["campus"]["buses"].values()}
    assert set(_levels(br.get_bay_ratings(hub))) == levels
    spec["campus"]["pcc"]["vn_kv"] = 220.0
    path.write_text(yaml.safe_dump(spec))
    out = br.get_bay_ratings(hub)
    assert out["not_priced_kv"] == [220.0] and 220.0 not in _levels(out)


def test_a_typed_value_is_kept_in_the_projects_library_and_nothing_else_changes(hub):  # noqa: F811
    out = _levels(br.save_bay_ratings(hub, {11.0: 2500}))
    assert (out[11.0]["i_rated_a"], out[11.0]["source"]) == (2500.0, "declared")
    # the page says that the price is still the library's
    assert _still_library(out[11.0]) == {p["id"] for p in out[11.0]["prices"]}
    assert out[33.0]["source"] == "assumed" and _still_library(out[33.0]) == set()
    out = _levels(br.save_bay_ratings(hub, {11.0: 630}))
    assert {p["still_library"] for p in out[11.0]["prices"]} == {"lower"}
    out = _levels(br.save_bay_ratings(hub, {11.0: 2500}))
    assert {p["still_library"] for p in out[11.0]["prices"]} == {"higher"}
    lib = ce.get_library(hub)
    assert lib["is_default"] is False
    old, new = default_library_text().splitlines(), lib["yaml"].splitlines()
    changed = [b for a, b in zip(old, new, strict=True) if a != b]
    assert changed == [
        '    i_rated_ka: {value: 2.5, source: declared, note: "typed by the user"}'
    ] * len(_switchgear(lib["yaml"], 11.0))


def test_a_changed_price_ends_the_remark(hub):  # noqa: F811
    br.save_bay_ratings(hub, {11.0: 2500})
    data = yaml.safe_load(ce.get_library(hub)["yaml"])
    for e in data["switchgear"]:
        if e["vn_kv"]["value"] == 11.0:
            e["capex_eur"] = {"value": 60000, "source": "datasheet"}
    ce.save_library(hub, yaml.safe_dump(data))
    assert _still_library(_levels(br.get_bay_ratings(hub))[11.0]) == set()


@pytest.mark.parametrize("flow", [False, True])
def test_an_older_library_without_the_field_gets_it(hub, flow):  # noqa: F811
    data = yaml.safe_load(default_library_text())
    for e in data["switchgear"]:
        del e["i_rated_ka"]
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=flow)
    ce.save_library(hub, text)
    assert _levels(br.get_bay_ratings(hub))[20.0]["i_rated_a"] is None
    out = _levels(br.save_bay_ratings(hub, {20.0: 1600, 132.0: 4000}))
    assert (out[20.0]["i_rated_a"], out[132.0]["i_rated_a"]) == (1600.0, 4000.0)
    assert out[11.0]["i_rated_a"] is None
    # no rated current is not a changed one
    assert (out[11.0]["differs"], _still_library(out[11.0])) == (False, set())
    kept = yaml.safe_load(ce.get_library(hub)["yaml"])
    for e in kept["switchgear"]:
        assert ("i_rated_ka" in e) is (e["vn_kv"]["value"] in (20.0, 132.0))
        e.pop("i_rated_ka", None)
    assert kept == data


def test_entries_of_one_voltage_with_different_ratings_say_so(hub):  # noqa: F811
    data = yaml.safe_load(default_library_text())
    entry = next(e for e in data["switchgear"] if e["vn_kv"]["value"] == 33.0)
    entry["i_rated_ka"]["value"] = 2.0
    ce.save_library(hub, yaml.safe_dump(data))
    level = _levels(br.get_bay_ratings(hub))[33.0]
    assert (level["i_rated_a"], level["source"], level["differs"]) == (None, None, True)


@pytest.mark.parametrize("amps", [100, 10000])
def test_both_ends_of_the_range_are_accepted(hub, amps):  # noqa: F811
    assert _levels(br.save_bay_ratings(hub, {11.0: amps}))[11.0]["i_rated_a"] == amps


@pytest.mark.parametrize(
    "amps, said",
    [
        (0, "between 100 and 10000 A, got 0 A"),
        (-1250, "between 100 and 10000 A, got -1250 A"),
        (1.25, "between 100 and 10000 A, got 1.25 A"),  # typed in kA
        (10001, "between 100 and 10000 A"),
        (float("nan"), "between 100 and 10000 A"),
        (
            None,
            "Give the rated current per switchgear bay at 11 kV in amperes, as a number",
        ),
        (
            True,
            "Give the rated current per switchgear bay at 11 kV in amperes, as a number",
        ),
    ],
)
def test_a_wrong_value_is_refused_in_words_and_nothing_is_kept(hub, amps, said):  # noqa: F811
    with pytest.raises(HTTPException) as exc:
        br.save_bay_ratings(hub, {33.0: 2000, 11.0: amps})
    assert exc.value.status_code == 422 and said in exc.value.detail
    assert ce.get_library(hub)["is_default"] is True


@pytest.mark.parametrize(
    "amps, said",
    [({}, "at least one switchgear bay"), ({66.0: 2000}, "no switchgear at 66 kV")],
)
def test_no_voltage_or_an_unknown_one_is_refused(hub, amps, said):  # noqa: F811
    with pytest.raises(HTTPException) as exc:
        br.save_bay_ratings(hub, amps)
    assert exc.value.status_code == 422 and said in exc.value.detail


def test_a_change_makes_the_run_out_of_date_and_the_next_one_counts_with_it(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {"k": 1, "pf": 0.95})
    before = es.for_project(hub)
    kv = min(_levels(br.get_bay_ratings(hub)))
    said = {
        a["unit"]: a for a in before["assumptions"] if a["name"] == "bay_rated_current"
    }
    assert said[f"A at {kv:g} kV"]["value"] == "1250"
    assert said[f"A at {kv:g} kV"]["source"] == "assumed"
    assert said[f"A at {kv:g} kV"]["label"] == "Rated current per switchgear bay"
    assert ce.get_state(hub)["stale"] is False and before["stale"] is False

    br.save_bay_ratings(hub, {kv: 200})
    assert ce.get_state(hub)["stale"] is True and es.for_project(hub)["stale"] is True

    ce.run(hub, {"k": 1, "pf": 0.95})
    after = es.for_project(hub)
    said = {
        a["unit"]: a for a in after["assumptions"] if a["name"] == "bay_rated_current"
    }
    assert (said[f"A at {kv:g} kV"]["value"], said[f"A at {kv:g} kV"]["source"]) == (
        "200",
        "declared",
    )

    def bays(out):
        return sum(
            r["quantity"]
            for r in out["rows"]
            if r["kind"] == "switchgear" and f"({kv:g} kV)" in r["location"]
        )

    assert bays(after) > bays(before)
    assert ce.get_state(hub)["stale"] is False and after["stale"] is False


def test_a_typed_price_changes_one_entry_and_nothing_else(hub):  # noqa: F811
    first, second = (e["id"] for e in _switchgear(default_library_text(), 11.0)[:2])
    out = _levels(br.save_bay_ratings(hub, {11.0: 2500}, {first: 60000}))
    prices = {p["id"]: p for p in out[11.0]["prices"]}
    assert (prices[first]["price_eur"], prices[first]["source"]) == (60000, "declared")
    assert _still_library(out[11.0]) == set(prices) - {first} and second in prices
    want = yaml.safe_load(default_library_text())
    for e in want["switchgear"]:
        if e["vn_kv"]["value"] == 11.0:
            e["i_rated_ka"] = {
                "value": 2.5,
                "source": "declared",
                "note": "typed by the user",
            }
        if e["id"] == first:
            e["capex_eur"] = {
                "value": 60000,
                "source": "declared",
                "note": "typed by the user",
            }
    assert yaml.safe_load(ce.get_library(hub)["yaml"]) == want
    # the library's own price, typed by the user, is the user's: no remark
    out = _levels(br.save_bay_ratings(hub, {}, {second: prices[second]["price_eur"]}))
    assert second not in _still_library(out[11.0])
    assert out[11.0]["i_rated_a"] == 2500.0  # a price alone keeps the rated current


@pytest.mark.parametrize("eur", [1000, 10_000_000, 60000.5, 69000.123456])
def test_a_price_in_the_range_is_kept_as_typed(hub, eur):  # noqa: F811
    name = _switchgear(default_library_text(), 11.0)[0]["id"]
    out = _levels(br.save_bay_ratings(hub, {}, {name: eur}))
    assert {p["id"]: p["price_eur"] for p in out[11.0]["prices"]}[name] == eur


@pytest.mark.parametrize(
    "eur, said",
    [
        (0, "between 1,000 and 10,000,000 EUR, got 0 EUR"),
        (-5, "got -5 EUR"),
        (60, "got 60 EUR"),  # typed in thousands
        (999.99, "got 999.99 EUR"),
        (10_000_001, "got 10,000,001 EUR"),
        (float("nan"), "between 1,000 and 10,000,000 EUR"),
        (None, "kA in EUR, as a number, for example 60000."),
        (True, "Give the price per switchgear bay at 11 kV, "),
    ],
)
def test_a_wrong_price_is_refused_in_words_and_nothing_is_kept(hub, eur, said):  # noqa: F811
    name = _switchgear(default_library_text(), 11.0)[0]["id"]
    with pytest.raises(HTTPException) as exc:
        br.save_bay_ratings(hub, {33.0: 2000}, {name: eur})
    assert exc.value.status_code == 422 and said in exc.value.detail
    assert ce.get_library(hub)["is_default"] is True


def test_the_money_is_the_librarys_own(hub):  # noqa: F811
    ce.draft(hub)
    ce.save_library(
        hub, default_library_text().replace("\ncurrency: EUR\n", "\ncurrency: USD\n")
    )
    assert br.get_bay_ratings(hub)["currency"] == "USD"
    name = _switchgear(default_library_text(), 11.0)[0]["id"]
    for price, said in ((60, "10,000,000 USD, got 60 USD."), (None, "kA in USD, as")):
        with pytest.raises(HTTPException) as exc:
            br.save_bay_ratings(hub, {}, {name: price})
        assert said in exc.value.detail and "EUR" not in exc.value.detail
    assert br.save_bay_ratings(hub, {}, {name: 60000})["currency"] == "USD"
    ce.run(hub, {"k": 1, "pf": 0.95})
    said = [
        a["unit"]
        for a in es.for_project(hub)["assumptions"]
        if a["name"] == "bay_price"
    ]
    assert said and all(u.startswith("USD at ") for u in said)


def test_an_unknown_entry_and_one_given_twice_are_refused(hub):  # noqa: F811
    with pytest.raises(HTTPException) as exc:
        br.save_bay_ratings(hub, {}, {"NOPE": 60000})
    assert exc.value.status_code == 422 and "no switchgear “NOPE”" in exc.value.detail
    assert br.by_entry(None) == {}
    with pytest.raises(HTTPException) as exc:
        br.by_entry([{"id": "A", "price_eur": 60000}, {"id": "A", "price_eur": 70000}])
    assert exc.value.status_code == 422 and "“A” is given twice" in exc.value.detail


def test_a_changed_price_reaches_the_schedule_and_the_investment(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {"k": 1, "pf": 0.95})
    before = es.for_project(hub)
    row = next(
        r for r in before["rows"] if r["kind"] == "switchgear" and r["capex_eur"]
    )
    old = row["capex_eur"] / row["quantity"]
    br.save_bay_ratings(hub, {}, {row["library_id"]: old + 10000})
    assert ce.get_state(hub)["stale"] is True and es.for_project(hub)["stale"] is True
    ce.run(hub, {"k": 1, "pf": 0.95})
    out = es.for_project(hub)
    after = next(r for r in out["rows"] if r["asset"] == row["asset"])
    assert after["quantity"] == row["quantity"]
    assert after["capex_eur"] == pytest.approx(row["quantity"] * (old + 10000))
    said = [
        a
        for a in out["assumptions"]
        if a["name"] == "bay_price" and a["source"] == "declared"
    ]
    (only,) = said
    assert float(only["value"]) == pytest.approx(old + 10000)
    assert only["label"] == "Price per switchgear bay" and " kA" in only["unit"]


def test_the_schedule_lists_only_the_prices_of_the_bays_it_counts(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {"k": 1, "pf": 0.95})
    out = es.for_project(hub)
    used = {r["library_id"] for r in out["rows"] if r["kind"] == "switchgear"}
    entries = yaml.safe_load(default_library_text())["switchgear"]
    want = {
        f"EUR at {e['vn_kv']['value']:g} kV, {e['ik_rated_ka']['value']:g} kA"
        for e in entries
        if e["id"] in used
    }
    assert 0 < len(want) < len(entries)
    said = [a["unit"] for a in out["assumptions"] if a["name"] == "bay_price"]
    assert sorted(said) == sorted(want)


def test_the_schedule_says_which_bays_have_no_price(tmp_path):
    from gridspine.templates.campus_assets import load_asset_library
    from tests.test_equipment_schedule import _run

    lib = load_asset_library()
    lib["switchgear"] = [e for e in lib["switchgear"] if e["vn_kv"]["value"] != 110.0]
    rows = es._switchgear(_run(tmp_path), {"buses": {}, "pcc": {}}, lib)
    said = "Bays not priced at 110 kV: the library has no switchgear there."
    assert {r["asset"]: said in r["governing"] for r in rows} == {
        "PCC switchgear": True,
        "MV1 switchgear": False,
        "MV2 switchgear": False,
    }


# ── the assistant's two tools ───────────────────────────────────────────────


def test_a_voltage_given_twice_is_refused():
    assert (
        br.by_voltage(None) == {}
    )  # the call left the list out: refused as an empty one
    with pytest.raises(HTTPException) as e:
        br.by_voltage(
            [{"vn_kv": 11, "i_rated_a": 1000}, {"vn_kv": 11.0, "i_rated_a": 2000}]
        )
    assert e.value.status_code == 422 and "11 kV is given twice" in e.value.detail


def test_the_assistant_reads_and_sets_only_the_voltage_it_names(hub):  # noqa: F811
    from services import chat_tools

    before = chat_tools.DISPATCHERS["campus_get_switchgear_bays"](project_id=hub.name)
    assert before == br.get_bay_ratings(hub)
    out = _levels(
        chat_tools.DISPATCHERS["campus_set_switchgear_bays"](
            project_id=hub.name, levels=[{"vn_kv": 11, "i_rated_a": 2500}]
        )
    )
    assert (out[11.0]["i_rated_a"], out[11.0]["source"]) == (2500.0, "declared")
    assert out[33.0] == _levels(before)[33.0]
    with pytest.raises(HTTPException) as e:
        chat_tools.DISPATCHERS["campus_set_switchgear_bays"](
            project_id=hub.name, levels=[{"vn_kv": 11, "i_rated_a": 0}]
        )
    assert e.value.status_code == 422
    assert _levels(br.get_bay_ratings(hub))[11.0]["i_rated_a"] == 2500.0
    name = out[11.0]["prices"][0]["id"]
    out = chat_tools.DISPATCHERS["campus_set_switchgear_bays"](
        project_id=hub.name, prices=[{"id": name, "price_eur": 60000}]
    )
    assert _levels(out)[11.0]["prices"][0]["price_eur"] == 60000
    assert _levels(out)[11.0]["i_rated_a"] == 2500.0


def _block(first_line, entry):
    """One list entry as block text, starting with this line."""
    rest = yaml.safe_dump(entry, sort_keys=False).splitlines()
    return "- " + "\n  ".join([first_line, *rest]) + "\n"


@pytest.mark.parametrize("shared", ["rating", "entry"])
def test_a_library_with_a_yaml_alias_is_refused_in_words_and_kept(hub, shared):  # noqa: F811
    data = yaml.safe_load(default_library_text())
    first, second = _switchgear(default_library_text(), 11.0)[:2]
    others = [e for e in data["switchgear"] if e["vn_kv"]["value"] != 11.0]
    data["switchgear"] = others
    text = yaml.safe_dump(data, sort_keys=False)
    rating = "{value: 1.25, source: assumed}"
    for e in (first, second):
        del e["i_rated_ka"]
    if shared == "rating":
        one, two = (
            _block(f"i_rated_ka: {r}", e)
            for r, e in ((f"&r {rating}", first), ("*r", second))
        )
    else:
        one = _block(f"i_rated_ka: {rating}", first).replace("- ", "- &base\n  ", 1)
        two = f"- <<: *base\n  id: {second['id']}\n"
    text = text.replace("switchgear:\n", "switchgear:\n" + one + two)
    ce.save_library(hub, text)
    with pytest.raises(HTTPException) as e:
        br.save_bay_ratings(hub, {11.0: 2500})
    assert (
        e.value.status_code == 422
        and "Change them in the equipment library" in e.value.detail
    )
    assert ce.get_library(hub)["yaml"] == text


def _refused_everywhere(hub):  # noqa: F811
    """GET, PUT and the assistant's card answer 422 in words."""
    from harness import edit_card
    from services import chat_tools

    said = []
    for ask in (
        lambda: br.get_bay_ratings(hub),
        lambda: br.save_bay_ratings(hub, {11.0: 2500}),
        lambda: chat_tools.DISPATCHERS["campus_get_switchgear_bays"](
            project_id=hub.name
        ),
    ):
        with pytest.raises(HTTPException) as e:
            ask()
        assert e.value.status_code == 422
        said.append(e.value.detail)
    with pytest.raises(HTTPException) as e:
        edit_card.preview(
            "campus_set_switchgear_bays",
            {
                "project_id": hub.name,
                "levels": [],
                "prices": [{"id": "SG_11_25p0", "price_eur": 60000}],
            },
        )
    assert e.value.status_code == 422
    return said


@pytest.mark.parametrize("text", ["switchgear: [", "", "[]", "switchgear: []\n"])
def test_a_damaged_stored_library_is_refused_in_words_and_kept(hub, text):  # noqa: F811
    path = ce.campus_dir(hub) / ce.LIBRARY_FILE
    path.write_text(text)
    assert all(isinstance(x, str) and x for x in _refused_everywhere(hub))
    assert path.read_text() == text


def test_a_stored_library_the_loader_stumbles_over_is_refused_in_words(  # noqa: F811
    hub,  # noqa: F811
    monkeypatch,
):
    def stumble(path):
        raise RecursionError

    monkeypatch.setattr(ce, "_load_library_file", stumble)
    assert all("cannot be read. Reset it" in x for x in _refused_everywhere(hub))


@pytest.mark.parametrize("what", [10**5000, "\udfff"], ids=["number", "text"])
def test_a_stored_library_an_answer_cannot_carry_is_refused_in_words(  # noqa: F811
    hub,  # noqa: F811
    monkeypatch,
    what,
):
    real = ce._load_library_file
    monkeypatch.setattr(
        ce, "_load_library_file", lambda path: {**real(path), "x": what}
    )
    assert all("cannot be read. Reset it" in x for x in _refused_everywhere(hub))


@pytest.mark.parametrize(
    "name, said",
    [("x" * 61, f"“{'x' * 60}…”"), ("x" * 60, f"“{'x' * 60}”"), ("a\udfff", "“a?”")],
)
def test_a_refusal_repeats_a_name_short_and_writable(hub, name, said):  # noqa: F811
    with pytest.raises(HTTPException) as unknown:
        br.save_bay_ratings(hub, {}, {name: 60000})
    with pytest.raises(HTTPException) as twice:
        br.by_entry([{"id": name, "price_eur": 1}] * 2)
    assert said in unknown.value.detail and said in twice.value.detail


@pytest.mark.parametrize("kv", ["high", True, 0, -11.0])
def test_a_campus_file_with_an_unusable_voltage_counts_as_none(hub, kv):  # noqa: F811
    every = br.get_bay_ratings(hub)
    ce.draft(hub)
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    assert br.get_bay_ratings(hub) != every
    spec["campus"]["pcc"]["vn_kv"] = kv
    path.write_text(yaml.safe_dump(spec))
    assert br.get_bay_ratings(hub) == every


def test_a_refused_value_reads_as_it_was_typed(hub):  # noqa: F811
    with pytest.raises(HTTPException) as e:
        br.save_bay_ratings(hub, {11.0: 10000.01})
    assert e.value.detail.endswith("got 10000.01 A.")


def test_reading_creates_nothing(hub):  # noqa: F811
    folder = ce.project_registry.project_dir(hub) / ce.SUBDIR
    assert not folder.exists()
    br.get_bay_ratings(hub)
    br.library_with_ratings(hub, {11.0: 2500})
    assert not folder.exists()


def test_only_an_entry_of_the_shipped_library_can_still_have_its_price():
    def entry(amps, eur=20_000):
        e = {"capex_eur": {"value": eur, "source": "assumed"}}
        return e | ({} if amps is None else {"i_rated_ka": {"value": amps}})

    assert br._still_library(entry(2.5), entry(1.25)) == "higher"
    assert br._still_library(entry(2.5), None) is None  # the user's own entry
    assert br._still_library(entry(2.5), entry(None)) is None
    assert br._still_library(entry(None), entry(1.25)) is None
