"""In a ring of lines power splits by impedance, and the reserve margin counts no more than that (issue 09).

By hand: 200 MW at “a”, the load at “b”, a 10 MW line a–b and two of 100 MW a–c and c–b, all of one impedance. The
direct way has half the impedance of the other one, so it takes two thirds: with 10 MW on it 15 MW arrive.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest
from scipy.optimize import linprog

from services.adequacy.report import reserve_margin_payload
from services.solver import adequacy, built_rings, solve_rules
from services.solver.adequacy import reserve_margin_facts
from services.solver_service import _wrap_with_reserve_margin
from services.validation_service import _check_reserve_margin
from tests.test_margin_import_cap import _cfg, _outage
from tests.test_margin_reach import _firm


def _ring(direct=10.0, load=100.0, *, x=0.1, hours=4, **line):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", ["a", "b", "c"], carrier="AC", v_nom=110.0)
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "unit", bus="a", carrier="gas", p_nom=200.0, marginal_cost=1.0)
    _outage(n, "generators", "unit", 0.0)
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=direct, x=x, r=0.01, **line)
    n.add("Line", "ac", bus0="a", bus1="c", s_nom=100.0, x=0.1, r=0.01)
    n.add("Line", "cb", bus0="c", bus1="b", s_nom=100.0, x=0.1, r=0.01)
    return n


def _pair(x2=0.2, *, s1=30.0, s2=30.0, **second):
    """Two transformers side by side, 200 MW behind them."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "a", carrier="AC", v_nom=110.0)
    n.add("Bus", "b", carrier="AC", v_nom=20.0)
    n.add("Load", "l", bus="b", p_set=40.0)
    n.add("Generator", "unit", bus="a", carrier="gas", p_nom=200.0, marginal_cost=1.0)
    _outage(n, "generators", "unit", 0.0)
    n.add("Transformer", "t1", bus0="a", bus1="b", s_nom=s1, x=0.1, r=0.001)
    n.add("Transformer", "t2", bus0="a", bus1="b", s_nom=s2, x=x2, r=0.001, **second)
    return n


def test_the_ring_by_hand():
    assert _firm(_ring()) == pytest.approx(15.0)
    assert _firm(_ring(x=0.2)) == pytest.approx(
        20.0
    )  # as long as the other way: half each
    assert _firm(_ring(direct=300.0)) == pytest.approx(
        200.0
    )  # 100 the other way, so 200 direct; there are 200


def test_two_transformers_by_hand():
    assert _firm(_pair()) == pytest.approx(45.0)  # 30 + 15
    assert _firm(_pair(0.1)) == pytest.approx(60.0)
    # x is on each one's own size: 30 MW at 0.1 and 60 MW at 0.1 share by size.
    assert _firm(_pair(0.1, s2=60.0)) == pytest.approx(90.0)


def test_a_line_in_a_bigger_ring_part_binds_through_its_neighbours():
    """Two rings that share c–b. The weak line lies in the second one only and holds the first one back too."""
    n = _ring(direct=1e3)
    n.lines["s_nom"] = 1e3
    n.add("Bus", "d", carrier="AC", v_nom=110.0)
    n.add("Line", "cd", bus0="c", bus1="d", s_nom=5.0, x=0.1, r=0.01)
    n.add("Line", "db", bus0="d", bus1="b", s_nom=1e3, x=0.1, r=0.01)
    # c–b beside c–d–b: 2/3 and 1/3. That is 2/3 of an impedance, so a–c–… takes 0.1 / (0.1 + 0.1667) = 3/8.
    assert _firm(n) == pytest.approx(min(200.0, 5.0 / (3 / 8 / 3)))


def test_a_strong_link_beside_a_line_of_the_ring_does_not_free_the_line():
    n = _ring()
    n.add("Link", "tie", bus0="a", bus1="c", p_nom=1e4, p_min_pu=-1.0, carrier="AC")
    # The Link carries any amount to c, and a–c may even run back: a–b 10 MW, and x·ab = x·ac + x·cb.
    # c–b can carry its 100 MW with 90 MW running c–a over the line: 110 MW.
    assert _firm(n) == pytest.approx(110.0)


