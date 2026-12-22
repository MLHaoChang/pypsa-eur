# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The reliability loops through their routes, on networks small enough that
the right answer is known (E8-06 to E8-09). Real solves, real sampling."""

import time

import numpy as np
import pandas as pd
import pypsa
import pytest

COUPLING = "/api/results/coupling_loop"
DRAWS = {"draws": 2000, "seed": 5}


def _network(
    *, firm=(60.0,), candidates=4, scale=1.0, capital_cost=7.3e6
) -> pypsa.Network:
    """One day of 100 MW with one hour of 130 MW, and 15 MW candidates."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC", country="AA")
    load = np.full(24, 100.0)
    load[18] = 130.0
    n.add("Load", "l", bus="b", p_set=pd.Series(load * scale, n.snapshots))
    outages = dict(outage_rate_basis="EFORd", mttr_hours=4.0)
    for i, size in enumerate(firm):
        n.add(
            "Generator",
            f"firm{i}",
            bus="b",
            carrier="gas",
            p_nom=size * scale,
            marginal_cost=10.0,
            outage_rate_value=0.001,
            **outages,
        )
    for i in range(candidates):
        n.add(
            "Generator",
            f"pk{i}",
            bus="b",
            carrier="gas",
            p_nom_extendable=True,
            p_nom_max=15.0 * scale,
            capital_cost=capital_cost * (1 + i * 0.005),
            marginal_cost=250.0,
            outage_rate_value=0.05,
            **outages,
        )
    return n


@pytest.fixture
def loop(client, install_network):
    def run(network, url, *, config=None, **body) -> dict:
        install_network(network)
        r = client.put(
            "/api/simulation/solver_config",
            json={"solver_name": "highs", "voll": 3000.0, **(config or {})},
        )
        assert r.status_code == 200, r.text
        r = client.post(url, json={**DRAWS, **body})
        assert r.status_code == 200, r.text
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            out = client.get(url).json()
            if out["status"] != "running":
                return out
            time.sleep(0.05)
        raise AssertionError("the loop did not finish")

    return run


def _caps(out) -> list:
    return [
        (
            round(r["eps_permyriad"], 6),
            r["condition"],
            (r["mc"] or {}).get("lole_hours"),
        )
        for r in out["iterations"]
    ]


@pytest.fixture(scope="module")
def reference():
    return {}


def test_the_coupling_loop_searches_between_a_miss_and_an_infeasible_cap(loop):
    """E8-06: 100 gives 4.04 h, 25 has no plan, 50 gives 1.33 h; target 2 h."""
    out = loop(_network(), COUPLING, target_lole_h=2.0)
    assert out["status"] == "met", out["verdict"]
    assert 50.0 <= out["eps_star"] < 100.0
    assert out["final"]["mc"]["lole_hours"] <= 2.0


def test_the_coupling_loop_gives_one_answer_at_every_size(loop):
    """E8-07 (A10): 100 kW, 100 MW and 10 GW, the same rows and the same end."""
    small, medium, large = (
        loop(_network(scale=s), COUPLING, target_lole_h=2.0) for s in (1e-3, 1.0, 100.0)
    )
    assert medium["status"] == "met"
    for other in (small, large):
        assert (other["status"], other["eps_star"]) == (
            "met",
            pytest.approx(medium["eps_star"]),
        )
        assert _caps(other) == _caps(medium)


CHEAP = dict(capital_cost=1000.0)  # building is always cheaper than shedding


@pytest.mark.parametrize("unset", [None, 0.0])
def test_no_cap_is_proposed_when_the_plan_without_one_meets_the_target(
    loop, client, unset
):
    out = loop(
        _network(**CHEAP),
        COUPLING,
        target_lole_h=10.0,
        restore="final",
        config={"ens_cap_permyriad": unset},
    )
    assert out["status"] == "met"
    assert out["eps_star"] is None and out["final"]["mc"]["lole_hours"] <= 10.0
    assert "no energy cap is needed" in out["verdict"].lower()
    assert "10,000" not in out["verdict"] and "10000" not in out["verdict"]
    assert (
        client.get("/api/simulation/solver_config").json()["ens_cap_permyriad"] == unset
    )
    assert out["base_restored"] is True


