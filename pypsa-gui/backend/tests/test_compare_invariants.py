"""Structural invariants: additivity by metric kind, plus per-tab identities."""

from __future__ import annotations

import pytest

from models.schemas import CarrierPeriodValue
from tests import compare_local_networks as cln
from tests import compare_support as cs
from tests.golden import fixture as gf

REL = 1e-9


@pytest.fixture()
def golden(reset_backend):
    n = gf.solve_golden_network()
    gf.install_golden(n)
    return n


def _walk_period_values(obj, model_name=None, path=""):
    """Yield (model_name, field, label, CarrierPeriodValue) through the payload."""
    if isinstance(obj, CarrierPeriodValue):
        return
    model_name = model_name or type(obj).__name__
    # Class-level access (`type(obj).model_fields`), not `obj.model_fields` —
    # Pydantic 2.11 deprecates the instance-level form. Same fields either
    # way; `getattr(..., {})` keeps the fallback for non-BaseModel `obj`.
    for field in getattr(type(obj), "model_fields", {}):
        value = getattr(obj, field)
        label = f"{path}{model_name}.{field}"
        if isinstance(value, CarrierPeriodValue):
            yield model_name, field, label, value
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, CarrierPeriodValue):
                    yield model_name, field, f"{label}[{key}]", item
                else:
                    yield from _walk_period_values(item, path=f"{label}[{key}].")
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if hasattr(type(item), "model_fields"):
                    yield from _walk_period_values(item, path=f"{label}[{i}].")


def _extensive_verdict(cpv: CarrierPeriodValue) -> tuple[bool, bool]:
    """
    (judged, bad) for one EXTENSIVE-classified value — the exact skip/compare
    logic `test_every_extensive_metric_sums_across_periods` applies, factored
    out so the census test below can count what that test actually JUDGES,
    not merely what `_walk_period_values` visits. `judged=False` means one of
    the test's own `continue` conditions fired (empty `by_period`, or both
    `total` and `sum(by_period)` are ~0) and this value never reached the
    comparison line.
    """
    if not cpv.by_period:
        return False, False
    total_of_parts = sum(cpv.by_period.values())
    if abs(cpv.total) < 1e-12 and abs(total_of_parts) < 1e-12:
        return False, False
    bad = cpv.total == 0 or abs(total_of_parts / cpv.total - 1.0) > 1e-6
    return True, bad


def _intensive_verdict(cpv: CarrierPeriodValue) -> tuple[bool, bool]:
    """(judged, bad) for one INTENSIVE-classified value — mirrors
    `test_no_intensive_metric_is_the_sum_of_its_periods`'s skip/compare logic."""
    parts = list(cpv.by_period.values())
    if len(parts) < 2 or abs(cpv.total) < 1e-12:
        return False, False
    if all(abs(p) < 1e-12 for p in parts):
        return False, False
    bad = abs(sum(parts) / cpv.total - 1.0) < 1e-6
    return True, bad


def test_every_extensive_metric_sums_across_periods(golden):
    s = cs.summarise(golden)
    bad = []
    for tab in cs.TAB_FIELDS:
        for model_name, field, label, cpv in _walk_period_values(s[tab]):
            if cs.classify(model_name, field) != cs.EXTENSIVE:
                continue
            judged, is_bad = _extensive_verdict(cpv)
            if judged and is_bad:
                total_of_parts = sum(cpv.by_period.values())
                bad.append(
                    f"{tab}: {label} total={cpv.total!r} "
                    f"sum(by_period)={total_of_parts!r}"
                )
    assert not bad, (
        "extensive metrics whose periods do not sum to the total:\n  "
        + "\n  ".join(bad)
    )


