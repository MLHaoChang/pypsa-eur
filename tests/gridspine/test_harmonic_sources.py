"""Every element that can emit harmonics is read, and one without inputs blocks a pass (E6-03)."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.ingest.harmonic_sources import harmonic_units
from gridspine.schema.contracts import ContractError
from gridspine.static import current_tdd as td
from gridspine.static import harmonic_filter as hf
from gridspine.static import harmonics as hm
from tests.gridspine.test_harmonic_filter import _site

LIMITS = hm.Limits(thd_pct=3.0)


def _net():
    n = pypsa.Network()
    for name, carrier in (("ac", "AC"), ("mv", "AC"), ("dc", "DC"), ("h2", "H2")):
        n.add("Bus", name, carrier=carrier)
    return n


def _state(n, attr, name, **values):
    df = getattr(n, attr)
    for col, v in values.items():
        if col not in df.columns:
            df[col] = pd.Series(None, index=df.index, dtype=object)
        df.at[name, col] = v


def _keys(n):
    units = harmonic_units(n, "P")
    return list(zip(units["component"], units["unit"]))


def test_a_six_pulse_load_gives_the_distortion_of_the_hand_calculation():
    n = _net()
    n.add("Load", "it", bus="ac", p_set=38.0)
    _state(n, "loads", "it", rated_mva=40.0, harmonic_source="6-pulse")
    units = harmonic_units(n, "P")
    poc = hm.harmonic_table(units, {"P": 250.0}, LIMITS).pocs.iloc[0]
    # one source: U_h = h * 40 MVA * pct_h / 250 MVA
    by_hand = np.sqrt(
        sum(
            (h * 40.0 * p / 250.0) ** 2
            for h, p in hm.DEFAULT_SPECTRA["6-pulse"].items()
        )
    )
    assert poc["thd_pct"] == pytest.approx(by_hand) == pytest.approx(35.91, abs=0.01)
    assert poc["verdict"] == "fail"
    row = td.tdd_table(
        units, {"P": 250.0}, {"P": 40.0}, {"P": 33.0}, "ieee519-2014"
    ).iloc[0]
    assert row["tdd_pct"] == pytest.approx(33.82, abs=0.01) and row["verdict"] == "fail"


def test_loads_batteries_and_converters_without_inputs_are_listed_and_synchronous_sources_are_not():
    n = _net()
    n.add("Load", "offices", bus="mv", p_set=1.0)
    n.add("Load", "rack", bus="dc", p_set=1.0)
    n.add("Load", "h2_offtake", bus="h2", p_set=1.0)
    for carrier in (
        "grid",
        "gas",
        "diesel",
        "hydro",
        "steam",
        "solar",
        "wind",
        "something new",
    ):
        n.add("Generator", f"g {carrier}", bus="ac", carrier=carrier, p_nom=5.0)
    n.add("Generator", "h2 import", bus="h2", carrier="H2", p_nom=5.0)
    n.add("StorageUnit", "ups", bus="mv", carrier="battery", p_nom=2.0)
    n.add("Link", "trafo", bus0="ac", bus1="mv", p_nom=9.0)
    n.add(
        "Link", "electrolyser", bus0="ac", bus1="h2", carrier="electrolysis", p_nom=5.0
    )
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", carrier="fuel cell", p_nom=5.0)
    n.add("Link", "engine", bus0="h2", bus1="ac", carrier="hydrogen engine", p_nom=5.0)
    units = harmonic_units(n, "P")
    assert _keys(n) == [
        ("Link", "electrolyser"),
        ("Link", "fuel cell"),
        ("Load", "offices"),
        ("Load", "rack"),
        ("Generator", "g solar"),
        ("Generator", "g wind"),
        ("Generator", "g something new"),
        ("StorageUnit", "ups"),
    ]
    assert list(units.loc[units["generation"], "unit"]) == [
        "fuel cell",
        "g solar",
        "g wind",
        "g something new",
        "ups",
    ]
    poc = hm.harmonic_table(units, {"P": 250.0}, LIMITS).pocs.iloc[0]
    assert (
        poc["verdict"] == "unknown"
        and "Load offices" in poc["note"]
        and "StorageUnit ups" in poc["note"]
    )


def test_a_synchronous_machine_that_states_a_source_is_read():
    n = _net()
    n.add("Generator", "genset", bus="ac", carrier="gas", p_nom=5.0)
    assert _keys(n) == []
    _state(n, "generators", "genset", harmonic_spectrum="5:2")
    assert _keys(n) == [("Generator", "genset")]


def test_an_element_that_is_not_built_is_not_listed():
    n = _net()
    n.add("Load", "none", bus="ac", p_set=0.0)
    n.add("Load", "some", bus="ac", p_set=2e-6)
    n.add("StorageUnit", "zero", bus="ac", p_nom=1e-6)
    n.add("StorageUnit", "small", bus="ac", p_nom=2e-6)
    n.add("StorageUnit", "candidate", bus="ac", p_nom_extendable=True)
    # before a solve the size of a candidate is not known, so it blocks
    assert _keys(n) == [
        ("Load", "some"),
        ("StorageUnit", "small"),
        ("StorageUnit", "candidate"),
    ]
    n.storage_units_t.p = pd.DataFrame(0.0, index=n.snapshots, columns=["small"])
    n.storage_units["p_nom_opt"] = 0.0
    assert _keys(n) == [("Load", "some"), ("StorageUnit", "small")]


def test_a_load_with_an_hourly_profile_counts_by_the_profile():
    n = _net()
    n.set_snapshots([0, 1])
    n.add("Load", "shift", bus="ac", p_set=[0.0, 3.0])
    n.add("Load", "off", bus="ac", p_set=[0.0, 0.0])
    assert _keys(n) == [("Load", "shift")]


def test_linear_needs_no_rating_and_is_shown_as_declared():
    n = _net()
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add("Load", "offices", bus="ac", p_set=5.0)
    _state(n, "loads", "it", rated_mva=1.0, harmonic_source="active-front-end")
    blocked = hm.harmonic_table(harmonic_units(n, "P"), {"P": 250.0}, LIMITS).pocs.iloc[
        0
    ]
    assert blocked["verdict"] == "unknown"
    _state(n, "loads", "offices", harmonic_source="linear")
    study = hm.harmonic_table(harmonic_units(n, "P"), {"P": 250.0}, LIMITS)
    assert study.pocs.iloc[0]["verdict"] == "pass" and study.pocs.iloc[0]["thd_pct"] > 0
    assert (
        study.units.set_index("unit").at["offices", "spectrum_source"]
        == "declared linear"
    )
    # a rating that is given but is no size stays a missing input
    _state(n, "loads", "offices", rated_mva=-1.0)
    assert (
        hm.harmonic_table(harmonic_units(n, "P"), {"P": 250.0}, LIMITS).pocs.iloc[0][
            "verdict"
        ]
        == "unknown"
    )


def test_a_link_and_a_load_of_one_name_stay_two_units():
    n = _net()
    n.add("Link", "x", bus0="ac", bus1="h2", carrier="electrolysis", p_nom=5.0)
    n.add("Load", "x", bus="ac", p_set=5.0)
    _state(n, "loads", "x", rated_mva=40.0, harmonic_source="6-pulse")
    units = harmonic_units(n, "P")
    poc = hm.harmonic_table(units, {"P": 250.0}, LIMITS).pocs.iloc[0]
    assert poc["units"] == ["Link x", "Load x"] and poc["no_input_units"] == ["Link x"]
    assert poc["verdict"] == "fail"  # a fail with data missing stays a fail
    with pytest.raises(ContractError, match="duplicate"):
        hm.check_units(pd.concat([units, units]), "iec")


def test_one_generating_unit_puts_the_connection_point_on_the_strictest_row():
    n = _net()
    n.add("Load", "it", bus="ac", p_set=5.0)
    _state(n, "loads", "it", rated_mva=5.0, harmonic_source="active-front-end")

    def row():
        return td.tdd_table(
            harmonic_units(n, "P"),
            {"P": 5000.0},
            {"P": 5.0},
            {"P": 33.0},
            "ieee519-2014",
        ).iloc[0]

    alone = row()
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=1.0)
    _state(n, "generators", "pv", rated_mva=1.0, harmonic_source="active-front-end")
    both = row()
    assert both["tdd_limit_pct"] < alone["tdd_limit_pct"] and both[
        "generation_units"
    ] == ["Generator pv"]
    assert "Generator pv" in both["note"]


def test_a_filter_for_the_known_sources_only_is_indicative_and_never_chosen():
    site = _site()
    site.units = site.units.assign(component="Link")
    assert (hf.design(site).rows["verdict"] == "chosen").any()
    site.units = pd.concat(
        [
            site.units,
            pd.DataFrame([{"unit": "offices", "poc": "PoC", "component": "Load"}]),
        ]
    )
    site.units = site.units.astype(object).where(site.units.notna(), None)
    design = hf.design(site)
    assert design.chosen is None and "chosen" not in set(design.rows["verdict"])
    known = design.rows[design.rows["verdict"] == "unknown"]
    assert len(known) and set(known["tdd_verdict"]) == {"unknown"}
    assert known["note"].str.contains("known harmonic sources only").all()
    assert known["note"].str.contains("Load offices").all()
    assert known["note"].str.contains(hf.SMALLEST_KNOWN).sum() == 1
    # one that fails for the known sources is still rejected for that reason
    rejects = design.rows[design.rows["verdict"] == "reject"]
    assert rejects["blocking"].str.contains("IEEE 519 fails at order").any()


def test_process_only_keeps_the_links_of_the_screens_that_read_links():
    n = _net()
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=5.0)
    n.add("Link", "mill", bus0="ac", bus1="mv", p_nom=5.0)
    _state(n, "links", "mill", eh_process=True)
    assert list(harmonic_units(n, "P", process_only=True)["unit"]) == ["mill"]


@pytest.mark.parametrize("ups, limit", [((), 2.5), (("store",), 4.0)])
def test_a_battery_is_generation_and_a_ups_of_the_same_size_is_not(ups, limit):
    n = _net()
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add("StorageUnit", "store", bus="ac", p_nom=5.0)
    _state(n, "loads", "it", rated_mva=5.0, harmonic_source="active-front-end")
    _state(
        n, "storage_units", "store", rated_mva=5.0, harmonic_source="active-front-end"
    )
    units = harmonic_units(n, "P", ups=ups)
    assert _keys(n) == [
        ("Load", "it"),
        ("StorageUnit", "store"),
    ]  # its current counts either way
    row = td.tdd_table(
        units, {"P": 200.0}, {"P": 5.0}, {"P": 110.0}, "ieee519-2014"
    ).iloc[0]
    assert row["tdd_limit_pct"] == limit
    assert (
        "limit 2.5 % because the site has generation: StorageUnit store" in row["note"]
    ) is not bool(ups)


def test_a_battery_that_cannot_discharge_is_no_generation():
    n = _net()
    n.set_snapshots([0, 1])
    n.add("StorageUnit", "static", bus="ac", p_nom=5.0, p_max_pu=0.0)
    n.add("StorageUnit", "hourly", bus="ac", p_nom=5.0, p_max_pu=[0.0, 0.0])
    n.add("StorageUnit", "sometimes", bus="ac", p_nom=5.0, p_max_pu=[0.0, 1.0])
    units = harmonic_units(n, "P")
    assert len(units) == 3 and list(units.loc[units["generation"], "unit"]) == [
        "sometimes"
    ]


def test_every_port_of_a_link_counts():
    n = _net()
    n.add("Bus", "heat", carrier="heat")
    n.add("Bus", "blank", carrier="")
    n.add(
        "Link",
        "third port feeds",
        bus0="h2",
        bus1="heat",
        bus2="ac",
        efficiency=0.4,
        efficiency2=0.5,
        p_nom=5.0,
    )
    n.add(
        "Link",
        "third port draws",
        bus0="h2",
        bus1="heat",
        bus2="ac",
        efficiency=0.4,
        efficiency2=-0.1,
        p_nom=5.0,
    )
    n.add("Link", "blank is ac", bus0="blank", bus1="mv", p_nom=5.0)
    n.add("Link", "station", bus0="ac", bus1="mv", carrier="DC", p_nom=5.0)
    n.add("Link", "battery link", bus0="ac", bus1="dc", p_min_pu=-1.0, p_nom=5.0)
    n.add("Link", "rectifier", bus0="ac", bus1="dc", p_nom=5.0)
    n.add("Link", "inverter", bus0="dc", bus1="ac", p_nom=5.0)
    n.add("Link", "gas heater", bus0="h2", bus1="heat", p_nom=5.0)
    units = harmonic_units(n, "P").set_index("unit")["generation"]
    assert units.to_dict() == {
        "third port feeds": True,
        "third port draws": False,
        "station": False,
        "battery link": True,
        "rectifier": False,
        "inverter": True,
    }


def test_an_extendable_electrolyser_solved_to_nothing_is_not_listed():
    n = _net()
    n.add("Generator", "grid", bus="ac", carrier="grid", p_nom=10.0, marginal_cost=1.0)
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add(
        "Link",
        "electrolyser",
        bus0="ac",
        bus1="h2",
        p_nom_extendable=True,
        capital_cost=10.0,
    )
    assert ("Link", "electrolyser") in _keys(n)
    n.optimize(solver_name="highs")
    assert _keys(n) == [("Load", "it")]
