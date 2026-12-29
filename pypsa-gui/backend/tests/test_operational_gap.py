"""DC 07 S3: the plan-vs-operation gap (``services/solver/operational_gap.py``)
and its read route. Conditions C12–C14 and C22–C28 in
``.scratch/datacenter-grid-readiness/issues/07-rolling-operations.md``."""

from __future__ import annotations

import copy
import dataclasses
import functools

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.pypsa_service import PyPSAService
from services.solver import operational as OP
from services.solver import operational_gap as G
from services.solver import solve_rules
from tests.test_fixed_sizes import _install, _solve

TOL = 1e-5
HOURS = 24
#: Cheap early, dear late: a window that cannot see the dear hours never
#: charges, so the operation costs more than the full-horizon dispatch.
PRICE = np.array([10.0] * 4 + [50.0] * 16 + [100.0] * 4)


def _net(*, storage: bool = True, init: float = 5.0) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Carrier", ["AC", "grid", "battery"])
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=pd.Series(10.0, index=n.snapshots))
    n.add(
        "Generator",
        "grid",
        bus="site",
        carrier="grid",
        p_nom=50.0,
        marginal_cost=pd.Series(PRICE, index=n.snapshots),
    )
    if storage:
        n.add(
            "StorageUnit",
            "bess",
            bus="site",
            carrier="battery",
            p_nom=10.0,
            max_hours=4.0,
            efficiency_store=0.95,
            efficiency_dispatch=0.95,
            cyclic_state_of_charge=True,
            state_of_charge_initial=init,
        )
    return n


def _frozen(n):
    from services.adequacy.sweep import freeze_capacities

    freeze_capacities(n, source="nom", transient=False)
    return n


def _direct(n, *, horizon=4, overlap=0, **kw):
    with OP.non_cyclic(n):
        return OP.run_windows(
            n, horizon=horizon, overlap=overlap, solver_name="highs", **kw
        )


def _val(rec, side, name):
    return rec[f"{side}_metrics"][name]["value"]


def _op_solve(**kw):
    cfg = {
        "fixed_sizes": "nameplate",
        "solve_strategy": "rolling",
        "rolling_horizon": 4,
        "rolling_overlap": 0,
        **kw,
    }
    return _solve(**cfg)


def _live():
    from routers.operational_gap import _live_fingerprint

    return _live_fingerprint()


def _read(n):
    from routers.simulation import _state

    return G.read(n, _state.get("solver_config"), live_fingerprint=_live())


# ── the reference (C12, C24) ────────────────────────────────────────────────


def test_the_reference_is_the_full_horizon_dispatch_on_the_same_sizes():
    """C12: the reference equals one full-horizon solve of the same frozen
    network, cyclic off, from the configured initial charge. The operation,
    blind past each 4 h window, costs more."""
    n = _frozen(_net())
    _direct(n)
    rec = n.meta[G.GAP_KEY]

    m = _frozen(_net())
    with OP.non_cyclic(m):
        status, _ = m.optimize(m.snapshots, solver_name="highs")
    assert status == "ok"
    want = G.metrics(m)
    for name in G.DEFINITIONS:
        assert _val(rec, "reference", name) == pytest.approx(
            want[name]["value"], abs=TOL
        )
    assert m.storage_units_t.state_of_charge["bess"].iloc[0] != pytest.approx(
        5.0
    )  # it moved
    assert (
        _val(rec, "operational", "opex_eur") > _val(rec, "reference", "opex_eur") + 1.0
    )
    assert rec["reference"] == {"status": "ok", "condition": "optimal"}
    assert rec["windows"] == {
        "total": 6,
        "solved": 6,
        "failed": 0,
        "failed_index": None,
    }
    # The configured initial charge is back for the next run.
    assert n.storage_units.at["bess", "cyclic_state_of_charge"]


def test_one_window_over_the_horizon_has_no_gap():
    n = _frozen(_net())
    _direct(n, horizon=HOURS)
    rec = n.meta[G.GAP_KEY]
    for name in G.DEFINITIONS:
        assert _val(rec, "operational", name) == pytest.approx(
            _val(rec, "reference", name), abs=TOL
        )


