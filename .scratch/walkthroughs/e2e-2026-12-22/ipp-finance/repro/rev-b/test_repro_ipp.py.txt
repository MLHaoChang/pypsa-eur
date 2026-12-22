"""Run: cd pypsa-gui/backend && PYTHONPATH=. python -m pytest -p tests.conftest -p no:cacheprovider -s <this file>"""

import json

import pytest
from tests.test_business_case_routes import BC_URL, INPUTS_URL, _bc_poll
from tests.test_ic_sensitivity_e2e import SENS, _poll, _run_case, _solve, ipp  # noqa

IC = "/api/results/investment_case"


def fill(client):
    p = client.get(
        "/api/results/business_case/preset", params={"variant": "ipp_hybrid"}
    )
    print("preset", p.status_code, p.text[:300])
    from services.business_case import presets as P

    rows = []
    for ln in P.with_finance_indexation(
        P.preset("eh_ipp_hybrid", "ipp_hybrid", currency="EUR"), {"ppa": 0.02}
    ).lines:
        d = ln.model_dump(mode="json")
        if ln.kind == "revenue":
            d.update(price=10.0)
            if ln.category == "capacity_payment":
                d.update(derating=1.0)
            if ln.quantity_source == "typed":
                d.update(quantity=100.0)
        elif ln.kind == "capex":
            d.update(quantity=1.0, price=1000.0, life_years=ln.life_years or 10.0)
        elif ln.category == "insurance":
            d.update(quantity=0.01)
        else:
            d.update(price=5.0)
        rows.append(d)
    r = client.put(
        INPUTS_URL,
        json={
            "business_case": {
                "inputs": {"lines": rows},
                "break_even_line": "Guarantees of origin",
            }
        },
    )
    assert r.status_code == 200, r.text


def test_flow(ipp, session_ctx):
    client, report, root = ipp
    n = session_ctx(client).network
    w = n.snapshot_weightings.objective
    print("invest periods", list(n.investment_periods), "weights sum", w.sum())
    pay = report["sections"]["project"]["payload"]
    json.dump(
        report,
        open("/tmp/claude-0/s/235147101268/scratchpad/rev-b/ic_report.json", "w"),
        default=str,
        indent=1,
    )
    n.export_to_netcdf("/tmp/claude-0/s/235147101268/scratchpad/rev-b/ipp.nc")
    fill(client)
    r = client.post(BC_URL)
    assert r.status_code == 200, r.text
    b = _bc_poll(client)
    print("BC", b["status"], b.get("error"), b["staleness"])
    json.dump(
        b,
        open("/tmp/claude-0/s/235147101268/scratchpad/rev-b/bc_report.json", "w"),
        default=str,
        indent=1,
    )
    assert b["status"] == "done"
    # A: value edit that keeps the run
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["wind_farm"],
            "updates": {
                "capital_cost": float(n.generators.at["wind_farm", "capital_cost"]) * 2
            },
        },
    )
    print("edit", r.status_code, r.text[:200])
    ic = client.get(IC).json()["report"]
    bc = client.get(BC_URL).json()["staleness"]
    print("IC stale:", ic["stale"], ic["changed"])
    print("BC stale:", bc)
    from services import chat_tools

    c = chat_tools.get_business_case()
    print("chat BC", c.get("report"), c.get("verdict"))


@pytest.mark.parametrize(
    "field,comp,name,val",
    [
        ("marginal_cost", "Generator", "wind_farm", 3.0),
        ("p_nom_max", "Generator", "wind_farm", 7.0),
    ],
)
def test_kept(ipp, session_ctx, field, comp, name, val):
    client, report, root = ipp
    fill(client)
    assert client.post(BC_URL).status_code == 200
    assert _bc_poll(client)["status"] == "done"
    r = client.patch(
        "/api/network/_bulk",
        json={"component_class": comp, "names": [name], "updates": {field: val}},
    )
    assert r.status_code == 200, r.text
    ic = client.get(IC).json()["report"]
    bc = client.get(BC_URL).json()["staleness"]
    print(field, "IC:", ic["stale"], ic["changed"], "| BC:", bc)
    from services import chat_tools

    c = chat_tools.get_business_case()
    print("chat BC", c.get("report"), "verdict" in c, str(c)[:200])
