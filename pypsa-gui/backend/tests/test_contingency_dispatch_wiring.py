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
    n.add(
        "Generator",
        "diesel",
        bus="site",
        p_nom_extendable=True,
        capital_cost=100.0,
        marginal_cost=200.0,
    )
    return n


def _project(tmp_path, critical=("dc",)):
    units = {x: {"kind": "load", "critical": x in critical} for x in ("dc", "office")}
    (tmp_path / "island_config.json").write_text(
        json.dumps({"units": units, "requirements": _REQ})
    )
    return tmp_path


def _cfg(**kw):
    return replace(SolverConfig(), voll=VOLL, **kw)


def _ctx(n, cfg, storage):
    return types.SimpleNamespace(
        network=n,
        solver_state={"solver_config": cfg},
        storage_dir=storage,
        user_ts={},
        network_revision=0,
    )


def _fp(n, cfg, storage):
    return W._network_input_fingerprint(
        _ctx(n, cfg, storage)
    ), W._network_input_fingerprint(_ctx(n, cfg, storage), exact=True)


def _ic(cfg):
    return assumptions_digest(
        finance=None, commercial=None, dispatch=None, packs={}, solver=asdict(cfg)
    )[0]


# ── inert when off ───────────────────────────────────────────────────────────


# Recorded on master e2c64f67 (before the field existed) for `_site()` with voll 10k (GK A (63) D2: literals).
MASTER_FP_PLAIN = "7cd78a3caff03e500073f108c9e7b9fed806f287142c9c633d7048613ac7f2bc"
MASTER_FP_EXACT = "b6c2f0b42d63633a29cfe38550ed16f4e47110cdaafb6068896aa83d392fc7e2"
MASTER_IC = "1b0bfe4f1a070e854dbbaed83cca2a3d"


@pytest.mark.parametrize("storage", ["none", "sidecar"])
def test_off_the_digests_are_masters(storage, tmp_path):
    """Empty is off: the fingerprint (plain and exact) and the IC digest are master's, with or without a
    project sidecar to read."""
    where = None if storage == "none" else str(_project(tmp_path))
    assert _fp(_site(), _cfg(), where) == (MASTER_FP_PLAIN, MASTER_FP_EXACT)
    assert _ic(_cfg()) == MASTER_IC


def test_off_the_field_is_out_of_the_config_line_and_the_ic_digest():
    """Empty is off: the config hashes as one that predates the field (the master pins in
    test_input_fingerprint_one_walk hold the template digests themselves)."""
    cfg = _cfg()
    assert "contingency_scenarios" not in goal_free_config(cfg)
    before = {k: v for k, v in asdict(cfg).items() if k != "contingency_scenarios"}
    assert (
        _ic(cfg)
        == assumptions_digest(
            finance=None, commercial=None, dispatch=None, packs={}, solver=before
        )[0]
    )


def test_off_the_fingerprint_has_no_block(tmp_path, monkeypatch):
    texts = []
    real = W.hashlib.sha256
    monkeypatch.setattr(
        W,
        "hashlib",
        types.SimpleNamespace(sha256=lambda b: texts.append(b.decode()) or real(b)),
    )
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
    longer = _fp(
        n, _cfg(contingency_scenarios=[{**GRID_LOSS, "duration_h": 9.0}]), storage
    )
    assert longer[0] != on[0]
    _project(
        tmp_path, critical=("dc", "office")
    )  # the sidecar, outside network and config
    assert _fp(n, _cfg(contingency_scenarios=[GRID_LOSS]), storage)[0] not in (
        on[0],
        off[0],
    )
    assert _ic(_cfg(contingency_scenarios=[GRID_LOSS])) != _ic(_cfg())


def test_a_refusal_is_hashed_as_invalid_not_dropped(tmp_path):
    part = cd.fingerprint_part(
        _site(),
        _cfg(contingency_scenarios=[{"kind": "common_cause", "group": "x"}]),
        str(_project(tmp_path)),
    )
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
    monkeypatch.setattr(cd, "project_inputs", lambda storage_=None, **_: real(storage))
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
    assert out["cost"]["normal"] + out["cost"]["emergency"] == pytest.approx(
        out["total"]
    )
    assert out["scenarios"]["grid_loss"][
        "covered"
    ]  # the diesel is built for it at voll 10k
    assert set(out["scope"]) >= {
        "coverage",
        "normal_stage",
        "network",
        "time_base",
        "not_modelled_not_credited",
    }
    json.dumps(rec)  # the network's meta stores it as JSON


