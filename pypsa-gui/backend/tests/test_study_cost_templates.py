"""What the study of each shipped template shows (.scratch/study-cost-lcoe/definition.md).

The study runs in process on the unedited template, as Guided starts it, without
the stages that read neither the cost nor the energy. The single-period figures
are master's before this definition; the staged ones are the present-value cost
over the present-value electricity.
"""

from __future__ import annotations

import pytest

from services.adequacy import old_study_costs
from tests.test_energy_hub_templates_e2e import _poll

STAGES = ["apply_pack", "ens_solve", "assemble"]
NAME = "Cost per MWh served (study)"

#: template: (study cost EUR, EUR/MWh served)
SITES = {
    "eh_datacenter": (49_382_975.22, 118.578637),
    "eh_microgrid": (3_473_806.33, 62.763988),
    "eh_datacenter_staged": (420_346_013.06, 105.183802),
    "eh_microgrid_staged": (35_534_151.34, 40.964534),
    "eh_site": (78_135_924.11, 82.883782),
}

#: template: (study cost EUR, served MWh on the charged weights, the cost per unit of product)
PRODUCT_SITES = {
    "eh_h2_hub": (7_608_648.51, 348_928.2146, "lcoh_eur_per_kg"),
    "eh_h2_hub_staged": (120_293_441.60, 4_501_725.425, "lcoh_eur_per_kg"),
    "eh_ammonia_staged": (115_678_227.73, 4_501_725.425, "lcoa_eur_per_t"),
    "eh_concentrator_staged": (174_552_238.65, 339_053.5337, None),
}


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


@pytest.fixture
def energy(monkeypatch) -> dict:
    """The study's own served electricity on the charged weights, product or not: the
    figure a product site leaves out would divide by it (GK A L5)."""
    from services.adequacy import solve_basis as SB

    got: dict = {}
    orig = SB.served_electricity_mwh

    def spy(n, captured):
        with monkeypatch.context() as m:
            m.setattr(SB, "product_loads", lambda _n: [])
            got["mwh"] = orig(n, captured)[0]
        return orig(n, captured)

    monkeypatch.setattr(SB, "served_electricity_mwh", spy)
    return got


def _headline(report: dict) -> dict:
    from services.reports.evidence import collect_evidence

    ev = collect_evidence(eh_report=report, study_report=None, worksheet=None)
    return dict(ev.tables["headline"].rows)


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", SITES)
def test_the_cost_per_mwh_of_a_site_that_only_uses_electricity(
    tid, client, tmp_projects_dir, session_state
):
    cost, per_mwh = SITES[tid]
    report = _study(client, tid)
    assert report["cost_at_target_eur"] == pytest.approx(cost, rel=1e-5)
    assert report["tea"]["lcoe_eur_per_mwh"] == pytest.approx(per_mwh, rel=1e-5)
    assert (report["tea"]["lcoe_status"], report["tea"]["lcoe_note"]) == ("ok", None)
    assert _unmet(client) == []
    # Saved before the correction, the same plan keeps the figure on one period only.
    old_study_costs.withhold({"eh_reference_design_report": report})
    kept = report["tea"]["lcoe_eur_per_mwh"] is not None
    assert kept is (report["period_basis"] == "single_period")


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", PRODUCT_SITES)
def test_a_product_site_leaves_the_cost_per_mwh_out_and_keeps_its_product_cost(
    tid, client, tmp_projects_dir, session_state, energy
):
    """Owner decision STUDY-LCOE-2."""
    cost, mwh, per_unit = PRODUCT_SITES[tid]
    report = _study(client, tid)
    assert report["cost_at_target_eur"] == pytest.approx(cost, rel=1e-5)
    assert energy["mwh"] == pytest.approx(mwh, rel=1e-5), energy["mwh"]
    tea = report["tea"]
    assert tea["lcoe_eur_per_mwh"] is None and tea["lcoe_status"] == "skipped"
    assert _headline(report)[NAME] == tea["lcoe_note"]
    assert tea["lcoe_note"].startswith("Left out: ")
    if per_unit is None:
        assert report["completeness"]["tea"] == "skipped"
        assert tea["lcoh_eur_per_kg"] is None and tea["lcoa_eur_per_t"] is None
    else:
        assert report["completeness"]["tea"] == "ok" and tea[per_unit] > 0
    # Left out by rule is no gap, so the review does not ask to establish it.
    ids = {f["id"] for f in client.get("/api/results/eh_review").json()["findings"]}
    assert "not_established_tea" not in ids
    slacks = {
        s["process_role"]: s["energy"]
        for s in report["sections"]["sizing"]["payload"]["product_slacks"] or []
    }
    if tid == "eh_ammonia_staged":  # h2 11: every year of each period, not one
        assert slacks["buy_in"] == pytest.approx(580_667.24, rel=1e-4)
    if tid == "eh_concentrator_staged":
        # The template's own shortfall, under 0.1 % of demand: said, not raised.
        assert [f["severity"] for f in _unmet(client)] == ["low"]
    else:
        assert _unmet(client) == []


@pytest.mark.live_solve
def test_a_staged_hub_that_cannot_make_its_hydrogen(
    client, tmp_projects_dir, session_state
):
    """h2 09 and 10. The electrolyser cut to 10 MW: the study cost was −3,725.7 m EUR,
    the shed taken off at every year's full value. It is 56,560,370 EUR, and the review
    names the hydrogen not delivered."""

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
    assert report["cost_at_target_eur"] == pytest.approx(56_560_370.0, rel=1e-5)
    (f,) = _unmet(client)
    assert f["severity"] == "high"
    assert f["evidence"]["unmet"] == pytest.approx(2_168_720.0, rel=1e-4)
    assert f["evidence"]["share"] == pytest.approx(0.6691, abs=1e-4)
