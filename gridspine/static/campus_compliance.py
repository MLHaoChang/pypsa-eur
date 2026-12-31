"""The PCC compliance report of a campus study (plan C5).

``campus_compliance(...)`` turns the study's own tables into one row per
check (``CHECKS``):

``pcc_reactive``
    The PCC reactive exchange against the study's band (C4b). The clause
    and tag are the requirement's.
``pcc_voltage``
    The PCC voltage, in every hour and case, against the profile's
    band for its nominal voltage. The clause and tag are the band's.
``campus_voltage``
    Every other bus. If the profile carries a ``campus_voltage`` band, that
    band and its clause and tag are used. Otherwise the buses are held to the
    same banded limits as the PCC. Inside the campus these are a **design**
    limit, not a code requirement, so that fallback is tagged ``assumed``,
    unless the band is still ``extracted`` (read from a document and not yet
    confirmed), which it then stays.
``transformer_loading``
    The highest loading of any transformer, intact or N-1, against 100 % of
    its rating (equipment). A campus without a transformer has no such row;
    the campus voltage row (or, without other buses, the PCC voltage row)
    then says so (``NO_TRANSFORMER``), so a reader can tell "not
    applicable" from "forgotten".
``switchgear``
    Ik'' and peak against each rated bus (C4c). Buses without a rating make
    the check ``not_rated``. One that fails only when the whole load counts
    as motors is ``not_decided``, never a pass (owner, MOTOR-RANGE-1).
``pcc_q_band``
    The PCC Q of every converged hour against the profile's P-dependent band
    (``q_capability_pq``), read at that hour's intact PCC P. A P outside the
    band's P range fails, naming the hour and P.
``pcc_power_factor``
    The PCC power factor of every converged hour against ``pf_min_lagging``
    (Q > 0) or ``pf_min_leading`` (Q < 0). Hours with ``|P|`` below
    ``PF_MIN_P_SHARE`` of ``p_ref`` are left out: the power factor of a site
    near zero exchange says nothing about its reactive behaviour. When no
    hour falls on a side with a limit, nothing is judged: ``unknown``.

``switch_loading``
    Only for a campus with switches (``supply``): the current of every closed
    contact, intact or N-1, against the switch's rated current. A contact that
    is not evaluated keeps the row from passing; an open one is named.
``switch_fault_level``
    Only with ``switch_faults``: the fault current through every closed switch,
    over the switch positions, against its rated short-time current.
``switch_over``
    Only when a switch can put the boards of a lone transformer on another one
    (``supply.over``): never judged, because no load flow is solved for it.

The two PCC checks above read ``requirement["p_ref_mw"]`` (the connection capacity the profile's
per-unit values scale by) and the intact rows of ``pcc``. Without the
profile's limit, without ``p_ref_mw`` or without ``pcc``, the row is
``unknown`` (detail ``NO_LIMIT`` for a missing limit): never pass, never
fail.

An hour or an N-1 case whose load flow has no solution is not evidence of
anything: it withdraws a ``pass`` of every check that reads it (``READS``) to
``unknown``, never touches a ``fail``, and is named in the row's detail. When
no hour has a solution at all the study is refused
(``require_solved``).

Signs are the study's at the connection point: ``p_mw`` is the ``ext_grid``
P, positive when the site imports (``res_ext_grid``); Q is positive when the
grid supplies reactive power into the site, i.e. a lagging power factor.

Every row carries:
- ``status_as_is``, for the campus as described;
- ``status_with_measures``, with the recommended transformer ratings and
  compensation. A voltage check becomes ``not_rechecked`` whenever any
  measure is recommended, because those measures move voltages and the
  study did not re-solve with them in place.
- ``value``, ``limit``, ``unit``, the worst ``(period, hour)``, the case of
  that reading (``worst_case``: ``intact`` or ``N-1:<unit>``; None for the
  reactive exchange, one figure per hour, and for the fault level, one per
  period), ``clause``, ``source`` and ``detail``; a voltage row also the
  band its limit is an edge of (``limit_min``, ``limit_max``; None for the
  other checks). A reactive pass that relies on ``Q_TOL`` (the exchange
  above the band by no more than it) says so in its detail. ``source`` is the limit's own tag, so a limit
  read from an uploaded grid code and not yet confirmed says ``extracted``.

With switches a case can have units on buses without supply. The campus
voltage then fails, no other row passes, and each row names this reason first:
no load flow was tried, so nothing says that it did not converge. A bus or a
transformer without supply in every hour is not evaluated and keeps its row
from passing. In a case that was solved, a voltage that is no number fails.

pandas only, plus the profile's band lookup.
"""
import json
import math
from types import SimpleNamespace
from typing import NamedTuple

import pandas as pd

from gridspine.schema.campus import quoted
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import CLOSED, OPEN
from gridspine.static.branch_years import differs
from gridspine.static.campus_flow import SIZING_REASON, UNIT_RATINGS, case_words
from gridspine.static.campus_sc import NOT_CLOSED, NOT_DECIDED, SHARE_UNKNOWN
from gridspine.static.motor_fault import SETTLE
from gridspine.static.switches import (NO_RATING, at_connection_point, hours_without_result, named, never_supplied,
                                       nothing_drawn, position_text, switched_over, unjudged)
from gridspine.templates.grid_codes import band_for, q_band_at

EQUIPMENT_CLAUSE = "equipment rating (not a grid-code clause)"
CHECKS = ("pcc_reactive", "pcc_voltage", "campus_voltage", "transformer_loading", "switchgear", "pcc_q_band",
          "pcc_power_factor")
#: Said once where not all switch positions are calculated.
ENTER_INTERLOCKS = ("If the plant has interlocks between switches that are not entered yet, enter them: they can rule "
                    "out positions.")
#: Added to the clause of the PCC checks of a normally open tie
#: (``requirement["tie_open"]``): they are made at the tie's rating, as
#: grid-connected operation.
OPEN_TIE_CLAUSE = " [applies with the tie closed (grid-connected operation), not to islanded operation]"
#: The transformer row's note for a normally open tie's PCC transformers.
OPEN_TIE_TRAFO = "normally open tie: rated at p_connection_mw, not sized from islanded hours"
#: The note a campus without a transformer carries in its voltage row.
NO_TRANSFORMER = "no transformer between the PCC and the site buses ({kv} kV): transformer loading not assessed"
#: Mvar tolerance for "on the band edge" after correction (the solver's tol).
Q_TOL = 0.011
#: Hours whose PCC ``|P|`` is below this share of ``p_ref`` have no power
#: factor check: near zero exchange the ratio is undefined or meaningless.
PF_MIN_P_SHARE = 0.1
#: The detail of a row whose studied hours have no load flow result at all.
NO_RESULT = "Not judged: no studied hour has a load flow result."
#: The detail of a row whose limit the profile does not set.
NO_LIMIT = "The grid code sets no limit for this."


