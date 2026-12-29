"""What the study of a shipped template says of its products (.scratch/study-cost-lcoe/definition.md).

The study runs in process, as Guided starts it, without the stages that read neither the
cost nor the energy. The costs per MWh are `test_hub_cost_per_mwh.py`'s.
"""

from __future__ import annotations

import pytest

from services import study_solve
from tests.test_energy_hub_templates_e2e import _poll

STAGES = ["apply_pack", "ens_solve", "assemble"]
PRODUCT_SITES = [
    "eh_h2_hub",
    "eh_h2_hub_staged",
    "eh_ammonia_staged",
    "eh_concentrator_staged",
]


def _study(client, tid: str, edit=None) -> dict:
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "p"})
    assert r.status_code == 200, r.text
    archetype = client.get("/api/projects/p/eh_template").json()[
        "recommended_archetype"
    ]
    if edit is not None:
        edit(client)
    r = client.post(
        "/api/results/eh_study", json={"archetype": archetype, "stages": STAGES}
    )
    assert r.status_code == 200, r.text
    assert _poll(client, "/api/results/eh_study")["status"] == "done"
    return client.get("/api/results/eh_reference_design").json()


def _unmet(client) -> list[dict]:
    return [
        f
        for f in client.get("/api/results/eh_review").json()["findings"]
        if f["id"].startswith("unmet_product")
    ]


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", PRODUCT_SITES)
def test_a_product_site_says_what_it_bought_in_and_left_short(
    tid, client, tmp_projects_dir, session_state
):
    report = _study(client, tid)
    slacks = {
        s["process_role"]: s["energy"]
        for s in report["sections"]["sizing"]["payload"]["product_slacks"] or []
    }
    if tid == "eh_ammonia_staged":  # h2 11: every year of each period, not one
        n = session_state(client)[study_solve.KEY]["network"]
        years = n.investment_period_weightings["years"]
        bought = n.generators_t.p["__buy_nh3"] * n.snapshot_weightings["generators"]
        assert bought.sum() > 0
        by_hand = sum(float(bought.loc[p].sum()) * years[p] for p in years.index)
        assert slacks["buy_in"] == pytest.approx(by_hand)
    if tid == "eh_concentrator_staged":
        # The template's own shortfall, under 0.1 % of demand: said, not raised.
        assert [f["severity"] for f in _unmet(client)] == ["low"]
    else:
        assert _unmet(client) == []


@pytest.mark.live_solve
def test_a_staged_hub_that_cannot_make_its_hydrogen(
    client, tmp_projects_dir, session_state
):
    """h2 09 and 10. The electrolyser cut to 10 MW: the study cost was −3,725.7 m EUR, the shed
    taken off at every year's full value. By hand, a period's shed costs its years at the real
    rate of its first year; the review names the hydrogen not delivered."""

    def cut(c):
        for link in c.get("/api/network/links").json():
            if "electrolyser" in link["name"]:
                p_nom = 10.0 if link["name"] == "electrolyser" else 0.001
                r = c.put(
                    f"/api/network/links/{link['name']}",
                    json={**link, "p_nom": p_nom, "p_nom_extendable": False},
                )
                assert r.status_code == 200, r.text

    report = _study(client, "eh_h2_hub_staged", cut)
    held = session_state(client)[study_solve.KEY]
    n, cfg = held["network"], held["cfg"]
    years = n.investment_period_weightings["years"]
    real = (1 + cfg.discount_rate) / (1 + cfg.inflation_rate) - 1
    shed = held["state"]["last_lost_load"]["lost_load_t"].sum(axis=1)
    mwh = shed * n.snapshot_weightings["objective"]
    penalty = cfg.voll * sum(
        float(mwh.loc[p].sum()) * years[p] / (1 + real) ** (p - years.index[0])
        for p in years.index
    )
    cost = report["cost_at_target_eur"]
    assert cost > 0 and cost == pytest.approx(held["objective"] - penalty, rel=1e-5)
    (f,) = _unmet(client)
    assert f["severity"] == "high"
    assert f["evidence"]["unmet"] == pytest.approx(2_168_720.0, rel=1e-4)
    assert f["evidence"]["share"] == pytest.approx(0.6691, abs=1e-4)
