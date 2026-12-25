"""E1-39: HiGHS 1.14.0 can report a wrong optimum, or "infeasible", for a model with whole-number decisions."""

import ast
import dataclasses
import gzip
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import highspy
import linopy
import pypsa
import pytest
from gridspine import second_solve
from routers import results
from services.failure_taxonomy import classify_failure
from services.solver import solve_rules, whole_numbers
from services.solver_service import SolverConfig, run_simulation

BACKEND = Path(__file__).resolve().parents[1]
MODELS = Path(__file__).parent / "data" / "whole_numbers"

#: Plants of on/off units, and the lowest cost of each. The first five are hand cases: their plan was checked row by row;
#: the random ones were solved with a second solver.
KNOWN = {
    "two_modules_970": 970.0,
    "three_modules_551": 551.0,
    "three_modules_1066": 1066.0,
    "ramped_modules_88": 88.0,
    "ramped_modules_172": 172.0,
    # One plan, its assets added in two orders.
    "quarter_hours_2209a": 2209.10142742,
    "quarter_hours_2209b": 2209.10142742,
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


def _right(answer, name) -> bool:
    status, cost = answer
    optimal = status == highspy.HighsModelStatus.kOptimal
    return optimal and cost == pytest.approx(KNOWN[name])


@pytest.mark.parametrize("name", KNOWN)
def test_no_wrong_answer_gets_through(name, tmp_path):
    """Twenty random seeds: the lowest cost, or a run that stops."""
    for seed in range(20):
        h = _loaded(name, seed, tmp_path)
        h.run()
        right = _right((h.getModelStatus(), h.getInfo().objective_function_value), name)
        try:
            second_solve.check(h)
            stopped = False
        except second_solve.SolvesContradict:
            stopped = True
        assert stopped is not right, seed


@pytest.mark.parametrize(
    "name",
    [
        "ramped_modules_88",
        "ramped_modules_172",
        "quarter_hours_2209a",
        "quarter_hours_2209b",
    ],
)
def test_plants_that_the_old_solver_got_wrong_without_presolve(name, tmp_path):
    """HiGHS 1.14.0 called 89, 173 and up to 2,209.91 optimal here, with its presolve off."""
    for seed in range(5):
        h = _loaded(name, seed, tmp_path)
        h.setOptionValue("presolve", "off")
        h.run()
        assert _right(
            (h.getModelStatus(), h.getInfo().objective_function_value), name
        ), seed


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


def test_the_step_that_the_message_names_leads_to_a_result(tmp_path):
    """HiGHS 1.16.1 calls this plant impossible at this seed, on every run: the same button would never help."""
    name = "random_plant_22000"
    h = _loaded(name, 30, tmp_path)
    h.run()
    assert h.getModelStatus() == highspy.HighsModelStatus.kInfeasible
    with pytest.raises(second_solve.SolvesContradict) as stop:
        second_solve.check(h)
    assert "says that no plan exists" in str(stop.value) and "22,000.00" in str(
        stop.value
    )
    assert "switch “Presolve” off" in str(stop.value)

    h = _loaded(name, 30, tmp_path)
    h.setOptionValue("presolve", "off")
    h.run()
    check = second_solve.check(h)
    assert check.finished and check.first.cost == pytest.approx(22000.0)
    assert check.second.cost == pytest.approx(22000.0)


def _plant(**unit) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[4.0, 10.0, 6.0])
    n.add("Generator", "buy", bus="b", p_nom=100.0, marginal_cost=100.0)
    n.add("Generator", "u", bus="b", p_nom=10.0, marginal_cost=1.0, **unit)
    return n


def _presolve_of_each_solve(n, monkeypatch, **kw) -> list:
    """The settings HiGHS runs with, read just before it runs."""
    seen = []
    plain = highspy.Highs.run

    def run(self):
        seen.append(self.getOptionValue("presolve")[1])
        return plain(self)

    monkeypatch.setattr(highspy.Highs, "run", run)
    assert n.optimize(solver_name="highs", **kw)[1] == "optimal"
    return seen


ON_OFF = dict(committable=True, p_min_pu=0.4)
MODULES = dict(p_nom_extendable=True, p_nom_mod=5.0, p_nom_max=20.0, capital_cost=1.0)


