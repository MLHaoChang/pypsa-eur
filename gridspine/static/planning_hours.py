# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The planning screen over every hour of a study: one row per period and
outage, from one ``planning_criteria.screen_planning`` result per hour.

An outage passes only when every hour due was judged and holds. The row names
the failing hours and the worst hour of each kind of failure on its own, so an
hour without a solution never hides an overload in another.
"""

import math

import pandas as pd

from gridspine.static.planning_criteria import V_TOL

FAIL, PASS, NOT_JUDGED = "fail", "pass", "not_judged"
#: Load cut off by an outage counts from here (MW).
LOAD_LOST_TOL_MW = 1e-3

#: What is said of an outage at an hour whose load flow has no solution before any outage.
INTACT_UNSOLVED = "no load flow solution at this hour before any outage"

LEAD_COLUMNS = (
    "period",
    "contingency_id",
    "kind",
    "verdict",
    "hours_due",
    "hours_judged",
    "hours_failed",
    "failing_hours",
    "hour",
)
#: The worst hour per kind of failure; empty where no hour has that kind.
WORST_COLUMNS = (
    "worst_unsolved_hour",
    "worst_unsolved_cause",
    "worst_loading_hour",
    "worst_loading_pct",
    "worst_loading_branch",
    "worst_voltage_hour",
    "worst_voltage_excursion_pu",
    "worst_angle_hour",
    "worst_angle_deg",
)


#: How many ranges an hour list names before it only counts the rest.
MAX_RANGES = 20


def hour_ranges(hours) -> str:
    """``[1, 5, 6, 7]`` as ``"1, 5-7"``; past ``MAX_RANGES`` ranges, how many more hours there are."""
    out = []
    for h in sorted(set(map(int, hours))):
        if out and h == out[-1][1] + 1:
            out[-1][1] = h
        else:
            out.append([h, h])
    text = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out[:MAX_RANGES])
    more = sum(b - a + 1 for a, b in out[MAX_RANGES:])
    return f"{text} and {more} more hour{'' if more == 1 else 's'}" if more else text


def period_hours(period, hours) -> str:
    """``"period 2030 hours 0-11"``."""
    return (
        f"period {period} hour{'s' if len(set(hours)) > 1 else ''} {hour_ranges(hours)}"
    )


def _unsolved_cause(r) -> str:
    """Why an outage has no figures at an hour, or cuts load off; "" otherwise."""
    if r.get("intact"):
        return INTACT_UNSOLVED
    if r["islanded"]:
        return "the outage cuts part of the campus off"
    if float(r["load_lost_mw"]) > LOAD_LOST_TOL_MW:
        return "the outage cuts load off"
    return (
        ""
        if r["converged"] and r["stage2_verdict"] != "not_solved"
        else "no load flow solution after the outage"
    )


def _number(v) -> float:
    return -math.inf if v is None or pd.isna(v) else float(v)


def _outage_row(period, cid, kind, by_hour, due) -> dict:
    failing = [h for h, r in by_hour.items() if r["verdict"] == FAIL]
    missing = len(set(due) - set(by_hour))
    unsolved = {h: c for h, r in by_hour.items() if (c := _unsolved_cause(r))}
    figures = {h: r for h, r in by_hour.items() if not r.get("intact")}

    def worst(column, among):
        found = {h: _number(r.get(column)) for h, r in among.items()}
        at = max(found, key=found.get, default=None)
        return (None, None) if at is None or found[at] == -math.inf else (at, found[at])

    # the most load first; an hour with no solution before any outage only where no outage hour is worse
    unsolved_at = max(
        unsolved,
        key=lambda h: (
            not by_hour[h].get("intact"),
            _number(by_hour[h].get("load_lost_mw")),
        ),
        default=None,
    )
    load_at, load = worst("stage2_loading_pct", figures)
    volt_at, volt = worst("stage2_excursion_pu", figures)
    if volt is not None and volt <= V_TOL:
        volt_at = volt = None
    angle_at, angle = worst(
        "angle_deg", {h: r for h, r in figures.items() if r["angle_verdict"] == FAIL}
    )
    bad = [
        unsolved_at,
        load_at if load_at in failing else None,
        volt_at,
        angle_at,
        load_at,
    ]
    shown = next((h for h in bad if h is not None), next(iter(by_hour), None))
    row = {k: v for k, v in (by_hour.get(shown) or {}).items() if k != "intact"}
    return {
        **row,
        "period": period,
        "contingency_id": cid,
        "kind": kind,
        "verdict": FAIL if failing else NOT_JUDGED if missing or not by_hour else PASS,
        "hours_due": len(due),
        "hours_judged": len(set(due) & set(by_hour)),
        "hours_failed": len(failing),
        "failing_hours": hour_ranges(failing),
        "hour": shown,
        "worst_unsolved_hour": unsolved_at,
        "worst_unsolved_cause": unsolved.get(unsolved_at, ""),
        "worst_loading_hour": load_at,
        "worst_loading_pct": load,
        "worst_loading_branch": ""
        if load_at is None
        else by_hour[load_at]["stage2_branch"],
        "worst_voltage_hour": volt_at,
        "worst_voltage_excursion_pu": volt,
        "worst_angle_hour": angle_at,
        "worst_angle_deg": angle,
    }


def outage_table(rows, due: dict) -> pd.DataFrame:
    """
    One row per period and outage. ``rows`` are the per-hour results (dicts
    of ``screen_planning``'s columns with ``period``, ``verdict`` and, at an
    hour without a solution before any outage, ``intact``); ``due`` is
    ``{period: [hours]}`` of the solved project.
    """
    grouped: dict = {}
    for r in rows:
        key = (int(r["period"]), r["contingency_id"], r["kind"])
        grouped.setdefault(key, {})[int(r["hour"])] = r
    out = [
        _outage_row(period, cid, kind, by_hour, due[period])
        for (period, cid, kind), by_hour in sorted(
            grouped.items(), key=lambda kv: kv[0][0]
        )
    ]
    table = pd.DataFrame(out, columns=None if out else [*LEAD_COLUMNS, *WORST_COLUMNS])
    for c in (
        "hour",
        "worst_unsolved_hour",
        "worst_loading_hour",
        "worst_voltage_hour",
        "worst_angle_hour",
    ):
        table[c] = table[c].astype("Int64")
    middle = [c for c in table.columns if c not in (*LEAD_COLUMNS, *WORST_COLUMNS)]
    return table[[*LEAD_COLUMNS, *WORST_COLUMNS, *middle]]


def not_judged_table(rows, due: dict, note: str) -> pd.DataFrame:
    """One row per period and outage of ``rows``, none of them judged at any hour, for the reason ``note``."""
    listed = dict.fromkeys(
        (int(r["period"]), r["contingency_id"], r["kind"]) for r in rows
    )
    return pd.DataFrame(
        [
            (p, cid, kind, NOT_JUDGED, len(due[p]), 0, 0, "", pd.NA, note)
            for p, cid, kind in sorted(listed, key=lambda k: k[0])
        ],
        columns=[*LEAD_COLUMNS, "note"],
    )