def test_the_users_own_cap_is_never_loosened(loop, client):
    """A1: 80 is the user's own cap and it passes, so nothing looser is tried."""
    out = loop(
        _network(**CHEAP),
        COUPLING,
        target_lole_h=10.0,
        config={"ens_cap_permyriad": 80.0},
    )
    assert (out["status"], out["eps_star"], out["solves_used"]) == ("met", 80.0, 1)
    assert out["verdict"].startswith(
        "Your own energy cap, 80‱, already meets the goal of 10 h (expected shortfall "
    )
    assert (
        "Your cap of 80‱ stays in the settings. The plan was not checked for a cheaper one."
        in out["verdict"]
    )


@pytest.mark.parametrize(
    "url, other, typed",
    [
        (COUPLING, {"reserve_margin": 0.2}, {"eps0": 5.0}),
        ("/api/results/margin_loop", {"ens_cap_permyriad": 80.0}, {}),
    ],
    ids=["cap", "margin"],
)
def test_a_plan_that_meets_the_goal_is_kept_whatever_start_is_typed(
    loop, url, other, typed
):
    """The user's own plan is tested first; one that carries the other loop's
    standard may be dearer than needed, and the verdict says that."""
    checked = "The plan was not checked for a cheaper one."
    out = loop(_firm_network(), url, target_lole_h=10.0, **typed)
    assert (out["status"], out["standard_needed"], len(out["iterations"]) <= 1) == (
        "met",
        False,
        True,
    )
    assert checked not in out["verdict"]
    out = loop(_firm_network(), url, target_lole_h=10.0, config=other, **typed)
    assert (out["status"], out["standard_needed"], len(out["iterations"]) <= 1) == (
        "met",
        False,
        True,
    )
    assert checked in out["verdict"]


@pytest.mark.parametrize("typed, second", [(60.0, 60.0), (1e-6, 0.01)])
def test_the_typed_start_is_the_first_cap_after_the_users_own_plan(loop, typed, second):
    """A start below the search's floor is tried at the floor."""
    out = loop(_network(), COUPLING, target_lole_h=2.0, eps0=typed, max_solves=2)
    assert [cap for cap, *_ in _caps(out)] == [10_000.0, second]


def test_a_typed_start_looser_than_the_users_own_cap_starts_at_that_cap(loop):
    out = loop(
        _network(**CHEAP),
        COUPLING,
        target_lole_h=10.0,
        eps0=500.0,
        config={"ens_cap_permyriad": 80.0},
    )
    assert _caps(out)[0][0] == 80.0 and out["eps_star"] == 80.0


def test_a_network_with_no_feasible_plan_at_all_says_so(loop, monkeypatch):
    """A5: infeasible at the loosest cap too, so the standard is not the cause."""
    from services.adequacy import sweep

    asked = []

    def infeasible(cfg, n, lock, log_queue, sink):
        asked.append(cfg.ens_cap_permyriad)
        sink.update(_status="warning", _condition="infeasible")

    monkeypatch.setattr(sweep, "_solve_once", infeasible)
    out = loop(_network(), COUPLING, target_lole_h=2.0)
    assert (out["status"], out["proof"], asked) == (
        "unreachable",
        "none_feasible",
        [10_000.0],
    )
    assert "even without an energy cap" in out["verdict"] and "10" not in out["verdict"]
    assert "mechanisms" not in out["verdict"], (
        "advice for a plan that missed, and there was no plan"
    )


@pytest.mark.parametrize(
    "own, multiple, loosest",
    [
        (None, None, 10_000.0),
        (0.0, None, 10_000.0),
        (None, 2.0, 10_000.0),
        (None, 0.5, 20_000.0),
        (80.0, 0.5, 80.0),
    ],
)
def test_the_loosest_cap_is_the_users_own_or_no_cap_at_all(own, multiple, loosest):
    from services.adequacy.coupling_loop_runner import loosest_cap

    assert loosest_cap(own, multiple) == loosest


# ── the margin loop (E8-08, E8-09) ──────────────────────────────────────────

MARGIN = "/api/results/margin_loop"


