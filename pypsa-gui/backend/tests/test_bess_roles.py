"""Battery roles (DC study chain 04): each role takes its own constraints.

Load-side units follow the smoothing schedule and hold no operating reserve; generation-side units shift energy
and hold reserve; both takes reserve and shifting; an unset unit behaves as before roles existed.
"""

from __future__ import annotations

import queue

import pandas as pd
import pypsa
import pytest

from models.process_unit import RELIEF_COLUMNS
from services.adequacy.eh_columns import (
    coerce_eh_value,
    eh_columns_for,
    normalise_eh_columns,
)
from services.solver import bess_roles as R
from services.solver.operating_reserve import _AUX, assets, operating_reserve_result
from services.solver.split_storage import SplitStorageError, migrate_storage_unit
from services.solver_service import SolverConfig, build_lp_chain
from tests.test_margin_batteries import stated

PRICES = [
    10.0,
    10.0,
    200.0,
    200.0,
]  # cheap then dear: a free battery shifts from the first hours to the last
LOAD_MW = 5.0


def _network(role: str | None = None, *, second: str | None = None) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(PRICES), freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.add(
        "Generator",
        "grid",
        bus="ac",
        carrier="gas",
        p_nom=20.0,
        marginal_cost=pd.Series(PRICES, index=n.snapshots),
    )
    n.add(
        "StorageUnit",
        "bess",
        bus="ac",
        carrier="battery",
        p_nom=4.0,
        max_hours=2.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        cyclic_state_of_charge=True,
    )
    if second is not None:
        n.add(
            "StorageUnit",
            "bess2",
            bus="ac",
            carrier="battery",
            p_nom=4.0,
            max_hours=2.0,
            efficiency_store=0.95,
            efficiency_dispatch=0.95,
            cyclic_state_of_charge=True,
        )
    if role is not None:
        n.storage_units[R.COLUMN] = [role] + ([second] if second is not None else [])
    return n


def _solve(n, **cfg) -> list[str]:
    q: queue.SimpleQueue = queue.SimpleQueue()
    fn = build_lp_chain(n, SolverConfig(**cfg), q)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    out = []
    while not q.empty():
        out.append(str(q.get_nowait()))
    return out


def _net_exchange(n, name="bess") -> pd.Series:
    return n.storage_units_t.p_dispatch[name] - n.storage_units_t.p_store[name]


# ── The vocabulary ──────────────────────────────────────────────────────────


def test_every_role_maps_to_its_constraint_sets():
    assert set(R._SETS) == {"", "load_side", "generation_side", "both"}
    assert R.constraint_sets("load_side") == {"smoothing"}
    assert R.constraint_sets("generation_side") == {"reserve", "shifting"}
    assert R.constraint_sets("both") == {"smoothing", "reserve", "shifting"}
    assert R.constraint_sets("") == {"reserve", "shifting"}


def test_a_missing_role_value_reads_as_unset_and_bess_is_a_battery():
    frame = pd.DataFrame(
        {R.COLUMN: [None, float("nan"), "both"]}, index=["a", "b", "c"]
    )
    assert [R.role_of(frame, x) for x in "abc"] == ["", "", "both"]
    assert (
        R.is_battery("BESS")
        and R.is_battery("Li-ion battery")
        and not R.is_battery("PHS")
    )


def test_the_column_is_a_storage_unit_tag_and_refuses_an_unknown_role():
    columns = eh_columns_for("StorageUnit")
    assert columns["eh_bess_role"] == "bess_role"
    assert RELIEF_COLUMNS.items() <= columns.items()
    assert "eh_bess_role" not in eh_columns_for("Store")
    assert coerce_eh_value("StorageUnit", "eh_bess_role", " load_side ") == "load_side"
    assert coerce_eh_value("StorageUnit", "eh_bess_role", None) == ""
    with pytest.raises(ValueError, match="not a battery role"):
        coerce_eh_value("StorageUnit", "eh_bess_role", "grid_import")


def test_role_of_reads_unset_and_refuses_a_stale_value():
    n = _network()
    assert R.role_of(n.storage_units, "bess") == ""
    n.storage_units[R.COLUMN] = [float("nan")]
    assert R.role_of(n.storage_units, "bess") == ""
    n.storage_units[R.COLUMN] = ["sideways"]
    with pytest.raises(ValueError, match="not a battery role"):
        R.role_of(n.storage_units, "bess")


