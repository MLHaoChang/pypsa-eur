"""Which buses and loads are electric (E1-46): the same answer for the solve, the hours of unserved
energy and the certification, whatever name a bus or a load carries (GK A2, 24 December 2026)."""

from __future__ import annotations

import copy
import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.adequacy import engine_revision as E
from services.adequacy import multi_energy
from services.adequacy.copt import fleet_and_residual
from services.adequacy.metrics import electrical_columns
from services.carrier_kind import (
    carrier_kind,
    electric_buses,
    electric_loads,
    reads_differently,
)
from services.pypsa_service import PyPSAService
from services.solver import solve_rules
from services.solver.adequacy import reserve_margin_facts
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import validate_for_run

VOLTS = [
    "LV",
    "mv",
    "HV",
    "DC",
    "low voltage",
    " Low_Voltage ",
    "medium voltage",
    "power",
]


@pytest.mark.parametrize(
    "kind, names",
    [
        (
            "electricity",
            "|AC|dc| LV |MV|hv|low voltage|Low_Voltage|medium voltage|electricity|el|power|nan|"
            "electricity distribution grid|industry electricity",
        ),
        (
            "hydrogen",
            "H2|h2|hydrogen|Hydrogen|H₂|H2 pipeline|h2storage|H2 for industry|hydrogen gas",
        ),
        ("ammonia", "NH3|nh3|ammonia"),
        (
            "heat",
            "heat|Heat|urban central heat|steam|hot water|water tanks|cooling heat",
        ),
        ("cooling", "cooling|chilled water|cold"),
        ("battery", "battery|EV battery|home battery|Li-ion|BESS"),
        ("co2", "co2|CO2|co2 stored"),
        ("water", "water|H2O|sea water"),
        (
            "fuel",
            "gas|Gas|natural gas|methane|LNG|methanol|biomass|oil|diesel|fuel|coal|lignite",
        ),
        ("material", "ore|slurry|concentrate"),
        (None, "site|bus1|H2S|store|core|data centre|brine"),
    ],
)
def test_a_name_reads_the_same_in_any_spelling(kind, names):
    assert {name: carrier_kind(name) for name in names.split("|")} == dict.fromkeys(
        names.split("|"), kind
    )
    assert carrier_kind(None) == carrier_kind(float("nan")) == "electricity"


def _site(bus: str = "AC", load: str = "") -> pypsa.Network:
    """A hall of 10 MW with an 8 MW unit beside it: 2 MW short in every hour."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "site", carrier=bus)
    n.add(
        "Generator",
        "unit",
        bus="site",
        carrier="gas",
        p_nom=8.0,
        marginal_cost=50.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=50.0,
    )
    n.add("Load", "hall", bus="site", carrier=load, p_set=10.0)
    return n


def _solve(n, **cfg) -> dict:
    seen: dict = {}
    status, condition = run_simulation(
        SolverConfig(voll=3000.0, **cfg),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: seen.update(kw),
    )
    return {"status": (status, condition), **(seen.get("last_lost_load") or {})}


def _readings(n) -> dict:
    units, residual, _w = fleet_and_residual(n)
    facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.1))
    return {
        "hours": _solve(n)["shed_hours_electrical"]["total"],
        "units": [(u.name, u.capacity_mw) for u in units],
        "residual": residual.tolist(),
        "peaks": repr(facts),
    }


@pytest.mark.parametrize("name", VOLTS)
def test_a_bus_named_by_its_voltage_reads_as_ac(name):
    expected = _readings(_site())
    assert (
        expected["hours"] == 4.0
        and expected["units"] == [("unit", 8.0)]
        and expected["residual"] == [10.0] * 4
    )
    assert _readings(_site(name)) == expected


@pytest.mark.parametrize("own", ["data centre", "load", "industry", "heat", "H2", "AC"])
def test_the_bus_decides_and_not_the_name_of_the_load(own):
    assert _readings(_site(load=own)) == _readings(_site())
    hydrogen = _site("H2", own)
    assert electric_loads(hydrogen) == [] == electrical_columns(hydrogen, ["hall"])


@pytest.mark.parametrize("bus", ["", "brine"])
@pytest.mark.parametrize(
    "own, counts, certain",
    [
        ("", True, None),
        ("data centre", True, None),
        ("AC", True, True),
        ("heat", False, False),
    ],
)
def test_a_load_speaks_for_itself_only_where_its_bus_says_nothing(
    bus, own, counts, certain
):
    n = _site(bus, own)
    assert electric_loads(n) == (["hall"] if counts else [])
    sure = (
        (bus == "") if certain is None else certain
    )  # an empty bus is electric, as in PyPSA
    assert electric_loads(n, certain=True) == (["hall"] if sure else [])
    assert electrical_columns(n, ["site"]) == (["site"] if counts else [])


def _brine() -> pypsa.Network:
    """Beside the site, a bus the app doesn't know, with a load and a unit that would cover everything."""
    n = _site()
    n.add("Bus", "well", carrier="brine")
    n.add(
        "Generator",
        "big",
        bus="well",
        carrier="gas",
        p_nom=500.0,
        marginal_cost=1.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=50.0,
    )
    n.add("Load", "pump", bus="well", p_set=3.0)
    return n