#: The solved cases each check reads: ``any`` case (intact and N-1), the
#: ``pcc`` exchange of the hour (intact, and its reactive correction), or None
#: (no load flow). ``cable_loading`` is ``campus_invest``'s row.
READS = {"pcc_reactive": "pcc", "pcc_voltage": "any", "campus_voltage": "any", "transformer_loading": "any",
         "switchgear": None, "switch_loading": "any", "switch_fault_level": None,
         "switch_over": None, "pcc_q_band": "pcc", "pcc_power_factor": "pcc", "cable_loading": "any"}
#: What a row says of a case it could not read, before it names it.
UNSOLVED = "No load-flow solution"
#: How many unsolved cases a detail names before it only counts the rest.
NAMED_CASES = 5


class Unsolved(NamedTuple):
    """The ``(period, hour, case)`` without a solution: ``cases`` of the load
    flow, ``as_is`` the hours whose PCC exchange is unknown, ``after`` those
    whose exchange with measures is."""
    cases: tuple = ()
    as_is: tuple = ()
    after: tuple = ()

    def of(self, check) -> tuple:
        """``(as is, with measures)``: the unsolved cases ``check`` would have read."""
        reads = READS[check]
        if reads is None:
            return (), ()
        return (self.cases, self.cases) if reads == "any" else (self.as_is, self.after)


def unsolved_cases(reactive, pcc, cut=()) -> Unsolved:
    """What has no solution in the study's own tables. An hour whose first
    solve gave Q but whose correction failed has a known exchange as is.
    ``cut`` are the ``(period, hour, case)`` with units without supply
    (:class:`Supply`): not unsolved, their own reason stands in the rows."""
    cases = ()
    if pcc is not None and "converged" in pcc:
        bad = pcc[~pcc["converged"].astype(bool)]
        cases = tuple(k for k in ((int(r.period), int(r.hour), str(r.case)) for r in bad.itertuples(index=False))
                      if k not in cut)
    intact = {c for c in cases if c[2] == "intact"}
    bad = [((int(r.period), int(r.hour), "intact"), _finite(r.q0_mvar))
           for r in reactive[~reactive["converged"].astype(bool)].itertuples(index=False)]
    bad = [(k, known) for k, known in bad if k not in cut]
    return Unsolved(cases, tuple(sorted(intact | {k for k, known in bad if not known})),
                    tuple(sorted(intact | {k for k, _ in bad})))


def _finite(x) -> bool:
    return x is not None and math.isfinite(float(x))


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _named(cases) -> str:
    """"2 cases: period 3 hour 7 intact, period 3 hour 7 N-1:TR1"."""
    more = f" and {len(cases) - NAMED_CASES} more" if len(cases) > NAMED_CASES else ""
    names = ", ".join(f"period {p} hour {h} {case}" for p, h, case in cases[:NAMED_CASES])
    return f"{_count(len(cases), 'case')}: {names}{more}"


def withdraw_unsolved(row, unsolved: Unsolved) -> dict:
    """``row`` with a ``pass`` its unsolved cases do not support turned into
    ``unknown``, and those cases named in its detail."""
    if row["status_as_is"] == row["status_with_measures"] == "unknown":
        return row  # not judged for another reason, which the detail gives
    as_is, after = unsolved.of(row["check"])
    for col, missing in (("status_as_is", as_is), ("status_with_measures", after)):
        if missing and row[col] == "pass":
            row[col] = "unknown"
    missing = as_is or after
    if missing:
        what = UNSOLVED if as_is else "No solution with the reactive correction"
        said = f"{row['detail'].rstrip('.')}. " if row["detail"] else ""
        row["detail"] = f"{said}{what} in {_named(missing)}."
    return row


def require_solved(pcc, cut=()) -> None:
    """Refuse a study none of whose hours has a solution. With an
    hour that has units without supply (in ``cut``, as in
    ``unsolved_cases``) the study stands: its rows say what to change."""
    intact = pcc[pcc["case"].astype(str) == "intact"]
    if len(intact) and not intact["converged"].astype(bool).any():
        if any((int(r.period), int(r.hour), "intact") in cut for r in intact.itertuples(index=False)):
            return
        hours = [f"period {int(r.period)} hour {int(r.hour)}" for r in intact.itertuples(index=False)]
        more = f" and {len(hours) - NAMED_CASES} more" if len(hours) > NAMED_CASES else ""
        raise ContractError(
            f"no hour has a load-flow solution, so nothing can be sized or checked: "
            f"{', '.join(hours[:NAMED_CASES])}{more}. Check the loads against the transformers and the grid connection")


def _true(flag) -> bool:
    """A judgement read back from a table: True, numpy True or "True"."""
    return str(flag).strip().lower() == "true"


#: Columns added after the others were in use: they come last, here and in the
#: invested table (``campus_invest.with_measures``).
ADDED = ("worst_case", "limit_min", "limit_max", "hours_judged", "hours_failing", "hours_unsolved")
COLUMNS = ["check", "status_as_is", "status_with_measures", "value", "limit", "unit", "worst_period", "worst_hour",
           "clause", "source", "detail", *ADDED]


def _row(check, as_is, with_measures, value, limit, unit, where, clause, source, detail, case=None, band=None,
         hours=None):
    """``hours``: the ``(period, hour)`` judged and those of them that fail as is, as two sets; None for a check of no hour."""
    period, hour = where if where else (None, None)
    lo, hi = (band["v_min"], band["v_max"]) if band else (None, None)
    return {"check": check, "status_as_is": as_is, "status_with_measures": with_measures,
            "value": value, "limit": limit, "unit": unit, "worst_period": period, "worst_hour": hour,
            "worst_case": case, "clause": clause, "source": source, "detail": detail, "limit_min": lo, "limit_max": hi,
            "hours_judged": hours and len(hours[0]), "hours_failing": hours and len(hours[1]), "hours_unsolved": None,
            "_hours": hours}


def _voltage(rows: pd.DataFrame, profile, bus_kv, fixed_band=None):
    """Worst voltage against its band: ``(status, value, limit, where, band,
    bus, case, (hours judged, hours failing))``, the hours as sets.
    The worst is the largest excursion outside a band, or else the reading
    closest to its band edge. ``fixed_band`` replaces the per-voltage lookup."""
    worst, judged, failing = None, set(), set()
    for r in rows.itertuples(index=False):
        band = fixed_band or band_for(profile, bus_kv[r.bus])
        over, under = r.vm_pu - band["v_max"], band["v_min"] - r.vm_pu
        if math.isnan(r.vm_pu):                     # no voltage where there should be one: worse than any
            key, limit = math.inf, band["v_min"]
        elif over >= under:
            key, limit = over, band["v_max"]
        else:
            key, limit = under, band["v_min"]
        judged.add((int(r.period), int(r.hour)))
        if key > 1e-9:
            failing.add((int(r.period), int(r.hour)))
        if worst is None or key > worst[0]:
            worst = (key, float(r.vm_pu), limit, (int(r.period), int(r.hour)), band, r.bus, r.case)
    if worst is None:
        return None
    key, value, limit, where, band, bus, case = worst
    return ("fail" if key > 1e-9 else "pass"), value, limit, where, band, bus, case, (judged, failing)


