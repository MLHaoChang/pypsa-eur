# ruff: noqa: F811 -- imported pytest fixtures are used as arguments.
"""TCU 12-14: one reader of a stored discount rate, the solver-settings PUT's rate rule, and the typed
refusal of a part the annuity cannot take."""

from __future__ import annotations

import copy
import json
import math

import pytest

from services import network_crud
from services.solver import periodized_costs as pc
from tests.test_bulk_part_rederive import BATTERY, BULK, _network
from tests.test_owned_cost_writers import _bundle_of, _import_bundle, _with_member

HUGE_LIFE = 1.0e6  # (1 + 0.07) ** 1e6 overflows


# ── 12 ──────────────────────────────────────────────────────────────────────
def test_rate_in_force_is_the_one_reader_and_refuses_a_null():
    assert pc.rate_in_force(0.05) == 0.05 and pc.rate_in_force(0) == 0.0
    for bad in (None, True, "0.05", float("nan"), -1.0):
        with pytest.raises(ValueError):
            pc.rate_in_force(bad)


def test_the_rate_in_force_with_no_project_config_is_the_solver_config_default(
    monkeypatch,
):
    from services.solver_service import SolverConfig
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService, "get_solver_state", staticmethod(lambda: {}))
    assert network_crud._global_discount_rate() == SolverConfig().discount_rate


def test_a_stored_null_rate_refuses_a_writer_not_reads_as_a_default(monkeypatch):
    from fastapi import HTTPException
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    cfg = SolverConfig()
    cfg.discount_rate = None
    monkeypatch.setattr(
        PyPSAService, "get_solver_state", staticmethod(lambda: {"solver_config": cfg})
    )
    with pytest.raises(HTTPException) as e:
        network_crud._global_discount_rate()
    assert (
        e.value.status_code == 422
        and e.value.detail["error_kind"] == "invalid_discount_rate"
    )


def test_a_bundle_with_a_null_rate_is_refused(
    client, install_network, session_ctx, project_row
):
    data = _with_member(
        _bundle_of(client, install_network, _network()),
        "solver_config.json",
        b'{"discount_rate": null}',
    )
    r = _import_bundle(client, data, "tcu12_nullrate")
    assert (
        r.status_code == 422 and r.json()["detail"]["error_kind"] == "import_unreadable"
    )
    assert project_row("tcu12_nullrate") is None


