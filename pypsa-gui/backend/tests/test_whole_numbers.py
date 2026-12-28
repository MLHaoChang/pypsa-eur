"""E1-39: HiGHS 1.14.0 can report a wrong optimum, or "infeasible", for a model with whole-number decisions."""

import ast
import gzip
import inspect
import queue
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

#: Plants of on/off units, and the lowest cost of each. The first three are hand cases: their plan was checked row by row;
#: the random ones were solved with a second solver.
KNOWN = {
    "two_modules_970": 970.0,
    "three_modules_551": 551.0,
    "three_modules_1066": 1066.0,
    "random_plant_2030": 2030.0,
    "random_plant_22000": 22000.0,
}


def _loaded(name: str, seed: int, tmp_path) -> highspy.Highs:
    model = tmp_path / f"{name}.mps"
    model.write_bytes(gzip.decompress((MODELS / f"{name}.mps.gz").read_bytes()))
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
    return optimal and cost == pytest.approx(KNOWN[name])


@pytest.mark.parametrize("name", KNOWN)
def test_twenty_random_seeds_all_give_the_lowest_cost(name, monkeypatch, tmp_path):
    monkeypatch.setattr(solvers.Highs, "_solve", _run)
    bare = types.SimpleNamespace(model=None)
    before = [
        solvers.Highs._solve(bare, _loaded(name, seed, tmp_path)) for seed in range(20)
    ]
    # Or the seeds would prove nothing: with presolve some of them are wrong.
    assert not all(_right(x, name) for x in before)
    whole_numbers.install()
    for seed in range(20):
        answer = solvers.Highs._solve(bare, _loaded(name, seed, tmp_path))
        assert _right(answer, name), (seed, answer)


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
