"""DC study chain 42: ramp rows of committable generators written with their status
(`services.solver.committable_ramp`; issue 53's repro of the PyPSA 1.1.2 gap, and E1-32: a start or a stop
holds no unit at a high load)."""

from __future__ import annotations

import logging

import pandas as pd
import pypsa
import pytest

from services.solver import committable_ramp as R, label_order

P = 20.0  # module size, MW


@pytest.fixture(autouse=True)
def _restore_pypsa_log_level():
    """``_model`` quiets the ``pypsa`` logger; put its level back after each
    test, so a later test on the same worker still sees pypsa's INFO lines
    (``test_qa_step0a`` S0.6 failed after this file under xdist)."""
    lg = logging.getLogger("pypsa")
    level = lg.level
    yield
    lg.setLevel(level)


def _net(load=(5.0, 15.0, 20.0, 10.0), *, modules=1, plain_ext=True, **gt):
    """Issue 53's repro: a load, 4 MW of PV, an extendable backup and a committable modular unit."""
    n = pypsa.Network()
    n.set_snapshots(range(len(load)))
    n.add("Carrier", "x")
    n.add("Bus", "b", carrier="x")
    n.add("Load", "l", bus="b", p_set=list(load))
    n.add(
        "Generator",
        "pv",
        bus="b",
        carrier="x",
        p_nom=4.0,
        p_max_pu=[0.0] + [1.0] * (len(load) - 2) + [0.0],
    )
    if plain_ext:
        n.add(
            "Generator",
            "ext",
            bus="b",
            carrier="x",
            p_nom_extendable=True,
            marginal_cost=500.0,
            capital_cost=1.0,
        )
    kw = {
        "p_nom_extendable": True,
        "p_nom_mod": P,
        "p_nom_max": modules * P,
        "committable": True,
        "p_min_pu": 0.4,
        "marginal_cost": 10.0,
        "capital_cost": 1.0,
        "up_time_before": 0,
        "ramp_limit_up": 1.0,
        "ramp_limit_down": 1.0,
        **gt,
    }
    n.add("Generator", "gt", bus="b", carrier="x", **kw)
    return n


def _model(n):
    logging.getLogger("pypsa").setLevel(logging.WARNING)
    n.optimize.create_model(include_objective_constant=False)
    R.add_rows(n, n.snapshots)
    return n.model


def _row(m, name, t, unit="gt"):
    """One row as ({(variable, snapshot): coeff}, sign, rhs), read off the linopy model."""
    con = m.constraints[name]
    c = con.sel(snapshot=t, name=unit)
    coeffs: dict = {}
    for v, k in zip(c.vars.values.ravel(), c.coeffs.values.ravel()):
        if v < 0:
            continue
        var = m.variables.get_label_position(int(v))
        key = (var[0], var[1].get("snapshot", var[1].get("name")))
        coeffs[key] = coeffs.get(key, 0.0) + float(k)
    return (
        {k: v for k, v in coeffs.items() if abs(v) > 1e-12},
        str(c.sign.values),
        float(c.rhs.values),
    )


def _masked(m, name, unit="gt"):
    return bool((m.constraints[name].labels.sel(name=unit) == -1).all())


def _without_label_order(monkeypatch):
    """PyPSA and linopy as they come, without the app's correction of the order of the names (E1-54)."""
    monkeypatch.setattr(
        label_order, "_in_order_of", lambda first, other, skip=(): other
    )


def test_the_app_corrects_the_size_in_pypsas_own_row():
    """E1-54: the row no longer reads the PV's 4 MW, with or without this module."""
    n = _net(ramp_limit_start_up=0.5)
    n.optimize.create_model(include_objective_constant=False)
    c = n.model.constraints[R.UP].sel(snapshot=1, name="gt")
    assert float(c.rhs.values) == 0.0
    coeffs, _sign, _rhs = _row(n.model, R.UP, 1)
    assert coeffs[("Generator-status", 1)] == pytest.approx(-10.0)


