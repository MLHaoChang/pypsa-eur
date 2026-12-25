# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E6-23: the reliability diagram counts a generator in the units it is made of, as the plan does. Figures by hand."""

import math
from types import SimpleNamespace

import pytest

from project_templates import eh_templates as T
from services.adequacy import ram_exchange as X
from services.adequacy import rbd
from services.adequacy.unit_sizes import UnitSizeConflict, UnitSources
from services.study_chain import availability as AV
from tests.test_rbd_stages import _site

Q = 0.1


def _units(**mw):
    return UnitSources(SimpleNamespace(firm_power_unit_mw=mw))


def _one_plant(p_nom=40.0, peak=20.0, grid=False):
    """`g2` alone (or beside the 30 MW import, out 1 %) feeds the servers; it is out 10 % of the time."""
    n = _site({2030: peak})
    n.remove("Generator", "old")
    n.generators.loc["g2", "p_nom"] = p_nom
    if not grid:
        n.links.loc["import", "p_nom"] = 0.0
    return n


def _model(n, units=None, **kw):
    """The diagram of a site with one period."""
    how = {"balance_of_plant": False, **kw}
    (model,) = rbd.period_rbds(n, units=units, **how).values()
    return model


def _names(m):
    return [c.name for c in rbd.components(m.root)]


def test_a_generator_of_known_size_is_drawn_as_its_units():
    """40 MW of 10 MW units for 20 MW: up while at least two of four run, 1 - (4 * 0.1^3 * 0.9 + 0.1^4) = 99.63 %."""
    n = _one_plant()
    split = _model(n, _units(g2=10.0))
    assert _names(split)[:4] == [f"g2, unit {i}" for i in range(1, 5)]
    assert {rbd.asset_of(c) for c in rbd.components(split.root)} == {"g2", "feeder"}
    assert rbd.availability(split.root) == pytest.approx(0.9963)
    assert rbd.availability(_model(n).root) == pytest.approx(0.9)
    assert split.assumptions["unit_sizes"]["g2"] == "10 MW from the Unit size field"


def test_a_rest_is_the_last_unit_and_an_unknown_size_stays_one_unit():
    n = _one_plant(p_nom=36.67)
    units = [c for c in rbd.components(_model(n, _units(g2=10.0)).root) if c.asset]
    assert [c.capacity_mw for c in units] == pytest.approx([10.0, 10.0, 10.0, 6.67])
    whole = _model(n, _units())
    assert (
        _names(whole) == ["g2", "feeder"]
        and "one unit" in whole.assumptions["unit_sizes"]["g2"]
    )
    assert "unit_sizes" not in _model(n).assumptions


def test_two_units_are_split_too():
    m = _model(_one_plant(p_nom=20.0), _units(g2=10.0))
    assert _names(m)[:2] == ["g2, unit 1", "g2, unit 2"]
    assert rbd.availability(m.root) == pytest.approx(0.81)


def test_a_lower_availability_limit_lowers_every_unit():
    n = _one_plant()
    n.generators.loc["g2", "p_max_pu"] = 0.5
    units = [c for c in rbd.components(_model(n, _units(g2=10.0)).root) if c.asset]
    assert [c.capacity_mw for c in units] == [5.0] * 4


def test_two_entered_sizes_that_differ_are_refused_naming_both():
    n = _one_plant()
    n.generators.loc["g2", "p_nom_mod"] = 20.0
    with pytest.raises(UnitSizeConflict, match="^The unit size .* 10 MW .* 20 MW"):
        _model(n, _units(g2=10.0))


def test_the_floor_covers_the_largest_units_and_the_derate_is_one_per_generator():
    """The import of 30 MW (out 1 %) and four units of 10 MW (out 10 %). More than two out: P(3 or 4 of the four)
    = 0.0037, and with the import out P(2 or more of the four) = 0.0523, so 0.99 * 0.0037 + 0.01 * 0.0523 = 0.42 %;
    more than one: 0.99 * 0.0523 + 0.01 * 0.3439 = 5.5 %. A goal of 99.5 % takes k 2: 30 + 10 MW."""
    n = _one_plant(grid=True)
    split = X.firm_floor(_model(n, _units(g2=10.0)), n.generators.index, 0.995)
    assert (split["k"], split["cover_mw"], split["n_units"]) == (2, 40.0, 5)
    assert split["p_exceed"] == pytest.approx(0.99 * 0.0037 + 0.01 * 0.0523)
    # As one unit of 40 MW: more than one out is 0.1 %, k 1, and the cover is the whole plant.
    whole = X.firm_floor(_model(n), n.generators.index, 0.995)
    assert (whole["k"], whole["cover_mw"], whole["n_units"]) == (1, 40.0, 2)
    for m in (_model(n, _units(g2=10.0)), _model(n)):
        assert X.block_derates(m, n.generators.index)["g2"] == pytest.approx(0.9)


@pytest.mark.parametrize("p_nom", [40.0, 80.0])
def test_a_shared_step_up_transformer_stays_a_single_point_of_failure(p_nom):
    """Above 11 kV every unit of `g2` sits behind one library step-up transformer: with it out nothing runs."""
    n = _one_plant(p_nom=p_nom)
    n.buses.loc[["mv", "it"], "v_nom"] = 110.0
    m = rbd.template_rbd(n, units=_units(g2=10.0))
    trafos = [c for c in rbd.components(m.root) if "step-up" in c.name]
    assert len(trafos) == 1
    supply = m.root.children[0]
    from services.adequacy.common_cause import with_q

    assert rbd.availability(with_q(supply, {trafos[0].name: 1.0})) == 0.0
    # The units behind it carry the demand while enough of them run: more of them never looks worse than one.
    assert rbd.availability(supply) > rbd.availability(
        rbd.template_rbd(n).root.children[0]
    )


