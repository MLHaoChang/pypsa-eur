"""Every element that can emit harmonics is read, and one without inputs blocks a pass (E6-03)."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.ingest.harmonic_sources import (
    harmonic_units,
    process_units,
    synchronous_generation,
)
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
        and {"Load offices", "Storage ups"} <= set(poc["no_input_units"])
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
    assert list(process_units(n, harmonic_units(n, "P"))["unit"]) == ["mill"]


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
        "limit 2.5 % because the site has generation: Storage store" in row["note"]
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


@pytest.mark.parametrize(
    "carrier",
    ["medium voltage", "High Voltage", "elec", "EHV", "", "a name nobody knows"],
)
def test_a_load_on_any_electrical_bus_name_is_listed(carrier):
    n = _net()
    n.add("Bus", "b", carrier=carrier)
    n.add("Load", "it", bus="b", p_set=40.0)
    assert _keys(n) == [("Load", "it")]


@pytest.mark.parametrize(
    "bus",
    [
        {"carrier": "urban central heat"},
        {"carrier": "gas"},
        {"carrier": "H2 pipeline"},
        {"carrier": "NH3"},
        {"carrier": "slurry", "unit": "t"},
    ],
)
def test_a_material_or_a_fuel_is_not_electrical(bus):
    n = _net()
    n.buses["unit"] = ""
    n.add("Bus", "b", **bus)
    n.add("Load", "offtake", bus="b", p_set=40.0)
    n.add("Generator", "import", bus="b", carrier="new", p_nom=5.0)
    n.add("Store", "tank", bus="b", e_nom=5.0)
    assert _keys(n) == []


def test_the_electrical_buses_are_the_backends():
    """The rule of ``site_peak.electric_bus``, which gridspine cannot import."""
    import ast
    from pathlib import Path

    from gridspine.ingest import harmonic_sources as hs

    src = Path(__file__).parents[2] / "pypsa-gui/backend/services/adequacy/site_peak.py"
    (listed,) = [
        ast.literal_eval(node.value)
        for node in ast.parse(src.read_text()).body
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", "") == "NON_ELECTRIC_CARRIERS"
    ]
    assert {c.lower() for c in listed} <= hs.NON_ELECTRICAL | {"heat"}


@pytest.mark.parametrize("carrier", ["steam", "gas", "biomass", "chp"])
def test_a_synchronous_carrier_exempts_only_a_link_that_feeds_the_site(carrier):
    n = _net()
    n.add("Bus", "heat", carrier="heat")
    n.add("Bus", "fuel", carrier="gas")
    n.add(
        "Link", "electrode boiler", bus0="ac", bus1="heat", carrier=carrier, p_nom=20.0
    )
    n.add("Link", "engine", bus0="fuel", bus1="ac", carrier=carrier, p_nom=20.0)
    units = harmonic_units(n, "P")
    assert "electrode boiler" in list(units["unit"])
    assert not units.set_index("unit").at["electrode boiler", "generation"]
    if carrier != "chp":  # no rotating machine this module knows by that name
        assert _keys(n) == [("Link", "electrode boiler")]
        assert synchronous_generation(n) == ({"component": "Link", "unit": "engine"},)


@pytest.mark.parametrize(
    "carrier, listed",
    [
        ("converter", True),
        ("VSC", True),
        ("HVDC link", True),
        ("frequency converter", True),
        ("B2B", True),
        ("AC", False),
        ("transformer", False),
        ("cable", False),
        ("", False),
        ("medcable", False),
    ],
)
def test_a_link_between_ac_buses_is_silent_unless_its_carrier_names_a_converter(
    carrier, listed
):
    n = _net()
    n.add("Link", "l", bus0="ac", bus1="mv", carrier=carrier, p_nom=20.0)
    assert _keys(n) == ([("Link", "l")] if listed else [])


@pytest.mark.parametrize(
    "p_set, listed",
    [(np.nan, True), (0.0, False), ([0.0, np.nan], True), ([0.0, 0.0], False)],
)
def test_a_load_whose_power_is_no_number_counts_as_built(p_set, listed):
    n = _net()
    n.set_snapshots([0, 1])
    n.add("Load", "it", bus="ac", p_set=p_set)
    if not isinstance(p_set, list):
        n.loads.loc["it", "p_set"] = p_set
    assert _keys(n) == ([("Load", "it")] if listed else [])


def test_a_store_on_an_ac_bus_blocks_a_pass_says_what_to_do_and_counts_as_generation():
    n = _net()
    n.add("Store", "battery", bus="ac", e_nom=10.0)
    n.add("Store", "none", bus="ac", e_nom=0.0)
    n.add("Store", "behind the converter", bus="dc", e_nom=10.0)
    n.add("Store", "tank", bus="h2", e_nom=10.0)
    units = harmonic_units(n, "P")
    assert _keys(n) == [("Store", "battery")] and list(units["generation"]) == [True]
    study = hm.harmonic_table(units, {"P": 250.0}, LIMITS)
    assert study.pocs.iloc[0]["verdict"] == "unknown"
    assert hm.STORE_ADVICE in study.units.iloc[0]["note"]


def test_every_built_genset_but_the_grid_is_named_as_generation():
    n = _net()
    for name, kw in {
        "grid": {"carrier": "grid", "p_nom": 50.0},
        "diesel": {"carrier": "diesel", "p_nom": 5.0},
        "not built": {"carrier": "gas", "p_nom": 0.0},
        "off": {"carrier": "gas", "p_nom": 5.0, "active": False},
        "stated": {"carrier": "gas", "p_nom": 5.0},
        "pv": {"carrier": "solar", "p_nom": 5.0},
    }.items():
        n.add("Generator", name, bus="ac", **kw)
    _state(n, "generators", "stated", harmonic_source="linear")
    assert synchronous_generation(n) == ({"component": "Generator", "unit": "diesel"},)
    units = harmonic_units(n, "P")
    assert set(units.loc[units["generation"], "unit"]) == {"stated", "pv"}


def test_a_load_behind_a_converter_that_both_count_says_that_it_overstates():
    n = _net()
    n.add("Load", "rack", bus="dc", p_set=5.0)
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add("Link", "rectifier", bus0="ac", bus1="dc", p_nom=5.0)
    for attr, name in (("loads", "rack"), ("loads", "it"), ("links", "rectifier")):
        _state(n, attr, name, rated_mva=5.0, harmonic_source="6-pulse")
    units = harmonic_units(n, "P")
    text = "Load rack: counted beside the converter that feeds it, so the distortion may be overstated"
    assert text in hm.harmonic_table(units, {"P": 250.0}, LIMITS).pocs.iloc[0]["note"]
    row = td.tdd_table(
        units, {"P": 250.0}, {"P": 15.0}, {"P": 33.0}, "ieee519-2014"
    ).iloc[0]
    assert text in row["note"]


def test_the_powerfactory_export_refuses_a_load_and_a_link_of_one_name():
    from types import SimpleNamespace

    from gridspine.drivers.campus_study import _dgs_spectra

    n = _net()
    n.add("Load", "x", bus="ac", p_set=5.0)
    n.add("Link", "x", bus0="ac", bus1="h2", p_nom=5.0)
    _state(n, "loads", "x", rated_mva=5.0, harmonic_source="6-pulse")
    _state(n, "links", "x", harmonic_source="linear")
    campus = SimpleNamespace(
        units=pd.DataFrame({"kind": ["load"], "pypsa_name": ["x"]}, index=["X"]),
        compensation=pd.DataFrame({"kind": []}),
    )
    with pytest.raises(ContractError, match="names a Load and a Link"):
        _dgs_spectra(campus, harmonic_units(n, "P"))


def _with_missing(site):
    blank = dict.fromkeys(site.units.columns) | {"unit": "offices", "poc": site.poc}
    site.units = pd.DataFrame([*site.units.to_dict("records"), blank])
    return site


def test_a_set_that_fails_for_the_known_source_alone_is_rejected_though_another_is_missing():
    """The known drive's 3rd order alone fails IEEE 519, before and after the small set."""
    alone = hf.design(_site("", "3: 11", bank_mvar=21.0, i_l=60.0)).rows
    partial = hf.design(
        _with_missing(_site("", "3: 11", bank_mvar=21.0, i_l=60.0))
    ).rows
    assert set(alone["verdict"]) == {"reject"} == set(partial["verdict"])
    assert partial["note"].str.contains(hf.KNOWN_ONLY + "offices").all()