def test_a_line_that_is_shut_is_an_open_switch():
    n = _ring()
    n.lines_t.s_max_pu = pd.DataFrame({"ab": [0.0] * 4}, index=n.snapshots)
    assert _firm(n) == pytest.approx(100.0)
    n.lines_t.s_max_pu = pd.DataFrame({"ab": [0.0, 1.0, 0.0, 0.0]}, index=n.snapshots)
    assert _firm(n) == pytest.approx(15.0)  # the hour in which it is there decides


def test_hours_that_differ_only_inside_a_ring_are_told_apart():
    """The two other lines can carry everything. The weak one still decides, in the hours in which it is there."""
    n = _ring()
    n.lines.loc[["ac", "cb"], "s_nom"] = 1e4
    n.lines_t.s_max_pu = pd.DataFrame({"ab": [0.0, 0.0, 1.0, 0.0]}, index=n.snapshots)
    assert _firm(n) == pytest.approx(15.0)


def test_a_ring_that_can_bind_in_a_later_hour_only_is_told_apart():
    """The same lines are open in every hour. In the third the weak one is down to 10 MW."""
    n = _ring(direct=1e4)
    n.lines.loc[["ac", "cb"], "s_nom"] = 1e4
    n.lines_t.s_max_pu = pd.DataFrame({"ab": [1.0, 1.0, 1e-3, 1.0]}, index=n.snapshots)
    assert _firm(n) == pytest.approx(15.0)


def test_a_line_of_a_ring_between_buses_that_a_strong_link_joins_is_told_apart():
    """The Link carries any amount to “c”, so a–c only limits how far a–b and c–b can differ: 10 MW on a–b, and on
    c–b 10 MW and what a–c can carry the other way."""
    n = _ring()
    n.lines.at["cb", "s_nom"] = 1e4
    n.add("Link", "tie", bus0="a", bus1="c", p_nom=1e4, p_min_pu=-1.0, carrier="AC")
    n.lines_t.s_max_pu = pd.DataFrame({"ac": [1.0, 1.0, 0.05, 1.0]}, index=n.snapshots)
    assert _firm(n) == pytest.approx(25.0)


def test_a_load_that_moves_inside_a_ring_is_told_apart():
    """To “c” a third goes over the weak line, to “b” two thirds: 30 MW and 15 MW."""
    n = _ring()
    n.lines.loc[["ac", "cb"], "s_nom"] = 1e4
    n.add("Load", "at_c", bus="c")
    n.loads_t.p_set = pd.DataFrame(
        {"l": [0.0, 0.0, 100.0, 0.0], "at_c": [100.0, 100.0, 0.0, 100.0]},
        index=n.snapshots,
    )
    assert _firm(n) == pytest.approx(15.0)


def test_a_dc_ring_splits_by_resistance():
    n = _ring()
    n.buses["carrier"] = "DC"
    n.lines["r"] = [0.1, 0.05, 0.05]  # by reactance it would be 15
    n.add("Bus", ["plant", "site"], carrier="AC")
    for a, b in (("plant", "a"), ("b", "site")):
        n.add("Link", f"{a}_{b}", bus0=a, bus1=b, p_nom=500.0, carrier="AC")
    n.generators.at["unit", "bus"], n.loads.at["l", "bus"] = "plant", "site"
    assert _firm(n) == pytest.approx(20.0)


