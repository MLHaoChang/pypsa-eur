"""
Energy Hub study review for the assistant (plan 2026-09-26 P22).

Reads the stored ReferenceDesignReport (export shape) plus the study record
and returns FINDINGS: each has a severity, the evidence it read (numbers
quoted from the report, never re-computed or invented), a plain-language
recommendation and — where the change is concrete — an ``action``: an
existing chat tool and its exact arguments. The assistant presents findings
and OFFERS actions; it applies one only when the user asks, through the
normal confirmation card of that (write / execution) tool. Nothing here
changes any state.

Rules are deliberately conservative: a finding needs evidence in the report,
and an action is emitted only when its arguments are fully determined (a
tag whose value only the user knows gets a recommendation, not a guess).
"""
from __future__ import annotations

import copy
import logging
import math
from typing import Any

from models.energy_hub import MAX_EH_BUDGET_SOLVES
from services.adequacy.enough_draws import MAX_LOOP_DRAWS
from services.adequacy.grid_connection import stored_notes
from services.adequacy.lole_verdict import STAGES_UNREADABLE, STUDY_UNREADABLE, read_stages, readable_report
from services.request_text import sendable
from services.solver.real_starts import left_open, too_close

log = logging.getLogger(__name__)

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
#: E4-32: for a study from before it, whose number of draws was the user's to raise.
_DRAWS_ON = "run the study again: it now draws outages until the goal is decided"


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None



def _stored_text(v, most: int) -> str:
    """A text of a stored study, at most ``most`` characters; "" when it is none or cannot be written as UTF-8."""
    if not isinstance(v, str):
        return ""
    v = " ".join(v[: 4 * most].split())
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return v if len(v) <= most else v[: most - 1] + "…"


def _goal(cert: dict) -> dict:
    """What a stored study says of its judgement against the goal, only what can be read."""
    held = cert.get("goal") if isinstance(cert.get("goal"), dict) else {}
    ends = held.get("range_h")
    return {
        "verdict": _stored_text(held.get("verdict"), 40) or None,
        "range_h": [_num(x) for x in ends] if isinstance(ends, (list, tuple)) and len(ends) == 2 else None,
        "settle_draws": _num(held.get("settle_draws")),
        "settle_reason": _stored_text(held.get("settle_reason"), 200) or None,
        "limit_draws": _num(held.get("limit_draws")),
    }


def _section(sections: dict, name: str) -> dict:
    """A section of a stored study; ``{}`` when it is none."""
    section = sections.get(name)
    return section if isinstance(section, dict) else {}


def _payload(sections: dict, name: str) -> dict:
    payload = _section(sections, name).get("payload")
    return payload if isinstance(payload, dict) else {}


#: The most products left short that are read from a stored study.
_MAX_UNMET = 100


def _unmet_products(stored) -> tuple[list[dict], bool]:
    """The study's ``unmet_products`` as far as they can be read, and whether a part cannot. ``share`` is None
    when how much ran short is not known, never 0."""
    if not isinstance(stored, list):
        return [], bool(stored)
    out = []
    for u in stored[:_MAX_UNMET]:
        u = u if isinstance(u, dict) else {}
        product, bus = _stored_text(u.get("product"), 80), _stored_text(u.get("bus"), 200)
        if not product or not bus:
            continue
        loads = u.get("loads")
        loads = [_stored_text(x, 80) for x in loads[:200]] if isinstance(loads, list) else []
        unmet, share = _num(u.get("unmet")), _num(u.get("share"))
        if unmet is None or share is None or share < 0:
            unmet = share = None
        out.append({"product": product, "bus": bus, "name": _stored_text(u.get("name"), 200) or product,
                    "loads": _stored_text(", ".join(x for x in loads if x), 2000), "unmet": unmet,
                    "demand": _num(u.get("demand")), "share": share, "unit": _stored_text(u.get("unit"), 20)})
    return out, len(out) < len(stored)


def _rare_held(cert: dict) -> dict | None:
    """The certification's ``rare_outages_held`` as far as it can be read; None without its sentence. A study can
    come from an imported project."""
    held = cert.get("rare_outages_held")
    text = _stored_text(held.get("text"), 2000) if isinstance(held, dict) else ""
    if not text:
        return None
    names = held.get("names")
    names = [_stored_text(x, 80) for x in names[:200]] if isinstance(names, list) else []
    need = _num(held.get("draws_needed"))
    return {"text": text, "names": [x for x in names if x], **({"apart": True} if held.get("apart") is True else {}),
            "draws_needed": int(need) if need is not None and need >= 1 else None}


def _assumed(cert: dict) -> dict | None:
    """The certification's sentences on assumed failure data (``range_text``), as far as they can be read."""
    said = cert.get("assumed_ranges")
    if not isinstance(said, dict):
        return None
    notes = said.get("notes")

    def hours(case: str) -> float | None:
        return _num(said[case].get("lole_h_per_year")) if isinstance(said.get(case), dict) else None

    return {"good_h_per_year": hours("good_case"),
            "bad_h_per_year": None if said.get("cause") == "no_bad_end" else hours("bad_case"),
            **({"average_h_per_year": average, "failure_data": bool(said.get("units"))}
               if (average := hours("average_case")) is not None else {}),
            "text": _stored_text(said.get("text"), 2000) or None, "figure": _stored_text(said.get("figure"), 200),
            **({"period": hours_period, "good_period": good_period}
               if (hours_period := _stored_text(said.get("period"), 40))
               and (good_period := _stored_text(said.get("good_period"), 40)) else {}),
            "notes": [x for v in (notes[:10] if isinstance(notes, list) else []) if (x := _stored_text(v, 1000))]}


def _no_data(cert: dict) -> str:
    """The certification's sentence on units without failure data; "" without one."""
    said = cert.get("no_failure_data")
    return _stored_text(said.get("text"), 2000) if isinstance(said, dict) else ""


