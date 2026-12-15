"""DC chain 09: GET /api/campus-electrical/{name}/dc-load/smoothing[...]: routing, error kinds, access (GK B S2, S3)."""

from __future__ import annotations

import pytest

from services.solver import load_smoothing_view as V
from tests.test_campus_electrical_router import hub  # noqa: F401
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401

BASE = "/api/campus-electrical/Router Hub/dc-load/smoothing"


@pytest.fixture
def served(monkeypatch):
    import routers.campus_electrical as R
    from services.adequacy import grid_readiness as G

    seen = []
    monkeypatch.setattr(R, "_smoothing_network", lambda proj: "net")
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(
        V,
        "state_view",
        lambda d, n, ramp: seen.append(("state", n, ramp)) or {"state": "current"},
    )
    monkeypatch.setattr(
        V,
        "window_view",
        lambda d, n, i, ramp: seen.append(("window", i, ramp)) or {"index": i},
    )
    monkeypatch.setattr(
        V,
        "export_csv",
        lambda d, n, ramp: seen.append(("export", ramp)) or "a,b\n1,2\n",
    )
    return seen


def test_each_route_calls_its_view_with_the_servers_ramp(client, hub, served):  # noqa: F811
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


def test_a_ramp_the_caller_sends_is_ignored(client, hub, served):  # noqa: F811
    client.get(BASE, params={"ramp_mw_per_min": 99})
    assert served == [("state", "net", 3.0)]


def test_a_project_without_a_readable_ramp_passes_none(
    client, hub, served, monkeypatch  # noqa: F811
):  # noqa: F811
    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(G, "connection_ramp", lambda project: None)
    client.get(BASE)
    assert served == [("state", "net", None)]


def test_a_window_index_that_is_not_an_int_is_422(client, hub, served):  # noqa: F811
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
    client, hub, monkeypatch, exc, status, kind  # noqa: F811
):  # noqa: F811
    import routers.campus_electrical as R

    def boom(*a, **k):
        raise exc

    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(R, "_smoothing_network", lambda proj: "net")
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    for name in ("window_view", "export_csv"):
        monkeypatch.setattr(V, name, boom)
    for url in (f"{BASE}/windows/-1", f"{BASE}/export.csv"):
        r = client.get(url)
        assert r.status_code == status and r.json()["detail"]["error_kind"] == kind, (
            r.text
        )


def test_the_stale_message_is_the_shared_sentence(client, hub, monkeypatch):  # noqa: F811
    import routers.campus_electrical as R

    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(R, "_smoothing_network", lambda proj: "net")
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(
        V, "export_csv", lambda *a: (_ for _ in ()).throw(V.RunNotCurrent("stale"))
    )
    assert client.get(f"{BASE}/export.csv").json()["detail"]["message"] == V.STALE_WORDS


def test_a_project_that_is_not_open_is_409(client, hub):  # noqa: F811
    r = client.get(BASE)
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_not_open"
    )


def test_another_org_gets_404_on_every_route(client, hub, served, other_org_client):  # noqa: F811
    for url in (BASE, f"{BASE}/windows/0", f"{BASE}/export.csv"):
        assert other_org_client.get(url).status_code == 404
    assert served == []


def test_a_viewer_reads_all_three(world, as_user, monkeypatch):  # noqa: F811
    import routers.campus_electrical as R

    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(R, "_smoothing_network", lambda proj: "net")
    monkeypatch.setattr(G, "connection_ramp", lambda project: 3.0)
    monkeypatch.setattr(V, "state_view", lambda *a: {"state": "none"})
    monkeypatch.setattr(V, "window_view", lambda *a: {"index": 0})
    monkeypatch.setattr(V, "export_csv", lambda *a: "x\n")
    viewer = as_user(world["viewer"])
    base = f"/api/campus-electrical/{world['project']}/dc-load/smoothing"
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    assert [
        viewer.get(u).status_code
        for u in (base, f"{base}/windows/0", f"{base}/export.csv")
    ] == [200] * 3