def test_normalising_keeps_the_role_column_as_text():
    n = _network("generation_side")
    normalise_eh_columns(n)
    assert n.storage_units.at["bess", R.COLUMN] == "generation_side"


# ── Shifting and the smoothing schedule ─────────────────────────────────────


@pytest.mark.parametrize("role", [None, "", "generation_side", "both"])
def test_a_shifting_battery_moves_energy_to_the_dear_hours(role):
    n = _network(role)
    logs = _solve(n)
    assert not any("BESS ROLES" in line for line in logs)
    assert R.ROW not in n.model.constraints
    net = _net_exchange(n)
    assert net.iloc[:2].sum() < -1.0 and net.iloc[2:].sum() > 1.0


def test_a_load_side_battery_holds_its_energy_without_a_schedule():
    n = _network("load_side")
    logs = _solve(n)
    assert R.ROW in n.model.constraints
    assert any("1 load-side unit(s)" in line for line in logs)
    assert _net_exchange(n).abs().max() == pytest.approx(0.0, abs=1e-6)


def test_a_load_side_battery_follows_the_smoothing_schedule():
    n = _network("load_side")
    s = pd.Series(
        [-1.0, 0.45, 0.45, 0.0], index=n.snapshots
    )  # 0.95 MWh in, 0.947 out: within the losses
    n.storage_units_t[R.SCHEDULE] = pd.DataFrame({"bess": s})
    _solve(n)
    pd.testing.assert_series_equal(_net_exchange(n), s, check_names=False, atol=1e-6)


def test_the_schedule_binds_only_the_load_side_unit():
    n = _network("load_side", second="generation_side")
    _solve(n)
    assert list(n.model.constraints[R.ROW].indexes["name"]) == ["bess"]
    assert (
        len(n.model.constraints[R.ROW].indexes["snapshot"]) == 4
    )  # exactly one row per snapshot
    assert _net_exchange(n, "bess").abs().max() == pytest.approx(0.0, abs=1e-6)
    assert _net_exchange(n, "bess2").iloc[2:].sum() > 1.0


def test_no_load_side_unit_leaves_the_chain_unchanged():
    n = _network("generation_side")
    assert R._wrap_with_bess_roles(n, None) is None
    sentinel = object()
    assert R._wrap_with_bess_roles(n, sentinel) is sentinel


# ── Operating reserve ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "role, counted",
    [
        (None, True),
        ("", True),
        ("generation_side", True),
        ("both", True),
        ("load_side", False),
    ],
)
def test_only_a_reserve_role_is_counted_in_the_operating_reserve(role, counted):
    n = _network(role)
    assert ("bess" in assets(n)["storage_units"]) is counted


def test_a_load_side_battery_holds_no_reserve_in_the_lp_and_the_held_reserve_falls():
    shares = {"reserve_share_load": 0.2}
    n = _network("load_side", second="generation_side")
    _solve(n, **shares)
    assert list(n.model.variables[_AUX].indexes["name"]) == ["bess2"]
    res = operating_reserve_result(n, (0.2, 0.0, 0.0))
    assert res["reason"] is None


# ── Split storage ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("role", ["generation_side", "both"])
def test_migration_carries_the_role_onto_the_store(role):
    n = _network(role)
    migrate_storage_unit(n, "bess")
    assert n.stores.at["bess", R.COLUMN] == role


def test_migration_refuses_a_load_side_unit():
    n = _network("load_side")
    with pytest.raises(SplitStorageError, match="smoothing schedule"):
        migrate_storage_unit(n, "bess")
    assert "bess" in n.storage_units.index


# ── The DC template and its readiness gap ──────────────────────────────────


def _dc_readiness(n):
    T = _dc()
    from services.adequacy.eh_readiness import eh_readiness
    from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides

    meta = T.TEMPLATE_META["eh_datacenter"]
    pack = apply_pack_overrides(
        _PACK_FACTORY[meta["recommended_archetype"]](), meta["pack_overrides"]
    )
    return eh_readiness(
        n,
        pack,
        budget_solves=30,
        voll=T.SOLVER_CONFIG["voll"],
        dtc_attribution=meta["dtc_attribution"],
    )


def _dc():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates as T

    return T