def _to_resize(sizing):
    """The groups of ``size_transformers`` that need another size. One that
    only could not be judged (``not_judged``, or a case without a load flow
    solution) is not adequate either, and keeps its size."""
    judged = pd.Series(True, index=sizing.index)
    if SIZING_REASON in sizing:
        judged &= sizing[SIZING_REASON] == ""
    if "unconverged_hours" in sizing:
        judged &= sizing["unconverged_hours"] == 0
    short = ~sizing["adequate"].astype(bool)
    return sizing[short & (judged | (sizing["utilisation"] > 1.0))] if not judged.all() else sizing[short]


def _sized_without(group, n_minus_1, unsolved) -> str:
    """What a group's recommended size leaves out: the unsolved cases it counts."""
    members = set(str(group).split("+"))
    n = sum(case == "intact" or (_true(n_minus_1) and case.removeprefix("N-1:") in members)
            for _, _, case in unsolved.cases)
    return f", sized without {_count(n, 'unsolved case')}" if n else ""


def _transformer_row(trafo, sizing, held=frozenset(), unsolved=Unsolved()):
    """The ``transformer_loading`` row. ``held`` are a normally open tie's
    transformers (``campus_flow.held_transformers``): unsized, so no measure
    clears their overload, and the tie-closed clause is the row's only when
    the worst unit is one of them."""
    j = trafo["loading_pct"].idxmax()
    peak = float(trafo.at[j, "loading_pct"])
    as_is = "fail" if peak > 100.0 + 1e-9 else "pass"
    recs = [f"{r.group}: {r.units} x {r.recommended_unit_mva:g} MVA recommended "
            f"(now {getattr(r, UNIT_RATINGS, '') or f'{r.unit_rating_mva:g}'} MVA)"
            + _sized_without(r.group, r.n_minus_1, unsolved)
            for r in _to_resize(sizing).itertuples(index=False)]
    tie = trafo[trafo["trafo"].astype(str).isin(held)]
    tie_over = bool(len(tie)) and float(tie["loading_pct"].astype(float).max()) > 100.0 + 1e-9
    after = "pass" if all(pd.notna(r.recommended_unit_mva) for r in sizing.itertuples(index=False)) \
        and not tie_over else "fail"
    detail = "; ".join(recs) if recs else f"worst {trafo.at[j, 'trafo']} ({trafo.at[j, 'case']})"
    clause = "equipment rating (not a grid-code clause)"
    if len(tie):
        detail = f"{detail}; {OPEN_TIE_TRAFO}" + ("; the tie is overloaded, and no measure resizes it"
                                                  if tie_over else "")
        if str(trafo.at[j, "trafo"]) in held:
            clause += OPEN_TIE_CLAUSE
    return _row("transformer_loading", as_is, after, peak, 100.0, "%",
                (int(trafo.at[j, "period"]), int(trafo.at[j, "hour"])), clause, "assumed", detail,
                str(trafo.at[j, "case"]), hours=_loaded_hours(trafo))


def _loaded_hours(rows) -> tuple:
    """``(hours judged, hours over 100 %)`` of a per-case loading table, as sets."""
    peak = rows.groupby(["period", "hour"])["loading_pct"].max().astype(float).dropna()
    return tuple({(int(p), int(h)) for p, h in x.index} for x in (peak, peak[peak > 100.0 + 1e-9]))


def _unknown(check, unit, clause, source, detail):
    return _row(check, "unknown", "unknown", math.nan, math.nan, unit, None, clause, source, detail)


class Supply(NamedTuple):
    """What a study of a campus with switches, or with a branch that a studied
    period does not have, adds to its tables. ``cases`` is
    one ``(period, hour, case, HourFlow)`` per case of the load flow,
    ``at_pcc`` the buses that are at the connection point
    (``static/switches.at_connection_point``): not judged inside the campus,
    ``over`` the transformers whose boards a switch can put on another one
    (``static/switches.switched_over``), ``switches`` whether there are any."""
    cases: list
    at_pcc: frozenset = frozenset()
    over: tuple = ()
    switches: bool = True

    def cut(self):
        """The cases that have units with power on buses without supply."""
        return [c for c in self.cases if c[3].no_supply]

    def never(self, names, here):
        """Those of ``names`` that ``here(flow)`` holds in every case that converged."""
        return sorted(n for n in names if all(n in here(f) for *_, f in self.cases if f.converged))

    def idle_in(self) -> list:
        """``[(period, buses)]`` without supply in every solved case of a period, and with supply in another."""
        solved = {}
        for period, _, _, f in self.cases:
            if f.converged:
                solved.setdefault(period, []).append(set(f.not_supplied))
        idle = {p: set.intersection(*seen) for p, seen in solved.items()}
        always = set.intersection(*idle.values()) if idle else set()
        return [(p, sorted(b - always)) for p, b in sorted(idle.items()) if b - always]


def supply_of(campus, flows):
    """The :class:`Supply` of ``flows`` = ``{(period, hour): solve_cases(...)}``, or None for a campus without
    switches whose branches all stand in every studied period."""
    switches = bool(campus.switches)
    if not switches and not differs(campus, {p for p, _ in flows}):
        return None
    return Supply([(*key, case, f) for key, cases in flows.items() for case, f in cases.items()],
                  at_connection_point(campus), tuple(switched_over(campus)) if switches else (), switches)


def _not_supplied(rows, supply, trafo):
    """
    The rows with what the switches leave without supply (changes ``rows``).

    A case with units without supply has no voltage, no loading and no
    exchange: the campus voltage fails, whatever is built, and no other row
    that reads the load flow passes. The fault levels do not (``READS``): they
    are calculated per switch position, whatever the hours are. A bus or transformer without supply in every hour was never
    tested, so its row does not pass either. The reason stands first.
    """
    cut = supply.cut()
    dead = {b for *_, f in cut for b in f.cut_buses}                 # said below: they are why the row fails
    buses = supply.never({b for *_, f in supply.cases for b in f.not_supplied} - dead, lambda f: f.not_supplied)
    if buses:
        for r in rows:
            if r["check"] == "campus_voltage":
                _hold_back(r, never_supplied("bus", buses))
    for period, idle in supply.idle_in():
        for r in rows:
            if r["check"] == "campus_voltage":
                r["detail"] = "; ".join(filter(None, (r["detail"], nothing_drawn(period, idle))))
    if len(trafo):
        tested = set(trafo.loc[trafo["loading_pct"].notna(), "trafo"])
        idle = sorted(set(trafo["trafo"]) - tested)
        if idle:
            for r in rows:
                if r["check"] == "transformer_loading":
                    _hold_back(r, never_supplied("transformer", idle))
    if cut:
        period, hour, case, flow = cut[0]
        some, total = len({c[:2] for c in cut}), len({c[:2] for c in supply.cases})
        why = hours_without_result(some, total, (period, hour, case), flow.no_supply)
        for r in rows:
            if READS[r["check"]] is None:
                continue
            if r["check"] == "campus_voltage":
                hours = [set(of) | {c[:2] for c in cut} for of in r["_hours"] or ((), ())]      # (judged, failing)
                r.update(status_as_is="fail", status_with_measures="fail", value=math.nan, limit=math.nan,
                         limit_min=None, limit_max=None, worst_period=period, worst_hour=hour, worst_case=case,
                         _hours=hours, hours_judged=len(hours[0]), hours_failing=len(hours[1]))
            _hold_back(r, why)
            if r["check"] == "campus_voltage":
                one = len(dead) == 1
                _hold_back(r, f"Fails: {named(sorted(dead))} {'has' if one else 'have'} units in operation but no supply "
                              f"in {some} of the {total} studied hours, so {'its' if one else 'their'} voltage is "
                              "outside the limits.")
            r["no_result"] = why   # the same in every row, so a page can say it once


