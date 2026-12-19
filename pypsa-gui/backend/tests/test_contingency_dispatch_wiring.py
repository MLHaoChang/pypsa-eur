"""DC 26 PR2: the SolverConfig field, the fingerprint and IC digest, the solve chain and the stored record."""

from __future__ import annotations

import json
import types
from dataclasses import asdict, replace

import pypsa
import pytest

from services import workflow_tools as W
from services.finance.investment_case_runner import assumptions_digest
from services.reliability_goal import goal_free_config
from services.solver import contingency_dispatch as cd
from services.solver_service import SolverConfig, build_lp_chain
from tests.test_island_hourly import _REQ  # a minimal valid requirements block

H = 8760.0
VOLL = 10_000.0
GRID_LOSS = {"kind": "grid_loss", "frequency_per_year": 1.0, "duration_h": 8.0}


def _site():
    n = pypsa.Network()
    n.set_snapshots(range(4))
    n.snapshot_weightings.loc[:, :] = H / 4
    n.add("Bus", "site")
    n.add("Bus", "grid")
    n.add("Load", "dc", bus="site", p_set=10.0)
    n.add("Load", "office", bus="site", p_set=2.0)
    n.add("Generator", "grid_supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0)
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "diesel", bus="site", p_nom_extendable=True, capital_cost=100.0, marginal_cost=200.0)
    return n


def _project(tmp_path, critical=("dc",)):
    units = {x: {"kind": "load", "critical": x in critical} for x in ("dc", "office")}
    (tmp_path / "island_config.json").write_text(json.dumps({"units": units, "requirements": _REQ}))
    return tmp_path


def _cfg(**kw):
    return replace(SolverConfig(), voll=VOLL, **kw)


def _ctx(n, cfg, storage):
    return types.SimpleNamespace(network=n, solver_state={"solver_config": cfg}, storage_dir=storage,
                                 user_ts={}, network_revision=0)


def _fp(n, cfg, storage):
    return W._network_input_fingerprint(_ctx(n, cfg, storage)), W._network_input_fingerprint(
        _ctx(n, cfg, storage), exact=True)


def _ic(cfg):
    return assumptions_digest(finance=None, commercial=None, dispatch=None, packs={}, solver=asdict(cfg))[0]


# ── inert when off ───────────────────────────────────────────────────────────


def test_off_the_field_is_out_of_the_config_line_and_the_ic_digest():
    """Empty is off: the config hashes as one that predates the field (the master pins in
    test_input_fingerprint_one_walk hold the template digests themselves)."""
    cfg = _cfg()
    assert "contingency_scenarios" not in goal_free_config(cfg)
    before = {k: v for k, v in asdict(cfg).items() if k != "contingency_scenarios"}
    assert _ic(cfg) == assumptions_digest(finance=None, commercial=None, dispatch=None, packs={},
                                          solver=before)[0]


def test_off_the_fingerprint_has_no_block(tmp_path, monkeypatch):
    texts = []
    real = W.hashlib.sha256
    monkeypatch.setattr(W, "hashlib", types.SimpleNamespace(sha256=lambda b: texts.append(b.decode()) or real(b)))
    _fp(_site(), _cfg(), str(_project(tmp_path)))
    assert texts and not any("contingency-dispatch/1" in t for t in texts)
    assert cd.fingerprint_part(_site(), _cfg(), str(tmp_path)) is None


# ── on: the resolved inputs move the digests ─────────────────────────────────


def test_on_the_fingerprint_and_ic_digest_move_with_every_resolved_input(tmp_path):
    n = _site()
    storage = str(_project(tmp_path))
    off = _fp(n, _cfg(), storage)
    on = _fp(n, _cfg(contingency_scenarios=[GRID_LOSS]), storage)
    assert on[0] != off[0] and on[1] != off[1]
    longer = _fp(n, _cfg(contingency_scenarios=[{**GRID_LOSS, "duration_h": 9.0}]), storage)
    assert longer[0] != on[0]
    _project(tmp_path, critical=("dc", "office"))  # the sidecar, outside network and config
    assert _fp(n, _cfg(contingency_scenarios=[GRID_LOSS]), storage)[0] not in (on[0], off[0])
    assert _ic(_cfg(contingency_scenarios=[GRID_LOSS])) != _ic(_cfg())


def test_a_refusal_is_hashed_as_invalid_not_dropped(tmp_path):
    part = cd.fingerprint_part(_site(), _cfg(contingency_scenarios=[{"kind": "common_cause", "group": "x"}]),
                               str(_project(tmp_path)))
    assert "invalid" in json.loads(part)


# ── the solve chain ──────────────────────────────────────────────────────────


def test_off_the_chain_is_untouched_and_a_stale_record_dropped():
    n = _site()
    n.meta[cd.META_KEY] = {"inputs": "stale"}
    seen = []

    def spy(net, sns):
        seen.append((net, list(sns)))

    assert cd._wrap_with_contingency_dispatch(n, spy, _cfg()) is spy
    assert cd.META_KEY not in n.meta and seen == []


@pytest.fixture
def project(tmp_path, monkeypatch):
    storage = str(_project(tmp_path))
    real = cd.project_inputs
    monkeypatch.setattr(cd, "project_inputs", lambda storage_=None: real(storage))
    return storage


def test_the_chain_adds_stage_two_and_the_record_is_kept_with_its_scope(project):
    n = _site()
    fn = build_lp_chain(n, _cfg(contingency_scenarios=[GRID_LOSS]), None)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    rec = cd.finish(n)
    assert rec is n.meta[cd.META_KEY]
    assert rec["inputs"]["critical_loads"] == ["dc"]
    assert rec["inputs"]["scenarios"][0]["outaged"] == [["Link", "import"]]
    out = rec["result"]
    assert out["cost"]["normal"] + out["cost"]["emergency"] == pytest.approx(out["total"])
    assert out["scenarios"]["grid_loss"]["covered"]  # the diesel is built for it at voll 10k
    assert set(out["scope"]) >= {"coverage", "normal_stage", "network", "time_base", "not_modelled_not_credited"}
    json.dumps(rec)  # the network's meta stores it as JSON


def test_the_record_survives_a_netcdf_round_trip(project, tmp_path):
    n = _site()
    n.optimize(solver_name="highs", extra_functionality=build_lp_chain(
        n, _cfg(contingency_scenarios=[GRID_LOSS]), None))
    rec = cd.finish(n)
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    assert pypsa.Network(path).meta[cd.META_KEY]["result"]["scope"] == rec["result"]["scope"]


@pytest.mark.parametrize(
    "cfg, needle",
    [
        (_cfg(contingency_scenarios=[GRID_LOSS], solve_strategy="rolling"), "'rolling' solve strategy"),
        (replace(SolverConfig(), contingency_scenarios=[GRID_LOSS]), "voll: must be a finite number > 0"),
    ],
)
def test_the_chain_refuses_before_any_build(project, cfg, needle):
    with pytest.raises(cd.ContingencyDispatchError, match=needle):
        build_lp_chain(_site(), cfg, None)


def test_a_project_without_a_critical_load_is_refused(tmp_path, monkeypatch):
    storage = str(_project(tmp_path, critical=()))
    real = cd.project_inputs
    monkeypatch.setattr(cd, "project_inputs", lambda storage_=None: real(storage))
    with pytest.raises(cd.ContingencyDispatchError, match="no critical load to cover"):
        build_lp_chain(_site(), _cfg(contingency_scenarios=[GRID_LOSS]), None)


def test_finish_without_the_rule_is_none():
    assert cd.finish(_site()) is None
