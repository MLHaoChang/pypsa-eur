"""The reliability diagram per investment period (gridspine-coherence 04).

Owner decision STAGED-OUTAGE-1: the headline is the worst period and every
period is listed. A period holds only the assets in service in it and its own
peak, never a retired or future unit and never the horizon's highest peak.
"""

from __future__ import annotations

import pytest

from services.adequacy import rbd
from services.study_chain.availability import system_metric

PERIODS = (2027, 2030, 2035)


def staged():
    """The staged campus with a weaker grid import, its four gensets retired
    after 2027 and one genset built for 2035 (the review's modified case, at
    the sizes its plan built)."""
    from project_templates import eh_templates as T

    n = T.build_eh_datacenter_staged()
    n.links.loc["grid_import", "p_nom"] *= 0.6
    for k in range(1, 5):
        n.generators.loc[f"genset_{k}", ["build_year", "lifetime"]] = [2010, 18]
    n.generators.loc["genset_new_2035", "p_nom_opt"] = 14.79361375788024
    return n


def only(n, period):
    """``n`` holding that one period: its assets and its hours, nothing else."""
    for c in ("Generator", "StorageUnit", "Link", "Line", "Transformer", "Load"):
        active = n.c[c].get_active_assets(period)
        n.remove(c, list(active.index[~active]))
    n.set_snapshots(n.snapshots[n.snapshots.get_level_values(0) == period])
    return n


def hours(model) -> float:
    return system_metric(model)["lole_hours_per_year"]


@pytest.mark.parametrize(
    ("period", "peak", "h_per_year"),
    [(2027, 12.5, 46.3), (2030, 25.0, 62.0), (2035, 37.5, 325.4)],
)
def test_a_period_counts_its_own_assets_and_peak(period, peak, h_per_year):
    m = rbd.template_rbd(staged(), period=period)
    assert m.assumptions["critical_peak_mw"] == pytest.approx(peak, abs=0.05)
    assert hours(m) == pytest.approx(h_per_year, abs=0.05)


@pytest.mark.parametrize("period", PERIODS)
def test_a_period_equals_a_network_holding_only_that_period(period):
    got = rbd.template_rbd(staged(), period=period)
    want = rbd.template_rbd(only(staged(), period))
    assert rbd.availability(got.root) == rbd.availability(want.root)
    assert [c.name for c in rbd.components(got.root)] == [
        c.name for c in rbd.components(want.root)
    ]


def test_every_period_has_its_own_diagram():
    got = rbd.period_rbds(staged())
    assert tuple(got) == PERIODS
    assert [round(hours(m), 1) for m in got.values()] == [46.3, 62.0, 325.4]
