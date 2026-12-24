"""Edit a cost, put the original value back, run the investment case WITHOUT a solve."""

import sys

sys.path.insert(0, "/tmp/claude-0/s/235147101268/scratchpad/rev-d")
import pytest
from test_tools import poll
from tests.test_ic_sensitivity_e2e import ipp  # noqa


@pytest.mark.parametrize("path", ["http", "tool"])
def test_a(ipp, session_ctx, seeded_identity, path):
    client, report, root = ipp
    from services import chat_tools as T
    from services import dirty_state
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    ctx = session_ctx(client)
    n = ctx.network
    old = float(n.generators.at["wind_farm", "overnight_cost"])

    def edit(v):
        if path == "http":
            r = client.put(
                "/api/network/generators/wind_farm",
                json={"name": "wind_farm", "bus": "poi", "overnight_cost": v},
            )
            assert r.status_code == 200, r.text
        else:
            T.update_component("Generator", "wind_farm", {"overnight_cost": v})
            dirty_state.bump_revision(ctx)  # as harness/loop.py does
        print(
            "ZZ",
            path,
            v,
            "p_nom_opt",
            ctx.network.generators.at["wind_farm", "p_nom_opt"],
        )
        r = client.post("/api/results/investment_case", json={})
        print("ZZ", path, "case", r.status_code, r.text[:110])
        poll(client)
        g = T.get_investment_case()
        print(
            "ZZ",
            path,
            g["report"],
            {
                k: g["headlines"][k]
                for k in ("project_post_tax_irr", "project_post_tax_npv_at_wacc")
            },
        )
        s = client.get("/api/results/statistics")
        print("ZZ", path, "stats", s.status_code)

    g = T.get_investment_case()
    print(
        "ZZ base",
        g["headlines"]["project_post_tax_irr"],
        g["headlines"]["project_post_tax_npv_at_wacc"],
    )
    edit(1146644.9)
    edit(old)