def _hold_back(row, why):
    """``row`` no longer passes, and says ``why`` first: what followed starts a sentence now (a name, before a
    colon, stays as the user wrote it)."""
    for status in ("status_as_is", "status_with_measures"):
        if row[status] == "pass":
            row[status] = "unknown"
    detail = row["detail"]
    if detail and not detail.split()[0].endswith(":"):
        detail = detail[0].upper() + detail[1:]
    row["detail"] = f"{why} {detail}" if detail else why


def _switch_row(supply, measures):
    """The ``switch_loading`` row: every closed contact against its rated
    current. One that is not evaluated keeps the row from passing.
    ``measures``: some are recommended, and no load flow was solved with them."""
    seen = [(p, h, case, r) for p, h, case, f in supply.cases for r in f.switch.itertuples(index=False)]
    judged = [x for x in seen if x[3].state == CLOSED]
    total = len({x[:3] for x in seen})
    where = {}                                     # {(state, switch): the cases without a loading for it}
    for *key, r in seen:
        if r.state not in (CLOSED, OPEN):
            where.setdefault((r.state, r.switch), set()).add(tuple(key))
    alike = {}                                     # one sentence for the switches with the same reason in as many cases
    for (state, name), cases in sorted(where.items()):
        some = "" if state == NO_RATING or len(cases) == total else f"{len(cases)} of {total}"
        alike.setdefault((state, some), []).append(name)
    why = [unjudged(state, names, some) for (state, some), names in alike.items()]
    never = sorted({r.switch for *_, r in seen} - {r.switch for *_, r in seen if r.state != OPEN})
    opened = [f"Open in every case: {named(never)}."] if never else []
    clause = EQUIPMENT_CLAUSE
    if not judged:
        return _unknown("switch_loading", "%", clause, "assumed", " ".join([*why, *opened]) or NO_RESULT)
    period, hour, case, top = max(judged, key=lambda x: x[3].loading_pct)
    status = "fail" if top.loading_pct > 100.0 + 1e-9 else "unknown" if why else "pass"
    after = "not_rechecked" if measures and status != "unknown" else status
    rated = 100.0 * top.i_ka / top.loading_pct if top.loading_pct else None
    text = f"Worst: “{top.switch}”, {top.i_ka:.3f} kA{f' of {rated:.4g} kA' if rated else ''}, {case_words(str(case))}."
    said = [text, *why] if status == "fail" else [*why, text]
    return _row("switch_loading", status, after, float(top.loading_pct), 100.0, "%", (period, hour), clause,
                "assumed", " ".join([*said, *opened]), str(case),
                hours=({(p, h) for p, h, *_ in judged}, {(p, h) for p, h, _, r in judged if r.loading_pct > 100.0 + 1e-9}))


class _Hour(NamedTuple):
    """One hour at the PCC whose exchange as is is known: P from ``pcc``'s
    intact case, Q as is (``q0``) and with measures (``q_final``, nan when the
    correction has no solution), MW and Mvar."""
    period: int
    hour: int
    p: float
    q0: float
    q_final: float


def _known(reactive):
    """The hours whose PCC Q as is is known, a failed correction included."""
    return reactive["converged"].astype(bool) | reactive["q0_mvar"].astype(float).notna()


def _position(row, of="") -> str:
    """The switch position of a fault level, to follow its figures ("" for the
    normal one): the one it is judged in, or that of the figure ``of``."""
    text = position_text(json.loads(getattr(row, f"{of}moved", "{}")), getattr(row, f"{of}out", None))
    return f", {text}" if text else ""


def _placed(row) -> str:
    """The detail of a bus with its switch position behind the figures, before the motors."""
    note = getattr(row, "motor_note", "")
    before, sep, after = row.detail.partition(f". {note}") if isinstance(note, str) and note else (row.detail, "", "")
    return before + _position(row) + sep + after


def _ends(low, high) -> str:
    """A current in kA, or both ends of the motors where they differ as shown."""
    low, high = f"{low:.2f}", f"{high:.2f}"
    return low if low == high else f"{low} to {high}"


def _switch_fault_row(faults):
    """The ``switch_fault_level`` row: every switch that is closed with supply
    in some position against its rated short-time current and the peak that
    goes with it. ``faults`` has one row per switch and period. A rating
    between the two ends of the motors is ``not_decided``, as for a bus."""
    used = faults[faults["basis"] != NOT_CLOSED]
    idle = sorted(set(faults["switch"]) - set(used["switch"]))
    unrated = sorted(set(used.loc[used["rated_ka"].isna(), "switch"]))
    rated = used[used["rated_ka"].notna()]
    between = rated["not_decided"].astype(bool)
    no_verdict = rated["adequate"].isna() & ~between
    why = []
    if unrated:
        one = len(unrated) == 1
        why.append(f"Not judged: switch{'' if one else 'es'} {named(unrated)} {'has' if one else 'have'} no rated "
                   f"short-time current. Enter {'it' if one else 'them'}.")
    if no_verdict.any():
        some = sorted(set(rated.loc[no_verdict, "switch"]))
        why.append("Not judged: not every switch position is calculated for "
                   f"switch{'' if len(some) == 1 else 'es'} {named(some)}.")
    notes = [f"Never closed with supply in a calculated position: {named(idle)}."] if idle else []
    if not len(rated):
        return _unknown("switch_fault_level", "kA", EQUIPMENT_CLAUSE, "assumed",
                        " ".join([*why, *notes]) or "Not judged: this campus has no switch.")
    over = rated["adequate"].eq(False)
    status = "fail" if over.any() else "unknown" if why else "not_decided" if between.any() else "pass"
    if between.any():
        why.append(f"Not decided: {named(sorted(set(rated.loc[between, 'switch'])))} within the rating with the stated motors, "
                   f"above it with everything that may be a motor. {SETTLE}.")
    among = rated[over] if over.any() else rated
    top = SimpleNamespace(**among.loc[among["utilisation"].idxmax()].to_dict())
    text = (f"Worst: “{top.switch}”, {_ends(top.ikss_max_ka, top.ikss_max_high_ka)} kA of {top.rated_ka:g} kA, "
            f"peak {_ends(top.ip_max_ka, top.ip_max_high_ka)} kA{_position(top)}.")
    if top.basis == SHARE_UNKNOWN:
        text += " Its own share of the current is not known, so the full fault current of the bus is used."
    notes += ["Not checked: the peak current when a switch closes onto a fault."]
    said = [text, *why] if over.any() else [*why, text]
    return _row("switch_fault_level", status, status, float(top.ikss_max_ka), float(top.rated_ka), "kA",
                (int(top.period), None), EQUIPMENT_CLAUSE, "assumed", " ".join([*said, *notes]))


