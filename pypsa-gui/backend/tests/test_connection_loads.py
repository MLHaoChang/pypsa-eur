# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E6-19: a grid connection supplies every load behind it, not only those on its own bus."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T
from services.solver.connection_loads import loads_behind


def _site() -> pypsa.Network:
    """Grid -> mv -> it (transformer Link) -> rack (Line), and an electrolyser on mv."""
    n = pypsa.Network()
    n.add("Bus", ["grid", "mv", "it", "rack", "far"], carrier="AC", v_nom=33.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "poc", bus0="grid", bus1="mv", p_nom=100.0)
    n.add("Link", "trafo", bus0="mv", bus1="it", p_nom=50.0, efficiency=0.99)
    n.add("Line", "cable", bus0="rack", bus1="it", x=0.1, s_nom=50.0)
    n.add("Link", "electrolyser", bus0="mv", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "sale", bus0="far", bus1="mv", p_nom=10.0)
    for bus in n.buses.index:
        n.add("Load", f"at {bus}", bus=bus, p_set=1.0)
    return n


def _names(n, **kw):
    return list(loads_behind(n, "poc", **kw))


def test_every_electric_load_behind_the_connection_counts_once():
    assert _names(_site()) == ["at mv", "at it", "at rack"]


def test_a_link_is_followed_back_only_when_it_can_run_back():
    n = _site()
    n.links.loc["sale", "p_min_pu"] = -1.0
    assert _names(n) == ["at mv", "at it", "at rack", "at far"]


def test_a_lines_and_a_transformers_direction_does_not_matter():
    n = _site()
    n.add("Transformer", "t", bus0="far", bus1="rack", x=0.1, s_nom=10.0)
    assert "at far" in _names(n)


@pytest.mark.parametrize("role", ["grid_import", None])
def test_the_grid_side_of_another_connection_is_not_the_site(role):
    n = _site()
    n.links["eh_role"] = ""
    n.links.loc["sale", "p_min_pu"] = -1.0
    n.links.loc["sale", "eh_role"] = role or ""
    assert ("at far" in _names(n)) is (role is None)


def test_the_way_never_leads_back_to_the_grid():
    n = _site()
    n.links.loc["poc", "p_min_pu"] = -1.0
    n.add("Link", "export", bus0="mv", bus1="grid", p_nom=10.0)
    assert "at grid" not in _names(n)


def test_what_is_switched_off_supplies_and_takes_nothing():
    n = _site()
    n.loads.loc["at mv", "active"] = False
    assert _names(n) == ["at it", "at rack"]
    n.links.loc["trafo", "active"] = False
    assert _names(n) == []


def test_a_transformer_built_later_supplies_only_from_then_on():
    n = _site()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035, 2040], [0]]))
    n.investment_periods = [2030, 2035, 2040]
    n.links.loc["trafo", ["build_year", "lifetime"]] = [2035, 5.0]
    assert _names(n, period=2030) == ["at mv"]
    assert _names(n, period=2035) == ["at mv", "at it", "at rack"]
    assert _names(n, period=2040) == ["at mv"]
    assert _names(n) == ["at mv", "at it", "at rack"]


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_data_centres_it_load_counts(tid):
    n = T.BUILDERS[tid]()
    assert sorted(loads_behind(n, "grid_import")) == ["cooling", "it_load", "offices"]
