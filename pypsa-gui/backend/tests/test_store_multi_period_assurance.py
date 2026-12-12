# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""AA 37: store-dispatch/1 answers multi-period Stores (owner decision AA37-MULTIPERIOD-1).

Every expectation below is hand arithmetic from PyPSA 1.1.2's
`define_store_constraints`, with unit weights and a standing loss of 0.1:
e[t] = 0.9 e[t-1] - p[t], the state before the first snapshot being fixed by
the e_cyclic / e_cyclic_per_period / e_initial_per_period flags.
"""

# ruff: noqa: F811 -- imported shared fixtures.

import numpy as np
import pandas as pd
import pypsa
import pytest

from harness import profile_common
from harness import store_dispatch_calculations as store
from services import assurance_records as records
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_store_dispatch_assurance import (  # noqa: F401
    private_store,
)
from tests.test_workflow_tools import baseline  # noqa: F401
from tests.test_conversation_scope import conversation  # noqa: F401
from services import workflow_tools

HOURS = [s.isoformat() for s in pd.date_range("2026-01-01", periods=2, freq="h")]
# The timesteps repeat from period to period, as in a PyPSA-Eur perfect-foresight run.
INDEX = [f"{p}|{h}" for p in ("2030", "2040") for h in HOURS]
REL = 1e-12


def _raw(
    p,
    e,
    *,
    cp=False,
    ip=False,
    cyclic=False,
    e_initial=10.0,
    active=None,
    e_nom_opt=100.0,
):
    return {
        "version": 1,
        "profile": store.PROFILE,
        "entity_id": "x",
        "index": list(INDEX),
        "energy_weight": [1.0] * 4,
        "bus": "A",
        "cyclic": cyclic,
        "cyclic_per_period": cp,
        "initial_per_period": ip,
        "active": active or [True] * 4,
        "e_initial": e_initial,
        "p": list(p),
        "e": list(e),
        "standing_loss_source": "static",
        "standing_loss": [0.1] * 4,
        "e_min_pu": [-10.0] * 4,
        "e_max_pu": [10.0] * 4,
        "e_nom_opt": e_nom_opt,
        "valid_solve": True,
    }


def _figures(raw, **window):
    scope = {"profile": store.PROFILE, "entity_id": "x", **window}
    facts, slots = store.calculate(raw, scope)
    return (
        {f["metric"]: f["value"] for f in facts},
        {s["metric"]: s["reason"] for s in slots if s["disposition"] == "unavailable"},
    )


P = [1.0, -2.0, 1.0, -1.0]
# Neither flag: e_initial before the first snapshot, then carried across the boundary with loss.
CARRY = [9.0, 10.1, 8.09, 8.281]
# e_initial_per_period alone: period 2 restarts at e_initial, no loss.
RESTART = [9.0, 10.1, 9.0, 9.1]
# e_cyclic_per_period: each period closes on itself (hand solution of e0 = .9 e1 - p0, e1 = .9 e0 - p1).
CYCLE_P = [1.0, -2.0, -1.0, -1.0]
CYCLE = [0.8 / 0.19, 0.9 * 0.8 / 0.19 + 2.0, 10.0, 10.0]


def test_carried_state_crosses_the_period_boundary_with_loss():
    values, reasons = _figures(_raw(P, CARRY))
    assert reasons == {}
    assert values["store_charged_energy"] == pytest.approx(3.0, rel=REL)
    assert values["store_discharged_energy"] == pytest.approx(2.0, rel=REL)
    assert values["store_net_energy"] == pytest.approx(-1.0, rel=REL)
    # No loss on e_initial; 0.1 x (9 + 10.1 + 8.09) afterwards, the boundary included.
    assert values["store_standing_loss"] == pytest.approx(2.719, rel=REL)
    assert values["final_store_energy"] == pytest.approx(8.281, rel=REL)
    assert values["peak_store_fill"] == pytest.approx(10.1, rel=REL)


def test_a_wrong_carry_is_a_balance_failure_not_a_wrong_figure():
    _, reasons = _figures(_raw(P, RESTART))
    assert set(reasons.values()) == {"inconsistent_store_balance"}


def test_initial_per_period_restarts_at_e_initial_without_loss():
    values, reasons = _figures(_raw(P, RESTART, ip=True))
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(1.8, rel=REL)
    assert values["final_store_energy"] == pytest.approx(9.1, rel=REL)


def test_cyclic_per_period_wraps_to_the_periods_last_energy():
    values, reasons = _figures(_raw(CYCLE_P, CYCLE, cp=True))
    assert reasons == {}
    # Period 1: 0.1 x (e1 + e0) = 1.0; period 2: 0.1 x 10 x 2 = 2.0.
    assert values["store_standing_loss"] == pytest.approx(3.0, rel=REL)
    assert values["store_charged_energy"] == pytest.approx(4.0, rel=REL)
    assert values["store_discharged_energy"] == pytest.approx(1.0, rel=REL)


@pytest.mark.parametrize(
    "flags",
    [
        {"cp": True, "ip": True},
        {"cp": True, "cyclic": True},
        {"cp": True, "ip": True, "cyclic": True},
    ],
)
def test_per_period_cycling_wins_over_initial_per_period_and_global_cycling(flags):
    values, reasons = _figures(_raw(CYCLE_P, CYCLE, **flags))
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(3.0, rel=REL)


def test_global_cyclic_wraps_the_first_snapshot_only():
    steady = [-1.0] * 4
    values, reasons = _figures(_raw(steady, [10.0] * 4, cyclic=True))
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(4.0, rel=REL)
    # The same Store read as non-cyclic fails: e_initial, not e[-1], precedes snapshot 0.
    _, reasons = _figures(_raw(steady, [10.0] * 4))
    assert set(reasons.values()) == {"inconsistent_store_balance"}
    # And a per-period restart is not a wrap either: period 2 carries 10 with loss.
    _, reasons = _figures(_raw(steady, [10.0] * 4, cyclic=True, ip=True))
    assert set(reasons.values()) == {"inconsistent_store_balance"}


# Global e_cyclic on non-steady data: e0 = .9 e3 - p0 closes the horizon, and the
# boundary between the periods is an ordinary carry (e2 = .9 e1 - p2).
_E0 = 0.548 / 0.3439
CYC_P = [1.0, -2.0, 1.0, -1.0]
CYC_E = [_E0]
for _p in CYC_P[1:]:
    CYC_E.append(0.9 * CYC_E[-1] - _p)


def test_global_cyclic_carries_across_the_period_boundary_on_non_steady_data():
    assert CYC_E[0] == pytest.approx(0.9 * CYC_E[3] - CYC_P[0], rel=1e-9)
    values, reasons = _figures(_raw(CYC_P, CYC_E, cyclic=True))
    assert reasons == {}
    assert values["final_store_energy"] == pytest.approx(CYC_E[3], rel=1e-9)
    # A wrap at every period start (e2 = .9 e3 - p2) would not balance here.
    assert CYC_E[2] != pytest.approx(0.9 * CYC_E[3] - CYC_P[2])


def test_global_cyclic_wraps_to_the_last_active_energy():
    e0 = 0.8 / 0.19
    e1 = 0.9 * e0 + 2.0
    raw = _raw(
        [1.0, -2.0, 0.0, 0.0],
        [e0, e1, 0.0, 0.0],
        cyclic=True,
        active=[True, True, False, False],
    )
    values, reasons = _figures(raw)
    assert reasons == {}
    assert values["final_store_energy"] == pytest.approx(e1, rel=1e-9)


def test_a_window_inside_one_period_starts_from_the_previous_snapshot():
    values, reasons = _figures(
        _raw(P, CARRY), period="2040", start=HOURS[1], end=HOURS[1]
    )
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(0.809, rel=REL)
    assert values["final_store_energy"] == pytest.approx(8.281, rel=REL)


def test_a_period_window_starts_where_the_period_does():
    values, reasons = _figures(_raw(P, CARRY), period="2040")
    assert reasons == {}
    assert values["store_charged_energy"] == pytest.approx(1.0, rel=REL)
    assert values["store_discharged_energy"] == pytest.approx(1.0, rel=REL)
    # The carried 10.1 of period 1 is lossy at the boundary: 0.1 x (10.1 + 8.09)... only
    # the period's snapshots count: 0.1 x 10.1 + 0.1 x 8.09.
    assert values["store_standing_loss"] == pytest.approx(1.819, rel=REL)


def test_repeated_timestamps_need_a_period():
    raw = _raw(P, CARRY)
    with pytest.raises(ValueError, match="ambiguous_snapshot_period"):
        _figures(raw, start=HOURS[0], end=HOURS[1])
    with pytest.raises(ValueError, match="unknown_period"):
        _figures(raw, period="2050")
    # A whole-run window needs none; a period window may use bounds of that period.
    assert _figures(raw)[1] == {}
    assert _figures(raw, period="2030", start=HOURS[0], end=HOURS[1])[1] == {}


def test_a_period_on_a_single_period_store_is_unknown():
    raw = _raw(P, CARRY)
    raw["index"] = HOURS * 2
    raw["index"] = [h for h in HOURS] + ["2026-01-01T02:00:00", "2026-01-01T03:00:00"]
    for key in ("active", "cyclic_per_period", "initial_per_period"):
        raw.pop(key)
    with pytest.raises(ValueError, match="unknown_period"):
        _figures(raw, period="2030")


def test_a_store_built_in_period_two_counts_only_where_it_is_active():
    active = [False, False, True, True]
    e = [0.0, 0.0, 9.0, 9.1]  # e_initial 10 before its first active snapshot, no loss
    raw = _raw([0.0, 0.0, 1.0, -1.0], e, active=active)
    values, reasons = _figures(raw)
    assert reasons == {}
    assert values["store_charged_energy"] == pytest.approx(1.0, rel=REL)
    assert values["store_discharged_energy"] == pytest.approx(1.0, rel=REL)
    assert values["store_standing_loss"] == pytest.approx(
        0.9, rel=REL
    )  # snapshot 3 only
    assert values["final_store_energy"] == pytest.approx(9.1, rel=REL)
    assert values["peak_store_fill"] == pytest.approx(9.1, rel=REL)


def test_a_store_inactive_across_the_window_is_unavailable_not_zero():
    raw = _raw(
        [0.0, 0.0, 1.0, -1.0], [0.0, 0.0, 9.0, 9.1], active=[False, False, True, True]
    )
    values, reasons = _figures(raw, period="2030")
    assert values == {}
    assert set(reasons.values()) == {"store_inactive_in_window"}
    assert len(reasons) == len(store.METRICS)


def test_the_labels_split_back_to_period_and_timestep():
    assert profile_common.split_label(INDEX[2]) == ("2040", HOURS[0])
    assert profile_common.split_label(HOURS[0]) == (None, HOURS[0])
    assert profile_common.label(None, HOURS[0]) == HOURS[0]
    assert profile_common.label("2030", HOURS[0]) == INDEX[0]


# ── a solved multi-period PyPSA network ───────────────────────────────────


def _multi_network(**store_kwargs):
    n = pypsa.Network()
    steps = pd.date_range("2026-01-01", periods=3, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], steps]))
    n.set_investment_periods([2030, 2040])
    n.snapshot_weightings["stores"] = 1.0
    n.add("Carrier", "AC")
    n.add("Bus", "A", v_nom=110, carrier="AC")
    n.add(
        "Generator",
        "cheap",
        bus="A",
        carrier="AC",
        p_nom=10,
        marginal_cost=1.0,
        p_max_pu=[1.0, 0.0, 0.0] * 2,
    )
    n.add("Generator", "dear", bus="A", carrier="AC", p_nom=10, marginal_cost=50.0)
    n.add("Load", "LA", bus="A", p_set=4.0)
    n.add("Store", "s", bus="A", e_nom=20.0, standing_loss=0.1, **store_kwargs)
    return n


def _solve(ctx):
    """As the app solves a multi-period run: with multi_investment_periods, which is
    what makes PyPSA read the per-period store flags."""
    n = ctx.network
    assert (
        n.optimize(solver_name="highs", multi_investment_periods=True)[1] == "optimal"
    )
    ctx.solver_state.update(status="completed", condition="optimal")
    ctx.solver_state.pop("last_lost_load", None)
    workflow_tools._record_solve_inputs(n, ctx.solver_state["solver_config"])
    return ctx


@pytest.fixture
def multi_case(baseline):  # noqa: F811
    ctx = baseline[0]

    def make(**kwargs):
        ctx.network = _multi_network(**kwargs)
        return _solve(ctx)

    return make


def _scope(ctx, **window):
    return {
        "version": 1,
        "profile": store.PROFILE,
        "project_id": ctx.project_uuid,
        "entity_id": "s",
        "retain": False,
        **window,
    }


def _capture(ctx, **window):
    record = records.capture_scoped(records.actor_id(), _scope(ctx, **window))
    return (
        {f["metric"]: f["value"] for f in record["facts"]},
        {
            s["metric"]: s["reason"]
            for s in record["slots"]
            if s["disposition"] == "unavailable"
        },
        record,
    )


def test_a_solved_multi_period_store_is_answered_and_matches_its_series(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    values, reasons, record = _capture(ctx)
    assert reasons == {}
    p = ctx.network.stores_t.p["s"].to_numpy()
    assert values["store_charged_energy"] == pytest.approx(
        np.clip(-p, 0, None).sum(), abs=1e-9
    )
    assert values["store_discharged_energy"] == pytest.approx(
        np.clip(p, 0, None).sum(), abs=1e-9
    )
    assert record["window"]["snapshots"] == 6
    assert record["raw"]["index"][0].startswith("2030|") and record["raw"]["index"][
        3
    ].startswith("2040|")


def test_a_solved_multi_period_store_reads_one_period_by_name(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    e = ctx.network.stores_t.e["s"]
    values, reasons, record = _capture(ctx, period="2040")
    assert reasons == {}
    assert values["final_store_energy"] == pytest.approx(e.loc[2040].iloc[-1], abs=1e-9)
    assert record["window"]["period"] == "2040" and record["window"]["snapshots"] == 3
    stamp = e.loc[2040].index[1].isoformat()
    _, reasons, record = _capture(ctx, period="2030", start=stamp, end=stamp)
    assert reasons == {} and record["window"]["snapshots"] == 1


def test_a_period_less_window_on_repeated_timestamps_is_refused_by_name(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    stamp = ctx.network.snapshots.get_level_values(1)[0].isoformat()
    with pytest.raises(ValueError, match="ambiguous_snapshot_period"):
        _capture(ctx, start=stamp, end=stamp)


def test_a_solved_store_built_in_period_two_is_read_from_its_build_year(multi_case):
    ctx = multi_case(
        e_cyclic_per_period=False, e_cyclic=False, build_year=2040, lifetime=20
    )
    values, reasons, _ = _capture(ctx)
    assert reasons == {}
    p = ctx.network.stores_t.p["s"]
    assert values["store_discharged_energy"] == pytest.approx(
        p.loc[2040].clip(lower=0).sum(), abs=1e-9
    )
    _, reasons, _ = _capture(ctx, period="2030")
    assert set(reasons.values()) == {"store_inactive_in_window"}


def test_the_scope_carries_a_period_for_the_store_profile_only():
    from harness import assurance_scope as scope

    base = {
        "version": 1,
        "project_id": "p",
        "entity_id": "s",
        "retain": False,
        "period": "2030",
    }
    assert scope.validate({**base, "profile": store.PROFILE})["period"] == "2030"
    with pytest.raises(ValueError, match="unsupported_period_scope"):
        scope.validate({**base, "profile": "link-flow/1"})
    parsed = scope.from_message(
        "show the store dispatch for store s; period 2040; from 2026-01-01T00:00:00 to 2026-01-01T01:00:00",
        "p",
        None,
    )
    assert parsed["period"] == "2040" and parsed["start"] == "2026-01-01T00:00:00"


@pytest.mark.parametrize(
    "flags",
    [
        {},
        {"e_cyclic": True},
        {"e_initial": 5.0},
        {"e_initial": 5.0, "e_initial_per_period": True},
        {"e_cyclic_per_period": True, "e_initial_per_period": True, "e_initial": 5.0},
        {"e_cyclic": True, "e_cyclic_per_period": True},
        {"e_cyclic": True, "e_initial_per_period": True},
    ],
)
def test_every_flag_combination_follows_the_solved_balance(multi_case, flags):
    """The balance guard re-derives each e from the start-state rule, so a solved
    network passing it with no reason proves the rule matches PyPSA's constraint."""
    ctx = multi_case(**{"e_cyclic": False, "e_cyclic_per_period": False, **flags})
    values, reasons, _ = _capture(ctx)
    assert reasons == {}
    assert values["store_standing_loss"] >= 0.0