def _not_counted(cert: dict) -> list[str]:
    """The certification's sentences on what its hours leave out (``range_text.not_counted``)."""
    said = cert.get("not_counted")
    return [x for v in (said[:10] if isinstance(said, list) else []) if (x := _stored_text(v, 1000))]


def _one_unit(cert: dict) -> str:
    """What the verdict says of plants whose unit size nobody entered; "" without one."""
    said = cert.get("one_unit")
    return _stored_text(said.get("text"), 500) if isinstance(said, dict) else ""


def _rare_lines(cert: dict) -> list[dict]:
    """The certification's ``rare_outages`` as far as they can be read: the names, and the numbers that are finite."""
    out = []
    rows = cert.get("rare_outages")
    for r in rows[:200] if isinstance(rows, list) else []:
        name = _stored_text(r.get("name"), 80) if isinstance(r, dict) else ""
        if name:
            out.append({"name": name, "kind": _stored_text(r.get("kind"), 80), **{
                k: _num(r.get(k)) for k in ("expected_draws", "draws_needed", "upper_h_per_year", "upper_h")}})
    return out


def _share_of_all_ranked(c: float, class_b: list, class_a) -> float | None:
    """``c`` over the criticality of every ranked row: the class-B rows plus
    the class-A rows (``fmea_top.class_a.rows`` when its status is ``ok``).
    None when the class-A ranking is absent, a row is not finite, or the
    total is not positive — never a guess."""
    if not isinstance(class_a, dict) or class_a.get("status") != "ok":
        return None
    vals = [_num(r.get("criticality_eur_per_year"))
            for r in list(class_b) + list(class_a.get("rows") or [])]
    if any(v is None for v in vals):
        return None
    total = sum(vals)
    return c / total if total > 0 else None


def _critical_feeder(sections: dict, name) -> dict | None:
    """The certification's critical-feeder row for Link ``name`` when its
    outages were composed into the LOLE (``model == "composed"``), sampled
    in it (``"sampled"``, DC COH 28) or bound it
    from above (``upper_bound``, GK A F6')."""
    scope = (((sections.get("certification") or {}).get("payload") or {})
             .get("fleet_scope") or {})
    for f in scope.get("critical_feeders") or []:
        if f.get("name") == name and (f.get("model") in ("composed",
                                                         "sampled")
                                      or f.get("upper_bound")):
            return f
    return None

def _fmt(v, unit: str = "", digits: int = 2) -> str:
    f = _num(v)
    if f is None:
        return "n/a"
    s = f"{f:,.{digits}f}".rstrip("0").rstrip(".") if digits else f"{f:,.0f}"
    return f"{s}{(' ' + unit) if unit else ''}"


def _reserves_beside(plan: dict, table: dict) -> str:
    """The table's sentence on the reserves for running without the grid, behind a plan that is picked for its cost and
    doesn't keep them."""
    from services.solver.held_reserves import HELD

    note = table.get("reserves_note")
    return f" {note}" if note and plan.get("island_reserves") != HELD else ""


class _Rerun:
    """Builds ``run_eh_study`` arguments from the previous request."""

    def __init__(self, record: dict | None, report: dict) -> None:
        rec = record or {}
        self.base: dict[str, Any] = {
            "archetype": rec.get("archetype") or report.get("archetype"),
        }
        if rec.get("stages"):
            self.base["stages"] = list(rec["stages"])
        if rec.get("budget_solves"):
            self.base["budget_solves"] = int(rec["budget_solves"])
        if rec.get("pack_overrides"):
            self.base["pack_overrides"] = copy.deepcopy(rec["pack_overrides"])
        if rec.get("dtc_attribution"):
            self.base["dtc_attribution"] = rec["dtc_attribution"]
        for key in ("mc", "dsr_buses", "dtc_config"):
            if rec.get(key):
                self.base[key] = copy.deepcopy(rec[key])

    def with_(self, *, pack: dict | None = None, levers: dict | None = None,
              add_stages: list[str] | None = None, **top) -> dict:
        args = copy.deepcopy(self.base)
        if pack or levers:
            po = args.setdefault("pack_overrides", {})
            po.update(pack or {})
            if levers:
                po.setdefault("levers", {}).update(levers)
        if add_stages:
            from models.energy_hub import EH_PIPELINE_STAGES
            wanted = (set(args.get("stages") or
                          ("apply_pack", "ens_solve", "mc_certify", "assemble"))
                      | set(add_stages))
            args["stages"] = [s for s in EH_PIPELINE_STAGES if s in wanted]
        if "mc" in top:
            top = {**top, "mc": {**(args.get("mc") or {}), **top["mc"]}}
        args.update(top)
        return args


def _draws(n) -> str:
    """``1 draw`` / ``N draws``: the Guided card words them as runs."""
    return f"{n} draw" if n == 1 else f"{n} draws"


def _action(tool: str, args: dict, effect: str) -> dict:
    return {"tool": tool, "args": args, "effect": effect}


def review_report(report: dict, record: dict | None = None,
                  template: dict | None = None) -> dict[str, Any]:
    """Findings + next steps for one stored EH report (see module doc). A report that can't be read has one finding,
    which says so: never none, which would read as a study without a problem."""
    if readable_report(report):
        try:
            return sendable(_review(report, record, template))
        except (ArithmeticError, AttributeError, LookupError, RecursionError, TypeError, ValueError):
            log.warning("a stored reliability study could not be reviewed", exc_info=True)
    out = _review({}, None, None)
    out["findings"] = [{"id": "study_unreadable", "severity": "high", "title": "The stored study cannot be read",
                        "evidence": {}, "recommendation": STUDY_UNREADABLE, "actions": []}]
    out["next_steps"] = [out["findings"][0]["title"]]
    return out


