"""
The cost, reliability and CO2 front (DC review 01a): the dispatchers for
get_multi_objective_front, run_multi_objective_front,
abort_multi_objective_front and apply_front_point.

Schemas and routes: `harness/catalogue_tools/multi_objective_front.py`. Each
calls its route's handler in-process; the panel's words are
`services/adequacy/front_words.py`.
"""

from __future__ import annotations

from fastapi import HTTPException


def get_multi_objective_front(source: str | None = None) -> dict:
    """The front in the panel's words, and the revision an apply must quote.
    No source: frontModel's `pickSource`, the front study, else the EH one."""
    from routers.eh_front import get_eh_front
    from routers.results import get_front
    from services import dirty_state
    from services.adequacy.front_words import describe_front, no_data

    readers = {"front": get_front, "eh_study": get_eh_front}
    if source is not None and source not in readers:
        raise HTTPException(
            400, f"Unknown front source {source}: use 'front' or 'eh_study'."
        )
    for picked in [source] if source else list(readers):
        record = readers[picked]()
        if record and getattr(record, "status_code", None) != 204:
            return describe_front(record, picked, dirty_state.revision())
    return no_data(source)


def run_multi_objective_front(
    levels: list,
    co2_caps_t: list | None = None,
    lever: str | None = None,
    mc_draws: int | None = None,
) -> dict:
    """POST /api/results/front under the active campaign's budget."""
    from routers.results import _FrontRequest, post_front as _h
    from services.chat_tools import _campaign_gated

    body = _FrontRequest(
        levels=levels, co2_caps_t=co2_caps_t, lever=lever, mc_draws=mc_draws
    )
    return _campaign_gated(
        "front", lambda: _h(body), levels=list(levels), co2_caps_t=co2_caps_t
    )


def abort_multi_objective_front() -> dict:
    """POST /api/results/front/abort."""
    from routers.results import post_front_abort as _h

    return _h()


def apply_front_point(
    source: str,
    index: int,
    expected_revision: int,
    level: str,
    co2_cap: str,
    cost: float,
    currency: str,
    built: list,
) -> dict:
    """POST /api/results/front/apply for the point the card showed (GK A F2).

    The args are the row as get_multi_objective_front read it, so the card
    shows what is applied. Refused when the source is not the front study, or
    when the row read now differs from the args (a later run, or an index from
    another read); this check words the refusal, and the route repeats it
    under its lock with the revision compare and the edited-since check."""
    from routers.results import _FrontApplyRequest, get_front, post_front_apply as _h
    from services.adequacy.front_runner import FrontApplyExpect
    from services.adequacy import front_words as W

    if source != "front":
        raise HTTPException(422, W.APPLY_NOT_FRONT)
    bound = {
        "level": level,
        "co2_cap": co2_cap,
        "cost": cost,
        "currency": currency,
        "built": built,
    }
    record = get_front()
    if record and getattr(record, "status_code", None) != 204:
        rows = W.front_rows(record)
        row = rows[index] if isinstance(index, int) and 0 <= index < len(rows) else None
        changed = W.bound_row_changed(row, bound)
        if changed:
            raise HTTPException(
                409, f"{W.APPLY_ROW_CHANGED} (differs: {', '.join(changed)})"
            )
    try:
        # The route compares the row again under its lock (GK B C1): a run that
        # finishes between this read and the apply replaces the record.
        out = _h(
            _FrontApplyRequest(
                index=index,
                expected_revision=expected_revision,
                expect=FrontApplyExpect(**bound),
            )
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        words = W.apply_words(exc.status_code, detail)
        raise HTTPException(
            exc.status_code, f"{words} ({detail})" if words else detail
        ) from None
    return {**out, "label": f"#{out['applied'] + 1}"}


DISPATCHERS = {
    "get_multi_objective_front": get_multi_objective_front,
    "run_multi_objective_front": run_multi_objective_front,
    "abort_multi_objective_front": abort_multi_objective_front,
    "apply_front_point": apply_front_point,
}