# Tabs where every visited value is legitimately skipped by BOTH additivity
# tests' own guard clauses, on the current golden fixture, and why. Not a
# code defect — see each reason. If a future fixture change makes one of
# these judge something, that's fine (the exclusion just stops applying);
# the risk this dict guards against is a REGRESSION that silently drops a
# currently-judged tab to zero, which is exactly what the assertion below
# still catches for every tab NOT in this dict.
KNOWN_VACUOUS_TABS = {
    "lost_load": (
        "summarise() passes a nonexistent project_dir (see its own "
        "docstring), so _compute_lost_load_summary takes the "
        "no-results_state.pkl-capture branch: total_mwh/total_cost_meur are "
        "visited (CarrierPeriodValue defaults, not None) but always "
        "total=0.0 with by_period={}, so _extensive_verdict's "
        "`if not cpv.by_period` trips every time — 2 visited, 0 judged."
    ),
    "curtailment": (
        "the golden fixture has no generator with a time-varying p_max_pu "
        "profile, so curtailment is always exactly 0: total_gwh and "
        "system_rate_pct are visited but total=0.0 with by_period={}, "
        "tripping the same not-by_period / len(parts)<2 skip in both "
        "verdict helpers — 2 visited, 0 judged."
    ),
    "storage_cycling": (
        "verified directly against the solved network (not inferred from the "
        "summary alone): n.storage_units_t.p['bess'] is exactly 0.0 on all "
        "48 snapshots — the golden fixture has no time-varying p_max_pu or "
        "p_set anywhere (flat solar output, flat demand every snapshot in a "
        "period), so a zero-cost storage unit has no arbitrage incentive to "
        "ever charge/discharge and _compute_storage_cycling_summary "
        "(routers/compare.py) correctly reports 0 throughput from that all-"
        "zero dispatch. cycles_by_carrier / StorageUnitCycles.cycles are "
        "INTENSIVE with total=0.0 -> _intensive_verdict's `abs(cpv.total) < "
        "1e-12` skip trips; StorageUnitCycles.throughput_mwh is EXTENSIVE "
        "with total=0.0 and sum(by_period)=0.0 -> _extensive_verdict's "
        "both-near-zero skip trips. 3 visited, 0 judged. This is a genuine "
        "GOLDEN-FIXTURE COVERAGE GAP (storage-cycling additivity is never "
        "actually exercised by this suite), not a code defect in the "
        "compute function or the KIND registry — flagged for the fixture "
        "owner rather than fixed here, since fixture composition is "
        "deliberately incident-driven per its own module docstring."
    ),
}


def test_the_walk_visits_a_meaningful_number_of_period_values(golden):
    """
    Guard against both additivity tests above passing vacuously — but count
    what they actually JUDGE (reached the comparison line), not merely what
    `_walk_period_values` visits. Counting visits is not enough: `curtailment`
    visits 2 values (`total_gwh`, `system_rate_pct`) on this fixture and BOTH
    are skipped by every additivity test's own guard clause (`by_period={}`),
    so a regression confined entirely to curtailment's additivity logic would
    still show "2 visited" and pass a visited-only check while the two real
    tests silently checked nothing for that tab.

    Reusing `_extensive_verdict` / `_intensive_verdict` — the exact functions
    the two additivity tests call — means this test's judged-count can only
    go to zero for a tab for the same reason the additivity tests' own
    per-value skip would, so there is no separate "the census test's skip
    logic drifted from the real tests'" failure mode to worry about.

    `lost_load` and `curtailment` judge zero values on THIS fixture for
    documented, non-defect reasons (see `KNOWN_VACUOUS_TABS`) and are
    excluded from the "must judge something" assertion below. Every other
    tab must judge at least one real comparison on this solved, multi-period,
    multi-carrier network — a tab judged zero times cannot read as covered.
    """
    s = cs.summarise(golden)
    judged_counts = {tab: 0 for tab in cs.TAB_FIELDS}
    for tab in cs.TAB_FIELDS:
        for model_name, field, label, cpv in _walk_period_values(s[tab]):
            kind = cs.classify(model_name, field)
            if kind == cs.EXTENSIVE:
                judged, _ = _extensive_verdict(cpv)
            elif kind == cs.INTENSIVE:
                judged, _ = _intensive_verdict(cpv)
            else:
                judged = False
            judged_counts[tab] += judged

    unexpectedly_vacuous = {
        tab: n
        for tab, n in judged_counts.items()
        if n == 0 and tab not in KNOWN_VACUOUS_TABS
    }
    assert not unexpectedly_vacuous, (
        "tabs where neither additivity test performed a single real "
        f"comparison, and this is not a documented fixture limitation: "
        f"{unexpectedly_vacuous} (full judged census: {judged_counts})"
    )


def test_no_intensive_metric_is_the_sum_of_its_periods(golden):
    """
    The mirror image, and the one that catches a well-meant "fix". An
    intensive metric equal to the sum of its periods on a multi-period network
    means someone applied the additivity rule where it does not belong.
    Skips the degenerate cases where sum and mean coincide.
    """
    s = cs.summarise(golden)
    bad = []
    for tab in cs.TAB_FIELDS:
        for model_name, field, label, cpv in _walk_period_values(s[tab]):
            if cs.classify(model_name, field) != cs.INTENSIVE:
                continue
            judged, is_bad = _intensive_verdict(cpv)
            if judged and is_bad:
                bad.append(f"{tab}: {label} total={cpv.total!r} == sum(by_period)")
    assert not bad, "intensive metrics reported as a sum:\n  " + "\n  ".join(bad)