def test_the_dc_template_splits_its_bess_by_role():
    T = _dc()
    roles = T.BUILDERS["eh_datacenter"]().storage_units[R.COLUMN].to_dict()
    assert roles == {
        "ups_battery": "load_side",
        "bess_new": "generation_side",
        "bess_smoothing_new": "load_side",
    }
    staged = T.BUILDERS["eh_datacenter_staged"]().storage_units[R.COLUMN]
    assert (
        staged["ups_battery"] == "load_side"
        and staged["bess_smoothing_new"] == "load_side"
    )
    assert set(staged.drop(["ups_battery", "bess_smoothing_new"])) == {
        "generation_side"
    }
    assert (
        len(staged) == 2 + 3
    )  # the smoothing unit once, one generation-side unit per period


def test_the_dc_template_has_no_role_gap_and_an_unset_unit_is_one():
    T = _dc()
    n = T.BUILDERS["eh_datacenter"]()
    assert _dc_readiness(n)["bess_roles"] == {
        "units": {
            "ups_battery": "load_side",
            "bess_new": "generation_side",
            "bess_smoothing_new": "load_side",
        },
        "missing": [],
        "flagged": [],
    }
    n.add(
        "StorageUnit",
        "added_bess",
        bus="it_bus",
        carrier="battery",
        p_nom=5.0,
        max_hours=2.0,
    )
    n.storage_units.at["bess_new", R.COLUMN] = (
        "sideways"  # a stale value reads as no role
    )
    n.add(
        "StorageUnit", "pumped", bus="it_bus", carrier="PHS", p_nom=5.0, max_hours=6.0
    )  # not a battery
    ready = _dc_readiness(n)["bess_roles"]
    assert ready["missing"] == ["bess_new", "added_bess"]
    assert ready["units"]["added_bess"] is None and "pumped" not in ready["units"]


def test_readiness_lists_a_split_battery_through_its_store():
    from services.adequacy.eh_readiness import _bess_roles

    n = _network("generation_side")
    migrate_storage_unit(
        n, "bess"
    )  # the role moves to the Store; no StorageUnit is left
    assert _bess_roles(n) == {
        "units": {"bess": "generation_side"},
        "missing": [],
        "flagged": [],
    }
    n.stores.at["bess", R.COLUMN] = ""
    assert _bess_roles(n)["missing"] == ["bess"]


def test_a_network_without_roles_reports_none():
    T = _dc()
    n = T.BUILDERS["eh_datacenter"]()
    n.storage_units = n.storage_units.drop(columns=R.COLUMN)
    assert "bess_roles" not in _dc_readiness(n)


# ── C2: the fingerprint ─────────────────────────────────────────────────────

#: `(plain, exact)` of `_toy_fp_network()` without the role column, on master 746df4ad (before roles).
MASTER_FP_NO_ROLES = (
    "4ce6a2a0406fc5e376959a1ebd0d3209d01a9bb14be67daad852a9b6488bc64f",
    "1049e6704ce02950f8ea1c1556cb28642987ac619a08030a7e6d4a984aa9c803",
)


def _toy_fp_network(role=None, series=None):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "l", bus="ac", p_set=[1.0, 2.0, 1.5])
    n.add("Generator", "g", bus="ac", p_nom=10.0, marginal_cost=50.0)
    n.add("StorageUnit", "bess", bus="ac", carrier="battery", p_nom=2.0, max_hours=2.0)
    if role is not None:
        n.storage_units[R.COLUMN] = [role]
    if series is not None:
        n.storage_units_t[R.SCHEDULE] = pd.DataFrame(
            {"bess": series}, index=n.snapshots
        )
    return n


def _fps(n):
    import types

    from services.workflow_tools import _network_input_fingerprint

    ctx = types.SimpleNamespace(
        network=n, solver_state={"solver_config": {}}, user_ts={}, storage_dir=None
    )
    return _network_input_fingerprint(ctx), _network_input_fingerprint(ctx, exact=True)


def test_no_role_and_an_empty_role_column_hash_as_master():
    _fps(_toy_fp_network())  # warm-up
    assert _fps(_toy_fp_network()) == MASTER_FP_NO_ROLES
    assert _fps(_toy_fp_network(role="")) == MASTER_FP_NO_ROLES


def test_the_role_and_the_schedule_move_the_fingerprint():
    seen = {
        _fps(_toy_fp_network(**kw))
        for kw in (
            {},
            {"role": "load_side"},
            {"role": "generation_side"},
            {"role": "both"},
            {"role": "load_side", "series": [0.0, 0.0, 0.0]},
            {"role": "load_side", "series": [0.5, 0.0, -0.5]},
        )
    }
    assert len(seen) == 6
    assert MASTER_FP_NO_ROLES in seen


# ── C3, C6: flagged roles ───────────────────────────────────────────────────


