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


def test_the_columns_that_no_solve_reads_are_those_of_today(solve):
    solve(_site(inv_power_fom_share=0.42, eh_note="then"))
    got, ran = solve(_site(eh_note="now"))
    assert not ran
    table = got.network.generators
    assert "inv_power_fom_share" not in table.columns
    assert set(table["eh_note"]) == {"now"}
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
