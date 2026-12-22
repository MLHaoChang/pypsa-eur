# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""shard.py <worktree> <src rel> <test rel> <i> <k>: mutants.py on every k-th mutant from i."""

import importlib.util
import os
import sys
from pathlib import Path

wt, src, tgt, i, k = (
    Path(sys.argv[1]),
    sys.argv[2],
    sys.argv[3],
    int(sys.argv[4]),
    int(sys.argv[5]),
)
os.chdir(wt)
sp = importlib.util.spec_from_file_location("m", wt / "scripts/coord/mutants.py")
m = importlib.util.module_from_spec(sp)
sp.loader.exec_module(m)
orig = m.mutants
m.mutants = lambda s, l: [x for j, x in enumerate(orig(s, l)) if j % k == i]
sys.exit(m.main([src, tgt, "--timeout", "150"]))
