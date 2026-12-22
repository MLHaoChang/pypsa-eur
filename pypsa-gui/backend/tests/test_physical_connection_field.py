# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A Link's `physical_connection` through the API (integrated design, issue 24): links with the same text are one
cable or transformer to the campus studies. The studies' own tests are tests/gridspine/test_one_connection.py.
"""

from __future__ import annotations

import pypsa

from gridspine.producers.campus import PHYSICAL_CONNECTION
from services.asset_schema import fields as F
from tests.test_process_harmonic_fields import _row


def _net():
    n = pypsa.Network()
    for bus in ("grid", "site"):
        n.add("Bus", bus, v_nom=110.0)
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=20.0)
    return n


EXPORT = {"name": "grid_export", "bus0": "site", "bus1": "grid", "p_nom": 70.0}


def test_it_is_an_editable_text_that_can_be_emptied():
    spec = {f.key: f for f in F.fields_for("Link")}[PHYSICAL_CONNECTION]
    assert (spec.kind, spec.blank, spec.derived, spec.reveal_when) == (
        "text",
        "empty",
        False,
        None,
    )
    assert (
        spec.label == "Physical connection"
    )  # the name the draft's and the outage check's notes send the user to


def test_it_round_trips_through_create_edit_and_emptying(client, install_network):
    n = _net()
    install_network(n)
    r = client.post(
        "/api/network/links", json={**EXPORT, PHYSICAL_CONNECTION: "cable 1"}
    )
    assert r.status_code == 201, r.text
    assert n.links[PHYSICAL_CONNECTION].fillna("").to_dict() == {
        "grid_import": "",
        "grid_export": "cable 1",
    }
    first = _row(client, "grid_export")
    for text in ("cable 2", ""):
        r = client.put(
            "/api/network/links/grid_export", json={**first, PHYSICAL_CONNECTION: text}
        )
        assert r.status_code == 200, r.text
        assert n.links.at["grid_export", PHYSICAL_CONNECTION] == text


def test_a_link_that_states_none_gets_no_column(client, install_network):
    n = _net()
    install_network(n)
    assert client.post("/api/network/links", json=EXPORT).status_code == 201
    assert PHYSICAL_CONNECTION not in n.links.columns