def test_a_known_source_that_passes_alone_never_gives_a_chosen_set_while_another_is_missing():
    site = _with_missing(_site("", "5: 0.5", bank_mvar=21.0, i_l=60.0))
    d = hf.design(site)
    assert d.chosen is None and set(d.rows["verdict"]) <= {"reject", "unknown"}
    assert d.rows["note"].str.contains(hf.KNOWN_ONLY + "offices").all()


def test_a_design_without_any_known_source_names_the_missing_ones():
    d = hf.design(_site("", bank_mvar=21.0, i_l=60.0))
    assert d.chosen is None and d.rows["note"].str.contains(hf.NONE_KNOWN).all()


def test_a_resonance_alone_leaves_a_set_unknown_while_a_source_is_missing():
    """The missing source may bring an impedance or a filter of its own, which moves the resonance."""
    site = _site("", "5: 0.5", bank_mvar=21.0, i_l=60.0)
    alone = hf.design(site).rows
    partial = hf.design(_with_missing(site)).rows
    held = (
        (alone["resonance_verdict"] == "flag")
        & (alone["duty_verdict"] == "pass")
        & (alone["tdd_verdict"] == "pass")
    )
    assert held.any() and set(alone.loc[held, "verdict"]) == {"reject"}
    assert set(partial.loc[held, "verdict"]) == {"unknown"}
    assert partial.loc[held, "note"].str.contains(hf.RESONANCE_OPEN).all()
    assert not partial.loc[held, "note"].str.contains(hf.SMALLEST_KNOWN).any()


