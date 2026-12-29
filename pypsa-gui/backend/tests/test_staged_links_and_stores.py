"""A Link or a Store with a size of its own in each period counts at the size it has in that period."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import activity as A
from services.adequacy import elcc as E
from services.adequacy import mc as M
from services.adequacy.coupling import snapshot_hash
from services.adequacy.link_supply import sampled_fleet
from services.solver.split_storage import migrate_storage_unit
from tests.test_adequacy_activity import activity_network
from tests.test_adequacy_link_supply import _net


def _stages(*sizes, years=(2030, 2040)):
    return {
        "initial_capacity": 0.0,
        "periods": [
            {"build_year": y, "p_nom_opt": s, "lifetime": 100.0}
            for y, s in zip(years, sizes)
        ],
    }


def _stage(n, frame, cls, name, *sizes, size="p_nom", years=(2030, 2040)):
    df = getattr(n, frame)
    df.loc[name, f"{size}_extendable"] = True
    df.loc[name, f"{size}_opt"] = float(sum(sizes))
    n.meta.setdefault("vintage_results", {}).setdefault(cls, {})[name] = _stages(
        *sizes, years=years
    )


@pytest.mark.parametrize(
    ("frame", "cls", "kw", "size"),
    [
        ("generators", "Generator", {"bus": "a"}, "p_nom"),
        ("storage_units", "StorageUnit", {"bus": "a"}, "p_nom"),
        ("links", "Link", {"bus0": "a", "bus1": "b"}, "p_nom"),
        ("stores", "Store", {"bus": "a"}, "e_nom"),
    ],
)
def test_every_class_reads_its_size_in_each_period(frame, cls, kw, size):
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], range(2)]))
    n.investment_periods = [2030, 2040]
    n.add("Bus", ["a", "b"])
    n.add(cls, "x", **kw)
    _stage(n, frame, cls, "x", 10.0, 20.0, size=size)
    ctx = A.ActivityContext(n, frame, A.period_blocks(n.snapshots))
    row = getattr(n, frame).loc["x"]
    assert ctx.capacity_by_period("x", row) == [10.0, 30.0]
    # Sizes that no longer add up to the asset's own describe another plan: the plain rule.
    getattr(n, frame).loc["x", f"{size}_opt"] = 25.0
    assert ctx.capacity_by_period("x", getattr(n, frame).loc["x"]) == [25.0, 25.0]


def test_a_grid_import_built_in_stages_supplies_only_what_stands():
    """50 MW of load: 10 MW in the first stage falls short, 60 MW in the second does not."""
    n = _net(periods=True, import_mw=0.0)
    _stage(n, "links", "Link", "grid_import", 10.0, 50.0)
    unit = next(u for u in sampled_fleet(n).units if "grid_import" in u.name)
    assert unit.capacity_mw == 60.0
    assert list(np.unique(unit.capacity_series[:6])) == [10.0]
    assert list(np.unique(unit.capacity_series[6:])) == [60.0]


def _older_parent(n):
    """The asset itself (5 MW) retired in 2035; its later stages stand on."""
    _stage(n, "links", "Link", "grid_import", 10.0, 20.0)
    n.links.loc["grid_import", ["build_year", "lifetime"]] = [2010, 25.0]
    n.links.loc["grid_import", "p_nom_opt"] = 35.0
    n.meta["vintage_results"]["Link"]["grid_import"]["initial_capacity"] = 5.0


def _short_first_stage(n):
    _stage(n, "links", "Link", "grid_import", 10.0, 20.0)
    n.meta["vintage_results"]["Link"]["grid_import"]["periods"][0]["lifetime"] = 10.0


@pytest.mark.parametrize(
    ("build", "want"),
    [
        (lambda n: _stage(n, "links", "Link", "grid_import", 10.0, 20.0), [10.0, 30.0]),
        (_older_parent, [15.0, 30.0]),
        (_short_first_stage, [10.0, 20.0]),
        (lambda n: None, [30.0, 30.0]),
    ],
    ids=["stages", "retired_parent", "retired_stage", "no_stages"],
)
def test_the_reliability_diagram_and_the_engines_count_the_same_link(build, want):
    """What the diagram of a period draws is what the engines count in it."""
    from services.adequacy.copt import solved_capacity
    from services.adequacy.rbd import _PeriodView

    n = _net(periods=True, import_mw=30.0)
    build(n)
    blocks = A.period_blocks(n.snapshots)
    counted = A.ActivityContext(n, "links", blocks).capacity_by_period(
        "grid_import", n.links.loc["grid_import"]
    )
    drawn = [
        solved_capacity(_PeriodView(n, b).links.loc["grid_import"]) for b in blocks
    ]
    assert drawn == counted == want


def _battery_pair(first=10.0, second=20.0):
    """The same staged 2 h battery as a StorageUnit and as a Store with two Links."""
    out = []
    for split in (False, True):
        n = activity_network(store=True)
        n.storage_units.loc["batt", ["build_year", "p_nom"]] = (0, 30.0)
        n.storage_units.loc["batt", "lifetime"] = np.inf
        years = (2030, 2035)
        if split:
            migrate_storage_unit(n, "batt")
            links = [name for name in n.links.index if name.startswith("batt")]
            assert len(links) == 2
            for name in links:
                _stage(n, "links", "Link", name, first, second, years=years)
            _stage(
                n,
                "stores",
                "Store",
                "batt",
                2 * first,
                2 * second,
                size="e_nom",
                years=years,
            )
        else:
            _stage(
                n, "storage_units", "StorageUnit", "batt", first, second, years=years
            )
        out.append(n)
    return out


def test_a_split_battery_in_stages_has_the_hours_of_the_equal_storage_unit():
    unit, split = (M.snapshot_inputs(n) for n in _battery_pair())
    for inputs in (unit, split):
        (s,) = inputs.storage
        assert (s.p_nom_mw, s.e_nom_mwh) == pytest.approx((30.0, 60.0))
        for (_, start, end), size in zip(inputs.periods, (10.0, 30.0)):
            _, p, e, _, _ = M.block_store_arrays(
                inputs.storage, start, end, any_series=True
            )
            assert (p[0], e[0]) == pytest.approx(
                (size * (1 - s.q), 2 * size * (1 - s.q))
            )
    a, b = (M.mc_adequacy(i, draws=200, seed=7, max_draws=200) for i in (unit, split))
    assert a["eue_mwh"] > 0
    assert (b["eue_mwh"], b["lole_hours"]) == (a["eue_mwh"], a["lole_hours"])
    # Counted in full from the first stage, as before, the same battery hides unserved energy.
    _, whole = _battery_pair()
    whole.meta.pop("vintage_results")
    full = M.mc_adequacy(M.snapshot_inputs(whole), draws=200, seed=7, max_draws=200)
    assert full["eue_mwh"] < b["eue_mwh"]


def test_cells_added_later_behind_the_same_converters_count_from_their_own_year():
    """30 MW from the first stage; 20 MWh then 40 MWh more: only the energy is staged."""
    _, n = _battery_pair(30.0, 0.0)
    _stage(n, "stores", "Store", "batt", 20.0, 40.0, size="e_nom", years=(2030, 2035))
    inputs = M.snapshot_inputs(n)
    (s,) = inputs.storage
    got = [
        [
            float(x[0])
            for x in M.block_store_arrays(inputs.storage, a, b, any_series=True)[1:3]
        ]
        for _, a, b in inputs.periods
    ]
    up = 1 - s.q
    assert got == [
        pytest.approx([30 * up, 20 * up]),
        pytest.approx([30 * up, 60 * up]),
    ]


def _unstaged_battery():
    """The split battery at one size, and its (charger, discharger) names."""
    _, n = _battery_pair()
    n.meta.pop("vintage_results")
    return n, n.stores.loc["batt", ["charger", "discharger"]].tolist()


def _by_period(n):
    """The battery's spec, and its (power, energy) in each period without the outage share."""
    inputs = M.snapshot_inputs(n)
    (s,) = inputs.storage
    out = []
    for _, a, b in inputs.periods:
        _, p, e, _, _ = M.block_store_arrays(inputs.storage, a, b, any_series=True)
        out.append((float(p[0]) / (1 - s.q), float(e[0]) / (1 - s.q)))
    return s, out