def test_the_opex_is_each_sides_own_dispatch_never_the_objective(reset_backend):
    """C4/C24: after the run n.objective is the last window's objective; the
    operational opex is the stitched dispatch priced over the horizon."""
    n = _install(_net())
    status, cond, _, lines = _op_solve(rolling_overlap=2)
    assert status == "ok", (cond, lines[-5:])
    rec = n.meta[G.GAP_KEY]
    op = _val(rec, "operational", "opex_eur")
    assert op == pytest.approx(n.meta[OP.META_KEY]["opex"], rel=1e-9)
    by_hand = float((n.generators_t.p["grid"] * PRICE).sum())
    assert op == pytest.approx(by_hand, rel=1e-9)
    assert abs(float(n.objective) - op) > 1.0


# ── the record and the read (C12, C14, C25, C26, C27) ───────────────────────


def test_a_fresh_read_defines_every_metric_and_counts_the_windows(reset_backend):
    n = _install(_net())
    status, cond, _, lines = _op_solve()
    assert status == "ok", (cond, lines[-5:])
    out = _read(n)
    assert out["flag"] == G.FRESH
    assert out["label"] == "full-horizon dispatch on the same sizes"
    assert out["windows"] == {
        "total": 6,
        "solved": 6,
        "failed": 0,
        "failed_index": None,
    }
    assert out["reference"]["status"] == "ok"
    assert (out["horizon"], out["overlap"]) == (4, 0)
    assert set(out["metrics"]) == set(G.DEFINITIONS) == set(out["definitions"])
    for name, row in out["metrics"].items():
        assert row["definition"] == G.DEFINITIONS[name]
    opex = out["metrics"]["opex_eur"]
    assert opex["gap"] == pytest.approx(opex["operational"] - opex["reference"])
    assert opex["gap"] > 1.0
    assert opex["gap_pct"] == pytest.approx(100 * opex["gap"] / abs(opex["reference"]))
    assert "LP-only objective terms excluded" in out["opex_basis"]
    assert out["excluded_terms"] and out["claim_limit"]
    assert "Store p > 0" in out["definitions"]["storage_discharge_mwh"]


def test_a_failed_window_is_counted_and_survives_its_own_run(reset_backend):
    """C14/C25: window 2 of 6 cannot serve its load. The run fails, and the
    read says operational_window_failed, with the windows counted and no
    metric."""
    n = _net()
    n.loads_t.p_set.iloc[5, 0] = 1e4
    n = _install(n)
    status, cond, _, _ = _op_solve()
    assert status != "ok"
    rec = n.meta[G.GAP_KEY]
    assert rec["windows"] == {"total": 6, "solved": 1, "failed": 1, "failed_index": 1}
    assert rec["operational_metrics"] is None
    out = _read(n)
    assert out["flag"] in (G.WINDOW_FAILED, G.STALE)
    assert out["metrics"] is None
    # Read against the record directly with a matching fingerprint: failed, not missing. The solve that leaves the
    # fingerprint leaves the solve rules with it.
    solve_rules.record(
        n, PyPSAService.get_active_context().solver_state["solver_config"]
    )
    n.meta["assistant_solve_input_fingerprint"] = _live()
    out = _read(n)
    assert out["flag"] == G.WINDOW_FAILED
    assert out["windows"]["failed_index"] == 1 and out["metrics"] is None


@pytest.mark.parametrize("end", ["stopped after its last window", "window fails"])
def test_the_gap_beside_the_earlier_results_is_theirs(reset_backend, monkeypatch, end):
    """The second run ends without a plan. Its own figures, or its failed window, would read as those of the first."""
    from services import solver_service

    n = _install(_net())
    assert _op_solve()[0] in ("ok", "optimal")
    first, record = _read(n), copy.deepcopy(n.meta[G.GAP_KEY])
    assert first["flag"] == G.FRESH
    load = n.loads_t.p_set.copy()
    n.loads_t.p_set *= 1.5 if end.startswith("stopped") else 1e3
    real = solver_service._check_stop

    def stop_after_the_last_window(event, phase, where):
        if where == "after LP, before AC PF auto-chain":
            event.set()
        return real(event, phase, where)

    with monkeypatch.context() as m:
        if end.startswith("stopped"):
            m.setattr(solver_service, "_check_stop", stop_after_the_last_window)
        assert _op_solve()[0] not in ("ok", "optimal")
    assert _read(n)["flag"] == G.STALE  # the edit stands
    n.loads_t.p_set[:] = load
    assert n.meta[G.GAP_KEY] == record
    assert _read(n) == first


