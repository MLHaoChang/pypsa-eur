"""
DC study chain issue 10 (owner decision DC-CHAIN-D5): 288 h against 8760 h. The data-centre template
tiled to a year keeps its annual cost and storage throughput within the spec's tolerances (spec.md §2.1:
cost ±3 %, throughput ±10 %), and a seasonal store needs the linkage. Apart from
`test_linked_periods` so its mutant runs stay fast (each case here solves a full year).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.test_linked_periods import YEAR, _days, _on_days, _seasonal, _solve


def test_linkage_off_cycles_each_day_and_cannot_shift_seasons():
    full = _solve(_seasonal())
    on, _ = _on_days(_seasonal())
    off, info = _on_days(_seasonal(), lf_linkage=False)
    _solve(on)
    _solve(off)
    assert info["linkage"] is False
    assert "linked_days-Store-e" not in off.model.variables
    e = off.stores_t.e["seas"].to_numpy()
    flows = off.stores_t.p["seas"].to_numpy()
    for a, b, _w in _days(off):  # each day's first step follows its own last step
        assert e[a] == pytest.approx(e[b] - flows[a], abs=1e-4)
    assert on.objective == pytest.approx(full.objective, rel=0.03)
    assert off.objective > 1.5 * on.objective


# ── the data-centre template, 288 h against 8760 h ────────────────────────


def _dc_year(connection_mw=None):
    """The data-centre template's representative week tiled to a calendar year with seasonal factors (PV
    up in summer, cooling up in summer, wholesale price up in winter). `connection_mw` widens the grid
    connection so the battery has headroom to arbitrage."""
    from project_templates import eh_templates as T

    n = T.build_eh_datacenter()
    doy = np.arange(8760) / 24.0
    summer = np.cos(2 * np.pi * (doy - 182) / 365)

    def tile(df):
        return pd.DataFrame(
            np.resize(df.to_numpy(), (8760, df.shape[1])),
            index=YEAR,
            columns=df.columns,
        )

    pv, load, price = (
        tile(n.generators_t.p_max_pu),
        tile(n.loads_t.p_set),
        tile(n.generators_t.marginal_cost),
    )
    n.set_snapshots(YEAR)
    n.snapshot_weightings.loc[:, :] = 1.0
    n.generators_t.p_max_pu = pv.mul(1 + 0.45 * summer, axis=0).clip(0, 1)
    load["cooling"] = load["cooling"] * (1 + 0.25 * summer)
    n.loads_t.p_set = load
    n.generators_t.marginal_cost = price.mul(1 - 0.2 * summer, axis=0)
    if connection_mw:
        n.links.at["grid_import", "p_nom"] = connection_mw
    return n


def _throughput(n):
    w = n.snapshot_weightings["objective"]
    return float(n.storage_units_t.p_dispatch.mul(w, axis=0).sum().sum())


@pytest.mark.parametrize("connection_mw", [None, 80.0])
def test_dc_template_288h_tracks_8760h(connection_mw):
    full = _solve(_dc_year(connection_mw))
    days, _ = _on_days(_dc_year(connection_mw))
    _solve(days)
    assert len(days.snapshots) == 288
    # The spec's tolerances (§2.1, accepted by GK A): annual cost ±3 %, storage throughput ±10 %.
    assert days.objective == pytest.approx(full.objective, rel=0.03)
    assert _throughput(days) == pytest.approx(_throughput(full), rel=0.10, abs=1e-6)
    if connection_mw:
        assert (
            _throughput(full) > 1000.0
        )  # the battery cycles, so the throughput check has teeth