def test_pypsa_alone_writes_the_wrong_row_and_ours_replaces_it(monkeypatch):
    """The repro: PyPSA's row for the unit reads p_t − p_{t−1} ≤ 4.0 (the PV's p_nom, no status)."""
    _without_label_order(monkeypatch)
    n = _net(ramp_limit_start_up=0.5)
    n.optimize.create_model(include_objective_constant=False)
    c = n.model.constraints[R.UP].sel(snapshot=1, name="gt")
    assert float(c.rhs.values) == pytest.approx(4.0)  # the gap this module closes
    R.add_rows(n, n.snapshots)
    m = n.model
    assert _masked(m, R.UP) and _masked(m, R.DOWN)
    # t=1: p1 − p0 − RU·P·(s1 − u1) − RSU·P·u1 ≤ 0 with RU = 1, RSU = 0.5, P = 20.
    coeffs, sign, rhs = _row(m, R.OWN_UP, 1)
    assert coeffs == {
        ("Generator-p", 1): 1.0,
        ("Generator-p", 0): -1.0,
        ("Generator-status", 1): pytest.approx(-20.0),
        ("Generator-start_up", 1): pytest.approx(20.0 - 10.0),
    }
    assert (sign, rhs) == ("<=", 0.0)
    # t=1 down: p1 − p0 + RD·P·(s1 − u1) + RSD·P·(u1 − s1 + s0) ≥ 0 with RD = 1, RSD unset → 1.
    coeffs, sign, rhs = _row(m, R.OWN_DOWN, 1)
    assert coeffs == {
        ("Generator-p", 1): 1.0,
        ("Generator-p", 0): -1.0,
        ("Generator-status", 0): pytest.approx(20.0),
    }  # the terms in s1 and u1 cancel at RSD = RD
    assert (sign, rhs) == (">=", 0.0)


def test_the_first_snapshot_starts_from_off():
    """up_time_before = 0: off before the horizon, so what is on has started (u0 ≥ s0) and p0 ≤ RSU·P·s0."""
    m = _model(_net(ramp_limit_start_up=0.5))
    coeffs, sign, rhs = _row(m, R.OWN_UP, 0)
    assert coeffs == {
        ("Generator-p", 0): 1.0,
        ("Generator-status", 0): pytest.approx(-20.0),
        ("Generator-start_up", 0): pytest.approx(10.0),
    }
    assert (sign, rhs) == ("<=", 0.0)


def test_initially_up_with_a_known_output_starts_from_it():
    n = _net(ramp_limit_start_up=0.5, up_time_before=1, p_init=12.0)
    m = _model(n)
    # p0 − 12 − RU·P·(s0 − u0) − RSU·P·u0 ≤ 0
    coeffs, sign, rhs = _row(m, R.OWN_UP, 0)
    assert coeffs == {
        ("Generator-p", 0): 1.0,
        ("Generator-status", 0): pytest.approx(-20.0),
        ("Generator-start_up", 0): pytest.approx(10.0),
    }
    assert rhs == pytest.approx(12.0)


def test_initially_up_without_a_known_output_has_no_first_row():
    m = _model(_net(ramp_limit_start_up=0.5, up_time_before=1))
    assert int(m.constraints[R.OWN_UP].labels.sel(snapshot=0, name="gt")) == -1
    assert int(m.constraints[R.OWN_UP].labels.sel(snapshot=1, name="gt")) >= 0
    _, _, rhs = _row(m, R.OWN_UP, 1)
    assert rhs == 0.0  # an unknown p_init leaves no constant on the later rows


def test_two_modules_scale_with_the_modules_on():
    """The status counts the modules on, so a second module adds another P of ramp room."""
    n = _net(
        load=(5.0, 30.0, 40.0, 10.0),
        modules=2,
        ramp_limit_up=0.25,
        ramp_limit_start_up=0.5,
    )
    n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    p, s = n.generators_t.p["gt"], n.generators_t.status["gt"].round()
    assert n.generators.at["gt", "p_nom_opt"] == pytest.approx(40.0)
    _assert_within(p, s, ru=0.25, rsu=0.5, rd=1.0, rsd=1.0)
    assert s.max() == 2