# ── Task 5: Capacity tab — internal identity ────────────────────────────────


def test_no_periods_installed_capacity_exceeds_the_total(golden):
    """
    Corrects `test_installed_capacity_total_is_at_least_the_sum_of_its_
    vintages` (removed): that test asserted `sum(by_period.values()) <=
    total`, which is the WRONG property. `_bucket_replicate_per_period`
    (routers/compare.py) deliberately replicates brownfield capacity into
    EVERY period's `by_period` bucket WITHOUT re-adding it to `total` — its
    own docstring explains why: without replication, switching the Compare
    View's period selector from "All" to a single period would make
    in-service brownfield capacity vanish from the bar. So `by_period[P]` is
    the capacity IN SERVICE during period P (a level), not a per-period
    increment — summing levels across periods is meaningless, which is
    exactly why `compare_support.py`'s KIND registry classifies this field as
    STOCK rather than EXTENSIVE.

    The invariant that DOES hold structurally, for every period P
    independently: `total = ini + sum(all deltas)`, `by_period[P] = ini +
    sum(deltas attributed to P)`, and every delta is >= 0 (capacity never
    shrinks in `_walk_plain` / `_walk_vintages`) — so no single period's
    level can exceed the horizon-total installed stock.
    """
    cap = cs.summarise(golden)["capacity"]
    for carrier, cpv in cap.capacity_mw_by_carrier.items():
        for period, value in cpv.by_period.items():
            assert value <= cpv.total * (1 + 1e-9), (
                f"{carrier}[{period}]: in-service capacity {value} exceeds "
                f"installed total {cpv.total}"
            )


def test_new_capacity_never_exceeds_installed_capacity(golden):
    cap = cs.summarise(golden)["capacity"]
    for carrier, new in cap.new_capacity_mw_by_carrier.items():
        installed = cap.capacity_mw_by_carrier.get(carrier)
        assert installed is not None, f"{carrier} has new build but no installed entry"
        assert new.total <= installed.total * (1 + 1e-9)


# ── Task 6: Dispatch tab — internal identity ────────────────────────────────


def test_dispatch_energy_uses_the_generators_weighting_basis(golden):
    """
    Energy must be weighted by snapshot_weightings.generators — the basis
    n.statistics() and the Results-tab KPIs use. Recomputed here from PyPSA
    primitives so a change of basis in compare.py fails loudly.
    """
    from services import period_utils

    disp = cs.summarise(golden)["dispatch"]
    w = period_utils.snapshot_weights(golden, "generators", golden.snapshots)
    p = golden.generators_t.p
    expected_gwh = {}
    for gen in golden.generators.index:
        carrier = str(golden.generators.at[gen, "carrier"] or "unknown").lower()
        expected_gwh[carrier] = (
            expected_gwh.get(carrier, 0.0) + float((p[gen] * w).sum()) / 1e3
        )
    for carrier, want in expected_gwh.items():
        got = disp.dispatch_gwh_by_carrier.get(carrier)
        assert got is not None, f"carrier {carrier} missing from dispatch tab"
        assert got.total == pytest.approx(want, rel=1e-6)


# ── Task 7: Line loading tab — internal identity ────────────────────────────
#
# NOTE on suspect S2 (Task 15) — RESOLVED, see the dedicated section below.
# `_compute_loading_summary` (routers/compare.py) built its weights via
# `_build_snapshot_weights(n)` with NO explicit column argument, which
# defaults to the "objective" (COST) basis — not "generators" (ENERGY/HOURS),
# the basis `test_dispatch_energy_uses_the_generators_weighting_basis` above
# insists dispatch GWh use. On the golden fixture `snapshot_weightings
# ["objective"]` and `["generators"]` are identical (both flat 1.0), so the
# two invariants immediately below hold under EITHER basis and cannot
# distinguish which one `_compute_loading_summary` is actually using — a
# green run of these two is NOT evidence the weighting-basis choice is
# correct, only that peak/mean/binding-hours arithmetic is internally
# consistent. `build_weighting_basis_network` (compare_local_networks.py)
# separates the two bases for real; see "Task 15: weighting basis" below for
# the measurement and the fix (binding_hours only — mean_loading and the
# Prices tab were measured to need no change; see findings
# docs/superpowers/findings/2026-08-03-compare-tab-correctness.md §S2).


