# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-11: a goal in h/yr holds in every stage of a staged plan, not on the average year."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from services.adequacy import mc as MC
from services.adequacy.lole_verdict import stage_verdicts
from tests.test_energy_hub_critical_feeder import (
    _with_backup,
    _hub_with_one_critical_feeder,
    _mixed_paths,
    _pack,
    _run,
    _staged,
)


def _stage(years, per_year, lo=None, hi=None):
    lo, hi = (per_year if x is None else x for x in (lo, hi))
    return {
        "years": years,
        "lole_hours": per_year * years,
        "lole_ci": [lo * years, hi * years],
    }


def _judge(row, target_h):
    lo, hi = row["lole_ci"]
    word = "pass" if hi <= target_h else "fail" if lo > target_h else "inconclusive"
    return {"verdict": word}


def _verdicts(by_period, goal=3.0):
    out = stage_verdicts(by_period, goal, _judge)
    return out["verdict"], out["worst"]["period"], [s["verdict"] for s in out["stages"]]


def test_a_good_early_stage_does_not_pay_for_a_bad_later_one():
    assert _verdicts({"2030": _stage(5, 0.0), "2035": _stage(10, 4.38)}) == (
        "fail",
        "2035",
        ["pass", "fail"],
    )


def test_one_undecided_stage_leaves_the_plan_undecided():
    stages = {"2030": _stage(5, 2.9, 2.0, 3.5), "2035": _stage(10, 1.0)}
    assert _verdicts(stages) == ("inconclusive", "2030", ["inconclusive", "pass"])


def test_a_failing_stage_outranks_an_undecided_one_with_more_hours():
    stages = {"2030": _stage(5, 3.2, 3.1, 3.3), "2035": _stage(10, 3.4, 1.0, 6.0)}
    assert _verdicts(stages)[:2] == ("fail", "2030")


def test_every_stage_passing_names_the_one_with_most_hours_per_year():
    # 2035 has more hours in all (10), 2030 has more in each of its years (2).
    stages = {"2030": _stage(2, 2.0), "2035": _stage(10, 1.0)}
    assert _verdicts(stages) == ("pass", "2030", ["pass", "pass"])


def test_a_stage_reports_its_years_and_its_hours_per_year():
    s = stage_verdicts({"2035": _stage(10, 4.38, 4.0, 5.0)}, 3.0, _judge)["stages"][0]
    assert (s["period"], s["years"]) == ("2035", 10)
    assert s["lole_h_per_year"] == pytest.approx(4.38)
    assert s["lole_ci_h_per_year"] == pytest.approx([4.0, 5.0])


@pytest.mark.parametrize(
    "row", [{"lole_hours": 1.0, "lole_ci": [1, 1]}, _stage(0, 0.0)]
)
def test_a_stage_of_unknown_length_gives_no_verdict_for_the_stages(row):
    assert stage_verdicts({"2030": _stage(5, 0.0), "2035": row}, 3.0, _judge) is None
    assert stage_verdicts({}, 3.0, _judge) is None


def test_the_simulation_reports_what_a_stage_verdict_needs():
    inputs = MC.snapshot_inputs(_staged(_hub_with_one_critical_feeder()))
    res = MC.mc_adequacy(inputs, draws=50, seed=0)
    assert [r["years"] for r in res["by_period"].values()] == pytest.approx([5.0, 10.0])
    assert sum(r["years"] for r in res["by_period"].values()) == pytest.approx(
        res["horizon_years"]
    )
    for (_lab, a, b), row in zip(inputs.periods, res["by_period"].values()):
        w = inputs.weights[a:b]
        assert row["resolution_floor_h"] == pytest.approx(w.min() / res["n_samples"])
        assert row["event_h"] >= w.max() / res["n_samples"]


def _late_load(n):
    """``n`` in two stages, with no load behind the feeder in 2030."""
    n = _staged(n)
    n.loads_t.p_set = pd.DataFrame(
        {"hospital": np.r_[np.zeros(168), np.full(168, 10.0)]}, index=n.snapshots
    )
    return n