def _assert_within(p, s, *, ru, rsu, rd, rsd, p0=0.0, s0=0.0):
    pp, sp = p.shift(1).fillna(p0), s.shift(1).fillna(s0)
    up = ru * P * sp + rsu * P * (s - sp)
    down = -rd * P * s - rsd * P * (sp - s)
    assert ((p - pp) <= up + 1e-6).all(), pd.DataFrame({"dp": p - pp, "up": up})
    assert ((p - pp) >= down - 1e-6).all(), pd.DataFrame({"dp": p - pp, "down": down})


def test_the_start_up_ramp_binds_in_a_solve(monkeypatch):
    """With the row, the start hour runs at RSU·P = 10 MW and the backup covers the rest; PyPSA's own row
    (≤ 4 MW of change) would make the unit unusable (below its 8 MW minimum load)."""
    n = _net(ramp_limit_start_up=0.5)
    n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    p, s = n.generators_t.p["gt"], n.generators_t.status["gt"].round()
    assert n.generators.at["gt", "p_nom_opt"] == pytest.approx(20.0)
    start = int((s.diff().fillna(s.iloc[0]) > 0).idxmax())
    assert p.iloc[start] == pytest.approx(10.0)
    assert (p[s > 0] >= 0.4 * P - 1e-6).all()
    _assert_within(p, s, ru=1.0, rsu=0.5, rd=1.0, rsd=1.0)

    _without_label_order(monkeypatch)
    plain = _net(ramp_limit_start_up=0.5)
    plain.optimize(
        solver_name="highs",
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    assert plain.generators.at["gt", "p_nom_opt"] == pytest.approx(
        0.0
    )  # the gap: never built


def _pypsa_rows(n):
    """Every PyPSA ramp row, as {(constraint, snapshot, unit): row}."""
    m = n.model
    out = {}
    for key in (R.UP, R.DOWN):
        if key not in m.constraints:
            continue
        labels = m.constraints[key].labels
        for t in labels.coords["snapshot"].values:
            for u in labels.coords["name"].values:
                if int(labels.sel(snapshot=t, name=u)) >= 0:
                    out[(key, t, u)] = _row(m, key, t, u)
    return out


@pytest.mark.parametrize(
    "units",
    [
        # a fixed plain unit and a plain extendable unit, each with a ramp, and a CCGT-like unit with none (GK A G2)
        {
            "fix": {"p_nom": P, "ramp_limit_up": 0.5},
            "ext2": {
                "p_nom_extendable": True,
                "ramp_limit_up": 0.3,
                "capital_cost": 2.0,
            },
            "ccgt": {
                "p_nom_extendable": True,
                "p_nom_mod": P,
                "p_nom_max": P,
                "committable": True,
                "p_min_pu": 0.4,
                "up_time_before": 0,
            },
        },
    ],
)
def test_every_other_unit_keeps_pypsas_rows(units):
    def build():
        n = _net(ramp_limit_start_up=0.5)
        for name, kw in units.items():
            n.add("Generator", name, bus="b", carrier="x", marginal_cost=20.0, **kw)
        return n

    assert list(R.units(build())) == ["gt"]
    n = build()
    n.optimize.create_model(include_objective_constant=False)
    before = {k: v for k, v in _pypsa_rows(n).items() if k[2] != "gt"}
    assert {k[2] for k in before} == {"fix", "ext2"}
    R.add_rows(n, n.snapshots)
    after = _pypsa_rows(n)
    assert (
        after == before
    )  # the same rows, same coefficients; only the covered unit's cells are masked
    for key in (R.OWN_UP, R.OWN_DOWN):
        assert set(n.model.constraints[key].labels.coords["name"].values) == {"gt"}


def test_missing_pypsa_rows_stop_the_solve():
    """GK A G1: if PyPSA's ramp rows are not where expected, the hook raises rather than add a second set."""
    n = _net(ramp_limit_start_up=0.5)
    n.optimize.create_model(include_objective_constant=False)
    n.model.remove_constraints(R.UP)
    with pytest.raises(R.RampRowsMissing, match="ramp_limit_up"):
        R.add_rows(n, n.snapshots)
    assert R.OWN_UP not in n.model.constraints
    n = _net(ramp_limit_start_up=0.5)
    n.optimize.create_model(include_objective_constant=False)
    data = n.model.constraints[R.DOWN].data
    data["labels"] = data["labels"].where(data["labels"].coords["name"] != "gt", -1)
    with pytest.raises(R.RampRowsMissing, match=r"\['gt'\]"):
        R.add_rows(n, n.snapshots)


def test_no_row_reads_another_generators_size():
    """GK A G1: after the hook, no active ramp row of the unit holds a constant (another unit's p_nom)."""
    n = _net(ramp_limit_start_up=0.5)
    m = _model(n)
    for key in (R.OWN_UP, R.OWN_DOWN):
        for t in n.snapshots[1:]:
            coeffs, _, rhs = _row(m, key, t)
            assert rhs == 0.0 and {v for v, _ in coeffs} <= {
                "Generator-p",
                "Generator-status",
                "Generator-start_up",
            }


def test_the_limits_follow_the_snapshot_length():
    """GK A G3: a unit stating its ramp per minute and its start time gets its limits from the snapshot
    length: 30 %/min and a 5 min start give 1 and 55/60 at 1 h, 1 and 25/30 at 30 min."""
    assert R.limits(0.30, 5 / 60, 0.2, 1.0) == (1.0, pytest.approx(55 / 60))
    assert R.limits(0.30, 5 / 60, 0.2, 0.5) == (1.0, pytest.approx(25 / 30))
    assert R.limits(0.01, 0.0, 0.2, 0.5) == (pytest.approx(0.3), 1.0)


def test_a_start_slower_than_the_snapshot_is_clamped_with_a_named_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=R.__name__):
        assert R.limits(0.30, 0.45, 0.2, 0.5) == (1.0, 0.2)  # 1 − 0.45/0.5 = 0.1 < 0.2
    assert R.START_CLAMPED in caplog.text


