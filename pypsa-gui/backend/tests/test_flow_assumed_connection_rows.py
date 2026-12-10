# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Coherence 07: Guided section 3 says each connection input once. The connection limit per period is the
energization schedule (its row shows the values, so the assumed notice carries none), and the import
efficiency is the one losses row (the ledger's "PoC and transformer losses" is the same input)."""

import json
import pathlib

from services import flow_service

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "project_templates"


def _items():
    t = json.loads(
        (TEMPLATES / "eh_datacenter_staged" / "eh_template.json").read_text()
    )
    return flow_service._assumed_items(t)


def test_the_losses_are_one_assumed_row():
    messages = [i["message"] for i in _items()]
    assert not any(m.startswith("PoC and transformer losses") for m in messages)
    assert sum(m.startswith("Import efficiency") for m in messages) == 1


def test_the_schedule_notice_repeats_no_connection_limit_value():
    notice = [
        i["message"]
        for i in _items()
        if i["message"].startswith("Connection limit per period")
    ]
    assert len(notice) == 1
    assert "MW" not in notice[0] and "2027" not in notice[0]
    assert not any(i["message"].startswith("Energization schedule") for i in _items())


# ── the design line checks each period against its own limit (coherence 07, S19) ──
from services.reports import evidence as E  # noqa: E402

STAGED = {
    "grid_connection_mw": 55.0,
    "grid_connection_by_period": {"2027": 15.0, "2035": 55.0},
    "grid_import_peak_mw": 40.0,
    "grid_import_peak_by_period": {"2027": 12.0, "2035": 40.0},
    "connection_check": "within",
    "grid_connection_breaches": [],
}


def test_each_period_is_read_against_its_own_limit():
    assert E._connection_cell(STAGED) == (
        "2027: peak import 12.0 MW of 15.0 MW · 2035: peak import 40.0 MW of 55.0 MW"
        " · within each period's limit"
    )


def test_a_period_over_its_own_limit_is_named_with_its_figures():
    p = {
        **STAGED,
        "connection_check": "exceeds",
        "grid_import_peak_by_period": {"2027": 20.0, "2035": 40.0},
        "grid_import_peak_mw": 40.0,
        "grid_connection_breaches": [
            {"period": "2027", "at": "hour 5", "margin_mw": 5.0}
        ],
    }
    cell = E._connection_cell(p)
    assert cell.startswith(
        "2027: peak import 20.0 MW of 15.0 MW · 2035: peak import 40.0 MW of 55.0 MW"
    )
    assert "2027" in cell.split("2035")[1] and "exceeds" in cell
