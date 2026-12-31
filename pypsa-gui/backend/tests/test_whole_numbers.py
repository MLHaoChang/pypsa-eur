"""E1-39: HiGHS can report a wrong optimum, or "infeasible", for a model with whole-number decisions."""

import ast
import gzip
import inspect
import os
import queue
import subprocess
import sys
import threading
import types
from pathlib import Path

import highspy
import linopy
import pypsa
import pytest
from linopy import solvers
from services.solver import solve_rules, whole_numbers
from services.solver_service import SolverConfig, run_simulation

BACKEND = Path(__file__).resolve().parents[1]
MODELS = Path(__file__).parent / "data" / "whole_numbers"

#: Plants of on/off units, and the lowest cost of each. The two and three modules are hand cases: their plan was checked row by row;
#: the random ones were solved with a second solver.
KNOWN = {
    "two_modules_970": 970.0,
    "three_modules_551": 551.0,
    "three_modules_1066": 1066.0,
    "random_plant_2030": 2030.0,
    "random_plant_22000": 22000.0,
}
#: Plants that 1.14.0 got wrong with its presolve off, and their lowest cost. The first four are hand cases; the two
#: plans of quarter hours are one, its assets added in two orders. The last five are random plants of several modules
#: with a ramp limit; as separate units they cost the same.
RAMPED = {
    "ramped_modules_88": 88.0,
    "ramped_modules_172": 172.0,
    "quarter_hours_2209a": 2209.10142742,
    "quarter_hours_2209b": 2209.10142742,
    "ramped_plant_8": 4079.59320614,
    "ramped_plant_31": 17125.88,
    "ramped_plant_67": 13296.63,
    "ramped_plant_142": 5453.71,
    "ramped_plant_152": 6586.06,
}


def _loaded(name: str, seed: int, tmp_path) -> highspy.Highs:
    (packed,) = MODELS.glob(f"{name}.*.gz")
    model = tmp_path / packed.stem
    model.write_bytes(gzip.decompress(packed.read_bytes()))
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    assert h.readModel(str(model)) != highspy.HighsStatus.kError
    for key, value in {
        "random_seed": seed,
        "mip_rel_gap": 0.0,
        "mip_abs_gap": 1e-6,
    }.items():
        h.setOptionValue(key, value)
    return h


def _run(self, h, *_a, **_k):
    h.run()
    return h.getModelStatus(), h.getInfo().objective_function_value


def _right(answer, name) -> bool:
    status, cost = answer
    optimal = status == highspy.HighsModelStatus.kOptimal
    return optimal and cost == pytest.approx({**KNOWN, **RAMPED}[name])


@pytest.mark.parametrize(
    "name, seeds", [*((x, 20) for x in KNOWN), *((x, 5) for x in RAMPED)]
)
def test_all_random_seeds_give_the_lowest_cost(name, seeds, monkeypatch, tmp_path):
    monkeypatch.setattr(solvers.Highs, "_solve", _run)
    whole_numbers.install()
    bare = types.SimpleNamespace(model=None)
    for seed in range(seeds):
        answer = solvers.Highs._solve(bare, _loaded(name, seed, tmp_path))
        assert _right(answer, name), (seed, answer)


def test_presolve_still_makes_the_fault(monkeypatch, tmp_path):
    """The reason to keep it off. A HiGHS that passes here with presolve is worth a new look at `switch_presolve_off`."""
    name = "random_plant_22000"
    monkeypatch.setattr(solvers.Highs, "_solve", _run)
    bare = types.SimpleNamespace(model=None)
    status, _cost = solvers.Highs._solve(bare, _loaded(name, 30, tmp_path))
    assert status == highspy.HighsModelStatus.kInfeasible
    whole_numbers.install()
    answer = solvers.Highs._solve(bare, _loaded(name, 30, tmp_path))
    assert _right(answer, name), answer