def _firm_network(**kw) -> pypsa.Network:
    """Firm capacity over the peak: no energy cap changes the plan, and only a
    margin buys more."""
    return _network(firm=(70.0, 70.0), candidates=8, **kw)


def _margins(out) -> list:
    return [round(r["lever_value"], 9) for r in out["iterations"]]


def test_no_margin_is_proposed_when_the_plan_without_one_meets_the_target(loop, client):
    out = loop(_firm_network(), MARGIN, target_lole_h=10.0, restore="final")
    assert out["status"] == "met", out["verdict"]
    assert (out["lever_star"], out["standard_needed"]) == (None, False)
    assert (out["solves_used"], out["probe_solves"], out["iterations"]) == (0, 1, [])
    assert out["start"]["lever_value"] == 0.0 and out["final"] == out["start"]
    assert "no reserve margin is needed" in out["verdict"].lower()
    assert client.get("/api/simulation/solver_config").json()["reserve_margin"] is None
    assert out["base_restored"] is True


def test_the_users_own_margin_is_never_lowered(loop, client):
    """A1, A7: the user's own margin passes, so it is the answer."""
    out = loop(
        _firm_network(),
        MARGIN,
        target_lole_h=10.0,
        restore="final",
        config={"reserve_margin": 0.2},
    )
    assert (out["status"], out["lever_star"], out["solves_used"]) == ("met", 0.2, 0)
    assert out["verdict"].startswith(
        "Your own reserve margin, 20.0%, already meets the goal of 10 h (expected shortfall "
    )
    assert (
        "Your margin of 20.0% stays in the settings. The plan was not checked for a cheaper one. No setting was changed."
        in out["verdict"]
    )
    assert client.get("/api/simulation/solver_config").json()["reserve_margin"] == 0.2


def test_the_margin_loop_narrows_the_margin_between_a_miss_and_a_pass(loop):
    """E8-08: the answer has a tried, failing margin just below it."""
    base = loop(_firm_network(), MARGIN, target_lole_h=0.0006, max_solves=8)
    assert base["status"] == "met", base["verdict"]
    tight, loose = base["bracket"]["tight"], base["bracket"]["loose"]
    assert tight == pytest.approx(base["lever_star"]) and loose < tight
    assert base["bracket"]["loose_outcome"] == "miss"
    assert (1 + tight) / (1 + loose) <= 1.2
    assert len(set(_margins(base))) == len(base["iterations"])


@pytest.mark.parametrize(
    "outcome, low, says",
    [
        (
            "miss",
            5.5,
            "The next lower margin tried, 12.0%, misses the goal (6.1 h/yr).",
        ),
        (
            "miss",
            1.0,
            "The next lower margin tried, 12.0%, is not decided (1 to 7 h/yr).",
        ),
        (
            "failed",
            None,
            "The next lower margin, 12.0%, gave no result, so a lower margin may also meet the goal.",
        ),
    ],
)
def test_a_met_verdict_says_what_the_next_lower_margin_gave(outcome, low, says):
    from services.adequacy.loop_words import MARGIN, answer_copy, next_looser_copy

    def row(margin, lole, verdict, low=0.0):
        return {
            "lever_value": margin,
            "solve_status": "ok",
            "condition": "optimal",
            "mc": {
                "lole_hours": lole,
                "lole_ci": [low, 7.0],
                "goal": {"verdict": verdict},
            },
        }

    met = row(0.15, 2.0, "pass")
    rows = [met, row(0.05, 9.0, "miss", 8.0)] + (
        [row(0.12, 6.1, "miss", low)] if low else []
    )
    bracket = {
        "tight": 0.15,
        "tight_outcome": "met",
        "loose": 0.12,
        "loose_outcome": outcome,
    }
    text = next_looser_copy(MARGIN, bracket, rows, 5.0, "hours_per_year")
    assert text == f" {says} Margins between 12.0% and 15.0% were not all tried."
    assert (
        next_looser_copy(
            MARGIN, {**bracket, "loose": 0.1499}, rows, 5.0, "hours_per_year"
        ).count("Margins")
        == 0
    )
    assert (
        answer_copy(MARGIN, met, rows)
        == ", the lowest margin tried that meets the goal"
    )
    assert answer_copy(MARGIN, met, [*rows, row(0.10, 1.0, "pass")]) == ""


