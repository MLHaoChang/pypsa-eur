"""The project's one reliability goal (W3b-R, `services/reliability_goal.py`).

Pins the gatekeeper's plan conditions: the goal fields the LP never reads stay
out of the solve fingerprint and the investment-case digest while the ENS
target stays in (C1); every study fills an omitted field from the stored goal
and names the source, an explicit value wins (C3, C4); the schema bounds and
the partial PUT (C5); readiness and the run resolve the same goal (C7).
"""

from __future__ import annotations

import json
import pathlib

import pandas as pd
import pypsa
import pytest

from project_templates.eh_templates import TEMPLATE_META
from services import reliability_goal as G
from services.adequacy.eh_study_runner import EhStudyRequest

CONFIG_URL = "/api/simulation/solver_config"
TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "project_templates"
GOAL = {"target_lole_h": 2.5, "mc_draws": 300, "site_archetype": "off_grid"}


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "g", bus="b", p_nom=120.0, marginal_cost=10.0)
    return n


def _put(client, **body):
    r = client.put(CONFIG_URL, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _fingerprint(ctx):
    from services.workflow_tools import _network_input_fingerprint

    return (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    )


# ── C1: the goal stays out of the fingerprints, ENS stays in ────────────────


def test_saving_a_goal_leaves_the_solve_fingerprint_and_ens_moves_it(
    client, install_network, session_ctx
):
    install_network(_network())
    _put(client, solver_name="highs", voll=150.0)
    ctx = session_ctx(client)
    before = _fingerprint(ctx)
    _put(client, **GOAL)
    assert _fingerprint(ctx) == before
    _put(client, ens_cap_permyriad=5.0)
    assert _fingerprint(ctx)[0] != before[0]


def test_the_investment_case_digest_ignores_the_goal_but_not_ens():
    from services.finance.investment_case_runner import assumptions_digest

    def digest(solver):
        return assumptions_digest(
            finance=None, commercial=None, dispatch=None, packs={}, solver=solver
        )

    base = {"voll": 150.0, "ens_cap_permyriad": None}
    plain, plain_parts = digest(base)
    assert digest({**base, **GOAL}) == (plain, plain_parts)
    moved, parts = digest({**base, "ens_cap_permyriad": 5.0})
    assert moved != plain and parts["solver_config"] != plain_parts["solver_config"]


def test_goal_free_config_drops_only_the_inert_fields():
    from dataclasses import asdict

    from services.solver_service import SolverConfig

    cfg = SolverConfig(ens_cap_permyriad=5.0, **GOAL)
    free = G.goal_free_config(cfg)
    # ...and an opt-in LP field while it is off (homer-parity 01a R1), nothing else.
    assert G.OFF_WHEN_FALSY == {
        "min_renewable_fraction",
        "min_cfe_share",
        "reserve_share_load",
        "reserve_share_pv",
        "reserve_share_wind",
        "scuc",
        "scuc_contingencies",
        "scuc_response_min",
        "reserve_fast_share",
        "reserve_fast_response_s",
        "reserve_fast_duration_min",
        "reserve_spinning_response_min",
        "reserve_spinning_duration_min",
        "firm_power_k",
        "firm_power_availability_target",
        "firm_power_bess_duration_h",
        "firm_power_unit_mw",
    }
    # ...and a config field no solve reads (business case 08a, GK B C1), the
    # load-growth inputs, which reach the LP only through the multipliers they
    # derive into the hashed `load_scalers_by_carrier` (homer-parity 04a), and
    # the template's assumed-value record (WALK-IMPROVE-1 b, GK B2 D2).
    assert G.NOT_LP_FIELDS == {
        "business_case",
        "finance_assumed",
        "load_growth_pct_per_year",
        "load_growth_base_year",
        "load_scalers_derived",
    }
    # ...and the CO2 limit while None: its 0 is a limit (DC review 02).
    assert G.OFF_WHEN_NONE == {"co2_limit_t_per_yr"}
    # ...and the linked-day time base while it is the clustered default (DC-CHAIN-D5).
    assert G.LINKED_DAY_FIELDS == {"lf_time_base", "lf_linkage", "lf_day_selection"}
    assert free == {
        k: v
        for k, v in asdict(cfg).items()
        if k not in G.GOAL_FIELDS
        and k not in G.OFF_WHEN_FALSY
        and k not in G.NOT_LP_FIELDS
        and k not in G.OFF_WHEN_NONE
        and k not in G.LINKED_DAY_FIELDS
    }
    assert free["ens_cap_permyriad"] == 5.0
    assert G.goal_free_config(asdict(cfg)) == free


# ── C5: schema bounds and the partial PUT ───────────────────────────────────


@pytest.mark.parametrize(
    "body",
    [
        {"target_lole_h": -0.1},
        {"target_lole_h": "inf"},
        {"target_lole_h": "nan"},
        {"mc_draws": 0},
        {"mc_draws": 2001},
        {"mc_draws": 1.5},
        {"mc_draws": "300"},
        {"mc_draws": True},
        {"site_archetype": "mega_hub"},
    ],
)
def test_put_refuses_an_out_of_range_goal(client, install_network, body):
    install_network(_network())
    stored = client.get(CONFIG_URL).json()
    r = client.put(CONFIG_URL, json=body)
    assert r.status_code == 422, r.text
    assert client.get(CONFIG_URL).json() == stored


@pytest.mark.parametrize(
    "body",
    [
        {"target_lole_h": 0},
        {"mc_draws": 1},
        {"mc_draws": 2000},
        {"site_archetype": "weak_flexible"},
        {"target_lole_h": None},
    ],
)
def test_put_accepts_the_bounds(client, install_network, body):
    install_network(_network())
    assert {k: _put(client, **body)[k] for k in body} == body


def test_partial_put_keeps_the_other_side(client, install_network):
    install_network(_network())
    _put(client, voll=777.0)
    after_goal = _put(client, **GOAL)
    assert after_goal["voll"] == 777.0
    after_voll = _put(client, voll=888.0)
    assert {k: after_voll[k] for k in GOAL} == GOAL
    assert _put(client, mc_draws=None)["target_lole_h"] == 2.5


def test_a_loaded_config_drops_an_invalid_goal_value():
    from routers.projects import _solver_config_from_dict

    cfg = _solver_config_from_dict(
        {"target_lole_h": -1, "mc_draws": 9999, "site_archetype": "x", "voll": 200.0}
    )
    assert (cfg.target_lole_h, cfg.mc_draws, cfg.site_archetype) == (None, None, None)
    ok = _solver_config_from_dict(dict(GOAL))
    assert {k: getattr(ok, k) for k in GOAL} == GOAL


# ── The resolver order: stored → template → default ─────────────────────────


def test_effective_goal_order():
    template = {
        "recommended_archetype": "weak_flexible",
        "pack_overrides": {"target_lole_h": 1.0, "ens_cap_permyriad": 3.0},
    }
    assert G.effective_goal({}, None) == {
        "target_lole_h": {"value": None, "source": "default", "assumed": None},
        "ens_cap_permyriad": {"value": None, "source": "default"},
        "mc_draws": {"value": G.DEFAULT_MC_DRAWS, "source": "default"},
        "site_archetype": {"value": "strong_grid", "source": "default"},
    }
    templated = G.effective_goal({}, template)
    assert {k: v["source"] for k, v in templated.items()} == {
        "target_lole_h": "template",
        "ens_cap_permyriad": "template",
        "mc_draws": "default",
        "site_archetype": "template",
    }
    # The stored ENS target wins over the template's (the C2 conflict).
    stored = G.effective_goal({"ens_cap_permyriad": 7.0, **GOAL}, template)
    assert {k: (v["value"], v["source"]) for k, v in stored.items()} == {
        "target_lole_h": (2.5, "stored"),
        "ens_cap_permyriad": (7.0, "stored"),
        "mc_draws": (300, "stored"),
        "site_archetype": ("off_grid", "stored"),
    }
    # A stored 0 ENS is "no target": the template's still applies.
    assert G.effective_goal({"ens_cap_permyriad": 0}, template)[
        "ens_cap_permyriad"
    ] == {"value": 3.0, "source": "template"}


# ── C3/C4: each entry point fills an omitted field; an explicit one wins ────


def test_eh_request_fills_omitted_fields_and_names_overrides():
    goal = G.effective_goal({"ens_cap_permyriad": 7.0, **GOAL}, None)
    body, sources = G.eh_request_with_goal(EhStudyRequest(), goal)
    assert body.archetype == "off_grid"
    assert body.pack_overrides == {
        "target_lole_h": 2.5,
        "ens_cap_permyriad": 7.0,
        "certification_metric": "mc_lole",
    }
    assert body.mc == {"draws": 300}
    assert set(sources.values()) == {"stored"}

    explicit = EhStudyRequest(
        archetype="strong_grid", mc={"draws": 50}, pack_overrides={"target_lole_h": 9.0}
    )
    body, sources = G.eh_request_with_goal(explicit, goal)
    assert (body.archetype, body.mc["draws"], body.pack_overrides["target_lole_h"]) == (
        "strong_grid",
        50,
        9.0,
    )
    assert body.pack_overrides["ens_cap_permyriad"] == 7.0
    assert sources == {
        "site_archetype": "override",
        "mc_draws": "override",
        "target_lole_h": "override",
        "ens_cap_permyriad": "stored",
    }


def test_the_eh_study_takes_the_stored_ens_over_the_templates():
    # C7: a stored and a template ENS target disagree; the run uses the stored one.
    template = {"pack_overrides": {"ens_cap_permyriad": 3.0}}
    body, sources = G.eh_request_with_goal(
        EhStudyRequest(), G.effective_goal({"ens_cap_permyriad": 7.0}, template)
    )
    assert body.pack_overrides["ens_cap_permyriad"] == 7.0
    assert sources["ens_cap_permyriad"] == "stored"
    body, sources = G.eh_request_with_goal(
        EhStudyRequest(), G.effective_goal({}, template)
    )
    assert (body.pack_overrides["ens_cap_permyriad"], sources["ens_cap_permyriad"]) == (
        3.0,
        "template",
    )


def test_eh_request_leaves_the_pack_defaults_alone_without_a_goal():
    body, sources = G.eh_request_with_goal(EhStudyRequest(), G.effective_goal({}, None))
    assert body.archetype == "strong_grid"
    assert not body.pack_overrides and not body.mc
    assert set(sources.values()) == {"default"}


def test_loop_goal_puts_the_target_on_the_horizon_basis():
    class Body:
        target_lole_h = None
        draws = None

    goal = G.effective_goal(GOAL, None)
    assert G.loop_goal(Body(), goal, 3.0) == (
        7.5,
        300,
        {"target_lole_h": "stored", "mc_draws": "stored"},
    )
    assert G.loop_goal(Body(), goal, None)[0] == 2.5
    explicit = Body()
    explicit.target_lole_h, explicit.draws = 4.0, 20
    target, draws, sources = G.loop_goal(explicit, goal, 3.0)
    assert (target, draws) == (4.0, 20)
    assert sources["target_lole_h"] == sources["mc_draws"] == "override"
    assert G.loop_goal(Body(), G.effective_goal({}, None), 3.0)[:2] == (
        None,
        G.DEFAULT_MC_DRAWS,
    )


def test_the_mc_study_fills_its_draws_from_the_goal(client, install_network):
    from tests.test_adequacy_mc_endpoint import COV, SEED
    from tests.test_adequacy_mc_endpoint import _network as mc_network
    from tests.test_adequacy_mc_endpoint import _poll as mc_poll

    install_network(mc_network())
    _put(client, mc_draws=16)
    r = client.post("/api/results/mc", json={"seed": SEED, "cov_target": COV})
    assert r.status_code == 200, r.text
    assert (r.json()["draws"], r.json()["goal_sources"]) == (
        16,
        {"mc_draws": "stored", "target_lole_h": "default"},
    )
    assert mc_poll(client)["status"] == "done"

    r = client.post(
        "/api/results/mc", json={"draws": 8, "seed": SEED, "cov_target": COV}
    )
    assert (r.json()["draws"], r.json()["goal_sources"]) == (
        8,
        {"mc_draws": "override", "target_lole_h": "default"},
    )
    mc_poll(client)


# ── C7: readiness and the run resolve the same goal ─────────────────────────


def _templates() -> dict[str, dict]:
    return {
        p.parent.name: json.loads(p.read_text())
        for p in sorted(TEMPLATES.glob("eh_*/eh_template.json"))
    }


@pytest.mark.parametrize(
    "cfg",
    [{}, {"ens_cap_permyriad": 7.0, **GOAL}, {"site_archetype": "weak_flexible"}],
    ids=["no-goal", "stored-goal", "site-only"],
)
@pytest.mark.parametrize("name", sorted(_templates()))
def test_readiness_and_run_agree_field_by_field(name, cfg):
    from services.flow_service import site_card_study_body

    meta = _templates()[name]
    readiness = site_card_study_body(meta, cfg)
    if readiness is None:
        pytest.skip("the template's own goal is out of range")
    # The run sends no goal field (PR2's read-only panels); the server fills them.
    run, _ = G.eh_request_with_goal(EhStudyRequest(), G.effective_goal(cfg, meta))
    assert run.archetype == readiness["archetype"]
    for key in ("target_lole_h", "ens_cap_permyriad"):
        assert (run.pack_overrides or {}).get(key) == (
            readiness.get("pack_overrides") or {}
        ).get(key), key


def test_the_goal_route_resolves_stored_over_template(client, tmp_projects_dir):
    from tests.test_project_flow import _create

    name = _create(client, "eh_microgrid", "goal_route")
    meta = _templates()["eh_microgrid"]
    url = f"/api/projects/{name}/flow/reliability_goal"
    r = client.get(url)
    assert r.status_code == 200, r.text
    assert r.json() == G.effective_goal({}, meta)
    assert r.json()["site_archetype"]["source"] == "template"

    _put(client, site_archetype="weak_flexible", mc_draws=40)
    goal = client.get(url).json()
    assert goal["site_archetype"] == {"value": "weak_flexible", "source": "stored"}
    assert goal["mc_draws"] == {"value": 40, "source": "stored"}


def test_the_assistant_reads_the_goal_through_the_route(
    client, tmp_projects_dir, bound_ctx
):
    from services import chat_tools
    from services.chat_tools_schema import TOOL_ROUTES, safety_tier_for
    from tests.test_project_flow import _create

    name = _create(client, "eh_microgrid", "goal_tool")
    url = f"/api/projects/{name}/flow/reliability_goal"
    assert TOOL_ROUTES["get_reliability_goal"] == [
        ("GET", "/api/projects/{name}/flow/reliability_goal")
    ]
    assert safety_tier_for("get_reliability_goal") == "read"
    with bound_ctx(client):
        out = chat_tools.DISPATCHERS["get_reliability_goal"](name=name)
    assert out == client.get(url).json()
    assert out["site_archetype"]["source"] == "template"

    _put(client, mc_draws=40)
    with bound_ctx(client):
        out = chat_tools.DISPATCHERS["get_reliability_goal"](name=name)
    assert out == client.get(url).json()
    assert out["mc_draws"] == {"value": 40, "source": "stored"}

    # Another (accessible) project that is not the open one is refused.
    other = _create(client, "eh_microgrid", "goal_tool_other")
    _create(client, "eh_microgrid", "goal_tool_third")
    from fastapi import HTTPException

    with bound_ctx(client), pytest.raises(HTTPException) as exc:
        chat_tools.DISPATCHERS["get_reliability_goal"](name=other)
    assert exc.value.status_code == 409


def test_a_bundle_with_an_invalid_goal_imports_and_names_the_drop(
    client, api_project, project_storage_dir
):
    import io
    import zipfile

    nc = (project_storage_dir(api_project("goal-src")) / "network.nc").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("network.nc", nc)
        zf.writestr(
            "solver_config.json",
            json.dumps(
                {"target_lole_h": -1, "mc_draws": 300, "site_archetype": "mega_hub"}
            ),
        )
        zf.writestr("metadata.json", json.dumps({"name": "goal-import"}))
    r = client.post(
        "/api/projects/import_bundle",
        params={"name": "goal-import"},
        files={"file": ("g.zip", buf.getvalue(), "application/zip")},
    )
    assert r.status_code in (200, 201), r.text[:300]
    assert r.json()["dropped_goal"] == [
        {"field": "target_lole_h", "value": -1},
        {"field": "site_archetype", "value": "mega_hub"},
    ]
    live = client.get(CONFIG_URL).json()
    assert (live["target_lole_h"], live["mc_draws"], live["site_archetype"]) == (
        None,
        300,
        None,
    )
    # PUT refuses the same value.
    assert client.put(CONFIG_URL, json={"target_lole_h": -1}).status_code == 422


def test_loading_a_project_with_an_invalid_goal_names_the_drop(
    client, api_project, project_storage_dir
):
    name = api_project("goal-load")
    cfg = project_storage_dir(name) / "solver_config.json"
    cfg.write_text(
        json.dumps({"target_lole_h": -1, "mc_draws": 300, "site_archetype": "mega_hub"})
    )
    r = client.get(f"/api/projects/{name}")
    assert r.status_code == 200, r.text[:300]
    assert r.json()["dropped_goal"] == [
        {"field": "target_lole_h", "value": -1},
        {"field": "site_archetype", "value": "mega_hub"},
    ]
    live = client.get(CONFIG_URL).json()
    assert (live["target_lole_h"], live["mc_draws"], live["site_archetype"]) == (
        None,
        300,
        None,
    )

    # A clean goal loads without the key.
    cfg.write_text(json.dumps({"target_lole_h": 2.0}))
    r = client.get(f"/api/projects/{name}")
    assert r.status_code == 200, r.text[:300]
    assert "dropped_goal" not in r.json()


@pytest.mark.parametrize(
    "module", ["test_adequacy_coupling_endpoint", "test_adequacy_margin_loop"]
)
def test_each_loop_takes_target_and_draws_from_the_goal(
    client, install_network, session_ctx, monkeypatch, module
):
    """C3/C6 through the endpoint: an omitted target is the goal's h/yr on
    the network's horizon basis, omitted draws the goal's; explicit wins."""
    import importlib

    from services.adequacy.metrics import horizon_years

    m = importlib.import_module(f"tests.{module}")
    stubs = m._Stubs(lole_seq=[0.0]) if "coupling" in module else m._Stubs()
    m._install_stubs(monkeypatch, stubs)
    m._setup(client, install_network)
    r = client.post(m.LOOP_URL, json={"seed": m.SEED, "max_solves": 1})
    assert r.status_code == 422, r.text
    assert "Scenarios & optimisation" in str(r.json()["detail"])

    # h/yr; the test network spans 4 hours, so a large one clears the floor.
    _put(client, target_lole_h=500.0, mc_draws=m.DRAWS)
    nyears = float(horizon_years(session_ctx(client).network))
    r = client.post(m.LOOP_URL, json={"seed": m.SEED, "max_solves": 1})
    assert r.status_code == 200, r.text
    assert r.json()["target_lole_h"] == pytest.approx(500.0 * nyears)
    assert (r.json()["draws"], r.json()["goal_sources"]) == (
        m.DRAWS,
        {"target_lole_h": "stored", "mc_draws": "stored"},
    )
    m._poll(client)

    r = client.post(
        m.LOOP_URL,
        json={"seed": m.SEED, "max_solves": 1, "target_lole_h": 0.5, "draws": 8},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["target_lole_h"], r.json()["draws"]) == (0.5, 8)
    assert r.json()["goal_sources"] == {
        "target_lole_h": "override",
        "mc_draws": "override",
    }
    m._poll(client)


def test_the_assistant_tools_default_to_the_goal(install_network, monkeypatch):
    """C4: the chat tools need no archetype or target; the stored goal fills
    them and the result names each source, an explicit value wins."""
    import dataclasses
    import time

    from fastapi import HTTPException

    from services import chat_tools as T
    from services.pypsa_service import PyPSAService
    from tests.test_energy_hub_mvp_b import _weak_mvp_b_network
    from tests.test_energy_hub_study_http import _install_stub

    # A weak-grid study needs the network's connection limit (template-e2e 02c).
    install_network(_weak_mvp_b_network())
    state = PyPSAService.get_solver_state()
    state["solver_config"] = dataclasses.replace(
        state["solver_config"], solver_name="highs", voll=150.0
    )
    with pytest.raises(HTTPException) as exc:
        T.run_coupling_loop()
    assert "Scenarios & optimisation" in str(exc.value.detail)

    _install_stub(monkeypatch)
    state["solver_config"] = dataclasses.replace(
        state["solver_config"], site_archetype="weak_flexible"
    )
    stages = ["apply_pack", "ens_solve", "assemble"]
    out = T.run_eh_study(stages=stages)
    assert (out["archetype"], out["goal_sources"]["site_archetype"]) == (
        "weak_flexible",
        "stored",
    )
    deadline = time.time() + 10
    while (
        T.get_adequacy_results("eh_study").get("status") == "running"
        and time.time() < deadline
    ):
        time.sleep(0.02)
    out = T.run_eh_study(archetype="strong_grid", stages=stages)
    assert (out["archetype"], out["goal_sources"]["site_archetype"]) == (
        "strong_grid",
        "override",
    )


# ── Walkthrough asset-investment 01: the goal the study certifies against ──


def test_an_unset_lole_carries_the_site_types_assumed_goal():
    """With no stored or template LOLE the value stays None (no reader keyed
    on it changes) and `assumed` names the site type's own pack target, the
    one the EH study certifies against. Strong grid has none."""

    def lole(cfg, template):
        return G.effective_goal(cfg, template)["target_lole_h"]

    assert lole({}, {"recommended_archetype": "off_grid"}) == {
        "value": None,
        "source": "default",
        "assumed": 3.0,
    }
    assert lole({"site_archetype": "weak_flexible"}, None)["assumed"] == 3.0
    # The site type the goal returns decides, not the template's raw field.
    assert (
        lole({"site_archetype": "strong_grid"}, {"recommended_archetype": "off_grid"})[
            "assumed"
        ]
        is None
    )
    assert lole({}, None)["assumed"] is None
    # A set value is the goal: nothing is assumed.
    assert lole({"target_lole_h": 1.5}, {"recommended_archetype": "off_grid"}) == {
        "value": 1.5,
        "source": "stored",
    }
    assert lole(
        {},
        {"recommended_archetype": "off_grid", "pack_overrides": {"target_lole_h": 2.0}},
    ) == {"value": 2.0, "source": "template"}
    assert G.pack_target_lole_h("not_a_site_type") is None


@pytest.mark.parametrize("archetype", ["off_grid", "weak_flexible", "strong_grid"])
def test_the_assumed_goal_is_the_one_the_study_certifies_against(archetype):
    """One source (GK B3 A1): the pack the EH study builds, whose
    `availability.target_lole_h` is the report's `target_lole_h` the Guided
    verdict reads."""
    from services.adequacy.eh_study_runner import _PACK_FACTORY

    pack = _PACK_FACTORY[archetype]()
    goal = G.effective_goal({"site_archetype": archetype}, None)
    assert goal["target_lole_h"]["assumed"] == pack.availability.target_lole_h


def test_an_assumed_goal_drives_no_loop_and_no_eh_override():
    """GK A 30 A1: the loops still see no target and refuse; the EH study
    request is unchanged (AI-A owns its numbers); the run digest's goal
    snapshot is what it was."""
    from harness import run_eh

    class Body:
        target_lole_h = None
        draws = None

    goal = G.effective_goal({}, {"recommended_archetype": "off_grid"})
    assert G.loop_goal(Body(), goal, 2.0)[0] is None
    body, sources = G.eh_request_with_goal(EhStudyRequest(), goal)
    assert body.pack_overrides in (None, {})
    assert sources["target_lole_h"] == "default"
    assert run_eh._goal_snapshot(goal)["target_lole_h"] == {
        "value": None,
        "source": "default",
    }
    # A set goal still drives the loop, on the horizon basis.
    stored = G.effective_goal(
        {"target_lole_h": 3.0}, {"recommended_archetype": "off_grid"}
    )
    assert G.loop_goal(Body(), stored, 2.0)[0] == 6.0


def test_the_loop_refusal_names_the_assumed_goal(monkeypatch):
    goal = G.effective_goal({}, {"recommended_archetype": "off_grid"})
    monkeypatch.setattr(G, "active_goal", lambda state: goal)
    assert G.no_target_hint({}) == (
        " (the site type assumes 3 h/yr; type it there to search against it)"
    )
    monkeypatch.setattr(G, "active_goal", lambda state: G.effective_goal({}, None))
    assert G.no_target_hint({}) == ""


def test_every_template_assumes_the_target_its_study_runs_with():
    """The template-e2e builder's check: for each shipped template, a goal
    nobody set assumes exactly the target the EH study applies
    (`apply_pack_overrides(_PACK_FACTORY[a](), overrides)`), and a stored
    site type different from the template's is followed."""
    from project_templates.eh_templates import TEMPLATE_META
    from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides

    for tid, meta in TEMPLATE_META.items():
        goal = G.effective_goal({}, meta)
        arch = goal["site_archetype"]["value"]
        po = meta.get("pack_overrides") or {}
        study = apply_pack_overrides(
            _PACK_FACTORY[arch](), po
        ).availability.target_lole_h
        lole = goal["target_lole_h"]
        if lole["source"] == "default":
            assert lole["assumed"] == study, tid
        else:
            assert lole["value"] == study, tid
    off_grid = next(
        m
        for m in TEMPLATE_META.values()
        if m.get("recommended_archetype") == "off_grid"
        and not (m.get("pack_overrides") or {}).get("target_lole_h")
    )
    assert (
        G.effective_goal({"site_archetype": "strong_grid"}, off_grid)["target_lole_h"][
            "assumed"
        ]
        is None
    )


def test_a_pack_that_cannot_be_built_assumes_nothing(monkeypatch):
    from services.adequacy import eh_study_runner

    def broken():
        raise ValueError("bad pack")

    monkeypatch.setitem(eh_study_runner._PACK_FACTORY, "off_grid", broken)
    assert G.effective_goal({"site_archetype": "off_grid"}, None)["target_lole_h"] == {
        "value": None,
        "source": "default",
        "assumed": None,
    }


def test_the_assumed_goal_never_reaches_the_fingerprint_or_the_digest(
    client, install_network, session_ctx, monkeypatch
):
    """GK B 65 C5: `assumed` is read, never stored, so the solve fingerprints
    and the investment-case digest are byte-identical whatever the site type's
    pack assumes; the goal fields stay out of `goal_free_config`."""
    from services.finance.investment_case_runner import assumptions_digest

    install_network(_network())
    _put(client, solver_name="highs", voll=150.0, site_archetype="off_grid")
    ctx = session_ctx(client)
    assert G.active_goal(ctx.solver_state)["target_lole_h"]["assumed"] == 3.0

    def snapshot():
        solver = G.goal_free_config(ctx.solver_state["solver_config"])
        return _fingerprint(ctx), assumptions_digest(
            finance=None, commercial=None, dispatch=None, packs={}, solver=solver
        )

    before = snapshot()
    assert not {"assumed", "target_lole_h", "site_archetype", "mc_draws"} & set(
        G.goal_free_config(ctx.solver_state["solver_config"])
    )
    for other in (7.5, None):
        monkeypatch.setattr(G, "pack_target_lole_h", lambda _a, v=other: v)
        assert G.active_goal(ctx.solver_state)["target_lole_h"]["assumed"] == other
        assert snapshot() == before


def test_a_pack_failing_with_any_exception_assumes_nothing(monkeypatch):
    """GK B 65 C8: not only the module's own ValueError; any failure building
    the pack leaves the goal readable with `assumed: None`."""
    from services.adequacy import eh_study_runner

    class ForeignError(Exception):
        pass

    def broken():
        raise ForeignError("pack library missing")

    monkeypatch.setitem(eh_study_runner._PACK_FACTORY, "off_grid", broken)
    assert G.effective_goal({"site_archetype": "off_grid"}, None)["target_lole_h"] == {
        "value": None,
        "source": "default",
        "assumed": None,
    }


def test_a_runner_that_cannot_be_imported_assumes_nothing(monkeypatch):
    """GK B 65 C8: the pack import is lazy; its failure is no goal either."""
    import builtins

    real = builtins.__import__

    def refuse(name, *a, **k):
        if name == "services.adequacy.eh_study_runner":
            raise ImportError("runner unavailable")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", refuse)
    assert G.pack_target_lole_h("off_grid") is None


@pytest.mark.parametrize("bad", ["3", True, float("nan"), float("inf"), {}, None])
def test_a_non_number_assumed_goal_reads_as_none(bad, monkeypatch):
    """GK B 65 C9: every reader treats a missing or non-number `assumed` as
    not set: no assumed goal, no hint in the loops' refusal."""
    goal = {"target_lole_h": {"value": None, "source": "default", "assumed": bad}}
    assert G.assumed_lole(goal) is None
    monkeypatch.setattr(G, "active_goal", lambda state: goal)
    assert G.no_target_hint({}) == ""
    assert (
        G.assumed_lole({"target_lole_h": {"value": None, "source": "default"}}) is None
    )


@pytest.mark.parametrize("template_id", sorted(TEMPLATE_META))
def test_template_assumed_lole_agrees_across_rail_card_and_study(template_id):
    """Issue 41: the ledger's assumed LOLE row (the rail), the Goal card's
    `effective_goal` and the study's pack target are one number, or all absent."""
    from project_templates import eh_templates as T

    meta = T.template_meta(template_id)
    rows = [
        r
        for r in meta["ledger"]
        if r.get("source") == "assumed" and r.get("field") == "target_lole_h"
    ]
    assert len(rows) <= 1
    rail = float(rows[0]["value"]) if rows else None
    goal = G.effective_goal({}, meta)
    card = G.assumed_lole(goal)
    study = G.pack_target_lole_h(goal["site_archetype"]["value"])
    if (
        goal["target_lole_h"]["value"] is not None
    ):  # a template-set goal: no assumed row
        assert rail is None and card is None
        return
    assert rail == card == study