def test_a_half_hour_network_takes_its_start_up_ramp_from_its_own_snapshots():
    """GK A G3: the rows on a 30 min network use 25/30, whatever the static attribute (set at 1 h) says."""
    import pandas as pd

    n = _net(ramp_limit_start_up=55 / 60)
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="30min"))
    n.loads_t.p_set = pd.DataFrame({"l": [5.0, 15.0, 20.0, 10.0]}, index=n.snapshots)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"pv": [0.0, 1.0, 1.0, 0.0]}, index=n.snapshots
    )
    n.generators.loc["gt", [R.RATE, R.START_H]] = [0.30, 5 / 60]
    m = _model(n)
    coeffs, _, _ = _row(m, R.OWN_UP, n.snapshots[1])
    assert coeffs[("Generator-status", n.snapshots[1])] == pytest.approx(-P)
    assert coeffs[("Generator-start_up", n.snapshots[1])] == pytest.approx(
        (1.0 - 25 / 30) * P
    )


def test_with_one_limit_for_all_the_rows_equal_pypsas():
    """PyPSA's rows are right without a plain extendable unit where the start and stop limits equal the ramp
    limits; ours are then the same rows."""
    n = _net(
        plain_ext=False,
        ramp_limit_start_up=0.5,
        ramp_limit_up=0.5,
        ramp_limit_down=0.4,
        ramp_limit_shut_down=0.4,
    )
    n.optimize.create_model(include_objective_constant=False)
    theirs = [_row(n.model, key, 2) for key in (R.UP, R.DOWN)]
    R.add_rows(n, n.snapshots)
    ours = [_row(n.model, key, 2) for key in (R.OWN_UP, R.OWN_DOWN)]
    # PyPSA's up row grants RU·P·s2 at the equal limits, its down row RD·P·s1.
    assert ours == theirs


