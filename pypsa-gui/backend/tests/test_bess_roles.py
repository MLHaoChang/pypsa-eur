"""Battery roles (DC study chain 04): each role takes its own constraints.

Load-side units follow the smoothing schedule and hold no operating reserve; generation-side units shift energy
and hold reserve; both takes reserve and shifting; an unset unit behaves as before roles existed.
"""

from __future__ import annotations

import queue

import pandas as pd
import pypsa
import pytest

from models.energy_hub import EH_BESS_ROLES
from services.adequacy.eh_columns import coerce_eh_value, eh_columns_for, normalise_eh_columns
from services.solver import bess_roles as R
from services.solver.operating_reserve import _AUX, assets, operating_reserve_result
from services.solver.split_storage import SplitStorageError, migrate_storage_unit
from services.solver_service import SolverConfig, build_lp_chain

PRICES = [10.0, 10.0, 200.0, 200.0]  # cheap then dear: a free battery shifts from the first hours to the last
LOAD_MW = 5.0


def _network(role: str | None = None, *, second: str | None = None) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(PRICES), freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.add("Generator", "grid", bus="ac", carrier="gas", p_nom=20.0,
          marginal_cost=pd.Series(PRICES, index=n.snapshots))
    n.add("StorageUnit", "bess", bus="ac", carrier="battery", p_nom=4.0, max_hours=2.0,
          efficiency_store=0.95, efficiency_dispatch=0.95, cyclic_state_of_charge=True)
    if second is not None:
        n.add("StorageUnit", "bess2", bus="ac", carrier="battery", p_nom=4.0, max_hours=2.0,
              efficiency_store=0.95, efficiency_dispatch=0.95, cyclic_state_of_charge=True)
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
    assert set(R._SETS) == set(EH_BESS_ROLES)
    assert R.constraint_sets("load_side") == {R.SMOOTHING}
    assert R.constraint_sets("generation_side") == {R.RESERVE, R.SHIFTING}
    assert R.constraint_sets("both") == {R.SMOOTHING, R.RESERVE, R.SHIFTING}
    assert R.constraint_sets("") == {R.RESERVE, R.SHIFTING}


def test_the_column_is_a_storage_unit_tag_and_refuses_an_unknown_role():
    assert eh_columns_for("StorageUnit") == {"eh_bess_role": "bess_role"}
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
    s = pd.Series([-1.0, 0.45, 0.45, 0.0], index=n.snapshots)  # 0.95 MWh in, 0.947 out: within the losses
    n.storage_units_t[R.SCHEDULE] = pd.DataFrame({"bess": s})
    _solve(n)
    pd.testing.assert_series_equal(_net_exchange(n), s, check_names=False, atol=1e-6)


def test_the_schedule_binds_only_the_load_side_unit():
    n = _network("load_side", second="generation_side")
    _solve(n)
    assert list(n.model.constraints[R.ROW].indexes["name"]) == ["bess"]
    assert _net_exchange(n, "bess").abs().max() == pytest.approx(0.0, abs=1e-6)
    assert _net_exchange(n, "bess2").iloc[2:].sum() > 1.0


def test_no_load_side_unit_leaves_the_chain_unchanged():
    n = _network("generation_side")
    assert R._wrap_with_bess_roles(n, None) is None
    sentinel = object()
    assert R._wrap_with_bess_roles(n, sentinel) is sentinel


# ── Operating reserve ───────────────────────────────────────────────────────


@pytest.mark.parametrize("role, counted", [(None, True), ("", True), ("generation_side", True), ("both", True),
                                           ("load_side", False)])
def test_only_a_reserve_role_is_counted_in_the_operating_reserve(role, counted):
    n = _network(role)
    assert ("bess" in assets(n)["storage_units"]) is counted


def test_a_load_side_battery_holds_no_reserve_in_the_lp():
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
    pack = apply_pack_overrides(_PACK_FACTORY[meta["recommended_archetype"]](), meta["pack_overrides"])
    return eh_readiness(n, pack, budget_solves=30, voll=T.SOLVER_CONFIG["voll"],
                        dtc_attribution=meta["dtc_attribution"])


def _dc():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates as T

    return T


def test_the_dc_template_splits_its_bess_by_role():
    T = _dc()
    roles = T.BUILDERS["eh_datacenter"]().storage_units[R.COLUMN].to_dict()
    assert roles == {"ups_battery": "load_side", "bess_new": "generation_side",
                     "bess_smoothing_new": "load_side"}
    staged = T.BUILDERS["eh_datacenter_staged"]().storage_units[R.COLUMN]
    assert staged["ups_battery"] == "load_side"
    assert set(staged.drop("ups_battery")) == {"generation_side"}


def test_the_dc_template_has_no_role_gap_and_an_unset_unit_is_one():
    T = _dc()
    n = T.BUILDERS["eh_datacenter"]()
    assert _dc_readiness(n)["bess_roles"] == {
        "units": {"ups_battery": "load_side", "bess_new": "generation_side", "bess_smoothing_new": "load_side"},
        "missing": []}
    n.add("StorageUnit", "added_bess", bus="it_bus", carrier="battery", p_nom=5.0, max_hours=2.0)
    n.storage_units.at["bess_new", R.COLUMN] = "sideways"  # a stale value reads as no role
    assert _dc_readiness(n)["bess_roles"]["missing"] == ["bess_new", "added_bess"]


def test_a_network_without_roles_reports_none():
    T = _dc()
    n = T.BUILDERS["eh_datacenter"]()
    n.storage_units = n.storage_units.drop(columns=R.COLUMN)
    assert _dc_readiness(n)["bess_roles"] is None
