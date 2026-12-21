"""M1e: every write path that can set the mix's technology label
(``mix.TECHNOLOGY``) runs the same allowed-set check — PUT update_component
and PATCH /_bulk (the chat tools route through these two).
"""

from __future__ import annotations

import pytest

from services.study_chain.mix import TECHNOLOGY, TECHNOLOGY_CLASS
from tests.conftest import build_network

BULK = "/api/network/_bulk"
PUT = "/api/network/generators/gas"


@pytest.fixture
def net(install_network):
    n = build_network()
    n.generators[TECHNOLOGY] = ""
    n.generators.loc["gas", TECHNOLOGY] = "scgt"
    install_network(n)
    return n


def _put(client, value):
    return client.put(PUT, json={"name": "gas", "bus": "B1", TECHNOLOGY: value})


def _bulk(client, value, *, row_form=False):
    if row_form:
        body = {
            "component_class": "Generator",
            "rows": [{"name": "gas", "updates": {TECHNOLOGY: value}}],
        }
    else:
        body = {
            "component_class": "Generator",
            "names": ["gas", "solar"],
            "updates": {TECHNOLOGY: value},
        }
    return client.patch(BULK, json=body)


def test_put_accepts_a_known_technology(client, net):
    r = _put(client, "ccgt")
    assert r.status_code == 200, r.text
    assert _tech(net, "gas") == "ccgt"


def test_put_refuses_an_unknown_technology(client, net):
    r = _put(client, "nuclear-fusion")
    assert r.status_code == 422
    msg = r.json()["detail"]["message"]
    assert "gas" in msg and "nuclear-fusion" in msg and "scgt" in msg
    assert _tech(net, "gas") == "scgt"


def test_put_refuses_an_unknown_technology_without_the_column(client, install_network):
    install_network(build_network())
    r = _put(client, "nuclear-fusion")
    assert r.status_code == 422


def test_put_clearing_is_allowed(client, net):
    r = _put(client, "")
    assert r.status_code == 200, r.text
    assert not _tech(net, "gas")


@pytest.mark.parametrize("row_form", [False, True])
def test_bulk_accepts_a_known_technology(client, net, row_form):
    r = _bulk(client, "battery" if row_form else "onwind", row_form=row_form)
    assert r.status_code == 200, r.text
    assert _tech(net, "gas") == ("battery" if row_form else "onwind")


@pytest.mark.parametrize("row_form", [False, True])
def test_bulk_refuses_an_unknown_technology(client, net, row_form):
    r = _bulk(client, "Nuclear", row_form=row_form)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "gas" in detail and "'Nuclear'" in detail and "ccgt" in detail
    assert _tech(net, "gas") == "scgt"
    assert _tech(net, "solar") == ""


def test_bulk_clearing_is_allowed(client, net):
    r = _bulk(client, "")
    assert r.status_code == 200, r.text
    assert not _tech(net, "gas")


def test_the_check_reads_the_mix_allowed_set():
    from services.study_chain.mix import technology_problem

    assert all(technology_problem(t) is None for t in TECHNOLOGY_CLASS)
    assert technology_problem(None) is None
    assert technology_problem("SCGT") is not None


def _tech(net, name):
    v = net.generators.at[name, TECHNOLOGY]
    return "" if v is None or v != v else v


@pytest.mark.parametrize("value,status", [("ccgt", 201), ("ccgt-typo", 422)])
def test_create_runs_the_same_check(client, net, value, status):
    r = client.post(
        "/api/network/generators",
        json={"name": "peaker", "bus": "B1", "carrier": "gas", TECHNOLOGY: value},
    )
    assert r.status_code == status, r.text
    if status == 422:
        assert "ccgt-typo" in r.json()["detail"]["message"]
        assert "peaker" not in net.generators.index