def _late_failure(goal=3.0):
    """The finding: 4.38 h/yr of outage in 2035, none in 2030."""
    n = _late_load(_hub_with_one_critical_feeder(feeder_rate=0.0005))
    return _run(n, _pack(goal)).sections["certification"]


def test_a_staged_plan_is_certified_in_every_stage():
    section = _late_failure()
    p = section.payload
    assert p["lole_h_per_year"] == pytest.approx(2.92)  # the average stays what it was
    assert p["verdict"] == "fail"
    assert [s["verdict"] for s in p["stages"]] == ["pass", "fail"]
    assert p["worst_stage"]["period"] == "2035"
    assert p["worst_stage"]["lole_h_per_year"] == pytest.approx(4.38)
    assert "2035" in section.note


def test_a_goal_every_stage_reaches_still_passes():
    p = _late_failure(goal=5.0).payload
    assert p["verdict"] == "pass"
    assert [s["verdict"] for s in p["stages"]] == ["pass", "pass"]


def test_a_pass_needs_every_stage_reported(monkeypatch):
    real = MC.mc_adequacy

    def last_stage_missing(*a, **k):
        res = real(*a, **k)
        res["by_period"].popitem()
        return res

    monkeypatch.setattr(MC, "mc_adequacy", last_stage_missing)
    section = _late_failure(goal=5.0)
    assert section.payload["verdict"] == "inconclusive"
    assert "did not report every period" in section.note


def _hospital_from_2035(feeder_rate, p_min):
    """Must-take solar at the hospital's bus, which has no load in 2030."""
    n = _staged(_hub_with_one_critical_feeder(feeder_rate=feeder_rate))
    n.links.at["crit_feeder", "p_min_pu"] = p_min
    sun = pd.Series(([0.0] * 12 + [0.5] * 12) * 14, index=n.snapshots)
    n.add("Generator", "crit_pv", bus="crit", carrier="solar", p_nom=5.0, p_max_pu=sun)
    n.loads_t.p_set = pd.DataFrame(
        {"hospital": np.r_[np.zeros(168), np.full(168, 10.0)]}, index=n.snapshots
    )
    n.generators["p_max_pu_includes_outages"] = n.generators.index == "crit_pv"
    return _run(n, _pack(3.0)).sections["certification"].payload


def test_a_feeder_that_cannot_be_simulated_is_bounded_per_stage():
    """Its bound falls in 2035 only, so 2030 keeps its pass."""
    p = _hospital_from_2035(0.0005, p_min=-1.0)
    assert [s["verdict"] for s in p["stages"]] == ["pass", "inconclusive"]


def test_a_bus_that_could_send_more_withholds_the_pass_of_that_stage_only():
    """Without load in 2030 its 2.5 MW of solar are more than a one-way feeder
    takes back; in 2035 its 10 MW of load use them (E4-28 with E4-11)."""
    p = _hospital_from_2035(1e-9, p_min=0.0)
    assert [s["verdict"] for s in p["stages"]] == ["inconclusive", "pass"]
    assert p["critical_feeders"][0]["sends_unlimited"] == [[0, 168]]
    p = _hospital_from_2035(1e-9, p_min=-1.0)
    assert [s["verdict"] for s in p["stages"]] == ["pass", "pass"]