def _angles(n, k=0) -> float:
    """The factor of hour ``k`` from voltage angles at the buses: nothing here is shared with the margin."""
    m, big = n.copy(), 1e4
    m.calculate_dependent_values()
    buses = list(m.buses.index)
    branches = [
        (b, r) for c in ("lines", "transformers") for b, r in getattr(m, c).iterrows()
    ]
    gens, cols = list(m.generators.index), len(buses) + len(m.generators) + 1
    cost = np.zeros(cols)
    cost[-1] = -1.0
    eq, ub, rhs = np.zeros((len(buses), cols)), [], []
    for _name, r in branches:
        i, j = buses.index(r.bus0), buses.index(r.bus1)
        flow = np.zeros(cols)
        flow[i], flow[j] = 1.0 / r.x_pu_eff, -1.0 / r.x_pu_eff
        eq[i] += flow
        eq[j] -= flow
        ub += [flow, -flow]
        rhs += [r.s_nom, r.s_nom]
    for g, name in enumerate(gens):
        eq[buses.index(m.generators.at[name, "bus"]), len(buses) + g] -= 1.0
    loads = m.get_switchable_as_dense("Load", "p_set").iloc[k]
    for name, mw in loads.items():
        eq[buses.index(m.loads.at[name, "bus"]), -1] += mw
    bounds = (
        [(-big, big)] * len(buses) + [(0, p) for p in m.generators.p_nom] + [(0, None)]
    )
    res = linprog(
        cost,
        A_ub=np.array(ub),
        b_ub=rhs,
        A_eq=eq,
        b_eq=np.zeros(len(buses)),
        bounds=bounds,
    )
    assert res.status == 0
    return float(res.x[-1])


def _mesh(rng, buses=6, extra=5):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    names = [f"b{i}" for i in range(buses)]
    n.add("Bus", names, carrier="AC", v_nom=110.0)
    pairs = [(int(rng.integers(i)), i) for i in range(1, buses)]
    pairs += [tuple(rng.choice(buses, 2, replace=False)) for _ in range(extra)]
    for k, (i, j) in enumerate(pairs):
        mw = float(rng.choice([5.0, 20.0, 60.0, 500.0]))
        ends = {"bus0": names[i], "bus1": names[j], "s_nom": mw}
        if rng.random() < 0.3:
            n.add(
                "Transformer",
                f"t{k}",
                **ends,
                x=float(rng.uniform(0.05, 0.2)),
                r=0.001,
                tap_ratio=float(rng.choice([1.0, 1.05])),
            )
        else:
            n.add("Line", f"l{k}", **ends, x=float(rng.uniform(5.0, 40.0)), r=0.5)
    for i in rng.choice(buses, 3, replace=False):
        n.add("Load", f"d{i}", bus=names[i], p_set=float(rng.uniform(5, 40)))
    for i in rng.choice(buses, 3, replace=False):
        n.add(
            "Generator",
            f"g{i}",
            bus=names[i],
            carrier="gas",
            p_nom=float(rng.uniform(10, 80)),
            marginal_cost=float(rng.uniform(1, 9)),
        )
        _outage(n, "generators", f"g{i}", 0.0)
    return n


@pytest.mark.parametrize("seed", range(60))
def test_random_meshes_give_what_voltage_angles_give(seed):
    n = _mesh(np.random.default_rng(seed))
    peak = float(n.loads.p_set.sum())
    assert _firm(n) == pytest.approx(_angles(n) * peak, rel=1e-6, abs=1e-6)


@pytest.mark.parametrize("seed", range(12))
def test_pypsas_own_power_flow_and_dispatch_agree(seed):
    """At the figure the dispatch still covers the loads, and 1 % above it no longer does."""
    n = _mesh(np.random.default_rng(100 + seed))
    peak, firm = float(n.loads.p_set.sum()), _firm(n)
    n.loads["p_set"] *= firm / peak * (1 - 1e-6)
    assert n.optimize(solver_name="highs", log_to_console=False)[1] == "optimal"
    n.generators_t.p_set = n.generators_t.p
    n.lpf()
    for c in ("lines", "transformers"):
        flows = getattr(n, f"{c}_t").p0.abs()
        assert (flows <= getattr(n, c).s_nom * (1 + 1e-4) + 1e-4).all().all()
    n.loads["p_set"] *= 1.01
    assert n.optimize(solver_name="highs", log_to_console=False)[1] != "optimal"