def test_the_record_survives_a_netcdf_round_trip(project, tmp_path):
    n = _site()
    n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(
            n, _cfg(contingency_scenarios=[GRID_LOSS]), None
        ),
    )
    rec = cd.finish(n)
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    assert (
        pypsa.Network(path).meta[cd.META_KEY]["result"]["scope"]
        == rec["result"]["scope"]
    )


@pytest.mark.parametrize(
    "cfg, needle",
    [
        (
            _cfg(contingency_scenarios=[GRID_LOSS], solve_strategy="rolling"),
            "'rolling' solve strategy",
        ),
        (
            replace(SolverConfig(), contingency_scenarios=[GRID_LOSS]),
            "voll: must be a finite number > 0",
        ),
    ],
)
def test_the_chain_refuses_before_any_build(project, cfg, needle):
    with pytest.raises(cd.ContingencyDispatchError, match=needle):
        build_lp_chain(_site(), cfg, None)


def test_a_project_without_a_critical_load_is_refused(tmp_path, monkeypatch):
    storage = str(_project(tmp_path, critical=()))
    real = cd.project_inputs
    monkeypatch.setattr(cd, "project_inputs", lambda storage_=None, **_: real(storage))
    with pytest.raises(cd.ContingencyDispatchError, match="no critical load to cover"):
        build_lp_chain(_site(), _cfg(contingency_scenarios=[GRID_LOSS]), None)


def test_finish_with_another_runs_model_is_none():
    """A model without this run's stage-2 shed variables is not this run's: no record."""
    import linopy

    n = _site()
    n.__dict__[cd.PENDING_ATTR] = {"scenarios": [{"name": "grid_loss"}]}
    m = linopy.Model()
    m.add_variables(lower=0, name="other")
    n._model = m
    assert cd.finish(n) is None
    assert cd.META_KEY not in n.meta


def test_finish_without_the_rule_is_none():
    assert cd.finish(_site()) is None


# ── D2: every value from outside the network and the config moves the digest ─


def _dc_project(tmp_path, beta=0.1):
    from project_templates import eh_templates as T
    from services.adequacy import ram_inputs as R

    n = T.build_eh_datacenter()
    units = {"it_load": {"kind": "load", "critical": True}}
    (tmp_path / "island_config.json").write_text(
        json.dumps({"units": units, "requirements": _REQ})
    )
    version = R.load_groups(tmp_path).version
    R.save_groups(
        tmp_path,
        version,
        [
            {
                "name": "gas",
                "kind": "gas_supply",
                "members": ["genset_1", "genset_2"],
                "beta": beta,
            }
        ],
        lambda g: None,
    )
    return n, str(tmp_path)


CC = {"kind": "common_cause", "group": "gas"}


def test_common_cause_sources_are_hashed_and_each_reader_moves_the_digest(tmp_path):
    n, storage = _dc_project(tmp_path)
    cfg = _cfg(contingency_scenarios=[CC])
    part = json.loads(cd.fingerprint_part(n, cfg, storage))
    src = part["common_cause"][0]
    assert (
        src["group"] == "gas"
        and src["beta"] == 0.1
        and set(src["members"]) == {"genset_1", "genset_2"}
    )
    base = _fp(n, cfg, storage)[0]
    # the RAM sidecar's β (ram_inputs.load_groups)
    _dc_project(tmp_path, beta=0.2)
    beta = _fp(n, cfg, storage)[0]
    assert beta != base
    # a member's outage rate and MTTR (the network's outage columns, read through rbd.template_rbd)
    n.generators.loc["genset_1", ["outage_rate_value", "mttr_hours"]] = (0.06, 24.0)
    rate = _fp(n, cfg, storage)[0]
    assert rate != beta
    n.generators.loc["genset_1", "mttr_hours"] = 48.0
    assert _fp(n, cfg, storage)[0] != rate


