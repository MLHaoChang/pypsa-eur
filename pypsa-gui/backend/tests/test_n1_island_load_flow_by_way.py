"""Current planning-way checks for N-1, island rows and post-plan load flow.

"runs" means these checks permit the configuration. This test never starts a
solve or checks the resulting power flow.
"""

import re
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.solver import island
from services.solver_service import SolverConfig
from services.validation_service import validate_for_run

WAYS = {
    "full-one-year": ("full", False, (2030,)),
    "full-three-years": ("full", False, (2030, 2040, 2050)),
    "myopic": ("myopic", False, (2030, 2040, 2050)),
    "myopic-look-ahead": ("myopic", True, (2030, 2040, 2050)),
    "rolling": ("rolling", False, (2030,)),
}
N1 = {"sclopf": True, "sclopf_include_all_lines": True}
ROWS = {
    "n1-horizon": {**N1, "sclopf_scope": "horizon"},
    "n1-current-period": {**N1, "sclopf_scope": "current_period"},
    "island": {"island_constraints": True},
    "island-with-n1": {"island_constraints": True, **N1},
    "load-flow": {"run_ac_pf_after_lopf": True},
}

RUNS = "runs"
ISLAND_REFUSAL = "island constraints run on the plain solve only;"
ISLAND_STAGE_REFUSAL = "Not checked: the cost-of-islanding study runs on projects"
N1_COST = ("warning:myopic_sclopf_cost",)
N1_NO_LOOK_AHEAD = (
    "warning:myopic_sclopf_cost",
    "warning:sclopf_scope_current_with_lf",
)
ROLLING_N1 = ("error:rolling_with_sclopf",)
STAGED_LOAD_FLOW = ("error:stage2_multi_period",)
MYOPIC_LOAD_FLOW = ("error:myopic_with_ac_pf", "error:stage2_multi_period")
ROLLING_LOAD_FLOW = ("error:rolling_with_ac_pf",)

# Columns follow WAYS. The stable grid isolates the planning-way checks.
# Changing branch availability has its own test below.
EXPECTED = {
    "n1-horizon": (RUNS, RUNS, N1_COST, N1_COST, ROLLING_N1),
    "n1-current-period": (RUNS, RUNS, N1_COST, N1_NO_LOOK_AHEAD, ROLLING_N1),
    "island": (
        RUNS,
        ISLAND_STAGE_REFUSAL,
        ISLAND_REFUSAL,
        ISLAND_REFUSAL,
        ISLAND_REFUSAL,
    ),
    "island-with-n1": (ISLAND_REFUSAL,) * 5,
    # The validator also refuses any staged input to the post-plan AC flow.
    "load-flow": (
        RUNS,
        STAGED_LOAD_FLOW,
        MYOPIC_LOAD_FLOW,
        MYOPIC_LOAD_FLOW,
        ROLLING_LOAD_FLOW,
    ),
}

N1_WARNINGS = {
    "myopic_sclopf_cost",
    "sclopf_scope_current_with_lf",
    "sclopf_radial_subnet",
}

# Assert each public refusal's actual advice, including the setting to change.
# The rest of the explanatory sentence can evolve without changing the remedy.
REFUSAL_ADVICE = {
    "rolling_with_sclopf": "Switch off What the Run computes › N-1 security",
    "rolling_with_ac_pf": "Switch off What the Run computes › Load flow",
    "myopic_with_ac_pf": "Switch off What the Run computes › Load flow",
    "stage2_multi_period": "Switch it off under What the Run computes › Load flow",
    "sclopf_grid_changes": "Set “Contingency scope” to “Current period”",
    "sclopf_no_branches": "switch N-1 security off under What the Run computes",
    "myopic_requires_multi_period": "Enable multi_investment_periods",
}


def _network(years):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    if len(years) > 1:
        n.set_investment_periods(list(years))
    n.add("Carrier", "AC")
    n.add("Bus", ["supply", "demand"], v_nom=110.0, carrier="AC")
    n.add(
        "Generator",
        "supply",
        bus="supply",
        p_nom=40.0,
        marginal_cost=1.0,
        control="Slack",
        carrier="AC",
    )
    n.add("Load", "demand", bus="demand", p_set=10.0, carrier="AC")
    n.add(
        "Line",
        ["l1", "l2"],
        bus0="supply",
        bus1="demand",
        s_nom=30.0,
        x=5.0,
        r=0.5,
        carrier="AC",
    )
    return n


def _config(way, **settings):
    strategy, look_ahead, years = WAYS[way]
    return SolverConfig(
        solve_strategy=strategy,
        lf_aggregate_future=look_ahead,
        multi_investment_periods=len(years) > 1,
        rolling_horizon=2,
        rolling_overlap=1,
        **settings,
    )


def _validation_outcome(n, cfg):
    # No unrelated error may hide behind "runs". Only scope-relevant warnings
    # belong in this matrix.
    issues = validate_for_run(n, cfg)
    for issue in issues:
        if issue.severity == "error":
            advice = REFUSAL_ADVICE[issue.code]
            assert advice in issue.message, (issue.code, issue.message)
    return (
        tuple(
            sorted(
                f"{issue.severity}:{issue.code}"
                for issue in issues
                if issue.severity == "error" or issue.code in N1_WARNINGS
            )
        )
        or RUNS
    )


def _island_strategy_reason(cfg):
    return island.strategy_refusal(solve_strategy=cfg.solve_strategy, sclopf=cfg.sclopf)


def _no_solve(*_args, **_kwargs):
    pytest.fail("A refusal check must finish before starting the solver")


