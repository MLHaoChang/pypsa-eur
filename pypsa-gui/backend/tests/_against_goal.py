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
