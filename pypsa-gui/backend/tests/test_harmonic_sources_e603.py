"""The readiness card, the stored runs and the battery's fields after E6-03: every load, generator and
battery that can emit harmonics is read, and one without its inputs never reads as 0 %."""

import json
import math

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
    assert "to be confirmed in the standard" in after["note"]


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
    known, _ = _two(tmp_path, n)
    assert known["verdict"] == "pass" and known["project_value"] > 0
    assert "at least" not in known["note"] and "THD" in known["note"]
    n.add("StorageUnit", "ups", bus="mv", carrier="battery", p_nom=5.0)
    thd, tdd = _two(tmp_path, n)
    for row in (thd, tdd):
        assert row["verdict"] == "unknown" and row["project_value"] is None
        assert "t least" in row["note"]
    # nothing known at all: no "at least 0 %"; everything declared linear: a stated 0 %
    nothing, _ = _two(tmp_path, _site())
    assert "at least" not in nothing["note"] and "THD" not in nothing["note"]
    linear, _ = _two(tmp_path, _site(harmonic_source="linear"))
    assert "THD 0 %" in linear["note"] and "at least" not in linear["note"]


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