def test_what_the_start_of_the_storage_can_change_counts_in_its_stage(monkeypatch):
    """E4-35 with E4-11: 40 h over the 10 years of 2035 are 4 h/yr there, above
    the goal of 3; on the average of the 15 years they would be 2.7."""
    from services.adequacy import run_up

    n = _staged(_hub_with_one_critical_feeder(feeder_rate=1e-6))
    n.add("StorageUnit", "bat", bus="island", p_nom=5.0, max_hours=2.0)
    n.storage_units[["outage_rate_value", "mttr_hours"]] = 1e-9, 8.0
    p = _run(n, _pack(3.0)).sections["certification"].payload
    assert [s["verdict"] for s in p["stages"]] == ["pass", "pass"]
    make = run_up.make_plan

    def unsettled(*args, **kw):
        plan = make(*args, **kw)
        return dataclasses.replace(plan, left={2035: (40.0, 1.0)})

    monkeypatch.setattr(run_up, "make_plan", unsettled)
    sec = _run(n, _pack(3.0)).sections["certification"]
    assert [s["verdict"] for s in sec.payload["stages"]] == ["pass", "inconclusive"]
    assert sec.payload["verdict"] == "inconclusive"
    assert sec.note.startswith("Reliability goal not decided: in the 2035 period, ")
    assert sec.payload["undecided"] == sec.note


PAIR = "crit_feeder and crit_feeder_2"


@pytest.mark.parametrize("rare_unit", [False, True])
def test_feeders_that_rarely_fail_together_hold_a_stage(monkeypatch, rare_unit):
    """Second pass on E4-32: the goal named the pair of feeders, but the period that decides had no line of it. The
    study ended with an error, and with another rare unit in the hub the note blamed that one."""
    from services.adequacy import enough_draws

    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 16_000)
    # Whether the pair alone holds the period is chance (one seed in four at this goal). These batches draw such a case.
    monkeypatch.setattr(enough_draws, "BATCH_CELLS", 250 * 8760)
    n = _with_backup(_hub_with_one_critical_feeder(feeder_rate=0.002))
    n.add("Link", "crit_feeder_2", **n.links.loc["crit_feeder"].dropna().to_dict())
    data = ["outage_rate_value", "mttr_hours"]
    n.generators.loc[["gen_a", "gen_b"], data] = 0.02, 8.0
    for name in ("gen_c", "gen_d", "gen_e"):
        n.add("Generator", name, **n.generators.loc["gen_a"].dropna().to_dict())
    if rare_unit:
        n.generators.loc["gen_e", "outage_rate_value"] = 1e-5
    sec = _run(_staged(n), _pack(0.32)).sections["certification"]
    p = sec.payload
    assert (p["verdict"], p["goal"]["held_by"]) == ("inconclusive", [PAIR])
    assert p["rare_outages_held"]["names"] == [PAIR]
    assert sec.note.startswith(f"In the 2035 period: An outage of “{PAIR}” is so rare")
    late = p["by_period"][2035]
    [line] = [x for x in late["rare_outages"] if x["name"] == PAIR]
    # By hand: both are out 0.002² of 87,600 h.
    assert line["upper_h"] == pytest.approx(0.002**2 * 87_600)
    # Those hours are on the period's range already, and not twice: a line may add no more than its own rare unit.
    beside = sum(x["upper_h"] for x in late["rare_outages"] if x is not line)
    assert late["lole_ci"][1] - late["drawn_lole_ci"][1] <= beside + 1e-9


def test_a_plan_with_one_stage_reads_as_before():
    p = (
        _run(_hub_with_one_critical_feeder(feeder_rate=0.0005), _pack(3.0))
        .sections["certification"]
        .payload
    )
    assert p["verdict"] == "fail" and p["stages"] is None and p["worst_stage"] is None


def test_the_start_check_counts_draws_for_the_stage_hardest_to_resolve():
    """One hour stands for 8,760/168 h of every year, in each stage; over the
    whole horizon the 5-year stage made it look like a third of that."""
    from services.adequacy.eh_study import resolution_weight

    weight, years = resolution_weight(_staged(_hub_with_one_critical_feeder()))
    assert weight / years == pytest.approx(8760 / 168)


def test_the_stages_add_up_to_the_plan():
    """To the last digits, not bit for bit: the plan's figure is the mean of each draw's sum over all
    hours, the parts are means of their own hours, so the two round differently."""
    res = MC.mc_adequacy(
        MC.snapshot_inputs(_staged(_hub_with_one_critical_feeder())), draws=50, seed=0
    )
    for total, key in (("lole_hours", "lole_hours"), ("eue_mwh", "eue_mwh")):
        parts = sum(r[key] for r in res["by_period"].values())
        assert parts == pytest.approx(res[total], rel=1e-12)


