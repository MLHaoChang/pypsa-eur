"""An AC power flow over islands that differ in their kinds of branches.

PyPSA 1.1.2 stops with ``KeyError: 'Transformer'`` when one island has a transformer and another has
lines only (or the other way round). Each island is compared with the same island in a network of its own.
"""

from __future__ import annotations

import queue

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import ac_pf_service
from services.solver import pf_seed
from services.solver.pf_seed import run_pf
from services.solver_service import SolverConfig


def _line_island(n, at: str, kv: float = 110.0) -> None:
    n.add("Bus", [f"{at}0", f"{at}1"], v_nom=kv)
    n.add("Generator", f"{at} unit", bus=f"{at}0", control="Slack", p_nom=100.0)
    n.add("Load", f"{at} load", bus=f"{at}1", p_set=30.0, q_set=8.0)
    n.add(
        "Line", f"{at} line", bus0=f"{at}0", bus1=f"{at}1", x=12.0, r=2.0, s_nom=100.0
    )


def _transformer_island(n, at: str, shift: float = 0.0) -> None:
    n.add("Bus", [f"{at}0", f"{at}1"], v_nom=[110.0, 20.0])
    n.add("Generator", f"{at} unit", bus=f"{at}0", control="Slack", p_nom=100.0)
    n.add("Load", f"{at} load", bus=f"{at}1", p_set=20.0, q_set=5.0)
    n.add(
        "Transformer",
        f"{at} trafo",
        bus0=f"{at}0",
        bus1=f"{at}1",
        x=0.1,
        r=0.01,
        s_nom=40.0,
        phase_shift=shift,
    )


def _shifted_island(n, at: str) -> None:
    _transformer_island(n, at, shift=30.0)


def _mixed_island(n, at: str) -> None:
    _transformer_island(n, at)
    n.add("Bus", f"{at}2", v_nom=20.0)
    n.add("Load", f"{at} far load", bus=f"{at}2", p_set=3.0, q_set=1.0)
    n.add("Line", f"{at} line", bus0=f"{at}1", bus1=f"{at}2", x=1.0, r=0.4, s_nom=20.0)


def _lone_bus(n, at: str) -> None:
    n.add("Bus", f"{at}0", v_nom=110.0)
    n.add("Generator", f"{at} unit", bus=f"{at}0", control="Slack", p_nom=100.0)
    n.add("Load", f"{at} load", bus=f"{at}0", p_set=5.0)


def _network(*islands) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    for number, add in enumerate(islands):
        add(n, "abcd"[number])
    return n


#: Every result of a flow.
RESULTS = {
    "Bus": ("v_mag_pu", "v_ang", "p", "q"),
    "Generator": ("p", "q"),
    "Line": ("p0", "q0", "p1", "q1"),
    "Transformer": ("p0", "q0", "p1", "q1"),
}


def _assert_island(n, alone) -> None:
    for component, attributes in RESULTS.items():
        for attribute in attributes:
            want = alone.c[component].dynamic[attribute]
            got = n.c[component].dynamic[attribute].reindex(columns=want.columns)
            np.testing.assert_allclose(
                got, want, atol=1e-6, err_msg=f"{component} {attribute}"
            )


@pytest.mark.parametrize(
    "islands",
    [
        (_line_island, _transformer_island),
        (_transformer_island, _line_island),
        (_mixed_island, _line_island, _transformer_island),
        (_lone_bus, _line_island, _transformer_island),
        (_line_island, _shifted_island),  # seeded by lpf(), which stops the same way
    ],
    ids=["line first", "transformer first", "mixed", "lone bus", "seeded"],
)
def test_each_island_flows_as_on_its_own(islands):
    n = _network(*islands)
    result, seeded_by = run_pf(n)
    assert result["converged"].all().all()
    assert bool(seeded_by) == (_shifted_island in islands)
    for number, add in enumerate(islands):
        alone = _network()
        add(alone, "abcd"[number])
        run_pf(alone)
        _assert_island(n, alone)


def test_the_seed_itself_is_not_skipped():
    n = _network(_line_island, _shifted_island)
    log: list[str] = []
    run_pf(n, log.append)
    assert len(log) == 1 and log[0].startswith("AC PF seeded")


@pytest.mark.parametrize("off", ["line", "trafo"])
def test_an_island_whose_only_branch_of_a_kind_is_switched_off(off):
    """Its other bus is then an island of its own, fed by a unit there."""
    n = _network(_mixed_island, _line_island if off == "line" else _transformer_island)
    component = "Line" if off == "line" else "Transformer"
    far = "a2" if off == "line" else "a1"
    n.add("Generator", "far unit", bus=far, control="Slack", p_nom=100.0)
    n.c[component].static.loc[f"a {off}", "active"] = False
    without = n.copy()
    without.remove(component, f"a {off}")
    assert run_pf(n)[0]["converged"].all().all()
    run_pf(without)
    _assert_island(n, without)
    assert (n.c[component].dynamic.p0[f"a {off}"] == 0).all()


def test_the_ac_stage_runs_over_unlike_islands():
    n = _network(_line_island, _transformer_island)
    n.generators["marginal_cost"] = 1.0
    status = n.optimize(solver_name="highs", log_to_console=False)
    assert tuple(status) == ("ok", "optimal")
    out = ac_pf_service.run_ac_pf_stage(n, SolverConfig(), queue.Queue())
    v = out["ac_pf_results"]["buses_t.v_mag_pu"]
    assert ((v[["a1", "b1"]] < 1.0) & (v[["a1", "b1"]] > 0.9)).all().all()


def test_a_kind_an_island_lacks_can_still_be_read():
    """Only walking the kinds leaves it out; asked by name it is there, empty."""
    n = _network(_line_island, _transformer_island)
    assert n.passive_branch_components == pf_seed.BRANCHES
    n.determine_network_topology()
    island = n.sub_networks.at[n.buses.at["a0", "sub_network"], "obj"]
    walked = {c.name for c in island.components}
    assert "Line" in walked and "Transformer" not in walked
    assert island.components["Transformer"].static.empty
    assert island.c.transformers.static.empty
    assert list(island.branches_i()) == [("Line", "a line")]


def test_canary_pypsa_alone_still_stops(monkeypatch):
    """Fails once PyPSA fixes it: then drop ``pf_seed.install``."""
    monkeypatch.setattr(pypsa.SubNetwork, "components", pf_seed.PYPSA_COMPONENTS)
    n = _network(_line_island, _transformer_island)
    with pytest.raises(KeyError, match="Transformer"):
        n.pf()
