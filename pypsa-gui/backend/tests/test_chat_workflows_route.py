"""`GET /api/chat/workflows` — the start menu, served from the harness
(chat harness issue 03)."""
from __future__ import annotations

from pathlib import Path

import pytest


def _ids(payload: dict) -> list[str]:
    return [w["id"] for w in payload["workflows"]]


def test_unbound_menu_offers_open_project_only(client):
    r = client.get("/api/chat/workflows", params={"context": "unbound"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["context"] == "unbound"
    assert _ids(body) == ["open-project"]
    wf = body["workflows"][0]
    assert set(wf) == {"id", "title", "intent", "opening_request", "steps"}
    assert wf["opening_request"].startswith("I want to open or create a project")


@pytest.mark.parametrize("context,present,absent", [
    # U3: `investment-decision` is active now that its study tools exist.
    ("expert", ["hub-design", "build-network", "explain-results", "investment-decision"], ["open-project"]),
    ("guided", ["hub-design", "explain-results", "investment-decision"], ["open-project", "build-network"]),
])
def test_bound_menus_follow_the_registry(client, context, present, absent):
    r = client.get("/api/chat/workflows", params={"context": context})
    assert r.status_code == 200, r.text
    ids = _ids(r.json())
    for p in present:
        assert p in ids
    for a in absent:
        assert a not in ids
    # Menu order is the registry's `order`, hub-design first in both modes.
    assert ids[0] == "hub-design"


def test_default_context_is_unbound(client):
    r = client.get("/api/chat/workflows")
    assert r.status_code == 200
    assert _ids(r.json()) == ["open-project"]


def test_unknown_context_is_a_422(client):
    r = client.get("/api/chat/workflows", params={"context": "admin"})
    assert r.status_code == 422


def test_the_menu_matches_the_registry_exactly(client):
    from harness import workflows

    for ctx in ("unbound", "expert", "guided"):
        r = client.get("/api/chat/workflows", params={"context": ctx})
        assert _ids(r.json()) == [wf.id for wf in workflows.menu(ctx)]


def test_the_menu_needs_no_llm_key(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.get("/api/chat/workflows", params={"context": "expert"})
    assert r.status_code == 200 and r.json()["workflows"]


# ── The study chain is offered on every open project that can be read ──

def _mark(project_storage_dir, name, template_id):
    (project_storage_dir(name) / "eh_template.json").write_text(f'{{"id": "{template_id}"}}')


def _chain_offered(client, name, context="expert"):
    return "dc-study-chain" in _ids(
        client.get("/api/chat/workflows", params={"context": context, "project": name}).json())


@pytest.mark.parametrize("template_id", sorted(
    p.name for p in (Path(__file__).parents[1] / "project_templates").iterdir()
    if (p / "eh_template.json").is_file()))
def test_every_shipped_template_is_offered_the_study_chain(client, api_project, project_storage_dir, template_id):
    name = api_project("chain_menu")
    _mark(project_storage_dir, name, template_id)
    for context in ("expert", "guided"):
        assert _chain_offered(client, name, context)


def test_the_study_chain_stands_after_the_hub_design(client, api_project):
    ids = _ids(client.get("/api/chat/workflows",
                          params={"context": "expert", "project": api_project("chain_order")}).json())
    assert ids.index("dc-study-chain") == ids.index("hub-design") + 1


def test_a_project_without_a_template_is_offered_the_study_chain(client, api_project):
    assert _chain_offered(client, api_project("own_network"))


def test_a_template_that_cannot_be_read_hides_the_study_chain(client, api_project, project_storage_dir):
    name = api_project("bad_marker")
    (project_storage_dir(name) / "eh_template.json").write_text("not json")
    assert not _chain_offered(client, name)


def test_no_project_means_no_study_chain(client):
    for context in ("unbound", "expert", "guided"):
        assert "dc-study-chain" not in _ids(
            client.get("/api/chat/workflows", params={"context": context}).json())


def test_unknown_and_foreign_projects_answer_alike(client, other_org_client, api_project, project_storage_dir):
    """No existence oracle: a project the caller cannot open and one that does
    not exist give the same menu, the study chain hidden."""
    name = api_project("dc_private")
    _mark(project_storage_dir, name, "eh_datacenter")
    foreign = other_org_client.get("/api/chat/workflows", params={"context": "expert", "project": name})
    unknown = other_org_client.get("/api/chat/workflows", params={"context": "expert", "project": "no_such"})
    assert foreign.status_code == unknown.status_code == 200
    assert foreign.json() == unknown.json()
    assert "dc-study-chain" not in _ids(foreign.json())