def test_an_outage_rare_in_one_stage_is_that_stage_s_own_line():
    """The plan's 336 hours hold it more than 10 times in 1,000 draws, the 48-hour stage does not."""
    from services.adequacy import rare_outages as RO
    from services.adequacy.copt import CoptUnit

    unit = CoptUnit("gas", 10.0, 1.4e-3, mttr_hours=24.0)
    inputs = MC.MCInputs(
        units=(unit,),
        storage=(),
        residual=np.full(336, 5.0),
        weights=np.r_[np.full(48, 5 * 8760 / 48), np.full(288, 10 * 8760 / 288)],
        periods=((2030, 0, 48), (2035, 48, 336)),
        nyears=15.0,
    )
    n = 1000
    whole = RO.touch_probability(unit.q, 24.0, 336)
    chances = [RO.touch_probability(unit.q, 24.0, h) for h in (48, 288)]
    assert n * whole > RO.MIN_DRAWN > n * chances[0] and n * chances[1] > RO.MIN_DRAWN
    res = {
        "lole_hours": 0.0,
        "lole_ci": [0.0, 0.0],
        "n_samples": n,
        "by_period": {
            p: {"years": y, "lole_hours": 0.0, "lole_ci": [0.0, 0.0]}
            for p, y in ((2030, 5.0), (2035, 10.0))
        },
    }
    out = RO.raise_upper_end(res, RO.rare_outages(inputs, n), inputs)
    assert "rare_outages" not in out["by_period"][2035]
    [line] = out["by_period"][2030]["rare_outages"]
    assert line["expected_draws"] == pytest.approx(n * chances[0])
    assert line["upper_h_per_year"] == pytest.approx(1.4e-3 * 8760)
    # On the plan's average the same line is a third as large: 4.09 h/yr against 12.3.
    assert out["rare_outages"][0]["upper_h_per_year"] == pytest.approx(
        1.4e-3 * 8760 / 3
    )
    assert out["by_period"][2030]["drawn_lole_ci"] == [0.0, 0.0]


def _review(payload):
    from services.adequacy.eh_review import review_report

    report = {
        "sections": {"certification": {"payload": payload}},
        "mc_lole_h": payload["mc_lole_h"],
    }
    return review_report(report)


def test_the_review_judges_the_worst_period_and_keeps_the_average():
    from services.adequacy.verdict_line import verdict_line

    out = _review(_late_failure().payload)
    assert out["summary"]["mc_lole_h_per_year"] == pytest.approx(2.92)
    assert out["summary"]["worst_stage"]["period"] == "2035"
    title = next(f["title"] for f in out["findings"] if f["id"] == "certification_fail")
    assert "4.38 h/yr in the 2035 period" in title
    assert "4.4 h/yr of shortfall in the 2035 period vs a 3 h/yr goal" in verdict_line(
        out["summary"]
    )


def test_the_report_lists_every_period():
    from services.reports.evidence import _t_certification

    rows = dict(_t_certification(_late_failure().payload).rows)
    assert "4.38 h/yr" in rows["Period 2035 (worst, gives the verdict)"]
    assert rows["Period 2030"].endswith(": goal reached")
    assert rows["Period 2035 (worst, gives the verdict)"].endswith(": goal not reached")
    # A missed period's range has no upper end (E4-32), nor has the one over the plan.
    assert ", above " in rows["Period 2035 (worst, gives the verdict)"]
    assert rows["LOLE interval"].startswith("above ")