def _pcc_hours(reactive, pcc, p_ref):
    """The ``_Hour`` of every hour with a known Q; None when P cannot be read."""
    if pcc is None or p_ref is None or not len(pcc):
        return None
    intact = pcc[pcc["case"].astype(str) == "intact"]
    p = {(int(r.period), int(r.hour)): float(r.p_mw) for r in intact.itertuples(index=False)}
    out = []
    for r in reactive[_known(reactive)].itertuples(index=False):
        key = (int(r.period), int(r.hour))
        if key in p and math.isfinite(p[key]):
            out.append(_Hour(*key, p[key], float(r.q0_mvar), float(r.q_final_mvar)))
    return out or None


def _why_unknown(lim, hours, p_ref):
    if lim is None:
        return NO_LIMIT
    if p_ref is None:
        return "connection capacity (P_ref) unknown: the per-unit limit cannot be scaled"
    if hours is None:
        return "no PCC active power for the studied hours"
    return None


def _q_band_status(lim, hours, p_ref, q_col):
    """``(status, worst, out_of_range, hours)`` of the Q band for the ``_Hour`` Q
    field ``q_col`` (``"q0"`` as is, ``"q_final"`` with measures). ``worst``
    is ``(key, period, hour, p, q, lo, hi, limit)`` in MW/Mvar over the hours
    inside the band's P range; ``out_of_range`` the first ``_Hour`` outside
    it; ``hours`` those judged and those of them that fail, as sets."""
    worst, outside, judged, failing = None, None, set(), set()
    for h in hours:
        period, hour, p, q = h.period, h.hour, h.p, getattr(h, q_col)
        if math.isnan(q):
            continue
        judged.add((period, hour))
        band = q_band_at(lim, p / p_ref)
        if band is None:
            failing.add((period, hour))
            outside = outside or h
            continue
        lo, hi = band[0] * p_ref, band[1] * p_ref
        over, under = q - hi, lo - q
        key, limit = (over, hi) if over >= under else (under, lo)
        if key > Q_TOL:
            failing.add((period, hour))
        if worst is None or key > worst[0]:
            worst = (key, period, hour, p, q, lo, hi, limit)
    fail = outside is not None or (worst is not None and worst[0] > Q_TOL)
    return ("fail" if fail else "pass"), worst, outside, (judged, failing)


def _worst_per_period(hours, at) -> list:
    """The hours of the worst reading of each period and direction of Q, as is and with measures: ``at(hours, q_col)``
    gives those of a group. The steps after the sizing judge them too (``campus_hours.worst_hours``)."""
    out = set()
    for q_col in ("q0", "q_final"):
        groups = {}
        for h in hours:
            groups.setdefault((h.period, getattr(h, q_col) > 0), []).append(h)
        for group in groups.values():
            out.update(at(group, q_col))
    return sorted(out)


def _mvar(x):
    """A Q-band edge as the Limit cell prints it: 3 decimals, a true minus sign."""
    return f"{x:.3f}".replace("-", "\u2212")


def _q_band_row(profile, hours, p_ref):
    lim = profile.get("q_capability_pq")
    why = _why_unknown(lim, hours, p_ref)
    if why:
        return _unknown("pcc_q_band", "Mvar", lim["clause"] if lim else "", lim["source"] if lim else "assumed", why)
    as_is, worst, outside, counts = _q_band_status(lim, hours, p_ref, "q0")
    after = _q_band_status(lim, hours, p_ref, "q_final")[0]

    def at(group, q_col):
        _, reading, out, _ = _q_band_status(lim, group, p_ref, q_col)
        return [w[1:3] for w in (reading,) if w] + [(h.period, h.hour) for h in (out,) if h is not None]

    ends = _worst_per_period(hours, at)
    if outside is not None:
        p = outside.p
        detail = (f"P {p:.2f} MW ({p / p_ref:.3f} pu) at ({outside.period}, {outside.hour}) is outside the band's "
                  f"P range {lim['points'][0][0]:g} to {lim['points'][-1][0]:g} pu")
        if worst is not None and worst[0] > Q_TOL:
            _, period, hour, _, q, lo, hi, _ = worst
            detail += (f"; worst inside the P range: Q {_mvar(q)} Mvar at ({period}, {hour}), "
                       f"band {_mvar(lo)} to {_mvar(hi)} Mvar")
        return {**_row("pcc_q_band", as_is, after, p, math.nan, "MW", (outside.period, outside.hour), lim["clause"],
                       lim["source"], detail, hours=counts), "_worst": ends}
    key, period, hour, p, q, lo, hi, limit = worst
    detail = f"worst at P {p:.2f} MW ({p / p_ref:.3f} pu); band {_mvar(lo)} to {_mvar(hi)} Mvar there"
    if as_is == "pass" and key > 0:
        detail += f"; passes within the solver tolerance of {Q_TOL:g} Mvar"
    row = _row("pcc_q_band", as_is, after, q, limit, "Mvar", (period, hour), lim["clause"], lim["source"], detail,
               hours=counts)
    row["limit_min"], row["limit_max"], row["_worst"] = lo, hi, ends
    return row


#: The profile's power factor limits: lagging (import of reactive power) and leading (export).
PF_SIDES = ("pf_min_lagging", "pf_min_leading")


def _pf_status(profile, hours, q_col):
    """``(status, worst, hours)`` of the power factor for the ``_Hour`` Q field
    ``q_col``; ``worst`` is ``(margin, period, hour, p, q, pf, limit, side)``.
    When no hour has a limit on its side nothing was judged: ``unknown``.
    ``hours``: those judged and those of them that fail, as sets."""
    worst, judged, failing = None, set(), set()
    for h in hours:
        period, hour, p, q = h.period, h.hour, h.p, getattr(h, q_col)
        side = "pf_min_lagging" if q > 0 else "pf_min_leading" if q < 0 else None
        if side is None or side not in profile:
            continue
        pf = abs(p) / math.hypot(p, q)
        limit = float(profile[side]["value"])
        judged.add((period, hour))
        if pf - limit < -1e-9:
            failing.add((period, hour))
        if worst is None or pf - limit < worst[0]:
            worst = (pf - limit, period, hour, p, q, pf, limit, side)
    if worst is None:
        return "unknown", None, (set(), set())
    return ("fail" if worst[0] < -1e-9 else "pass"), worst, (judged, failing)