def test_every_unit_has_its_own_breaker():
    """Beside the units: the feeder and the step-up transformer they share."""
    n = _one_plant()

    def zones(units):
        m = rbd.template_rbd(n, units=units)
        return next(
            c.note for c in rbd.components(m.root) if "failure to trip" in c.name
        )

    assert "over 3 zones" in zones(None) and "over 6 zones" in zones(_units(g2=10.0))


@pytest.mark.parametrize(
    ("peak", "target", "meets"),
    [
        (20.0, 0.99, None),
        (20.0, 0.85, True),
        (20.0, 0.999, False),
        (40.0, 0.85, None),
        (40.0, 0.6, True),
    ],
)
def test_a_verdict_stands_only_when_both_ways_of_counting_agree(peak, target, meets):
    """For 20 MW: 99.63 % in units, 90 % as one. For 40 MW every unit is needed: 0.9^4 = 65.61 % in units, 90 % as one."""
    n = _one_plant(peak=peak)
    units = _units(g2=10.0)
    model = _model(n, units)
    got = AV.system_metric(model, target=target, as_one=_model(n))
    assert got["meets_target"] is meets
    assert got["undecided"] == (AV.JOINT_FAILURES if meets is None else None)


def test_the_judged_diagram_carries_the_one_unit_count_only_where_something_is_split():
    n = _one_plant()
    for units, split in ((_units(g2=10.0), True), (_units(), False), (None, False)):
        models = rbd.period_rbds(n, units=units)
        as_one = rbd.one_unit_rbds(n, models)
        assert (as_one is not None) is split
        assert any(c.asset for c in rbd.components(models[2030].root)) is split
        if split:
            assert not any(c.asset for c in rbd.components(as_one[2030].root))


def test_each_period_is_counted_both_ways_and_one_left_open_keeps_the_plan_open():
    """20 MW in 2030 and 40 MW in 2035, four units of 10 MW, by hand as above. A goal of
    60 % is reached both ways in both. At 85 %, 2030 is reached both ways and 2035 (65.61 % in
    units, 90 % as one) is open. At 99.9 % both miss, which decides."""
    n = _site({2030: 20.0, 2035: 40.0})
    n.remove("Generator", "old")
    n.remove("Link", "import")
    n.generators.loc["g2", "p_nom"] = 40.0
    models = rbd.period_rbds(n, units=_units(g2=10.0))
    as_one = rbd.one_unit_rbds(n, models)
    assert list(as_one) == [2030, 2035]

    def judge(goal):
        return AV.period_metric(models, target=goal, as_one=as_one)

    open_ = judge(0.85)
    assert open_["period"] == 2035 and open_["meets_target"] is None
    assert open_["undecided"] == f"In 2035: {AV.JOINT_FAILURES}"
    assert [r["meets_target"] for r in open_["periods"]] == [True, None]
    assert [r.get("undecided") for r in open_["periods"]] == [None, AV.JOINT_FAILURES]
    assert (judge(0.6)["meets_target"], judge(0.6)["undecided"]) == (True, None)
    assert (judge(0.999)["meets_target"], judge(0.999)["undecided"]) == (False, None)


def test_a_period_that_is_not_the_worst_can_leave_the_goal_open_or_decide_it():
    """The worst period in units need not be the one the count as one unit opens."""
    n = _one_plant(peak=20.0)
    many, one = _model(n, _units(g2=10.0)), _model(n)
    worst = _model(_one_plant(peak=40.0))
    # `worst` is one unit both ways: 90 %; `many` 99.63 % in units, and all twenty units of 2 MW are needed as one here: 12 %.
    weak = _model(_one_plant(peak=40.0), _units(g2=2.0))
    models = {2030: worst, 2035: many}
    got = AV.period_metric(models, target=0.85, as_one={2030: worst, 2035: weak})
    assert got["period"] == 2030 and got["meets_target"] is None
    assert got["undecided"].startswith("In 2035: ")
    assert AV.period_metric(models, target=0.85, as_one={2030: worst, 2035: one})[
        "meets_target"
    ]


def test_no_known_size_leaves_the_diagram_as_it_was():
    n = T.build("eh_microgrid") if hasattr(T, "build") else T.BUILDERS["eh_microgrid"]()
    plain, asked = rbd.template_rbd(n), rbd.template_rbd(n, units=_units())
    assert rbd.rbd_table(plain) == rbd.rbd_table(asked)


def test_a_saved_group_or_window_of_the_generator_means_all_its_units():
    """The import (1 %) and `g2` (10 %) share a cause: with it, all units and the import are out."""
    from services.adequacy import common_cause as cc

    n = _one_plant(grid=True)
    group = (cc.CommonCauseGroup("Gas", "gas_supply", ("g2", "import"), 0.2),)
    split = _model(n, _units(g2=10.0))
    _, (event,) = cc.split_tree(split, group)
    assert event.members == (*(f"g2, unit {i}" for i in range(1, 5)), "import")
    with pytest.raises(cc.CommonCauseError, match="“g3”"):
        cc.split_tree(
            split, (cc.CommonCauseGroup("Gas", "gas_supply", ("g3", "import"), 0.2),)
        )


