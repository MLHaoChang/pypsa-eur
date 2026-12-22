# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Copy into a folder next to the worktrees. queue.txt there holds lines "<worktree> <test file>", the file jobs the number
of processes (change it while it runs), logs/ is made by hand; one pytest per file, results in out.txt, a test with a log is skipped.
"""

import os
import subprocess
import time

here = os.path.dirname(os.path.abspath(__file__))
out = here + "/out.txt"
q = [l.split() for l in open(here + "/queue.txt") if l.strip()]


def name(r, t):
    return f"{here}/logs/{r}_{t.replace('/', '_')}.log"


q = [x for x in q if not os.path.exists(name(*x))]


def running():
    return int(
        subprocess.run(
            "pgrep -fc '^/root/.venv-pypsa-gui/bin/python -m pytest -q -rfE'",
            shell=True,
            capture_output=True,
            text=True,
        ).stdout
        or 0
    )


live = []
while q or live:
    for x in live[:]:
        p, r, t, t0, f = x
        if p.poll() is not None:
            f.close()
            live.remove(x)
            open(out, "a").write(
                f"{r} {t} {'PASS' if p.returncode == 0 else 'FAIL' + str(p.returncode)} {time.time() - t0:.0f}s\n"
            )
    if q and running() < int(open(here + "/jobs").read()):
        r, t = q.pop(0)
        root = f"{os.path.dirname(here)}/{r}"
        cwd = root + ("/pypsa-gui/backend" if t.startswith("tests/test_") else "")
        env = dict(
            os.environ,
            PYTHONPATH=f"{root}/pypsa-gui/backend:{root}",
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
        )
        f = open(name(r, t), "w")
        live.append(
            (
                subprocess.Popen(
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
                ),
                r,
                t,
                time.time(),
                f,
            )
        )
    time.sleep(1)
open(out, "a").write("ALLDONE - - -\n")