def _review(report: dict, record: dict | None, template: dict | None) -> dict[str, Any]:
    from services.adequacy import critical_load_gate

    sections = report.get("sections") or {}
    completeness = report.get("completeness") or {}
    pipeline = report.get("pipeline") or {}
    rerun = _Rerun(record, report)
    findings: list[dict] = []

    def add(fid: str, severity: str, title: str, evidence: dict,
            recommendation: str, actions: list[dict] | None = None) -> None:
        findings.append({"id": fid, "severity": severity, "title": title,
                         "evidence": evidence,
                         "recommendation": recommendation,
                         "actions": actions or []})

    pack_ens = _num(report.get("ens_cap_permyriad"))
    budget = int(pipeline.get("budget_solves") or 0)
    consumed = int(pipeline.get("solves_consumed") or 0)

    # ── certification ──────────────────────────────────────────────────
    cert = (sections.get("certification") or {}).get("payload") or {}
    verdict = cert.get("verdict")
    rare_held = _rare_held(cert)
    assumed, no_data = _assumed(cert), _no_data(cert)
    one_unit = _one_unit(cert)
    data_holds = bool(no_data) and verdict == "inconclusive" and cert["no_failure_data"].get("holds") is True
    lole = _num(report.get("mc_lole_h") if report.get("mc_lole_h") is not None
                else cert.get("lole_h_per_year"))
    target = _num(cert.get("target_lole_h"))
    ci = cert.get("lole_ci")
    load_note = critical_load_gate.stored_note(cert)
    # E4-11: a staged plan is judged on its worst stage, and so are the words
    # below; the average over all years stays in ``mc_lole_h_per_year``.
    read = read_stages(cert)
    stages, worst = read or ([], None)
    if read is None:
        verdict = lole = assumed = None
        no_data, data_holds = "", False
        add("certification_unreadable", "high", STAGES_UNREADABLE, {},
            "The stored result is damaged, so no verdict is given.",
            [_action("run_eh_study", rerun.with_(), "run the reliability study again")])
    average = lole
    if worst is not None:
        lole = _num(worst.get("lole_h_per_year"))
    where = f" in the {worst['period']} period" if worst else ""
    ev = {"verdict": verdict, "lole_h_per_year": lole, "target_lole_h": target,
          "lole_ci_per_horizon": ci, "horizon_years": cert.get("horizon_years"),
          "draws": cert.get("draws"),
          "converged": cert.get("converged")}
    if worst is not None:
        ev["stages"] = stages
    if data_holds:
        add("certification_inconclusive", "medium", "Reliability goal not decided: some supply has no failure data", ev, no_data)
    elif verdict == "inconclusive" and assumed and assumed["text"]:
        # The verdict turns on failure data nobody published: more runs do not settle it, entered data does.
        add("certification_inconclusive", "medium",
            "Reliability goal not decided: it depends on assumed failure data",
            {**ev, "assumed_data": assumed},
            " ".join([assumed["text"], f"Shortfall: {assumed['figure']}.", *assumed["notes"]]))
    elif verdict == "fail":
        achieved0 = _num(report.get("achieved_ens_permyriad"))
        energy_limited = (achieved0 is not None and pack_ens
                          and achieved0 >= 0.5 * pack_ens)
        ev["achieved_ens_permyriad"] = achieved0
        if energy_limited:
            tighter = max(round((pack_ens or 10.0) / 4.0, 4), 0.01)
            add("certification_fail", "high",
                f"Reliability goal not reached: LOLE {_fmt(lole, 'h/yr')}{where} exceeds the "
                f"{_fmt(target, 'h/yr')} target",
                ev,
                "The plan sits near its ENS limit, so it sheds energy by design "
                "and the sampled LOLE follows. Tighten the ENS target so the "
                "expansion buys more capacity, then run the study again.",
                [_action("run_eh_study",
                         rerun.with_(pack={"ens_cap_permyriad": tighter}),
                         f"re-plan at ENS {tighter:g} ‱ (was "
                         f"{_fmt(pack_ens, '‱')}), then run the study again")])
        else:
            # P19–P22 gate: the plan already serves (nearly) all demand, so a
            # tighter ENS target changes nothing — the LOLE is OUTAGE-driven
            # (unit / import unavailability the deterministic solve never
            # sees). Only the user can choose which firm capacity to add.
            add("certification_fail", "high",
                f"Reliability goal not reached: LOLE {_fmt(lole, 'h/yr')}{where} exceeds the "
                f"{_fmt(target, 'h/yr')} target — outage-driven",
                ev,
                "The deterministic plan already serves the demand "
                f"(achieved ENS {_fmt(achieved0, '‱')}), so tightening the "
                "ENS target would not change it: the LOLE comes from outages "
                "(generator and import unavailability) the plan does not "
                "anticipate. Add firm local capacity — e.g. an N+1 unit, a "
                "higher p_nom_min on an expansion candidate, storage sized "
                "for the outage duration — or reduce the dominant outage "
                "rate. Sizing islanded operation (dtc_planning) shows how "
                "much local capacity keeps the critical demand on.",
                [_action("run_eh_study",
                         rerun.with_(add_stages=["dtc_stress", "dtc_planning"]),
                         "size the local capacity that islanded operation "
                         "needs (dtc_stress + dtc_planning)")])
    elif verdict == "inconclusive" and load_note:
        # E6-04: the critical load the study read is too small; no draw or
        # outage figure can turn it into a pass.
        add("certification_inconclusive", "medium",
            f"Certification not decided. {load_note}",
            {**ev, "critical_load_note": load_note},
            "Not a failure: with this critical load the study can show a miss, "
            "not a pass. Let the critical bus carry the IT load in the Data "
            "centre card and run the study again; more simulation draws do not "
            "settle it.")
    elif verdict == "inconclusive" and isinstance(cert.get("feeder_bound"), dict):
        # GK A F6': the interval may sit under the goal; what withholds the
        # pass is a must-stay-on bus behind one feeder whose own units the
        # certification does not simulate. More draws cannot clear it.
        fb = cert["feeder_bound"]
        pk = list(fb.get("pockets") or [])
        feeders = [f for p in pk for f in (p.get("feeders") or [])]
        feeders += list(fb.get("chained") or [])
        # Issue 21: the Guided verdict's measure (``headline.ts``
        # ``feederHeld``): the expected shortfall against the goal first,
        # then each pocket's hours of it the study did not resolve. A pocket
        # with no recorded bound gets no number, never 0.
        if worst is None:
            lole = average = _num(cert.get("mc_lole_h"))
        goal = _num(fb.get("target_h_per_year"))
        if goal is None:
            goal = _num(cert.get("target_lole_h"))
        # UX (51): the verdict sentence first (word for word the Guided
        # clause after its colon), then one sentence per pocket; no "; ".
        lead = "Reliability goal not decided."
        if lole is not None and goal is not None:
            shown = round(lole, 1)
            lead = ("Reliability goal not decided: "
                    + ("no shortfall expected" if lole < 0.05 else
                       f"about {lole:.1f} h/yr of shortfall expected")
                    + f", {'under' if shown <= goal else 'over'} the "
                    f"{goal:g} h/yr goal{where}.")

        def _unresolved(p: dict) -> str:
            pb = _num(p.get("bound_h_per_year"))
            buses = (", ".join(map(str, p.get("buses") or []))
                     or "A must-stay-on bus")
            fs = [str(f) for f in p.get("feeders") or []]
            out = (f"{', '.join(fs)} {'is' if len(fs) == 1 else 'are'}"
                   if fs else "its feeder is")
            return (f"{buses} could add up to {_fmt(pb, 'h/yr', 1)} while "
                    f"{out} out."
                    if pb is not None else
                    f"{buses} could add more hours while {out} out. The "
                    "study did not record a bound.")

        # UX (51): the "not resolved" sentence once, after the last pocket.
        resolved = ([_unresolved(p) for p in pk]
                    + (["The study did not resolve these hours."]
                       if any(_num(p.get("bound_h_per_year")) is not None
                              for p in pk) else []))
        title = " ".join([lead] + (resolved if pk else
                                   [f"{', '.join(feeders)} cannot be bounded."]))
        # GK R2: a feeder without outage data is taken as always out; its
        # data is then the first thing that settles the verdict.
        unread = sorted({str(f) for p in pk for f in (p.get("no_data") or [])})
        why = ("Not a failure: this upper bound takes the outage rate of "
               f"{', '.join(unread)}, which is not known, as certain. Outage "
               f"data for {', '.join(unread)}, a"
               if unread else
               "Not a failure: this upper bound leaves out the bus's own "
               "units, which the reliability check does not simulate behind its "
               "feeder. A")
        if fb.get("unbounded") and not pk:  # E4-06: nothing of the above applies
            add("certification_inconclusive", "medium", title,
                {**ev, "feeder_bound": fb},
                "Not a failure: " + ". ".join(map(str, fb["unbounded"])) + ".")
        else:
            add("certification_inconclusive", "medium", title,
                {**ev, "feeder_bound": fb},
                why + " second feeder, a lower outage rate on the feeder or "
                "simulating the bus as its own area settles it; more simulation "
                "draws do not."
                + "".join(f" {x}." for x in fb.get("unbounded") or []))
    elif verdict == "inconclusive" and rare_held:
        # An outage the runs hardly hold: only enough runs, or none within
        # the cap, settle it; doubling them blindly does not.
        from services.adequacy.rare_outages import outages_of

        acts = []
        if cert.get("stopped"):
            acts = [_action("run_eh_study", rerun.with_(),
                            "run the study again and let it finish")]
        elif "limit_draws" not in cert:
            acts = [_action("run_eh_study", rerun.with_(), _DRAWS_ON)]
        add("certification_inconclusive", "medium",
            "Reliability goal not decided: some supply can't reach every load"
            if rare_held.get("apart") else
            "Reliability goal not decided: the draws hold too few outages"
            + (f" {outages_of(rare_held['names'])}" if rare_held["names"] else ""),
            {**ev, "rare_outages": _rare_lines(cert)},
            "Not a failure. " + rare_held["text"], acts)
    elif verdict == "inconclusive" and (undecided := _stored_text(cert.get("undecided"), 2000)):
        # E4-32: the study draws on by itself, so no larger number of runs is
        # left to offer; a stopped one can be run to its end.
        # B5: what is not known about the connection stands in the batteries' notes.
        notes = stored_notes(cert.get("batteries")) if cert.get("undecided_by_battery") is True else []
        add("certification_inconclusive", "medium",
            "Reliability goal not decided", {**ev, "goal": _goal(cert)},
            " ".join(["Not a failure.", undecided, *notes]),
            [_action("run_eh_study", rerun.with_(),
                     "run the study again and let it finish")]
            if cert.get("stopped") else [])
    elif verdict == "inconclusive" and cert.get("below_floor") is True:
        # template-e2e 21: the target sits under what this many draws can
        # resolve; doubling cannot settle a floor many times the target. The
        # re-run offers the fewest draws that resolve it, or none past the cap.
        draws = int(cert.get("draws") or 500)
        need = cert.get("min_draws")
        years = _num(cert.get("horizon_years")) or 1.0
        floor = (_num(cert.get("resolution_floor_h")) or 0.0) / years
        if worst is not None:
            floor = _num(worst.get("resolution_floor_h_per_year")) or 0.0
        # E4-03: on steps other than 1 h a part of a step can count, so the
        # floor is one whole step without supply, not the least it can show.
        clock = cert.get("clock")
        steps = clock.get("step_hours") if isinstance(clock, dict) else None
        parts = isinstance(steps, list) and any(s != 1 for s in steps)
        acts = []
        if isinstance(need, int) and not isinstance(need, bool) \
                and need <= MAX_LOOP_DRAWS:
            acts.append(_action("run_eh_study", rerun.with_(), _DRAWS_ON))
            why = (f"Not a failure: with {_draws(draws)}, one full time step "
                   f"without supply is more than the goal. With at least {need} "
                   "draws it is not." if parts else
                   f"Not a failure: {_draws(draws)} cannot show a shortfall "
                   f"as small as the goal: at least {need} draws can.")
        else:
            why = ("Not a failure: no number of draws that the app can make resolves this "
                   "target, so more draws do not settle it; a larger target does.")
        add("certification_inconclusive", "medium",
            f"Reliability goal not decided: with "
            f"{_draws(cert.get('n_samples') or draws)}"
            + (", one full time step without supply already counts as "
               if parts else " the smallest shortfall it can show is ")
            + f"{_fmt(floor, 'h/yr')}, more than the "
            f"{_fmt(target, 'h/yr')} goal",
            {**ev, "resolution_floor_h": cert.get("resolution_floor_h"),
             "min_draws": need},
            why, acts)
    elif verdict == "inconclusive" and cert.get("undecided_by_battery") is True:
        # BATTERY-RELIEF-2 (B5): the connection's data settles it, not draws.
        notes = stored_notes(cert.get("batteries"))
        add("certification_inconclusive", "medium",
            "Reliability goal not decided: only one of the two results, with and "
            "without the batteries' help, reaches it",
            ev, f"Not a failure: {' '.join(notes)}" if notes else "Not a failure.")
    elif verdict == "inconclusive" and isinstance(cert.get("undecided_by_start"), str):
        # The repair time or a second run settles it, not draws.
        add("certification_inconclusive", "medium",
            f"Certification inconclusive: {cert['undecided_by_start']}",
            ev, "Not a failure.")
    elif verdict == "inconclusive":
        acts = [_action("run_eh_study", rerun.with_(), _DRAWS_ON)]
        add("certification_inconclusive", "medium",
            f"Reliability goal not decided: the LOLE interval straddles "
            f"{_fmt(target, 'h/yr')}{where}",
            ev,
            "Not a failure: the sample cannot yet tell pass from fail. More MC "
            "draws narrow the interval; a slightly tighter plan moves it clear.",
            acts)
    elif verdict == "pass":
        add("certification_pass", "info",
            f"Reliability goal reached: LOLE {_fmt(lole, 'h/yr')}{f'{where}, the highest,' if worst else ''} is below the "
            f"{_fmt(target, 'h/yr')} target with 95 % confidence", ev,
            "The plan meets the LOLE standard. Check the frontier for whether "
            "a looser (cheaper) ENS target would still pass.")
    elif lole is not None and target is None:
        add("certification_no_target", "info",
            f"LOLE {_fmt(lole, 'h/yr')}{where} reported. No reliability goal set.",
            ev,
            "Set a LOLE target to get a pass / fail verdict (3 h/yr is a "
            "common planning standard).",
            [_action("run_eh_study",
                     rerun.with_(pack={"target_lole_h": 3.0,
                                       "certification_metric": "mc_lole"}),
                     "check the plan against 3 h/yr")])

    if assumed and not (verdict == "inconclusive" and assumed["text"]):
        add("certification_assumed_data", "info", "The reliability result rests on assumed failure data",
            {"assumed_data": assumed}, " ".join([*([assumed["text"]] if assumed["text"] else []),
                                                f"Shortfall: {assumed['figure']}.", *assumed["notes"]]))
    if no_data and not data_holds:
        add("certification_no_failure_data", "low", "Some supply has no failure data", {},
            no_data)

    # ── ENS target ─────────────────────────────────────────────────────
    achieved = _num(report.get("achieved_ens_permyriad"))
    if achieved is not None and pack_ens is not None and achieved > pack_ens * 1.0001:
        add("ens_target_missed", "high",
            f"ENS target missed: {_fmt(achieved, '‱')} vs {_fmt(pack_ens, '‱')}",
            {"achieved_ens_permyriad": achieved, "ens_cap_permyriad": pack_ens},
            "The expansion could not reach the energy target with the "
            "candidate set: raise candidates' p_nom_max or add firm / storage "
            "candidates.")

    # Why a solved study has no cost (a `solve_basis` code); "" otherwise.
    cost_sec = _section(sections, "cost")
    cost_reason = (_stored_text(_payload(sections, "cost").get("reason"), 300)
                   if cost_sec.get("status") == "not_established" else "")

    # ── not-established sections ───────────────────────────────────────
    for sec, status in completeness.items():
        if status != "not_established" or sec == "certification":
            continue
        if cost_reason and sec in ("cost", "tea"):
            continue  # said once below, as the cost's own finding
        note = str(_section(sections, sec).get("note") or "")
        low = note.lower()
        acts: list[dict] = []
        rec = f"The {sec} section was requested but could not be established."
        if "budget" in low and budget:
            more = min(MAX_EH_BUDGET_SOLVES, max(budget * 2, consumed + 10))
            if more > budget:
                acts.append(_action("run_eh_study",
                                    rerun.with_(budget_solves=more),
                                    f"re-run with budget {more} (was {budget})"))
            rec = "The solve budget ran out before this stage could finish."
        elif "voll" in low:
            acts.append(_action("update_solver_config",
                                {"partial": {"voll": 5000.0}},
                                "set VOLL to 5000 €/MWh (frontier and fmea_top "
                                "need VOLL > 0)"))
            rec = "This stage needs a value of lost load (VOLL) > 0."
        elif "eh_critical" in low or "critical bus" in low or "no critical" in low:
            rec = ("Tag the bus(es) whose demand must survive islanding as "
                   "critical (Properties → Energy Hub → Critical bus, or "
                   "update_component Bus attrs {eh_critical: true}). A single "
                   "load elsewhere can be marked on its own card.")
        elif "eh_sk_mva" in low or "scr" in low:
            rec = ("Enter the grid short-circuit level (eh_sk_mva) and the "
                   "inverter capacity (eh_ibr_mva) on the PoC bus(es) named in "
                   "the note — values from the grid operator's connection "
                   "study.")
        elif "outage data" in low or "occurrence" in low:
            rec = ("Add outage data (outage_rate_value, mttr_hours) to the "
                   "Links whose failure matters — without it they cannot be "
                   "ranked.")
        elif "infeasible" in low:
            rec = ("Islanded, the candidate set cannot meet the target: raise "
                   "candidates' p_nom_max, add firm or storage candidates, or "
                   "relax the ENS target.")
        elif "storageunit" in low or "inapplicable" in low:
            rec = ("No applicable lever: add a StorageUnit (for "
                   "storage_duration) or tag an import Link (for import_cap).")
        add(f"not_established_{sec}", "medium",
            f"{sec}: not established", {"section": sec, "note": note},
            rec, acts)

    # ── frontier knee ──────────────────────────────────────────────────
    fr = (sections.get("frontier") or {}).get("payload") or {}
    ok_points = [p for p in (fr.get("points") or []) if p.get("status") == "ok"]
    knee = fr.get("knee_index")
    # Owner's Q3 rule: a knee needs three solved points — a report stored
    # before the rule may carry one from two, and must not yield a finding.
    if isinstance(knee, int) and 0 <= knee < len(ok_points) \
            and len(ok_points) >= 3 and pack_ens:
        kp = ok_points[knee]
        kt = _num(kp.get("target_permyriad"))
        if kt is not None and abs(kt - pack_ens) > 1e-9:
            cheaper = kt > pack_ens
            add("frontier_knee", "info",
                f"Frontier knee at {_fmt(kt, '‱')} (pack target "
                f"{_fmt(pack_ens, '‱')})",
                {"knee_target_permyriad": kt, "knee_cost_eur":
                 kp.get("total_system_cost_eur"), "ens_cap_permyriad": pack_ens},
                (("At your VOLL, reliability beyond the knee costs more than the "
                  "shed energy it avoids — the pack target is stricter than the "
                  "economic optimum. Keep it if it is a requirement.") if cheaper
                 else "Tightening towards the knee still pays at your VOLL.")
                + _reserves_beside(kp, fr),
                [] if cheaper else [_action(
                    "run_eh_study", rerun.with_(pack={"ens_cap_permyriad": kt}),
                    f"re-plan at the knee target {kt:g} ‱")])

    # ── fmea_top concentration ─────────────────────────────────────────
    fmea = (sections.get("fmea_top") or {}).get("payload") or {}
    rows = fmea.get("rows") or []
    crit = [(r, _num(r.get("criticality_eur_per_year")) or 0.0) for r in rows]
    total = sum(c for _, c in crit)
    if total > 0:
        top, c = max(crit, key=lambda rc: rc[1])
        share = c / total
        if share >= 0.5:
            name = top.get("name")
            # The share above is of the ranked Links (class B) only. Beside it,
            # the share of ALL ranked risk: the class-B rows plus the class-A
            # rows, as the FMEA table shows them (asset-investment walkthrough
            # 2026-11-17, issue 04). None when any row is unreadable.
            share_all = _share_of_all_ranked(c, rows, fmea.get("class_a"))
            title = f"{name} carries {share:.0%} of ranked Link risk"
            if share_all is not None:
                title += f" ({share_all:.0%} of all ranked risk)"
            evidence = {"mode": name, "criticality_eur_per_year": c,
                        "share": round(share, 3),
                        "share_of_all_ranked": (None if share_all is None
                                                else round(share_all, 3)),
                        "occurrence_per_year": top.get("occurrence_per_year"),
                        "severity_eur": top.get("severity_eur")}
            feeder = _critical_feeder(sections, name)
            if feeder is not None:
                # Spare generation or storage in the hub cannot serve a
                # must-stay-on bus while its only path is out.
                buses = ", ".join(str(b) for b in feeder.get("buses") or [])
                evidence["feeds_critical_buses"] = feeder.get("buses") or []
                add("fmea_dominant_mode", "medium", title, evidence,
                    f"{name} is the only path to the must-stay-on bus "
                    f"{buses}: add a second feeder or backup supply at "
                    f"{buses}, or reduce its outage rate / repair time. A "
                    "spare unit or storage elsewhere in the hub cannot serve "
                    f"{buses} while {name} is out.",
                    [])
            else:
                add("fmea_dominant_mode", "medium", title, evidence,
                    f"One failure mode dominates: consider a redundant path or a "
                    f"spare for {name}, or reduce its outage rate / "
                    "repair time. The redundancy stage prices GENERIC N+1 "
                    "generation / conversion / storage options (indicative "
                    f"costs), not a spare {name} itself — use it as "
                    "an order of magnitude.",
                    [_action("run_eh_study",
                             rerun.with_(levers={"redundancy": True},
                                         add_stages=["redundancy"]),
                             "price generic N / N+1 / storage scenarios "
                             "(indicative)")])

    # ── DtC ────────────────────────────────────────────────────────────
    dtc = (sections.get("dtc") or {}).get("payload") or {}
    stress = dtc.get("stress") if dtc.get("mode") == "stress+planning" else (
        dtc if dtc.get("mode") == "stress_fixed_plan" else None)
    planning = dtc.get("planning") if dtc.get("mode") == "stress+planning" else (
        dtc if dtc.get("mode") == "planning" else None)
    if stress:
        worst = None
        for row in stress.get("contingencies") or []:
            cu = _num(row.get("critical_unserved_mwh"))
            if cu is not None and cu > 1e-6 and (worst is None or cu > worst[1]):
                worst = (row, cu)
        if worst:
            row, cu = worst
            acts = []
            if not planning:
                acts.append(_action(
                    "run_eh_study", rerun.with_(add_stages=["dtc_planning"])
                    if rerun.base.get("stages") else rerun.with_(
                        stages=["apply_pack", "ens_solve", "dtc_stress",
                                "dtc_planning", "assemble"]),
                    "size what islanded operation needs (dtc_planning)"))
            add("dtc_critical_unserved", "high",
                f"Critical demand unserved when {row.get('contingency')} is lost: "
                f"{_fmt(cu, 'MWh')}",
                {"contingency": row.get("contingency"),
                 "critical_unserved_mwh": cu,
                 "noncritical_unserved_mwh": row.get("noncritical_unserved_mwh"),
                 "critical_unserved_by_load": row.get("critical_unserved_by_load")},
                "The plan cannot keep critical demand on when islanded. "
                "DtC planning sizes the extra local capacity (and its cost) "
                "that would.", acts)
        if stress.get("priority_exact") is False:
            add("dtc_priority_caveat", "low",
                "Per-Load priority may invert on lossy paths",
                {"lossy_links": stress.get("priority_caveat_links"),
                 "line_losses": stress.get("priority_caveat_line_losses")},
                "Critical Loads behind the named lossy Links may be shed first; "
                "their unserved energy is then too high, never too low.")
    if planning:
        solved = [c for c in planning.get("contingencies") or []
                  if c.get("status") in ("ok", "optimal")]
        for c in solved:
            built = _num(c.get("built_p_nom_mw"))
            if built and built > 1e-6:
                add(f"dtc_planning_{c.get('contingency')}", "info",
                    f"Islanded operation needs +{_fmt(built, 'MW')} local "
                    f"capacity ({c.get('contingency')} lost)",
                    {"contingency": c.get("contingency"), "built_p_nom_mw": built,
                     "cost_at_target_eur": c.get("cost_at_target_eur")},
                    "This is the extra capacity the islanded, critical-only "
                    "plan builds — compare its cost with the value of keeping "
                    "critical demand on.")

    # ── cost not established ───────────────────────────────────────────
    if cost_reason:
        from services.adequacy.solve_basis import MYOPIC, ROLLING
        add("cost_not_established", "medium",
            (_stored_text(cost_sec.get("note"), 500) or "Study cost not established").rstrip("."),
            {},  # the title is the reason
            "The study shows no cost and no cost per MWh. "
            + ("Solve the whole plan at once (full horizon), then run the study again."
               if cost_reason in (MYOPIC, ROLLING) else "Run the study again."))

    # ── product deliveries left short ──────────────────────────────────
    unmet, unreadable = _unmet_products(_payload(sections, "multi_energy").get("unmet_products"))
    not_known = "The solve did not record whether this product ran short. Run the study again."
    if unreadable:
        add("unmet_product_unreadable", "medium", "Product delivery not known", {}, not_known)
    for u in unmet:
        name = u["name"]
        # The bus too: a product can run short in two places.
        fid = f"unmet_product_{u['product']}_{u['bus']}"
        if u["share"] is None:
            add(fid, "medium",
                f"{name} delivery not known",
                {"product": name, "loads": u["loads"]}, not_known)
            continue
        share = 100.0 * u["share"]
        shown = f"{share:.1f} %" if share >= 0.1 else "under 0.1 %"
        add(fid, "high" if share >= 1.0 else "medium" if share >= 0.1 else "low",
            f"{name} delivery not met: {_fmt(u['unmet'], u['unit'], 0)} "
            f"short over the horizon ({shown} of demand)",
            {**{k: v for k, v in u.items() if k != "name"}, "product": name},
            "The reliability target covers electricity only, so it can read as "
            "met while this product runs short. The study's cost leaves out what "
            "the plan did not deliver, so do not compare it with a plan that "
            "delivers in full. The quantity is undiscounted. Add production or "
            "storage, or lower the demand.")

    # ── levers ─────────────────────────────────────────────────────────
    lev = (sections.get("levers") or {}).get("payload") or {}
    # Options looser than the pack / connection permits are not candidates.
    opts = [o for o in lev.get("options") or []
            if o.get("status") in ("ok", "optimal") and not o.get("ineffective")
            and o.get("meets_target") is not False
            and not o.get("exceeds_pack_cap")
            and _num(o.get("cost_at_target_eur")) is not None]
    if len(opts) >= 2 and not any(left_open(o) for o in lev.get("options") or []):
        best = min(opts, key=lambda o: _num(o["cost_at_target_eur"]))
        worst_cost = max(_num(o["cost_at_target_eur"]) for o in opts)
        close = [o for o in opts if o is not best and too_close(o, best)]
        if close:
            add("levers_undecided", "info", "No lever option is clearly cheapest",
                {"options": [{"kind": o.get("kind"), "value": o.get("value")} for o in (best, *close)]},
                "The costs of these options differ by less than the precision of their plans, so the comparison does "
                "not decide between them.")
        else:
            add("levers_best_option", "info",
                f"Cheapest lever option: {best.get('kind')} = "
                f"{_fmt(best.get('value'), best.get('unit') or '')}",
                {"kind": best.get("kind"), "value": best.get("value"),
                 "cost_at_target_eur": best.get("cost_at_target_eur"),
                 "spread_eur": worst_cost - _num(best["cost_at_target_eur"])},
                "Of the compared options meeting the target within the pack's "
                "limits, this one is cheapest." + _reserves_beside(best, lev))
    for o in lev.get("options") or []:
        if o.get("ineffective"):
            add(f"lever_ineffective_{o.get('kind')}_{o.get('value')}", "low",
                f"Lever option {o.get('kind')}={o.get('value')} had no effect",
                {"reason": o.get("ineffective_reason")},
                "This option changed nothing in the solve (e.g. the Link was "
                "already islanded) and is excluded from the comparison.")

    # ── gates ──────────────────────────────────────────────────────────
    gates = sections.get("gates") or {}
    if gates.get("status") == "ok" and (gates.get("payload") or {}).get("scr") == "warn":
        add("scr_warn", "medium", "Weak grid: SCR below the warning threshold",
            {"note": gates.get("note")},
            "The hub's inverter share is large for the grid strength at the "
            "PoC: plan grid-forming capability or an EMT study before relying "
            "on this connection.")

    # ── budget headroom ────────────────────────────────────────────────
    if budget and consumed >= 0.9 * budget:
        more = min(MAX_EH_BUDGET_SOLVES, budget * 2)
        add("budget_tight", "low",
            f"Budget nearly spent ({consumed}/{budget} solves)",
            {"solves_consumed": consumed, "budget_solves": budget},
            "Stages may have been truncated; a larger budget lets every "
            "requested stage finish.",
            [_action("run_eh_study", rerun.with_(budget_solves=more),
                     f"re-run with budget {more}")] if more > budget else [])

    # ── study notes (disclosures) ──────────────────────────────────────
    for note in report.get("notes") or []:
        low = str(note).lower()
        if "dsr_buses" in low or "dsr stays off" in low:
            add("dsr_off", "low", "DSR opted in by the pack but not applied",
                {"note": note},
                "Name the buses whose demand may be curtailed (e.g. cooling, "
                "offices) as dsr_buses — never a critical bus.")

    findings.sort(key=lambda f: SEVERITY_ORDER.get(f["severity"], 9))
    summary = {
        "archetype": report.get("archetype"),
        "certified": False if read is None else report.get("certified"),
        "verdict": verdict,
        # Why an inconclusive verdict is held (GK A F6'), or None.
        "feeder_bound": (cert.get("feeder_bound")
                         if isinstance(cert.get("feeder_bound"), dict) else None),
        # Why a pass is withheld for a critical load below the IT load (E6-04).
        **({"critical_load_note": load_note} if load_note else {}),
        **({"rare_outages_held": rare_held} if rare_held else {}),
        **({"undecided_by_battery": True} if cert.get("undecided_by_battery") is True else {}),
        **({"undecided_by_start": cert["undecided_by_start"]}
           if isinstance(cert.get("undecided_by_start"), str) else {}),
        # BATTERY-RELIEF-2: how that figure counts the batteries, and the
        # figure the other way; None without a battery.
        "batteries": (cert.get("batteries")
                      if isinstance(cert.get("batteries"), dict) else None),
        "mc_lole_h_per_year": average,
        **({"worst_stage": worst, "stages": stages} if worst else {}),
        **({"assumed_ranges": assumed} if assumed else {}),
        **({"no_failure_data": no_data} if no_data else {}),
        **({"one_unit": one_unit} if one_unit else {}),
        **({"no_failure_data_holds": True} if data_holds else {}),
        **({"not_counted": left_out} if (left_out := _not_counted(cert)) else {}),
        "target_lole_h": target,
        "ens_cap_permyriad": pack_ens,
        "achieved_ens_permyriad": achieved,
        "cost_at_target_eur": report.get("cost_at_target_eur"),
        "solves": f"{consumed}/{budget}" if budget else None,
        "completeness": completeness,
    }
    next_steps = [f["title"] for f in findings
                  if f["severity"] in ("high", "medium")][:5]
    if template and template.get("study_notes"):
        summary["template"] = template.get("name")
    return {
        "summary": summary,
        "findings": findings,
        "next_steps": next_steps,
        "how_to_apply": (
            "Each action names an existing tool and its exact arguments. "
            "Offer it; run it only if the user agrees — write and execution "
            "tools ask for confirmation."),
    }