def test_the_window_that_failed_last_is_the_one_on_record(reset_backend):
    n = _install(_net())
    load = n.loads_t.p_set.copy()
    for hour in (5, 13):
        n.loads_t.p_set[:] = load
        n.loads_t.p_set.iloc[hour, 0] = 1e4
        assert _op_solve()[0] not in ("ok", "optimal")
        assert n.meta[G.GAP_KEY]["windows"]["failed_index"] == hour // 4


def test_a_later_full_solve_leaves_no_gap(reset_backend):
    """C25: the record is cleared at every solve start."""
    n = _install(_net())
    assert _op_solve()[0] == "ok"
    assert G.GAP_KEY in n.meta
    status, cond, _, _ = _solve(fixed_sizes="nameplate")
    assert status in ("ok", "optimal"), cond
    assert G.GAP_KEY not in n.meta
    assert _read(n)["flag"] == G.MISSING
    assert _read(n)["metrics"] is None


def test_never_run_reads_missing(reset_backend):
    n = _install(_net())
    out = _read(n)
    assert (
        out["flag"] == G.MISSING and out["metrics"] is None and out["windows"] is None
    )
    assert out["definitions"] == G.DEFINITIONS  # defined even when missing


@pytest.mark.parametrize(
    "change", ["load", "horizon", "weightings", "no_live", "no_solved", "neither"]
)
def test_an_input_change_reads_stale(reset_backend, change):
    """C12/C26: stale reads None + flag; an unknown fingerprint is stale too."""
    from routers.simulation import _state

    n = _install(_net())
    assert _op_solve()[0] == "ok"
    assert _read(n)["flag"] == G.FRESH
    live = _live()
    if change == "load":
        n.loads_t.p_set.iloc[0, 0] = 11.0
        live = _live()
    elif change == "horizon":
        _state["solver_config"] = dataclasses.replace(
            _state["solver_config"], rolling_horizon=6
        )
        live = _live()
    elif change == "weightings":
        n.snapshot_weightings.loc[n.snapshots[0], :] = 2.0
        live = _live()
    elif change == "no_live":
        live = None
    elif change == "no_solved":
        n.meta.pop("assistant_solve_input_fingerprint")
    else:  # neither fingerprint is known: None == None is never fresh
        n.meta.pop("assistant_solve_input_fingerprint")
        live = None
    out = G.read(n, _state["solver_config"], live_fingerprint=live)
    assert out["flag"] == G.STALE
    assert out["metrics"] is None and out["windows"] is None


def test_the_key_alone_makes_a_record_stale():
    """The record's own key is checked, not only the fingerprint."""
    n = _frozen(_net())
    _direct(n)
    n.meta["assistant_solve_input_fingerprint"] = "fp"
    cfg = {
        "fixed_sizes": "nameplate",
        "solve_strategy": "rolling",
        "rolling_horizon": 4,
        "rolling_overlap": 0,
    }
    assert G.read(n, cfg, live_fingerprint="fp")["flag"] == G.FRESH
    assert (
        G.read(n, {**cfg, "rolling_overlap": 1}, live_fingerprint="fp")["flag"]
        == G.STALE
    )
    assert (
        G.read(n, {**cfg, "rolling_horizon": 5}, live_fingerprint="fp")["flag"]
        == G.STALE
    )
    assert (
        G.read(n, {**cfg, "fixed_sizes": "off"}, live_fingerprint="fp")["flag"]
        == G.MISSING
    )
    n.snapshot_weightings.iloc[0, :] = 3.0
    assert G.read(n, cfg, live_fingerprint="fp")["flag"] == G.STALE


