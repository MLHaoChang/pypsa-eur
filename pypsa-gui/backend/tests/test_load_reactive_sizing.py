# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The converter sizing of a solve takes the reactive demand of its loads by the load flow's rule (LOAD-PF-2)."""

import json
import math
from types import SimpleNamespace

import pytest
import yaml

from services import campus_electrical_service as ces
from services import load_reactive
from services import workflow_tools as wt
from services.adequacy.sizing_loop_runner import run_sizing
from services.provenance_graph import runs
from services.pypsa_service import PyPSAService
from tests.test_pcs_statcom import _campus, _solve
from tests.test_sizing_loop_runner import _config, _inputs, _tiny

LOADS = [100.0, 60.0]


def _tan(pf):
    return math.tan(math.acos(pf))


def _net(q=(0.0, 0.0)):
    return _campus(LOADS, list(q))


def _write(folder, name, pf, source="user"):
    path = folder.joinpath(*load_reactive.CAMPUS_PATH)
    path.parent.mkdir(exist_ok=True)
    unit = {
        "kind": "load",
        "pypsa_name": name,
        "p_mw": {"value": 100.0, "source": "project"},
        "pf": {"value": pf, "source": source},
    }
    path.write_text(yaml.safe_dump({"campus": {"units": {"DC": unit}}}))
    return path


@pytest.fixture
def folder(tmp_path, monkeypatch):
    ctx = SimpleNamespace(storage_dir=tmp_path)
    monkeypatch.setattr(
        PyPSAService, "solve_target_context", classmethod(lambda cls: ctx)
    )
    return tmp_path


def _digests(n, folder):
    ctx = SimpleNamespace(
        network=n, solver_state={"solver_config": {}}, user_ts={}, storage_dir=folder
    )
    return wt._network_input_fingerprint(ctx), wt._network_input_fingerprint(
        ctx, exact=True
    )


def test_the_path_is_the_campus_services_own():
    assert load_reactive.CAMPUS_PATH == (ces.SUBDIR, ces.CAMPUS_FILE)


def test_an_open_load_buys_what_the_same_stated_demand_buys(folder):
    open_ = _solve(_net())
    stated = _solve(_net([p * _tan(0.95) for p in LOADS]))
    assert open_["q_ss"] == pytest.approx(stated["q_ss"]) and open_["q_ss"] > 0


def test_the_campus_files_typed_power_factor_sizes_it_and_the_projects_number_wins(
    folder,
):
    default = _solve(_net())["q_ss"]
    _write(folder, "dc", 0.85)
    typed = _solve(_net())["q_ss"]
    assert typed - default == pytest.approx(100 * (_tan(0.85) - _tan(0.95)), rel=1e-6)
    own = [30.0, 18.0]
    with_file = _solve(_net(own))["q_ss"]
    folder.joinpath(*load_reactive.CAMPUS_PATH).unlink()
    assert with_file == pytest.approx(_solve(_net(own))["q_ss"])


def test_the_check_after_the_solve_reads_the_same_demand_and_the_basis_says_it(folder):
    n = _tiny()
    peak = n.loads_t.p_set["gpu"].copy()
    n.loads_t.q_set = n.loads_t.q_set.drop(columns="gpu")
    out = run_sizing(n, _config(), _inputs(), storage_dir=folder)
    same = _tiny()
    same.loads_t.q_set["gpu"] = peak * _tan(0.95)
    stated = run_sizing(same, _config(), _inputs(), storage_dir=folder)
    limit = lambda r: next(
        c["limit"] for c in r["final"]["checks"] if c["name"] == "pq"
    )
    assert limit(out) == pytest.approx(limit(stated), abs=1e-3)
    assert (
        "the power factor of 1 of 1 load behind the connection is assumed (gpu 0.95)"
        in out["basis_note"]
    )
    assert "power factor of" not in stated["basis_note"]


def test_an_unreadable_campus_file_is_said(folder):
    _write(folder, "dc", 0.85).write_text("campus: [")
    _, rows, error = load_reactive.on_bus(_net(), "campus")
    line = load_reactive.sizing_line(rows, error)
    assert "is assumed (dc 0.95)" in line and line.endswith(
        "so its power factors were not used"
    )


def test_a_power_factor_from_outside_the_network_enters_the_solves_fingerprint(folder):
    before = _digests(_net(), folder)
    _write(folder, "dc", 0.85)
    after = _digests(_net(), folder)
    assert before[0] != after[0] and before[1] != after[1]
    stated = _digests(_net([30.0, 18.0]), folder)
    _write(folder, "dc", 0.8)
    assert (
        _digests(_net([30.0, 18.0]), folder) == stated
    )  # the project's own number: the file is not read


def test_a_campus_file_edit_ends_the_cached_fingerprint(folder):
    ctx = SimpleNamespace(
        network=_net(), solver_state={}, storage_dir=folder, network_revision=1
    )
    before = runs._stamp(ctx)
    _write(folder, "dc", 0.85)
    assert runs._stamp(ctx) != before


def test_the_proof_of_an_old_powerfactory_import_is_written_into_a_copy(folder):
    names = [{"component": "Load", "name": "dc"}, {"component": "Load", "name": "gone"}]
    (folder / "metadata.json").write_text(json.dumps({"import": {"names": names}}))
    n = _net()
    load_reactive.mark_imported(n, folder)
    assert n.loads["q_set_source"].to_dict() == {"dc": "file"}
    (folder / "metadata.json").unlink()
    q, rows, _ = load_reactive.on_bus(n, "campus")
    assert q.tolist() == [0.0, 0.0] and rows[0]["source"] == "project"
    plain = _net()
    load_reactive.mark_imported(plain, folder)
    load_reactive.mark_imported(plain, None)
    assert "q_set_source" not in plain.loads


def test_only_the_loads_behind_the_connection_count(folder):
    n = _net()
    n.add("Load", "town", bus="grid", p_set=50.0)
    q, rows, _ = load_reactive.on_bus(n, "campus")
    assert [r["load"] for r in rows] == ["dc"] and q.iloc[0] == pytest.approx(
        100 * _tan(0.95)
    )


def test_a_build_without_the_engine_keeps_the_networks_own_demand(folder, monkeypatch):
    monkeypatch.setattr(load_reactive, "gl", None)
    q, rows, error = load_reactive.on_bus(_net([30.0, 18.0]), "campus")
    assert q.tolist() == [30.0, 18.0] and rows == []
    assert load_reactive.sizing_line(rows, error) == load_reactive.NO_RULE
    assert load_reactive.solve_tags(_net(), "campus", folder) == []