def test_a_role_on_a_storage_that_is_not_a_battery_is_flagged_by_name():
    n = _network("generation_side")
    n.add("StorageUnit", "pumped", bus="ac", carrier="PHS", p_nom=4.0, max_hours=6.0)
    n.storage_units.at["pumped", R.COLUMN] = "load_side"
    assert R.notes(n) == [
        "pumped: a battery role on a storage that is not a battery (carrier 'PHS'); applied as set"
    ]
    q: queue.SimpleQueue = queue.SimpleQueue()
    R._wrap_with_bess_roles(n, None, q)
    assert "[BESS ROLES] pumped: a battery role" in str(q.get_nowait())


def test_a_load_side_store_is_flagged_as_not_enforced():
    n = _network("generation_side")
    migrate_storage_unit(n, "bess")
    n.stores.at["bess", R.COLUMN] = "load_side"
    assert R.notes(n) == [
        "bess: role not enforced in this layout (a Store takes no smoothing-schedule row)"
    ]
    n.stores.at["bess", R.COLUMN] = "both"
    assert R.notes(n) == []


# ── C4: a bad schedule is refused by name ───────────────────────────────────


@pytest.mark.parametrize(
    "series, why",
    [
        ([0.0, float("nan"), 0.0, 0.0], "has a gap"),
        ([0.0, 0.0, 0.0], "3 rows that are not the network's 4 snapshots"),
        ("shifted", "4 rows that are not the network's 4 snapshots"),
    ],
)
def test_a_bad_schedule_is_refused_before_the_solve(series, why):
    n = _network("load_side")
    if series == "shifted":
        frame = pd.DataFrame({"bess": 0.0}, index=n.snapshots + pd.Timedelta("1h"))
    else:
        frame = pd.DataFrame({"bess": series}, index=n.snapshots[: len(series)])
    n.storage_units_t[R.SCHEDULE] = frame
    with pytest.raises(ValueError, match=f"bess: the smoothing schedule .*{why}"):
        R._wrap_with_bess_roles(n, None)


def test_a_unit_missing_from_the_schedule_frame_holds_its_energy():
    n = _network("load_side")
    n.storage_units_t[R.SCHEDULE] = pd.DataFrame(
        {"other": [1.0, 2.0, 3.0, 4.0]}, index=n.snapshots
    )
    assert R.schedule(n, ["bess"], n.snapshots)["bess"].tolist() == [0.0, 0.0, 0.0, 0.0]


def test_the_row_sign_is_dispatch_minus_store():
    n = _network("load_side")
    n.storage_units_t[R.SCHEDULE] = pd.DataFrame(
        {"bess": [-1.0, 0.0, 0.0, 0.9]}, index=n.snapshots
    )
    _solve(n)
    # dispatch − store: −1 is a charge of 1 MW net, +0.9 a discharge (a flipped sign reads the opposite)
    assert _net_exchange(n).round(6).tolist() == [-1.0, 0.0, 0.0, 0.9]


# ── C5: the adequacy Monte Carlo applies the same rule ──────────────────────


@pytest.mark.parametrize(
    "role, credited",
    [(None, True), ("generation_side", True), ("both", True), ("load_side", False)],
)
def test_the_monte_carlo_credits_a_battery_by_the_same_rule(role, credited):
    from services.adequacy.mc import snapshot_inputs

    n = _network(role)
    inp = snapshot_inputs(n)
    assert ("bess" in [s.name for s in inp.storage]) is credited
    note = "bess: load-side BESS: no hourly discharge credited (ride-through is sub-hourly; issue 07)"
    assert (note in inp.storage_notes) is (not credited)


def test_hourly_credit_is_the_shifting_set():
    assert [
        R.hourly_credit(r) for r in ("", "load_side", "generation_side", "both")
    ] == [True, False, True, True]


def test_the_reserve_result_drops_a_load_side_battery_by_a_literal():
    """Same dispatch, read twice: the battery's 4 MW and 7.61 MW of held reserve leave the result."""
    n = _network("generation_side")
    _solve(n, reserve_share_load=0.2)
    held = [
        r["held_mw"]
        for r in operating_reserve_result(n, (0.2, 0.0, 0.0))["per_snapshot"]
    ]
    assert held == pytest.approx([15.0, 18.61, 19.0, 18.22], abs=1e-6)
    n.storage_units[R.COLUMN] = ["load_side"]
    held = [
        r["held_mw"]
        for r in operating_reserve_result(n, (0.2, 0.0, 0.0))["per_snapshot"]
    ]
    assert held == pytest.approx([11.0, 11.0, 19.0, 18.22], abs=1e-6)


