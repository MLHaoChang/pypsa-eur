# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""RELIABILITY-NETWORK-1, step 1, on the real routes, with a project whose
results master wrote before the text existed.

``fixtures/reliability_network_master`` is a hub behind one grid connection,
with one must-stay-on load behind one feeder: master ran its reliability study
and saved it. The numbers below are what master itself gives for that folder."""

from __future__ import annotations

import hashlib
import io
import json
import pathlib
import shutil

import pytest
from openpyxl import load_workbook

from tests.conftest import build_network

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "reliability_network_master"
NAME = "rel-master"
MASTER_MC = "86567b5e053539cc8c076688cb14e05539bf16c4d2fdcdb18b2b23f350c29d87"
MASTER_KEY = "6c60edf848dcfb88a6e4a77ea2ada21290d5516dffb84be036fa02d594156568"
MASTER_EVIDENCE = "57d4be55bf6fc164b3e27272a7d854c40288738b23a9f432f52ccdddb68d7185"

NO_FLOW = (
    "No load flow is run for the outages, so hours lost because a line, cable or "
    "transformer overloads, or a voltage leaves its limits, are not counted."
)
GRID = "Outages of the grid connection are included."
OTHER = "Outages of other lines, cables and transformers are not counted."
FEEDER = "Outages of the feeder to a must-stay-on load are included."
CERTIFICATE = f"{NO_FLOW} {GRID} {FEEDER} {OTHER}"
SCREENING = f"{NO_FLOW} Outages of lines, cables and transformers are not counted."
ROWS = (
    f"Class A rows: {NO_FLOW} {GRID} {OTHER} Class B rows: Each outage is solved "
    "again. Voltages and reactive power are not checked."
)
FMECA = (
    "Only outages of the parts listed in this FMECA are counted. No load flow is run, "
    "so hours lost because a line, cable or transformer overloads, or a voltage leaves "
    "its limits, are not counted."
)


@pytest.fixture
def opened(client, install_network, project_storage_dir):
    install_network(build_network(), name=NAME)
    r = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    folder = project_storage_dir(NAME)
    for f in FIXTURE.iterdir():
        shutil.copy(f, folder / f.name)
    from tests.test_activate import _evict_from_registry

    install_network(build_network(), name="other")
    _evict_from_registry(NAME)
    r = client.post(f"/api/projects/{NAME}/activate")
    assert r.status_code == 200, r.text
    return client


def _numbers():
    import pypsa

    from services.adequacy import elcc, link_supply
    from services.adequacy.mc import mc_adequacy

    inputs = link_supply.sampled_fleet(pypsa.Network(FIXTURE / "network.nc"))
    run = dict(draws=100, seed=3, cov_target=0.05, max_draws=200, batch=50)
    result = json.dumps(mc_adequacy(inputs, **run), sort_keys=True, default=repr)
    return hashlib.sha256(result.encode()).hexdigest(), elcc.baseline_key(inputs, **run)


def test_the_monte_carlo_figures_and_their_key_are_masters():
    assert _numbers() == (MASTER_MC, MASTER_KEY)


def test_a_report_made_on_master_stays_current(opened):
    r = opened.get(f"/api/projects/{NAME}/reports/evidence_hash")
    assert r.json()["evidence_hash"] == MASTER_EVIDENCE


def test_the_study_shows_it(opened):
    for url in ("/api/results/eh_study", "/api/results/eh_reference_design"):
        body = opened.get(url).json()
        sections = body.get("report", body)["sections"]
        cert = sections["certification"]["payload"]
        assert cert["network_note"] == CERTIFICATE
        assert cert["network_note_short"] == (
            "Internal cables and transformers are not checked for overload during outages."
        )
        assert sections["fmea_top"]["payload"]["network_note_by_class"] == ROWS


def test_the_workbook_says_it_once_under_each_table(opened):
    r = opened.get(
        "/api/results/workbook.xlsx", params={"all": "true", "stored": "true"}
    )
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content))["FMEA"]
    said = {
        c.value: c for (c,) in ws.iter_rows(max_col=1) if "load flow" in str(c.value)
    }
    assert list(said) == [ROWS, FMECA]
    assert all(c.alignment.wrap_text for c in said.values())
    above = ws.cell(row=said[ROWS].row - 1, column=2).value
    assert str(above).endswith(":forced_outage")


def test_the_fmeca_download_says_it(opened):
    r = opened.get("/api/results/fmeca.xlsx")
    assert r.status_code == 200, r.text
    about = load_workbook(io.BytesIO(r.content))["About"]
    assert dict(about.iter_rows(values_only=True))["Internal network"] == FMECA


def test_the_report_and_its_file_say_it(opened):
    r = opened.post(f"/api/projects/{NAME}/reports", json={})
    assert r.status_code == 200, r.text
    sections = {s["section_id"]: s for s in r.json()["document"]["sections"]}

    def lines(section_id):
        return [b.get("text") for b in sections[section_id]["blocks"]]

    assert lines("certification").count(CERTIFICATE) == 1
    assert lines("fmea_top").count(ROWS) == 1
    assert sum(CERTIFICATE in str(t) for t in lines("executive_summary")) == 1
    r = opened.post(
        f"/api/projects/{NAME}/reports/{r.json()['report_id']}/export",
        json={"format": "docx"},
    )
    assert r.status_code == 200, r.text
    r = opened.get(f"/api/projects/{NAME}/uploads/{r.json()['file_id']}/blob")
    assert r.status_code == 200, r.text
    from docx import Document

    text = "\n".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)
    assert CERTIFICATE in text


def test_the_chat_reads_it(opened, bound_ctx):
    from services import chat_tools

    with bound_ctx(opened):
        study = chat_tools.get_adequacy_results("eh_study")
        lines = chat_tools.build_study_report()["required_disclosures"]
    assert CERTIFICATE in json.dumps(study)
    assert f"COPT screening: {SCREENING}" in lines