def test_the_failure_table_has_a_row_per_unit_and_no_single_point_where_others_carry_on():
    from services.adequacy.fmea_sweep_runner import build_fmeca_payload
    from services.adequacy.ram_inputs import Window

    n = _one_plant()
    cfg = SimpleNamespace(voll=5000.0)
    whole = build_fmeca_payload(n, cfg, sweep_record=None)
    split = build_fmeca_payload(
        n,
        cfg,
        sweep_record=None,
        units=_units(g2=10.0),
        windows=(Window("g2", 0, 100),),
    )
    assert "g2" in whole["spofs"] and not any(
        "g2" in s and "unit" in s for s in split["spofs"]
    )
    rows = [r for r in split["rows"] if r["name"].startswith("g2, unit")]
    assert len(rows) == 4
    assert {r["sweep_criticality_basis"] for r in rows} == {
        "measured for the whole generator, not for one unit"
    }
    # The window takes every unit out, so nothing feeds the site for its 100 hours.
    lost = split["system_availability"] - split["maintenance"]["availability"]
    assert lost == pytest.approx(split["system_availability"] * 100 / 8760, rel=1e-6)


def test_the_floor_row_says_that_joint_failures_are_not_counted():
    n = _one_plant(grid=True)
    for units, said in ((_units(g2=10.0), True), (None, False)):
        ex = X.constraints_out(_model(n, units), n.generators.index, 0.995, "r1")
        assert (
            "failing together are not counted yet" in X.floor_row(ex["rows"])["source"]
        ) is said


@pytest.mark.parametrize(
    ("counted", "now", "because"),
    [
        ("g2=10", "g2=10", []),
        ("g2=10", "g2=20", ["pin:unit_sizes"]),
        ("g2=10", "", ["pin:unit_sizes"]),
        (None, "g2=10", ["solve_rules"]),  # from before the units were counted
        (None, "", []),
    ],
)
def test_a_stored_reliability_result_goes_out_of_date_with_the_unit_sizes(
    counted, now, because
):
    from services.study_chain import record as R

    rec = R.build_record(
        "ram",
        status=R.DONE,
        ledger=[],
        records={},
        network_fingerprint="fp",
        unit_sizes=counted,
    )
    assert ("unit_sizes" in rec["inputs"]) is (counted is not None)
    rows = R.evaluate({"ram": rec}, [], network_fingerprint="fp", unit_sizes=now)
    row = next(r for r in rows if r["stage"] == "ram")
    assert [b for b in row["stale_because"] if not b.startswith("upstream")] == because


def test_the_pin_names_every_known_size_and_a_size_that_cannot_be_used():
    from services.adequacy.unit_sizes import pin

    n = _one_plant()
    assert pin(n, _units()) == "" and pin(n, _units(g2=10.0)) == "g2=10"
    assert "above 0" in pin(n, _units(g2=-1.0))


@pytest.mark.parametrize(
    "bus, carrier, profile, shares",
    [
        ("upstream", "wind", None, False),
        ("same", "wind", None, True),  # one link or transformer behind the bus
        ("upstream", "gas", None, True),  # one gas line
        ("same", "gas", 0.4, False),  # variable output has no part in the diagram
    ],
)
def test_a_result_from_before_the_group_rule_goes_out_of_date(
    bus, carrier, profile, shares
):
    """Two generators behind one shared path gave no supply when one stopped; now the others still give theirs."""
    from services.adequacy.unit_sizes import SHARED_PATH_RULE, pin

    n = _one_plant()
    own = n.generators.at["g2", "bus"]
    n.generators.loc["g2", "carrier"] = "gas"
    n.add("Bus", "elsewhere", carrier="AC")
    n.add(
        "Generator",
        "g3",
        bus=own if bus == "same" else "elsewhere",
        carrier=carrier,
        p_nom=10.0,
        **({} if profile is None else {"p_max_pu": [profile] * len(n.snapshots)}),
    )
    others = [g for g in n.generators.index if g not in ("g2", "g3")]
    n.remove("Generator", others)
    assert pin(n, _units()) == (SHARED_PATH_RULE if shares else "")
    assert pin(n, _units(g2=10.0)) == "g2=10" + (
        f";{SHARED_PATH_RULE}" if shares else ""
    )


# ── A group behind one path hands on what runs ──────────────────────────────


def _c(name, q, mw):
    return rbd.Component(name, q=q, mttr_hours=24.0, capacity_mw=mw)


def _group(units, path_q, most=None):
    pool = rbd.shared_path("units", units, sum(u.capacity_mw for u in units))
    path = _c("path", path_q, most or pool.capacity_mw)
    return rbd.Series("group", (pool, path))


@pytest.mark.parametrize(
    "beside, demand, path_q, percent",
    [
        (20.0, 50.0, 0.0, 94.77),
        (20.0, 50.0, 0.01, 93.82),
        (10.0, 30.0, 0.0, 99.63),
    ],
)
def test_four_units_behind_one_transformer_by_hand(beside, demand, path_q, percent):
    """GK A2: 4 x 10 MW out 10 % of the time, beside a supply that never fails."""
    units = [_c(f"u{i}", 0.1, 10.0) for i in range(4)]
    root = rbd.KofN(
        "supply", (_c("sure", 0.0, beside), _group(units, path_q)), threshold_mw=demand
    )
    assert 100 * rbd.availability(root) == pytest.approx(percent, abs=0.005)