def test_an_unknown_bus_counts_its_load_and_not_its_supply_and_is_named():
    n = _brine()
    n.add("Bus", "tank", carrier="H2")
    n.add("Load", "delivery", bus="tank", carrier="AC", p_set=7.0)
    units, residual, _w = fleet_and_residual(n)
    assert [u.name for u in units] == ["unit"] and residual.tolist() == [13.0] * 4
    margin = reserve_margin_facts(n, SolverConfig(reserve_margin=0.1))
    assert margin["stash"]["periods"]["ALL"]["peak_mw"] == 13.0
    assert [a["name"] for a in margin["stash"]["assets"]] == ["unit"]
    assert multi_energy.ens_by_carrier_mwh(
        n, pd.DataFrame({"delivery": [2.0], "pump": [1.0]})
    ) == {"electrical": 1.0, "hydrogen": 2.0}
    assert electrical_columns(n, ["delivery", "tank", "pump", "well", "gone"]) == [
        "pump",
        "well",
        "gone",
    ]
    n.remove("Bus", "tank")
    n.remove("Load", "delivery")
    said = [
        i
        for i in validate_for_run(n, SolverConfig())
        if i.code == "bus_carrier_unknown"
    ]
    assert [(i.severity, i.name) for i in said] == [("warning", "well")]
    assert said[0].message == (
        "The app doesn't know the carrier “brine” of bus “well”. To be safe, it counts a load there as electric "
        "unless the load's own carrier names another energy, and nothing there as electric supply. A generator "
        "there that isn't renewable counts against a renewable target where its power can reach an electric load. "
        "If the bus carries electricity, set the carrier to AC. If not, set it to what the bus carries, for example H2, heat or gas."
    )
    n.add("Bus", "second", carrier="brine")
    n.add("Bus", "vat", carrier="must", unit="t")  # a product bus is known by its unit
    assert [
        "of buses “well” and “second”. " in i.message
        for i in validate_for_run(n, SolverConfig())
        if i.code == "bus_carrier_unknown"
    ] == [True]


@pytest.mark.parametrize("branch", ["Line", "Transformer"])
def test_an_unknown_bus_behind_a_line_or_a_transformer_is_electric(branch):
    n = _brine()
    n.add("Bus", "far", carrier="pinot")
    n.add(branch, "a", bus0="far", bus1="well", x=0.1, s_nom=100.0)
    assert "well" not in electric_buses(n)
    n.add(branch, "b", bus0="site", bus1="far", x=0.1, s_nom=100.0)
    assert electric_buses(n) == {"site", "far", "well"}
    assert electric_loads(n, certain=True) == ["hall", "pump"]
    assert not [
        i
        for i in validate_for_run(n, SolverConfig())
        if i.code == "bus_carrier_unknown"
    ]