def test_a_reference_that_did_not_solve_reads_none_and_the_run_goes_on(
    reset_backend, monkeypatch
):
    def _unsolved(n, **kw):
        return {"status": "warning", "condition": "infeasible", "metrics": None}

    monkeypatch.setattr(G, "reference", _unsolved)
    n = _install(_net())
    status, cond, _, _ = _op_solve()
    assert status == "ok", cond
    rec = n.meta[G.GAP_KEY]
    assert rec["key"]["reference_status"] == "warning"
    out = _read(n)
    assert out["flag"] == G.REFERENCE_NOT_SOLVED
    assert out["metrics"] is None
    assert out["reference"] == {"status": "warning", "condition": "infeasible"}


def test_a_missing_column_is_none_with_its_reason_never_zero():
    """C26: no storage, no curtailment: those metrics are None with a reason,
    and their gap is None; a true zero needs the column."""
    n = _frozen(_net(storage=False))
    _direct(n)
    rec = n.meta[G.GAP_KEY]
    for name in (
        "storage_discharge_mwh",
        "storage_end_mwh",
        "curtailed_energy_mwh",
        "unserved_energy_mwh",
    ):
        assert rec["operational_metrics"][name]["value"] is None
        assert rec["operational_metrics"][name]["reason"]
    rows = G._gap_rows(rec["operational_metrics"], rec["reference_metrics"])
    assert (
        rows["storage_end_mwh"]["gap"] is None
        and rows["storage_end_mwh"]["gap_pct"] is None
    )
    assert rows["storage_end_mwh"]["operational_reason"]
    # Only the defined metrics are reported; a true zero is a value, not None.
    rows = G._gap_rows({"x": {"value": 0.0}}, {"x": {"value": 0.0}})
    assert set(rows) == set(G.DEFINITIONS) and "x" not in rows
    zero = G._gap_rows({"opex_eur": {"value": 0.0}}, {"opex_eur": {"value": 0.0}})
    assert zero["opex_eur"]["gap"] == 0.0 and zero["opex_eur"]["gap_pct"] is None


def test_storage_discharge_counts_storage_units_and_stores_on_the_stores_weighting():
    """C27: StorageUnit p > 0 and Store p > 0, each x the stores weighting."""
    n = _net()
    n.add("Bus", "h", carrier="AC")
    n.add("Store", "tank", bus="site", e_nom=20.0, e_initial=10.0, e_cyclic=False)
    n.snapshot_weightings["stores"] = 2.0
    n = _frozen(n)
    _direct(n)
    rec = n.meta[G.GAP_KEY]
    want = 2.0 * (
        n.storage_units_t.p["bess"].clip(lower=0).sum()
        + n.stores_t.p["tank"].clip(lower=0).sum()
    )
    assert _val(rec, "operational", "storage_discharge_mwh") == pytest.approx(
        want, abs=TOL
    )
    end = (
        n.storage_units_t.state_of_charge["bess"].iloc[-1]
        + n.stores_t.e["tank"].iloc[-1]
    )
    assert _val(rec, "operational", "storage_end_mwh") == pytest.approx(end, abs=TOL)


# ── no side effect on the operation (C22, C23) ──────────────────────────────


def _without_reference(monkeypatch):
    monkeypatch.setattr(
        OP, "run_windows", functools.partial(OP.run_windows, reference=False)
    )


def _outputs(n):
    return {
        "gen_p": n.generators_t.p.copy(),
        "su_soc": n.storage_units_t.state_of_charge.copy(),
        "su_p": n.storage_units_t.p.copy(),
        "link_p0": n.links_t.p0.copy(),
        "store_e": n.stores_t.e.copy(),
    }


def _meta_without_gap(n):
    meta = copy.deepcopy(dict(n.meta))
    meta.pop(G.GAP_KEY, None)
    rep = meta.get(OP.META_KEY)
    return meta, rep