def _solved(n, margin=0.1, peak_hours=None):
    cfg = _cfg(margin)
    cfg.prm_peak_hours = peak_hours or len(n.snapshots)
    fn = _wrap_with_reserve_margin(n, None, cfg)
    return built_rings.size(
        n,
        n.snapshots,
        lambda: n.optimize(extra_functionality=fn, solver_name="highs"),
        lambda _text: None,
    )[1]


def test_the_solve_builds_what_the_ring_leaves_open():
    n = _ring(load=60.0)
    n.add(
        "Generator",
        "new",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1e3,
    )
    _outage(n, "generators", "new", 0.0)
    _solved(n)
    assert n.generators.p_nom_opt["new"] == pytest.approx(51.0, abs=1e-3)  # 66 less 15


def test_a_load_cant_take_more_than_its_part_to_relieve_a_line():
    """c–b carries a third of what “b” takes less what “c” takes: 10 MW allow a difference of 30 MW. More taken at
    “c” would relieve it, but a load takes what it needs: 66 and 6.6 MW with the margin, so “b” lacks 29.4 MW."""
    n = _ring(direct=1e3, load=60.0)
    n.lines["s_nom"] = [1e3, 1e3, 10.0]
    n.add("Load", "at_c", bus="c", p_set=6.0)
    n.add(
        "Generator",
        "new",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1e3,
    )
    _outage(n, "generators", "new", 0.0)
    assert _solved(n) == "optimal"
    assert n.generators.p_nom_opt["new"] == pytest.approx(29.4, abs=1e-3)


def test_the_check_says_what_the_ring_lets_through():
    facts = reserve_margin_facts(_ring(), _cfg())
    assert facts["stash"]["periods"]["ALL"]["max_achievable_mw"] == pytest.approx(15.0)
    assert facts["deciding"]["ALL"]["at_limit"] == ["ab"]


def test_the_reason_says_that_power_cant_choose_its_way():
    (text,) = [
        i.message
        for i in _check_reserve_margin(_ring(), _cfg())
        if i.severity == "error"
    ]
    assert (
        "15.0 MW can reach the load, and with the margin it needs 110.0 MW, because “ab” is at its limit, where it "
        "holds back the connections beside it. In a ring, power splits by impedance and can't choose its way."
    ) in text
    n = _ring()
    n.lines["s_nom"] = [100.0, 5.0, 5.0]  # now the longer way is the weak one
    deciding = reserve_margin_facts(n, _cfg())["deciding"]["ALL"]
    assert deciding["split_by"] and set(deciding["split_by"]) <= {"ac", "cb"}
    # Two alike are full together: here the law holds nothing back.
    deciding = reserve_margin_facts(_pair(0.1), _cfg(1.0))["deciding"]["ALL"]
    assert deciding["at_limit"] and deciding["split_by"] == []
    n.lines.loc[["ac", "cb"], "active"] = False  # no ring
    assert reserve_margin_facts(n, _cfg())["deciding"]["ALL"]["split_by"] == []


def test_a_load_that_relieves_the_ring_is_not_named():
    """All power comes from “c”. A third of what “b” takes goes c–a–b, a third of what “a” takes goes c–b–a, so on a–b
    they cancel: (100 - 30) / 3 MW, and with 10 MW there it's “b” that has too much."""
    n = _ring(direct=10.0)
    n.lines.loc[["ac", "cb"], "s_nom"] = 1e3
    n.generators["bus"] = "c"
    n.add("Load", "at_a", bus="a", p_set=30.0)
    facts = reserve_margin_facts(n, _cfg())
    assert _firm(n) == pytest.approx(130.0 * 30.0 / 70.0)
    assert facts["deciding"]["ALL"]["buses"] == ["b"]