@pytest.mark.parametrize(
    "gt, covered",
    [
        ({}, True),
        (
            {"ramp_limit_up": float("nan"), "ramp_limit_down": float("nan")},
            False,
        ),  # no limit set
        ({"committable": False}, False),  # PyPSA's plain rows
        (
            {"p_nom_mod": 0.0, "p_nom_max": 20.0, "committable": True},
            False,
        ),  # big-M path
        (
            {"p_nom_extendable": False, "p_nom": 20.0, "p_nom_mod": 0.0},
            True,
        ),  # fixed committable (E1-32)
        (
            {"p_nom_extendable": False, "p_nom": 40.0, "p_nom_mod": 20.0},
            True,
        ),  # fixed modular committable (E1-32)
    ],
)
def test_which_units_are_covered(gt, covered):
    assert ("gt" in R.units(_net(**gt))) is covered


def test_a_time_varying_limit_alone_is_covered():
    n = _net(ramp_limit_up=float("nan"), ramp_limit_down=float("nan"))
    n.generators_t.ramp_limit_up = pd.DataFrame({"gt": [0.5] * 4}, index=n.snapshots)
    assert list(R.units(n)) == ["gt"]
    m = _model(n)
    coeffs, _, _ = _row(m, R.OWN_UP, 1)
    assert coeffs[("Generator-status", 1)] == pytest.approx(-10.0)
    assert coeffs[("Generator-start_up", 1)] == pytest.approx(10.0 - 20.0)
    # The down row has no limit at all: none is written.
    assert (m.constraints[R.OWN_DOWN].labels.sel(name="gt") == -1).all()


def test_wrap_lp_is_a_no_op_without_an_on_off_unit():
    """An on/off unit without a ramp limit still needs the rows of a relaxed plan (E1-32)."""
    n = _net(committable=False)

    def user(n, sns):
        return None

    assert R.wrap_lp(n, user) is user
    assert (
        R.wrap_lp(n, user, island=True) is not user
    )  # its generators are committed later
    assert R.wrap_lp(_net(), user) is not user


def test_a_rolling_horizon_starts_from_the_previous_window():
    """The second window's first row reads the first window's dispatch and status, as PyPSA does."""
    n = _net(load=(5.0, 15.0, 20.0, 10.0), ramp_limit_start_up=0.5)
    n.generators_t.p = pd.DataFrame({"gt": [0.0, 10.0, 0.0, 0.0]}, index=n.snapshots)
    n.generators_t.status = pd.DataFrame(
        {"gt": [0.0, 1.0, 0.0, 0.0]}, index=n.snapshots
    )
    sns = n.snapshots[2:]
    n.optimize.create_model(snapshots=sns, include_objective_constant=False)
    R.add_rows(n, sns)
    coeffs, _, rhs = _row(n.model, R.OWN_UP, 2)
    # p2 − 10 − RU·P·(s2 − u2) − RSU·P·u2 ≤ 0, u2 this module's start of the window
    assert coeffs == {
        ("Generator-p", 2): 1.0,
        ("Generator-status", 2): pytest.approx(-20.0),
        ("Generator-window_start_up", "gt"): pytest.approx(10.0),
    }
    assert rhs == pytest.approx(10.0)


