"""DC chain 09: GET /api/campus-electrical/{name}/dc-load/smoothing[...]: routing, error kinds, access (GK B S2, S3)."""

# ruff: noqa: F811
from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from services.solver import load_smoothing_view as V
from tests.test_campus_electrical_router import hub  # noqa: F401
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401

BASE = "/api/campus-electrical/Router Hub/dc-load/smoothing"


def _open(monkeypatch, epochs=None):
    """The project reads as open (network "net", no timezone) with a quiet network."""
    import routers.campus_electrical as R
    from services import study_chain

    monkeypatch.setattr(
        R, "_smoothing_ctx", lambda proj: SimpleNamespace(network="net")
    )
    seq = iter(epochs) if epochs is not None else None
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: next(seq) if seq else 0)


@pytest.fixture
def served(monkeypatch):
    from services.adequacy import grid_readiness as G

    seen = []
    _open(monkeypatch)
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(
        V,
        "state_view",
        lambda d, n, ramp, *, timezone: (
            seen.append(("state", n, ramp)) or {"state": "current"}
        ),
    )
    monkeypatch.setattr(
        V,
        "window_view",
        lambda d, n, i, ramp, *, timezone: (
            seen.append(("window", i, ramp)) or {"index": i}
        ),
    )
    monkeypatch.setattr(
        V,
        "export_csv",
        lambda d, n, ramp, *, timezone: seen.append(("export", ramp)) or "a,b\n1,2\n",
    )
    return seen


def test_each_route_calls_its_view_with_the_servers_ramp(client, hub, served):
    assert client.get(BASE).json() == {"state": "current"}
    assert client.get(f"{BASE}/windows/1").json() == {"index": 1}
    r = client.get(f"{BASE}/export.csv")
    assert (
        r.status_code == 200
        and r.text == "a,b\n1,2\n"
        and r.headers["content-type"].startswith("text/csv")
    )
    assert 'filename="bess-schedule.csv"' in r.headers["content-disposition"]
    assert served == [("state", "net", 3.0), ("window", 1, 3.0), ("export", 3.0)]


def test_a_ramp_the_caller_sends_is_ignored(client, hub, served):
    client.get(BASE, params={"ramp_mw_per_min": 99})
    assert served == [("state", "net", 3.0)]


def test_a_project_without_a_readable_ramp_passes_none(
    client, hub, served, monkeypatch
):
    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(G, "connection_ramp", lambda project: None)
    client.get(BASE)
    assert served == [("state", "net", None)]


def test_a_window_index_that_is_not_an_int_is_422(client, hub, served):
    assert client.get(f"{BASE}/windows/abc").status_code == 422 and served == []


@pytest.mark.parametrize(
    "exc, status, kind",
    [
        (V.WindowOutOfRange(9), 404, "smoothing_window_not_found"),
        (V.RunNotCurrent("stale"), 409, "smoothing_run_stale"),
        (V.RunNotCurrent("none"), 409, "smoothing_run_none"),
        (V.RunChanged("x"), 409, "smoothing_run_changed"),
    ],
)
def test_a_refusal_carries_a_literal_error_kind(
    client, hub, monkeypatch, exc, status, kind
):

    def boom(*a, **k):
        raise exc

    from services.adequacy import grid_readiness as G

    _open(monkeypatch)
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    for name in ("window_view", "export_csv"):
        monkeypatch.setattr(V, name, boom)
    for url in (f"{BASE}/windows/-1", f"{BASE}/export.csv"):
        r = client.get(url)
        assert r.status_code == status and r.json()["detail"]["error_kind"] == kind, (
            r.text
        )


def test_the_stale_message_is_the_shared_sentence(client, hub, monkeypatch):

    from services.adequacy import grid_readiness as G

    _open(monkeypatch)
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(
        V, "export_csv", lambda *a, **k: (_ for _ in ()).throw(V.RunNotCurrent("stale"))
    )
    assert client.get(f"{BASE}/export.csv").json()["detail"]["message"] == V.STALE_WORDS


def test_a_project_that_is_not_open_is_409(client, hub):
    r = client.get(BASE)
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_not_open"
    )


def test_another_org_gets_404_on_every_route(client, hub, served, other_org_client):
    for url in (BASE, f"{BASE}/windows/0", f"{BASE}/export.csv"):
        assert other_org_client.get(url).status_code == 404
    assert served == []


def test_a_viewer_reads_all_three(world, as_user, monkeypatch):

    from services.adequacy import grid_readiness as G

    _open(monkeypatch)
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(V, "state_view", lambda *a, **k: {"state": "none"})
    monkeypatch.setattr(V, "window_view", lambda *a, **k: {"index": 0})
    monkeypatch.setattr(V, "export_csv", lambda *a, **k: "x\n")
    viewer = as_user(world["viewer"])
    base = f"/api/campus-electrical/{world['project']}/dc-load/smoothing"
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    assert [
        viewer.get(u).status_code
        for u in (base, f"{base}/windows/0", f"{base}/export.csv")
    ] == [200] * 3


def test_a_write_in_flight_is_retried_then_network_busy(
    client, hub, served, monkeypatch
):
    """GK B (98) 5: the network is read under the write epoch; busy to the end of the wait is a 409, nothing served."""
    _open(monkeypatch, epochs=itertools.repeat(None))
    r = client.get(BASE)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "network_busy"
    assert served == []


def test_an_epoch_that_moves_during_the_read_is_read_again(
    client, hub, served, monkeypatch
):
    _open(monkeypatch, epochs=[2, 4, 4, 4])
    assert client.get(BASE).json() == {"state": "current"}
    assert served == [("state", "net", 3.0), ("state", "net", 3.0)]


def test_a_read_that_raises_while_a_write_lands_is_retried(client, hub, monkeypatch):
    """Review: an exception from a half-changed network is retried, not served."""
    from services.adequacy import grid_readiness as G

    _open(monkeypatch, epochs=[2, 4, 4, 4])
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise KeyError("smooth")
        return {"state": "current"}

    monkeypatch.setattr(V, "state_view", flaky)
    assert client.get(BASE).json() == {"state": "current"} and len(calls) == 2


def test_a_read_that_raises_on_a_still_network_is_its_own_refusal(
    client, hub, monkeypatch
):
    from services.adequacy import grid_readiness as G

    _open(monkeypatch)
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(
        V, "state_view", lambda *a, **k: (_ for _ in ()).throw(V.RunNotCurrent("none"))
    )
    r = client.get(BASE)
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "smoothing_run_none"
    )


def test_a_ramp_changed_during_the_wait_is_the_one_used(
    client, hub, served, monkeypatch
):
    """The first try finds the network busy and the ramp is edited meanwhile."""
    from services import study_chain
    from services.adequacy import grid_readiness as G

    ramp = [3.0]
    monkeypatch.setattr(G, "connection_ramp", lambda project: ramp[0])
    looks = []

    def quiet(ctx):
        looks.append(1)
        if len(looks) == 1:
            ramp[0] = 9.0
            return None
        return 0

    monkeypatch.setattr(study_chain, "_quiet", quiet)
    assert client.get(BASE).status_code == 200
    assert served == [("state", "net", 9.0)]
