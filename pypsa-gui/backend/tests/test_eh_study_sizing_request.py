# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Issue template-e2e 61 (a): the EH study reads its sizing section's grid
connection with the study's own request, so the pack it ran picks the import
Links. On a network whose grid link carries no ``eh_role`` / ``eh_poc`` mark
the pick is by carrier; without the request that pick was the placeholder's
and the row read "Not established" on an off-grid study, never "none, the
site runs off the grid"."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.adequacy import eh_report as R
from services.adequacy import eh_study as S
from services.adequacy.eh_study_runner import _PACK_FACTORY
from services.reports.evidence import OFF_GRID_WORDS
from services.solver_service import SolverConfig
from tests.test_eh_study_import_cap import _network
from tests.test_eh_study_import_cap import _Via

OFF_GRID = {"archetype": "off_grid"}


@pytest.fixture
def make(request, install_network):
    """`test_eh_study_import_cap`'s way in: the route or the chat tool."""
    return lambda via, n: _Via(via, request, install_network, n)


def _unmarked() -> pypsa.Network:
    """A site fed over one AC Link that no ``eh_role`` or ``eh_poc`` marks:
    the packs pick it by its carrier."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    for c in ("AC", "gas"):
        n.add("Carrier", c)
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "site", carrier="AC")
    n.add(
        "Generator", "market", bus="grid", carrier="AC", p_nom=100.0, marginal_cost=50.0
    )
    n.add("Link", "tie", bus0="grid", bus1="site", carrier="AC", p_nom=20.0)
    n.add("Load", "l", bus="site", p_set=10.0)
    n.add(
        "Generator",
        "gas_site",
        bus="site",
        carrier="gas",
        p_nom=30.0,
        marginal_cost=80.0,
    )
    return n


@pytest.mark.parametrize("archetype", ["strong_grid", "weak_flexible", "off_grid"])
def test_the_request_is_what_reads_an_unmarked_tie(archetype):
    """The behaviour change, declared (GK A 54 (2)): on a carrier-picked tie
    no request reads the refusal; the request reads the tie's limit."""
    n = _unmarked()
    bare = R.sizing_summary_from_network(n)
    assert bare["grid_connection_refusal"] == R.NO_REQUEST_REFUSAL
    assert bare["grid_connection_mw"] is None
    asked = R.sizing_summary_from_network(n, {"archetype": archetype})
    assert asked["grid_connection_refusal"] is None
    assert asked["grid_connection_mw"] == 20.0


#: `sizing_summary_from_network(eh_datacenter)` on master 658ffdf2, before
#: template-e2e 61: the connection keys of an eh_role-marked network.
_DC_MASTER = {
    "assets_solved": False,
    "by_carrier": {"gas": 40.0, "solar": 4.0},
    "connection_check": None,
    "grid_connection_mw": 40.0,
    "grid_connection_refusal": None,
    "grid_import_peak_by_period": None,
    "grid_import_peak_mw": None,
    "grid_supply_counted": [],
    "grid_supply_mw": 500.0,
    "horizon": "8,760 h",
    "product_slacks": [],
    "total_p_nom_mw": 44.0,
}


@pytest.mark.parametrize(
    "request_",
    [
        None,
        {"archetype": "strong_grid"},
        {"archetype": "strong_grid", "pack_overrides": None},
    ],
)
def test_a_marked_strong_grid_network_reads_as_on_master(request_):
    """GK A 54 (3): on an eh_role-marked network the request changes nothing."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates as T

    sizing = R.sizing_summary_from_network(T.BUILDERS["eh_datacenter"](), request_)
    assert {k: v for k, v in sizing.items() if k != "assets"} == _DC_MASTER
    assert len(sizing["assets"]) == 3


@pytest.mark.live_solve
def test_an_off_grid_study_reads_off_the_grid_on_an_unmarked_tie():
    from services.pypsa_service import PyPSAService

    n = _unmarked()
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n,
        _PACK_FACTORY["off_grid"](),
        SolverConfig(voll=150.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "assemble"),
        request=OFF_GRID,
    )
    sizing = report.sections["sizing"].payload
    assert sizing["connection_check"] == "off_grid", sizing
    from services.reports.evidence import _connection_cell

    assert _connection_cell(sizing) == OFF_GRID_WORDS
    # The tie is the connection, not installed capacity; the site's gas is.
    assert sizing["by_carrier"] == {"gas": pytest.approx(30.0)}


def test_an_off_grid_study_through_the_runner_reads_off_the_grid(make):
    """GK A 54 (5): through the real runner path (route, private copy, the
    off_grid pack's p_max_pu=0 on that copy), the stored report's sizing row
    reads "none, the site runs off the grid" on an unmarked tie."""

    s = make("route", _unmarked())
    assert s.start(archetype="off_grid") is None
    r = s.client.get("/api/results/eh_reference_design")
    assert r.status_code == 200, r.text
    sizing = r.json()["sections"]["sizing"]["payload"]
    assert sizing["connection_check"] == "off_grid", sizing
    from services.reports.evidence import _connection_cell

    assert _connection_cell(sizing) == OFF_GRID_WORDS


@pytest.fixture
def handed(monkeypatch):
    """The keyword arguments the stubbed study worker received."""
    seen: list[dict] = []

    def fake(network, pack, cfg, **kw):
        seen.append(kw)
        return {"stub": True}

    monkeypatch.setattr(S, "run_eh_study", fake)
    return seen


def test_the_runner_hands_the_study_the_request_its_pack_came_from(make, handed):
    s = make("route", _network(45.0))
    assert s.start() is None
    request = handed[0]["request"]
    # Only what the pack is built from (GK A 54 (4)); the body after the
    # network's limit was filled in, so the pack's own value.
    assert request == {
        "archetype": "weak_flexible",
        "pack_overrides": {"import_p_nom_mw": 45.0},
    }