# ── GK A: the reserve margin applies the same rule ──────────────────────────


@pytest.mark.parametrize(
    "role, firm",
    [
        (None, 20.96),
        ("", 20.96),
        ("generation_side", 20.96),
        ("both", 20.96),
        ("sideways", 20.96),  # a stale value is credited as unset; the solve refuses it
        ("load_side", 19.0),
    ],
)
def test_a_load_side_battery_holds_no_reserve_margin_firm_capacity(role, firm):
    """The 4 MW, 2 h battery is credited 4 x 0.5 (haircut, 2 h of 4) x 0.98 = 1.96 MW unless it is load-side."""
    import types

    from services.solver.adequacy import reserve_margin_facts

    n = _network(role)
    facts = reserve_margin_facts(n, types.SimpleNamespace(reserve_margin=0.1))
    period = facts["stash"]["periods"]["ALL"]
    assert period["firm_fixed_mw"] == pytest.approx(firm, abs=1e-9)
    assert period["max_achievable_mw"] == pytest.approx(firm, abs=1e-9)
    assert facts["unpriceable"] == []


def test_the_dc_templates_load_side_units_drop_out_of_the_reserve_margin():
    """ups_battery (10 MW fixed) and bess_smoothing_new (30 MW, extendable) are load-side on the template; read as
    generation-side they would add a quarter (1 h of 4) of the battery's availability each."""
    import types

    from services.solver.adequacy import reserve_margin_facts

    cfg = types.SimpleNamespace(reserve_margin=0.1)
    n = _dc().BUILDERS["eh_datacenter"]()

    def arrives(at_mv, at_it):
        """By hand (issue 07): the IT load sits behind a transformer that passes 99 %, so 1 MW there takes 1/0.99
        at the medium voltage. The peak times the lowest factor by which an hour's loads are covered."""
        load = n.loads_t.p_set.loc[pd.DatetimeIndex(period["peak_snapshots"])]
        it = load["it_load"]
        rest = load.sum(axis=1) - it
        factor = (at_mv + at_it / 0.99) / (rest + it / 0.99)
        return factor.min() * period["peak_mw"]

    held = reserve_margin_facts(n, cfg)["terms"]["ALL"]
    assert [m["name"] for m, _d in held] == ["genset_new"]  # no control is stated
    facts = reserve_margin_facts(stated(n), cfg)
    period = facts["stash"]["periods"]["ALL"]
    assert [m["name"] for m, _d in facts["terms"]["ALL"]] == ["genset_new", "bess_new"]
    # One less the bad case's hours out: failures a year x hours each.
    engine, battery = 1 - 2.26 * 478 / 8760, 1 - 1008 / 8760
    connection = (1 - 7.506e-6) * (1 - (0.0283 * 3311 + 95 / 24) / 8760)
    roof = 2.7332827 * (1 - 0.61 * 776 / 8760)  # 4 MW at the peak hours' sun
    fixed = 39.8 * connection + 40 * engine + roof
    genset, bess = 40 * engine, 30 * battery  # to be sized, at their largest
    assert period["firm_fixed_mw"] == pytest.approx(arrives(fixed, 0.0), abs=1e-6)
    assert period["max_achievable_mw"] == pytest.approx(
        arrives(fixed + genset, bess), abs=1e-6
    )
    n.storage_units.loc[["ups_battery", "bess_smoothing_new"], "eh_bess_role"] = (
        "generation_side"
    )
    facts = reserve_margin_facts(n, cfg)
    period = facts["stash"]["periods"]["ALL"]
    assert [(m["name"], d) for m, d in facts["terms"]["ALL"]][-1] == (
        "bess_smoothing_new",
        pytest.approx(battery / 4, abs=1e-12),
    )
    assert period["firm_fixed_mw"] == pytest.approx(
        arrives(fixed, 10 * battery / 4), abs=1e-6
    )
    assert period["max_achievable_mw"] == pytest.approx(
        arrives(fixed + genset, bess + (10 + 30) * battery / 4), abs=1e-6
    )


# ── GK A: the MC staleness stamp reads the roles ────────────────────────────

