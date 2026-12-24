"""E1-39: where decisions are whole numbers, each solve is checked by a second one."""

import ast
from pathlib import Path

import highspy
import pandas as pd
import pypsa
import pytest

import gridspine
from gridspine.producers import pypsa_nodal


def _net(committable: bool, comp: str = "Generator") -> pypsa.Network:
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=48, freq="h"))
    n.add("Bus", ["b", "far"])
    n.add("Load", "l", bus="b", p_set=5.0)
    n.add("Generator", "u", bus="b", p_nom=10.0, marginal_cost=1.0)
    n.add("Link", "k", bus0="far", bus1="b", p_nom=1.0)
    n.c[comp].static["committable"] = committable
    return n


@pytest.mark.parametrize("comp", ["Generator", "Link"])
@pytest.mark.parametrize("rolling", [False, True])
@pytest.mark.parametrize("committable", [True, False])
def test_only_on_off_units_are_solved_twice(committable, rolling, comp, monkeypatch):
    seen = []
    plain = highspy.Highs.run

    def run(self):
        seen.append(self.getOptionValue("presolve")[1])
        return plain(self)

    monkeypatch.setattr(highspy.Highs, "run", run)
    n = _net(committable, comp)
    if rolling:
        pypsa_nodal.run_uc_rolling(n, window=24, overlap=0)
    else:
        pypsa_nodal.run_uc(n)
    once = ["choose", "off"] if committable else ["choose"]
    assert seen == once * (2 if rolling else 1)


def test_every_module_of_the_package_that_solves_switches_the_check_on():
    found = []
    for path in sorted(Path(gridspine.__file__).parent.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if not (
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            ):
                continue
            if "solver_name" in {k.arg for k in node.keywords}:
                found.append(path.name)
                assert "second_solve.install()" in text, path.name
                assert "presolve" not in ast.unparse(node), path.name
    assert sorted(found) == ["campus_milp.py", "pypsa_nodal.py", "pypsa_nodal.py"]