def _pf_row(profile, hours, p_ref):
    sides = [k for k in PF_SIDES if k in profile]
    lim = profile[sides[0]] if sides else None
    why = _why_unknown(lim, hours, p_ref)
    if why:
        return _unknown("pcc_power_factor", "", lim["clause"] if lim else "", lim["source"] if lim else "assumed",
                        why)
    floor = PF_MIN_P_SHARE * p_ref
    kept = [h for h in hours if abs(h.p) >= floor]
    note = (f"{len(hours) - len(kept)} hour(s) with |P| below {PF_MIN_P_SHARE:.0%} of p_ref ({floor:.2f} MW) "
            "left out") if len(kept) < len(hours) else ""
    if not kept:
        return _unknown("pcc_power_factor", "", lim["clause"], lim["source"], note)
    as_is, worst, counts = _pf_status(profile, kept, "q0")
    after = _pf_status(profile, kept, "q_final")[0]
    unset = [k.removeprefix("pf_min_") for k in PF_SIDES if k not in profile]
    extra = [x for x in (note, f"no {unset[0]} limit set" if unset else "") if x]
    if worst is None:
        return _row("pcc_power_factor", as_is, after, math.nan, math.nan, "", None, lim["clause"], lim["source"],
                    "; ".join(["no hour on a side with a limit", *extra]))
    margin, period, hour, p, q, pf, limit, side = worst
    own = profile[side]
    detail = "; ".join([f"{side.removeprefix('pf_min_')} at P {p:.2f} MW, Q {q:.2f} Mvar", *extra])
    ends = _worst_per_period(kept, lambda group, q_col: [w[1:3] for w in (_pf_status(profile, group, q_col)[1],) if w])
    return {**_row("pcc_power_factor", as_is, after, pf, limit, "", (period, hour), own["clause"], own["source"], detail,
                   hours=counts), "_worst": ends}


def _reactive_row(reactive, comp, requirement, unsolved, rating=""):
    """The ``pcc_reactive`` row; unknown when no hour's exchange is known."""
    lim = float(requirement["q_limit_mvar"])
    ok = reactive[reactive["converged"].astype(bool)]
    as_known = reactive[_known(reactive)]
    if as_known.empty and not unsolved.after:
        return _unknown("pcc_reactive", "Mvar", requirement["clause"], requirement["source"], NO_RESULT)
    if as_known.empty:
        return _unknown("pcc_reactive", "Mvar", requirement["clause"], requirement["source"],
                        f"No reactive exchange is known. {UNSOLVED} in {_named(unsolved.after)}.")
    i = as_known["q0_mvar"].abs().idxmax()
    as_is = "pass" if as_known["compliant_without"].astype(bool).all() else "fail"
    after = "pass" if (ok["q_final_mvar"].abs() <= lim + Q_TOL).all() else "fail"
    cap, ind = float(comp.at["capacitive", "recommended_mvar"]), float(comp.at["inductive", "recommended_mvar"])
    q_inv = float(as_known["q_inverters_mvar"].abs().max())
    detail = (f"inverters supply up to {q_inv:.1f} Mvar{f' ({rating})' if rating and q_inv > 0 else ''}; "
              f"compensation recommended: {cap:g} Mvar capacitive, {ind:g} Mvar inductive"
              + (f", sized without {_count(len(unsolved.after), 'unsolved hour')}" if unsolved.after else ""))
    # a pass within Q_TOL above the band is said, so a value over the limit never reads as a silent pass
    passed = [*(ok["q_final_mvar"].abs() if after == "pass" else []),
              *(as_known["q0_mvar"].abs() if as_is == "pass" else [])]
    q_edge = max(passed, default=0.0)
    if q_edge > lim:
        detail += (f"; passes within the solver tolerance of {Q_TOL:g} Mvar: {q_edge:.3f} Mvar against the "
                   f"{lim:.3f} Mvar band")
    judged = {(int(r.period), int(r.hour)): bool(r.compliant_without) for r in as_known.itertuples(index=False)}
    return _row("pcc_reactive", as_is, after, float(as_known.at[i, "q0_mvar"]), lim, "Mvar",
                (int(as_known.at[i, "period"]), int(as_known.at[i, "hour"])), requirement["clause"],
                requirement["source"], detail,
                hours=(set(judged), {h for h, holds in judged.items() if not holds}))


def _q_limits(p, q_limit, profile, p_ref):
    """``(lo, hi)`` in Mvar of the operator's reactive limits at ``p`` MW, the tightest of those the profile sets;
    None where no limit is known: outside the curve's P range, or a per-unit limit without ``p_ref``."""
    lo, hi = -q_limit, q_limit
    curve, sides = profile.get("q_capability_pq"), [k for k in PF_SIDES if k in profile]
    if p_ref is None:
        return None if curve or sides else (lo, hi)
    if curve:
        band = q_band_at(curve, p / p_ref)
        if band is None:
            return None
        lo, hi = max(lo, band[0] * p_ref), min(hi, band[1] * p_ref)
    if abs(p) >= PF_MIN_P_SHARE * p_ref:
        q_at = {k: _pf_mvar(p, profile[k]) for k in sides}
        lo, hi = max(lo, -q_at.get("pf_min_leading", math.inf)), min(hi, q_at.get("pf_min_lagging", math.inf))
    return lo, hi


def _pf_mvar(p, lim):
    """The reactive exchange in Mvar that the power factor limit ``lim`` allows at ``p`` MW."""
    return abs(p) * math.tan(math.acos(float(lim["value"])))


def _intact_hours(pcc):
    """``(row, p, q)`` of every solved hour with everything in service."""
    for r in pcc[(pcc["case"].astype(str) == "intact") & pcc["converged"].astype(bool)].itertuples(index=False):
        p, q = float(r.p_mw), float(r.q_mvar)
        if math.isfinite(p) and math.isfinite(q):
            yield r, p, q


def hours_outside_curve(pcc, requirement, profile) -> int:
    """The solved hours whose P lies outside the P range of the operator's curve: ``band_distance`` leaves them out."""
    curve, p_ref = profile.get("q_capability_pq"), requirement.get("p_ref_mw")
    if not curve or p_ref is None:
        return 0
    return sum(q_band_at(curve, p / p_ref) is None for _, p, _ in _intact_hours(pcc))


def band_distance(pcc, requirement, profile) -> list[dict]:
    """
    How far the PCC stays from the operator's reactive limits with everything
    in service: the smallest distance in Mvar over the hours of ``pcc``, each
    hour against its own limit. One entry per direction, ``import`` (the grid
    supplies reactive power) and ``export``: ``{direction, mvar, period, hour,
    band_mvar}``. Below 0 the PCC is outside by that much; ``band_mvar`` is
    that hour's limit. An hour without a solution has no distance and is left
    out here: it is named with the hours judged and blocks a pass. So is an
    hour without a known limit (``hours_outside_curve`` counts them).
    """
    limit, p_ref = float(requirement["q_limit_mvar"]), requirement.get("p_ref_mw")
    best = {}
    for r, p, q in _intact_hours(pcc):
        limits = _q_limits(p, limit, profile, p_ref)
        if limits is None:
            continue
        lo, hi = limits
        for direction, left, edge in (("import", hi - q, hi), ("export", q - lo, -lo)):
            if direction not in best or left < best[direction]["mvar"]:
                best[direction] = {"direction": direction, "mvar": left, "period": int(r.period), "hour": int(r.hour),
                                   "band_mvar": edge}
    return list(best.values())


#: The need of a limit that could not be judged, against ``reactive`` for one not met. The app's pages know it by
#: this name (``financeModel.ts``).
REACTIVE_NOT_JUDGED = "reactive limit, not judged"