def _random_site(seed):
    """Two fuel lines over step-ups over units, a unit on its own and a standby pair."""
    import numpy as np

    r = np.random.default_rng(seed)
    made = iter(range(100))

    def leaf(mw):
        return _c(f"c{next(made)}", float(r.uniform(0.02, 0.4)), float(mw))

    def step_up():
        units = [leaf(r.integers(3, 12)) for _ in range(r.integers(1, 4))]
        whole = sum(u.capacity_mw for u in units)
        pool = rbd.shared_path(f"pool{next(made)}", units, whole * r.uniform(0.6, 1.0))
        return rbd.Series(f"s{next(made)}", (pool, leaf(whole * r.uniform(0.5, 1.2))))

    lines = []
    for _ in range(2):
        behind = [step_up() for _ in range(r.integers(1, 3))]
        whole = sum(rbd.capacity_mw(b) for b in behind)
        pool = rbd.shared_path(f"pool{next(made)}", behind, whole)
        lines.append(rbd.Series(f"line{next(made)}", (leaf(1e3), pool)))
    pair = rbd.Standby("pair", leaf(6.0), leaf(5.0), switch_failure_prob=0.1)
    supply = (*lines, leaf(8.0), pair)
    most = sum(rbd.capacity_mw(b) for b in supply)
    return rbd.KofN("supply", supply, threshold_mw=float(most * r.uniform(0.3, 0.9)))


def _given(b, down):
    """The MW of a block with the leaves ``down`` failed, written out on its own."""
    if isinstance(b, (rbd.Component, rbd.Standby)):
        return 0.0 if b.name in down else rbd.capacity_mw(b)
    kids = [_given(c, down) for c in b.children]
    if isinstance(b, rbd.KofN):
        return min(sum(kids), b.capacity_mw or 1e9)
    return min(kids)


@pytest.mark.parametrize("seed", range(12))
def test_random_sites_against_every_combination_of_outages(seed):
    import itertools

    from services.adequacy import fmeca, ram

    root = _random_site(seed)
    leaves = ram._leaves(root)
    up_of = {c.name: rbd._leaf(c) for c in leaves}
    rate = {
        c.name: (
            ram._standby_af(c) if isinstance(c, rbd.Standby) else ram._component_af(c)
        )[1]
        for c in leaves
    }
    names, total, often = list(up_of), 0.0, 0.0
    for states in itertools.product((True, False), repeat=len(names)):
        down = {x for x, s in zip(names, states) if not s}
        p = 1.0
        for x, s in zip(names, states):
            p *= up_of[x] if s else 1.0 - up_of[x]
        if _given(root, down) >= root.threshold_mw - 1e-6:
            total += p
            # Each running element whose own failure takes the site down.
            for x, s in zip(names, states):
                if s and _given(root, down | {x}) < root.threshold_mw - 1e-6:
                    often += p * rate[x] / up_of[x]
    assert rbd.availability(root) == pytest.approx(total, abs=1e-9)
    # How often it fails: the same count, state by state.
    row = ram.system_ram(root)
    assert row.mtbf_h == pytest.approx(total / often, rel=1e-6)
    # The simulation draws the same system.
    seen = rbd.simulate(root, draws=60, seed=seed).mean()
    assert seen == pytest.approx(total, abs=0.02)
    # Every cut set takes the site down, and none can do without one of its parts.
    sets, _ = fmeca.cut_sets(root, 3)
    pair = next(c for c in leaves if isinstance(c, rbd.Standby))

    def out(cut):
        down = set(cut)
        if pair.primary.name in down and (
            pair.spare.name in down or fmeca.changeover_name(pair) in down
        ):
            down.add("pair")
        return _given(root, down) < root.threshold_mw - 1e-6

    every = sorted(set(fmeca._elements(root)))
    want = []
    for size in (1, 2, 3):
        for combo in itertools.combinations(every, size):
            if out(combo) and not any(set(w) < set(combo) for w in want):
                want.append(combo)
    assert {frozenset(w) for w in want} == set(sets)


def test_a_template_whose_verdict_the_unit_sizes_alone_open():
    """The microgrid at its largest sizes: 5.3 h a year with every plant as one unit, 6.4 h
    in units of its island settings, each with a breaker of its own. A goal of 6 h is reached
    by the first count only, so it isn't decided."""
    import pathlib

    from project_templates import eh_templates as T
    from services.adequacy.unit_sizes import sources

    n = T.BUILDERS["eh_microgrid"]()
    for frame in (n.generators, n.links, n.storage_units):
        new = frame.index[frame["p_nom_extendable"].astype(bool)]
        frame.loc[new, "p_nom_opt"] = frame.loc[new, "p_nom_max"]
    units = sources(None, pathlib.Path(T.__file__).parent / "eh_microgrid")
    goal = 1 - 6.0 / 8760
    whole, split = rbd.period_rbds(n), rbd.period_rbds(n, units=units)
    assert rbd.one_unit_rbds(n, whole) is None
    before = AV.period_metric(whole, target=goal)
    after = AV.period_metric(split, target=goal, as_one=rbd.one_unit_rbds(n, split))
    assert before["meets_target"] is True
    assert (after["meets_target"], after["undecided"]) == (None, AV.JOINT_FAILURES)
    assert after["lole_hours_per_year"] == pytest.approx(6.43, abs=0.01)


# ── Units at the far end of a grid link ─────────────────────────────────────


def _blocks(b):
    return [b.name] + [x for c in rbd._children(b) for x in _blocks(c)]