@pytest.mark.parametrize("unit", [ON_OFF, MODULES], ids=["on/off", "modules"])
@pytest.mark.parametrize("asked", [{}, {"presolve": "on"}, {"presolve": "choose"}])
@pytest.mark.parametrize("io_api", ["direct", "lp", "mps"])
def test_whole_numbers_are_solved_twice(unit, asked, io_api, monkeypatch):
    n = _plant(**unit)
    options = {"solver_options": asked, "io_api": io_api}
    first = asked.get("presolve", "choose")
    assert _presolve_of_each_solve(n, monkeypatch, **options) == [first, "off"]


@pytest.mark.parametrize("asked", ["choose", "on", "off"])
@pytest.mark.parametrize("io_api", ["direct", "lp"])
def test_a_solve_without_them_runs_once(asked, io_api, monkeypatch):
    for kw in ({}, {"linearized_unit_commitment": True}):
        n = _plant(**(ON_OFF if kw else {}))
        got = _presolve_of_each_solve(
            n, monkeypatch, solver_options={"presolve": asked}, io_api=io_api, **kw
        )
        assert got == [asked]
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
        assert second_solve.has_whole_numbers(h) is whole


def test_a_size_that_is_nothing_or_within_bounds_is_a_whole_number_decision():
    m = linopy.Model()
    x = m.add_variables(lower=2.0, upper=5.0, semi_continuous=True, name="x")
    m.add_constraints(x >= 1.0)
    m.add_objective(1.0 * x)
    assert second_solve.has_whole_numbers(None, m)


def _run_with_log(unit, options=()) -> tuple[tuple, str]:
    log = queue.SimpleQueue()
    config = SolverConfig(**dict(options))
    ended = run_simulation(
        config, _plant(**unit), threading.Lock(), threading.Event(), log
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return ended, "\n".join(lines)


@pytest.mark.parametrize(
    "unit, options, twice",
    [(ON_OFF, {}, True), (ON_OFF, {"presolve_enabled": False}, True), ({}, {}, False)],
)
def test_the_solve_log_says_so_before_and_after(unit, options, twice):
    _ended, text = _run_with_log(unit, options)
    assert ("solved a second time without presolve" in text) is twice
    assert ("found no contradiction to this plan" in text) is twice
    assert text.count("[PHASE] Presolve: ") == 1
    assert "proven" not in text


@pytest.mark.parametrize("found", ["compared", "nothing"])
def test_the_result_says_whether_it_was_compared(found, monkeypatch):
    """A second solve that ends without plan and bound leaves the first plan, and is no check of it."""
    plain = second_solve._answer
    seen = []

    def answer(h):
        seen.append(h)
        nothing = found == "nothing" and len(seen) == 2
        return second_solve.Answer(finished=False) if nothing else plain(h)

    monkeypatch.setattr(second_solve, "_answer", answer)
    state = {}
    ended = run_simulation(
        SolverConfig(), _plant(**ON_OFF), threading.Lock(), threading.Event(), queue.SimpleQueue(),
        state_update=lambda **kw: state.update(kw),
    )  # fmt: skip
    assert ended[0] == "ok"
    said = state["last_solve_settings"]["second_solve"]
    assert said.startswith("Not checked") is (found == "nothing")
    assert ("no contradiction" in said) is (found == "compared")
    monkeypatch.setitem(
        results._state, "last_solve_settings", state["last_solve_settings"]
    )
    assert results._solved_settings()["second_solve"] == said


def test_a_contradiction_stops_the_run_and_says_what_to_do(monkeypatch):
    plain = second_solve._answer
    seen = []

    def answer(h):
        seen.append(h)
        got = plain(h)
        # As the fault did: the first solve calls a plan the cheapest that costs too much.
        too_much = 2.0 * got.cost
        return (
            dataclasses.replace(got, cost=too_much, bound=too_much)
            if len(seen) == 1
            else got
        )

    monkeypatch.setattr(second_solve, "_answer", answer)
    (status, condition), text = _run_with_log(ON_OFF)
    assert status == "error" and condition.startswith("solves_contradict: ")
    assert "Third solve" in condition and "random_seed" in condition
    card = classify_failure(status, condition)
    assert card["category"] == "solves_contradict"
    assert "no result is stored" in card["hint"]
    assert "found no contradiction" not in text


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
    """A new place that solves must import ``services.solver``, or nothing checks its plan."""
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