def test_the_report_s_first_table_gives_the_worst_period():
    """2.92 h/yr against a goal of 3 would read as reached."""
    from services.reports.evidence import _t_headline

    payload = _late_failure().payload
    row = next(k for k, _ in _t_headline({}).rows if k.startswith("Expected shortfall"))
    head = {"mc_lole_h": payload["mc_lole_h"]}
    assert dict(_t_headline(head, payload).rows)[row] == (
        "4.38 h/yr in the 2035 period, the worst (2.92 h/yr on average over the plan)"
    )
    assert dict(_t_headline(head, {"mc_lole_h": 2.92}).rows)[row] == "2.92 h/yr"
    odd = {**payload, "worst_stage": {"period": "2099"}}
    assert "2.92" not in dict(_t_headline(head, odd).rows)[row]


def test_the_report_s_interval_is_per_year_like_its_figure():
    """``lole_ci`` holds hours over the whole plan; the row says h/yr."""
    from services.reports.evidence import _t_certification

    row = "LOLE interval"
    payload = {"lole_ci": [42.0, 46.5], "horizon_years": 15.0}
    assert dict(_t_certification(payload).rows)[row] == "2.80 – 3.10 h/yr"
    staged = dict(_t_certification(_late_failure().payload).rows)[row]
    assert staged.endswith("h/yr on average over the plan")
    for years in (None, 0.0):
        broken = {**payload, "horizon_years": years}
        assert "h/yr" not in dict(_t_certification(broken).rows)[row]


@pytest.mark.parametrize(
    "word, says", [("inconclusive", ": not decided"), (None, " years")]
)
def test_a_period_row_says_the_page_s_words_and_nothing_without_a_goal(word, says):
    from services.reports.evidence import _t_certification

    stage = {"period": "2030", "years": 5.0, "lole_h_per_year": 1.0}
    stage |= {"lole_ci_h_per_year": [0.5, 1.5], "verdict": word}
    rows = dict(_t_certification({"stages": [stage], "worst_stage": stage}).rows)
    assert rows["Period 2030 (worst, gives the verdict)"].endswith(says)


def test_without_a_goal_the_periods_are_listed_without_a_verdict():
    p = _late_failure(goal=None).payload
    assert p["verdict"] is None and p["worst_stage"]["period"] == "2035"
    assert [s["verdict"] for s in p["stages"]] == [None, None]


def test_the_review_reads_the_unresolved_hours_of_one_period_as_before():
    payload = {
        "verdict": "inconclusive",
        "target_lole_h": 25.0,
        "mc_lole_h": 10.5,
        "lole_h_per_year": 12.4,
        "feeder_bound": {"target_h_per_year": 25.0, "pockets": [{"bus": "it"}]},
    }
    out = _review(payload)
    assert out["summary"]["mc_lole_h_per_year"] == 10.5
    assert "about 10.5 h/yr of shortfall" in " ".join(
        f["title"] for f in out["findings"]
    )


def test_the_verdict_of_one_stage_is_not_held_back():
    n = _hub_with_one_critical_feeder(feeder_rate=0.0005)
    assert _run(n, _pack(30.0)).sections["certification"].payload["verdict"] == "pass"


def test_the_length_of_a_stage_comes_from_the_model_not_from_the_result(monkeypatch):
    real = MC.mc_adequacy

    def no_years(*a, **k):
        res = real(*a, **k)
        for row in res["by_period"].values():
            row.pop("years")
        return res

    monkeypatch.setattr(MC, "mc_adequacy", no_years)
    p = _late_failure().payload
    assert p["verdict"] == "fail"
    assert [(s["years"], s["verdict"]) for s in p["stages"]] == [
        (pytest.approx(5.0), "pass"),
        (pytest.approx(10.0), "fail"),
    ]


def test_the_note_names_the_worst_period_and_why(monkeypatch):
    from services.adequacy import eh_study as ES

    assert _late_failure().note.startswith("In the 2035 period: LOLE fails the target")
    real = ES.study_verdict
    monkeypatch.setattr(ES, "study_verdict", lambda *a, **k: (real(*a, **k)[0], None))
    assert (
        _late_failure().note == "In the 2035 period: 4.38 h/yr against a goal of 3 h/yr"
    )