def test_binding_hours_never_exceed_the_horizon(golden):
    from services import period_utils

    loading = cs.summarise(golden)["loading"]
    horizon_hours = float(
        period_utils.snapshot_weights(golden, "generators", golden.snapshots).sum()
    )
    for entry in loading.lines:
        assert entry.binding_hours.total <= horizon_hours * (1 + 1e-9), (
            f"{entry.name}: {entry.binding_hours.total} h binding of "
            f"{horizon_hours} h horizon"
        )


def test_mean_loading_never_exceeds_peak_loading(golden):
    for entry in cs.summarise(golden)["loading"].lines:
        assert entry.mean_loading.total <= entry.peak_loading.total + 1e-9, entry.name


# ── Task 15: weighting basis (suspect S2) ───────────────────────────────────
#
# `build_weighting_basis_network` (compare_local_networks.py) is a flat,
# 4-snapshot, two-bus network with a thermally-limited Line that is
# congested (loading == 1.0, the >=0.99 binding threshold) at 3 of its 4
# snapshots and uncongested (loading 0.8) at the 4th — verified directly
# against the solved network's `lines_t.p0` in the network's own docstring
# before any assertion below was written. `snapshot_weightings` are then
# overwritten UNIFORMLY across every snapshot (`objective=1.0`,
# `generators=3.0` — the exact `_rep_week_network` recipe from the Task 15
# brief), on a flat network so no `investment_period_weightings.years`
# multiplier is in play — a clean 3x divergence between the two bases with
# nothing else confounding it.


@pytest.fixture()
def weighting_basis_net(reset_backend):
    from tests import compare_local_networks as cln

    n = cln.solve_weighting_basis_network()
    n.snapshot_weightings["objective"] = 1.0
    n.snapshot_weightings["generators"] = 3.0
    return n


def test_binding_hours_use_the_energy_basis_not_the_cost_basis(weighting_basis_net):
    """
    Suspect S2, CONFIRMED and fixed: `_compute_loading_summary` called
    `_build_snapshot_weights(n)` with no explicit column, defaulting to the
    "objective" (COST) basis, for a quantity — `binding_hours` — that is a
    raw, un-normalized SUM of weight over the snapshots where a branch is
    loaded >= 99%. A sum is not invariant to which basis is used (unlike
    `mean_loading` below), so this was a real, observable defect: PyPSA's
    own `optimization/constraints.py` calls the `generators` column
    "elapsed hours" in a code comment, and `statistics/expressions.py::
    transmission()` weights branch-flow -> MWh conversion by `generators`,
    never `objective` — the same basis
    `test_dispatch_energy_uses_the_generators_weighting_basis` (Task 6, above
    the Task 7 section) already requires for dispatch GWh.

    Fix applied: `routers/compare.py::_compute_loading_summary`'s one
    `weights = _build_snapshot_weights(n)` call site now reads
    `_build_snapshot_weights(n, "generators")`.
    """
    import routers.compare as CMP
    from services import period_utils

    n = weighting_basis_net
    gen_hours = float(period_utils.snapshot_weights(n, "generators", n.snapshots).sum())
    obj_hours = float(period_utils.snapshot_weights(n, "objective", n.snapshots).sum())
    assert gen_hours != pytest.approx(obj_hours), "fixture failed to separate the bases"
    assert gen_hours == pytest.approx(12.0)
    assert obj_hours == pytest.approx(4.0)

    loading = CMP._compute_loading_summary(n, [], False, True)
    entries = {e.name: e for e in loading.lines}
    assert "L1" in entries, "the thermally-limited line is missing from the loading tab"
    l1 = entries["L1"]

    # 3 of 4 snapshots bind (loading == 1.0 >= 0.99; snapshot 0 is 0.8, below
    # threshold) — measured directly against lines_t.p0 in the network's own
    # docstring. On the ENERGY basis that is 3 x 3.0 = 9.0 h; on the (wrong)
    # COST basis it would be 3 x 1.0 = 3.0 h.
    assert l1.binding_hours.total == pytest.approx(9.0), (
        f"binding_hours={l1.binding_hours.total} h — expected the ENERGY "
        f"basis (9.0 h); 3.0 h would mean the COST basis is still in use"
    )