# ── D4: the schema mirror ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "grid_loss", "frequency_per_year": float("inf")},
        {"kind": "grid_loss", "frequency_per_year": float("nan")},
        {"kind": "grid_loss", "frequency_per_year": 0},
        {"kind": "grid_loss", "duration_h": -1.0},
        {"kind": "grid_loss", "duration_h": True},
        {"kind": "grid_loss", "beta": 0.1},
        {"kind": "storm"},
        {"kind": "grid_loss", "outaged": [["Load", "dc"]]},
    ],
)
def test_the_schema_refuses_a_bad_entry(entry):
    from pydantic import ValidationError

    from models.schemas import SolverConfigSchema

    with pytest.raises(ValidationError):
        SolverConfigSchema(contingency_scenarios=[entry])


def test_the_schema_takes_a_good_entry():
    from models.schemas import SolverConfigSchema

    s = SolverConfigSchema(
        contingency_scenarios=[{**GRID_LOSS, "outaged": [["Link", "import"]]}]
    )
    assert s.contingency_scenarios[0].frequency_per_year == 1.0


# ── D5: the refusal reaches the user by name ─────────────────────────────────


def test_run_simulation_reports_the_refusal_by_name(monkeypatch):
    import queue
    import threading

    from services.failure_taxonomy import classify_failure
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    monkeypatch.setattr(cd, "project_inputs", lambda storage=None, **_: (None, ()))
    n = _site()
    PyPSAService.set_network(n)
    status, condition = run_simulation(
        _cfg(contingency_scenarios=[GRID_LOSS]),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    assert status == "error"
    assert condition.startswith(
        "contingency_refused: critical_loads: the project has no island_config.json"
    )
    assert classify_failure(status, condition)["category"] == "contingency_refused"


def test_the_sizing_loop_reports_the_refusal_by_name(monkeypatch):
    from services.adequacy import sizing_loop_runner as slr
    from tests.test_sizing_loop_runner import _config, _inputs, _tiny

    monkeypatch.setattr(cd, "project_inputs", lambda storage=None, **_: (None, ()))
    out = slr.run_sizing(
        _tiny(), _config(voll=VOLL, contingency_scenarios=[GRID_LOSS]), _inputs()
    )
    assert out["status"] != "converged"
    words = "ContingencyDispatchError: critical_loads: the project has no island_config.json"
    assert any(words in str(r.get("condition", "")) for r in out["rounds"]), out[
        "rounds"
    ]


# ── D6: the critical loads ───────────────────────────────────────────────────


def test_a_project_without_an_island_sidecar_is_refused_by_name(tmp_path, monkeypatch):
    real = cd.project_inputs
    monkeypatch.setattr(
        cd, "project_inputs", lambda storage_=None, **_: real(str(tmp_path))
    )
    with pytest.raises(cd.ContingencyDispatchError, match="no island_config.json"):
        build_lp_chain(_site(), _cfg(contingency_scenarios=[GRID_LOSS]), None)


def test_an_unreadable_island_sidecar_is_refused_by_name(tmp_path):
    (tmp_path / "island_config.json").write_text("{not json")
    with pytest.raises(
        cd.ContingencyDispatchError, match="is not a valid island config"
    ):
        cd.project_inputs(str(tmp_path))


def test_an_island_sidecar_that_cannot_be_read_is_refused_by_name(
    tmp_path, monkeypatch
):
    """Bytes that are not text, or a read the OS refuses, are the named refusal, never a raw error."""
    side = tmp_path / "island_config.json"
    side.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(cd.ContingencyDispatchError, match="cannot be read"):
        cd.project_inputs(str(tmp_path))
    from services.adequacy import island_config

    def refused(path):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(island_config, "load_island_config", refused)
    with pytest.raises(
        cd.ContingencyDispatchError,
        match=r"island_config.json cannot be read: .*Permission denied",
    ):
        cd.project_inputs(str(tmp_path))


# ── D7: old records ──────────────────────────────────────────────────────────


def test_a_run_without_the_rule_keeps_its_meta_as_it_was():
    n = _site()
    n.meta["other"] = {"kept": 1}
    n.optimize(solver_name="highs", extra_functionality=build_lp_chain(n, _cfg(), None))
    # Every solve says whether it holds the reserves for running without the grid (``held_reserves``).
    off = {"island_reserves": {"state": "off", "why": None}}
    assert cd.finish(n) is None and n.meta == {"other": {"kept": 1}, **off}


def test_the_stored_split_sums_to_the_total_exactly(project):
    n = _site()
    n.optimize(
        solver_name="highs",
        extra_functionality=build_lp_chain(
            n, _cfg(contingency_scenarios=[GRID_LOSS]), None
        ),
    )
    out = cd.finish(n)["result"]
    assert out["cost"]["normal"] + out["cost"]["emergency"] == out["total"]
    assert out["cost"]["emergency"] == sum(v["cost"] for v in out["scenarios"].values())


def test_the_solve_route_reports_the_refusal_by_name(
    client, install_network, session_state, monkeypatch
):
    monkeypatch.setattr(cd, "project_inputs", lambda storage=None, **_: (None, ()))
    install_network(_site())
    client.get("/api/network/meta")  # resolve the client's session context
    session_state(client)["solver_config"] = _cfg(contingency_scenarios=[GRID_LOSS])
    assert client.post("/api/simulation/run").status_code == 200
    state = session_state(client)
    state["thread"].join(timeout=90)
    words = "contingency_refused: critical_loads: the project has no island_config.json"
    assert str(state["condition"]).startswith(words), state["condition"]
    status = client.get("/api/simulation/status").json()
    assert str(status["condition"]).startswith(words), status


def test_a_group_the_diagram_refuses_is_refused_by_name(tmp_path):
    from services.adequacy import ram_inputs as R

    n, storage = _dc_project(tmp_path)
    R.save_groups(
        tmp_path,
        R.load_groups(tmp_path).version,
        [
            {
                "name": "gas",
                "kind": "gas_supply",
                "members": ["genset_1", "nowhere"],
                "beta": 0.1,
            }
        ],
        lambda g: None,
    )
    island, groups = cd.project_inputs(storage)
    with pytest.raises(cd.ContingencyDispatchError, match="^common cause groups: "):
        cd.resolve(n, [CC], island=island, groups=groups)


def test_an_unreadable_ram_sidecar_is_refused_by_name(tmp_path):
    from services.adequacy.ram_inputs import CC_FILE

    _project(tmp_path)
    (tmp_path / CC_FILE).write_text("{not json")
    with pytest.raises(cd.ContingencyDispatchError, match="^common cause groups: "):
        cd.project_inputs(str(tmp_path))


def test_only_the_groups_common_cause_entries_name_are_resolved(tmp_path):
    n, storage = _dc_project(tmp_path)
    island, groups = cd.project_inputs(storage)
    _, _, sources = cd.resolve(
        n, [{**GRID_LOSS, "group": "gas"}], island=island, groups=groups
    )
    assert sources == []
    with pytest.raises(cd.ContingencyDispatchError, match="not a mapping"):
        cd.resolve(n, ["grid_loss"], island=island, groups=groups)


def test_project_inputs_reads_the_solving_projects_folder(tmp_path, monkeypatch):
    from services.pypsa_service import PyPSAService

    storage = str(_project(tmp_path))
    monkeypatch.setattr(
        PyPSAService, "solve_target_context", staticmethod(lambda: None)
    )
    assert cd.project_inputs() == (None, ())
    monkeypatch.setattr(
        PyPSAService,
        "solve_target_context",
        staticmethod(lambda: types.SimpleNamespace(storage_dir=None)),
    )
    assert cd.project_inputs() == (None, ())
    monkeypatch.setattr(
        PyPSAService,
        "solve_target_context",
        staticmethod(lambda: types.SimpleNamespace(storage_dir=storage)),
    )
    island, groups = cd.project_inputs()
    assert island["units"]["dc"]["critical"] is True and groups == ()


def test_a_none_field_or_strategy_reads_as_their_defaults():
    n = _site()
    seen = []
    assert (
        cd._wrap_with_contingency_dispatch(
            n, seen.append, _cfg(contingency_scenarios=None)
        )
        == seen.append
    )
    island = {"units": {"dc": {"kind": "load", "critical": True}}}
    cfg = _cfg(contingency_scenarios=[GRID_LOSS], solve_strategy=None)
    assert (
        cd._wrap_with_contingency_dispatch(n, None, cfg, inputs=(island, ()))
        is not None
    )


def test_finish_without_a_model_is_none():
    n = _site()
    n.meta[cd.META_KEY] = {"inputs": {}}
    assert cd.finish(n) is None


def test_a_refused_run_leaves_the_network_as_it_was(monkeypatch):
    """The refusal clause restores the modelling assumptions (the voll slack rows run_simulation adds)."""
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    monkeypatch.setattr(cd, "project_inputs", lambda storage=None, **_: (None, ()))
    n = _site()
    before = {
        c: list(n.components[c].static.index)
        for c in ("Generator", "Load", "Link", "Bus")
    }
    PyPSAService.set_network(n)
    log_q = queue.SimpleQueue()
    status, _ = run_simulation(
        _cfg(contingency_scenarios=[GRID_LOSS]),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        log_q,
        state_update=lambda **k: None,
    )
    assert status == "error"
    assert {c: list(n.components[c].static.index) for c in before} == before
    lines = []
    while not log_q.empty():
        lines.append(str(log_q.get_nowait()))
    assert any(x.startswith("[PHASE] Refused: critical_loads:") for x in lines), lines
    assert not any("modelling restore after refusal failed" in x for x in lines), lines


def test_an_unsaved_project_hashes_as_refused_never_the_solving_projects(
    tmp_path, monkeypatch
):
    from services.pypsa_service import PyPSAService

    other = str(_project(tmp_path))
    monkeypatch.setattr(
        PyPSAService,
        "solve_target_context",
        staticmethod(lambda: types.SimpleNamespace(storage_dir=other)),
    )
    part = json.loads(
        cd.fingerprint_part(_site(), _cfg(contingency_scenarios=[GRID_LOSS]), None)
    )
    assert "no island_config.json" in part["invalid"]


def test_the_ram_sidecar_is_read_only_for_a_common_cause_entry(tmp_path):
    from services.adequacy.ram_inputs import CC_FILE

    storage = str(_project(tmp_path))
    (tmp_path / CC_FILE).write_text("{not json")
    part = json.loads(
        cd.fingerprint_part(_site(), _cfg(contingency_scenarios=[GRID_LOSS]), storage)
    )
    assert part["critical_loads"] == ["dc"]
    part = json.loads(
        cd.fingerprint_part(
            _site(), _cfg(contingency_scenarios=[GRID_LOSS, CC]), storage
        )
    )
    assert part["invalid"].startswith("common cause groups: ")


def test_a_refused_or_failed_run_leaves_no_record(project):
    n = _site()
    n.meta[cd.META_KEY] = {"inputs": "an earlier run"}
    build_lp_chain(
        n, _cfg(contingency_scenarios=[GRID_LOSS]), None
    )  # built, never solved
    assert cd.META_KEY not in n.meta
    assert cd.finish(n) is None  # no stage-2 model: nothing stored
    assert cd.META_KEY not in n.meta
    with pytest.raises(cd.ContingencyDispatchError):
        build_lp_chain(
            n, _cfg(contingency_scenarios=[{**GRID_LOSS, "name": "normal"}]), None
        )
    assert cd.META_KEY not in n.meta and cd.PENDING_ATTR not in n.__dict__


def test_a_finish_failure_is_reported_and_the_solve_restores(monkeypatch, project):
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    def boom(n):
        raise RuntimeError("boom")

    monkeypatch.setattr(cd, "finish", boom)
    n = _site()
    n.generators.loc["diesel", "p_nom_max"] = (
        100.0  # preflight wants a finite bound for a real solve
    )
    gens = list(n.generators.index)
    PyPSAService.set_network(n)
    log_q = queue.SimpleQueue()
    status, _ = run_simulation(
        _cfg(contingency_scenarios=[GRID_LOSS]),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        log_q,
        state_update=lambda **k: None,
    )
    lines = []
    while not log_q.empty():
        lines.append(str(log_q.get_nowait()))
    assert status in ("ok", "optimal"), lines[-5:]
    assert any(
        "Contingency co-optimisation result not stored: boom" in x for x in lines
    )
    assert list(n.generators.index) == gens  # the restores after it still ran
