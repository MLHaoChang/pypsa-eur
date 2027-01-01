"""Regression coverage for a failed final margin apply and its rollback."""

import pytest

from tests.test_adequacy_margin_loop import (
    DRAWS,
    SEED,
    _Stubs,
    _install_stubs,
    _poll,
    _setup,
    _start,
)


def test_failed_final_margin_apply_restores_base_config_and_plan(
    client, install_network, session_ctx, monkeypatch
):
    import services.solver_service as solver_mod

    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)
    base = client.get("/api/simulation/solver_config").json()
    real_run = solver_mod.run_simulation
    ctx = session_ctx(client)
    network = ctx.network
    network.meta["test_live_plan"] = "prior"
    calls = []

    def fail_first_final_then_restore(cfg, network, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        if len(calls) == 1:
            # Model a solve that changed live dispatch before returning an
            # ordinary rejected condition. A concurrent config PUT changes a
            # separate field while the project lock remains held.
            network.meta["test_live_plan"] = "partial final plan"
            with ctx.solver_state_lock:
                from dataclasses import replace

                ctx.solver_state["solver_config"] = replace(
                    ctx.solver_state["solver_config"], voll=7777.0)
            return "error", "validation_failed"
        network.meta["test_live_plan"] = "prior"
        return real_run(cfg, network, lock, *args, **kwargs)

    monkeypatch.setattr(solver_mod, "run_simulation", fail_first_final_then_restore)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] != "met", body
    assert body["final"] is None, body
    assert body["base_restored"] is True, body
    assert calls[0] == pytest.approx(max(row["lever_value"] for row in body["iterations"]))
    assert calls[1] == pytest.approx(base["reserve_margin"])
    assert stubs.restore_cfgs[-1].reserve_margin == pytest.approx(
        base["reserve_margin"]
    )
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(base["reserve_margin"])
    assert current["voll"] == pytest.approx(7777.0)
    assert network.meta["test_live_plan"] == "prior"
    assert "final re-solve failed" in body["verdict"].lower()
    assert "previous solver settings and plan were restored" in body["verdict"]


def test_successful_final_margin_apply_keeps_certified_plan(
    client, install_network, monkeypatch
):
    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)

    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "met", body
    assert body["base_restored"] is True, body
    assert len(stubs.restore_cfgs) == 1
    assert stubs.restore_cfgs[0].reserve_margin == pytest.approx(body["lever_star"])
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(body["lever_star"])


def test_failed_final_and_rollback_solves_do_not_claim_restoration(
    client, install_network, session_ctx, monkeypatch
):
    import services.solver_service as solver_mod
    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)
    ctx = session_ctx(client)
    network = ctx.network
    network.meta["test_live_plan"] = "prior"
    calls = []

    def fail_both_solves(cfg, live, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        live.meta["test_live_plan"] = "partial final plan"
        raise RuntimeError("solve failed")

    monkeypatch.setattr(solver_mod, "run_simulation", fail_both_solves)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "failed", body
    assert body["confident"] is False, body
    assert body["final"] is None, body
    assert body["base_restored"] is False, body
    assert len(calls) == 2
    assert network.meta["test_live_plan"] == "partial final plan"
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(0.10)
    assert "previous plan could not be restored" in body["verdict"]
