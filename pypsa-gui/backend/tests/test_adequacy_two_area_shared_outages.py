# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Common-cause groups and maintenance windows where the grid behind the import link is simulated too (E4-13)."""

import dataclasses

import numpy as np
import pytest

from services.adequacy import mc, mc_zonal
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit

HOURS = 600


def _fleet(units, load, **more):
    return mc.MCInputs(
        units=tuple(units),
        residual=np.full(HOURS, float(load)),
        weights=np.full(HOURS, 8760.0 / HOURS),
        periods=(("ALL", 0, HOURS),),
        nyears=1.0,
        **more,
    )


def _unit(name, mw=10.0, q=0.0, mttr=20.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _area(grid=None, at=(1,), links=("grid",)):
    return mc_zonal.GridArea(
        grid=grid,
        import_idx=at,
        firm_import_mw=np.zeros(HOURS),
        delivery_ratio=np.ones(HOURS),
        firm_links=(),
        stream=0,
    )


def _hours(got):
    return got["ALL"][0]


BOTH = SharedEvent(name="both", members=(0, 1), q=0.05, mttr_hours=20.0)


@pytest.mark.parametrize("own", [0.0, 0.1])
def test_an_outage_shared_by_a_machine_and_the_import_link_is_one_outage(own):
    """The machine's path and the Link's come from two calls of the sampler: both have to see the same event."""
    hub = _fleet(
        [_unit("machine", q=own), _unit("link:grid", q=own)], 10, common_cause=(BOTH,)
    )
    grid = _fleet([_unit("far", 1000.0)], 0)
    two = mc_zonal.simulate_zonal_blocks(
        mc_zonal.ZonalInputs(hub=hub, areas=(_area(grid),)), draws=300, seed=4
    )
    one = mc._simulate_blocks(hub, draws=300, seed=4)
    assert np.array_equal(_hours(two), _hours(one))
    if not own:
        # Either one covers the load, so only the shared outage costs hours: 5 % of the year. Two events of their own
        # would cost 0.25 %.
        assert _hours(two).mean() / 8760 == pytest.approx(0.05, abs=0.01)


def test_the_grids_own_outages_add_to_the_shared_one():
    hub = _fleet([_unit("machine"), _unit("link:grid")], 20, common_cause=(BOTH,))
    grid = _fleet([_unit("far", 10.0, q=0.1)], 0)
    got = mc_zonal.simulate_zonal_blocks(
        mc_zonal.ZonalInputs(hub=hub, areas=(_area(grid),)), draws=600, seed=4
    )
    # Both have to deliver: short unless the shared outage and the grid's machine are both away.
    assert _hours(got).mean() / 8760 == pytest.approx(1 - 0.95 * 0.9, abs=0.01)


@pytest.mark.parametrize("which", [0, 1])
def test_a_window_on_a_machine_or_on_the_link_takes_it_out(which):
    out = np.zeros(HOURS, dtype=bool)
    out[100:160] = True
    hub = _fleet(
        [_unit("machine"), _unit("link:grid")], 20, planned_out=((which, out),)
    )
    grid = _fleet([_unit("far", 1000.0)], 0)
    got = mc_zonal.simulate_zonal_blocks(
        mc_zonal.ZonalInputs(hub=hub, areas=(_area(grid),)), draws=3, seed=0
    )
    assert _hours(got) == pytest.approx(60 * 8760 / HOURS)


def test_copies_of_the_year_with_windows_are_mixed_by_share():
    out = np.zeros(HOURS, dtype=bool)
    out[:60] = True
    states = ((0.25, ((1, out),)), (0.75, ()))
    hub = _fleet(
        [_unit("machine"), _unit("link:grid", q=0.05)], 20, planned_states=states
    )
    z = mc_zonal.ZonalInputs(hub=hub, areas=(_area(_fleet([_unit("far", 1000.0)], 0)),))
    got = mc_zonal.simulate_zonal_blocks(z, draws=200, seed=2)

    def alone(planned):
        only = dataclasses.replace(hub, planned_states=(), planned_out=planned)
        return _hours(
            mc_zonal.simulate_zonal_blocks(
                dataclasses.replace(z, hub=only), draws=200, seed=2
            )
        )

    mixed = 0.25 * alone(((1, out),)) + 0.75 * alone(())
    assert _hours(got) == pytest.approx(mixed)
    assert _hours(got) == pytest.approx(
        _hours(mc._simulate_blocks(hub, draws=200, seed=2))
    )


@pytest.mark.parametrize("what", ["planned_out", "planned_states", "common_cause"])
def test_windows_and_groups_on_the_grids_own_units_are_refused(what):
    out = ((0, np.zeros(HOURS, dtype=bool)),)
    group = SharedEvent(name="far", members=(0,), q=0.05, mttr_hours=20.0)
    values = {"planned_out": out, "planned_states": ((1.0, out),)}
    grid = _fleet([_unit("far")], 0, **{what: values.get(what, (group,))})
    z = mc_zonal.ZonalInputs(
        hub=_fleet([_unit("machine"), _unit("link:grid")], 10),
        # An area without outages of its own is no reason.
        areas=(_area(None, at=(), links=("other",)), _area(grid)),
    )
    with pytest.raises(ValueError, match="maintenance windows on the grid's own"):
        mc_zonal.simulate_zonal_blocks(z, draws=2, seed=0)