def test_cells_built_in_stages_carry_the_availability_of_their_links():
    n, links = _unstaged_battery()
    _stage(n, "stores", "Store", "batt", 20.0, 70.0, size="e_nom", years=(2030, 2035))
    first = n.snapshots.get_level_values(0) == 2030
    for name in links:
        n.links_t.p_max_pu[name] = np.where(first, 0.5, 1.0)
    s, got = _by_period(n)
    assert got == [pytest.approx((15.0, 10.0)), pytest.approx((30.0, 90.0))]
    assert s.e_nom_mwh == pytest.approx(90.0)


def test_cells_that_retire_before_the_next_stage_do_not_add_to_the_most_that_stands():
    n, _links = _unstaged_battery()
    _stage(n, "stores", "Store", "batt", 20.0, 70.0, size="e_nom", years=(2030, 2035))
    n.meta["vintage_results"]["Store"]["batt"]["periods"][0]["lifetime"] = 5.0
    s, got = _by_period(n)
    assert got == [pytest.approx((30.0, 20.0)), pytest.approx((30.0, 70.0))]
    assert s.e_nom_mwh == pytest.approx(70.0)


@pytest.mark.parametrize("which", [[0], [1], [0, 1]])
def test_links_built_in_stages_leave_the_energy_of_the_cells_alone(which):
    n, links = _unstaged_battery()
    for i in which:
        size = float(n.links.at[links[i], "p_nom"])
        _stage(n, "links", "Link", links[i], size / 3, 2 * size / 3, years=(2030, 2035))
    s, got = _by_period(n)
    assert got == [pytest.approx((10.0, 60.0)), pytest.approx((30.0, 60.0))]
    assert s.e_nom_mwh == pytest.approx(60.0)


