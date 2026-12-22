# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Which hours of a sized campus are kept and studied further (E9-01).

The sizing solves every hour of the run (``campus_study.size_campus``) and
reads every size, verdict and count from all of them. Two things then use
fewer hours, and both start from here:

* **The steps after it** that still solve the ranked hours alone (the
  investment and its re-check) get ``worst_hours`` beside the ranked ones:
  per period the hour at each end of what the sizing judged (the lowest and
  the highest voltage of each bus, the largest loading of each transformer
  intact and in an outage, of each cable and series capacitor, and the
  reactive exchange and correction in both directions), and per case one hour
  without a load-flow solution, so that a step which skips the other hours
  never passes what the sizing could not judge.
* **The transformer and bus tables** keep the ranked hours, those worst hours and every hour in which a check fails, ``KEPT_FAILING``
  per check at most (``kept_hours``). The connection point's own bus keeps
  every hour, because the voltage-stability screen reads its lowest voltage.
  The connection point's own table and those of the cables, the series
  capacitors and the reactive correction are small and keep every hour.
"""

from __future__ import annotations

import pandas as pd

#: The most failing hours of one check whose rows are kept. The count of failing hours never depends on it.
KEPT_FAILING = 200
CASE_KEYS = ["period", "hour", "case"]
Hour = tuple[int, int]


def _at(frame: pd.DataFrame, by: list, column: str, largest: bool) -> list:
    """The ``(period, hour)`` of the first largest (smallest) finite ``column`` of each group of ``by``."""
    values = frame[column].astype(float)
    frame = frame[values.notna()]
    if frame.empty:
        return []
    grouped = frame[column].astype(float).groupby([frame[c] for c in by])
    rows = frame.loc[grouped.idxmax() if largest else grouped.idxmin()]
    return [
        (int(p), int(h)) for p, h in rows[["period", "hour"]].itertuples(index=False)
    ]


def worst_hours(bus, trafo, line, series_cap, reactive, pcc) -> dict[Hour, list[str]]:
    """
    ``{(period, hour): why}`` of the hours the module docstring lists, in
    the order of time. The arguments are the full per-hour tables; an empty
    one adds nothing.
    """
    out: dict[Hour, list[str]] = {}

    def add(hours, why):
        for h in hours:
            if why not in out.setdefault(h, []):
                out[h].append(why)

    if len(bus):
        add(_at(bus, ["period", "bus"], "vm_pu", False), "lowest voltage")
        add(_at(bus, ["period", "bus"], "vm_pu", True), "highest voltage")
    if len(trafo):
        outage = (trafo["case"].astype(str) != "intact").rename("outage")
        for lost, why in (
            (False, "largest transformer loading"),
            (True, "largest transformer loading in an outage"),
        ):
            add(
                _at(trafo[outage == lost], ["period", "trafo"], "loading_pct", True),
                why,
            )
    if len(line):
        add(_at(line, ["period", "cable"], "i_ka", True), "largest cable current")
    if len(series_cap):
        add(
            _at(series_cap, ["period", "series_cap"], "i_ka", True),
            "largest series capacitor current",
        )
    for column, what in (
        ("q0_mvar", "reactive exchange"),
        ("q_comp_mvar", "reactive correction"),
    ):
        add(_at(reactive, ["period"], column, True), f"largest {what}")
        add(_at(reactive, ["period"], column, False), f"smallest {what}")
    lost = pcc[~pcc["converged"].astype(bool)]
    add(_first(lost, ["period", "case"]), "no load-flow solution")
    failed = reactive[~reactive["converged"].astype(bool)]
    add(_first(failed, ["period"]), "no solution with the reactive correction")
    return dict(sorted(out.items()))


def _first(frame, by) -> list:
    rows = frame.sort_values(["period", "hour"], kind="stable").drop_duplicates(by)
    return [
        (int(p), int(h)) for p, h in rows[["period", "hour"]].itertuples(index=False)
    ]


def study_hours(selection: pd.DataFrame, worst: dict[Hour, list[str]]) -> pd.DataFrame:
    """
    The ranked ``selection`` (``period``, ``hour``, ``reasons``) and the
    ``worst`` hours it does not hold, in the order of time.
    """
    ranked = {
        (int(r.period), int(r.hour)): list(r.reasons)
        for r in selection.itertuples(index=False)
    }
    hours = sorted({*ranked, *worst})
    return pd.DataFrame(
        [
            {
                "period": p,
                "hour": h,
                "reasons": ranked.get((p, h)) or worst[(p, h)],
                "ranked": (p, h) in ranked,
            }
            for p, h in hours
        ],
        columns=["period", "hour", "reasons", "ranked"],
    )


def kept_hours(study: pd.DataFrame, failing: dict[str, list[Hour]]) -> tuple:
    """
    ``(the hours whose rows the tables keep, {check: failing hours whose
    rows are left out})``: the ``study`` hours and the first ``KEPT_FAILING``
    failing hours of each check.
    """
    keep = {
        (int(p), int(h))
        for p, h in study[["period", "hour"]].itertuples(index=False)
    }
    for hours in failing.values():
        keep.update(hours[:KEPT_FAILING])
    left_out = {check: len(set(hours) - keep) for check, hours in failing.items()}
    return keep, {check: n for check, n in left_out.items() if n}


def trimmed(frame: pd.DataFrame, keep: set, always=None) -> pd.DataFrame:
    """``frame`` with the rows of the ``keep`` hours, and those ``always`` (a mask) marks."""
    if frame.empty:
        return frame
    held = pd.Series(
        [
            (int(p), int(h)) in keep
            for p, h in zip(frame["period"], frame["hour"])
        ],
        index=frame.index,
    )
    return frame[held if always is None else held | always]
