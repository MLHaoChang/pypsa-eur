"""Take the study figures out of a project saved before their definition was corrected.

A save keeps the study's cost and the front's yearly cost and CO2 price in
`results_state.pkl`, in several copies. Before `.scratch/study-cost-lcoe/definition.md`
some were wrong, and an opened project would still show them. Every reader of that file goes
through `routers.projects._unwrap_results_state`, which calls `withhold` on a payload that
does not carry `BASIS_KEY`; a save writes the key, so this version's own records are not touched.

One rule: a figure stays only where the record itself shows the old formula was right. Else it
is None with the reason `solve_basis.OLD_BASIS`, "run the study again". The old formula was wrong:

* cost: on a plan with investment periods that left anything unserved, unless the study is from
  after that was corrected (E1-28, `_corrected`); and on a solve in parts;
* the front's yearly cost and CO2 price, and a product's bought-in or missing energy: on every
  plan with investment periods.

The costs per MWh, kg and tonne of an older study are `eh_report.mark_legacy_report`'s.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from services.adequacy.solve_basis import (
    MYOPIC,
    OLD_BASIS,
    REASON_TEXT,
)

logger = logging.getLogger(__name__)

#: `results_state.pkl` envelope key: the version of the cost definition its figures follow.
BASIS_KEY = "cost_basis"
BASIS = 1

#: Shed below this is solver dust (MWh).
_DUST = 1e-6
_WHY = REASON_TEXT[OLD_BASIS]
#: The saved records that hold a study figure.
_KEYS = {
    "adequacy_report",
    "eh_reference_design_report",
    "eh_study_record",
    "eh_redundancy_comparison",
    "eh_lever_comparison",
    "eh_dtc_planning",
    "eh_front",
}


def withhold(state: dict) -> None:
    """Withhold, in place, every figure of an old saved state the rule does not clear. A
    record in no shape this reads is dropped: its figures cannot be judged, and the rest of
    the file (dispatch, load flow) still loads."""
    try:
        _withhold(state)
    except Exception:
        logger.exception("old study records unreadable, dropped")
        state.update(dict.fromkeys(_KEYS.intersection(state)))


def _withhold(state: dict) -> None:
    _adequacy_report(state.get("adequacy_report"), state.get("last_lost_load"))
    record = state.get("eh_study_record")
    reports = [
        r
        for r in (
            state.get("eh_reference_design_report"),
            record.get("report") if isinstance(record, dict) else None,
        )
        if isinstance(r, dict)
    ]
    for report in reports:
        _report(report)
    # The tables carry neither the plan's periods nor its products: their study's report does.
    rules = [_cost_rule(r) for r in reports] or [(True, True)]
    staged, product = (any(column) for column in zip(*rules))
    base = reports[0].get("cost_at_target_eur") if reports else None
    _redundancy(state.get("eh_redundancy_comparison"), staged, product)
    _levers(state.get("eh_lever_comparison"), staged, product, base)
    _options(state.get("eh_dtc_planning"), "contingencies", staged, product)
    if any(map(_staged_report, reports)) or not reports:
        _front(state.get("eh_front"))


def _none(mwh: Any) -> bool:
    """True only for a recorded shed of nothing; a shed not recorded is not none."""
    return (
        isinstance(mwh, (int, float))
        and math.isfinite(mwh)
        and abs(float(mwh)) <= _DUST
    )


def _staged(period_basis: Any, target: Any) -> bool:
    """A plan with investment periods, also one solved without their weights, which reads
    "single_period": its target then has a row per period, a flat one the row ``ALL``."""
    system = (target or {}).get("system") or {}
    rows = system.get("by_period") or []
    return period_basis != "single_period" or any(
        r.get("period") != "ALL" for r in rows
    )


def _payload(report: dict, section: str) -> dict:
    payload = ((report.get("sections") or {}).get(section) or {}).get("payload")
    return payload if isinstance(payload, dict) else {}


def _staged_report(report: dict) -> bool:
    return _staged(report.get("period_basis"), _payload(report, "target"))


def _may_serve_a_product(report: dict) -> bool:
    """False only where the study found no Load besides the electrical ones."""
    section = (report.get("sections") or {}).get("multi_energy") or {}
    return section.get("status") != "skipped"


def _corrected(report: dict) -> bool:
    """Whether the study is from after the shed was taken off as the objective holds it (E1-28)."""
    return bool((report.get("tea") or {}).get("electricity_only"))


def _in_parts(report: dict) -> bool:
    """A solve window by window, which a study from after E1-28 says in its cost per MWh's reason."""
    from services.adequacy.eh_report import WINDOWED_SOLVE_NOTE

    return (report.get("tea") or {}).get("lcoe_note") == WINDOWED_SOLVE_NOTE


def _cost_rule(report: dict) -> tuple[bool, bool]:
    """``(staged, product)`` for the study's own cost and the costs of its options: a cost is
    withheld on a staged plan that left something unserved, which a site with a product
    does not record. A solve in parts counts as both: its cost is wrong whatever it served."""
    if _in_parts(report):
        return True, True
    if _corrected(report):
        return False, False
    return _staged_report(report), _may_serve_a_product(report)


def _set_section(report: dict, name: str, status: str, note: str | None) -> None:
    section = (report.get("sections") or {}).get(name)
    if isinstance(section, dict):
        section.update(status=status, note=note)
        if name in (report.get("completeness") or {}):
            report["completeness"][name] = status