def test_the_limit_on_unserved_energy_counts_an_unknown_bus_but_gives_no_allowance_for_it():
    """Allowance: 1000 of 10,000 of the 40 MWh of the hall is 4 MWh, with the pump 5.2 MWh."""
    n = _brine()
    n.generators.loc["unit", "p_nom"] = 9.0
    n.generators.loc["big", "p_nom"] = 0.0
    assert (
        _solve(copy.deepcopy(n), ens_cap_permyriad=1000.0)["status"][0] != "ok"
    )  # 4 + 12 MWh short
    n.generators.loc["big", "p_nom"] = (
        2.9  # 4.0 + 0.4 MWh: over the hall's allowance, under both loads'
    )
    assert _solve(copy.deepcopy(n), ens_cap_permyriad=1000.0)["status"][0] != "ok"
    n.generators.loc["big", "p_nom"] = 3.0
    assert _solve(n, ens_cap_permyriad=1000.0)["status"][0] == "ok"


def test_the_load_on_a_batterys_own_bus_counts_and_the_bus_is_known():
    n = _site("battery")
    assert (
        electric_loads(n) == ["hall"]
        and electric_loads(n, certain=True) == []
        and electric_buses(n) == set()
    )
    assert not [
        i
        for i in validate_for_run(n, SolverConfig())
        if i.code == "bus_carrier_unknown"
    ]


@pytest.mark.parametrize(
    "bus, load, marked",
    [
        ("AC", "", False),
        ("", "", False),
        ("AC", "AC", False),
        ("H2", "H2", False),
        ("H2", "", False),
        ("LV", "", True),
        ("DC", "AC", True),
        ("AC", "data centre", True),
        ("AC", "heat", True),
        ("H2", "AC", True),
        ("brine", "", True),
        ("brine", "heat", False),
    ],
)
def test_only_a_plan_that_reads_differently_is_out_of_date(
    monkeypatch, bus, load, marked
):
    n = _site(bus, load)
    assert reads_differently(n) is marked
    assert ("electric_by_bus" in solve_rules.touching(n, SolverConfig())) is marked
    # No grid behind a Link, so nothing else marks a study of revision 4 (E4-51).
    alone = {"mode": "hub_side", "import_link_models": [], "excluded_buses": []}
    report = {
        "mc_lole_h": 0.0,
        "sections": {"certification": {"payload": {"fleet_scope": alone}}},
    }
    # Revision 10 would mark one without its network, as that may hold storage.
    monkeypatch.setattr(E, "_proved", lambda rule, n: True)
    old = {"study": "eh_study", E.ENGINE_KEY: 4, "report": report}
    assert E.outdated(old, n) is marked
    # Without its network nobody can say that it has no battery (revision 7) and one period only (24).
    assert E.outdated(old) and not E.outdated({**old, E.ENGINE_KEY: 24})
    assert not E.outdated({**old, E.ENGINE_KEY: E.ENGINE_REVISION}, n)


def test_a_later_revision_does_not_mark_these_studies_again(monkeypatch):
    monkeypatch.setattr(E, "ENGINE_REVISION", 6)
    # Revision 19 marks one whose sets were taken to start every time.
    monkeypatch.setattr(E, "_proved", lambda rule, n: True)
    study = {"study": "eh_study", "report": {"mc_lole_h": 0.0}}
    assert [
        E.outdated({**study, E.ENGINE_KEY: made}, _site("LV")) for made in (4, 5)
    ] == [True, False]


def test_a_bus_without_a_load_reads_differently_too():
    n = _site()
    n.add("Bus", "yard", carrier="MV")  # a generator there is supply now
    assert reads_differently(n)


def test_no_template_reads_differently():
    from project_templates.eh_templates import BUILDERS

    assert len(BUILDERS) == 9
    assert [
        name for name, build in BUILDERS.items() if reads_differently(build())
    ] == []


