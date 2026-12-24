"""The readiness card, the stored runs and the battery's fields after E6-03: every load, generator and
battery that can emit harmonics is read, and one without its inputs never reads as 0 %."""

import json
import math
import re

import pytest
from services import campus_electrical_service as ce
from services.adequacy import grid_readiness as G
from tests.test_campus_background_harmonics import _run, drafted, hub, user_and_db  # noqa: F401  (fixtures)
from tests.test_grid_readiness import PROFILE, _harmonic_site, _rows


def _site(**it):
    n = _harmonic_site("linear", spectrum="")
    n.add("Load", "it_load", bus="mv", p_set=38.0)
    for col in ("rated_mva", "harmonic_source", "harmonic_spectrum"):
        n.loads[col] = [math.nan if col == "rated_mva" else ""] * len(n.loads)
    for col, v in it.items():
        n.loads.at["it_load", col] = v
    return n


def _two(tmp_path, n):
    rows = _rows(G.grid_readiness(tmp_path, n, PROFILE))
    return rows["harmonic_distortion"], rows["current_distortion"]


def test_a_six_pulse_load_no_longer_passes_at_zero(tmp_path):
    thd, tdd = _two(tmp_path, _site(rated_mva=40.0, harmonic_source="6-pulse"))
    by_hand = math.sqrt(
        sum(
            (h * 40.0 * p / 1400.0) ** 2
            for h, p in {
                5: 30,
                7: 12,
                11: 7,
                13: 5,
                17: 3,
                19: 2.5,
                23: 2.5,
                25: 2,
            }.items()
        )
    )
    assert thd["project_value"] == pytest.approx(by_hand) and thd["verdict"] == "warn"
    assert tdd["verdict"] == "warn" and tdd["project_value"] > tdd["limit"]
    for row in (thd, tdd):
        assert (
            row["target"]["component"] == "Load"
            and row["target"]["entity"] == "it_load"
        )
        assert (
            "eclared linear, so counted as no emission: Link compressor" in row["note"]
        )


def test_a_load_without_inputs_reads_unknown_and_shows_no_figure(tmp_path):
    for row in _two(tmp_path, _site()):
        assert row["verdict"] == "unknown" and row["project_value"] is None
        assert "Load it_load" in row["note"] and " 0 %" not in row["note"]
        assert (row["target"]["component"], row["target"]["entity"]) == (
            "Load",
            "it_load",
        )
    for row in _two(tmp_path, _site(harmonic_source="linear")):
        assert row["verdict"] == "pass"


def test_a_fail_with_a_unit_missing_stays_a_fail_and_shows_its_figure(tmp_path):
    n = _site(rated_mva=40.0, harmonic_source="6-pulse")
    n.add("StorageUnit", "ups", bus="mv", carrier="battery", p_nom=5.0)
    thd, tdd = _two(tmp_path, n)
    for row in (thd, tdd):
        assert row["verdict"] == "warn" and row["project_value"] > row["limit"]
        assert "Storage ups" in row["note"] and "t least" in row["note"]


def test_a_generator_puts_the_site_on_the_strictest_row_and_is_named(tmp_path):
    n = _site(harmonic_source="linear")
    before = _two(tmp_path, n)[1]
    n.add("Generator", "pv", bus="mv", carrier="solar", p_nom=5.0)
    n.generators["harmonic_source"] = ["", "linear"]
    after = _two(tmp_path, n)[1]
    assert after["limit"] < before["limit"] and "Generator pv" in after["note"]
    assert (
        "has generation" not in before["note"] and "ordinary row" not in before["note"]
    )
    assert "ordinary row" in after["note"] and "the site passes." in after["note"]


def test_a_mixed_site_that_fails_only_through_the_strict_reading_says_so(tmp_path):
    from gridspine.static import current_tdd as td

    n = _site(rated_mva=40.0, harmonic_spectrum="5: 4.5")
    before = _two(tmp_path, n)[1]
    n.add("Generator", "pv", bus="mv", carrier="solar", p_nom=5.0)
    n.generators["harmonic_source"] = ["", "linear"]
    after = _two(tmp_path, n)[1]
    assert before["verdict"] == "pass" and after["verdict"] == "warn"
    assert (
        "the site passes." in after["note"]
        and f"It fails {td.READING_ONLY}." in after["note"]
    )
    assert f" {td.READING}. " in after["note"]
    assert "IEEE 519-2014 (note c of its limit tables)" in td.READING
    assert "2022 edition" in td.READING
    assert "still to be confirmed" in td.READING


