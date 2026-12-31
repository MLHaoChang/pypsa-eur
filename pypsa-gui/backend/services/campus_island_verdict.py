"""
What a campus run's own frequency check says: does the campus pass, what
fails, which failures no cut can fix, and what was not judged.

The frequency cuts are not a verdict: E4, E6, the energy bridge and planned
islanding fail without one. ``judge`` reads the tables the run wrote
(``campus_freq_events.csv``, ``campus_freq_bridge.csv``, ``campus_freq_planned.csv``, the UPSs in
``campus_freq_ups.csv`` and the island load flow in
``campus_freq_losses.csv``) with gridspine's ``failed`` and
``passed``, so an empty ``ok`` is neither. A Q8 rerun (``i_max_pu`` set) is a
sensitivity: named, never a failure.

E4 writes a row for each pickup block it reached and stops at one that does
not settle, so its rows are counted against the ``blocks`` its hour's load takes
(the campus file's list where the row does not say); ``pickup_complete`` says whether
the last one settled. A run made under another rule (``frequency.out_of_date``) is not
judged, and one that did not judge every hour of the plan does not pass.
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import yaml

try:
    from gridspine.drivers import campus_study as cs
    from gridspine.schema.island import SCENARIOS
    from gridspine.schema.refusal import load_yaml
    from gridspine.static import frequency as F
    from gridspine.static import outage_check
    from gridspine.static.every_hour import judged_every_hour
except ImportError:  # a build without gridspine: ``judge`` answers 503
    cs = F = judged_every_hour = load_yaml = outage_check = None
    SCENARIOS = ()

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
FAILURES_SHOWN = 5
ALL_JUDGED = "everything judged passes"
NEXT_STEP = (
    "Change the site's units or the campus file, then run the campus study again."
)
NO_CUT_PROPOSED = f"no new cut is proposed for what still fails. {NEXT_STEP}"
CALCULATION_FAILED = (
    "This is a problem of the calculation, not proof of a fault on the site."
)
NO_FREQUENCY_CHECK = "this campus run has no frequency check"
OLD_RULE = "an app update changed how the island is checked after this run"
#: gridspine's notes on an island load flow that does not hold
#: (``island_flow``), by the full note, in the user's words. The two that
#: name what breaks a limit (voltage, overload) are shown as they are.
FLOW_REASONS = {
    "no reference: no grid-forming converter or genset can form the island": (
        "no battery converter or genset can form the island"
    ),
    "every grid-forming source is at its limit: the island cannot carry the hour": (
        "every unit that can form the island is at its limit"
    ),
}
#: Its notes where the calculation itself ended without a result: nothing
#: shows then that the site is at fault.
FLOW_NO_RESULT = {
    "the outer loops did not settle": "the calculation did not settle",
    "the island load flow did not converge": "the calculation found no solution",
}


@dataclasses.dataclass
class Judgement:
    """``fails``: ``{(period, hour)}``; ``no_cut``: the words for the failures
    no cut can fix; ``gaps``: why the run as a whole is not judged;
    ``unjudged``: the single results that were not; ``limited``: the Q8
    reruns that fail; ``results``: how many results were judged;
    ``no_result``: the island load flows with the tie open that gave no
    result, which count as failing without the site being at fault;
    ``beyond_running``: whether something fails that a genset kept running
    does not mend, a start from a dead bus, say; ``beside``: what the user
    should know of a result that passes, which leaves nothing open."""

    fails: set
    no_cut: list
    gaps: list
    unjudged: list
    limited: list
    results: int
    no_result: list
    beyond_running: bool = False
    beside: list = dataclasses.field(default_factory=list)
    #: Failures of the run as a whole, which no hour names: the fuel for the time asked.
    short: list = dataclasses.field(default_factory=list)

    @property
    def passes(self) -> bool:
        """Nothing fails and nothing is left open."""
        return not (self.fails or self.short or self.gaps or self.unjudged)

    @property
    def verdict(self) -> str:
        if self.fails or self.short:
            rest = [
                *self.short,
                *self._no_cut,
                *self.no_result,
                *self.gaps,
                *self.unjudged,
                *self.limited,
                *self.beside,
            ]
            head = f"fails in {_count(len(self.fails))}" if self.fails else "fails"
            return _sentences(head, *rest)
        if self.gaps:
            return _sentences("not judged", *self.gaps)
        head = "pass" if self.passes else ALL_JUDGED
        return _sentences(head, *self.unjudged, *self.limited, *self.beside)

    @property
    def stopped(self) -> str:
        """Why the loop ends when nothing it judged fails."""
        if self.short:
            return _sentences(*self.short)
        if self.gaps:
            return _sentences(*self.gaps)
        return "all pass" if self.passes else _sentences(ALL_JUDGED, *self.unjudged)

    @property
    def dead_end(self) -> str:
        """Why the loop ends when something fails and no new cut is left."""
        if self.no_result and not self.no_cut:
            return (
                "the island load flow gave no result, so the site is not shown to pass"
            )
        return NO_CUT_PROPOSED

    @property
    def refusal(self) -> str:
        """What follows "no new cut that the hub solve can take"."""
        if self.fails or self.short:
            return f". It {self.verdict}. {NEXT_STEP if self.no_cut or self.short else CALCULATION_FAILED}"
        if self.gaps:
            parts = _sentences("It was not judged", *self.gaps)
            return f". {parts}. Run the campus study again."
        if self.passes:
            return _sentences(", and nothing fails", *self.limited, *self.beside) + "."
        return f". {self.verdict[0].upper()}{self.verdict[1:]}."

    @property
    def _no_cut(self) -> list:
        more = len(self.no_cut) - FAILURES_SHOWN
        shown = self.no_cut[:FAILURES_SHOWN] + (
            [f"and {more} more"] if more > 0 else []
        )
        return ["no new cut is proposed for: " + " · ".join(shown)] if shown else []

    @property
    def record(self) -> dict:
        """What a trial keeps: a verdict without it was read from the cuts alone."""
        return {
            "passes": self.passes,
            "results": self.results,
            "not_judged": [*self.gaps, *self.unjudged],
        }


def _sentences(first, *rest) -> str:
    """The parts as sentences; the first keeps its lower case, as the panel shows it."""
    return ". ".join([first, *(part[0].upper() + part[1:] for part in rest)])


def _count(n) -> str:
    return f"{n} hour" + ("" if n == 1 else "s")


def _list(items, more=0) -> str:
    """``a, b and c``; ``a, b, c and 2 more``."""
    items = [*items, f"{more} more"] if more > 0 else list(items)
    return " and ".join(filter(None, [", ".join(items[:-1]), items[-1]]))


def _at(hours) -> str:
    """``at hours 0 and 1 of 2030``; ``at hours 0, 1, 2, 3, 4 of 2030 and 2 more``."""
    hours = sorted(set(hours))
    more = len(hours) - HOURS_SHOWN
    shown: dict = {}
    for period, hour in hours[:HOURS_SHOWN]:
        shown.setdefault(period, []).append(str(hour))
    named = [
        f"hour{'' if len(h) == 1 else 's'} {', '.join(h) if more > 0 else _list(h)} of {p}"
        for p, h in shown.items()
    ]
    return f"at {_list(named, more)}"


def _add(groups: dict, words, hour) -> None:
    groups.setdefault(words, set()).add(hour)


def _hour(row) -> tuple:
    return int(row["period"]), int(row["hour"])


def _table(run, name, title, columns, gaps) -> list[dict]:
    """The rows of one table, ``title`` its name for the user; one that is
    missing, off its columns or not readable is a gap."""
    try:
        df = pd.read_csv(run / name)
        if set(columns) - set(df.columns):
            raise ValueError(name)
        return df.astype({"period": int, "hour": int}).to_dict("records")
    except (OSError, ValueError, KeyError):  # pandas' parser errors are ValueErrors
        gaps.append(f"{title} is missing or cannot be read")
        return []


def _two_values(row) -> str:
    """Why gridspine left the row open: the island settings and the campus file differ; ``""`` elsewhere."""
    text = str(row.get("binding"))
    return (
        text.replace(f"{F.NOT_JUDGED}: ", "") if text.startswith(F.NOT_JUDGED) else ""
    )


def _pickup_blocks(run, gaps) -> int | None:
    """How many blocks E4 picks up, from the campus file the run used; None,
    a gap, when it does not say."""
    try:
        spec = load_yaml((run / cs.CAMPUS_YAML).read_bytes())
        blocks = [float(b) for b in spec["campus"]["island"]["pickup_blocks"]["value"]]
        if not blocks:
            raise ValueError(cs.CAMPUS_YAML)
        return len(blocks)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, yaml.YAMLError):
        gaps.append(
            "the list of pickup blocks in the run's campus file is missing or cannot be read"
        )
        return None


def _stopped_early(events, blocks) -> dict:
    """``{hour: words}`` where E4 did not reach the last block of the hour's load (``blocks`` in all
    where the run does not say), never settled after it, or lacks the power or energy for the load."""
    reached, asked, lacking = {}, {}, set()
    unsettled = set()
    for row in events:
        if row["event"] == "E4" and not _two_values(row):
            if row["binding"] == F.NO_CRITICAL_LOAD:
                continue
            reached.setdefault(_hour(row), set()).add(row["block"])
            asked[_hour(row)] = (
                blocks
                if row["blocks"] != row["blocks"] or row["blocks"] is None
                else int(row["blocks"])
            )
            if F.failed(row["pickup_complete"]):
                unsettled.add(_hour(row))
            if F.NOT_CARRIED in str(row["binding"]):
                lacking.add(_hour(row))
    words = {
        hour: f"{EVENT_WORDS['E4']} did not settle after its last block"
        for hour in unsettled
    }
    short = {hour: f"{EVENT_WORDS['E4']}, {F.NOT_CARRIED}" for hour in lacking}
    return (
        words
        | {
            hour: f"{EVENT_WORDS['E4']} stopped after block {len(done)} of {asked[hour]}"
            for hour, done in reached.items()
            if len(done) < asked[hour]
        }
        | short
    )


def _not_covered(scenarios, hours, events, planned, losses) -> list[str]:
    """What the run should have checked at ``hours``, all of the plan, and has no row for."""
    from services.adequacy.grid_readiness import SCENARIO_WORDS

    gaps = []
    left = hours - {_hour(r) for r in losses}
    if left:
        gaps.append(f"the island load flow has no result {_at(left)}")
    for scenario in sorted(scenarios):
        rows = (
            planned
            if scenario == "planned"
            else [r for r in events if r["scenario"] == scenario]
        )
        left = hours - {_hour(r) for r in rows}
        if left:
            gaps.append(
                f"the {SCENARIO_WORDS[scenario]} scenario has no result {_at(left)}"
            )
    # gridspine writes E1 at every hour of the ride-through, also with the tie open
    seamless = [r for r in events if r["scenario"] == "seamless"]
    left = {_hour(r) for r in seamless} - {
        _hour(r) for r in seamless if r["event"] == "E1"
    }
    if left:
        gaps.append(f"{EVENT_WORDS['E1']} has no result {_at(left)}")
    return gaps


def flow_words(note) -> tuple[str, str]:
    """What an island load flow did, and why, from gridspine's note on it."""
    if note in FLOW_NO_RESULT:
        return "gave no result", FLOW_NO_RESULT[note]
    named = isinstance(note, str) and note not in ("", "nan", "None")
    return "does not hold", FLOW_REASONS.get(note, note) if named else "no reason given"


