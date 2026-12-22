"""Tool run_investment_case / run_business_case after a tool cost edit (no re-solve), vs the route."""

import sys

sys.path.insert(0, "/tmp/claude-0/s/235147101268/scratchpad/rev-d")
from tests.test_ic_sensitivity_e2e import ipp  # noqa
from test_tools import poll, call


def test_a(ipp, session_ctx, seeded_identity):
    client, report, root = ipp
    from services import chat_tools as T
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    n = session_ctx(client).network
    print("ZZ old capex", n.generators.at["wind_farm", "overnight_cost"])
    T.apply_library_reference(
        component_class="Generator",
        name="wind_farm",
        technology="onwind",
        projection_year=2030,
        confirm=["money_year"],
    )
    print(
        "ZZ new capex",
        n.generators.at["wind_farm", "overnight_cost"],
        "p_nom_opt",
        n.generators.at["wind_farm", "p_nom_opt"],
    )
    print(
        "ZZ kept_run_stale",
        runs.kept_run_stale(),
        "dispatch",
        client.get("/api/simulation/status").json()["dispatch"],
    )
    print("ZZ TOOL solve_ppa", str(call(T.solve_ppa_price, 0.08, 25, "ppa_wind"))[:200])
    print("ZZ TOOL run", str(call(T.run_investment_case))[:300])
    poll(client)
    g = T.get_investment_case()
    print("ZZ", g["run"], g["report"], g["headlines"])
    print("ZZ ROUTE", client.post("/api/results/investment_case", json={}).text[:200])
    print("ZZ TOOL bc", str(call(T.run_business_case))[:300])