def test_a_linear_unit_without_a_rating_leaves_the_summed_load_current_unknown(
    tmp_path,
):
    n = _harmonic_site("linear", rated=math.nan)
    n.add("Link", "mill", bus0="mv", bus1="nh3", p_nom=5.0)
    n.links.loc[
        "mill", ["eh_process", "rated_mva", "harmonic_source", "harmonic_spectrum"]
    ] = [True, 5.0, "12-pulse", ""]
    n.links["eh_process"] = n.links["eh_process"].astype(bool)
    n.links.at["grid_import", "p_nom"] = (
        0.0  # no connection rating: I_L comes from the process units
    )
    row = _two(tmp_path, n)[1]
    assert row["verdict"] == "unknown"
    assert (
        row["target"]["entity"] == "compressor"
        and row["target"]["field"] == "rated_mva"
    )


@pytest.mark.parametrize(
    "edit",
    [
        lambda m: m.pop("harmonic_rule"),
        lambda m: m.update(harmonic_rule="process links only"),
    ],
)
def test_a_run_screened_under_another_rule_reads_out_of_date(drafted, edit):  # noqa: F811
    _run(drafted)
    assert ce.get_state(drafted)["stale"] is False
    path = ce.campus_dir(drafted) / "run" / ce.HARMONIC_EMISSION_META
    meta = json.loads(path.read_text())
    edit(meta)
    path.write_text(json.dumps(meta))
    assert ce.get_state(drafted)["stale"] is True


@pytest.mark.parametrize("text", ["[", "[]"])
def test_an_unreadable_record_of_the_rule_matches_no_rule(tmp_path, text):
    assert ce._harmonic_rule_pins(tmp_path) == []  # the screen did not run
    (tmp_path / ce.HARMONIC_EMISSION_META).write_text(text)
    (pin,) = ce._harmonic_rule_pins(tmp_path)
    assert pin.recorded is None and pin.read() == ce.cs.HARMONIC_RULE


def test_a_battery_takes_the_harmonic_fields_and_keeps_no_column_without_them(
    client, install_network
):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b", carrier="AC")
    install_network(n)
    assert (
        client.post(
            "/api/network/storage_units", json={"name": "plain", "bus": "b"}
        ).status_code
        == 201
    )
    assert (
        "harmonic_source" not in n.storage_units.columns
        and "rated_mva" not in n.storage_units.columns
    )
    body = {
        "name": "ups",
        "bus": "b",
        "rated_mva": 2.0,
        "harmonic_source": "active-front-end",
    }
    assert client.post("/api/network/storage_units", json=body).status_code == 201
    assert n.storage_units.at["ups", "harmonic_source"] == "active-front-end"
    assert n.storage_units.at["ups", "rated_mva"] == 2.0
    r = client.put(
        "/api/network/storage_units/ups",
        json={"name": "ups", "bus": "b", "harmonic_source": "24-pulse"},
    )
    assert (
        r.status_code == 422
        and n.storage_units.at["ups", "harmonic_source"] == "active-front-end"
    )


def test_a_store_on_the_ac_side_blocks_both_rows_and_says_what_to_do(tmp_path):
    n = _site(harmonic_source="linear")
    n.add("Store", "battery", bus="mv", e_nom=10.0)
    for row in _two(tmp_path, n):
        assert row["verdict"] == "unknown" and "Store battery" in row["note"]
        assert "draw it as a battery" in row["note"]
        assert (row["target"]["component"], row["target"]["entity"]) == (
            "Store",
            "battery",
        )


def test_a_genset_sets_the_strictest_row_and_blocks_nothing(tmp_path):
    n = _site(harmonic_source="linear")
    before = _two(tmp_path, n)[1]
    n.add("Generator", "genset", bus="mv", carrier="gas", p_nom=5.0)
    after = _two(tmp_path, n)[1]
    assert after["limit"] < before["limit"] and after["verdict"] == "pass"
    assert "has generation: Generator genset" in after["note"]


def test_storage_and_generation_carry_the_same_source_columns():
    from services.adequacy.eh_columns import eh_columns_for

    want = {"harmonic_source", "harmonic_spectrum", "rated_mva"}
    for component in ("StorageUnit", "Generator"):
        assert want <= set(eh_columns_for(component)), component


def test_the_go_to_names_the_field_that_is_missing(tmp_path):
    for it, field in (
        ({"harmonic_source": "6-pulse"}, "rated_mva"),
        ({"rated_mva": 40.0}, "harmonic_source"),
    ):
        for row in _two(tmp_path, _site(**it)):
            assert row["target"]["field"] == field


