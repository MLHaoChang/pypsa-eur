# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A result with a fixed number of draws, judged against a goal with its rare outages. The app draws until the goal is
decided (``enough_draws``); the tests of the rare outages themselves need the draws held still."""

from services.adequacy import rare_outages


def against_goal(
    metrics: dict, inputs, target_h, *, seed, stop_event=None, skip_miss=True
) -> dict:
    """``with_rare_outages`` for the single-area simulation and ``lole_verdict``. ``target_h`` per horizon, None without a goal. ``skip_miss``: a plan whose
    expected hours miss the goal stays as it is, since no upper end changes that; False where the range itself is shown."""
    from services.adequacy.lole_verdict import lole_verdict
    from services.adequacy.mc import MAX_DRAWS, mc_adequacy

    if (
        skip_miss
        and target_h is not None
        and float(metrics["lole_hours"]) > float(target_h)
    ):
        return metrics

    def passes(m):
        goal = lole_verdict(
            m["lole_hours"],
            m["lole_ci"],
            target_h,
            m.get("event_h"),
            m["n_samples"],
            MAX_DRAWS,
            m.get("rare_outages"),
        )
        return goal["verdict"] == "pass"

    def run(hub, _areas, draws):
        return mc_adequacy(
            hub, draws=draws, seed=seed, max_draws=draws, stop_event=stop_event
        )

    return rare_outages.with_rare_outages(
        metrics,
        inputs,
        run,
        passes=None if target_h is None else passes,
        stop_event=stop_event,
    )


def plan_verdict(metrics: dict, target_h, max_draws) -> dict:
    """``lole_verdict`` of an MC result against ``target_h`` over its horizon.
    A staged plan reaches the goal in every stage (E4-11): its verdict and the
    figures behind it are the worst stage's, over that stage's hours, with all
    ``stages`` listed and ``worst_stage`` the one the verdict is about. One stage is the horizon
    itself. Stages that cannot be judged one by one leave no pass standing."""
    from services.adequacy.lole_verdict import lole_verdict, stage_verdicts

    by_period = metrics.get("by_period") or {}

    def judge(row: dict, target: float) -> dict:
        return lole_verdict(
            row["lole_hours"],
            row.get("lole_ci"),
            target,
            row.get("event_h"),
            metrics["n_samples"],
            max_draws,
            row.get("rare_outages"),
            from_full=row.get("from_full"),
        )

    whole = judge(metrics, float(target_h))
    if len(by_period) < 2:
        return whole
    years = sum(float(r.get("years") or 0.0) for r in by_period.values())
    staged = (
        stage_verdicts(by_period, float(target_h) / years, judge) if years > 0 else None
    )
    if staged is None:
        return (
            {**whole, "verdict": "not_confident"}
            if whole["verdict"] == "pass"
            else whole
        )
    shown = ("period", "years", "lole_h_per_year", "lole_ci_h_per_year", "verdict")
    worst = staged["worst"]
    return {
        **{k: v for k, v in worst.items() if k not in shown[:-1]},
        "stages": [{k: s[k] for k in shown} for s in staged["stages"]],
        "worst_stage": {k: worst[k] for k in shown},
    }