def _engine(n, name, bus):
    n.add("Generator", name, bus=bus, p_nom=10.0, carrier="gas")
    n.generators.loc[name, ["outage_rate_value", "outage_rate_basis", "mttr_hours"]] = [
        0.1,
        "FOR",
        24.0,
    ]


def test_two_engines_behind_one_grid_link_give_what_runs():
    """15 MW from `g2` (10 MW) and two engines of 10 MW behind the import (out 1 %): with `g2` one engine is enough,
    without it both must run. 0.9 * 0.99 * 0.99 + 0.1 * 0.99 * 0.81 = 96.228 %."""
    n = _site({2030: 15.0})
    n.remove("Generator", ["old", "grid_supply"])
    _engine(n, "e1", "grid")
    _engine(n, "e2", "grid")
    root = _model(n).root
    assert "Upstream of import" in _blocks(root)
    assert rbd.availability(root) == pytest.approx(0.96228)


def test_the_same_engines_on_two_buses_share_no_link():
    """Each engine behind its own link: any two of three supplies. 0.9 * (0.891^2 + 2 * 0.891 * 0.109) + 0.1 * 0.891^2."""
    n = _site({2030: 15.0})
    n.remove("Generator", ["old", "grid_supply"])
    n.add("Bus", "far", v_nom=11.0, carrier="AC")
    n.add("Link", "import 2", bus0="far", bus1="mv", p_nom=30.0)
    same = [
        "outage_rate_value", "outage_rate_basis", "mttr_hours", "eh_role"
    ]  # fmt: skip
    n.links.loc["import 2", same] = n.links.loc["import", same]
    _engine(n, "e1", "grid")
    _engine(n, "e2", "far")
    root = _model(n).root
    assert not [b for b in _blocks(root) if b.startswith("Upstream of")]
    assert rbd.availability(root) == pytest.approx(0.9686952, abs=1e-7)


def test_a_grid_link_without_units_behind_it_keeps_its_figure():
    """20 MW: the import (99 %), else both units (81 %). 1 - 0.01 * 0.19 = 99.81 %."""
    root = _model(_site({2030: 20.0})).root
    assert not [b for b in _blocks(root) if b.startswith("Upstream of")]
    assert rbd.availability(root) == pytest.approx(0.9981)


def _engines_only(peak):
    """The site without units of its own: two engines of 10 MW behind the import."""
    n = _site({2030: peak})
    n.remove("Generator", ["old", "g2", "grid_supply"])
    _engine(n, "e1", "grid")
    _engine(n, "e2", "grid")
    return n


def _second_link(n, to="mv", mw=20.0):
    same = ["outage_rate_value", "outage_rate_basis", "mttr_hours"]
    n.add("Link", "import 2", bus0="grid", bus1=to, p_nom=mw)
    n.links.loc["import 2", same] = n.links.loc["import", same]
    n.links.loc["import 2", "eh_role"] = "grid_import" if to == "mv" else ""


def _said(m, bus):
    return [r["note"] for r in m.not_credited if r["name"] == bus]


def test_the_load_on_the_far_bus_comes_off_first():
    """5 MW are needed beside the engines: of 20 MW 15 reach the site, of 10 only 5. Both run 81 %, the link 99 %."""
    n = _engines_only(12.0)
    n.add("Load", "village", bus="grid", p_set=5.0)
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.81)
    assert "5 MW of load on their bus" in _said(m, "grid")[0]
    n.loads.loc["servers", "p_set"] = 0.0
    n.loads_t.p_set["servers"] = 5.0  # one engine is enough for 5 + 5 MW
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.99)
    n.loads.loc["village", "p_set"] = 5.1
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)
    n.loads.loc["village", "active"] = False
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.99)
    assert _said(m, "grid") == []


def test_two_links_from_one_bus_share_its_engines():
    """20 MW of engines and two links of 20 MW give 20 MW, not 40. Both engines (81 %) and one of two links (99.99 %)."""
    n = _engines_only(20.0)
    n.links.loc["import", "p_nom"] = 20.0
    _second_link(n)
    m = _model(n)
    assert rbd.capacity_mw(m.root.children[0].children[0]) == pytest.approx(20.0)
    assert rbd.availability(m.root) == pytest.approx(0.81 * 0.9999)
    assert _said(m, "grid") == []
    n.loads_t.p_set["servers"] = 21.0
    assert rbd.availability(_model(n).root) == 0.0


def test_two_links_that_only_together_carry_the_load_are_both_needed():
    n = _engines_only(20.0)
    n.links.loc["import", "p_nom"] = 12.0
    _second_link(n, mw=12.0)
    assert rbd.availability(_model(n).root) == pytest.approx(0.81 * 0.99**2)


@pytest.mark.parametrize("kind", ["Link", "Line"])
def test_a_branch_to_another_site_takes_its_share_first(kind):
    """Another branch can carry 12 of the 20 MW away: 8 MW are sure to reach the site, and only with both engines."""
    n = _engines_only(8.0)
    n.add("Bus", "next site", v_nom=11.0, carrier="AC")
    if kind == "Link":
        _second_link(n, to="next site", mw=12.0)
        n.links.loc["import 2", ["outage_rate_value", "mttr_hours"]] = [0.01, 24.0]
    else:
        n.add("Line", "away", bus0="next site", bus1="grid", x=0.1, s_nom=12.0)
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.81)
    assert "12 MW that can leave by other branches" in _said(m, "grid")[0]
    frame = n.links if kind == "Link" else n.lines
    frame.loc["import 2" if kind == "Link" else "away", "active"] = False
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.99)
    assert _said(m, "grid") == []


