"""Forced interleaving: two header polls during one chat `apply_library_reference` (bump before / bump_inputs after, as harness/loop.py)."""

import sys

sys.path.insert(0, "/tmp/claude-0/s/235147101268/scratchpad/rev-d")
import pytest
from test_tools import call, poll
from tests.test_ic_sensitivity_e2e import ipp  # noqa


@pytest.mark.parametrize("polls", [False, True])
def test_a(ipp, session_ctx, seeded_identity, polls, monkeypatch):
    client, report, root = ipp
    from harness import edit_card as E
    from harness.loop import _bump_inputs_after
    from services import chat_tools as T
    from services import dirty_state
    from services.dispatch_status import edit_kept
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    ctx = session_ctx(client)
    a = dict(
        component_class="Generator",
        name="wind_farm",
        technology="onwind",
        projection_year=2030,
        confirm=["money_year"],
    )
    E.preview("apply_library_reference", a)  # the card

    def hit():
        # any results GET the open page sends (they gate on kept_run_stale)
        for u in (
            "/api/results/investment_case",
            "/api/results/statistics",
            "/api/results/cost_breakdown",
            "/api/results/dispatch",
        ):
            print(
                "ZZ  poll", u, client.get(u).status_code, "kept", edit_kept(ctx.network)
            )

    real = E.receipt
    if polls:
        monkeypatch.setattr(E, "receipt", lambda *x, **k: (hit(), real(*x, **k))[1])
    dirty_state.bump_revision(ctx)
    if polls:
        hit()
    _bump_inputs_after(T.apply_library_reference, ctx)(**a)
    print(
        "ZZ",
        polls,
        "kept",
        edit_kept(ctx.network),
        "stale",
        runs.kept_run_stale(),
        "dispatch",
        client.get("/api/simulation/status").json()["dispatch"],
    )
    print("ZZ", polls, "run", str(call(T.run_investment_case))[:150])
    poll(client)
    g = T.get_investment_case()
    print(
        "ZZ",
        polls,
        g["report"],
        g["headlines"]["project_post_tax_irr"],
        g["headlines"]["project_post_tax_npv_at_wacc"],
    )
