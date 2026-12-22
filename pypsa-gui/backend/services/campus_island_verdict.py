"""
What a campus run's own frequency check says: does the campus pass, what
fails, which failures no cut can fix, and what was not judged.

The frequency cuts are not a verdict: E4, E6, the energy bridge and planned
islanding fail without one. ``judge`` reads the tables the run wrote
(``campus_freq_events.csv``, ``campus_freq_e1_hourly.csv``,
``campus_freq_bridge.csv``, ``campus_freq_planned.csv``, the UPSs in
``campus_freq_ups.csv`` and the island load flow in
``campus_freq_losses.csv``) with gridspine's ``failed`` and
``passed``, so an empty ``ok`` is neither. A Q8 rerun (``i_max_pu`` set) is a
sensitivity: named, never a failure.

E4 writes a row for each pickup block it reached and stops at one that does
not settle, so its rows are counted against the blocks of the run's campus
file. Not seen here: a last block that never settles on a site without a UPS.
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import yaml

#: The events in the words of the panel (``CampusIslandCutsSection``).
EVENT_WORDS = {
    "E1": "grid opens (E1)",
    "E2": "load step (E2)",
    "E3": "unit trip (E3)",
    "E4": "start from a dead bus (E4)",
    "E5": "PV loss (E5)",
    "E6": "planned islanding (E6)",
}
#: The events that need the island load flow at their hour.
FLOW_EVENTS = ("E2", "E3", "E5")
NO_EVENT = "the campus run judged no event"
HOURS_SHOWN = 5


@dataclasses.dataclass
class Judgement:
    """``fails``: ``{(period, hour)}``; ``no_cut``: the words for the failures
    no cut can fix; ``gaps``: why the run as a whole is not judged;
    ``unjudged``: the single results that were not; ``limited``: the Q8
    reruns that fail; ``results``: how many results were judged."""

    fails: set
    no_cut: list
    gaps: list
    unjudged: list
    limited: list
    results: int

    @property
    def verdict(self) -> str:
        if self.gaps and not self.fails:
            return _sentences("not judged", *self.gaps)
        head = f"fails at {_count(len(self.fails))}" if self.fails else "pass"
        no_cut = ["no cut can fix: " + ", ".join(self.no_cut)] if self.no_cut else []
        return _sentences(head, *no_cut, *self.gaps, *self.unjudged, *self.limited)

    @property
    def stopped(self) -> str:
        """Why the loop ends when nothing it judged fails."""
        if self.gaps:
            return _sentences(*self.gaps)
        return (
            _sentences("everything judged passes", *self.unjudged)
            if self.unjudged
            else "all pass"
        )

    @property
    def record(self) -> dict:
        """What a trial keeps: a verdict without it was read from the cuts alone."""
        return {"results": self.results, "not_judged": [*self.gaps, *self.unjudged]}


def _sentences(first, *rest) -> str:
    """The parts as sentences; the first keeps its lower case, as the panel shows it."""
    return ". ".join([first, *(part[0].upper() + part[1:] for part in rest)])


def _count(n) -> str:
    return f"{n} hour" + ("" if n == 1 else "s")


def _at(hours) -> str:
    """``at hours 0, 1 of 2030, hour 3 of 2035 and 2 more``."""
    hours = sorted(set(hours))
    shown: dict = {}
    for period, hour in hours[:HOURS_SHOWN]:
        shown.setdefault(period, []).append(str(hour))
    text = ", ".join(
        f"hour{'' if len(h) == 1 else 's'} {', '.join(h)} of {p}"
        for p, h in shown.items()
    )
    more = len(hours) - HOURS_SHOWN
    return f"at {text}" + (f" and {more} more" if more > 0 else "")


def _add(groups: dict, words, hour) -> None:
    groups.setdefault(words, set()).add(hour)


def _hour(row) -> tuple:
    return int(row["period"]), int(row["hour"])


def _table(run, name, title, columns, gaps) -> list[dict]:
    """The rows of one table, ``title`` its name for the user; one that is
    missing, off its columns or not readable is a gap."""
    try:
        df = pd.read_csv(run / name)
        if set(columns) - set(df.columns) or df[["period", "hour"]].isna().any(
            axis=None
        ):
            raise ValueError(name)
        return df.astype({"period": int, "hour": int}).to_dict("records")
    except (OSError, ValueError, KeyError):  # pandas' parser errors are ValueErrors
        gaps.append(f"{title} is missing or cannot be read")
        return []


def _pickup_blocks(run, gaps) -> int | None:
    """How many blocks E4 picks up, from the campus file the run used; None,
    a gap, when it does not say."""
    from gridspine.drivers.campus_study import CAMPUS_YAML

    try:
        spec = yaml.safe_load((run / CAMPUS_YAML).read_text())
        blocks = [float(b) for b in spec["campus"]["island"]["pickup_blocks"]["value"]]
        if not blocks:
            raise ValueError(CAMPUS_YAML)
        return len(blocks)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        gaps.append(
            "the list of pickup blocks in the run's campus file is missing or cannot be read"
        )
        return None


def _stopped_early(events, blocks) -> dict:
    """``{hour: words}`` where E4 did not reach its last block."""
    reached: dict = {}
    for row in events:
        if row["event"] == "E4":
            reached.setdefault(_hour(row), set()).add(row["block"])
    return {
        hour: f"{EVENT_WORDS['E4']} stopped after block {len(done)} of {blocks}"
        for hour, done in reached.items()
        if len(done) < blocks
    }


def _not_covered(scenarios, island_hours, events, sweep, planned, steps) -> list[str]:
    """What the run should have checked and has no row for."""
    from services.adequacy.grid_readiness import SCENARIO_WORDS

    gaps = []
    # the steps ``e1_every_hour`` runs: an import lost, an export lost
    crossing = {
        (*_hour(r), way)
        for r in steps
        if r["scenario"] == "seamless"
        for way, mw in (("import", r["dp_up_mw"]), ("export", r["dp_down_mw"]))
        if mw > 1e-9
    }
    skipped = {
        (p, h) for p, h, _ in crossing - {(*_hour(r), r["direction"]) for r in sweep}
    }
    if skipped:
        gaps.append(
            f"{EVENT_WORDS['E1']} was not run at {_count(len(skipped))} where power crosses the grid connection"
        )
    for scenario in sorted(scenarios):
        rows = (
            planned
            if scenario == "planned"
            else [r for r in events if r["scenario"] == scenario]
        )
        left = island_hours - {_hour(r) for r in rows}
        if left:
            gaps.append(
                f"the {SCENARIO_WORDS[scenario]} scenario has no result {_at(left)}"
            )
    return gaps


def judge(run, proposed=(), new=()) -> Judgement:
    """The run in ``run`` judged. ``proposed`` are its cuts and ``new`` those
    still to apply: a failing event is one a cut can fix only while its hour
    has one of those and no infeasible cut names the event."""
    from gridspine.drivers import campus_study as cs
    from gridspine.schema.island import ISLAND_HOURLY_CSV, SCENARIOS
    from gridspine.static import frequency as F

    gaps: list = []
    try:
        summary = json.loads((run / cs.FREQ_SUMMARY_JSON).read_text())
        scenarios = set(summary["scenarios"])
        island_hours = {(int(p), int(h)) for p, h in summary["island_hours"]}
    except (OSError, ValueError, KeyError, TypeError):
        gaps.append("the summary of the frequency check is missing or cannot be read")
        scenarios, island_hours = set(SCENARIOS), set()
    seamless = "seamless" in scenarios

    def table(name, title, columns, expected=True):
        return _table(run, name, title, columns, gaps) if expected else []

    events = table(cs.FREQ_EVENTS_CSV, "the table of events", F.EVENT_COLUMNS)
    sweep = table(
        cs.FREQ_E1_HOURLY_CSV,
        "the every-hour check of the grid opening",
        F.E1_HOURLY_COLUMNS,
        seamless,
    )
    bridge = table(
        cs.FREQ_BRIDGE_CSV,
        "the stored-energy check",
        F.BRIDGE_COLUMNS,
        seamless or "ups_bridged" in scenarios,
    )
    planned = table(
        cs.FREQ_PLANNED_CSV,
        "the planned-islanding check",
        F.PLANNED_COLUMNS,
        "planned" in scenarios,
    )
    losses = table(
        cs.FREQ_LOSSES_CSV, "the island load flow", F.LOSSES_COLUMNS, seamless
    )
    ups = table(
        cs.FREQ_UPS_CSV, "the table of what each UPS did", F.UPS_COLUMNS, seamless
    )
    steps = table(
        ISLAND_HOURLY_CSV,
        "the hourly island table of the solve",
        ("scenario", "dp_up_mw", "dp_down_mw"),
        seamless,
    )
    blocks = _pickup_blocks(run, gaps) if "ups_bridged" in scenarios else None
    unreadable = bool(gaps)

    can_fix = {(c["period"], c["hour"], c["scenario"]) for c in new}
    infeasible = {
        (c["period"], c["hour"], c["scenario"], c["event"])
        for c in proposed
        if not c["applicable"]
    }
    fails, no_cut, unjudged, limited, tie_open, results = set(), {}, {}, {}, set(), 0

    def read(hour, ok, words, cut=False):
        """One result: a failure, a pass or not judged."""
        nonlocal results
        if F.failed(ok):
            fails.add(hour)
            if not cut:
                _add(no_cut, words, hour)
        elif not F.passed(ok):
            _add(unjudged, (words, ""), hour)
            return
        results += 1

    stopped = _stopped_early(events, blocks) if blocks else {}
    for hour, words in stopped.items():
        read(hour, False, words)
    # What fails here explains its own UPS and bridge rows (the every-hour E1 is another run).
    failed_events = {
        (*_hour(r), r["scenario"], r["event"])
        for r in events
        if F.failed(r["ok"]) and r["i_max_pu"] != r["i_max_pu"]
    }

    for row in [*events, *sweep]:
        hour, event = _hour(row), row["event"]
        words = EVENT_WORDS.get(event, event)
        limit = row.get("i_max_pu")
        if limit is not None and limit == limit:  # a Q8 rerun
            if F.failed(row["ok"]):
                _add(limited, (limit, words), hour)
            elif not F.passed(row["ok"]):
                _add(
                    unjudged,
                    (f"{words} with a converter current limit of {limit:g} p.u.", ""),
                    hour,
                )
        elif row["binding"] == F.TIE_OPEN_NA and not F.failed(row["ok"]):
            tie_open.add(hour)
        else:
            key = (*hour, row["scenario"])
            if event == "E4" and F.failed(row["ok"]):
                words = stopped.get(hour, words)
            read(
                hour,
                row["ok"],
                words,
                cut=key in can_fix and (*key, event) not in infeasible,
            )
    for row in bridge:
        hour, words = _hour(row), f"stored energy of “{row['unit']}”"
        if F.failed(row["pickup_complete"]):
            # the time to bridge is then endless, so ``ok`` says nothing of the energy
            read(hour, False, stopped.get(hour, EVENT_WORDS["E4"]))
        elif F.passed(row["ok"]) and row["until_s"] < row["join_s"] - 1e-6:
            if (*hour, row["scenario"], "E1") not in failed_events:
                why = "the simulated time ends before the gensets have joined"
                _add(unjudged, (words, why), hour)
        else:
            read(hour, row["ok"], words)
    for row in ups:
        hour, event = _hour(row), row["event"]
        if (*hour, row["scenario"], event) in failed_events:
            continue
        name, during = f"UPS “{row['ups']}”", f"during {EVENT_WORDS.get(event, event)}"
        energy, stored = row["energy_mwh"], row["e_mwh"]
        if F.passed(row["autonomy_ok"]):
            results += 1
        elif energy != energy or stored != stored:
            _add(unjudged, (f"{name} {during}", "its stored energy is not known"), hour)
        elif energy > stored + 1e-12:  # gridspine's ``UpsLog.autonomy_ok``
            read(hour, False, f"{name} runs empty {during}")
        else:
            _add(
                unjudged,
                (
                    f"{name} {during}",
                    "it is still on battery at the end of the simulated time",
                ),
                hour,
            )
    for row in planned:
        read(_hour(row), row["feasible"], EVENT_WORDS["E6"])

    # An island load flow with no solution leaves E2, E3 and E5 out. With the
    # tie open the site is that island, so the hour fails.
    ran = {
        _hour(r)
        for r in events
        if r["scenario"] == "seamless" and r["event"] in FLOW_EVENTS
    }
    no_flow = [
        r for r in losses if not F.passed(r["i4_viable"]) and _hour(r) not in ran
    ]
    if no_flow:
        pcc = _table(
            run, cs.PCC_CSV, "the hourly table of the grid connection", (), gaps
        )
        open_hours = {_hour(r) for r in pcc if F.passed(r.get("tie_open"))}
        for row in no_flow:
            reason = (
                row["i4_reason"]
                if row["i4_reason"] == row["i4_reason"]
                else "no reason given"
            )
            if _hour(row) in open_hours:
                read(
                    _hour(row),
                    False,
                    f"no island load flow with the tie open ({reason})",
                )
            else:
                _add(
                    unjudged,
                    (
                        "E2, E3 and E5",
                        f"the island load flow has no solution ({reason})",
                    ),
                    _hour(row),
                )

    if not unreadable:
        gaps += _not_covered(scenarios, island_hours, events, sweep, planned, steps)
        if not results:
            gaps = [NO_EVENT]
        elif not island_hours:
            gaps.append(
                "the campus run has no island hour, so only the opening of the grid (E1) was judged"
            )

    notes = (
        [f"E1 and the bridge not judged at {_count(len(tie_open))} (tie open)"]
        if tie_open
        else []
    )
    for (what, why), hours in unjudged.items():
        notes.append(
            f"{what} not judged {_at(hours)}" + (f" because {why}" if why else "")
        )
    return Judgement(
        fails=fails,
        no_cut=[f"{words} {_at(hours)}" for words, hours in no_cut.items()],
        gaps=gaps,
        unjudged=notes,
        limited=[
            f"with a converter current limit of {limit:g} p.u.: {words} fails {_at(hours)}"
            for (limit, words), hours in limited.items()
        ],
        results=results,
    )
