"""A machine's random outages depend on its name and the seed, never on the other machines or on their order: two
versions of a plan differ by what changed, not by chance."""

import dataclasses
from itertools import product

import numpy as np
import pytest

from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit

H, DRAWS = 400, 64


def _unit(name, q=0.1, mttr=20.0, mw=1.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


A, B, C = _unit("engine a"), _unit("engine b"), _unit("grid", 0.05, 8.0)


def _states(units, seed=0, **kw):
    paths = M.sample_unit_states(units, H, DRAWS, seed, **kw)
    return {u.name: paths[i] for i, u in enumerate(units)}


@pytest.mark.parametrize(
    "fleet",
    [(_unit("solar"), A, B, C), (C, B, A), (A, C), (_unit("solar", q=0.0), A, B, C)],
)
def test_another_machine_or_another_order_leaves_the_draws_alone(fleet):
    before, after = _states((A, B, C)), _states(fleet)
    for name in before.keys() & after.keys():
        assert np.array_equal(before[name], after[name]), name


def test_the_fleet_total_reads_the_same_streams():
    solar = _unit("solar", q=0.3, mw=5.0)
    total = M.sample_capacity((A, B, C), H, DRAWS, 0)
    more = M.sample_capacity((solar, A, B, C), H, DRAWS, 0, exclude=frozenset({0}))
    assert np.array_equal(total, more)


def test_a_changed_rate_moves_only_its_own_machine():
    before = _states((A, B, C))
    after = _states((dataclasses.replace(A, q=0.3), B, C))
    assert not np.array_equal(before["engine a"], after["engine a"])
    assert np.array_equal(before["engine b"], after["engine b"])
    assert np.array_equal(before["grid"], after["grid"])


def test_machines_do_not_share_a_stream():
    twin = M.sample_unit_states(
        (A, B, A), H, DRAWS, 0
    )  # the same name twice, and two alike machines
    assert not np.array_equal(twin[0], twin[1])
    assert not np.array_equal(twin[0], twin[2])
    other_seed = _states((A,), seed=1)["engine a"]
    assert not np.array_equal(_states((A,))["engine a"], other_seed)
    # A joint failure named like a machine is not that machine's own failure.
    event = SharedEvent(name="engine a", q=A.q, mttr_hours=A.mttr_hours, members=(1,))
    quiet = _unit("quiet", q=0.0)
    paths = M.sample_unit_states((A, quiet), H, DRAWS, 0, common_cause=(event,))
    assert not np.array_equal(paths[0], paths[1])


def test_a_second_joint_failure_leaves_the_first_alone():
    quiet = tuple(_unit(n, q=0.0) for n in "xy")
    first = SharedEvent(name="hall", q=0.1, mttr_hours=20.0, members=(0,))
    second = SharedEvent(name="bus", q=0.1, mttr_hours=20.0, members=(1,))
    alone = M.sample_unit_states(quiet, H, DRAWS, 0, common_cause=(first,))
    both = M.sample_unit_states(quiet, H, DRAWS, 0, common_cause=(second, first))
    assert np.array_equal(alone[0], both[0])


def test_the_streams_give_the_rate_they_should():
    """400 machines named alike but for a number: the share of hours out is q, and two neighbours do not go together."""
    units = tuple(_unit(f"m{i}", q=0.1, mttr=5.0) for i in range(400))
    down = ~M.sample_unit_states(units, H, 16, 0)
    share = down.mean(axis=(1, 2))
    assert share.mean() == pytest.approx(0.1, abs=4 * share.std() / 20)
    x = down.reshape(400, -1).astype(float)
    r = [np.corrcoef(x[i], x[i + 1])[0, 1] for i in range(0, 400, 2)]
    assert abs(np.mean(r)) < 4 * np.std(r) / np.sqrt(200)


def test_a_generator_and_a_link_of_one_name_keep_their_own_streams_in_any_order():
    link = dataclasses.replace(A, component="Link")
    first = M.sample_unit_states((A, link), H, DRAWS, 0)
    second = M.sample_unit_states((link, A), H, DRAWS, 0)
    assert np.array_equal(first[0], second[1]) and np.array_equal(first[1], second[0])
    assert not np.array_equal(first[0], first[1])


def _inputs(units, load, **kw):
    return M.MCInputs(
        units=tuple(units),
        residual=np.full(H, float(load)),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        nyears=H / 8760.0,
        **kw,
    )


def test_a_feeders_draws_do_not_depend_on_the_other_feeders():
    f1, f2, f3 = ("f1", 0.3, 10.0), ("f2", 0.3, 10.0), ("f3", 0.3, 10.0)

    def cut(*feeders):
        spec = M.PocketSpec(name="p", feeders=feeders, load=np.ones(H))
        return M._pocket_cuts((spec,), H, DRAWS, 0, (("ALL", 0, H),))[0]

    assert cut(f1, f2).any()
    assert np.array_equal(cut(f1, f2), cut(f2, f1))
    assert np.array_equal(cut(f3, f1, f2), cut(f1, f2) & cut(f3))


def _areas(monkeypatch, hub, *grids):
    """What each grid area's links, machines and joint failure do, by the area's first link."""
    seen = []
    init = Z._AreaState.__init__

    def spy(self, *a, **k):
        init(self, *a, **k)
        seen.append((self.link_t.copy(), self.grid_t.copy(), self.cm_up.copy()))

    with monkeypatch.context() as m:
        m.setattr(Z._AreaState, "__init__", spy)
        names = [u.name for u in hub]
        areas = tuple(
            Z.GridArea(
                grid=_inputs(units, 1.0),
                import_idx=(names.index(link),),
                firm_import_mw=np.zeros(H),
                delivery_ratio=np.ones(H),
                common_mode=(Z.CommonMode(link=link, q=0.05, mttr_hours=6.0),),
            )
            for link, units in grids
        )
        z = Z.ZonalInputs(hub=_inputs(hub, 2.0), areas=areas)
        Z.simulate_zonal_blocks(z, draws=DRAWS, seed=0)
    return {link: x for (link, _), x in zip(grids, seen, strict=True)}


def test_grid_areas_keep_their_draws_when_machines_or_areas_change(monkeypatch):
    imp1, imp2 = _unit("link:imp1"), _unit("link:imp2")
    north, south = ("link:imp1", (A, B)), ("link:imp2", (C,))
    alone = _areas(monkeypatch, (A, imp1), north)["link:imp1"]
    both = _areas(monkeypatch, (_unit("solar"), imp2, imp1, A), south, north)[
        "link:imp1"
    ]
    for x, y in zip(alone, both, strict=True):
        assert np.array_equal(x, y)
    # Machine "engine a" of the grid is not machine "engine a" of the hub.
    hub_a = M.sample_capacity((A,), H, DRAWS, 0)
    grid_a = _areas(monkeypatch, (A, imp1), ("link:imp1", (A,)))["link:imp1"][1]
    assert not np.array_equal(hub_a.T, grid_a)


def test_a_plan_with_one_more_machine_is_never_shorter_in_any_draw():
    """The point of common random numbers: two plans compare draw by draw."""
    plan = M.simulate(_inputs((A, B, C), 2.0), draws=DRAWS, seed=0)
    more = M.simulate(
        _inputs((_unit("solar", q=0.4), A, B, C), 2.0), draws=DRAWS, seed=0
    )
    assert np.all(more[0] <= plan[0]) and np.any(more[0] < plan[0])


@pytest.mark.parametrize(
    ("fleet", "load"),
    [
        ((_unit("a", 0.1, 5.0), _unit("b", 0.2, 5.0)), 1.0),
        ((_unit("a", 0.1, 5.0), _unit("b", 0.2, 5.0), _unit("c", 0.3, 8.0, 2.0)), 2.0),
        (tuple(_unit(f"m{i}", 0.15, 6.0) for i in range(5)), 4.0),
    ],
)
def test_the_mean_is_the_exact_one(fleet, load):
    """The outage table, state by state, gives the hours short; 40 seeds land within three standard errors."""
    exact = 0.0
    for up in product((True, False), repeat=len(fleet)):
        p = np.prod([1 - u.q if x else u.q for u, x in zip(fleet, up, strict=True)])
        if sum(u.capacity_mw for u, x in zip(fleet, up, strict=True) if x) < load:
            exact += p * H
    means = [
        M.simulate(_inputs(fleet, load), draws=DRAWS, seed=s)[0].mean()
        for s in range(40)
    ]
    assert abs(np.mean(means) - exact) < 3 * np.std(means, ddof=1) / np.sqrt(40)


def test_a_standby_set_keeps_its_outages_when_another_joins_before_it():
    from services.adequacy import rbd

    def pair(name):
        return rbd.Standby(
            name,
            rbd.Component(f"{name}_a", q=0.1, mttr_hours=20.0),
            rbd.Component(f"{name}_b", q=0.1, mttr_hours=20.0),
        )

    _up, alone = rbd.component_paths(pair("s2"), hours=500, draws=50, seed=3)
    _up, both = rbd.component_paths(
        rbd.Series("site", (pair("s1"), pair("s2"))), hours=500, draws=50, seed=3
    )
    assert not alone["s2"].all()
    assert (alone["s2"] == both["s2"]).all()
    assert (both["s1"] != both["s2"]).any()


def test_the_elcc_baseline_tells_a_link_from_a_generator_of_its_name():
    from services.adequacy import elcc

    how = {"draws": 10, "seed": 0, "cov_target": 0.05, "max_draws": 10, "batch": 10}
    flat = np.ones(H)
    keys = {
        elcc.baseline_key(
            M.MCInputs(units=(u,), storage=(), residual=flat, weights=flat, periods=()),
            **how,
        )
        for u in (A, dataclasses.replace(A, component="Link"))
    }
    assert len(keys) == 2
