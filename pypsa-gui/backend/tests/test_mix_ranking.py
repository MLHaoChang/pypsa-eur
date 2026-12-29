"""DC chain 21: the mix comparison's figures and ranking
(``services/study/option_ranking.py``: ``mix_figures``, ``rank_mixes``;
reviewer conditions M8-M10). Pure dict inputs; round illustrative numbers."""

from __future__ import annotations

import itertools

import pytest

from services.study import option_ranking as R
from services.study_chain import mix as M

COST = 1.23e6
AVAIL = 0.99973
CO2 = 412.7
CFE = 0.613


def _fig(value, **extra):
    return {
        "value": value,
        "reason": None if value is not None else "not read",
        **extra,
    }


def _fork(
    oid,
    *,
    cost=COST,
    avail=AVAIL,
    meets=True,
    co2=CO2,
    cfe=CFE,
    mix=None,
    label=None,
    figures=True,
):
    art = f"art-{oid}"
    result = {"artefact_id": art, "lifecycle_cost": {"total": cost}}
    if figures:
        result["figures"] = {
            "availability": _fig(
                avail, meets_target=meets if avail is not None else None
            ),
            "co2_t_per_yr": _fig(co2),
            "cfe": _fig(cfe),
        }
    return {
        "option_id": oid,
        "label": label or f"Mix {oid}",
        "mix": mix or oid,
        "state": {
            "stages": [
                {
                    "stage": "planning",
                    "status": "done",
                    "freshness": "fresh",
                    "record": {"artefacts": [{"id": art}]},
                }
            ]
        },
        "result": result,
    }


def _rank(*forks):
    return R.rank_mixes(R.mix_figures(list(forks)))


def _order(out):
    return [r["option_id"] for r in out["rows"]]


def _ranks(out):
    return {r["option_id"]: r["rank"] for r in out["rows"]}


# ── mix_figures ───────────────────────────────────────────────────────────


def test_mix_figures_reads_the_planning_table():
    (row,) = R.mix_figures([_fork("a", mix="cc_bess")])
    assert row["cost"] == COST and row["mix"] == "cc_bess"
    assert row["availability"]["value"] == AVAIL
    assert row["co2_t_per_yr"]["value"] == CO2
    assert row["cfe"]["value"] == CFE
    assert row["meets_target"] is True and row["judged_availability"] is True


def test_a_table_without_figures_reads_not_recorded_never_zero():
    (row,) = R.mix_figures([_fork("a", figures=False)])
    assert row["cost"] == COST
    for key in ("availability", "co2_t_per_yr", "cfe"):
        assert row[key] == {"value": None, "reason": M.NOT_RECORDED}
    assert M.NOT_RECORDED == "not recorded: the planning table predates the mix figures"
    assert row["meets_target"] is False and row["judged_availability"] is False


def test_a_missed_goal_is_judged_though_a_period_has_no_availability():
    """E4-62: one period misses the goal, another has no diagram."""
    f, g = _fork("a"), _fork("b")
    for x in (f, g):
        x["result"]["figures"]["availability"] = {"value": None, "reason": "no diagram"}
    f["result"]["figures"]["availability"] |= {
        "reason": "missed, in 2030",
        "meets_target": False,
    }
    out = _rank(f, g)
    rows = {r["option_id"]: r for r in out["rows"]}
    assert rows["a"]["judged_availability"] and not rows["a"]["meets_target"]
    assert not rows["b"]["judged_availability"]
    assert "Not meeting it: Mix a." in out["no_pick_reason"]
    assert "Not judged: Mix b." in out["no_pick_reason"]


def test_a_fork_without_cost_carries_the_cost_reason_on_every_figure():
    f = _fork("a")
    f["state"]["stages"][0]["status"] = "failed"
    (row,) = R.mix_figures([f])
    assert row["cost"] is None
    for key in ("availability", "co2_t_per_yr", "cfe"):
        assert row[key]["value"] is None
        assert row[key]["reason"] == row["reason"]


def test_a_non_finite_figure_is_none_with_a_reason():
    f = _fork("a")
    f["result"]["figures"]["cfe"] = {"value": float("nan"), "reason": None}
    (row,) = R.mix_figures([f])
    assert row["cfe"]["value"] is None and row["cfe"]["reason"]


# ── the tie rule, level by level ──────────────────────────────────────────


def test_meeting_the_target_comes_first_even_at_higher_cost():
    out = _rank(_fork("cheap", cost=1.11e6, meets=False), _fork("dear", cost=COST))
    assert _order(out) == ["dear", "cheap"]
    assert _ranks(out) == {"dear": 1, "cheap": 2}
    assert out["recommended"] == "dear"


def test_then_lower_cost():
    out = _rank(_fork("b", cost=COST * 1.1), _fork("a", cost=COST))
    assert _order(out) == ["a", "b"]


