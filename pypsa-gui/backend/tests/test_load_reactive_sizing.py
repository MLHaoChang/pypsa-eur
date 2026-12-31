# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The converter sizing of a solve takes the reactive demand of its loads by the load flow's rule (LOAD-PF-2)."""

import json
import math
from types import SimpleNamespace

import pandas as pd
import pypsa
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
    _, rows, error = load_reactive.behind(n, "trafo")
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

    def limit(r):
        return next(c["limit"] for c in r["final"]["checks"] if c["name"] == "pq")

    assert limit(out) == pytest.approx(limit(stated), abs=1e-3)
    assert (
        "the power factor of 1 of 1 load behind the connection is assumed (“gpu” 0.95)"
        in out["basis_note"]
    )
    assert "power factor of" not in stated["basis_note"]


def test_an_unreadable_campus_file_is_said(folder):
    _write(folder, "dc", 0.85).write_text("campus: [")
    line = _note(_net())
    assert "is assumed (“dc” 0.95)" in line and line.endswith(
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
    q, rows, _ = load_reactive.behind(n, "trafo")
    assert q.tolist() == [0.0, 0.0] and rows[0]["source"] == "project"
    plain = _net()
    load_reactive.mark_imported(plain, folder)
    load_reactive.mark_imported(plain, None)
    assert "q_set_source" not in plain.loads


def test_a_build_without_the_engine_keeps_the_networks_own_demand(folder, monkeypatch):
    monkeypatch.setattr(load_reactive, "gl", None)
    n = _net([30.0, 18.0])
    q, rows, _ = load_reactive.behind(n, "trafo")
    assert q.tolist() == [30.0, 18.0] and rows == []
    assert _note(n) == load_reactive.NO_RULE
    assert load_reactive.solve_tags(_net(), "trafo", folder) == []


def test_a_load_on_any_bus_behind_the_connection_counts(folder):
    """The data centre template: the IT load stands behind a second transformer."""
    n = _net([30.0, 18.0])
    n.add("Bus", ["it", "far"], carrier="AC", v_nom=20.0)
    n.add("Link", "tie", bus0="it", bus1="campus")  # the other way round: still behind
    n.add("Load", "it_load", bus="it", p_set=5.0, q_set=2.0)
    n.add("Line", "grid side", bus0="grid", bus1="far", x=0.1)
    n.add("Load", "town", bus="far", p_set=5.0)
    q, rows, _ = load_reactive.behind(n, "trafo")
    assert [r["load"] for r in rows] == ["dc", "it_load"] and q.tolist() == [32.0, 20.0]
    assert load_reactive.solve_tags(n, "trafo", folder)[0][0] == "it_load"
    assert "between the connection and “it_load” is not counted" in _note(n)


def test_a_link_that_draws_power_behind_the_connection_is_named(folder):
    n = _net([30.0, 18.0])
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", ["electrolyser", "elsewhere"], bus0=["campus", "grid"], bus1="h2")
    assert _note(n) == (
        "the power factor of 1 of 2 loads and links that draw power behind the connection is assumed "
        "(“electrolyser” 0.95)"
    )
    n.links.at["elsewhere", "bus0"] = "campus"
    assert "(“electrolyser” 0.95 and “elsewhere” 0.95)" in _note(n)


def test_a_plain_solve_keeps_the_note_with_the_sizes(tmp_path):
    from services.results.cost_breakdown import compute_cost_breakdown

    n = _net()
    cfg = _run(n)
    said = "PCS/STATCOM sizes: the power factor of 1 of 1 load behind the connection is assumed (“dc” 0.95)"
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


@pytest.mark.parametrize("static", [False, True])
def test_a_stated_reactive_demand_grows_with_the_mw(static):
    """GK's example: 50 MW and 20 Mvar that double are sized as 100 MW and 40 Mvar typed."""
    from services.solver_service import SolverConfig

    def size(mw, mvar, **kw):
        n = _periodic(mw, [2030, 2035])
        if static:
            n.loads_t.q_set = n.loads_t.q_set.drop(columns="dc")
            n.loads.at["dc", "q_set"] = mvar[0]
        else:
            n.loads_t.q_set["dc"] = mvar
        before = n.loads_t.q_set.copy()
        config = SolverConfig(
            solve_strategy="myopic", multi_investment_periods=True, **kw
        )
        _run(n, config)
        pd.testing.assert_frame_equal(n.loads_t.q_set, before)
        return n.links.at["trafo", "statcom_q_ss_opt"]

    grown = size([50.0, 50.0], [20.0, 20.0], load_scalers={"2030": 1.0, "2035": 2.0})
    assert grown == pytest.approx(25.3, abs=0.1)
    if not static:
        assert size([50.0, 100.0], [20.0, 40.0]) == pytest.approx(grown, rel=1e-6)


def test_growth_of_a_stated_demand_enters_the_fingerprint(folder):
    def digest(q, scalers):
        n = _periodic([50.0, 50.0], [2030, 2035])
        n.loads_t.q_set["dc"] = q
        config = {"multi_investment_periods": True, "load_scalers": scalers}
        assert bool(load_reactive.grown_tags(n, config)) == (
            bool(q) and scalers == {"2035": 2.0}
        )
        ctx = SimpleNamespace(
            network=n,
            solver_state={"solver_config": config},
            user_ts={},
            storage_dir=folder,
        )
        return wt._network_input_fingerprint(ctx)

    assert digest(20.0, {"2035": 2.0}) != digest(20.0, {})
    digest(0.0, {"2035": 2.0})
    # saved settings open unchecked: a block or a factor that says nothing scales nothing
    for damaged in (3.0, "2.0", [2.0], {"2035": "x"}):
        assert digest(20.0, damaged)


def test_a_growth_factor_that_is_no_number_scales_nothing():
    from services.adequacy.demand import load_scale_factors
    from services.solver_service import SolverConfig

    class Factor:
        def __float__(self):
            raise OverflowError

    config = SolverConfig(
        multi_investment_periods=True, load_scalers={"2030": 2.0, "2035": 2.0}
    )
    n = _periodic([50.0, 50.0], [2030, 2035])
    assert len(load_scale_factors(n, config)) == 2
    config.load_scalers = {"2030": 2.0, "2035": Factor()}
    assert [f[0] for f in load_scale_factors(n, config)] == [2030]


def test_loads_that_cannot_be_read_never_break_the_fingerprint(folder, monkeypatch):
    def broken(*_):
        raise TypeError("text in q_set")

    monkeypatch.setattr(load_reactive, "_behind", broken)
    assert load_reactive.solve_tags(_net(), "trafo", folder) == [["unreadable"]]


def test_the_comparison_has_no_grown_year(folder):
    """Flat years ignore period scalers. Unscaled staged loads stay at 50 MW in the sizing comparison."""
    from services.adequacy.demand import load_scale_factors
    from services.solver_service import SolverConfig

    config = _config()
    config.load_scalers = {"2030": 2.0}
    assert not load_scale_factors(_tiny(), config)
    n = _periodic([50.0, 50.0], [2030, 2035])
    out = run_sizing(
        n, SolverConfig(multi_investment_periods=True), _inputs(), storage_dir=folder
    )
    final = out["final"]
    assert (final["status"], final["condition"]) == ("ok", "optimal")
    transformer = next(
        check for check in final["checks"] if check["name"] == "transformer"
    )
    assert transformer["value"] == pytest.approx(50.0 / 0.98)
    assert n.loads_t.p_set["dc"].tolist() == [50.0, 50.0]


def test_the_sizing_refuses_an_infinite_demand_by_name(folder):
    n = _net([30.0, float("inf")])
    with pytest.raises(ValueError, match="is infinite; correct it in the project"):
        load_reactive.behind(n, "trafo")
    load_reactive.solve_tags(n, "trafo", folder)  # polled: never raises


def _it_hall(**branch):
    """`_net` with a bus "it" of 10 MW and 2 Mvar behind a transformer."""
    n = _net([30.0, 18.0])
    n.add("Bus", "it", carrier="AC", v_nom=20.0)
    n.add("Transformer", "t2", bus0="campus", bus1="it", s_nom=20.0, x=0.1, **branch)
    n.add("Load", "it", bus="it", p_set=10.0, q_set=2.0)
    return n


@pytest.mark.parametrize("on, want", [(True, [32.0, 20.0]), (False, [30.0, 18.0])])
def test_a_load_behind_a_switched_off_branch_is_not_sized_for(folder, on, want):
    q, _, _ = load_reactive.behind(_it_hall(active=on), "trafo")
    assert q.tolist() == pytest.approx(want)


@pytest.mark.parametrize("role", ["grid_import", " eh_import", "grid_export"])
def test_another_grid_connection_does_not_lead_into_the_grid(folder, role):
    n = _net([30.0, 18.0])
    n.add("Bus", "grid2", carrier="AC")
    ends = ("campus", "grid2") if role == "grid_export" else ("grid2", "campus")
    n.add("Link", "poc2", bus0=ends[0], bus1=ends[1], p_nom=50.0)
    n.add("Load", "town", bus="grid2", p_set=500.0)
    n.links["eh_role"] = pd.Series({"trafo": "grid_import", "poc2": role})
    n.add("Link", "heat pump", bus0="grid2", bus1="heat", p_nom=1.0)
    n.add("Bus", "heat", carrier="heat")
    q, rows, _ = load_reactive.behind(n, "trafo")
    assert q.tolist() == pytest.approx([30.0, 18.0])
    assert "town" not in [r["load"] for r in rows]
    assert _note(n) is None


def test_the_note_names_what_is_not_counted_and_says_the_effect_once(folder):
    n = _it_hall()
    far = (
        "the reactive power of the transformers and cables between the connection and “it” is not counted, "
        "so the converters and the STATCOM can be too small"
    )
    assert _note(n) == far
    n.loads_t.q_set["dc"] = 0.0
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="campus", bus1="h2", p_nom=5.0)
    assert _note(n) == (
        "the power factor of 2 of 3 loads and links that draw power behind the connection is assumed (“dc” 0.95 "
        f"and “electrolyser” 0.95). {far[0].upper()}{far[1:]}"
    )
    for k in range(6):
        n.add("Load", f"h{k}", bus="it", p_set=1.0)
    said = _note(n)
    assert "“h3” 0.95 and 3 more). " in said
    assert "“it”, “h0”, “h1”, “h2”, “h3” and 2 more is not counted" in said


def test_growth_takes_the_hourly_mvar_before_the_fixed_and_leaves_a_load_without_any():
    n = pypsa.Network(
        snapshots=pd.MultiIndex.from_product([[2030, 2035], [0, 1]]),
    )
    n.add("Bus", "b")
    n.add("Load", "both", bus="b", p_set=5.0, q_set=9.0)
    n.loads_t.q_set["both"] = [1.0, 2.0, 1.0, 2.0]
    n.add("Load", "fixed", bus="b", p_set=5.0, q_set=3.0)
    n.add("Load", "none", bus="b", p_set=5.0)
    q = load_reactive.grown_q_set(
        n, [(2035, x, "", 2.0) for x in ("both", "fixed", "none")]
    )
    assert {x: q[x].tolist() for x in q} == {
        "both": [1.0, 2.0, 2.0, 4.0],
        "fixed": [3.0, 3.0, 6.0, 6.0],
    }
    assert n.loads_t.q_set["both"].tolist() == [1.0, 2.0, 1.0, 2.0]
