# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC template coherence 19b: the GPU-cloud preset fills its cost cells (GK B (96) C8, C9).

The Facility MW and the IT-hardware count are linked to the site's IT load
(`linked:it_mw_added@1`, `linked:gpus_added@1`), and the IT hardware price is the
defaults-pack row `dc-business-case.it_hardware.overnight`, assumed. Both apply paths
(the route the card reads, and the chat apply) fill them, and on a fresh DC hub the user
types only the GPU-hours price to reach a project NPV."""

from __future__ import annotations

import dataclasses
import math

import pytest

from services import chat_tools
from tests.test_business_case_chat_tools import _digest
from tests.test_business_case_chat_tools import bc as _bc_fixture
from tests.test_business_case_dc_it_outputs import _dc_project
from tests.test_business_case_options import OPTIONS_URL
from tests.test_business_case_routes import BC_URL, PRESET_URL, _bc_poll, _put
from tests.test_investment_case_routes import STUDY_URL as IC_URL
from tests.test_investment_case_routes import _fake_build, _poll, _put_fin, _s2_inputs

bc = _bc_fixture
INPUTS_URL = "/api/results/business_case/inputs"
STAMP = (
    "generic_defaults@2026-12-13:sha256:"
    "5358a9834444211515fc5e40a19d9ac0a50d57b5e85b986a0ec155b2cc2298a3"
)


@pytest.fixture
def template(monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_active_template_meta", lambda: {"id": "eh_datacenter"})


def _by_name(cfg: dict) -> dict:
    return {ln["name"]: ln for ln in cfg["inputs"]["lines"]}


def _assert_cells(cfg: dict) -> None:
    """The cells 19b fills, each with its exact value (C8)."""
    lines = _by_name(cfg)
    fac, it = lines["Facility, shell and M&E"], lines["IT hardware"]
    assert (fac["quantity_source"], fac["unit"], fac.get("quantity")) == (
        "linked:it_mw_added@1",
        "MW",
        None,
    )
    assert (it["quantity_source"], it["unit"], it.get("quantity")) == (
        "linked:gpus_added@1",
        "unit",
        None,
    )
    assert it["price"] == 35402.0 and it["money_year"] == 2026
    a = it["assumed"]["price"]
    assert (a["key"], a["value"], a["unit"], a["status"], a["pack"]) == (
        "dc-business-case.it_hardware.overnight",
        35402.0,
        "EUR/unit",
        "assumed",
        STAMP,
    )
    assert (a["source_year"], a["range_low"], a["range_high"]) == (
        2026,
        35402.0,
        51153.7,
    )
    assert a["source"].startswith("assumed; Exxact Corporation")
    # The Facility price is the pack's as before, now stamped with the new pack.
    assert fac["price"] == 9469000.0 and fac["assumed"]["price"]["pack"] == STAMP
    # Staff and Network and bandwidth have no public per-kW source, so the preset
    # leaves them out and offers them as rows to add (owner decision DCCOH19B-Q7-1).
    assert not {"Staff", "Network and bandwidth"} & set(lines)


@pytest.mark.parametrize("template_id", ["eh_datacenter", "eh_datacenter_staged"])
def test_q7_staff_and_network_are_offered_rows_without_a_price(template_id):
    from services.business_case import presets

    labels = ["Staff", "Network and bandwidth"]
    assert set(labels) <= set(presets.offered_labels(template_id))
    lines = presets.offered_case(template_id, labels, currency="EUR").lines
    assert [
        (ln.name, ln.kind, ln.unit, ln.quantity_source, ln.price) for ln in lines
    ] == [
        ("Staff", "opex", "kW_month", "linked:contracted_it_kw@1", None),
        (
            "Network and bandwidth",
            "opex",
            "kW_month",
            "linked:contracted_it_kw@1",
            None,
        ),
    ]


@pytest.fixture
def eur(bc):
    """The case in EUR, the fresh DC hub's currency (`eh_templates._dc_finance`): the
    pack rows are in EUR, and a row in another currency is skipped, never converted."""
    import routers.simulation as SIM

    from tests.test_business_case_chat_tools import _finance

    tag = SIM.get_finance()["digest"]
    fin = SIM.FinanceIn(finance={**_finance(), "currency": "EUR"})
    assert SIM.put_finance(fin, if_match=tag)
    return bc


def test_c8_the_route_fills_the_cells(client, eur, template):
    r = client.get(PRESET_URL, params={"variant": "gpu_cloud"})
    assert r.status_code == 200, r.text
    _assert_cells(r.json()["business_case"])


def test_c8_the_chat_apply_fills_the_cells(eur, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    _assert_cells(chat_tools.get_business_case(detail="inputs")["business_case"])


def _only_the_gpu_hours_price(cfg: dict) -> dict:
    lines = _by_name(cfg)
    assert lines["GPU-hours"].get("price") is None
    lines["GPU-hours"]["price"] = 3.0
    return cfg


def test_c9_a_fresh_dc_hub_runs_on_the_gpu_hours_price_alone(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network
):
    _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_datacenter", {}
    )
    # The investment case is the s2 fixture's, in EUR, the fresh DC hub's currency
    # (`eh_templates._dc_finance`); the IC build needs the solve route's value flows,
    # which this fixture does not run. The preset, options and business-case routes
    # below are the real ones; the full-mode journey runs the whole chain.
    from project_templates.eh_templates import TAX_DEFAULT
    from tests.fixtures.investment_case.sam import sam_case as S

    # The hub's own tax pack (`eh_templates.TAX_DEFAULT`), with the fixture's PV on
    # the class the hub gives solar (AfA 20 years) and no debt (the s2 sculpted loan
    # does not establish on this case), so the post-tax project NPV establishes.
    over = {**TAX_DEFAULT, "depreciation_class_by_asset": {"pv": "afa_20"}, "debt": []}

    def eur_case():
        case = S.to_finance_case("s2")
        return dataclasses.replace(
            case,
            inputs=case.inputs.model_copy(update={"currency": "EUR", **over}),
        )

    _fake_build(monkeypatch, case_fn=eur_case)
    fin = {**_s2_inputs(), "currency": "EUR", **over}
    assert _put_fin(client, fin).status_code == 200
    r = client.post(IC_URL, json={})
    assert r.status_code == 200, r.text
    ic = _poll(client)
    assert ic["status"] == "done", {k: ic.get(k) for k in ("error", "error_code")}

    r = client.get(PRESET_URL, params={"variant": "gpu_cloud"})
    assert r.status_code == 200, r.text
    cfg = _only_the_gpu_hours_price(r.json()["business_case"])
    _assert_cells(cfg)
    r = _put(client, cfg)
    assert r.status_code == 200, r.text
    assert client.get(OPTIONS_URL).json()["refusals"] == []
    assert client.post(BC_URL).status_code == 200
    out = _bc_poll(client)
    assert out["status"] == "done", {
        k: out.get(k) for k in ("error", "error_code", "refusal", "message")
    }
    report = out["report"]
    for name in ("Facility, shell and M&E", "IT hardware", "GPU-hours"):
        assert report["outputs"][name]["status"] == "ok", report["outputs"][name]
    npv = report["kpis"]["project_npv"]["value"]
    assert npv is not None and math.isfinite(npv)