def test_two_plans_that_differ_only_in_when_the_cells_come_are_two_plans():
    """The loops and the ELCC cache reuse a result on an equal hash."""
    plans = []
    for early, late in ((20.0, 40.0), (40.0, 20.0)):
        _, n = _battery_pair(30.0, 0.0)
        _stage(
            n,
            "stores",
            "Store",
            "batt",
            early,
            late,
            size="e_nom",
            years=(2030, 2035),
        )
        plans.append(M.snapshot_inputs(n))
    assert snapshot_hash(plans[0]) != snapshot_hash(plans[1])
    kw = dict(draws=1, seed=0, cov_target=0.05, max_draws=1, batch=1)
    assert E.baseline_key(plans[0], **kw) != E.baseline_key(plans[1], **kw)


def test_only_a_plan_with_staged_links_or_stores_leaves_an_older_block_behind(
    monkeypatch,
):
    """The stored portfolio block of any other project keeps its fingerprint."""
    import hashlib

    from services.adequacy import portfolio

    seen = []
    real = hashlib.sha256

    class Spy:
        def __init__(self, *a):
            self.h = real(*a)

        def update(self, b):
            seen.append(bytes(b))
            self.h.update(b)

        def hexdigest(self):
            return self.h.hexdigest()

    monkeypatch.setattr(hashlib, "sha256", Spy)
    unit, split = _battery_pair()
    marks = []
    for n in (unit, split):
        seen.clear()
        portfolio.network_fingerprint(n)
        marks.append(b"\x1dlinks_and_stores_by_period" in seen)
    assert marks == [False, True]