def test_nothing_left_for_the_site_is_said_and_gives_no_supply():
    n = _engines_only(5.0)
    n.add("Load", "town", bus="grid", p_set=20.0)
    with pytest.raises(rbd.NoDiagram):
        _model(n)
    n.add("Generator", "own", bus="mv", p_nom=10.0, carrier="gas")
    n.generators.loc[
        "own", ["outage_rate_value", "outage_rate_basis", "mttr_hours"]
    ] = [0.1, "FOR", 24.0]
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.9)
    assert "20 MW of load on their bus" in _said(m, "grid")[0]


def test_the_links_losses_come_off_what_the_engines_give():
    """20 MW at 90 % are 18 MW at the site."""
    n = _engines_only(18.0)
    n.links.loc["import", "efficiency"] = 0.9
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)
    n.loads_t.p_set["servers"] = 18.1
    assert rbd.availability(_model(n).root) == 0.0
    n.remove("Generator", "e2")
    n.loads_t.p_set["servers"] = 9.0
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.9)
    n.loads_t.p_set["servers"] = 9.1
    assert rbd.availability(_model(n).root) == 0.0


def test_wind_behind_the_link_gives_nothing_and_a_unit_counts_what_it_has():
    n = _engines_only(12.0)
    n.generators.loc["e2", "p_max_pu"] = 0.2  # 10 + 2 MW
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)
    n.generators_t.p_max_pu["e2"] = [1.0] * (len(n.snapshots) - 1) + [0.9]
    m = _model(n)
    assert rbd.availability(m.root) == 0.0
    assert "variable" in _said(m, "e2")[0]


def test_a_bus_with_needs_of_its_own_agrees_in_every_way_of_counting():
    """The table, the frequency, the simulation and the cut sets read the same share."""
    from services.adequacy import fmeca, ram

    n = _engines_only(12.0)
    n.add("Load", "village", bus="grid", p_set=5.0)
    _engine(n, "e3", "grid")  # 30 MW less 5: any two of three carry 12
    root = _model(n).root
    a = 0.99 * (0.9**3 + 3 * 0.9**2 * 0.1)
    assert rbd.availability(root) == pytest.approx(a)
    assert ram.system_ram(root).inherent == pytest.approx(a)
    assert rbd.cross_check(root, draws=200, hours=8760, seed=1).agrees
    rows = {r["name"]: r["rule"] for r in rbd.rbd_table(root)}
    assert (
        rows["Upstream of import"]
        == "gives what its running units can after 5 MW on their side"
    )
    cuts = {frozenset(c) for c in fmeca.minimal_cut_sets(root, 2)}
    pairs = {frozenset(p) for p in (("e1", "e2"), ("e1", "e3"), ("e2", "e3"))}
    assert pairs | {frozenset({"import"}), frozenset({"feeder"})} == cuts


def test_the_lowest_hour_of_the_link_itself_counts():
    """20 MW, but half of it in one hour: two engines of 20 MW behind it give 10 MW, not 20."""
    n = _engines_only(10.0)
    n.links.loc["import", "p_nom"] = 20.0
    n.generators.loc[["e1", "e2"], "p_nom"] = 20.0
    n.links_t.p_max_pu["import"] = [1.0] * (len(n.snapshots) - 1) + [0.5]
    m = _model(n)
    assert rbd.capacity_mw(m.root.children[0].children[0]) == pytest.approx(10.0)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.99)
    assert (
        _said(m, "import")[0]
        == "its lowest hourly limit decides, not its size: 10 of 20 MW"
    )
    n.loads_t.p_set["servers"] = 10.1
    assert rbd.availability(_model(n).root) == 0.0


def test_the_links_limit_is_named_only_where_it_decides():
    """The engines have 20 MW and the link still carries 24 of its 30."""
    n = _engines_only(20.0)
    n.links.loc["import", ["p_nom", "p_max_pu"]] = [30.0, 0.8]
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.81)
    assert _said(m, "import") == []


def test_a_link_drawn_the_other_way_brings_what_it_can_run_backwards():
    n = _engines_only(10.0)
    n.links.loc["import", ["bus0", "bus1", "p_nom"]] = ["mv", "grid", 20.0]
    with pytest.raises(rbd.NoDiagram):
        _model(n)  # it only runs away from the site
    n.links.loc["import", "p_min_pu"] = -1.0
    n.links_t.p_min_pu["import"] = [-1.0] * (len(n.snapshots) - 1) + [-0.5]
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.99)
    n.loads_t.p_set["servers"] = 10.1
    assert rbd.availability(_model(n).root) == 0.0


def test_a_link_out_of_service_or_shut_in_one_hour_brings_nothing():
    n = _engines_only(10.0)
    n.links_t.p_max_pu["import"] = [1.0] * (len(n.snapshots) - 1) + [0.0]
    with pytest.raises(rbd.NoDiagram):
        _model(n)
    n.links_t.p_max_pu = n.links_t.p_max_pu.drop(columns="import")
    n.links.loc["import", "active"] = False
    with pytest.raises(rbd.NoDiagram):
        _model(n)


def test_a_link_shut_in_one_hour_is_no_other_branch():
    """The second import carries nothing sure, and takes nothing from the first: it leads to the site too."""
    n = _engines_only(20.0)
    n.links.loc["import", "p_nom"] = 20.0
    _second_link(n)
    n.links_t.p_max_pu["import 2"] = [1.0] * (len(n.snapshots) - 1) + [0.0]
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.81)
    assert _said(m, "grid") == []