def test_the_largest_margin_is_solved_once_before_the_target_is_called_unreachable(
    loop,
):
    """E8-09: the verdict rests on the solved ceiling and names its result."""
    out = loop(_network(firm=(70.0, 70.0), candidates=1), MARGIN, target_lole_h=0.0006)
    assert (out["status"], out["proof"]) == ("unreachable", "tightest_missed"), out[
        "verdict"
    ]
    margins = _margins(out)
    assert (
        margins.count(round(out["search_ceiling"], 9))
        == 1
        == margins.count(max(margins))
    )
    assert (
        f"{out['search_ceiling']:.1%}, was solved and misses the goal" in out["verdict"]
    ), out["verdict"]


def test_an_own_margin_no_fleet_reaches_is_named_as_the_cause(loop):
    out = loop(
        _firm_network(), MARGIN, target_lole_h=10.0, config={"reserve_margin": 3.0}
    )
    assert (out["status"], out["proof"]) == ("unreachable", "none_feasible"), out[
        "verdict"
    ]
    assert "Your own reserve margin, 300.0%, is above" in out["verdict"], out["verdict"]


def test_a_largest_margin_the_draws_do_not_settle_is_not_decided(loop):
    """The ceiling's plan misses, but its range reaches the goal."""
    network = _network(firm=(70.0, 70.0), candidates=1)
    top = loop(network, MARGIN, target_lole_h=0.0006)
    miss = max(top["iterations"], key=lambda r: r["lever_value"])["mc"]["lole_hours"]
    out = loop(network, MARGIN, target_lole_h=0.97 * miss)
    assert (out["status"], out["proof"], out["unsolved"]) == (
        "budget_exhausted",
        "undecided",
        "not_decided",
    ), out["verdict"]
    assert out["verdict"].startswith(
        "No plan was found that meets the goal, but the plan without a margin is not decided: "
    )
    assert "More draws can decide it; more solves can't." in out["verdict"]


# ── a solve that does not say whether a plan exists (A13) ───────────────────


@pytest.fixture
def unclear(monkeypatch):
    """Every solve with presolve on ends `infeasible_or_unbounded`; the solve
    without it is real, or as unclear as the first."""
    from services.adequacy import sweep

    real = sweep._solve_once

    def install(*, settled=True) -> list:
        asked = []

        def solve(cfg, n, lock, log_queue, sink):
            off = (cfg.solver_options or {}).get("presolve") == "off"
            asked.append(
                (
                    off,
                    cfg.presolve_enabled,
                    (cfg.solver_options or {}).get("time_limit"),
                )
            )
            if off and settled:
                return real(cfg, n, lock, log_queue, sink)
            sink.update(_status="warning", _condition="infeasible_or_unbounded")

        monkeypatch.setattr(sweep, "_solve_once", solve)
        return asked

    return install


LIMIT = {"solver_options": {"time_limit": 60.0}}


def test_an_unclear_cap_is_solved_again_and_the_second_answer_counts(loop, unclear):
    asked = unclear()
    out = loop(_network(**CHEAP), COUPLING, target_lole_h=10.0, config=LIMIT)
    assert (out["status"], out["standard_needed"]) == ("met", False), out["verdict"]
    rows = out["iterations"]
    assert [bool(r.get("presolve_off")) for r in rows] == [False, True] * (
        len(rows) // 2
    )
    assert all(
        a["eps_permyriad"] == b["eps_permyriad"] for a, b in zip(rows[::2], rows[1::2])
    )
    assert out["solves_used"] == len(rows) == len(asked)
    # The second solve keeps the time limit.
    assert asked[:2] == [(False, True, 60.0), (True, False, 60.0)]


