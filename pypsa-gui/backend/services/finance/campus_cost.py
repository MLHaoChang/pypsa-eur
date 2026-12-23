"""The marks on the campus equipment's cost (owner decision MILP-FRESH-2),
in one wording for the report, the workbooks and the assistant. The page has
the same sentences (``financeModel.ts``; ``test_campus_cost_marks.py`` compares
them)."""

from __future__ import annotations

PRELIMINARY = "The cost of the campus equipment is preliminary: no finished joint optimisation confirms it."
INCOMPLETE = "The cost of the campus equipment is incomplete: it leaves out what the unmet needs would take."


def cost_marks(payload: dict | None) -> list[str]:
    """The sentences that go with a stored investment case's cost (its
    ``project`` payload). A case with campus equipment that does not say its
    cost is confirmed, an older one included, is preliminary."""
    payload = payload if isinstance(payload, dict) else {}
    study = (
        payload.get("campus_study")
        if isinstance(payload.get("campus_study"), dict)
        else {}
    )
    marks = (
        [PRELIMINARY]
        if payload.get("extra_assets") and study.get("preliminary") is not False
        else []
    )
    if study.get("unresolved") or "campus_needs_unresolved" in (
        payload.get("flags") or []
    ):
        marks.append(INCOMPLETE)
    return marks