_STALE_SOURCE = "study record (the stored report was cleared by a later solve)"
_RUNNING_MESSAGE = ("the EH study is still running — poll "
                    "get_adequacy_results('eh_study') first")


def review_latest(store: dict, record: dict | None, *,
                  no_data_message: str = "no Energy Hub study has been run "
                                         "in this session") -> dict[str, Any]:
    """Review the latest EH study — the ONE source for the chat tool
    ``review_eh_study`` and ``GET /api/results/eh_review`` (P24).

    ``{'status': 'running'|'no_data'|'ok', ...}``: ``running`` while the
    study record says so; otherwise the stored report (the export shape of
    ``/eh_reference_design``), falling back to the study record's copy when
    a later solve cleared the store — ``stale`` is then true (a boolean, so
    no client parses the ``source`` prose); ``no_data`` when neither exists.
    """
    from services.adequacy import critical_load_gate
    from services.adequacy.engine_revision import corrected_fields
    from services.adequacy.ram_inputs import mw_note_field, recorded_maintenance_note
    from services.adequacy.eh_report import (
        eh_reference_design_http_payload,
        record_report,
        mark_legacy_report,
    )

    record = record if isinstance(record, dict) else None
    if record and record.get("status") == "running":
        return {"status": "running", "message": _RUNNING_MESSAGE}
    body, status = eh_reference_design_http_payload(store)
    source, stale = "stored report", False
    if status == 204 or not isinstance(body, dict):
        body = record_report(record)
        if isinstance(body, dict):
            body = critical_load_gate.withheld_report(  # LC-30 and E6-04, as the route does
                mark_legacy_report(body), critical_load_gate.open_project_note())
        source, stale = _STALE_SOURCE, True
    if not isinstance(body, dict):
        return {"status": "no_data", "message": no_data_message}
    out = review_report(body, record)
    out["source"] = source
    out["stale"] = stale
    # DC chain 72 PR 2d: the maintenance windows the study ran with, from its
    # own report (never the live file); a disclosure, the findings unchanged.
    out.update(mw_note_field(recorded_maintenance_note(body.get("notes"))))
    # P33b 10b: independent of `stale` (both can be true). Copied from the
    # wire record (`GET /eh_study` derives it), so the route and the chat
    # tool carry the same value; null when the record cannot say.
    out["edited_since_study"] = (record or {}).get("edited_since_study")
    out.update(corrected_fields(record))
    out["status"] = "ok"
    return out
