# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Investment walk 2026-11-17, issue 01: the data-centre business case offers its
IT outputs through the routes.

The project is created from the template with the form's ``dc_load`` body; the
routes bind the solve with the spec that body stored (`linked_outputs.bind`),
so the preset's ``linked:contracted_it_kw`` and ``linked:it_energy`` lines
resolve with typed prices only."""

from __future__ import annotations

import pathlib
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from tests.test_business_case_options import OPTIONS_URL
from tests.test_business_case_routes import BC_URL, PRESET_URL, _bc_poll, _put
from tests.test_dc_backup import _stage_dc
from tests.test_investment_case_routes import (
    STUDY_URL as IC_URL,
)
from tests.test_investment_case_routes import (
    _fake_build,
    _poll,
    _put_fin,
    _s2_inputs,
)

IT_OUTPUTS = {"contracted_it_kw", "it_energy"}


def _dc_project(
    client, tmp_path, monkeypatch, project_row, install_network, tid, dc_load=None
):
    """A data-centre project created through the route (with the form's body when
    ``dc_load`` is a dict), its saved network solved and live. `fresh` is forced,
    as `solve_matches_inputs` reads it after a run through the solve route."""
    import dataclasses

    import routers.results as R
    from services import project_registry
    from services.business_case import linked_outputs as L
    from services.pypsa_service import PyPSAService
    from services.template_marker import read_marker

    _stage_dc(tmp_path, monkeypatch, tid)
    body = {"dc_load": dc_load} if dc_load is not None else None
    r = client.post(
        f"/api/projects/from_template/{tid}", params={"name": "dc_bc"}, json=body
    )
    assert r.status_code in (200, 201), r.text
    d = pathlib.Path(
        project_registry.project_dir(project_row(r.json().get("name", "dc_bc")))
    )
    n = pypsa.Network(str(d / "network.nc"))
    n.optimize(solver_name="highs")
    install_network(n)
    PyPSAService.get_active_context().storage_dir = str(d)
    monkeypatch.setattr(R, "_active_template_meta", lambda: read_marker(d))
    real = L.bind
    monkeypatch.setattr(
        L, "bind", lambda ctx, **kw: dataclasses.replace(real(ctx, **kw), fresh=True)
    )
    return d


def _typed_prices(bc: dict, kw_per_gpu: float | None = None) -> dict:
    """The preset with every empty price typed (a share takes none), and the contract
    indexation, typed quantity and capex life and share the preset leaves empty (walk issue 05, IB-B's: until it ships one)."""
    for ln in bc["inputs"]["lines"]:
        if ln.get("price") is None and ln.get("unit") != "share":
            ln["price"] = 100.0
        if ln.get("escalation") == "contract" and ln.get("indexation") is None:
            ln["indexation"] = 0.02
        if ln.get("quantity") is None and ln.get("quantity_source") in (None, "typed"):
            ln["quantity"] = 1000.0
        if ln.get("unit") == "share" and ln.get("quantity") is None:
            ln["quantity"] = 0.01
        if ln.get("kind") == "capex" and ln.get("life_years") is None:
            ln["life_years"] = 20
    if kw_per_gpu is not None:
        # A typed value is stated: the preset's assumed record goes, as the card does (C#19).
        bc["kw_per_gpu"] = kw_per_gpu
        bc["kw_per_gpu_assumed"] = None
    return bc


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_options_offer_the_it_outputs_on_a_project_made_with_the_form(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network, tid
):
    _dc_project(client, tmp_path, monkeypatch, project_row, install_network, tid, {})
    body = client.get(OPTIONS_URL).json()
    assert body["outputs_reason"] is None, body["outputs_reason"]
    ids = {o["id"] for o in body["outputs"]}
    assert IT_OUTPUTS <= ids
    assert body["units_by_source"]["linked"]["contracted_it_kw"]["revenue"] == [
        "kW_month"
    ]


@pytest.mark.parametrize(
    ("variant", "kw_per_gpu"), [("colocation", None), ("gpu_cloud", 1.25)]
)
def test_the_dc_preset_runs_with_typed_prices_only(
    client,
    tmp_path,
    monkeypatch,
    project_row,
    tmp_projects_dir,
    install_network,
    variant,
    kw_per_gpu,
):
    _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_datacenter", {}
    )
    _fake_build(monkeypatch)
    assert _put_fin(client, _s2_inputs()).status_code == 200
    r = client.post(IC_URL, json={})
    assert r.status_code == 200, r.text
    assert _poll(client)["status"] == "done"

    r = client.get(PRESET_URL, params={"variant": variant})
    assert r.status_code == 200, r.text
    bc = _typed_prices(r.json()["business_case"], kw_per_gpu)
    linked = {
        ln["quantity_source"].split(":", 1)[1].split("@", 1)[0]
        for ln in bc["inputs"]["lines"]
        if (ln.get("quantity_source") or "").startswith("linked:")
    }
    assert linked & IT_OUTPUTS, linked
    r = _put(client, bc)
    assert r.status_code == 200, r.text
    kinds = [x["refusal"] for x in client.get(OPTIONS_URL).json()["refusals"]]
    assert "linked_output_missing" not in kinds, kinds
    assert client.post(BC_URL).status_code == 200
    out = _bc_poll(client)
    assert out["status"] == "done", {
        k: out.get(k) for k in ("error", "error_code", "message", "field")
    }
    outputs = out["report"]["outputs"]
    for ln in bc["inputs"]["lines"]:
        src = ln.get("quantity_source") or ""
        if src.split(":", 1)[-1].split("@", 1)[0] in IT_OUTPUTS:
            assert outputs[ln["name"]]["status"] == "ok", (
                ln["name"],
                outputs[ln["name"]],
            )