def test_a_rolling_horizon_solve_keeps_every_window_within_the_rows():
    """GK A G8, the rolling path: PyPSA's rolling horizon with the hook; each window's first row reads the
    window before, so the whole horizon obeys the rows."""
    n = _net(
        load=(5.0, 15.0, 20.0, 20.0, 18.0, 6.0),
        p_nom_extendable=False,
        p_nom=P,
        ramp_limit_start_up=0.5,
        ramp_limit_up=0.3,
    )
    n.generators.at["gt", "p_nom_extendable"] = (
        True  # modular extendable, sized by the first window
    )
    n.optimize(
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    n.generators.loc["gt", ["p_nom", "p_nom_extendable"]] = [
        n.generators.at["gt", "p_nom_opt"],
        False,
    ]
    n.generators.loc["ext", ["p_nom", "p_nom_extendable"]] = [
        n.generators.at["ext", "p_nom_opt"],
        False,
    ]
    n.generators.loc["gt", "p_nom_extendable"] = (
        True  # keep it covered: a module of the size found
    )
    n.generators.at["gt", "p_nom_max"] = n.generators.at["gt", "p_nom"]
    n.generators.at["gt", "p_nom_min"] = n.generators.at["gt", "p_nom"]
    n.optimize.optimize_with_rolling_horizon(
        horizon=2,
        overlap=0,
        solver_name="highs",
        extra_functionality=R.wrap_lp(n, None),
        solver_options={"output_flag": False},
        include_objective_constant=False,
    )
    p, s = n.generators_t.p["gt"], n.generators_t.status["gt"].round()
    assert s.max() >= 1
    _assert_within(p, s, ru=0.3, rsu=0.5, rd=1.0, rsd=1.0)


def test_relaxed_planning_uc_never_meets_a_covered_unit():
    """GK A G8, relaxed planning UC: PyPSA 1.1.2 refuses ``linearized_unit_commitment`` with a modular
    committable unit (its status counts modules), so the hook never sees a continuous status on a covered unit.
    Should PyPSA lift that, this test fails and the hook needs a test on the relaxed status."""
    with pytest.raises(ValueError, match="modular committable"):
        _net(ramp_limit_start_up=0.5).optimize.create_model(
            include_objective_constant=False, linearized_unit_commitment=True
        )


def test_the_app_refuses_linearised_uc_with_a_covered_unit():
    from services.solver import process_uc as U

    with pytest.raises(U.LinearisedModularRefusal, match="gt"):
        U.refuse_linearised_modular(_net(), {"linearized_unit_commitment": True})


def test_the_solve_chain_carries_the_rows():
    """`build_lp_chain` (every solve path and the sizing loop) chains `wrap_lp`."""
    import queue

    from services.solver_service import SolverConfig, build_lp_chain

    n = _net(ramp_limit_start_up=0.5)
    fn = build_lp_chain(n, SolverConfig(), queue.SimpleQueue())
    n.optimize.create_model(include_objective_constant=False)
    fn(n, n.snapshots)
    assert R.OWN_UP in n.model.constraints and _masked(n.model, R.UP)


def test_a_covered_unit_with_scenarios_is_refused():
    """GK A G1: never a silent no-op where PyPSA's wrong rows would stand."""
    n = _net(ramp_limit_start_up=0.5)
    n.set_scenarios({"a": 0.5, "b": 0.5})
    with pytest.raises(R.ScenariosNotCovered, match="gt"):
        R.wrap_lp(n, None)


def test_an_island_unit_with_scenarios_is_refused_once_it_is_on_off():
    """The island commits its generators after the rows are chained, so the solve itself checks again."""
    n = _net(ramp_limit_start_up=0.5, committable=False)
    n.set_scenarios({"a": 0.5, "b": 0.5})
    fn = R.wrap_lp(n, None, island=True)
    n.generators["committable"] = n.generators.index.get_level_values("name") == "gt"
    with pytest.raises(R.ScenariosNotCovered, match="gt"):
        fn(n, n.snapshots)


def test_a_rate_without_a_start_time_keeps_the_static_limits():
    """Both columns are needed to derive the limits; with one, the unit's own ramp attributes stand."""
    n = _net(ramp_limit_start_up=0.5, ramp_limit_up=0.3)
    n.generators.loc["gt", R.RATE] = 0.30
    coeffs, _, _ = _row(_model(n), R.OWN_UP, 1)
    # RU 0.3 and RSU 0.5, not 1 − start/1 h
    assert coeffs[("Generator-start_up", 1)] == pytest.approx((0.3 - 0.5) * P)
    n = _net(ramp_limit_start_up=0.5, ramp_limit_up=0.3)
    n.generators.loc["gt", R.START_H] = 5 / 60
    coeffs, _, _ = _row(_model(n), R.OWN_UP, 1)
    assert coeffs[("Generator-start_up", 1)] == pytest.approx((0.3 - 0.5) * P)


def test_a_re_solve_of_a_solved_network_starts_from_up_time_before():
    """A full-horizon solve is not a rolling window, even when the network holds an earlier dispatch."""
    n = _net(ramp_limit_start_up=0.5)
    n.generators_t.p = pd.DataFrame({"gt": [20.0] * 4}, index=n.snapshots)
    n.generators_t.status = pd.DataFrame({"gt": [1.0] * 4}, index=n.snapshots)
    coeffs, _, rhs = _row(_model(n), R.OWN_UP, 0)
    assert coeffs == {
        ("Generator-p", 0): 1.0,
        ("Generator-status", 0): pytest.approx(-20.0),
        ("Generator-start_up", 0): pytest.approx(10.0),
    }
    assert rhs == 0.0


def test_a_later_window_without_an_earlier_dispatch_starts_from_up_time_before():
    n = _net(ramp_limit_start_up=0.5)
    sns = n.snapshots[2:]
    n.optimize.create_model(snapshots=sns, include_objective_constant=False)
    R.add_rows(n, sns)
    coeffs, _, rhs = _row(n.model, R.OWN_UP, 2)
    assert coeffs == {
        ("Generator-p", 2): 1.0,
        ("Generator-status", 2): pytest.approx(-20.0),
        ("Generator-start_up", 2): pytest.approx(10.0),
    }
    assert rhs == 0.0


def test_the_down_row_carries_the_ramp_down_and_shut_down_limits():
    """G9: p1 − p0 + RD·P·(s1 − u1) + RSD·P·(u1 − s1 + s0) ≥ 0 with RD = 0.3 and RSD = 0.6."""
    n = _net(ramp_limit_down=0.3, ramp_limit_shut_down=0.6)
    coeffs, sign, rhs = _row(_model(n), R.OWN_DOWN, 1)
    assert coeffs == {
        ("Generator-p", 1): 1.0,
        ("Generator-p", 0): -1.0,
        ("Generator-status", 1): pytest.approx(0.3 * P - 0.6 * P),
        ("Generator-start_up", 1): pytest.approx(0.6 * P - 0.3 * P),
        ("Generator-status", 0): pytest.approx(0.6 * P),
    }
    assert (sign, rhs) == (">=", 0.0)


def test_the_initial_state_enters_only_the_first_row():
    n = _net(ramp_limit_start_up=0.5, up_time_before=1, p_init=12.0)
    m = _model(n)
    for t in (1, 2, 3):
        assert _row(m, R.OWN_UP, t)[2] == 0.0, t
        assert _row(m, R.OWN_DOWN, t)[2] == 0.0, t


def test_a_unit_with_one_of_its_two_rates_unset_keeps_its_static_limits():
    n = _net(ramp_limit_start_up=0.5, ramp_limit_up=0.3)
    n.add("Generator", "other", bus="b", carrier="x", p_nom=1.0)
    n.generators[R.RATE] = float("nan")
    n.generators[R.START_H] = float("nan")
    n.generators.loc["other", [R.RATE, R.START_H]] = [0.3, 5 / 60]
    for col in (R.RATE, R.START_H):
        k = n.copy()
        k.generators.loc["gt", col] = {R.RATE: 0.30, R.START_H: 5 / 60}[col]
        coeffs, _, _ = _row(_model(k), R.OWN_UP, 1)
        assert coeffs[("Generator-start_up", 1)] == pytest.approx((0.3 - 0.5) * P), col


def test_the_chain_logs_the_units_it_covered():
    import queue

    n = _net(ramp_limit_start_up=0.5)
    q = queue.SimpleQueue()
    fn = R.wrap_lp(n, None, q)
    n.optimize.create_model(include_objective_constant=False)
    fn(n, n.snapshots)
    assert (
        q.get_nowait()
        == "[UC] ramp rows of 1 committable unit(s) written with their status"
    )
    assert q.empty()