def test_a_missing_source_only_ever_adds_distortion():
    """So a fail on the known sources alone stays one, whatever the missing one turns out to be."""
    known = [(20.0, {3: 11.0, 5: 4.0, 11: 3.0})]
    for law in ("iec", "arithmetic"):
        before = hm._i_h(known, law)
        for added in ({3: 1.0}, {5: 9.0, 7: 2.0}, {11: 0.5, 13: 6.0}):
            after = hm._i_h([*known, (10.0, added)], law)
            assert all(after[h] >= v for h, v in before.items())


def test_only_a_link_that_feeds_the_site_can_be_a_synchronous_machine():
    n = _net()
    n.add("Bus", "fuel", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    # it starts on the AC side and can run backwards: a converter, whatever its carrier
    n.add(
        "Link",
        "reversible",
        bus0="ac",
        bus1="fuel",
        carrier="gas",
        p_min_pu=-1.0,
        p_nom=5.0,
    )
    # a gas boiler that draws auxiliary power through its third port
    n.add(
        "Link",
        "boiler",
        bus0="fuel",
        bus1="heat",
        bus2="ac",
        carrier="gas",
        efficiency2=-0.1,
        p_nom=5.0,
    )
    n.add("StorageUnit", "pumped", bus="ac", carrier="hydro", p_nom=5.0)
    assert _keys(n) == [
        ("Link", "reversible"),
        ("Link", "boiler"),
        ("StorageUnit", "pumped"),
    ]
    assert synchronous_generation(n) == ()


def test_a_link_is_generation_only_when_it_brings_power_to_the_site():
    n = _net()
    n.add(
        "Link", "station", bus0="ac", bus1="mv", carrier="DC", p_min_pu=-1.0, p_nom=5.0
    )
    n.add("Link", "none", bus0="h2", bus1="dc", bus2="ac", efficiency2=0.0, p_nom=5.0)
    units = harmonic_units(n, "P").set_index("unit")["generation"]
    assert units.to_dict() == {"station": False, "none": False}


def test_a_load_on_a_dc_bus_that_no_listed_link_feeds_is_counted_once():
    n = _net()
    n.add("Load", "rack", bus="dc", p_set=5.0)
    n.add("Load", "it", bus="ac", p_set=5.0)
    n.add("Link", "rectifier", bus0="ac", bus1="dc", p_nom=0.0)  # not built
    assert not harmonic_units(n, "P")["behind_converter"].any()


def test_synchronous_generation_is_never_named_twice_nor_off_the_electrical_side():
    n = _net()
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "gas supply", bus="fuel", carrier="gas", p_nom=5.0)
    n.add("Link", "engine", bus0="fuel", bus1="ac", carrier="gas", p_nom=5.0)
    n.add("Link", "process engine", bus0="fuel", bus1="ac", carrier="gas", p_nom=5.0)
    n.links["eh_process"] = [False, True]
    assert _keys(n) == [("Link", "process engine")]
    assert synchronous_generation(n) == ({"component": "Link", "unit": "engine"},)


def test_the_process_list_takes_a_link_that_states_a_source():
    n = _net()
    n.add("Link", "tie", bus0="ac", bus1="mv", p_nom=5.0)
    n.add("Link", "drive", bus0="ac", bus1="mv", p_nom=5.0)
    n.add("Load", "it", bus="ac", p_set=5.0)
    _state(n, "links", "drive", harmonic_source="6-pulse")
    assert list(process_units(n, harmonic_units(n, "P"))["unit"]) == ["drive"]


@pytest.mark.parametrize(
    "mva, shown",
    [(None, None), (np.nan, None), (np.inf, None), (0.0, None), (12.0, 12.0)],
)
def test_the_units_row_shows_its_element_and_a_rating_only_when_there_is_one(
    mva, shown
):
    units = pd.DataFrame(
        [
            {
                "component": "Load",
                "unit": "it",
                "poc": "P",
                "rated_mva": mva,
                "harmonic_source": "6-pulse",
                "harmonic_spectrum": "",
                "post_filter": False,
            }
        ]
    )
    row = hm.harmonic_table(units, {"P": 1000.0}, hm.Limits(thd_pct=50.0)).units.iloc[0]
    assert (
        row["component"] == "Load"
        and row["harmonic_source"] == "6-pulse"
        and row["sk_mva"] == 1000.0
    )
    assert row["rated_mva"] == shown if shown else pd.isna(row["rated_mva"])
    assert ("rated_mva" in row["note"]) is (shown is None)


def test_a_set_whose_duty_fails_for_the_known_sources_is_rejected_though_another_is_missing(
    monkeypatch,
):
    # a missing source only adds current, so a duty over its limit stays a fail while IEEE 519 passes
    monkeypatch.setitem(hf.DUTY_LIMITS, "v_rms_ratio", 0.5)
    rows = hf.design(_with_missing(_site("", "5: 0.5", bank_mvar=21.0, i_l=60.0))).rows
    assert set(rows["verdict"]) == {"reject"} and set(rows["tdd_verdict"]) == {
        "unknown"
    }
    assert rows["blocking"].str.contains("capacitor duty over").all()