def open_reactive_limits(reactive, pcc, requirement, profile) -> dict[str, tuple[str, str]]:
    """
    The operator's P-dependent reactive limits that the exchange with the
    purchase does not keep, or that cannot be judged: ``{limit: (need, reason)}``,
    ``limit`` one of ``curve`` (the Q band), ``curve_range`` (P outside its
    range) and ``power_factor``. The study sizes and dispatches to the constant
    limit, so no other candidate of the library would answer these. Judged on
    ``q_final``, as the "with measures" status of the two rows. A profile
    without such a limit gives nothing; an hour without a solution is named by
    the load flow need.
    """
    curve, sides = profile.get("q_capability_pq"), [k for k in PF_SIDES if k in profile]
    p_ref, q_limit = requirement.get("p_ref_mw"), float(requirement["q_limit_mvar"])
    hours = _pcc_hours(reactive, pcc, p_ref)
    out = {}

    def reason(limit_text, period, hour, allowed, q):
        does = "draws" if q > 0 else "supplies"
        return "reactive", (
            f"in {period}, hour {hour}, {limit_text} allows {abs(allowed):.3f} Mvar when the site {does} reactive "
            f"power, but it {does} {abs(q):.3f} Mvar. The study can't size equipment for this limit yet; it uses the "
            f"constant limit of {q_limit:.2f} Mvar.")

    if curve:
        why = _why_unknown(curve, hours, p_ref)
        if why:
            out["curve"] = (REACTIVE_NOT_JUDGED,
                            f"the operator's curve of reactive power against active power cannot be judged: {why}")
        else:
            solved = [h for h in hours if math.isfinite(h.q_final)]
            _, worst, *_ = _q_band_status(curve, solved, p_ref, "q_final")
            if worst is not None and worst[0] > Q_TOL:
                _, period, hour, _, q, _, _, limit = worst
                out["curve"] = reason("the operator's curve", period, hour, limit, q)
            beyond = [h for h in solved if q_band_at(curve, h.p / p_ref) is None]
            if beyond:
                h = beyond[0]
                out["curve_range"] = (REACTIVE_NOT_JUDGED,
                                      f"the operator's curve gives no limit at this power: {h.p:.2f} MW in {h.period}, "
                                      f"hour {h.hour}; it covers {curve['points'][0][0] * p_ref:.2f} to "
                                      f"{curve['points'][-1][0] * p_ref:.2f} MW ({_count(len(beyond), 'hour')} outside)")
    if sides:
        why = _why_unknown(profile[sides[0]], hours, p_ref)
        if why:
            out["power_factor"] = REACTIVE_NOT_JUDGED, f"the operator's power factor limit cannot be judged: {why}"
        else:
            kept = [h for h in hours if math.isfinite(h.q_final) and abs(h.p) >= PF_MIN_P_SHARE * p_ref]
            status, worst, _ = _pf_status(profile, kept, "q_final")
            if status == "fail":
                _, period, hour, p, q, _, limit, side = worst
                out["power_factor"] = reason(f"the power factor limit of {limit:g}", period, hour,
                                             _pf_mvar(p, profile[side]), q)
    return out