def test_the_start_check_skips_hours_of_no_weight():
    from services.adequacy.eh_study import resolution_weight

    n = _staged(_hub_with_one_critical_feeder())
    n.snapshot_weightings.iloc[0] = 0.0
    weight, _years = resolution_weight(n)
    assert weight > 0.0


@pytest.mark.parametrize("years", [(5, None), (0, 0)])
def test_the_monte_carlo_goal_never_passes_stages_of_unknown_length(years):
    from tests._against_goal import plan_verdict

    def goal(hours):
        rows = {
            str(i): {"years": y, "lole_hours": hours, "lole_ci": [hours, hours]}
            for i, y in enumerate(years)
        }
        metrics = {
            "lole_hours": hours,
            "lole_ci": [hours, hours],
            "event_h": 0.0,
            "n_samples": 500,
            "by_period": rows,
        }
        return plan_verdict(metrics, 5.0, 2000)

    assert goal(1.0)["verdict"] == "not_confident"
    assert goal(9.0)["verdict"] == "miss"


def test_a_rare_outage_s_line_needs_no_years():
    """A result from before ``years`` keeps its line, over the stage's own hours."""
    from services.adequacy import rare_outages as RO

    rare = RO.RareOutage
    fields = {f: None for f in rare.__dataclass_fields__}
    line = RO._stage_line(
        rare(
            **{
                **fields,
                "name": "gas",
                "kind": "unit",
                "chance": (0.01,),
                "hours": (4.0,),
                "least": 10.0,
            }
        ),
        0,
        {},
        {"n_samples": 100},
    )
    assert line["upper_h_per_year"] == line["upper_h"] == 4.0


def test_a_stage_keeps_its_own_resolution_floor():
    """One step of 2030 is over the 5 years what one of 2035 is over its 10: the same per year of the stage."""
    p = _late_failure(goal=5.0).payload
    floors = [s["resolution_floor_h_per_year"] for s in p["stages"]]
    assert floors == pytest.approx([8760 / 168 / p["n_samples"]] * 2)


def test_a_stage_keeps_its_own_outages_the_simulation_does_not_draw():
    """0.01 x 8,760 = 87.6 h/yr behind the feeder in 2035, none without a load in 2030: 58.4 on the average year."""
    n = _late_load(_mixed_paths(_hub_with_one_critical_feeder()))
    p = _run(n, _pack(3.0)).sections["certification"].payload
    bounds = [s["critical_pocket_bound_h_per_year"] for s in p["stages"]]
    assert bounds == pytest.approx([0.0, 87.6])
    assert p["critical_pocket_bound_h_per_year"] == pytest.approx(58.4)


def test_one_more_draw_of_a_stage_weighs_as_that_stage_s_hours():
    """No outage is drawn, so one more draw is the stage's heaviest hour over the draws."""
    from services.adequacy.copt import CoptUnit

    inputs = MC.MCInputs(
        units=(CoptUnit("gas", 10.0, 0.0, mttr_hours=24.0),),
        storage=(),
        residual=np.full(336, 5.0),
        weights=np.r_[np.full(48, 5 * 8760 / 48), np.full(288, 10 * 8760 / 288)],
        periods=((2030, 0, 48), (2035, 48, 336)),
        nyears=15.0,
    )
    res = MC.mc_adequacy(inputs, draws=50, seed=0)
    n = res["n_samples"]
    first, second = res["by_period"].values()
    assert first["event_h"] == pytest.approx(912.5 / n)
    assert second["event_h"] == pytest.approx(304.1666667 / n)


def test_the_start_check_takes_the_harder_of_two_unequal_stages():
    """In 2035 half the hours stand for half as much, so its draws show finer steps than those of 2030."""
    from services.adequacy.eh_study import resolution_weight

    n = _staged(_hub_with_one_critical_feeder())
    late = np.flatnonzero(n.snapshots.get_level_values(0) == 2035)
    week = 8760 / 168
    for column in n.snapshot_weightings:
        n.snapshot_weightings.loc[n.snapshots[late], column] = np.tile(
            [week / 2, 3 * week / 2], 84
        )
    weight, years = resolution_weight(n)
    assert (weight / years, years) == (pytest.approx(week), pytest.approx(5.0))