#: `portfolio.network_fingerprint(_toy_fp_network())` on master 746df4ad (before roles), plain and split.
MASTER_MC_FP_NO_ROLES = (
    "v2:94c8fa9581627ea825284cfad9723f5238a5b9e6d6558e18341e743f9ebbffb7"
)
MASTER_MC_FP_SPLIT_NO_ROLES = (
    "v2:c9d4488bdc3cfdb4c13a9c58aa8b6f3dc7e925ead0b19cc23e6ad1f6061465be"
)


def test_the_mc_stamp_without_roles_is_masters():
    from services.adequacy.portfolio import network_fingerprint

    assert network_fingerprint(_toy_fp_network()) == MASTER_MC_FP_NO_ROLES
    assert network_fingerprint(_toy_fp_network(role="")) == MASTER_MC_FP_NO_ROLES
    n = _toy_fp_network()
    migrate_storage_unit(n, "bess")
    assert network_fingerprint(n) == MASTER_MC_FP_SPLIT_NO_ROLES


def test_a_role_edit_moves_the_mc_stamp():
    from services.adequacy.portfolio import network_fingerprint

    assert network_fingerprint(_toy_fp_network(role="load_side")) == (
        "v2:72b574683bdcf3b0a73fad7eb6be430bca1960e3260d29e0e2b9e35d5449d941"
    )
    assert network_fingerprint(_toy_fp_network(role="generation_side")) == (
        "v2:5a7ad569768e516cdf45b211691e48fd823832f0da5eeb721fc37ad6e957ee63"
    )


def test_a_store_role_moves_the_mc_stamp_and_not_the_lp_fingerprint():
    from services.adequacy.portfolio import network_fingerprint

    n = _toy_fp_network(role="generation_side")
    migrate_storage_unit(n, "bess")
    mc, lp = network_fingerprint(n), _fps(n)
    assert mc != MASTER_MC_FP_SPLIT_NO_ROLES
    n.stores.at["bess", "eh_bess_role"] = "load_side"
    assert network_fingerprint(n) != mc
    assert _fps(n) == lp
    n.stores.at["bess", "eh_bess_role"] = ""
    assert network_fingerprint(n) == MASTER_MC_FP_SPLIT_NO_ROLES


# ── GK A: the smoothing candidate and the template objective, as literals ───


def test_the_smoothing_candidate_is_pinned():
    T = _dc()
    row = T.BUILDERS["eh_datacenter"]().storage_units.loc["bess_smoothing_new"]
    assert {
        k: row[k]
        for k in (
            "bus",
            "carrier",
            "p_nom",
            "p_nom_extendable",
            "p_nom_min",
            "p_nom_max",
            "max_hours",
            "efficiency_store",
            "efficiency_dispatch",
            "standing_loss",
            "marginal_cost",
            "cyclic_state_of_charge",
            "build_year",
            "lifetime",
            "p_min_pu",
            "p_max_pu",
            "eh_bess_role",
        )
    } == {
        "bus": "it_bus",
        "carrier": "battery",
        "p_nom": 0.0,
        "p_nom_extendable": True,
        "p_nom_min": 0.0,
        "p_nom_max": 30.0,
        "max_hours": 1.0,
        "efficiency_store": 0.95,
        "efficiency_dispatch": 0.95,
        "standing_loss": 0.0,
        "marginal_cost": 0.0,
        "cyclic_state_of_charge": True,
        "build_year": 0,
        "lifetime": 25.0,
        "p_min_pu": -1.0,
        "p_max_pu": 1.0,
        "eh_bess_role": "load_side",
    }
    assert row["capital_cost"] == pytest.approx(40911.93387104463, rel=1e-12)
    staged = T.BUILDERS["eh_datacenter_staged"]()
    srow = staged.storage_units.loc["bess_smoothing_new"]
    assert list(staged.investment_periods) == [2027, 2030, 2035]
    assert (
        srow["build_year"],
        srow["lifetime"],
        srow["p_nom_extendable"],
        srow["p_nom_max"],
    ) == (2027, 25.0, True, 30.0)
    assert srow["capital_cost"] == pytest.approx(40911.93387104463, rel=1e-12)


@pytest.mark.live_solve
def test_the_dc_template_objective_is_unchanged(monkeypatch):
    """Plain LP of the single-period template, HiGHS: 37,538,332.182 EUR on master and here (nothing built).
    Pinned before the gas engine (E5-31), so solved with the gensets of that time."""
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch, _dc())
    n = _dc().BUILDERS["eh_datacenter"]()
    status, cond = n.optimize(solver_name="highs")
    assert (status, cond) == ("ok", "optimal")
    assert n.objective == pytest.approx(37538332.182, abs=1.0)