def idle_growth_notes(idle) -> list[str]:
    """What a trial bought in vain, per genset, from ``campus_island_cuts._idle_growth``."""
    hours: dict = {}
    for key, grown in idle.items():
        for bought in grown:
            _add(hours, bought, key[:2])
    return [
        f"Enlarging “{unit}” from {was:g} to {now:g} MW did not help {_at(at)}: what was added does not run "
        f"in {'that hour' if len(at) == 1 else 'those hours'}"
        for (unit, was, now), at in hours.items()
    ]


def idle_growth_end(idle) -> str:
    """Why the loop ends when every hour that still fails is one of ``idle``."""
    hours = {key[:2] for key in idle}
    one = len(hours) == 1
    units = _list(
        [f"“{u}”" for u in sorted({g[0] for grown in idle.values() for g in grown})]
    )
    return (
        f"the solve met the cut{'' if len(idle) == 1 else 's'} by enlarging {units}, but what it added does not run "
        f"{_at(hours)}, so the check still fails there. Keep a unit running in {'that hour' if one else 'those hours'} "
        "or add a grid-forming battery, then run the campus study again."
    )


def missing_words(asked_h, missing) -> str:
    """What the hours that cannot be carried for the time asked lack at the most, and what would close it.
    ``missing``: ``(hour, MWh short, MW short, cause)`` of each."""
    energy, power = max(m[1] for m in missing), max(m[2] for m in missing)
    lacks = [
        f"{energy:.3g} MWh" if energy > 0 else "",
        f"{power:.3g} MW" if power > 0 else "",
    ]
    asked = f"the {asked_h:g} h asked" if asked_h else "the time asked"
    together = next((m[3] for m in missing if m[3]), "")
    why = (
        f" (the plan counts the batteries together, and {together})" if together else ""
    )
    return (
        f"carrying the critical load for {asked}, short by up to {' and '.join(filter(None, lacks))}{why}; "
        "more stored energy, another genset or a shorter time would close it, fails"
    )