def _assert_same(a, b):
    for key in a:
        pd.testing.assert_frame_equal(a[key], b[key], atol=TOL, check_like=True)


def test_the_reference_leaves_the_operation_unchanged_with_curtailment_on(
    reset_backend, monkeypatch
):
    """C22: with curtailment on and O > 0, the stitched dispatch, the S1
    report and n.meta are the same with and without the reference solve."""
    from services.solver import dc_curtailment as C
    from tests import test_dc_curtailment as DC

    def run():
        n = DC._network()
        n.add(
            "StorageUnit",
            "bess",
            bus="dc_mv",
            p_nom=10.0,
            max_hours=2.0,
            state_of_charge_initial=5.0,
        )
        n.generators_t.marginal_cost["grid"] = pd.Series(
            np.r_[np.full(6, 20.0), np.full(6, 80.0)], index=n.snapshots
        )
        status, cond, _, lines = DC._solve(
            n,
            monkeypatch,
            DC._terms(),
            fixed_sizes="nameplate",
            solve_strategy="rolling",
            rolling_horizon=4,
            rolling_overlap=2,
        )
        assert status == "ok", (cond, lines[-5:])
        return n

    with_ref = run()
    assert C.META_KEY in with_ref.meta  # curtailment was on
    assert (
        with_ref.meta[G.GAP_KEY]["operational_metrics"]["curtailed_energy_mwh"]["value"]
        > 0
    )
    out_a, (meta_a, rep_a) = _outputs(with_ref), _meta_without_gap(with_ref)
    _without_reference(monkeypatch)
    without = run()
    assert G.GAP_KEY in without.meta and without.meta[G.GAP_KEY]["reference"] is None
    _assert_same(out_a, _outputs(without))
    meta_b, rep_b = _meta_without_gap(without)
    assert rep_a == rep_b
    for k in set(meta_a) | set(meta_b):
        if k in (
            "assistant_solve_input_fingerprint",
            "assistant_solve_exact_input_fingerprint",
            "assistant_solve_at",  # wall-clock time of each solve (#1700)
        ):
            continue
        assert repr(meta_a.get(k)) == repr(meta_b.get(k)), k


def test_the_reference_leaves_the_reserve_rows_unchanged():
    """C22: DC-06 reserves on, O > 0: the stitched dispatch and the persisted
    reserve solution are the same with and without the reference."""
    from tests import test_reserve_products as T

    def run(reference):
        n = T._site(snaps=8)
        n.storage_units["cyclic_state_of_charge"] = False
        n.storage_units["state_of_charge_initial"] = 22.0
        up = T._product("afrr_up", kind="secondary", direction="up", sustain_h=1.0)
        T._bind(n, [up], {"afrr_up": np.arange(8.0) + 1})
        fn = T.RP._wrap_with_reserve_products(
            n, None, T._cfg([up]), backup=({T.STRING: 20.0}, frozenset({T.STRING}))
        )
        with OP.non_cyclic(n):
            OP.run_windows(
                n,
                horizon=3,
                overlap=1,
                reference=reference,
                solver_name="highs",
                extra_functionality=fn,
                include_objective_constant=False,
            )
        assert T.RP.persist_solution(n)
        return n

    a, b = run(True), run(False)
    assert a.meta[G.GAP_KEY]["reference"]["status"] == "ok"
    _assert_same(_outputs(a), _outputs(b))
    fa, flags_a = T.RP.solved(a)
    fb, flags_b = T.RP.solved(b)
    assert flags_a == flags_b
    pd.testing.assert_frame_equal(fa, fb, atol=TOL)