def test_a_known_part_below_the_limit_is_a_floor_and_no_figure(tmp_path):
    n = _site(rated_mva=1.0, harmonic_source="6-pulse")
    known, known_tdd = _two(tmp_path, n)
    for row in (known, known_tdd):
        assert row["verdict"] == "pass" and row["project_value"] > 0
    assert "t least" not in known["note"] and "THD" in known["note"]
    n.add("StorageUnit", "ups", bus="mv", carrier="battery", p_nom=5.0)
    thd, tdd = _two(tmp_path, n)
    for row in (thd, tdd):
        assert row["verdict"] == "unknown" and row["project_value"] is None
        assert "t least" in row["note"]
    assert re.search(r"THD 0\.\d+ %", thd["note"])  # the known part is said in words
    # nothing known at all: no "at least 0 %"; everything declared linear: a stated 0 %
    nothing, _ = _two(tmp_path, _site())
    assert "t least" not in nothing["note"] and "THD" not in nothing["note"]
    linear, _ = _two(tmp_path, _site(harmonic_source="linear"))
    assert "THD 0 %" in linear["note"] and "t least" not in linear["note"]


def test_one_store_has_and_two_have_no_inputs(tmp_path):
    n = _site(harmonic_source="linear")
    n.add("Store", "s1", bus="mv", e_nom=5.0)
    for row in _two(tmp_path, n):
        assert (row["target"]["component"], row["target"]["field"]) == ("Store", "bus")
        assert "Store s1 has no harmonic inputs" in row["note"]
    n.add("Store", "s2", bus="mv", e_nom=5.0)
    for row in _two(tmp_path, n):
        assert "Store s1, Store s2 have no harmonic inputs" in row["note"]


def test_only_a_unit_marked_ups_is_a_ups():
    units = {"a": {"kind": "ups"}, "b": {"kind": "bess"}, "c": "ups", "d": {}}
    assert G._ups_names({"units": units}) == {"a"}
    assert G._ups_names({"units": ["a"]}) == G._ups_names(None) == set()


def test_the_strict_reading_is_blamed_only_when_it_alone_fails(tmp_path):
    from gridspine.static import current_tdd as td

    def noted(**it):
        n = _site(**it)
        n.add("Generator", "pv", bus="mv", carrier="solar", p_nom=5.0)
        n.generators["harmonic_source"] = ["", "linear"]
        return _two(tmp_path, n)[1]

    both = noted(rated_mva=40.0, harmonic_source="6-pulse")
    assert both["verdict"] == "warn" and "the site fails." in both["note"]
    assert f"It fails {td.READING_ONLY}." not in both["note"]
    neither = noted(harmonic_source="linear")
    assert neither["verdict"] == "pass" and td.READING_ONLY not in neither["note"]


def test_a_load_behind_a_converter_is_named_as_counted_twice(tmp_path):
    n = _site(harmonic_source="linear")
    for row in _two(tmp_path, n):
        assert "counted beside" not in row["note"]
    n.add("Bus", "dc", carrier="DC", v_nom=1.0)
    n.add("Link", "rectifier", bus0="mv", bus1="dc", p_nom=5.0)
    n.add("Load", "servers", bus="dc", p_set=1.0)
    n.links["eh_process"] = n.links["eh_process"].fillna(False).astype(bool)
    for table, name in ((n.links, "rectifier"), (n.loads, "servers")):
        table.loc[name, ["rated_mva", "harmonic_source", "harmonic_spectrum"]] = [
            1.0,
            "6-pulse",
            "",
        ]
    for row in _two(tmp_path, n):
        assert "Load servers: counted beside the converter" in row["note"]


def _many(count, **it):
    """A site with ``count`` more loads, each with a long name."""
    n = _site(**it)
    names = [f"load_{i:05d}_" + "x" * 200 for i in range(count)]
    n.add("Load", names, bus="mv", p_set=1.0)
    for col in ("rated_mva", "harmonic_source", "harmonic_spectrum"):
        n.loads.loc[names, col] = n.loads.at["it_load", col]
    return n


@pytest.mark.parametrize(
    "it",
    [
        {},
        {"harmonic_source": "linear"},
        {"rated_mva": 1.0, "harmonic_source": "6-pulse"},
    ],
    ids=["missing", "linear", "demo"],
)
def test_the_answer_does_not_grow_with_the_number_of_elements(tmp_path, it):
    few, many = (
        json.dumps(G.grid_readiness(tmp_path, _many(count, **it), PROFILE), default=str)
        for count in (10, 300)
    )
    assert len(many) < len(few) + 500
    for row in _two(tmp_path, _many(300, **it)):
        assert (
            re.search(r" and 29[67] more", row["note"]) and "x" * 100 not in row["note"]
        )


def test_the_sources_are_read_once_per_answer(tmp_path, monkeypatch):
    from gridspine.ingest import harmonic_sources as hs

    calls = []
    real = hs.harmonic_units
    monkeypatch.setattr(
        hs, "harmonic_units", lambda *a, **kw: calls.append(1) or real(*a, **kw)
    )
    rows = _rows(G.grid_readiness(tmp_path, _site(), PROFILE))
    assert {"harmonic_distortion", "current_distortion", "voltage_unbalance"} <= set(
        rows
    )
    assert len(calls) == 1