def _hub(bus: str, load: str) -> pypsa.Network:
    """An import, two loads, one of them critical behind its own feeder, wind and a battery."""
    n = _site(bus, load)
    n.add("Bus", ["grid", "hall_bus"], carrier=bus)
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Generator", "supply", bus="grid", carrier="gas", p_nom=50.0, marginal_cost=5.0
    )
    n.add(
        "Generator",
        "wind",
        bus="site",
        carrier="wind",
        p_nom=6.0,
        p_max_pu=[0.2, 0.4, 0.6, 0.8],
    )
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0, efficiency=0.9)
    n.add(
        "Link",
        ["feeder", "feeder2"],
        bus0="site",
        bus1="hall_bus",
        p_nom=9.0,
        efficiency=0.98,
    )
    n.add(
        "Link",
        "stack",
        bus0="site",
        bus1="h2",
        carrier="electrolysis",
        p_nom=2.0,
        efficiency=0.7,
    )
    n.add(
        "Link",
        "turbine",
        bus0="h2",
        bus1="site",
        carrier="gas",
        p_nom=3.0,
        efficiency=0.5,
    )
    n.add(
        "StorageUnit", "bess", bus="site", carrier="battery", p_nom=4.0, max_hours=2.0
    )
    n.add("Load", "racks", bus="hall_bus", carrier=load, p_set=5.0)
    n.links["eh_role"] = ""
    n.links.at["import", "eh_role"] = "grid_import"
    n.buses["eh_critical"] = False
    n.buses.at["hall_bus", "eh_critical"] = True
    return n


@pytest.mark.parametrize(
    "bus, load",
    [("LV", ""), ("DC", ""), ("AC", "data centre"), ("low voltage", "heat")],
)
def test_every_reliability_reader_gives_the_same_answer(bus, load):
    from services import year_basis
    from services.adequacy import critical_feeders, dtc, levers, stress, sweep
    from services.adequacy.activity import activity_summary, period_blocks
    from services.adequacy.link_supply import firm_backup_units
    from services.adequacy.mc import snapshot_inputs
    from services.adequacy.rbd import template_rbd
    from services.solver import contingency_dispatch as cd

    def read(n) -> dict:
        capture = pd.DataFrame({"racks": [2.0], "hall": [1.0]}, index=["ALL"])
        found = {
            "demand": levers.annual_electrical_demand_mwh(n),
            "scope": {
                link: sweep.link_in_electricity_metric_scope(n, link)
                for link in n.links.index
            },
            "consumes": {
                link: year_basis._consumes(n, n.components["Link"], link)
                for link in n.links.index
            },
            "participants": cd.participants(n),
            "imports": cd.imports(n),
            "wind": stress.profile_borne_generators(n, electric_buses(n)),
            "backup": [str(u.name) for u in firm_backup_units(n)[0]],
            "feeders": repr(
                critical_feeders.critical_feeders(
                    n, hub_buses=["site", "hall_bus"], import_links=["import"]
                )
            ),
            "carriers": multi_energy.ens_by_carrier_mwh(n, capture),
            "other": multi_energy._has_non_electrical_loads(n),
            "shared": multi_energy.dedicated_carrier_violations(n),
            "activity": repr(activity_summary(n, period_blocks(n.snapshots))),
            "lossy": dtc._priority_caveats(n, SolverConfig(), exclude=set()),
            "storage": repr(snapshot_inputs(n)),
            "blocks": repr(template_rbd(n)),
        }
        stress._parametric_mutate(
            {
                "electrical_load_multiplier": 1.5,
                "renewable_availability_multiplier": 0.5,
            }
        )(n)
        found["stressed"] = (
            n.loads["p_set"].to_dict(),
            n.generators_t.p_max_pu.to_dict("list"),
        )
        stress._profiles_mutate(
            {"id": "s", "loads_p_set": {"racks": [1.0, 2.0, 3.0, 4.0]}}
        )(n)
        found["given"] = n.loads_t.p_set.to_dict("list")
        return found

    expected = read(_hub("AC", ""))
    assert expected["demand"] == pytest.approx(15.0 * 8760)
    assert expected["consumes"] == dict.fromkeys(
        ["import", "feeder", "feeder2", "turbine"], False
    ) | {"stack": True}
    assert expected["lossy"][1] == [
        "import"
    ]  # 90 % efficient; the electrolyser is no electric path
    assert expected["scope"]["feeder"] and not expected["scope"]["stack"]
    assert expected["stressed"][0] == {"hall": 15.0, "racks": 7.5}
    assert expected["stressed"][1] == {"wind": [0.1, 0.2, 0.3, 0.4]}
    assert expected["given"] == {"racks": [1.0, 2.0, 3.0, 4.0]}
    assert (
        "bess" in expected["storage"]
        and "bess" in expected["participants"]["StorageUnit"]
    )
    assert (
        expected["carriers"] == {"electrical": 3.0}
        and not expected["other"]
        and expected["shared"] == []
    )
    found = read(_hub(bus, load))
    if load == "heat":  # the section of unmet energy groups by purpose
        assert (found["carriers"], found["other"], len(found["shared"])) == (
            {"heat": 3.0},
            True,
            2,
        )
        found |= {part: expected[part] for part in ("carriers", "other", "shared")}
    assert found == expected


