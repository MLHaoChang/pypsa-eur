"""Which step before a cost edit makes the investment case accept the pre-edit dispatch?"""

import sys

sys.path.insert(0, "/tmp/claude-0/s/235147101268/scratchpad/rev-d")
import pytest
from test_tools import call, poll
from tests.test_ic_sensitivity_e2e import ipp  # noqa


@pytest.mark.parametrize(
    "pre", ["none", "finance", "solver_noop", "card", "card_route"]
)
def test_a(ipp, session_ctx, seeded_identity, pre):
    client, report, root = ipp
    from harness import edit_card as E
    from services import chat_tools as T
    from services.dispatch_status import edit_kept
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    n = session_ctx(client).network
    a = dict(
        component_class="Generator",
        name="wind_farm",
        technology="onwind",
        projection_year=2030,
        confirm=["money_year"],
    )
    print(
        "ZZ",
        pre,
        "p_nom_opt before",
        n.generators.at["wind_farm", "p_nom_opt"],
        n.storage_units.at["bess", "p_nom_opt"],
    )
    if pre == "finance":
        f = client.get("/api/simulation/finance").json()
        x = dict(f["finance"])
        x["wacc_nominal"] = 0.075
        T.set_finance_inputs(f["digest"], x)
    if pre == "solver_noop":
        T.update_solver_config({"discont_rate": 0.03})
    if pre in ("card", "card_route"):
        E.preview("apply_library_reference", a)
    if pre == "card_route":
        g = [
            x
            for x in client.get("/api/network/generators").json()
            if x["name"] == "wind_farm"
        ][0]
        g["overnight_cost"] = 1146644.9
        client.put("/api/network/generators/wind_farm", json=g)
    else:
        T.apply_library_reference(**a)
    m = session_ctx(client).network
    print(
        "ZZ",
        pre,
        "same net",
        m is n,
        "p_nom_opt after",
        m.generators.at["wind_farm", "p_nom_opt"],
        "kept",
        edit_kept(m),
        "kept_stale",
        runs.kept_run_stale(),
        "kept",
        edit_kept(m),
    )
    print("ZZ", pre, "TOOL run", str(call(T.run_investment_case))[:160])
    poll(client)
    g = T.get_investment_case()
    print("ZZ", pre, g["run"], g["report"], g["headlines"]["project_post_tax_irr"])