def test_mean_loading_is_invariant_to_the_weighting_basis(weighting_basis_net):
    """
    `mean_loading` is a snapshot-weighted MEAN
    (Sum(loading*w) / Sum(w)): the same weight series appears in both the
    numerator and the denominator, so a UNIFORM rescaling of the weighting
    column cancels algebraically — unlike `binding_hours` (a raw sum), this
    quantity is mathematically unaffected by which of the two (uniformly
    scaled) bases is used. Measured directly: 0.95 either way, matching the
    brief's own prediction ("a uniform scaling cancels — it may be
    unaffected"). The loading-tab fix above still moves this quantity onto
    the `generators` basis (they share one `weights` variable), which is
    also the more principled choice on its own terms (a physical
    dispatch/loading average, the same family as PyPSA's `transmission()`
    statistic) — but no numeric change was needed or observed here.
    """
    import routers.compare as CMP

    n = weighting_basis_net
    loading = CMP._compute_loading_summary(n, [], False, True)
    l1 = {e.name: e for e in loading.lines}["L1"]
    # loading = [0.8, 1.0, 1.0, 1.0]; weighted mean with EITHER a uniform
    # 1.0-per-snapshot or 3.0-per-snapshot weight series is 3.8/4 = 0.95.
    assert l1.mean_loading.total == pytest.approx(0.95, rel=1e-9)


def test_price_statistics_are_invariant_to_the_weighting_basis_under_uniform_scaling(
    weighting_basis_net,
):
    """
    Suspect S2, prices half: MEASURED to need no fix — CLEARED, left
    unchanged. `_compute_prices_summary` uses the same un-parameterised
    `_build_snapshot_weights(n)` (objective/cost basis) for both the
    101-point weighted duration curve AND `mean_price`/`median_price`/
    `p90_price`. Both are ratios/positions built from ONE weight series
    appearing on both sides of a scale (the duration curve's sample index is
    `searchsorted(cum_w, linspace(0, total_w, 101))`; the stats are a
    weighted mean/quantile) — under the UNIFORM per-snapshot rescaling this
    fixture (and a typical representative-period run) produces, both are
    provably invariant, the same cancellation as `mean_loading` above.

    Measured here by recomputing `_compute_prices_summary` on a SECOND,
    independently solved copy of the same network with `objective` set to
    the value `generators` carries on the first (3.0 instead of 1.0) —
    mimicking "what if this call site read the generators column instead" —
    and confirming both `mean_price` and the full `duration_curve` array
    come back identical. PyPSA's own `statistics/expressions.py::revenue()`
    (weights price x dispatch by `.objective`) and `market_value()` (divides
    that by `.generators`-weighted supply) also treat price/revenue
    aggregation as legitimately living on the `objective` basis — a second,
    independent reason not to blindly copy the loading-tab fix here.
    """
    from tests import compare_local_networks as cln
    import routers.compare as CMP

    n = weighting_basis_net
    prices = CMP._compute_prices_summary(n, [], False, True)

    n2 = cln.solve_weighting_basis_network()
    n2.snapshot_weightings["objective"] = 3.0  # the value `generators` carries above
    prices2 = CMP._compute_prices_summary(n2, [], False, True)

    assert prices2.mean_price.total == pytest.approx(prices.mean_price.total, rel=1e-9)
    assert prices2.duration_curve == pytest.approx(prices.duration_curve, rel=1e-9)


# ── Task 8: Prices tab — internal identity ──────────────────────────────────


def test_the_duration_curve_is_monotonically_non_increasing(golden):
    curve = cs.summarise(golden)["prices"].duration_curve
    assert curve, "empty duration curve on a solved network"
    assert all(curve[i] >= curve[i + 1] - 1e-9 for i in range(len(curve) - 1)), (
        "duration curve is not sorted descending"
    )


def test_price_statistics_lie_inside_the_observed_range(golden):
    pr = cs.summarise(golden)["prices"]
    assert pr.min_price - 1e-9 <= pr.median_price.total <= pr.max_price + 1e-9
    assert pr.min_price - 1e-9 <= pr.mean_price.total <= pr.max_price + 1e-9
    for carrier, stats in pr.by_carrier_stats.items():
        assert pr.min_price - 1e-9 <= stats.mean_price.total <= pr.max_price + 1e-9, (
            carrier
        )


# ── Task 9: Emissions tab — internal identity ───────────────────────────────


def test_per_carrier_emissions_sum_to_the_total(golden):
    em = cs.summarise(golden)["emissions"]
    parts = sum(c.total for c in em.by_carrier_kt.values())
    assert parts == pytest.approx(em.total_kt.total, rel=1e-6)