@pytest.mark.parametrize("bus, load", [("LV", ""), ("AC", "data centre")])
def test_the_stress_days_are_drawn_from_the_same_load(bus, load):
    from services.adequacy.stress_bundle import year_from_network

    def month(bus, load):
        n = _site(bus, load)
        n.set_snapshots(pd.date_range("2030-01-01", periods=744, freq="h"))
        n.add("Generator", "wind", bus="site", carrier="wind", p_nom=6.0, p_max_pu=0.5)
        year = year_from_network(n)
        return year.load.sum(), year.renew.sum()

    assert month(bus, load) == month("AC", "") == (7440.0, 2232.0)


def test_a_battery_on_an_unknown_bus_is_no_supply():
    from services.adequacy.mc import snapshot_inputs

    n = _brine()
    n.add(
        "StorageUnit",
        ["here", "there"],
        bus=["site", "well"],
        carrier="battery",
        p_nom=4.0,
        max_hours=2.0,
    )
    assert [s.name for s in snapshot_inputs(n).storage] == ["here"]


def test_a_bus_without_a_carrier_goes_by_its_loads():
    """Load and supply leave together: a unit on a bus with heat loads only never covers the site."""
    n = _site()
    n.add("Bus", "blank")
    n.buses.at["blank", "carrier"] = ""
    n.add(
        "Generator",
        "boiler",
        bus="blank",
        carrier="gas",
        p_nom=60.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=50.0,
    )
    n.add("Load", "radiators", bus="blank", carrier="heat", p_set=50.0)
    assert electric_buses(n) == {"site"} and electric_loads(n) == ["hall"]
    said = [i for i in validate_for_run(n, SolverConfig()) if "bus_carrier" in i.code]
    assert [(i.code, i.severity, i.name) for i in said] == [
        ("bus_carrier_missing", "warning", "blank")
    ]
    assert said[0].message == (
        "Bus “blank” has no carrier, and all its loads name another energy, such as heat. So nothing there counts "
        "as electric, neither the loads nor the generators. If the bus carries electricity, set its carrier to AC. "
        "If not, set it to what the bus carries, for example heat."
    )
    joined = n.copy()
    joined.add("Line", "cable", bus0="site", bus1="blank", x=0.1)
    assert electric_loads(joined) == ["hall", "radiators"]
    n.add("Load", "lights", bus="blank", carrier="", p_set=1.0)
    for net in (joined, n):
        assert electric_buses(net) == {"site", "blank"}
        assert not [
            i for i in validate_for_run(net, SolverConfig()) if "bus_carrier" in i.code
        ]
    assert electric_loads(n) == ["hall", "radiators", "lights"]


