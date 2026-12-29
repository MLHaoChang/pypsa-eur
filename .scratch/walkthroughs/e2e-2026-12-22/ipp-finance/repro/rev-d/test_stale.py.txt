"""After a cost edit: does the investment case say 'stale' / refuse, by route and by tool?"""

from tests.test_ic_sensitivity_e2e import ipp  # noqa
import pytest
import sys

sys.path.insert(0, "/tmp/claude-0/s/235147101268/scratchpad/rev-d")
from test_tools import call, poll


@pytest.mark.parametrize("path", ["put", "route_ref", "tool_ref", "tool_edit"])
def test_a(ipp, session_ctx, seeded_identity, path):
    client, report, root = ipp
    from services import chat_tools as T
    from services.pypsa_service import PyPSAService as P

    P._request_ctx.set(session_ctx(client))
    T.set_acting_user(seeded_identity["user_id"])
    a = dict(
        component_class="Generator",
        name="wind_farm",
        technology="onwind",
        projection_year=2030,
        confirm=["money_year"],
    )
    if path == "put":
        g = [
            x
            for x in client.get("/api/network/generators").json()
            if x["name"] == "wind_farm"
        ][0]
        g["overnight_cost"] = 1146644.9
        r = client.put("/api/network/generators/wind_farm", json=g)
        print("ZZ put", r.status_code, r.text[:100])
    elif path == "route_ref":
        d = client.post("/api/library_reference/preview", json=a).json()["card"][
            "digest"
        ]
        r = client.post("/api/network/library_reference/apply", json={**a, "digest": d})
        print("ZZ", r.status_code)
    elif path == "tool_ref":
        T.apply_library_reference(**a)
    else:
        print(
            "ZZ",
            str(
                call(
                    T.update_component,
                    "Generator",
                    "wind_farm",
                    {"overnight_cost": 1146644.9},
                )
            )[:200],
        )
    g = T.get_investment_case()
    s = client.get("/api/simulation/status").json()
    print(
        "ZZ",
        path,
        "report",
        g["report"],
        "dispatch",
        s.get("dispatch"),
        {k: v for k, v in s.items() if "stale" in k},
    )
    r = client.post("/api/results/investment_case", json={})
    print("ZZ", path, "POST case", r.status_code, r.text[:300])
    p = poll(client)
    g = T.get_investment_case()
    print("ZZ", path, g["run"], g["report"], g["headlines"]["equity_post_tax_irr"])
    print(
        "ZZ",
        path,
        "solve_ppa",
        str(call(T.solve_ppa_price, 0.08, 25, "ppa_wind"))[:300],
    )