def _island_reason(n, cfg):
    if reason := _island_strategy_reason(cfg):
        return reason
    if cfg.multi_investment_periods:
        # The strategy covers solver compatibility. The public cost-of-islanding
        # study owns the separate planning-period refusal.
        with pytest.raises(island.IslandMultiPeriodRefusal) as refusal:
            island.island_study(n, {}, solve=_no_solve)
        return str(refusal.value)
    return None


@pytest.mark.parametrize(
    "row,way,expected",
    [
        pytest.param(row, way, cell, id=f"{row}-{way}")
        for row, cells in EXPECTED.items()
        for way, cell in zip(WAYS, cells, strict=True)
    ],
)
def test_planning_way_matrix(row, way, expected):
    n = _network(WAYS[way][2])
    cfg = _config(way, **ROWS[row])
    if cfg.island_constraints:
        reason = _island_reason(n, cfg)
        actual = " ".join(reason.split()[:8]) if reason else RUNS
    else:
        actual = _validation_outcome(n, cfg)
    assert actual == expected


def test_myopic_island_reason_mentions_sampled_hours_even_without_look_ahead():
    without = _config("myopic", island_constraints=True)
    with_ahead = _config("myopic-look-ahead", island_constraints=True)
    assert (
        without.lf_aggregate_future is False and with_ahead.lf_aggregate_future is True
    )
    reason = _island_strategy_reason(without)
    # Task 96: look ahead is off, yet the text blames sample hours of later years.
    assert reason == (
        "island constraints run on the plain solve only; myopic foresight "
        "mixes representative future snapshots into the period"
    )
    assert _island_strategy_reason(with_ahead) == reason


@pytest.mark.parametrize(
    "row,way",
    [
        ("n1-horizon", "rolling"),
        ("n1-current-period", "rolling"),
        ("island", "myopic-look-ahead"),
        ("island-with-n1", "myopic-look-ahead"),
        ("load-flow", "myopic-look-ahead"),
    ],
)
def test_refusals_do_not_depend_on_setting_order(row, way):
    n = _network(WAYS[way][2])
    options = vars(_config(way, **ROWS[row]))
    forward = SimpleNamespace(**options)
    reverse = SimpleNamespace(**dict(reversed(options.items())))
    assert list(vars(forward)) == list(reversed(vars(reverse)))
    if forward.island_constraints:
        forward_reason = _island_reason(n, forward)
        assert forward_reason and _island_reason(n, reverse) == forward_reason
    else:

        def refusals(cfg):
            return sorted(
                (i.code, i.message)
                for i in validate_for_run(n, cfg)
                if i.severity == "error"
            )

        forward_refusals = refusals(forward)
        assert forward_refusals
        assert refusals(reverse) == forward_refusals


class IslandRefusalAdviceMissing(AssertionError):
    """The known advice gaps are the only accepted expected failure."""


@pytest.mark.xfail(
    strict=True,
    raises=IslandRefusalAdviceMissing,
    reason="No action with a setting name in the N-1, rolling, myopic or staged-study island refusals",
)
def test_island_refusal_text_names_an_action_and_setting():
    n = _network(WAYS["full-three-years"][2])
    reasons = {
        "island with N-1": _island_strategy_reason(
            _config("full-one-year", **ROWS["island-with-n1"])
        ),
        "island with rolling": _island_strategy_reason(
            _config("rolling", **ROWS["island"])
        ),
        "island with myopic": _island_strategy_reason(
            _config("myopic", **ROWS["island"])
        ),
        "staged island study": _island_reason(
            n, _config("full-three-years", **ROWS["island"])
        ),
    }
    assert all(reasons.values())
    settings = r"(?:island constraints|N-1 security|Contingency scope|solve_strategy|full solve|multi_investment_periods)"
    action = re.compile(
        rf"\b(?:switch|use|choose|set|disable|select)\b[^.!?]*\b{settings}\b", re.I
    )
    missing = {name: text for name, text in reasons.items() if not action.search(text)}
    if missing:
        # A partial repair must update this list. A full repair gives XPASS.
        assert missing.keys() == reasons.keys(), missing
        raise IslandRefusalAdviceMissing(missing)


def test_missing_scope_means_horizon_when_branch_availability_changes():
    way = "myopic-look-ahead"
    n = _network(WAYS[way][2])
    n.lines.loc["l2", "build_year"] = 2040
    default = _config(way, **N1)
    horizon = _config(way, **ROWS["n1-horizon"])
    current = _config(way, **ROWS["n1-current-period"])
    unset = SimpleNamespace(**vars(default))
    del unset.sclopf_scope
    expected = ("error:sclopf_grid_changes", *N1_COST)
    assert _validation_outcome(n, default) == expected
    assert _validation_outcome(n, unset) == expected
    assert _validation_outcome(n, horizon) == expected
    assert _validation_outcome(n, current) == N1_NO_LOOK_AHEAD


def test_n1_without_any_selected_outages_is_refused():
    n = _network(WAYS["full-one-year"][2])
    assert _validation_outcome(n, _config("full-one-year", sclopf=True)) == (
        "error:sclopf_no_branches",
    )


@pytest.mark.parametrize("way", WAYS)
def test_island_settings_present_but_switched_off_leave_callback_unchanged(way):
    n = _network(WAYS[way][2])
    cfg = _config(way, island_constraints=False)

    def callback(network, snapshots):
        pytest.fail("Preflight must not execute the LP callback")

    settings = {"requirements": {"scenarios": ["planned"]}}
    # Only the solver's callback wrapper answers whether switched-off rows
    # modify the callback. strategy_refusal assumes the rows are enabled.
    assert island._wrap_with_island(n, callback, cfg, island=settings) is callback


def test_myopic_for_a_single_year_is_refused():
    n = _network((2030,))
    cfg = SolverConfig(solve_strategy="myopic", investment_periods=[2030])
    assert _validation_outcome(n, cfg) == ("error:myopic_requires_multi_period",)