def test_intensity_is_total_emissions_over_total_generator_dispatch(golden):
    """
    The brief's hypothesis (``intensity = total emissions / total LOAD``,
    i.e. ``DispatchComparison.total_load_gwh``) does NOT hold — measured
    directly, dividing by load gives 131.746 kg/MWh against a reported
    125.758 kg/MWh, a ~4.8% gap that is not rounding noise.

    `_compute_emissions_summary`'s own docstring says "Intensity = total kt
    x 1000 / total dispatch GWh x 1000 = kg/MWh", and its code builds
    `total_dispatch_mwh` by summing EVERY column of `n.generators_t.p`
    (every carrier, including zero-emission ones, weighted by the
    "generators" snapshot-weighting column x investment-period years)
    BEFORE the co2-intensity filter — i.e. total GENERATOR dispatch, not
    total load. `total_load_gwh` is a different quantity entirely: it sums
    `n.loads` magnitude across every bus, mixing electricity-MWh and
    H2-MWh loads without unit conversion, with no relation to what the
    generators produced.

    Measured on the golden fixture: total generator dispatch = 67.8857 GWh
    (gas 42.6857 + solar 21.6 + diesel 3.6) vs `total_load_gwh.total` =
    64.8 GWh. Dividing total emissions by generator dispatch reproduces the
    reported intensity exactly (ratio 1.0000000000000002) — pinning that as
    the actual definition, per the brief's own guidance to check the
    denominator before assuming the numerator is wrong.
    """
    from services import period_utils

    s = cs.summarise(golden)
    em = s["emissions"]
    w = period_utils.snapshot_weights(golden, "generators", golden.snapshots)
    p = golden.generators_t.p
    total_gen_mwh = float((p.multiply(w, axis=0)).sum().sum())
    if total_gen_mwh <= 0:
        pytest.skip("no generator dispatch in the fixture — intensity is undefined")
    # kt -> kg is a factor of 1e6; total_gen_mwh is already in MWh.
    expected = em.total_kt.total * 1e6 / total_gen_mwh
    assert em.intensity_kg_per_mwh.total == pytest.approx(expected, rel=1e-6)


# ── Task 10: Economics tab — the LCOE quotient (suspect S3) ─────────────────


def test_lcoe_is_total_cost_over_total_energy(golden):
    """
    Suspect S3: `_compute_economics_summary`'s docstring says
    ``capex (EUR/yr)`` and ``LCOE = (Sum capex + Sum opex) / Sum dispatch_MWh``.
    If capex were a per-YEAR rate while dispatch is horizon-summed, LCOE
    would be low by the horizon's year count. The golden fixture spans 15
    modelled years (GOLDEN_YEARS = (5, 10)), so that confusion would show up
    as a ~15x ratio between the reported LCOE and this identity's
    prediction — not a subtle few percent.

    Measured: for every carrier with positive dispatch (gas, solar, diesel,
    h2) the reported/expected ratio is exactly 1.0. S3 is CLEARED —
    `_capex_commitment` (routers/compare.py) already scales CAPEX by
    ``Sum years_in_period`` before it reaches this quotient (its own
    docstring: "FULL-HORIZON basis"), unlike the sibling
    `services/asset_results/compute.py` bug (fixed 2026-08-03, commit
    922eb4d0) this suspicion was modelled on.
    """
    econ = cs.summarise(golden)["economics"]
    checked = 0
    for carrier, e in econ.by_carrier.items():
        if e.dispatch_gwh.total <= 0:
            continue
        expected = ((e.capex_meur.total + e.opex_meur.total) * 1e6) / (
            e.dispatch_gwh.total * 1e3
        )
        assert e.lcoe_eur_per_mwh.total == pytest.approx(expected, rel=1e-6), (
            f"{carrier}: LCOE {e.lcoe_eur_per_mwh.total} != "
            f"(capex {e.capex_meur.total} + opex {e.opex_meur.total}) M€ / "
            f"{e.dispatch_gwh.total} GWh"
        )
        checked += 1
    assert checked >= 1, "no carrier with positive dispatch — vacuous test"


# ── Task 11: Curtailment tab — internal identity ────────────────────────────
#
# The golden fixture is PROVABLY vacuous here (see KNOWN_VACUOUS_TABS
# ["curtailment"] above): no generator carries a time-varying `p_max_pu`, so
# nothing is ever curtailed and both `total_gwh`/`system_rate_pct` come back
# `total=0.0, by_period={}`. `tests/golden/fixture.py` must NOT change — it
# would perturb every other test's LP optimum (task-11/12/13 brief) — so
# these two tests solve their OWN tiny curtailment-forcing network from
# `compare_local_networks.py` instead of `golden`. See that module's
# `build_curtailment_network` docstring for why it actually curtails: a
# single renewable generator with a time-varying `p_max_pu` profile, and a
# load fixed below every snapshot's available power, with no storage/export
# to absorb the surplus.


