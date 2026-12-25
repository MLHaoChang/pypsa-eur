"""
The chain feedback driver (DC 32, `.scratch/dc-template-study-chain/issues/32-chain-feedback-driver.md`;
spec §2.4): the outer loop **plan → RAM check → dispatch check → cuts → re-plan**, until a round settles or the
budget ends.

**This module is PURE CONTROL FLOW**, like ``adequacy/sizing_loop.py`` and ``adequacy/coupling.py``: it imports
no pypsa, no route, no lock, and never sleeps. Everything expensive is behind the callables it is handed:

* ``plan(state) -> {"status", "verdict", "cost_eur", "sizes", "cuts", "run_id"}``: one planning run (the sizing
  loop, ``run_sizing``) under ``state = {"round", "cuts", "firm", "derates"}``. ``status`` is the inner sizing
  loop's (converged, not_converged, unresolved, failed, aborted); ``cost_eur`` is its ``final`` row's LP cost (the
  full-year row when a full-year pass ran), the one cost every round compares (GK A F7); ``cuts`` are the inner
  loop's final cuts, carried into the next round (GK A F1).
* ``checks``: ordered ``[(name, fn)]``, by default the RAM check then the dispatch check. ``fn(plan_result,
  state) -> {"ok", "evaluated", "source", "skipped"?, "not_evaluated"?, "cuts"?, "firm"?, "derates"?}``.
  ``evaluated`` counts the comparisons the check made; ``not_run`` names checks the plan's own loop could not
  run (the sizing loop's campus checks without their inputs), which qualify a converged verdict as they qualify
  the sizing loop's; ``cuts`` are sizing-loop cut keys (``CUT_DIRECTIONS``);
  ``firm`` is a RAM firm floor ``{"value", "k"?, "by_period"?}`` (``firm_cover_mw``); ``derates`` are ``{target: factor}``.

THE CUT SET only tightens (spec §2.4, "never loosen"): sizing cuts merge through the sizing loop's own
``merge_cuts``; the firm floor merges by max; a derate (a factor on the generator's ``p_max_pu``) merges by min,
since a lower factor is the tighter one. Every value keeps the source that set it, and an equal value never
replaces the earlier source (GK A F5).

A ROUND SETTLES when its plan is settled (the inner loop converged), every check ran, compared something, has
nothing it could not evaluate and passed, and no check tightened anything (GK A F2, F3; GK B F9). A failing check
that tightens nothing is stuck, so the loop stops there, not converged. The loop also stops, not converged, when
the plan settles nowhere but its round would otherwise settle (the inner status is named), and when the budget
(rounds, or wall-clock seconds checked before each round) ends with cuts still moving.

THE COST-DROP FLAG: cuts only shrink the feasible set, so a plan's cost must not fall between rounds. A fall
below ``1 - COST_DROP_TOL`` of the previous round's cost is flagged on the row (``cost_drop``) and as a warning,
never a failure.
A plan that did not settle can be costed on a reduced year and a settled one on the full year, so next to such a
round no cost is compared: the row says so (``cost_note``) and has neither ``cost_change`` nor ``cost_drop``.
The same holds next to a plan that settled before its transformer sizes were frozen: its cost lacks their round-up
(``library_in_cost`` False).

A STOP is checked before each plan and before each check; it ends the run ``aborted`` with every finished round.
``on_round(row)`` sees each finished round, never the round in flight, so the caller persists finished rounds as
they finish; an ``on_round`` that raises ends the run ``failed`` with its reason, and that round is not counted
as saved.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping

from services.adequacy.sizing_loop import CUT_DIRECTIONS, merge_cuts

DEFAULT_ROUNDS = 4
MAX_ROUNDS = 8
#: Relative fall of the plan's cost that is flagged (solver noise sits well below it).
COST_DROP_TOL = 1e-6

CONVERGED, NOT_CONVERGED, FAILED, ABORTED = (
    "converged",
    "not_converged",
    "failed",
    "aborted",
)
STATUSES = (CONVERGED, NOT_CONVERGED, FAILED, ABORTED)
#: The inner sizing loop's statuses, and the one a settled plan has.
PLAN_STATUSES = ("converged", "not_converged", "unresolved", "failed", "aborted")
PLAN_SETTLED = "converged"


class FeedbackRefusal(ValueError):
    """A run the driver refuses to start, named."""


# ── inputs ──────────────────────────────────────────────────────────────────


def _rounds(max_rounds) -> int:
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
        raise FeedbackRefusal(
            f"max_rounds must be a whole number from 1 to {MAX_ROUNDS}, not {max_rounds}"
        )
    if not 1 <= max_rounds <= MAX_ROUNDS:
        raise FeedbackRefusal(
            f"max_rounds must be from 1 to {MAX_ROUNDS}, not {max_rounds}"
        )
    return max_rounds


def _budget_s(budget_s):
    if budget_s is None:
        return None
    if (
        isinstance(budget_s, bool)
        or not isinstance(budget_s, (int, float))
        or not math.isfinite(budget_s)
        or budget_s <= 0
    ):
        raise FeedbackRefusal(
            f"budget_s must be a finite number of seconds above 0, or None, not {budget_s}"
        )
    return float(budget_s)


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def accept_external(rows) -> tuple[dict, dict, list[dict]]:
    """``(cuts, sources, refused)`` from external constraints_out-shaped rows ``{key, direction, value,
    source}`` (issue 29's read-back cuts). Each row is validated up front; a refused row is listed with its
    reason, never raised and never dropped (GK A F4). Accepted rows merge as any cut does, so of two rows on one
    key the tighter holds, and an equal one keeps the earlier source."""
    cuts: dict = {}
    sources: dict = {}
    refused: list[dict] = []
    for i, row in enumerate(rows or ()):

        def refuse(reason, row=row, i=i):
            refused.append(
                {
                    "row": i,
                    "reason": reason,
                    "given": row if isinstance(row, Mapping) else repr(row),
                }
            )

        if not isinstance(row, Mapping):
            refuse("an external cut must be an object")
            continue
        key = row.get("key")
        if key not in CUT_DIRECTIONS:
            refuse(f"unknown sizing cut {key}")
            continue
        if row.get("direction") != CUT_DIRECTIONS[key]:
            refuse(
                f"{key} is a{'n' if CUT_DIRECTIONS[key] == 'upper' else ''} {CUT_DIRECTIONS[key]} cut, "
                f"not {row.get('direction')}"
            )
            continue
        value = _finite(row.get("value"))
        if value is None:
            refuse(f"{key} needs a finite number, not {row.get('value')}")
            continue
        source = row.get("source")
        if not isinstance(source, str) or not source.strip():
            refuse(f"{key} needs its source")
            continue
        cuts, changed = merge_cuts(cuts, {key: value})
        if key in changed:
            sources[key] = source.strip()
    return cuts, sources, refused


# ── merging ─────────────────────────────────────────────────────────────────


def _merge_firm(held, held_source, proposed, source):
    """``(firm, source, changed)``: the firm floor by max; an equal or lower value keeps the held one. On a plan
    built in stages each period keeps its own highest cover and count (E4-57)."""
    if proposed is None:
        return held, held_source, False
    value = _finite(proposed.get("value"))
    if value is None:
        raise FeedbackRefusal(
            f"a firm floor needs a finite value, not {proposed.get('value')} ({source})"
        )
    if proposed.get("by_period"):
        return _merge_firm_periods(held, held_source, proposed, source)
    if held is not None and value <= held["value"]:
        return held, held_source, False
    firm = {"value": value}
    if proposed.get("k") is not None:
        firm["k"] = proposed["k"]
    return firm, source, True


def _merge_firm_periods(held, held_source, proposed, source):
    # A period that this round proposes no floor for keeps the held one.
    by = {str(r["period"]): r for r in (held or {}).get("by_period") or ()}
    whole = None if by else held  # a floor held without periods holds in every one
    for r in proposed["by_period"]:
        if _finite(r["value"]) is None:
            raise FeedbackRefusal(
                f"a firm floor needs a finite value for {r['period']}, not {r['value']} ({source})"
            )
        h = by.get(str(r["period"])) or whole or r
        ks = [x["k"] for x in (h, r) if x.get("k") is not None]
        by[str(r["period"])] = {
            **r,
            "value": max(h["value"], r["value"]),
            "k": max(ks) if ks else None,
        }
    rows = list(by.values())
    if held is not None and rows == held.get("by_period"):
        return held, held_source, False
    ks = [r["k"] for r in rows if r["k"] is not None]
    firm = {"value": max(r["value"] for r in rows), "by_period": rows}
    if ks:
        firm["k"] = max(ks)
    return firm, source, True


def _raised(old, new) -> list:
    """The periods whose cover or count went up from ``old`` to ``new``."""
    was = {str(r["period"]): r for r in (old or {}).get("by_period") or ()}
    return [
        r["period"]
        for r in new.get("by_period") or ()
        if was.get(str(r["period"])) != r
    ]


def _merge_derates(held, sources, proposed, source, targets, refused, k, name):
    """``changed`` targets; each derate by min (the lower factor derates more). An unknown target, or a factor
    outside [0, 1], is refused by name and not applied."""
    changed = set()
    for target, factor in proposed.items():
        v = _finite(factor)
        if targets is None or target not in targets:
            refused.append(
                {
                    "round": k,
                    "check": name,
                    "reason": f"unknown derate target {target}",
                }
            )
            continue
        if v is None or not 0.0 <= v <= 1.0:
            refused.append(
                {
                    "round": k,
                    "check": name,
                    "reason": f"derate of {target} must be from 0 to 1, not {factor}",
                }
            )
            continue
        if target not in held or v < held[target]:
            held[target] = v
            sources[target] = source
            changed.add(target)
    return changed


def _state(k, cuts, firm, derates) -> dict:
    return {
        "round": k,
        "cuts": dict(cuts),
        "firm": dict(firm) if firm else None,
        "derates": dict(derates),
    }


def _check_row(out) -> dict:
    out = dict(out or {})
    return {
        "ok": bool(out.get("ok")),
        "evaluated": int(out.get("evaluated") or 0),
        "skipped": out.get("skipped"),
        "not_evaluated": list(out.get("not_evaluated") or []),
        "not_run": list(out.get("not_run") or []),
        "cuts": dict(out.get("cuts") or {}),
        "firm": out.get("firm"),
        "derates": dict(out.get("derates") or {}),
        "source": out.get("source"),
        **({"reason": str(out["reason"])} if out.get("reason") else {}),
    }


def _unjudged(name, c) -> str | None:
    """Why check ``name`` did not judge this round, or None when it did."""
    if c["skipped"]:
        return f"{name} skipped: {c['skipped']}"
    if c["not_evaluated"]:
        return f"{name} could not evaluate {', '.join(map(str, c['not_evaluated']))}"
    if c["evaluated"] <= 0:
        return f"{name} compared nothing"
    return None


# ── the loop ────────────────────────────────────────────────────────────────


def run_feedback(
    plan: Callable,
    checks,
    *,
    external_cuts=(),
    derate_targets=None,
    max_rounds: int = DEFAULT_ROUNDS,
    budget_s=None,
    stop_event=None,
    on_round=None,
    clock: Callable[[], float] = time.monotonic,
) -> dict:
    """Run the outer loop (module docstring). Returns ``{"status", "verdict", "not_run", "rounds", "saved", "cuts",
    "firm", "derates", "sources", "refused", "warnings", "seconds"}``: ``rounds`` are the finished rounds,
    ``saved`` the round numbers ``on_round`` took without raising, ``sources`` the provenance of every value in
    force (``{"cuts": {key: source}, "firm": source, "derates": {target: source}}``), ``not_run`` the checks a
    converged run names as not applicable (empty otherwise)."""
    budget = _rounds(max_rounds)
    limit_s = _budget_s(budget_s)
    checks = list(checks or ())
    if not checks:
        raise FeedbackRefusal("the feedback loop needs at least one check")
    targets = None if derate_targets is None else frozenset(derate_targets)
    cuts, cut_sources, refused = accept_external(external_cuts)
    firm, firm_source = None, None
    derates: dict = {}
    derate_sources: dict = {}
    rounds: list[dict] = []
    saved: list[int] = []
    warnings: list[str] = []
    t0 = clock()

    def done(status, verdict, not_run=()):
        return {
            "status": status,
            "verdict": verdict,
            "not_run": list(not_run),
            "rounds": rounds,
            "saved": saved,
            "cuts": dict(cuts),
            "firm": dict(firm) if firm else None,
            "derates": dict(derates),
            "sources": {
                "cuts": dict(cut_sources),
                "firm": firm_source,
                "derates": dict(derate_sources),
            },
            "refused": refused,
            "warnings": warnings,
            "seconds": clock() - t0,
        }

    def stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    for k in range(1, budget + 1):
        if stopped():
            return done(ABORTED, f"stopped before round {k}")
        if limit_s is not None and k > 1 and clock() - t0 >= limit_s:
            return done(
                NOT_CONVERGED,
                f"not converged: the {limit_s:g} s budget ended after round {k - 1}",
            )
        t = clock()
        state = _state(k, cuts, firm, derates)
        p = dict(plan(state) or {})
        status = p.get("status")
        if status not in PLAN_STATUSES:
            return done(FAILED, f"failed: round {k} plan returned status {status}")
        if status == "aborted" or stopped():
            return done(ABORTED, f"stopped during round {k}'s plan")
        if status == "failed":
            return done(
                FAILED,
                f"failed: round {k} plan failed ({p.get('verdict') or 'no reason given'})",
            )
        cost = _finite(p.get("cost_eur"))
        if cost is None:
            return done(
                FAILED,
                f"failed: round {k} plan has no finite cost ({p.get('cost_eur')})",
            )
        row = {
            "round": k,
            "cuts_in": dict(cuts),
            "firm_in": dict(firm) if firm else None,
            "derates_in": dict(derates),
            "plan": {
                "status": status,
                "verdict": p.get("verdict"),
                "cost_eur": cost,
                "sizes": dict(p.get("sizes") or {}),
                "run_id": p.get("run_id"),
                "settled": status == PLAN_SETTLED,
                "library_in_cost": p.get("library_in_cost") is not False,
            },
        }
        # GK A F1: the inner loop's final cuts carry into the next round; they are not "added" by a check.
        cuts, carried = merge_cuts(cuts, p.get("cuts") or {})
        for key in carried:
            cut_sources[key] = f"round {k} planning ({p.get('run_id') or 'no run id'})"
        row["carried"] = {key: cuts[key] for key in sorted(carried)}
        # What this round's plan holds, each value with its source: the planning record's constraints_out.
        row["held"] = {
            "cuts": {
                key: {"value": v, "source": cut_sources.get(key)}
                for key, v in cuts.items()
            },
            "firm": {**firm, "source": firm_source} if firm else None,
            "derates": {
                t: {"value": v, "source": derate_sources.get(t)}
                for t, v in derates.items()
            },
        }
        results = {}
        added: dict = {}
        for name, fn in checks:
            if stopped():
                return done(
                    ABORTED, f"stopped during round {k}, before the {name} check"
                )
            c = _check_row(fn(p, state))
            results[name] = c
            source = f"round {k} {name}: {c['source'] or 'no source given'}"
            before = dict(cuts)
            cuts, changed = merge_cuts(cuts, c["cuts"])
            for key in sorted(changed):
                cut_sources[key] = source
                added[key] = {
                    "from": before.get(key),
                    "to": cuts[key],
                    "source": source,
                }
            old_firm = firm
            firm, firm_source, firm_changed = _merge_firm(
                firm, firm_source, c["firm"], source
            )
            if firm_changed:
                added["firm_cover_mw"] = {
                    "from": (old_firm or {}).get("value"),
                    "to": firm["value"],
                    "source": source,
                }
                raised = _raised(old_firm, firm)
                if raised:
                    added["firm_cover_mw"]["periods"] = raised
            old = dict(derates)
            n_refused = len(refused)
            for target in sorted(
                _merge_derates(
                    derates,
                    derate_sources,
                    c["derates"],
                    source,
                    targets,
                    refused,
                    k,
                    name,
                )
            ):
                added[f"derate:{target}"] = {
                    "from": old.get(target),
                    "to": derates[target],
                    "source": source,
                }
            # A proposal refused this round leaves its check unjudged: it never reads converged (GK A G2).
            c["not_evaluated"] += [
                f"its refused proposal ({r['reason']})" for r in refused[n_refused:]
            ]
        row.update(checks=results, added=added, seconds=clock() - t)
        prev = rounds[-1] if rounds else None
        unsettled = [r["round"] for r in (prev, row) if r and not r["plan"]["settled"]]
        unrounded = [
            r["round"] for r in (prev, row) if r and not r["plan"]["library_in_cost"]
        ]
        if prev is not None and unsettled:
            row["cost_note"] = (
                f"The cost is not compared with round {prev['round']}: the plan of round {unsettled[0]} did not "
                "settle, so the two costs can cover different hours."
            )
        elif prev is not None and unrounded:
            row["cost_note"] = (
                f"The cost is not compared with round {prev['round']}: the cost of round {unrounded[0]} does not hold "
                "the final transformer sizes."
            )
        elif prev is not None:
            pc = prev["plan"]["cost_eur"]
            row["cost_change"] = (cost - pc) / max(abs(pc), 1e-9)
            if cost < pc - abs(pc) * COST_DROP_TOL:
                row["cost_drop"] = {
                    "from": pc,
                    "to": cost,
                    "pct": 100.0 * (cost - pc) / max(abs(pc), 1e-9),
                }
                warnings.append(
                    f"round {k}: plan cost fell from {pc:.6g} to {cost:.6g} EUR; cuts only tighten, "
                    "so a cut was lost or the solve differs"
                )
        rounds.append(row)
        if on_round is not None:
            try:
                on_round(row)
            except Exception as exc:  # noqa: BLE001 - any failure to save ends the run, named
                return done(
                    FAILED,
                    f"failed: round {k} could not be saved ({type(exc).__name__}: {exc})",
                )
            saved.append(k)

        unjudged = [why for name, c in results.items() if (why := _unjudged(name, c))]
        failing = [name for name, c in results.items() if not c["ok"]]
        if not added and not failing and not unjudged:
            if row["plan"]["settled"]:
                not_run = sorted(
                    {str(x) for c in results.values() for x in c["not_run"]}
                )
                return done(
                    CONVERGED,
                    f"converged in round {k}"
                    + (f" (checks not run: {', '.join(not_run)})" if not_run else ""),
                    not_run,
                )
            return done(
                NOT_CONVERGED,
                f"not converged: round {k}'s plan reads {status} "
                f"({p.get('verdict') or 'no verdict'})",
            )
        if not added:
            stuck = [
                f"{name} fails"
                + (f": {why}" if (why := results[name].get("reason")) else "")
                for name in failing
            ] + unjudged
            # A check that says why it fails explains the end better than that nothing changed (E6-22).
            named = (
                all(results[name].get("reason") for name in failing) and not unjudged
            )
            head = "" if named else f"round {k} tightened nothing; "
            return done(NOT_CONVERGED, f"not converged: {head}{'; '.join(stuck)}")
        if k == budget:
            return done(
                NOT_CONVERGED,
                f"not converged in {budget} rounds; round {k} still tightened "
                f"{', '.join(sorted(added))}",
            )
    raise AssertionError(
        "unreachable"
    )  # pragma: no cover - every round returns or continues
