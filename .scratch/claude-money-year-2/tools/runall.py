# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

W = "/tmp/claude-0/s/103869748011/scratchpad"
root = W + "/run"
B = root + "/pypsa-gui/backend"
out = W + "/affected.txt"
L = W + "/logs"
os.makedirs(L, exist_ok=True)
tests = [t for t in open(W + "/list.txt").read().split() if t]
first = re.compile(
    "finance|ipp|investment|business|campus|money|workbook|excel|study|provenance|flow|library|chapter|report|front|sens|equipment|document"
)
tests.sort(key=lambda t: (not first.search(t), t))
done = {l.split()[0] for l in open(out)} if os.path.exists(out) else set()


def one(t):
    if t in done:
        return
    n = os.path.basename(t)[:-3]
    x = f"{L}/{n}.xml"
    t0 = time.time()
    env = dict(os.environ, PYTHONPATH=f"{root}:{B}")
    r = subprocess.run(
        [
            "/root/.venv-pypsa-gui/bin/python",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={x}",
            t,
        ],
        cwd=B,
        env=env,
        stdout=open(f"{L}/{n}.log", "w"),
        stderr=subprocess.STDOUT,
    )
    try:
        s = ET.parse(x).getroot()
        s = s if s.tag == "testsuite" else s[0]
        f = int(s.get("failures")) + int(s.get("errors"))
        sk = int(s.get("skipped"))
        p = int(s.get("tests")) - f - sk
    except Exception:
        p, f, sk = 0, 1, 0
    open(out, "a").write(
        f"{t}  {'PASS' if r.returncode == 0 else 'FAIL'}  {p}p {f}f {sk}s  {time.time() - t0:.0f}s\n"
    )


with ThreadPoolExecutor(int(sys.argv[1])) as ex:
    list(ex.map(one, tests))
open(out, "a").write("DONE all all\n")
