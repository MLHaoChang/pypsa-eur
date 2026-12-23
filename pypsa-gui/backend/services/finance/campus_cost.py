"""The marks on the campus equipment's cost (owner decision MILP-FRESH-2),
in one wording for the report, the workbooks and the assistant. The page has
the same sentences (``financeModel.ts``; ``test_campus_cost_marks.py`` compares
them)."""

from __future__ import annotations

PRELIMINARY = "The cost of the campus equipment is preliminary: no finished joint optimisation confirms it."
INCOMPLETE = "The cost of the campus equipment is incomplete: it leaves out what the unmet needs would take."
BOTH = (
    f"{INCOMPLETE} It is also preliminary: no finished joint optimisation confirms it."
)


def marks(preliminary: bool, incomplete: bool) -> list[str]:
    """The sentence for a cost with these marks, none or one."""
    if preliminary and incomplete:
        return [BOTH]
    return [PRELIMINARY] if preliminary else [INCOMPLETE] if incomplete else []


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
    flags = payload.get("flags")
    return marks(
        bool(payload.get("extra_assets")) and study.get("preliminary") is not False,
        bool(study.get("unresolved"))
        or (isinstance(flags, list) and "campus_needs_unresolved" in flags),
    )
