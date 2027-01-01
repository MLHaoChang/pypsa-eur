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


def test_rejected_final_margin_apply_reverts_only_its_setting_and_marks_stale(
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

    def fail_final(cfg, network, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        # The solve changes live dispatch before returning a rejected status.
        # A concurrent config PUT changes another field during that window.
        network.meta["test_live_plan"] = "partial final plan"
        with ctx.solver_state_lock:
            from dataclasses import replace

            ctx.solver_state["solver_config"] = replace(
                ctx.solver_state["solver_config"], voll=7777.0)
        return "error", "validation_failed"

    monkeypatch.setattr(solver_mod, "run_simulation", fail_final)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "failed", body
    assert body["final"] is None, body
    assert body["nearest"] is None, body
    assert body["confident"] is False, body
    assert body["base_restored"] is False, body
    assert len(calls) == 1
    assert calls[0] == pytest.approx(max(row["lever_value"] for row in body["iterations"]))
    assert stubs.restore_cfgs == []
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(base["reserve_margin"])
    assert current["voll"] == pytest.approx(7777.0)
    assert network.meta["test_live_plan"] == "partial final plan"
    assert body["verdict"] == "The last calculation failed, results are out of date."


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


def test_concurrent_margin_change_is_not_overwritten_after_final_failure(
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

    def fail_final_after_user_margin_edit(cfg, live, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        live.meta["test_live_plan"] = "partial final plan"
        with ctx.solver_state_lock:
            from dataclasses import replace

            ctx.solver_state["solver_config"] = replace(
                ctx.solver_state["solver_config"], reserve_margin=0.25)
        return "error", "validation_failed"

    monkeypatch.setattr(solver_mod, "run_simulation", fail_final_after_user_margin_edit)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "failed", body
    assert body["confident"] is False, body
    assert body["final"] is None, body
    assert body["base_restored"] is False, body
    assert len(calls) == 1
    assert network.meta["test_live_plan"] == "partial final plan"
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(0.25)
    assert body["verdict"] == "The last calculation failed, results are out of date."