@pytest.fixture()
def curtailment_net(reset_backend):
    return cln.solve_curtailment_network()


def test_per_carrier_curtailment_sums_to_the_total(curtailment_net):
    cur = cs.summarise(curtailment_net)["curtailment"]
    assert cur.total_gwh.total > 0, (
        "curtailment-forcing network produced no curtailment — fixture is broken"
    )
    parts = sum(c.total for c in cur.by_carrier_gwh.values())
    assert parts == pytest.approx(cur.total_gwh.total, rel=1e-6)


def test_curtailment_rate_is_a_percentage_between_zero_and_one_hundred(curtailment_net):
    cur = cs.summarise(curtailment_net)["curtailment"]
    assert cur.rate_pct_by_carrier, "no per-carrier curtailment rate produced"
    for carrier, rate in cur.rate_pct_by_carrier.items():
        assert -1e-9 <= rate.total <= 100.0 + 1e-9, f"{carrier}: {rate.total}%"
    assert -1e-9 <= cur.system_rate_pct.total <= 100.0 + 1e-9
    # Canary against a degenerate always-0%/always-100% pass: on this
    # fixture the true rate is a non-trivial 75% (240 MWh curtailed of
    # 320 MWh available — see build_curtailment_network's docstring).
    assert cur.system_rate_pct.total == pytest.approx(75.0, rel=1e-6)


# ── Task 12: Lost load tab — internal identity ──────────────────────────────
#
# Vacuous on golden for a DIFFERENT reason than curtailment: `compare_
# support.summarise()` deliberately passes a nonexistent `project_dir` (its
# own docstring explains why — the golden network is installed purely
# in-memory via `install_golden`, with no project directory and therefore no
# `results_state.pkl`). Per the task-12 brief: "Prefer a separate,
# locally-built network... over mutating the shared fixture" — chosen here
# because adding a VOLL slack to `golden` would shed load on that network
# and perturb every other test's LP optimum, exactly the risk the brief
# warns against. This also does NOT need a solve — `_compute_lost_load_
# summary` reads the VOLL-slack capture entirely from a `results_state.pkl`
# written straight into a temp directory (the format `write_lost_load_
# capture` in compare_local_networks.py documents and reproduces byte-for-
# byte against `solver_service._capture_and_remove_slacks`).


def _solved_lost_load(tmp_path):
    """
    Build a tiny 2-bus network + write a `results_state.pkl` VOLL capture
    into `tmp_path`, then call `_compute_lost_load_summary` DIRECTLY with
    that directory and `has_solve=True` passed explicitly (bypassing the
    dispatch-freshness classifier entirely, since no LP ever ran — the
    capture format is what's under test here, not solve-derived state).
    `periods=[]`/`is_multi=False` mirrors a flat, single-period network.
    """
    import routers.compare as CMP

    n = cln.build_lost_load_network()
    cln.write_lost_load_capture(
        tmp_path,
        n,
        per_bus_mwh={"bus_elec": [10.0, 5.0, 0.0, 0.0], "bus_h2": [0.0, 0.0, 8.0, 2.0]},
        voll=3000.0,
    )
    return CMP._compute_lost_load_summary(tmp_path, n, [], False, True)


def test_lost_load_cost_is_energy_times_voll(tmp_path):
    ll = _solved_lost_load(tmp_path)
    assert ll.available, "lost-load capture did not register as available"
    assert ll.total_mwh.total > 0, "lost-load capture produced zero shed energy"
    expected_meur = ll.total_mwh.total * ll.voll_eur_per_mwh / 1e6
    assert ll.total_cost_meur.total == pytest.approx(expected_meur, rel=1e-6)


def test_per_bus_and_per_carrier_lost_load_agree_with_the_total(tmp_path):
    ll = _solved_lost_load(tmp_path)
    assert ll.available
    assert ll.by_bus, "no per-bus lost-load rows produced"
    assert ll.by_carrier, "no per-carrier lost-load rows produced"
    assert sum(b.energy_mwh.total for b in ll.by_bus) == pytest.approx(
        ll.total_mwh.total, rel=1e-6
    )
    assert sum(c.energy_mwh.total for c in ll.by_carrier) == pytest.approx(
        ll.total_mwh.total, rel=1e-6
    )


