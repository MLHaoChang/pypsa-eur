# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Which rows of a network stand for several units, and that every run reads the same (E4-56)."""

import ast
import pathlib

import pypsa
import pytest

from services.solver_service import SolverConfig
from services.adequacy.copt import fleet_and_residual
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.occurrence import OutageRateError

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _net(**gen):
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=30.0)
    gen = {
        "p_nom": 40.0,
        "outage_rate_value": 0.1,
        "outage_rate_basis": "FOR",
        "mttr_hours": 50.0,
    } | gen
    n.add("Generator", "plant", bus="site", carrier="gas", **gen)
    return n


def _plant(n, **kw):
    ((unit,), _residual, _weights) = fleet_and_residual(n, **kw)
    return unit


ISLAND = {"units": {"plant": {"unit_mw": {"value": 10.0, "source": "user"}}}}


@pytest.mark.parametrize(
    "gen, kw",
    [
        ({"p_nom_mod": 10.0}, {}),
        ({}, {"cfg": SolverConfig(firm_power_unit_mw={"plant": 10.0})}),
        ({}, {"island": ISLAND}),
    ],
)
def test_each_place_that_names_the_size_splits_the_plant(gen, kw):
    unit = _plant(_net(**gen), **kw)
    assert unit.shares == pytest.approx((0.25,) * 4)
    assert (unit.capacity_mw, unit.joint, unit.size_assumed) == (40.0, "mean", False)


def test_without_a_size_it_is_one_unit_and_says_so():
    unit = _plant(_net())
    assert (unit.shares, unit.joint, unit.size_assumed) == ((), "", True)
    assert "one unit" in unit.size_source


def test_a_constant_availability_does_not_make_the_units_smaller():
    """36.67 MW in 10 MW units stay 10 + 10 + 10 + 6.67, whatever part of the time or size they give."""
    unit = _plant(_net(p_nom=36.67, p_nom_mod=10.0, p_max_pu=0.5))
    assert unit.capacity_mw == pytest.approx(18.335)
    assert [x * 36.67 for x in unit.shares] == pytest.approx([10.0, 10.0, 10.0, 6.67])


def test_two_sizes_that_differ_are_refused_by_name():
    with pytest.raises(OutageRateError, match="unit size of “plant” is 20 MW"):
        _plant(
            _net(p_nom_mod=10.0), cfg=SolverConfig(firm_power_unit_mw={"plant": 20.0})
        )


def test_a_supplying_link_is_split_too():
    n = _net()
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2 supply", bus="h2", carrier="H2", p_nom=100.0)
    n.add(
        "Link", "fuel cell", bus0="h2", bus1="site", p_nom=40.0, efficiency=0.5, p_nom_mod=10.0,
        outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=50.0,
    )  # fmt: skip
    units = {u.name: u for u in sampled_fleet(n).units}
    assert units["link:fuel cell"].capacity_mw == pytest.approx(20.0)
    assert units["link:fuel cell"].shares == pytest.approx((0.25,) * 4)


FLEETS = {
    "fleet_and_residual", "snapshot_inputs", "sampled_fleet", "assemble_fleet", "scope_fleet", "freeze_fixed_plan",
    "elcc_candidates", "screened_scope", "_grid_areas", "_mc_point",
}  # fmt: skip


def test_the_island_settings_of_a_project_give_the_size(tmp_path):
    """The settings as the app reads them from the project's folder, which is not how they are written."""
    import json

    from project_templates.eh_templates import ISLAND_CONFIG
    from services.adequacy.island_config import SIDECAR_NAME, project_island
    from services.adequacy.unit_sizes import unit_sizes

    n = pypsa.Network()
    n.add("Bus", "site")
    n.add("Generator", "genset_new", bus="site", p_nom=36.67)
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(ISLAND_CONFIG["eh_datacenter"]))
    island = project_island(tmp_path)
    split = unit_sizes(n, "Generator", ["genset_new"], {"genset_new": 36.67}, None, island)  # fmt: skip
    assert len(split["genset_new"].sizes_mw) == 4
    assert split["genset_new"].source == "10 MW from the island settings, assumed"


def test_every_run_passes_the_island_settings_on():
    """A caller that forgets them would count a plant as one unit where another run counts several."""
    missing = []
    for folder in ("services", "routers", "harness"):
        for path in (BACKEND / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                given = {k.arg for k in node.keywords} & {"island"} or len(
                    node.args
                ) == 3
                if name in FLEETS and not given:
                    missing.append(f"{path.relative_to(BACKEND)}:{node.lineno} {name}")
    assert missing == []


def test_a_generator_built_later_has_no_units_before_it():
    from services.adequacy.plant_chain import units_built
    from tests.test_adequacy_activity import H, activity_network

    n = activity_network()
    n.generators.loc["new", "p_nom_mod"] = 10.0
    units = {u.name: u for u in fleet_and_residual(n)[0]}
    assert [units_built(units["new"], step) for step in (0, H - 1, H)] == [0, 0, 4]


def test_a_generator_called_like_a_link_is_drawn():
    """The studies mark a Link with "link:" in front of its name; a generator can be called that too."""
    n = _net(p_nom_mod=10.0)
    n.generators.rename({"plant": "link:x"}, inplace=True)
    (unit,) = sampled_fleet(n).units
    assert unit.name == "link:x" and unit.shares == (0.25,) * 4
