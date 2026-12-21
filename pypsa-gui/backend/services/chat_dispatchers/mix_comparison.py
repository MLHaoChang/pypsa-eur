"""
Mix comparison (DC chain 21, PR 1): the dispatcher for get_mix_comparison.

Schema and route: `harness/catalogue_tools/mix_comparison.py`. Calls the route function
(`routers.mix_comparison.get_mix_comparison`) through `chat_tools._route` on the active data-centre project,
authorized as the route's `ProjectAccessDep`, so the tool reads what the route serves and never ranks again.
It keeps the ranking's rows and drops the forks' chain states.
"""

from __future__ import annotations

from fastapi import HTTPException

NONE_MADE = (
    "No mix comparison has been made for this project. Make one from the Plan stage's Which mix step, "
    "then run it."
)


def _num(x, nd: int = 6):
    return None if x is None else round(float(x), nd)


def _row(r: dict) -> dict:
    avail, co2, cfe = r["availability"], r["co2_t_per_yr"], r["cfe"]
    reasons = {
        k: v
        for k, v in (
            ("lifecycle_cost", r.get("reason")),
            ("availability", avail.get("reason")),
            ("co2_t_per_yr", co2.get("reason")),
            ("cfe", cfe.get("reason")),
        )
        if v
    }
    assumed = list(cfe.get("assumed") or [])
    if assumed:
        reasons["cfe_assumed"] = "; ".join(assumed)
    return {
        "mix": r.get("mix"),
        "label": r["label"],
        "rank": r.get("rank"),
        "lifecycle_cost": _num(r.get("cost"), 2),
        "availability_pct": avail.get("value_pct") if avail.get("value") is not None else None,
        "lole_hours_per_year": _num(avail.get("lole_hours_per_year"))
        if avail.get("value") is not None
        else None,
        "meets_target": r.get("meets_target"),
        "co2_t_per_yr": _num(co2.get("value"), 3),
        "cfe_pct": None if cfe.get("value") is None else round(100 * cfe["value"], 3),
        "pareto": r.get("pareto"),
        "flags": list(r.get("flags") or []),
        "reasons": reasons,
    }


def _summary(ranking: dict, rows: list[dict]) -> list[str]:
    lines = []
    if ranking.get("recommended"):
        top = next(r for r in rows if r["mix"] == ranking["recommended"])
        lines.append(f"Recommended: {top['label']} (rank {top['rank']}).")
    elif ranking.get("no_pick_reason"):
        lines.append(ranking["no_pick_reason"])
    for r in rows:
        if r["rank"] is None:
            lines.append(f"{r['label']}: not ranked ({r['reasons'].get('lifecycle_cost', 'no cost')}).")
    return lines


def get_mix_comparison(mix: str | None = None) -> dict:
    """The mix comparison's ranking and recommended pick, or no_data when none has been made."""
    from routers.mix_comparison import get_mix_comparison as _h
    from services.chat_tools import _no_data, _route
    from services.study_chain import mix as M
    from services.study_chain.chat_scope import dc_project

    if mix is not None and mix not in M.MIXES:
        raise HTTPException(
            422,
            detail={
                "error_kind": "unknown_candidate_mix",
                "message": f"mix must be one of {', '.join(M.MIXES)}, not {mix}.",
            },
        )
    out = _route(_h, proj=dc_project())
    if out.get("problem"):
        raise HTTPException(
            409, detail={"error_kind": "mix_comparison_unreadable", "message": out["problem"]}
        )
    ranking = out.get("ranking")
    if out.get("comparison_set") is None or ranking is None:
        return _no_data("mix_comparison", NONE_MADE)
    rows = [_row(r) for r in ranking["rows"]]
    run = out["comparison_set"].get("run") or {}
    result = {
        "status": "ok",
        "run": {k: run.get(k) for k in ("status", "reason", "finished_at")} if run else None,
        "recommended": ranking.get("recommended"),
        "recommended_label": M.label(ranking["recommended"]) if ranking.get("recommended") else None,
        "no_pick_reason": ranking.get("no_pick_reason"),
        "rule": ranking.get("rule"),
        "summary": _summary(ranking, rows),
        "mixes": [r for r in rows if mix is None or r["mix"] == mix],
    }
    return result


DISPATCHERS = {
    "get_mix_comparison": get_mix_comparison,
}