def test_equal_cost_goes_to_higher_availability():
    out = _rank(_fork("a", avail=0.99961), _fork("b", avail=AVAIL))
    assert _order(out) == ["b", "a"]
    assert _ranks(out) == {"b": 1, "a": 2}


def test_equal_cost_and_availability_go_to_lower_co2():
    out = _rank(_fork("a", co2=CO2 + 1.3), _fork("b", co2=CO2))
    assert _order(out) == ["b", "a"]


def test_then_higher_cfe():
    out = _rank(_fork("a", cfe=0.587), _fork("b", cfe=CFE))
    assert _order(out) == ["b", "a"]


def test_all_four_equal_share_a_rank_ordered_by_option_id_only():
    out = _rank(_fork("zz"), _fork("aa"), _fork("mm"))
    assert _order(out) == ["aa", "mm", "zz"]
    assert set(_ranks(out).values()) == {1}
    assert out["recommended"] == "aa"


def test_a_shared_rank_skips_the_next_ranks():
    out = _rank(_fork("b"), _fork("a"), _fork("c", cost=COST * 2))
    assert _ranks(out) == {"a": 1, "b": 1, "c": 3}


# ── SIG_FIGS ──────────────────────────────────────────────────────────────


def test_sig_figs_is_six():
    assert R.SIG_FIGS == 6


@pytest.mark.parametrize(
    "key,base,tie,apart",
    [
        ("cost", 1.23456e6, 1.234564e6, 1.23457e6),
        ("avail", 0.999730, 0.9997304, 0.999731),
        ("co2", 412.700, 412.7004, 412.701),
        ("cfe", 0.613000, 0.6130004, 0.613001),
    ],
)
def test_sig_figs_boundary(key, base, tie, apart):
    assert R.same(base, tie)
    assert not R.same(base, apart)
    tied = _rank(_fork("b", **{key: base}), _fork("a", **{key: tie}))
    assert set(_ranks(tied).values()) == {1}
    split = _rank(_fork("a", **{key: base}), _fork("b", **{key: apart}))
    assert sorted(_ranks(split).values()) == [1, 2]


def test_sig_figs_tie_is_transitive():
    # Rounding, not a tolerance: 1.000004 and 1.000006 do not chain into a tie
    # through 1.000005.
    out = _rank(
        _fork("a", cost=1.0000040e6),
        _fork("b", cost=1.0000049e6),
        _fork("c", cost=1.0000051e6),
    )
    r = _ranks(out)
    assert r["a"] == r["b"] == 1 and r["c"] == 3


# ── None ordering and the not-judged flag ─────────────────────────────────


@pytest.mark.parametrize(
    "key,other",
    [("co2", CO2 * 10), ("cfe", 0.001)],
)
def test_a_none_sorts_after_any_value_within_its_level(key, other):
    out = _rank(_fork("a", **{key: None}), _fork("b", **{key: other}))
    assert _order(out) == ["b", "a"]
    row = {r["option_id"]: r for r in out["rows"]}["a"]
    assert row["pareto"] == R.NOT_COMPARED


def test_a_fork_without_availability_never_meets_is_flagged_and_never_picked():
    out = _rank(
        _fork("noav", avail=None, meets=True, cost=COST / 2),
        _fork("low", avail=0.99, meets=False),
    )
    rows = {r["option_id"]: r for r in out["rows"]}
    assert rows["noav"]["meets_target"] is False
    assert rows["noav"]["flags"] == [R.NOT_JUDGED]
    assert R.NOT_JUDGED == "availability not judged"
    assert rows["low"]["flags"] == []
    assert out["recommended"] is None


def test_availability_none_sorts_after_a_value_at_equal_cost():
    out = _rank(_fork("a", avail=None, meets=False), _fork("b", avail=0.9, meets=False))
    assert _order(out) == ["b", "a"]


def test_availability_without_a_target_verdict_is_flagged():
    f = _fork("a")
    f["result"]["figures"]["availability"].pop("meets_target")
    out = _rank(f, _fork("b"))
    rows = {r["option_id"]: r for r in out["rows"]}
    assert rows["a"]["flags"] == [R.NOT_JUDGED] and rows["a"]["meets_target"] is False
    assert out["recommended"] == "b"


# ── Pareto ────────────────────────────────────────────────────────────────


def test_pareto_over_complete_rows_only():
    out = _rank(
        _fork("best", cost=1.0e6, avail=0.9999, co2=300.0, cfe=0.8),
        _fork("worse", cost=1.2e6, avail=0.9998, co2=400.0, cfe=0.7),
        _fork("gap", cost=1.1e6, cfe=None),
    )
    p = {r["option_id"]: r["pareto"] for r in out["rows"]}
    assert p == {"best": R.UNDOMINATED, "worse": R.DOMINATED, "gap": R.NOT_COMPARED}


