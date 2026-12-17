# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46c: a data-centre Load's harmonic spectrum is entered in its
Assets field (``PUT /api/network/loads/{name}``), validated where it is saved,
and moves the network's input fingerprint with it (the check's own
fingerprint moving is pinned in ``test_study_chain_pq_view``)."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.provenance_graph.runs import input_fingerprint


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2028-01-01", periods=2, freq="h"))
    n.add("Bus", "it_bus", carrier="AC")
    n.add("Load", "it_load", bus="it_bus", carrier="AC")
    return n


def _put(client, patch):
    row = next(
        r for r in client.get("/api/network/loads").json() if r["name"] == "it_load"
    )
    return client.put("/api/network/loads/it_load", json={**row, **patch})


def test_a_spectrum_saved_on_the_load_is_stored_and_moves_the_fingerprint(
    client, install_network, session_ctx
):
    install_network(_net())
    before = input_fingerprint(session_ctx(client), exact=False)
    r = _put(client, {"harmonic_spectrum": "5: 3, 7: 2"})
    assert r.status_code == 200, r.text
    ctx = session_ctx(client)
    assert ctx.network.loads.at["it_load", "harmonic_spectrum"] == "5: 3, 7: 2"
    # the fingerprint a stage pins (study_chain.current_network_fingerprint)
    assert input_fingerprint(ctx, exact=False) != before


@pytest.mark.parametrize(
    "bad",
    [
        "5:20, 5:10",  # an order twice
        "1:20",  # below order 2
        "51:1",  # above order 50
        "5.5:1",  # not an integer order
        "5:-1",  # negative
        "5:nan",  # not finite
        "5:inf",  # not finite
        "5 20",  # not order:% pairs
    ],
)
def test_a_bad_spectrum_on_the_load_is_refused(client, install_network, bad):
    install_network(_net())
    r = _put(client, {"harmonic_spectrum": bad})
    assert r.status_code == 422, r.text
    assert "Harmonic spectrum" in r.text
