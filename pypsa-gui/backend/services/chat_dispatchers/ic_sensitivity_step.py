"""
Live-voice 24: the dispatcher for run_investment_sensitivity_step.

A thin wrapper over `services.ic_sensitivity.queue_step`. The acting user
comes from the server, never from the model; the loop re-checks the approved
card's binding before this runs and hands the card over (`card_scope`), and
`queue_step` checks it once more under the record lock. Schema:
`harness/catalogue_tools/ic_sensitivity_step.py`.
"""

from __future__ import annotations


def run_investment_sensitivity_step(**args) -> dict:
    """Queue one driver step on the saved project; refusals are typed."""
    import uuid

    from services import ic_sensitivity
    from services.chat_tools import acting_user_id

    # The acting user is bound as a string; the queue's column takes a UUID
    # (live-voice 24 PR-B: the experiment e2e found the real queue refusing it).
    actor = acting_user_id()
    return ic_sensitivity.queue_step(
        args, user_id=uuid.UUID(actor) if actor is not None else None
    )


DISPATCHERS = {
    "run_investment_sensitivity_step": run_investment_sensitivity_step,
}

# It writes the project folder (the step's run evidence) and queues a job on
# the saved project: the edit lock gates it like the panel's POST.
LOCK_GATED = frozenset({"run_investment_sensitivity_step"})
