"""
A 48 h plan with 48 on/off columns that ends the process in HiGHS 1.14.0 and 1.15.1 (exit code 139).

    MALLOC_PERTURB_=20 python crash_48h.py choose    # presolve on: 10 of 10 runs die, 1.16.1 none
    python crash_48h.py off                          # presolve off: 13509.5977815 in all three

valgrind on 1.14.0: "Invalid read" in presolve::HPresolve::detectParallelRowsAndCols; on 1.16.1: none. Without
MALLOC_PERTURB_ it is partly chance whether the process dies. The data are of a random test site. They are exact: an
.mps file rounds them, and then nothing happens.
"""

import sys
from pathlib import Path

import highspy
import numpy as np

d = np.load(Path(__file__).with_name("crash_48h.npz"))
lp = highspy.HighsLp()
lp.num_col_, lp.num_row_ = d["low"].size, d["at"].size
lp.col_cost_, lp.col_lower_, lp.col_upper_ = d["costs"], d["low"], d["high"]
lp.row_lower_, lp.row_upper_ = d["at"], d["to"]
lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
lp.a_matrix_.start_, lp.a_matrix_.index_ = d["start"], d["index"]
lp.a_matrix_.value_ = d["value"]
kinds = [highspy.HighsVarType.kContinuous] * lp.num_col_
for i in d["on"]:
    kinds[i] = highspy.HighsVarType.kInteger
lp.integrality_ = kinds
h = highspy.Highs()
for key, value in {
    "output_flag": False,
    "threads": 1,
    "random_seed": 0,
    "primal_feasibility_tolerance": 1e-9,
    "dual_feasibility_tolerance": 1e-9,
    "mip_feasibility_tolerance": 1e-9,
    "mip_rel_gap": 0.0,
    "mip_abs_gap": 1e-7,
    "mip_max_nodes": 500,
    "presolve": sys.argv[1],
}.items():
    h.setOptionValue(key, value)
h.passModel(lp)
h.run()
print(h.version(), h.getModelStatus(), h.getInfo().objective_function_value)