@pytest.mark.parametrize("mva", [1000001.0, math.inf])
def test_an_impossible_rating_from_an_import_counts_as_missing(tmp_path, mva):
    for row in _two(tmp_path, _site(rated_mva=mva, harmonic_source="6-pulse")):
        assert row["verdict"] == "unknown" and row["project_value"] is None
        assert (
            "Load it_load: the Rated apparent power is no number up to" in row["note"]
        )
        assert row["target"]["field"] == "rated_mva"
    # in the load current it would make the distortion look small
    n = _harmonic_site("6-pulse", rated=mva)
    n.links["single_phase_share"] = [math.nan, 0.5]
    n.links.at["grid_import", "p_nom"] = 0.0
    rows = _rows(G.grid_readiness(tmp_path, n, PROFILE))
    for rid in ("harmonic_distortion", "current_distortion", "voltage_unbalance"):
        assert rows[rid]["verdict"] == "unknown", rid


def test_an_impossible_spectrum_from_an_import_reads_unknown_with_its_field(tmp_path):
    for row in _two(tmp_path, _site(rated_mva=1.0, harmonic_spectrum="5:1001")):
        assert row["verdict"] == "unknown" and "above 1,000 %" in row["note"]
        assert row["target"]["field"] == "harmonic_spectrum"


def test_a_fault_level_that_makes_no_result_is_not_judged_and_no_error(tmp_path):
    n = _site(rated_mva=1.0, harmonic_source="6-pulse")
    n.buses.loc["grid", "eh_sk_mva"] = 1e-12
    thd, _ = _two(tmp_path, n)
    assert thd["verdict"] == "unknown" and thd["project_value"] is None
    assert "outside the possible range" in thd["note"]


@pytest.mark.parametrize("component", ["Link", "Load", "Generator", "StorageUnit"])
def test_the_fields_refuse_values_far_outside_the_possible_range(component):
    from gridspine.static import harmonics as hm
    from services.adequacy import eh_columns as E

    assert E.RATED_MVA_MAX == hm.RATED_MVA_MAX
    assert E.coerce_eh_value(component, "rated_mva", 1e6) == 1e6
    assert E.coerce_eh_value(component, "harmonic_spectrum", "5:1000") == "5:1000"
    with pytest.raises(ValueError, match="above 1,000,000 MVA"):
        E.coerce_eh_value(component, "rated_mva", 1000001)
    with pytest.raises(ValueError, match="order 5 is above 1,000 %"):
        E.coerce_eh_value(component, "harmonic_spectrum", "5:1001")


def test_unserved_load_is_no_equipment(tmp_path):
    from gridspine.ingest.harmonic_sources import VIRTUAL
    from services.adequacy.slack import SLACK_CARRIERS

    assert VIRTUAL == SLACK_CARRIERS
    n = _site(harmonic_source="linear")
    before = _two(tmp_path, n)
    for carrier in sorted(VIRTUAL):
        n.add("Generator", f"g_{carrier}", bus="mv", carrier=carrier, p_nom=5.0)
    assert _two(tmp_path, n) == before
    # one that states a source counts all the same
    n.generators["harmonic_source"] = n.generators.get("harmonic_source", "")
    n.generators.loc["g_demand_response", "harmonic_source"] = "6-pulse"
    assert _two(tmp_path, n) != before


def test_a_number_too_large_to_read_is_refused_like_any_other():
    from services.adequacy.eh_columns import coerce_eh_value, dc_ac_ratio, sk_number

    assert sk_number(10**400) is None
    with pytest.raises(ValueError, match="expected a number"):
        dc_ac_ratio(10**400)
    with pytest.raises(ValueError, match="rated_mva: expected a number"):
        coerce_eh_value("Link", "rated_mva", 10**400)


def test_the_count_is_of_all_missing_sources_and_follows_the_network(tmp_path):
    n = _many(300)
    rows = _rows(G.grid_readiness(tmp_path, n, PROFILE))
    for rid, key in (
        ("harmonic_distortion", "harmonics"),
        ("current_distortion", "tdd"),
    ):
        assert rows[rid][key]["no_input_count"] == 301
        assert len(rows[rid][key]["no_input_units"]) == 5
    # the next answer reads the network again
    n.loads["harmonic_source"] = "linear"
    rows = _rows(G.grid_readiness(tmp_path, n, PROFILE))
    for rid, key in (
        ("harmonic_distortion", "harmonics"),
        ("current_distortion", "tdd"),
    ):
        assert rows[rid]["verdict"] == "pass" and rows[rid][key]["no_input_count"] == 0
