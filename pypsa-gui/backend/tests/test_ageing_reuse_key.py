"""E5-21: which changes keep a stored ageing solve (they cannot alter
operation) and which solve again."""

from __future__ import annotations

from types import SimpleNamespace

import pypsa
import pytest

from services.results import ageing as A


def _net():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "g", bus="b", p_nom=2.0, marginal_cost=5.0)
    n.add("StorageUnit", "s", bus="b", p_nom=1.0)
    n.storage_units["inv_energy_overnight"] = 100.0
    n.meta = {
        "solve_snapshot_tag": "a",
        "sizing_record": {"solved_at": "a", "revision": 1, "sizes": {}},
    }
    return n


def _set(table, column, value):
    def change(n):
        getattr(n, table)[column] = value

    return change


def _stamps(n):
    n.meta.update(
        solve_snapshot_tag="b",
        assistant_solve_at="b",
        assistant_solve_input_fingerprint="b",
        assistant_solve_exact_input_fingerprint="b",
        sizing_record={"solved_at": "b", "revision": 2, "sizes": {}},
    )


def _outputs(n):
    n.generators["p_nom_opt"] = 2.0
    n.generators_t.p["g"] = [1.0, 1.0]


@pytest.mark.parametrize(
    "change",
    [
        _set("generators", "capital_cost", 7.0),
        _set("generators", "overnight_cost", 7.0),
        _set("generators", "fom_cost", 7.0),
        _set("storage_units", "inv_power_fom_share", 0.1),
        _stamps,
        _outputs,
    ],
)
def test_a_change_that_cannot_alter_operation_keeps_the_solve(change):
    n = _net()
    before = A._lp_inputs(n)
    change(n)
    assert A._lp_inputs(n) == before


@pytest.mark.parametrize(
    "change",
    [
        _set("generators", "marginal_cost", 7.0),
        _set("generators", "p_nom", 3.0),
        _set("generators", "p_max_pu", 0.5),
        _set("loads", "p_set", 2.0),
        _set(
            "storage_units", "inv_energy_overnight", 120.0
        ),  # battery wear is charged on it
        _set("storage_units", "discount_rate", 0.2),
        lambda n: n.meta.update(battery_wear={"price": 1}),
    ],
)
def test_a_change_that_can_alter_operation_solves_again(change):
    n = _net()
    before = A._lp_inputs(n)
    change(n)
    assert A._lp_inputs(n) != before


def _cfg(price, dispatch, wacc=0.07):
    contract = {"id": "p", "type": "ppa", "price": price, "changes_dispatch": dispatch}
    return SimpleNamespace(commercial={"contracts": [contract]}, finance={"wacc": wacc})


def test_only_a_ppa_that_changes_dispatch_is_keyed_on_its_price():
    assert A._lp_config(_cfg(50, False)) == A._lp_config(_cfg(60, False, wacc=0.1))
    assert A._lp_config(_cfg(50, True)) != A._lp_config(_cfg(60, True))


def test_the_replacement_rule_that_prices_battery_wear_solves_again():
    cells, other = _cfg(50, False), _cfg(50, False)
    cells.finance["replacement_rule"] = "part_lifetimes"
    assert A._lp_config(cells) != A._lp_config(other)