def campus_compliance(bus, trafo, reactive, sizing, compensation, short_circuit, requirement, profile,
                      pcc_bus, bus_kv, held=frozenset(), pcc=None, hours=None, rating="", supply=None,
                      switch_faults=None, trial=False) -> pd.DataFrame:
    """The rows of the module docstring. ``hours`` are the hours the study had to judge: a check that judged fewer never
    passes. ``attrs["failing"]`` of the result is ``{check: its failing hours}``, and ``attrs["worst"]`` the same with
    the worst hours of the checks that weigh Q against P, which are at no end of either.

    ``supply`` (:class:`Supply`) is given for a campus with switches, and only then are there rows on its switches,
    or for one with a branch that a studied period does not have.
    ``switch_faults`` are the ``switches`` of ``campus_sc.position_fault_levels``
    with their ``period``; ``short_circuit`` then holds its ``buses``.
    A sizing table of such a campus without ``supply`` is refused: nothing would
    say which hours have no result. ``trial``: a step of a search, which goes
    on with rows that are not judged when no hour has a solution; else such a
    study is refused (``require_solved``)."""
    if supply is None and SIZING_REASON in sizing:
        raise ContractError("campus_compliance: this campus has switches, so it needs supply; one with build years too")
    cut = {c[:3] for c in supply.cut()} if supply else ()
    if pcc is not None and "converged" in pcc and not trial:
        require_solved(pcc, cut)
    unsolved = unsolved_cases(reactive, pcc, cut)
    rows = []
    comp = compensation.set_index("direction")
    measures = bool((compensation["recommended_mvar"] > 0).any() or len(_to_resize(sizing)))

    rows.append(_reactive_row(reactive, comp, requirement, unsolved, rating))

    # voltages
    if not len(bus):
        bus = pd.DataFrame(columns=["period", "hour", "case", "bus", "vm_pu"])
    for check, sel, design in (("pcc_voltage", bus["bus"] == pcc_bus, False),
                               ("campus_voltage", ~bus["bus"].isin({pcc_bus} | (supply.at_pcc if supply else frozenset())), True)):
        own = profile.get("campus_voltage") if design else None
        if not len(bus):                            # no case has a result, which is not "no such bus"
            rows.append(_unknown(check, "pu", "", "assumed", NO_RESULT))
            continue
        v = _voltage(bus[sel], profile, bus_kv, own)
        if v is None:
            rows.append(_row(check, "pass", "pass", math.nan, math.nan, "pu", None, "", "assumed",
                             "no bus of this kind"))
            continue
        status, value, limit, where, band, b, case, found = v
        after = "not_rechecked" if measures else status
        # The code band applied inside the campus is a design choice, so
        # assumed; but a band nobody has confirmed stays extracted, so an
        # unconfirmed number is never laundered into an engineering choice.
        source = band["source"] if own or not design or band["source"] == "extracted" else "assumed"
        what = ("code band at the connection point" if not design else
                "the profile's campus design band" if own else
                "design limit inside the campus, the code band applied as one")
        detail = (f"worst at {b} ({case}); {what}"
                  f"; band {band['v_min']:g}-{band['v_max']:g} pu")
        rows.append(_row(check, status, after, value, limit, "pu", where, band["clause"], source, detail, str(case),
                         band, found))

    # transformers: none on a campus that runs at the grid's voltage
    tie_open = bool(requirement.get("tie_open"))
    if tie_open:
        for r in rows:
            if r["check"] == "pcc_voltage" and not r["clause"].endswith(OPEN_TIE_CLAUSE):
                r["clause"] += OPEN_TIE_CLAUSE
    loaded = trafo[trafo["loading_pct"].notna()] if len(trafo) else trafo
    if len(loaded):
        rows.append(_transformer_row(loaded, sizing, held, unsolved))
        # without supply the load flow writes 0 MVA beside the missing loading (campus_flow); else it is a hole
        blank = trafo[trafo["loading_pct"].isna() & (trafo["s_mva"] != 0.0)]
        if len(blank):
            _hold_back(rows[-1], f"Not judged: no loading figure for {', '.join(sorted(set(blank['trafo'])))} in "
                                 "some hours or cases, although supplied.")
    elif len(sizing) or held:
        rows.append(_unknown("transformer_loading", "%", "equipment rating (not a grid-code clause)", "assumed",
                             "Not judged: no transformer has a calculated loading." if len(trafo) else NO_RESULT))
    else:
        kvs = [bus_kv[pcc_bus]] + sorted({v for b, v in bus_kv.items() if b != pcc_bus}, reverse=True)
        note = NO_TRANSFORMER.format(kv="/".join(f"{v:g}" for v in kvs) if len(kvs) > 1 else f"{kvs[0]:g}")
        at = next((r for r in rows if r["check"] == "campus_voltage"), None) or \
            next(r for r in rows if r["check"] == "pcc_voltage")
        at["detail"] = f"{at['detail']}; {note}"

    # switchgear
    rated = short_circuit[short_circuit["rated_ka"].notna()]
    unrated = short_circuit[short_circuit["rated_ka"].isna()]
    # a rated bus without a verdict: between the two ends of the motors, its current is not known, no supply in any
    # position, or positions that are not calculated (campus_sc.judge_range, position_fault_levels)
    open_ = rated[rated["adequate"].isna()]
    failing = [f"{r.bus}: {_placed(r)}" for r in rated.drop(open_.index).itertuples(index=False) if not _true(r.adequate)]
    if failing:
        status = "fail"
    elif len(open_):
        unknown = open_[~open_["detail"].astype(str).str.startswith(NOT_DECIDED)]
        status = "unknown" if len(unknown) else "not_decided"
        open_ = unknown if len(unknown) else open_
    elif len(unrated):
        status = "not_rated"
    else:
        status = "pass"
    k = short_circuit.index[0] if short_circuit["ikss_max_ka"].isna().all() else short_circuit["ikss_max_ka"].idxmax()
    motors = short_circuit.at[k, "motor_note"] if "motor_note" in short_circuit else ""
    motors = motors if isinstance(motors, str) else ""       # read back empty
    detail = "; ".join(failing) or "; ".join(f"{r.bus}: {_placed(r)}" for r in open_.itertuples(index=False)) or (
        f"No rating for bus{'es' if unrated['bus'].nunique() > 1 else ''} {quoted(sorted(set(unrated['bus'])))}" if len(unrated)
        else f"every rated bus within its rating (worst bus {short_circuit.at[k, 'bus']}: "
             f"{float(short_circuit.at[k, 'rated_ka']):g} kA, source: "
             f"{short_circuit.at[k, 'rating_source'] if 'rating_source' in short_circuit else 'not recorded'}"
             f"{_position(SimpleNamespace(**short_circuit.loc[k].to_dict()), 'ikss_max_')})"
             + (f". {motors}" if motors else ""))
    # not when the positions are too many to list: that count does not read the interlocks
    if not failing and "positions_total" in open_ and (
            open_["positions"] < pd.to_numeric(open_["positions_total"])).any():
        detail += f". {ENTER_INTERLOCKS}"
    rows.append(_row("switchgear", status, status, float(short_circuit.at[k, "ikss_max_ka"]),
                     float(short_circuit.at[k, "rated_ka"]), "kA", (int(short_circuit.at[k, "period"]), None),
                     "equipment rating (IEC 62271-1 peak ratio, assumed)", "assumed", detail))

    # P-dependent Q band and power factor at the PCC
    p_ref = requirement.get("p_ref_mw")
    at_pcc = _pcc_hours(reactive, pcc, p_ref)
    rows.append(_q_band_row(profile, at_pcc, p_ref))
    rows.append(_pf_row(profile, at_pcc, p_ref))
    if tie_open:
        for r in rows[-2:]:
            if r["clause"]:
                r["clause"] += OPEN_TIE_CLAUSE
    if supply is not None and supply.switches:
        rows.append(_switch_row(supply, measures))
        if switch_faults is not None:
            rows.append(_switch_fault_row(switch_faults))
        if supply.over:
            rows.append(_unknown("switch_over", "%", EQUIPMENT_CLAUSE, "assumed",
                                 "Not judged: loading and voltage after switching over. If transformer "
                                 f"{' or '.join(f'“{x}”' for x in supply.over)} is out, a switch may be able to put its "
                                 "load on another one. The app does not calculate a load flow for that yet."))
    rows = [count_hours(withdraw_unsolved(r, unsolved), unsolved, hours, {c[:2] for c in cut}) for r in rows]
    if supply is not None:
        _not_supplied(rows, supply, trafo)
    more = ["no_result"] if any("no_result" in r for r in rows) else []
    out = no_pass_without_limit(pd.DataFrame(rows, columns=[*COLUMNS, *more]))
    out.attrs["failing"] = {r["check"]: sorted(r["_hours"][1]) for r in rows if r["_hours"]}
    out.attrs["worst"] = {r["check"]: r["_worst"] for r in rows if "_worst" in r}
    return out


def count_hours(row, unsolved, hours=None, cut=frozenset()) -> dict:
    """``row`` with the hours of which a case it reads has no solution counted, and its ``pass`` withdrawn when neither
    a reading nor such a case accounts for each of the ``hours`` of the study. The power factor's row leaves hours out
    by its own rule and says how many, so the reactive row, which reads the same hours, stands for it.
    ``cut``: the hours with units without supply, which ``_not_supplied`` says."""
    if row["_hours"] is None:
        return row
    lost = {(p, h) for p, h, _ in unsolved.of(row["check"])[0]}
    row["hours_unsolved"] = len(lost)
    missing = set() if hours is None or row["check"] == "pcc_power_factor" else set(hours) - row["_hours"][0] - lost - cut
    if missing:
        for col in ("status_as_is", "status_with_measures"):
            if row[col] == "pass":
                row[col] = "unknown"
        said = f"{row['detail'].rstrip('.')}. " if row["detail"] else ""
        row["detail"] = f"{said}Not judged in {_count(len(missing), 'hour')} of {len(hours)}."
    return row


#: What a row reads when it would pass without a limit to pass against.
NO_LIMIT_NOT_CHECKED = "not checked: this row carries no limit to pass against"


def no_pass_without_limit(frame: pd.DataFrame, limit="limit", lo="limit_min", hi="limit_max",
                          status="status_as_is", detail="detail") -> pd.DataFrame:
    """A row with no limit (no ``limit`` and no ``lo``/``hi`` band) never reads
    ``pass``: it reads ``unknown`` and its detail says what is missing. The
    column names pick the side (as is, or with measures)."""
    bad = (frame[status] == "pass") & frame[limit].isna() & ~(frame[lo].notna() & frame[hi].notna())
    if bad.any():
        frame = frame.copy()
        frame[detail] = frame[detail].astype(object)
        frame.loc[bad, detail] = frame.loc[bad, detail].map(
            lambda d: f"{NO_LIMIT_NOT_CHECKED}; {d}" if d else NO_LIMIT_NOT_CHECKED)
        frame.loc[bad, status] = "unknown"
    return frame
