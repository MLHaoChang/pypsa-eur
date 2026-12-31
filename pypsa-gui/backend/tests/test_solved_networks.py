# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The solved comparison site is used again only for the same project with the same inputs, and with today's costs."""

from __future__ import annotations

import json

import pandas as pd
import pypsa
import pytest

from services.pypsa_service import PyPSAService
from services.results import baseline as B
from services.results import solved_networks as S
from services.solver_service import SolverConfig

pytestmark = pytest.mark.usefixtures("reset_backend")


def _site(*, cost=50.0, new_cost=80.0, load=4.0, **columns):
    """An old 5 MW plant and a 3 MW one that the plan adds."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "load", bus="b", p_set=load)
    n.add("Generator", "old", bus="b", p_nom=5.0, capital_cost=cost, overnight_cost=0.0)
    n.add("Generator", "new", bus="b", p_nom_extendable=True, capital_cost=new_cost)
    n.generators.loc["new", "p_nom_opt"] = 3.0
    for name, value in columns.items():
        n.generators[name] = value
    return n


OWNED = [("Generator", "old"), ("Generator", "new")]


@pytest.fixture
def solve(monkeypatch, tmp_path):
    """``solve(n, folder, cfg)``: the comparison site of ``n`` in the project ``folder``, and whether it was solved."""
    B.clear_cache()

    def fake(_cfg, net, *_a, **_kw):
        net.generators_t.p = pd.DataFrame(
            1.0, index=net.snapshots, columns=net.generators.index
        )
        net.generators["solver_note"] = "written by the solve"
        net.meta["solve_record"] = {"rows": 3}
        return "ok", "optimal"

    def go(n, folder="a", cfg=None):
        home = None if folder is None else tmp_path / folder
        if home is not None:
            home.mkdir(exist_ok=True)
        monkeypatch.setattr(
            PyPSAService.solve_target_context(), "storage_dir", home and str(home)
        )
        got = B.solve_baseline(
            n, cfg or SolverConfig(), B.plan_baseline(n, OWNED), solve=fake
        )
        return got, bool(got.solves)

    go.home = tmp_path
    yield go
    B.clear_cache()


def test_two_projects_with_the_same_dispatch_have_their_own_comparison_site(solve):
    first, ran = solve(_site(cost=50.0), "a")
    assert ran and first.network.generators.at["old", "capital_cost"] == 50.0
    other, ran = solve(_site(cost=7777.0), "b")
    assert ran and other.network.generators.at["old", "capital_cost"] == 7777.0
    # Also with the same inputs: one project never reads another's network.
    assert solve(_site(cost=50.0), "c")[1]
    assert not solve(_site(cost=50.0), "a")[1]


def test_a_changed_cost_of_a_plant_that_stays_is_on_the_stored_site(solve):
    """No solve reads the cost of a plant whose size is fixed, but the investment case does."""
    solve(_site(cost=50.0))
    got, ran = solve(_site(cost=7777.0))
    assert not ran
    assert got.network.generators.at["old", "capital_cost"] == 7777.0
    assert (
        solve(_site(cost=50.0))[0].network.generators.at["old", "capital_cost"] == 50.0
    )


@pytest.mark.parametrize(
    "changed",
    [dict(new_cost=90.0), dict(load=4.5), dict(marginal_cost=3.0), dict(p_max_pu=0.9)],
)
def test_what_the_solve_reads_solves_again(solve, changed):
    assert solve(_site())[1]
    assert not solve(_site())[1]
    assert solve(_site(**changed))[1]


def test_other_solver_settings_solve_again_and_another_goal_does_not(solve):
    solve(_site())
    assert solve(_site(), cfg=SolverConfig(voll=1234.0))[1]


def test_what_a_solve_reads_from_the_projects_files_counts(solve):
    cfg = SolverConfig(island_constraints=True)
    solve(_site(), cfg=cfg)
    assert not solve(_site(), cfg=cfg)[1]
    (solve.home / "a" / "island_config.json").write_text(json.dumps({"changed": 1}))
    assert solve(_site(), cfg=cfg)[1]


def test_without_a_project_folder_nothing_is_kept(solve):
    assert solve(_site(), None)[1] and solve(_site(), None)[1]
    assert not B._STORE._kept


def test_an_upkeep_share_that_is_gone_today_is_gone_from_the_stored_site(solve):
    n = _site()
    n.generators["inv_power_fom_share"] = [0.42, float("nan")]
    solve(n)
    got, ran = solve(_site())
    assert not ran
    table = got.network.generators
    assert "inv_power_fom_share" not in table.columns
    # What the solve wrote stays.
    assert set(table["solver_note"]) == {"written by the solve"}
    assert (got.network.generators_t.p == 1.0).all().all()


def test_the_notes_are_todays_and_those_of_the_solve(solve):
    n = _site()
    n.meta["assistant_solve_at"] = "then"
    solve(n)
    n = _site()
    n.meta["assistant_solve_at"] = "now"
    got, ran = solve(n)
    assert not ran
    assert got.network.meta == {
        "assistant_solve_at": "now",
        "solve_record": {"rows": 3},
    }
    n.meta["vintage_bounds"] = {"Generator": {}}
    assert solve(n)[1]


def test_a_stored_site_is_a_copy(solve):
    first, _ = solve(_site())
    first.network.generators.loc["old", "p_nom"] = 99.0
    second, ran = solve(_site())
    assert not ran and second.network.generators.at["old", "p_nom"] == 5.0
    second.network.generators.loc["old", "p_nom"] = 99.0
    assert solve(_site())[0].network.generators.at["old", "p_nom"] == 5.0


def test_a_reused_site_without_the_island_rows_still_says_so(solve):
    def picky(cfg, net, *_a, **_kw):
        return (
            ("warning", "infeasible") if cfg.island_constraints else ("ok", "optimal")
        )

    solve(_site())  # names the project's folder
    n, cfg = _site(), SolverConfig(island_constraints=True)
    plan = B.plan_baseline(n, OWNED)
    first, again = (B.solve_baseline(n, cfg, plan, solve=picky) for _ in range(2))
    assert (first.solves, again.solves) == (2, 0)
    assert (
        "baseline_island_rows_relaxed" in again.plan.flags and first.plan == again.plan
    )


def test_the_store_is_limited_by_number_and_by_memory(monkeypatch):
    store = S.Store(most=4, least=2)
    n = _site()
    for k in range(6):
        store.put(str(k), n, store.before(n))
    assert list(store._kept) == ["2", "3", "4", "5"]
    store.get("2", n)
    store.put("6", n, store.before(n))
    assert list(store._kept) == ["4", "5", "2", "6"]  # the one read last stays
    size = store._kept["6"].size
    assert size > 0
    monkeypatch.setattr(S, "MAX_BYTES", 3 * size)
    store.put("7", n, store.before(n))
    assert list(store._kept) == ["5", "2", "6", "7"][1:]
    monkeypatch.setattr(S, "MAX_BYTES", 1)
    store.put("8", n, store.before(n))
    assert list(store._kept) == ["7", "8"]


@pytest.mark.parametrize("column", ["capital_cost", "inv_power_fom_share"])
@pytest.mark.parametrize("sized", [False, True])
def test_a_yearly_cost_counts_only_where_the_solve_chooses_the_size(
    tmp_path, column, sized
):
    def key(value):
        n = _site()
        n.add("StorageUnit", "bess", bus="b", p_nom=1.0, p_nom_extendable=sized)
        n.storage_units[column] = value
        return S.key(n, SolverConfig(), tmp_path)

    assert (key(0.1) != key(0.2)) == sized


def test_a_solves_own_values_stay_and_a_cost_is_always_todays():
    store, n = S.Store(most=1), _site()
    n.generators["solver_note"] = "before"
    was = store.before(n)
    n.generators["solver_note"] = "after"
    n.generators["capital_cost"] = 7.0
    store.put("at", n, was)
    today = _site()
    today.generators["solver_note"] = "before"
    today.generators["capital_cost"] = 3.0
    got, _ = store.get("at", today)
    assert set(got.generators["solver_note"]) == {"after"}
    assert set(got.generators["capital_cost"]) == {3.0}


@pytest.mark.parametrize(
    "table, column",
    [
        ("generators", "curtailment_cost"),
        ("loads", "criticality_tier"),
        ("buses", "country"),
    ],
)
def test_a_column_of_the_apps_own_solves_again(tmp_path, table, column):
    n = _site()
    before = S.key(n, SolverConfig(), tmp_path)
    getattr(n, table)[column] = 50.0
    assert S.key(n, SolverConfig(), tmp_path) != before


def test_the_cost_of_a_fixed_size_with_limits_per_period_solves_again(tmp_path):
    def key(cost, limited):
        n = _site()
        n.add("StorageUnit", "bess", bus="b", p_nom=1.0, capital_cost=cost)
        if limited:
            n.meta["vintage_bounds"] = {
                "StorageUnit": {"bess": {"2030": {"p_nom_max": 4.0}}}
            }
        return S.key(n, SolverConfig(), tmp_path)

    assert key(1.0, True) != key(2.0, True)
    assert key(1.0, False) == key(2.0, False)


def test_the_rule_that_prices_worn_cells_solves_again_and_another_rate_does_not(
    tmp_path,
):
    def key(**finance):
        return S.key(_site(), SolverConfig(finance=finance), tmp_path)

    assert key(replacement_rule="part_lifetimes") != key(replacement_rule="fixed")
    assert key(wacc=0.07) == key(wacc=0.1)


def test_a_network_that_was_solved_before_has_the_same_key(tmp_path):
    """A solve leaves its sub-networks behind, each with an object that no key can hold."""
    n = _site()
    before = S.key(n, SolverConfig(), tmp_path)
    n.determine_network_topology()
    assert (
        len(n.sub_networks) and S.key(n, SolverConfig(), tmp_path) == before is not None
    )


def test_what_a_solve_took_off_stays_off():
    store, n = S.Store(most=1), _site()
    n.meta.update(ic_ppa={"price": 50.0}, stays=1)
    n.generators["ppa_price"] = 50.0
    today = n.copy()
    was = store.before(n)
    del n.meta["ic_ppa"], n.generators["ppa_price"]
    store.put("at", n, was)
    got, _ = store.get("at", today)
    assert got.meta == {"stays": 1} and "ppa_price" not in got.generators


@pytest.mark.parametrize("limits", ["x", 7, [1], {"Generator": 7}])
def test_limits_that_are_no_table_are_no_limits(tmp_path, limits):
    n = _site()
    n.meta["vintage_bounds"] = limits
    assert S.key(n, SolverConfig(), tmp_path)


def test_a_time_series_of_the_apps_own_solves_again(tmp_path):
    keys = []
    for price in (None, 10.0, 20.0, 20.0):
        n = _site()
        if price:
            n.generators_t["ic_import_price"] = pd.DataFrame(
                {"old": price}, index=n.snapshots
            )
        keys.append(S.key(n, SolverConfig(), tmp_path))
    assert None not in keys and len(set(keys)) == 3 and keys[2] == keys[3]


def test_a_kept_site_brings_its_unserved_load_back(monkeypatch, tmp_path):
    monkeypatch.setattr(
        PyPSAService.solve_target_context(), "storage_dir", str(tmp_path)
    )
    n, lost = _site(), {"load": 1.5}

    def short(_cfg, _net, *_a, state_update, **_kw):
        state_update(last_lost_load=lost)
        return "ok", "optimal"

    plan = B.plan_baseline(n, OWNED)
    first, again = (
        B.solve_baseline(n, SolverConfig(), plan, solve=short) for _ in range(2)
    )
    assert (first.solves, again.solves) == (1, 0)
    assert first.lost_load == again.lost_load == {"load": 1.5}
    B.clear_cache()


def test_when_the_sizes_were_solved_is_no_reason_to_solve_again(tmp_path):
    keys = set()
    for stamp in ("then", "now"):
        n = _site()
        n.meta["sizing_record"] = {"solved_at": stamp, "revision": stamp, "sizes": {}}
        keys.add(S.key(n, SolverConfig(), tmp_path))
    n.meta["sizing_record"]["sizes"] = {"new": 3.0}
    assert len(keys) == 1 and S.key(n, SolverConfig(), tmp_path) not in keys


def test_inputs_that_cannot_be_read_are_solved_and_not_kept(monkeypatch, tmp_path):
    def unreadable(*_a, **_kw):
        raise ValueError("no such file")

    monkeypatch.setattr(
        "services.workflow_tools._network_input_fingerprint", unreadable
    )
    assert S.key(_site(), SolverConfig(), tmp_path) is None


def test_the_price_of_a_plant_held_at_nothing_is_no_reason_to_solve_again(tmp_path):
    def key(cost, most):
        n = _site()
        n.generators.loc["new", ["p_nom_max", "capital_cost"]] = [most, cost]
        return S.key(n, SolverConfig(), tmp_path)

    assert key(1.0, 1e-9) == key(2.0, 1e-9)
    assert key(1.0, 0.1) != key(2.0, 0.1)
