# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""run_tests.py <worktree> <list> <out> <jobs>: one pytest process per file; a file in <out> is not run again; /tmp/t/STOP ends it."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

root, lst, out, jobs = sys.argv[1:5]
done = {l.split()[0] for l in open(out)} if os.path.exists(out) else set()
os.makedirs(out + ".d", exist_ok=True)


def one(t):
    if t in done or os.path.exists("/tmp/t/STOP"):
        return
    be = t.startswith("tests/test_")
    cwd = root + ("/pypsa-gui/backend" if be else "")
    env = dict(
        os.environ,
        PYTHONPATH=f"{root}/pypsa-gui/backend:{root}",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    log = f"{out}.d/{t.replace('/', '_')}.log"
    t0 = time.time()
    with open(log, "w") as f:
        rc = subprocess.run(
            [
                "/root/.venv-pypsa-gui/bin/python",
                "-m",
                "pytest",
                "-q",
                "-rfE",
                "-p",
                "no:cacheprovider",
                t,
            ],
            cwd=cwd,
            env=env,
            stdout=f,
            stderr=subprocess.STDOUT,
        ).returncode
    with open(out, "a") as f:
        f.write(
            f"{t} {'PASS' if rc == 0 else 'FAIL' + str(rc)} {time.time() - t0:.0f}s\n"
        )


with ThreadPoolExecutor(int(jobs)) as ex:
    list(ex.map(one, open(lst).read().split()))
open(out, "a").write("DONE - -\n")