@pytest.mark.parametrize("presolve", ["choose", "off"])
def test_the_solver_survives_a_plan_that_ended_the_old_one(presolve):
    """HiGHS 1.14.0 and 1.15.1 read memory that isn't theirs here, and the process dies. MALLOC_PERTURB_ fills freed
    memory, so that it isn't chance."""
    done = subprocess.run(
        [sys.executable, str(MODELS / "crash_48h.py"), presolve],
        env={**os.environ, "MALLOC_PERTURB_": "20"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert "kOptimal 13509.597" in done.stdout


def _modules(comp="Generator", **unit) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", ["fuel", "b"])
    ends = {"bus": "b"} if comp == "Generator" else {"bus0": "fuel", "bus1": "b"}
    asked = dict(committable=True, p_nom=20.0, p_nom_mod=10.0, ramp_limit_up=0.5)
    n.add(comp, "m", **ends, **{**asked, **unit})
    return n


SIZED = dict(p_nom=0.0, p_nom_extendable=True, p_nom_max=20.0)


@pytest.mark.parametrize("comp", ["Generator", "Link"])
@pytest.mark.parametrize(
    "unit, reached",
    [
        ({}, True),
        (dict(ramp_limit_up=None, ramp_limit_down=0.5), True),
        (dict(ramp_limit_up=[1.0, 0.5, 1.0]), True),
        (dict(ramp_limit_up=None, ramp_limit_start_up=0.5), True),
        (dict(ramp_limit_up=None, ramp_limit_shut_down=0.5), True),
        (SIZED, True),
        ({**SIZED, "p_nom_max": 10.0}, False),
        (dict(ramp_limit_up=None), False),
        (dict(ramp_limit_up=1.0), False),
        (dict(p_nom=10.0), False),
        (dict(p_nom_mod=0.0), False),
        (dict(committable=False), False),
        (dict(active=False), False),
    ],
)
def test_a_plan_of_modules_with_a_limit_reads_out_of_date_once(comp, unit, reached):
    n = _modules(comp, **{k: float("nan") if v is None else v for k, v in unit.items()})
    n.meta[solve_rules.META_KEY] = {
        k: v
        for k, v in solve_rules.touching(n, None).items()
        if k != whole_numbers.MODULES_RULE
    }
    expected = (whole_numbers.MODULES_RULE,) if reached else ()
    assert solve_rules.outdated(n, None) == expected
    solve_rules.record(n, None)
    assert solve_rules.outdated(n, None) == ()


def test_a_ramp_per_minute_counts_and_another_solver_does_not():
    n = _modules(ramp_limit_up=float("nan"))
    assert not whole_numbers.touches_modules(n)
    n.generators["eh_ramp_pu_per_min"] = 0.005
    n.generators["eh_start_time_h"] = 1.0
    assert whole_numbers.touches_modules(n)
    assert not whole_numbers.touches_modules(n, SolverConfig(solver_name="gurobi"))


def _plant(**unit) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[4.0, 10.0, 6.0])
    n.add("Generator", "buy", bus="b", p_nom=100.0, marginal_cost=100.0)
    n.add("Generator", "u", bus="b", p_nom=10.0, marginal_cost=1.0, **unit)
    return n


def _presolve_at_the_solve(n, monkeypatch, **kw) -> str:
    """The setting HiGHS runs with, read just before it runs."""
    seen = []
    plain = highspy.Highs.run

    def run(self):
        seen.append(self.getOptionValue("presolve")[1])
        return plain(self)

    monkeypatch.setattr(highspy.Highs, "run", run)
    assert n.optimize(solver_name="highs", **kw)[1] == "optimal"
    assert len(set(seen)) == 1
    return seen[0]


ON_OFF = dict(committable=True, p_min_pu=0.4)
MODULES = dict(p_nom_extendable=True, p_nom_mod=5.0, p_nom_max=20.0, capital_cost=1.0)


@pytest.mark.parametrize("unit", [ON_OFF, MODULES], ids=["on/off", "modules"])
@pytest.mark.parametrize("asked", [{}, {"presolve": "on"}, {"presolve": "choose"}])
@pytest.mark.parametrize("io_api", ["direct", "lp", "mps"])
def test_whole_numbers_solve_without_presolve(unit, asked, io_api, monkeypatch):
    n = _plant(**unit)
    options = {"solver_options": asked, "io_api": io_api}
    assert _presolve_at_the_solve(n, monkeypatch, **options) == "off"


@pytest.mark.parametrize("asked", ["choose", "on", "off"])
@pytest.mark.parametrize("io_api", ["direct", "lp"])
def test_a_solve_without_them_keeps_its_presolve(asked, io_api, monkeypatch):
    for kw in ({}, {"linearized_unit_commitment": True}):
        n = _plant(**(ON_OFF if kw else {}))
        got = _presolve_at_the_solve(
            n, monkeypatch, solver_options={"presolve": asked}, io_api=io_api, **kw
        )
        assert got == asked
        monkeypatch.undo()


def test_whole_numbers_are_read_from_the_loaded_model_too():
    """The model of linopy isn't always at hand, as when a model is read from a file."""
    kinds = highspy.HighsVarType
    for kind, whole in (
        (kinds.kContinuous, False),
        (kinds.kInteger, True),
        (kinds.kSemiContinuous, True),
    ):
        h = highspy.Highs()
        h.addVars(1, [0.0], [5.0])
        h.changeColIntegrality(0, kind)
        assert whole_numbers.has_whole_numbers(h) is whole


def test_a_size_that_is_nothing_or_within_bounds_is_a_whole_number_decision():
    m = linopy.Model()
    x = m.add_variables(lower=2.0, upper=5.0, semi_continuous=True, name="x")
    m.add_constraints(x >= 1.0)
    m.add_objective(1.0 * x)
    assert whole_numbers.has_whole_numbers(None, m)


def test_a_setting_that_does_not_hold_stops_the_solve():
    class Deaf:
        def setOptionValue(self, *_a):
            pass

        def getOptionValue(self, _key):
            return None, "choose"

    with pytest.raises(RuntimeError, match="did not switch presolve off"):
        whole_numbers.switch_presolve_off(Deaf())


def test_the_setting_is_wrapped_once():
    now = solvers.Highs._solve
    whole_numbers.install()
    assert solvers.Highs._solve is now
    assert getattr(now, whole_numbers.RULE)
    assert list(inspect.signature(now).parameters)[:2] == ["self", "h"]


@pytest.mark.parametrize(
    "unit, options, said, pinned",
    [
        (ON_OFF, {}, True, False),
        (ON_OFF, {"solver_options": {"presolve": "on"}}, True, True),
        (ON_OFF, {"presolve_enabled": False}, False, False),
        ({}, {}, False, False),
    ],
)
def test_the_solve_log_says_so(unit, options, said, pinned):
    log = queue.SimpleQueue()
    config = SolverConfig(**options)
    run_simulation(config, _plant(**unit), threading.Lock(), threading.Event(), log)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    text = "\n".join(lines)
    assert ("off wherever decisions are whole numbers" in text) is said
    assert text.count("Presolve: ") == 1
    assert ("your solver option for it doesn't change that" in text) is pinned


def _solves(tree: ast.AST) -> bool:
    """Whether the module hands a model to a solver: PyPSA's ``optimize``, linopy's ``solve``, or HiGHS itself."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name = node.func.attr
            keys = {k.arg for k in node.keywords}
            if name == "optimize" or name.startswith("optimize_"):
                return True
            if (name == "solve" and "solver_name" in keys) or name == "Highs":
                return True
    return False


def _imports_the_package(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.ImportFrom)
        and (node.module or "").split(".")[:2] == ["services", "solver"]
        for node in ast.walk(tree)
    )


def test_every_module_that_solves_has_the_setting():
    """A new place that solves must import ``services.solver``, or it solves with presolve."""
    found, without = [], []
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND)
        if rel.parts[0] in {"tests", ".venv", "tools"}:
            continue
        if rel.as_posix() == "services/highs_worker.py":
            continue  # solves with the options that `services.solver.own_process` read off the app's own model
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if not _solves(tree):
            continue
        found.append(rel.as_posix())
        if rel.parts[:2] != ("services", "solver") and not _imports_the_package(tree):
            without.append(rel.as_posix())
    assert without == []
    assert {
        "services/solver_service.py",
        "services/solver/process_uc.py",
        "services/adequacy/island_survival.py",
        "services/adequacy/sizing_loop_runner.py",
    } <= set(found)


# ── a plan solved before ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "unit, touched",
    [
        (ON_OFF, True),
        (MODULES, True),
        ({}, False),
        ({"p_nom_extendable": True, "capital_cost": 1.0}, False),
        ({"p_nom_mod": 5.0}, False),  # of a fixed size: nothing to choose
        ({**ON_OFF, "active": False}, False),
    ],
)
def test_only_plans_with_whole_numbers_read_out_of_date(unit, touched):
    n, cfg = _plant(**unit), SolverConfig()
    assert whole_numbers.touches(n, cfg) is touched
    assert (whole_numbers.RULE in solve_rules.outdated(n, cfg)) is touched
    solve_rules.record(n, cfg)
    assert whole_numbers.RULE not in solve_rules.outdated(n, cfg)


@pytest.mark.parametrize(
    "comp, size",
    [
        ("Link", "p_nom"),
        ("Line", "s_nom"),
        ("Transformer", "s_nom"),
        ("StorageUnit", "p_nom"),
        ("Store", "e_nom"),
    ],
)
def test_modules_of_every_component_count(comp, size):
    n = _plant()
    n.add("Bus", "far")
    ends = (
        {"bus": "b"}
        if comp in {"StorageUnit", "Store"}
        else {"bus0": "b", "bus1": "far"}
    )
    n.add(comp, "x", **ends, **{f"{size}_mod": 5.0, f"{size}_extendable": True})
    assert whole_numbers.touches(n)


def test_links_that_switch_count():
    n = _plant()
    n.add("Bus", "far")
    n.add("Link", "x", bus0="far", bus1="b", p_nom=1.0, committable=True)
    assert whole_numbers.touches(n)


def test_another_solver_has_no_such_fault():
    n = _plant(**ON_OFF)
    assert not whole_numbers.touches(n, SolverConfig(solver_name="gurobi"))
    assert whole_numbers.touches(n, None)