def _adequacy_report(report: Any, captured: Any) -> None:
    cost = report.get("cost") if isinstance(report, dict) else None
    if not isinstance(cost, dict) or cost.get("total_system_cost_eur") is None:
        return
    if (report.get("reserve_margin") or {}).get("partial_periods"):
        why = MYOPIC
    elif (
        "lost_load_objective_eur" not in (captured or {})
        and _staged(cost.get("period_basis"), report.get("target"))
        and not _none((report.get("energy") or {}).get("involuntary_mwh"))
    ):
        why = OLD_BASIS
    else:
        return
    cost.update(total_system_cost_eur=None, total_system_cost_reason=why)
    cost.pop("battery_wear_eur", None)


def _report(report: dict) -> None:
    staged, product = _cost_rule(report)
    if staged and report.get("cost_at_target_eur") is not None:
        ens = (_payload(report, "target").get("system") or {}).get("achieved_ens_mwh")
        by_carrier = _payload(report, "multi_energy").get("ens_by_carrier_mwh")
        others = not product or (
            isinstance(by_carrier, dict) and all(map(_none, by_carrier.values()))
        )
        if _in_parts(report) or not (_none(ens) and others):
            report["cost_at_target_eur"] = None
            _payload(report, "cost").update(
                total_system_cost_eur=None, reason=OLD_BASIS
            )
            # The wear is a part of that cost.
            for holder in (report, _payload(report, "cost")):
                holder.pop("battery_wear_eur", None)
            _set_section(
                report, "cost", "not_established", f"Study cost not established: {_WHY}"
            )
    if _staged_report(report):
        for slack in _payload(report, "sizing").get("product_slacks") or []:
            if slack.get("energy"):
                slack.update(energy=None, energy_note=f"Energy not established: {_WHY}")
    _frontier(report, staged, product)
    _redundancy(_payload(report, "redundancy"), staged, product)
    levers = _payload(report, "levers")
    if _levers(levers, staged, product, report.get("cost_at_target_eur")):
        from services.adequacy.levers import levers_section_status

        _set_section(report, "levers", *levers_section_status(levers))
    dtc = _payload(report, "dtc")
    # The planning table alone, or beside the stress table.
    _options(dtc.get("planning") or dtc, "contingencies", staged, product)


def _options(table: Any, rows: str, staged: bool, product: bool) -> bool:
    """The compared plans' costs. A row records electrical shed only, so on a site with a
    product none is known to have shed nothing. True when one was withheld."""
    hit = False
    for row in (table.get(rows) or []) if isinstance(table, dict) and staged else []:
        if row.get("cost_at_target_eur") is not None and (
            product or not _none(row.get("achieved_ens_mwh"))
        ):
            row.update(cost_at_target_eur=None, cost_reason=_WHY)
            hit = True
    return hit


def _redundancy(table: Any, staged: bool, product: bool) -> None:
    from services.adequacy.redundancy import select_redundancy_option

    if not _options(table, "options", staged, product) or not table.get("selection"):
        return
    if any(o.get("cost_reason") and o.get("meets_target") for o in table["options"]):
        table["selection"] = None
        table["selection_error"] = (
            f"no option can be picked by cost. Cost not established: {_WHY}"
        )
    else:  # only options that miss the target lost their cost: the pick holds
        table["selection"] = select_redundancy_option(table)


def _levers(table: Any, staged: bool, product: bool, base: float | None) -> bool:
    if not isinstance(table, dict):
        return False
    if table.get("base_cost_eur") is not None:
        table["base_cost_eur"] = base
    if not _options(table, "options", staged, product):
        return False
    costs = {o.get("cost_at_target_eur") for o in table["options"]} - {None}
    table["distinct_costs"] = len(costs)
    return True


def _frontier(report: dict, staged: bool, product: bool) -> None:
    payload = _payload(report, "frontier")
    hit = False
    for row in (payload.get("points") or []) if staged else []:
        point = row.get("point") or {}
        if point.get("total_system_cost_eur") is not None and (
            product or not _none(point.get("achieved_ens_mwh"))
        ):
            point["total_system_cost_eur"] = None
            row.update(
                status="cost_not_established", reason=OLD_BASIS, cost_reason=_WHY
            )
            hit = True
    if hit:
        # The knee weighed these costs against their shed.
        payload.update(
            knee_index=None,
            knee_status="not_established",
            knee_note=_WHY,
            n_ok=sum(p.get("status") == "ok" for p in payload["points"]),
        )
        if payload["n_ok"] < 2:
            _set_section(
                report, "frontier", "not_established", f"Cost not established: {_WHY}"
            )


def _front(front: Any) -> None:
    from services.adequacy.front import mark_dominance

    points = (front.get("points") or []) if isinstance(front, dict) else []
    hit = False
    for row in points:
        point = row.get("point")
        if isinstance(point, dict) and "total_eur_per_yr" in point:
            point.update(
                capex_eur_per_yr=None,
                opex_eur_per_yr=None,
                total_eur_per_yr=None,
                co2_shadow_eur_per_t=None,
                cost_reason=_WHY,
            )
            point.pop("battery_wear_eur_per_yr", None)
            hit = True
    if hit:
        # Which point is on the front was judged on the yearly cost.
        mark_dominance(points, front.get("reliability_basis") or "lp_ens")