def test_a_window_is_seeded_by_the_operation_never_by_the_reference(monkeypatch):
    """C23: each window i > 0 starts from the stitched charge at the snapshot
    before it, which differs from the reference's charge there."""
    n = _frozen(_net())
    accessor = type(n.optimize)
    real = accessor.__call__
    seen: list[tuple[pd.Index, float, pd.Series]] = []

    def spy(self, snapshots=None, **kw):
        init = float(n.storage_units.at["bess", "state_of_charge_initial"])
        out = real(self, snapshots, **kw)
        seen.append((snapshots, init, n.storage_units_t.state_of_charge["bess"].copy()))
        return out

    monkeypatch.setattr(accessor, "__call__", spy)
    _direct(n)
    (ref_sns, ref_init, ref_soc), wins = seen[0], seen[1:]
    assert len(ref_sns) == HOURS and ref_init == pytest.approx(5.0)
    assert wins[0][1] == pytest.approx(5.0)  # window 1: the configured initial
    soc = n.storage_units_t.state_of_charge["bess"]
    differs = 0
    for sns, init, _ in wins[1:]:
        before = n.snapshots[n.snapshots.get_loc(sns[0]) - 1]
        assert init == pytest.approx(soc[before], abs=TOL)
        differs += abs(ref_soc[before] - soc[before]) > 1e-3
    assert differs  # the reference's charge would have seeded something else


# ── the route (C13, C28) ────────────────────────────────────────────────────


def test_the_route_reads_the_gap_and_never_solves(client, monkeypatch):
    calls = []
    monkeypatch.setattr(G, "reference", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(OP, "run_windows", lambda *a, **k: calls.append(1))
    r = client.get("/api/results/operational_gap")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["flag"] == G.MISSING and body["metrics"] is None
    assert set(body["definitions"]) == set(G.DEFINITIONS)
    assert not calls


def test_the_route_is_409_while_a_solve_runs(client, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get("/api/results/operational_gap")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "solver_in_flight"


def test_the_route_is_get_only(client):
    assert client.post("/api/results/operational_gap").status_code == 405


def test_no_record_under_an_operational_config_reads_missing():
    n = _frozen(_net())
    cfg = {
        "fixed_sizes": "nameplate",
        "solve_strategy": "rolling",
        "rolling_horizon": 4,
        "rolling_overlap": 0,
    }
    n.meta["assistant_solve_input_fingerprint"] = "fp"
    out = G.read(n, cfg, live_fingerprint="fp")
    assert out["flag"] == G.MISSING and out["metrics"] is None


def test_a_gap_is_none_when_one_side_is_none():
    for op, ref in (
        ({"value": None, "reason": "r"}, {"value": 3.0}),
        ({"value": 3.0}, {"value": None, "reason": "r"}),
    ):
        row = G._gap_rows({"opex_eur": op}, {"opex_eur": ref})["opex_eur"]
        assert row["gap"] is None and row["gap_pct"] is None
        # Only the side that is None carries a reason.
        assert ("operational_reason" in row) == (op["value"] is None)
        assert ("reference_reason" in row) == (ref["value"] is None)
        assert row.get("operational_reason", row.get("reference_reason")) == "r"
    # An unrecorded metric reads not established on that side.
    row = G._gap_rows({}, {"opex_eur": {"value": 1.0}})["opex_eur"]
    assert row["operational_reason"] == "not established"
    assert "reference_reason" not in row


def test_the_reference_leaves_no_meta_behind():
    """C22: whatever the reference solve writes into n.meta is restored."""
    n = _frozen(_net())

    def writes_meta(net, sns):
        net.meta["written_by_the_lp"] = len(sns)

    _direct(n, extra_functionality=writes_meta)
    # Only the last window's write survives; the reference's (24) does not.
    assert n.meta["written_by_the_lp"] == 4
    seen = []

    def records(net, sns):
        seen.append(dict(net.meta).get("written_by_the_lp"))
        net.meta["written_by_the_lp"] = len(sns)

    m = _frozen(_net())
    _direct(m, extra_functionality=records)
    assert (
        seen[0] is None and seen[1] is None
    )  # window 1 never sees the reference's write


def _fresh_record():
    n = _frozen(_net())
    _direct(n)
    n.meta["assistant_solve_input_fingerprint"] = "fp"
    cfg = {
        "fixed_sizes": "nameplate",
        "solve_strategy": "rolling",
        "rolling_horizon": 4,
        "rolling_overlap": 0,
    }
    assert G.read(n, cfg, live_fingerprint="fp")["flag"] == G.FRESH
    return n, cfg


def _drop(rec, path):
    *head, last = path
    for k in head:
        rec = rec[k]
    del rec[last]


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda r: r.update(version=G.VERSION + 1),
        lambda r: r.update(version=0),
        lambda r: r.pop("version"),
        lambda r: r.update(key=None),
        lambda r: r.update(key="x"),
        lambda r: _drop(r, ["key", "horizon"]),
        lambda r: _drop(r, ["key", "weightings"]),
        lambda r: _drop(r, ["key", "reference_status"]),
        lambda r: r.pop("windows"),
        lambda r: _drop(r, ["windows", "failed"]),
        lambda r: r.update(windows=[1, 2]),
        lambda r: r.update(reference="ok"),
        lambda r: r.update(operational_metrics=None),
        lambda r: r.update(reference_metrics=None),
        lambda r: r.update(operational_metrics=[]),
        lambda r: r["operational_metrics"].update(opex_eur=3.0),
        lambda r: r["operational_metrics"].update(opex_eur={}),
        lambda r: r["operational_metrics"].update(opex_eur={"value": "3"}),
        lambda r: r["operational_metrics"].update(opex_eur={"value": True}),
        lambda r: r["reference_metrics"].update(opex_eur={"value": None}),
    ],
)
def test_a_record_of_another_version_or_malformed_reads_stale(corrupt):
    """GK A NOT OK @2c1ea51: a record of another version, or a malformed one,
    reads stale with no metric, and never raises."""
    n, cfg = _fresh_record()
    corrupt(n.meta[G.GAP_KEY])
    out = G.read(n, cfg, live_fingerprint="fp")
    assert out["flag"] == G.STALE
    assert out["metrics"] is None and out["windows"] is None