def test_a_link_that_can_run_backwards_out_of_the_far_bus_takes_its_share():
    n = _engines_only(8.0)
    n.add("Bus", "next site", v_nom=11.0, carrier="AC")
    n.add("Link", "tie", bus0="next site", bus1="grid", p_nom=12.0)
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.99)
    n.links.loc["tie", "p_min_pu"] = -1.0
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)


def test_a_plain_group_of_units_stays_all_or_nothing_inside_a_shared_path():
    """Two of two for 20 MW: one of them running gives nothing, not 10."""
    units = tuple(rbd.Component(x, 0.1, 24.0, 10.0, "entered") for x in "ab")
    both = rbd.KofN("both", units, k=2, capacity_mw=20.0)
    one = rbd.Component("c", 0.1, 24.0, 10.0, "entered")
    root = rbd.KofN("site", (both, one), threshold_mw=10.0)
    assert rbd.availability(root) == pytest.approx(1 - 0.1 * (1 - 0.81))
    part = rbd.shared_path("part", units, 20.0)
    any_one = rbd.KofN("one path", (part, one), k=1)
    assert rbd.availability(any_one) == pytest.approx(1 - 0.1 * (1 - 0.81))


def test_a_shared_path_without_its_mw_is_refused():
    units = tuple(rbd.Component(x, 0.1, 24.0, 10.0, "entered") for x in "ab")
    with pytest.raises(ValueError, match="needs a threshold and a capacity"):
        rbd.validate(rbd.KofN("p", units, k=1, capacity_mw=10.0, partial=True))


def test_wind_alone_behind_its_transformer_gives_no_block():
    n = _engines_only(8.0)
    n.add("Bus", "park", v_nom=0.69, carrier="AC")
    n.add("Transformer", "park tr", bus0="park", bus1="mv", s_nom=10.0, x=0.06)
    n.add("Generator", "wind", bus="park", p_nom=10.0, carrier="wind")
    n.generators_t.p_max_pu["wind"] = [1.0] * (len(n.snapshots) - 1) + [0.9]
    m = _model(n)
    assert m.assumptions["explicit_step_ups"] == []
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.99)


def test_only_the_years_in_which_the_link_is_there_count():
    """4 MW in 2030, before the link is built, are not its limit. Once it is there in 2030 too, they are."""
    n = _site({2030: 10.0, 2035: 10.0})
    n.remove("Generator", ["old", "g2", "grid_supply"])
    _engine(n, "e1", "grid")
    _engine(n, "e2", "grid")
    before = n.snapshots.get_level_values(0) == 2030
    n.links.loc["import", ["p_nom", "build_year", "lifetime"]] = [20.0, 2035, 30.0]
    n.links_t.p_max_pu["import"] = [0.2 if b else 1.0 for b in before]

    def whole():
        return rbd.availability(rbd.template_rbd(n, balance_of_plant=False).root)

    assert whole() == pytest.approx(0.99 * 0.99)
    n.links.loc["import", "build_year"] = 2030
    assert whole() == 0.0
    # Each period's own diagram reads its own limit.
    each = rbd.period_rbds(n, balance_of_plant=False)
    assert rbd.availability(each[2030].root) == 0.0
    assert rbd.availability(each[2035].root) == pytest.approx(0.99 * 0.99)


@pytest.mark.parametrize(
    ("change", "old"),
    [
        (lambda n: None, False),
        (lambda n: n.links.__setitem__("p_max_pu", 0.9), True),
        (lambda n: n.links.__setitem__("p_min_pu", -1.0), True),
        (lambda n: n.links.__setitem__("active", False), True),
        (lambda n: n.add("Load", "village", bus="grid", p_set=1.0), True),
        (lambda n: _second_link(n), True),
        (lambda n: n.links.__setitem__("eh_role", ""), False),
    ],
)
def test_a_result_from_before_reads_out_of_date_where_the_link_counts_otherwise(
    change, old
):
    from services.adequacy.unit_sizes import SHARED_PATH_RULE, pin

    n = _engines_only(5.0)
    n.remove("Generator", "e2")
    change(n)
    assert pin(n, _units()) == (SHARED_PATH_RULE if old else "")


@pytest.mark.parametrize("way", ["away", "elsewhere"])
def test_an_import_link_that_brings_the_site_nothing_is_left_out(way):
    """One runs only away from the site, one ends at the neighbour's: engines behind them are no supply here."""
    n = _engines_only(10.0)
    n.add("Bus", "far", v_nom=11.0, carrier="AC")
    _engine(n, "e3", "far")
    _second_link(n)
    end = "mv" if way == "away" else "neighbour"
    if way == "elsewhere":
        n.add("Bus", "neighbour", v_nom=11.0, carrier="AC")
        n.links.loc["import 2", "p_min_pu"] = -1.0
    n.links.loc["import 2", ["bus0", "bus1"]] = [end, "far"]
    m = _model(n)
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.99)
    assert "e3" not in _names(m)
    assert _said(m, "import 2") == []


def test_losses_count_for_the_link_its_units_and_their_own_bus():
    n = _engines_only(18.0)
    n.links.loc["import", ["p_nom", "efficiency"]] = [20.0, 0.9]
    n.generators.loc[["e1", "e2"], "p_nom"] = 40.0
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.99)
    n.loads_t.p_set["servers"] = 18.1  # the link brings 18 MW at most
    assert rbd.availability(_model(n).root) == 0.0

    n = _engines_only(8.0)
    n.links.loc["import", ["p_nom", "efficiency"]] = [40.0, 0.5]
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)  # 5 MW each
    n.add("Load", "village", bus="grid", p_set=10.0)
    n.loads_t.p_set["servers"] = 5.0  # half of the 10 MW that are left
    assert rbd.availability(_model(n).root) == pytest.approx(0.99 * 0.81)
    n.loads_t.p_set["servers"] = 5.1
    assert rbd.availability(_model(n).root) == 0.0


