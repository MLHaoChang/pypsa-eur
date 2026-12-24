"""E1-39: with presolve HiGHS 1.14.0 can report a wrong optimum where decisions are whole numbers."""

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
@pytest.mark.parametrize("committable, presolve", [(True, "off"), (False, "choose")])
def test_only_on_off_units_solve_without_presolve(
    committable, presolve, rolling, comp, monkeypatch
):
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
    assert set(seen) == {presolve}


def test_every_solve_of_the_package_says_what_its_presolve_does():
    """A new solve must pass ``presolve="off"`` or go through ``_uc_options``."""
    found = []
    for path in sorted(Path(gridspine.__file__).parent.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            ):
                continue
            if "solver_name" in {k.arg for k in node.keywords}:
                text = ast.unparse(node)
                found.append(path.name)
                assert "presolve='off'" in text or "_uc_options(" in text, text
    assert sorted(found) == ["campus_milp.py", "pypsa_nodal.py", "pypsa_nodal.py"]