# ── Task 13: Storage cycling tab — oracle ────────────────────────────────────
#
# Vacuous on golden because `storage_units_t.p['bess']` is EXACTLY 0.0 on all
# 48 snapshots (verified directly against the solved network, twice) — flat
# solar output and flat demand every snapshot leave a zero-cost battery with
# no arbitrage incentive to ever move. See KNOWN_VACUOUS_TABS
# ["storage_cycling"] above.
#
# Denominator resolution (the brief's open question): `_compute_storage_
# cycling_summary`'s own code already divides by 2 × energy_capacity
# (routers/compare.py: `cycles_pp[p_str] = tp / (2 * ec_p)` for the
# per-period case, and the flat-network fallback `tp_total / (2 *
# final_ec)`), and `CompareView.tsx`'s own tab description agrees verbatim:
# "One cycle = a full charge + discharge of total energy capacity", with the
# chart subtitle spelling out the literal formula "Σ |p| × Δt ÷ (2 × Σ
# p_nom_opt × max_hours)". Code and UI already agree — 2× is CONFIRMED
# correct (no fix needed), so the brief's oracle formula is used UNCHANGED
# below.


@pytest.fixture()
def storage_cycling_flat(reset_backend):
    return cln.solve_storage_cycling_flat_network()


@pytest.fixture()
def storage_cycling_multi(reset_backend):
    return cln.solve_storage_cycling_multi_network()


def test_cycles_are_throughput_over_twice_the_energy_capacity(storage_cycling_flat):
    """
    One equivalent full cycle = a full charge AND discharge, so the
    denominator is 2 × energy capacity. Σ|p| counts both halves.

    Deliberately a FLAT (single-period) network: on a multi-period network
    `cycles.total` is the AVERAGE of per-period cycles (see the horizon test
    below and `build_storage_cycling_flat_network`'s docstring) — a
    DIFFERENT quantity than throughput/(2×capacity) by a factor of the
    period count, which would turn this into a false failure rather than a
    real one.
    """
    sc = cs.summarise(storage_cycling_flat)["storage_cycling"]
    assert sc.by_unit, "no storage units in the summary"
    judged = 0
    for u in sc.by_unit:
        if u.energy_mwh <= 0:
            continue
        expected = u.throughput_mwh.total / (2.0 * u.energy_mwh)
        assert u.cycles.total == pytest.approx(expected, rel=1e-6), (
            f"{u.name}: cycles {u.cycles.total} vs throughput "
            f"{u.throughput_mwh.total} / (2 × {u.energy_mwh})"
        )
        judged += 1
    assert judged >= 1, "no storage unit had positive energy capacity — vacuous"
    # Canary against a degenerate 0-cycles pass: the fixture is built so the
    # battery fully charges and discharges once per low/high load pair,
    # twice a day across the 8-snapshot horizon.
    assert sc.by_unit[0].cycles.total == pytest.approx(2.0, rel=1e-6)


def test_horizon_cycles_are_the_average_of_periods_not_the_sum(storage_cycling_multi):
    """
    Documented behaviour: a unit cycling 2.0×/period in every period reads
    2.0 for the horizon, not 4.0 (the golden fixture's own docstring example
    is 100×/yr reading 100, not 300 — same rule, smaller numbers here).
    Guards against a well-meant additivity "fix".
    """
    sc = cs.summarise(storage_cycling_multi)["storage_cycling"]
    judged = 0
    for u in sc.by_unit:
        if len(u.cycles.by_period) < 2:
            continue
        parts = list(u.cycles.by_period.values())
        assert u.cycles.total == pytest.approx(sum(parts) / len(parts), rel=1e-6), (
            u.name
        )
        judged += 1
    assert judged >= 1, "no storage unit had >= 2 periods of cycling — vacuous"
    # Canary: naive SUM would read 4.0 here; the correct AVERAGE is 2.0 — the
    # two must differ, or this test can't tell a "fixed" additivity bug from
    # a fixture that never exercised the distinction at all.
    naive_sum = sum(sc.by_unit[0].cycles.by_period.values())
    assert sc.by_unit[0].cycles.total == pytest.approx(2.0, rel=1e-6)
    assert naive_sum == pytest.approx(4.0, rel=1e-6)
    assert sc.by_unit[0].cycles.total != pytest.approx(naive_sum, rel=1e-6)