def test_a_dc_project_without_the_form_body_offers_no_it_output(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network
):
    """No spec stored: the IT outputs are not offered (never read off a default spec)."""
    _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_datacenter"
    )
    body = client.get(OPTIONS_URL).json()
    assert not IT_OUTPUTS & {o["id"] for o in body["outputs"]}


def test_bind_reads_no_spec_off_a_context_without_a_project(caplog):
    """A scratch network has no project to read: no spec, and no warning that one
    does not read."""
    from services.business_case import linked_outputs as L

    with caplog.at_level("WARNING"):
        ctx = SimpleNamespace(
            network=pypsa.Network(), solver_state={}, storage_dir=None
        )
        assert L._project_dc(ctx) is None
        ctx = SimpleNamespace(network=pypsa.Network(), solver_state={})
        assert L._project_dc(ctx) is None
    assert "does not read" not in caplog.text


def test_bind_keeps_an_explicit_dc(monkeypatch):
    from services.business_case import linked_outputs as L

    monkeypatch.setattr(L, "_project_dc", lambda ctx: ("spec", "UTC"))
    monkeypatch.setattr("harness.calculations.solve_matches_inputs", lambda ctx: True)
    ctx = SimpleNamespace(network=pypsa.Network(), solver_state={})
    assert L.bind(ctx).dc == ("spec", "UTC")
    assert L.bind(ctx, dc=None).dc is None
    assert L.bind(ctx, dc=("s", "Europe/Berlin")).dc == ("s", "Europe/Berlin")


# ── GK B2 plan conditions ─────────────────────────────────────────────────────


def _bc_report(client, monkeypatch, variant, kw_per_gpu=None):
    _fake_build(monkeypatch)
    assert _put_fin(client, _s2_inputs()).status_code == 200
    assert client.post(IC_URL, json={}).status_code == 200
    assert _poll(client)["status"] == "done"
    bc = _typed_prices(
        client.get(PRESET_URL, params={"variant": variant}).json()["business_case"],
        kw_per_gpu,
    )
    assert _put(client, bc).status_code == 200
    assert client.post(BC_URL).status_code == 200
    out = _bc_poll(client)
    assert out["status"] == "done", out.get("error")
    return out


def _hash_of(spec, timezone, variant="colocation", tid="eh_datacenter"):
    """The business-case digest of ``variant`` on ``tid``'s network, its linked lines
    resolved with ``(spec, timezone)``."""
    import sys

    from models.business_case import BusinessCaseInputs
    from services.business_case import linked_outputs as L
    from services.business_case import presets as P
    from services.finance.business_case import business_case_hash
    from tests.fixtures.investment_case.sam import sam_case as S

    sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "project_templates"))
    import eh_templates as T

    n = T.BUILDERS[tid](load_spec=T.dc_load_spec(tid, {}))
    n.optimize(solver_name="highs")
    lost = {"lost_load_t": pd.DataFrame(index=n.snapshots)}  # no slack ran: none lost
    solve = L.LinkedSolve(network=n, fresh=True, lost_load=lost, dc=(spec, timezone))
    raw = _typed_prices(
        {"inputs": P.preset(tid, variant, currency="EUR").model_dump(mode="json")}
    )
    inputs = BusinessCaseInputs.model_validate(raw["inputs"])
    outputs = {
        ln.name: L.resolve(ln, n, solve, kw_per_gpu=1.25)
        for ln in inputs.lines
        if ln.source == "linked"
    }
    assert outputs and all(
        not isinstance(v, L.NotEvaluated) for v in outputs.values()
    ), outputs
    return business_case_hash(S.to_finance_case("s2"), inputs, outputs)