def test_loading_a_project_with_a_null_rate_is_refused_and_the_open_project_stays(
    client, install_network, session_ctx, project_row
):
    from services import project_registry

    _bundle_of(client, install_network, _network(), name="tcu12_bad")
    open_net = install_network(_network(), name="tcu12_open")
    r = client.post("/api/projects/tcu12_open", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    row = project_row("tcu12_bad")
    (project_registry.project_dir(row) / "solver_config.json").write_text(
        '{"discount_rate": null}'
    )
    before = copy.deepcopy(vars(session_ctx(client).solver_state.get("solver_config")))
    r = client.get("/api/projects/tcu12_bad")
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "invalid_solver_config_rate"
    assert "solver_config.json" in d["message"] and "None" in d["message"]
    ctx = session_ctx(client)
    assert ctx.network is open_net
    assert vars(ctx.solver_state.get("solver_config")) == before


# ── 13 ──────────────────────────────────────────────────────────────────────
PUT = "/api/simulation/solver_config"


@pytest.mark.parametrize("bad", [-2, -1, float("nan"), float("inf"), True, "0.05"])
def test_the_put_refuses_a_bad_rate_and_stores_nothing(client, install_network, bad):
    install_network(_network())
    ok = client.put(PUT, json={"discount_rate": 0.05})
    assert ok.status_code == 200, ok.text
    stored = client.get(PUT).json()
    body = json.dumps({"discount_rate": bad, "voll": 1234.0})
    r = client.put(PUT, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_discount_rate"
    assert str(bad) in detail["message"]
    assert client.get(PUT).json() == stored


@pytest.mark.parametrize("good", [0.0, 0, 1, 0.12])
def test_the_put_stores_a_valid_rate(client, install_network, good):
    install_network(_network())
    r = client.put(PUT, json={"discount_rate": good})
    assert r.status_code == 200, r.text
    assert client.get(PUT).json()["discount_rate"] == good


# ── 14 ──────────────────────────────────────────────────────────────────────
def _stored(n, name="bess"):
    return n.storage_units.loc[name].to_dict()


def _same(a, b):
    return all(
        x == y or (isinstance(x, float) and math.isnan(x) and math.isnan(y))
        for x, y in zip(a.values(), b.values())
    )


def _assert_typed(r, row="bess"):
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["error_kind"] == "invalid_edit_value"
    assert f"“{row}”" in d["message"] and "annuitised" in d["message"]


def test_the_single_edit_names_the_part():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        network_crud._check_investment_parts(
            "StorageUnit",
            {**BATTERY, "inv_power_lifetime": HUGE_LIFE},
            row={"max_hours": 2.0},
            name="bess",
        )
    assert "power part 1e+06 years" in e.value.detail["message"]


def test_a_single_edit_of_an_overflowing_lifetime_is_refused_and_writes_nothing(
    client, install_network
):
    n = install_network(_network())
    before = _stored(n)
    r = client.put(
        "/api/network/storage_units/bess",
        json={"name": "bess", "bus": "B1", "inv_power_lifetime": HUGE_LIFE},
    )
    _assert_typed(r)
    assert _same(_stored(n), before)


def test_a_single_edit_with_an_own_rate_of_minus_two_is_refused(
    client, install_network
):
    n = install_network(_network())
    before = _stored(n)
    r = client.put(
        "/api/network/storage_units/bess",
        json={"name": "bess", "bus": "B1", "discount_rate": -2.0},
    )
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert (
        d["error_kind"] == "invalid_edit_value"
        and "“bess”" in d["message"]
        and "discount rate" in d["message"]
    )
    assert _same(_stored(n), before)


def test_a_create_of_an_overflowing_lifetime_is_refused(client, install_network):
    n = install_network(_network())
    r = client.post(
        "/api/network/storage_units",
        json={
            "name": "new",
            "bus": "B1",
            "p_nom": 1.0,
            "max_hours": 2.0,
            **{**BATTERY, "inv_power_lifetime": HUGE_LIFE},
        },
    )
    _assert_typed(r, "new")
    assert "new" not in n.storage_units.index


def test_a_bulk_edit_of_an_overflowing_lifetime_is_refused_and_writes_nothing(
    client, install_network
):
    n = install_network(_network())
    before = {k: _stored(n, k) for k in ("bess", "bess2")}
    r = client.patch(
        BULK,
        json={
            "component_class": "StorageUnit",
            "names": ["bess", "bess2"],
            "updates": {"inv_power_lifetime": HUGE_LIFE},
        },
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "invalid_edit_value"
    assert all(_same(_stored(n, k), before[k]) for k in before)


def test_a_bundle_import_of_an_overflowing_lifetime_is_refused(
    client, install_network, project_row
):
    n = _network()
    n.storage_units.at["bess2", "inv_power_lifetime"] = HUGE_LIFE
    data = _bundle_of(client, install_network, n)
    r = _import_bundle(client, data, "tcu14_big")
    _assert_typed(r, "bess2")
    assert project_row("tcu14_big") is None


def test_the_assistants_edit_and_the_shipped_engine_refuse_with_the_typed_words():
    from fastapi import HTTPException

    exc = HTTPException(422, {"error_kind": "invalid_edit_value", "message": "x"})
    assert network_crud.refusal_text(exc) == "x"
    assert network_crud.refusal_text(HTTPException(422, "plain")) == "plain"


def test_check_investment_parts_refuses_each_caller_shape():
    """The one checker every writer calls (single, bulk, assistant, experiment copy, shipped engine)."""
    from fastapi import HTTPException

    row = {"max_hours": 2.0}
    for parts, extra in (
        ({**BATTERY, "inv_power_lifetime": HUGE_LIFE}, {}),
        (dict(BATTERY), {"discount_rate": -2.0}),
    ):
        with pytest.raises(HTTPException) as e:
            network_crud._check_investment_parts(
                "StorageUnit", parts, row={**row, **extra}, name="bess"
            )
        assert (
            e.value.detail["error_kind"] == "invalid_edit_value"
            and "“bess”" in e.value.detail["message"]
        )


def test_refusal_text_reads_only_a_dict_that_has_a_message():
    from fastapi import HTTPException

    assert network_crud.refusal_text(HTTPException(422, {"code": "x"})) == str(
        {"code": "x"}
    )
    assert (
        network_crud.refusal_text(HTTPException(422, "has a message in it"))
        == "has a message in it"
    )


@pytest.mark.parametrize("body", ['{"voll": 5000.0}', None])
def test_a_project_without_a_stored_rate_or_file_still_loads_at_the_default(
    client, install_network, project_row, body
):
    from services import project_registry
    from services.solver_service import SolverConfig

    _bundle_of(client, install_network, _network(), name="tcu12_norate")
    path = (
        project_registry.project_dir(project_row("tcu12_norate")) / "solver_config.json"
    )
    if body is None:
        path.unlink()
    else:
        path.write_text(body)
    r = client.get("/api/projects/tcu12_norate")
    assert r.status_code == 200, r.text
    assert network_crud._global_discount_rate() == SolverConfig().discount_rate


def test_a_length_change_rederive_of_an_unusable_own_rate_is_typed_not_raw():
    from fastapi import HTTPException

    n = _network()
    n.storage_units.at["bess", "discount_rate"] = -2.0
    with pytest.raises(HTTPException) as e:
        network_crud.rederive_scaled_parts(n, "StorageUnit", "bess", global_rate=0.07)
    assert (
        e.value.detail["error_kind"] == "invalid_edit_value"
        and "“bess”" in e.value.detail["message"]
    )


def test_an_unusable_project_rate_does_not_refuse_an_asset_with_its_own_rate(
    monkeypatch,
):
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    cfg = SolverConfig()
    cfg.discount_rate = None
    monkeypatch.setattr(
        PyPSAService, "get_solver_state", staticmethod(lambda: {"solver_config": cfg})
    )
    network_crud._check_investment_parts(
        "StorageUnit",
        dict(BATTERY),
        row={"max_hours": 2.0, "discount_rate": 0.05},
        name="bess",
    )
