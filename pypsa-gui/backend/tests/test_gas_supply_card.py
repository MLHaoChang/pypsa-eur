# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One answer for the site's gas supply (E4-42): what the card reads and writes."""

from __future__ import annotations

import pytest


def _site(client):
    for bus in ("hub", "second"):
        client.post(
            "/api/network/buses",
            json={
                "name": bus,
                "carrier": "AC",
                "v_nom": 20.0,
                # The mark of a site: without it, machines at two buses share no gas line.
                "eh_poc": bus == "hub",
            },
        )
    for name, bus in (("engine_1", "hub"), ("engine_2", "second")):
        r = client.post(
            "/api/network/generators",
            json={"name": name, "bus": bus, "carrier": "gas", "p_nom": 1.0},
        )
        assert r.status_code in (200, 201), r.text


def _get(client):
    r = client.get("/api/network/gas_supply")
    assert r.status_code == 200, r.text
    return r.json()


def _put(client, **body):
    return client.put("/api/network/gas_supply", json=body)


def test_nothing_is_stated_at_first(client):
    _site(client)
    got = _get(client)
    assert got["machines"] == ["engine_1", "engine_2"] and got["mixed"] == []
    assert (got["country"], got["can_be_cut"], got["outages_per_year"]) == (
        "",
        "",
        None,
    )
    assert got["bad"]["failures_per_year"] * got["bad"][
        "repair_hours"
    ] == pytest.approx(0.56 * 16.5 + 4 / 60)
    assert got["country_has_figure"] is False


def test_an_answer_is_written_on_every_bus_of_the_site_and_leaves_the_rest(client):
    _site(client)
    assert _put(client, country="de", can_be_cut="no").status_code == 200
    got = _get(client)
    assert (got["country"], got["can_be_cut"], got["country_has_figure"]) == (
        "DE",
        "no",
        True,
    )
    buses = {b["name"]: b for b in client.get("/api/network/buses").json()}
    assert all(b["country"] == "DE" and b["v_nom"] == 20.0 for b in buses.values())
    _put(client, country="")
    got = _get(client)
    assert (got["country"], got["can_be_cut"]) == ("", "no")


def test_own_figures_replace_the_country_and_can_be_taken_back(client):
    _site(client)
    got = _put(client, outages_per_year=2, outage_hours=5).json()
    assert got["good"] is None and got["bad"]["failures_per_year"] == 2
    got = _put(client, outages_per_year=None, outage_hours=None).json()
    assert got["good"] is not None and got["outages_per_year"] is None


def test_buses_that_differ_show_no_value(client):
    _site(client)
    client.put("/api/network/buses/hub", json={"name": "hub", "country": "DE"})
    client.put("/api/network/buses/second", json={"name": "second", "country": "NL"})
    got = _get(client)
    assert got["country"] is None and got["mixed"] == ["country"]


@pytest.mark.parametrize(
    "body",
    [
        {"country": "Germany"},
        {"can_be_cut": "maybe"},
        {"outages_per_year": -1},
        {"outage_hours": 0},
        {"x": 1},
    ],
)
def test_a_value_that_means_nothing_is_refused(client, body):
    _site(client)
    assert _put(client, **body).status_code == 422


def test_a_record_that_leaves_no_hour_with_gas_is_refused_and_writes_nothing(client):
    _site(client)
    assert _put(client, outages_per_year=2, outage_hours=5).status_code == 200
    before = client.get("/api/network/buses").json()
    r = _put(client, country="DE", outages_per_year=100, outage_hours=100)
    assert r.status_code == 422 and "no hour of the year with gas" in r.text
    # One number alone is judged with the stored other one: 2 x 8,000 h.
    assert _put(client, outage_hours=8000).status_code == 422
    assert client.get("/api/network/buses").json() == before


def test_such_a_record_set_on_the_buses_leaves_the_card_open_to_correct_it(client):
    _site(client)
    for bus in ("hub", "second"):
        for field, value in (("gas_outages_per_year", 400), ("gas_outage_hours", 24)):
            r = client.put(f"/api/network/buses/{bus}", json={"name": bus, field: value})  # fmt: skip
            assert r.status_code == 200, r.text
    got = _get(client)
    assert (got["outages_per_year"], got["outage_hours"]) == (400, 24)
    assert "leaves no hour of the year with gas" in got["problem"]
    assert got["good"] is not None  # the country's figures count instead
    assert _put(client, country="DE").status_code == 200  # other answers can be saved
    got = _put(client, outages_per_year=1, outage_hours=24).json()
    assert got["problem"] is None and got["good"] is None