def test_a1_the_digest_moves_with_the_it_spec_and_with_nothing_else():
    """GK B2 A1: the digest hashes each linked line's bound amounts, so a spec or
    timezone that changes the IT amounts moves it, and one that does not leaves it; the backup setting (the one part
    of the spec editable after create, `dc_backup.save_backup`) is not read by the IT
    reader and leaves it."""
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "project_templates"))
    import eh_templates as T

    spec = T.dc_load_spec("eh_datacenter", {})
    base = _hash_of(spec, None)
    assert _hash_of(spec, None) == base
    smaller = spec.model_copy(
        update={"phases": [p.model_copy(update={"it_mw": 30.0}) for p in spec.phases]}
    )
    assert _hash_of(smaller, None) != base
    # The digest reads the amounts, not the spec: a timezone enters only through them.
    # On this whole-week network the utilisation's daily profile sums the same on any
    # clock, so neither the contracted capacity nor the IT energy moves.
    assert _hash_of(spec, "America/New_York") == base
    gpu = _hash_of(spec, None, "gpu_cloud")
    assert _hash_of(spec, "America/New_York", "gpu_cloud") == gpu
    assert _hash_of(smaller, None, "gpu_cloud") != gpu
    other_backup = spec.model_copy(update={"backup": None})
    assert other_backup != spec or spec.backup is None
    assert _hash_of(other_backup, None) == base


def _corrupt(d, bad: str) -> None:
    """Spoil the project's marker one way (GK B2 A2, N1)."""
    import json

    from services.template_marker import source_path

    path = source_path(d)
    if bad == "not_json":
        path.write_text("{not json")
        return
    meta = json.loads(path.read_text())
    if bad == "bad_phases":
        meta["dc_load"]["spec"]["phases"] = "x"
    elif bad == "planning_no_end_year":
        meta["planning"] = {"periods": [2030]}  # KeyError in project_spec
    elif bad == "planning_bad_year":
        meta["planning"] = {"periods": ["x"], "end_year": 2040}  # ValueError
    path.write_text(json.dumps(meta))


CORRUPT = ["not_json", "bad_phases", "planning_no_end_year", "planning_bad_year"]


@pytest.mark.parametrize("bad", CORRUPT)
def test_a2_a_corrupt_spec_drops_only_the_it_outputs(
    client,
    tmp_path,
    monkeypatch,
    project_row,
    tmp_projects_dir,
    install_network,
    caplog,
    bad,
):
    d = _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_datacenter", {}
    )
    _corrupt(d, bad)
    with caplog.at_level("WARNING"):
        body = client.get(OPTIONS_URL).json()
    assert body["outputs_reason"] is None
    ids = {o["id"] for o in body["outputs"]}
    assert any(i.startswith("capacity.") for i in ids) and not IT_OUTPUTS & ids
    if bad != "not_json":  # an unreadable marker is no template, not a bad spec
        assert "data-centre load spec does not read" in caplog.text


@pytest.mark.parametrize("bad", CORRUPT)
def test_a2_a_corrupt_spec_still_runs_a_case_with_no_it_line(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network, bad
):
    """GK B2 N1: the run route binds too (`results.py` 2693): a project whose spec or
    planning does not read still runs a business case that links no IT output."""
    from tests.test_business_case_routes import _bc, _line

    d = _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_datacenter", {}
    )
    _fake_build(monkeypatch)
    assert _put_fin(client, _s2_inputs()).status_code == 200
    assert client.post(IC_URL, json={}).status_code == 200
    assert _poll(client)["status"] == "done"
    _corrupt(d, bad)
    assert _put(client, _bc(_line())).status_code == 200
    assert client.post(BC_URL).status_code == 200
    out = _bc_poll(client)
    assert out["status"] == "done", out.get("error")


def test_a3_a_non_dc_template_reads_as_before(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network
):
    """GK B2 A3: on another template the options and the run's digest are master's,
    i.e. those of `bind(ctx, dc=None)` (master's `bind(ctx)`)."""
    from services.business_case import linked_outputs as L

    _dc_project(
        client, tmp_path, monkeypatch, project_row, install_network, "eh_h2_hub"
    )
    first = _bc_report(client, monkeypatch, "h2_offtake")
    now = client.get(OPTIONS_URL).json()
    with_project = L.bind
    monkeypatch.setattr(
        L, "bind", lambda ctx, **kw: with_project(ctx, **{"dc": None, **kw})
    )
    assert client.get(OPTIONS_URL).json() == now
    assert client.post(BC_URL).status_code == 200
    again = _bc_poll(client)
    assert (
        again["business_case_hash"]
        and again["business_case_hash"] == first["business_case_hash"]
    )


def test_a4_the_staged_campus_binds_its_template_timezone(
    client, tmp_path, monkeypatch, project_row, tmp_projects_dir, install_network
):
    """GK B2 A4: eh_datacenter_staged's `commercial.timezone` (`_dc_timezone`)."""
    from services.business_case import linked_outputs as L
    from services.pypsa_service import PyPSAService

    _dc_project(
        client,
        tmp_path,
        monkeypatch,
        project_row,
        install_network,
        "eh_datacenter_staged",
        {},
    )
    solve = L.bind(PyPSAService.get_active_context())
    assert solve.dc is not None and solve.dc[1] == "UTC"
    assert solve.dc[0].phases  # the stored spec, its phases from the form body