def test_a_row_with_a_none_never_dominates():
    # 'gap' beats 'b' on cost but has no CFE: it is not compared, so 'b' stays undominated.
    out = _rank(_fork("gap", cost=1.0e6, cfe=None), _fork("b", cost=1.2e6))
    p = {r["option_id"]: r["pareto"] for r in out["rows"]}
    assert p == {"gap": R.NOT_COMPARED, "b": R.UNDOMINATED}


def test_a_dominated_mix_still_ranks_by_the_tie_rule():
    # 'meets' is worse on every figure but the target verdict, which Pareto
    # does not read (availability 0.9998 vs 0.9999 both by value only).
    out = _rank(
        _fork("meets", cost=1.5e6, avail=0.9998, co2=500.0, cfe=0.5, meets=True),
        _fork("misses", cost=1.0e6, avail=0.9999, co2=300.0, cfe=0.8, meets=False),
    )
    rows = {r["option_id"]: r for r in out["rows"]}
    assert rows["meets"]["pareto"] == R.DOMINATED
    assert rows["misses"]["pareto"] == R.UNDOMINATED
    assert rows["meets"]["rank"] == 1 and rows["misses"]["rank"] == 2
    assert out["recommended"] == "meets"


def test_equal_rows_do_not_dominate_each_other():
    out = _rank(_fork("a"), _fork("b"))
    assert {r["pareto"] for r in out["rows"]} == {R.UNDOMINATED}


# ── the recommendation ────────────────────────────────────────────────────


def test_recommended_is_rank_one_of_the_meeting_group():
    out = _rank(
        _fork("x", cost=1.0e6, meets=False),
        _fork("y", cost=1.4e6),
        _fork("z", cost=1.3e6),
    )
    assert out["recommended"] == "z"
    assert out["no_pick_reason"] is None
    assert out["variant"] == R.BEST_MIX


def test_no_mix_meets_so_none_is_recommended_and_every_mix_is_named():
    out = _rank(
        _fork("a", meets=False, label="Gas heavy"),
        _fork("b", meets=False, label="Fuel cell"),
        _fork("c", avail=None, label="Free"),
    )
    assert out["recommended"] is None
    for name in ("Gas heavy", "Fuel cell", "Free"):
        assert name in out["no_pick_reason"]
    # A mix that is not judged is not said to miss the target.
    assert out["no_pick_reason"] == (
        "No mix is shown to meet the availability target, so none is recommended. "
        "Not meeting it: Gas heavy, Fuel cell. Not judged: Free."
    )


def test_fewer_than_two_costed_is_refused_naming_the_left_out():
    lost = _fork("b", label="Fuel cell")
    lost["state"]["stages"][0]["freshness"] = "stale"
    gone = _fork("c", label="Free")
    gone["result"] = None
    with pytest.raises(R.VariantError) as exc:
        _rank(_fork("a"), lost, gone)
    assert exc.value.kind == "mix_too_few_forks"
    assert "Fuel cell" in exc.value.message and "Free" in exc.value.message


def test_forks_without_cost_are_listed_last_unranked():
    gone = _fork("0", label="Free")
    gone["result"] = None
    out = _rank(_fork("b"), gone, _fork("a"))
    assert _order(out) == ["a", "b", "0"]
    last = out["rows"][-1]
    assert last["rank"] is None and last["pareto"] == R.NOT_COMPARED
    assert last["flags"] == [R.NOT_JUDGED]
    assert out["judged"] == 2


# ── stability ─────────────────────────────────────────────────────────────


def _mixed():
    gone = _fork("e", label="Gone")
    gone["result"] = None
    return [
        _fork("a", cost=1.3e6),
        _fork("b", cost=1.1e6, meets=False),
        _fork("c", cost=1.3e6),
        _fork("d", cost=1.2e6, cfe=None),
        gone,
    ]


def test_permuting_the_input_gives_identical_output():
    first = R.rank_mixes(R.mix_figures(_mixed()))
    for perm in itertools.permutations(_mixed()):
        assert R.rank_mixes(R.mix_figures(list(perm))) == first


def test_calling_twice_gives_identical_output():
    forks = _mixed()
    assert R.rank_mixes(R.mix_figures(forks)) == R.rank_mixes(R.mix_figures(forks))


def test_the_row_names_what_the_mix_held_and_did_not_build():
    a = _fork("a", mix="cc_bess")
    a["result"]["notes"] = [
        "mix Combined cycle + BESS: held at their built size: genset_old",
        "mix Combined cycle + BESS: not built in this mix: scgt_new, fuel_cell_new",
        "island_config.json names scgt_new: not built in this mix",
        "planning: an unrelated note",
    ]
    b = _fork("b", mix="free", cost=COST + 1.0)
    rows = {r["option_id"]: r for r in _rank(a, b)["rows"]}
    assert rows["a"]["mix_notes"] == a["result"]["notes"][:3]
    assert rows["b"]["mix_notes"] == []