def test_no_margin_is_needed_when_only_the_second_solve_of_the_start_said_so(
    loop, unclear, client
):
    unclear()
    out = loop(_firm_network(), MARGIN, target_lole_h=10.0, restore="final")
    assert (out["status"], out["lever_star"], out["standard_needed"]) == (
        "met",
        None,
        False,
    ), out["verdict"]
    assert out["start"]["condition"] == "infeasible_or_unbounded"
    assert [(r["lever_value"], r["presolve_off"]) for r in out["iterations"]] == [
        (0.0, True)
    ]
    assert (out["probe_solves"], out["solves_used"]) == (1, 1)
    assert out["final"] == out["iterations"][0]
    assert "no reserve margin is needed" in out["verdict"].lower()
    assert client.get("/api/simulation/solver_config").json()["reserve_margin"] is None


@pytest.mark.parametrize("url", [COUPLING, MARGIN])
def test_a_search_that_stays_unclear_never_says_no_plan_exists(loop, unclear, url):
    asked = unclear(settled=False)
    out = loop(_firm_network(), url, target_lole_h=10.0, max_solves=4)
    assert (out["status"], out["proof"], out["unsolved"]) == (
        "budget_exhausted",
        None,
        "no_result",
    ), out["verdict"]
    assert len(asked) == out["solves_used"] + out.get("probe_solves", 0)
    values = sum(
        not r.get("presolve_off")
        for r in [*filter(None, [out.get("start")]), *out["iterations"]]
    )
    assert f"({values} of {values} did not finish)" in out["verdict"]
    assert "no feasible plan" not in out["verdict"].lower()
    assert "no plan" not in out["verdict"].lower()


@pytest.mark.parametrize(
    "solver, options, enabled, off",
    [
        ("highs", {}, True, {"presolve": "off"}),
        (
            "HiGHS",
            {"presolve": "choose", "time_limit": 5},
            True,
            {"presolve": "off", "time_limit": 5},
        ),
        ("gurobi", {"TimeLimit": 5}, True, {"Presolve": 0, "TimeLimit": 5}),
        ("highs", {"presolve": "off"}, True, None),
        ("highs", {}, False, None),
        ("highs", {"presolve": "on"}, False, {"presolve": "off"}),
        ("cbc", {}, True, None),
    ],
)
def test_the_second_solve_turns_presolve_off_and_keeps_every_other_option(
    solver, options, enabled, off
):
    from services.solver_service import SolverConfig
    from services.solver.assumptions import without_presolve

    config = SolverConfig(
        solver_name=solver, solver_options=options, presolve_enabled=enabled, voll=5.0
    )
    second = without_presolve(config)
    if off is None:
        assert second is None
        return
    assert (second.solver_options, second.presolve_enabled, second.voll) == (
        off,
        False,
        5.0,
    )
    assert config.solver_options == options and config.presolve_enabled is enabled


# ── what a review of the loops found ────────────────────────────────────────


def _target(binding="voll", periods=((100.0, 20.0),), zones=()):
    row = lambda cap, ens: {"cap_mwh": cap, "achieved_ens_mwh": ens}  # noqa: E731
    return {
        "binding": binding,
        "system": {"by_period": [row(*p) for p in periods]},
        "zones": [row(*z) for z in zones],
    }


@pytest.mark.parametrize(
    "target, edge",
    [
        (_target(), 20.0),
        (_target(binding="system_cap", periods=((100.0, 100.0),)), 100.0),
        (
            _target(binding="system_cap"),
            100.0,
        ),  # a cap that bound says nothing below itself
        (_target(binding="zone_cap", zones=((50.0, 50.0),)), 100.0),
        (
            _target(periods=((100.0, 80.0), (100.0, 0.0))),
            80.0,
        ),  # the fuller period, not the sum
        (_target(zones=((50.0, 45.0), (50.0, 0.0))), 90.0),  # the fuller zone
        (
            _target(periods=((100.0, 20.0),) * 2, zones=((50.0, 5.0),)),
            100.0,
        ),  # a zone's row sums the periods
        (_target(periods=()), 100.0),
        (_target(periods=((0.0, 0.0),)), 100.0),
        (_target(periods=((100.0, 0.0),)), 0.0),
    ],
)
def test_a_slack_plan_holds_down_to_the_tightest_of_its_caps(target, edge):
    from services.adequacy.coupling_loop_runner import slack_edge

    assert slack_edge(100.0, target) == pytest.approx(edge)


