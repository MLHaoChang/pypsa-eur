"""gridspine without the app solves a network with switched-off parts right (grid issue 26)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# A child process: the app's tests may have corrected PyPSA in this one.
RING = """
import sys
import pypsa
from gridspine.producers.pypsa_nodal import run_uc

def ring(dead):
    n = pypsa.Network()
    n.add("Bus", ["a", "b", "c"], v_nom=110.0)
    n.add("Generator", "ga", bus="a", p_nom=100.0, marginal_cost=1.0, marginal_cost_quadratic=0.01)
    n.add("Generator", "gb", bus="b", p_nom=100.0, marginal_cost=5.0)
    n.add("Load", "load", bus="c", p_set=60.0)
    for name, (one, other) in {"ab": "ab", "bc": "bc", "ca": "ca"}.items():
        n.add("Line", name, bus0=one, bus1=other, x=10.0, s_nom=35.0)
    if dead:
        n.add("Line", "off", bus0="a", bus1="c", x=1.0, s_nom=35.0, active=False)
        n.add("Store", "off", bus="c", e_nom=5.0, active=False)
        n.add("Generator", "off", bus="c", marginal_cost_quadratic=0.5, active=False)
    return run_uc(n)

without, with_off = ring(False), ring(True)
flows = with_off.lines_t.p0.drop(columns="off")
assert (flows - without.lines_t.p0).abs().max().max() < 1e-6, flows
assert abs(with_off.objective - without.objective) < 1e-6
assert not [m for m in sys.modules if m.split(".")[0] == "services"]
"""


def test_a_switched_off_line_and_store_change_nothing():
    done = subprocess.run(
        [sys.executable, "-c", RING],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT), "PATH": ""},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
