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
from tests.test_pcs_statcom import _campus, _periodic, _run, _solve
from tests.test_sizing_loop_runner import _config, _inputs, _tiny

LOADS = [100.0, 60.0]


def _tan(pf):
    return math.tan(math.acos(pf))


def _net(q=(0.0, 0.0)):
    return _campus(LOADS, list(q))


def _note(n):
    _, rows, error = load_reactive.on_bus(n, "campus")
    return load_reactive.sizing_note(n, "trafo", rows, error)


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
    line = _note(_net())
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
    n = _net([30.0, 18.0])
    q, rows, _ = load_reactive.on_bus(n, "campus")
    assert q.tolist() == [30.0, 18.0] and rows == []
    assert _note(n) == load_reactive.NO_RULE
    assert load_reactive.solve_tags(_net(), "campus", folder) == []


def test_what_counts_at_no_mvar_behind_the_connection_is_named(folder):
    n = _net([30.0, 18.0])
    assert _note(n) is None
    n.add("Bus", ["mv", "far"], carrier="AC", v_nom=20.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "tie", bus0="mv", bus1="campus")  # the other way round: still behind
    n.add("Load", "mill", bus="mv", p_set=5.0)
    assert _note(n) == (
        "the reactive demand of “mill” on another bus behind the connection is not counted, "
        "so the converters and the STATCOM can be too small"
    )
    n.add("Link", ["electrolyser", "elsewhere"], bus0=["mv", "grid"], bus1="h2")
    n.add("Line", "grid side", bus0="grid", bus1="far", x=0.1)
    n.add("Load", "town", bus="far", p_set=5.0)
    assert _note(n).startswith(
        "“electrolyser” counts at power factor 1; the reactive demand of “mill” on"
    )


def test_a_plain_solve_keeps_the_note_with_the_sizes(tmp_path):
    from services.results.cost_breakdown import compute_cost_breakdown

    n = _net()
    cfg = _run(n)
    said = "PCS/STATCOM sizes: the power factor of 1 of 1 load behind the connection is assumed (dc 0.95)"
    assert compute_cost_breakdown(n, cfg)["pcs_statcom_notes"] == [said]
    n.loads_t.q_set["dc"] = [30.0, 18.0]
    cfg = _run(n)
    assert compute_cost_breakdown(n, cfg)["pcs_statcom_notes"] == []


def test_a_grown_year_is_sized_for_its_own_mvar():
    """Growth scales the MW while the solve runs. The rows take the assumed Mvar of the scaled MW."""
    from services.solver_service import SolverConfig

    def size(loads, **kw):
        n = _periodic(loads, [2030, 2035])
        n.loads_t.q_set = n.loads_t.q_set.drop(columns="dc")
        _run(
            n,
            SolverConfig(solve_strategy="myopic", multi_investment_periods=True, **kw),
        )
        return n.links.at["trafo", "statcom_q_ss_opt"]

    grown = size([50.0, 50.0], load_scalers={"2030": 1.0, "2035": 2.0})
    assert grown == pytest.approx(size([50.0, 100.0]), rel=1e-6) and grown > size(
        [50.0, 50.0]
    )


def test_the_comparison_has_no_grown_year(folder):
    """`_pq` reads the loads after the solve, with growth undone. The loop never has any: it takes one year, and
    growth applies to investment periods only."""
    from services.adequacy.demand import load_scale_factors
    from services.solver_service import SolverConfig

    config = _config()
    config.load_scalers = {"2030": 2.0}
    assert not load_scale_factors(_tiny(), config)
    n = _periodic([50.0, 50.0], [2030, 2035])
    out = run_sizing(n, SolverConfig(), _inputs(), storage_dir=folder)
    assert out["status"] == "failed" and "period" in out["verdict"]
