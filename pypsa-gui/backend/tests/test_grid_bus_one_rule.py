# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Issue template-e2e 20 (GK A 40, follow-up b): section 5's site assets
(`flow_service._site_assets`) and the report's grid supply
(`eh_report._connection`) read a generator on an import Link's grid-side bus
by one rule, `flow_service.site_equipment_on`: grid supply only when that
bus holds nothing else of the site's. On a user-edited network the two
readers give the same answer."""

import pathlib
import sys

import pytest

_BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND / "project_templates"))

import eh_templates as T  # noqa: E402

from services import flow_service as F  # noqa: E402
from services.adequacy import eh_report as R  # noqa: E402

REQUEST = {"archetype": "datacenter"}


def _dc():
    n = T.BUILDERS["eh_datacenter"]()
    cap = F.import_capacity(n, REQUEST)
    assert cap.mw is not None and cap.links, cap.refusal
    grid_bus = str(n.links.at[cap.links[0], "bus0"])
    grid_gens = set(n.generators.index[n.generators.bus == grid_bus])
    assert grid_gens, "the DC template supplies its grid bus"
    return n, cap, grid_bus, grid_gens


def _readers(n, cap):
    """(the generators section 5 leaves out of the site's assets, the report's
    grid supply, the report's count reasons)."""
    site = {
        name
        for klass, name in F._site_assets(n, list(cap.links), set(cap.links))
        if klass == "Generator"
    }
    left_out = set(n.generators.index) - site
    payload, supply = R._connection(n, REQUEST)
    return left_out, supply, payload["grid_supply_counted"]


def test_a_bus_that_holds_only_the_grid_is_grid_supply_in_both():
    n, cap, grid_bus, grid_gens = _dc()
    assert F.site_equipment_on(n, grid_bus, set(cap.links)) == []
    left_out, supply, counted = _readers(n, cap)
    assert supply == grid_gens
    assert left_out == grid_gens
    assert counted == []


def test_a_load_on_the_connection_bus_keeps_the_grid_generator_in_both():
    n, cap, grid_bus, grid_gens = _dc()
    n.add("Load", "user_load", bus=grid_bus, p_set=1.0)
    assert F.site_equipment_on(n, grid_bus, set(cap.links)) == ["load user_load"]
    left_out, supply, counted = _readers(n, cap)
    assert supply == set()
    assert left_out == set(), "section 5 counts the generator, as the report does"
    assert counted == [
        f"{g} is counted: bus {grid_bus} also holds load user_load"
        for g in sorted(grid_gens)
    ]


def test_an_extra_generator_on_the_connection_bus_is_grid_supply_in_both():
    n, cap, grid_bus, grid_gens = _dc()
    n.add("Generator", "user_gen", bus=grid_bus, p_nom=3.0, carrier="gas")
    # A generator is not site equipment on the bus: it is behind the connection.
    assert F.site_equipment_on(n, grid_bus, set(cap.links)) == []
    left_out, supply, counted = _readers(n, cap)
    assert supply == grid_gens | {"user_gen"}
    assert left_out == grid_gens | {"user_gen"}
    assert counted == []


@pytest.mark.parametrize("extra", ["load", "store"])
def test_an_extra_load_and_generator_together_count_both_in_both(extra):
    n, cap, grid_bus, grid_gens = _dc()
    n.add("Generator", "user_gen", bus=grid_bus, p_nom=3.0, carrier="gas")
    if extra == "load":
        n.add("Load", "user_x", bus=grid_bus, p_set=1.0)
    else:
        n.add("Store", "user_x", bus=grid_bus, e_nom=1.0)
    left_out, supply, counted = _readers(n, cap)
    assert supply == set() and left_out == set()
    assert {c.split(" is counted")[0] for c in counted} == grid_gens | {"user_gen"}
    assert all(c.endswith(f"also holds {extra} user_x") for c in counted)


def test_the_results_row_says_not_established_in_the_readiness_cards_own_sentence():
    """UX 34 (ah): one cause sentence per reason. The readiness card shows
    `import_capacity`'s refusal (flow_service's eh_connection_limit item);
    the report row, and Guided/Expert after it, show the same sentence."""
    from services.reports import evidence as E

    n, cap, _bus, _gens = _dc()
    n.links.loc[list(cap.links), "p_nom_extendable"] = True
    card = F.import_capacity(n, REQUEST).refusal
    assert card and "eh_" not in card
    payload = R.sizing_summary_from_network(n, REQUEST)
    assert payload["grid_connection_refusal"] == card
    assert E._connection_cell(payload) == f"Not established: {card}"


def _untied_poc(n, *gens):
    """A bus marked as the point of connection that no Link reaches, holding
    ``gens`` as (name, carrier) pairs."""
    n.add("Bus", "poc_untied", carrier="AC")
    if "eh_poc" not in n.buses.columns:
        n.buses["eh_poc"] = False
    n.buses["eh_poc"] = n.buses["eh_poc"].astype(object)
    n.buses.loc["poc_untied", "eh_poc"] = True
    for name, carrier in gens:
        n.add("Generator", name, bus="poc_untied", p_nom=5.0, carrier=carrier)


def test_a_grid_generator_at_an_untied_point_of_connection_is_grid_supply_in_both():
    """Issue template-e2e 61 (b): the report reads a generator at the point of
    connection with no Link to it as the grid itself ("unbounded"); section 5
    leaves it out of the site's assets by the same rule."""
    n, cap, _bus, grid_gens = _dc()
    _untied_poc(n, ("poc_grid", "AC"))
    assert F.untied_poc_buses(n) == {"poc_untied"}
    left_out, supply, counted = _readers(n, cap)
    assert R._connection(n, REQUEST)[0]["connection_check"] == "unbounded"
    assert supply == grid_gens | {"poc_grid"}
    assert left_out == grid_gens | {"poc_grid"}
    assert counted == []


@pytest.mark.parametrize("name", ["poc_shed", "__voll_poc"])
def test_a_slack_by_carrier_or_name_at_an_untied_poc_stays_a_site_asset(name):
    """By its slack carrier alone (a plain name) or by its name alone."""
    n, cap, _bus, grid_gens = _dc()
    _untied_poc(n, (name, "load_shedding" if name == "poc_shed" else "AC"))
    left_out, supply, _counted = _readers(n, cap)
    assert supply == left_out == grid_gens


def test_a_slack_at_an_untied_point_of_connection_stays_a_site_asset():
    """A slack there is not the grid (the report never calls it supply), so
    section 5 keeps listing it as before."""
    n, cap, _bus, grid_gens = _dc()
    _untied_poc(n, ("__voll_poc", "load"))
    left_out, supply, _counted = _readers(n, cap)
    assert supply == grid_gens
    assert left_out == grid_gens


def test_a_point_of_connection_a_link_reaches_is_not_untied():
    n, cap, _bus, _gens = _dc()
    _untied_poc(n, ("poc_grid", "AC"))
    site_bus = str(n.links.at[cap.links[0], "bus1"])
    # On any port: a multi-port Link's bus2 reaches the bus too.
    n.add("Link", "poc_tie", bus0=site_bus, bus1=site_bus, bus2="poc_untied", p_nom=1.0)
    assert F.untied_poc_buses(n) == set()


def test_a_point_of_connection_only_a_line_reaches_stays_untied():
    """The rule reads Links only, as the report did (GK A 54 (6)): a Line at
    the point of connection leaves the generator there the grid itself."""
    n, cap, _bus, grid_gens = _dc()
    _untied_poc(n, ("poc_grid", "AC"))
    site_bus = str(n.links.at[cap.links[0], "bus1"])
    n.add("Line", "poc_line", bus0="poc_untied", bus1=site_bus, x=0.1, s_nom=10.0)
    assert F.untied_poc_buses(n) == {"poc_untied"}
    left_out, supply, _counted = _readers(n, cap)
    assert R._connection(n, REQUEST)[0]["connection_check"] == "unbounded"
    assert supply == left_out == grid_gens | {"poc_grid"}


def test_a_product_slack_at_an_untied_point_of_connection_stays_a_site_asset():
    n, cap, _bus, grid_gens = _dc()
    _untied_poc(n, ("poc_buy", "AC"))
    n.generators["process_role"] = n.generators.get("process_role", "")
    n.generators["process_role"] = n.generators["process_role"].astype(object)
    n.generators.loc["poc_buy", "process_role"] = "buy_in"
    left_out, supply, _counted = _readers(n, cap)
    assert supply == left_out == grid_gens


def test_no_link_at_all_leaves_every_point_of_connection_untied():
    n = T.BUILDERS["eh_datacenter"]()
    n.remove("Link", n.links.index)
    _untied_poc(n, ("poc_grid", "AC"))
    assert "poc_untied" in F.untied_poc_buses(n)
    assert ("Generator", "poc_grid") not in F._site_assets(n, [], set())