@pytest.mark.parametrize("own, other", [("", "heat"), ("data centre", "cooling")])
def test_a_bus_without_a_carrier_serves_all_its_loads(own, other):
    """The units that count and the loads they feed stay in balance, as on an AC bus."""

    def balance(bus):
        n = _site(bus, own)
        n.add("Load", "second", bus="site", carrier=other, p_set=8.0)
        units, residual, _w = fleet_and_residual(n)
        return [u.name for u in units], residual.tolist()

    assert balance("") == balance("AC") == (["unit"], [18.0] * 4)


def test_a_grid_import_makes_an_unknown_site_bus_electric():
    from services.solver import contingency_dispatch

    def imported(site):
        n = _site(site)
        n.add("Bus", "grid", carrier="AC")
        n.add("Generator", "far", bus="grid", carrier="gas", p_nom=1000.0)
        n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0)
        n.links["eh_role"] = "grid_import"
        margin = reserve_margin_facts(n, SolverConfig(reserve_margin=0.1))
        return repr((margin, contingency_dispatch.participants(n))), n

    assert imported("campus")[0] == imported("AC")[0]
    n = imported("campus")[1]
    n.links["eh_role"] = ""
    assert electric_buses(n) == {"grid"}


def test_a_feeder_to_a_critical_unknown_bus_is_still_a_feeder():
    from services.adequacy import critical_feeders, sweep

    def feeders(hall):
        n = _hub("AC", "")
        n.buses.at["hall_bus", "carrier"] = hall
        rows = critical_feeders.critical_feeders(
            n, hub_buses=["site", "hall_bus"], import_links=["import"]
        )
        return repr(rows), sweep.link_in_electricity_metric_scope(n, "feeder")

    assert feeders("campus") == feeders("AC") and feeders("AC")[1]


@pytest.mark.parametrize(
    "name", ["Woodside", "boiler house", "coil", "Las Vegas", "Heathrow", "Waterloo"]
)
def test_a_place_name_is_no_energy(name):
    assert carrier_kind(name) is None


def test_the_assistants_check_counts_the_same_load():
    from harness.copt_calculations import _residual

    n = _brine()
    n.add("Load", "coils", bus="well", carrier="heat", p_set=7.0)
    assert (
        list(_residual(n, SolverConfig()))
        == list(fleet_and_residual(n)[1])
        == [13.0] * 4
    )


def test_a_load_without_a_carrier_value_reads_the_same():
    n = _site()
    n.loads["carrier"] = float("nan")
    assert not reads_differently(n)


def test_a_heat_bus_without_a_carrier_makes_no_neighbour_electric():
    n = _brine()
    n.add("Bus", "blank")
    n.buses.at["blank", "carrier"] = ""
    n.add("Load", "radiators", bus="blank", carrier="heat", p_set=50.0)
    n.add("Line", "cable", bus0="blank", bus1="well", x=0.1)
    assert electric_buses(n) == {"site"} and electric_loads(n) == ["hall", "pump"]


def test_a_lossy_path_to_an_unknown_bus_is_named():
    from services.adequacy import dtc

    n = _brine()
    n.add("Link", "long", bus0="site", bus1="well", p_nom=5.0, efficiency=0.5)
    assert dtc._priority_caveats(n, SolverConfig(), exclude=set())[1] == ["long"]


@pytest.mark.parametrize("bus", ["heat", "H2", "battery"])
def test_a_bus_that_says_what_it_carries_gets_no_warning(bus):
    n = _site(bus, "heat")
    assert not [
        i for i in validate_for_run(n, SolverConfig()) if "bus_carrier" in i.code
    ]


def test_a_critical_load_on_an_unknown_bus_is_allowed_and_one_on_a_heat_bus_is_not():
    from services.solver.contingency_dispatch import Scenario, issues

    n = _brine()
    n.add("Bus", "warm", carrier="heat")
    n.add("Load", "radiators", bus="warm", p_set=1.0)
    loss = Scenario("unit out", "unit_trip", (("Generator", "unit"),), 1.0, 8.0)
    said = issues(n, [loss], ["pump", "radiators"], 3000.0)
    assert [s for s in said if "not on an electrical bus" in s] == [
        "critical_loads: not on an electrical bus: ['radiators']"
    ]