def test_a_zone_that_sheds_alone_does_not_make_the_loop_solve_a_cap_twice(loop):
    """Zone BB covers itself, so the system's shed says too little about AA's cap."""
    n = _network()
    n.add("Bus", "b2", carrier="AC", country="BB")
    n.add("Load", "l2", bus="b2", p_set=pd.Series(100.0, n.snapshots))
    n.add(
        "Generator",
        "firm_b",
        bus="b2",
        carrier="gas",
        p_nom=300.0,
        marginal_cost=10.0,
        outage_rate_value=0.0001,
        outage_rate_basis="EFORd",
        mttr_hours=4.0,
    )
    out = loop(n, COUPLING, target_lole_h=2.0, config={"ens_zone_cap_multiple": 1.0})
    caps = [r["eps_permyriad"] for r in out["iterations"]]
    assert len(set(caps)) == len(caps), caps
    assert out["status"] == "met", out["verdict"]
    assert out["final"]["mc"]["lole_hours"] <= 2.0


def test_a_network_with_no_plan_at_the_smallest_margin_names_that_margin(
    loop, monkeypatch
):
    """A5: a margin of 0 was never solved, so the verdict must not claim it."""
    from services.adequacy import sweep

    monkeypatch.setattr(
        sweep,
        "_solve_once",
        lambda cfg, n, lock, q, sink: sink.update(
            _status="warning", _condition="infeasible"
        ),
    )
    out = loop(_firm_network(), MARGIN, target_lole_h=2.0)
    assert (out["status"], out["proof"], out["own_margin"]) == (
        "unreachable",
        "none_feasible",
        None,
    )
    assert (
        "even at a reserve margin of 0.01%, the smallest this search tries"
        in out["verdict"]
    )
    assert "own" not in out["verdict"]
    assert out["margin0"] is None and out["solves_used"] == 0


def test_a_cap_that_no_plan_can_hold_is_not_called_a_cap_without_effect(loop):
    """A fixed fleet always sheds the same: the cap is slack, then infeasible."""
    out = loop(_network(firm=(125.0,), candidates=0), COUPLING, target_lole_h=0.02)
    assert (out["status"], out["proof"]) == ("unreachable", "bracket_closed"), out[
        "verdict"
    ]
    assert {r["binding"] for r in out["iterations"] if r["mc"]} == {"voll"}
    assert "never bound" not in out["verdict"]


def test_a_strictest_cap_the_draws_do_not_settle_is_not_decided(loop):
    network = _network(firm=(125.0,), candidates=0)
    miss = loop(network, COUPLING, target_lole_h=0.02)["iterations"][0]["mc"]
    out = loop(
        network, COUPLING, target_lole_h=(miss["lole_ci"][0] + miss["lole_hours"]) / 2
    )
    assert (out["status"], out["proof"], out["unsolved"]) == (
        "budget_exhausted",
        "undecided",
        "not_decided",
    ), out["verdict"]
    assert "More draws can decide it; more solves can't." in out["verdict"]


@pytest.mark.parametrize("solves, more", [(3, True), (8, False)])
def test_a_spent_budget_offers_more_solves_only_when_there_are_more(solves, more):
    from services.adequacy.loop_words import CAP, budget_copy

    text = budget_copy(CAP, solves, {"tight": 25.0, "loose": 50.0})
    assert "Caps between 25‱ and 50‱ were not all tried." in text
    assert ("A run may take up to 8 solves." in text) is more
    assert "max_solves" not in text


# ── a loop that keeps its result ────────────────────────────────────────────

KEPT = [
    (MARGIN, {"target_lole_h": 0.0006}, "reserve_margin", lambda: _firm_network()),
    (MARGIN, {"target_lole_h": 10.0}, "reserve_margin", lambda: _firm_network()),
    (COUPLING, {"target_lole_h": 2.0}, "ens_cap_permyriad", lambda: _network()),
    (COUPLING, {"target_lole_h": 300.0}, "ens_cap_permyriad", lambda: _network()),
]