def test_a_line_on_which_supplies_pass_each_other_is_not_called_full():
    """By hand: “b” has a load of 12 MW, the ring has 0.05 on a–b and 0.1 on the two others, so of what “b” takes 0.8
    come over a–b, less 0.4 of what “c” sends. The 4 MW of a–b let 12.5 MW through, and c–b and a–c are far from full."""
    n = _ring(direct=4.0, load=12.0, x=0.05)
    n.lines.loc[["ac", "cb"], "s_nom"] = 20.0
    n.add("Load", "base", bus="a", p_set=50.0)
    n.add("Generator", "far", bus="c", carrier="gas", p_nom=15.0)
    _outage(n, "generators", "far", 0.05)
    facts = reserve_margin_facts(n, _cfg())
    deciding = facts["deciding"]["ALL"]
    assert (deciding["buses"], deciding["at_limit"], deciding["split_by"]) == (
        ["b"],
        ["ab"],
        ["ab"],
    )
    assert 0.95 * 12.5 <= deciding["reaches_mw"] <= 12.5
    (text,) = [
        i.message for i in _check_reserve_margin(n, _cfg()) if i.severity == "error"
    ]
    assert (
        "can reach the load at “b”, and with the margin it needs 13.2 MW, because “ab” is at its limit"
        in text
    )


def _arrives(n) -> float:
    """What the dispatch brings from “unit” to a load that is too large for it."""
    n.loads["p_set"] = 300.0
    n.add("Generator", "last", bus="b", p_nom=1e3, marginal_cost=1e3)
    assert n.optimize(solver_name="highs", log_to_console=False)[1] == "optimal"
    return float(n.generators_t.p["unit"].min())


@pytest.mark.parametrize("shut", [{"s_max_pu": 0.0}, {"direct": 0.0}])
def test_a_shut_line_opens_its_ring_in_the_margin_and_in_the_dispatch(shut):
    """The margin shows 100 MW, and the dispatch delivers them (E1-41)."""
    n = _ring(**shut)
    assert _firm(n) == pytest.approx(100.0)
    assert _arrives(n) == pytest.approx(100.0)


def _to_size(n, comp, name, **more):
    df = getattr(n, comp)
    df.at[name, "s_nom_extendable"] = True
    df.at[name, "capital_cost"] = 1.0
    for k, v in more.items():
        df.at[name, k] = v
    return n


def test_the_check_takes_a_line_to_be_sized_out_of_its_ring():
    """The 10 MW line can grow to 60 MW. At best 160 MW arrive; what the ring leaves of it depends on the size."""
    n = _to_size(_ring(load=80.0), "lines", "ab", s_nom_max=60.0)
    per = reserve_margin_facts(n, _cfg())["stash"]["periods"]["ALL"]
    assert per["max_achievable_mw"] == pytest.approx(160.0)


@pytest.mark.parametrize("load", [30.0, 80.0, 95.0, 120.0])
def test_a_margin_that_the_solve_met_is_met_as_built(load):
    """The line gets the impedance of its size, in the solve as in the results. By hand: with ``s`` MW instead of
    10 it has 10 / s of the impedance, so it takes 0.2 / (0.2 + 1 / s) of the power. Without it 100 MW arrive."""
    n = _to_size(_ring(load=load), "lines", "ab", s_nom_max=200.0)
    assert _solved(n) == "optimal"
    stash = n._reserve_margin_targets
    (row,) = reserve_margin_payload(n, stash)["by_period"]
    mw, need = n.lines.s_nom_opt["ab"], 1.1 * load
    assert row["met"] and row["firm_mw"] >= need * (1 - 1e-6)
    share = 0.2 / (0.2 + 0.1 * 10.0 / mw) if mw > 1e-6 else 0.0
    # The size is the smallest that lets the margin through.
    if need <= 100.0:
        assert mw == pytest.approx(0.0, abs=1e-6)
    else:
        assert mw / share == pytest.approx(need, rel=1e-3) or (
            100.0 / (1 - share) == pytest.approx(need, rel=1e-3)
        )