@pytest.mark.parametrize("rec", [None, "x", 3, [], {}])
def test_a_record_that_is_not_a_dict_never_raises(rec):
    n, cfg = _fresh_record()
    n.meta[G.GAP_KEY] = rec
    out = G.read(n, cfg, live_fingerprint="fp")
    assert out["flag"] == (G.MISSING if rec is None else G.STALE)
    assert out["metrics"] is None


def test_the_route_reads_a_malformed_record_as_stale_not_500(client, monkeypatch):
    from routers.simulation import _state
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    cfg = SolverConfig(
        fixed_sizes="nameplate",
        solve_strategy="rolling",
        rolling_horizon=4,
        rolling_overlap=0,
    )
    monkeypatch.setitem(_state, "solver_config", cfg)
    PyPSAService.get_network().meta[G.GAP_KEY] = {"version": 99, "key": "x"}
    PyPSAService.get_active_context().adoptable = True  # for the session under test
    r = client.get("/api/results/operational_gap")
    assert r.status_code == 200, r.text
    assert r.json()["flag"] == G.STALE
    assert r.json()["metrics"] is None


def test_no_window_is_current_during_the_reference_solve(monkeypatch):
    """C23 with C20 (#1243): the reference is full-horizon, so
    ``current_window(n)`` is None while it solves and no carry-in rows can be
    built; each window's own solve sees its window."""
    n = _frozen(_net())
    accessor = type(n.optimize)
    real = accessor.__call__
    seen: list[tuple[int, dict | None]] = []

    def spy(self, snapshots=None, **kw):
        win = OP.current_window(n)
        seen.append((len(snapshots), None if win is None else dict(win)))
        return real(self, snapshots, **kw)

    monkeypatch.setattr(accessor, "__call__", spy)
    _direct(n, horizon=8, overlap=4)
    (ref_len, ref_win), wins = seen[0], seen[1:]
    assert ref_len == HOURS and ref_win is None
    # 24 h cut every horizon - overlap = 4 h: six windows, the last clipped to
    # 4 h. Without the count, a run that solved no window passes the two
    # checks below on an empty list (issue 26).
    assert [length for length, _ in wins] == [8] * 5 + [4]
    assert [w["index"] for _, w in wins] == list(range(len(wins)))
    assert all(w is not None and w["network"] is n for _, w in wins)
    assert OP.current_window(n) is None  # and none after the run