@pytest.mark.parametrize("backwards", [False, True])
def test_engines_behind_an_import_link_from_a_lower_voltage_count_once(backwards):
    """Their bus reads as a step-up too; as an import link it is counted already."""
    n = _engines_only(20.0)
    n.buses.loc["grid", "v_nom"] = 0.69
    if backwards:
        n.links.loc["import", ["bus0", "bus1", "p_min_pu"]] = ["mv", "grid", -1.0]
    m = _model(n)
    assert _names(m).count("e1") == 1
    assert rbd.availability(m.root) == pytest.approx(0.99 * 0.81)
    n.loads_t.p_set["servers"] = 21.0
    assert rbd.availability(_model(n).root) == 0.0
    assert not [r for r in _model(n).not_credited if r["name"] in ("e1", "e2")]


def test_what_the_links_worst_hour_takes_away_is_listed_in_mw():
    n = _engines_only(20.0)
    n.links.loc["import", "p_nom"] = 12.0
    _second_link(n, mw=12.0)
    n.links.loc["import 2", "p_max_pu"] = 0.25
    m = _model(n)
    lost = {r["name"]: r["capacity_mw"] for r in m.not_credited}
    assert lost == {"import 2": pytest.approx(9.0)}
    n.links.loc["import 2", "p_max_pu"] = 0.0
    assert "import 2" not in _names(_model(n))


def _in_parts(units, need_mw):
    """Units of 1 MW behind a way in that can bring any part of their sum."""
    way = rbd.KofN(
        "way in", units, threshold_mw=need_mw, partial=True, capacity_mw=len(units)
    )
    return rbd.KofN("site", (way,), threshold_mw=need_mw)


@pytest.mark.parametrize(("units", "left_out"), [(12, False), (13, True)])
def test_cut_sets_say_when_a_wide_block_was_not_walked_to_the_end(units, left_out):
    """Any three failures of 12 units are a cut set and no larger one is smallest;
    above 12 units only the first three sizes are walked, so more may be left out."""
    from services.adequacy import fmeca

    root = _in_parts(
        tuple(rbd.Component(f"u{i}", 0.1, 10.0, 1.0) for i in range(units)),
        units - 2.0,
    )
    sets, more = fmeca.cut_sets(root, 3)
    assert {len(s) for s in sets} == {3}
    assert len(sets) == math.comb(units, 3)
    assert more is left_out
    assert fmeca.cut_sets(root, units)[1] is False  # every size was asked for


def test_a_changeover_that_cannot_fail_is_in_no_cut_set():
    from services.adequacy import fmeca

    def sets(switch):
        pair = rbd.Standby(
            "pair",
            rbd.Component("p", 0.1, 10.0, 1.0),
            rbd.Component("s", 0.1, 10.0, 1.0),
            switch_failure_prob=switch,
            capacity_mw=1.0,
        )
        other = rbd.Component("u", 0.1, 10.0, 1.0)
        return set(fmeca.cut_sets(_in_parts((pair, other), 2.0), 3)[0])

    down = {frozenset({"u"}), frozenset({"p", "s"})}
    assert sets(0.0) == down
    assert sets(0.1) == down | {
        frozenset({"p", fmeca.changeover_name(rbd.Standby("pair", None, None))})
    }


def test_units_of_a_low_voltage_site_share_no_step_up_transformer():
    n = _one_plant()
    n.buses.loc[["mv", "it"], "v_nom"] = 0.69
    m = rbd.template_rbd(n, units=_units(g2=10.0))
    names = [c.name for c in rbd.components(m.root)]
    assert not [x for x in names if "step-up" in x]
    assert not [r for r in rbd.rbd_table(m.root) if r["name"] == "g2"]


def test_two_generators_behind_their_own_transformer_give_what_runs():
    """10 MW each behind one transformer: both carry 20 MW in 81 % of the time, either one 10 MW in 99 %."""
    n = _one_plant(p_nom=0.0, peak=20.0)
    n.add("Bus", "lv", v_nom=0.69)
    n.add("Transformer", "tr", bus0="lv", bus1="mv", s_nom=30.0, x=0.1)
    data = ["outage_rate_value", "outage_rate_basis", "mttr_hours"]
    n.transformers.loc["tr", data] = [0.01, "FOR", 24.0]
    _engine(n, "e1", "lv")
    _engine(n, "e2", "lv")

    def up(peak):
        n.loads_t.p_set["servers"] = peak
        m = _model(n)
        tr = next(c for c in rbd.components(m.root) if c.name == "tr")
        assert {"e1", "e2"} <= set(_names(m))
        return rbd.availability(m.root) / (1.0 - tr.q)

    assert up(20.0) == pytest.approx(0.81)
    assert up(10.0) == pytest.approx(0.99)


def test_a_block_that_gives_part_must_state_what_it_can_give():
    unit = rbd.Component("u", 0.1, 10.0, 5.0)
    with pytest.raises(ValueError, match="threshold and a capacity"):
        rbd.validate(rbd.KofN("b", (unit,), threshold_mw=5.0, partial=True))