def test_a_transformer_without_a_size_today_gets_the_impedance_of_its_size():
    """t2 has twice the impedance of t1 per MVA. At s MW beside 30 MW it takes s / (s + 60) of the power, and 44 MW
    leave t1 full at 30 MW with 14 on t2: s = 28."""
    n = _to_size(_pair(s2=0.0), "transformers", "t2", s_nom_max=100.0)
    assert _solved(n) == "optimal"
    assert n.transformers.s_nom_opt["t2"] == pytest.approx(28.0, rel=1e-3)
    (row,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert row["met"] and row["firm_mw"] == pytest.approx(44.0, rel=1e-3)
    assert n.transformers.s_nom["t2"] == 0.0 and n.transformers.x["t2"] == 0.2


def test_a_typed_line_without_a_size_today_gets_the_impedance_of_the_built_one():
    n = _ring(direct=0.0)
    n.buses["v_nom"] = 380.0
    kind = "Al/St 240/40 4-bundle 380.0"
    n.lines.loc["ab", ["type", "length", "num_parallel"]] = [kind, 50.0, 0.0]
    _to_size(n, "lines", "ab", s_nom_max=5e3)
    stash = reserve_margin_facts(n, _cfg())["stash"]
    one = np.sqrt(3) * n.line_types.at[kind, "i_nom"] * 380.0
    n.lines["s_nom_opt"] = [2 * one, 100.0, 100.0]
    x = n.line_types.at[kind, "x_per_length"] * 50.0 / 2
    (row,) = reserve_margin_payload(n, stash)["by_period"]
    # The two others take x / 0.2 of what it takes, and are full at 100 MW. Together that is above the 200 MW.
    assert row["firm_mw"] == pytest.approx(min(200.0, 100.0 * (1 + 0.2 / x)))


def _marked(n):
    return "margin_rings" in solve_rules.touching(n, _cfg())


def test_only_plans_with_a_ring_that_can_bind_read_out_of_date():
    n = _ring()
    assert _marked(n)
    n.lines["s_nom"] = 1e4
    assert not _marked(n)
    n = _ring()
    n.lines.at["ab", "active"] = False
    assert not _marked(n)


def test_a_plan_whose_ring_takes_too_long_to_check_reads_out_of_date(monkeypatch):
    n = _ring()
    n.lines["s_nom"] = 1e4
    assert not adequacy.ring_changes_the_margin(n, _cfg())
    out_of_time = {"too_slow": ["ALL"], "stash": {"periods": {}}}
    monkeypatch.setattr(adequacy, "reserve_margin_facts", lambda *_a, **_k: out_of_time)
    assert adequacy.ring_changes_the_margin(n, _cfg())


def test_the_network_is_only_read():
    n = _ring()
    n.lines.loc["ab", ["type", "length"]] = ["Al/St 240/40 4-bundle 380.0", 50.0]
    before = n.lines.copy()
    reserve_margin_facts(n, _cfg())
    pd.testing.assert_frame_equal(n.lines, before)


def test_a_rating_that_cannot_be_read_takes_no_part():
    n = _ring()
    n.add("Transformer", "t", bus0="a", bus1="b", s_nom=50.0, x=0.1)
    n.transformers["s_nom"] = n.transformers["s_nom"].astype(object)
    n.transformers.at["t", "s_nom"] = "unknown"
    assert _firm(n) == pytest.approx(15.0)


def test_a_ring_doubles_the_expected_time():
    from services.solver.margin_flow import longer_solve_text

    assert longer_solve_text([340_000], 1000) is None
    assert "roughly 2 min" in longer_solve_text([340_000], 1000, rings=True)


def test_a_plain_line_without_a_size_today_keeps_its_impedance_when_built():
    """a–c–b is as long as before, so a third goes over it: 5 MW on c–b let 15 MW through, whatever was built."""
    n = _to_size(
        _ring(direct=100.0, load=20.0), "lines", "ac", s_nom=0.0, s_nom_max=200.0
    )
    n.lines.at["cb", "s_nom"] = 10.0
    stash = reserve_margin_facts(n, _cfg(0.4))["stash"]
    n.lines["s_nom_opt"] = [100.0, 120.0, 5.0]
    flow = stash["periods"]["ALL"]["flow"]
    sizes = {("lines", b): mw for b, mw in n.lines.s_nom_opt.items()}
    assert flow.built(sizes).groups[0].ringed == flow.groups[0].ringed