def outage_left(run) -> str | None:
    """For a reader that judged only single losses: what the run's check of the time asked and of the fuel
    did not pass, in a sentence; None where both pass, or the run holds no such check."""
    try:
        summary = json.loads((run / cs.FREQ_SUMMARY_JSON).read_text())
        asked, fuel = summary["outage"], summary["fuel"]
        said = []
        if asked["failing"]:
            said.append(
                f"The site does not last the {asked['sustained_h']:g} h asked in "
                f"{_count(len(asked['failing']))}."
            )
        if any(
            str(why).startswith("how long the site lasts")
            for *_, why in summary["not_judged_hours"]
        ):
            said.append("How long the site lasts is not judged in every hour.")
        if fuel["verdict"] in ("fail", "not judged"):
            said.append(
                f"The fuel for the time asked {'is not enough' if fuel['verdict'] == 'fail' else 'is not judged'}: "
                f"{fuel['why']}."
            )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return " ".join(said) or None


def old_rule(run) -> bool:
    """Whether the run's frequency check was made under another rule; a summary that is missing or cannot be read says nothing."""
    from services.campus_electrical_service import require_engine

    require_engine()
    try:
        summary = json.loads((run / cs.FREQ_SUMMARY_JSON).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(summary, dict) and F.out_of_date(summary)


def judge(run, proposed=(), new=(), only=None) -> Judgement:
    """The run in ``run`` judged. ``proposed`` are its cuts and ``new`` those
    still to apply: a failing event is one a cut can fix only while its hour
    has one of those and no infeasible cut names the event. ``only`` leaves
    the results of every other scenario out."""
    from services.campus_electrical_service import require_engine
    from services.solver.held_reserves import said_of_run, time_unchecked

    require_engine()
    gaps: list = []
    check = (
        cs.FREQ_SUMMARY_JSON,
        cs.FREQ_EVENTS_CSV,
        cs.FREQ_BRIDGE_CSV,
        cs.FREQ_PLANNED_CSV,
        cs.FREQ_LOSSES_CSV,
        cs.FREQ_UPS_CSV,
    )
    if not any((run / name).is_file() for name in check):
        return Judgement(set(), [], [NO_FREQUENCY_CHECK], [], [], 0, [])
    if old_rule(run):
        return Judgement(set(), [], [OLD_RULE], [], [], 0, [])
    try:
        summary = json.loads((run / cs.FREQ_SUMMARY_JSON).read_text())
        scenarios = set(summary["scenarios"])
        if not scenarios or not scenarios <= set(
            SCENARIOS
        ):  # an imported project can hold any value
            raise ValueError(scenarios)
        judged, total = int(summary["hours_judged"]), int(summary["hours_total"])
        whole = judged_every_hour(summary)
        short = [str(s["text"]) for s in summary["reserve_short"]]
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        gaps.append("the summary of the frequency check is missing or cannot be read")
        scenarios, judged, total, whole = set(SCENARIOS), 0, 0, True  # the gap says it
        short, summary = [], {}
    if only is not None and not scenarios <= set(only):
        scenarios &= set(only)
        # the count is of all scenarios; an hour that is open in one of these has a row that says so, or none
        whole = True
    seamless = "seamless" in scenarios

    def table(name, title, columns, expected=True):
        return _table(run, name, title, columns, gaps) if expected else []

    events = table(cs.FREQ_EVENTS_CSV, "the table of events", F.EVENT_COLUMNS)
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
    # gridspine writes it at every hour, whatever the scenarios
    losses = table(cs.FREQ_LOSSES_CSV, "the island load flow", F.LOSSES_COLUMNS)
    ups = table(
        cs.FREQ_UPS_CSV, "the table of what each UPS did", F.UPS_COLUMNS, seamless
    )
    pcc = table(cs.PCC_CSV, "the hourly table of the grid connection", ())
    if only is not None:
        events, bridge, ups = (
            [r for r in rows if r["scenario"] in scenarios]
            for rows in (events, bridge, ups)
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
    no_result: dict = {}
    as_island: dict = {}

    def read(hour, ok, words, cut=False, under=no_cut, why=""):
        """One result: a failure (kept in ``under`` unless a cut can fix it), a pass or not judged."""
        nonlocal results
        if F.failed(ok):
            fails.add(hour)
            if not cut:
                _add(under, words, hour)
        elif not F.passed(ok):
            _add(unjudged, (words, why), hour)
            return
        results += 1

    stopped = _stopped_early(events, blocks) if blocks else {}
    for hour, words in stopped.items():
        read(hour, False, words)
    # What fails here explains its own UPS and bridge rows.
    failed_events = {
        (*_hour(r), r["scenario"], r["event"]): str(r["binding"])
        for r in events
        if F.failed(r["ok"]) and r["i_max_pu"] != r["i_max_pu"]
    }
    # An event not judged to its end says why itself (gridspine's ``NOT_CHECKED``).
    open_events = {
        (*_hour(r), r["scenario"], r["event"])
        for r in events
        if str(r["binding"]).startswith(F.NOT_CHECKED)
        and r["i_max_pu"] != r["i_max_pu"]
    }

    beyond, beside = {}, {}
    for row in events:
        hour, event = _hour(row), row["event"]
        words = EVENT_WORDS.get(event, event)
        note = F.told_beside(row["note"]) if isinstance(row["note"], str) else ""
        if note and F.passed(row["ok"]):
            _add(beyond if F.leaves_open(note) else beside, (words, note), hour)
        limit = row.get("i_max_pu")
        if limit is not None and limit == limit:  # a Q8 rerun
            if F.failed(row["ok"]):
                _add(limited, (limit, words), hour)
            elif not F.passed(row["ok"]):
                _add(
                    unjudged,
                    (
                        f"{words} with a converter current limit of {limit:g} p.u.",
                        _two_values(row),
                    ),
                    hour,
                )
        elif row["binding"] == F.TIE_OPEN_NA and not F.failed(row["ok"]):
            tie_open.add(hour)
        elif row["binding"] == F.NO_CRITICAL_LOAD:
            continue
        elif str(row["binding"]).startswith(F.NOT_CHECKED):
            why = str(row["binding"]).removeprefix(f"{F.NOT_CHECKED}: ")
            why = why.replace(f"{F.NOT_JUDGED}: ", "")
            _add(unjudged, (words, why), hour)
        else:
            key = (*hour, row["scenario"])
            if event == "E4" and F.failed(row["ok"]):
                words = stopped.get(hour, words)
            read(
                hour,
                row["ok"],
                words,
                cut=key in can_fix and (*key, event) not in infeasible,
                why=_two_values(row),
            )

    def too_small(row):
        """Why the UPS of ``row`` cannot carry its load, or None."""
        if not F.overloaded(row["it_mw"], row["rating_mw"]):
            return None
        return f"is rated {row['rating_mw']:.4g} MW, below its IT load of {row['it_mw']:.4g} MW"

    # Why gridspine left the stored energy of a pickup open, or what a UPS did: the size of the step has two
    # values. A limit with two values leaves only the event open; the UPS did the same under both.
    two_valued = {
        (*_hour(r), r["scenario"], r["event"]): _two_values(r) for r in events
    }
    for row in bridge:
        hour, words = _hour(row), f"stored energy of “{row['unit']}”"
        if small := too_small(row):
            read(hour, False, f"UPS “{row['unit']}” {small}")
            if not row["autonomy_s"] < row["needed_s"]:
                continue
        if F.failed(row["pickup_complete"]):
            # the time to bridge is then endless, so ``ok`` says nothing of the energy
            read(hour, False, stopped.get(hour, EVENT_WORDS["E4"]))
        elif not F.passed(row["ok"]) and row["e_mwh"] != row["e_mwh"]:
            # gridspine leaves ``ok`` empty; a study from before E3-02 says False for a UPS
            _add(unjudged, (words, "the energy stored in it is not known"), hour)
        elif F.passed(row["ok"]) and row["until_s"] < row["join_s"] - 1e-6:
            if (*hour, row["scenario"], "E1") not in failed_events:
                why = "the simulated time ends before the gensets have joined"
                _add(unjudged, (words, why), hour)
        else:
            if isinstance(row["needed_for"], str) and F.failed(row["ok"]):
                words = f"{words}, for {row['needed_for']}"
            read(
                hour,
                row["ok"],
                words,
                why=two_valued.get((*hour, row["scenario"], "E4"), ""),
            )
    for row in ups:
        hour, event = _hour(row), row["event"]
        key = (*hour, row["scenario"], event)
        name, during = f"UPS “{row['ups']}”", f"during {EVENT_WORDS.get(event, event)}"
        energy, stored = row["energy_mwh"], row["e_mwh"]
        if key in open_events or f"UPS {row['ups']}:" not in failed_events.get(
            key, f"UPS {row['ups']}:"
        ):
            continue  # the event says why itself, or failed for another reason that the UPS follows from
        if energy > 0 and (small := too_small(row)):
            read(hour, False, f"{name} {small}, {during}")
        why = two_valued.get(key)
        left_open = not (F.passed(row["autonomy_ok"]) or F.failed(row["autonomy_ok"]))
        if left_open and why:
            _add(unjudged, (f"{name} {during}", why), hour)
        elif F.passed(row["autonomy_ok"]):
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

    # An island load flow that does not hold leaves E2, E3 and E5 out with the
    # tie closed. With it open the site is that island, so the hour fails in
    # every scenario; a seamless run says so in rows of its own (``ran``).
    ran = {
        _hour(r)
        for r in events
        if r["scenario"] == "seamless" and r["event"] in FLOW_EVENTS
    }
    no_flow = [
        r for r in losses if not F.passed(r["i4_viable"]) and _hour(r) not in ran
    ]
    if no_flow:
        open_hours = {_hour(r) for r in pcc if F.passed(r.get("tie_open"))}
        for row in no_flow:
            hour, note = _hour(row), row["i4_reason"]
            how, why = flow_words(note)
            under = no_result if note in FLOW_NO_RESULT else no_cut
            if hour in open_hours:
                words = f"the island load flow with the tie open {how} ({why})"
                read(hour, False, words, under=under)
            else:
                because = f"the island load flow {how} ({why})"
                if seamless:
                    what = "load step, unit trip and PV loss (E2, E3, E5)"
                    _add(unjudged, (what, because), hour)
                else:
                    _add(as_island, because, hour)

    # The time asked (``gridspine.static.outage_check``) is no event: no cut answers it.
    # its hours are not among the ``results``, which say whether the run judged any event
    missing = []
    fuel_short, fuel_open = [], []
    if only is None:
        asked = summary.get("outage") or {}
        hours_asked = asked.get("sustained_h")
        for row in table(
            cs.ISLAND_OUTAGE_CSV, "the check of the time asked", outage_check.COLUMNS
        ):
            hour = _hour(row)
            if row["verdict"] == outage_check.FAIL:
                fails.add(hour)
                missing.append(
                    (
                        hour,
                        float(row["mwh_short"]),
                        float(row["mw_short"]),
                        row["cause"] if isinstance(row["cause"], str) else "",
                    )
                )
            elif row["verdict"] == outage_check.NOT_JUDGED:
                _add(unjudged, ("how long the site lasts", str(row["why"])), hour)
            elif row["verdict"] == outage_check.PASS:
                if hours_asked and row["window_h"] < hours_asked - 1e-9:
                    why = f"the period ends before the {hours_asked:g} h asked are over, so only the time left was tried"
                    _add(beside, ("how long the site lasts", why), hour)
        fuel = summary.get("fuel") or {}
        if fuel.get("verdict") == "fail":
            fuel_short.append(
                f"the fuel for the {fuel['hours']:g} h asked is not enough: {fuel.get('why')}"
            )
        elif fuel.get("verdict") == "not judged":
            said = (
                fuel["why"].rstrip(".")
                if fuel.get("assumed")  # an assumed tank says it in its own words
                else f"the fuel for the {fuel['hours']:g} h asked is not judged: {str(fuel.get('why')).rstrip('.')}"
            )
            time_passes = (
                hours_asked
                and not missing
                and not any(
                    what == "how long the site lasts" for what, _why in unjudged
                )
            )
            if time_passes:  # only the fuel is open, and the reader sees that
                said = f"the critical load is carried for the {hours_asked:g} h asked, and only the fuel is open: {said}"
            fuel_open.append(said)
    if missing:
        words = missing_words((summary.get("outage") or {}).get("sustained_h"), missing)
        for hour, *_ in missing:
            _add(no_cut, words, hour)
    if not unreadable:
        gaps += _not_covered(
            scenarios, {_hour(r) for r in pcc}, events, planned, losses
        )
        # A requirement with two values is said by the results held to it, and
        # matters to no other; a scenario only one of the two files has, by none.
        differ = [_two_values({"binding": t}) for t in summary.get("not_judged") or ()]
        one_sided = [why for why in differ if why.startswith(F.ONE_SIDED)]
        gaps += one_sided
        if not results:
            said = "; ".join(_two_values(r) for r in events)
            gaps = [NO_EVENT, *(why for why in differ if why in said), *one_sided]
        # the check counted losses, or a time a battery must last, the plan never held
        gaps += [f"the plan reserves too little: {text}" for text in short]

    notes = (
        [
            f"{EVENT_WORDS['E1']} and stored energy not judged in "
            f"{_count(len(tie_open))}, because the tie is already open"
        ]
        if tie_open
        else []
    )
    if not whole:
        notes.append(f"{judged} of {_count(total)} judged")
    for (what, why), hours in unjudged.items():
        notes.append(
            f"{what} not judged {_at(hours)}" + (f" because {why}" if why else "")
        )
    notes += [f"{words} {_at(hours)}: {why}" for (words, why), hours in beyond.items()]
    notes += [
        f"operation as an island was not judged {_at(hours)}, because {why}"
        for why, hours in as_island.items()
    ]
    # the fuel alone is open: it stands beside what else was not judged, and hides none of it
    notes += fuel_open
    # ``only`` asks about the events of a scenario, not about the time after them
    if only is None and (open_time := time_unchecked(run, scenarios)):
        notes.append(open_time)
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
        no_result=[f"{words} {_at(hours)}" for words, hours in no_result.items()],
        beside=[
            *([told.rstrip(".")] if (told := said_of_run(run)) else []),
            *(f"{words} {_at(hours)}: {why}" for (words, why), hours in beside.items()),
        ],
        short=fuel_short,
        beyond_running=not no_cut.keys() <= {EVENT_WORDS[e] for e in FLOW_EVENTS},
    )