def test_the_asset_route_and_the_answer_agree_when_the_period_years_are_one(
    multi_case, client
):
    """The route multiplies energy by the years a period represents and weights by the
    generators column; the answer does neither (declared gap, issue 60). With every
    period one year and the two columns equal the two agree, before and after that
    gap is closed, so this holds either way."""
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    n = ctx.network
    n.investment_period_weightings["years"] = 1.0
    r = client.get("/api/results/asset/Store/s", params={"category": "dispatch"})
    assert r.status_code == 200, r.text
    route = r.json()["scalars"]
    values = _capture(ctx)[0]
    assert route["energy_in_mwh"] == pytest.approx(
        values["store_charged_energy"], rel=1e-9
    )
    assert route["energy_out_mwh"] == pytest.approx(
        values["store_discharged_energy"], rel=1e-9
    )


def test_the_notes_name_the_periods_and_say_the_energies_are_not_scaled(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    record = _capture(ctx, period="2040")[2]
    lines = store.notes(record["raw"], {"period": "2040"}, str)
    assert lines[0] == (
        "The window covers the investment period 2040. Energies are those of the modelled "
        "time steps, not scaled by the years each period represents."
    )
    assert lines[2] == (
        "The window starts from the energy at the last time step of its period, "
        "because the store cycles within each period."
    )
    assert store.notes(record["raw"], {}, str)[0].startswith(
        "The window covers the investment periods 2030, 2040."
    )


def test_a_missing_value_in_the_window_withholds_every_figure():
    raw = _raw(P, CARRY)
    raw["e"][2] = None
    assert set(_figures(raw)[1].values()) == {"invalid_or_missing_raw_data"}
    # A missing value outside the requested period does not.
    assert _figures(raw, period="2030")[1] == {}


def test_the_notes_say_when_no_time_step_is_active():
    raw = _raw(
        [0.0, 0.0, 1.0, -1.0], [0.0, 0.0, 9.0, 9.1], active=[False, False, True, True]
    )
    assert (
        store.notes(raw, {"period": "2030"}, str)[2]
        == "The store has no active time step in the window."
    )
    assert store.notes(raw, {"period": "2040"}, str)[2] == (
        "The window starts from the initial energy, with no standing loss applied."
    )


def test_the_notes_name_each_start_state_rule():
    def start(raw, **window):
        return store.notes(raw, window, str)[2]

    carried = _raw(P, CARRY)
    assert start(carried, period="2040", start=HOURS[1], end=HOURS[1]) == (
        "The window starts from the energy at the time step before the window."
    )
    # The first snapshot of a later period with no per-period flag carries the previous one.
    assert start(carried, period="2040") == (
        "The window starts from the energy at the time step before the window."
    )
    assert (
        start(carried)
        == "The window starts from the initial energy, with no standing loss applied."
    )
    assert start(_raw(P, RESTART, ip=True), period="2040") == (
        "The window starts from the initial energy, with no standing loss applied."
    )
    assert start(_raw(CYCLE_P, CYCLE, cp=True), period="2040") == (
        "The window starts from the energy at the last time step of its period, because the store cycles within each period."
    )
    # a = 1 is the first snapshot of a later period only when periods are one step long.
    one_step = {
        **_raw([-1.0] * 2, [10.0] * 2, cyclic=True),
        "index": [INDEX[0], INDEX[2]],
        "energy_weight": [1.0] * 2,
        "active": [True] * 2,
        "p": [-1.0] * 2,
        "e": [10.0] * 2,
        "standing_loss": [0.1] * 2,
        "e_min_pu": [-10.0] * 2,
        "e_max_pu": [10.0] * 2,
    }
    assert start(one_step, period="2040") == (
        "The window starts from the energy at the time step before the window."
    )
    # A global-cyclic window at period 2's first snapshot carries from the step before.
    assert start(_raw([-1.0] * 4, [10.0] * 4, cyclic=True), period="2040") == (
        "The window starts from the energy at the time step before the window."
    )
    assert start(_raw([-1.0] * 4, [10.0] * 4, cyclic=True)) == (
        "The window starts from the energy at the last time step of the horizon, because the store is cyclic."
    )


def test_a_labelled_bound_names_one_snapshot_so_follow_ups_keep_their_window():
    """A whole-run record keeps its bounds as labels; a follow-up scope built from them
    needs no period and is not ambiguous."""
    raw = _raw(P, CARRY)
    scope = {
        "profile": store.PROFILE,
        "entity_id": "x",
        "start": INDEX[0],
        "end": INDEX[3],
    }
    facts, slots = store.calculate(raw, scope)
    assert {s["disposition"] for s in slots} == {"answered"}
    assert {s["requested_snapshots"] for s in slots} == {4}
    labelled = {
        "profile": store.PROFILE,
        "entity_id": "x",
        "start": INDEX[2],
        "end": INDEX[3],
    }
    assert _figures(raw, start=INDEX[2], end=INDEX[3])[0][
        "store_charged_energy"
    ] == pytest.approx(1.0)
    from harness import fact_identity

    assert fact_identity.window(raw["index"], labelled)["snapshots"] == 2
    assert (
        fact_identity.window(raw["index"], {**labelled, "period": "2040"})["snapshots"]
        == 2
    )
    whole = {"profile": store.PROFILE, "entity_id": "x"}
    assert fact_identity.window(raw["index"], whole) == {
        "start": HOURS[0],
        "end": HOURS[1],
        "snapshots": 4,
        "weight_basis": {
            "store_charged_energy": "stores",
            "store_discharged_energy": "stores",
            "store_net_energy": "derived",
            "store_standing_loss": "stores",
            "peak_store_charging": "none",
            "peak_store_discharging": "none",
            "final_store_energy": "none",
            "peak_store_fill": "none",
        },
    }
    from harness import answer_numbers

    assert (
        answer_numbers.window(INDEX[0], INDEX[1])
        == "period 2030, 1 Jan 2026, 00:00–01:00"
    )
    assert answer_numbers.window(INDEX[0], INDEX[3]) == (
        f"period 2030 {HOURS[0]} to period 2040 {HOURS[1]}"
    )


def test_a_window_starting_mid_period_reads_the_step_before_even_for_cyclic_stores():
    before = "The window starts from the energy at the time step before the window."
    cp = _raw(CYCLE_P, CYCLE, cp=True)
    notes = store.notes(cp, {"period": "2040", "start": HOURS[1], "end": HOURS[1]}, str)
    assert notes[2] == before
    cyclic = _raw([-1.0] * 4, [10.0] * 4, cyclic=True)
    assert (
        store.notes(
            cyclic, {"period": "2030", "start": HOURS[1], "end": HOURS[1]}, str
        )[2]
        == before
    )


def test_a_single_investment_period_restarts_per_period_flags_at_its_first_snapshot():
    """One period is a multi-period network too: its first snapshot is the period's."""
    raw = _raw([1.0, -2.0, 0.0, 0.0], [9.0, 10.1, 0.0, 0.0], ip=True)
    raw["index"] = [f"2030|{h}" for h in HOURS] + [
        "2030|2026-01-01T02:00:00",
        "2030|2026-01-01T03:00:00",
    ]
    raw["e"] = [9.0, 10.1, 9.09, 8.181]
    raw["p"] = [1.0, -2.0, 0.0, 0.0]
    values, reasons = _figures(raw, start=raw["index"][0], end=raw["index"][1])
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(
        0.9, rel=REL
    )  # 0.1 x 9, none on e_initial
    cp = _raw(CYCLE_P, CYCLE, cp=True)
    cp["index"] = [f"2030|{h}" for h in HOURS] * 2
    # Two snapshots of one period wrap to each other's last: not a restart at the second pair.
    assert store.notes(cp, {}, str)[2].startswith(
        "The window starts from the energy at the last time step of its period"
    )


def test_the_notes_still_read_without_the_energy_series():
    raw = _raw(P, CARRY)
    raw["e"] = None
    assert (
        store.notes(raw, {}, str)[2]
        == "The window starts from the initial energy, with no standing loss applied."
    )


def test_a_store_inactive_in_a_middle_period_carries_across_the_gap():
    """Three periods, the Store retired after the first and rebuilt for the third: the
    third period's first active snapshot follows the last active one (PyPSA ffills)."""
    hours = HOURS
    raw = _raw([1.0, -2.0, 0.0, 0.0, 1.0, -1.0], [9.0, 10.1, 0.0, 0.0, 8.09, 8.281])
    raw["index"] = [f"{p}|{h}" for p in ("2030", "2040", "2050") for h in hours]
    raw["energy_weight"] = [1.0] * 6
    raw["standing_loss"] = [0.1] * 6
    raw["e_min_pu"], raw["e_max_pu"] = [-10.0] * 6, [10.0] * 6
    raw["active"] = [True, True, False, False, True, True]
    values, reasons = _figures(raw)
    assert reasons == {}
    assert values["store_standing_loss"] == pytest.approx(2.719, rel=REL)
    assert values["final_store_energy"] == pytest.approx(8.281, rel=REL)
    assert values["store_charged_energy"] == pytest.approx(3.0, rel=REL)
    # The retired period alone is unavailable, not zero.
    assert set(_figures(raw, period="2040")[1].values()) == {"store_inactive_in_window"}
    # Per-period cycling wraps inside the surviving period only.
    cp = dict(raw, cyclic_per_period=True)
    _, reasons = _figures(cp, period="2050")
    assert set(reasons.values()) == {"inconsistent_store_balance"}


def test_a_period_only_request_records_that_periods_own_window(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    record = _capture(ctx, period="2040")[2]
    idx = record["raw"]["index"]
    own = [v for v in idx if v.startswith("2040|")]
    assert record["scope"]["start"] == own[0] and record["scope"]["end"] == own[-1]
    assert record["scope"]["start"].startswith("2040|")
    # The follow-up window built from that record resolves within the period.
    from harness.profile_common import period_window

    a, b = period_window(
        idx,
        {
            "period": "2040",
            **{"start": record["scope"]["start"], "end": record["scope"]["end"]},
        },
    )
    assert idx[a : b + 1] == own


def test_period_years_do_not_scale_the_answer(multi_case):
    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    n = ctx.network
    n.investment_period_weightings["years"] = 7.0
    _solve(ctx)
    values, reasons, _ = _capture(ctx)
    assert reasons == {}
    p = n.stores_t.p["s"].to_numpy()
    w = n.snapshot_weightings["stores"].to_numpy()
    assert values["store_discharged_energy"] == pytest.approx(
        (w * np.clip(p, 0, None)).sum(), abs=1e-9
    )
    assert values["store_charged_energy"] == pytest.approx(
        (w * np.clip(-p, 0, None)).sum(), abs=1e-9
    )


def test_a_period_only_record_round_trips_through_follow_up_and_recovery_scopes(
    multi_case,
):
    """What the follow-up (assurance_conversation) and recovery (assurance_recovery)
    paths do with a record: carry its start/end into the request scope, validate it and
    recalculate from the stored raw. The period's own window comes back, with its text."""
    from harness import answer_numbers, assurance_scope, calculations

    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    values, _, record = _capture(ctx, period="2040")
    scope = assurance_scope.validate(
        {
            **record["request_scope"],
            "version": 1,
            "retain": True,
            "start": record["scope"]["start"],
            "end": record["scope"]["end"],
        }
    )
    facts, slots = calculations.scoped_calculate(record["raw"], scope)
    assert {s["disposition"] for s in slots} == {"answered"}
    again = {f["metric"]: f["value"] for f in facts}
    assert again["store_charged_energy"] == pytest.approx(
        values["store_charged_energy"], rel=1e-9
    )
    text = answer_numbers.window(record["scope"]["start"], record["scope"]["end"])
    assert text.startswith("period 2040, ") and "2030" not in text


def test_a_period_only_answer_keeps_its_window_through_follow_up_and_restart(
    multi_case,
    checked,
    conversation,
):
    """Driven through the chat stream: a period-only answer, a follow-up that reuses
    its recorded window (remember), and a restart that resumes it (persist -> candidate)."""
    from tests.assurance_acceptance.support import approval, public_text
    from tests.test_conversation_recovery import restart

    ctx = multi_case(e_cyclic_per_period=True, e_cyclic=False)
    values, _, record = _capture(ctx, period="2040")
    charged = values["store_charged_energy"]
    original = {**_scope(ctx, period="2040"), "metrics": ["store_charged_energy"]}
    shown = round(charged, 3)
    frames, _ = conversation(
        "Check the store.", {"store_charged_energy": shown}, checked_scope=original
    )
    receipt = approval(frames)["receipt"]
    assert receipt["request_complete"]
    assert receipt["request_scope"]["period"] == "2040"
    restart(checked, conversation)
    frames, _ = conversation(
        "Show those results again.",
        {"store_charged_energy": shown},
        binding_generation=8,
    )
    receipt = approval(frames)["receipt"]
    assert receipt["request_complete"], receipt
    kept = receipt["request_scope"]
    assert kept["period"] == "2040"
    assert kept["start"].startswith("2040|") and kept["end"].startswith("2040|")
    assert "snapshot_not_in_window_scope" not in public_text(frames)