def test_the_start_check_leaves_out_hours_that_stand_for_none():
    """An hour of weight 0 is not simulated; counted, it would read as a study that resolves anything."""
    from services.adequacy.eh_study import resolution_weight

    n = _staged(_hub_with_one_critical_feeder())
    before = resolution_weight(n)
    first = np.flatnonzero(n.snapshots.get_level_values(0) == 2030)[0]
    for column in n.snapshot_weightings:
        n.snapshot_weightings.loc[n.snapshots[first], column] = 0.0
    weight, _years = resolution_weight(n)
    assert weight == pytest.approx(before[0]) and weight > 0


def test_met_and_confident_are_said_of_every_stage():
    """The average is 2.92 h/yr with 2030 at 0: both would read as reached on it, or on one stage."""
    p = _late_failure(goal=3.0).payload
    assert (p["met_on_mean"], p["confident"]) == (False, False)
    p = _late_failure(goal=5.0).payload
    assert (p["met_on_mean"], p["confident"]) == (True, True)


def test_the_pages_say_the_same_words_as_the_report():
    """The frontend's copies of the unreadable-periods sentence and of the period words."""
    import pathlib
    import re

    from services.adequacy import lole_verdict as LV
    from services.reports import evidence

    src = pathlib.Path(__file__).parents[2] / "frontend/src"
    util = (src / "utils/stageGoal.ts").read_text(encoding="utf-8")
    listed = (src / "components/StageGoalList.tsx").read_text(encoding="utf-8")
    assert f'export const STAGES_UNREADABLE = "{LV.STAGES_UNREADABLE}"' in util
    words = dict(
        re.findall(r"(\w+): '(goal reached|goal not reached|not decided)'", listed)
    )
    assert {k: words.get(k) for k in evidence._GOAL_WORDS} == evidence._GOAL_WORDS
    assert set(
        re.findall(r"'(\w+)'", util.split("const VERDICTS = ")[1].split("]")[0])
    ) == {k for k in LV._RANK if k}


def test_a_period_of_one_year_is_one_year_in_the_report():
    from services.reports import evidence

    stage = {
        "period": "2030",
        "years": 1.0,
        "lole_h_per_year": 0.0,
        "lole_ci_h_per_year": [0.0, 0.0],
        "verdict": "pass",
    }
    other = {**stage, "period": "2035", "years": 10.0}
    rows = evidence._stage_rows({"stages": [stage, other], "worst_stage": other})
    assert "over 1 year:" in rows[0][1] and "over 10 years:" in rows[1][1]


def test_no_number_of_runs_settles_a_stage_whose_loads_lie_apart():
    # E4-38: added up, the town's supply covers the camp in 2035; the stage says so, never "50 runs settle it".
    n = _staged(_hub_with_one_critical_feeder(feeder_rate=0.0))
    n.add("Bus", "camp", carrier="AC")
    n.add("Generator", "camp set", bus="camp", carrier="OCGT", p_nom=500.0)
    n.generators.loc["camp set", ["outage_rate_value", "mttr_hours"]] = 0.0, 24.0
    n.add("Load", "camp", bus="camp", p_set=1.0)
    n.add(
        "Link",
        "cable",
        bus0="camp",
        bus1="island",
        p_nom=600.0,
        carrier="AC",
        outage_rate_value=0.0,
    )
    n.links_t.p_max_pu["cable"] = np.r_[np.ones(168), np.zeros(168)]
    n.links_t.p_min_pu["cable"] = -n.links_t.p_max_pu["cable"]
    p = _run(n, _pack(3.0)).sections["certification"].payload
    assert p["verdict"] == "inconclusive"
    assert [s["verdict"] for s in p["stages"]] == ["pass", "inconclusive"]
    held = p["rare_outages_held"]
    assert held["apart"] is True and held["draws_needed"] is None
    assert "More draws can't settle it" in held["text"]