def _left(client, session_ctx) -> dict:
    """What a loop leaves behind: the settings, the plan and its cost."""
    n = session_ctx(client).network
    cfg = client.get("/api/simulation/solver_config").json()
    return {
        **{k: cfg[k] or 0.0 for k in ("reserve_margin", "ens_cap_permyriad")},
        **n.generators["p_nom_opt"].to_dict(),
        "cost": client.get("/api/results/cost_breakdown").json()["total"],
        "run cost": client.get("/api/simulation/status").json()["objective"],
    }


@pytest.mark.parametrize(
    "url, body, lever, network", KEPT, ids=["margin", "no-margin", "cap", "no-cap"]
)
def test_a_loop_run_again_on_its_own_result_changes_nothing(
    loop, client, session_ctx, url, body, lever, network
):
    """E8-32: each repeat started above the setting the last one had kept."""
    first = loop(network(), url, restore="final", **body)
    assert first["status"] == "met" and first["base_restored"], first["verdict"]
    left = _left(client, session_ctx)
    for _ in range(2):
        r = client.post(url, json={**DRAWS, **body, "restore": "final"})
        assert r.status_code == 200, r.text
        while (again := client.get(url).json())["status"] == "running":
            time.sleep(0.05)
        assert again["status"] == "met", again["verdict"]
        assert _left(client, session_ctx) == pytest.approx(left, rel=1e-6, abs=1e-4)


@pytest.mark.parametrize(
    "url, body, lever, network", KEPT, ids=["margin", "no-margin", "cap", "no-cap"]
)
def test_the_run_cost_is_the_kept_plans(loop, client, url, body, lever, network):
    """E8-31: the status bar kept the cost of the solve before the loop. It
    must read what solving the kept settings by hand gives."""
    out = loop(network(), url, restore="final", **body)
    assert out["status"] == "met", out["verdict"]
    status = client.get("/api/simulation/status").json()
    assert (status["status"], status["condition"]) == ("completed", "optimal")
    assert status["solve_time"] is not None
    assert client.post("/api/simulation/run").status_code == 200
    while (by_hand := client.get("/api/simulation/status").json())["running"]:
        time.sleep(0.05)
    assert status["objective"] == pytest.approx(by_hand["objective"], rel=1e-6)


@pytest.mark.parametrize("ends", ["infeasible", "raises"])
def test_a_closing_solve_that_gives_no_plan_leaves_no_cost(ends):
    from services.adequacy import private_study
    from services.project_context import cleared_result_state
    import services.solver_service as solver

    def run(*args, **kw):
        if ends == "raises":
            raise RuntimeError("no solver")
        return "warning", "infeasible"

    cleared = cleared_result_state()
    state = {"objective": 26_280.0, **dict.fromkeys(cleared, "old")}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(solver, "run_simulation", run)
        if ends == "raises":
            with pytest.raises(RuntimeError):
                private_study.closing_solve(
                    None, None, None, lambda **kw: state.update(kw)
                )
        else:
            assert (
                private_study.closing_solve(
                    None, None, None, lambda **kw: state.update(kw)
                )
                == "infeasible"
            )
    assert (state["status"], state["objective"]) == ("failed", None)
    assert {key: state[key] for key in cleared} == cleared, "the old run's results"


def test_a_failed_closing_solve_never_shows_an_earlier_plans_cost(monkeypatch):
    import services.solver_service as solver
    from services.adequacy import private_study

    network = _network()
    network._objective, network._objective_constant = 100.0, 5.0
    monkeypatch.setattr(
        solver, "run_simulation", lambda *a, **kw: ("warning", "infeasible")
    )
    state = {"objective": 105.0}
    private_study.closing_solve(None, network, None, lambda **kw: state.update(kw))
    assert (state["status"], state["objective"]) == ("failed", None)


def test_a_closing_solve_leaves_unsaved_results(client, install_network, monkeypatch):
    import services.solver_service as solver
    from services import dirty_state
    from services.adequacy import private_study

    install_network(_network())
    monkeypatch.setattr(solver, "run_simulation", lambda *a, **kw: ("ok", "optimal"))
    monkeypatch.setattr("routers.simulation._compute_run_objective", lambda *a: 5.0)
    dirty_state.clear()
    private_study.closing_solve(None, None, None, None)
    assert dirty_state.is_dirty()
