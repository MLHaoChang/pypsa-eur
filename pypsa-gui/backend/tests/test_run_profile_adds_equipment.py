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
    client, install_network, monkeypatch
):
    import services.solver_service as solver_mod

    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)
    base = client.get("/api/simulation/solver_config").json()
    real_run = solver_mod.run_simulation
    calls = []

    def fail_first_final_then_restore(cfg, network, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        if len(calls) == 1:
            raise RuntimeError("final solve failed")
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
